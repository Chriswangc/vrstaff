"""
================================================================
模块名: citation.py
作用: 答案引用编号的解析与校验（[n] 契约）
级别: L0 工业基线（与 app/agents/answer_prompt.py 同级）
对应 SPEC: specs/agents-spec.md（答案契约 · 引用）
对应面试题: Q2 幻觉治理 / 可观测与契约

设计思路:
  1. ⭐ 引用编号是"答案里的哪句话来自哪段资料"的**唯一**凭据。
     检索上下文由 GraphRAG 统一格式化, 每段带一个 [n] 编号
     (app/retrieval/graph_rag.py::_build_context_text, 1-based,
      **按原始序号编号** —— 所以编号可能跳号, 那是刻意的:
      跳号保证编号与 merged 列表的下标对得上, 前端/评估才能反查来源)。

  2. 本模块做两件事, 都是**纯函数**:
       · extract_citations(answer)  → 答案里引用了哪些编号
       · validate_citations(answer, context) → 引用是否**指向存在的证据**
     第二个才是重点: 引用了不存在的编号 = 答案里有一句话**没有来源**,
     而它在界面上看起来和真有来源的一句话**一模一样**。

  3. ⚠️ 校验器**不阻断**答案, 只**观测**。
     为什么: "没引用"不等于"答错了"(模型可能用自然语言复述而没标编号),
     "引用了不存在的编号"也可能是上下文被截断后的合法引用。
     把它做成阻断闸 = 用一个不精确的指标去否决内容, 得不偿失。
     它的价值在于**可观测**: 引用合规率、幻觉引用率都能进大盘。

运行方式:
  python -m app.agents.citation
================================================================
"""

import re

#: 答案/上下文里的引用编号
#:
#: ⚠️ 只认**纯数字**的方括号: `[1]` 是引用, `[a]` 不是。
#:   而 markdown 链接 `[text](url)` 也不是引用 —— 它的方括号里不是数字。
_CITATION_RE = re.compile(r"\[(\d+)\]")

#: 上下文里编号段落的行首形态: `[3] (kb://docs/x) 内容`
_CONTEXT_CITATION_RE = re.compile(r"^\s*\[(\d+)\]", re.MULTILINE)

#: 引用率"偏低"的观测口径 (SPEC orchestration-review-fix-spec S4 · B6):
#: 可用证据只被引用了一半以下时, 提示里标注"引用率偏低"。它是**观测口径**
#: 不是产品开关(校验器只观测不阻断), 所以留在模块常量, 不进 config ——
#: 全塞 config 会把可调面撑成第二真相源(见 config.py UNRESOLVED_TRANSFER_THRESHOLD)。
_LOW_CITATION_RATIO = 0.5

#: 同上, 但连**来源标签**一起抓: `[3] (向量检索) 内容`
#:
#: ⚠️ 来源标签的格式由 app/retrieval/graph_rag.py::_build_context_text 决定
#:   (`f"[{i+1}] ({source_label}) {content}"`)。这里是**契约的读侧**:
#:   写侧改了格式, 这里要跟着改 —— 所以两边各有一处注释互相指认。
_CONTEXT_SOURCE_RE = re.compile(r"^\s*\[(\d+)\]\s*\(([^)]*)\)", re.MULTILINE)


def extract_citations(text: str) -> list[int]:
    """取出文本里引用过的编号 (去重, 升序)。

    ⚠️ 返回的是**出现过的编号集合**, 不判断它是否有效 ——
    有效性要对着上下文比 (见 validate_citations)。
    """
    if not text:
        return []
    seen = {int(m.group(1)) for m in _CITATION_RE.finditer(text)}
    return sorted(seen)


def context_citation_ids(context_text: str) -> list[int]:
    """上下文里**存在**的编号 (升序)。

    ⚠️ 解析的是**行首**的 `[n]`, 不是全文任意位置的 —— 因为正文里
    出现的 "[1]" 可能只是答案正文的一部分(比如模型在解释编号的含义),
    而上下文里只有行首的编号才是真正的"证据条目"。
    """
    if not context_text:
        return []
    return sorted({int(m.group(1)) for m in _CONTEXT_CITATION_RE.finditer(context_text)})


def validate_citations(answer: str, context_text: str) -> dict:
    """校验答案里的引用是否指向存在的证据。

    返回:
        {
          "cited":      [int, ...]   答案里引用过的编号 (升序)
          "available":  [int, ...]   上下文里存在的编号 (升序)
          "unknown":    [int, ...]   引用了但上下文里没有的编号 (**幻觉信号**)
          "uncited":    [int, ...]   上下文里有但答案没引用的编号
          "has_evidence": bool       上下文里是否本来就有可用证据
          "cited_ratio": float       被引用的证据条数 / 可用证据条数 (0~1)
          "valid":      bool         unknown 为空
        }

    ⚠️ "没有引用"不算 invalid:
       上下文里没有编号时(旧格式/被截断), 校验器只能返回 valid=True,
       否则会得到满屏"幻觉", 把一个**能力缺失**报成**内容缺陷**。
    """
    cited = extract_citations(answer)
    available = context_citation_ids(context_text)
    available_set = set(available)
    unknown = [c for c in cited if c not in available_set]
    uncited = [c for c in available if c not in set(cited)]
    cited_ratio = (len(set(cited) & available_set) / len(available)) if available else 0.0
    return {
        "cited": cited,
        "available": available,
        "unknown": unknown,
        "uncited": uncited,
        "has_evidence": bool(available),
        "cited_ratio": round(cited_ratio, 4),
        # ⚠️ 没有可用证据时, 不判 invalid —— 那是"没有可引的东西",
        #   不是"引用了不存在的东西"。
        "valid": not unknown,
    }


def context_citation_sources(context_text: str) -> dict[int, str]:
    """上下文里每个编号对应的来源标签: {1: "向量检索", 3: "知识图谱", ...}

    ⚠️ 抓不到标签的编号**不出现在结果里**(而不是标签为空串) ——
      调用方要能区分"这条证据没有来源标签"(格式不匹配)与"这条证据没有来源"
      (空标签)。前者说明**契约坏了**, 该报出来; 后者是正常的数据形态。
    """
    if not context_text:
        return {}
    return {
        int(m.group(1)): (m.group(2) or "").strip()
        for m in _CONTEXT_SOURCE_RE.finditer(context_text)
    }


def build_citation_entries(report: dict, context_text: str = "") -> list[dict]:
    """把校验结果整理成侧车 `citations` 字段的条目。

    返回: [{"index": 1, "source": "向量检索", "cited": True, "unknown": False}, ...]

    ⚠️ 为什么**未引用的**证据也要列出来:
      "召回了 8 条, 答案只引了 2 条" 是一个**质量信号**(其余 6 条白召回),
      但如果只列被引用的, 这个信号在界面上就消失了 —— 侧车是给
      /api/traces 与大盘用的, 少一半信息等于没做。
    """
    sources = context_citation_sources(context_text)
    cited_set = set(report.get("cited") or [])
    unknown_set = set(report.get("unknown") or [])
    out: list[dict] = []
    for idx in report.get("available") or []:
        out.append({
            "index": idx,
            "source": sources.get(idx, ""),
            "cited": idx in cited_set,
            "unknown": False,
        })
    for idx in sorted(unknown_set):
        # 引用了但上下文里没有 → 幻觉引用。单独列出来, 不能混在正常条目里,
        # 否则前端"引用来源面板"会把它显示成一条真的来源。
        out.append({"index": idx, "source": "", "cited": True, "unknown": True})
    return out


def summarize(report: dict) -> str:
    """把校验结果压成一行, 便于进日志/degradations。"""
    if not report.get("has_evidence"):
        return "引用校验: 上下文无可用编号 (跳过)"
    if report.get("unknown"):
        return (
            f"引用校验: 引用了不存在的编号 {report['unknown']} "
            f"(可用 {report['available']})"
        )
    if report.get("cited_ratio", 0) < _LOW_CITATION_RATIO:
        return (
            f"引用校验: 引用率偏低 {report['cited_ratio']:.0%} "
            f"(可用 {len(report['available'])} 条, 引用 {len(report['cited'])} 条)"
        )
    return f"引用校验: 通过 (引用 {len(report['cited'])}/{len(report['available'])} 条)"


if __name__ == "__main__":  # pragma: no cover - 手工自检
    ctx = (
        "[1] (kb://docs/gateway) 支付网关支持按 QPS 限流，默认 1000。\n"
        "[3] (bm25) 退款在 7 个工作日内到账。\n"
    )
    good = "限流阈值默认 1000 QPS[1]，退款 7 个工作日到账[3]。"
    bad = "限流阈值默认 1000 QPS[1]，退款 7 个工作日到账[2]。"

    print("=" * 68)
    print("引用校验自检")
    print("=" * 68)
    for label, answer in (("合法引用", good), ("幻觉引用", bad)):
        report = validate_citations(answer, ctx)
        print(f"{label}: {report}")
        print("  ", summarize(report))
    print("上下文编号:", context_citation_ids(ctx))
    print("答案编号:", extract_citations(good))
