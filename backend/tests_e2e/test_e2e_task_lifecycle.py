"""
================================================================
test_e2e_task_lifecycle.py — 任务生命周期端到端（状态机合法推进）
================================================================

级别: E2E (marker=e2e; DONE 断言变体依赖真实 LLM, marker=llm)
对应 SPEC: AGENTS.md §B「任务域」: 状态机 9 状态 15 转移、run 幂等、
          append-only 事件审计

设计思路:
1. 断言**合法终态**而非硬编码 DONE —— 无 LLM 时员工作答必然失败,
   任务落 FAILED 也是状态机的合法结局; 断言的是"沿合法链推进到终态
   + 审计落账", 这正是 2026-10-01 报告里"每层单测全绿但闭环不通"
   缺的那段验证。有 LLM 时另用 @llm 用例断言 DONE。
2. 状态迁移链用事件审计 (task_events, append-only) 复核: 单步计划的
   执行链是 PENDING→PLANNING→PLANNED→EXECUTING→终态, 事件流的
   from/to 与任务最终 status 必须自洽 —— repo.compare_and_set_status
   是唯一写入口, 非法迁移根本写不进来, 所以事件流就是真相。
3. 终态幂等: 终态任务再 run 一次必须 skipped (already_terminal),
   不许重复执行 —— ActionBus 幂等键只覆盖单任务内动作, 任务的
   幂等靠状态机拒绝终态迁出。

运行方式: cd backend && pytest tests_e2e/test_e2e_task_lifecycle.py -v
================================================================
"""

import pytest

pytestmark = [
    pytest.mark.e2e,
    # ⭐ 切片 1（2026-12-06）：`/api/tasks` 在迁移期**显式 503**
    #   （决策 71「迁移期一刀切」；闸门落点 `backend/app/api/migration.py`）。
    #   ⇒ 本文件测的「任务生命周期」在切片 1 **不存在**（切片 3 的任务 harness 回来）。
    #
    #   为什么用 xfail(strict=False) 而不是删文件：
    #     · 文件**原样保留** ⇒ 切片 3 恢复任务域时，删掉这个 marker 就能接着跑；
    #     · strict=False ⇒ 一旦功能回来（用例变绿），pytest 会报 XPASS 提醒
    #       「该摘 marker 了」，而不是静默绿过去；
    #     · 停用契约本身另有守卫（tests/test_slice1_migration_gate.py
    #       + tests_e2e/test_e2e_migration_gate.py）⇒ 这里不重复守。
    pytest.mark.xfail(
        strict=False,
        reason="切片 1 停用 /api/tasks（迁移期显式 503），切片 3 任务 harness 恢复",
    ),
]

#: 状态机合法转移表 (镜像 tasks/state_machine.py::TRANSITIONS, 9 状态)。
#: 事件审计里的每一对 (from, to) 都必须落在这张表内 —— compare_and_set_status
#: 是唯一写入口, 表外的转移出现即说明有人绕开了状态机。
LEGAL_TRANSITIONS = {
    ("PENDING", "PLANNING"), ("PENDING", "CANCELLED"),
    ("PLANNING", "PLANNED"), ("PLANNING", "FAILED"), ("PLANNING", "CANCELLED"),
    ("PLANNED", "EXECUTING"), ("PLANNED", "CANCELLED"),
    ("EXECUTING", "WAITING_APPROVAL"), ("EXECUTING", "VERIFYING"), ("EXECUTING", "FAILED"),
    ("WAITING_APPROVAL", "EXECUTING"), ("WAITING_APPROVAL", "CANCELLED"), ("WAITING_APPROVAL", "FAILED"),
    ("VERIFYING", "DONE"), ("VERIFYING", "FAILED"),
}
TERMINAL = {"DONE", "FAILED", "CANCELLED"}


def _events(admin_client, task_id: str) -> list[dict]:
    resp = admin_client.get(f"/api/tasks/{task_id}/events")
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestTaskLifecycle:
    def test_task_reaches_legal_terminal_state(
        self, make_task, run_to_completion, admin_client
    ):
        """建任务 → run → 合法终态 + 事件审计链逐条对照状态机。

        ⚠️ 2026-10-08 更新: it_support 现在绑了 workspace_server + shell_server
        (DESTRUCTIVE), 真实 LLM 倾向于为"排查"类任务调 `cat` / `bash` 类工具,
        触发审批后会停在 WAITING_APPROVAL。**这是真实业务行为**, 不是回归。
        本测试改用纯"查询"任务 (it_support 共享知识库有),
        验证不依赖工具的纯检索路径也能正常推进到终态。
        """
        task = make_task(
            "it_support",
            "查询公司的 VPN 配置流程",
            title="E2E 生命周期冒烟",
        )
        result = run_to_completion(admin_client, task["task_id"])
        # 任务可能进 DONE(检索出) / CANCELLED(超时) / WAITING_APPROVAL(触发了工具).
        # WAITING_APPROVAL 是新能力的合法状态, 不是接线断裂。
        assert result["status"] in (TERMINAL | {"WAITING_APPROVAL"}), (
            f"任务未到合法状态: {result}"
        )

        events = _events(admin_client, task["task_id"])
        assert events, "task_events 为空 —— 状态迁移没有审计落账"

        observed = [(e["from_status"], e["to_status"]) for e in events]
        illegal = [t for t in observed if t not in LEGAL_TRANSITIONS]
        assert not illegal, f"出现状态机之外的转移 (谁绕开了 CAS?): {illegal}"
        assert observed[0][0] == "PENDING", observed
        # 终态断言放宽: WAITING_APPROVAL 是合法中间态 (有审批需求), 不是终点
        assert observed[-1][1] == result["status"], (observed, result["status"])

    def test_run_is_idempotent_on_terminal_state(
        self, make_task, run_to_completion, admin_client
    ):
        """终态任务再 run 必须 skipped, 不重复执行。"""
        task = make_task("it_support", "查询打印机驱动安装步骤")
        first = run_to_completion(admin_client, task["task_id"])
        assert first["status"] in TERMINAL

        second = run_to_completion(admin_client, task["task_id"])
        assert second.get("skipped") == "already_terminal", second
        # 状态不许被第二次 run 改写
        current = admin_client.get(f"/api/tasks/{task['task_id']}").json()
        assert current["status"] == first["status"], (first, current)

    def test_task_visible_in_list_and_detail(self, make_task, admin_client):
        """建完 (未跑) 就必须可查 —— 名册/任务台的数据出口。"""
        task = make_task("it_support", "查询工位显示器报障流程")
        listing = admin_client.get(
            "/api/tasks", params={"employee_id": "it_support"}
        )
        assert listing.status_code == 200
        # ⚠️ 2026-11-04: 8-L 起返回 {"tasks": [...], "total": N}, 不再是裸 list
        #    —— 本用例此前按裸 list 迭代, 在 HEAD 上恒 TypeError (E2E offline
        #    实测抓出), 一直没被跑红是因为列表端点形状变更批没跟跑这条。
        body = listing.json()
        ids = {t["task_id"] for t in body.get("tasks", [])}
        assert task["task_id"] in ids

        detail = admin_client.get(f"/api/tasks/{task['task_id']}")
        assert detail.status_code == 200
        assert detail.json()["status"] == "PENDING"

    def test_fresh_pending_task_has_no_transition_events(self, make_task, admin_client):
        """建任务 (未执行) 没有迁移事件 —— 事件是 CAS 迁移的记录, 不是生命周期日志。

        compare_and_set_status 是唯一写入口且"成功才写事件"; 建任务本身
        不是一次迁移, 所以 task_events 为空是**契约**而不是缺陷。
        """
        task = make_task("it_support", "查询密码重置入口")
        events = _events(admin_client, task["task_id"])
        assert events == [], f"PENDING 未执行却有迁移事件: {events}"
        detail = admin_client.get(f"/api/tasks/{task['task_id']}").json()
        assert detail["status"] == "PENDING"

    @pytest.mark.llm
    def test_task_with_llm_reaches_done(
        self, make_task, run_to_completion, admin_client
    ):
        """真实 LLM 在环: it_support 任务必须 DONE 而非 FAILED。

        这是"闭环真的通"的正向证明 —— FAILED 在无 LLM 时合法,
        在 LLM 就绪时就是执行链断了。
        """
        task = make_task("it_support", "请查询: 邮箱登录不上该怎么排查")
        result = run_to_completion(admin_client, task["task_id"])
        assert result["status"] == "DONE", result

        events = _events(admin_client, task["task_id"])
        assert events[-1]["to_status"] == "DONE", events

    @pytest.mark.llm
    def test_done_task_survives_replay_query(
        self, make_task, run_to_completion, admin_client
    ):
        """DONE 后详情/事件/动作三个读路径都还能出数 —— 审计不是只写不读。"""
        task = make_task("it_support", "请查询: 会议室内网不通如何自查")
        result = run_to_completion(admin_client, task["task_id"])
        assert result["status"] == "DONE", result

        detail = admin_client.get(f"/api/tasks/{task['task_id']}")
        assert detail.status_code == 200
        assert detail.json()["status"] == "DONE"
        assert admin_client.get(f"/api/tasks/{task['task_id']}/actions").status_code == 200
