"""
================================================================
模块名: chat.py
作用: 对话 API — SSE 流式输出 + 思考过程推送 + 角色映射

设计思路:
  1. 思考过程推送:
     → 用 graph.astream(stream_mode="updates") 逐节点获取状态更新
     → 每个节点完成时推送一条 step 事件，前端实时渲染时间线
     → 用户能看到"正在识别意图→抽取实体→检索知识库→安全审核→组织回复"
  2. 多角色客服:
     → 意图识别后根据 intent 映射到不同客服角色（销售顾问/技术支持/...）
     → 推送 role 事件，前端切换头像和身份标识
     → 不同角色有不同的颜色主题，视觉上区分"谁在服务你"
  3. 真流式输出 (Phase 1):
     → graph.astream_events(version="v2") 监听 on_chat_model_stream
     → 答案节点的 LLM token 实时推送 (TTFT = LLM 首 token)
     → intent/entity 的 LLM 调用被白名单排除, 不污染回答区
     → safety 层改写时发 replace 事件, 前端整体替换
================================================================
"""

import json
import asyncio
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.graph.state import create_initial_state
from app.graph.router import get_graph
from app.utils.security import mask_sensitive
from app.api.conversation import ensure_conversation, save_message
from app.api.deps import get_current_user, UserContext


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    """对话请求"""
    message: str
    # 兼容前端传 null（新会话场景），为空时后端自动生成
    conversation_id: str | None = None
    # 多轮对话记忆：最近 N 条历史消息（user/assistant 交替）
    # 由前端从当前会话累积的 messages 提取，每次请求作为上下文传入
    history: list[dict] = []


# ============================================================
# 意图 → 客服角色 映射（企业内部知识库，6 角色）
# ============================================================
ROLE_MAP = {
    "knowledge":     {"name": "知识管家", "badge": "知", "color": "#2563eb"},
    "business":      {"name": "业务专家", "badge": "业", "color": "#0891b2"},
    "troubleshoot":  {"name": "IT工程师", "badge": "技", "color": "#059669"},
    "claim":         {"name": "工单专员", "badge": "单", "color": "#d97706"},
    "transfer":      {"name": "接线员",   "badge": "线", "color": "#dc2626"},
    "general":       {"name": "小助手",   "badge": "助", "color": "#7c3aed"},
}


# ============================================================
# Agent 节点 → 展示步骤信息 映射
# ============================================================
STEP_INFO = {
    "intent_recognition":   {"label": "意图识别", "desc": "分析您的问题类型"},
    "entity_extraction":    {"label": "信息提取", "desc": "提取关键实体"},
    "supervisor":           {"label": "智能调度", "desc": "选择最合适的专业 Agent"},
    "knowledge_agent":      {"label": "知识检索", "desc": "检索系统文档与配置"},
    "business_agent":       {"label": "业务分析", "desc": "检索业务流程文档"},
    "troubleshooting":      {"label": "故障匹配", "desc": "匹配故障排查方案"},
    "diagnostic_gate":      {"label": "取证补充", "desc": "诊断需要你补充信息"},
    "claim_agent":          {"label": "工单处理", "desc": "匹配工单流程"},
    "safety_compliance":    {"label": "安全审核", "desc": "合规与脱敏检查"},
    "answer_fusion":        {"label": "组织回复", "desc": "整合并生成回答"},
    "general_conversation": {"label": "对话处理", "desc": "理解并生成回复"},
}

# 产生"最终答案"的节点 (Phase 1 真流式): 只有这些节点内的 LLM token
# 会实时推给前端。intent/entity 的 LLM 调用 (分类/抽取, 输出是元数据
# 而非回答) 被排除, 避免意图 JSON 混进回答区。
ANSWER_STREAM_NODES = {
    "knowledge_agent",
    "business_agent",
    "troubleshooting",
    "claim_agent",
    "general_conversation",
}


def _sse(event: dict) -> str:
    """构造一条 SSE 事件"""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _build_step_payload(node_name: str, node_output: dict) -> dict:
    """
    由节点输出构造 step 事件 data (意图/实体/检索/安全 各有专属字段)

    astream(stream_mode="updates") 与 astream_events 的 on_chain_end
    输出形状一致 (节点返回的部分 state 更新), 此函数是两条路径共用的
    唯一构造点。
    """
    step_data = {}

    if node_name == "intent_recognition":
        step_data = {"intent": node_output.get("intent", "general")}
    elif node_name == "entity_extraction":
        entities = node_output.get("entities", [])
        step_data = {
            "entities": [
                e.get("canonical", "")
                for e in entities if e.get("linked")
            ],
        }
    elif "retrieval_results" in (node_output or {}):
        retrieval = node_output.get("retrieval_results", {})
        step_data = {
            "has_results": retrieval.get("has_results", True),
            "result_count": len(retrieval.get("merged", [])),
            "weknora_count": len(retrieval.get("weknora_results", [])),
        }
    elif node_name == "safety_compliance":
        checks = node_output.get("safety_checks", {})
        step_data = {
            "disclaimer": checks.get("disclaimer_added", False),
            "masked": checks.get("sensitive_masked", False),
            "transfer": checks.get("should_transfer", False),
        }

    return step_data


async def _get_graph_for_stream():
    """
    获取流式用图 (模块级 seam — 测试 patch 点)

    优先 router.get_graph_async (带 AsyncSqliteSaver checkpoint);
    fake router (测试注入的 stub 模块只有 get_graph) 自动回退。
    """
    from app.graph import router as router_mod
    if hasattr(router_mod, "get_graph_async"):
        return await router_mod.get_graph_async()
    return router_mod.get_graph()


async def _iter_graph_events(graph, state, config: dict | None = None):
    """
    统一的图事件迭代器 (Phase 1 真流式核心)

    产出 ("token", node, content) / ("step", node, node_output) 三元组:

    - 优先 graph.astream_events(version="v2"): 真流式路径。
      * on_chat_model_stream → 过滤 ANSWER_STREAM_NODES → 实时 token
        (TTFT = LLM 首个 token, 而非"整个节点跑完")
      * on_chain_end → 与 updates 模式同形的节点输出 → step 事件
    - 回退 graph.astream(stream_mode="updates"): 兼容只实现 astream 的
      fake graph (测试替身), 无 token 事件 (行为与 Phase 1 之前一致)。

    ⚠️ 判别用 isinstance(CompiledStateGraph) 而非 hasattr: MagicMock 会
    自动生成任意属性并预配置 __aiter__ (异步迭代静默返回空), hasattr
    探测对测试替身永远为真且不报错。

    config: LangGraph 运行配置 (Phase 3: thread_id=conversation_id
    驱动 checkpointer 的会话状态隔离)
    """
    from langgraph.graph.state import CompiledStateGraph

    if isinstance(graph, CompiledStateGraph):
        seen_nodes: set[str] = set()
        async for event in graph.astream_events(state, version="v2", config=config):
            etype = event.get("event", "")
            meta = event.get("metadata") or {}
            node = meta.get("langgraph_node", "")

            if etype == "on_chat_model_stream" and node in ANSWER_STREAM_NODES:
                chunk = (event.get("data") or {}).get("chunk")
                content = getattr(chunk, "content", "") or ""
                if content:
                    yield ("token", node, content)

            elif (
                etype == "on_chain_end"
                and event.get("name") == node
                and node in STEP_INFO
                and node not in seen_nodes
            ):
                seen_nodes.add(node)
                yield ("step", node, event.get("output") or {})
    else:
        async for update in graph.astream(state, stream_mode="updates"):
            for node_name, node_output in (update or {}).items():
                yield ("step", node_name, node_output or {})


async def _stream_response(
    message: str,
    conversation_id: str,
    history: list[dict] = None,
    user: UserContext = None,
):
    """
    流式生成对话回复

    流程:
      1. 推送 thinking_start（前端展开思考面板）
      2. graph.astream 逐节点推送 step 事件
      3. 意图识别后推送 role 事件（前端切换角色）
      4. 推送 thinking_end
      5. 分段推送最终回答
      6. 持久化 + done + safety

    ⭐ SPEC 2.3 — 检索侧推过滤:
      1. 业务层计算 user 的 permitted_doc_ids (基于 documents 表权限字段)
      2. 注入 state.user_id / roles / team_id / permitted_doc_ids
      3. graph 内的检索 Agent 读取 state 调 hybrid_retrieve,
         permitted_doc_ids 下推到 ChromaDB where + 二次兜底
      4. LLM 永远拿不到无权文档片段 — 闭合权限链
    """
    if history is None:
        history = []

    # 计算 permitted_doc_ids (⭐ SPEC 2.3 — 检索阶段鉴权)
    permitted_doc_ids: list[str] = []
    if user is not None:
        try:
            from app.permissions.retrieval_filter import compute_permitted_doc_ids
            from app.ingestion.ingest import list_documents as _list_docs
            all_docs = _list_docs()
            docs_for_perm = [
                {
                    "id": d["id"],
                    "author_id": d.get("author_id"),
                    "team_id": d.get("team_id", "team_default"),
                    "is_public": bool(d.get("is_public", 1)),
                    "status": d.get("doc_status", "published"),
                    "read_deny_user": _safe_json_list(d.get("read_deny_user", "[]")),
                    "security_level": d.get("security_level", "public"),
                }
                for d in all_docs
            ]
            user_dict = {
                "id": user.id,
                "roles": list(user.roles),
                "team_id": user.team_id,
            }
            permitted_doc_ids = compute_permitted_doc_ids(docs_for_perm, user_dict)
        except Exception as e:
            print(f"[Chat] 计算 permitted_doc_ids 失败: {type(e).__name__}: {e}")
            # 失败时仅允许公开默认级文档 (保守降级, 不泄露 internal/conf)
            from app.ingestion.ingest import list_documents as _list_docs
            permitted_doc_ids = [
                d["id"] for d in _list_docs()
                if d.get("security_level", "public") == "public"
                and d.get("doc_status", "published") == "published"
            ]

    try:
        graph = await _get_graph_for_stream()

        # ⚠️ fake graph (MagicMock) 会自动生成任意属性 — checkpointer 判定
        # 必须先过 isinstance(CompiledStateGraph), 否则测试替身被误判为
        # 带 checkpoint 的生产图 (真实踩坑: HITL 分支吞掉了收尾事件)
        from langgraph.graph.state import CompiledStateGraph
        _is_real_graph = isinstance(graph, CompiledStateGraph)

        # 多轮对话记忆 (Phase 3 重构):
        # 生产图带 SqliteSaver checkpointer, thread_id=conversation_id,
        # 历史由 checkpoint 承载 — 输入只放本轮新消息 (add_messages
        # reducer 自动追加), 不再注入前端回传的 history (避免重复)。
        # history 注入逻辑保留: 仅当图没有 checkpointer 时使用 (测试/兼容)。
        _has_checkpointer = _is_real_graph and getattr(graph, "checkpointer", None) is not None

        # Phase 4: TraceCallbackHandler 挂进运行 config — 节点/LLM/工具的
        # 耗时与 token 用量自动入库, 业务代码零侵入
        trace_handler = None
        langgraph_config = None
        if _has_checkpointer:
            try:
                from app.observability.tracer import TraceCallbackHandler
                trace_handler = TraceCallbackHandler(thread_id=conversation_id)
            except Exception:
                trace_handler = None
            langgraph_config = {
                "configurable": {"thread_id": conversation_id},
                **({"callbacks": [trace_handler]} if trace_handler else {}),
            }

        # ---- Phase 3 HITL: 会话挂起中 → Command(resume) 恢复执行 ----
        resume_mode = False
        if _has_checkpointer:
            snapshot = await graph.aget_state(langgraph_config)
            pending_interrupt = None
            if getattr(snapshot, "next", None):  # 有未完成的节点 → 图挂起中
                for task in (snapshot.tasks or []):
                    for intr in (getattr(task, "interrupts", None) or []):
                        pending_interrupt = getattr(intr, "value", None)
                        break
                    if pending_interrupt:
                        break
            resume_mode = pending_interrupt is not None

        if _has_checkpointer and resume_mode:
            # 恢复路径: interrupt() 在 gate 节点重执行时返回用户回复
            from langgraph.types import Command
            graph_input = Command(resume=message)
        else:
            state = create_initial_state(
                user_message=message,
                conversation_id=conversation_id,
                turn_count=1,
                user_id=user.id if user else "",
                user_roles=list(user.roles) if user else [],
                team_id=user.team_id or "" if user else "",
                permitted_doc_ids=permitted_doc_ids,
            )
            if history and not _has_checkpointer:
                from langchain_core.messages import HumanMessage, AIMessage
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
            graph_input = state

        final_answer = ""
        role_info = ROLE_MAP["general"]
        streamed_parts: list[str] = []  # 已实时推送的 token (Phase 1 真流式)
        sources_acc: list[dict] = []    # 引用溯源 (Phase 4): 检索 chunk 来源

        # 1. 思考开始
        yield _sse({"type": "thinking_start"})

        # 2. 逐节点流式推送 + 答案 token 实时推送
        async for kind, node_name, payload in _iter_graph_events(graph, graph_input, langgraph_config):
            if kind == "token":
                streamed_parts.append(payload)
                yield _sse({
                    "type": "token",
                    "content": payload,
                    "conversation_id": conversation_id,
                })
                continue

            node_output = payload
            step_meta = STEP_INFO.get(node_name, {"label": node_name, "desc": ""})
            step_data = _build_step_payload(node_name, node_output)

            # Phase 4 引用溯源: 检索节点的 merged 带来源元数据 → 收集
            retrieval = (node_output or {}).get("retrieval_results") or {}
            for item in (retrieval.get("merged") or [])[:5]:
                if not item.get("content"):
                    continue
                sources_acc.append({
                    "title": (item.get("title") or item.get("source") or "知识片段")[:80],
                    "source": item.get("source") or "",
                    "score": round(float(item.get("score") or item.get("rerank_score") or 0), 4),
                })

            # 意图识别 → 推送角色
            if node_name == "intent_recognition":
                intent = node_output.get("intent", "general")
                role_info = ROLE_MAP.get(intent, ROLE_MAP["general"])
                yield _sse({
                    "type": "role",
                    "role": role_info["name"],
                    "badge": role_info["badge"],
                    "color": role_info["color"],
                })

            # 答案融合 → 提取最终回答
            elif node_name == "answer_fusion":
                outputs = node_output.get("agent_outputs", {})
                final_answer = outputs.get("final", "")

            yield _sse({
                "type": "step",
                "step": node_name,
                "label": step_meta["label"],
                "desc": step_meta["desc"],
                "status": "done",
                "data": step_data,
            })

        # 2.5 Phase 3 HITL: 图挂起中 → 下发中断事件 (诊断追问)
        #     astream_events 在 interrupt() 处自然结束 (图暂停, 无 fusion 输出),
        #     通过 get_state 检测挂起并提取 interrupt payload 下发给前端。
        if _has_checkpointer:
            snapshot = await graph.aget_state(langgraph_config)
            if getattr(snapshot, "next", None):
                interrupt_question = ""
                for task in (snapshot.tasks or []):
                    for intr in (getattr(task, "interrupts", None) or []):
                        v = getattr(intr, "value", None)
                        if isinstance(v, dict):
                            interrupt_question = v.get("question", "")
                        elif v:
                            interrupt_question = str(v)
                        break
                    if interrupt_question:
                        break

                yield _sse({"type": "thinking_end"})
                if interrupt_question:
                    yield _sse({
                        "type": "interrupt",
                        "question": interrupt_question,
                        "conversation_id": conversation_id,
                    })
                    # 追问持久化为 assistant 消息 (刷新后历史完整)
                    ensure_conversation(conversation_id, title=message[:20])
                    msg_id = f"msg_{conversation_id}_{int(asyncio.get_event_loop().time() * 1000)}"
                    save_message(conversation_id, f"{msg_id}_user", "user", message)
                    save_message(conversation_id, msg_id, "assistant", interrupt_question)
                    yield _sse({
                        "type": "done",
                        "conversation_id": conversation_id,
                        "message_id": msg_id,
                        "role": role_info["name"],
                        "interrupted": True,
                    })
                else:
                    yield _sse({"type": "error", "message": "生成回答失败"})
                return

        # 3. 思考结束
        yield _sse({"type": "thinking_end"})

        # 3.5 Phase 4: 引用溯源 — 检索来源下发 (前端渲染引用角标/来源卡片)
        if sources_acc:
            yield _sse({
                "type": "sources",
                "sources": sources_acc[:5],
                "conversation_id": conversation_id,
            })

        # 4. 收尾: 补发未被实时流覆盖的内容
        #    实时 token 只覆盖 LLM 原始输出; safety 合规层会在其后追加
        #    免责声明/脱敏/转人工文案, 高风险拒答则完全不走 LLM。
        #    → final_answer 以已推送内容为前缀: 只补发尾部增量 (通常极短)
        #    → 中途被改写 (脱敏/整体替换): 发 replace 事件让前端整体换内容
        if not final_answer:
            yield _sse({"type": "error", "message": "生成回答失败"})
            return

        streamed_text = "".join(streamed_parts)
        if final_answer.startswith(streamed_text):
            delta = final_answer[len(streamed_text):]
            for i in range(0, len(delta), 1):
                yield _sse({
                    "type": "token",
                    "content": delta[i:i + 1],
                    "conversation_id": conversation_id,
                })
                await asyncio.sleep(0.001)
        else:
            # 安全层改写了回答 (脱敏/转人工) — 前端整体替换
            yield _sse({
                "type": "replace",
                "content": final_answer,
                "conversation_id": conversation_id,
            })

        # 5. 持久化
        ensure_conversation(conversation_id, title=message[:20])
        msg_id = f"msg_{conversation_id}_{int(asyncio.get_event_loop().time() * 1000)}"
        save_message(conversation_id, f"{msg_id}_user", "user", message)
        save_message(conversation_id, msg_id, "assistant", final_answer)

        # 6. 完成事件
        yield _sse({
            "type": "done",
            "conversation_id": conversation_id,
            "message_id": msg_id,
            "role": role_info["name"],
        })

    except Exception as e:
        yield _sse({"type": "error", "message": str(e)})


@router.post("")
async def chat(
    body: ChatRequest,
    user: UserContext = Depends(get_current_user),
):
    """流式对话接口（SSE）- 需登录, 自动归属 user_id.

    SSE 流式响应 (EventSource / fetchStream) 客户端无法自定义 Authorization header,
    接受 ?token=<access_token> query 参数作为 fallback (与 header 等价).
    """
    message = body.message.strip()
    if not message:
        return StreamingResponse(
            _stream_error("消息不能为空"),
            media_type="text/event-stream",
        )

    conversation_id = body.conversation_id

    # 归属当前用户 (会话隔离, SPEC 1.6)
    ensure_conversation(conversation_id, user_id=user.id)

    # 敏感信息脱敏（入口处）
    message, was_masked = mask_sensitive(message)
    if was_masked:
        print("[Chat] 已脱敏用户消息中的敏感信息")

    return StreamingResponse(
        _stream_response(message, conversation_id, body.history, user=user),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _stream_error(message: str):
    """错误响应"""
    yield _sse({"type": "error", "message": message})


def _safe_json_list(s) -> list:
    """安全解析 JSON list 字符串 (read_deny_user)."""
    import json as _json
    if not s:
        return []
    try:
        v = _json.loads(s)
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []