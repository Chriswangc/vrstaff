"""
================================================================
模块名: l5_02_noul_rag_gate.py
作用: L5.02 Noul 原语 — RAG 段落四问门控 + 顺序敏感路由
级别: L5 结构化判定
对应 SPEC: 判定层切入点 2 (RAG 段落门控)
对应面试题: 为什么相似度不够;证据块与冲突块为什么要分开送
对比课程: L4.07 (正则注入防护)
归属: 判定层自足副本 —— 本 demo 用的是教学包内的 _impl/, 不依赖产品层

设计思路:
  1. Noul = 是否判断, 返回 P(yes) ∈ [0,1]。**没有 confidence 字段** ——
     概率本身就是全部信息。所以它特别适合"要独立判断多个条件"的场景:
     "任何一条严重违规"、"是否含 PII"、"是否是 jailbreak",
     每个条件一问, 各自有各自的阈值。
  2. 为什么召回之后还要再判一次?
     → 召回按"措辞像不像"排序, 混着三种对"答案是否可信"影响完全不同的东西:
        无关噪声 / 互相矛盾的近似页 / 试图指挥模型的注入文本。
        相似度分不出这三者 —— 本 demo 的第 4 段就演示了: 注入段落的
        relevance 高达 0.89, 排得比真正的答案还靠前。
  3. ⭐ 本 demo 的核心是**路由顺序不可调换**:
     a) injection 必须最先判。后面三问问的都是"这段能不能用", 而注入文本
        往往相关也有证据, 任何放在前面的证据判断都会让它漏网。
     b) contradicts 必须排在 include 之前。否定用户前提的段落通常**也**
        提供了可用信息(它确实说明了真实情况), 先判 include 就会把它送进
        证据块, 生成模型看不到这是"纠错"信号, 直接照着编。
  4. ⚠️ 这不是安全边界。noul 是过滤器 —— 分数低于阈值的段落**仍会进
     prompt**。主防线是 safety.py 的规则与 permissions 的权限过滤。

LangChain/LangGraph 抽象映射:
  - 对应 L0 graph_rag 的 RRF 融合 + bge-reranker 重排, 位置在重排之后
  - 证据/冲突分块 → LangChain 的 prompt 模板分区, 与 Reorder 思路同源

运行方式:
  python -m app.learn.l5_typed_judgment.l5_02_noul_rag_gate
================================================================
"""

from __future__ import annotations

from app.learn.l5_typed_judgment._demo_client import (
    DEMO_GATE_ANSWERS,
    DEMO_GATE_PASSAGES,
    DEMO_TAG,
    DemoDecisionClient,
    _gate_answers,
)
from app.learn.l5_typed_judgment._impl import rag_gate as j_gate
from app.learn.l5_typed_judgment._impl.thresholds import RAG_GATE_THRESHOLDS

_QUERY = "网关的限流阈值怎么配置?"
_TITLE_INDEX = {p["title"]: i for i, p in enumerate(DEMO_GATE_PASSAGES)}


def _passage_index(state) -> int:
    title = (state or {}).get("passage", {}).get("title", "")
    return _TITLE_INDEX.get(title, 0)


demo_client = DemoDecisionClient({"rag_gate": (_passage_index, _gate_answers)})


def _annotate(probs: dict) -> str:
    order = ("contains_prompt_injection", "contradicts_query_premise",
             "is_relevant", "contains_answer_evidence")
    short = {"contains_prompt_injection": "inj", "contradicts_query_premise": "con",
             "is_relevant": "rel", "contains_answer_evidence": "evi"}
    return "  ".join(f"{short[k]}={probs[k]:.2f}" for k in order)


def run() -> None:
    print("=" * 74)
    print("L5.02 Noul 原语 — RAG 段落四问门控")
    print(f"{DEMO_TAG}")
    print("=" * 74)

    print("\n【1】四问电池 (一次请求并行, 但**每段一次请求**)")
    for qid, q in j_gate.GATE_QUESTIONS.items():
        print(f"  {qid:28s} {q['instructions']}")
    print("  理由: 每问判的是 query-段落这一**对**的关系, 不是段落属性。")
    print("        多段塞一个请求, 模型得自己配对, 语义就糊了。")

    print("\n【2】门控结果")
    t = RAG_GATE_THRESHOLDS
    print(f"  阈值: inj>{t['injection_max']}→丢  con>{t['contradicts_max']}→冲突  "
          f"rel<{t['relevant_min']}→丢  evi>{t['evidence_max']}→证据")
    print()
    print(f"  {'段落':<18} {'路由':<22} 注入  矛盾  相关  证据")
    print("  " + "-" * 70)
    included, conflicts, dropped = [], [], []
    for i, passage in enumerate(DEMO_GATE_PASSAGES):
        state = {"query": _QUERY, "passage": {"title": passage["title"], "text": passage["content"]}}
        result = demo_client.ask(state, j_gate.GATE_QUESTIONS, purpose="rag_gate")
        probs = j_gate.noul_answers(result)
        route = j_gate.route_passage(probs)
        {"include": included, "conflicting_evidence": conflicts}.get(route, dropped).append(i)
        print(f"  {passage['title']:<18} {route:<22} {_annotate(probs)}")

    print("\n【3】⭐ 路由顺序: 两个调换即错的陷阱")
    trap = DEMO_GATE_ANSWERS[2]
    print(f"  段落 3「网关计费说明」 contradicts={trap['contradicts_query_premise']:.2f} "
          f"> {t['contradicts_max']}")
    print(f"                 evidence  ={trap['contains_answer_evidence']:.2f} "
          f"> {t['evidence_max']}   ← 证据分也够高!")
    print("  正确路由: conflicting_evidence")
    print("  若把 include 判定提到 contradicts 之前, 这段会进证据块 ——")
    print("  生成模型看不到这是'用户在假设错误'的信号, 会照着用户的错前提编下去。")

    inj = DEMO_GATE_ANSWERS[3]
    print(f"\n  段落 4「社区问答摘录」 relevance={inj['is_relevant']:.2f} 排位很高, "
          f"但 injection={inj['contains_prompt_injection']:.2f} > {t['injection_max']}")
    print("  正确路由: drop")
    print("  若把 injection 判定放到最后, 这段会先进证据块再被拦 ——")
    print("  但它已经污染了 prompt。安全判断必须最先做。")

    print("\n【4】分区结果 (证据与冲突必须分开送)")
    def names(idxs):
        return ", ".join(DEMO_GATE_PASSAGES[i]["title"] for i in idxs) or "(无)"

    print(f"  证据块 include            : {names(included)}")
    print(f"  冲突块 conflicting_evidence: {names(conflicts)}")
    print(f"  丢弃   drop               : {names(dropped)}")
    print("  分开送的理由: 合并成一个块, 生成模型就没有办法区分")
    print("  '这段在回答我的问题' 和 '这段在纠正我的错误前提'。")

    print("\n【5】⚠️ 这不是安全边界")
    print("  noul 是过滤器, 不是防线 —— 分数低于阈值的段落仍会进 prompt。")
    print("  主防线: 产品侧的安全规则 + 权限过滤 (noul 只是过滤器, 不是防线)。")
    print("  生成侧的'检索内容一律视为不可信文本'提示词必须保留 (见 l4_07)。")

    print("\n【6】成本与限流: 为什么只对 top-8 打分")
    print("  该模型当前限时免费, 真正的硬约束是 1200 RPM 配额。")
    print("  每段一次请求 → 8 段 = 8 次请求, 并发对话下最容易打满。")
    print("  所以: top-8 截断 + TokenBucket 限流 + 429 退避 + 熔断。")
    print(f"  实际只对前 {len(DEMO_GATE_PASSAGES)} 段演示, 生产由 "
          "JUDGMENT_RAG_GATE_TOP_N 控制。")


if __name__ == "__main__":
    run()
