"""
================================================================
模块名: test_sources_index_alignment_guard.py
作用: sources 事件的编号必须与答案里的 [n] **对得上**
级别: L0 守卫 (审计整改 A-4)
================================================================

缺陷 (2026-10-22, 缺陷 A-4):

    答案里的 [7] 在来源面板上永远找不到 —— 面板只显示 [1]..[5]。
    用户点不到依据, 看起来像"编的"。

    旧实现的三处错位:
      ① 先 [:5] 再滤空 content → 入选的不是前 5 条**可渲染**的
      ② 跨检索节点累加 → 回环路径下同一个编号被下发多次
      ③ 用数组下标当编号 → 答案引用 [7] 时面板根本没有 [7]

⭐ 本守卫锁四件事:
    1. 每条来源带**后端编号** index, 且 index == 后端 context 编号;
    2. **被答案引用的优先入选** —— 答案引 [7], 面板就必须有 [7];
    3. 截断必须**显式下发条数** (hidden), 不许让用户以为那就是全部证据;
    4. 跨检索节点**不累加** —— 面板只反映**最后一个**检索节点
       (= state 的覆盖语义 = safety 做引用校验时用的那份上下文)。

⚠️ 为什么第 2 条是本守卫的核心:
    旧实现"先 [:5] 再滤空"意味着: 即使编号改对了, 只要被引用的那条排在
    第 6 位之后, 面板照样没有它 —— 用户依然点不到依据。
    所以"编号对"与"引用的那条在面板里"是**两件独立的事**, 都要守。
"""

import inspect
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.modules.chat import router as chat_mod
from app.knowledge.retrieval.context_index import numbered_entries


def _merged(n: int, empty_at: int | None = None) -> list[dict]:
    """n 条检索结果; empty_at 位置 content 为空 (占号但不渲染)。"""
    out = []
    for i in range(n):
        out.append({
            "source": "vector",
            "content": "" if i == empty_at else f"片段内容 {i + 1}",
            "doc_id": f"doc_{i + 1}",
            "score": 0.5,
        })
    return out


# ============================================================
# 1. 每条来源带后端编号
# ============================================================

def test_sources_carry_backend_index():
    """每条来源必须有 index, 且与后端 context 编号一致。"""
    merged = _merged(3)
    payload = chat_mod._build_sources_payload({"merged": merged}, [], "")
    assert payload["sources"], "没有来源 —— 载荷构造坏了"
    expected = {i for i, _ in numbered_entries(merged)}
    got = {s["index"] for s in payload["sources"]}
    assert got == expected, (
        f"来源编号 {got} 与后端 context 编号 {expected} 不一致 —— "
        "答案里的 [n] 会在面板上找不到"
    )


def test_sources_index_is_not_array_position():
    """
    ⭐ 编号**不是**数组下标。

    这条断言直接对着旧实现: 旧实现把数组下标当编号, 于是跳号场景下
    下标 1 会被显示成 [2] —— 而答案里写的是 [3]。

    ⚠️ 断言用 doc_id 而不是 title: title 的回退链是
    文档名(回查) > metadata 名 > 来源标签, 用例里的 doc_id 在 documents
    表中查不到 → title 会回落到来源标签, 那样断言测的是"回退链"
    而不是"编号映射"。doc_id 是无歧义的映射凭据。
    """
    merged = _merged(4, empty_at=1)  # 第 2 条空 → 编号 1, 3, 4
    payload = chat_mod._build_sources_payload({"merged": merged}, [], "")
    by_index = {s["index"]: s for s in payload["sources"]}
    assert set(by_index) == {1, 3, 4}
    # 编号 3 指的是第 3 条(doc_3), 不是第 2 条(doc_2, 那是空 content)
    assert by_index[3]["doc_id"] == "doc_3"
    assert by_index[1]["doc_id"] == "doc_1"


# ============================================================
# 2. 被引用的优先入选
# ============================================================

def test_cited_item_is_always_present_even_if_beyond_top5():
    """
    ⭐ 核心: 答案引用了排在第 8 位的证据, 面板里**必须有**它。

    旧实现 (先 [:5] 再滤空) 在这个场景下必然失败 —— 它连第 8 条都
    没进过候选集。这条断言就是"面板是摆设"与"面板有用"的分界线。
    """
    merged = _merged(8)
    payload = chat_mod._build_sources_payload(
        {"merged": merged}, [], "答案引用了第八条[8]。"
    )
    indices = [s["index"] for s in payload["sources"]]
    assert 8 in indices, (
        f"答案引用的 [8] 不在面板里 (面板只有 {indices}) —— "
        "用户点不到依据, 面板等于摆设"
    )


def test_cited_flag_marks_the_referenced_item():
    """被引用的那条要带 cited=True (前端用来高亮)。"""
    merged = _merged(6)
    payload = chat_mod._build_sources_payload(
        {"merged": merged}, [], "见[6]。"
    )
    by_index = {s["index"]: s for s in payload["sources"]}
    assert by_index[6]["cited"] is True
    assert by_index[1]["cited"] is False


def test_citation_sidecar_wins_over_answer_text():
    """
    ⭐ safety 的 citations 侧车是**权威**, 优先于从答案正文抽编号。

    侧车是引用校验那一层算出来的 (它知道哪个编号指向真实证据);
    答案正文里的 [n] 可能出现在"解释编号含义"的句子里。
    """
    merged = _merged(5)
    sidecar = [
        {"index": 3, "source": "向量检索", "cited": True, "unknown": False},
        {"index": 9, "source": "", "cited": True, "unknown": True},
    ]
    payload = chat_mod._build_sources_payload(
        {"merged": merged}, sidecar, "正文里出现了[5]但侧车没标它"
    )
    by_index = {s["index"]: s for s in payload["sources"]}
    assert by_index[3]["cited"] is True
    # 侧车标了 unknown 的编号**不进面板** —— 它不是一条真的来源,
    # 显示成来源就是在骗用户 (幻觉率由大盘的 B-5 指标呈现)
    assert 9 not in by_index
    # 侧车里没有的编号不算"被引用"
    assert by_index.get(5, {}).get("cited") is False


def test_no_citation_at_all_falls_back_to_first_entries():
    """侧车与答案都没有引用时, 按编号升序取前 N 条 (旧行为不变)。"""
    merged = _merged(8)
    payload = chat_mod._build_sources_payload({"merged": merged}, [], "没有任何引用")
    assert [s["index"] for s in payload["sources"]] == [1, 2, 3, 4, 5]


# ============================================================
# 3. 截断显式下发
# ============================================================

def test_hidden_count_is_reported():
    """
    ⭐ 截断必须显式下发条数。

    只显示 5 条却不说"还有 3 条", 用户会以为那就是全部证据 ——
    而"召回了 8 条只用了 5 条"本身是一个质量信号。
    """
    merged = _merged(8)
    payload = chat_mod._build_sources_payload({"merged": merged}, [], "")
    assert payload["total"] == 8
    assert payload["displayed"] == 5
    assert payload["hidden"] == 3


def test_hidden_is_zero_when_everything_fits():
    merged = _merged(3)
    payload = chat_mod._build_sources_payload({"merged": merged}, [], "")
    assert payload["hidden"] == 0
    assert payload["total"] == payload["displayed"] == 3


def test_empty_retrieval_returns_empty_payload():
    """没有检索结果时返回空载荷, 不抛。"""
    payload = chat_mod._build_sources_payload({}, [], "")
    assert payload == {"sources": [], "total": 0, "displayed": 0, "hidden": 0}
    payload2 = chat_mod._build_sources_payload(None, None, "")
    assert payload2["sources"] == []


# ============================================================
# 4. 跨节点不累加 (SSE 循环的结构不变量)
# ============================================================

def test_stream_does_not_accumulate_sources_across_nodes():
    """
    ⭐ SSE 循环**不许**跨检索节点累加来源。

    state 里的 retrieval_results 是覆盖式的: 最后一个检索节点才是
    最终答案所依据的那份上下文, 也是 safety 做引用校验时用的那份。
    累加会让回环路径下同一个编号被下发多次 (面板上 [1] 来自第一跳、
    [3] 来自第二跳), 与答案完全对不上。

    断言方式: 旧字段名 sources_acc 必须**不再出现**于 chat.py。
    """
    src = inspect.getsource(chat_mod)
    assert "sources_acc" not in src.replace("旧字段 sources_acc", ""), (
        "chat.py 里又出现了 sources_acc —— 引用溯源回到了跨节点累加的旧实现"
    )


def test_stream_response_uses_payload_builder():
    """SSE 路径确实调用 _build_sources_payload (防"载荷函数成了死代码")。"""
    src = inspect.getsource(chat_mod._stream_response)
    assert "_build_sources_payload(" in src, (
        "_stream_response 没有调用 _build_sources_payload"
    )
