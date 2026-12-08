"""
================================================================
守卫: 图谱路在**真 Neo4j** 上必须是通的（切片 4 · 4-10 新）
================================================================
为什么要有这条守卫
------------------
本文件补的是**两个只有真环境才暴露的缺陷**（2026-12-08 实测：
把包图谱种子写进**真 Neo4j 5.25**（容器 `vrstaff-neo4j`）时暴露的）：

  ⭐ **缺陷 A（产品代码）**：包的 `kg/schema.yaml` 里 `relations:` 写的是
     **一个字符串**（`relations: HAS_FEATURE HAS_FAQ HAS_RESTRICTION ...`），
     而 `load_kg_schema` 对「单字符串」只做 `relations = [relations]`
     ⇒ 白名单里是**整串** ⇒ 每一条关系的类型都**不在白名单**里
     ⇒ **图谱里一条边也没有** ⇒ 多跳图谱路在生产上是**瞎的**。
     ⚠️ 假驱动测不出来：旧守卫用的是**自己造的**临时包（schema 写成正规的
     YAML 列表）⇒ 真包那种写法**从没被读过**。

  ⭐ **缺陷 B（产品代码）**：`_ensure_constraints` 里
     `SHOW CONSTRAINTS YIELD labels, properties, name` —— **`labels` 是
     Neo4j 4.x 的列名**，5.x 改名成 **`labelsOrTypes`** ⇒ 在 5.x 上直接
     **语法错** ⇒ 被 except 吞掉 ⇒ **旧的单列 `name` 唯一约束永远删不掉**
     ⇒ 新写入的节点撞旧约束 ⇒ 整批 `ConstraintError`
     （实测：300 个节点只写进 **20** 个，关系 **0** 条）。
     ⚠️ 同样只有真驱动才暴露：假 session 对任何语句都点头。

⇒ 这条守卫守的性质：
  **R1** 真包种子里用到的**每一个**关系类型，都必须**逐个**在白名单里；
  **R2** 白名单里**不许**留「整串」（一个元素里不许有空白）；
  **R3** 用真包导入时，**一条关系都不许被跳过**；
  **R4** 用真包导入时，**关系条数 > 0**（图谱里真的有边）；
  **R5** **Neo4j 5 方言**下，旧的单列 `name` 约束必须被 DROP；
  **R6** 空格分隔的单字符串写法，必须被拆成**一个个类型**。

⚠️ 本守卫**不连真 Neo4j**（用会**按 Neo4j 5 语义报错**的假 session）——
   真环境的证据在台账 §2.43（一次性的真机实测），守卫负责**守住口径**。
================================================================
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import yaml  # noqa: E402

from app.kg.pack_importer import _ensure_constraints, import_pack_graph, load_pack_seed  # noqa: E402
from app.kernel.graph_tool import load_kg_schema  # noqa: E402
from app.packs.models import KnowledgeSpec, Pack  # noqa: E402


def _it_pack() -> Pack:
    """真实的 IT 包（只读）。"""
    from app.packs.runtime import get_active_pack

    return get_active_pack()


class _FakeResult:
    """可迭代的行集合（真驱动的 `session.run(...)` 返回的是可迭代 Result）。"""

    def __init__(self, rows: list[dict]):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def single(self):
        return self._rows[0] if self._rows else None


class _Neo4j5Session:
    """**按 Neo4j 5 语义**答话的假 session。

    ⭐ 关键：Neo4j 5.x 的 `SHOW CONSTRAINTS` **没有** `labels` 这一列
    （改名成 `labelsOrTypes`）⇒ 写死旧列名的语句必须**报错**，
    否则守卫就变成了「许愿」。
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **params):
        # ⚠️⚠️ **只有成功的语句才算数**：语句语法错（被真 Neo4j 拒掉）时
        #    **不许**记进 calls —— 否则守卫会把「发过 DROP」当成「DROP 生效了」
        #    ⇒ 守卫变假绿（实测：探针第一版就是这样绿的）。
        if "SHOW CONSTRAINTS" in cypher:
            if "YIELD *" not in cypher and "labelsOrTypes" not in cypher:
                raise ValueError(
                    "SyntaxError: Trying to YIELD non-existing column: `labels`"
                )
            self.calls.append((cypher, params))
            return _FakeResult(
                [
                    {  # 旧写入器留下的**单列 name** 唯一约束（必须被丢掉）
                        "labelsOrTypes": ["FAQ"],
                        "properties": ["name"],
                        "name": "constraint_legacy_faq",
                    },
                    {  # 新建的那条复合约束（**不许**被丢）
                        "labelsOrTypes": ["FAQ"],
                        "properties": ["name", "pack_id"],
                        "name": "constraint_composite_faq",
                    },
                ]
            )
        # ⭐⭐ Cypher 里**没有** `DROP CONSTRAINT IF EXISTS`
        #    （真 Neo4j 5.25 实测：`Invalid input 'EXISTS': expected 'IF EXISTS' or <EOF>`
        #      ⇒ 整条语句语法错 ⇒ 旧约束照样留着 ⇒ 清理从来没生效过）
        if "DROP CONSTRAINT IF EXISTS" in cypher:
            raise ValueError("SyntaxError: Invalid input 'EXISTS': expected 'IF EXISTS' or <EOF>")
        self.calls.append((cypher, params))
        return _FakeResult([])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeDriver:
    def __init__(self, session):
        self._session = session

    def session(self):
        return self._session


class _RecordingSession:
    """记录所有 Cypher 的假 session（导入器用）。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **params):
        self.calls.append((cypher, params))
        return _FakeResult([])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestRealPackSchema:
    """R1 / R2：真包的关系类型必须逐个命中白名单。"""

    def test_it_pack_relations_are_whitelisted_one_by_one(self) -> None:
        """⭐ R1：种子用到的**每一个**关系类型都必须在白名单里（逐个 in）。"""
        pack = _it_pack()
        seed = load_pack_seed(pack)
        used = {str(rel.get("type") or "").strip() for rel in seed.get("relations") or []}
        assert used, "真包的图谱种子没有关系 ⇒ 这条守卫的前提不成立"
        whitelist = set(load_kg_schema(pack)["relations"])
        missing = sorted(t for t in used if t not in whitelist)
        assert not missing, (
            f"这些关系类型不在白名单里 ⇒ 它们会被「类型不在白名单」整批跳过：{missing}"
        )

    def test_it_pack_relations_never_keep_a_joined_blob(self) -> None:
        """⭐ R2：白名单里**不许**留「一整串」（元素里不许有空白）。"""
        pack = _it_pack()
        relations = load_kg_schema(pack)["relations"]
        blobs = [r for r in relations if not str(r).strip() or len(str(r).split()) > 1]
        assert not blobs, (
            f"白名单里出现了「整串」元素 ⇒ 它跟任何单个类型都对不上：{blobs!r}"
        )


class TestRealPackImport:
    """R3 / R4：真包导入不许跳过关系。"""

    def test_it_pack_import_skips_no_relation(self) -> None:
        """⭐ R3：用真包导入 ⇒ `skipped_relations` 必须为空。"""
        pack = _it_pack()
        session = _RecordingSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session), force=True)
        assert report.skipped_relations == [], (
            f"真包的关系被整批跳过（{len(report.skipped_relations)} 条）"
            f" ⇒ 图谱里一条边也没有: {report.skipped_relations[:5]}"
        )

    def test_it_pack_import_writes_relations(self) -> None:
        """⭐ R4：真包导入 ⇒ 关系条数必须 > 0（图谱里真的有边）。"""
        pack = _it_pack()
        session = _RecordingSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session), force=True)
        assert report.relation_count > 0, (
            f"真包导入的关系条数是 0 ⇒ 图谱路在生产上是瞎的（note={report.note!r}）"
        )
        merges = [c for c, _ in session.calls if "MERGE (a)-[" in c]
        assert len(merges) == report.relation_count, (
            f"关系条数与写出的 MERGE 不一致 ⇒ 计数口径有假: {report.relation_count} vs {len(merges)}"
        )


class TestNeo4j5Dialect:
    """R5：Neo4j 5 的约束清理方言。"""

    def test_legacy_single_column_constraints_are_dropped(self) -> None:
        """⭐ R5：旧的单列 `name` 约束必须被 DROP（否则新节点整批 ConstraintError）。

        假 session **按 Neo4j 5 语义**报错：
          · 语句里 YIELD 旧列名 `labels` ⇒ 语法错（5.x 改名 `labelsOrTypes`）；
          · `DROP CONSTRAINT IF EXISTS` ⇒ 语法错（Cypher 里没这个写法）。
        ⇒ 任何一处没按真方言写，清理就静默失效。
        """
        session = _Neo4j5Session()
        _ensure_constraints(session, ["FAQ"])
        dropped = [c for c, _ in session.calls if c.startswith("DROP CONSTRAINT")]
        assert dropped, (
            "旧的单列 name 约束一条都没删 ⇒ 真 Neo4j 5 上新节点会整批 ConstraintError"
            f"（语句: {[c for c, _ in session.calls]!r}）"
        )
        assert any("constraint_legacy_faq" in c for c in dropped), (
            f"删掉的不是那条旧约束: {dropped!r}"
        )
        assert not any("constraint_composite_faq" in c for c in dropped), (
            f"把**新建的复合约束**也删了 ⇒ 下次写节点又会撞旧约束: {dropped!r}"
        )


class TestSchemaParsing:
    """R6：空格分隔的单字符串写法。"""

    def test_space_separated_relations_are_split_into_types(self, tmp_path: Path) -> None:
        """⭐ R6：`relations: HAS_FEATURE HAS_FAQ`（一串多个）必须拆成两个类型。"""
        root = tmp_path / "fixture_pack"
        (root / "kg").mkdir(parents=True, exist_ok=True)
        (root / "kg" / "schema.yaml").write_text(
            "node_labels:\n"
            "  Product: 内部系统\n"
            "  Feature: 功能模块\n"
            "relations: HAS_FEATURE HAS_FAQ\n",
            encoding="utf-8",
        )
        pack = Pack(
            id="fixture",
            name="夹具包",
            knowledge=KnowledgeSpec(
                docs="knowledge", graph_schema="kg/schema.yaml", graph_seed="kg/seed.json"
            ),
            root=str(root),
        )
        relations = load_kg_schema(pack)["relations"]
        assert "HAS_FEATURE" in relations, f"空格串没被拆开: {relations!r}"
        assert "HAS_FAQ" in relations, f"空格串没被拆开: {relations!r}"

    def test_yaml_list_relations_still_work(self, tmp_path: Path) -> None:
        """R6 的另一半：正规的 YAML 列表写法**不许**被这次修复弄坏。"""
        root = tmp_path / "fixture_pack"
        (root / "kg").mkdir(parents=True, exist_ok=True)
        (root / "kg" / "schema.yaml").write_text(
            "node_labels:\n  Product: 内部系统\nrelations:\n  - HAS_FEATURE\n  - HAS_FAQ\n",
            encoding="utf-8",
        )
        pack = Pack(
            id="fixture",
            name="夹具包",
            knowledge=KnowledgeSpec(
                docs="knowledge", graph_schema="kg/schema.yaml", graph_seed="kg/seed.json"
            ),
            root=str(root),
        )
        relations = load_kg_schema(pack)["relations"]
        assert sorted(relations) == ["HAS_FAQ", "HAS_FEATURE"], relations
