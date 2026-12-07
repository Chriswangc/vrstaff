"""
================================================================
test_e2e_approval_loop.py — 审批闭环端到端（建任务→run→待批→定案→恢复）
================================================================

级别: E2E (marker=e2e + llm: 触发 EXTERNAL 动作必须过真实 LLM 工具循环)
对应 SPEC: AGENTS.md §A/§B「审批是独立资源」「审批定案后必须驱动恢复」
          + deliverables/digital-workforce/implementation-verification-
            2026-10-01.md blocker「审批闭环断裂」

设计思路:
1. 全链真驱动 —— 一条 **EXTERNAL 档**动作（对外副作用 ⇒ 必审批）真调出去
   → ActionBus 双闸 → PENDING_APPROVAL → 审批单自动创建 → 定案 →
   resume_after_decision 重放 → finalize。
   这条链曾断在"approve 只改审批表, 什么都不会发生" —— 单测全绿
   也看不出来, 因为 executor 是 fake。
2. 自审批拦截在**纯函数层** (decided_by != requested_by), API/定时/
   测试都逃不掉 —— 用 admin 建任务+admin 审批显式触发 403, 并断言
   审批单**不被消耗** (仍 pending)。
3. 拒绝路径同样必须收敛: reject → 动作 REJECTED + 任务 CANCELLED,
   不是停在半路。批准前 WAITING_APPROVAL 下任何高风险动作不得执行
   (may_execute) —— 体现在批准前动作行不可能已是 EXECUTED。

⚠️⚠️ **2026-12-07 切片 2 · 2e-3: 这份 E2E 当前**不可运行**, 且必须重写。**
   原文用的 EXTERNAL 档工具来自 `finance_server`（演示 MCP server）——
   四个演示 MCP server 已随规约的删除清单退场（它们是「写死的岗位专属工具」）。
   ⇒ 现在**没有任何 EXTERNAL 档工具**（当前包只有 READ 档的 it_forensics），
     'finance' 岗位本身也不存在了 ⇒ 下面 `_run_finance_task` 的岗位/目标写法
     **必须**在切片 3 换成「包自带写工具」那一套。
   ⇒ 本文件**原样保留**（含 strict=False 的 xfail）：功能回来时 pytest 报
     XPASS 提醒摘 marker；切片 3 重写时按这里的断言清单复原。

运行方式: cd backend && pytest tests_e2e/test_e2e_approval_loop.py -v
================================================================
"""

import time

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.llm,
    # ⭐ 切片 1（2026-12-06）：`/api/tasks` 与 `/api/approvals` 在迁移期**显式 503**
    #   （决策 71；闸门落点 `backend/app/api/migration.py`）⇒ 审批闭环在切片 1 不存在，
    #   切片 3 的任务 harness 回来后恢复。
    #   文件原样保留 + strict=False ⇒ 功能回来时 pytest 报 XPASS 提醒摘 marker。
    pytest.mark.xfail(
        strict=False,
        reason="切片 1 停用 /api/tasks 与 /api/approvals（迁移期显式 503），切片 3 恢复",
    ),
]

#: 目标措辞显式要求"提交", 引导 LLM 真调 submit_reimbursement (EXTERNAL);
#: 只写"查报销政策"会停在 READ 动作, 不产生审批单
FINANCE_GOAL = (
    "请为市场部张三提交一笔报销: 金额 899 元, 类别 餐饮费。"
    "要求实际提交进财务系统, 不要只查询政策。"
)


def _run_finance_task(make_task, run_to_completion, actor_client) -> tuple[dict, dict]:
    task = make_task("finance", FINANCE_GOAL, title="E2E 审批闭环", actor=actor_client)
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
    return [a for a in rows if a.get("task_id") == task_id]


def _decide_all_pending(client, task_id: str, approve: bool, note: str) -> None:
    """把该任务的待批单全部定案, 直到一个不剩。

    为什么是循环: LLM 工具循环每步独立 step_index (独立幂等键), 同一目标
    可能产生多个 PENDING_APPROVAL 动作行 —— finalize_task 会如实等待
    "仍有动作等待审批"。真实审批人的工作流就是批完/拒完所有待批单。
    approve 端点同步驱动恢复, 无需外部等待; 循环上限防意外死循环。
    """
    for _ in range(10):
        pending = _pending_approvals_for(client, task_id)
        if not pending:
            return
        for approval in pending:
            resp = client.post(
                f"/api/approvals/{approval['id']}",
                json={"approve": approve, "note": note},
            )
            assert resp.status_code == 200, (
                f"定案失败 ({approval['id']}): {resp.status_code} {resp.text}"
            )
        time.sleep(0.5)
    raise AssertionError(f"10 轮定案后任务 {task_id} 仍有待批单 —— 恢复路径在制造新审批?")


def _wait_terminal(client, task_id: str, timeout: float = 60.0) -> str:
    deadline = time.monotonic() + timeout
    status = ""
    while time.monotonic() < deadline:
        status = client.get(f"/api/tasks/{task_id}").json()["status"]
        if status in {"DONE", "FAILED", "CANCELLED"}:
            return status
        time.sleep(1.0)
    raise TimeoutError(f"任务 {task_id} 定案后 {timeout}s 未到终态 (卡在 {status})")


class TestApprovalLoop:
    def test_external_action_creates_pending_approval(
        self, make_task, run_to_completion, wait_approval, admin_client
    ):
        """EXTERNAL 动作 → 任务 WAITING_APPROVAL + 审批单**自动**创建。"""
        task, result = _run_finance_task(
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

    def test_self_approval_blocked_and_not_consumed(
        self, make_task, run_to_completion, wait_approval, admin_client
    ):
        """admin 建+admin 批 = 自审批 → 403, 且审批单不消耗 (仍 pending)。"""
        task, result = _run_finance_task(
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
        task, result = _run_finance_task(make_task, run_to_completion, editor)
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

    def test_rejection_cancels_task(
        self, make_task, make_user, run_to_completion, wait_approval, admin_client
    ):
        """拒绝路径: 动作 REJECTED + 任务 CANCELLED, 不停在半路。"""
        editor, _info = make_user("role_editor")
        task, result = _run_finance_task(make_task, run_to_completion, editor)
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
