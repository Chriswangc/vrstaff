"""
================================================================
模块名: knowledge.py
作用: 知识管家 Agent — 内部系统文档/配置/功能查询
级别: L0 工业基线（已生产可用）
对应 SPEC: US-01 知识查询（系统功能 / 配置 / 文档）
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q2.4 Document 对象的设计意义
对比课程: L1.06 自定义 Document Loader / L2.01 多级切片策略 / L3.02 ReAct

设计思路:
  1. knowledge vs business 边界:
     → knowledge: "系统有什么功能""怎么配置""这个参数是什么"
     → business: "业务流程怎么跑的""端到端链路是怎样的"
  2. 基于 GraphRAG 检索结果回答，不凭记忆编造
  3. Grounded-ReAct: 强制检索 → 可选多跳 → 检索无结果时诚实告知
  4. is_high_risk 兜底：检索为空时直接返回"未找到"提示，不强行生成

LangChain/LangGraph 抽象映射:
  - BaseAgent: 所有业务 Agent 的公共基类（langchain_core.runnables 风格）
  - AgentState (TypedDict): LangGraph StateGraph 共享状态
  - get_llm() → BaseChatModel 实例（provider 无关；当前 MiniMax，走 OpenAI 兼容端点）
  - llm.invoke([SystemMessage, HumanMessage]): BaseChatModel.invoke
  - grounded_retrieve(): GraphRAG 混合检索（向量 + BM25 + 图谱 + RRF）
  - 注: 此处未使用 LCEL 链式（与 L0 工业代码风格保持一致；L1+ 才升级到 LCEL）
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.answer_prompt import build_answer_prompt, no_result_text
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.retrieval.graph_rag import grounded_retrieve
from app.utils.llm import chat_invoke, get_llm

# ⭐ 答案 prompt 统一模板 (2026-10-21, 方案 D3):
#   此前这里是**一份独立的 SYSTEM_PROMPT 常量**, 与 business/claim/troubleshoot
#   的三份形状一样、内容微调 —— "严格基于上下文"与"上下文不足时诚实告知"
#   这两条硬规则在 4 份里各写一遍, 漏改一个就有某个 agent 不守。
#   现在: 契约与脚手架归 answer_prompt.build_answer_prompt (单一真相源),
#   这里只声明**领域人格与领域原则**。
KNOWLEDGE_PERSONA = (
    "企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询"
)
KNOWLEDGE_PRINCIPLES = (
    "系统功能类问题：列出功能模块、关键配置项、使用方式",
    "配置类问题：给出配置路径/参数名/默认值，标注来源文档",
    "权限类问题：说明申请流程和审批层级",
    "涉及内部系统架构细节时：建议参考技术文档库或架构设计文档",
)
KNOWLEDGE_OUTPUT_HINT = "基于文档，专业准确"


class KnowledgeAgent(BaseAgent):
    """知识管家 Agent"""

    name = "knowledge_agent"
    output_key = "knowledge"
    description = "内部系统文档/配置/功能查询"

    def __call__(self, state: AgentState) -> dict:
        """同步入口 (业务 Agent.__call__ 是同步的)"""
        # ⭐ with_producer: 记下"是知识管家写的 knowledge" (方案 E2)。
        #   放在 __call__ 这一层而不是模块级核心函数里, 是因为核心函数
        #   没有 self, 拿不到 output_key —— 而键必须来自**声明**,
        #   不能在这里再硬编码一遍 (那正是 troubleshoot.py 曾干的事)。
        return self.with_producer(state, _run_knowledge_sync(state))


# ⚠️ 原来的 `astream` 覆盖已删除 (ADR-0004)。
#   它做的是"先把完整答案生成完, 再按 4 字符切块 + sleep 5ms"—— 那是**模拟**
#   流式, 不是真流式; 而 LangGraph 根本不调它(探针实测), 所以它连模拟都算不上,
#   只是一段死代码。留着它会误导人以为 TTFT 靠它, 进而想去删 llm.py 里真正
#   撑起 on_chat_model_stream 的 `streaming=True`。真流式在 llm.py, 不在这里。


def _run_knowledge_sync(state: AgentState) -> dict:
    """知识 Agent 同步核心逻辑"""
    user_message = state["messages"][-1].content
    # ⚠️ AGENTS.md §11.2: state.get(k, default) 在键存在但值为 None 时
    #   仍返回 None, 直接传到 grounded_retrieve 会让 _recall_graph 内
    #   `for entity in linked_entities` 抛 'NoneType is not iterable'。
    #   必须 (state.get(k) or default)。守卫: tests/test_state_get_default_trap.py
    entities = state.get("entities") or []

    # 复用模块级导入 (get_llm / grounded_retrieve): 函数内重复延迟导入
    # 会遮蔽模块属性, 导致测试 patch.object(kn_mod, ...) 失效
    retrieval = grounded_retrieve(
        question=user_message,
        linked_entities=entities,
        top_k=5,
        # ⚠️ 三态语义，**不能**写 `or None`（曾经写错过，是活跃越权漏洞）:
        #   None = 无权限上下文的内部调用（不过滤，只有 KB 工具走这条）
        #   []   = 该用户对所有文档都无权 → 检索层过滤掉全部文档
        #   [..] = 白名单
        # `[] or None` 会把"零权限"改写成"不过滤"，方向与直觉相反:
        # 最该被拦住的零权限用户反而拿到全量语料，且不报错、不告警。
        # 详见 tests/test_permissions_semantics.py（三态的可执行定义）。
        permitted_doc_ids=state.get("permitted_doc_ids"),
        user_id=state.get("user_id") or None,
        user_roles=state.get("user_roles") or None,
    )

    if retrieval["is_high_risk"]:
        return {
            "agent_outputs": {
                # ⭐ 话术来自 profile (RoleSpec.no_result_text) —— 此前这里
                #   硬编码了一份, 而 profile 上那份是**僵尸字段**(没人读它)。
                #   两份一旦漂移, 改 profile 就不生效, 而没人发现。
                "knowledge": no_result_text("knowledge"),
            },
            "retrieval_results": retrieval,
        }

    llm = get_llm(temperature=0.1)
    prompt = build_answer_prompt(
        persona=KNOWLEDGE_PERSONA,
        principles=KNOWLEDGE_PRINCIPLES,
        context=retrieval["context_text"],
        question=user_message,
        output_hint=KNOWLEDGE_OUTPUT_HINT,
    )

    # ⚠️ 必须经 chat_invoke (业务 LLM 调用的唯一出口): 熔断 + 限流 +
    #    llm span 都在里面做。直接 llm.invoke() 的地方不会被计量、不会被保护。
    response = chat_invoke(
        llm,
        [
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ],
        node="knowledge_agent",
    )

    return {
        "agent_outputs": {"knowledge": response.content},
        "retrieval_results": retrieval,
    }
