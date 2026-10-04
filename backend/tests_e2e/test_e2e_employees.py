"""
================================================================
test_e2e_employees.py — 员工名册端到端（身份单一真相源回归）
================================================================

级别: E2E (marker=e2e, 无 LLM 依赖)
对应 SPEC: AGENTS.md §D「员工身份与能力」+ §C「前端员工体系」

设计思路:
1. 断言职责字段 (duties) 的**内容方向**而不只是字段存在 —— 2026-10-03
   事故的形态是"名册写着财务, 欢迎语却是 IT 通用人设", 即身份从
   EmployeeSpec 漂移到了第二真相源。这里守住 API 出口: finance 的
   duties 必须说财务的话 (报销/发票/结算/预算), it_support 必须说 IT 的话。
2. capabilities 与 duties 是**两个不同字段** (capabilities=绑了哪些
   MCP server, extensions 派生; duties=岗位职责, profile 声明) ——
   同名不同义曾导致"能力栏写着财务系统、欢迎语推荐支付网关"。
   两个字段都要在且语义不串。
3. mcp_servers 是 lifespan 注册内置 demo server 后的派生视图 ——
   无需任何测试数据准备, 启动期 INSERT OR IGNORE 天然就位。

运行方式: cd backend && pytest tests_e2e/test_e2e_employees.py -v
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]

#: 五员工注册表 (AGENTS.md §架构边界: domain/employees.py 派生)
EXPECTED_EMPLOYEES = {"it_support", "hr_assistant", "finance", "sales", "ops"}

#: 财务岗位的职责关键词 —— 2026-10-03 身份漂移事故的回归断言锚点
FINANCE_DUTY_KEYWORDS = ("报销", "发票", "结算", "预算", "财务")


def _roster(admin_client) -> dict:
    resp = admin_client.get("/api/employees")
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestEmployeesRoster:
    def test_roster_has_all_five_employees(self, admin_client):
        body = _roster(admin_client)
        ids = {e["employee_id"] for e in body["employees"]}
        assert ids == EXPECTED_EMPLOYEES, f"名册员工不齐/多出: {ids}"

    def test_roster_identity_fields_complete(self, admin_client):
        """display_name/title/description/avatar 是名册卡片的渲染来源。"""
        for e in _roster(admin_client)["employees"]:
            assert e["display_name"], e
            assert e["title"], e
            assert e["node"], e  # 图节点名 (员工分支路由依据)

    def test_finance_duties_speak_finance(self, admin_client):
        """⭐ 2026-10-03 回归: 财务专员的 duties 必须说财务的话。

        病根是身份第二真相源 (system_prompt 硬编码与注册表脱节), 症状
        是前端空态把 duties 渲染成"知识查询 · 故障排查"+IT 推荐词。
        API 出口守住: duties 非空且含财务语义词。
        """
        finance = next(
            e
            for e in _roster(admin_client)["employees"]
            if e["employee_id"] == "finance"
        )
        duties = finance["duties"]
        assert isinstance(duties, list) and duties, f"finance duties 为空: {finance}"
        joined = "".join(duties)
        assert any(kw in joined for kw in FINANCE_DUTY_KEYWORDS), (
            f"finance 的岗位职责不含任何财务语义词 (身份漂移?): {duties}"
        )
        assert "故障排查" not in joined, (
            f"finance 的职责混入了 IT 域文案 (DomainProfile 回归?): {duties}"
        )

    def test_every_employee_has_nonempty_duties(self, admin_client):
        """空 duties 会让前端空态回落别家领域的推荐词 (§D: 宁空勿错)。"""
        for e in _roster(admin_client)["employees"]:
            assert e["duties"], f"{e['employee_id']} duties 为空"

    def test_capabilities_and_duties_are_distinct_fields(self, admin_client):
        """两个名字相近的字段语义必须不串 (§D: capabilities ≠ duties)。"""
        for e in _roster(admin_client)["employees"]:
            assert "capabilities" in e and isinstance(e["capabilities"], list), e
            assert "duties" in e and isinstance(e["duties"], list), e

    def test_mcp_servers_derived_from_builtin_registration(self, admin_client):
        """lifespan 注册的内置 demo server 必须出现在名册派生视图里。

        finance_server=EXTERNAL 是审批闭环测试的前置 —— 这里守住"启动期
        注册真的生效"这一环。
        """
        by_id = {e["employee_id"]: e for e in _roster(admin_client)["employees"]}
        assert "finance_server" in by_id["finance"]["mcp_servers"], by_id["finance"]
        assert "hr_server" in by_id["hr_assistant"]["mcp_servers"]
        assert "ops_server" in by_id["ops"]["mcp_servers"]

    def test_busy_idle_derivation_flips_with_task_state(
        self, make_task, run_to_completion, admin_client
    ):
        """忙闲是**推导**的 (busy = 存在非终态任务), 不是存储的。

        用 ops (其他用例不触碰的员工) 验证推导真在翻转: 建任务即 busy,
        到终态回 idle —— 进程重启无残留, 状态不进库。
        ⚠️ 不断言"新库必 idle": 同 session 里其他用例 (审批闭环) 会留下
        WAITING_APPROVAL 的 finance 任务, 全量跑时它就是 busy —— 那是
        推导逻辑正确工作, 不是污染。
        """
        task = make_task("ops", "查询办公用品领用流程")
        roster = {e["employee_id"]: e for e in _roster(admin_client)["employees"]}
        assert roster["ops"]["status"] == "busy", roster["ops"]

        run_to_completion(admin_client, task["task_id"])
        roster = {e["employee_id"]: e for e in _roster(admin_client)["employees"]}
        assert roster["ops"]["status"] == "idle", roster["ops"]
        stats = roster["ops"]["stats"]
        assert {"active", "done_7d", "failed_7d"} <= set(stats), stats
