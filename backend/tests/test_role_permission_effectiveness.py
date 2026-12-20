"""
================================================================
8-M 守卫: 角色权限矩阵"写了不生效" —— 权限真的生效了吗?
================================================================
本批 (2026-10-30) 修的核心缺陷:
  · 自定义角色的 role_id 被原样传进字典查表 ⇒ `.get(name, set())` 恒空
    ⇒ 该用户所有受保护端点 403、连 public 文档都检索不到;
  · 管理界面里的权限矩阵"存了、显示变了、鉴权不认" ⇒ 写了不生效;
  · permissions 目录表缺 Slice 6 的 4 个码 (task:read / task:create /
    action:approve / action:execute) ⇒ 矩阵里根本勾不到它们。

⭐ 本文件的判据一律**打效果**（"这个用户到底能不能用这个功能"）,
  不断言"某个函数被调用过" —— 后者对"机制在、效果错"的缺陷全绿。
  唯一例外是"目录与常量一致"那条: 它守的是**两份名单不许漂**,
  漂了之后矩阵就会缺项 (勾不到 = 配了也没用)。

⭐⭐ 切片 1 的改写（2026-12-06）
------------------------------
任务/审批端点已被**停用闸门**关掉（恒 503 + 迁移标记）⇒ 原来拿
`/api/tasks` 当"效果层探针"的那几条用例, 探针端点已经不存在了。

⚠️ **不是把守卫删掉, 是把探针换掉**: 本文件守的是"权限矩阵**写了不生效**"
  这个 8-M 缺陷, 而它与探针端点是**谁**无关 ⇒ 探针改用**仍然活着**的
  受保护端点（`/api/admin/users` 需 user:manage · `/api/admin/roles` 需
  role:manage）⇒ "勾了权限码 ⇒ 端点真的放行 / 没勾 ⇒ 真的 403" 这条
  语义一条没少。

每条用例都必须能变红 —— 见 backend/scripts/dev/verify_e2e_catches_regressions.py
的 [8-M] 条目。
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 夹具
# ============================================================

@pytest.fixture
def app_client(tmp_db_path):
    """挂载 auth + admin 两个 router 的子应用.

    ⚠️ "权限有没有生效"只能在**受保护的端点**上看 ——
      只测 rbac 函数的返回值 = 测机制, 效果层坏了照样绿。
    ⚠️ 切片 1 起**不再挂 tasks router**: 任务/审批端点已停用(恒 503),
      当探针用只会得到"停用"而不是"放行/拒绝"。
    """
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    with TestClient(app) as client:
        yield client, admin_api


@pytest.fixture
def admin_headers(app_client):
    client, admin_api = app_client
    pwd = admin_api.seed_initial_admin()
    assert pwd, "seed_initial_admin 没返回初始密码"
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_role(client, headers, name, permission_ids) -> str:
    r = client.post(
        "/api/admin/roles",
        headers=headers,
        json={"name": name, "description": "8-M 测试角色", "permission_ids": permission_ids},
    )
    assert r.status_code == 201, r.text
    return r.json()["role_id"]


def _create_user(client, headers, username, role_ids) -> str:
    r = client.post(
        "/api/admin/users",
        headers=headers,
        json={
            "username": username,
            "role_ids": role_ids,
            "must_change_password": False,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["initial_password"]


def _login(client, username, password) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ============================================================
# T1 自定义角色的权限真的生效 (效果层)
# ============================================================
#
# ⚠️ 切片 1: 探针端点从 `/api/tasks`(已停用)换成 `/api/admin/users`
#    (需 user:manage) —— 判据形态不变: 勾了 ⇒ 真的放行, 没勾 ⇒ 真的 403。


def test_custom_role_grants_permission_effectively(app_client, admin_headers):
    """自定义角色勾了 user:manage ⇒ 该用户真的能进受保护端点 (200, 不是 403).

    ⭐ 8-M 之前: 自定义角色权限集恒为空 ⇒ 这一步就 403。
    """
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "custom_reader", ["perm_user_manage"])
    pwd = _create_user(client, admin_headers, "custom_reader_user", [role_id])
    headers = _login(client, "custom_reader_user", pwd)

    me = client.get("/api/auth/me", headers=headers).json()
    assert "user:manage" in me.get("permissions", []), (
        f"后端放行的能力没出现在下发的权限码里 ⇒ 前端不会显示入口: {me}"
    )

    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200, f"配了 user:manage 仍然被拒: {r.status_code} {r.text}"


def test_custom_role_without_permission_is_denied(app_client, admin_headers):
    """没勾任何权限的自定义角色 ⇒ 受保护端点 403 (空集不是"放行一切")."""
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "custom_noperm", [])
    pwd = _create_user(client, admin_headers, "custom_noperm_user", [role_id])
    headers = _login(client, "custom_noperm_user", pwd)

    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 403, f"空权限集不该放行: {r.status_code} {r.text}"


def test_changing_matrix_takes_effect_without_relogin(app_client, admin_headers):
    """⭐ 核心: 改矩阵 → 被改用户的**同一个 token** 下一个请求就是新权限.

    8-M 之前这里恒 403 —— 矩阵改了不生效, 且没有任何东西会红。

    ⭐⭐ 顺带钉住「**勾得到**」那半截: 权限码必须真的在**目录表**里,
    否则矩阵里根本勾不到它 ⇒ "配了也没用"。
    （目录少一个码 ⇒ 下面的角色创建直接被拒 ⇒ 这条红。）
    """
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "toggle_role", [])
    pwd = _create_user(client, admin_headers, "toggle_user", [role_id])
    headers = _login(client, "toggle_user", pwd)

    catalog = {p["code"] for p in client.get("/api/admin/permissions", headers=admin_headers).json()["permissions"]}
    for code in ("task:read", "task:create", "action:approve", "action:execute"):
        assert code in catalog, f"权限目录缺 {code} ⇒ 矩阵里根本勾不到它"

    assert client.get("/api/admin/users", headers=headers).status_code == 403

    r = client.put(
        f"/api/admin/roles/{role_id}",
        headers=admin_headers,
        json={"permission_ids": ["perm_user_manage"]},
    )
    assert r.status_code == 200, r.text

    # ⭐ 不重新登录 —— 同一个 token
    r2 = client.get("/api/admin/users", headers=headers)
    assert r2.status_code == 200, f"改了矩阵但没生效: {r2.status_code} {r2.text}"


def test_removing_permission_takes_effect_without_relogin(app_client, admin_headers):
    """反向: 勾掉权限 → 同一个 token 立刻失去该能力 (不是只增不减)."""
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "shrink_role", ["perm_user_manage"])
    pwd = _create_user(client, admin_headers, "shrink_user", [role_id])
    headers = _login(client, "shrink_user", pwd)
    assert client.get("/api/admin/users", headers=headers).status_code == 200

    r = client.put(
        f"/api/admin/roles/{role_id}",
        headers=admin_headers,
        json={"permission_ids": []},
    )
    assert r.status_code == 200, r.text
    r2 = client.get("/api/admin/users", headers=headers)
    assert r2.status_code == 403, f"勾掉的权限还在生效: {r2.status_code} {r2.text}"


def test_custom_role_can_be_granted_task_creation(app_client, admin_headers):
    """task:create 也能授给自定义角色 ⇒ 目录表里的 4 个码不是摆设.

    ⚠️ 切片 1: 任务端点已停用 ⇒ 探针从"真的建一个任务"换成
       **"矩阵里配了 ⇒ 角色真的带着这个码"** —— 目录里那 4 个码
       （task:read / task:create / action:approve / action:execute）
       仍然是可配的, 这条守的就是"不是摆设"。
    """
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "custom_creator", ["perm_task_create"])

    roles = {x["id"]: x for x in client.get("/api/admin/roles", headers=admin_headers).json()["roles"]}
    assert "task:create" in roles[role_id]["permissions"], (
        f"配了 task:create 却没有落到角色上: {roles[role_id]}"
    )


def test_custom_role_reads_public_documents(app_client, admin_headers):
    """⭐ 密级链: 自定义角色勾了 doc:read:public ⇒ 真的能看到 public 文档.

    8-M 之前自定义角色权限集为空 ⇒ 连 public 都检索不到 (全盘不可见)。
    这里直接打 production 的 compute_permitted_doc_ids (不是打替身)。
    """
    client, _ = app_client
    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    from app.rbac import resolve_user_permissions

    role_id = _create_role(client, admin_headers, "doc_reader", ["perm_doc_read_public"])
    perms = resolve_user_permissions([role_id])
    assert "doc:read:public" in perms, "自定义角色的权限没解析出来"

    docs = [
        {
            "id": "d_public", "is_public": True, "team_id": "t", "author_id": "other",
            "status": "published", "read_deny_user": [], "security_level": "public",
        },
        {
            "id": "d_internal", "is_public": True, "team_id": "t", "author_id": "other",
            "status": "published", "read_deny_user": [], "security_level": "internal",
        },
    ]
    permitted = compute_permitted_doc_ids(
        docs, {"id": "u1", "roles": [role_id], "team_id": "t", "permissions": perms}
    )
    assert "d_public" in permitted, "自定义角色看不到 public 文档"
    assert "d_internal" not in permitted, "没配 doc:read:internal 却看到了 internal"


# ============================================================
# T2 系统角色的行为不许变 (回归护栏)
# ============================================================

def test_system_roles_keep_their_code_defined_permissions():
    """系统角色的权限位逐条钉住 (含"editor 不能审批"这条安全属性)."""
    from app.rbac import system_role_permissions

    editor = system_role_permissions("editor")
    assert "task:read" in editor and "task:create" in editor
    assert "action:execute" in editor
    # ⚠️ 审批权与执行权分离是数字员工的核心安全属性, 不能被"顺手补齐"
    assert "action:approve" not in editor, "editor 不能有审批权"

    viewer = system_role_permissions("viewer")
    assert viewer == {"doc:read:public", "task:read"}, f"viewer 权限集变了: {viewer}"

    admin = system_role_permissions("admin")
    for code in ("doc:delete:any", "user:manage", "role:manage", "action:approve"):
        assert code in admin, f"admin 少了 {code}"


def test_editor_can_create_tasks_but_not_approve(app_client, admin_headers):
    """端点层面的审批/执行分离 (不是看字典, 是真的发请求).

    ⚠️ 切片 1: 任务/审批端点已停用 ⇒ 探针换成**仍然活着**的受保护端点:
       editor 没有 role:manage ⇒ POST /api/admin/roles 真的 403;
       而审批权与执行权的分离, 打在**生效的权限集**上
       (GET /api/auth/me 下发的 permissions —— 那才是后端实际认的那份)。
    """
    client, _ = app_client
    pwd = _create_user(client, admin_headers, "editor_user", ["role_editor"])
    headers = _login(client, "editor_user", pwd)

    me = client.get("/api/auth/me", headers=headers).json()
    perms = set(me.get("permissions", []))
    assert "action:execute" in perms, f"editor 该有执行权: {sorted(perms)}"
    assert "action:approve" not in perms, (
        f"editor 竟然有审批权 ⇒ 审批权与执行权没有分离: {sorted(perms)}"
    )

    r = client.post(
        "/api/admin/roles",
        headers=headers,
        json={"name": "editor_role_try", "permission_ids": []},
    )
    assert r.status_code == 403, f"editor 不该能改角色: {r.status_code} {r.text}"


def test_viewer_can_read_tasks_but_not_create(app_client, admin_headers):
    """viewer 是只读角色 ⇒ 读得到, 改不了.

    ⚠️ 切片 1: 任务端点已停用 ⇒ 探针换成**仍然活着**的受保护端点:
       viewer 没有 user:manage ⇒ GET /api/admin/users 真的 403。
    """
    client, _ = app_client
    pwd = _create_user(client, admin_headers, "viewer_user", ["role_viewer"])
    headers = _login(client, "viewer_user", pwd)

    me = client.get("/api/auth/me", headers=headers).json()
    perms = set(me.get("permissions", []))
    assert "doc:read:public" in perms, f"viewer 该有只读权限: {sorted(perms)}"
    assert "doc:write" not in perms, f"viewer 不该有写权限: {sorted(perms)}"

    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 403, f"viewer 不该能管用户: {r.status_code} {r.text}"


# ============================================================
# T3 系统角色的矩阵是只读的 (界面不许许诺做不到的事)
# ============================================================

def test_backend_rejects_editing_system_role_matrix(app_client, admin_headers):
    """后端拒改系统角色矩阵 (409) —— 不能只靠前端把勾选框禁用."""
    client, _ = app_client
    r = client.put(
        "/api/admin/roles/role_admin",
        headers=admin_headers,
        json={"permission_ids": ["perm_task_read"]},
    )
    assert r.status_code == 409, f"系统角色矩阵居然能改: {r.status_code} {r.text}"


def test_admin_cannot_be_locked_out_by_matrix(app_client, admin_headers):
    """⭐ admin 不可自锁: 矩阵改不动 ⇒ admin 的能力也不会被削弱."""
    client, _ = app_client
    client.put(
        "/api/admin/roles/role_admin",
        headers=admin_headers,
        json={"permission_ids": []},
    )
    # 改完之后 admin 仍然是 admin
    r = client.get("/api/admin/users", headers=admin_headers)
    assert r.status_code == 200, f"admin 被锁在门外: {r.status_code} {r.text}"


def test_last_admin_cannot_be_demoted(app_client, admin_headers):
    """⭐ 最后一个 admin 不能被降级 —— 降级后没人能再改回来 (永久锁死)."""
    client, _ = app_client
    users = client.get("/api/admin/users", headers=admin_headers).json()["users"]
    admin_user = next(u for u in users if u["username"] == "admin")

    r = client.put(
        f"/api/admin/users/{admin_user['id']}",
        headers=admin_headers,
        json={"role_ids": ["role_viewer"]},
    )
    assert r.status_code == 409, f"最后一个 admin 被降级了: {r.status_code} {r.text}"


def test_unknown_permission_id_is_rejected(app_client, admin_headers):
    """悬空 permission_id 必须被拒 —— 否则"配了"但鉴权查不到那个码."""
    client, _ = app_client
    r = client.post(
        "/api/admin/roles",
        headers=admin_headers,
        json={"name": "bogus_role", "permission_ids": ["perm_not_exists"]},
    )
    assert r.status_code == 400, f"悬空 permission_id 被放行: {r.status_code} {r.text}"


def test_unknown_role_id_is_rejected(app_client, admin_headers):
    """给用户分配不存在的 role_id 必须被拒 —— 否则"配了角色"但没有权限."""
    client, _ = app_client
    r = client.post(
        "/api/admin/users",
        headers=admin_headers,
        json={
            "username": "ghost_role_user",
            "role_ids": ["role_not_exists"],
            "must_change_password": False,
        },
    )
    assert r.status_code == 400, f"悬空 role_id 被放行: {r.status_code} {r.text}"


# ============================================================
# T4 展示 = 生效 (界面不许骗人)
# ============================================================

def test_list_roles_reports_system_role_permissions_as_effective(app_client, admin_headers):
    """系统角色在列表里显示的权限集合 == 实际生效的那份.

    8-M 之前这里读的是 role_permissions 表里的历史行 (13/5/1),
    而实际生效的是 17/8/2 ⇒ 界面显示的"权限数"与真实能力对不上。
    """
    client, _ = app_client
    from app.rbac import system_role_permissions

    roles = {x["name"]: x for x in client.get("/api/admin/roles", headers=admin_headers).json()["roles"]}
    for name in ("admin", "editor", "viewer"):
        assert set(roles[name]["permissions"]) == system_role_permissions(name), (
            f"{name} 显示的权限与生效的不一致: "
            f"{sorted(set(roles[name]['permissions']) ^ system_role_permissions(name))}"
        )


def test_permission_catalog_covers_every_code_defined_in_rbac(app_client, admin_headers):
    """⭐ 权限目录 ⊇ 代码常量里的每一个码 —— 目录缺码 = 矩阵里勾不到 = 配了也没用."""
    client, _ = app_client
    from app.rbac import SYSTEM_ROLE_NAMES, system_role_permissions

    r = client.get("/api/admin/permissions", headers=admin_headers)
    assert r.status_code == 200, r.text
    codes = {p["code"] for p in r.json()["permissions"]}

    needed = set()
    for name in SYSTEM_ROLE_NAMES:
        needed |= system_role_permissions(name)

    missing = needed - codes
    assert not missing, f"权限目录缺码 (矩阵里根本勾不到): {sorted(missing)}"
    # Slice 6 的 4 个码必须在目录里 (它们曾经只存在于硬编码字典)
    for code in ("task:read", "task:create", "action:approve", "action:execute"):
        assert code in codes, f"权限目录缺 {code}"


def test_custom_role_permissions_are_reported_from_the_matrix(app_client, admin_headers):
    """自定义角色的权限按 role_permissions 表展示 (它的真相源)."""
    client, _ = app_client
    role_id = _create_role(client, admin_headers, "shown_role", ["perm_task_read", "perm_doc_read_public"])

    roles = {x["id"]: x for x in client.get("/api/admin/roles", headers=admin_headers).json()["roles"]}
    assert set(roles[role_id]["permissions"]) == {"task:read", "doc:read:public"}
    assert roles[role_id]["is_system"] is False


def test_user_dict_omits_empty_permissions(app_client, admin_headers):
    """⭐⭐ 「空权限集」与「没给」必须可区分 (8-M 第一版的真 bug).

    `UserContext.permissions` 的默认值是**空集**; 直接 new 出来的对象
    (没经过鉴权入口, 比如测试替身 / 后台任务拼的 dict) 若被当成
    "这个用户真的一个权限都没有" ⇒ **连 public 文档都看不到**
    (实测: 8-M 第一版就是这样红的 —— 大盘「文档总数」直接变成 0)。

    ⇒ 判据只能是**键在不在**: 空 ⇒ 不带键 ⇒ 下游按 roles 现解析。
    """
    from app.api.deps import UserContext
    from app.permissions.user_dict import user_dict_for_permissions

    d = user_dict_for_permissions(UserContext(id="u1", username="u1", roles=["viewer"]))
    assert "permissions" not in d, (
        "空权限集被当成显式的'零权限' ⇒ 零权限用户看不到任何文档"
    )
    assert d["roles"] == ["viewer"]

    d2 = user_dict_for_permissions(
        UserContext(id="u2", username="u2", roles=["viewer"], permissions={"doc:read:public"})
    )
    assert d2["permissions"] == {"doc:read:public"}, "有权限集时必须带上(否则等于白解析一次)"
