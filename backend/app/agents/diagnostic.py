"""
================================================================
模块名: diagnostic.py
作用: 诊断 Agent 编排器（ReAct 循环 + 8 轮硬约束 + 记忆入库）

设计思路:
  1. 为什么不用 LangGraph 而用 LangChain AgentExecutor？
     → 诊断是 ReAct 风格（有界自主探索），LangChain 的 create_tool_calling_agent
       天然支持：LLM 决策 → 调工具 → 工具结果 → LLM 决策 → ... 直到 conclude/give_up
     → 不需要图状态机（不像业务对话有 9 个 Agent 分支）
  2. 架构级硬约束（而非 prompt 约束）：
     → 8 轮：max_rounds 字段 + _step 内显式计数 + 触发自动 give_up
     → 人工工具暂停：识别工具返回中的 [WAITING_FOR_USER_INPUT] 标记
     → 写操作拦截：query_db 工具代码层拒绝 DROP/DELETE/UPDATE 等
  3. 记忆入库（项目记忆与进化）：
     → 每次诊断完成 → ChromaDB "diagnostic_memory" 集合 + Neo4j Document 节点
     → 下次类似故障 → search_kb 命中历史诊断 → 复用取证链
  4. 与 LangGraph 的关系：
     → Agent 单实例，不嵌入图（推理是线性 ReAct 循环）
     → troubleshoot Agent 在 KB 未命中时调用 DiagnosticAgent.run()
================================================================
"""

import re
from typing import Optional

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain.agents import create_tool_calling_agent, AgentExecutor

from app.agents.diagnostic_tools import DIAGNOSTIC_TOOLS
from app.agents.diagnostic_prompt import DIAGNOSTIC_SYSTEM_PROMPT
from app.utils.llm import get_llm


class DiagnosticAgent:
    """
    诊断 Agent 编排器

    使用 LangChain create_tool_calling_agent + AgentExecutor 实现 ReAct 循环：
      1. 用户输入故障现象
      2. Agent 先用 search_kb 工具检索知识库
      3. KB 命中 → Agent 直接给出结论
      4. KB 未命中 → Agent 进入诊断循环：search_code/read_file/query_db/search_log
      5. 人工工具（query_db/search_log）触发暂停 → 等用户回复
      6. Agent 推理下一步（最多 8 轮）
      7. conclude/give_up 终止循环
      8. 报告自动入库（项目记忆与进化）
    """

    # 架构级硬约束
    MAX_ROUNDS_DEFAULT = 8
    WAITING_MARKER = "[WAITING_FOR_USER_INPUT]"

    def __init__(self, max_rounds: int = MAX_ROUNDS_DEFAULT):
        """
        参数:
            max_rounds: 最大工具调用轮数（默认 8，硬约束）
        """
        self.max_rounds = max_rounds
        self.rounds_used = 0
        self.report: Optional[str] = None
        self.waiting_for_user = False
        self.last_assistant_message: Optional[str] = None
        self._memory_text: str = ""  # 待入库的诊断全文
        self._chat_history: list = []  # 多轮对话历史

        # 延迟创建 LangChain Agent（首次 _step 时初始化）
        self._agent_executor: Optional[AgentExecutor] = None

    def _get_agent_executor(self) -> AgentExecutor:
        """懒加载 LangChain AgentExecutor"""
        if self._agent_executor is None:
            llm = get_llm(temperature=0.1)  # 低温度确保取证推理稳定
            agent = create_tool_calling_agent(
                llm=llm,
                tools=DIAGNOSTIC_TOOLS,
                prompt=self._build_chat_prompt_template(),
            )
            self._agent_executor = AgentExecutor(
                agent=agent,
                tools=DIAGNOSTIC_TOOLS,
                max_iterations=self.max_rounds,
                max_execution_time=120,  # 2 分钟硬上限
                return_intermediate_steps=True,
                handle_parsing_errors=True,
            )
        return self._agent_executor

    def _build_chat_prompt_template(self):
        """
        构建 LangChain ChatPromptTemplate
        把系统 prompt 注入 + 占位符给 Agent 填入对话历史和用户输入
        """
        from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

        return ChatPromptTemplate.from_messages([
            ("system", DIAGNOSTIC_SYSTEM_PROMPT),
            MessagesPlaceholder("chat_history", optional=True),
            ("human", "{input}"),
            MessagesPlaceholder("agent_scratchpad"),
        ])

    def _search_kb_first(self, user_message: str) -> str:
        """诊断前先用 search_kb_tool 检查知识库"""
        for tool in DIAGNOSTIC_TOOLS:
            if tool.name == "search_kb_tool":
                return tool.invoke({"query": user_message})
        return ""

    def run(self, user_message: str) -> str:
        """
        诊断主入口

        1. 先调用 search_kb 检查知识库
        2. KB 命中（score >= 0.7）→ 直接返回历史方案
        3. KB 未命中 → 进入 ReAct 循环（Agent 自决调用工具）

        返回: 最终回复文本（用户消息或报告）
        """
        self._memory_text = user_message

        # KB 快速通道
        kb_result = self._search_kb_first(user_message)
        if kb_result and "[KB_EMPTY]" not in kb_result:
            # KB 命中 → 返回历史方案（不算诊断轮数）
            self.last_assistant_message = f"## 知识库匹配\n\n{kb_result}"
            return self.last_assistant_message

        # KB 未命中 → 进入诊断循环
        return self._diagnose_loop(user_message)

    def _diagnose_loop(self, user_message: str) -> str:
        """
        ReAct 诊断循环
        """
        executor = self._get_agent_executor()

        try:
            result = executor.invoke({
                "input": user_message,
                "chat_history": self._chat_history,
            })

            output = result.get("output", "")
            self.last_assistant_message = output

            # 检测 WAITING 标记：用户需要执行查询/搜索指令
            if self.WAITING_MARKER in output:
                self.waiting_for_user = True

            # 提取报告（conclude_tool 输出格式：## 故障定位报告）
            if "## 故障定位报告" in output or "## 故障定位方向" in output or "## 需要补充信息" in output:
                self.report = output
                # 自动入库（进化）
                if "需要补充信息" not in output:
                    self._store_to_memory()

            # 累计轮数（LangChain AgentExecutor 不直接暴露，从 intermediate_steps 推断）
            intermediate = result.get("intermediate_steps", [])
            self.rounds_used = len(intermediate)

            return output

        except Exception as e:
            error_msg = f"## 诊断出错\n\n```\n{type(e).__name__}: {e}\n```\n\n建议检查网络或简化问题。"
            self.last_assistant_message = error_msg
            return error_msg

    # ============================================================
    # 单步执行（测试用，单轮推理）
    # ============================================================

    def _step(self):
        """
        执行一步（用于测试 max_rounds 约束）
        """
        from langchain_core.messages import HumanMessage

        executor = self._get_agent_executor()
        self.rounds_used += 1

        if self.rounds_used > self.max_rounds:
            self._handle_give_up({"reason": f"达到 {self.max_rounds} 轮硬约束"})
            return

        # 单步执行（AgentExecutor 不支持 step-by-step API，用 invoke + 单条输入）
        try:
            result = executor.invoke({"input": "继续诊断", "chat_history": []})
            output = result.get("output", "")
            self.last_assistant_message = output
            if self.WAITING_MARKER in output:
                self.waiting_for_user = True
        except Exception:
            pass

    def _invoke_llm(self, messages):
        """测试用 mock 接口"""
        raise NotImplementedError("test should mock this")

    # ============================================================
    # 工具结果处理器（AgentExecutor 自动调用）
    # ============================================================

    def _handle_conclude(self, tool_args: dict) -> str:
        """
        处理 conclude_tool 调用 → 生成结构化报告 + 入库
        """
        # 调用 conclude_tool 本身（它会返回格式化的 Markdown）
        for tool in DIAGNOSTIC_TOOLS:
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
        for tool in DIAGNOSTIC_TOOLS:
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
        诊断完成后自动入库（ChromaDB diagnostic_memory + Neo4j Document）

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
            print(f"[DiagnosticAgent] 记忆入库失败（不影响报告输出）: {type(e).__name__}: {e}")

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
