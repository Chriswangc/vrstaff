"""
================================================================
模块名: diagnostic.py
作用: 诊断 Agent 编排器（ReAct 循环 + 8 轮硬约束 + 记忆入库）
级别: L0 工业基线（langgraph 1.x 版）

设计思路:
  1. 为什么用 LangGraph prebuilt 而不是 LangChain AgentExecutor？
     → langchain 1.x 已移除 AgentExecutor/create_tool_calling_agent（legacy API）
     → 官方继任者正是 langgraph.prebuilt.create_react_agent：同样是
       "LLM 决策 → 调工具 → 工具结果 → LLM 决策" 的有界自主探索循环，
       但多了图级能力（recursion_limit 死循环防护 / checkpoint / astream_events）
     → 面试采分点: AgentExecutor 是旧生态, 2025 起 LangChain 官方明确
       "agent = graph"，新项目一律用 LangGraph 表达 agent
  2. 架构级硬约束（而非 prompt 约束）：
     → 8 轮：recursion_limit = max_rounds*2+3（每轮=模型节点+工具节点各一步），
       触发 GraphRecursionError 即强制 give_up
     → 人工工具暂停：识别工具返回中的 [WAITING_FOR_USER_INPUT] 标记
     → 写操作拦截：query_db 工具代码层拒绝 DROP/DELETE/UPDATE 等
  3. 记忆入库（项目记忆与进化）：
     → 每次诊断完成 → 诊断记忆集合 + Neo4j Document 节点
     → 下次类似故障 → search_kb 命中历史诊断 → 复用取证链
  4. 与 LangGraph 主图的关系：
     → Agent 单实例，不嵌入主图（推理是线性 ReAct 循环）
     → troubleshoot Agent 在 KB 未命中时调用 DiagnosticAgent.run()
       （Phase 3 将收编为 troubleshoot subagent 的子图 + interrupt 真 HITL）
================================================================
"""

import logging
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.prebuilt import create_react_agent

from app.agents.diagnostic_prompt import DIAGNOSTIC_SYSTEM_PROMPT
from app.agents.diagnostic_tools import build_diagnostic_tools
from app.utils.llm import get_llm, metered_model

logger = logging.getLogger(__name__)


class DiagnosticAgent:
    """
    诊断 Agent 编排器

    使用 langgraph.prebuilt.create_react_agent 实现 ReAct 循环：
      1. 用户输入故障现象
      2. Agent 先用 search_kb 工具检索知识库
      3. KB 命中 → Agent 直接给出结论
      4. KB 未命中 → Agent 进入诊断循环：search_code/read_file/query_db/search_log
      5. 人工工具（query_db/search_log）触发暂停 → 等用户回复
      6. Agent 推理下一步（最多 8 轮，recursion_limit 硬约束）
      7. conclude/give_up 终止循环
      8. 报告自动入库（项目记忆与进化）
    """

    # 架构级硬约束
    MAX_ROUNDS_DEFAULT = 8
    WAITING_MARKER = "[WAITING_FOR_USER_INPUT]"

    def __init__(self, max_rounds: int = MAX_ROUNDS_DEFAULT, permitted_doc_ids: list | None = None):
        """
        参数:
            max_rounds: 最大工具调用轮数（默认 8，硬约束）
            permitted_doc_ids: 调用者可访问的文档白名单, 传给工具层的检索范围。
                None = 显式不过滤(仅限无用户上下文的内部调用, 例如评估 runner);
                []   = 对所有文档都无权; [..] = 白名单。

        ⚠️ 为什么不设默认值就等于"不过滤": 工具层曾经拿不到 state, 于是干脆不传,
           零权限用户因此拿到全量语料, 而结果被逐字拼进用户可见答案。
           scope 现在在构造期闭包注入工具, 模型看不见也改不了(见
           diagnostic_tools.build_diagnostic_tools)。
        """
        self.max_rounds = max_rounds
        self.permitted_doc_ids = permitted_doc_ids
        self.rounds_used = 0
        self.report: str | None = None
        self.waiting_for_user = False
        self.last_assistant_message: str | None = None
        self._memory_text: str = ""  # 待入库的诊断全文
        self._chat_history: list = []  # 多轮对话历史

        # 延迟创建 LangGraph ReAct Agent（首次 _diagnose_loop 时初始化）
        # ⭐ Any 标注: 懒建(create_react_agent 产物)或 None ——
        #   create_react_agent 的返回类型是局部导入, __init__ 里拿不到;
        #   精确联合标注留给 create_react_agent 调用点的局部变量
        self._agent: Any = None

        # 带检索范围的诊断工具集, **构造一次**。
        #
        # 刻意不复用模块级 DIAGNOSTIC_TOOLS: 那份是无范围版本, 只用于"列出工具名"。
        # 每个 DiagnosticAgent 都由 troubleshoot 节点按当前 state 新建, 所以
        # 闭包里的 scope 就是本轮对话的 scope。
        #
        # ⚠️ 必须在 __init__ 里建一次, 不能做成 @property: property 每次访问都
        #   重新构造, 于是 _get_agent / _search_kb_first / _handle_conclude /
        #   _handle_give_up 拿到的是**四个不同的闭包实例**。范围值虽然相同,
        #   但"本轮的检索范围"这件事就没有单一所有者了 —— 将来若某个工具
        #   持有状态(计数器/缓存), 四份实例会各记各的。
        self.tools = build_diagnostic_tools(self.permitted_doc_ids)

    def _get_agent(self):
        """懒加载 LangGraph ReAct Agent（编译后的 StateGraph）"""
        if self._agent is None:
            llm = get_llm(temperature=0.1)  # 低温度确保取证推理稳定
            # ⚠️ 套计量壳 (2026-10-21): ReAct 内部的模型调用是我们**看不见**的 ——
            #   create_react_agent 自己 bind_tools + invoke, 不经过 chat_invoke,
            #   于是既没有 llm span 也没有熔断保护。套壳之后:
            #   每次内部调用都落 span, 且上游挂死时会快速失败而不是把
            #   整个诊断拖到超时。
            #   兼容性已由 scripts/dev/probe_llm_span_coverage.py 的 [C] 实测。
            metered = metered_model(llm, node="troubleshooting_diagnostic")
            self._agent = create_react_agent(
                model=metered,
                tools=self.tools,
                prompt=DIAGNOSTIC_SYSTEM_PROMPT,
            )
        return self._agent

    def _search_kb_first(self, user_message: str) -> str:
        """诊断前先用 search_kb_tool 检查知识库（携带本轮检索范围）"""
        for tool in self.tools:
            if tool.name == "search_kb_tool":
                return tool.invoke({"query": user_message})
        return ""

    def run(self, user_message: str) -> str:
        """
        诊断主入口

        1. 先调用 search_kb 检查知识库
        2. KB 命中 → 直接返回历史方案
        3. KB 未命中 → 进入 ReAct 循环（Agent 自决调用工具）

        返回: 最终回复文本（用户消息或报告）
        """
        self._memory_text = user_message

        # KB 快速通道
        kb_result = self._search_kb_first(user_message)
        # ⭐⭐ "[KB_UNRELIABLE]" 也要**跳过**快通道（2026-11-23 · 「180 秒无追问」根因修复）：
        #   检索"有命中"不等于"找到了答案" —— 语义路故障时剩下的只是 BM25 词面命中，
        #   它不判断相关性（见 app/agents/retrieval_truth.py）。
        #   ⚠️ 以前这里只认 "[KB_EMPTY]"，于是"弱证据命中"被当成历史方案直接返回
        #     ⇒ waiting_for_user 恒 False ⇒ 图永远挂不起 ⇒ 前端只能空等。
        #   ⇒ 弱证据命中必须**继续走取证循环**，去问用户要现场信息。
        if kb_result and "[KB_EMPTY]" not in kb_result and "[KB_UNRELIABLE]" not in kb_result:
            # KB 命中 → 返回历史方案（不算诊断轮数）
            self.last_assistant_message = f"## 知识库匹配\n\n{kb_result}"
            return self.last_assistant_message

        # KB 未命中 → 进入诊断循环
        return self._diagnose_loop(user_message)

    def _diagnose_loop(self, user_message: str) -> str:
        """
        ReAct 诊断循环（LangGraph 编译图 + recursion_limit 死循环防护）
        """
        agent = self._get_agent()
        # 每轮诊断 = 模型节点 + 工具节点各一步；+3 给首尾余量
        config = {"recursion_limit": self.max_rounds * 2 + 3}
        input_messages = [*self._chat_history, HumanMessage(content=user_message)]

        try:
            result = agent.invoke({"messages": input_messages}, config=config)
            msgs = result.get("messages") or []
            output = msgs[-1].content if msgs else ""
            self.last_assistant_message = output

            # 轮数 = 工具消息数（一次工具调用产生一条 ToolMessage）
            tool_msgs = [m for m in msgs if isinstance(m, ToolMessage)]
            self.rounds_used = len(tool_msgs)

            # 检测 WAITING 标记：用户需要执行查询/搜索指令
            # 同时查最终输出和工具原文（LLM 复述标记或直接转发都算暂停）
            all_text = output + "".join(
                m.content for m in tool_msgs if isinstance(m.content, str)
            )
            if self.WAITING_MARKER in all_text:
                self.waiting_for_user = True

            # 提取报告（conclude_tool 输出格式：## 故障定位报告）
            if "## 故障定位报告" in output or "## 故障定位方向" in output or "## 需要补充信息" in output:
                self.report = output
                # 自动入库（进化）
                if "需要补充信息" not in output:
                    self._store_to_memory()

            return output

        except GraphRecursionError:
            # 架构级硬约束触发：强制 give_up，不允许静默继续
            return self._handle_give_up({"reason": f"达到 {self.max_rounds} 轮硬约束"})
        except Exception as e:
            error_msg = f"## 诊断出错\n\n```\n{type(e).__name__}: {e}\n```\n\n建议检查网络或简化问题。"
            self.last_assistant_message = error_msg
            return error_msg

    # ============================================================
    # 单步执行（测试用，单轮推理）
    # ============================================================

    def _step(self):
        """执行一步（用于测试 max_rounds 约束）"""
        self.rounds_used += 1

        if self.rounds_used > self.max_rounds:
            self._handle_give_up({"reason": f"达到 {self.max_rounds} 轮硬约束"})
            return

        try:
            output = self._diagnose_loop("继续诊断")
            self.last_assistant_message = output
        except Exception as exc:  # noqa: BLE001 - 降级不崩, 但必须吭声 (约定 #14)
            # ⚠️ 2026-11-04 (波次三): 裸 `except Exception: pass` 让诊断主循环
            #   "无声无息地停了" —— 用户看到的是追问戛然而止, 排障者什么都查不到。
            logging.getLogger(__name__).warning(
                "[diagnostic] 恢复轮诊断失败(保持上一条消息): %s: %s",
                type(exc).__name__, exc,
            )

    def _invoke_llm(self, messages):
        """测试用 mock 接口"""
        raise NotImplementedError("test should mock this")

    # ============================================================
    # 工具结果处理器（循环结束后由 _diagnose_loop 调用）
    # ============================================================

    def _handle_conclude(self, tool_args: dict) -> str:
        """
        处理 conclude_tool 调用 → 生成结构化报告 + 入库
        """
        # 调用 conclude_tool 本身（它会返回格式化的 Markdown）
        for tool in self.tools:
            if tool.name == "conclude_tool":
                report = tool.invoke(tool_args)
                self.report = report
                self.last_assistant_message = report
                self._memory_text += "\n\n" + report
                self._store_to_memory()
                return report
        return "[ERROR] conclude_tool 未注册"

    def _handle_give_up(self, tool_args: dict) -> str:
        """
        处理 give_up_tool 调用 → 强制 reason + 退出
        """
        for tool in self.tools:
            if tool.name == "give_up_tool":
                result = tool.invoke(tool_args)
                self.report = result
                self.last_assistant_message = result
                return result
        return "[ERROR] give_up_tool 未注册"

    # ============================================================
    # 记忆入库（项目进化）
    # ============================================================

    def _store_to_memory(self):
        """
        诊断完成后自动入库（诊断记忆集合 + Neo4j Document）

        通过 store_diagnosis_to_memory 函数实现，失败时静默（不影响 Agent 输出）
        """
        try:
            from app.agents.diagnostic_memory import store_diagnosis_to_memory
            store_diagnosis_to_memory(
                question=self._memory_text,
                report=self.report or "",
                confidence=self._extract_confidence(),
            )
        except Exception as e:
            # 记忆入库失败不影响报告输出是对的(记忆是增强, 不是主链路),
            # 但必须留日志: 否则"诊断记忆从不积累"完全无从察觉。
            logger.warning("[diagnostic] 记忆入库失败（不影响报告输出）: %s: %s",
                           type(e).__name__, e)

    def _extract_confidence(self) -> str:
        """从报告提取置信度"""
        if not self.report:
            return "unknown"
        if "置信度: high" in self.report or "L4" in self.report:
            return "high"
        if "置信度: medium" in self.report or "L3" in self.report:
            return "medium"
        if "置信度: low" in self.report or "L2" in self.report:
            return "low"
        return "unknown"
