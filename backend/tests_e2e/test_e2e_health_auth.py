"""
================================================================
test_e2e_health_auth.py — 健康降级 + 认证/RBAC 端到端
================================================================

级别: E2E (marker=e2e, 无 LLM 依赖)
对应 SPEC: AGENTS.md「认证在 app/auth/」「RBAC 权限位 (task:read/create,
          action:approve 仅 admin, action:execute admin+editor)」

设计思路:
1. 健康检查断言"降级可观测"而非"必须健康" —— E2E 环境的 **PostgreSQL 一定在环**
   (E2E 库就建在 PG 上: `PG_DSN` 指向 `<生产库名>_e2e`), Neo4j 则取决于本机容器;
   /api/health 应报 503 + degraded (约定 #14: 降级不崩, 但必须吭声;
   2026-10-22 批次 7-G 起, 降级由 200 改为 **503**, body 结构不变)。
   若本机 Docker 恰好在跑, healthy(200) 也是合法结局, 不硬编码。
   ⭐ 切片 5.5 起健康报告里的向量库项叫 **"postgres"** —— "milvus" 那个名字
   随 Milvus 退役一起退休了 ⇒ 断言必须用现名。
2. 认证链路走真实 HTTP: 错误密码 401 → 正确登录拿双 token → refresh
   换新 access token → 无 token 访问受保护端点 401。JWT 签发/校验、
   lifespan 的 seed_initial_admin 全部真实在环。
3. RBAC 断言"权限位隔离" —— 权限检查在业务逻辑之前 (FastAPI Depends),
   所以对不存在的资源 id 也是 403 而非 404 —— 这个顺序本身就是被断言的行为。

⭐⭐ 切片 1 (2026-12-06) 的探针换端点 —— 为什么 (本文件被改写的根因)
------------------------------------------------------------------
切片 1 起, 「任务执行 / 审批 / 名册 / 办公室」四组功能被**显式停用**
(当时的 `app/api/migration.py` 的 `SliceDisabledRoute` 路由级闸门, 决策 71):

  · 闸门**先于鉴权** ⇒ 停用的端点对**任何**调用方一律 503 + 迁移载荷,
    连 401 都不会出现（"停用"是**部署事实**, 与调用方权限无关）。
  ⇒ 本文件原先打在 `/api/employees` / `/api/tasks` / `/api/approvals`
    上的认证与 RBAC 断言, 拿到的将是 503 而不是 401/403/201。

⭐⭐⭐ 切片 4 (2026-12-07): 闸门机制**已彻底摘除**
--------------------------------------------
名册 / 办公室（切片 2）与任务 / 审批 / 任务身份对话（切片 3）全部恢复
⇒ 停用清单为空 ⇒ 闸门永不触发 ⇒ 切片 4 把 `app/api/migration.py`
与前端迁移态机制**连根拔掉** ⇒ 端点**一律先走鉴权**。

⚠️ 下面这段「探针端点为何换过」已是**历史记录**（换端点的原因是当时的闸门）；
   现在端点都活着 ⇒ 断言回到「401 / 403 / 201」的原始语义。

但**被守的不变量一条都不能弱化**:
  · "受保护端点没有/带坏 token ⇒ 401" —— 不变量本身没变, 只是**探针端点
    被停用了** ⇒ 改打**仍然活着**的受保护端点:
      - `GET /api/documents`      → `Depends(get_current_user)`
      - `GET /api/admin/users`    → `Depends(require_permission("user:manage"))`
    (实测: 两者无 token / 坏 token 均返回 401, 详见下)
  · "RBAC 权限模型不是一律拒绝 / 缺权限被权限层拦 / 权限检查先于资源存在性
    / viewer 至少有只读权限位" —— RBAC 这套**机制本身还活着**
    (`app/rbac.py` 的矩阵 + `require_permission` + `app/modules/admin/router.py`、
    `app/api/documents.py` 都还在用), 只是它**当前唯一被停用的消费者**
    是任务/审批端点 ⇒ 用**活着的**受保护端点重建等价探针。

⭐ 「闸门先于鉴权」这条决策**已经作废**（切片 4 起闸门机制不存在）
   ⇒ 本文件**只保留**一条「受保护端点对无 token 请求是 401 而不是 503」
   的口径断言 —— 端点一律先走鉴权。

运行方式: cd backend && pytest tests_e2e/test_e2e_health_auth.py -v
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]

#: ⭐ 仍然活着的受保护端点（认证探针用）:
#:   - `/api/documents`  → `Depends(get_current_user)`
#:   - `/api/admin/users` → `Depends(require_permission("user:manage"))`
#: 切片 1 停用的是 `/api/tasks` / `/api/approvals` / `/api/employees` /
#: `/api/office` ⇒ 拿它们测"未认证 ⇒ 401"是在测错的东西（闸门先于鉴权）。
LIVE_PROTECTED_ENDPOINT = "/api/documents"

#: 需要 `user:manage` 的活端点（RBAC 探针用）。
ADMIN_ONLY_ENDPOINT = "/api/admin/users"

#: 需要 `task:read` 的活端点（viewer 只读权限位探针用）。
#: ⭐ S4 删了 `api/autonomy.py`（`/api/observability/autonomy` 随之退役）
#:   ⇒ 换成本轮仍在、且同样只要求 `task:read` 的 `/api/tasks/queue`。
READ_ONLY_ENDPOINT = "/api/tasks/queue"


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
        # ⭐ 切片 5.5：向量库那一项的 key 是 "postgres"（Milvus 退役后正名）
        for key in ("status", "neo4j", "postgres", "llm"):
            assert key in body, f"健康报告缺字段 {key}: {body}"
        # 若任一存储组件探测失败, 整体必须报 degraded (降级可观测), 绝不允许装健康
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
        在跑 (PostgreSQL 一定在环 —— E2E 库就建在它上面; Neo4j 视容器),
        所以不硬编码降级必然发生,
        只断言"组件异常 ⟹ 整体 degraded"—— 降级必须可观测 (约定 #14)。
        """
        resp = admin_client.get("/api/health")
        body = resp.json()
        # ⭐ 切片 5.5：向量库那一项的 key 是 "postgres"（Milvus 退役后正名）
        for component in ("neo4j", "postgres"):
            value = body.get(component)
            assert value not in (None, ""), body
            if isinstance(value, str):
                # ⭐ 只取 ":" 前的前缀再判: 健康端点给的是
                #   "error: OperationalError" 这类**带原因**的串
                #   ⇒ 拿全串去比集合的话, 这条守卫**永远不触发**(假绿)。
                normalized = value.lower().split(":", 1)[0].strip()
                unhealthy = normalized in {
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
        """⭐ 受保护端点（**仍然活着**的）无 token ⇒ 401。

        切片 1 换探针的原因: 原探针 `/api/employees` 已被停用 ⇒ 闸门先于
        鉴权 ⇒ 503 是**正确**行为（停用是部署事实, 与调用方权限无关）。
        ⇒ 换打 `/api/documents`（`Depends(get_current_user)`）—— 被守的
        不变量（未认证 ⇒ 401）一条没动, 只是探针端点换了。

        实测（2026-12-06）: 401 + {"detail":"Missing authentication token"}
        """
        import httpx

        resp = httpx.get(
            f"{e2e_server.base_url}{LIVE_PROTECTED_ENDPOINT}", timeout=30
        )
        assert resp.status_code == 401, resp.text
        assert resp.json().get("detail"), resp.text

    def test_garbage_token_401(self, e2e_server):
        """⭐ 坏 token ⇒ 401（不是 403, 更不是 503）。

        实测（2026-12-06）: 401 + {"detail":"Invalid or expired token"}
        """
        import httpx

        resp = httpx.get(
            f"{e2e_server.base_url}{LIVE_PROTECTED_ENDPOINT}",
            headers={"Authorization": "Bearer not-a-jwt"},
            timeout=30,
        )
        assert resp.status_code == 401, resp.text
        assert resp.json().get("detail"), resp.text

    def test_permission_protected_endpoint_without_token_401(self, e2e_server):
        """⭐ 需要权限码的端点, 无 token 也是 **401**（不是 403）。

        403 的语义是"你是谁我知道, 但你没这个权限" ⇒ 没认证时**不知道**
        你是谁 ⇒ 401。这条断言把两者的边界钉死。

        实测（2026-12-06）: 401
        """
        import httpx

        resp = httpx.get(f"{e2e_server.base_url}{ADMIN_ONLY_ENDPOINT}", timeout=30)
        assert resp.status_code == 401, resp.text

    def test_no_endpoint_returns_migration_payload(self, e2e_server):
        """⭐⭐ 停用闸门机制**已彻底摘除**（切片 4）⇒ 没有端点会回迁移载荷。

        这条钉住新口径: 受保护端点对**无 token** 请求回 **401**（鉴权语义），
        **不是** 503 迁移载荷 ⇒ 前端不会被 503 误导向「功能升级中」。

        ⭐ 闸门机制本身已删除 ⇒ 这里守的是「**后果**」：
        端点该走鉴权就走鉴权。
        ⭐ 「闸门不许复活」由 `tests/test_migration_gate_retired_guard.py` 守
           （结构检查：产品代码里不许再有闸门模块 / 路由类 / 迁移载荷字面量）。
        实测（2026-12-07）: GET /api/tasks ⇒ 401（detail 非空, 无 error=migrating）
        """
        import httpx

        resp = httpx.get(f"{e2e_server.base_url}/api/tasks", timeout=30)
        assert resp.status_code == 401, resp.text
        body = resp.json()
        assert body.get("error") != "migrating", body
        assert body.get("detail"), body


# ------------------------------------------------------------
# RBAC
# ------------------------------------------------------------


class TestRbac:
    """⭐ RBAC 的等价语义, 在**仍然活着**的受保护端点上重建。

    切片 1 停用了 `/api/tasks` 与 `/api/approvals` ⇒ HTTP 层打不到 RBAC
    ⇒ 原用例（viewer 不能建任务 / editor 能建任务 / editor 不能审批 /
    admin 批不存在的单子 / viewer 能读任务台）**逐条**换到活端点：

    | 原用例 | 新探针 | 守的不变量 |
    |---|---|---|
    | viewer 不能建任务 (403) | viewer GET `/api/admin/users` ⇒ 403 | ② 缺权限被**权限层**拦 |
    | editor 能建任务 (201) | admin GET `/api/admin/users` ⇒ 200 | ① 不是"一律拒绝" |
    | editor 不能审批 (403) | editor GET `/api/admin/users` ⇒ 403 | ② + 审批/管理权与执行权分离 |
    | admin 批不存在的单子 (404) | admin POST `/api/admin/users/999999999/reset-password` ⇒ 404 | ③ 权限检查先于资源存在性 |
    | viewer 能读任务台 (200) | viewer GET `/api/tasks/queue` ⇒ 200 | ④ viewer 有只读权限位 |

    ⚠️ 停用端点返回 503 是**另一件事**（⭐ 切片 4 起闸门已摘除 ⇒ 不再发生）,
       本类不许把 RBAC 断言降级成"断言 503 就完事" —— 那是把守卫掏空。
    """

    # ---------- ① 权限模型不是"一律拒绝" ----------

    def test_permission_model_is_not_blanket_deny(self, admin_client):
        """有权限的角色能过: admin（持 `user:manage`）列出用户 ⇒ 200。

        若这条红了, 说明鉴权被改成了"一律拒绝"或"一律放行"——
        两种都把 RBAC 变成了装饰。
        """
        resp = admin_client.get(ADMIN_ONLY_ENDPOINT)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert "users" in body, body

    # ---------- ② 缺权限的角色被权限层拦住 ----------

    def test_viewer_cannot_manage_users(self, make_user):
        """viewer 没有 `user:manage` ⇒ **403**（不是 404, 更不是 200）。

        403 + detail 明确指出缺哪个权限码 ⇒ 证明拦它的是**权限层**
        （`require_permission`），不是"资源不存在"。
        """
        viewer, _info = make_user("role_viewer")
        resp = viewer.get(ADMIN_ONLY_ENDPOINT)
        assert resp.status_code == 403, resp.text
        assert "user:manage" in resp.text, resp.text

    def test_editor_cannot_manage_users(self, make_user):
        """editor 能建任务/能执行, 但**不能**管理用户（审批/管理权与执行权分离）。

        这是原「editor 不能审批」那条用例的活端点等价物: 审批权与执行权
        分离是数字员工的**核心安全属性**（AGENTS.md §C / `app/rbac.py`）。
        """
        editor, _info = make_user("role_editor")
        resp = editor.get(ADMIN_ONLY_ENDPOINT)
        assert resp.status_code == 403, resp.text
        assert "user:manage" in resp.text, resp.text

    # ---------- ③ 权限检查先于资源存在性 ----------

    def test_permission_check_precedes_resource_existence(self, admin_client, make_user):
        """⭐ 同一条**不存在的**用户路径, 两个角色两种结局。

        · admin（有 `user:manage`）⇒ 权限层放行 ⇒ 走到存在性检查 ⇒ **404**
        · editor（无 `user:manage`）⇒ 权限层就拦 ⇒ **403**（不是 404）

        ⇒ 证明权限检查**先于**资源存在性: 如果顺序反了, editor 会拿到 404
        （"用户不存在"）, 于是"越权"会被伪装成"资源没找到"。
        """
        editor, _info = make_user("role_editor")

        denied = editor.post("/api/admin/users/999999999/reset-password")
        assert denied.status_code == 403, denied.text
        assert "user:manage" in denied.text, denied.text

        allowed = admin_client.post("/api/admin/users/999999999/reset-password")
        assert allowed.status_code == 404, allowed.text
        assert "not found" in allowed.text.lower(), allowed.text

    # ---------- ①' 不同角色的权限位确实不同（不是同一个模板） ----------

    def test_editor_write_permission_passes_while_viewer_is_blocked(self, make_user):
        """editor 持 `doc:write` ⇒ 过权限层; viewer 不持 ⇒ 403。

        用**不被支持的文件类型**当探针是有意的: 权限层放行后才会走到
        文件类型校验 ⇒ editor 拿到 400（"过了权限层"）; 而 viewer 在
        权限层就被拦 ⇒ 403。
        ⚠️ 这样选探针是为了**不触发真的摄取流水线**（那会起后台线程 +
        调模型, 与权限断言无关且很慢）。

        另外断言了**权限层先于 body 校验**: viewer 不带文件上传也是 403
        （不是 422）⇒ 鉴权不是靠"请求恰好不合法"蒙对的。
        """
        editor, _info = make_user("role_editor")
        viewer, _info = make_user("role_viewer")

        files = {"file": ("rbac-probe.xyz", b"probe", "application/octet-stream")}

        editor_resp = editor.post("/api/documents/upload", files=files)
        assert editor_resp.status_code == 400, editor_resp.text
        assert "不支持的文件类型" in editor_resp.text, editor_resp.text

        viewer_resp = viewer.post("/api/documents/upload", files=files)
        assert viewer_resp.status_code == 403, viewer_resp.text
        assert "doc:write" in viewer_resp.text, viewer_resp.text

        viewer_no_body = viewer.post("/api/documents/upload")
        assert viewer_no_body.status_code == 403, viewer_no_body.text

    # ---------- ④ viewer 至少有只读权限位 ----------

    def test_viewer_has_read_only_permission_bit(self, make_user):
        """viewer 持 `task:read` ⇒ 只读端点放行 (200)。

        `/api/tasks/queue` 要求 `task:read` —— viewer 持它
        （`app/rbac.py` 的矩阵）⇒ 200。⇒ 证明 viewer 不是"零权限账号",
        RBAC 矩阵对它仍然生效。
        """
        viewer, _info = make_user("role_viewer")
        resp = viewer.get(READ_ONLY_ENDPOINT)
        assert resp.status_code == 200, resp.text

    def test_role_permission_matrix_is_visible_over_http(self, admin_client, make_user):
        """⭐ 角色 → 权限位的**矩阵**在真实进程里可读 (`GET /api/auth/me`)。

        这条把"`app/rbac.py` 的常量矩阵"与"运行时真正生效的权限"对账:
        · viewer: 有 `task:read` / `doc:read:public`, 没有 `task:create`
        · editor: 有 `task:create` / `action:execute`, **没有** `action:approve`
          （审批权与执行权分离 —— 原「editor 不能审批」那条不变量）
        · admin:  有 `action:approve` / `user:manage`

        实测（2026-12-06）: /api/auth/me 返回的 permissions 与矩阵一致。
        """
        viewer, _info = make_user("role_viewer")
        editor, _info = make_user("role_editor")

        viewer_perms = set(viewer.get("/api/auth/me").json()["permissions"])
        editor_perms = set(editor.get("/api/auth/me").json()["permissions"])
        admin_perms = set(admin_client.get("/api/auth/me").json()["permissions"])

        assert "task:read" in viewer_perms, viewer_perms
        assert "task:create" not in viewer_perms, viewer_perms
        assert "user:manage" not in viewer_perms, viewer_perms

        assert "task:create" in editor_perms, editor_perms
        assert "action:execute" in editor_perms, editor_perms
        assert "action:approve" not in editor_perms, editor_perms

        assert "action:approve" in admin_perms, admin_perms
        assert "user:manage" in admin_perms, admin_perms
