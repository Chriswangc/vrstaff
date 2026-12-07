"""
================================================================
test_e2e_migration_gate.py — 迁移闸门在**真实进程**里生效（切片 3 之后：清单已空）
================================================================

级别: E2E (marker=e2e)

⭐ 为什么进程内已有守卫（`tests/test_slice1_migration_gate.py`）还要这一份:
  进程内守卫用的是**最小 FastAPI 应用**（只挂需要的 router）⇒ 它守的是
  「路由类本身带闸门」。而这一份守的是**真实部署**里的三件事:
    ① 闸门在**完整 app**（全部 router 挂齐、中间件齐全）里也生效;
    ② 已恢复的端点**真的**不再 503（防回退：清单被误加回来 ⇒ 用户看到
      「功能升级中」，而功能其实好了 —— 这类谎报最难查）;
    ③ **普通对话不受影响** ⇒ 闸门没有把活着的功能一起关掉。

判据（唯一真相源在 `backend/app/api/migration.py`）:
  · 切片 3 之后**清单为空** ⇒ 没有任何端点该是 503
  · ⭐ 已恢复的前缀（切片 2：名册 / 办公室 / 员工身份对话；
    切片 3：任务执行 / 审批 / 任务身份对话）⇒ **不许再是 503**

⚠️ 闸门机制本身**暂留**（前端仍按 503 载荷进迁移态）；
   彻底摘除属切片 4 的清理范围 ⇒ 那时本文件要同步改写。
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]

#: ⭐ 切片 3 之后**没有**仍停用的前缀（清单为空 ⇒ 迁移期结束）。
DISABLED_PATHS: tuple[tuple[str, str], ...] = ()

#: ⭐ 已恢复的前缀 —— 真实进程里**不许再是 503**。
RESTORED_PATHS: tuple[str, ...] = (
    "/api/tasks",
    "/api/approvals",
    "/api/employees",
    "/api/office",
)

#: 已恢复前缀下**确实注册过**的子路径（方法 + 具体路径）。
#:
#: ⚠️ 只打**注册过的**路径 —— 闸门是路由级的, 未注册的路径在路由匹配
#:    阶段就 404/405 了（那是 HTTP 语义, 不是停用）。
#:    这几条与 `app/api/tasks.py` 的路由装饰器逐条对应。
REGISTERED_SUB_PATHS: tuple[tuple[str, str], ...] = (
    ("GET", "/api/tasks"),
    ("GET", "/api/tasks/queue"),
    ("GET", "/api/tasks/t-1"),
    ("GET", "/api/tasks/t-1/events"),
    ("GET", "/api/tasks/t-1/actions"),
    ("GET", "/api/approvals"),
    ("POST", "/api/approvals/999999999"),
    ("POST", "/api/tasks/t-1/run"),
    ("POST", "/api/tasks/hooks/scan"),
    ("POST", "/api/tasks/hooks/it_ticket"),
)


class TestRestoredPathsAreLive:
    """⭐ 已恢复的功能**不许再是 503**（真实进程，防回退）。"""

    @pytest.mark.parametrize("path", RESTORED_PATHS)
    def test_restored_path_is_not_503(self, admin_client, path):
        resp = admin_client.get(path)
        assert resp.status_code != 503, (
            f"{path} 已恢复，却又是 503（迁移载荷）⇒ 停用清单被误加回来了: {resp.text}"
        )

    @pytest.mark.parametrize("method,path", REGISTERED_SUB_PATHS)
    def test_registered_sub_path_is_not_503(self, admin_client, method, path):
        """⭐ 注册过的子路径也一样**不许再是 503**。"""
        resp = admin_client.request(method, path)
        assert resp.status_code != 503, (
            f"{method} {path} 已恢复，却又是 503 ⇒ 停用清单被误加回来了: {resp.text}"
        )

    def test_employee_chat_is_not_503(self, admin_client):
        """⭐ 员工身份对话已恢复（判据在请求体，不在路径）。"""
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "employee_id": "it_support"},
        )
        assert resp.status_code != 503, resp.text

    def test_task_chat_is_not_503(self, admin_client):
        """⭐ 任务身份对话随切片 3 恢复（判据在请求体）。"""
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "task_id": "some-task"},
        )
        assert resp.status_code != 503, resp.text


class TestEveryRegisteredRouteIsLive:
    """⭐⭐ 枚举守卫：**每一条已注册路由**都不得是 503。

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

    def _registered_routes(self, openapi: dict):
        """产出 (方法, 具体路径)。"""
        seen = []
        for path, item in sorted((openapi.get("paths") or {}).items()):
            concrete = path
            for placeholder, value in self._PATH_PARAMS:
                concrete = concrete.replace(placeholder, value)
            for method in sorted(item):
                if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    continue
                seen.append((method.upper(), concrete))
        return seen

    def test_no_registered_route_returns_503(self, e2e_server, admin_client):
        """清单为空 ⇒ **没有**任何路由该回 503（枚举全量注册路由）。"""
        import httpx

        schema = httpx.get(f"{e2e_server.base_url}/openapi.json", timeout=60)
        assert schema.status_code == 200, schema.text
        routes = self._registered_routes(schema.json())
        # ⭐ 先断言"枚举到了东西" —— 否则下面的循环空转, 守卫会**假绿**。
        assert len(routes) >= 20, routes
        offenders = []
        for method, path in routes:
            resp = admin_client.request(method, path)
            if resp.status_code == 503:
                offenders.append((method, path))
        assert offenders == [], (
            f"这些路由仍是 503 ⇒ 停用清单被误加回来了: {offenders}"
        )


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


class TestMigrationModuleIsEmpty:
    """⭐ 停用清单是**唯一真相源** —— 真实进程里它必须是空的。"""

    def test_disabled_paths_is_empty(self):
        from app.api.migration import DISABLED_PATHS, SLICE

        assert DISABLED_PATHS == (), DISABLED_PATHS
        assert SLICE == 3
