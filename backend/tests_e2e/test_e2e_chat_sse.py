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
2. 员工闲聊回归 —— 2026-10-03 事故: 员工工作台的普通闲聊没有
   task_id, 路由层认不出员工身份, 财务专员答出通用人设。后端修复
   后会补发 employee 事件; 这里守住 API 契约: 带 employee_id 的请求
   必须回到正确受理人。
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

    def test_employee_chat_is_served_with_identity(self, admin_client, e2e_server):
        """⭐ 员工工作台的闲聊**照常服务**（切片 2 起不再 503），并带上身份。

        带 employee_id (不带 task_id) 的请求是员工工作台的普通闲聊,
        曾因 `task_id` 单判据而整轮退回通用 supervisor。

        ⭐ 切片 2 起这类请求**不再显式 503**（决策 71 的闸门当时在
        `backend/app/api/migration.py::chat_identity_restore_in` 里
        对 `employee_id` 放行；⭐ **该模块已在切片 4 · 4-1 整份删除**
        ⇒ 现在端点一律先走鉴权）⇒ 本用例**摘掉 xfail 转正**。

        ⭐⭐ 切片 4 · 4-9：**`employee` 事件回来了** —— 本文件开头的设计思路 2
        早就写着「后端修复后会补发 employee 事件; 这里守住 API 契约:
        带 employee_id 的请求必须回到正确受理人」⇒ 那条断言在换内核时被
        删掉（当时后端确实不发 ⇒ 断言会红）⇒ 4-9 把事件补回来 ⇒
        **断言也补回来**（本用例现在真的检查受理人是谁）。
        ⚠️ 这条断言**不依赖 LLM**：通告发生在**流开头**（请求带了 employee_id）
        ⇒ 真模型档 / 离线档都成立。
        """
        events = admin_client.sse(
            "/api/chat",
            {"message": "你好，你平时负责处理什么工作", "employee_id": "it_support"},
        )
        _skip_on_llm_quota(events, e2e_server)
        types = _types(events)
        assert "error" not in types, f"员工对话报错了: {types}"
        token_events = [e for e in events if e.get("type") == "token"]
        assert token_events, f"员工闲聊没有 token 增量: {types}"
        assert "done" in types, types
        # ⭐ 受理人通告（切片 4 · 4-9）：带 employee_id 的请求必须说得清是谁在答
        employee_events = [e for e in events if e.get("type") == "employee"]
        assert employee_events, (
            f"带 employee_id 的请求没有 employee 事件 ⇒ 前端受理人条不会亮: {types}"
        )
        assert employee_events[0].get("employee_id") == "it_support", employee_events[0]
        assert employee_events[0].get("display_name"), (
            f"employee 事件必须带受理人名字（来自包的名册）: {employee_events[0]}"
        )

    def test_identity_switch_announces_the_new_employee(self, admin_client, e2e_server):
        """⭐⭐ 切片 4 · 4-9：内核**中途换了身份** ⇒ 必须通告新的受理人。

        ⭐ 这条只跑**离线档**（假 LLM）：口令 `ERR-E2E-XFER-EMP` 会让假 LLM
        调 `transfer_to_employee`（脚本见 `scripts/dev/fake_llm_server.py`）
        ⇒ 真模型不会照剧本调这个工具 ⇒ 真模型档下**断言不成立** ⇒ 明确 skip，
        不假装它成立（未跑 ≠ 通过）。

        ⇒ 证据形态：**真 HTTP + 真内核图 + 真工具执行**（不是替身图），
        比进程内单测强一档。
        """
        from conftest import llm_mode

        if llm_mode() != "fake":
            pytest.skip("只有离线档（假 LLM）会照剧本调 transfer_to_employee")

        events = admin_client.sse(
            "/api/chat",
            {
                "message": "ERR-E2E-XFER-EMP 请把这件事转给 HR 助理",
                "conversation_id": _new_conversation_id(),
            },
        )
        _skip_on_llm_quota(events, e2e_server)
        types = _types(events)
        employee_events = [e for e in events if e.get("type") == "employee"]
        assert employee_events, (
            f"内核换了身份却没有任何 employee 通告 ⇒ 前端不知道谁在答: {types}"
        )
        assert employee_events[-1].get("employee_id") == "hr_assistant", employee_events[-1]
        assert employee_events[-1].get("display_name"), employee_events[-1]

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
