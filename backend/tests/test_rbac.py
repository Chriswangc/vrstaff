"""
================================================================
测试: rbac / document_permissions / retrieval_filter 三类核心场景
（红: app.rbac / app.permissions 模块尚未实现, 预期 ImportError）
================================================================
对应规约: specs/auth-permissions-spec.md 第 1.3 + 第 2.2 + 第 2.3 + 第 2.4
"""

import os
import sys
import uuid
from datetime import UTC, datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture(autouse=True)
def _close_pg_pools():
    """用例结束关掉连接池（conftest 会清 app.* ⇒ 池不会被复用）。"""
    yield
    from app.storage.pool import close_pools

    close_pools()


@pytest.fixture
def pg():
    """一条真 PG 连接（用例自己造的角色/权限自己删）。"""
    from app.storage import dbx

    conn = dbx.connect()
    yield conn
    conn.close()


def _unique(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


# ============================================================
# T1 RBAC: 角色聚合权限
# ============================================================

def test_admin_role_has_all_permissions():
    """admin 角色聚合后应包含所有 doc:read:* 密级权限"""
    from app.rbac import get_user_permissions
    perms = get_user_permissions(user_roles=["admin"])
    assert "doc:read:public" in perms
    assert "doc:read:internal" in perms
    assert "doc:read:confidential" in perms
    assert "user:manage" in perms


def test_viewer_role_lacks_internal():
    """viewer 角色只能读 public, 不能读 internal/confidential"""
    from app.rbac import get_user_permissions
    perms = get_user_permissions(user_roles=["viewer"])
    assert "doc:read:public" in perms
    assert "doc:read:internal" not in perms
    assert "doc:read:confidential" not in perms


def test_editor_role_has_write_but_not_delete_any():
    """editor 可上传 + 删自己 + 发布, 但不能删任意文档"""
    from app.rbac import get_user_permissions
    perms = get_user_permissions(user_roles=["editor"])
    assert "doc:write" in perms
    assert "doc:delete:own" in perms
    assert "doc:delete:any" not in perms
    assert "doc:publish" in perms


def test_multi_role_permission_union():
    """用户拥有多个角色时, 权限取并集"""
    from app.rbac import get_user_permissions
    perms = get_user_permissions(user_roles=["viewer", "editor"])
    assert "doc:read:public" in perms
    assert "doc:read:internal" in perms  # 来自 editor
    assert "doc:write" in perms
    assert "doc:delete:any" not in perms  # 仍不可


# ============================================================
# T7 自定义角色的权限来自 role_permissions 表（切片 5.3 · 真 PG）
# ============================================================
#
# ⭐ 为什么单独一节: 8-M 修的就是"自定义角色存了矩阵但鉴权不认"。
#   那条链路的末端是 role_permissions → permissions 的 JOIN,
#   迁移到 PG 后这条 JOIN 必须**真的能跑通**（而不是 SQLite 替身照一遍）。
#   造的数据带唯一前缀, finally 里删掉 —— 不碰库里既有业务数据。


def _seed_custom_role(conn, role_id: str, name: str, code: str) -> None:
    """造一个自定义角色 + 一个权限码 + 它们的关联行。"""
    conn.execute(
        "INSERT INTO roles (id, name, description, is_system, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (role_id, name, "测试角色", False, datetime.now(UTC)),
    )
    conn.execute(
        "INSERT INTO permissions (id, code, description, category) VALUES (?, ?, ?, ?)",
        (f"perm_{role_id}", code, "测试权限", "test"),
    )
    conn.execute(
        "INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
        (role_id, f"perm_{role_id}"),
    )
    conn.commit()


def _drop_custom_role(conn, role_id: str) -> None:
    conn.execute("DELETE FROM role_permissions WHERE role_id = ?", (role_id,))
    conn.execute("DELETE FROM permissions WHERE id = ?", (f"perm_{role_id}",))
    conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
    conn.commit()


def test_t7_custom_role_permissions_come_from_the_table(pg):
    """⭐ 自定义角色的权限码必须从 role_permissions 表现查出来。"""
    from app.rbac import resolve_user_permissions

    role_id = _unique("role")
    name = _unique("rolename")
    code = _unique("code")
    _seed_custom_role(pg, role_id, name, code)
    try:
        assert resolve_user_permissions([name]) == {code}
        assert resolve_user_permissions([role_id]) == {code}
    finally:
        _drop_custom_role(pg, role_id)


def test_t7_system_role_row_returns_code_constant(pg):
    """⭐ is_system 的角色: 返回**代码常量**（表里的历史行不参与鉴权）。

    判据是"返回空集而不是 None" —— None 表示"这个角色在库里查不到",
    空集表示"查到了、且它是系统角色 ⇒ 走常量"。
    """
    from app.rbac import _db_role_permissions

    role_id = _unique("role")
    name = _unique("sysrole")
    pg.execute(
        "INSERT INTO roles (id, name, description, is_system, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (role_id, name, "系统角色", True, datetime.now(UTC)),
    )
    pg.commit()
    try:
        assert _db_role_permissions(name) == set()
    finally:
        pg.execute("DELETE FROM roles WHERE id = ?", (role_id,))
        pg.commit()


def test_t7_unknown_role_returns_none(pg):
    """查不到的角色 ⇒ None（调用方据此走兜底，而不是 403）。"""
    from app.rbac import _db_role_permissions

    assert _db_role_permissions("role_not_exist_xyz") is None


# ============================================================
# T2 文档权限校验链 (4 级优先级)
# ============================================================

def make_doc(**overrides):
    """构造测试用 Document 字典"""
    base = {
        "id": "doc_test",
        "author_id": "user_alice",
        "team_id": "team_dev",
        "is_public": False,
        "status": "published",
        "read_deny_user": [],
        "security_level": "public",
    }
    base.update(overrides)
    return base


def test_check_deny_list_blocks_first():
    """黑名单命中 = 最高优先级, 即使 is_public=True 也要拒绝"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(is_public=True, read_deny_user=["user_eve"])
    user = {"id": "user_eve", "roles": ["admin"], "team_id": "team_other"}
    allowed, reason = check_document_permission(doc, user)
    assert allowed is False
    assert reason == "denied"


def test_check_security_level_blocks_viewer_from_internal():
    """viewer 没有 doc:read:internal 权限 → confidential/internal 文档拒绝"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(security_level="internal", is_public=True)
    user = {"id": "u1", "roles": ["viewer"], "team_id": "t"}
    allowed, reason = check_document_permission(doc, user)
    assert allowed is False
    assert "security_level" in reason


def test_check_status_draft_only_for_author():
    """draft 文档: 仅 author 或 admin 可见"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(status="draft")
    author = {"id": "user_alice", "roles": ["editor"], "team_id": "team_dev"}
    other = {"id": "user_other", "roles": ["editor"], "team_id": "team_dev"}
    admin = {"id": "user_admin", "roles": ["admin"], "team_id": "team_other"}

    assert check_document_permission(doc, author)[0] is True
    assert check_document_permission(doc, other)[0] is False
    assert check_document_permission(doc, admin)[0] is True


def test_check_status_archived_only_for_admin():
    """archived 文档: 仅 admin 可访问"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(status="archived")
    editor = {"id": "u1", "roles": ["editor"], "team_id": "team_dev"}
    admin = {"id": "admin", "roles": ["admin"], "team_id": "team_x"}
    assert check_document_permission(doc, editor)[0] is False
    assert check_document_permission(doc, admin)[0] is True


def test_check_team_scope_allows_same_team():
    """非公开 + 同团队 → ALLOW"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(is_public=False, team_id="team_dev")
    user = {"id": "u1", "roles": ["viewer"], "team_id": "team_dev"}
    allowed, _ = check_document_permission(doc, user)
    assert allowed is True


def test_check_is_public_allows_any_authenticated_user():
    """is_public=True + 有对应密级权限 → ALLOW (无论团队/作者)"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(is_public=True, security_level="public", team_id="team_x", author_id="user_other")
    user = {"id": "u1", "roles": ["viewer"], "team_id": "team_other"}
    allowed, _ = check_document_permission(doc, user)
    assert allowed is True


def test_priority_deny_beats_security_level():
    """黑名单命中时, 即使有 confidential 权限也要拒绝"""
    from app.permissions.checker import check_document_permission
    doc = make_doc(security_level="confidential", is_public=True,
                   read_deny_user=["u_admin"])
    user = {"id": "u_admin", "roles": ["admin"], "team_id": "t"}
    allowed, reason = check_document_permission(doc, user)
    assert allowed is False
    assert reason == "denied"


# ============================================================
# T3 检索侧推过滤 (计算 permitted_doc_ids)
# ============================================================

def test_compute_permitted_doc_ids_excludes_deny():
    """黑名单文档必须排除, 即使其他规则允许"""
    from app.permissions.retrieval_filter import compute_permitted_doc_ids

    docs = [
        {"id": "d1", "is_public": True, "team_id": "t",
         "author_id": "other", "status": "published",
         "read_deny_user": ["u1"], "security_level": "public"},
        {"id": "d2", "is_public": True, "team_id": "t",
         "author_id": "other", "status": "published",
         "read_deny_user": [], "security_level": "public"},
    ]
    user = {"id": "u1", "roles": ["viewer"], "team_id": "t"}
    permitted = compute_permitted_doc_ids(docs, user)
    assert "d1" not in permitted
    assert "d2" in permitted


def test_compute_permitted_doc_ids_excludes_draft():
    """draft 文档对非作者不可见, 应排除"""
    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    docs = [
        {"id": "draft_doc", "is_public": False, "team_id": "team_dev",
         "author_id": "user_other", "status": "draft",
         "read_deny_user": [], "security_level": "public"},
    ]
    user = {"id": "u1", "roles": ["editor"], "team_id": "team_dev"}
    permitted = compute_permitted_doc_ids(docs, user)
    assert "draft_doc" not in permitted


def test_compute_permitted_doc_ids_respects_security_level():
    """viewer 看不到 internal/confidential 文档"""
    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    docs = [
        {"id": "pub", "is_public": True, "team_id": "t", "author_id": "x",
         "status": "published", "read_deny_user": [], "security_level": "public"},
        {"id": "internal_doc", "is_public": True, "team_id": "t", "author_id": "x",
         "status": "published", "read_deny_user": [], "security_level": "internal"},
        {"id": "conf_doc", "is_public": True, "team_id": "t", "author_id": "x",
         "status": "published", "read_deny_user": [], "security_level": "confidential"},
    ]
    user = {"id": "u1", "roles": ["viewer"], "team_id": "t"}
    permitted = compute_permitted_doc_ids(docs, user)
    assert permitted == ["pub"]


# ============================================================
# T4 ChromaDB where 下推 (检索阶段鉴权)
# ============================================================
#
# ⚠️ 原 build_chroma_where_filter 的用例已删除。
# 该函数是 test-only 死代码: 生产路径不调用它, where 构造内联在
# graph_rag.hybrid_retrieve, 且内联版多了"空集直接 continue"的短路。
# 下推行为改由 tests/test_permissions_semantics.py 直接打
# hybrid_retrieve 断言（打的是生产真正执行的代码, 不是替身）。


# ============================================================
# T5 Neo4j 图谱鉴权下推 —— 已删除的 test-only helper
# ============================================================
#
# ⚠️ 这里原有两条测试, 断言 build_neo4j_doc_where_clause /
#    build_neo4j_entity_cypher 生成的 Cypher 字符串。那两个 helper 从来没有
#    生产调用方: 真正的下推是 kg/queries.py 与 graph_rag.py 里**内联**实现的,
#    与 helper 的字符串按构造就不一致。测试绿着, 而它守的代码一行都不跑。
#
#    与下面 T6 的 secondary_validate_chunks 是同一类: test-only 代码 + 守它的测试。
#    已连同 helper 一并删除(2026-09-30)。若将来把内联查询收敛成 helper,
#    应补**行为**测试(真的跑一次带权限的图查询), 而不是断言字符串包含某段文本。


# ============================================================
# T6 二次兜底校验 (防御引擎绕过)
# ============================================================
#
# ⚠️ 原 secondary_validate_chunks 的用例已删除 —— 该函数同样是 test-only
# 死代码, 且**语义是错的**: 它按 c.get("doc_id") 过滤, 依赖 metadata;
# 而降级写入时 metadata 可能缺失(graph_rag 自己的注释就写了这一点),
# 此时有权访问的 chunk 会被静默丢弃(假阴性)。
# 生产实现从恒存在的分块 id 字符串取 owner, 不依赖 metadata。
# 该行为的可执行定义见 tests/test_permissions_semantics.py。
