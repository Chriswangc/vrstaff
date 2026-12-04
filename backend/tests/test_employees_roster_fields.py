"""
================================================================
模块名: test_employees_roster_fields.py
作用: 名册新字段的守卫测试 —— 声明 → 注册表 → API 响应的贯通
级别: L0 单元测试
对应计划: 前端重构 P2 (GET /api/employees 扩展)
================================================================

⭐ 这个文件存在的唯一理由, 是守住一个已经真实发生过的陷阱:

   `_spec_from_declared` 用 `declared.get()` **逐键**从 EMPLOYEE 字面量取值,
   没有任何 schema 校验。给 EmployeeSpec 加了字段却忘了在那里读,
   那个字段就永远是默认值 —— **而且不报任何错**。profile 里明明写着值,
   API 却返回空串, 前端名册卡上显示"职责尚未在名册中声明"。

   与"全绿的测试不等于链路是通的"是同一族教训: 单测全绿而接缝是断的。
   所以这里**不从实现细节推断**, 而是真的把声明喂进注册表, 再真的调
   list_employees, 断言响应里有值。
"""

from __future__ import annotations

import logging

import pytest
from app.domain.employees import (
    EmployeeRegistryError,
    EmployeeSpec,
    _spec_from_declared,
    build_registry,
    load_employees,
)

# 六个已注册员工 (与 app/domain/employees_profiles/ + profiles/it_support.py 对齐)
# ⚠️ 2026-10-22 修正: 这里原来只有 5 位, 漏了 researcher —— 而后端注册表
#   早就是 6 位 (权威断言见 tests/tasks/test_approval_api.py::
#   TestEmployeeRosterEndpoint::test_roster_lists_all_six_employees)。
#   那不是"少写一个"的无害遗漏: 这份名单是**这些断言的覆盖范围**,
#   漏掉 researcher 就等于 researcher 的 avatar/description 从来没被检查过。
#   症状是"守卫绿着, 但有一个员工没人在管"。
KNOWN_EMPLOYEE_IDS = (
    "it_support",
    "hr_assistant",
    "finance",
    "sales",
    "ops",
    "researcher",
    # 2026-10-26: 虚拟前台(入口分流型第 7 岗位), 主管编排升级
    "front_desk",
)


# =================================================================
# 一、声明 → EmployeeSpec: 逐键读取不能漏
# =================================================================


class TestSpecFieldsSurviveDeclaration:
    """⭐ 本文件的核心守卫。"""

    def test_every_registered_employee_has_avatar(self):
        specs = load_employees()
        missing = [eid for eid in KNOWN_EMPLOYEE_IDS if not specs[eid].avatar]
        assert not missing, f"这些员工没声明 avatar: {missing}"

    def test_every_registered_employee_has_description(self):
        specs = load_employees()
        missing = [eid for eid in KNOWN_EMPLOYEE_IDS if not specs[eid].description]
        assert not missing, f"这些员工没声明 description: {missing}"

    def test_declared_value_reaches_spec_verbatim(self):
        """声明什么, 就原样取到什么 —— 不截断、不改写、不丢。"""
        declared = {
            "employee_id": "probe",
            "display_name": "探针",
            "title": "探针岗",
            "node": "probe_employee",
            "avatar": "probe",
            "description": "专门用来验证字段有没有被读到",
        }
        spec = _spec_from_declared(declared, "probe")
        assert spec.avatar == "probe"
        assert spec.description == "专门用来验证字段有没有被读到"

    def test_missing_keys_fall_back_to_empty_not_crash(self):
        """未声明时是空串, 不是异常 —— 展示字段允许为空, 与风险档"缺省最严"相反。"""
        spec = _spec_from_declared({"employee_id": "bare", "node": "bare_employee"}, "bare")
        assert spec.avatar == ""
        assert spec.description == ""

    def test_spec_defaults_do_not_invent_avatar(self):
        """⭐ 缺省必须是空串, 不能"聪明地"回落到 employee_id。

        理由: 后端不知道前端有哪些手绘头像。若这里默认填 employee_id,
        前端就分不清"这个员工**被声明**用这张头像"与"前端自己猜的",
        万一 employee_id 改名, 旧头像会静默套到别人身上。
        """
        spec = EmployeeSpec(employee_id="x", display_name="X", node="x_employee")
        assert spec.avatar == ""
        assert spec.description == ""

    def test_registry_keeps_new_fields(self):
        """build_registry 之后字段仍在 —— 它不是只做校验就丢对象的。"""
        spec = _spec_from_declared(
            {
                "employee_id": "x",
                "display_name": "X",
                "node": "x_employee",
                "avatar": "x",
                "description": "描述",
                # ⭐ intent 是**必填**字段(员工路径不跑 intent 的 LLM),
                #   少它 build_registry 会在加载期就拒 —— 那正是要守的行为。
                "intent": "business",
            },
            "x",
        )
        registry = build_registry([spec])
        assert registry["x"].avatar == "x"
        assert registry["x"].description == "描述"
        assert registry["x"].intent == "business"

    def test_missing_intent_is_rejected_at_load_time(self):
        """⭐ 缺 intent 必须在**加载期**报错, 不能靠运行期兜底。

        症状方向: 员工路径不跑 intent 的 LLM, 缺 intent → safety 层按
        "general" 把转人工交给通用客服 → 用户"转了还是找不到人",
        而**全程不报错**。这类静默降级必须在加载期拦下。
        """
        # ⚠️ EmployeeRegistryError 必须在**模块级**导入: conftest 每个测试
        #   前后都会清掉 sys.modules 里的 app.*, 于是函数内 import 拿到的是
        #   **另一个模块实例**里的类 —— 与 build_registry 抛的那个不是同一个
        #   类对象 → pytest.raises 接不住, 异常直接穿透, 报成"用例失败"
        #   而不是"断言不成立"。症状极具误导性。
        spec = _spec_from_declared(
            {"employee_id": "x", "display_name": "X", "node": "x_employee"},
            "x",
        )
        with pytest.raises(EmployeeRegistryError, match="intent"):
            build_registry([spec])


# =================================================================
# 二、注册表 → API 响应: 排序与派生字段
# =================================================================


@pytest.fixture()
def client_and_auth(tmp_db_path, caplog):
    caplog.set_level(logging.WARNING)
    """起一个挂了 auth + tasks router 的子应用, 并拿到 admin 登录态。

    ⚠️ 沿用 tests/test_admin_api.py 的 fixture 模式 (子应用 + seed_initial_admin
       直接登录), **不自己改 SQLITE_PATH** —— conftest._isolate_sqlite 是全局
       守卫, 手改会 patch 到会被丢弃的旧模块实例上, 有写进生产库的风险。
    """
    from app.api import admin as admin_api
    from app.api import auth as auth_api
    from app.api import tasks as tasks_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(tasks_api.router)

    with TestClient(app) as client:
        pwd = admin_api.seed_initial_admin()
        assert pwd is not None, "seed_initial_admin 应返回初始密码"
        r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
        assert r.status_code == 200, r.text
        yield client, {"Authorization": f"Bearer {r.json()['access_token']}"}


class TestRosterResponse:
    def test_response_exposes_new_fields(self, client_and_auth):
        client, auth = client_and_auth
        r = client.get("/api/employees", headers=auth)
        assert r.status_code == 200, r.text
        employees = r.json()["employees"]
        assert employees, "名册不应为空"

        for e in employees:
            # 每个员工都必须有这 5 个键 (值可为空, 键不能缺 —— 前端按 key 存在与否分支)
            for key in ("avatar", "description", "capabilities", "status", "stats"):
                assert key in e, f"{e.get('employee_id')} 缺少字段 {key}"
            assert e["status"] in ("busy", "idle")
            # ⭐ 2026-10-30 批次 8-P: stats 的键集合多了 `window_days` ——
            #   「完成/失败」的统计窗口由后端随统计一起下发(前端不再自己写死「7 日」)。
            #   ⇒ 窗口值取自**真相源常量**, 不写死数字。
            from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

            assert set(e["stats"]) == {
                "active",
                "done_7d",
                "failed_7d",
                "window_days",
            }
            assert e["stats"]["window_days"] == EMPLOYEE_STATS_WINDOW_DAYS

    def test_avatar_never_empty_in_response(self, client_and_auth):
        """API 侧 avatar 为空时回落到 employee_id —— 前端据此保证一定有图。"""
        client, auth = client_and_auth
        employees = client.get("/api/employees", headers=auth).json()["employees"]
        for e in employees:
            assert e["avatar"], f"{e['employee_id']} 的 avatar 解析后为空"

    def test_mcp_servers_and_capabilities_stay_consistent(self, client_and_auth):
        """裸 id 列表必须等于 capabilities 里的 server_id —— 两处不能各说各话。"""
        client, auth = client_and_auth
        employees = client.get("/api/employees", headers=auth).json()["employees"]
        for e in employees:
            assert e["mcp_servers"] == [c["server_id"] for c in e["capabilities"]]

    def test_roster_order_is_sorted_and_stable(self, client_and_auth):
        """⭐ 排序必须是 employee_id 字典序, 不能是 pkgutil 的模块发现序。

        后果: 前端侧栏与名册卡都按这个顺序渲染, 不排序的话同一批员工
        在两处排列不一致, 用户会以为是两套数据。
        """
        client, auth = client_and_auth
        ids = [e["employee_id"] for e in client.get("/api/employees", headers=auth).json()["employees"]]
        assert ids == sorted(ids)
        # 连续两次请求顺序必须一致
        ids2 = [e["employee_id"] for e in client.get("/api/employees", headers=auth).json()["employees"]]
        assert ids == ids2

    def test_employee_without_server_reports_empty_capabilities(self, client_and_auth):
        """⭐⭐⭐ 2026-10-08 更新: 数字员工全员绑定 server 后,**没有**员工
        capabilities=[] —— 演示员工至少绑了 READ 档的 ops_server。

        这条断言**已失去原本的演示价值**(原本要守住"无 server 员工 =
        capabilities=[]"作为新人展示"仅共享知识库"的状态)。改成:
        - 验证 capabilities 数组的**形状** (必是 dict 列表, 含 server_id/name/risk)
        - 验证 mcp_servers 字段与 capabilities 一一对应(防止结构漂移)
        - 让 test_no_orphan_server_bindings 守住"全 BUILTIN_MCP_SERVERS 都有归宿"

        ⚠️ 改这条是为了反映新绑定事实, 不是放弃"真实能力边界"语义 ——
        ops/finance 等员工的"绑定 = 真实能力"语义由 no_orphan_server_bindings 测试覆盖。
        """
        client, auth = client_and_auth
        employees = {e["employee_id"]: e for e in client.get("/api/employees", headers=auth).json()["employees"]}
        # 至少一个员工存在
        assert employees
        # capabilities 形状与 mcp_servers 数组对齐
        for eid, emp in employees.items():
            assert len(emp["capabilities"]) == len(emp["mcp_servers"]), (
                f"{eid} 的 capabilities 与 mcp_servers 数量不一致; capability 视图与 server 真相表漂移"
            )
            for cap in emp["capabilities"]:
                assert {"server_id", "name", "risk"} <= set(cap.keys()), (
                    f"{eid} 的 capability 项缺少字段: {cap!r}"
                )
            # capability 里出现的 server_id 必出现在 mcp_servers 里
            for cap in emp["capabilities"]:
                assert cap["server_id"] in emp["mcp_servers"]

    def test_no_orphan_server_bindings(self, client_and_auth):
        """⭐ 没有任何 server 绑到一个"不存在"或拼错的 employee_id 上。

        ⚠️ 之前这里只断言 `mcp_servers == [c["server_id"] for c in capabilities]`,
           而后者是后端**用同一个表达式算出来的** —— 于是这条断言在自证,
           什么也证明不了。真正的风险是: 某 server 的 config.employee_id 拼错
           (hr_asistant), 它落进一个没有 spec 的键, 于是从每一张名册卡和审批
           下拉里**静默消失**, 而测试全绿。
           这里改从注册表侧断言: 内置 server 一个都不能丢。
        """
        from app.api.extensions import BUILTIN_MCP_SERVERS

        client, auth = client_and_auth
        employees = {e["employee_id"]: e for e in client.get("/api/employees", headers=auth).json()["employees"]}

        bound: set[str] = set()
        for e in employees.values():
            bound.update(e["mcp_servers"])

        for s in BUILTIN_MCP_SERVERS:
            target = s["employee_id"]
            assert target in employees, (
                f"{s['id']} 绑给了 '{target}', 但名册里没有这个员工 —— "
                "它会从每一张名册卡上静默消失"
            )
            assert s["id"] in employees[target]["mcp_servers"], (
                f"{s['id']} 声明绑定 {target}, 却没出现在他的能力列表里"
            )

    def test_idle_when_no_tasks(self, client_and_auth):
        client, auth = client_and_auth
        employees = client.get("/api/employees", headers=auth).json()["employees"]
        for e in employees:
            assert e["status"] == "idle"
            assert e["stats"]["active"] == 0

    def test_extensions_failure_degrades_to_empty_capabilities(self, client_and_auth, monkeypatch, caplog):
        """⭐ extensions 表不可用时**必须**降级成空能力 + warning, 而不是 500。

        理由: 能力视图是"锦上添花", 名册身份才是主功能。让它把整个名册
        拖挂, 等于"员工看不到自己叫什么"——比"看不到他会什么工具"严重得多。

        这条曾经没有测试覆盖, 于是那个 except 分支里的降级逻辑可以任意
        坏掉而没人知道(规格 §6.3 明确要求这一例)。

        ⚠️ 同时断言 **warning 被记下来了**: 降级是静默的, 没有日志就等于
           没有任何痕迹 —— 出了问题没人知道发生过。
        """
        import app.api.extensions as ext_mod

        def _boom():
            raise RuntimeError("扩展表炸了")

        monkeypatch.setattr(ext_mod, "list_enabled", _boom)

        client, auth = client_and_auth
        with caplog.at_level("WARNING", logger="app.api.tasks"):
            r = client.get("/api/employees", headers=auth)
        assert r.status_code == 200, "extensions 挂了不该让名册 500"
        employees = r.json()["employees"]
        assert employees, "名册本身仍要出得来"
        for e in employees:
            assert e["capabilities"] == [], f"{e['employee_id']} 降级后不该还有能力"
            assert e["mcp_servers"] == []
            # 身份字段不受影响 —— 这才是降级的意义
            assert e["employee_id"] and e["display_name"] and e["avatar"]
        assert any("能力视图" in r.message for r in caplog.records), (
            "降级没有留下任何日志痕迹 —— 出了问题将无人知晓"
        )

    def test_task_stats_failure_degrades_to_idle_and_warns(self, client_and_auth, monkeypatch, caplog):
        """⭐ 任务表不可用时忙闲降级成 idle + warning。

        ⚠️ 这条尤其重要: 之前 `test_idle_when_no_tasks` 无法区分
        "正确地算出 0" 和 "统计查询抛异常被吞了"。后者会让每个员工都显示
        空闲, 界面上完全看不出坏了。
        """
        import app.tasks.repo as repo_mod

        client, auth = client_and_auth

        def _boom(*a, **k):
            raise RuntimeError("任务表炸了")

        monkeypatch.setattr(repo_mod, "employee_task_stats", _boom)

        with caplog.at_level("WARNING", logger="app.api.tasks"):
            r = client.get("/api/employees", headers=auth)
        assert r.status_code == 200
        for e in r.json()["employees"]:
            assert e["status"] == "idle", f"{e['employee_id']} 统计挂了却不是 idle"
            # ⭐ 8-P: 降级兜底的形状也必须带 window_days(与 repo 下发的形状逐字一致)。
            assert e["stats"] == {
                "active": 0,
                "done_7d": 0,
                "failed_7d": 0,
                "window_days": repo_mod.EMPLOYEE_STATS_WINDOW_DAYS,
            }
        assert any("任务统计" in r.message for r in caplog.records), (
            "统计降级没有 warning —— 全员显示空闲而无人察觉"
        )


# =================================================================
# 三、忙闲推导: 三种情形
# =================================================================


class TestDerivedBusy:
    """busy = 存在非终态任务。终态集从 state_machine 取, 不另写一份。"""

    def test_busy_when_non_terminal_task_exists(self, client_and_auth):
        client, auth = client_and_auth
        r = client.post(
            "/api/tasks",
            headers=auth,
            json={"title": "探针任务", "employee_id": "it_support"},
        )
        assert r.status_code in (200, 201), r.text

        employees = {e["employee_id"]: e for e in client.get("/api/employees", headers=auth).json()["employees"]}
        assert employees["it_support"]["status"] == "busy"
        assert employees["it_support"]["stats"]["active"] == 1
        # 其他员工不受影响
        assert employees["ops"]["status"] == "idle"

    def test_terminal_task_does_not_make_busy(self, client_and_auth, tmp_path):
        """终态任务不算"在忙" —— 判据必须是状态机, 不是"有没有任务"。"""
        import sqlite3

        from app.config import settings

        r = client_and_auth[0].post(
            "/api/tasks",
            headers=client_and_auth[1],
            json={"title": "已完结", "employee_id": "it_support"},
        )
        task_id = r.json()["task_id"]
        conn = sqlite3.connect(settings.SQLITE_PATH)
        try:
            conn.execute("UPDATE tasks SET status='DONE' WHERE task_id=?", (task_id,))
            conn.commit()
        finally:
            conn.close()

        employees = {e["employee_id"]: e for e in client_and_auth[0].get("/api/employees", headers=client_and_auth[1]).json()["employees"]}
        assert employees["it_support"]["status"] == "idle"
        assert employees["it_support"]["stats"]["active"] == 0


# =================================================================
# 四、全新库: 名册必须自己保证表存在
# =================================================================


class TestFreshDatabaseRoster:
    """
    ⭐ 名册在**全新库**上必须自己保证任务表存在, 而不是靠"第一次建任务"顺带建好。

    事故 (2026-10-20 浏览器级回归第 6 轮实测): 名册端点 `/api/employees`
    是**读**接口, 它不建任何东西; 而任务表要等"第一次建任务"才被
    `ensure_schema()` 建出来。于是全新库上:

        employee_task_stats() → OperationalError: no such table: tasks
        → 调用方 except → 静默降级成"全员 idle"

    后果: ①每次名册轮询刷一条 warning(实测一次 E2E 刷了 **78** 条);
         ②"全员 idle"既可能是**算出来的**也可能是**崩出来的**, 界面上
         完全一样 —— 又一次"降级把故障伪装成正常"。
    """

    def test_roster_on_fresh_db_has_no_degradation_warning(self, client_and_auth, caplog):
        client, auth = client_and_auth
        with caplog.at_level(logging.WARNING, logger="app.api.tasks"):
            r = client.get("/api/employees", headers=auth)
        assert r.status_code == 200, r.text
        assert not [x for x in caplog.records if "汇总任务统计失败" in x.message], (
            "全新库上名册走了'抛异常→静默降级'这条路 —— 统计函数应当自己保证"
            "表存在, 于是'全员 idle'是**算出来的**而不是**崩出来的**"
        )
        for e in r.json()["employees"]:
            assert e["status"] == "idle"
            # ⭐ 8-P: 兜底形状带 window_days(与 repo 下发的形状逐字一致)。
            from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

            assert e["stats"] == {
                "active": 0,
                "done_7d": 0,
                "failed_7d": 0,
                "window_days": EMPLOYEE_STATS_WINDOW_DAYS,
            }

    def test_employee_task_stats_creates_its_own_schema(self, tmp_db_path):
        """repo 层直接调用也必须自建表 —— 调用方不该被要求先建表。

        先例: `queue.py` 的巡检入口带同一句注释
        ("独立可调用: 巡检常被调度器直接调, 不该要求调用方先建表")。
        """
        from app.tasks import repo

        out = repo.employee_task_stats()
        assert out == {}, f"空库应返回空统计, 实际 {out}"
