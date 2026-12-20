"""
================================================================
模块名: context_index.py
作用: 引用编号契约的**写侧** —— 检索结果如何被编号成 [n] 上下文
级别: L0 工业基线（与 app/agents/citation.py 的读侧配对）
对应 SPEC: specs/agents-spec.md（答案契约 · 引用）

⭐ 为什么要有这个模块（2026-10-22，缺陷 A-4）:
   编号规则此前**只存在于** app/knowledge/retrieval/graph_rag.py::_build_context_text
   的一个 for 循环里，而"把编号展示给用户"的那段代码
   (app/modules/chat/router.py 的 sources 事件) **另写了一套** —— 两套编号规则各算各的:

     · 写侧: 按 merged 全表序号 i+1 编号, **空 content 占号但不渲染**(跳号)
     · 读侧: 先 [:5] 再滤空 content, 然后拿**数组下标**当编号

   于是答案里的 [7] 在来源面板上永远找不到 —— 面板显示的是 [1]..[5],
   而答案引用的是 [7]。用户点不到证据，看起来像"编的"。

   根因不是某一处写错了，而是**编号规则没有唯一真相源**:
   写侧在 graph_rag, 读侧在 api/chat, 两边各维护一份"编号怎么算"。
   本模块把规则抽出来，两边都从这里取 —— 契约只有一份。

⭐ 编号为什么允许**跳号**（这是刻意的，不是 bug）:
   编号按**原始位置**给（第 i 条 → 编号 i+1），与内容是否为空无关。
   空 content 的条目占号但不渲染，于是编号会跳 (1, 3, 7 ...)。
   跳号保证"编号 ↔ merged 下标"永远对得上 —— 侧车(build_citation_entries)
   与评估器才能用编号反查来源；连续编号则要求读者自己猜"跳掉的那条去哪了"。

⭐ 与读侧的关系:
   app/agents/citation.py 是这个契约的**读侧**（从 context_text 解析编号）。
   写侧在这里, 读侧在 citation.py —— 两边各有一处注释互相指认。
================================================================
"""

from __future__ import annotations

#: 来源标签 —— 写进上下文 `[n] (标签)` 的括号部分。
#:
#: ⚠️ 未知来源**回落成原始值**而不是空串: 空串会让 `[n] () 内容` 看起来
#:   像"格式坏了", 而原值至少还说明"这条来自某个没登记的源"。
SOURCE_LABELS: dict[str, str] = {
    "vector": "向量检索",
    "doc": "导入文档",
    "bm25": "关键词检索",
    "graph": "知识图谱",
    # ⚠️ 切片 1.8-c：WeKnora / API 扩展源的**检索路**已删除 ⇒ 这条标签
    #   留着就是一个**死标签**（永远命中不到，却让人以为还有第五路）。
    #   未知来源本来就回落到原始值（不猜），删掉不影响任何行为。
}


def source_label(source: str) -> str:
    """来源标签 (未知来源回落到原始值, 不猜)。"""
    return SOURCE_LABELS.get(source or "", source or "")


def numbered_entries(results: list[dict] | None) -> list[tuple[int, dict]]:
    """把检索结果编号成 [(编号, 条目), ...] —— **编号规则的唯一真相源**。

    ⭐ 编号按**原始位置**给 (第 i 条 → 编号 i+1), 与内容是否为空无关:
       空 content 的条目**占号但不渲染** → 编号会跳 (1, 3, 7 ...)。
       跳号是刻意的 (见文件头), 因为编号必须与 merged 的下标对得上。

    ⚠️ 只收**渲染得出来**的条目 (content 非空): 上下文里没出现过的编号
       不该出现在来源面板里 —— 面板展示的是"用户能点到的证据",
       不是"检索队列的全量快照"。
    """
    out: list[tuple[int, dict]] = []
    for i, r in enumerate(results or []):
        if not isinstance(r, dict):
            continue
        if not r.get("content"):
            continue
        out.append((i + 1, r))
    return out


def _full_line(idx: int, r: dict) -> str:
    return f"[{idx}] ({source_label(r.get('source', ''))}) {r.get('content', '')}"


def _title_line(idx: int, r: dict, width: int = 40) -> str:
    """Spill 档的单行折叠: [n] 编号不变 + 首行前缀当标题。
    ⭐ 编号必须保持 —— citation.py 的读侧按行首 [n] 校验, 折叠不得改号。"""
    first_line = (r.get("content") or "").strip().splitlines()[0] if (r.get("content") or "").strip() else ""
    title = first_line[:width] + ("…" if len(first_line) > width else "")
    return f"[{idx}] ({source_label(r.get('source', ''))}) {title}"


def build_context_text(results: list[dict] | None, *, budget: int | None = None) -> str:
    """把检索结果拼接为 LLM 可用的上下文字符串 (每个结果带 [n] 编号)。

    ⚠️ 空结果返回的是**可读的中文兜底**而不是空串: 这段文本会直接进 prompt,
       空串会让模型以为"没有上下文", 于是自由发挥。

    ⭐ Super-agent 批次 5: Inline & Spill 上下文长度预算
       (specs/super-agent-alignment-spec.md §6)。
       - budget=None: 读运行时开关 super_agent.context_budget —— 开启则取
         config.CONTEXT_CHAR_BUDGET, 关闭则**无预算**(与升级前逐字一致)。
       - 显式传 budget: 供测试与调用方覆盖, 语义独立于开关。
       - Inline: 按检索排序依次整条放入, 直到放不下; 放不下的**那条**起
         全部进 Spill(确定性截断, 按**检索排序**优先 —— 不是 LLM 挑选)。
       - Spill: 降为一行 `[n] (标签) 标题`, 末尾注明可展开。
       - ⭐ 编号稳定性纪律: 截断**不得改变**任何条目的 [n] 编号
         (citation.py 读侧按行首 [n] 校验, 编号 ↔ merged 下标的契约不能断)。
       - ⭐ 至少一条 Inline: 第一条整条超预算也放进 Inline —— 空上下文比
         超预算更糟(模型会自由发挥)。
    """
    if not results:
        return "未找到相关上下文信息。"

    if budget is None:
        from app import settings_store

        if settings_store.is_switch_enabled("super_agent.context_budget"):
            from app.config import settings

            budget = settings.CONTEXT_CHAR_BUDGET

    entries = numbered_entries(results)

    if not budget or budget <= 0:
        return "\n\n".join(_full_line(idx, r) for idx, r in entries)

    inline_lines: list[str] = []
    spill_entries: list[tuple[int, dict]] = []
    total = 0
    for pos, (idx, r) in enumerate(entries):
        line = _full_line(idx, r)
        if inline_lines and total + len(line) > budget:
            spill_entries = list(entries[pos:])
            break
        # 第一条即使超预算也 Inline(空上下文比超预算更糟)
        inline_lines.append(line)
        total += len(line)

    if not spill_entries:
        return "\n\n".join(inline_lines)

    spill_lines = [_title_line(idx, r) for idx, r in spill_entries]
    spill_ids = ", ".join(str(idx) for idx, _ in spill_entries)
    footer = (
        f"（其余 {len(spill_entries)} 条已折叠为标题清单（编号 [{spill_ids}]，"
        "编号不变），需要完整内容可要求展开。）"
    )
    return (
        "\n\n".join(inline_lines)
        + "\n\n"
        + "\n".join(spill_lines)
        + "\n\n"
        + footer
    )


if __name__ == "__main__":  # pragma: no cover - 手工自检
    demo = [
        {"source": "vector", "content": "支付网关默认限流 1000 QPS。"},
        {"source": "bm25", "content": ""},          # 占号但不渲染 → 跳号
        {"source": "bm25", "content": "退款 7 个工作日到账。"},
    ]
    print(build_context_text(demo))
    print("编号:", [i for i, _ in numbered_entries(demo)])
