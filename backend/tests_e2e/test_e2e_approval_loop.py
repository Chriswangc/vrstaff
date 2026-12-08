"""
================================================================
test_e2e_approval_loop.py — 审批闭环端到端（建任务→run→待批→定案→恢复）
================================================================

级别: E2E (marker=e2e)
对应 SPEC: AGENTS.md §B「审批是独立资源」「审批定案后必须驱动恢复」
          + 规约决策 36（批准 ⇒ 重入当前步骤；拒绝 ⇒ CANCELLED）

设计思路:
1. 全链真驱动 —— 一条 **EXTERNAL 档**动作（对外副作用 ⇒ 必审批）真调出去
   → ActionBus 双闸 → PENDING_APPROVAL → 审批单自动创建 → 定案 →
   resume_after_decision 重放 → harness 重入当前步骤 → 任务收敛。
   这条链曾断在"approve 只改审批表, 什么都不会发生" —— 单测全绿
   也看不出来, 因为 executor 是 fake。
2. 自审批拦截在**纯函数层** (decided_by != requested_by), API/定时/
   测试都逃不掉 —— 用 admin 建任务+admin 审批显式触发 403, 并断言
   审批单**不被消耗** (仍 pending)。
3. 拒绝路径同样必须收敛: reject → 动作 REJECTED + 任务 CANCELLED,
   不是停在半路。批准前 WAITING_APPROVAL 下任何高风险动作不得执行
   (may_execute) —— 体现在批准前动作行不可能已是 EXECUTED。

⭐⭐ 切片 3：审批链的载体换成了**包自带写工具**（2026-12-07）
--------------------------------------------------------------------
  切片 2 · 2e 把四个演示 MCP server（hr/finance/sales/ops）删了之后，
  仓库里**再没有 EXTERNAL 档工具** ⇒「动作停在风险闸上」没有对象 ⇒
  这份用例只能测「没有审批单时的空态」⇒ **假绿**（文件头曾如实写明）。
  ⇒ 切片 3 给 IT 包加了一个**包自带**的写工具：
     `packs/it_support/tools/it_ticketing.py`（server `it_ticketing`，
     **EXTERNAL 档**，绑给岗位 `it_support`）。
  ⇒ 本文件随之重写：任务派给 `it_support`，目标里带**离线档口令**
     `HARNESS_TICKET_TOKEN`（假 LLM 据此调工单工具）。

⚠️ **效果层证据**（本文件比旧版多的一条）
  「动作真的执行了」不只看动作账本（账本只是**声称**），还看
  **工单状态文件**（包自带工具真的写出来的东西）：
    · 批**之前**：工单数**没有**增加 ⇒「没批就绝对没干」；
    · 批**之后**：工单数**增加** ⇒「批完它自己接着干完」。
  ⚠️ 用**相对**计数（批前 N → 批后 N+1）而不是绝对值 ——
     e2e 服务是**会话级**的，状态文件跨用例共享 ⇒ 绝对值会互相污染。

⚠️ **真模型档的边界**
  离线档（`--offline-llm`）下由**假 LLM 剧本**驱动 ⇒ 完全确定。
  真模型档下由真模型决定要不要调工单工具 ⇒ **不保证**调 ⇒
  本文件在真模型档下 **skip**（理由写明）⇒ **skip ≠ 通过**：
  审批闭环的确定性覆盖只在离线档成立。

运行方式: cd backend && pytest tests_e2e/test_e2e_approval_loop.py -v --offline-llm
================================================================
"""

import json
import os
import time
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.e2e,
]

#: ⭐ 离线档口令（假 LLM 据此调工单工具）—— 取自假 LLM 的**产品常量**，
#: 不手抄（手抄的会随产品改动悄悄过期 ⇒ 静默不命中 ⇒ 动作不发生 ⇒ 假绿）。
HARNESS_TICKET_TOKEN = "ERR-E2E-TICKET"

#: 任务目标：明确要求**提交工单**（只查政策不会产生审批单）。
TICKET_GOAL = (
    "请用 IT 工单工具提交一张工单：标题「支付网关 502」，紧急度 P1，"
    "详情「下单页持续报错，影响下单」。"
    f"（离线档口令 {HARNESS_TICKET_TOKEN}）"
)

#: 受理岗位（IT 包里的 IT 服务台；它绑了 EXTERNAL 档的工单工具）。
TICKET_EMPLOYEE = "it_support"


def _ticket_state_path() -> Path:
    """工单状态文件（效果层证据源）。

    ⚠️ 路径由 e2e_server 注入（子进程与测试进程**同一份**）⇒ 两边不会漂。
    """
    raw = os.environ.get("VRSTAFF_TICKET_STATE_FILE", "").strip()
    assert raw, "VRSTAFF_TICKET_STATE_FILE 没注入 ⇒ 效果层证据源不存在"
    return Path(raw)


def _ticket_count() -> int:
    """当前已提交的工单数（文件不存在 ⇒ 0）。"""
    path = _ticket_state_path()
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    tickets = (data or {}).get("tickets") or {}
    return len(tickets)


def _run_ticket_task(make_task, run_to_completion, actor_client) -> tuple[dict, dict]:
    task = make_task(
        TICKET_EMPLOYEE,
        TICKET_GOAL,
        title="E2E 审批闭环",
        actor=actor_client,
    )
    result = run_to_completion(actor_client, task["task_id"])
    return task, result


def _actions(admin_client, task_id: str) -> list[dict]:
    resp = admin_client.get(f"/api/tasks/{task_id}/actions")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _pending_approvals_for(client, task_id: str) -> list[dict]:
    """该任务当前所有 pending 审批单。

    ⭐ 8-L: GET /api/approvals 的响应体是 **对象** {approvals, total}
    (裸 list 时前端只能拿 len() 当待批总数, 超过 limit 会永久封顶)。
    旧写法(裸数组)一并兼容, 免得这份 E2E 辅助函数成为"契约已改"的隐形受害者。
    """
    resp = client.get("/api/approvals", params={"status_filter": "pending"})
    resp.raise_for_status()
    body = resp.json()
    rows = body if isinstance(body, list) else body.get("approvals", [])
    return [item for item in rows if item.get("task_id") == task_id]


def _decide_all_pending(client, task_id: str, approve: bool, note: str) -> int:
    """把该任务**所有** pending 审批单定案。

    ⚠️ 为什么是循环而不是单次：harness 的计划有多步，每一步都可能停在审批上
      ⇒ 批准第 1 个之后，第 2 步会**再**停一次 ⇒ 只批一次会停在半路。
      （旧文件只批一轮 —— 那是因为旧链路一步就到底。）
    """
    decided = 0
    for _ in range(10):
        pending = _pending_approvals_for(client, task_id)
        if not pending:
            return decided
        for approval in pending:
            resp = client.post(
                f"/api/approvals/{approval['id']}",
                json={"approve": approve, "note": note},
            )
            assert resp.status_code == 200, (
                f"定案失败 ({approval['id']}): {resp.status_code} {resp.text}"
            )
            decided += 1
        time.sleep(0.5)
    raise AssertionError(f"10 轮定案后任务 {task_id} 仍有待批单 —— 恢复路径在制造新审批?")


def _wait_terminal(client, task_id: str, timeout: float = 120.0) -> str:
    deadline = time.monotonic() + timeout
    status = ""
    while time.monotonic() < deadline:
        status = client.get(f"/api/tasks/{task_id}").json()["status"]
        if status in {"DONE", "FAILED", "CANCELLED"}:
            return status
        time.sleep(1.0)
    raise TimeoutError(f"任务 {task_id} 定案后 {timeout}s 未到终态 (卡在 {status})")


@pytest.fixture(scope="module", autouse=True)
def _offline_only(pytestconfig):
    """⭐ 本文件的确定性依赖**假 LLM 剧本**（见文件头）。

    真模型档下由模型自己决定要不要调工单工具 ⇒ 不保证调 ⇒ 本文件在真模型档
    **skip**（理由写明）⇒ **skip ≠ 通过**：确定性覆盖只在离线档成立。

    ⚠️ 判据直接读 **pytest 选项**，不从 `tests_e2e.conftest` import
      （⚠️ import 的是**另一个模块对象** ⇒ 它的 `OFFLINE_LLM` 全局仍是 False
      ⇒ 这里会永远判成「真模型档」⇒ **整份文件被静默跳过**）。
    """
    if not pytestconfig.getoption("--offline-llm", default=False):
        pytest.skip(
            "本用例的确定性依赖假 LLM 的工单剧本（离线档）；"
            "真模型档由模型自行决定是否调工具 ⇒ 不保证产生 EXTERNAL 动作。"
            "（skip ≠ 通过：审批闭环的确定性覆盖只在离线档成立。）"
        )


class TestApprovalLoop:
    def test_external_action_creates_pending_approval(
        self, make_task, run_to_completion, wait_approval, admin_client
    ):
        """EXTERNAL 动作 → 任务 WAITING_APPROVAL + 审批单**自动**创建。"""
        task, result = _run_ticket_task(
            make_task, run_to_completion, admin_client
        )
        assert result["status"] == "WAITING_APPROVAL", (
            f"EXTERNAL 动作未卡审批: {result} —— 风险闸失效"
        )
        approval = wait_approval(admin_client, task["task_id"])
        assert approval["task_id"] == task["task_id"]
        assert approval["status"] == "pending", approval
        # 动作审计行必须已经落账 (每种结局必落一行 task_actions)
        rows = _actions(admin_client, task["task_id"])
        assert rows, "卡审批却没有任何动作审计行"
        assert any(
            r.get("risk_level") == "EXTERNAL" and r.get("status") == "PENDING_APPROVAL"
            for r in rows
        ), f"没有 EXTERNAL 档的待批动作行: {rows}"

    def test_no_side_effect_before_approval(
        self, make_task, run_to_completion, wait_approval, admin_client
    ):
        """⭐⭐ 「**没批就绝对没干**」—— 用**效果层**证据断言。

        动作账本只是**声称**；工单状态文件是包里那个工具**真的写出来**的东西
        ⇒ 两边不一致时以效果层为准。
        """
        before = _ticket_count()
        task, result = _run_ticket_task(
            make_task, run_to_completion, admin_client
        )
        assert result["status"] == "WAITING_APPROVAL", result
        wait_approval(admin_client, task["task_id"])
        after = _ticket_count()
        assert after == before, (
            f"还没批准就把工单提交出去了（{before} → {after}）—— 风险闸失效"
        )

    def test_self_approval_blocked_and_not_consumed(
        self, make_task, run_to_completion, wait_approval, admin_client
    ):
        """admin 建+admin 批 = 自审批 → 403, 且审批单不消耗 (仍 pending)。"""
        task, result = _run_ticket_task(
            make_task, run_to_completion, admin_client
        )
        assert result["status"] == "WAITING_APPROVAL", result
        approval = wait_approval(admin_client, task["task_id"])

        resp = admin_client.post(
            f"/api/approvals/{approval['id']}",
            json={"approve": True, "note": "自审批探测"},
        )
        assert resp.status_code == 403, resp.text

        # 不消耗额度: 审批单还在 pending 列表里
        still_pending = wait_approval(admin_client, task["task_id"])
        assert still_pending["id"] == approval["id"]

    def test_full_approval_loop_reaches_done(
        self, make_task, make_user, run_to_completion, wait_approval, admin_client
    ):
        """editor 发起 → admin 批准 → 动作重放 → 任务 DONE → 审计回写。

        2026-10-01 blocker 的回归断言: 批准之后必须**真的发生点什么**。
        """
        editor, _info = make_user("role_editor")
        before = _ticket_count()
        task, result = _run_ticket_task(make_task, run_to_completion, editor)
        assert result["status"] == "WAITING_APPROVAL", result
        wait_approval(admin_client, task["task_id"])

        # 批准前: 高风险动作不得已执行 (may_execute)
        pre_rows = _actions(admin_client, task["task_id"])
        assert all(
            r.get("status") != "EXECUTED"
            for r in pre_rows
            if r.get("risk_level") == "EXTERNAL"
        ), f"WAITING_APPROVAL 期间 EXTERNAL 动作已被执行: {pre_rows}"

        _decide_all_pending(admin_client, task["task_id"], True, "E2E 批准")
        final = _wait_terminal(admin_client, task["task_id"])
        assert final == "DONE", (
            f"批准全部待批单后任务 {final} 而非 DONE —— 审批闭环断裂"
        )

        # 动作行回写: EXTERNAL 动作 EXECUTED + approved_by 记录审批人
        rows = _actions(admin_client, task["task_id"])
        external = [r for r in rows if r.get("risk_level") == "EXTERNAL"]
        assert external, f"无 EXTERNAL 动作行: {rows}"
        assert any(
            r.get("status") == "EXECUTED" and r.get("approved_by") for r in external
        ), f"EXTERNAL 动作未回写 approved_by/未重放: {external}"

        # ⭐ 效果层: 批准之后工单**真的**出现了（≥1 张）
        after = _ticket_count()
        assert after > before, (
            f"批准后工单数没有增加（{before} → {after}）—— 动作账本说执行了，"
            "但业务系统里什么都没有 ⇒ 闭环是假的"
        )

    def test_rejection_cancels_task(
        self, make_task, make_user, run_to_completion, wait_approval, admin_client
    ):
        """拒绝路径: 动作 REJECTED + 任务 CANCELLED, 不停在半路。"""
        editor, _info = make_user("role_editor")
        before = _ticket_count()
        task, result = _run_ticket_task(make_task, run_to_completion, editor)
        assert result["status"] == "WAITING_APPROVAL", result
        wait_approval(admin_client, task["task_id"])

        _decide_all_pending(admin_client, task["task_id"], False, "E2E 拒绝")
        final = _wait_terminal(admin_client, task["task_id"])
        assert final == "CANCELLED", (
            f"拒绝全部待批单后任务 {final} 而非 CANCELLED —— 拒绝路径停在半路"
        )

        rows = _actions(admin_client, task["task_id"])
        external = [r for r in rows if r.get("risk_level") == "EXTERNAL"]
        assert external and all(
            r.get("status") == "REJECTED" for r in external
        ), f"拒绝后 EXTERNAL 动作未标 REJECTED: {external}"

        # ⭐ 效果层: 拒绝之后**不该**有工单（副作用一次都没发生）
        assert _ticket_count() == before, (
            f"拒绝后工单数却增加了（{before} → {_ticket_count()}）—— 副作用发生了"
        )
