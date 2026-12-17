"""
================================================================
守卫: 领域包的**存储命名空间**必须按包 id 隔离
================================================================

背景(规约决策 47/48, ADR-0006):
    存储按包 id 划命名空间 —— 向量集合、BM25 索引、图谱节点、文档行。
    切换领域包后, 上一个包的数据**惰性留存**, 但**不会被检索到**。

为什么这条必须是一条守卫(而不是"实现时注意一下"):
    命名空间串错的症状是**静默的** —— 两个包写进同一个集合,
    查询时照样返回结果、照样有引用溯源、界面一切正常,
    只是**混进了另一个垂类的内容**。没有任何地方会报错。
    ⇒ "切包不串味"这件事必须由测试**主动证明**, 而不是靠人记得。

本守卫钉住四条性质:
    1. 包 id → 存储位置的映射是**确定的**（不依赖当前工作目录/环境）。
    2. 两个不同的包 ⇒ 集合名/索引路径/库文件**互不相同**（不撞名）。
    3. 包 id **不能**含路径分隔符（否则能写到别的目录里去 = 路径穿越）。
    4. BM25 索引路径**按包派生**（不是机器级常量）——
       否则换包会覆盖上一个包的索引 ⇒ 旧包的词条进了新包 ⇒ 串味。

⚠️ 与"数据根单一真相源"守卫（tests/test_data_root_single_source.py）的关系:
    那条守"根是整棵树的权威"; 本条守"根之下还要按包分一层"。
    两条是**叠加**的, 不是重复的 —— 后者只钉包维度。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    """函数内 import（conftest 会清 sys.modules 里的 app.*）。

    ⚠️ 顶层 import 会拿到**旧类对象** ⇒ isinstance / pytest.raises 恒失败
       （症状：整片红，单独看每条像对的）。
    """
    from app.packs import storage

    return storage


# ========== 性质 1: 映射是确定的 ==========


def test_paths_are_under_root_packs_namespace():
    """包级路径一律落在 `<root>/packs/<pack_id>/` 之下。"""
    s = _api()
    root = "C:/data"
    paths = s.pack_paths(root, "it_support")
    for key in ("bm25", "sqlite", "checkpoint"):
        p = Path(paths[key])
        assert p.is_relative_to(Path(root) / "packs" / "it_support"), (
            f"{key} 没落在包的命名空间里: {p}"
        )


def test_collection_name_is_pack_prefixed():
    """集合名 = `<pack_id>__<base>`。"""
    s = _api()
    assert s.collection_name("it_support", "documents") == "it_support__documents"


def test_collection_name_separator_cannot_collide():
    """⭐ 双下划线分隔符不可被包 id 的单下划线"伪装"。

    为什么这条重要: 包 id 允许含 `_`（如 `it_support`）。
    若分隔符是单下划线, 包 `it` 的 `support_documents` 与
    包 `it_support` 的 `documents` 会**撞名** —— 而撞名不会报错,
    只会让两个包的数据互相可见。
    """
    s = _api()
    a = s.collection_name("it_support", "documents")
    b = s.collection_name("it", "support_documents")
    assert a != b, (
        f"两个不同包撞了同一个集合名: {a!r} —— "
        "分隔符必须让包 id 与 base 名之间的边界不可伪装"
    )


# ========== 性质 2: 两个包互不撞名 ==========


def test_two_packs_never_share_storage():
    """⭐ 核心性质：两个包的四类存储位置全部不同。"""
    s = _api()
    root = "C:/data"
    a = s.pack_paths(root, "it_support")
    b = s.pack_paths(root, "hr")
    assert a["bm25"] != b["bm25"]
    assert a["sqlite"] != b["sqlite"]
    assert a["checkpoint"] != b["checkpoint"]
    assert (
        s.collection_name("it_support", "documents")
        != s.collection_name("hr", "documents")
    )


def test_same_pack_same_paths():
    """同一个包 ⇒ 同一个位置（幂等，不是每次随机）。"""
    s = _api()
    a = s.pack_paths("C:/data", "it_support")
    b = s.pack_paths("C:/data", "it_support")
    assert a == b


# ========== 性质 3: 包 id 不可穿越路径 ==========


def test_pack_id_rejects_path_traversal():
    """含路径分隔符/相对路径段的包 id 必须被拒绝。"""
    s = _api()
    for bad in ("../evil", "a/b", "a\\b", "/abs", "..", "IT", "a b", ""):
        try:
            s.assert_pack_id(bad)
        except ValueError:
            continue
        raise AssertionError(f"非法的包 id {bad!r} 被放行了 —— 它能写到别的目录里去")


def test_pack_id_rejects_trailing_newline():
    """⚠️ 尾随换行必须被拒。

    为什么这条单列: `re.match(r"^[a-z][a-z0-9_]*$", "it_support\\n")`
    **匹配成功**（`$` 只允许结尾换行之前的那个位置）⇒ 用 `match` 实现的
    校验会把 `it_support\\n` 当成合法 id, 而它会进文件路径与集合名。
    """
    s = _api()
    try:
        s.assert_pack_id("it_support\n")
    except ValueError:
        return
    raise AssertionError("带尾随换行的包 id 被放行了 —— 必须用 fullmatch 而不是 match")


# ========== 性质 4: BM25 索引按包派生 ==========


def test_bm25_index_path_is_pack_scoped(monkeypatch):
    """⭐ BM25 索引路径必须按包分（换包不覆盖旧索引）。"""
    from app.config import Settings

    a = Settings(_env_file=None, VRSTAFF_DATA_DIR="C:/d").BM25_INDEX_PATH
    b = Settings(
        _env_file=None,
        VRSTAFF_DATA_DIR="C:/d",
        VRSTAFF_DOMAIN_PACK="packs/other_demo",
    ).BM25_INDEX_PATH
    assert a != b, "换包后 BM25 索引路径不变 ⇒ 上一个包的词条会进新包"
    assert "equipment_ops" in a and "other_demo" in b


def test_pack_id_is_derived_from_pack_directory_name(monkeypatch):
    """包 id = 包目录名（loader 强制两者一致，config 只是投影它）。"""
    from app.config import Settings

    assert Settings(_env_file=None).PACK_ID == "equipment_ops"
    assert (
        Settings(_env_file=None, VRSTAFF_DOMAIN_PACK="packs/other_demo").PACK_ID == "other_demo"
    )


# ========== 图谱: 参数化的 pack 谓词 ==========


def test_graph_predicate_is_parameterized():
    """⭐ Neo4j 的包过滤必须是**参数化**的，不是把 id 拼进 Cypher。

    为什么: 包 id 是配置，但配置也可能是外部来的；
    拼字符串等于给自己开一个注入面。
    """
    s = _api()
    clause = s.pack_predicate("n")
    assert clause == "n.pack_id = $pack_id", (
        f"图谱包谓词变成了别的形态: {clause!r} —— "
        "调用方必须与它成对传 pack_id 参数"
    )
    assert "equipment_ops" not in clause, "包 id 被拼进了 Cypher —— 那是注入面"


def test_graph_predicate_rejects_bad_alias():
    """别名必须是合法 Cypher 标识符（拼错别名 = 静默查不到）。"""
    s = _api()
    for bad in ("n; MATCH (x) DELETE x", "n x", "", "1n"):
        try:
            s.pack_predicate(bad)
        except ValueError:
            continue
        raise AssertionError(f"非法别名 {bad!r} 被放行了")
