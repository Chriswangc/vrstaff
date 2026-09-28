"""
================================================================
模块名: base.py
作用: Agent 基类 — 定义所有 Agent 的公共接口

设计思路:
  1. 为什么需要基类？
     → 9 个 Agent 有共同的模式：接收 State → 处理 → 返回 State
     → 基类强制统一接口，方便 LangGraph 编排
  2. 为什么用 __call__ 而不是 run()？
     → LangGraph 的节点函数签名是 (state) -> dict，__call__ 自然适配
================================================================
"""

from abc import ABC, abstractmethod
from app.graph.state import AgentState


class BaseAgent(ABC):
    """
    Agent 基类
    
    所有 Agent 必须实现 __call__ 方法，接收 State 返回部分 State 更新
    
    使用示例:
        class MyAgent(BaseAgent):
            name = "my_agent"
            description = "我的 Agent"
            
            def __call__(self, state: AgentState) -> dict:
                # 处理逻辑
                return {"agent_outputs": {"my_agent": "result"}}
    """
    
    # Agent 名称（用于日志和调试）
    name: str = "base"
    
    # Agent 描述
    description: str = "Base agent"
    
    @abstractmethod
    def __call__(self, state: AgentState) -> dict:
        """
        执行 Agent 逻辑
        
        参数:
            state: 当前 AgentState
        
        返回:
            部分 State 更新的字典（不需要返回完整 State）
            例如: {"intent": "product", "entities": [...]}
        """
        pass
    
    async def astream(self, state):
        """
        异步流式入口 (逐 chunk yield 回答内容).

        默认实现: 复用 __call__ 的完整结果, 按字符切块 yield,
        让 chat.py 的 astream_events 协议能逐 token 渲染。
        子类可覆盖为真流式 (llm.astream)。
        """
        import asyncio

        result = self.__call__(state)
        content = (result or {}).get("agent_outputs", {}).get(
            self.name.replace("_agent", ""), ""
        ) or (result or {}).get("final_answer", "")
        chunk_size = 4
        for i in range(0, len(content), chunk_size):
            yield content[i:i + chunk_size]
            await asyncio.sleep(0.005)

    def log(self, message: str):
        """统一日志输出"""
        print(f"[Agent:{self.name}] {message}")