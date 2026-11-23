"""
================================================================
模块名: state.py
作用: LangGraph AgentState 定义 — 所有 Agent 节点共享的状态
级别: L0 工业基线（已生产可用）
对应 SPEC: LangGraph StateGraph / 权限元数据注入
对应面试题: Q3.1 State 状态的作用 / Q3.1 为什么必须自定义状态
对比课程: L3.01 StateGraph 基础 / L3.06 Checkpoint 持久化

设计思路:
  1. 为什么用 TypedDict 而不是 Pydantic？
     → LangGraph 原生支持 TypedDict，序列化开销更小
     → 但需要配合 Annotated + add_messages 实现消息自动追加
  2. State 中每个字段的含义：
     - messages: 完整的对话历史（HumanMessage + AIMessage）
     - intent: 意图识别结果，决定路由方向
     - entities: 实体抽取结果，用于 GraphRAG 检索
     - retrieval_results: 双路检索结果
     - agent_outputs: 各 Agent 的中间输出（用于答案融合）
     - safety_checks: 安全合规标记
     - turn_count: 当前对话轮次
     - unresolved_count: 连续未解决轮次（用于转人工判定）
  3. 用户上下文字段（user_id/team_id/permitted_doc_ids）注入到检索 Agent
     → 业务层二次兜底校验（在 hybrid_retrieve 内完成）
     → 不通过 State 注入会让 LLM 看到无权数据

LangChain/LangGraph 抽象映射:
  - TypedDict: Python 类型提示，LangGraph 原生支持
  - Annotated[Sequence[BaseMessage], add_messages]: 自定义 reducer（langgraph.graph.message）
  - BaseMessage: langchain_core.messages 抽象基类
  - create_initial_state(): State 工厂函数，确保所有字段有默认值
  - 注: L3 demo 会演示独立的 State 模式（如 ReAct 的 {messages, scratchpad, tool_calls, iteration_count}）
  - 注: L3.06 会演示 MemorySaver / SqliteSaver 持久化 State
================================================================
"""

from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


def append_degradation(state: "AgentState | dict", entries: "dict | list[dict]") -> list[dict]:
    """把降级记录并进侧车 ``degradations``, 返回**完整列表**。

    ⭐ 为什么必须返回**完整列表**而不是增量:
      LangGraph 的 state 更新是**按键覆盖**的 ⇒ 只回传增量会把上游(或上一轮)
      写的降级记录清空 —— 症状是"上一轮的降级不见了", 而那恰恰是排查降级时
      最需要看的那条。

    ⭐ 为什么放在**这里**而不是各写各的:
      supervisor(派单降级)与 employees(工具循环降级)都要用它, 而
      ``app.agents.employees`` **不能**反向 import ``app.graph.supervisor``
      (supervisor 依赖 employees ⇒ 成环) ⇒ 公共助手必须落在一个两边都能
      import 的底层模块。state 就是那个位置: 它定义侧车的形状。

    :param state: 当前 state(读 ``degradations`` 旧值)
    :param entries: 一条或多条降级记录
    """
    prev = state.get("degradations") or []
    if isinstance(entries, dict):
        entries = [entries]
    return [*list(prev), *entries]


class AgentState(TypedDict):
    """
    LangGraph 共享状态

    所有 Agent 节点通过此 State 进行数据传递。
    messages 使用 add_messages reducer，自动合并新消息到历史中。
    """

    # ---- 消息历史 ----
    # add_messages: 自动追加新消息到列表，而不是覆盖
    messages: Annotated[Sequence[BaseMessage], add_messages]

    # ---- 意图识别 ----
    # knowledge | business | troubleshoot | claim | transfer | general
    intent: str

    # ---- 判定模型 (System One) 观测字段 ----
    # ⚠️ 这三个字段必须在 schema 里声明, 否则节点返回的同名 key 会被
    #    LangGraph **静默丢弃** (与上面的 supervisor_decision 同一个坑)。
    #    声明后仍不改变任何行为: JUDGMENT_ENABLED=False 时恒为默认值。
    # intent_confidence: 判定模型给出的置信度 0~1 (DeepSeek 路径恒为 0.0)
    # intent_source:     "decision" | "deepseek", 供 A/B 对账
    # intent_probabilities: 判定模型给的 6 类完整概率分布 (诊断 knowledge/business
    #   边界判错时最有价值的信息: "0.46 vs 0.47" 说明题目本身有歧义)
    # judgment_gate_stats: RAG 段落门控的路由统计 {include, conflicting_evidence, drop, unscored}
    # judgment_tool_suggestion: 判定式工具调度的建议 (第一阶段只记录, 不执行)
    intent_confidence: float
    intent_source: str
    intent_probabilities: dict
    judgment_gate_stats: dict
    judgment_tool_suggestion: dict

    # ---- Phase 3 Supervisor 调度决策 ----
    # supervisor 节点写入: subagent 节点名 | "direct"
    # ⚠️ 必须在 AgentState schema 里声明 — 节点返回的未知 key 会被
    #    LangGraph 静默丢弃, 条件边将永远走 intent 兜底 (真实踩坑)
    supervisor_decision: str

    # ---- 实体抽取 ----
    # [{"type": "system", "value": "支付网关", "canonical": "支付网关", "linked": true, "score": 0.92}]
    entities: list[dict]
    # ⭐ intent+entity 合并调用标记 (2026-10-01): intent 节点的结构化调用
    #   顺带抽出实体时置 True, entity 节点据此跳过 LLM 抽取 (只做链接),
    #   处理完立即复位。合并失败/判定路径不置位 → entity 节点照常走 LLM。
    entities_from_intent: bool

    # ---- 检索结果 ----
    # {"vector_results": [...], "graph_results": [...], "merged": [...], "context_text": "..."}
    retrieval_results: dict

    # ---- 各 Agent 输出 ----
    # {"knowledge": "支付网关的主要功能...", "safety": "已添加信息声明..."}
    agent_outputs: dict

    # ---- 安全合规 ----
    # {"disclaimer_added": false, "sensitive_masked": false, "should_transfer": false}
    safety_checks: dict

    # ---- 对话元信息 ----
    conversation_id: str
    turn_count: int
    unresolved_count: int

    # ---- 用户上下文 (⭐ SPEC 2.3 节 — 注入检索权限) ----
    # 注入后检索 Agent 读取 permitted_doc_ids 下推到 ChromaDB where / Neo4j Cypher.
    # 业务层二次兜底校验在 hybrid_retrieve 内完成.
    # user_id: 用于黑名单 JSON 排除 (read_deny_user)
    # user_roles: 当前用户角色 (admin bypass 可见性检查)
    # team_id: 同团队可见性
    # permitted_doc_ids: 业务层预算的 doc_id 白名单
    #   ⚠️ 本 state 里**永远是 list, 不存在 None**: 类型声明是 list[str],
    #     create_initial_state 也把 None 归一成 [], 且 chat.py 只会赋
    #     compute_permitted_doc_ids 的返回值(恒为 list)。
    #     "None=不过滤" 只存在于 hybrid_retrieve 的**入参**边界上, 唯一合法
    #     来源是无权限上下文的内部调用(见 tools/registry.py 的 search_knowledge_tool)。
    #     别在本 state 里引入 None: 业务 Agent 一旦 `or None`, 零权限用户([] )
    #     会被改写成"不过滤", 反而拿到全量语料(越权)。
    #     可执行定义见 tests/test_permissions_semantics.py
    user_id: str
    user_roles: list[str]
    team_id: str
    permitted_doc_ids: list[str]

    # ---- Phase 3 HITL: 诊断等待用户补充 ----
    # {"question": "..."} 非空时 diagnostic_gate 节点调用 interrupt() 暂停图;
    # 用户回复经 Command(resume=...) 恢复执行。空 dict = 直通。
    diagnostic_pending: dict

    # ---- ⭐ 侧车字段 (2026-10-21, 方案 D6; 不写死数量, 新增须在此声明) ----
    # ⚠️ 为什么只要这几个薄字段: 编排深化的**全部**可观测需求, 靠这几个薄字段就够,
    #   不必把"第几跳/派了谁/降级了什么"揉进 agent_outputs —— 那样会把
    #   "答案内容"和"编排元数据"混在一个字典里, 融合节点按优先级取值时
    #   会把它们当同一类东西。
    #
    # ⚠️ 必须在这里声明: LangGraph 会**静默丢弃**未声明的 key
    #   (与 supervisor_decision / status 当年的坑同源)。

    #: 调度轨迹: [{"hop": 0, "decision": "troubleshoot", "source": "llm|direct|static", ...}]
    #: ⭐ 记录"每一跳派了谁、为什么" —— 回环(多跳)能力必须**看得见**,
    #:   否则"它到底跳了几跳"只能靠猜。
    dispatch_log: list[dict]

    #: 引用溯源: [{"index": 1, "source": "kb://docs/x", "cited": true}, ...]
    #: ⭐ 答案里引用了哪几条检索证据。由 agents/citation.py 校验后回填。
    citations: list[dict]

    #: 降级记录: [{"stage": "supervisor", "reason": "llm_failed", "fallback": "static_map"}]
    #: ⭐ 降级是**正常的**运行时形态(上游挂了要能答), 但它必须**可见** ——
    #:   "静默降级"意味着用户拿到的是降级答案却以为那是正常答案。
    degradations: list[dict]

    # ---- 数字员工任务域 (P0-C2b) ----
    # ⚠️ 这四个字段**必须在这里声明**, 否则节点返回的同名 key 会被
    #   LangGraph **静默丢弃** —— 表现是 handoff 永远不生效而没有任何报错
    #   (与 supervisor_decision 当年的坑同源, 见 schema 处的说明)。
    task_id: str                      # 空串 = 非任务形态, 走原 Q&A 路径
    current_employee: str             # 当前受理员工 id
    requested_employee: str           # 员工请求转交的目标; 空 = 不转交
    handoff_hops: int                 # 已转交次数(成本刹车, 见 tasks/handoff.py)
    # ⚠️ 转交被拒的原因(员工节点在**转交被拒**时回传, 见 agents/employees.py)。
    #   2026-10-21 补: 这个键此前**没有**在这里声明 → 节点返回它时, LangGraph
    #   按"只应用已声明 channel"的规则**静默丢弃**它(约定 #11 的形态)。
    #   为什么 SSE 看起来正常: chat.py 是从**节点返回值**里读它的, 不是从 state
    #   读的 → 用户看得到一句话, 但 state/checkpoint 里没有 → 恢复轮、审计、
    #   下游节点都读不到"为什么没转交"。
    #   ⚠️ 声明了就必须**回传**: state 更新是按键覆盖的, 不回传 = 保留上一轮的值
    #   (与 unresolved_count 的处理同款, 见 safety.py)。
    handoff_rejected_reason: str      # 空 = 没有转交被拒事件
    # ⭐ 主管咨询的追问文本 (2026-10-26, 主管↔员工咨询回环):
    #   supervisor 用 consult_<employee_id> 工具向员工发起咨询时写入 ——
    #   员工节点**优先读它**作为本轮要回答的问题, 为空才回落 messages 的
    #   最后一条(第一跳咨询不写它, 让用户的原话直接到员工手里)。
    #   ⚠️ 必须在这里声明: 未声明的 key 会被 LangGraph **静默丢弃**(约定 #11,
    #     supervisor_decision / handoff_rejected_reason 同一个坑)。
    #   ⚠️ 员工节点消费后**必须回传空串**: state 更新是按键覆盖的, 不回传 =
    #     上一轮的追问残留到下一轮 —— 症状是"用户问了新问题, 员工还在回答
    #     上一轮的追问", 与 handoff_rejected_reason 每轮清空同款纪律。
    consult_question: str             # 空 = 本轮没有主管追问, 员工读用户消息
    # ⭐ 检索证据态注入档位(**仅 E2E** · 2026-11-23):
    #   空串 = 不注入(生产默认)。非空 = 本轮把检索证据态钉成 healthy/none/
    #   unreliable, 用于浏览器级反证用例(隔离环境造不出健康态)。
    #   ⚠️ 必须在这里声明: 未声明的 key 会被 LangGraph **静默丢弃**(约定 #11),
    #     表现是"注入点接了但档位永远到不了检索口"。
    #   ⚠️ 键名与 app/agents/evidence_injection.py::STATE_KEY 相同
    #     (那个常量给动态取键用; 契约与安全边界见那个模块)。
    e2e_retrieval_evidence: str
    # 任务状态机状态的镜像(TaskStatus 取值)。员工节点把它传给 ActionContext,
    # 动作总线据此判"这个状态能不能执行这个风险档的动作"。
    # ⚠️ 必须在这里声明: 未声明的 key 会被 LangGraph 静默丢弃(约定 #11),
    #   表现是动作闸永远按默认 EXECUTING 判, WAITING_APPROVAL 的高风险拦截失明。
    status: str


def create_initial_state(
    user_message: str,
    conversation_id: str = "",
    turn_count: int = 0,
    unresolved_count: int = 0,
    user_id: str = "",
    user_roles: list[str] | None = None,
    team_id: str = "",
    permitted_doc_ids: list[str] | None = None,
    task_id: str = "",
    status: str = "",
    employee_id: str = "",
    e2e_retrieval_evidence: str = "",
) -> AgentState:
    """
    创建初始 State

    在每次对话开始时调用，初始化所有字段的默认值

    参数:
        user_message: 用户最新消息
        conversation_id: 对话 ID
        turn_count: 当前轮次
        unresolved_count: 连续未解决轮次
        user_id: 当前用户 ID (用于权限判定)
        user_roles: 当前用户角色列表 (用于 RBAC bypass)
        team_id: 当前用户所属团队 (同团队可见性)
        permitted_doc_ids: 业务层预算的 doc_id 白名单 (注入检索 Agent)
        task_id: 任务 id(非空 = 走员工派单分支); 对话问答路径留空
        status: 任务状态机状态镜像(员工节点的动作闸判定依据)
        employee_id: ⭐ 用户**正对着哪位员工说话**(员工工作台入口带过来)。
            非空 = 本轮以该员工身份受理, 意图路由直接走 employee_dispatch,
            跳过 supervisor 的 4 个通用 subagent。

            ⚠️ 为什么不能只靠 task_id 判定"是不是员工对话":
               task_id 表达的是"这是不是一个任务", 而员工身份是"这是谁"。
               员工工作台里的**普通闲聊没有 task_id**, 曾因此整轮退回通用
               知识助手 —— 用户问财务专员"你能干什么", 拿到的是
               "我是企业内部知识库助手"。缺的是身份, 不是任务形态。
        e2e_retrieval_evidence: 检索证据态注入档位(**仅 E2E**; 空串 = 不注入)。
            契约与安全边界见 app/agents/evidence_injection.py。
    """
    from langchain_core.messages import HumanMessage

    return AgentState(
        messages=[HumanMessage(content=user_message)],
        intent="",
        supervisor_decision="",
        # 判定模型观测字段的默认值 — 见 schema 处的说明
        intent_confidence=0.0,
        intent_source="deepseek",
        intent_probabilities={},
        judgment_gate_stats={},
        judgment_tool_suggestion={},
        entities=[],
        entities_from_intent=False,
        retrieval_results={},
        agent_outputs={},
        safety_checks={
            "disclaimer_added": False,
            "sensitive_masked": False,
            "should_transfer": False,
        },
        conversation_id=conversation_id,
        turn_count=turn_count,
        unresolved_count=unresolved_count,
        user_id=user_id,
        user_roles=list(user_roles) if user_roles else [],
        team_id=team_id,
        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else [],
        diagnostic_pending={},
        # ⭐ 仅 E2E 的检索证据态注入档位(空串 = 不注入 ⇒ 生产逐字等价)
        e2e_retrieval_evidence=e2e_retrieval_evidence,
        # ⭐ 侧车字段的初值: 必须是**列表**而不是 None ——
        #   节点里 `state.get("dispatch_log") or []` 依赖这一点,
        #   而"键存在但值是 None"是 AGENTS.md §11.2 记的那个坑。
        dispatch_log=[],
        citations=[],
        degradations=[],
        task_id=task_id,
        # ⭐ 受理人由入口显式指定(员工工作台)。空串 = 走通用 Q&A 路径。
        #   写成恒等赋值而不是"有值才写"是刻意的: 每轮 create_initial_state
        #   都会整体覆盖 checkpoint 里的同名键, 所以不带 employee_id 的
        #   通用对话会把它**清回空**, 不会残留上一轮员工身份。
        current_employee=employee_id,
        requested_employee="",
        handoff_hops=0,
        # ⭐ 每轮清空: state 更新是按键覆盖的, 不回传 = 保留上一轮的值 ——
        #   上一轮"转交被拒"的原因会漏到这一轮, 让界面显示一个不存在的拒绝。
        handoff_rejected_reason="",
        # ⭐ 同上款纪律: 主管追问是一次性事件(员工消费即清), 每轮入口清空,
        #   不让上一轮的追问漏进这一轮。
        consult_question="",
        status=status,
    )
