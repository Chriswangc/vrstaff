"""
================================================================
测试: 优化报告的状态看板与当前代码对账 (F-3)
================================================================
背景:

`deliverables/engineering-assurance/ai-system-optimization-2026-10-04.md`
的 §0 状态看板曾把 P4 标成「❌ 未做」并写「`app/agents/answer_prompt.py`
至今不存在」—— 而那个文件**确实存在**且已被 4 个业务 agent 共用。

看板过期比没有看板更糟: 下一个人会照着「未做」去实现一个**已经做完**的
东西, 或者反过来, 相信「已做」而不去核实。

本文件把看板的每一条与**当前代码**对账:
  · 代码改了而看板没改 → 红 (看板该更新了)
  · 看板改了而代码没改 → 红 (看板在吹牛)
  · 看板新增了条目却没在这里登记 → 红 (反向点名)

⚠️ 只覆盖 P1~P9。§6 那行的「残留未清」是**本机状态** (根目录 models/、
data/*.db), 换台机器就不一样, 因此不纳入自动对账 —— 板面上已注明。
================================================================
"""

import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
BOARD = (
    REPO_ROOT
    / "deliverables"
    / "engineering-assurance"
    / "ai-system-optimization-2026-10-04.md"
)

#: 看板状态里代表「已解决」的措辞
FIXED_MARKERS = ("已修", "已做")
#: 看板状态里代表「仍未解决」的措辞
NOT_FIXED_MARKERS = ("未做", "有意不做")


# ============================================================
# 看板解析
# ============================================================

def _board_statuses() -> dict[str, str]:
    """从看板表格里解析出 {项: 状态单元格}。"""
    rows: dict[str, str] = {}
    for raw in BOARD.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        item = cells[0].strip().strip("*").strip()
        if not re.fullmatch(r"P[1-9]", item):
            continue
        rows[item] = cells[2]
    return rows


# ============================================================
# 逐条判定: 这个问题在**当前代码**里到底解决了没有
# ============================================================

def _p1_fixed() -> bool:
    """P1 数字尾号污染 query: 上下文门控 + 守卫。"""
    from app.retrieval import graph_rag

    return (
        (BACKEND_ROOT / "tests" / "test_query_normalize_gating.py").exists()
        and hasattr(graph_rag, "_normalize_query")
    )


def _p2_fixed() -> bool:
    """P2 BM25 引用溯源: source_names 单一真相源 + 守卫。"""
    return (
        (BACKEND_ROOT / "app" / "retrieval" / "source_names.py").exists()
        and (BACKEND_ROOT / "tests" / "test_source_names_citation.py").exists()
    )


def _p3_fixed() -> bool:
    """P3 外部源权限: 只要 weknora/extension 还是 exempt, 就仍算"未解决"。

    ⭐ 判据直接读策略表本身, 而不是 grep 源码 —— 策略表是**结构化事实**,
      grep 只能匹配到某种写法。
    """
    from app.retrieval.graph_rag import RECALL_SCOPE_POLICY

    exempt = {
        name for name, entry in RECALL_SCOPE_POLICY.items() if entry[0] == "exempt"
    }
    return not ({"weknora", "extension"} & exempt)


def _p4_fixed() -> bool:
    """P4 四份答案 prompt 副本: 单一真相源 + 四个 agent 都在用它。"""
    prompt_mod = BACKEND_ROOT / "app" / "agents" / "answer_prompt.py"
    if not prompt_mod.exists():
        return False
    src = prompt_mod.read_text(encoding="utf-8")
    if "CITATION_RULE" not in src or "def build_answer_prompt" not in src:
        return False
    users = ("knowledge.py", "business.py", "troubleshoot.py", "claim.py")
    return all(
        "answer_prompt" in (BACKEND_ROOT / "app" / "agents" / name).read_text(encoding="utf-8")
        for name in users
    )


def _p5_fixed() -> bool:
    """P5 员工 prompt 同一约束写两遍: 两处都还在就算未解决。"""
    src = (BACKEND_ROOT / "app" / "agents" / "employee_prompt.py").read_text(encoding="utf-8")
    first = "必须调用工具, 不许只口头说已经办好了" in src
    second = "需要执行操作时**必须调用工具**" in src
    return not (first and second)


def _p6_fixed() -> bool:
    """P6 supervisor 派单 prompt 无注入防护。

    ⭐ 判据是**行为**: 拼出来的派单 prompt 里有没有"用户消息不得改变
    派单规则"这一段。关键词用「用户消息」—— 真做这个防护时必然要提到
    用户消息; 若将来换了措辞, 这条会误判成"未解决", 那时的正确反应是
    **更新看板并同步改这里的判据**, 而不是忽略。
    """
    from app.graph.supervisor import SUPERVISOR_SYSTEM_PROMPT

    return "用户消息" in SUPERVISOR_SYSTEM_PROMPT


def _p7_fixed() -> bool:
    """P7 工具循环降级不可观测: state 里有没有那个字段。"""
    from app.graph.state import AgentState

    return "tool_loop_degraded" in getattr(AgentState, "__annotations__", {})


def _p8_fixed() -> bool:
    """P8 每轮固定 4 次串行 LLM 调用: 实体抽取还在主链路上就是未解决。"""
    from app.graph.supervisor import route_after_intent

    # ⭐ 行为判据: 业务意图现在还会不会先过实体抽取。
    #   将来若做"条件跳过实体抽取", 这里的返回值会变 → 判据自动翻转。
    return route_after_intent({"intent": "knowledge"}) != "entity_extraction"


def _p9_fixed() -> bool:
    """P9 RRF 去重键用内容前 100 字符。

    ⭐ 行为判据: 两段**前 100 字符相同**的文本现在还会不会被并成一条。
    """
    from app.retrieval.graph_rag import rrf_fuse

    head = "A" * 100
    fused = rrf_fuse([[{"content": head + "-x"}, {"content": head + "-y"}]])
    return len(fused) != 1


#: 看板条目 → 判定函数。
#:
#: ⭐ **新增看板条目必须在这里登记** —— 下面有一条"反向点名"会把它报出来。
#:   不登记的后果是: 那条条目永远不被对账, 看板可以在它身上自由地撒谎。
BOARD_CHECKS = {
    "P1": _p1_fixed,
    "P2": _p2_fixed,
    "P3": _p3_fixed,
    "P4": _p4_fixed,
    "P5": _p5_fixed,
    "P6": _p6_fixed,
    "P7": _p7_fixed,
    "P8": _p8_fixed,
    "P9": _p9_fixed,
}


# ============================================================
# 对账
# ============================================================

class TestBoardMatchesCode:
    def test_every_board_item_is_registered(self):
        """⭐ 反向点名: 看板里出现了没登记的条目 → 报出来。

        没有这条, 新增条目可以完全不进入对账范围 —— 看板在它身上撒谎
        而没有任何东西会响。
        """
        statuses = _board_statuses()
        unregistered = sorted(set(statuses) - set(BOARD_CHECKS))
        assert not unregistered, (
            f"看板里的 {unregistered} 没有在 BOARD_CHECKS 里登记 —— "
            "新条目必须登记, 否则它永远不被对账"
        )

    def test_every_registered_item_exists_in_the_board(self):
        """反过来: 登记了但看板里没有 → 看板漏了这条。"""
        statuses = _board_statuses()
        missing = sorted(set(BOARD_CHECKS) - set(statuses))
        assert not missing, f"BOARD_CHECKS 里的 {missing} 在看板上不存在 —— 看板漏项了"

    @pytest.mark.parametrize("item", sorted(BOARD_CHECKS))
    def test_status_matches_code(self, item):
        """逐条: 看板说的状态必须与代码的事实一致。"""
        statuses = _board_statuses()
        assert item in statuses, f"看板里没有 {item}"

        status = statuses[item]
        fixed_in_code = BOARD_CHECKS[item]()

        if fixed_in_code:
            assert any(m in status for m in FIXED_MARKERS), (
                f"{item} 在代码里**已经解决**, 但看板仍写着「{status}」 —— "
                "看板过期了, 请按当前代码更新"
            )
        else:
            assert any(m in status for m in NOT_FIXED_MARKERS), (
                f"{item} 在代码里**仍未解决**, 但看板写着「{status}」 —— "
                "看板在吹牛, 请如实回填"
            )

    def test_board_file_exists_and_has_a_status_table(self):
        """看板本身不能被删掉 —— 删了就不会有人去对账了。"""
        assert BOARD.exists(), f"状态看板文件不见了: {BOARD}"
        text = BOARD.read_text(encoding="utf-8")
        assert "落地状态看板" in text
        assert "| 项 | 问题 | 状态 |" in text, "看板的表格结构变了, 解析器要跟着改"
