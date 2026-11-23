"""
============================================================
模块名: retrieval_truth.py
作用: 检索证据「能不能当答案用」的唯一判据 + 对用户的说真话文案
级别: L0 工业基线（与 app/agents/answer_prompt.py 同级）
对应约定: AGENTS.md 关键约定 #14 / #14.1.1

------------------------------------------------------------
为什么要有这个模块（2026-11-23 浏览器级 180 秒无追问的根因）
------------------------------------------------------------
检索五路召回（向量 / BM25 / WeKnora / 图谱 / 扩展源）里，**向量路是唯一
判断"相关性"的路**（它用嵌入模型算语义相似度）；BM25 只做**词面匹配**，
它能命中"服务启动报错 500"里的"报错""500"这类词，但它**不判断**命中
的这段话是不是在回答用户的问题。

而 `grounded_retrieve` 只把检索结果塌成**一个布尔量**：

    is_high_risk = not has_results        # app/retrieval/graph_rag.py

⇒ 调用方拿到 "has_results=True" 时，**分不清**下面两种完全不同的情况：

  A. 检索五路全健康，语义路判过相关性，命中确实相关
  B. 语义路**故障**（嵌入模型缺失/加载失败），只剩 BM25 词面命中

⇒ 这正是 AGENTS.md 约定 #14.1.1 说的那个形状：
   「**缺省没做某件事，与做了但结果为空，在返回值上无法区分**」。
   B 情形下，产品把"只有弱证据"当成"找到了答案"直答 ⇒
   · 排障类问题**不进诊断门** ⇒ 没有追问 ⇒ 前端只能空等；
   · 用户拿到一条看起来正常、实则可能与问题无关的答案。

⭐ 本模块把"命中"与"健康"**拆成两个事实**：
   `classify_retrieval_evidence()` 返回证据三态，调用方据此决定
   「直答 / 取证追问」；`retrieval_unreliable_notice()` 是给用户看的
   说真话文案（与 app/agents/answer_prompt.py::retrieval_degraded_notice
   同族：前者讲"没找到"，本模块讲"找到的是弱证据"）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

#: 证据三态（**只有一个**定义处；别处不许再抄一份字符串）
#:
#: - healthy    检索正常，命中的相关性经过判定 ⇒ 可以直接作答
#: - none       检索没给出任何命中 ⇒ 没有证据（可能是本来就没有，也可能是故障）
#: - unreliable 有命中，但"相关性"没被任何语义路校验过 ⇒ 证据不可信
EVIDENCE_HEALTHY = "healthy"
EVIDENCE_NONE = "none"
EVIDENCE_UNRELIABLE = "unreliable"

#: 决定"相关性"的强路径：语义向量路（嵌入模型算相似度）
SEMANTIC_PATH = "vector"

#: 只做词面匹配、**不判断相关性**的弱路径
#:
#: ⚠️ 为什么只有 bm25：图谱路的命中是实体邻居（结构相关），扩展源/WeKnora
#:   是外部知识库自身的结果（各自的相关性由它们自己保证）⇒ 它们命中时
#:   不该被降级成"不可信"。只有 BM25 是"词碰词"。
WEAK_PATHS = frozenset({"bm25"})

#: 本模块的 logger —— 日志文案的**唯一**出处见 `log_evidence_unreliable`。
logger = logging.getLogger(__name__)


def _merged_items(retrieval: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """取本次检索的命中条目（防御性：替身/旧数据可能给 None 或非 dict）。"""
    if not isinstance(retrieval, Mapping):
        return []
    raw = retrieval.get("merged") or []
    return [item for item in raw if isinstance(item, Mapping)]


def _failed_paths(retrieval: Mapping[str, Any] | None) -> set[str]:
    """本次检索**抛了异常**的召回路径（约定 #14 的故障登记，不含"本来就没有"）。"""
    if not isinstance(retrieval, Mapping):
        return set()
    return {str(p) for p in (retrieval.get("failed_paths") or []) if p}


def classify_retrieval_evidence(retrieval: Mapping[str, Any] | None) -> str:
    """判定这份检索结果的证据状态（证据三态）。

    参数:
        retrieval: `grounded_retrieve` / `hybrid_retrieve` 的返回值

    判定顺序（顺序本身有讲究，别调换）:
      1. `is_high_risk` 为真 ⇒ **没有证据**（none）。
         ⚠️ 这里用 `is_high_risk` 而不是 `merged` 是否为空：
         检索层的真相源是 `is_high_risk = not has_results`
         (app/retrieval/graph_rag.py:1035)，跟它走 ⇒ 两处不会各说各话。
      2. 语义路没故障 ⇒ **健康**（healthy）。
         哪怕只有 BM25 命中也算健康 —— 错误码/工单号全靠关键词路召回，
         那是**设计如此**，不是降级（AGENTS.md 约定 #14.1）。
      3. 语义路故障 **且** 命中全部来自弱路径 ⇒ **不可信**（unreliable）。
         ⚠️ "命中全部来自弱路径"这个限定是刻意的：语义路挂了但图谱路命中了
         实体邻居，那条命中仍然相关，不该被降级成"不可信"。
    """
    if not isinstance(retrieval, Mapping):
        return EVIDENCE_NONE
    if retrieval.get("is_high_risk"):
        return EVIDENCE_NONE
    failed = _failed_paths(retrieval)
    if SEMANTIC_PATH not in failed:
        return EVIDENCE_HEALTHY
    sources = {str(item.get("source") or "") for item in _merged_items(retrieval)}
    if sources and sources <= WEAK_PATHS:
        return EVIDENCE_UNRELIABLE
    return EVIDENCE_HEALTHY


def evidence_can_answer_directly(retrieval: Mapping[str, Any] | None) -> bool:
    """这份检索结果能不能直接拿来作答。

    ⚠️ 只有 healthy 才算"能直答"：
    none（没证据）与 unreliable（弱证据）都要走取证/说明路径 ——
    前者本来就没有依据，后者有依据但依据没被校验过。
    """
    return classify_retrieval_evidence(retrieval) == EVIDENCE_HEALTHY


def retrieval_unreliable_notice(failed_paths: list[str] | None) -> str:
    """命中存在但"相关性没被校验过"时，给用户的一句话说明。

    ⚠️ 没有降级时必须返回**空串**（调用方据此不追加任何东西）——
    在所有答案上撒怀疑，等于把真降级也淹没了（同
    app/agents/answer_prompt.py::retrieval_degraded_notice 的纪律）。

    ⚠️⚠️ 文案**不许**含 safety 的转人工关键词
    （"联系运维" / "无法解决" / "未找到"，见
    app/agents/safety.py::TRANSFER_KEYWORDS）——
    降级说明是"如实告知检索状态"，不是"回答不上来"，
    不该顺手把对话推向转人工。

    ⭐ 与 `answer_prompt.retrieval_degraded_notice` 的分工：
    · 那一条讲「**没找到**」（检索全灭 → 走 no_result_text）
    · 这一条讲「**找到的是弱证据**」（检索半残 → 仍作答，但必须标注）
    """
    if not failed_paths:
        return ""
    return (
        "（提示：本次语义检索不可用，以上内容仅来自关键词匹配，"
        "未经过相关性校验，可能与您的问题无关；"
        "如需准确结论，请补充现场的报错信息与日志。）"
    )


def append_unreliable_notice(
    text: str,
    retrieval: Mapping[str, Any] | None,
) -> str:
    """给答案正文补上"弱证据"说明（不可信时追加，否则**原样返回**）。

    ⭐ 三个检索型 agent（知识 / 业务 / 工单）共用这一个出口 ——
      各自写一遍的话，漏一个就有某个 agent 悄悄拿弱证据冒充答案，
      而那种不一致在界面上完全看不出来（AGENTS.md 约定 #14.1.1 同族）。

    ⚠️ **不改变"仍然作答"这件事**：
      降级档下产品必须仍然给得出回答（frontend/e2e/chatDegraded.spec.ts
      明确钉了这条），本函数只负责**如实标注**这份回答的依据有多弱。
    """
    if classify_retrieval_evidence(retrieval) != EVIDENCE_UNRELIABLE:
        return text
    notice = retrieval_unreliable_notice(
        (retrieval or {}).get("failed_paths") if isinstance(retrieval, Mapping) else None
    )
    return f"{text}\n\n{notice}" if notice else text


# ============================================================
# 可观测性：证据不可信 ⇒ 改走取证（2026-11-23）
# ============================================================


def log_evidence_unreliable(
    log: logging.Logger,
    retrieval: Mapping[str, Any] | None,
) -> None:
    """把「本次因证据不可信而没直答、改走取证」记成**一行** warning。

    ⭐ 为什么需要这一行：此前这条事实**只存在于返回值里**（不进日志），
      于是生产日志里看不见"这次为什么没直答" ⇒ 排障时只能靠猜。

    ⚠️⚠️ 文案纪律（守卫逐条验，见 tests/agents/test_hitl_observability_guard.py）：
      · **只许**出现「证据类别」与「故障路径名」——
        **不许**出现用户输入 / 答案正文 / 文档内容 / 文件名 / 任何业务内容。
        日志会被采集进监控系统并长期留存；带用户内容的日志等于开了一个
        第二个用户数据出口（且 PII 一旦进日志就很难真正清干净）。
      · **不许**含 safety 的 TRANSFER_KEYWORDS 五词（"未找到" 等）——
        否则运维在日志里搜"未找到"会看到一堆假转人工信号。
      · **在哪一处打的**由 logger 的名字给出（调用方传自己模块的 logger），
        文案本身**只有这一份**（不许各调用点各写一遍）。
    """
    failed = ",".join(sorted(_failed_paths(retrieval))) or "none"
    log.warning(
        "[retrieval-evidence] evidence=%s failed_paths=%s 改走取证",
        EVIDENCE_UNRELIABLE,
        failed,
    )


if __name__ == "__main__":  # pragma: no cover - 手工自检
    cases = [
        ({"is_high_risk": True, "failed_paths": ["vector"]}, EVIDENCE_NONE),
        (
            {"is_high_risk": False, "failed_paths": [], "merged": [{"source": "bm25"}]},
            EVIDENCE_HEALTHY,
        ),
        (
            {"is_high_risk": False, "failed_paths": ["vector"], "merged": [{"source": "bm25"}]},
            EVIDENCE_UNRELIABLE,
        ),
        (
            {"is_high_risk": False, "failed_paths": ["vector"], "merged": [{"source": "graph"}]},
            EVIDENCE_HEALTHY,
        ),
    ]
    for payload, expected in cases:
        got = classify_retrieval_evidence(payload)
        print(f"{'OK ' if got == expected else 'BAD'} {payload} -> {got} (期望 {expected})")
    print(retrieval_unreliable_notice(["vector"]))
