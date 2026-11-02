"""文档漂移守卫: 文档里写的数字必须与**代码里的事实**一致。

为什么需要这条守卫:
    文档漂移是"最便宜也最常见"的一类腐烂 —— 它不会让任何测试变红,
    只会让人**按着过时的文档做决定**。而本项目的文档密度很高
    (AGENTS.md / LEARN.md / design/ / docs/interview/),
    里面的数字(节点数 / 意图数 / 员工数 / 黄金集条数)是读者最常引用的部分。

⭐ 本守卫的做法与一般文档检查不同:
    **从文档里解析数字**, 再与代码的实际值比对 ——
    而不是把期望数字硬编码在测试里。

    差别很关键:
      · 硬编码期望值 → 文档改了、代码没改, 守卫仍然绿(它只校验代码自洽)
      · 从文档解析   → 文档说"20 个节点"、代码是 19 个, 立刻红

    所以这条守卫**真的会因为改文档而变红**, 这正是它的用途。

⭐ 为什么用**定点断言**而不是"扫全文所有数字":
    AGENTS.md 里也有**历史描述**的数字 —— 例如"5 个员工类各写一个
    system_prompt"讲的是**事故发生时**的状态(那时确实只有 5 个员工类),
    它不是当前事实, 不该拿来跟现在的注册表比。

    所以每条守卫都指定数字在文档里的**确切位置**(正则),
    只校验"当前事实"的那几处表述。这样既不会误报历史叙述,
    又能在当前事实漂移时立刻响。

⚠️ 匹配不到文档表述时**判红**而不是跳过:
    跳过会让守卫"看起来在跑但其实没检查"(本项目吃过一次亏:
    一条正则守卫因为拼错了常量名而永远匹配不到, 于是它守的东西
    早就坏了它也不响)。措辞变了就同步更新本守卫, 这是有意的摩擦。
"""

from __future__ import annotations

import json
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


def _graph_node_count() -> int:
    """图里的真实节点数 (编译一遍, 不猜)。

    ⚠️ 必须排除 LangGraph 的伪节点 (__start__ / __end__):
       编译后的图把它们也算进 .nodes, 不排除就会多算 1 个 ——
       而这会让"文档说 19、代码算 20"这种**假漂移**天天出现,
       守卫一旦天天误报, 就会被习惯性忽略, 那比没有守卫更糟。
    """
    from app.graph.supervisor import build_supervisor_graph

    nodes = set(build_supervisor_graph().nodes)
    return len(nodes - {"__start__", "__end__"})


def _golden_set_size() -> int:
    from app.evaluation.paths import spec_file

    data = json.loads(spec_file("evaluation-golden-set.json").read_text(encoding="utf-8"))
    return len(data.get("golden_set") or [])


def _multihop_set_size() -> int:
    from app.evaluation.paths import spec_file

    data = json.loads(
        spec_file("evaluation-multihop-set.json").read_text(encoding="utf-8")
    )
    return len(data.get("multihop_set") or [])


def _profile_intent_count() -> int:
    from app.domain.loader import get_profile

    return len(get_profile().intents)


def _employee_count() -> int:
    from app.domain.employees import load_employees

    return len(load_employees())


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


#: AGENTS.md 里**指代编排图节点数**的几种表述。
#:
#: ⚠️ 刻意**不**用泛泛的 `(\d+) 个节点` —— 那个正则会连带命中
#:   · "6 个节点里有 4 个是 None"（讲 state 合并, 不是编排图）
#:   · "222 个节点"（讲 Neo4j **图谱**里的节点数, 也不是编排图）
#: 两种都是**别的东西**的节点数, 混进来会让守卫天天误报 ——
#: 一个天天误报的守卫会被习惯性忽略, 那比没有守卫更糟。
AGENTS_NODE_PATTERNS: tuple[str, ...] = (
    r"(\d+) 个节点图",                # 目录树
    r"(\d+) 节点图",                  # 课程结构表 / L0 描述
    r"完整图共 \*\*(\d+) 个节点\*\*",  # 数字员工分支那节
)

LEARN_NODE_PATTERNS: tuple[str, ...] = (
    r"(\d+) 节点图",
    r"(\d+) 节点 LangGraph",
)

#: 描述 DAG 编排画布的那一行的**锚点** —— 只看含它的行。
#:
#: ⭐ 为什么不用"扫全文所有「N 节点/M 边」":
#:   AGENTS.md 里也有**历史描述**的数字(讲事故当时的状态),
#:   拿它们跟现在的投影比 ⇒ 天天假报 ⇒ 守卫被忽略 ⇒ 比没有守卫更糟。
#:   ⇒ 只锚定**当前事实**的那一处描述。
DAG_CANVAS_DOC_ANCHOR = "components/pages/dagTopology.ts"


def _dag_canvas_counts() -> tuple[int, int]:
    """从**前端投影**里数出 (节点数, 边数)（D-9 守卫的真相源）。

    ⭐ 为什么用 `dagTopology.ts` 而不是 `.mmd`:
      `.mmd` 的文件名带日期(每次重导就换名) ⇒ 路径会漂 ⇒ 守卫会突然失明;
      而 `.ts` 是稳定路径, 且 `frontend/tests/dagTopologySync.test.ts`
      已经把它与 `.mmd` **逐条比对** ⇒ 两者等价, 用 `.ts` 更稳。
    ⭐ 数法与 `.ts` 的字面量一一对应:
      节点 = `{ id: '...' }` 行; 边 = `{ from: '...' }` 行。
    """
    import re as _re
    from pathlib import Path

    from app.evaluation.paths import repo_root

    src = (Path(repo_root()) / "frontend" / "src" / "components" / "pages" / "dagTopology.ts").read_text(
        encoding="utf-8"
    )
    nodes = len(_re.findall(r"(?m)^\s*\{ id: '", src))
    edges = len(_re.findall(r"(?m)^\s*\{ from: '", src))
    return nodes, edges


# ============================================================
# AGENTS.md
# ============================================================

class TestAgentsMdGraphFacts:
    def test_node_count_everywhere_is_correct(self):
        """节点数: 文档里**每一处**提及都必须等于图里真实的节点数

        ⚠️ 用"全部相等"而不是"至少一处相等"——
           同一文件里出现 18 与 19 两个数(LEARN.md 曾如此)时,
           "至少一处相等"会绿, 而读者引用到那个错的数照样踩坑。
        """
        doc = _agents_md()
        nums: list[int] = []
        for pattern in AGENTS_NODE_PATTERNS:
            nums += _all_numbers(doc, pattern)
        assert nums, "AGENTS.md 里找不到节点数的表述 —— 守卫失效, 请同步更新本用例"
        actual = _graph_node_count()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"AGENTS.md 里这些地方说节点数是 {wrong}, 而图里实际有 {actual} 个节点"
        )

    def test_dag_canvas_figures_match_the_projection(self):
        """⭐ DAG 编排画布那行的「N 节点/M 边」必须等于**投影里的真值**（D-9）

        背景（2026-10-29 批次 8-E 实测）：
          AGENTS.md 写「真实 **21 节点/49 边**拓扑」，而真值是 **22 节点/62 边**
          （`dagTopology.ts` 文件头 + `.mmd` dump + AGENTS.md 另一处 + CHANGELOG 一处
          —— **四处一致，只有那一行是旧的**）。

        ⭐⭐ 为什么上面那条 `test_node_count_everywhere_is_correct` **没抓到**:
          它的 `AGENTS_NODE_PATTERNS` 只认「N 个节点图 / N 节点图 / 完整图共 **N 个节点**」
          这几种表述 ⇒ **「N 节点/M 边」这种写法不在它的视野里**
          ⇒ 匹配不到 ⇒ 不是判红，是**静默跳过**。
          ⇒ 这正是本文件开头写的那条纪律的又一次复现：
          **匹配不到文档表述时判红，而不是跳过** —— 所以下面这条自己判"找到没有"。

        ⭐⭐ 为什么**不能**把这条并进 `test_node_count_everywhere_is_correct`:
          两处口径**根本不同** ——
            · `_graph_node_count()` = 20（**业务节点**，排除 __start__/__end__）
            · 画布上的节点数     = 22（**含** __start__/__end__）
          混进同一个断言 ⇒ 天天假报 ⇒ 守卫会被习惯性忽略（那比没有守卫更糟）。
        """
        doc = _agents_md()
        # ⭐ 只看**描述画布的那一行**(锚点 = 文件路径) ⇒ 避开历史叙述里的数字
        #   (例如 §23 里"曾经写着 21 节点/49 边"那种**回顾性**引用)。
        lines = [ln for ln in doc.splitlines() if DAG_CANVAS_DOC_ANCHOR in ln]
        assert lines, (
            f"锚点失效: AGENTS.md 里找不到含 {DAG_CANVAS_DOC_ANCHOR!r} 的描述行 "
            f"⇒ 本守卫失明(它什么都没检查)"
        )
        actual_nodes, actual_edges = _dag_canvas_counts()
        found = 0
        for ln in lines:
            for n, m in re.findall(r"(\d+)\s*节点\s*/\s*(\d+)\s*边", ln):
                found += 1
                assert int(n) == actual_nodes, (
                    f"AGENTS.md 说画布是 {n} 节点, 而投影里是 {actual_nodes} 个节点"
                )
                assert int(m) == actual_edges, (
                    f"AGENTS.md 说画布是 {m} 边, 而投影里是 {actual_edges} 条边"
                )
        assert found, (
            f"含 {DAG_CANVAS_DOC_ANCHOR!r} 的那行里找不到「N 节点/M 边」的表述 "
            f"⇒ 文档写法变了 ⇒ 本守卫失明(它什么都没检查)"
        )

    def test_intent_count(self):
        """意图数: profile 是真相源"""
        doc = _agents_md()
        nums = _all_numbers(doc, r"(\d+)\s*意图分类")
        assert nums, "AGENTS.md 里找不到意图数的表述"
        actual = _profile_intent_count()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"AGENTS.md 里这些地方说意图数是 {wrong}, 而 profile 里有 {actual} 个意图"
        )

    def test_golden_set_size(self):
        """黄金集条数: 文档与规格文件必须一致"""
        doc = _agents_md()
        nums = _all_numbers(doc, r"(\d+)\s*条(?:黄金集|金标)")
        assert nums, "AGENTS.md 里找不到黄金集条数的表述"
        actual = _golden_set_size()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"AGENTS.md 里这些地方说黄金集 {wrong} 条, 而规格文件里是 {actual} 条"
        )


class TestAgentsMdEmployeeFacts:
    """⭐ 员工数用**定点**断言: 只校验"当前事实"的那几处表述。

    AGENTS.md 里也有历史数字(如"5 个员工类各写一个 system_prompt"
    讲的是事故当时的状态), 那些不是当前事实, 不参与比对。
    """

    def test_roster_headcount_in_directory_tree(self):
        """目录树里的岗位数"""
        doc = _agents_md()
        m = re.search(r"employees\.py（数字员工节点: 派单/干活/转交, (\d+) 个岗位）", doc)
        assert m, "AGENTS.md 目录树里的岗位数表述不见了 —— 请同步更新本用例"
        actual = _employee_count()
        assert int(m.group(1)) == actual, (
            f"AGENTS.md 目录树说 {m.group(1)} 个岗位, 而注册表里有 {actual} 个"
        )

    def test_registry_headcount(self):
        """employees_profiles 注册表的人数 (中文数字也算)"""
        doc = _agents_md()
        m = re.search(r"employees_profiles/（(.)员工注册表", doc)
        assert m, "AGENTS.md 里的员工注册表人数表述不见了 —— 请同步更新本用例"
        cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        actual = _employee_count()
        got = cn.get(m.group(1)) or int(m.group(1)) if m.group(1).isdigit() else cn.get(m.group(1))
        assert got == actual, (
            f"AGENTS.md 说注册表里有 {got} 个员工, 而实际有 {actual} 个"
        )

    def test_dispatch_branch_lists_every_employee(self):
        """⭐ 数字员工分支那一条必须**列出全部**员工 id

        少列一个 → 读者以为只有那几个岗位, 而实际上名册上还有别人。
        """
        from app.domain.employees import load_employees

        doc = _agents_md()
        m = re.search(r"员工分支.*?`([a-z_/]+)` 从 `domain/employees\.py` 注册表派生", doc)
        assert m, "AGENTS.md 里数字员工分支的岗位清单表述不见了 —— 请同步更新本用例"
        listed = {x for x in m.group(1).split("/") if x}
        actual = set(load_employees().keys())
        assert listed == actual, (
            f"AGENTS.md 列的岗位是 {sorted(listed)}, 而注册表里是 {sorted(actual)}"
        )

    def test_every_employee_node_named_in_docs_exists(self):
        """⭐ 文档里点名的**节点名**必须真的存在

        反向检查: 文档点名了某个员工节点(比如 ops_employee),
        而代码里那个节点被删了/改名了 → 文档在教一个不存在的东西。

        ⚠️ 只查**已注册节点命名空间**里的标识符:
           `current_employee` 是 state 字段名, `deep_employee` 是模块名,
           它们长得像节点名但不是节点 —— 混进来会让守卫只会误报。
        """
        from app.graph.supervisor import EMPLOYEE_NODES

        doc = _agents_md()
        mentioned = set(re.findall(r"\b([a-z]+_employee)\b", doc))
        known = set(EMPLOYEE_NODES)
        # 非节点的同形标识符: state 字段名 + 后端模块名
        not_a_node = {
            "current_employee",
            "deep_employee",
            "base_employee",
        }
        unknown = mentioned - known - not_a_node
        assert not unknown, (
            f"AGENTS.md 提到了不存在的员工节点: {sorted(unknown)}。"
            f"已注册的: {sorted(known)}"
        )


class TestLearnMdFacts:
    def test_node_count_everywhere_is_correct(self):
        """LEARN.md 里每一处节点数都必须正确

        ⚠️ LEARN.md 曾同时写着 "18 节点图"(错的)与 "19 节点"(对的),
           而"至少一处相等"的断言会绿 —— 读者引用到前者照样踩坑。
        """
        doc = _learn_md()
        nums: list[int] = []
        for pattern in LEARN_NODE_PATTERNS:
            nums += _all_numbers(doc, pattern)
        assert nums, "LEARN.md 里找不到节点数的表述"
        actual = _graph_node_count()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"LEARN.md 里这些地方说节点数是 {wrong}, 而图里实际有 {actual} 个"
        )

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


class TestOtherDocsFacts:
    """⭐ design/ 与 docs/ 里的编排事实也要一致

    AGENTS.md 只是文档矩阵的一角 —— 实测 `researcher` 员工上线让节点数
    从 18 变 19 时, **只有** AGENTS.md 与 LEARN.md 被改了,
    `design/architecture.md` 与 `docs/learning/glossary.md` 漏掉,
    于是同一仓库里同时存在"18 个节点图"和"19 个节点图"的说法。

    所以守卫必须覆盖**不止一处**文档, 否则"改了一处忘了另一处"
    这个最常见的漂移形态照样漏网。
    """

    def _read(self, *parts: str) -> str:
        from app.evaluation.paths import repo_root

        return (repo_root().joinpath(*parts)).read_text(encoding="utf-8")

    def test_architecture_md_node_count(self):
        doc = self._read("design", "architecture.md")
        nums = _all_numbers(doc, r"(\d+)\s*个节点图")
        assert nums, "design/architecture.md 里找不到节点数的表述"
        actual = _graph_node_count()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"design/architecture.md 里这些地方说节点数是 {wrong}, 而图里实际有 {actual} 个"
        )

    def test_glossary_md_node_count(self):
        doc = self._read("docs", "learning", "glossary.md")
        nums = _all_numbers(doc, r"\*\*(\d+)\s*节点图")
        assert nums, "docs/learning/glossary.md 里找不到节点数的表述"
        actual = _graph_node_count()
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"docs/learning/glossary.md 里这些地方说节点数是 {wrong}, 而图里实际有 {actual} 个"
        )

    def test_glossary_md_retrieval_path_count(self):
        """术语表说"几路混合检索"必须等于生产代码的召回路数"""
        from app.retrieval.graph_rag import RECALL_PATHS

        doc = self._read("docs", "learning", "glossary.md")
        nums = _numbers_maybe_cn(doc, r"\*\*(\d+|[一二三四五六七八九十])\s*路混合检索\*\*")
        assert nums, "docs/learning/glossary.md 里找不到检索路数的表述"
        actual = len(RECALL_PATHS)
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"docs/learning/glossary.md 说 {wrong} 路混合检索, 而生产代码是 {actual} 路"
            f"({list(RECALL_PATHS)})"
        )

    def test_architecture_md_retrieval_path_count(self):
        from app.retrieval.graph_rag import RECALL_PATHS

        doc = self._read("design", "architecture.md")
        nums = _numbers_maybe_cn(doc, r"(\d+|[一二三四五六七八九十])\s*路混合检索")
        assert nums, "design/architecture.md 里找不到检索路数的表述"
        actual = len(RECALL_PATHS)
        wrong = sorted({n for n in nums if n != actual})
        assert not wrong, (
            f"design/architecture.md 说 {wrong} 路混合检索, 而生产代码是 {actual} 路"
        )


class TestSpecSetsAreLoadable:
    def test_golden_set_file_parses(self):
        """规格文件必须能被解析 (文档说的 48 条得真的读得出来)"""
        assert _golden_set_size() > 0

    def test_multihop_set_file_parses(self):
        from app.evaluation.multihop import load_multihop_set

        cases = load_multihop_set()
        assert len(cases) == _multihop_set_size()

    def test_spec_meta_total_matches_actual_count(self):
        """规格文件自己的 meta.total 也要与实际条数一致"""
        from app.evaluation.paths import spec_file

        for name, _key, counter in (
            ("evaluation-golden-set.json", "golden_set", _golden_set_size),
            ("evaluation-multihop-set.json", "multihop_set", _multihop_set_size),
        ):
            data = json.loads(spec_file(name).read_text(encoding="utf-8"))
            meta_total = (data.get("meta") or {}).get("total")
            actual = counter()
            assert meta_total == actual, (
                f"{name} 的 meta.total={meta_total}, 实际条数={actual}"
            )
