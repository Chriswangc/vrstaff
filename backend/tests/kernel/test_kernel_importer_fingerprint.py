"""
================================================================
守卫: 包文档导入的**指纹幂等**与**文档 id 口径**
================================================================
背景(规约决策 47):
    "启动或 seed 时幂等导入包内文档。切换领域包后，上一个包的数据惰性留存，
     不会被检索到。"

为什么这条必须是守卫:
    ① 不幂等 ⇒ 每次启动都把整个包重灌一遍向量库
       （慢、脏，而且把"这一轮的答案"建立在"反复重写的索引"上）。
    ② 文档 id 不稳定 ⇒ 引用溯源指向的 doc_id 每次启动都变
       （症状：昨天能点的来源链接今天点不开）。
    ③ 包知识与用户文档混在一个集合 ⇒ 想重建包知识就会冲掉用户文档
       （症状：用户导入的文档"莫名其妙消失"）。

本守卫钉住:
    1. 指纹对同一份包**稳定**，改了文档就**变**。
    2. 指纹一致时导入**直接跳过**（不碰向量库）。
    3. 包文档 id 一律 `pkg_{pack_id}_` 前缀（BM25 里没有 metadata，
       靠前缀判"这是包自带知识"）。
    4. 包知识与用户文档是**两个不同的集合基名**。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: 最小包的清单（**只有**导入这条路径需要它）。
MINIMAL_MANIFEST = """
id: demo_pack
name: 示例包
description: 指纹守卫用的最小包
persona: 你是一个演示用的助手。
knowledge:
  docs: knowledge
safety:
  notices:
    - id: d
      always: true
      text: 以上信息仅供参考。
"""


def _api():
    from app.agent.kernel import importer

    return importer


def _make_pack(tmp_root: Path, docs: dict[str, str]):
    """在临时目录里造一个包（清单 + knowledge 目录）。"""
    import yaml
    from app.packs.loader import assert_valid_pack, load_pack

    pack_dir = tmp_root / "demo_pack"
    (pack_dir / "knowledge").mkdir(parents=True, exist_ok=True)
    (pack_dir / "pack.yaml").write_text(MINIMAL_MANIFEST, encoding="utf-8")
    for name, content in docs.items():
        (pack_dir / "knowledge" / name).write_text(content, encoding="utf-8")
    pack = assert_valid_pack(load_pack(str(pack_dir)))
    assert isinstance(yaml.safe_load(MINIMAL_MANIFEST), dict)
    return pack


# ========== 性质 1: 指纹稳定且随内容变 ==========


def test_fingerprint_is_stable_for_the_same_package(tmp_path):
    imp = _api()
    pack = _make_pack(tmp_path, {"a.md": "内容 A"})
    first = imp.compute_fingerprint(pack)
    second = imp.compute_fingerprint(pack)
    assert first == second, "同一份包的指纹不稳定 ⇒ 每次启动都会重灌"


def test_fingerprint_changes_when_a_document_changes(tmp_path):
    imp = _api()
    pack = _make_pack(tmp_path, {"a.md": "内容 A"})
    before = imp.compute_fingerprint(pack)
    (tmp_path / "demo_pack" / "knowledge" / "a.md").write_text("内容 A 改了", encoding="utf-8")
    after = imp.compute_fingerprint(pack)
    assert before != after, "文档变了指纹没变 ⇒ 改了文档也不会重新导入"


def test_fingerprint_changes_when_a_document_is_added(tmp_path):
    imp = _api()
    pack = _make_pack(tmp_path, {"a.md": "内容 A"})
    before = imp.compute_fingerprint(pack)
    (tmp_path / "demo_pack" / "knowledge" / "b.md").write_text("内容 B", encoding="utf-8")
    after = imp.compute_fingerprint(pack)
    assert before != after, "新增文档指纹没变"


# ========== 性质 2: 指纹一致就跳过 ==========


def test_import_is_skipped_when_fingerprint_matches(tmp_path):
    """指纹一致 ⇒ 直接跳过，**不碰向量库**。

    ⭐ 这条能脱离 Milvus 测：跳过发生在任何外部依赖之前，
       所以"没装 Milvus 也能跑"正是这条守卫成立的证据。
    """
    imp = _api()
    pack = _make_pack(tmp_path, {"a.md": "内容 A"})
    data_root = tmp_path / "data"
    imp._write_fingerprint(pack, str(data_root), imp.compute_fingerprint(pack))

    report = imp.import_pack_documents(pack, data_root=str(data_root))
    assert report.skipped_reason == "指纹未变", (
        f"指纹一致却仍然导入了（skipped_reason={report.skipped_reason!r}）"
    )
    assert report.imported is False


# ========== 性质 3: 文档 id 口径 ==========


def test_pack_document_ids_carry_the_package_prefix(tmp_path):
    imp = _api()
    pack = _make_pack(tmp_path, {"a.md": "内容 A"})
    path = tmp_path / "demo_pack" / "knowledge" / "a.md"
    doc_id = imp._doc_id(pack, path)
    assert doc_id.startswith("pkg_demo_pack_"), (
        f"包文档 id 必须带包前缀（BM25 里没有 metadata，靠前缀判归属），实际 {doc_id!r}"
    )


def test_package_and_user_documents_use_different_collections():
    """包知识与用户文档分属两个集合 ⇒ 重建包知识不会冲掉用户文档。"""
    imp = _api()
    from app.packs import storage

    assert storage.PACK_KNOWLEDGE_COLLECTION_BASE != storage.USER_DOCUMENTS_COLLECTION_BASE
    assert storage.PACK_KNOWLEDGE_COLLECTION_BASE == "documents"
    assert storage.USER_DOCUMENTS_COLLECTION_BASE == "user_documents"
    # 导入器只做再导出（真相源在 packs.storage）
    assert imp.PACK_COLLECTION_BASE == storage.PACK_KNOWLEDGE_COLLECTION_BASE
    assert imp.USER_COLLECTION_BASE == storage.USER_DOCUMENTS_COLLECTION_BASE
