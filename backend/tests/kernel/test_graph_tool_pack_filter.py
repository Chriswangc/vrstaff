"""
================================================================
守卫: `graph_query` 的**包过滤谓词**插在哪（`scope_cypher`）
================================================================
为什么要有这条守卫
------------------
包隔离是图谱路的**承重墙**：谓词 `n.pack_id = $pack_id` 必须**进到查询里**，
否则一个包能查到另一个包的节点。

⚠️ 谓词"进去了"还不够 —— 插**错位置**会让查询**语法错**：
旧实现把谓词插在「**最后一个 RETURN 之前**」⇒ 带 `WITH` 子句的查询变成
`WITH … WHERE n.pack_id = $pack_id RETURN …` ⇒ Neo4j 报
`Invalid input 'WHERE'` ⇒ **一次模型重试 + 一条错误日志**。
（实测事故记录：`docs/baseline/slice1-implementation-status.md` §3.3）

⭐ 判据：**谓词必须挂在第一个 MATCH 的模式之后**（或并进那个 MATCH 已有的
   WHERE 子句）—— 不是"最后一个 RETURN 之前"。

⚠️ 为什么这条守卫以前不存在：`scope_cypher` **一个测试都没有** ⇒
   它的行为（包括这个 bug）没人守。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.agent.kernel.graph_tool import scope_cypher  # noqa: E402


def _pred(cypher: str) -> str:
    """取出谓词所在的片段（便于断言位置）。"""
    return cypher


class TestPackPredicatePlacement:
    """谓词的位置（= 语法正确性的代理判据）。"""

    def test_simple_match_return_gets_a_where_clause(self) -> None:
        cypher = "MATCH (n:Product) RETURN n"
        out = scope_cypher(cypher)
        assert out == "MATCH (n:Product) WHERE n.pack_id = $pack_id RETURN n"

    def test_existing_where_clause_gets_an_and_predicate(self) -> None:
        cypher = "MATCH (n:Product) WHERE n.status = 'active' RETURN n"
        out = scope_cypher(cypher)
        assert out == (
            "MATCH (n:Product) WHERE n.status = 'active' "
            "AND n.pack_id = $pack_id RETURN n"
        )

    def test_with_clause_does_not_swallow_the_predicate(self) -> None:
        """⭐ **回归用例**：带 WITH 的查询里，谓词必须挂在 **MATCH 之后**。

        ⚠️ 旧行为（插在最后一个 RETURN 之前）会得到
        `WITH … WHERE n.pack_id = $pack_id RETURN …` ⇒ **语法错**。
        """
        cypher = "MATCH (n:Product) WITH n RETURN n"
        out = scope_cypher(cypher)
        assert out == "MATCH (n:Product) WHERE n.pack_id = $pack_id WITH n RETURN n"
        # ⭐ 位置判据：谓词的位置必须**早于** WITH
        assert out.index("pack_id") < out.index("WITH")

    def test_with_clause_and_where_clause(self) -> None:
        cypher = "MATCH (n:Product) WHERE n.status = 'x' WITH n RETURN n"
        out = scope_cypher(cypher)
        assert out == (
            "MATCH (n:Product) WHERE n.status = 'x' AND n.pack_id = $pack_id "
            "WITH n RETURN n"
        )

    def test_string_literal_containing_a_keyword_is_not_a_boundary(self) -> None:
        """⚠️ 字面量里的 `RETURN` 不是子句边界。

        Cypher 允许 `MATCH (n {title:'RETURN me'})` ⇒ 不屏蔽字面量的话
        谓词会插到字面量中间 ⇒ 查询坏掉。
        """
        cypher = "MATCH (n:Product {title:'RETURN me'}) RETURN n"
        out = scope_cypher(cypher)
        assert "WHERE n.pack_id = $pack_id" in out
        assert out.index("'RETURN me'") < out.index("WHERE n.pack_id")

    def test_string_literal_containing_a_paren_is_not_a_boundary(self) -> None:
        """⭐⭐ 字面量里的**括号**也不能改写括号深度。

        ⚠️ 为什么这条比上一条更严：子句边界现在**按括号深度**判定
           ⇒ 字面量里的 `)` 会提前把深度减到 0 ⇒ 字面量里的 `WHERE`
           会被当成**顶层**子句边界 ⇒ 谓词插到字面量**里面**。
        ⇒ 所以字面量必须先被屏蔽（`_mask_literals`），
           这条守卫是那一步**真的有用**的证据。
        """
        cypher = "MATCH (n:Product {note:') WHERE'}) RETURN n"
        out = scope_cypher(cypher)
        # ⭐ 谓词必须挂在**顶层**（字面量之外）
        assert "WHERE n.pack_id = $pack_id" in out
        assert out.index("') WHERE'") < out.index("WHERE n.pack_id")
        # ⭐ 字面量原样保留（不因改写而损坏）
        assert "{note:') WHERE'}" in out

    def test_no_match_clause_leaves_the_query_untouched(self) -> None:
        """没有 MATCH ⇒ 不知道谓词该挂哪 ⇒ **原样返回**（不瞎猜）。"""
        cypher = "RETURN 1"
        assert scope_cypher(cypher) == cypher

    def test_explicit_alias_is_respected(self) -> None:
        out = scope_cypher("MATCH (n:Product) RETURN n", alias="n")
        assert "n.pack_id = $pack_id" in out

    def test_optional_match_is_handled(self) -> None:
        out = scope_cypher("OPTIONAL MATCH (n:Product) RETURN n")
        assert out == "OPTIONAL MATCH (n:Product) WHERE n.pack_id = $pack_id RETURN n"

    def test_nested_expression_is_not_a_clause_boundary(self) -> None:
        """⭐⭐ **回归用例**：嵌套表达式里的 `WHERE` **不是**子句边界。

        ⚠️ 实测事故（2026-12-06 真模型档第 2 片日志）：
           模型写的查询是
           `MATCH (p:Product)-[r]-(f:Feature) WHERE any(rel IN r WHERE type(rel) IN [...]) RETURN …`
           ⇒ 不看括号深度的话，"WHERE 子句的结束"被认成**里层**那个 `WHERE`
           ⇒ 谓词插到 `any(...)` **里面**
           ⇒ 生成 `any(rel IN r AND p.pack_id = $pack_id WHERE …)`
           ⇒ Neo4j 报 `Type mismatch: expected Boolean but was Relationship`。
        """
        cypher = (
            "MATCH (p:Product)-[r]-(f:Feature) "
            "WHERE any(rel IN r WHERE type(rel) IN ['HAS_FEATURE']) "
            "RETURN p, f"
        )
        out = scope_cypher(cypher)
        # ⭐ 谓词必须挂在**顶层 WHERE 的末尾**（any(...) 整体之后）
        assert out == (
            "MATCH (p:Product)-[r]-(f:Feature) "
            "WHERE any(rel IN r WHERE type(rel) IN ['HAS_FEATURE']) "
            "AND p.pack_id = $pack_id RETURN p, f"
        )
        # ⭐ 位置判据：谓词在 `any(...)` **闭合之后**
        assert out.index("pack_id") > out.index("])")

    def test_predicate_is_always_present(self) -> None:
        """⭐ 谓词**必须**在每种形态里都出现（隔离是承重墙）。"""
        for cypher in (
            "MATCH (n:Product) RETURN n",
            "MATCH (n:Product) WHERE n.x = 1 RETURN n",
            "MATCH (n:Product) WITH n RETURN n",
            "MATCH (n:Product)",
        ):
            out = scope_cypher(cypher)
            assert "pack_id = $pack_id" in out, f"谓词丢了: {cypher!r} → {out!r}"
