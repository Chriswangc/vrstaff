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
  3. 去 AI 味:
     → 不再用🤖/👤 emoji，改用角色徽章（首字 + 品牌色圆角方块）
     → 流式输出保持 12 字符/块 + 10ms 间隔（节奏自然不拖沓）
================================================================
"""

import json
import asyncio
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.graph.state import create_initial_state
from app.graph.router import get_graph
from app.utils.security import mask_sensitive
from app.api.conversation import ensure_conversation, save_message


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    """对话请求"""
    message: str
    conversation_id: str = ""


# ============================================================
# 意图 → 客服角色 映射（保险垂类，口语化角色名）
# ============================================================
ROLE_MAP = {
    "product":      {"name": "保险销售", "badge": "销", "color": "#2563eb"},
    "troubleshoot": {"name": "IT支持",   "badge": "技", "color": "#059669"},
    "order":        {"name": "保单员",   "badge": "单", "color": "#d97706"},
    "policy":       {"name": "法务",     "badge": "法", "color": "#475569"},
    "claim":        {"name": "理赔员",   "badge": "赔", "color": "#0891b2"},
    "transfer":     {"name": "接线员",   "badge": "线", "color": "#dc2626"},
    "general":      {"name": "机器人",   "badge": "机", "color": "#7c3aed"},
}


# ============================================================
# Agent 节点 → 展示步骤信息 映射
# ============================================================
STEP_INFO = {
    "intent_recognition":   {"label": "意图识别", "desc": "分析您的问题类型"},
    "entity_extraction":    {"label": "信息提取", "desc": "提取关键保险实体"},
    "product_qa":           {"label": "产品查询", "desc": "检索保险产品知识库"},
    "troubleshooting":      {"label": "故障匹配", "desc": "匹配系统解决方案"},
    "order_account":        {"label": "保单查询", "desc": "查询保单服务信息"},
    "policy_compliance":    {"label": "条款解读", "desc": "检索保险条款原文"},
    "claim_agent":          {"label": "理赔处理", "desc": "匹配理赔流程与材料"},
    "safety_compliance":    {"label": "安全审核", "desc": "合规与脱敏检查"},
    "answer_fusion":        {"label": "组织回复", "desc": "整合并生成回答"},
    "general_conversation": {"label": "对话处理", "desc": "理解并生成回复"},
}


def _sse(event: dict) -> str:
    """构造一条 SSE 事件"""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _stream_response(message: str, conversation_id: str):
    """
    流式生成对话回复

    流程:
      1. 推送 thinking_start（前端展开思考面板）
      2. graph.astream 逐节点推送 step 事件
      3. 意图识别后推送 role 事件（前端切换角色）
      4. 推送 thinking_end
      5. 分段推送最终回答
      6. 持久化 + done + safety
    """
    try:
        state = create_initial_state(
            user_message=message,
            conversation_id=conversation_id,
            turn_count=1,
        )
        graph = get_graph()

        final_answer = ""
        role_info = ROLE_MAP["general"]

        # 1. 思考开始
        yield _sse({"type": "thinking_start"})

        # 2. 逐节点流式推送
        #    astream(stream_mode="updates") 在每个节点完成时 yield 该节点的状态更新
        #    格式: {"node_name": {state_update_dict}}
        async for update in graph.astream(state, stream_mode="updates"):
            for node_name, node_output in (update or {}).items():
                step_meta = STEP_INFO.get(node_name, {"label": node_name, "desc": ""})
                step_data = {}

                # 意图识别 → 推送角色
                if node_name == "intent_recognition":
                    intent = node_output.get("intent", "general")
                    role_info = ROLE_MAP.get(intent, ROLE_MAP["general"])
                    step_data = {"intent": intent}
                    yield _sse({
                        "type": "role",
                        "role": role_info["name"],
                        "badge": role_info["badge"],
                        "color": role_info["color"],
                    })

                # 实体抽取
                elif node_name == "entity_extraction":
                    entities = node_output.get("entities", [])
                    step_data = {
                        "entities": [
                            e.get("canonical", "")
                            for e in entities if e.get("linked")
                        ],
                    }

                # 检索结果
                elif "retrieval_results" in (node_output or {}):
                    retrieval = node_output.get("retrieval_results", {})
                    step_data = {
                        "has_results": retrieval.get("has_results", True),
                        "result_count": len(retrieval.get("merged", [])),
                    }

                # 安全审核
                elif node_name == "safety_compliance":
                    checks = node_output.get("safety_checks", {})
                    step_data = {
                        "disclaimer": checks.get("disclaimer_added", False),
                        "masked": checks.get("sensitive_masked", False),
                        "transfer": checks.get("should_transfer", False),
                    }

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

        # 3. 思考结束
        yield _sse({"type": "thinking_end"})

        # 4. 流式推送最终回答
        if not final_answer:
            yield _sse({"type": "error", "message": "生成回答失败"})
            return

        chunk_size = 12
        for i in range(0, len(final_answer), chunk_size):
            chunk = final_answer[i:i + chunk_size]
            yield _sse({
                "type": "token",
                "content": chunk,
                "conversation_id": conversation_id,
            })
            await asyncio.sleep(0.01)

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
async def chat(request: ChatRequest):
    """流式对话接口（SSE）"""
    message = request.message.strip()
    if not message:
        return StreamingResponse(
            _stream_error("消息不能为空"),
            media_type="text/event-stream",
        )

    conversation_id = request.conversation_id or f"conv_{id(request)}"

    # 敏感信息脱敏（入口处）
    message, was_masked = mask_sensitive(message)
    if was_masked:
        print("[Chat] 已脱敏用户消息中的敏感信息")

    return StreamingResponse(
        _stream_response(message, conversation_id),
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