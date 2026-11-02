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


from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

from app.agents.diagnostic_tools import DIAGNOSTIC_TOOLS

# ============================================================
# Builtin 工具: 五路混合检索 (graph_rag 的能力化封装)
# ============================================================

@tool
def search_knowledge_tool(query: str) -> str:
    """检索企业知识库（⚠️ 兼容导出，见 build_search_knowledge_tool）。

    **不要直接执行这个。** 它的检索范围固定为 None（不过滤），仅为
    `get_registry()` 的"工具名清单"存在。真实调用一律用
    `build_search_knowledge_tool(permitted_doc_ids)` —— 范围在构造期闭包注入。
    """
    return _search_knowledge_impl(query, None)


class _SearchKnowledgeInput(BaseModel):
    """只暴露模型可填的字段 —— 检索范围故意不在这里 (ADR-0002)。

    与 `diagnostic_tools._SearchKbInput` 同一套做法: 安全参数不写进 args_schema,
    模型就既看不到也改不了它。`tool_dispatch.build_dispatcher` 用
    `getattr(t, "func", None) or getattr(t, "_run", None)` 取原始可调用对象做
    签名检查, 所以**把范围写进 @tool 签名就等于交给了模型** ——
    安全性必须来自结构, 不能来自"记得别填"。
    """

    query: str = Field(description="检索问题")


def _search_knowledge_impl(query: str, permitted_doc_ids: list[str] | None) -> str:
    """search_knowledge_tool 的真实实现。scope 由闭包注入, 不是参数。"""
    try:
        from app.retrieval.graph_rag import hybrid_retrieve
        # ⚠️ 过去这里"故意不传" permitted_doc_ids, 并把它写成"全仓唯一合法传 None
        #   的地方"。实测该工具在 app/ 内**零调用方** —— 被当作唯一守卫的规则,
        #   守的是一条从不执行的代码路径; 而真正会执行的诊断工具却在漏传。
        #   现在范围走闭包注入: 模型填不了, "漏传"也不再是可能。
        #
        # ⚠️ 仍**不能**为了"统一风格"补 `or None` 或 `[]`：
        #   - 补 `[]` → 谁都检索不到，知识库工具恒空转
        #   - 在业务 Agent 侧补 `or None` → 零权限用户拿到全量语料（真实越权漏洞）
        res = hybrid_retrieve(
            question=query,
            linked_entities=[],
            top_k=5,
            permitted_doc_ids=permitted_doc_ids,
        )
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


def build_search_knowledge_tool(permitted_doc_ids: list[str] | None) -> StructuredTool:
    """构造带检索范围的知识检索工具。scope 在构造期闭包注入。

    ⭐⭐ 与 `diagnostic_tools.build_search_kb_tool` 同款修法 (2026-10-29):
      之前是 `functools.partial(...)`。
      那份工具进的是 `bind_tools`(只读 args_schema) ⇒ **侥幸没事**;
      但同一份写法在诊断工具那边进 `ToolNode` ⇒
      `get_type_hints(tool.func)` 抛 TypeError ⇒ 整个诊断链路建不起图。

      ⇒ 两处一起改成**闭包函数**: 真函数, `get_type_hints` 正常,
      而且**这颗哑弹**从此不存在 —— 哪天这个工具被送进 ToolNode/ReAct 也不会再炸。
    """
    # ⭐ scope 取**快照**: 检索范围是**权限边界**, 必须是构造那一刻的值。
    #   ⚠️ `[]` 与 `None` 语义不同: `[]` = "对所有文档都无权", `None` = "不过滤"。
    scope = list(permitted_doc_ids) if permitted_doc_ids is not None else None

    def _search_knowledge(query: str) -> str:
        """检索企业知识库(检索范围已在构造期绑定, 模型看不见也改不了)。"""
        return _search_knowledge_impl(query, permitted_doc_ids=scope)

    return StructuredTool(
        name="search_knowledge_tool",
        description=(
            "检索企业知识库。五路混合检索: 向量 + BM25 + 知识图谱 + 外部知识库"
            "(WeKnora/MCP/API 扩展源) → RRF 融合 → 重排。适用于任何"
            '"查资料/找文档/找配置/找流程"类问题。返回按相关度排序的 top-5 片段。'
        ),
        args_schema=_SearchKnowledgeInput,
        func=_search_knowledge,
    )


def builtin_tools() -> list:
    """内置工具: 诊断取证 8 件套 + 知识检索

    ⚠️ 这里列出的两个检索工具都是**无范围**实例(permitted_doc_ids=None),
    仅用于"列出有哪些工具"(describe_registry / get_registry 的用途)。
    **用户可达的检索路径不走这里** —— DiagnosticAgent 用
    `build_diagnostic_tools(state 的 scope)` 构造带范围的工具集。
    这两个实例的 schema 里**没有** permitted_doc_ids, 所以模型即便想传也传不进来
    (ADR-0002: 安全性来自结构, 不来自纪律)。
    """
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
