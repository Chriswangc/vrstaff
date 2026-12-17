"""
================================================================
守卫: **按包写图谱**的导入器（切片 2 · 规约决策 25/68）
================================================================
为什么要有这条守卫
------------------
  内核的 `graph_query` **已经**按包过滤（`n.pack_id = $pack_id`，
  见 `app/agent/kernel/graph_tool.py::scope_cypher`），
  但**曾经没有任何东西把包里的图谱数据写进 Neo4j**：
  旧写入器（`app/knowledge/kg/builder.py`）写 `data/mock/*` 的模拟数据、**不带 pack_id**
  ⇒ 包的图谱数据一条也查不到（症状：图谱路恒空，而检索路正常）。

⇒ 这条守卫守的是**性质**：
  1. 节点写入**必须带 pack_id**（否则被内核的包过滤挡掉 ⇒ 恒空）；
  2. 关系写入的**两端都限定同一个包**（否则会连到别的包的同名节点上）；
  3. **白名单来自包**（标签 / 关系类型不在 schema 里 ⇒ 跳过，不写）；
  4. **幂等**：重跑不重复写；且**只删本包**的节点（别的包一点不动）；
  5. 复合唯一约束 `(name, pack_id)`（旧的单列 `name` 约束会让跨包同名节点冲突）。

⚠️ 本守卫**不连真 Neo4j**（用假驱动）⇒ 没有数据库也能证明「写出去的语句对不对」。
================================================================
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.knowledge.kg.pack_importer import (  # noqa: E402
    GraphImportReport,
    import_pack_graph,
    load_pack_seed,
)
from app.packs.models import KnowledgeSpec, Pack  # noqa: E402

REPO_ROOT = BACKEND_ROOT.parent
MAIN_PY = BACKEND_ROOT / "app" / "main.py"


class _FakeSession:
    """记录所有 Cypher 的假 session。"""

    def __init__(self, existing: int = 0):
        self.calls: list[tuple[str, dict]] = []
        self._existing = existing

    def run(self, cypher: str, **params):
        self.calls.append((cypher, params))
        if "RETURN count(n)" in cypher:
            return _FakeResult({"c": self._existing})
        return _FakeResult({})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeResult:
    def __init__(self, row: dict):
        self._row = row

    def single(self):
        return self._row


class _FakeDriver:
    def __init__(self, session: _FakeSession):
        self._session = session

    def session(self):
        return self._session


def _it_pack() -> Pack:
    """真实的 IT 包（只读）。"""
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _write_tmp_pack(tmp_path: Path, *, nodes: dict, relations: list, schema: str) -> Pack:
    """在临时目录造一个夹具包（不改任何产品文件）。"""
    root = tmp_path / "fixture_pack"
    (root / "kg").mkdir(parents=True, exist_ok=True)
    (root / "kg" / "seed.json").write_text(
        json.dumps({"nodes": nodes, "relations": relations}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "kg" / "schema.yaml").write_text(schema, encoding="utf-8")
    return Pack(
        id="fixture",
        name="夹具包",
        knowledge=KnowledgeSpec(docs="knowledge", graph_schema="kg/schema.yaml", graph_seed="kg/seed.json"),
        root=str(root),
    )


_SCHEMA = """\
node_labels:
  Product: 内部系统
  Feature: 功能模块
relations:
  - HAS_FEATURE
"""

# ⚠️ **单字符串写法**（`relations: HAS_FEATURE`）也是合法 YAML ——
#    若直接 `list(...)` 会把关系类型**拆成字符** ⇒ 白名单失效 ⇒ 关系一条也写不进。
_SCHEMA_REL_AS_STRING = """\
node_labels:
  Product: 内部系统
  Feature: 功能模块
relations: HAS_FEATURE
"""

#: 带 `ErrorCode` 标签的 schema（用于「身份键是 `code`」那条）。
_SCHEMA_WITH_ERRORCODE = """\
node_labels:
  Product: 内部系统
  Feature: 功能模块
  ErrorCode: 错误码
relations:
  - HAS_FEATURE
"""


class TestSeedLoading:
    def test_it_pack_has_a_seed(self) -> None:
        pack = _it_pack()
        seed = load_pack_seed(pack)
        assert seed, "IT 包没有图谱种子（包声明了 kg/seed.json 却读不到）"
        assert seed.get("nodes"), seed.keys()
        assert seed.get("relations"), seed.keys()

    def test_pack_without_seed_returns_empty(self, tmp_path: Path) -> None:
        pack = Pack(id="nos", name="无种子包", root=str(tmp_path))
        assert load_pack_seed(pack) == {}


class TestNodeWrite:
    def test_nodes_are_written_with_pack_id(self, tmp_path: Path) -> None:
        """⭐ 节点**必须带 pack_id** —— 否则被内核的包过滤全部挡掉。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1", "category": "x"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.imported, report
        assert report.node_count == 1, report.summary()
        merge_calls = [c for c in session.calls if c[0].startswith("MERGE (n:")]
        assert merge_calls, session.calls
        cypher, params = merge_calls[0]
        assert "pack_id: $pack_id" in cypher, cypher
        assert params["pack_id"] == "fixture", params

    def test_props_do_not_overwrite_name_or_pack_id(self, tmp_path: Path) -> None:
        """⚠️ `SET n += $props` 里**不许**带 name / pack_id（否则会覆盖 MERGE 的键）。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1", "pack_id": "evil", "category": "x"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        import_pack_graph(pack, driver=_FakeDriver(session))
        merge_calls = [c for c in session.calls if c[0].startswith("MERGE (n:")]
        _, params = merge_calls[0]
        assert "pack_id" not in params["props"], params
        assert "name" not in params["props"], params


class TestNodeIdentity:
    """⭐ 节点身份键不只有 `name`（IT 包的错误码用的是 `code`）。"""

    def test_node_with_code_key_is_written_under_name(self, tmp_path: Path) -> None:
        """`{"code": "ERR-1"}` 这种节点**不许**被「缺 name」跳过。

        ⚠️ 全图谱的身份键是 `name`（旧写入器也是 `MERGE (n:ErrorCode {name: $code})`）
        ⇒ 身份值统一写进 `name`，来源键（`code`）保留为属性。
        """
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"ErrorCode": [{"code": "ERR-1", "severity": "error"}]},
            relations=[],
            schema=_SCHEMA_WITH_ERRORCODE,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.node_count == 1, report.summary()
        assert not report.skipped_nodes, report.skipped_nodes
        merge_calls = [c for c in session.calls if c[0].startswith("MERGE (n:")]
        assert merge_calls, session.calls
        _, params = merge_calls[0]
        assert params["name"] == "ERR-1", params
        assert params["props"].get("code") == "ERR-1", params

    def test_it_pack_seed_has_no_node_without_identity(self) -> None:
        """⭐ 真实 IT 包种子里的**每个**节点都有身份（否则整批被静默跳过）。

        ⚠️ 这条是「用真数据兜住夹具」：夹具用的都是 `name`，
        而真包里有 30 条错误码用的是 `code` ⇒ 夹具绿、真包空。
        """
        from app.knowledge.kg.pack_importer import _identity

        seed = load_pack_seed(_it_pack())
        assert seed, "IT 包没有图谱种子"
        missing: list[str] = []
        total = 0
        for label, rows in (seed.get("nodes") or {}).items():
            for row in rows:
                total += 1
                value, _key = _identity(row)
                if not value:
                    missing.append(label)
        assert total > 0, "IT 包种子没有节点"
        assert not missing, f"这些节点没有身份键，会被整批跳过: {missing}"


class TestRelationWrite:
    def test_relation_endpoints_are_scoped_to_the_same_pack(self, tmp_path: Path) -> None:
        """⭐ 关系两端**都**要限定同一个 pack_id（否则连到别的包的同名节点）。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}], "Feature": [{"name": "F1"}]},
            relations=[{"from": ["Product", "P1"], "to": ["Feature", "F1"], "type": "HAS_FEATURE"}],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.relation_count == 1, report.summary()
        rel_calls = [c for c in session.calls if "MERGE (a)-[" in c[0]]
        assert rel_calls, session.calls
        cypher, params = rel_calls[0]
        assert cypher.count("pack_id: $pack_id") == 2, cypher
        assert params["pack_id"] == "fixture", params


class TestWhitelist:
    def test_unknown_label_is_skipped(self, tmp_path: Path) -> None:
        """标签不在包 schema 的白名单里 ⇒ **跳过**（不写未知标签）。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}], "Secret": [{"name": "S1"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.node_count == 1, report.summary()
        assert any("Secret" in s for s in report.skipped_nodes), report.skipped_nodes
        assert not [c for c in session.calls if c[0].startswith("MERGE (n:Secret")], session.calls

    def test_unknown_relation_type_is_skipped(self, tmp_path: Path) -> None:
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}], "Feature": [{"name": "F1"}]},
            relations=[{"from": ["Product", "P1"], "to": ["Feature", "F1"], "type": "OWNS"}],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.relation_count == 0, report.summary()
        assert any("OWNS" in s for s in report.skipped_relations), report.skipped_relations


class TestSchemaWhitelistParsing:
    def test_relation_type_written_as_single_string_is_not_split_into_chars(self, tmp_path: Path) -> None:
        """⚠️ `relations: HAS_FEATURE`（单字符串）是合法 YAML ⇒ 不能被 `list()` 拆成字符。

        被拆成字符的后果很隐蔽：白名单变成 {"H","A","S",...} ⇒
        **每一条关系都被判「不在白名单」⇒ 关系一条也写不进图谱**（节点照写）。
        """
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}], "Feature": [{"name": "F1"}]},
            relations=[{"from": ["Product", "P1"], "to": ["Feature", "F1"], "type": "HAS_FEATURE"}],
            schema=_SCHEMA_REL_AS_STRING,
        )
        session = _FakeSession()
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.relation_count == 1, report.summary()
        assert not report.skipped_relations, report.skipped_relations


class TestIdempotencyAndIsolation:
    def test_existing_pack_nodes_are_skipped(self, tmp_path: Path) -> None:
        """⭐ 幂等：已经导过 ⇒ **不再写**（启动期反复起不必重写）。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession(existing=5)
        report = import_pack_graph(pack, driver=_FakeDriver(session))
        assert report.imported is False, report.summary()
        assert not [c for c in session.calls if c[0].startswith("MERGE (n:")], session.calls

    def test_force_reimports(self, tmp_path: Path) -> None:
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession(existing=5)
        report = import_pack_graph(pack, driver=_FakeDriver(session), force=True)
        assert report.imported is True, report.summary()
        assert report.node_count == 1, report.summary()

    def test_cleanup_only_touches_this_pack(self, tmp_path: Path) -> None:
        """⭐ 清理**只删本包**的节点（别的包的数据一点不动）。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        import_pack_graph(pack, driver=_FakeDriver(session))
        deletes = [c for c in session.calls if "DETACH DELETE" in c[0]]
        assert deletes, session.calls
        cypher, params = deletes[0]
        assert "pack_id: $pack_id" in cypher, cypher
        assert params["pack_id"] == "fixture", params


class TestConstraints:
    def test_composite_unique_constraint_is_created(self, tmp_path: Path) -> None:
        """⭐ 复合唯一约束 `(name, pack_id)` —— 旧的单列 `name` 会让跨包同名节点冲突。"""
        pack = _write_tmp_pack(
            tmp_path,
            nodes={"Product": [{"name": "P1"}]},
            relations=[],
            schema=_SCHEMA,
        )
        session = _FakeSession()
        import_pack_graph(pack, driver=_FakeDriver(session))
        constraints = [c for c in session.calls if "CREATE CONSTRAINT" in c[0]]
        assert constraints, session.calls
        assert any("(n.name, n.pack_id) IS UNIQUE" in c[0] for c in constraints), constraints


class TestStartupWiring:
    """⭐ 接线守卫：导入器**必须真的被启动流程调用**。

    ⚠️ 为什么必须钉（2026-12-06 verifier 打回过同一类缺陷）：
       切片 1 的包文档导入器曾**全仓没有生产调用方** ——
       只有定义处与单元测试引用它 ⇒ 一段**死代码** ⇒ 新部署检索恒空，
       而且**没有任何报错**（症状与「知识库里没资料」长得一样）。
       ⇒ 「写了导入器」不等于「图谱会被写进 Neo4j」⇒ 必须看**真实调用结构**。
    """

    def test_startup_function_calls_the_graph_importer(self) -> None:
        import ast

        tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"))
        fn = next(
            (
                n
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == "_import_pack_graph"
            ),
            None,
        )
        assert fn is not None, "app/main.py 里没有 `_import_pack_graph` —— 启动期图谱导入被拆掉了"
        called = any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "import_pack_graph"
            for n in ast.walk(fn)
        )
        assert called, "`_import_pack_graph` 里没有真的调用导入器（只有注释也算不通过）"

    def test_lifespan_invokes_the_graph_import(self) -> None:
        import ast

        tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"))
        lifespan = next(
            (
                n
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == "lifespan"
            ),
            None,
        )
        assert lifespan is not None, "app/main.py 里没有 lifespan"
        called = any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "_import_pack_graph"
            for n in ast.walk(lifespan)
        )
        assert called, (
            "lifespan 里没有调用 `_import_pack_graph` —— "
            "包图谱不会被写进 Neo4j（图谱路恒空，且没有任何报错）"
        )

    def test_graph_stage_name_is_accepted(self, monkeypatch) -> None:
        """阶段名 `graph` 不能被过滤掉（拼错就静默什么都不做）。"""
        from app import main as main_mod

        monkeypatch.setenv("VRSTAFF_PACK_IMPORT_STAGES", "graph")
        monkeypatch.setenv("PYTEST_CURRENT_TEST", "fake::test (call)")
        assert main_mod._pack_import_stages() == ("graph",)


class TestDegradation:
    def test_pack_without_graph_schema_is_skipped(self, tmp_path: Path) -> None:
        """包没有声明图谱 schema ⇒ 跳过（不是失败）。"""
        pack = Pack(id="nogs", name="无图谱包", root=str(tmp_path))
        report = import_pack_graph(pack, driver=_FakeDriver(_FakeSession()))
        assert report.imported is False
        assert isinstance(report, GraphImportReport)
