"""
================================================================
模块名: app/agent/kernel/history.py
作用: 对话历史的**截断与压缩**（规约决策 18）
================================================================
设计思路:
  1. ⭐ 策略：**最近 10 轮保留原文 + 更早轮次压成摘要**。
     触发条件是**累计字符数**超过 1.2 万（不是轮数超了就压）——
     10 轮短对话不该为了"凑满预算"而做一次多余的 LLM 调用。

  2. ⭐ 压缩**一次 LLM 调用**生成不超过 500 字的摘要，**存进 state**
     （`history_summary`），下一轮直接复用 ⇒ 同一个长会话不会每轮都压一次。
     摘要的注入位置是**系统提示**（不是消息流）——
     它是"背景"，不是"用户说过的话"，混进 messages 会让模型误判成新指令。

  3. ⭐ 开关 `HISTORY_COMPACTION_ENABLED` 关掉 ⇒ **纯截断**（只留最近 N 轮）。
     这是规约里唯一保留的运行时开关（决策 69）：
     它便宜、语义清楚、可随时翻转。

  4. ⚠️ 轮次的定义：一个**用户消息**到下一个用户消息之间的全部消息
     （含 assistant 与 tool 消息）算**一轮**。
     若按"消息条数"算，工具调用会把一轮撑成 5~6 条 ⇒
     "最近 10 轮"实际只剩 2 轮上下文，而症状是"模型好像忘了刚才说过的话"。
================================================================
"""

from __future__ import annotations

from langchain_core.messages import BaseMessage

#: 压缩时喂给 LLM 的历史文本上限（防止历史本身太长把调用撑爆）。
_MAX_HISTORY_CHARS = 8000

#: 摘要提示（一次 LLM 调用的指令）。
_SUMMARY_PROMPT = (
    "请把下面的对话历史压缩成一份不超过 {max_chars} 字的摘要，"
    "保留：用户提到的症状/现象、已经确认的结论、仍未解决的问题。"
    "不要写寒暄，不要加解释，只输出摘要正文。\n\n{history}"
)


def split_turns(messages: list[BaseMessage]) -> list[list[BaseMessage]]:
    """按"用户消息"把消息流切成轮。

    ⚠️ 第一个用户消息之前的消息（理论上不会有，但 checkpoint 里可能有）
       会被并进第一轮 —— 丢掉它们等于丢上下文。

    ⭐ 2026-12-16 评审修复: 轮次边界此前 off-by-one —— 遇到 human 时把**该
      条 human** 先收进 current 再切轮 ⇒ `[H1, A1, H2, A2]` 被切成
      `[[H1], [A1, H2], [A2]]` (上一轮的回答与下一轮的问题同轮) ⇒ 截断
      `turns[-max_turns:]` 会丢掉**最新一题**却保留它的回答。正确切法:
      human 消息**开启**一轮, 直到下一条 human 到来。
    """
    turns: list[list[BaseMessage]] = []
    current: list[BaseMessage] = []
    for msg in messages:
        if msg.type == "human" and any(m.type == "human" for m in current):
            turns.append(current)
            current = []
        current.append(msg)
    if current:
        turns.append(current)
    return turns


def _text_len(messages: list[BaseMessage]) -> int:
    total = 0
    for msg in messages:
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            # 多模态 content 是块列表
            total += sum(
                len(str(part.get("text", "")))
                for part in content
                if isinstance(part, dict)
            )
    return total


def plan_history(
    messages: list[BaseMessage],
    *,
    max_turns: int,
    char_budget: int,
    compaction_enabled: bool,
    existing_summary: str = "",
) -> tuple[list[BaseMessage], list[BaseMessage], bool]:
    """决定"留哪些原文"与"要不要压"。

    :param messages: 完整消息流
    :param max_turns: 保留原文的最近轮数
    :param char_budget: 触发压缩的累计字符预算
    :param compaction_enabled: 关掉即纯截断
    :param existing_summary: 已有的摘要（复用，不重复压）
    :return: (保留的消息, 被折叠掉的旧消息, 是否需要新压缩)
    """
    turns = split_turns(list(messages))
    if not turns:
        return [], [], False

    keep_turns = turns[-max_turns:] if max_turns > 0 else turns
    older = turns[: len(turns) - len(keep_turns)]
    kept = [m for turn in keep_turns for m in turn]
    older_msgs = [m for turn in older for m in turn]

    if not older:
        # 没有更早的轮次 ⇒ 没什么可压的
        return kept, [], False

    if not compaction_enabled:
        # 纯截断：更早的轮次直接丢（摘要也不带 —— 开关的语义就是"不做压缩"）
        return kept, [], False

    total_chars = _text_len(list(messages))
    if total_chars <= char_budget:
        # 还在预算内 ⇒ 保留**全部原文** (不截断也不压), 不值得为省 token 做一次
        # LLM 调用。⚠️ 2026-12-16 评审修复: 此前返回 kept (仅最近 max_turns 轮)
        # ⇒ 超轮数但未超预算的旧轮次既没进摘要也没进上下文, 被静默丢弃。
        return list(messages), [], False

    return kept, older_msgs, True


def summarize_history(
    messages: list[BaseMessage],
    *,
    max_chars: int,
    llm=None,
) -> str:
    """把旧轮次压成摘要（**一次** LLM 调用）。

    ⚠️ 失败即返回空串（不抛）：摘要是一次**优化**，失败不该让对话挂掉。
       此时的行为退化成"旧轮次丢失"，而不是"整个请求 500"。
    """
    history_text = "\n".join(
        f"{_role_label(msg)}: {_flatten(msg)}" for msg in messages
    )
    if not history_text.strip():
        return ""
    try:
        if llm is None:
            from app.utils.llm import get_llm

            llm = get_llm()
        prompt = _SUMMARY_PROMPT.format(
            max_chars=max_chars, history=history_text[:_MAX_HISTORY_CHARS]
        )
        # ⚠️ 走 `chat_invoke`（业务 LLM 调用的唯一出口）：直接 invoke 会绕过
        #   熔断、限流与 token 计量（守卫 test_llm_resilience_guard.py）。
        from app.utils.llm import chat_invoke

        resp = chat_invoke(llm, [{"role": "user", "content": prompt}], node="kernel_history")
        text = getattr(resp, "content", "") or ""
        if not isinstance(text, str):
            text = str(text)
        return text.strip()[:max_chars]
    except Exception:
        return ""


def _role_label(msg: BaseMessage) -> str:
    mapping = {"human": "用户", "ai": "助手", "tool": "工具", "system": "系统"}
    return mapping.get(msg.type, msg.type)


def _flatten(msg: BaseMessage) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return str(content)
