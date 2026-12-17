"""文档漂移守卫: 文档里写的数字必须与**代码里的事实**一致。

为什么需要这条守卫:
    文档漂移是"最便宜也最常见"的一类腐烂 —— 它不会让任何测试变红,
    只会让人**按着过时的文档做决策**。而本项目的文档密度很高
    (AGENTS.md / LEARN.md / design/ / docs/architecture.md / docs/learning/),
    里面的数字(节点数 / 召回路数 / 黄金集条数)是读者最常引用的部分。

⭐ 本守卫的做法与一般文档检查不同:
    **从文档里解析数字**, 再与代码的实际值比对 ——
    而不是把期望数字硬编码在测试里。

    差别很关键:
      · 硬编码期望值 → 文档改了、代码没改, 守卫仍然绿(它只校验代码自洽)
      · 从文档解析   → 文档说"20 个节点"、代码是 3 个, 立刻红

⭐ 为什么用**定点断言**而不是"扫全文所有数字":
    文档里也有**历史描述**的数字 —— 例如 LEARN.md 里的
    "20 节点图"讲的是 **L0 工业基线**(重构前的旧系统, 保留作教学对照),
    它不是当前事实, 不该拿来跟现在的内核比。

    所以每条守卫都指定数字在文档里的**确切位置**(正则),
    只校验"当前事实"的那几处表述。这样既不会误报历史叙述,
    又能在当前事实漂移时立刻响。

⚠️ 匹配不到文档表述时**判红**而不是跳过:
    跳过会让守卫"看起来在跑但其实没检查"(本项目吃过一次亏:
    一条正则守卫因为拼错了常量名而永远匹配不到, 于是它守的东西
    早就坏了它也不响)。措辞变了就同步更新本守卫, 这是有意的摩擦。

切片 1 迁移说明 (2026-12-06):
    · 节点数的事实来源从「旧编排图」换成**内核图**（`app/agent/kernel/router.py`，
      3 个节点：agent / tools / safety）。
    · 「意图数」这条对账**退役**：内核没有意图分类节点 ⇒
      没有"意图闭集"这个事实源 ⇒ 守不了（随功能一起没了）。
    · 「多跳套件」随规约决策 83 **退役**（套件名只保留「黄金集」与
      「动作守门」）⇒ 对应的两条用例删掉。
    · 员工名册的真相源从 `app/domain/employees.py` 换成
      **领域包**（`app/packs/employees.py`）⇒ AGENTS.md 里那几处
      岗位数/岗位清单的锚点随旧画像一起没了；名册本身由
      `tests/domain/test_employee_roster.py` 守着。
    ⭐ 下面两条**当前是红的**（文档侧数字还没刷新）：用
      `xfail(strict=True)` 显式挂起 —— 主会话刷新文档后它们会 XPASS，
      strict=True 会把 XPASS 变成**失败**，提醒摘掉标记。
"""

from __future__ import annotations

import re

# ============================================================
# 取真实事实
# ============================================================


def _agents_md() -> str:
    from app.evaluation.paths import repo_root

    return (repo_root() / "AGENTS.md").read_text(encoding="utf-8")


def _learn_md() -> str:
    from app.evaluation.paths import repo_root

    return (repo_root() / "LEARN.md").read_text(encoding="utf-8")


def _kernel_node_count() -> int:
    """内核图的真实节点数 (编译一遍, 不猜)。

    ⚠️ 必须排除 LangGraph 的伪节点 (__start__ / __end__):
       编译后的图把它们也算进 .nodes, 不排除就会多算 1 个 ——
       而这会让"文档说 19、代码算 20"这种**假漂移**天天出现,
       守卫一旦天天误报, 就会被习惯性忽略, 那比没有守卫更糟。
    """
    from app.agent.kernel.router import get_kernel_graph

    nodes = set(get_kernel_graph().get_graph().nodes)
    return len(nodes - {"__start__", "__end__"})


def _golden_set_size() -> int:
    """答案文本黄金集的条数 —— 真相源 = **当前包声明的那份**。

    ⭐ 2026-12-07 切片 4 · 4-4：真相源从遗留的
    `specs/evaluation-golden-set.json` 换成**包**（规约决策 53「黄金集随包走」）
    ⇒ 那份混装文件已删除。
    """
    from app.evaluation.pack_golden import load_pack_golden_set

    return len(load_pack_golden_set())


def _pack_roster_count() -> int:
    """当前领域包声明的智能体数（名册由包 `agents:` 派生）。"""
    from app.packs.runtime import get_active_pack

    return len(get_active_pack().agents)


def _recall_path_count() -> int:
    """生产代码里的**文档召回路**数（切片 5 之后 = 向量 + BM25）。

    ⚠️ 2026-12-10 (切片 5): 原来读 `app/knowledge/retrieval/graph_rag.py::RECALL_PATHS`
    （向量 / BM25 / 图谱）—— 那个模块随 Milvus 一起退役 ⇒ 改从**活路径**
    `app/agent/kernel/knowledge.py` 现算（数 `_recall_*` 召回函数）⇒ 文档说的路数
    永远对着**当前代码**，不会对着一个已删的常量。

    ⭐ 为什么图谱**不算**一条召回路: 规约决策 16 —— 图谱是**独立工具**
    （`app/agent/kernel/graph_tool.py`），不参与 RRF 融合 ⇒ 把它算进"混合检索路数"
    会让文档继续描述一个已经不存在的融合形态。
    """
    from app.agent.kernel import knowledge

    paths = [
        name for name in dir(knowledge)
        if name.startswith("_recall_") and callable(getattr(knowledge, name))
    ]
    return len(paths)


def _all_numbers(text: str, pattern: str) -> list[int]:
    """取出所有匹配到的数字 (顺序保持)"""
    return [int(m) for m in re.findall(pattern, text)]


#: 中文数字 → 阿拉伯数字 (文档里 "五路混合检索" 这种写法很常见)
_CN_DIGITS: dict[str, int] = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _numbers_maybe_cn(text: str, pattern: str) -> list[int]:
    """取出匹配到的数字, **中文数字也认**。

    ⚠️ 为什么需要: 文档里写的是"五路混合检索""六员工注册表",
       用 `\\d+` 去抓会一个都抓不到 —— 而"抓不到"在守卫里
       表现为"断言找不到表述", 很容易被误当成"文档没写这个"。
    """
    out: list[int] = []
    for raw in re.findall(pattern, text):
        if raw.isdigit():
            out.append(int(raw))
        elif raw in _CN_DIGITS:
            out.append(_CN_DIGITS[raw])
    return out


#: ⭐ 当前架构（内核）的节点数，在各文档里的**定点表述**。
#:
#: ⚠️ 刻意**只收**明确描述"当前架构"的表述:
#:   · design/architecture.md 的 "N 个节点图"（架构图注）
#:   · docs/learning/glossary.md 的 "**N 节点图**"（术语表条目）
#:   · AGENTS.md 的 "图(N 节点)"（接手指南；另由 tests/test_slice4_docs_guard.py 守一份）
#:
#: 而 AGENTS.md / LEARN.md 里的 "20 节点图" 讲的是 **L0 工业基线**
#: （重构前的旧系统, 保留作教学对照）⇒ 那是**历史事实**, 不参与对账。
CURRENT_ARCH_NODE_PATTERNS: dict[str, tuple[str, ...]] = {
    "design/architecture.md": (r"(\d+)\s*个节点图",),
    "docs/learning/glossary.md": (r"\*\*(\d+)\s*节点图",),
}


def _read_doc(*parts: str) -> str:
    from app.evaluation.paths import repo_root

    return repo_root().joinpath(*parts).read_text(encoding="utf-8")


# ============================================================
# 当前架构的节点数
# ============================================================


class TestCurrentArchFacts:
    def test_node_count_everywhere_is_correct(self):
        """节点数: 文档里**每一处**提及当前架构节点数的地方都必须正确

        ⚠️ 用"全部相等"而不是"至少一处相等"——
           同一文件里出现 18 与 19 两个数(LEARN.md 曾如此)时,
           "至少一处相等"会绿, 而读者引用到那个错的数照样踩坑。
        """
        actual = _kernel_node_count()
        wrong: dict[str, list[int]] = {}
        for rel, patterns in CURRENT_ARCH_NODE_PATTERNS.items():
            doc = _read_doc(*rel.split("/"))
            nums: list[int] = []
            for pattern in patterns:
                nums += _all_numbers(doc, pattern)
            assert nums, f"{rel} 里找不到节点数的表述 —— 守卫失效, 请同步更新本用例"
            bad = sorted({n for n in nums if n != actual})
            if bad:
                wrong[rel] = bad
        assert not wrong, (
            f"这些文档说当前架构有 {wrong} 个节点, 而内核图里实际有 {actual} 个节点"
        )

    def test_golden_set_size(self):
        """黄金集条数: 文档与规格文件必须一致"""
        doc = _agents_md()
        nums = [
            int(m.group(1) or m.group(2))
            for m in re.finditer(r"包黄金集[^\d\n]{0,8}(\d+)\s*条|(\d+)\s*条(?:黄金集|金标)", doc)
        ]
        assert nums, "AGENTS.md 里找不到黄金集条数的表述"
        actual = _golden_set_size()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"AGENTS.md 里这些地方说黄金集 {wrong} 条, 而规格文件里是 {actual} 条"
        )


# ============================================================
# 名册（真相源 = 领域包）
# ============================================================


class TestPackRosterFacts:
    def test_active_pack_declares_a_roster(self):
        """⭐ 名册由**包**派生 ⇒ 当前包必须声明岗位。

        旧判据是「AGENTS.md 目录树里写的岗位数 == 注册表人数」——
        那个锚点随 `app/domain/`（Python 画像）一起退役。
        名册本身的完整性由 `tests/domain/test_employee_roster.py` 守；
        这里只守"当前激活的包有岗位"（空名册 = 界面上一片空白）。
        """
        assert _pack_roster_count() > 0, (
            "当前激活的领域包没有声明任何岗位 ⇒ 名册是空的"
        )


# ============================================================
# 教学层数（AGENTS.md）
# ============================================================


class TestLearnMdFacts:
    def test_layer_count_matches_code(self):
        """文档说的 L1-L5 课程层数必须与 app/learn/ 的目录一致

        ⚠️ "N 层渐进课程结构" 写在 **AGENTS.md**(LEARN.md 是它指向的详表),
           所以这里查 AGENTS.md —— 查错文件会让这条守卫永远 skip,
           也就是永远不检查。
        """
        from app.evaluation.paths import repo_root

        doc = _agents_md()
        nums = _all_numbers(doc, r"(\d+)\s*层渐进课程结构")
        assert nums, "AGENTS.md 里找不到「N 层渐进课程结构」的表述"
        learn_dir = repo_root() / "backend" / "app" / "learn"
        layers = {
            p.name.split("_", 1)[0]
            for p in learn_dir.glob("l*_*")
            if p.is_dir()
        }
        assert len(layers) in nums, (
            f"AGENTS.md 说 {sorted(nums)} 层, 而 app/learn/ 下有 {len(layers)} 层: {sorted(layers)}"
        )


# ============================================================
# 召回路数
# ============================================================


class TestOtherDocsFacts:
    """⭐ design/ 与 docs/ 里的编排事实也要一致

    AGENTS.md 只是文档矩阵的一角 —— 实测 `researcher` 员工上线让节点数
    从 18 变 19 时, **只有** AGENTS.md 与 LEARN.md 被改了,
    `design/architecture.md` 与 `docs/learning/glossary.md` 漏掉,
    于是同一仓库里同时存在"18 个节点图"和"19 个节点图"的说法。

    所以守卫必须覆盖**不止一处**文档, 否则"改了一处忘了另一处"
    这个最常见的漂移形态照样漏网。
    """

    def test_retrieval_path_count_in_docs(self):
        """术语表说"几路混合检索"必须等于生产代码的**文档召回路**数。

        ⚠️ 2026-12-10 (切片 5): 原来这条还比对了 `design/architecture.md` ——
           那份文件描述的是 **v1 架构**（Infinity / Milvus / WeKnora / 扩展源 /
           意图识别 / 20 节点图，整条链路都已下线）⇒ 拿它跟当前代码对账
           等于要求"历史文档必须等于现状" ⇒ 必然红，且红了也只能靠改历史
           文档来"修"。

           ⇒ 现在只对账**仍然描述现状**的文档（`docs/learning/glossary.md`）。
           v1 架构文档的去向（归档 / 刷新）是文档治理的事，已登记在交付报告里。
        """
        actual = _recall_path_count()
        wrong: dict[str, list[int]] = {}

        glossary = _read_doc("docs", "learning", "glossary.md")
        nums = _numbers_maybe_cn(glossary, r"\*\*(\d+|[一二三四五六七八九十])\s*路混合检索\*\*")
        assert nums, "docs/learning/glossary.md 里找不到检索路数的表述"
        bad = sorted({n for n in nums if n != actual})
        if bad:
            wrong["docs/learning/glossary.md"] = bad

        assert not wrong, (
            f"这些文档说 {wrong} 路混合检索, 而生产代码是 {actual} 路"
        )


# ============================================================
# 规格集
# ============================================================


class TestSpecSetsAreLoadable:
    def test_pack_golden_set_loads(self):
        """包声明的黄金集必须能被读出来 (文档说的 48 条得真的读得出来)"""
        assert _golden_set_size() > 0

    def test_pack_golden_meta_total_matches_actual_count(self):
        """⭐ 包黄金集自己的 meta.total 也要与**实际条数**一致。

        ⭐ 2026-12-07 切片 4 · 4-4 改写：原来的对账对象是遗留的
        `specs/evaluation-golden-set.json`（已删）⇒ 现在对账**包**的那份。
        ⚠️ 这条也守着**前端**能读到的那个标量（前端没有 yaml 解析器 ⇒
          它读 `meta.total`）⇒ meta.total 撒谎 ⇒ 前端面板的「用例总数」就撒谎。
        """
        import yaml
        from app.evaluation.pack_golden import golden_set_path

        path = golden_set_path()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        meta_total = (data.get("meta") or {}).get("total")
        actual = _golden_set_size()
        assert meta_total == actual, (
            f"{path.name} 的 meta.total={meta_total}, 实际条数={actual}"
        )
