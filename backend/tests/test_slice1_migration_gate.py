"""
================================================================
test_slice1_migration_gate.py — 迁移期停用闸门守卫（切片 3 之后：清单已空）
================================================================
对应实现: app/api/migration.py（停用清单 / 503 载荷 / 路由类闸门）
对应 SPEC: specs/anthropic-alignment-refactor-spec.md 决策 71

⭐ 切片 3 之后，**清单已空** —— 迁移期结束：
  · 名册 / 办公室 / 员工身份对话（切片 2 恢复）
  · 任务执行 / 审批 / 任务身份对话（切片 3 恢复）

⭐ 本文件现在守的是**两件**事：
  1. **清单真的是空的**：没有任何功能还处于停用状态
     （停用是**部署事实** ⇒ 它有且只有一个真相源：`DISABLED_PATHS`）。
  2. ⭐ **已恢复的端点不许再回 503**（防回退）：
     只守「清单是空的」是**半边守卫** —— 它拦不住「已恢复的功能被误加回
     停用清单」这种回退（症状：用户看到「功能升级中」，而功能其实好了）。

⚠️ 闸门机制本身**暂留**（前端仍按 503 载荷进迁移态）；
   彻底摘除属切片 4 的清理范围 ⇒ 那时本文件要同步改写。
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

#: ⭐ 切片 3 之后**没有**仍停用的前缀（清单为空）。
DISABLED_PREFIXES: list[tuple[str, str]] = []

#: **已恢复**的前缀 —— 守卫要钉住它们**不再**被停用。
RESTORED_PREFIXES = [
    "/api/tasks",
    "/api/approvals",
    "/api/employees",
    "/api/office",
]

#: 已恢复的**真实路由**（方法 + 路径）。
#: ⭐ 每条都带**该路由自己的方法** —— 方法不匹配会得到 405（HTTP 语义，
#: 与停用无关），拿它当停用断言是测错了东西。
RESTORED_ROUTES = [
    ("GET", "/api/tasks"),
    ("GET", "/api/tasks/queue"),
    ("GET", "/api/tasks/t-1"),
    ("GET", "/api/tasks/t-1/events"),
    ("GET", "/api/tasks/t-1/actions"),
    ("GET", "/api/approvals"),
    ("GET", "/api/employees"),
    ("GET", "/api/office"),
    ("GET", "/api/office/it_support"),
]


@pytest.fixture
def client():
    """⭐ **最小** FastAPI 应用：只挂 tasks router。

    刻意不用 app.main 的完整应用 —— 只有最小应用能证明
    「闸门长在路由上」（app 级中间件在最小应用里不生效）。
    """
    from app.api import tasks as tasks_api

    app = FastAPI()
    app.include_router(tasks_api.router)
    return TestClient(app)


class TestDisabledPaths:
    def test_the_disabled_list_is_empty(self):
        """⭐ 切片 3 之后清单**为空** —— 迁移期结束。

        ⚠️ 这条**必须**钉住：清单是停用的**唯一真相源**，
          往里加一行就是「停用一个功能」⇒ 还要记得给那个 router
          换 `route_class=SliceDisabledRoute`（只改清单 ⇒ 停用静默失效）。
        """
        from app.api.migration import DISABLED_PATHS

        assert DISABLED_PATHS == tuple(DISABLED_PREFIXES), (
            f"停用清单应为空（切片 3 已全部恢复），实际: {DISABLED_PATHS}"
        )

    def test_nothing_matches_the_disabled_prefix_matcher(self):
        """停用前缀匹配器对**任何**路径都返回空（清单空 ⇒ 匹配器空转）。"""
        from app.api.migration import disabled_restore_in

        for path in ("/api/tasks", "/api/tasks/queue", "/api/approvals", "/api/office"):
            assert disabled_restore_in(path) == "", path

    def test_taskmeta_health_is_not_disabled(self, client):
        """⭐ 就绪探针**不在**停用清单里（决策 82）⇒ 必须仍然可用。

        这是停用闸门最容易犯的错：前缀写太宽 ⇒ 探针也停 ⇒
        部署健康检查永远失败，而症状是「服务起不来」，极难定位。
        """
        resp = client.get("/api/taskmeta/health")
        assert resp.status_code != 503, resp.text
        assert resp.status_code in (200, 401, 403), resp.text


class TestRestoredPaths:
    """⭐ 已恢复的功能**不许再回 503**（防回退）。"""

    @pytest.mark.parametrize("method,path", RESTORED_ROUTES)
    def test_restored_routes_are_not_503(self, client, method, path):
        resp = client.request(method, path)
        assert resp.status_code != 503, (
            f"{path} 已恢复，却又是 503（迁移载荷）⇒ 停用清单被误加回来了: {resp.text}"
        )

    def test_restored_prefixes_not_in_disabled_list(self):
        """⭐ 口径的**真相源**层面：恢复过的前缀不许出现在停用清单里。"""
        from app.api.migration import DISABLED_PATHS

        prefixes = [p for p, _ in DISABLED_PATHS]
        for restored in RESTORED_PREFIXES:
            assert restored not in prefixes, (restored, prefixes)

    def test_employee_chat_is_not_disabled(self):
        """⭐ 员工身份对话（请求体带 `employee_id`）已恢复（切片 2）。"""
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        resp = TestClient(app).post(
            "/api/chat",
            json={"message": "你好", "employee_id": "it_support"},
        )
        assert resp.status_code != 503, resp.text

    def test_task_identity_chat_is_not_disabled(self):
        """⭐ 任务身份对话（请求体带 `task_id`）随切片 3 恢复。

        判据在**请求体**里 ⇒ 路径闸门看不见它 ⇒ 必须单独钉。
        """
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        resp = TestClient(app).post(
            "/api/chat",
            json={"message": "继续做", "task_id": "t-1"},
        )
        assert resp.status_code != 503, resp.text


class TestNoUngatedRoute:
    """⭐ 枚举守卫：tasks router 的**每一条**已注册路由都不得再 503。

    这是「将来有人把某个端点误加回停用清单」的唯一兜底 ——
    守卫比运行时兜底强：它让 CI 变红。
    """

    def _routes(self):
        """产出 (方法, 路径) —— 路径里的占位符替换成假值。"""
        from app.api import tasks as tasks_api

        seen = []
        for route in tasks_api.router.routes:
            path = getattr(route, "path", "")
            concrete = path.replace("{task_id}", "t-1").replace("{employee_id}", "it_support")
            concrete = concrete.replace("{approval_id}", "a-1").replace("{source}", "hook")
            for method in sorted(getattr(route, "methods", None) or set()):
                if method in ("HEAD", "OPTIONS"):
                    continue
                seen.append((method, concrete))
        return seen

    def test_every_task_route_is_reachable(self):
        routes = self._routes()
        # ⭐ 先断言「枚举到了东西」—— 否则下面的循环空转，守卫会**假绿**。
        assert len(routes) >= 8, routes
        client = TestClient(self._app())
        for method, path in routes:
            resp = client.request(method, path)
            assert resp.status_code != 503, (
                f"{method} {path} 又被 503 了 ⇒ 停用清单被误加回来: {resp.text}"
            )

    def test_no_other_router_registers_disabled_prefixes(self):
        """⭐ 完整应用里，停用前缀下**不许有第二个 router** 的路由。

        第二个 router 的路由**不会**带 `SliceDisabledRoute` ⇒ 不会被闸门拦住
        ⇒ 「停用」在生产里失效、在测试里却是好的。
        ⇒ 这条守卫钉住「停用的功能只由一个 router 提供」。
        """
        from app.api.migration import disabled_restore_in
        from app.main import app

        offenders = []
        for route in app.routes:
            path = getattr(route, "path", "")
            if not disabled_restore_in(path):
                continue
            # tasks router 本身是合法的；其余来源一律是漏网。
            if route.__class__.__name__ == "SliceDisabledRoute":
                continue
            offenders.append(path)
        assert offenders == [], offenders

    def _app(self):
        from app.api import tasks as tasks_api

        app = FastAPI()
        app.include_router(tasks_api.router)
        return app


class TestMigrationModule:
    """停用清单与载荷的唯一真相源。"""

    def test_body_keys_are_stable(self):
        """⭐ 载荷的**字段顺序**是契约（前端按这个顺序断言）。"""
        from app.api.migration import MIGRATION_BODY_KEYS

        assert MIGRATION_BODY_KEYS == ("error", "slice", "restore_in")

    def test_migration_body_is_flat(self):
        """⭐ 载荷必须是**扁平**的三字段（前端少剥一层）。

        ⚠️ 闸门机制暂留（切片 4 才摘）⇒ 载荷形状仍是契约 ⇒ 这里守住它。
        """
        from app.api.migration import migration_body

        body = migration_body("slice-4")
        assert body == {"error": "migrating", "slice": 3, "restore_in": "slice-4"}, body
        assert "detail" not in body, body

    def test_taskmeta_prefix_is_not_in_list(self):
        """`/api/taskmeta` 与 `/api/tasks` 前缀相近 ⇒ 显式钉住别混进来。"""
        from app.api.migration import DISABLED_PATHS

        prefixes = [p for p, _ in DISABLED_PATHS]
        assert not any(p.startswith("/api/taskmeta") for p in prefixes)
        assert "/api/taskmeta/health".startswith("/api/tasks/") is False

    def test_slice_number_is_three(self):
        """载荷里的 `slice` 是**当前切片号** ⇒ 切片 3 起必须是 3。"""
        from app.api.migration import SLICE

        assert SLICE == 3


class TestChatIdentityDisabled:
    """任务身份对话的停用（判据在**请求体**，不在路径）。"""

    def _client(self):
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        return TestClient(app)

    def test_task_identity_chat_is_not_503(self):
        resp = self._client().post(
            "/api/chat",
            json={"message": "继续做", "task_id": "t-1"},
        )
        assert resp.status_code != 503, resp.text

    def test_normal_chat_is_not_disabled(self):
        """普通对话**不能**被误停 —— 闸门判据必须精确到「有身份」的那一种。

        ⭐ 未认证 ⇒ 401；**不是** 503 ⇒ 说明闸门没误伤，
        且「登录过期」不会被错报成「功能升级中」。
        """
        resp = self._client().post("/api/chat", json={"message": "你好"})
        assert resp.status_code != 503, resp.text
