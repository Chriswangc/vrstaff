"""用户更新端点的**字段语义**守卫 (admin.update_user / disable / reset-password).

为什么单独一个文件:
    `test_admin_api.py::test_update_user` 发了 ``{"status": "disabled", "team_id": None}``
    然后只断言 ``status_code in (200, 204)`` —— 那条断言**什么都没证明**:
    就算后端把 team_id 完全忽略掉, 它照样绿。
    "接口返回 200" 不等于 "你要的改动生效了"。这是本文件存在的全部理由。

⭐ 核心不变量 —— 缺席 vs 显式 null 必须可区分:
    ``PUT /api/admin/users/{id}`` 的 body 里

    * **不出现** ``team_id`` 字段  → 客户端没打算改团队 → 团队**保持原样**
    * **出现** ``team_id: null``   → 客户端明确要清空团队 → 团队被**清掉**

    Python 里 ``None`` 同时代表"没传"和"传了 null", 所以
    ``if req.team_id is not None:`` 会把"清空"当"没传"吞掉 ——
    结果是界面弹「已更新」而团队纹丝不动。
    解法是 Pydantic 的 ``model_fields_set``: 它只含客户端**实际发来**的字段名。

    同一个坑在 ``role_ids`` 上不存在, 因为那里用 ``[]`` 表示清空
    (``[] is not None`` 成立)。两条路径语义不同 = 迟早有人踩混, 所以钉死。
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def app_with_admin(tmp_db_path):
    """挂载 admin + auth router 的子应用."""
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    with TestClient(app) as client:
        yield client, admin_api


@pytest.fixture
def admin_token(app_with_admin):
    client, admin_api = app_with_admin
    initial_pwd = admin_api.seed_initial_admin()
    assert initial_pwd is not None
    r = client.post(
        "/api/auth/login", json={"username": "admin", "password": initial_pwd}
    )
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ============================================================
# helpers
# ============================================================

def _make_team(client, headers, name="e2e_team_alpha"):
    r = client.post(
        "/api/admin/teams", headers=headers, json={"name": name, "description": "t"}
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["team_id"]


def _make_user(client, headers, username, team_id=None, role_ids=()):
    r = client.post(
        "/api/admin/users",
        headers=headers,
        json={
            "username": username,
            "role_ids": list(role_ids),
            "team_id": team_id,
            "must_change_password": False,
        },
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["user_id"]


def _user_row(client, headers, user_id):
    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200, r.text
    for u in r.json()["users"]:
        if u["id"] == user_id:
            return u
    raise AssertionError(f"用户 {user_id} 不在列表里")


# ============================================================
# ⭐ 核心: 缺席 vs 显式 null
# ============================================================

def test_explicit_null_team_clears_team(headers, app_with_admin):
    """显式 ``team_id: null`` → 团队被**清掉**。

    这是浏览器里"编辑用户 → 清空团队 → 保存"的直连后端版本。
    修复前: 后端 ``if req.team_id is not None`` 把 null 吞掉 → 团队原封不动,
    而界面弹「已更新」→ 用户以为改了, 实际没改。
    """
    client, _ = app_with_admin
    team_id = _make_team(client, headers)
    uid = _make_user(client, headers, "clear_team_user", team_id=team_id)

    assert _user_row(client, headers, uid)["team_id"] == team_id, "前置: 用户应当有团队"

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"team_id": None})
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["team_id"] is None, (
        "显式 team_id=null 必须清空团队 —— 界面选了 allowClear 就是这个本意"
    )


def test_absent_team_id_keeps_team(headers, app_with_admin):
    """body 里**不出现** team_id → 团队保持原样（别顺手清掉别人的团队）。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers)
    uid = _make_user(client, headers, "keep_team_user", team_id=team_id)

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "active"})
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["team_id"] == team_id, (
        "没传 team_id 就不该动团队 —— 改状态不能顺手把团队清了"
    )


def test_team_can_be_reassigned(headers, app_with_admin):
    """显式传另一个 team_id → 团队被换掉（不是清空, 是改归属）。"""
    client, _ = app_with_admin
    team_a = _make_team(client, headers, "e2e_team_bravo")
    team_b = _make_team(client, headers, "e2e_team_charlie")
    uid = _make_user(client, headers, "move_team_user", team_id=team_a)

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"team_id": team_b})
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["team_id"] == team_b


def test_empty_role_ids_clears_roles(headers, app_with_admin):
    """``role_ids: []`` 仍然表示清空角色（另一条清空路径, 不能被改坏）。"""
    client, _ = app_with_admin
    uid = _make_user(client, headers, "clear_roles_user", role_ids=["role_viewer"])
    assert _user_row(client, headers, uid)["roles"] == ["role_viewer"]

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"role_ids": []})
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["roles"] == []


def test_absent_role_ids_keeps_roles(headers, app_with_admin):
    """body 里不出现 role_ids → 角色保持原样。"""
    client, _ = app_with_admin
    uid = _make_user(client, headers, "keep_roles_user", role_ids=["role_viewer"])

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "active"})
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["roles"] == ["role_viewer"]


def test_status_update_still_works(headers, app_with_admin):
    """状态是普通字符串字段, 缺席即不改, 传了就改。"""
    client, _ = app_with_admin
    uid = _make_user(client, headers, "status_user")

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "disabled"})
    assert r.status_code in (200, 204), r.text
    assert _user_row(client, headers, uid)["status"] == "disabled"

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "active"})
    assert r.status_code in (200, 204), r.text
    assert _user_row(client, headers, uid)["status"] == "active"


# ============================================================
# "对不存在的用户谎报成功"
# ============================================================

def test_update_unknown_user_returns_404(headers, app_with_admin):
    """更新一个不存在的用户 → 404, 不是 200。

    否则调用方拿到 ``{"ok": true}`` 会以为改成了 —— 而库里根本没这条记录。
    """
    client, _ = app_with_admin
    r = client.put(
        "/api/admin/users/user_does_not_exist_at_all",
        headers=headers,
        json={"status": "disabled"},
    )
    assert r.status_code == 404, f"不存在的用户应 404, 实际 {r.status_code} {r.text}"


def test_disable_unknown_user_returns_404(headers, app_with_admin):
    client, _ = app_with_admin
    r = client.delete("/api/admin/users/user_does_not_exist_at_all", headers=headers)
    assert r.status_code == 404, f"不存在的用户应 404, 实际 {r.status_code} {r.text}"


def test_reset_password_unknown_user_returns_404(headers, app_with_admin):
    """重置不存在的用户不能还给他一个初始密码 —— 那是给幽灵发凭证。"""
    client, _ = app_with_admin
    r = client.post(
        "/api/admin/users/user_does_not_exist_at_all/reset-password", headers=headers
    )
    assert r.status_code == 404, f"不存在的用户应 404, 实际 {r.status_code} {r.text}"
    assert "initial_password" not in r.json()


# ============================================================
# ⭐ team_id 的**引用完整性** —— 悬空引用防线 (2026-10-20)
# ============================================================
#
# 背景: `users.team_id` 有外键语义, 但库里**没有真的建外键约束**
#   (SQLite 建了也没人开 PRAGMA foreign_keys)。没有约束 + 没有校验,
#   就能写进一个不存在的 team_id → **悬空引用**成立:
#     · 编辑弹窗的团队选择器显示一个裸 id
#     · 用户保存时还把这个悬空 id 原样写回
#     · 团队被删后, 人还挂在不存在的团队上
#
# 两条防线:
#   1. **写** team_id 前校验目标团队存在 (update_user / create_user)
#   2. **删**团队前先解除已禁用成员的引用 (delete_team)
#
# ⚠️ 断言一律**回读状态**, 不看状态码 —— 状态码只证明"请求被处理了"。


def test_update_user_rejects_nonexistent_team(headers, app_with_admin):
    """把用户挂到一个不存在的团队上 → 400, 且**原团队不能被改掉**。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers, "e2e_team_delta")
    uid = _make_user(client, headers, "ghost_team_user", team_id=team_id)

    r = client.put(
        f"/api/admin/users/{uid}", headers=headers, json={"team_id": "team_never_existed"}
    )
    assert r.status_code == 400, f"引用不存在的团队应 400, 实际 {r.status_code} {r.text}"

    assert _user_row(client, headers, uid)["team_id"] == team_id, (
        "被拒绝的更新不能顺手改掉用户原来的团队"
    )


def test_create_user_rejects_nonexistent_team(headers, app_with_admin):
    """建号时挂到不存在的团队 → 400。

    只堵更新不堵创建, 悬空引用照样能从"新建用户"这条路建出来。
    """
    client, _ = app_with_admin
    r = client.post(
        "/api/admin/users",
        headers=headers,
        json={
            "username": "ghost_team_creator",
            "role_ids": [],
            "team_id": "team_never_existed",
            "must_change_password": False,
        },
    )
    assert r.status_code == 400, f"引用不存在的团队应 400, 实际 {r.status_code} {r.text}"


def test_delete_team_detaches_disabled_members(headers, app_with_admin):
    """⭐ 删团队前, 已禁用成员的 team_id 必须被置空 (不能留悬空引用)。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers, "e2e_team_echo")
    uid = _make_user(client, headers, "disabled_member_user", team_id=team_id)

    # 先禁用 —— active 成员会挡住删除, 已禁用成员才能走到"解除引用"那一步
    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "disabled"})
    assert r.status_code in (200, 204), r.text
    assert _user_row(client, headers, uid)["team_id"] == team_id, "前置: 禁用不该改团队"

    r = client.delete(f"/api/admin/teams/{team_id}", headers=headers)
    assert r.status_code in (200, 204), r.text

    assert _user_row(client, headers, uid)["team_id"] is None, (
        "团队被删后, 已禁用成员的 team_id 必须被置空 —— "
        "否则就是悬空引用(选择器显示裸 id, 保存时还把它写回)"
    )


def test_delete_team_really_removes_the_team(headers, app_with_admin):
    """删完团队, 它确实不在列表里了 (断言回读, 不看状态码)。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers, "e2e_team_foxtrot")
    uid = _make_user(client, headers, "member_of_deleted_team", team_id=team_id)
    client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "disabled"})

    r = client.delete(f"/api/admin/teams/{team_id}", headers=headers)
    assert r.status_code in (200, 204), r.text

    teams = client.get("/api/admin/teams", headers=headers).json()["teams"]
    assert team_id not in [t["id"] for t in teams], "团队必须真的被删掉"


def test_delete_team_still_blocks_active_members(headers, app_with_admin):
    """active 成员依然挡住删除 —— 这条语义不能被"解除引用"改动掉。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers, "e2e_team_golf")
    _make_user(client, headers, "active_member_user", team_id=team_id)

    r = client.delete(f"/api/admin/teams/{team_id}", headers=headers)
    assert r.status_code == 409, f"团队有 active 成员应 409, 实际 {r.status_code} {r.text}"

    teams = client.get("/api/admin/teams", headers=headers).json()["teams"]
    assert team_id in [t["id"] for t in teams], "被拒绝的删除不能把团队删掉"


def test_delete_unknown_team_returns_404(headers, app_with_admin):
    """删一个不存在的团队 → 404, 不是 200。

    否则"删了一个不存在的团队"与"删成功了"在响应上完全一样。
    """
    client, _ = app_with_admin
    r = client.delete("/api/admin/teams/team_never_existed", headers=headers)
    assert r.status_code == 404, f"不存在的团队应 404, 实际 {r.status_code} {r.text}"


def test_deleted_team_cannot_be_reassigned(headers, app_with_admin):
    """⭐ 闭环: 团队被删后, 它的 id 再也写不进用户 (悬空引用不能重建)。"""
    client, _ = app_with_admin
    team_id = _make_team(client, headers, "e2e_team_hotel")
    uid = _make_user(client, headers, "reassign_after_delete", team_id=team_id)
    client.put(f"/api/admin/users/{uid}", headers=headers, json={"status": "disabled"})

    r = client.delete(f"/api/admin/teams/{team_id}", headers=headers)
    assert r.status_code in (200, 204), r.text

    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"team_id": team_id})
    assert r.status_code == 400, (
        f"已删除的团队不能再被挂到用户上, 实际 {r.status_code} {r.text}"
    )
    assert _user_row(client, headers, uid)["team_id"] is None
