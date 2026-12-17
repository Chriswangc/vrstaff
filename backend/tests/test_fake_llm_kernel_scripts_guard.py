"""
=============================================================
守卫: 假 LLM 剧本必须覆盖**内核的全部内置工具**
=============================================================

⭐ 为什么要有这条守卫（切片 1.7 的前置）

    内核（`app/agent/kernel`）bind 的工具名与旧编排**完全不同**：
    `knowledge_search` / `document_read` / `graph_query` /
    `ask_user` / `transfer_to_human` ⇒ 假 LLM 现有的旧剧本
    （`ask_knowledge` / `ask_troubleshoot` / `mcp_*`）**一条都匹配不上**
    ⇒ 假 LLM **静默回落纯文本**。

    ⇒ 症状与产品缺陷**难以区分**：离线 e2e 档"看起来绿"，
      实际**根本没走工具**（没检索 ⇒ 没有 sources 事件、
      没工具时间线 ⇒ 看起来像"检索链路坏了"）。
      与 2026-10-10「工具名拼错 → 风险闸失效」同族。

    ⇒ 所以「剧本必须覆盖内核工具」这件事必须是**守卫**，不是注释。

⭐ 工具名**从产品代码抽取**，不手抄 —— 手抄的名单会随内核演进悄悄过期，
  而过期的症状是「静默回落纯文本」，没有任何报错。
"""

from __future__ import annotations

from scripts.dev.fake_llm_server import (
    DEFAULT_SCRIPTS,
    KERNEL_ASK_TOKEN,
    KERNEL_DOC_TOKEN,
    KERNEL_GRAPH_TOKEN,
    KERNEL_TRANSFER_TOKEN,
    _fill_user_text,
    kernel_tool_names,
)


def _kernel_tool_names() -> set[str]:
    """内核内置工具名（**从产品源码抽取**，不手抄）。

    ⭐ 抽取实现在 `scripts/dev/fake_llm_server.py::kernel_tool_names` ——
      与 `tests/test_fake_llm_scripts.py` 用的是**同一个**函数
      ⇒ 「模型可见的工具清单」只有**一处**真相源。
    """
    return kernel_tool_names()


def test_kernel_tool_names_are_discovered():
    """⭐ 抽取本身必须有效 —— 否则下面那条守卫会因为「空名单」而永远绿。"""
    names = _kernel_tool_names()
    assert names, "没从 app/agent/tools/builtin.py 抽出任何工具名 ⇒ 抽取逻辑坏了"
    assert {
        "knowledge_search",
        "document_read",
        "graph_query",
        "ask_user",
        "transfer_to_human",
    } <= names, f"内核工具清单与预期不符: {sorted(names)}"


def test_every_kernel_tool_has_a_fake_llm_script():
    """内核的每个内置工具都必须有剧本，否则离线档静默回落纯文本。"""
    kernel_tools = _kernel_tool_names()
    scripted = {s.tool_name for s in DEFAULT_SCRIPTS}
    missing = sorted(kernel_tools - scripted)
    assert not missing, (
        f"内核工具没有对应的假 LLM 剧本: {missing}\n"
        "  ⇒ 离线 e2e 会**静默回落纯文本**（看起来绿，实际根本没走工具）\n"
        "  ⇒ 修法: 在 `scripts/dev/fake_llm_server.py::DEFAULT_SCRIPTS` 里补上"
    )


def test_knowledge_search_script_is_unconditional():
    """⭐ 检索剧本必须**无条件** —— 否则普通提问（不带口令）根本不会检索。

    ⇒ 症状：`sources` 事件永远不发 ⇒ 引用面板空着，
      而真因是「剧本带了条件」。
    """
    scripts = [s for s in DEFAULT_SCRIPTS if s.tool_name == "knowledge_search"]
    assert scripts, "没有 knowledge_search 剧本"
    for s in scripts:
        assert s.when_user_text_contains is None, (
            f"knowledge_search 剧本带了条件 {s.when_user_text_contains!r} ⇒ "
            "普通提问不会检索 ⇒ sources 事件永远不发"
        )


def test_kernel_conditional_tokens_are_collision_resistant():
    """⭐ 条件口令必须 ASCII、够长、不含空格 —— 否则会与真实提问撞车。

    ⇒ 撞车后用例会**被悄悄改道**，症状与「模型答错了」长得一样。
    """
    for token in (
        KERNEL_ASK_TOKEN,
        KERNEL_TRANSFER_TOKEN,
        KERNEL_GRAPH_TOKEN,
        KERNEL_DOC_TOKEN,
    ):
        assert token.isascii(), f"口令 {token!r} 应当是 ASCII 串 —— 中文词太容易撞车"
        assert len(token) >= 8, f"口令 {token!r} 太短 ⇒ 撞车概率高"
        assert " " not in token, f"口令 {token!r} 里不该有空格（会被提问的措辞打断）"


def test_user_text_placeholder_is_filled_with_the_real_question():
    """⭐ `{user_text}` 占位符必须替换成**用户原话**。

    ⇒ 不替换的话检索用的是一句假 query ⇒ 命中的文档与问题无关
      ⇒ `sources` 事件指向错误的来源（看起来像引用面板坏了）。
    """
    args = {"query": "{user_text}"}
    body = {"messages": [{"role": "user", "content": "报销流程是怎样的？"}]}
    filled = _fill_user_text(args, body)
    assert filled["query"] == "报销流程是怎样的？"
    # 没有占位符的 args 必须原样返回（不能被就地改坏）
    plain = {"group_id": "", "reason": "x"}
    assert _fill_user_text(plain, body) == plain


def test_kernel_shaped_request_matches_the_search_script():
    """⭐ 端到端的一条：内核形状的请求**必须**命中检索剧本。

    ⇒ 这一条才是「不静默回落纯文本」的真正判据：
      **剧本存在 ≠ 会被选中**（匹配靠工具名 + 顺序 + 该工具是否已调过）。
    """
    from scripts.dev.fake_llm_server import _script_or_none

    tools = [
        {"type": "function", "function": {"name": name}}
        for name in sorted(_kernel_tool_names())
    ]
    body = {
        "messages": [{"role": "user", "content": "报销流程是怎样的？"}],
        "tools": tools,
    }
    script = _script_or_none(body, DEFAULT_SCRIPTS)
    assert script is not None, "内核形状的请求没命中任何剧本 ⇒ 会静默回落纯文本"
    assert script.tool_name == "knowledge_search", f"命中的是 {script.tool_name}"
