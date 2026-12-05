"""
================================================================
模块名: learn/l5_typed_judgment/_impl/tool_catalog.py
作用: 判定层教学副本的工具目录 — 只读工具白名单的可读描述与签名
级别: L5 结构化判定 (判定层自足副本)

对应 SPEC: 工具唯一来源约定 (教学包内副本)
对比课程: L5.04 l5_04_tool_dispatch (调度演示)

设计思路:
  1. 为什么教学包要自带一份工具目录?
     → tool_dispatch.build_dispatcher() 需要"工具清单 + 工具签名"两个输入。
        产品侧它们来自 app/agents/tools/registry.py, 而那个模块会随产品
        重构被删 (切片 1 删四个业务 agent 与诊断 ReAct 链) ⇒ 判定层搬进
        教学包后必须自带一份, 否则教学包又依赖上了即将消失的产品层。
  2. 只收**只读**工具, 与 tool_dispatch.READ_ONLY_TOOLS 一致:
     含终止/挂起语义的工具 (conclude / ask_user / give_up) 不进判定调度。
  3. ⭐ 签名保持"裸 str / int":
     → 签名自动检测 (extract_closed_sets) 只认 Literal / list[Literal] / bool。
        现有工具都是裸 str ⇒ 自动检测为空, 闭集参数全靠手写 ArgSpec 兜住。
        这正是 L5.04 要教的"闭集参数从哪来"。
  4. 描述抄自产品侧同名工具的第一句 (措辞一致, 便于对照教学)。

LangChain/LangGraph 抽象映射:
  - get_registry() → 与 langchain_core 的 BaseTool 清单同位, 但这里只保留
    名字/描述/签名 —— 判定调度要的是"选项说明", 不是可执行工具
  - 签名的 Literal 检测 → 与 langchain 的 args_schema 生成同源:
    类型系统能表达的闭集, 就不用人写 ArgSpec

运行方式:
  python -m app.learn.l5_typed_judgment._impl.tool_catalog   # 打印工具目录

================================================================
"""

from __future__ import annotations

# ============================================================
# 只读工具的签名替身 — 只为签名自动检测, 不执行
# ============================================================


def search_code_tool(query: str, repo_scope: str = "all", max_results: int = 10) -> str:
    """在代码仓库中搜索关键词（类名/方法名/接口路径/异常类名/错误码）。"""
    raise NotImplementedError("教学副本里的签名替身, 不可执行")


def read_file_tool(file_path: str, start_line: int, end_line: int) -> str:
    """读取代码文件的指定行范围（带行号）。"""
    raise NotImplementedError("教学副本里的签名替身, 不可执行")


def search_kb_tool(query: str) -> str:
    """搜索知识库（历史故障记录 + FAQ），返回相关条目。"""
    raise NotImplementedError("教学副本里的签名替身, 不可执行")


def search_log_tool(keywords: str, time_window: str) -> str:
    """生成日志搜索指令（不直接执行）。用户执行后贴回结果。"""
    raise NotImplementedError("教学副本里的签名替身, 不可执行")


class _Tool:
    """最小工具描述对象 — 只需要 name / description / func 三个属性"""

    def __init__(self, name: str, description: str, func):
        self.name = name
        self.description = description
        self.func = func


_TOOLS = (
    _Tool(
        "search_code_tool",
        "在代码仓库中搜索关键词（类名/方法名/接口路径/异常类名/错误码）。",
        search_code_tool,
    ),
    _Tool(
        "read_file_tool",
        "读取代码文件的指定行范围（带行号）。",
        read_file_tool,
    ),
    _Tool(
        "search_kb_tool",
        "搜索知识库（历史故障记录 + FAQ），返回相关条目。",
        search_kb_tool,
    ),
    _Tool(
        "search_log_tool",
        "生成日志搜索指令（不直接执行）。用户执行后贴回结果。",
        search_log_tool,
    ),
)


# ============================================================
# Public API (与产品侧 registry 同形状)
# ============================================================


def get_registry(include_mcp: bool = True) -> list:
    """
    获取全部可用工具 (教学副本只有 builtin 一档)。

    ⚠️ MCP 工具不进判定调度: 它们的描述由远端 server 决定, 且本包不依赖
    产品侧的 extensions 表。
    """
    return list(_TOOLS)


def describe_registry(include_mcp: bool = True) -> list[dict]:
    """工具目录的可读描述 (调度问题用它当 Choice 的选项说明)"""
    return [
        {"name": t.name, "description": (t.description or "").strip()}
        for t in get_registry(include_mcp=include_mcp)
    ]
