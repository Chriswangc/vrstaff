"""
================================================================
模块名: escalation.py
作用: 回环升级判据 —— "要不要第二跳" 的**结构化**判定（纯函数）
级别: L0 工业基线（与 app/graph/supervisor.py 同级）
对应 SPEC: specs/agents-spec.md（多跳编排）
对应面试题: Q3 条件边 / Q4 Agentic RAG 与传统 RAG 差异

设计思路:
  1. ⭐ 回环**只能**由结构化判据触发, 不许"模型自己觉得够了"。
     为什么: 让 LLM 决定"要不要再查一轮", 它就会**倾向于**再查一轮 ——
     模型无法知道自己是否已经答全, 它的"够了"来自句子的流畅度, 不是来自
     证据。后果是每次都多跑一跳, 成本翻倍而收益随机。

  2. 本模块只做**判定**, 不做编排。判定输入全是**可观测的结构化信号**:
       · 答案引用了上下文中不存在的编号  → 幻觉
       · 上下文有证据, 但答案一个编号都没引 → 没落地
     这两条都不需要额外调用模型 —— 判据的成本是 0。

  3. ⭐ 判据读的是**未经安全层改写的原文**。
     安全层追加的免责声明里含"联系运维"(safety 的转人工关键词之一),
     若用它判定"未解决", 就会**自触发** —— 每次追加免责声明都变成
     "需要再查一轮"。这个坑在 safety.py 里已经踩过一次(见那里的注释),
     所以本模块的调用方必须传原文。

  4. 硬上限: 跳数由调用方传入 (SUPERVISOR_MAX_HOPS), 本模块只负责
     "预算内要不要升级"。上限的默认值 1 = 退回单跳 = 与本轮重构前
     行为逐字一致 (回滚开关)。

运行方式:
  python -m app.graph.escalation
================================================================
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EscalationVerdict:
    """升级判定结论。

    ⭐ escalate 是**唯一**的决策字段; reason 与 signals 是给人看的
    (进 dispatch_log / traces / 日志), 不参与判定。
    """

    escalate: bool
    reason: str = ""
    signals: dict = field(default_factory=dict)

    def as_log_entry(self, hop: int) -> dict:
        """转成 dispatch_log 的一条记录。"""
        return {
            "hop": hop,
            "type": "escalation",
            "escalate": self.escalate,
            "reason": self.reason,
            "signals": dict(self.signals),
        }


def _unused_agents(available: tuple[str, ...] | list[str], used: list[str]) -> list[str]:
    """还没被用过的承接节点。"""
    used_set = {u for u in used if u}
    return [a for a in available if a not in used_set]


def evaluate_escalation(
    *,
    answer: str,
    citation_report: dict | None,
    hop: int,
    max_hops: int,
    used_agents: tuple[str, ...] | list[str] = (),
    available_agents: tuple[str, ...] | list[str] = (),
) -> EscalationVerdict:
    """判定"要不要再来一跳"。

    参数:
        answer: **未经安全层改写**的答案原文 (见模块 docstring 第 3 点)
        citation_report: agents/citation.py::validate_citations 的结果
                         (None = 没跑引用校验 → 视为"无信号")
        hop: 当前已完成的跳数 (0 = 第一跳刚跑完)
        max_hops: 硬上限 (SUPERVISOR_MAX_HOPS; 1 = 单跳 = 回滚开关)
        used_agents: 已经用过的承接节点 (用来判断"还有没有别人能接")
        available_agents: 当前意图**可以**由哪些节点承接 (来自 profile)

    返回: EscalationVerdict

    ⚠️ 判定顺序是刻意的 —— 先看**预算**再看**信号**:
       预算用完了就不该再谈"该不该升级", 否则日志里会出现
       "预算已满但仍建议升级"这种自相矛盾的记录。
    """
    # ---- ① 预算 ----
    if max_hops <= 1:
        return EscalationVerdict(False, "hop_limit_disabled", {"max_hops": max_hops})
    if hop >= max_hops:
        return EscalationVerdict(False, "hop_limit_reached", {"hop": hop, "max_hops": max_hops})

    # ---- ② 没人可接 ----
    remaining = _unused_agents(available_agents, list(used_agents))
    if available_agents and not remaining:
        return EscalationVerdict(
            False, "no_agent_left", {"used": list(used_agents), "hop": hop}
        )

    # ---- ③ 没有答案可改 ----
    if not (answer or "").strip():
        # 空答案不是"升级"的理由: 升级也不会凭空变出答案, 那是安全层/兜底
        # 的职责。这里返回不升级, 免得白跑一跳。
        return EscalationVerdict(False, "empty_answer", {"hop": hop})

    signals: dict = {
        "hop": hop,
        "max_hops": max_hops,
        "remaining_agents": remaining,
    }

    # ---- ④ 引用了不存在的编号 → 幻觉 ----
    report = citation_report or {}
    unknown = list(report.get("unknown") or [])
    if unknown:
        signals["unknown_citations"] = unknown
        signals["available_citations"] = list(report.get("available") or [])
        return EscalationVerdict(True, "unknown_citation", signals)

    # ---- ⑤ 有证据却一个都没引 → 没落地 ----
    # ⚠️ 只在"上下文确实有编号"时才判: 上下文没有编号(旧格式/被截断)时,
    #   那是**能力缺失**, 不是内容缺陷 —— 拿它当升级理由等于每次都白跳一跳。
    if report.get("has_evidence") and not (report.get("cited") or []):
        signals["available_citations"] = list(report.get("available") or [])
        return EscalationVerdict(True, "no_citation_with_evidence", signals)

    return EscalationVerdict(False, "ok", signals)


if __name__ == "__main__":  # pragma: no cover - 手工自检
    print("=" * 68)
    print("回环升级判据自检")
    print("=" * 68)

    # ⭐ 显式 Any 值类型: kwargs 展开进 evaluate_escalation 的多型参数,
    #   裸字面量推断 dict[str, object] 会让 ** 展开报 4 条 arg-type (8-AI)
    cases: list[tuple[str, dict[str, Any]]] = [
        (
            "预算用完",
            {
                "answer": "正常答案[1]",
                "citation_report": {"has_evidence": True, "cited": [1], "unknown": []},
                "hop": 2,
                "max_hops": 2,
            },
        ),
        (
            "引用了不存在的编号",
            {
                "answer": "阈值是 1000[2]",
                "citation_report": {"has_evidence": True, "cited": [2], "unknown": [2]},
                "hop": 0,
                "max_hops": 2,
            },
        ),
        (
            "有证据但没引用",
            {
                "answer": "阈值默认 1000 QPS",
                "citation_report": {"has_evidence": True, "cited": [], "unknown": []},
                "hop": 0,
                "max_hops": 2,
            },
        ),
        (
            "正常答案",
            {
                "answer": "阈值默认 1000 QPS[1]",
                "citation_report": {"has_evidence": True, "cited": [1], "unknown": []},
                "hop": 0,
                "max_hops": 2,
            },
        ),
    ]
    for label, kwargs in cases:
        v = evaluate_escalation(**kwargs)
        print(f"{label:20s} escalate={v.escalate!s:5s} reason={v.reason}")
