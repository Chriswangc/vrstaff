"""
================================================================
模块名: tests/test_vector_store_contract.py
作用: 向量层（pgvector）**契约守卫** —— 守切片 5 引入的语义不变量
级别: 切片 5 · 存储层迁移
================================================================

为什么要有这条守卫:
  切片 5 把向量库从 Milvus 换成 PostgreSQL + pgvector。迁移里最容易出的事
  不是"写不出来"，而是**语义悄悄漂了** —— 而漂了的形态几乎都是
  "看起来在工作，实际没生效"：

  · 过滤条件里的值被拼进 SQL 字符串 ⇒ 注入面 + 值里带引号就炸；
  · 不支持的操作符被**静默跳过** ⇒ 过滤看起来生效了，实际全放行
    （Milvus 侧 `_to_milvus_filter` 就是这么写的，本项目为此吃过亏）；
  · 字段名不受白名单约束 ⇒ 拼出来的 SQL 列名不存在 ⇒ 报错或全表扫；
  · bool 被转成 0/1 ⇒ 与 boolean 列的类型语义打架
    （历史上有过"解析得过但永不匹配"）；
  · 向量字面量被截断精度 ⇒ 不同块的向量变得几乎一样 ⇒ 召回排序失真。

⭐ 这条守卫是**纯函数级**的（不需要 PG 也不需要模型）⇒ 单测秒级跑完；
  需要真库的断言在 `tests/test_vector_store_pg_integration.py`。

⚠️ 自证红探针：`scripts/dev/probe_vector_store_red.py`
  （每条守卫都必须能变红，否则它是装饰）。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]


# ============================================================
# 过滤编译（app/storage/ports.py::build_where_clause）
# ============================================================


def test_where_none_or_empty_yields_no_clause():
    from app.storage.ports import build_where_clause

    assert build_where_clause(None) == ("", [])
    assert build_where_clause({}) == ("", [])


def test_where_equality_uses_placeholder_not_literal_value():
    """⭐ 值必须走参数，不许拼进 SQL 片段。"""
    from app.storage.ports import build_where_clause

    sql, params = build_where_clause({"doc_id": "abc"})
    assert sql == "(doc_id = %s)"
    assert params == ["abc"]
    assert "abc" not in sql, "值被拼进 SQL 了 ⇒ 注入面"


def test_where_in_uses_any_with_list_param():
    from app.storage.ports import build_where_clause

    sql, params = build_where_clause({"doc_id": {"$in": ["a", "b"]}})
    assert sql == "(doc_id = ANY(%s))"
    assert params == [["a", "b"]], "$in 的参数必须是**列表**（= ANY 的入参形态）"


def test_where_injection_payload_stays_in_params():
    """⚠️ 带引号/注入串的值必须原样进参数，不得影响 SQL 结构。"""
    from app.storage.ports import build_where_clause

    payload = "x' OR 1=1 --"
    sql, params = build_where_clause({"doc_id": payload})
    assert payload not in sql
    assert params == [payload]


def test_unknown_operator_raises_instead_of_silently_skipping():
    """⭐ 静默跳过过滤条件 = "看起来在过滤、实际全放行" ⇒ 必须报错。"""
    from app.storage.ports import build_where_clause

    with pytest.raises(ValueError):
        build_where_clause({"chunk_index": {"$regex": ".*"}})


def test_comparison_operators_are_supported_and_parameterized():
    """迁移后**多支持**了比较类操作符（Milvus 侧会静默跳过它们）。

    ⚠️ 支持它们是"能力变强"，但**必须参数化** —— 值不许进 SQL 字符串。
    """
    from app.storage.ports import build_where_clause

    sql, params = build_where_clause({"chunk_index": {"$gte": 3}})
    assert sql == "(chunk_index >= %s)"
    assert params == [3]


def test_unknown_field_raises_instead_of_building_bogus_sql():
    """⭐ 字段名白名单：否则会拼出根本不存在的列名。"""
    from app.storage.ports import build_where_clause

    with pytest.raises(ValueError):
        build_where_clause({"definitely_not_a_column": "x"})


def test_boolean_value_passes_through_as_boolean():
    """⭐ bool 保持 bool（不转 0/1）—— 与 PG 原生 boolean 列对齐。"""
    from app.storage.ports import build_where_clause

    sql, params = build_where_clause({"is_public": True})
    assert sql == "(is_public = %s)"
    assert params == [True]
    assert isinstance(params[0], bool)


def test_multiple_conditions_are_anded_with_params_in_order():
    from app.storage.ports import build_where_clause

    sql, params = build_where_clause({"doc_id": "d1", "is_public": False})
    assert sql == "(doc_id = %s AND is_public = %s)"
    assert params == ["d1", False]


# ============================================================
# 向量字面量与元数据拆分（app/knowledge/retrieval/vector_store.py）
# ============================================================


def test_vector_literal_keeps_full_precision():
    """⭐ 截断精度会让不同块的向量变得几乎一样 ⇒ 召回排序失真。"""
    from app.knowledge.retrieval.vector_store import _to_vector_literal

    v = [0.123456789012345, 1e-9, 0.5]
    literal = _to_vector_literal(v)
    assert literal.startswith("[") and literal.endswith("]")
    for value in v:
        assert repr(value) in literal, f"精度被截断了: {value!r} 不在 {literal!r} 里"


def test_vector_literal_shape_is_parsable_by_pgvector():
    """pgvector 的文本输入格式：[x,y,z]，逗号分隔、无空格。"""
    from app.knowledge.retrieval.vector_store import _to_vector_literal

    literal = _to_vector_literal([1.0, -0.5, 0.25])
    assert literal == "[1.0,-0.5,0.25]"


def test_split_metadata_puts_permission_columns_in_real_columns():
    """⭐ 权限维度必须落**真列**（可过滤、可索引），其余进 jsonb 兜底。"""
    from app.knowledge.retrieval.vector_store import _split_metadata

    cols, rest = _split_metadata(
        {
            "doc_id": "d1",
            "is_public": True,
            "security_level": "public",
            "question": "怎么申请年假？",
            "tags": ["hr", "leave"],
        }
    )
    assert cols["doc_id"] == "d1"
    assert cols["is_public"] is True
    assert cols["security_level"] == "public"
    assert "question" not in cols
    assert rest["question"] == "怎么申请年假？"
    assert rest["tags"] == ["hr", "leave"]


def test_row_to_vector_row_shape():
    """行式结果的四要素：id / document / distance / metadata。"""
    from app.knowledge.retrieval.vector_store import _row_to_vector_row

    row = (
        "d1_chunk_0",
        "正文内容",
        "d1",
        "文档名",
        0,
        "u1",
        "team_default",
        True,
        "published",
        "public",
        {"question": "q"},
        0.25,
    )
    out = _row_to_vector_row(row)
    assert out["id"] == "d1_chunk_0"
    assert out["document"] == "正文内容"
    assert out["distance"] == 0.25
    assert out["metadata"]["doc_id"] == "d1"
    assert out["metadata"]["question"] == "q", "jsonb 兜底字段要并进 metadata"


# ============================================================
# 依赖面：新路径不许再碰 Milvus
# ============================================================


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.mark.parametrize(
    "rel",
    [
        "app/knowledge/retrieval/vector_store.py",
        "app/agent/kernel/knowledge.py",
        "app/storage/ports.py",
    ],
)
def test_migrated_modules_do_not_import_milvus(rel: str):
    """⭐ 迁过的模块不许再 import pymilvus / chroma_store。

    ⚠️ 这条不是"洁癖"：Milvus 的集合名模型（多集合 + 名字拼接）已经退役，
       任何残留 import 都可能让**半迁移**的代码复活旧口径
       （写全局 documents / 读 <pack>__user_documents 那种不一致）。
    """
    path = _BACKEND / rel
    imported = _imported_modules(path)
    assert "pymilvus" not in imported, f"{rel} 还在 import pymilvus"
    assert "chroma_store" not in imported, f"{rel} 还在 import chroma_store"
