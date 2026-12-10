"""
================================================================
模块名: tests/test_user_repo.py
作用: user_repo 在 **PostgreSQL** 上的行为（切片 5.3 迁移后的真库验收）
级别: L0 单元测试（打真库）
================================================================
设计思路:
1. ⭐ 这些用例打的是**真 PG**（dbx.connect()），不是 SQLite 替身 ——
   迁移期最容易漏的就是"SQLite 语义悄悄换成 PG 语义"的漂移
   （boolean 列 / timestamptz / 大小写），替身库照不出来。
2. ⭐ 每个用例造的数据都带**唯一前缀**，并在 finally 里删掉 ——
   不碰库里任何既有业务数据（真库里 users/roles 目前是空的，
   但"测试不假设库是空的"是纪律，不是运气）。
3. ⭐ 收尾关掉连接池：conftest 每个用例前后都会清 sys.modules 里的 app.*,
   池是模块级单例 ⇒ 不关就会在真库上留一堆连接（PG max_connections=100）。
================================================================
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest


@pytest.fixture(autouse=True)
def _close_pg_pools():
    """用例结束关掉连接池（conftest 会清 app.* ⇒ 池不会被复用）。"""
    yield
    from app.storage.pool import close_pools

    close_pools()


@pytest.fixture
def pg():
    """一条真 PG 连接（用例自己造的数据自己删）。"""
    from app.storage import dbx

    conn = dbx.connect()
    yield conn
    conn.close()


def _unique(prefix: str) -> str:
    """唯一名（避免用例之间互相踩数据）。"""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _delete_user(conn, user_id: str) -> None:
    conn.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()


# ============================================================
# T1 建号 / 查号 的往返
# ============================================================


def test_create_user_roundtrip(pg):
    """建号后能按 username 查回来，且字段形状与 SQLite 时代**逐字一致**。"""
    from app.auth import user_repo

    username = _unique("ut_user")
    user_id = user_repo.create_user(username, "hash-x", team_id="team_default")
    try:
        user = user_repo.get_user_by_username(username)
        assert user is not None, "刚建的号查不到"
        assert user["id"] == user_id
        assert user["username"] == username
        assert user["password_hash"] == "hash-x"
        assert user["status"] == "active"
        assert user["team_id"] == "team_default"
        # ⭐ PG 里 must_change_password 是 boolean ⇒ 读出来就是 True/False
        assert user["must_change_password"] is False
        # ⭐ created_at/updated_at 仍是**文本**（旧实现存的就是 ISO 文本，
        #   形状不变 ⇒ 下游不必多一处类型分支）
        assert isinstance(user["created_at"], str)
        assert isinstance(user["updated_at"], str)
        assert user["created_at"].startswith("20")
    finally:
        _delete_user(pg, user_id)


def test_must_change_password_is_written_as_boolean(pg):
    """⭐ 写侧必须写 True/False —— PG 的 boolean 列塞不进 1/0。"""
    from app.auth import user_repo

    username = _unique("ut_mcp")
    user_id = user_repo.create_user(username, "hash-x", must_change_password=True)
    try:
        user = user_repo.get_user_by_username(username)
        assert user is not None
        assert user["must_change_password"] is True
        # 底层列的类型也确认一下（不是 1/0）
        row = pg.execute(
            "SELECT must_change_password FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        assert row[0] is True, f"底层列读出来应是 bool，实际 {row[0]!r}"
    finally:
        _delete_user(pg, user_id)


def test_get_user_by_id(pg):
    from app.auth import user_repo

    username = _unique("ut_byid")
    user_id = user_repo.create_user(username, "hash-x")
    try:
        user = user_repo.get_user_by_id(user_id)
        assert user is not None
        assert user["username"] == username
        assert user_repo.get_user_by_id("user_not_exist_xyz") is None
    finally:
        _delete_user(pg, user_id)


def test_duplicate_username_raises_integrity_error(pg):
    """重名 ⇒ 唯一约束挡下（业务语义不变：仍是 DBError 家族）。"""
    from app.auth import user_repo
    from app.storage import dbx

    username = _unique("ut_dup")
    user_id = user_repo.create_user(username, "hash-x")
    try:
        with pytest.raises(dbx.IntegrityError):
            user_repo.create_user(username, "hash-y")
    finally:
        _delete_user(pg, user_id)


# ============================================================
# T2 用户-角色绑定
# ============================================================


def test_role_binding_is_idempotent(pg):
    """同一 (user_id, role_id) 只落一行（INSERT OR IGNORE ⇒ ON CONFLICT DO NOTHING）。"""
    from app.auth import user_repo

    username = _unique("ut_bind")
    user_id = user_repo.create_user(username, "hash-x", role_ids=["role_a", "role_a"])
    try:
        assert user_repo.get_user_roles(user_id) == ["role_a"]
    finally:
        _delete_user(pg, user_id)


def test_role_binding_can_read_back_multiple_roles(pg):
    from app.auth import user_repo

    username = _unique("ut_bind2")
    user_id = user_repo.create_user(username, "hash-x", role_ids=["role_a", "role_b"])
    try:
        assert sorted(user_repo.get_user_roles(user_id)) == ["role_a", "role_b"]
    finally:
        _delete_user(pg, user_id)


# ============================================================
# T3 改密
# ============================================================


def test_update_password_hash_clears_must_change_password(pg):
    """改密后必须_change_password 变 False（PG boolean ⇒ 不能写 0）。"""
    from app.auth import user_repo

    username = _unique("ut_pwd")
    user_id = user_repo.create_user(username, "hash-x", must_change_password=True)
    try:
        user_repo.update_password_hash(user_id, "hash-new")
        user = user_repo.get_user_by_username(username)
        assert user is not None
        assert user["password_hash"] == "hash-new"
        assert user["must_change_password"] is False
    finally:
        _delete_user(pg, user_id)


# ============================================================
# T4 引用 → 显示名（两套口径）
# ============================================================


def test_resolve_display_names_accepts_both_calibers(pg):
    """⭐ 存量存 username / 新数据存 user_id —— 两套口径都必须解析得出。"""
    from app.auth import user_repo

    username = _unique("ut_disp")
    user_id = user_repo.create_user(username, "hash-x")
    try:
        out = user_repo.resolve_user_display_names([user_id, username])
        assert out.get(user_id) == username
        assert out.get(username) == username
    finally:
        _delete_user(pg, user_id)


def test_resolve_display_names_unknown_ref_is_absent(pg):
    """解析不出来的不进映射（不编名字）。"""
    from app.auth import user_repo

    out = user_repo.resolve_user_display_names(["no_such_user_xyz"])
    assert "no_such_user_xyz" not in out
    assert user_repo.resolve_user_display_names([]) == {}


# ============================================================
# T5 角色引用 → 角色显示名
# ============================================================


def test_get_role_labels_resolves_both_id_and_name(pg):
    """⭐ id 与 name 两套引用都能解析出显示名（系统角色用短名、自定义角色用 id）。"""
    from app.auth import user_repo

    role_id = _unique("role")
    name = _unique("rolename")
    pg.execute(
        "INSERT INTO roles (id, name, description, is_system, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (role_id, name, "测试角色", False, datetime.now(UTC)),
    )
    pg.commit()
    try:
        out = user_repo.get_role_labels([role_id, name])
        assert out.get(role_id) == name
        assert out.get(name) == name
    finally:
        pg.execute("DELETE FROM roles WHERE id = ?", (role_id,))
        pg.commit()


def test_get_role_labels_falls_back_to_the_ref_itself(pg):
    """查不到就回落到引用本身 —— 绝不编一个名字出来。"""
    from app.auth import user_repo

    out = user_repo.get_role_labels(["role_not_exist_xyz"])
    assert out == {"role_not_exist_xyz": "role_not_exist_xyz"}
