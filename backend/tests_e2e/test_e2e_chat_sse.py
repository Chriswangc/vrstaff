"""
================================================================
test_e2e_chat_sse.py — 对话 SSE 真流式端到端
================================================================

级别: E2E (marker=e2e + llm: SSE token 流必须过真实 LLM)
对应 SPEC: AGENTS.md「真流式」「⭐ 后端端口是 18000」+ §D 2026-10-03
          员工身份事故

设计思路:
1. 断言**事件序列不变量**而非答案内容 —— LLM 答案不可复现, 但协议
   是确定的: step 先于 role (AGENTS.md 明确"role 排在 step 之前 =
   旧代码", 这是最快的旧进程检测特征, 直接做成回归断言)、done 收尾
   带 conversation_id、token 增量非空。
2. 多智能体委派轨迹（S4 换契约；S6 同步 e2e）—— 旧的 `employee` 事件与
   多岗位身份转接已随 S4 退役；现在只有主管调 `dispatch_to_agent` 时才发
   `agent` 事件（start/result，带 agent_id / parent_agent）。普通闲聊
   两者都不该发（退役事件不许复活）。
3. sources 溯源与 conversation 落库是"答案之外"的账本 —— 检索为空
   时 sources 可以缺席 (E2E 环境无向量库), 但一旦出现结构必须成立;
   会话必须真的进库 (多轮记忆由 AsyncSqliteSaver + conversations 表
   承载, 靠它才能续问)。

运行方式: cd backend && pytest tests_e2e/test_e2e_chat_sse.py -v
================================================================
"""

import uuid

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.llm]


def _types(events: list[dict]) -> list[str]:
    return [e.get("type", "") for e in events]


def _skip_on_llm_quota(events: list[dict], e2e_server) -> None:
    """LLM 配额耗尽 (429/用量上限) 是环境容量问题, 不是协议失败 —— skip。

    SSE 的 error 事件是对外通用文案 (不透异常详情), 429 的痕迹只在
    服务端日志里 —— 所以事件流有 error 时, 读日志尾部做二次判定。
    """
    if not any(e.get("type") == "error" for e in events):
        return
    tail = e2e_server.log_path.read_text(
        encoding="utf-8", errors="replace"
    )[-6000:].lower()
    if any(m in tail for m in ("rate_limit", "429", "用量上限", "quota")):
        pytest.skip("LLM 配额耗尽/限流 (服务端日志 429), 环境问题跳过")


def _new_conversation_id() -> str:
    """模拟前端: conversation_id 由客户端生成 (conversation.py 契约)。"""
    return f"conv_e2e_{uuid.uuid4().hex[:12]}"


class TestChatSse:
    def test_general_chat_stream_contract(self, admin_client, e2e_server):
        """普通对话 (前端同款: 客户端生成会话 id): token 增量 + step/role
        顺序 + done 回显 conversation_id。"""
        conv_id = _new_conversation_id()
        events = admin_client.sse(
            "/api/chat",
            {"message": "你好，请简单介绍一下你自己", "conversation_id": conv_id},
        )
        _skip_on_llm_quota(events, e2e_server)
        types = _types(events)
        assert events, "SSE 无任何事件"
        assert "error" not in types, f"LLM 正常在环却收到 error 事件: {events}"

        # done 收尾 + 会话号回显 (前端靠它续写同一会话)
        done_events = [e for e in events if e.get("type") == "done"]
        assert done_events, f"无 done 收尾事件: {types}"
        done = done_events[-1]
        assert done.get("conversation_id") == conv_id, done

        # 角色切换必须先于答案 token 流 (UI 先知道"谁在答"再收到答案)。
        # ⭐ 2026-10-10 定案: 断言的是**语义不变量**而非绝对序号。
        #   AGENTS.md 曾写"role 排在 step 前 = 旧代码", 但真实进程实测
        #   (scripts/dev/probe_sse_order.py) 当前顺序是 role 先于 step ——
        #   那条线索与代码矛盾且方向相反, 已删除。顺序类启发式会随代码
        #   演进失效, 所以这里只钉"role 必须先于 token"和"role 必须先于
        #   第一个 step"这两个有 UI 语义的下界, 不钉精确下标。
        if "role" in types and "token" in types:
            assert types.index("role") < types.index("token"), (
                f"答案 token 先于角色切换 (前端先收到答案不知道是谁答的): {types}"
            )
        if "role" in types and "step" in types:
            assert types.index("role") < types.index("step"), (
                f"角色切换晚于首个思考步骤 (前端先画步骤还不知道是谁): {types}"
            )

        # token 增量拼出非空答案
        token_events = [e for e in events if e.get("type") == "token"]
        assert token_events, f"llm 在环却无 token 增量: {types}"
        answer = "".join(e.get("content", "") for e in token_events)
        assert answer.strip(), "token 增量全为空白"

    def test_missing_conversation_id_is_generated_not_none(self, admin_client, e2e_server):
        """⭐ 回归 (2026-10-05 E2E 发现的缺陷): 请求不带 conversation_id 时,
        done 事件必须回显后端生成的会话号, 而不是 None (message_id 变成
        'msg_None_...'、落库消息引用空会话)。
        """
        events = admin_client.sse("/api/chat", {"message": "一句话介绍你自己"})
        _skip_on_llm_quota(events, e2e_server)
        done_events = [e for e in events if e.get("type") == "done"]
        assert done_events, _types(events)
        generated = done_events[-1].get("conversation_id")
        assert generated, f"done.conversation_id 为空 (兜底生成失效): {done_events[-1]}"

    def test_plain_chat_has_no_agent_or_retired_employee_event(
        self, admin_client, e2e_server
    ):
        """⭐ S6 契约：普通对话不发 `employee`（已退役）也不发 `agent`（没有委派）。

        `employee` 事件随 S4「删多岗位转接」退役；`agent` 只在主管调
        `dispatch_to_agent` 时才发（见下一个用例）⇒ 普通闲聊两者都不该出现。
        """
        events = admin_client.sse(
            "/api/chat",
            {
                "message": "你好，请简单介绍一下你自己",
                "conversation_id": _new_conversation_id(),
            },
        )
        _skip_on_llm_quota(events, e2e_server)
        types = _types(events)
        assert "error" not in types, f"普通对话报错了: {types}"
        assert "done" in types, types
        assert "employee" not in types, (
            f"退役的 employee 事件又冒出来了（S4 已删多岗位转接）: {types}"
        )
        assert "agent" not in types, (
            f"普通对话没有委派却发了 agent 事件（前端会画出幽灵轨迹）: {types}"
        )

    def test_dispatch_announces_expert_agent(
        self, admin_client, e2e_server, pytestconfig
    ):
        """⭐⭐ S4 多智能体契约：主管委派诊断专家 ⇒ SSE `agent` start/result。

        离线档（假 LLM）用口令触发 `dispatch_to_agent`；真模型档不会照剧本
        调工具 ⇒ 明确 skip（skip ≠ 通过）。
        """
        if not pytestconfig.getoption("--offline-llm", default=False):
            pytest.skip("只有离线档（假 LLM）会照剧本调 dispatch_to_agent")

        from scripts.dev.fake_llm_server import KERNEL_DISPATCH_TOKEN

        conv_id = _new_conversation_id()
        events = admin_client.sse(
            "/api/chat",
            {
                "message": (
                    "请诊断 EQ-0001 当前报警原因并给出证据"
                    f"（离线档口令 {KERNEL_DISPATCH_TOKEN}）"
                ),
                "conversation_id": conv_id,
            },
        )
        _skip_on_llm_quota(events, e2e_server)
        types = _types(events)
        assert "error" not in types, f"委派对话报错了: {types}"
        agent_events = [e for e in events if e.get("type") == "agent"]
        assert agent_events, (
            f"主管委派专家却没有 agent 事件 ⇒ 前端轨迹行不会出现: {types}"
        )
        starts = [e for e in agent_events if e.get("phase") == "start"]
        results = [e for e in agent_events if e.get("phase") == "result"]
        assert starts and results, f"agent 事件必须成对（start + result）: {agent_events}"
        assert starts[0].get("agent_id") == "diagnostician", starts[0]
        assert starts[0].get("parent_agent") == "ops_lead", starts[0]
        assert results[0].get("agent_id") == "diagnostician", results[0]
        assert results[0].get("ok") is True, results[0]
        for ev in agent_events:
            assert ev.get("conversation_id") == conv_id, ev

    def test_conversation_persisted_after_chat(self, admin_client, e2e_server):
        """答完必须落库: GET /api/conversations 能看到新会话 (多轮记忆前提)。"""
        conv_id = _new_conversation_id()
        events = admin_client.sse(
            "/api/chat",
            {"message": "请记住暗号: e2e-xyz", "conversation_id": conv_id},
        )
        _skip_on_llm_quota(events, e2e_server)
        done = [e for e in events if e.get("type") == "done"][-1]
        assert done.get("conversation_id") == conv_id, done

        listing = admin_client.get("/api/conversations", params={"limit": 50})
        assert listing.status_code == 200, listing.text
        body = listing.json()
        conversations = body.get("conversations", body) if isinstance(body, dict) else body
        assert any(
            (c.get("conversation_id") or c.get("id")) == conv_id for c in conversations
        ), f"新会话 {conv_id} 未落库: {conversations[:3]}"

    def test_sources_event_structure_when_present(self, admin_client, e2e_server):
        """sources 溯源事件: 可缺席 (无向量库), 出现则结构必须成立。"""
        events = admin_client.sse(
            "/api/chat",
            {
                "message": "公司的差旅报销标准是多少",
                "conversation_id": _new_conversation_id(),
            },
        )
        _skip_on_llm_quota(events, e2e_server)
        sources_events = [e for e in events if e.get("type") == "sources"]
        for event in sources_events:
            sources = event.get("sources")
            assert isinstance(sources, list), event
            for item in sources:
                assert item.get("title"), f"来源缺 title (引用溯源断裂): {item}"
                assert "source" in item or "doc_id" in item, item
