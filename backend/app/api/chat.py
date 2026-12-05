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

import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agents.citation import extract_citations
from app.api.conversation import (
    chat_conversation_allowed,
    conversation_owner,
    ensure_conversation,
    persist_turn,
    set_pending_interrupt,
)
from app.api.deps import UserContext, get_current_user
from app.api.migration import SliceChatIdentityRoute
from app.domain.loader import get_profile
from app.kernel.state import create_kernel_state
from app.retrieval.context_index import numbered_entries
from app.utils.security import mask_sensitive

# ⭐ 切片 1 的**请求体身份闸门**（决策 71）：带 `employee_id`（员工对话，
#   切片 2 回来）或 `task_id`（任务身份对话，切片 3 回来）的对话一律 503。
#   ⚠️ 闸门是**路由类**而不是端点体里的 if —— 闸门必须**先于鉴权**
#     且**随 router 走**（最小测试应用里也生效）。
router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    route_class=SliceChatIdentityRoute,
)


class ChatRequest(BaseModel):
    """对话请求"""
    message: str
    # 兼容前端传 null（新会话场景），为空时后端自动生成
    conversation_id: str | None = None
    # 多轮对话记忆：最近 N 条历史消息（user/assistant 交替）
    # 由前端从当前会话累积的 messages 提取，每次请求作为上下文传入
    history: list[dict] = []
    # ⭐ 数字员工任务派单 (P0 §2.5 人工派单): 带 task_id 时本轮对话以
    #   **任务身份**进图 —— thread_id=task_id(checkpoint 任务谱系),
    #   state 带 task_id/status, 意图路由走 employee_dispatch 员工分支。
    #   为空 = 普通对话, 行为一字不变。
    task_id: str | None = None
    # ⭐ 受理员工 (员工工作台入口): 用户正对着哪位员工说话。
    #   与 task_id **正交** —— 带着它不代表这是一个任务, 只代表这一轮
    #   应该由该岗位身份作答。空 = 走通用 Q&A 路径, 行为一字不变。
    #
    #   此前没有这个字段, 于是员工工作台里的 <ChatWindow/> 与员工完全脱钩:
    #   用户点开财务专员对话框问"你能干什么", 拿回的是通用知识助手的自述。
    #   前端 EmployeeWorkspace 必须带上它, 否则员工身份在 HTTP 边界就丢了。
    employee_id: str | None = None


# ============================================================
# ⭐ 以下 4 张表全部由 DomainProfile 派生（app/domain/）
# ============================================================
# 此前它们是 4 份独立硬编码，且已与 safety.py / fusion.py / frontend 漂移。
# 现在 profile 是唯一真相源: 换领域只需换一个 profile, 本文件不动。
#
# ⚠️ 下游契约不能变: 前端 ThinkingProcess / TraceRail 按这些 key 取值,
#   test_sse_thinking_detail.py 也按 _AGENT_LABELS 的键逐个断言。
#   所以这里是"从 profile 重建同样的表", 不是"改成新结构"。

_DOMAIN = get_profile()

# ============================================================
# 意图 → 客服角色 映射（企业内部知识库，6 角色）
# ============================================================
ROLE_MAP = {
    spec.id: {
        "name": spec.role.name,
        "badge": spec.role.badge,
        "color": spec.role.color,
    }
    for spec in _DOMAIN.intents
}


# ============================================================
# Agent 节点 → 展示步骤信息 映射
# ============================================================
# ⚠️ 业务节点的步骤文案来自各 RoleSpec, 内核节点的来自 profile.steps
STEP_INFO: dict[str, dict[str, str]] = {
    node: {"label": label, "desc": desc}
    for node, (label, desc) in _DOMAIN.steps.items()
}
for _spec in _DOMAIN.intents:
    if _spec.node and _spec.role.step_label:
        STEP_INFO.setdefault(
            _spec.node,
            {"label": _spec.role.step_label, "desc": _spec.role.step_desc},
        )

# ── 数字员工节点 ─────────────────────────────────────────────────────
# ⭐ 员工节点**必须**进这张表: 真图路径(astream_events)的 reasoning/step
#   闸门就是 `node in STEP_INFO` —— 员工分支此前不在表里, 于是工作台对话
#   整条链一个 step 事件都不发, 思考面板只剩"意图识别/安全审核/组织回复"
#   三步, _build_step_payload 里现成的员工身份字段与 _stream_response 的
#   employee/role 事件(受理人条/链路带切员工名)全部断供成死代码。
#   派生追加让新增员工自动进面板, 与 profile 表同一待遇。
#   注册表不可用时降级为空: 最坏结果是面板少几步, 不该让对话起不来
#   (与 _employee_stream_nodes 同一哲学)。
try:
    from app.domain.employees import load_employees as _load_employees_step_info

    for _emp_spec in _load_employees_step_info().values():
        if _emp_spec.node:
            STEP_INFO.setdefault(
                _emp_spec.node,
                {
                    "label": _emp_spec.display_name,
                    "desc": _emp_spec.title or "数字员工受理中",
                },
            )
    STEP_INFO.setdefault(
        "employee_dispatch",
        {"label": "员工派单", "desc": "把您的问题分配给合适的数字员工"},
    )
    STEP_INFO.setdefault(
        "handoff",
        {"label": "员工转交", "desc": "转交给更合适的岗位"},
    )
except Exception:  # noqa: BLE001 - 员工注册表不可用不该让对话模块挂掉
    logging.getLogger(__name__).warning(
        "[Chat] 员工注册表不可用, 思考面板将不展示员工派单/受理/转交步骤"
    )

# a2a 调度: 节点名 → 展示用 Agent 名 (思考面板里显示"谁把活派给了谁")
_AGENT_LABELS = {
    spec.node: spec.role.agent_label
    for spec in _DOMAIN.intents
    if spec.node and spec.role.agent_label
}
_AGENT_LABELS.update({
    # ⭐ 2026-10-26: supervisor 是「主管」, 直答就是主管综合作答 ——
    #   此前叫"调度器直答", 用户不知道那是谁在说话。
    "direct": "主管直答",
    "safety_compliance": "安全合规",
    "answer_fusion": "组织回复",
})

# 产生"最终答案"的节点 (Phase 1 真流式): 只有这些节点内的 LLM token
# 会实时推给前端。intent/entity 的 LLM 调用 (分类/抽取, 输出是元数据
# 而非回答) 被排除, 避免意图 JSON 混进回答区。
#
# ⚠️ 本常量必须**严格等于** profile 的 answer_stream_nodes。
#   tests/test_domain_profile.py::test_chat_derives_its_tables_from_profile
#   守着这一条, 证明 chat.py 不维护 profile 的副本。员工节点**不**加进来 ——
#   它们属于另一套注册表(domain.employees), 加进来会破坏这条守卫。
#   流式判定用下面的 _STREAMING_NODES(并集), 见其注释。
ANSWER_STREAM_NODES = set(_DOMAIN.answer_stream_nodes)


def _employee_stream_nodes() -> set[str]:
    """已注册员工对应的图节点名集合。

    员工注册失败时返回空集而不是抛 —— 流式白名单缺几个员工节点,
    最坏结果是那几条回答退回兜底 delta 路径, 不该让整个对话 500。
    """
    try:
        from app.domain.employees import load_employees

        return {s.node for s in load_employees().values() if s.node}
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "[Chat] 员工注册表不可用, 员工回答将退回非流式补发路径"
        )
        return set()


#: 实际用于 token 闸门判定的集合 = 业务 Agent ∪ 员工节点。
#:
#: ⭐ 员工节点此前**不在**流式白名单里, 于是员工回答只能靠兜底的 delta
#:   路径补发 —— "员工在打字"这件事在前端看不出来, 用户分不清是在生成
#:   还是在等。合并到判定集合即可让员工与普通 Agent 同等对待, 且新增员工
#:   自动生效, 不用改这里。
#:   ⚠️ 合并发生在**运行时**而不是写进 profile: profile 那个元组有一条
#:      硬不变量(见上)。该不变量由
#:      tests/test_agent_output_keys.py::TestStreamNodesMatchOutputKeys
#:      强制(严格相等于 supervisor._AGENT_CLASS_BY_NODE)。
#:
#: ⚠️ 为什么是**函数**而不是模块级常量: 模块级只算一次, 若 import 期
#:   员工注册表不可用(磁盘/配置问题), 之后整个进程生命周期的员工回答都
#:   静默退回非流式 —— 只留一条 warning, 不自愈。每轮请求算一次才与
#:   "新增员工自动生效"这句话相符。
_STREAMING_CACHE: set[str] = set()


def _reset_streaming_nodes_cache() -> None:
    """清掉流式门控缓存。

    ⚠️ 存在的理由: 缓存是**进程级**的, 被第一个调用者预热后, 后续任何测试
    再去 monkeypatch 员工注册表都影响不了它 —— 于是"惰性求值"这个性质
    无法被验证, 顺序还会让结果随执行次序漂移。测试通过它复位。
    """
    global _STREAMING_CACHE
    _STREAMING_CACHE = set()


def _streaming_nodes() -> set[str]:
    """本次运行该放行 token 的节点集合(结果缓存到进程级, 首次失败不缓存)。"""
    global _STREAMING_CACHE
    if not _STREAMING_CACHE:
        merged = ANSWER_STREAM_NODES | _employee_stream_nodes()
        if merged != ANSWER_STREAM_NODES:
            _STREAMING_CACHE = merged
    return _STREAMING_CACHE or (ANSWER_STREAM_NODES | _employee_stream_nodes())


async def _stream_with_actions(
    message: str,
    conversation_id: str,
    history: list[dict] | None = None,
    *,
    user: UserContext | None = None,  # 体内各用点已带 if user 防御 (None = 匿名态)
    task_id: str = "",
    employee_id: str = "",
    e2e_retrieval_evidence: str = "",
    task_status: str = "",
):
    """在流的全生命周期内挂上 ActionBus 的动作事件 sink。

    ⭐ 为什么 sink 的生命周期归**端点**而不是 _stream_response:
       sink 是 contextvar, 而 _stream_response 是一个 async generator ——
       在 generator 内部 set/reset contextvar 会在生成器被提前关闭
       (客户端断连) 时漏掉 reset, 于是这条请求的 sink 泄漏到同进程的后续
       请求上, 把 A 用户的动作事件推给 B 用户。端点用 try/finally 兜住,
       断连(GeneratorExit)也一定复位。
    """
    from app.actions.bus import action_sink

    queue: list[dict] = []
    # ⭐ 用 bus 的**公开** context manager, 不去碰它的私有 _SINK。
    #   契约(token 记账 / 异常不复位)只该由 action_sink 一处维护。
    with action_sink(queue.append):
        async for chunk in _stream_response(
            message, conversation_id, history, user=user, task_id=task_id,
            employee_id=employee_id, action_queue=queue,
            e2e_retrieval_evidence=e2e_retrieval_evidence,
            task_status=task_status,
        ):
            yield chunk


def _sse(event: dict) -> str:
    """构造一条 SSE 事件"""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


#: args_preview 的最大长度。动作参数可能很长(整份工单内容), 整包下发会
#: 把 SSE 流撑爆, 而前端只需要一个"大概在动什么"的提示。
_ARGS_PREVIEW_MAX = 160

#: 这些风险档只发"正在调用"指示器, 不发完整 action 事件。
#: ⭐ 理由: READ 通常占绝大多数动作, 逐条推会把真正需要人介入的
#:   EXTERNAL/DESTRUCTIVE 淹没在噪音里 —— 用户在意的从来不是"又查了一次"。
_RISK_SILENT = frozenset({"READ"})


def _args_preview(args: object) -> str:
    """把动作参数压成一行可展示的摘要(截断 + 脱敏)。

    ⚠️ 脱敏不是可选项: args 里可能含手机号/身份证/银行卡/邮箱。动作账本是
    审计面, 但 SSE 是**推给浏览器的**, 未经脱敏就等于把 PII 写进前端日志。
    """
    try:
        text = json.dumps(args, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(args)
    masked, _ = mask_sensitive(text)
    if len(masked) <= _ARGS_PREVIEW_MAX:
        return masked
    return masked[:_ARGS_PREVIEW_MAX] + "…"


def _action_sse_events(ev: dict, conversation_id: str, task_id: str) -> list[dict]:
    """把一条总线事件翻译成 0~2 条 SSE 事件。

    映射规则(与前端 store 一一对应):
      READ                          → tool_call        (仅指示器, 无 args)
      WRITE/EXTERNAL/DESTRUCTIVE    → action           (完整载荷)
      status == PENDING_APPROVAL    → 追加 approval_required

    ⚠️ 为什么 READ 不发完整事件: 见 _RISK_SILENT 的注释。
    ⚠️ 审批事件是**在流内**推的: 动作停在 PENDING_APPROVAL 时这条流随即
       结束, 所以"你批了"永远送不回来 —— 结果由前端轮询 /api/approvals
       与 /api/tasks 感知。这不是缺陷, 是 SSE 生命周期的固有边界。
    """
    out: list[dict] = []
    risk = ev.get("risk_level") or "DESTRUCTIVE"
    base = {"task_id": task_id or None, "conversation_id": conversation_id}

    if risk in _RISK_SILENT:
        out.append({
            **base,
            "type": "tool_call",
            "tool_name": ev.get("tool_name", ""),
            "server_id": ev.get("server_id", ""),
        })
    else:
        out.append({
            **base,
            "type": "action",
            "action_id": ev.get("action_id"),
            "step_index": ev.get("step_index", 0),
            "tool_name": ev.get("tool_name", ""),
            "server_id": ev.get("server_id", ""),
            "risk_level": risk,
            "status": ev.get("status", ""),
            "idempotency_key": ev.get("idempotency_key", ""),
            "args_preview": _args_preview(ev.get("args")),
        })

    if ev.get("status") == "PENDING_APPROVAL":
        out.append({
            **base,
            "type": "approval_required",
            "action_id": ev.get("action_id"),
            # ⭐ approval_id / expires_at 来自总线的建单返回值。没有它们,
            #   前端既跳不到具体那张审批单, 也不知道"这道审批会过期"。
            "approval_id": ev.get("approval_id"),
            "expires_at": ev.get("approval_expires_at", ""),
            "tool_name": ev.get("tool_name", ""),
            "risk_level": risk,
            "requested_by": ev.get("requested_by", ""),
        })
    return out


def chunk_text(text: str, size: int = 12) -> list[str]:
    """
    把文本切成 ≤size 的块 (尾部增量补发用)

    为什么不是逐字符: safety 追加免责声明/转交文案后的 delta 可达上百字符,
    逐字符 yield = 上百次事件循环往返 + sleep。12 字符分块在保持打字机观感
    的同时把往返次数降一个数量级。空文本返回 [] (一次事件都不发)。
    """
    if not text:
        return []
    return [text[i:i + size] for i in range(0, len(text), size)]


def _employee_busy(employee_id: str) -> str:
    """该员工此刻是 busy 还是 idle。与 GET /api/employees 同源。

    ⚠️ 复用 repo 的聚合而不是在这里重写一遍判据: 名册与对话流显示的
       "忙碌"若用两套规则, 同一时刻一个说忙一个说闲, 用户会当成 bug。
    查不到就按 idle —— 展示字段, 宽松方向安全。
    """
    try:
        from app.tasks.repo import employee_active_count

        return "busy" if employee_active_count(employee_id) else "idle"
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "[Chat] 员工忙闲查询失败, 按 idle 渲染"
        )
        return "idle"


def _build_step_payload(node_name: str, node_output: dict) -> dict:
    """
    由节点输出构造 step 事件 data (意图/a2a/检索/安全/判定 各有专属字段)

    astream(stream_mode="updates") 与 astream_events 的 on_chain_end
    输出形状一致 (节点返回的部分 state 更新), 此函数是两条路径共用的
    唯一构造点。

    ⭐ 这里的每个分支都对应"思考面板"要展示的一层信息:
      意图识别 → 判定来源 + 置信度 + 完整概率分布
      a2a 调度 → 从哪个 agent 派到哪个 agent、派单依据、判定式工具建议
      检索     → 门控统计 (多少段被证据/冲突/丢弃)
      安全     → 4 条规则命中 + 判定护栏的各 hazard 概率
    """
    out = node_output or {}
    step_data: dict = {}

    # ── 员工节点 (派单 / 受理 / 转交) ─────────────────────────────────
    # 三类节点的共同点: 思考面板要显示的都是**名册里的这位员工**;
    # kind 字段区分形态, 前端据此渲染转交动画(DispatchStrip)还是受理卡。
    #
    # ⭐ 身份从哪来:
    #   - 受理节点 (`{employee_id}_employee`): 从**节点名**反推, 不读
    #     state["current_employee"] —— _build_step_payload 的入参只有
    #     (node_name, node_output) 拿不到完整 state, 而节点名是内核命名
    #     规则 (supervisor.EMPLOYEE_NODES 派生), 是最稳的一条。
    #   - 派单/转交节点: current_employee 就是节点算出来的受理人
    #     (EmployeeDispatchAgent 派中的人 / HandoffAgent 改派后的人;
    #      handoff 被拒时它原样回写 → 前端显示"仍由原员工处理")。
    #
    #   修掉的老问题: 此前这里**没有任何**员工分支, 于是员工节点的 step 事件
    #   是 data={} + label="hr_assistant_employee" —— 前端把内部节点名
    #   直接当人名显示给用户。
    _EMP_NODE_KINDS = {"employee_dispatch": "dispatch", "handoff": "handoff"}
    _emp_kind = _EMP_NODE_KINDS.get(node_name) or (
        "employee" if node_name.endswith("_employee") else ""
    )
    if _emp_kind:
        if _emp_kind == "employee":
            _emp_id = node_name[: -len("_employee")]
        else:
            _emp_id = str(out.get("current_employee") or "")
        try:
            from app.domain.employees import load_employees

            spec = load_employees().get(_emp_id)
        except Exception:  # noqa: BLE001 - 员工表不可用不该让整条流断掉
            spec = None
        if spec is not None:
            step_data = {
                "kind": _emp_kind,
                "employee_id": spec.employee_id,
                "display_name": spec.display_name,
                "title": spec.title,
                "avatar": spec.avatar or spec.employee_id,
                "description": spec.description,
                "handoff_targets": list(spec.handoff_targets),
                # 规格 §4.5 要求带 status。忙闲是推导出来的(存在非终态任务),
                # 与 GET /api/employees 用**同一个**判据, 不另写一份。
                "status": _employee_busy(spec.employee_id),
            }
            # 转交被拒: HandoffAgent 原样回写 current_employee 并带原因,
            # 前端据此显示"转交未成, 仍由 X 处理"而不是凭空消失的转交。
            _rejected = str(out.get("handoff_rejected_reason") or "")
            if _rejected:
                step_data["handoff_rejected_reason"] = _rejected

    if node_name == "intent_recognition":
        intent_id = out.get("intent", "general")
        step_data = {
            "intent": intent_id,
            # ⭐ 意图的中文名与色系由**后端下发**: 前端此前有两份 INTENT_LABEL,
            #   而它们对 troubleshoot 给出不同中文（"排障" vs "故障排查"）——
            #   同一屏上两个面板对同一个意图显示不同名字, 用户以为系统不一致。
            #   前端只保留兜底, 不再作为真相源。
            "intent_label": (ROLE_MAP.get(intent_id) or {}).get("name", intent_id),
            "intent_badge": (ROLE_MAP.get(intent_id) or {}).get("badge", ""),
            "intent_color": (ROLE_MAP.get(intent_id) or {}).get("color", ""),
            # ⭐ 意图来源: 判定模型接管 还是 回落到 DeepSeek。
            #   这是整条链路最关键的一个可观测点 —— 判定层是"增强"不是"依赖"
            "source": out.get("intent_source", "deepseek"),
            "confidence": out.get("intent_confidence", 0.0),
            "probabilities": out.get("intent_probabilities", {}) or {},
        }

    elif node_name == "entity_extraction":
        # `(out.get(...) or [])`: 键存在但值为 None 时 get 的默认值不生效,
        # 下面 for 迭代 None 直接 TypeError
        entities = out.get("entities") or []
        step_data = {
            "entities": [
                (e or {}).get("canonical", "")
                for e in entities
                if (e or {}).get("linked")
            ],
        }

    elif node_name == "supervisor":
        # ⭐ a2a: 这次调度是"谁 → 谁、依据是什么"
        #   ⭐ 2026-10-26: from 亮明「主管」身份 —— 此前叫"智能调度",
        #     用户不知道这个步骤背后是谁在派单/咨询。
        decision = out.get("supervisor_decision", "")
        step_data = {
            "decision": decision,
            "from_agent": "主管",
            "to_agent": _AGENT_LABELS.get(decision, decision or "未决定"),
            "kind": "a2a",
            # 判定式工具调度的建议 (JUDGMENT_TOOL_DISPATCH_ENABLED 开启时才有)
            "tool_suggestion": out.get("judgment_tool_suggestion", {}) or {},
        }

    elif "retrieval_results" in out:
        # ⚠️ `(out.get(...) or {})` 同上: 键存在但值为 None 时 get 的默认值失效。
        #   注意 out["retrieval_results"] 可能是 None (节点声明了但没填),
        #   此时仍要正常产出统计字段, 不能让面板上"检索结果"整段消失。
        retrieval = out.get("retrieval_results") or {}
        gate = retrieval.get("judgment_gate_stats") or {}
        step_data = {
            "has_results": retrieval.get("has_results", True),
            "result_count": len(retrieval.get("merged") or []),
            "weknora_count": len(retrieval.get("weknora_results") or []),
        }
        # ⭐ RAG 段落门控统计: 多少段进了证据块/冲突块/被丢弃
        if gate:
            step_data["judgment_gate"] = gate

    elif node_name == "safety_compliance":
        # safety 是红线, 这里的取值失败会让安全判定在面板上直接不可见,
        # 所以同样要防 None (键存在但值为 None 时 get 的默认值不生效)
        checks = out.get("safety_checks") or {}
        step_data = {
            "disclaimer": checks.get("disclaimer_added", False),
            "masked": checks.get("sensitive_masked", False),
            "transfer": checks.get("should_transfer", False),
        }
        # ⭐ 受理组与触发原因随 step 一起下发: _stream_response 靠它们组装
        #   transfer 事件, 不必再在这里维护第二张映射表 (见 TRANSFER_HANDOFF 注释)
        _target = checks.get("transfer_target")
        if _target:
            step_data["transfer_target"] = _target
        _reason = checks.get("transfer_reason")
        if _reason:
            step_data["transfer_reason"] = _reason
        # ⭐ 判定护栏 (只观测不阻断, 见 agents/safety.py)
        gr = checks.get("judgment_guardrail")
        if gr:
            step_data["guardrail"] = gr

    return step_data


# ============================================================
# 转人工 (transfer) 下发
# ============================================================
# ⭐ 为什么要独立事件, 而不是只靠 role:
#   safety 触发的转人工 (高风险拒答 / 连续未解决) 与 intent=transfer 是**两回事**:
#     · intent=transfer  → 用户主动要求人工, role 已经是"接线员"
#     · safety 触发       → intent 仍是 knowledge/business, role 显示"知识管家",
#                          但答案其实已经是"已为您转交给…"
#   只靠 role 会出现"角色显示知识管家、正文却说转交给知识管家"的错位,
#   而且前端无从知道该播转交动画。
#
# ⚠️⚠️ 受理组名**只有一个真相源**: agents/safety.py 的 TRANSFER_HANDOFF。
#   此前这里另存了一张 TRANSFER_HANDOFF_TO 表, 与 safety 的那张漂移 ——
#   正文明明写"已为您转交【IT 服务台（知识与权限支持）】", 卡片却显示"IT 服务台",
#   用户看到两个不同的受理组, 而给任一张表加 intent 都会让另一张静默过期。
#   现在 safety 已经把解析结果写进 safety_checks["transfer_target"],
#   下游只读它 —— 加 intent 只改一处。
def _transfer_payload(
    intent: str,
    reason: str = "",
    target: str | None = None,
    *,
    group_id: str = "",
) -> dict:
    """
    构造 transfer 事件负载 (前端据此渲染转交动画 + 角色切换)

    target: safety 层已解析的受理组; 缺省时回落到本模块的兜底映射,
    供"还没跑到 safety"的用户主动转人工路径使用。

    ⭐ `group_id`: **内核路径**用它 —— 内核的 `transfer_to_human` 工具选的是
      **包里的受理组 id**（`pack.safety.transfer.groups`），而旧路径按
      **intent** 映射（`TRANSFER_HANDOFF[intent]`）。
      ⇒ 两个口径不能混用，但**载荷只能有一个生产点**
      （守卫 `tests/test_promise_honesty.py`：chat.py 里的 transfer 事件
      字段只允许出现一次 ⇒ 否则某条路径会漏字段，
      界面在某些路径上又变回写死时限）。
      ⚠️ 本函数的文档字符串里也**不能**出现那个字面量 ——
        守卫是**正则扫源码**，文档里写一遍就被算成第二个生产点。
    """
    key = intent or "general"
    if not target and group_id:
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
        groups = {g.id: g for g in pack.safety.transfer.groups}
        group = groups.get(group_id)
        target = group.name if group else group_id
    if not target:
        from app.agents.safety import TRANSFER_HANDOFF

        target = TRANSFER_HANDOFF.get(key, TRANSFER_HANDOFF["general"])
    return {
        "type": "transfer",
        "to_agent": target,
        "from_role": ROLE_MAP.get(key, ROLE_MAP["general"])["name"],
        "reason": reason,
        # ⭐ 热线/工时来自 profile —— 此前这里是第 2 份副本
        #   (本函数上方的注释自己就承认是双源), 与 safety/fusion/frontend
        #   共 4 份, 且已经漂移。改热线只改 profile 一个地方。
        "hotline": _DOMAIN.transfer.hotline,
        "hours": _DOMAIN.transfer.hours,
        # ⭐ 响应时限也来自 profile (2026-10-30 批次 8-P):
        #   前端转人工卡片此前**另写了一份**("紧急故障 15 分钟内响应")
        #   ⇒ 同一句承诺两个副本, 改 profile 只会改到一半。
        #   ⇒ 现在由后端单点下发, 前端只读 —— 界面不许许诺 profile 没承诺的东西。
        "sla_text": _DOMAIN.transfer.sla_text,
    }



async def _get_graph_for_stream():
    """获取流式用图 (模块级 seam — 测试 patch 点)

    ⭐ 切片 1：**对话路径改指单 agent 内核**（`app/kernel/`）。
      旧编排（`app/graph/`）在 1.8 随「停用 + 清理」一并删除。

    生产入口一律 `await get_kernel_graph_async()`（带 AsyncSqliteSaver
    checkpointer，thread_id=conversation_id）；fake router（测试注入的 stub）
    自动回退到同步版。
    """
    from app.kernel import router as kernel_router

    if hasattr(kernel_router, "get_kernel_graph_async"):
        return await kernel_router.get_kernel_graph_async()
    return kernel_router.get_kernel_graph()


#: 内核节点 → 展示信息（**唯一**的步骤文案来源）
#:
#: ⭐ 规约决策 10：意图与角色不再是概念 ⇒ 不再有「识别意图 / 抽取实体 /
#:   知识管家 / IT 工程师」这类**角色步骤**。界面上只剩**工具时间线**
#:   （`step` 事件，载荷 `{stage,name,detail,ms}`，见规约决策 11）。
#:
#: ⚠️ 这三个标签只描述「内核在做什么」，与领域无关 ⇒ 领域包不需要改这里。
KERNEL_NODE_INFO: dict[str, dict[str, str]] = {
    "agent": {"label": "理解与作答", "desc": "读取资料并组织答案"},
    "tools": {"label": "调用工具", "desc": "检索知识库与图谱"},
    "safety": {"label": "合规检查", "desc": "补齐声明与脱敏"},
}

#: 内核路径下对外显示的「谁在说话」。
#:
#: ⭐ 规约决策 10：意图与角色不再是概念 ⇒ 不再按 intent 切角色条。
#:   这个常量只是让 `done` / `interrupt` 事件仍带一个**稳定**的角色字段
#:   （前端链路带要读它），不是「角色机制」的残留。
KERNEL_ROLE_NAME = "小助手"


def _node_output(event: dict) -> dict:
    """
    从 on_chain_end 事件里取出**节点自身的返回值**。

    ⚠️ 这里踩过两次坑, 结论是"必须实测, 不能照着文档想":
      1. `event["output"]` 实测**恒为 None** (不是包装了一层, 是压根没值)
      2. 真正的节点返回值在 `event["data"]["output"]`
      3. 而且**每个节点会触发 3 次 on_chain_end**, 同名 `langgraph_node`:
           #1 data.output 是结构化对象 (如 IntentResult) —— LLM 层
           #2 data.output 是 str                        —— 链层
           #3 data.output 才是 dict                     —— **节点返回值**
      所以不能只取第一个, 也不能"取到就 return", 必须**只认 dict**,
      非 dict 的层直接跳过, 留给下一个 on_chain_end。

    症状极具迷惑性: **答案本身是对的**(图按真实意图跑完了), 但
    `_build_step_payload` 里 `out.get("intent")` 取不到 → SSE 推
    `intent: "general"` / `confidence: 0.0`, 前端思考面板显示"闲聊"。
    看起来像意图识别坏了, 实际只是事件取值错了 —— 排障会被带偏到 LLM/prompt。
    """
    data = event.get("data") or {}
    inner = data.get("output") if isinstance(data, dict) else None
    if isinstance(inner, dict) and inner:
        return inner
    # 兜底: 少数版本/替身可能把返回值放在顶层
    top = event.get("output")
    if isinstance(top, dict) and top:
        return top
    return {}


async def _iter_graph_events(graph, state, config: dict | None = None):
    """
    统一的图事件迭代器（**内核图**）

    产出四类事件：

    | 形态 | 含义 |
    |---|---|
    | `("token", node, text)` | 答案正文增量（来自 LLM 自身的 streaming） |
    | `("reasoning", node, {"label","desc"})` | 「正在思考」的单行指示 |
    | `("step", node, {"stage","name","detail","ms"})` | **工具活动**（规约决策 11 的载荷） |
    | `("final", node, {"messages","citations","safety_checks"})` | 合规层之后的最终答案 |

    ⚠️ **token 的两个坑**（实测踩出来的，写在这里免得又被改回去）：

      1. ⭐ **工具步的正文不能流给用户**：内核的 agent 节点会调模型**两次**
         （先要工具、再收尾作答）⇒ 同一条消息流里混着「工具步的思考文字」
         与「最终答案」。前者流出去的症状是"用户先看到一段半截的思考，
         再看到答案"。
         ⇒ 做法：按**消息 id** 缓冲正文，等 `on_chat_model_end` 拿到这条
           消息的完整形态再决定 —— 带 `tool_calls` 的**丢弃**，不带
           的**按原分片逐条吐出**（分片粒度保留 ⇒ 前端仍拿到多个 token 事件）。

      2. `event["output"]` 实测恒为 None，真正的节点返回值在
         `event["data"]["output"]`，而且每个节点会触发 3 次 `on_chain_end`
         （LLM 层 / 链层 / 节点层）⇒ **只认 dict**。

    config: LangGraph 运行配置（thread_id=conversation_id 驱动 checkpointer
    的会话状态隔离）
    """
    from langgraph.graph.state import CompiledStateGraph

    def _tool_steps(node_name: str, out: dict, sent: int):
        """把节点输出里的工具活动（累计列表）转成**增量**的 step 事件。"""
        items = list(out.get("tool_events") or [])
        for item in items[sent:]:
            yield (
                "step",
                node_name,
                {
                    "stage": item.get("stage", "tool_call"),
                    "name": item.get("name", ""),
                    "detail": item.get("detail", ""),
                    "ms": item.get("ms", 0),
                },
            )
        return len(items)

    if isinstance(graph, CompiledStateGraph):
        started_nodes: set[str] = set()
        # 已发出的工具活动条数（step 事件按**增量**发，不重发）
        sent_tool_events = 0
        # 消息 id → 该消息已缓冲的正文分片
        pending_text: dict[str, list[str]] = {}
        # 消息 id → 是否见过 tool_call 分片
        pending_toolish: set[str] = set()

        async for event in graph.astream_events(state, version="v2", config=config or {}):  # type: ignore[call-overload]
            etype = event.get("event", "")
            meta = event.get("metadata") or {}
            node = meta.get("langgraph_node", "")

            # 节点一开始跑就推"正在思考"，前端只保留最新一条
            if etype == "on_chain_start" and node in KERNEL_NODE_INFO and node not in started_nodes:
                started_nodes.add(node)
                yield ("reasoning", node, KERNEL_NODE_INFO[node])

            if etype == "on_chat_model_stream" and node == "agent":
                chunk = (event.get("data") or {}).get("chunk")
                content = getattr(chunk, "content", "") or ""
                if not isinstance(content, str):
                    content = str(content)
                mid = getattr(chunk, "id", None) or "__anon_agent__"
                if getattr(chunk, "tool_call_chunks", None):
                    pending_toolish.add(mid)
                    continue
                if content:
                    pending_text.setdefault(mid, []).append(content)

            elif etype == "on_chat_model_end" and node == "agent":
                # ⭐ 这一步决定「工具步的正文要不要流给用户」
                out = (event.get("data") or {}).get("output")
                msg = out[0] if isinstance(out, (list, tuple)) and out else out
                mid = getattr(msg, "id", None) or "__anon_agent__"
                has_tool_calls = bool(getattr(msg, "tool_calls", None))
                if has_tool_calls or mid in pending_toolish:
                    pending_text.pop(mid, None)
                else:
                    for piece in pending_text.pop(mid, []):
                        yield ("token", node, piece)
                pending_toolish.discard(mid)

            elif etype == "on_chain_end" and event.get("name") == node:
                out = _node_output(event)
                if not out:
                    continue
                if node == "tools":
                    for event_tuple in _tool_steps(node, out, sent_tool_events):
                        yield event_tuple
                    sent_tool_events = len(list(out.get("tool_events") or []))
                # ⭐ 每个节点的返回值都发一份 "state"（检索结果 / 合规结果 / 答案）
                yield ("state", node, out)
    else:
        # 回退路径：只实现 astream 的 fake graph（测试替身）
        async for update in graph.astream(state, stream_mode="updates"):
            for node_name, node_output in (update or {}).items():
                if node_name in KERNEL_NODE_INFO:
                    yield ("reasoning", node_name, KERNEL_NODE_INFO[node_name])
                out = node_output or {}
                if node_name == "tools":
                    for event_tuple in _tool_steps(node_name, out, 0):
                        yield event_tuple
                yield ("state", node_name, out)


async def _resolve_permitted_doc_ids(user: UserContext | None) -> list[str]:
    """
    计算本轮请求的 permitted_doc_ids（⭐ SPEC 2.3 — 检索阶段鉴权）。

    ⭐ 从 `_stream_response` 里抽出来的原因（2026-10-17）：
      原来这段是 `_stream_response` 内部的**嵌套函数 + 闭包**，有三个问题：
        1. `_stream_response` 因此膨胀到 500+ 行，权限降级路径淹没在流式逻辑里；
        2. 降级分支（except → public_only）**无法直接单测** ——
           只能靠让 `list_documents` 真的抛异常才能走到；
        3. 它是**纯值计算**（输入 user，输出 doc_id 列表），没有任何
           流式副作用 —— 却和 500 行 SSE 事件逻辑绑死在同一个函数里。

    ⚠️ 降级方向不变：计算失败 → 保守收窄到**仅公开已发布**文档。
    失败是必须降级的（否则整个对话不可用），但必须**可观测**（见下面 logger）。

    返回空列表的语义（AGENTS.md §8.1）：`[] = 谁都看不到`，不是"不过滤"。
    所以这个函数**永不返回 None** —— None 在下游会被解读成"关闭权限下推"，
    是本项目踩过的最危险的方向（零权限用户反而拿到全量语料）。
    """
    if user is None:
        return []

    try:
        from app.ingestion.ingest import list_documents as _list_docs
        from app.permissions.retrieval_filter import compute_permitted_doc_ids
        from app.permissions.row_adapter import to_checkable_doc
        from app.permissions.user_dict import user_dict_for_permissions

        def _compute_permitted() -> list[str]:
            # ⭐ 同步 SQLite 全表扫描必须挪出事件循环 (asyncio.to_thread):
            #   本块发生在第一个 SSE 事件之前, 直接计入首字节延迟;
            #   且阻塞事件循环会拖慢同一进程内其他并发用户的流。
            all_docs = _list_docs()
            # 投影由 permissions.row_adapter 独占(ADR-0003): doc_status→status
            # 的重命名曾在 5 处逐字手写, 漏改任一处的后果是"草稿静默变可见"。
            docs_for_perm = [
                to_checkable_doc(d, context="api/chat.py:permitted_doc_ids")
                for d in all_docs
            ]
            user_dict = user_dict_for_permissions(user)
            return compute_permitted_doc_ids(docs_for_perm, user_dict)

        return await asyncio.to_thread(_compute_permitted)
    except Exception as e:
        # ⚠️ 走 logger 不走 print(约定 #14): print 不受日志级别控制、不被任何
        #   采集器收到。这条是**权限计算失败**的降级分支 —— 降级本身是对的
        #   (保守收窄到公开级), 但如果它用 print 报障, 那么"权限层挂了、
        #   所有人退化成只看公开文档"这件事在日志里就是隐形的, 表现为
        #   "检索好像变差了"而非"权限计算失败", 排障方向会被带偏。
        logging.getLogger(__name__).error(
            "[Chat] 计算 permitted_doc_ids 失败, 降级为仅公开文档: %s: %s",
            type(e).__name__, e,
        )

        # ⭐ 兜底口径只有一份 (retrieval_filter.public_fallback_doc_ids): 站在权限最少的
        #   读者视角过**同一条**校验链。此前这里内联的兜底只看密级与状态, 不看
        #   is_public / read_deny_user, 字段缺失还默认公开 —— 降级反而放宽了。
        #   (2026-12-05 评审修复, P1; 与 tasks/runner.py 的兜底同源。)
        from app.ingestion.ingest import list_documents as _list_docs
        from app.permissions.retrieval_filter import public_fallback_doc_ids

        return await asyncio.to_thread(public_fallback_doc_ids, _list_docs())


def _authorize_task_chat(task_id: str, user: UserContext | None) -> str:
    """带 task_id 的对话在 HTTP 入口必须过的校验; 返回任务**在库里**的真实状态。

    ⭐⭐ 为什么要有一道校验 (2026-12-05 评审修复, P0):
      此前 ``body.task_id`` 原样进图 —— 不查任务在不在、是谁的, 调用者有没有
      执行权; state.status 仅凭「带了 task_id」就被断言成 EXECUTING。后果:
        · 任何登录用户编一个 task_id, 就能让员工以任务身份跑 READ/WRITE 档工具
          (动作总线的状态闸读的正是这个**客户端断言值**; 审批只拦 EXTERNAL/
          DESTRUCTIVE 两档) —— 绕过了 POST /tasks/{id}/run 的 action:execute;
        · 带着别人的 task_id 发一轮失败的对话, _fail_task_record 会把对方
          正在执行的任务 CAS 成 FAILED;
        · 已终态(完成/失败/取消)的任务被洗成 EXECUTING ⇒ 总线的终态闸形同虚设。
    规则 (与 POST /tasks/{id}/run 同一口径):
      1. 任务必须存在;
      2. 调用者有 ``action:execute``, 或是任务的创建者;
      3. 进图的状态 = 任务在库里的真实状态 (认不出的脏状态 ⇒ 拒绝, 不猜)。
    ⚠️ 不存在与无权**都答 404**: 不给「这个 id 是不是一个真任务」当探针。
    ⚠️ 只在 HTTP 入口调用。同步 SQLite 读, 调用方用 asyncio.to_thread 包。
    """
    from app.tasks import repo as task_repo
    from app.tasks.state_machine import normalize_status

    task_repo.ensure_schema()
    task = task_repo.get_task(task_id)
    caller_id = getattr(user, "id", "") or ""
    is_creator = bool(caller_id) and (task or {}).get("created_by") == caller_id
    may_execute = user is not None and user.has_permission("action:execute")
    if task is None or not (is_creator or may_execute):
        raise HTTPException(status_code=404, detail="任务不存在")
    status = normalize_status(task.get("status"))
    if status is None:
        raise HTTPException(
            status_code=409, detail="任务状态无法识别, 暂不能以任务身份对话"
        )
    return status.value


def _fail_task_record(task_id: str, err: str, actor: str) -> None:
    """任务身份的对话失败 → 与 runner 同款落账 (CAS EXECUTING→FAILED)。

    ⭐ 为什么要存在 (2026-10-25): _stream_response 带 task_id 进图时
      state.status="EXECUTING", 但图内异常(如工具循环超限 RuntimeError)
      此前只发一条 error SSE —— runner 路径会 CAS FAILED
      (runner._run_one 的图执行失败分支), 这里却什么都不做,
      任务在 DB 里**永远停在 EXECUTING**, 界面上是一个不会再动的"执行中"。

    ⚠️ CAS(EXECUTING→FAILED) 对非执行中的任务是 no-op (返回 False):
      对着一个排队中/已完成的任务闲聊失败, 不会误伤它的状态。
    ⚠️ 落账自身的异常只记日志 —— 它绝不能顶掉真正引发失败的原始异常。
    """
    try:
        from app.tasks import queue as _task_queue
        from app.tasks import repo as task_repo

        if task_repo.compare_and_set_status(
            task_id,
            from_status="EXECUTING",
            to_status="FAILED",
            actor=actor,
            reason=f"图执行失败(对话路径): {err}",
        ):
            task_repo.set_result(task_id, {"error": err}, finished=True)
            _task_queue.release(task_id, outcome="crashed")
    except Exception:  # noqa: BLE001 - 落账失败不掩盖原始异常
        logging.getLogger(__name__).warning(
            "[chat] 任务 %s 失败落账异常", task_id, exc_info=True)


async def _stream_response(
    message: str,
    conversation_id: str,
    history: list[dict] | None = None,  # 函数体已有 None 兜底
    user: UserContext | None = None,  # 体内已防御; 裸用点 user.id 见下方 if user
    task_id: str = "",
    # ⭐ 用户正对着哪位员工说话(员工工作台入口带过来)。与 task_id 正交:
    #   有它不代表这是任务, 只代表这一轮该由该岗位身份作答。
    employee_id: str = "",
    action_queue: list[dict] | None = None,
    e2e_retrieval_evidence: str = "",
    task_status: str = "",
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

    ⚠️ 本函数仍有 500+ 行（2026-10-17 只抽走了权限计算那 48 行）。
      剩下的主体是 SSE 事件序列 —— 它的正确性只能靠**真实流式路径**验证
      （tests_e2e/test_e2e_chat_sse.py + 前端浏览器 E2E），单测的 fake graph
      覆盖不到事件顺序的细微回归。继续拆分前请先在有 Docker 的环境跑通
      E2E，否则是在没有验证的情况下改最脆弱的代码。
    """
    if history is None:
        history = []

    # 计算 permitted_doc_ids (⭐ SPEC 2.3 — 检索阶段鉴权)
    # ⚠️ 永不返回 None: [] = 谁都看不到, None = 关闭权限下推(见 §8.1)
    permitted_doc_ids: list[str] = await _resolve_permitted_doc_ids(user)

    # ⚠️ 必须在 try 之前初始化: finally 里会读它, 若异常发生在赋值之前
    #   (比如取图失败), finally 里的 NameError 会**顶掉**真正的异常。
    _trace_token = None
    # ⭐ 2026-10-22 (B-6): 本轮的 run_id —— 随 done 事件下发给前端,
    #   让"这次对话"能被 /api/traces/{run_id} 查到 (此前前端无从查起:
    #   /traces/recent 与 /traces/{run_id} 两个端点零消费者)。
    #   fake graph (测试替身) 没有 handler → 空串, 前端据此不显示入口。
    _run_id = ""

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
        #
        # ⭐ 任务派单 (计划 §2.4 thread_id=task_id): 带 task_id 的请求以
        #   **任务谱系**进图 —— checkpoint 与该任务绑定, 与会话谱系隔离;
        #   且 state.task_id 非空让意图路由走 employee_dispatch 员工分支。
        _graph_thread_id = task_id or conversation_id
        _has_checkpointer = _is_real_graph and getattr(graph, "checkpointer", None) is not None

        # Phase 4: TraceCallbackHandler 挂进运行 config — 节点/LLM/工具的
        # 耗时与 token 用量自动入库, 业务代码零侵入
        #
        # ⭐ 2026-10-21: 挂载条件从 `if _has_checkpointer` 改成
        #   **总是挂** (只要图是真实编译图)。原因: LLM span 现在由
        #   utils/llm.py::chat_invoke 写, 而它要靠回调上下文反查
        #   (run_id, thread_id) 才能与节点 span 落在同一个 run 下 ——
        #   handler 不挂 → chat_invoke 只能落到本地随机 run_id →
        #   大盘按 run 聚合时 LLM 与节点对不上号, 覆盖率又是假的。
        #   ⚠️ fake graph (MagicMock) 仍然不挂: 它不是 CompiledStateGraph,
        #   挂上去只会往真库写测试垃圾。
        trace_handler = None
        langgraph_config = None
        try:
            from app.observability.tracer import TraceCallbackHandler
            trace_handler = TraceCallbackHandler(thread_id=_graph_thread_id)
        except Exception:
            trace_handler = None
        langgraph_config = {
            "configurable": {"thread_id": _graph_thread_id},
            **({"callbacks": [trace_handler]} if (trace_handler and _is_real_graph) else {}),
        }

        # ⭐ 请求级 trace 上下文: chat_invoke 读它拿 (run_id, thread_id)。
        #   与 handler 共用同一个 run_id → 回调写的节点 span 与 chat_invoke
        #   写的 LLM span 落在同一个 run 下, 大盘能按 run 对齐。
        if trace_handler is not None:
            try:
                from app.observability.tracer import set_trace_context

                _trace_token = set_trace_context(trace_handler.run_id, _graph_thread_id)
                # ⭐ B-6: 记下本轮 run_id, 随 done 事件下发
                _run_id = trace_handler.run_id or ""
            except Exception:
                _trace_token = None

        # ---- Phase 3 HITL: 会话挂起中 → Command(resume) 恢复执行 ----
        resume_mode = False
        # 跨轮记忆: 从 checkpoint 读回上一轮的 unresolved_count / turn_count。
        # ⚠️ 之前 turn_count 恒为 1、unresolved_count 恒为 0 —— 计数器从来没被
        #   写进过 state, 于是"连续 N 轮未解决 → 转人工"是一条走不到的死分支。
        #   跨轮的记忆载体是 checkpointer(thread_id=conversation_id), 不是内存:
        #   每轮 create_initial_state 都会造一个全新的 state, 不回读就等于清零。
        _prev_unresolved = 0
        _prev_turn = 0
        if _has_checkpointer:
            snapshot = await graph.aget_state(langgraph_config)
            _values = getattr(snapshot, "values", None) or {}
            try:
                _prev_unresolved = int(_values.get("unresolved_count") or 0)
            except (TypeError, ValueError):
                _prev_unresolved = 0
            try:
                _prev_turn = int(_values.get("turn_count") or 0)
            except (TypeError, ValueError):
                _prev_turn = 0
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
            from typing import Any

            from langgraph.types import Command
            # ⭐ 双型标注: 恢复路径发 Command, 常规路径发 state dict (8-AK)
            #   (mypy: 该函数体内两分支分别赋 Command / dict —— 联合标注消
            #   assignment 报警; Any 不导入也能过 mypy)
            graph_input: dict | Command[Any] = Command(resume=message)
        else:
            state = create_kernel_state(
                user_message=message,
                conversation_id=conversation_id,
                turn_count=_prev_turn + 1,
                unresolved_count=_prev_unresolved,
                user_id=user.id if user else "",
                user_roles=list(user.roles) if user else [],
                team_id=user.team_id or "" if user else "",
                permitted_doc_ids=permitted_doc_ids,
                task_id=task_id,
                # ⭐ 任务状态由**入口校验**给出 (_authorize_task_chat: 任务在库里的
                #   真实状态)。此前写作 "EXECUTING" if task_id —— 仅凭请求体带了
                #   task_id 就断言「执行中」, 动作总线的状态闸读的正是这个断言值
                #   ⇒ 终态任务被洗成执行中、幻影任务也能过闸 (2026-12-05 评审修复)。
                status=task_status,
                # ⭐ 当前身份（规约决策 6）：空 = 主管；非空 = 以该岗位作答。
                #   切片 1 的身份只由**请求侧**喂（员工工作台入口带 employee_id）。
                current_employee=employee_id,
            )
            if history and not _has_checkpointer:
                from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
                history_msgs: list[BaseMessage] = []
                for h in history:
                    role = h.get("role", "user")
                    content = h.get("content", "")
                    if not content:
                        continue
                    if role == "assistant":
                        history_msgs.append(AIMessage(content=content))
                    else:
                        history_msgs.append(HumanMessage(content=content))
                state["messages"] = history_msgs + list(state["messages"])
            graph_input = dict(state)  # AgentState TypedDict → dict (与 Command 联合标注兼容)

        final_answer = ""
        streamed_parts: list[str] = []  # 已实时推送的 token (Phase 1 真流式)
        # ⭐ 2026-10-22 (缺陷 A-4): 引用溯源改为**只留最后一个检索节点**,
        #   不再跨节点累加 (旧字段 sources_acc)。
        #   理由: state 里的 retrieval_results 是**覆盖式**的 —— 最后一个
        #   检索节点才是最终答案所依据的那份上下文, 也是 safety 做引用
        #   校验时用的那份。累加会让回环路径下同一个编号被下发多次,
        #   面板上的 [1] 可能来自第一跳、[3] 来自第二跳。
        _last_retrieval: dict = {}
        # safety 节点的 citations 侧车 (编号 ↔ 来源 ↔ 是否被引用)
        _last_citations: list[dict] = []
        # ⚠️ 旧图靠 `intent` 决定转人工的受理组；内核的受理组由
        #   `transfer_to_human` 工具**在包里选** ⇒ 不再需要回填 intent。
        #   （恢复轮同样不需要：工具的返回值就在 checkpoint 的 messages 里。）

        # 1. 思考开始
        yield _sse({"type": "thinking_start", "task_id": task_id or None})

        # ⭐ task 事件: 这轮对话关联哪个任务。
        #   规格 §4.4 要求它, 且它是前端把"对话"与"任务台"对上的**唯一**线索 ——
        #   在此之前 task_id 从不出现在任何事件里, 用户在对话里派了单,
        #   切到任务台却找不到对应任务。
        #   task_id 由调用方(worker 派单路径)传入; 普通问答没有, 不推。
        _announced_employee = ""
        if task_id:
            yield _sse({
                "type": "task",
                "task_id": task_id,
                "title": "",
                "status": "EXECUTING",
                "conversation_id": conversation_id,
            })

        # 2. 逐节点流式推送 + 答案 token 实时推送
        #
        # ⭐ 动作事件桥接(前端重构 P3):
        #   动作发生在图的**内层**(员工节点的工具循环), 而 SSE 在图的**外层**,
        #   所以流本身看不到动作。ActionBus 的 sink 把事件塞进 action_queue,
        #   我们在每次图事件后把队列排空。之所以不能直接在 sink 回调里 yield ——
        #   回调是同步的, 而 yield 属于这个 async generator, 跨执行上下文
        #   调 yield 会直接炸。队列 + 排空是唯一安全做法。
        async for kind, node_name, payload in _iter_graph_events(
            graph, graph_input, langgraph_config
        ):
            # 先把上一段图执行期间积压的动作事件发出去, 再发本节点的 step。
            # 顺序有意义: 用户应该先看到"他刚做了什么", 再看到"他现在到哪一步"。
            if action_queue:
                while action_queue:
                    for _sse_ev in _action_sse_events(
                        action_queue.pop(0), conversation_id, task_id
                    ):
                        yield _sse(_sse_ev)

            if kind == "token":
                streamed_parts.append(payload)
                yield _sse({
                    "type": "token",
                                        "task_id": task_id or None,
"content": payload,
                    "conversation_id": conversation_id,
                })
                continue

            # ⭐ 动态单行"正在思考": 节点刚开始跑就推, 前端只保留最新一条
            if kind == "reasoning":
                yield _sse({
                    "type": "reasoning",
                                        "task_id": task_id or None,
"step": node_name,
                    "label": payload.get("label", node_name),
                    "desc": payload.get("desc", ""),
                    "conversation_id": conversation_id,
                })
                continue

            # ---- 工具活动（规约决策 11 的 step 载荷）----
            if kind == "step":
                yield _sse({
                    "type": "step",
                    # ⭐ 新载荷：{stage, name, detail, ms}（规约决策 11）
                    "stage": payload.get("stage", "tool_call"),
                    "name": payload.get("name", ""),
                    "detail": payload.get("detail", ""),
                    "ms": payload.get("ms", 0),
                    # 兼容字段：前端思考面板仍在读 label/desc（1.8 前端迁移后再摘）
                    "step": node_name,
                    "label": payload.get("name", node_name),
                    "desc": payload.get("detail", ""),
                    "status": "done",
                    "data": dict(payload),
                    "task_id": task_id or None,
                    "conversation_id": conversation_id,
                })
                continue

            # ---- 节点返回值（检索结果 / 合规结果 / 最终答案）----
            if kind == "state":
                node_output = payload or {}
                # 引用溯源：检索节点的 merged 带来源元数据 → 收集
                # （state 的 retrieval_results 是**覆盖式**的 ⇒ 只留最后一个）
                retrieval = node_output.get("retrieval_results") or {}
                if retrieval:
                    _last_retrieval = retrieval
                # 合规层的 citations 侧车：编号 ↔ 来源 ↔ 是否被答案引用
                cits = node_output.get("citations")
                if isinstance(cits, list):
                    _last_citations = cits
                # ⭐ 最终答案在 **messages** 里（内核没有 agent_outputs["final"]）
                #   合规层用**同一个 id** 原地替换最后一条消息 ⇒ 取 messages[-1]
                msgs = node_output.get("messages") or []
                last = msgs[-1] if msgs else None
                content = getattr(last, "content", "") if last is not None else ""
                if isinstance(content, str) and content:
                    final_answer = content
                checks = node_output.get("safety_checks") or {}
                # ⭐ 转人工：内核把「要转人工」记在 safety_checks（唯一真相源）
                #   受理组 id 来自**包**，不是旧画像的 intent 映射。
                if checks.get("transfer_requested"):
                    yield _sse({
                        **_transfer_payload(
                            "",
                            reason=checks.get("transfer_reason", "") or "需要人工处理",
                            group_id=checks.get("transfer_group") or "",
                        ),
                        "conversation_id": conversation_id,
                    })
                continue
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

                yield _sse({"type": "thinking_end", "task_id": task_id or None})
                if interrupt_question:
                    yield _sse({
                        "type": "interrupt",
                                                "task_id": task_id or None,
"question": interrupt_question,
                        "conversation_id": conversation_id,
                    })
                    # 追问持久化为 assistant 消息 (刷新后历史完整)
                    # ⭐ 同步 SQLite 写挪出事件循环 (不阻塞并发用户的流)
                    # ⚠️ 不传 title: 命名规则归前端 (见下方第 5 步的同款说明)
                    # ⭐⭐ 8-V: 这里**不再 ensure_conversation**(那会把用户刚删掉的
                    #   会话复活成一行 user_id=NULL 的孤儿, 且属主再也删不掉它)
                    #   ⇒ 改走 persist_turn: 会话已被删除 ⇒ 这一轮整轮跳过。
                    msg_id = f"msg_{conversation_id}_{int(asyncio.get_event_loop().time() * 1000)}"
                    await asyncio.to_thread(
                        persist_turn, conversation_id, msg_id, message, interrupt_question
                    )
                    # ⭐⭐ D-8: 标记这条会话"正挂在追问上, 等用户补充"。
                    #   前端靠它**不自动选中**这条会话 ——
                    #   否则用户在别处(员工工作台/换个话题)问的任何问题,
                    #   都会被下一条消息的 Command(resume) 吞成旧追问的回复。
                    await asyncio.to_thread(set_pending_interrupt, conversation_id, True)
                    yield _sse({
                        "type": "done",
                                                "task_id": task_id or None,
"conversation_id": conversation_id,
                        "message_id": msg_id,
                        "role": KERNEL_ROLE_NAME,
                        "interrupted": True,
                        # ⭐ B-6: 挂起轮也带 run_id —— 中断的那一轮同样
                        #   已经在库里落了 span, 用户在追问框里也想能看 trace。
                        "run_id": _run_id,
                    })
                else:
                    yield _sse({"type": "error", "message": "生成回答失败", "task_id": task_id or None})
                return

            # ⭐⭐ D-8: 图**跑完了**(没有挂起) ⇒ 清掉"等你补充"标记。
            #   不清的话: 用户答完追问后侧栏还挂着徽标 ⇒ 徽标在骗人,
            #   而且前端会一直避开这条会话 ⇒ 用户想回去看那段历史都点不进去。
            #
            # ⚠️ 这里**只有一处**清零点(没有 checkpointer 的分支不另写一份):
            #   没有 checkpointer ⇒ 图不可能挂起 ⇒ 本进程从不会把标记置起来
            #   ⇒ 没有"陈旧标记"需要清。
            #   ⭐ 而"只有一处"是**守卫能变红的前提**: 判据若写成
            #     "代码里存在一个 False 调用", 两处清零点会让判据失明
            #     (变异删掉其中一处, 另一处照样被找到 ⇒ 守卫全绿)。
            await asyncio.to_thread(set_pending_interrupt, conversation_id, False)

            # ⭐ Super-agent 批次 4: 投机执行。图跑完、意图已知(零额外 LLM),
            #   普通对话路径(task_id 空)才参与 —— 员工任务分支不该再套投机。
            #   fire-and-forget: 建不建都不影响本轮对话(失败只记日志)。
            if not task_id and _is_real_graph:
                _spec_intent = str((getattr(snapshot, "values", None) or {}).get("intent") or "")
                if _spec_intent:
                    from app.agents.speculative import maybe_create_speculative_task_async

                    maybe_create_speculative_task_async(
                        intent=_spec_intent,
                        message=message,
                        conversation_id=conversation_id,
                        created_by=user.id if user else "",
                    )

        # 3. 思考结束
        yield _sse({"type": "thinking_end", "task_id": task_id or None})

        # 3.5 Phase 4: 引用溯源 — 检索来源下发 (前端渲染引用角标/来源卡片)
        #
        # ⭐ 2026-10-22 (缺陷 A-4): 每条来源带**后端编号** index (= 答案里的
        #   [n]), 前端照着渲染 —— 前端不再用数组下标自己编号。
        #   截断必须**显式下发条数** (hidden): 面板只显示 5 条却不说
        #   "还有 3 条", 用户会以为那就是全部证据。
        _sources_payload = _build_sources_payload(
            _last_retrieval, _last_citations, final_answer
        )
        if _sources_payload["sources"]:
            yield _sse({
                "type": "sources",
                "task_id": task_id or None,
                "conversation_id": conversation_id,
                **_sources_payload,
            })

        # 4. 收尾: 补发未被实时流覆盖的内容
        #    实时 token 只覆盖 LLM 原始输出; safety 合规层会在其后追加
        #    免责声明/脱敏/转人工文案, 高风险拒答则完全不走 LLM。
        #    → final_answer 以已推送内容为前缀: 只补发尾部增量 (通常极短)
        #    → 中途被改写 (脱敏/整体替换): 发 replace 事件让前端整体换内容
        if not final_answer:
            yield _sse({"type": "error", "message": "生成回答失败", "task_id": task_id or None})
            return

        streamed_text = "".join(streamed_parts)
        if final_answer.startswith(streamed_text):
            delta = final_answer[len(streamed_text):]
            # ⭐ 12 字符分块而非逐字符 (chunk_text): 上百字符的免责声明/转交
            #   文案逐字符推 = 上百次事件循环往返; 分块后观感不变, 往返少一个量级
            for piece in chunk_text(delta, size=12):
                yield _sse({
                    "type": "token",
                                        "task_id": task_id or None,
"content": piece,
                    "conversation_id": conversation_id,
                })
                await asyncio.sleep(0.001)
        else:
            # 安全层改写了回答 (脱敏/转人工) — 前端整体替换
            yield _sse({
                "type": "replace",
                                "task_id": task_id or None,
"content": final_answer,
                "conversation_id": conversation_id,
            })

        # 5. 持久化 (⭐ 同步 SQLite 写挪出事件循环, 理由同上)
        # ⭐⭐ 这里**不传 title** (2026-10-29 浏览器级回归抓到的真实缺陷):
        #   会话标题的命名规则由**前端**统一拥有(首条用户消息的前 20 字),
        #   前端在拿到响应头之后会 PATCH 落库(见前端 stores/conversation.ts 的
        #   flushPendingTitle)。这里再传一个 title 是**空转** ——
        #   ensure_conversation 用 INSERT OR IGNORE, 而请求入口处
        #   (ensure_conversation(conversation_id, user_id=user.id))已经用默认
        #   标题"新对话"建好了这一行, 于是"命名"这一步永远不生效。
        #   ⇒ 症状: 用户给会话起的名字刷新后打回"新对话"。
        #   ⚠️ 不要"顺手修"成 UPDATE title: 那会与前端抢同一个字段,
        #     两份截断规则(20 字 / 20 字+省略号)迟早漂 ⇒ 命名只留一处。
        #
        # ⭐⭐⭐ 8-V: 改走 persist_turn —— **会话已被删除 ⇒ 这一轮整轮跳过**。
        #   旧写法是 `ensure_conversation(conversation_id)` + 两条 save_message:
        #   那次 ensure **不传 user_id** ⇒ 若用户在这一轮跑完之前把会话删了,
        #   它就把行**建回来**了 ⇒ 复活出一行 user_id=NULL 的孤儿:
        #     · 原属主看不见(admin 看得见)
        #     · ⭐ 原属主**再也删不掉它**(删除端点的归属判据不匹配 ⇒ 404)
        #   ⇒ 建行只保留在请求入口(带 user_id 的那一处), 收尾处只判存在性。
        msg_id = f"msg_{conversation_id}_{int(asyncio.get_event_loop().time() * 1000)}"
        await asyncio.to_thread(
            persist_turn, conversation_id, msg_id, message, final_answer
        )

        # 6. 完成事件
        yield _sse({
            "type": "done",
                        "task_id": task_id or None,
"conversation_id": conversation_id,
            "message_id": msg_id,
            "role": KERNEL_ROLE_NAME,
            # ⭐ 2026-10-22 (B-6): 本轮 run_id —— 前端据此提供
            #   「查看本次 trace」入口 (/api/traces/{run_id})。
            #   此前这条链路是**断的**: 库里明明按 run 存着 span,
            #   但前端拿不到 run_id, 于是"点了也查不到"。
            "run_id": _run_id,
        })

    except Exception as e:
        # ⚠️ 不要把 str(e) 直接透给前端: 上游 LLM 的异常体里带 request_id、
        # 账户/配额信息, 甚至可能回显提示词片段。对外只给用户可理解的通用文案,
        # 完整异常进日志 —— 否则一个 429 就能把内部信息摊给前端控制台。
        # ⚠️ logging 用模块级的(第 25 行): 函数内再 import 会让 logging 变成
        #   全函数局部名, 前段权限降级分支引用即抛 UnboundLocalError
        #   (曾实踩, 有结构哨兵 tests/test_chat_stream_logging_guard.py)
        logging.getLogger(__name__).error(
            "[chat] 会话流式失败: %s: %s", type(e).__name__, e, exc_info=True)
        # ⭐ 任务身份的对话失败必须与 runner 同款落账 (见 _fail_task_record):
        #   否则工具循环超限等图内异常只发 error SSE, 任务永远停在 EXECUTING。
        #   同步 SQLite 写挪出事件循环, 理由同上方持久化段。
        if task_id:
            await asyncio.to_thread(
                _fail_task_record,
                task_id,
                f"{type(e).__name__}: {e}",
                (getattr(user, "id", "") or ""),
            )
        yield _sse({
            "type": "error",
            "message": "服务暂时不可用，请稍后重试",
            "task_id": task_id or None,
        })

    finally:
        # ⭐ 必须复位 trace 上下文: contextvar 泄漏到同进程的后续请求上,
        #   就会把 A 用户的 LLM span 记到 B 用户的 run_id 下
        #   (与 action_sink 的泄漏是同一类问题, 那里已经踩过)。
        if _trace_token is not None:
            try:
                from app.observability.tracer import reset_trace_context

                reset_trace_context(_trace_token)
            except Exception:
                pass


@router.post("")
async def chat(
    body: ChatRequest,
    request: Request,
    user: UserContext = Depends(get_current_user),
):
    """流式对话接口（SSE）- 需登录, 自动归属 user_id.

    客户端用 fetch()(fetchStream) 携带 Authorization header (2026-11-04 起:
    "?token=" query fallback 已移除, token 进 URL 会泄进访问日志).
    """
    message = body.message.strip()
    if not message:
        return StreamingResponse(
            _stream_error("消息不能为空", body.task_id or ""),
            media_type="text/event-stream",
        )

    # ⭐ 切片 1：**员工对话**与**任务身份对话**的停用闸门在**路由类**上
    #   （`SliceChatIdentityRoute`，见 app/api/migration.py）—— 判据在
    #   **请求体**里（employee_id / task_id），不是路径 ⇒ 路径闸门看不见它。
    #   ⚠️ 这里**不再**重复判一次：一个行为只能有一个生产点。
    #   ⚠️ 普通对话（无身份）不受影响 ⇒ 鉴权照旧，不会把「登录过期」
    #     错报成「功能升级中」。

    # ⭐⭐ 检索证据态注入点 —— **仅 E2E**（2026-11-23）
    #   契约见 app/agents/evidence_injection.py（环境变量名/头名/档位逐字）。
    #   ⚠️⚠️ **只有进程级模式是 request 时才读这个请求头** ——
    #     生产不设 E2E_RETRIEVAL_EVIDENCE ⇒ 这里**连头都不看**
    #     ⇒ 任何客户端带这个头都无效（不能把「检索半残」洗成「健康」，
    #     也不能把"该说真话"的降级说明抹掉）。
    #   ⚠️ 用 Request 而不是 Header(alias=...):
    #     Header 参数会被 FastAPI **无条件解析**并出现在 OpenAPI 文档里
    #     ⇒ 等于把一个测试旋钮写进公开接口契约；Request 让我们能真的
    #     "不读"。
    from app.agents.evidence_injection import (
        HEADER_NAME,
        LOG_PREFIX,
        MODE_REQUEST,
        process_mode,
    )

    e2e_evidence = ""
    if process_mode() == MODE_REQUEST:
        e2e_evidence = (request.headers.get(HEADER_NAME) or "").strip().lower()
        logging.getLogger(__name__).debug(
            "%s 请求级档位=%s（仅 E2E 模式生效）", LOG_PREFIX, e2e_evidence or "(空)"
        )

    # ⭐ conversation_id 兜底生成 (2026-10-05 E2E 发现): ChatRequest 注释
    #    承诺"为空时后端自动生成", 实现却直接透传 None —— done 事件回显
    #    conversation_id=None, message_id 变成 "msg_None_...", 落库消息
    #    引用空会话。真实前端总是自己生成 id (conversation.py: "前端自己
    #    生成 conversation_id"), 这个兜底只影响 API 直调漏传的场景,
    #    传入 id 的行为一字不变。
    conversation_id = body.conversation_id or f"conv_{uuid.uuid4().hex[:16]}"

    # ⭐⭐ 归属校验 (2026-12-05 评审修复, P0): 会话已存在且属主是别人 ⇒ 拒绝。
    #   ensure_conversation 是 INSERT OR IGNORE —— 已存在的行它什么都不做, 更不会问
    #   是谁的; 没有这一步, 知道 conversation_id 就能续写别人的会话。
    #   (判据是纯函数 chat_conversation_allowed; 不存在与无主行都放行。)
    #   同步 SQLite 读挪出事件循环, 与下面那次写同款。
    exists, owner = await asyncio.to_thread(conversation_owner, conversation_id)
    if not chat_conversation_allowed(exists, owner, user.id if user else ""):
        # 404 而不是 403: 不把「这个 id 是不是一个真会话」泄露给无关用户。
        raise HTTPException(status_code=404, detail="对话不存在")

    # 归属当前用户 (会话隔离, SPEC 1.6)
    # ⭐ 同步 SQLite 写挪出事件循环 (返回 StreamingResponse 前的最后一次阻塞点)
    await asyncio.to_thread(
        ensure_conversation, conversation_id, user_id=user.id if user else ""
    )

    # ⭐⭐ 任务身份必须先过入口校验 (2026-12-05 评审修复): 任务要在、要是自己的
    #   (或有 action:execute), 进图的状态取**库里**的真实值 —— 不再由请求体断言。
    task_id = (body.task_id or "").strip()
    task_status = ""
    if task_id:
        task_status = await asyncio.to_thread(_authorize_task_chat, task_id, user)

    # 敏感信息脱敏（入口处）
    message, was_masked = mask_sensitive(message)
    if was_masked:
        # ⚠️ logger 而非 print(约定 #14): 脱敏命中是安全事件, 必须能被采集,
        #   否则"有人发了手机号/身份证"这件事没有任何痕迹
        logging.getLogger(__name__).info("[Chat] 已脱敏用户消息中的敏感信息")

    return StreamingResponse(
        _stream_with_actions(
            message,
            conversation_id,
            body.history,
            user=user,
            task_id=task_id,
            employee_id=(body.employee_id or "").strip(),
            e2e_retrieval_evidence=e2e_evidence,
            task_status=task_status,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _stream_error(message: str, task_id: str = ""):
    """错误响应。

    ⚠️ task_id 走参数而不是闭包: 这是**请求入口的入参校验**失败路径
       (消息为空), 那时还没进图, 但调用方手上已经有 body.task_id,
       带上它前端才能把这笔失败对到具体任务上。
    """
    yield _sse({"type": "error", "message": message, "task_id": task_id or None})


# ============================================================
# doc_id → 文档名 回查 (引用来源标题兜底)
# ============================================================
# ⚠️ 为什么需要回查而不是直接用 metadata.doc_name:
#   实测存量数据的 chunk metadata 里 **doc_name 是 None** (老版本导入时
#   没写这个字段), 于是来源标题会退化成 "doc"/"bm25" 这种技术标签,
#   用户看到的是"点得动但不知道点去哪"。
#   documents 表是文档名的事实源, 按 doc_id 回查一次即可补上。
#
# 带 TTL 缓存: 同一会话的 5 条来源会查 5 次, 而文档列表很少变。
# 缓存只是省开销, 查不到/查失败一律回落到调用方的默认值, 不影响主链路。
_DOC_NAME_CACHE: dict[str, str] = {}
_DOC_NAME_CACHE_TS = 0.0
_DOC_NAME_TTL_SECONDS = 60.0


def _resolve_doc_names(doc_ids: list[str]) -> dict[str, str]:
    """
    doc_id 集合 → {doc_id: 文件名}。

    查不到就**不返回该 key** (而不是返回空串): 调用方据此判断"没有名字",
    从而回落到来源标签 —— 空串会让 `or` 链把空串当成有效值吞掉。
    """
    global _DOC_NAME_CACHE_TS
    import time as _time

    wanted = [d for d in dict.fromkeys(doc_ids) if d]
    if not wanted:
        return {}

    now = _time.time()
    if now - _DOC_NAME_CACHE_TS > _DOC_NAME_TTL_SECONDS:
        _DOC_NAME_CACHE.clear()
        _DOC_NAME_CACHE_TS = now

    missing = [d for d in wanted if d not in _DOC_NAME_CACHE]
    if missing:
        try:
            from app.ingestion.ingest import list_documents as _list_docs
            for doc in _list_docs():
                did = doc.get("id")
                if did:
                    _DOC_NAME_CACHE[did] = doc.get("name") or ""
        except Exception as e:
            # ⚠️ 静默降级: 文件名只是展示, 查不到不该影响回答/引用溯源
            #   整体 (约定 #14: 部分可用优于整体不可用)。
            logging.getLogger(__name__).debug(
                "[chat] 回查文档名失败(降级为来源标签): %s", type(e).__name__)

    return {
        d: _DOC_NAME_CACHE[d]
        for d in wanted
        if d in _DOC_NAME_CACHE and _DOC_NAME_CACHE[d]
    }


# ============================================================
# 引用来源面板载荷 (缺陷 A-4)
# ============================================================
# ⭐ 契约: **编号的真相源在检索侧** (app/retrieval/context_index.py),
#   这里只做**转述** —— 每条来源带后端给的 index, 前端照着渲染,
#   绝不自己用数组下标编一个号出来。
#
#   此前这个函数不存在, 编号逻辑内联在 SSE 循环里, 于是有三处错位:
#     ① 先 [:5] 再滤空 content → 入选的不是前 5 条**可渲染**的
#     ② 跨检索节点累加 → 回环路径下同一编号被下发多次
#     ③ 用数组下标当编号 → 答案里的 [7] 在面板上找不到 (面板只到 [5])
#
#   现在: 编号来自 numbered_entries(与写上下文同一份规则),
#   面板只展示**最后一个检索节点**的证据 (= state 里 retrieval_results 的
#   最后一个写入者 = safety 做引用校验时用的那份上下文), 三者从此对齐。

def _build_sources_payload(
    retrieval: dict | None,
    citations: list[dict] | None,
    answer: str = "",
    *,
    limit: int = 5,
) -> dict:
    """构建 sources 事件的载荷。

    返回:
        {
          "sources":  [{index, title, source, score, doc_id, cited}, ...],
          "total":    int,   # 可渲染的证据条数 (全部)
          "displayed": int,  # 实际下发的条数
          "hidden":   int,   # 截断掉的条数 (前端要显式告诉用户)
        }

    ⭐ 选取规则: **被答案引用的优先入选**, 其余按编号升序补位。
       理由: 面板存在的意义是让用户点得到答案的依据; 如果答案引的是 [7]
       而面板只给了 [1]..[5], 用户点不到依据 —— 那面板就是摆设。
    """
    merged = (retrieval or {}).get("merged") or []
    if not merged:
        # ⭐ 内核形状（`app/kernel/knowledge.py::SearchResult.to_dict`）：
        #   {"entries": [{index, id, title, content, score, doc_id, origin}, ...]}
        #   ⇒ 内核用 `origin` 表示来源，旧形状用 `source` ⇒ 这里做一次映射。
        #   ⚠️ 旧形状（`{"merged": [...]}`）随旧编排在 1.8 一起删除。
        merged = [
            {**e, "source": e.get("origin") or e.get("source") or ""}
            for e in ((retrieval or {}).get("entries") or [])
            if isinstance(e, dict)
        ]
    entries = numbered_entries(merged)
    if not entries:
        return {"sources": [], "total": 0, "displayed": 0, "hidden": 0}

    by_index = dict(entries)

    # 被引用的编号: 优先用 safety 的 citations 侧车 (它是引用校验的权威),
    # 侧车缺失 (safety 被短路, 例如转人工路径) 时回落到从答案正文里抽编号。
    cited: set[int] = set()
    for c in citations or []:
        if not isinstance(c, dict) or not c.get("cited") or c.get("unknown"):
            continue
        idx = c.get("index")
        if idx is None:
            continue
        try:
            cited.add(int(idx))
        except (TypeError, ValueError):
            continue
    if not cited and answer:
        cited = {i for i in extract_citations(answer) if i in by_index}

    selected = sorted(i for i in cited if i in by_index)
    if len(selected) < limit:
        for idx, _ in entries:
            if len(selected) >= limit:
                break
            if idx not in selected:
                selected.append(idx)
    selected.sort()

    names = _resolve_doc_names([(by_index[i].get("doc_id") or "") for i in selected])
    sources: list[dict] = []
    for idx in selected:
        item = by_index[idx]
        _doc_id = item.get("doc_id") or ""
        _doc_name = names.get(_doc_id) or (item.get("doc_name") or "").strip()
        sources.append({
            # ⭐ 后端编号 (= 答案里的 [n]): 前端直接渲染它
            "index": idx,
            # ⚠️ `(item.get(...) or ...)`: 键存在但值为 None 时 get 的默认值
            #   不生效 (约定 #11.2), 下面 round(float(...)) 会直接抛。
            #   title 回退顺序: 文档名(回查) > metadata 名 > 来源标签。
            "title": (_doc_name or item.get("title") or item.get("source") or "知识片段")[:80],
            "source": item.get("source") or "",
            "score": round(float(item.get("score") or item.get("rerank_score") or 0), 4),
            # 跳转所需: 归属文档 id (FAQ/图谱/外部源为空 → 前端不渲染链接)
            "doc_id": _doc_id,
            # 答案是否引用了这一条 (前端用来高亮)
            "cited": idx in cited,
        })

    total = len(entries)
    return {
        "sources": sources,
        "total": total,
        "displayed": len(sources),
        "hidden": max(0, total - len(sources)),
    }


# ⚠️ 原来的 `_safe_json_list` 已删除: 它与 graph.py / documents.py 的两份实现
#   逐字相同, 5 份实现散在 API 层。读取侧统一收进
#   permissions.row_adapter.parse_id_list —— 严格解析 + 非法值记 warning,
#   因为 read_deny_user 是**黑名单**, 解析失败返回 [] 等于"不拦任何人"。
#   见 docs/adr/0003-document-row-projection.md
