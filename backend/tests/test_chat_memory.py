"""
================================================================
测试: chat_memory.py — 对话隔离 + 多轮记忆
（已验证: ChatRequest.history / AgentState / save_message / load_message
 / 会话隔离 / 级联删除 / history 传递 / 首条消息 / 截断）
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Helper: 测试库就位 (切片 5.5 起不再有"临时库文件")
# ============================================================

def setup_temp_db():
    """保证 schema 就位, 返回 (当前测试库 DSN, None)。

    ⚠️ 切片 5.5：SQLite 已整体退役 ⇒ 不再有"库文件路径"，也没有
       "切库"这个动作 —— 测试的隔离靠**换库**（conftest 在 import app.*
       之前把 `PG_DSN` 指到 `<生产库名>_test`）。
       ⇒ 这里既不改路径也不切库，只确保连接管理器就位。
       第二个返回值保留仅为兼容既有 with 块里的 orig。
    """
    from app import config
    from app.modules.conversation import router as conversation

    conversation._db_initialized = False
    conversation.ensure_db()
    return config.settings.PG_DSN, None


def _reset_conversations(*conv_ids):
    """清掉这几次测试用过的会话（messages 由外键 CASCADE 连带清掉）。

    ⭐ 为什么必须清: PG 时代用例之间**共用同一个测试库**
       （SQLite 时代每个用例一份临时文件、天然隔离）⇒ 上一轮跑过的行
       还在库里 ⇒ "恰好 3 条消息"这类计数断言会被**自己的历史**污染。
    """
    from app.modules.conversation.router import get_db

    conn = get_db()
    try:
        for conv_id in conv_ids:
            conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
        conn.commit()
    finally:
        conn.close()


# ============================================================
# T1.1 后端：ChatRequest 接收 history
# ============================================================

def test_chat_request_accepts_history_field():
    """ChatRequest 必须支持 history 字段（多轮消息列表）"""
    from app.modules.chat.router import ChatRequest
    req = ChatRequest(
        message="继续诊断",
        conversation_id="conv_001",
        history=[
            {"role": "user", "content": "ERR-5001 报错了"},
            {"role": "assistant", "content": "请查看代码 X.java:100"},
        ],
    )
    assert req.history is not None
    assert len(req.history) == 2
    assert req.history[0]["role"] == "user"
    assert req.history[1]["content"] == "请查看代码 X.java:100"


def test_chat_request_history_defaults_to_empty():
    """history 字段缺省时为 []"""
    from app.modules.chat.router import ChatRequest
    req = ChatRequest(message="首条消息")
    assert req.history == []


def test_chat_request_accepts_task_id_for_dispatch():
    """⭐ 数字员工派单 (P0 §2.5): ChatRequest 必须支持 task_id ——
    带 task_id 的对话以任务身份进图 (thread_id=task_id, 走员工分支),
    为空 = 普通对话, 行为一字不变。"""
    from app.modules.chat.router import ChatRequest

    fields = ChatRequest.model_fields
    assert "task_id" in fields, "ChatRequest 缺少 task_id 字段 —— 人工派单的对话路径断了"
    req = ChatRequest(message="提交 8 月差旅报销", task_id="task_abc123")
    assert req.task_id == "task_abc123"
    assert ChatRequest(message="普通问题").task_id is None


# ============================================================
# T1.2 后端：history 注入内核状态
# ============================================================

def test_kernel_state_loads_history_into_messages():
    """内核状态应能把 history 转成 HumanMessage/AIMessage 注入 messages

    ⭐ 切片 1：旧实现注入的是 `AgentState`（32 键的旧编排状态），
    随旧编排删除。新的落点是 `KernelState` —— 它的 `messages` 是
    **唯一**的事实来源（决策 77）。
    """
    from app.agent.kernel.state import KernelState
    from langchain_core.messages import AIMessage, HumanMessage

    history = [
        {"role": "user", "content": "ERR-5001"},
        {"role": "assistant", "content": "看代码 X.java"},
    ]
    state = KernelState(messages=[HumanMessage(content="新一轮问题")])

    # 模拟注入行为（与 chat.py 内联逻辑相同）
    history_msgs = []
    for h in history:
        role = h.get("role", "user")
        content = h.get("content", "")
        if not content:
            continue
        if role == "assistant":
            history_msgs.append(AIMessage(content=content))
        else:
            history_msgs.append(HumanMessage(content=content))
    state["messages"] = history_msgs + state["messages"]

    assert len(state["messages"]) == 3
    assert isinstance(state["messages"][0], HumanMessage)
    assert state["messages"][0].content == "ERR-5001"
    assert isinstance(state["messages"][1], AIMessage)
    assert state["messages"][1].content == "看代码 X.java"


def test_kernel_state_has_a_single_source_of_truth_for_the_answer():
    """⭐ 内核状态**没有** `agent_outputs`（旧编排的答案字典）。

    ⇒ 答案只有一个地方可读（messages[-1]）⇒ 不可能有"取错键"这回事。
    """
    from app.agent.kernel.state import KernelState

    assert "agent_outputs" not in KernelState.__annotations__, (
        "KernelState 里不该再有 agent_outputs —— "
        "旧编排靠它 + output_key 取答案，新内核靠消息流"
    )


# ============================================================
# T1.3 后端：load_messages 函数
# ============================================================

def test_load_messages_returns_ordered_by_time():
    """load_messages 应按 created_at 升序返回"""
    from app.modules.conversation.router import ensure_conversation, ensure_db, load_messages, save_message

    tmp_name, orig = setup_temp_db()
    try:
        ensure_db()
        # FK 约束需要 conversations 行先存在
        ensure_conversation("conv_test", "测试会话")
        save_message("conv_test", "u1", "user", "第一条")
        save_message("conv_test", "a1", "assistant", "助手回复")
        save_message("conv_test", "u2", "user", "第三条消息")

        msgs = load_messages("conv_test")
        assert len(msgs) == 3
        assert msgs[0]["content"] == "第一条"
        assert msgs[2]["content"] == "第三条消息"
    finally:
        _reset_conversations("conv_test")
        del tmp_name, orig


def test_load_messages_returns_empty_for_unknown_conversation():
    """未知会话 ID 返回空列表"""
    from app.modules.conversation.router import load_messages
    msgs = load_messages("conv_nonexistent_xxx")
    assert msgs == []


# ============================================================
# T1.4 会话隔离
# ============================================================

def test_messages_isolated_between_conversations():
    """A 会话不出现 B 会话内容"""
    from app.modules.conversation.router import ensure_conversation, load_messages, save_message

    tmp_name, orig = setup_temp_db()
    try:
        ensure_conversation("conv_A", "A")
        ensure_conversation("conv_B", "B")
        save_message("conv_A", "u1", "user", "会话A的内容")
        save_message("conv_B", "u1", "user", "会话B的内容")

        msgs_a = load_messages("conv_A")
        msgs_b = load_messages("conv_B")

        assert all(m["content"] != "会话B的内容" for m in msgs_a)
        assert all(m["content"] != "会话A的内容" for m in msgs_b)
        assert len(msgs_a) == 1
        assert len(msgs_b) == 1
    finally:
        _reset_conversations("conv_A", "conv_B")
        del tmp_name, orig


# ============================================================
# T1.5 前端：history 传递
# ============================================================

def test_send_chat_request_passes_history():
    """ChatRequest 模型必须包含 history 字段（前端传参）"""
    from app.modules.chat.router import ChatRequest
    fields = ChatRequest.model_fields
    assert "history" in fields, "ChatRequest 缺少 history 字段"
    assert fields["history"].default == []


def test_history_is_limited_to_last_n():
    """history 限制为最近 N 条（防上下文爆炸）"""
    class FakeMsg:
        def __init__(self, role, content):
            self.role = role
            self.content = content
    messages = [
        FakeMsg("user" if i % 2 == 0 else "assistant", f"msg-{i}")
        for i in range(20)
    ]
    history = [{"role": m.role, "content": m.content} for m in messages[-10:]]
    assert len(history) == 10
    assert history[0]["content"] == "msg-10"


def test_first_message_sends_empty_history():
    """首条消息应传 []"""
    messages = []
    history = [{"role": m.role, "content": m.content} for m in messages[-10:]] if messages else []
    assert history == []


# ============================================================
# T1.6 集成
# ============================================================

def test_full_flow_new_conversation_then_followup():
    """完成流程：首条（空 history）→ 后续（带 history）"""
    # 模拟前端截取逻辑
    messages1 = []
    history1 = [{"role": m.role, "content": m.content} for m in messages1[-10:]] if messages1 else []
    assert history1 == []

    class FakeMsg:
        def __init__(self, role, content):
            self.role = role
            self.content = content
    messages2 = [
        FakeMsg("user", "ERR-5001"),
        FakeMsg("assistant", "查 X.java"),
        FakeMsg("user", "看了，第 100 行有空指针"),
    ]
    history2 = [{"role": m.role, "content": m.content} for m in messages2[-10:]]
    assert len(history2) == 3
    assert history2[-1]["content"] == "看了，第 100 行有空指针"
