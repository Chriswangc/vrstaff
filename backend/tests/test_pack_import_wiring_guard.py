"""
================================================================
守卫: **包文档在启动期被导入**（规约决策 47）
================================================================
背景（规约决策 47 / 切片 1 验收项）：
    "启动或 seed 时幂等导入包内文档。切换领域包后，上一个包的数据惰性留存，
     不会被检索到。"

为什么这条必须是守卫（2026-12-06 verifier 打回的一条）
--------------------------------------------------
切片 1 落地时，`app/agent/kernel/importer.py::import_pack_documents` **全仓没有任何
生产调用方** —— 只有定义处与一条单元测试引用它。
⇒ 导入器是一段**没人调用的死代码** ⇒ 新部署的检索**恒空**
⇒ 而"检索恒空"在界面上与"知识库里没有相关资料"**长得一样**
  （真模型实测：反复换词再检索，打满工具步上限 ⇒ 「典型问答 2 次」不成立）。

这类缺陷**不会自己暴露**：没有报错、没有异常、没有 trace ——
它只是"检索不到东西"。⇒ 必须由守卫**主动证明**接线还在。

本守卫钉住：
    1. **接线**：启动流程里确实调用了导入器（**AST** 结构检查，不是字符串搜）。
    2. **词法路不依赖向量库**：没有向量库、没有嵌入模型也能把包文档变成
       可检索的索引（最小部署 / CI 的前提）。
    3. **幂等**：第二次导入跳过（指纹未变），不重复灌。
    4. **pytest 进程默认不导入**：否则每个 TestClient 启动都会把包文档
       灌进**生产数据目录**（项目纪律：测试绝不碰生产数据）。
    5. **E2E 显式开启词法路**：E2E 要有真语料，否则真模型冒烟必然打满上限。
================================================================
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

MAIN_PY = BACKEND_ROOT / "app" / "main.py"
E2E_CONFTEST = BACKEND_ROOT / "tests_e2e" / "conftest.py"
#: ⭐ 切片 2: 隔离 env 的**构造**搬到了 `tests_e2e/_isolated_server.py`
E2E_ISOLATION = BACKEND_ROOT / "tests_e2e" / "_isolated_server.py"


# ============================================================
# 工具
# ============================================================


def _calls_named(tree: ast.AST, name: str) -> list[ast.Call]:
    """树里所有"被调用名是 `name`"的调用点。"""
    out: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == name:
            out.append(node)
        elif isinstance(func, ast.Attribute) and func.attr == name:
            out.append(node)
    return out


def _function(tree: ast.AST, name: str) -> ast.FunctionDef | None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node  # type: ignore[return-value]
    return None


def _minimal_pack(tmp_path: Path):
    """在临时目录造一个最小包（清单 + 一篇文档）。"""
    from app.packs.loader import assert_valid_pack, load_pack

    pack_dir = tmp_path / "wiring_pack"
    (pack_dir / "knowledge").mkdir(parents=True, exist_ok=True)
    (pack_dir / "pack.yaml").write_text(
        "id: wiring_pack\n"
        "name: 接线守卫用包\n"
        "knowledge:\n"
        "  docs: knowledge\n"
        "safety:\n"
        "  notices:\n"
        "    - id: d\n"
        "      always: true\n"
        "      text: 以上信息仅供参考。\n",
        encoding="utf-8",
    )
    (pack_dir / "knowledge" / "a.md").write_text(
        "接线守卫专用文档：蚂蚁森林里的某个词。", encoding="utf-8"
    )
    return assert_valid_pack(load_pack(str(pack_dir)))


# ============================================================
# 性质 1: 接线还在（AST 结构检查）
# ============================================================


def test_startup_calls_the_pack_importer():
    """⭐ 启动流程里必须有"调用导入器"这一步（AST 检查，不是字符串搜）。

    ⚠️ 为什么用 AST 而不是 `assert "import_pack_documents" in src`：
       字符串搜会被**注释与 docstring**骗过 —— 而本文件守的恰恰是
       "这段代码会不会被删掉/注释掉"，所以必须看**真实的调用结构**。
    """
    tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"))

    importer_fn = _function(tree, "_import_pack_documents")
    assert importer_fn is not None, (
        "app/main.py 里没有 `_import_pack_documents` —— 启动期导入被拆掉了"
    )
    assert _calls_named(importer_fn, "import_pack_documents"), (
        "`_import_pack_documents` 里没有真的调用导入器（只有注释也算不通过）"
    )


def test_lifespan_invokes_the_pack_import():
    """lifespan（启动回调）里必须**调用**那一步，否则定义了也不会跑。"""
    tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"))
    lifespan = _function(tree, "lifespan")
    assert lifespan is not None, "app/main.py 里没有 lifespan"
    assert _calls_named(lifespan, "_import_pack_documents"), (
        "lifespan 里没有调用 `_import_pack_documents` —— "
        "包文档不会被导入（检索恒空，且没有任何报错）"
    )


# ============================================================
# 性质 2: 词法路不依赖向量库
# ============================================================


def test_bm25_stage_works_without_a_vector_store(tmp_path, monkeypatch):
    """⭐ 没有向量库也能把包文档变成**可检索**的索引。

    ⚠️ 这条是"最小部署"（规约决策 51 的 HR 最小包）能检索的前提：
       向量路要 PostgreSQL/pgvector + 嵌入模型（4.5GB），词法路只要
       **磁盘上的文件**。
    """
    from app.agent.kernel import importer
    from app.knowledge.retrieval import vector_store as vector_mod

    pack = _minimal_pack(tmp_path)
    monkeypatch.setattr(
        vector_mod,
        "get_vector_store",
        lambda: (_ for _ in ()).throw(RuntimeError("no vector store")),
    )

    report = importer.import_pack_documents(
        pack, data_root=str(tmp_path / "data"), stages=("bm25",)
    )
    assert report.stages.get("bm25") == "imported", report.summary()

    from app.packs.storage import bm25_index_path

    index_path = bm25_index_path(str(tmp_path / "data"), pack.id)
    assert index_path.exists(), "词法路没产出索引文件"

    from app.knowledge.retrieval.bm25 import BM25Index

    index = BM25Index.load(str(index_path))
    assert index.ids, "索引是空的"
    assert all(i.startswith(f"pkg_{pack.id}_") for i in index.ids), index.ids


# ============================================================
# 性质 3: 幂等
# ============================================================


def test_second_import_is_skipped(tmp_path):
    """指纹没变 ⇒ 第二次导入**跳过**（不重复灌）。"""
    from app.agent.kernel import importer

    pack = _minimal_pack(tmp_path)
    data_root = str(tmp_path / "data")

    first = importer.import_pack_documents(pack, data_root=data_root, stages=("bm25",))
    assert first.stages.get("bm25") == "imported", first.summary()

    second = importer.import_pack_documents(pack, data_root=data_root, stages=("bm25",))
    assert second.stages.get("bm25") == "skipped", (
        f"指纹没变却重新导入了（{second.summary()}）"
    )


# ============================================================
# 性质 4: pytest 进程默认不导入
# ============================================================


def test_pytest_process_does_not_import_by_default(monkeypatch):
    """⭐ pytest 进程里默认**一个阶段都不跑**。

    ⚠️ 否则每个 TestClient 启动都会把包文档灌进**生产数据目录**
       （`VRSTAFF_DATA_DIR`），还会去连向量库 —— 项目纪律：测试绝不碰生产数据。
    """
    from app import main as main_mod

    monkeypatch.delenv("VRSTAFF_PACK_IMPORT_STAGES", raising=False)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "fake::test (call)")
    assert main_mod._pack_import_stages() == (), (
        "pytest 进程里默认要导入包文档 —— 会写生产数据目录"
    )


def test_explicit_env_overrides_the_pytest_default(monkeypatch):
    """环境变量显式给了就以它为准（E2E 靠这个要词法路）。"""
    from app import main as main_mod

    monkeypatch.setenv("VRSTAFF_PACK_IMPORT_STAGES", "bm25")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "fake::test (call)")
    assert main_mod._pack_import_stages() == ("bm25",)


# ============================================================
# 性质 5: E2E 显式开启词法路
# ============================================================


def test_e2e_enables_the_bm25_stage():
    """E2E 必须显式开启词法路（否则 E2E 检索恒空，真模型冒烟必然打满上限）。

    ⭐ 切片 3：E2E 的阶段由 `bm25` 扩成 **`bm25,tools`** ——
    不开 `tools` 阶段 ⇒ **包自带工具在 E2E 里根本不存在** ⇒
    审批闭环那条用例测的是「没有审批单时的空态」⇒ **假绿**。
    ⇒ 这里守两件事：词法路**在**、向量路**不在**（E2E 不需要向量路）。
    """
    src = E2E_ISOLATION.read_text(encoding="utf-8")
    assert "VRSTAFF_PACK_IMPORT_STAGES" in src, (
        "tests_e2e/_isolated_server.py 没有设置 VRSTAFF_PACK_IMPORT_STAGES —— "
        "E2E 进程不会导入包文档（默认在 pytest 进程里是关的）"
    )
    assert '"bm25,tools"' in src, (
        "E2E 开启的阶段里没有 bm25（E2E 不需要向量路）"
        " —— 且必须带上 tools（否则包自带工具不存在 ⇒ 审批闭环测的是空态 ⇒ 假绿）"
    )
    assert '"vectors"' not in src, "E2E 不该开向量路（要 4.5GB 本地模型，且与词法路判据无关）"


@pytest.mark.parametrize(
    "stage",
    ["bm25", "vectors"],
)
def test_known_stage_names_are_accepted(monkeypatch, stage):
    """已知的阶段名不能被过滤掉（拼错就静默什么都不做）。"""
    from app import main as main_mod

    monkeypatch.setenv("VRSTAFF_PACK_IMPORT_STAGES", stage)
    assert main_mod._pack_import_stages() == (stage,)
