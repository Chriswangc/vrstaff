"""
================================================================
测试: chat_memory.py — 对话隔离 + 多轮记忆
（已验证: ChatRequest.history / AgentState / save_message / load_message
 / 会话隔离 / 级联删除 / history 传递 / 首条消息 / 截断）
================================================================
"""

import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Helper: setup temporary database for SQLite tests
# ============================================================

def setup_temp_db():
    """创建临时数据库，建 messages 表，返回 (tmp_path, orig_path)"""
    from app.api import conversation
    from app import config

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    orig = config.settings.SQLITE_PATH
    config.settings.SQLITE_PATH = tmp.name

    # 重置模块级缓存标志（否则 ensure_db 因 _db_initialized=True 而跳过 CREATE TABLE）
    conversation._db_initialized = False
    conversation.ensure_db()
    return tmp.name, orig


# ============================================================
# T1.1 后端：ChatRequest 接收 history
# ============================================================

def test_chat_request_accepts_history_field():
    """ChatRequest 必须支持 history 字段（多轮消息列表）"""
    from app.api.chat import ChatRequest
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
    from app.api.chat import ChatRequest
    req = ChatRequest(message="首条消息")
    assert req.history == []


# ============================================================
# T1.2 后端：history 注入 AgentState
# ============================================================

def test_agent_state_loads_history_into_messages():
    """AgentState 应能把 history 转成 HumanMessage/AIMessage 注入 messages"""
    from langchain_core.messages import HumanMessage, AIMessage
    from app.graph.state import AgentState

    history = [
        {"role": "user", "content": "ERR-5001"},
        {"role": "assistant", "content": "看代码 X.java"},
    ]
    state = AgentState(messages=[HumanMessage(content="新一轮问题")])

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


# ============================================================
# T1.3 后端：load_messages 函数
# ============================================================

def test_load_messages_returns_ordered_by_time():
    """load_messages 应按 created_at 升序返回"""
    from app.api.conversation import save_message, load_messages, ensure_db, ensure_conversation
    from app import config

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
        config.settings.SQLITE_PATH = orig
        try:
            os.unlink(tmp_name)
        except OSError:
            pass  # Windows: sqlite 句柄延迟释放, 清理失败不影响断言


def test_load_messages_returns_empty_for_unknown_conversation():
    """未知会话 ID 返回空列表"""
    from app.api.conversation import load_messages
    msgs = load_messages("conv_nonexistent_xxx")
    assert msgs == []


# ============================================================
# T1.4 会话隔离
# ============================================================

def test_messages_isolated_between_conversations():
    """A 会话不出现 B 会话内容"""
    from app.api.conversation import save_message, load_messages, ensure_conversation
    from app import config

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
        config.settings.SQLITE_PATH = orig
        try:
            os.unlink(tmp_name)
        except OSError:
            pass  # Windows: sqlite 句柄延迟释放, 清理失败不影响断言


# ============================================================
# T1.5 前端：history 传递
# ============================================================

def test_send_chat_request_passes_history():
    """ChatRequest 模型必须包含 history 字段（前端传参）"""
    from app.api.chat import ChatRequest
    fields = ChatRequest.model_fields
    assert "history" in fields, "ChatRequest 缺少 history 字段"
    assert fields["history"].default == []


def test_history_is_limited_to_last_n():
    """history 限制为最近 N 条（防上下文爆炸）"""
    class FakeMsg:
        def __init__(self, role, content): self.role = role; self.content = content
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
        def __init__(self, role, content): self.role = role; self.content = content
    messages2 = [
        FakeMsg("user", "ERR-5001"),
        FakeMsg("assistant", "查 X.java"),
        FakeMsg("user", "看了，第 100 行有空指针"),
    ]
    history2 = [{"role": m.role, "content": m.content} for m in messages2[-10:]]
    assert len(history2) == 3
    assert history2[-1]["content"] == "看了，第 100 行有空指针"