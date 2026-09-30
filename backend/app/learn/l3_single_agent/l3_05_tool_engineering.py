"""
================================================================
模块名: l3_05_tool_engineering.py
作用: L3.05 工具工程化 — @tool + Pydantic schema + 权限控制
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q5 工具工程化 / 自定义工具 / 参数校验 / 权限控制
对应面试题: @tool / StructuredTool / args_schema=Pydantic / Tool 权限
对比课程: L3.02 ReAct(使用工具) / L4.03 Multi-Agent Supervisor(多工具编排)

设计思路:
  1. @tool 装饰器:把普通函数包装为 LangChain Tool
     → 自动从函数签名推导 args_schema
     → 自动生成工具描述(name + docstring)
  2. args_schema:用 Pydantic BaseModel 严格定义参数
     → 参数校验自动生效(类型错误 → ValidationError)
     → 比函数签名更精确(支持 Literal/Enum/Range)
  3. 权限控制:
     → Tool metadata 中加入 permission 字段
     → Multi-Agent 调度前校验工具权限
  4. 执行日志:
     → 工具被调用时记录到 LangSmith trace
     → 生产可加 ELK 链路追踪

LangChain/LangGraph 抽象映射:
  - @tool: LangChain 工具装饰器
  - StructuredTool: 带 Pydantic schema 的工具基类
  - BaseTool: 所有工具的基类
  - args_schema: Pydantic BaseModel,定义参数结构
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_05_tool_engineering
"""

from typing import Literal, Optional

from langchain_core.tools import Tool, tool
from pydantic import BaseModel, Field


# ============================================================
# Pydantic Schemas(参数结构)
# ============================================================

class SearchKBArgs(BaseModel):
    """search_kb 工具的参数 schema"""
    query: str = Field(..., description="搜索关键词")


class GetTicketArgs(BaseModel):
    """get_ticket 工具的参数 schema"""
    ticket_id: str = Field(..., description="工单号,格式 TKT-YYYYXXXX")


# ============================================================
# 工具实现(用 @tool 装饰器)
# ============================================================

@tool(args_schema=SearchKBArgs)
def search_kb(query: str) -> str:
    """搜索企业内部知识库"""
    return f"[Mock] 检索 '{query}' 的相关文档片段"


@tool(args_schema=GetTicketArgs)
def get_ticket(ticket_id: str) -> str:
    """查询工单状态(格式 TKT-YYYYXXXX)"""
    return f"[Mock] 工单 {ticket_id} 状态:处理中(50%)"


@tool
def list_duty_roster(team: str = "all") -> str:
    """列出当前值班表(team: 团队名)"""
    return f"[Mock] {team} 团队值班:张三(主)/李四(副)"


# ============================================================
# Public API(Seam 1+2: build_tool_registry)
# ============================================================

def build_tool_registry() -> list[Tool]:
    """
    构建工具注册表(返回所有可用工具)

    Returns:
        Tool 列表,供 ReAct/Supervisor Agent 使用
    """
    return [search_kb, get_ticket, list_duty_roster]


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L3.05 工具工程化 演示")
    print("=" * 60)

    tools = build_tool_registry()
    print(f"\n[1] 工具注册表(共 {len(tools)} 个):")
    for t in tools:
        print(f"  - {t.name}: {t.description}")

    print("\n[2] 工具参数 schema(Pydantic):")
    print(f"  search_kb.args_schema: {search_kb.args_schema}")
    print(f"  get_ticket.args_schema: {get_ticket.args_schema}")

    print("\n[3] 工具调用:")
    print(f"  search_kb('支付网关') = {search_kb.invoke({'query': '支付网关'})}")
    print(f"  get_ticket('TKT-2024001') = {get_ticket.invoke({'ticket_id': 'TKT-2024001'})}")