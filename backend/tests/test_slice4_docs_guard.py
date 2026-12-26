"""守卫：切片 4 · 4-3「文档瘦身 + 归档 + 五条原则落点」。

⛔ 为什么要有这条守卫
--------------------
4-3 把 AGENTS.md 从 7227 行瘦到 ≤600 行，把 6000+ 行搬进
`docs/lessons/`（判据与工艺）与 `docs/archive/`（v1 历史），
并新写 `docs/architecture.md`。

这类改动**最容易腐化**，因为它没有代码可测：

  · **行数预算**：AGENTS.md 会慢慢长回来（谁加一节都不吭声）⇒ 611 行时没人发现。
  · **旧章节复活**：把「编排深化」「主管编排」那 6000 行粘回来，文档立刻回到
    "看起来很全、实际全是已删除架构"的状态 ⇒ 读者按它改代码。
  · **归档没有头注**：`docs/archive/` 里若有一份文件没写「描述 v1 架构」，
    半年后有人把它当现状读。
  · **落点指向不存在的文件**：`docs/architecture.md` 是"为什么"的入口，
    里面的代码路径若已经改名/删除，这张表就成了**过期地图**——
    而且它比没有地图更坏（读者信它）。
  · **数字漂移**：AGENTS.md 里的「48 条黄金集 / 图(3 节点) / N+ 条测试」
    与代码事实脱节 ⇒ 又是"最便宜也最常见"的一类腐烂。

⭐ 判据的设计原则（沿用仓库既有纪律）
------------------------------------
  · **不许靠"把守卫改绿"收工**：每条判据都要能被**探针**打红
    （`scripts/dev/probe_slice4_docs_red.py`）。
  · **守卫的扫描根必须自己验一次**：`_repo_root()` 找不到 `AGENTS.md` + `packs/`
    就直接判红，而不是"扫了个空目录"然后全绿。
  · **归档 ≠ 删除**：`docs/archive/` 的内容**只作历史留档**，不许当现状；
    所以判据盯的是**头注在不在**，不是内容对不对。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent

#: ⭐ 扫描根**自己验一次**：向上找同时含 `AGENTS.md` 与 `packs/` 的目录。
def _repo_root() -> Path:
    for cand in [BACKEND_ROOT.parent, *BACKEND_ROOT.parents]:
        if (cand / "AGENTS.md").is_file() and (cand / "packs").is_dir():
            return cand
    raise AssertionError(
        "找不到仓库根（向上找同时含 AGENTS.md 与 packs/ 的目录都没找到）"
        "⇒ 守卫的扫描根算错了, 下面所有判据都会**扫空**并假绿"
    )


REPO_ROOT = _repo_root()

AGENTS_MD = REPO_ROOT / "AGENTS.md"
CONTEXT_MD = REPO_ROOT / "CONTEXT.md"
ARCHITECTURE_MD = REPO_ROOT / "docs" / "architecture.md"
LESSONS_DIR = REPO_ROOT / "docs" / "lessons"
ARCHIVE_DIR = REPO_ROOT / "docs" / "archive"
INTERVIEW_DIR = REPO_ROOT / "docs" / "interview"

#: AGENTS.md 的行数预算（规约决策 73：不超过 600 行）
AGENTS_MD_MAX_LINES = 600

#: AGENTS.md 里**不许**再出现的旧章节（v1 架构 / 已搬走的内容）
FORBIDDEN_AGENTS_HEADINGS = (
    "## ⭐ 编排深化",
    "## ⭐ 主管编排",
    "## ⭐ Super-agent 架构对齐",
    "## ⭐ Playwright 全站走查批次",
    "## 批次 8-",
    "## ⭐ 协作纪律",
    "## ⭐ 健康语义与 state 键守卫",
    "## 关键约定",
    "## ⭐ 跑变异脚本前后的工作区纪律",
    "## ⭐ 可观测三件套接线",
    "## ⭐ 引用编号与引用质量",
)

#: `docs/architecture.md` 必须逐条讲清的**四层地基**（S6 重写为四层版）
#: ⭐ 判据落在 **`## ` 标题行**上（`## ... L1 · 工业数据库 ...`）—— 只判"文中出现过这个词"
#: 会被正文里的一次随口提及满足，删掉整节判据都红不了。
FOUR_LAYERS = (
    ("L1", "工业数据库", "backend/app/data/"),
    ("L2", "工业本体", "backend/app/ontology/"),
    ("L3", "工业知识库", "backend/app/knowledge/"),
    ("L4", "工业智能体平台", "backend/app/agent/"),
)

#: `docs/lessons/` 必须有的两份沉淀
LESSON_FILES = (
    "engineering-discipline.md",
    "guard-and-mutation-craft.md",
)


def _read(path: Path) -> str:
    assert path.is_file(), f"文件不存在: {path}"
    return path.read_text(encoding="utf-8")


# ============================================================
# R1: AGENTS.md 的行数预算 + 旧章节不许复活
# ============================================================


def test_agents_md_stays_within_line_budget():
    """AGENTS.md 不超过 600 行（规约决策 73）。

    ⚠️ 行数按 `splitlines()` 数（读者看到的行数）——
    `Measure-Object -Line` 之类会漏掉空行, 用它判预算会**判松**。
    """
    lines = _read(AGENTS_MD).splitlines()
    assert len(lines) <= AGENTS_MD_MAX_LINES, (
        f"AGENTS.md 现在 {len(lines)} 行, 预算 {AGENTS_MD_MAX_LINES} 行 ⇒ "
        "要么压缩, 要么把内容搬去 docs/lessons/ 或 docs/archive/"
    )


def test_agents_md_has_no_resurrected_legacy_sections():
    """已搬走的旧章节不许回到 AGENTS.md（v1 架构 + 已沉淀的判据）。"""
    text = _read(AGENTS_MD)
    found = [h for h in FORBIDDEN_AGENTS_HEADINGS if h in text]
    assert not found, (
        f"AGENTS.md 里又出现了这些已搬走的章节: {found} ⇒ "
        "旧编排那套是 v1 架构（已删除），判据该待在 docs/lessons/"
    )


def test_agents_md_points_to_the_new_document_map():
    """新结构必须有「文档地图」，否则读者不知道去哪儿找被搬走的内容。"""
    text = _read(AGENTS_MD)
    assert "## 文档地图" in text, "AGENTS.md 里没有「文档地图」小节 ⇒ 被搬走的内容没人找得到"
    for rel in ("docs/architecture.md", "docs/lessons/", "docs/archive/"):
        assert rel in text, f"文档地图里没有指向 {rel} 的入口"


# ============================================================
# R2: docs/architecture.md —— 五条原则 + 落点必须存在
# ============================================================


def test_architecture_doc_covers_four_layers():
    """`docs/architecture.md` 必须把四层地基**逐层成节**讲清（S6 四层版重写）。

    ⭐ 判据落在 `## ` 标题行上（含层号 + 层名 + 目录）—— 只判"文中出现过"会被
    正文里的一次随口提及满足 ⇒ 删掉整节判据都红不了。
    """
    text = _read(ARCHITECTURE_MD)
    headings = [ln for ln in text.splitlines() if ln.startswith("## ")]
    missing = [
        f"{code} {name}"
        for code, name, _dir in FOUR_LAYERS
        if not any(code in h and name in h for h in headings)
    ]
    assert not missing, (
        f"docs/architecture.md 的四层地基里少了这些层的小节标题: {missing} ⇒ "
        "「为什么是这个架构」必须逐层完整"
    )


def test_architecture_doc_landing_points_exist():
    """⭐ 落点指向的**代码路径必须真实存在** —— 过期地图比没有地图更坏。

    接受两种写法：全路径 `backend/app/...py` 与简写 `app/...py`（按 backend/ 前缀解析）。
    """
    text = _read(ARCHITECTURE_MD)
    paths = sorted(set(re.findall(r"`((?:backend/)?app/[A-Za-z0-9_./]+\.py)`", text)))
    assert len(paths) >= 15, f"落点路径只找到 {len(paths)} 条 ⇒ 判据可能失效"
    missing = [
        p
        for p in paths
        if not (REPO_ROOT / (p if p.startswith("backend/") else f"backend/{p}")).exists()
    ]
    assert not missing, f"docs/architecture.md 指向了不存在的文件: {missing}"


# ============================================================
# R3: 沉淀与归档
# ============================================================


def test_lessons_files_exist_and_are_not_empty():
    """`docs/lessons/` 两份沉淀必须在且非空。"""
    for name in LESSON_FILES:
        path = LESSONS_DIR / name
        assert path.is_file(), f"缺 {path.relative_to(REPO_ROOT).as_posix()}"
        assert len(path.read_text(encoding="utf-8").splitlines()) > 50, (
            f"{name} 只有几十行 ⇒ 搬移时把内容弄丢了"
        )


def test_archive_files_all_carry_the_v1_headnote():
    """⭐ `docs/archive/**` 每个文件都要写明「描述 v1 架构」。

    ⚠️ 判据只钉**头注**，不钉内容 —— 归档内容的对错由 v1 事实负责。
    """
    files = sorted(ARCHIVE_DIR.rglob("*.md"))
    assert len(files) >= 10, f"docs/archive/ 下只有 {len(files)} 个 md ⇒ 搬移没做完"
    missing = []
    for path in files:
        head = path.read_text(encoding="utf-8")[:800]
        if "归档" not in head or "v1" not in head:
            missing.append(path.relative_to(REPO_ROOT).as_posix())
    assert not missing, f"这些归档文件没有「描述 v1 架构」的头注: {missing}"


def test_interview_docs_are_archived_not_deleted():
    """旧面试文档**整批归档**（规约决策 74），不许丢内容，也不许留在原位。"""
    assert not INTERVIEW_DIR.exists(), (
        "docs/interview/ 又出现了 ⇒ 旧面试手册已归档到 docs/archive/interview/"
    )
    archived = ARCHIVE_DIR / "interview"
    assert archived.is_dir(), "docs/archive/interview/ 不存在"
    files = sorted(archived.glob("*.md"))
    assert len(files) == 9, f"归档的面试文档应有 9 份, 实际 {len(files)} 份"
    for path in files:
        head = path.read_text(encoding="utf-8")[:800]
        assert "归档" in head and "v1" in head, (
            f"{path.name} 没有「描述 v1 架构」头注 ⇒ 半年后会被人当现状读"
        )


# ============================================================
# R4: 数字口径（AGENTS.md 说的与代码事实一致）
# ============================================================


def _pack_golden_count() -> int:
    """包黄金集的条数（真相源 = 包声明的 eval/golden.yaml）。"""
    import yaml

    total = 0
    for path in sorted((REPO_ROOT / "packs").glob("*/eval/golden.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        cases = data.get("cases") or data.get("golden_set") or []
        total += len(cases)
    return total


def test_agents_md_golden_set_count_matches_pack_golden():
    """AGENTS.md 声称的黄金集条数必须 == **包**黄金集的真实条数。"""
    hits = re.findall(r"(?:包黄金集[^\d\n]{0,8}(\d+)\s*条|(\d+)\s*条黄金集)", _read(AGENTS_MD))
    claimed = [int(a or b) for a, b in hits]
    assert claimed, "AGENTS.md 里找不到「包黄金集 N 条 / N 条黄金集」的表述 ⇒ 守卫失明"
    actual = _pack_golden_count()
    assert actual > 0, "包黄金集读不出来 ⇒ 守卫失明"
    wrong = sorted({n for n in claimed if n != actual})
    assert not wrong, f"AGENTS.md 说黄金集 {wrong} 条, 而包黄金集实际 {actual} 条"


def test_agents_md_node_count_matches_kernel_graph():
    """AGENTS.md 说的内核节点数必须 == 编译后内核图的业务节点数。"""
    sys.path.insert(0, str(BACKEND_ROOT))
    from app.agent.kernel.router import get_kernel_graph

    nodes = set(get_kernel_graph().get_graph().nodes)
    actual = len(nodes - {"__start__", "__end__"})
    claimed = [int(m) for m in re.findall(r"图\((\d+)\s*节点\)", _read(AGENTS_MD))]
    assert claimed, "AGENTS.md 里找不到「图(N 节点)」的表述 ⇒ 守卫失明"
    wrong = sorted({n for n in claimed if n != actual})
    assert not wrong, f"AGENTS.md 说内核有 {wrong} 个节点, 实际 {actual} 个"


def test_agents_md_test_count_claims_are_not_inflated():
    """AGENTS.md 的测试条数是**下界**写法，且不得超过实际计数。

    ⚠️ 计数取**生成产物** `docs/test-counts.json`（由
    `python -m scripts.dev.readme_test_counts --write` 生成 ⇒ 不手写），
    **不在本守卫里现跑 pytest --collect-only** —— 那会让每轮全量测试
    多花 ~20 秒，而"生成产物是否与现实一致"由 README 的数字守卫负责。
    """
    import json

    artifact = REPO_ROOT / "docs" / "test-counts.json"
    assert artifact.is_file(), f"生成产物缺失: {artifact} ⇒ 跑 readme_test_counts --write"
    counts = json.loads(artifact.read_text(encoding="utf-8"))

    text = _read(AGENTS_MD)
    backend_claims = [int(m) for m in re.findall(r"(\d+)\+\s*条后端测试", text)]
    frontend_claims = [int(m) for m in re.findall(r"(\d+)\+\s*条前端测试", text)]
    assert backend_claims, "AGENTS.md 里找不到「N+ 条后端测试」⇒ 守卫失明"
    assert frontend_claims, "AGENTS.md 里找不到「N+ 条前端测试」⇒ 守卫失明"
    bad_b = [n for n in backend_claims if n > counts["backend_total"]]
    bad_f = [n for n in frontend_claims if n > counts["frontend_static"]]
    assert not bad_b, (
        f"AGENTS.md 说 {bad_b} 条后端测试, 实际只收集到 {counts['backend_total']} 条 ⇒ 吹大了"
    )
    assert not bad_f, (
        f"AGENTS.md 说 {bad_f} 条前端测试, 实际静态计数只有 {counts['frontend_static']} 条 ⇒ 吹大了"
    )


# ============================================================
# R5: CONTEXT.md —— 新词落地 + 旧词摘除
# ============================================================

#: 规约决策 75 要求随切片落地的**新词**（词条必须成**标题**，
#: 只在正文里被顺口提一次不算「写进 CONTEXT.md」）
NEW_TERMS = (
    "领域包",
    # 2026-12-27 H1 清账: 旧「身份档（current_employee / transfer_to_employee）」已随
    # 四层重构删除 ⇒ 换成为现行多智能体模型「智能体与委派」。
    "智能体与委派",
    "提示条款",
    "初始化器",
    "工作者",
    "验收",
    "笔记",
    "接入验收守卫",
)

#: 绑定在已删除功能上的**旧词**（规约决策 76：随功能删除）
DEAD_TERMS = (
    "knowledge_agent",
    "business_agent",
    "claim_agent",
    "general_conversation",
    "DomainProfile",
    "fusion_priority",
    "agent_outputs",
)


def test_context_md_has_the_new_terms():
    """CONTEXT.md 必须**成条**写上切片 1–3 出现的新词（规约决策 75）。

    ⭐ 判据落在 `## ` 标题上 —— 正文里顺口提一次不算「词条落地」，
    否则删掉词条标题它也不红。
    """
    text = _read(CONTEXT_MD)
    headings = [ln for ln in text.splitlines() if ln.startswith("## ")]
    missing = [t for t in NEW_TERMS if not any(t in h for h in headings)]
    assert not missing, f"CONTEXT.md 少了这些新词的词条标题: {missing}"


def test_context_md_does_not_resurrect_dead_terms():
    """⭐ 旧词只许出现在「已随功能删除」那一节里，不许当活词汇用。

    ⚠️ 判据只扫**该节之前**的部分 —— 那一节本来就要点名它们。
    """
    text = _read(CONTEXT_MD)
    marker = "## ⛔ 已随功能删除的旧词"
    idx = text.find(marker)
    assert idx > 0, "CONTEXT.md 里没有「已随功能删除的旧词」小节 ⇒ 守卫失明"
    live = text[:idx]
    found = [t for t in DEAD_TERMS if t in live]
    assert not found, f"CONTEXT.md 的活词汇部分又出现了已删除的词: {found}"
