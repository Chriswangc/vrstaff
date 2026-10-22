"""
================================================================
test_e2e_health_auth.py — 健康降级 + 认证/RBAC 端到端
================================================================

级别: E2E (marker=e2e, 无 LLM 依赖)
对应 SPEC: AGENTS.md「认证在 app/auth/」「RBAC 权限位 (task:read/create,
          action:approve 仅 admin, action:execute admin+editor)」

设计思路:
1. 健康检查断言"降级可观测"而非"必须健康" —— E2E 环境没有 Neo4j/Milvus,
   /api/health 应报 503 + degraded (约定 #14: 降级不崩, 但必须吭声;
   2026-10-22 批次 7-G 起, 降级由 200 改为 **503**, body 结构不变)。
   若本机 Docker 恰好在跑, healthy(200) 也是合法结局, 不硬编码。
2. 认证链路走真实 HTTP: 错误密码 401 → 正确登录拿双 token → refresh
   换新 access token → 无 token 访问受保护端点 401。JWT 签发/校验、
   lifespan 的 seed_initial_admin 全部真实在环。
3. RBAC 断言"权限位隔离" —— viewer 不能建任务、editor 不能审批
   (审批权与执行权分离, AGENTS.md §C)。权限检查在业务逻辑之前
   (FastAPI Depends), 所以对不存在的审批 id 也是 403 而非 404 ——
   这个顺序本身就是被断言的行为。

运行方式: cd backend && pytest tests_e2e/test_e2e_health_auth.py -v
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]


# ------------------------------------------------------------
# 健康与降级
# ------------------------------------------------------------


class TestHealth:
    def test_health_returns_structured_report(self, admin_client):
        """200/503 + 结构化组件报告; 无外部服务时 degraded 而非 5xx 空壳。

        ⭐ 2026-10-22 (批次 7-G, E-9): 依赖降级时 /api/health 回 **503**
        (不是 200)。约定 #14「降级不崩, 但必须吭声」仍然成立 ——
        body 结构不变、组件字段照常给出; 改的是**状态码**:
        200 = 能用, 503 = 活着但依赖不全。
        本机 Docker 恰好在跑时 healthy 也是合法结局, 不硬编码。
        """
        resp = admin_client.get("/api/health")
        assert resp.status_code in (200, 503), resp.text
        body = resp.json()
        # 组件字段齐全 —— "哪一路挂了"必须可读
        for key in ("status", "neo4j", "milvus", "llm"):
            assert key in body, f"健康报告缺字段 {key}: {body}"
        # E2E 环境无 Docker: 若 neo4j/milvus 探测失败, 整体必须报
        # degraded (降级可观测), 绝不允许装健康
        assert body["status"] in {"healthy", "degraded"}, body
        # ⭐ 状态码与 body 必须**一致** —— 两者打架就是"谎报"的另一种形态
        expected = 200 if body["status"] == "healthy" else 503
        assert resp.status_code == expected, (
            f"status={body['status']} 但状态码是 {resp.status_code} —— "
            f"健康端点在撒谎: {body}"
        )

    def test_health_live_is_always_200(self, admin_client):
        """⭐ 存活探针与就绪探针分开: 依赖全挂时 live 仍 200。

        为什么: 存活探针若用"能用"来判, 依赖一降级容器就被标 unhealthy
        ⇒ 触发无谓的重建/重启风暴(而依赖降级通常不是容器自己的错)。
        """
        resp = admin_client.get("/api/health/live")
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "alive"

    def test_health_reports_storage_degradation(self, admin_client):
        """内部一致性: 任一存储组件异常时, 整体必须报 degraded。

        防的是反向回归: 服务"假装健康"。E2E 无法控制本机 Docker 是否
        在跑 (Neo4j/Milvus 可能真的可达), 所以不硬编码降级必然发生,
        只断言"组件异常 ⟹ 整体 degraded"—— 降级必须可观测 (约定 #14)。
        """
        resp = admin_client.get("/api/health")
        body = resp.json()
        for component in ("neo4j", "milvus"):
            value = body.get(component)
            assert value not in (None, ""), body
            if isinstance(value, str):
                unhealthy = value.lower() in {
                    "error", "unavailable", "down", "unreachable", "failed",
                    "not_connected", "disconnected",
                }
            elif isinstance(value, dict):
                unhealthy = any(
                    str(v).lower() in {"error", "unavailable", "down", "false"}
                    for v in value.values()
                )
            elif isinstance(value, bool):
                unhealthy = value is False
            else:
                unhealthy = False
            if unhealthy:
                assert body["status"] == "degraded", (
                    f"{component} 异常 ({value}) 但整体报 {body['status']} —— "
                    f"降级不可观测: {body}"
                )


# ------------------------------------------------------------
# 认证
# ------------------------------------------------------------


class TestAuthFlow:
    def test_login_wrong_password_401(self, e2e_server):
        import httpx

        resp = httpx.post(
            f"{e2e_server.base_url}/api/auth/login",
            json={"username": "admin", "password": "wrong-password-000"},
            timeout=30,
        )
        assert resp.status_code == 401, resp.text

    def test_login_unknown_user_401(self, e2e_server):
        import httpx

        resp = httpx.post(
            f"{e2e_server.base_url}/api/auth/login",
            json={"username": "no_such_user_e2e", "password": "whatever-000"},
            timeout=30,
        )
        assert resp.status_code == 401, resp.text

    def test_login_returns_dual_tokens_and_refresh_works(
        self, e2e_server, admin_password
    ):
        """登录 → 双 token → refresh 换新 access token。

        前端 401 自动续期逻辑 (client.ts) 依赖 refresh 真的可换新 ——
        这是"单测全绿但登录过期就断"的那类接缝。
        """
        import httpx

        login = httpx.post(
            f"{e2e_server.base_url}/api/auth/login",
            json={"username": "admin", "password": admin_password},
            timeout=30,
        )
        assert login.status_code == 200, login.text
        tokens = login.json()
        assert tokens["access_token"] and tokens["refresh_token"]
        assert tokens["user"]["username"] == "admin"

        refreshed = httpx.post(
            f"{e2e_server.base_url}/api/auth/refresh",
            json={"refresh_token": tokens["refresh_token"]},
            timeout=30,
        )
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()["access_token"]

    def test_protected_endpoint_without_token_401(self, e2e_server):
        import httpx

        resp = httpx.get(f"{e2e_server.base_url}/api/employees", timeout=30)
        assert resp.status_code == 401, resp.text

    def test_garbage_token_401(self, e2e_server):
        import httpx

        resp = httpx.get(
            f"{e2e_server.base_url}/api/employees",
            headers={"Authorization": "Bearer not-a-jwt"},
            timeout=30,
        )
        assert resp.status_code == 401, resp.text


# ------------------------------------------------------------
# RBAC
# ------------------------------------------------------------


class TestRbac:
    def test_viewer_cannot_create_task(self, make_user):
        viewer, _info = make_user("role_viewer")
        resp = viewer.post(
            "/api/tasks",
            json={"title": "viewer 越权建任务", "employee_id": "it_support"},
        )
        assert resp.status_code == 403, resp.text

    def test_editor_can_create_task(self, make_user):
        """正向断言: editor 有 task:create —— 权限模型不是"一律拒绝"。"""
        editor, _info = make_user("role_editor")
        resp = editor.post(
            "/api/tasks",
            json={
                "title": "editor 建任务",
                "goal": "验证 editor 的 task:create 权限位",
                "employee_id": "it_support",
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == "PENDING"

    def test_editor_cannot_approve(self, make_user):
        """审批权与执行权分离 (AGENTS.md §C): editor 能发起能执行, 不能批。"""
        editor, _info = make_user("role_editor")
        resp = editor.post(
            "/api/approvals/999999999",
            json={"approve": True, "note": "editor 越权审批"},
        )
        # 权限检查先于资源存在性: 403 (缺 action:approve) 而非 404
        assert resp.status_code == 403, resp.text

    def test_admin_approve_nonexistent_404(self, admin_client):
        """admin 有审批权, 对不存在的审批单应 404 (证明上面的 403 是权限拦截)。

        ⚠️ 审批 id 是 int (tasks.py DecideApproval 路由的 path 参数) ——
        传非 int 会 422 参数校验, 走不到存在性检查。
        """
        resp = admin_client.post(
            "/api/approvals/999999999",
            json={"approve": True, "note": "admin 探边界"},
        )
        assert resp.status_code == 404, resp.text

    def test_task_read_requires_permission(self, e2e_server, make_user):
        viewer, _info = make_user("role_viewer")
        resp = viewer.get("/api/tasks")
        assert resp.status_code == 200, "viewer 应有 task:read (名册/任务台只读)"
        resp = viewer.get("/api/tasks/queue")
        assert resp.status_code == 200, resp.text
