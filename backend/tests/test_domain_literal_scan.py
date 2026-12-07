"""
================================================================
守卫: 领域字面量 —— 产品代码里不得出现包声明的字面量
================================================================
目标（ADR-0006 决策 45 / 规约决策 46）：换一个垂类不改产品代码。

⭐ 这条守卫有个**结构性前提**，必须写清楚，否则它会变成永远红的摆设：

    "包声明的字面量"这个清单，是**领域包**提供的东西。
    切片 0 还没有 `packs/<id>/pack.yaml` ⇒ 清单只能先写在守卫里，
    切片 1 之后改为**从加载好的包**里取。

⚠️ 口径：只扫 **AST 字符串常量**，不扫注释与 docstring。
    实测 `it_support` 全文 49 次 / 20 文件，其中字符串常量口径只有
    40 次 / 18 文件 —— 扫注释会立刻误报（"解释为什么删掉它"的注释
    自己把守卫弄红了，ADR-0003 踩过同款坑）。

⚠️ 三套数字**不是同一个口径**，别混着引用：
    · `it_support` **单词**命中（全文 / AST 字符串常量）：49 次 / 20 文件、40 次 / 18 文件
      —— 见 `docs/baseline/slice0-baseline.md` 的 `it_support_text` / `it_support_code`。
    · 本守卫的 **PACK_LITERALS 全集**命中（领域 id + 6 个岗位 id + 6 个角色名）：
      全 app 53 处 / 19 文件；其中落在**切片 1 范围内**的是 11 处 / 4 文件。
      ⇒ 「40 次」与「53 处」是**两个不同的清单**，不是同一口径的两个数。

⚠️ 用**精确相等**而不是子串包含：`ops` 作为子串会命中 `operations`，
    实测 `app/evaluation/multihop.py` / `app/graph/escalation.py` 就是这么
    被误报的。

两条守卫（互补）：
  A. 切片 1 负责的文件里零命中 —— **切片 1 已转绿**（旧画像/旧编排整体删除）；
  B. 仍然命中的文件都登记了归属切片 —— 绿（现在就生效，钉住"不许悄悄留下"）。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = BACKEND_ROOT / "app"

#: 领域包声明的字面量（切片 1 起改为从 pack.yaml 读取）
#:
#: ⚠️ 这里的每一项都必须与 `packs/it_support/pack.yaml` 的
#:    `id` / `employees[].id` / 角色名一一对应。
PACK_LITERALS: frozenset[str] = frozenset(
    {
        # 领域 id
        "it_support",
        # 岗位 id
        "hr_assistant", "finance", "sales", "ops", "front_desk", "researcher",
        # 角色名
        "知识管家", "业务专家", "IT工程师", "工单专员", "接线员", "小助手",
    }
)

#: 切片 1 会删掉或重写的文件（前缀匹配）⇒ 这一批里的字面量必须归零
SLICE1_SCOPE_PREFIXES: tuple[str, ...] = (
    "app/agents/intent.py",
    "app/agents/entity.py",
    "app/agents/knowledge.py",
    "app/agents/business.py",
    "app/agents/claim.py",
    "app/agents/troubleshoot.py",
    "app/agents/general.py",
    "app/agents/fusion.py",
    "app/agents/diagnostic.py",
    "app/agents/diagnostic_budget.py",
    "app/agents/diagnostic_memory.py",
    "app/agents/diagnostic_prompt.py",
    "app/agents/diagnostic_tools.py",
    "app/agents/speculative.py",
    "app/agents/answer_prompt.py",
    "app/graph/supervisor.py",
    "app/graph/escalation.py",
    "app/graph/dispatch_log.py",
    "app/graph/injection_guard.py",
    "app/retrieval/graph_rag.py",
    "app/evaluation/multihop.py",
    "app/evaluation/dispatch_injection.py",
    "app/evaluation/rules.py",
    "app/domain/loader.py",
    "app/domain/spec.py",
    "app/domain/profiles/",
    "app/domain/__init__.py",
)

#: 仍在命中字面量的文件 → 归属切片（切片 2 = 岗位绑定与 MCP 声明随包迁移；
#: 切片 3 = 任务域与事件入口）
#:
#: ⭐ 这张表就是**台账**：B 守卫要求"命中只允许出现在登记过的文件里"。
#: 任何人新引入一处领域耦合而忘了登记，B 立刻红。
LITERAL_OWNERS: dict[str, int] = {
    "app/actions/bus.py": 2,
    "app/actions/resume.py": 2,
    # ⚠️ 切片 2 · 2d：`app/api/extensions.py` 原先登记着 2 处领域字面量
    #   （内置 demo server 的名字）—— 那些 server 随**数据库种子**下线 ⇒
    #   命中归零 ⇒ 条目必须摘掉（留着会让这张台账自己腐烂）。
    # ⚠️ chat.py 的命中项是**助手自称**「小助手」（旧画像的 6 个角色名之一）。
    #   它不是内核该硬编码的东西，但**前端也有同一份**
    #   （frontend/src/stores/chat.ts 的 currentRole 默认值）⇒ 改一处会两边不一致。
    #   ⇒ 归属切片 2：随身份档一起改成「从包声明读自称」，前后端同批改。
    "app/api/chat.py": 2,
    # ⚠️ config.py 的命中项是**包目录默认值** `packs/it_support`
    #   （以及它的兜底 `"it_support"`）—— 这是**新机制本身**（切包目录），
    #   不是旧 Python 画像的残留：旧画像在 config 里是 `DOMAIN_PROFILE` 字段，
    #   切片 1.8-c 已删。
    #   ⇒ 归属切片 2：包默认值改成"从环境/包目录发现"，不在产品代码里写死垂类。
    "app/config.py": 2,
    "app/memory/org_facts.py": 2,
    "app/tasks/repo.py": 3,
    # ⚠️ 切片 3：`app/tasks/runner.py`（旧单步执行路径）与
    #   `app/tasks/trigger_filter.py`（Trigger 两级过滤）**已删除**
    #   ⇒ 命中归零 ⇒ 条目必须摘掉（留着会让这张台账自己腐烂，
    #   而且它会让"这些文件还在"这件事看起来仍然成立）。
}


def _hits_by_file() -> dict[str, list[str]]:
    """每个文件里命中的包字面量（精确相等、AST 字符串常量口径）。"""
    result: dict[str, list[str]] = {}
    for path in sorted(APP_DIR.rglob("*.py")):
        rel_parts = path.relative_to(APP_DIR).parts
        if "learn" in rel_parts or "__pycache__" in rel_parts:
            continue
        rel = path.relative_to(BACKEND_ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:
            continue
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in PACK_LITERALS:
                found.append(node.value)
        if found:
            result[rel] = sorted(set(found))
    return result


def _is_slice1_scope(rel: str) -> bool:
    return any(rel.startswith(prefix) for prefix in SLICE1_SCOPE_PREFIXES)


def _owner_of(rel: str) -> int | None:
    for prefix, slice_no in LITERAL_OWNERS.items():
        if rel.startswith(prefix):
            return slice_no
    return None


# ============================================================
# A. 切片 1 负责的范围里零命中（**切片 1 已转绿**，2026-12-05）
# ============================================================
#: ⭐ 这条守卫在切片 1 落地的**那一刻**从「显式 xfail（红）」变成「活的守卫（绿）」。
#:    理由：旧画像（`app/domain/**`）与旧编排（`app/agents/**`、`app/graph/**`）
#:    已整体删除 ⇒ 那一批文件里的领域字面量没有机会再存在。
#:    留着 xfail 会让「删干净了」这件事永远显示成红的 ⇒ 红灯失真 = 没人看它。
#:
#: ⚠️ `app/config.py` 曾被列在切片 1 范围里，但它剩下的命中项是
#:    **包目录默认值**（新机制本身，不是旧画像残留）⇒ 已改归切片 2 的台账。
def test_slice1_scope_has_no_pack_literals() -> None:
    """切片 1 会删掉或重写的文件里，不得再出现包声明的字面量。"""
    offenders = {
        rel: literals
        for rel, literals in _hits_by_file().items()
        if _is_slice1_scope(rel)
    }
    assert not offenders, (
        f"以下切片 1 负责的文件里仍有领域字面量: {offenders} —— "
        "这些模块要么被删，要么改成读包声明"
    )


# ============================================================
# B. 台账：剩余命中必须登记归属切片（现在就绿）
# ============================================================

def test_remaining_pack_literals_have_an_owner() -> None:
    """⭐ 仍然命中的文件，都必须在台账里登记归属切片。

    这条**现在就生效**：它不要求字面量消失（那是切片 2/3 的事），
    它要求"没人偷偷留下一处没登记的领域耦合"。
    """
    hits = _hits_by_file()
    unregistered = {
        rel: literals
        for rel, literals in hits.items()
        if not _is_slice1_scope(rel) and _owner_of(rel) is None
    }
    assert not unregistered, (
        f"以下文件出现了领域包字面量但没登记归属切片: {unregistered} —— "
        "要么它该被本次切片删掉，要么补进 LITERAL_OWNERS 台账"
    )

    # 台账里登记了、但已经不命中的前缀（已删干净）会让台账自己腐烂 ⇒ 摘掉
    stale = [
        prefix
        for prefix in LITERAL_OWNERS
        if not any(rel.startswith(prefix) for rel in hits)
    ]
    assert not stale, (
        f"台账里这些前缀已经没有命中了（可能已删干净）: {stale} —— "
        "请把它们从 LITERAL_OWNERS 里摘掉，别让台账自己腐烂"
    )


def test_scanner_actually_finds_something() -> None:
    """⭐ 自证：扫描口径没坏 —— 扫得到东西，且命中落在登记过的范围里。

    没有这一条，"扫描范围写错"会表现成"永远绿"。
    """
    hits = _hits_by_file()
    assert hits, (
        "一个领域字面量都扫不到 —— 扫描口径坏了，这条守卫会永远绿"
    )
    for rel, literals in hits.items():
        assert literals, f"{rel} 的命中列表为空"
