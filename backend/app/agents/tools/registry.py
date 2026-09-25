"""
================================================================
模块名: registry.py
作用: 统一工具注册中心 — builtin @tool + MCP 动态工具的单一来源
级别: L0 工业基线 (Phase 2 工具生态核心)

设计思路:
  1. 为什么需要 registry 而不是各 agent 自带工具列表?
     → 工具是"能力", agent 是"角色"。同一能力 (检索) 可以被多个
       agent 复用; 一个 MCP 服务器的上下线也不该改 agent 代码。
       registry 让"能力清单"成为运行时可发现的数据, 而非硬编码。
  2. 命名空间隔离:
     → builtin 工具: 原名 (search_kb_tool / query_db_tool ...)
     → MCP 工具:    mcp_{server_id}_{tool_name} (多服务器同名工具共存)
     → 同名冲突时 builtin 优先 (本地实现确定性更高)
  3. 失败降级:
     → 单个 MCP 服务器不可达 → 该服务器的工具缺席, 不抛异常
     → extensions 表不可用 → MCP 段为空, builtin 恒在
     → 与 graph_rag 五路检索的降级哲学一致: 部分可用优于整体不可用

LangChain/LangGraph 抽象映射:
  - @tool / StructuredTool: BaseTool 统一接口 (name/description/args_schema)
  - bind_tools(tools): Phase 3 supervisor 与 subagent 的工具注入来源
  - MCP inputSchema → pydantic args_schema: 协议级 schema 复用

运行方式:
  python -m app.agents.tools.registry
================================================================
"""

from app.agents.diagnostic_tools import DIAGNOSTIC_TOOLS
from langchain_core.tools import tool


# ============================================================
# Builtin 工具: 五路混合检索 (graph_rag 的能力化封装)
# ============================================================

@tool
def search_knowledge_tool(query: str) -> str:
    """检索企业知识库。五路混合检索: 向量 + BM25 + 知识图谱 + 外部知识库
    (WeKnora/MCP/API 扩展源) → RRF 融合 → 重排。适用于任何"查资料/找文档/
    找配置/找流程"类问题。返回按相关度排序的 top-5 片段。"""
    try:
        from app.retrieval.graph_rag import hybrid_retrieve
        res = hybrid_retrieve(question=query, linked_entities=[], top_k=5)
        merged = res.get("merged", []) or []
        if not merged:
            return "[KB_EMPTY] 知识库未命中相关内容"
        parts = []
        for i, m in enumerate(merged[:5], 1):
            content = (m.get("content") or "").strip()
            source = m.get("source") or m.get("title") or "kb"
            parts.append(f"[{i}] ({source}) {content[:500]}")
        return "\n\n".join(parts)
    except Exception as e:
        # 检索链路任何一路失败都不该让工具炸掉 (graph_rag 内部已降级,
        # 这里兜底的是 registry 层面的意外)
        return f"[检索错误] {type(e).__name__}: {e}"


def builtin_tools() -> list:
    """内置工具: 诊断取证 8 件套 + 知识检索"""
    return [*DIAGNOSTIC_TOOLS, search_knowledge_tool]


# ============================================================
# MCP 动态工具 (从 extensions 表读启用的 MCP 服务器)
# ============================================================

def mcp_tools() -> list:
    """
    收集全部启用中的 MCP 服务器工具

    每个服务器独立降级: 一个挂了不影响其余服务器和 builtin。
    extensions 表本身不可用时静默返回 [] (builtin 恒可用)。
    """
    tools: list = []
    try:
        from app.api.extensions import list_enabled
        exts = [e for e in list_enabled() if e.type == "mcp"]
    except Exception:
        return []

    for ext in exts:
        try:
            from app.retrieval.mcp_client import mcp_tools_to_langchain
            tools.extend(mcp_tools_to_langchain(ext.config, server_label=ext.id))
        except Exception:
            continue
    return tools


# ============================================================
# Public API (Seam)
# ============================================================

def get_registry(include_mcp: bool = True) -> list:
    """
    获取全部可用工具 (builtin + MCP), 同名去重 (builtin 优先)

    Phase 3 的 supervisor bind_tools 与各 subagent 的工具子集都从这里取。
    """
    registry: dict[str, object] = {}
    for t in builtin_tools():
        registry[t.name] = t
    if include_mcp:
        for t in mcp_tools():
            registry.setdefault(t.name, t)
    return list(registry.values())


def describe_registry(include_mcp: bool = True) -> list[dict]:
    """registry 的可读描述 (调试/前端展示/测试断言用)"""
    out = []
    for t in get_registry(include_mcp=include_mcp):
        out.append({
            "name": t.name,
            "description": (t.description or "").strip(),
        })
    return out


if __name__ == "__main__":
    print("=" * 60)
    print("工具注册中心 (仅 builtin, MCP 需数据库与服务器在线)")
    print("=" * 60)
    for t in describe_registry(include_mcp=False):
        print(f"  {t['name']:24s} {t['description'][:50]}")
