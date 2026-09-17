"""
================================================================
测试: rbac / document_permissions / retrieval_filter 三类核心场景
（红: app.rbac / app.permissions 模块尚未实现, 预期 ImportError）
================================================================
对应规约: specs/auth-permissions-spec.md 第 1.3 + 第 2.2 + 第 2.3 + 第 2.4
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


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

def test_build_chroma_where_filter():
    """检索前应构造 where 过滤: doc_id IN permitted_doc_ids"""
    from app.permissions.retrieval_filter import build_chroma_where_filter
    where = build_chroma_where_filter(
        permitted_doc_ids=["d1", "d2", "d3"],
    )
    assert where == {"doc_id": {"$in": ["d1", "d2", "d3"]}}


def test_build_chroma_where_filter_empty():
    """permitted_doc_ids 为空时返回不允许任何文档的过滤器"""
    from app.permissions.retrieval_filter import build_chroma_where_filter
    where = build_chroma_where_filter(permitted_doc_ids=[])
    # 空集合的 $in 应该匹配不到任何 doc
    assert where == {"doc_id": {"$in": []}}


# ============================================================
# T5 Neo4j 图谱鉴权下推 (Cypher WHERE 条件)
# ============================================================

def test_build_cypher_where_for_documents():
    """Document 节点的 Cypher WHERE 必须包含 permitted_doc_ids + 黑名单排除"""
    from app.permissions.retrieval_filter import build_neo4j_doc_where_clause

    where, params = build_neo4j_doc_where_clause(
        permitted_doc_ids=["d1", "d2"],
        user_id="user_eve",
    )
    # 黑名单 JSON 包含 user_id 排除
    assert "user_eve" in params.get("user_id", "") or "user_eve" in str(params)
    # permitted_doc_ids 必须在 params
    assert "permitted_doc_ids" in params
    assert set(params["permitted_doc_ids"]) == {"d1", "d2"}


def test_build_cypher_for_entity_source_doc_filter():
    """Entity 节点查询: ANY source_doc_ids IN permitted_doc_ids"""
    from app.permissions.retrieval_filter import build_neo4j_entity_cypher

    cypher, params = build_neo4j_entity_cypher(
        permitted_doc_ids=["d1"],
        user_id="u1",
    )
    # 必须包含 source_doc_ids ANY 子句
    assert "source_doc_ids" in cypher
    assert "ANY" in cypher.upper()
    # 黑名单排除必须存在
    assert "read_deny_user" in cypher or "deny" in cypher.lower()


# ============================================================
# T6 二次兜底校验 (防御引擎绕过)
# ============================================================

def test_secondary_validation_drops_unauthorized_chunk():
    """召回结果二次校验: 任何不在 permitted_doc_ids 的 chunk 必须丢弃"""
    from app.permissions.retrieval_filter import secondary_validate_chunks

    chunks = [
        {"doc_id": "d1", "content": "ok"},
        {"doc_id": "d_evil", "content": "leaked"},  # 不在白名单
    ]
    permitted = ["d1"]
    validated = secondary_validate_chunks(chunks, permitted)
    assert len(validated) == 1
    assert validated[0]["doc_id"] == "d1"


def test_secondary_validation_empty_chunks():
    """空召回结果必须返回空, 不能抛异常"""
    from app.permissions.retrieval_filter import secondary_validate_chunks
    validated = secondary_validate_chunks([], ["d1"])
    assert validated == []
