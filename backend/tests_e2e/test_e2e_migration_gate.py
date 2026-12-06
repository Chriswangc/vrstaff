"""
================================================================
test_e2e_migration_gate.py — 迁移闸门在**真实进程**里生效
================================================================

级别: E2E (marker=e2e)

⭐ 为什么进程内已有守卫（`tests/test_slice1_migration_gate.py`）还要这一份:
  进程内守卫用的是**最小 FastAPI 应用**（只挂需要的 router）⇒ 它守的是
  「路由类本身带闸门」。而这一份守的是**真实部署**里的三件事:
    ① 闸门在**完整 app**（全部 router 挂齐、中间件齐全）里也生效;
    ② 闸门**先于鉴权** ⇒ 停用的端点不因「权限不足」报错（那会把
       「功能升级中」错报成「你没权限」⇒ 前端进不了迁移态);
    ③ **普通对话不受影响** ⇒ 闸门没有把活着的功能一起关掉。

判据（唯一真相源在 `backend/app/api/migration.py`）:
  · 被停用的前缀 ⇒ 503 + 扁平载荷 {"error":"migrating","slice":2,"restore_in":...}
  · 未被停用的前缀 ⇒ 不许是 503
  · ⭐ **已恢复**的前缀（切片 2：名册 / 办公室 / 员工身份对话）⇒ **不许再是 503**

⭐⭐ 「子路径也停用」这条断言为什么被改写（2026-12-06）
------------------------------------------------------------
闸门长在**路由类**（`SliceDisabledRoute`）上 ⇒ 它只对**已注册的
(路径, 方法)** 生效（见 migration.py 第 112-119 行: 方法不匹配仍是 405,
那是 HTTP 语义, 与停用无关）。

⇒ 原用例打的 `/api/{prefix}/some-sub-path` 是**根本没注册**的路径 ⇒
Starlette 在**路由匹配阶段**就返回 404 / 405, **根本走不到闸门** ——
这不是闸门的洞, 是探针选错了路径。

实测（2026-12-06, 真实进程）:
  GET  /api/employees/some-sub-path   → 404（没有 /api/employees/{id} 这条路由）
  GET  /api/approvals/some-sub-path   → 405（/api/approvals/{id} 只注册了 POST）
  GET  /api/tasks/some-sub-path       → 503（命中 /api/tasks/{task_id}）
  GET  /api/office/some-sub-path      → 503（命中 /api/office/{employee_id}）

⇒ 改写后的本文件守的是**更强**的东西:
  · 「真实注册的子路径也停用」⇒ 打在**确实注册过**的子路径上;
  · ⭐「**每一个**真实注册的停用端点都被停了」⇒ 枚举
    `app.api.tasks.router.routes` 下所有命中停用前缀的路由,
    逐条在真实进程里断言 503 + 迁移载荷。
    这比"一个虚构路径返回 503"强得多: 它守的是「将来新增路由忘了归类」
    这个唯一真实的漏网风险。
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]

#: **仍停用**的端点前缀 → 恢复它的切片（与 backend/app/api/migration.py 同口径）
#:
#: ⭐ 切片 2 已恢复：名册（`/api/employees`）、办公室（`/api/office`）、
#:   **员工身份对话**（请求体带 `employee_id`）。
DISABLED_PATHS: tuple[tuple[str, str], ...] = (
    ("/api/tasks", "slice-3"),
    ("/api/approvals", "slice-3"),
)

#: ⭐ 已恢复（切片 2）的前缀 —— 真实进程里**不许再是 503**。
RESTORED_PATHS: tuple[str, ...] = (
    "/api/employees",
    "/api/office",
)

#: 停用前缀下**确实注册过**的子路径（方法 + 具体路径 + 恢复切片）。
#:
#: ⚠️ 只能打**注册过的**路径 —— 闸门是路由级的, 未注册的路径在路由匹配
#:    阶段就 404/405 了, 拿不到 503（那是 HTTP 语义, 不是停用）。
#:    这几条与 `app/api/tasks.py` 的路由装饰器逐条对应。
REGISTERED_SUB_PATHS: tuple[tuple[str, str, str], ...] = (
    ("GET", "/api/tasks/queue", "slice-3"),
    ("GET", "/api/tasks/t-1", "slice-3"),
    ("GET", "/api/tasks/t-1/events", "slice-3"),
    ("GET", "/api/tasks/t-1/actions", "slice-3"),
    ("POST", "/api/tasks/t-1/run", "slice-3"),
    ("POST", "/api/tasks/hooks/scan", "slice-3"),
    ("POST", "/api/tasks/hooks/it_ticket", "slice-3"),
    ("POST", "/api/approvals/999999999", "slice-3"),
)


def _assert_migration_body(resp, restore_in: str) -> None:
    """断言 503 + 扁平迁移载荷（与进程内守卫同口径）。"""
    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body == {
        "error": "migrating",
        "slice": 2,
        "restore_in": restore_in,
    }, body
    # ⭐ 必须是**扁平**的: 不能是 {"detail": {...}} ⇒ 前端少剥一层。
    assert "detail" not in body, body


class TestRestoredPathsAreLive:
    """⭐ 切片 2 已恢复的功能**不许再是 503**（真实进程，防回退）。"""

    @pytest.mark.parametrize("path", RESTORED_PATHS)
    def test_restored_path_is_not_503(self, admin_client, path):
        resp = admin_client.get(path)
        assert resp.status_code != 503, (
            f"{path} 已在切片 2 恢复，却又是 503（迁移载荷）⇒ 停用清单被误加回来了: {resp.text}"
        )

    def test_employee_chat_is_not_503(self, admin_client):
        """⭐ 员工身份对话已恢复（判据在请求体，不在路径）。"""
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "employee_id": "it_support"},
        )
        assert resp.status_code != 503, resp.text


class TestDisabledPathsReturn503:
    """被停用的端点一律 503 + 迁移载荷。"""

    @pytest.mark.parametrize("path,restore_in", DISABLED_PATHS)
    def test_path_is_503_with_migration_payload(self, admin_client, path, restore_in):
        resp = admin_client.get(path)
        assert resp.status_code == 503, (
            f"{path} 仍是停用功能 ⇒ 必须 503（决策 71），实际 {resp.status_code}"
        )
        body = resp.json()
        assert body == {"error": "migrating", "slice": 2, "restore_in": restore_in}, body

    @pytest.mark.parametrize("method,path,restore_in", REGISTERED_SUB_PATHS)
    def test_registered_sub_path_is_also_503(self, admin_client, method, path, restore_in):
        """⭐ 前缀匹配 ⇒ **注册过的**子路径也停用。

        ⚠️ 只打**确实注册过**的 (路径, 方法): 未注册的路径在路由匹配阶段
        就 404/405 了, 走不到闸门 —— 拿它当停用断言是测错了东西
        （实测记录见模块头）。
        """
        resp = admin_client.request(method, path)
        _assert_migration_body(resp, restore_in)


class TestEveryRegisteredDisabledRouteIs503:
    """⭐⭐ 枚举守卫: 停用前缀下**每一条已注册路由**都必须 503。

    这是「将来新增路由忘了归类」的唯一兜底 —— 守卫比运行时兜底更强:
    它让 CI 变红, 而运行时只是默默放过。

    ⭐ 枚举源是**被测进程自己的 OpenAPI schema**（`GET /openapi.json`），
      不是测试进程 import 路由表:
      · E2E 的规矩是「测试进程与被测进程零共享状态」（见 conftest 模块头）
        ⇒ 测试进程 import `app.*` 会把**另一个**进程的路由表带进来,
          那不是"真实部署里注册了什么"的真相;
      · OpenAPI schema 是**被测进程**自己吐出来的路由表 ⇒ 逐条打过去
        才是真的在问"这个部署里注册了什么"。
    """

    #: OpenAPI 路径模板里的占位符 → 具体值（与进程内守卫同一套替换）
    _PATH_PARAMS = (
        ("{task_id}", "t-1"),
        ("{employee_id}", "it_support"),
        ("{approval_id}", "999999999"),
        ("{source}", "it_ticket"),
    )

    def _registered_disabled_routes(self, openapi: dict):
        """产出 (方法, 具体路径, 期望恢复切片)。"""
        seen = []
        for path, item in sorted((openapi.get("paths") or {}).items()):
            restore_in = ""
            for prefix, candidate in DISABLED_PATHS:
                if path == prefix or path.startswith(prefix + "/"):
                    restore_in = candidate
                    break
            if not restore_in:
                continue
            concrete = path
            for placeholder, value in self._PATH_PARAMS:
                concrete = concrete.replace(placeholder, value)
            for method in sorted(item):
                if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    continue
                seen.append((method.upper(), concrete, restore_in))
        return seen

    def test_every_registered_disabled_route_returns_503(self, e2e_server, admin_client):
        import httpx

        schema = httpx.get(f"{e2e_server.base_url}/openapi.json", timeout=60)
        assert schema.status_code == 200, schema.text
        routes = self._registered_disabled_routes(schema.json())
        # ⭐ 先断言"枚举到了东西" —— 否则下面的循环空转, 守卫会**假绿**。
        assert len(routes) >= 8, routes
        for method, path, restore_in in routes:
            resp = admin_client.request(method, path)
            _assert_migration_body(resp, restore_in)


class TestDisabledPathsIgnoreRole:
    """⭐ 停用端点对**任何**权限的用户一律 503（决策 71 的直接后果）。

    「停用」是**部署事实**, 与调用方权限无关 ⇒ 哪怕是 admin 也拿 503,
    而不是"admin 能用"或 403。这条在真实进程里钉住, 防止将来把闸门
    改成"先鉴权后停用"（那会让 admin 以为功能还在）。
    """

    @pytest.mark.parametrize("path,restore_in", DISABLED_PATHS)
    def test_admin_gets_503_not_403(self, admin_client, path, restore_in):
        resp = admin_client.get(path)
        _assert_migration_body(resp, restore_in)

    def test_non_admin_roles_also_get_503(self, make_user, admin_client):
        viewer, _info = make_user("role_viewer")
        editor, _info = make_user("role_editor")
        for client in (viewer, editor, admin_client):
            resp = client.get("/api/tasks")
            _assert_migration_body(resp, "slice-3")


class TestLivePathsKeepWorking:
    """⭐ 闸门不许把活着的功能一起关掉（迁移期一刀切 ≠ 全站一刀切）。"""

    def test_health_is_not_503(self, admin_client):
        resp = admin_client.get("/api/health")
        assert resp.status_code != 503, "就绪探针被闸门误伤"

    def test_documents_is_not_503(self, admin_client):
        resp = admin_client.get("/api/documents")
        assert resp.status_code != 503, "文档接口被闸门误伤"

    def test_admin_users_is_not_503(self, admin_client):
        """⭐ 受保护的管理端点（RBAC 的活消费者）也不许被闸门误伤。"""
        resp = admin_client.get("/api/admin/users")
        assert resp.status_code != 503, "管理端点被闸门误伤"

    def test_plain_chat_is_not_503(self, admin_client):
        """普通对话（不带 employee_id / task_id）照常服务。"""
        resp = admin_client.post(
            "/api/chat",
            json={"message": "支付网关有哪些核心功能？", "conversation_id": "e2e-migration-1"},
        )
        assert resp.status_code != 503, (
            f"普通对话被闸门误伤（闸门只该管带身份的对话）: {resp.status_code}"
        )


class TestIdentityChatGate:
    """带 employee_id / task_id 的对话走**请求体**闸门（路径闸门看不见它）。"""

    def test_task_chat_is_503(self, admin_client):
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "task_id": "some-task"},
        )
        assert resp.status_code == 503, resp.text
        assert resp.json()["restore_in"] == "slice-3"
