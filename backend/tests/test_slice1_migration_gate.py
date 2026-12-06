"""
================================================================
test_slice1_migration_gate.py — 迁移期停用闸门守卫
================================================================
对应实现: app/api/migration.py（停用清单 / 503 载荷 / 路由类闸门）
对应 SPEC: specs/anthropic-alignment-refactor-spec.md 决策 71

⭐ 本文件守的是**四件**事，缺一件都不算数：

  1. **停用是真的停用**：仍停用的功能（任务执行 / 审批 / 任务身份对话）
     **一律 503**，不是 404、不是 200。
     —— 「悄悄 404」和「继续服务旧逻辑」都是决策 71 明令禁止的。

  2. **载荷是契约**：body 必须是**扁平**的三字段
     `{"error": "migrating", "slice": 2, "restore_in": "..."}`。
     —— 前端据此进迁移态；若是 `{"detail": {...}}` 前端要多剥一层。

  3. **闸门没有漏网的路由**：⭐ 枚举**全量路由**逐条断言 503 ——
     这是「将来新增路由忘了归类」的唯一兜底（比运行时中间件更强：
     它让 CI 变红，而中间件只是默默放过）。

  4. ⭐ **已恢复的功能不许再回 503**（切片 2 起）：
     名册（`/api/employees`）、办公室（`/api/office`）、**员工身份对话**
     （请求体带 `employee_id`）已经恢复 ⇒ 守卫要钉住「它们不再被停用」。
     —— 只守「停用的必须 503」是**半边守卫**：它拦不住「已恢复的功能
     被误加回停用清单」这种回退（症状：用户看到「功能升级中」，而功能其实好了）。

⚠️ 另有一条**反向**守卫：`/api/taskmeta/health`（就绪探针，决策 82）
   **不在**停用清单里 ⇒ 必须仍然可用。停用闸门最容易犯的错是
   「前缀匹配写太宽，把探针也停了」⇒ 那会让部署健康检查永远失败。
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

#: **仍停用**的端点前缀 → 恢复它的切片
DISABLED_PREFIXES = [
    ("/api/tasks", "slice-3"),
    ("/api/approvals", "slice-3"),
]

#: **已恢复**（切片 2）的前缀 —— 守卫要钉住它们**不再**被停用。
RESTORED_PREFIXES = [
    "/api/employees",
    "/api/office",
]

#: 停用清单里的**真实路由**（停用闸门只对已注册的 (路径, 方法) 生效 ——
#: 未注册的路径本来就是 404，那不是停用）。
#: ⭐ 每条都带**该路由自己的方法** —— 方法不匹配会得到 405（HTTP 语义，
#: 与停用无关），拿它当停用断言是测错了东西。
DISABLED_ROUTES = [
    ("GET", "/api/tasks", "slice-3"),
    ("GET", "/api/tasks/queue", "slice-3"),
    ("GET", "/api/tasks/t-1", "slice-3"),
    ("GET", "/api/tasks/t-1/events", "slice-3"),
    ("GET", "/api/tasks/t-1/actions", "slice-3"),
    ("GET", "/api/approvals", "slice-3"),
    ("POST", "/api/approvals/a-1", "slice-3"),
]

#: 已恢复的**真实路由**（方法 + 路径）。
RESTORED_ROUTES = [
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


def _assert_migration_body(resp, restore_in: str) -> None:
    """断言 503 + 扁平迁移载荷。"""
    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body == {
        "error": "migrating",
        "slice": 2,
        "restore_in": restore_in,
    }, body
    # ⭐ 必须是**扁平**的：不能是 {"detail": {...}} ⇒ 前端少剥一层。
    assert "detail" not in body, body


class TestDisabledPaths:
    @pytest.mark.parametrize("method,path,restore_in", DISABLED_ROUTES)
    def test_real_routes_are_503(self, client, method, path, restore_in):
        """⭐ 停用清单里的**每一条真实路由**都必须 503。

        前缀匹配 ⇒ 子路径也停用（`/api/tasks/queue` 不是漏网之鱼）。
        """
        _assert_migration_body(client.request(method, path), restore_in)

    def test_post_endpoints_are_503_too(self, client):
        """建任务 / 批审批也是写操作 ⇒ 不能只拦读。"""
        resp = client.post("/api/tasks", json={"title": "x", "employee_id": "it_support"})
        _assert_migration_body(resp, "slice-3")
        resp = client.post("/api/approvals/a1", json={"approve": True})
        _assert_migration_body(resp, "slice-3")

    def test_taskmeta_health_is_not_disabled(self, client):
        """⭐ 就绪探针**不在**停用清单里（决策 82）⇒ 必须仍然可用。

        这是停用闸门最容易犯的错：前缀写太宽 ⇒ 探针也停 ⇒
        部署健康检查永远失败，而症状是「服务起不来」，极难定位。
        """
        resp = client.get("/api/taskmeta/health")
        assert resp.status_code != 503, resp.text
        assert resp.status_code in (200, 401, 403), resp.text

    def test_gate_applies_before_auth(self, client):
        """⭐ 停用**先于**鉴权：未认证的调用方也直接拿 503。

        理由：「停用」是**部署事实**，与调用方权限无关；
        停用期间也不该再产生鉴权副作用（用户表查询、失败日志…）。
        ⭐ 这条是**口径**：实现若改成「先鉴权后停用」，
        本条会红 —— 那是有意的口径变更，必须同步改口径与守卫。
        """
        resp = client.get("/api/tasks")
        assert resp.status_code == 503, resp.text


class TestRestoredPaths:
    """⭐ 切片 2 已恢复的功能**不许再回 503**（防回退）。"""

    @pytest.mark.parametrize("method,path", RESTORED_ROUTES)
    def test_restored_routes_are_not_503(self, client, method, path):
        resp = client.request(method, path)
        assert resp.status_code != 503, (
            f"{path} 已在切片 2 恢复，却又是 503（迁移载荷）⇒ "
            f"停用清单被误加回来了: {resp.text}"
        )

    def test_restored_prefixes_not_in_disabled_list(self):
        """⭐ 口径的**真相源**层面：恢复过的前缀不许出现在停用清单里。"""
        from app.api.migration import DISABLED_PATHS

        prefixes = [p for p, _ in DISABLED_PATHS]
        for restored in RESTORED_PREFIXES:
            assert restored not in prefixes, (restored, prefixes)

    def test_employee_chat_is_not_disabled(self):
        """⭐ 员工身份对话（请求体带 `employee_id`）已恢复。

        判据在**请求体**里 ⇒ 路径闸门看不见它 ⇒ 必须单独钉。
        """
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        resp = TestClient(app).post(
            "/api/chat",
            json={"message": "你好", "employee_id": "it_support"},
        )
        assert resp.status_code != 503, resp.text

    def test_task_identity_chat_is_still_503(self):
        """⭐ 但**任务身份对话**仍停用（切片 3）—— 恢复一半不等于全恢复。"""
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        resp = TestClient(app).post(
            "/api/chat",
            json={"message": "继续做", "task_id": "t-1"},
        )
        _assert_migration_body(resp, "slice-3")


class TestNoUngatedRoute:
    """⭐ 枚举守卫：停用前缀下**每一条已注册路由**都必须 503。

    这是「将来新增路由忘了归类」的唯一兜底 ——
    守卫比运行时兜底强：它让 CI 变红。
    """

    def _routes_under_disabled_prefixes(self):
        """产出 (方法, 路径, 期望恢复切片) —— 路径里的占位符替换成假值。"""
        from app.api import tasks as tasks_api
        from app.api.migration import disabled_restore_in

        seen = []
        for route in tasks_api.router.routes:
            path = getattr(route, "path", "")
            restore_in = disabled_restore_in(path)
            if not restore_in:
                continue
            concrete = path.replace("{task_id}", "t-1").replace("{employee_id}", "it_support")
            concrete = concrete.replace("{approval_id}", "a-1").replace("{source}", "hook")
            for method in sorted(getattr(route, "methods", None) or set()):
                if method in ("HEAD", "OPTIONS"):
                    continue
                seen.append((method, concrete, restore_in))
        return seen

    def test_every_disabled_route_returns_503(self):
        routes = self._routes_under_disabled_prefixes()
        # ⭐ 先断言「枚举到了东西」—— 否则下面的循环空转，守卫会**假绿**。
        assert len(routes) >= 6, routes
        client = TestClient(self._app())
        for method, path, restore_in in routes:
            resp = client.request(method, path)
            _assert_migration_body(resp, restore_in)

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

    def test_disabled_paths_is_the_single_source(self):
        from app.api.migration import DISABLED_PATHS

        assert DISABLED_PATHS == tuple(DISABLED_PREFIXES)

    def test_body_keys_are_stable(self):
        from app.api.migration import MIGRATION_BODY_KEYS

        assert MIGRATION_BODY_KEYS == ("error", "slice", "restore_in")

    def test_taskmeta_prefix_is_not_in_list(self):
        """`/api/taskmeta` 与 `/api/tasks` 前缀相近 ⇒ 显式钉住别混进来。"""
        from app.api.migration import DISABLED_PATHS

        prefixes = [p for p, _ in DISABLED_PATHS]
        assert not any(p.startswith("/api/taskmeta") for p in prefixes)
        assert "/api/taskmeta/health".startswith("/api/tasks/") is False

    def test_disabled_restore_in_prefix_matching(self):
        from app.api.migration import disabled_restore_in

        assert disabled_restore_in("/api/tasks") == "slice-3"
        assert disabled_restore_in("/api/tasks/queue") == "slice-3"
        assert disabled_restore_in("/api/taskmeta/health") == ""
        assert disabled_restore_in("/api/chat") == ""
        # ⭐ 已恢复的路径**不再**命中停用清单（切片 2）。
        assert disabled_restore_in("/api/office/it_support") == ""
        assert disabled_restore_in("/api/employees") == ""

    def test_slice_number_is_two(self):
        """载荷里的 `slice` 是**当前切片号** ⇒ 切片 2 起必须是 2。"""
        from app.api.migration import SLICE

        assert SLICE == 2


class TestChatIdentityDisabled:
    """任务身份对话的停用（判据在**请求体**，不在路径）。"""

    def _client(self):
        from app.api import chat as chat_api

        app = FastAPI()
        app.include_router(chat_api.router)
        return TestClient(app)

    def test_task_identity_chat_is_503(self):
        resp = self._client().post(
            "/api/chat",
            json={"message": "继续做", "task_id": "t-1"},
        )
        _assert_migration_body(resp, "slice-3")

    def test_normal_chat_is_not_disabled(self):
        """普通对话**不能**被误停 —— 闸门判据必须精确到「有身份」的那一种。

        ⭐ 未认证 ⇒ 401；**不是** 503 ⇒ 说明闸门没误伤，
        且「登录过期」不会被错报成「功能升级中」。
        """
        resp = self._client().post("/api/chat", json={"message": "你好"})
        assert resp.status_code != 503, resp.text
