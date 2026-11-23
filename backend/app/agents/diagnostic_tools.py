"""
================================================================
模块名: diagnostic_tools.py
作用: 诊断 Agent 的 8 个工具定义（LangChain @tool）

设计思路:
  1. 为什么用 LangChain @tool 而非手写 function_calls？
     → LangChain Tool Calling 标准，create_tool_calling_agent 自动生成 schema
     → description 字段就是 LLM 看到的工具说明，必须精心撰写
  2. 三类工具的区分（架构层强制，非 prompt 约束）:
     → 自主执行: search_code / read_file / search_kb（Agent 直接调用）
     → 人工执行: query_db / search_log（返回 [WAITING_FOR_USER_INPUT] 标记，Agent 识别后停止循环）
     → 元工具: conclude / ask_user / give_up（控制诊断流程）
  3. 安全边界（query_db 阻断写操作）:
     → 即使 LLM 生成 DROP/DELETE 也被代码层拒绝（架构安全）
     → 不是 prompt 约束，是 if 拦截
  4. 安全边界（仓库根不可由 LLM 指定）:
     → search_code_tool / read_file_tool 曾把 repo_path 暴露为工具参数, 而
       file_path 的穿越校验**只管 file_path 不管 repo_path**: 换成
       repo_path="C:\\Users\\<user>\\.aws" 就能读进程能读的任何文件。
     → 现在仓库根固定为 settings.CODE_REPO_PATH, 模型既看不到也填不了。
       "让模型无法指定" 比 "校验它是否在允许列表里" 更不容易漏 ——
       允许列表需要有人记得写, 参数不存在则无需任何人记得。
  5. give_up 强制 reason：防 LLM 静默放弃（幻觉防护）
================================================================
"""

import json
import re

from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

from app.agents.evidence_injection import EvidenceOverride
from app.agents.retrieval_truth import EVIDENCE_UNRELIABLE, classify_retrieval_evidence
from app.utils.code_search import read_file_lines as _read_file_lines
from app.utils.code_search import search_code as _search_code

# ============================================================
# 自主执行工具（Agent 直接调用）
# ============================================================

@tool
def search_code_tool(query: str, repo_scope: str = "all", max_results: int = 10) -> str:
    """
    在代码仓库中搜索关键词（类名/方法名/接口路径/异常类名/错误码）。

    返回格式: JSON 字符串，list of {file_path, line_number, snippet, match_type}
    返回空 list 表示**确实没有匹配**。

    ⚠️ 搜索失败时返回 `[ERROR] 代码搜索失败: ...` 文本（**不是**空 list）——
       见下面 except 分支的说明。

    Args:
        query: 搜索关键词（必须是非空字符串）
        repo_scope: 仓库名过滤（如 "beijingRoastDuck"），"all" 表示全部
        max_results: 最大返回条数（默认 10）
    """
    try:
        # ⚠️ 仓库根目录**故意不是工具参数**: 它曾是 LLM 可填的 repo_path,
        # 于是 "repo_path=C:\\Users\\<user>\\.aws + file_path=credentials"
        # 能通过 read_file_tool 的全部校验(那条校验只管 file_path, 不管
        # repo_path 本身), 读到进程能读的任何文件 —— 不需要绕过任何权限。
        # 单租户部署下仓库只有一个(settings.CODE_REPO_PATH), 让模型无法
        # 指定根目录, 比"校验它是否在允许列表里"更不容易漏。
        results = _search_code(query, repo_scope=repo_scope, max_results=max_results)
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        # ⭐⭐ 2026-10-21 (方案 E8): 此前这里返回 json.dumps([]) ——
        #   与"确实没有匹配"**完全一样**, 两者不可区分。
        #
        #   后果: Agent 读到 [] 就得出结论"代码里没有这个东西",
        #   于是诊断报告写"未找到相关实现"。而真相是"搜索工具炸了"
        #   (仓库没配 / 路径不对 / 权限不足)。诊断报告于是**基于一个
        #   假否定**得出根因, 而用户照着它排查会走进死胡同 ——
        #   这是比"搜索失败"本身严重得多的一类错。
        #
        #   处置: 与 read_file_tool 的既有约定对齐, 用 [ERROR] 前缀的文本
        #   显式表达失败, 让"没搜到"与"没搜成"在 Agent 眼里可区分。
        return f"[ERROR] 代码搜索失败: {type(e).__name__}: {e}"


@tool
def read_file_tool(file_path: str, start_line: int, end_line: int) -> str:
    """
    读取代码文件的指定行范围（带行号）。

    Args:
        file_path: 相对仓库的文件路径（如 "src/main/java/.../Controller.java"）
        start_line: 起始行号（1-based）
        end_line: 结束行号（inclusive）

    Returns:
        带行号的代码文本（行号右对齐 4 字符）
    """
    try:
        # 仓库根固定为 settings.CODE_REPO_PATH, 不接受调用方指定(见 search_code_tool)
        return _read_file_lines(file_path, start_line, end_line)
    except FileNotFoundError as e:
        return f"[ERROR] 文件不存在: {e}"
    except Exception as e:
        return f"[ERROR] 读取失败: {type(e).__name__}: {e}"


def _kb_search(
    query: str,
    permitted_doc_ids: list | None,
    evidence_override: EvidenceOverride | None = None,
) -> str:
    """search_kb_tool 的真实实现。scope 由闭包注入, 不是参数。

    ⚠️ 必须是**同步**函数: DiagnosticAgent._search_kb_first 用 `tool.invoke()`
    同步调用它(KB 快速通道在进入 ReAct 循环之前跑)。若只给 StructuredTool 传
    `coroutine=`, langchain 会抛 "StructuredTool does not support sync
    invocation" —— 那条通道是用户可见的主路径, 崩了整个故障排查都进不去。
    ReAct 的 ToolNode 同样能调用同步工具(在线程池里跑), 所以同步实现两边通用。

    ⚠️ evidence_override 是**检索证据态注入档位**(E2E 用, 契约见
    app/agents/evidence_injection.py): 让这条 KB 通道与主检索口
    (retrieve_for_answer)看到**同一个**档位 —— 否则同一个请求里
    "主检索说半残、KB 快通道说健康", 判定会自相矛盾。
    """
    from app.retrieval.graph_rag import hybrid_retrieve

    try:
        # ⚠️ permitted_doc_ids **必填**: 漏传就是"不过滤", 而漏传曾经真的发生过 ——
        #   工具层拿不到 state 就干脆不传, 零权限用户因此拿到全量语料, 且
        #   hybrid_retrieve.py:110 会把结果**逐字拼进用户可见答案**(不经 LLM)。
        #   现在 scope 由 build_diagnostic_tools 在构造期闭包注入, 模型既看不到
        #   也无法覆盖它; 真正需要"不过滤"的调用方必须显式传 None。
        result = hybrid_retrieve(
            query, linked_entities=[], top_k=5, permitted_doc_ids=permitted_doc_ids
        )
        if evidence_override is not None:
            from app.agents.evidence_injection import apply_evidence_override

            result = apply_evidence_override(result, evidence_override, port="hybrid")
        merged = result.get("merged") or []
        if not merged:
            return "[KB_EMPTY] 知识库无匹配，请进入诊断取证模式"
        # ⭐⭐ 证据可信度（2026-11-23 · 「180 秒无追问」根因修复的第二半）
        #   检索"有命中"不等于"找到了答案"：语义路故障时，剩下的只是 BM25
        #   词面命中，它**不判断相关性**（能命中"报错""500"这类词）。
        #   ⇒ 这时**不许**把它当"知识库已匹配"交给上层直接结案，
        #     否则诊断 Agent 的 KB 快通道会把弱证据当成历史方案返回，
        #     图就永远挂不起来（前端只能空等）。
        #   ⇒ 打个标记，让上层（DiagnosticAgent.run）知道"这份命中不可信，
        #     必须进取证循环去问用户"，标记本身也让模型看得见。
        evidence = classify_retrieval_evidence(result)
        prefix = ""
        if evidence == EVIDENCE_UNRELIABLE:
            prefix = (
                "[KB_UNRELIABLE] 语义检索不可用，以下命中仅来自关键词匹配、"
                "未经相关性校验，不可作为结论依据；请进入取证模式向用户取证。\n"
            )
        lines = []
        for i, item in enumerate(merged, 1):
            source = item.get("source", "")
            content = (item.get("content") or "")[:300]
            lines.append(f"[{i}] ({source}) {content}")
        return prefix + "\n---\n".join(lines)
    except Exception as e:
        return f"[KB_ERROR] 检索失败: {type(e).__name__}: {e}"


class _SearchKbInput(BaseModel):
    """只暴露模型可填的字段 —— permitted_doc_ids 故意不在这里。

    若把它写进 args_schema, 模型就能把 scope 改成 [] 或 None 来"优化"检索。
    实测 (langchain 1.4.2): 未知键被静默丢弃、闭包值胜出, 所以模型填了也无效,
    但让它看不见比让它填了无效更清楚 —— 工具签名本身就是文档。
    """

    query: str = Field(description="搜索查询")


def build_search_kb_tool(
    permitted_doc_ids: list | None,
    evidence_override: EvidenceOverride | None = None,
) -> StructuredTool:
    """构造带检索范围的 search_kb_tool。scope 在构造期闭包注入。

    ⭐⭐⭐ 为什么是**闭包函数**而不是 `functools.partial` (2026-10-29 修):
      之前这里写的是
          func=functools.partial(_kb_search, permitted_doc_ids=permitted_doc_ids)
      而 LangGraph 的 `ToolNode.__init__` 会为**每个**工具做
          _get_all_injected_args(tool) → get_type_hints(tool.func)
      (`typing.get_type_hints` 要求 func 是**真函数**, 它要读 func.__globals__ 才能
      解析标注; `functools.partial` 两样都没有)
      ⇒ 抛 `TypeError: functools.partial(...) is not a module, class, method, or function`
      ⇒ **诊断 Agent 的 ReAct 图永远建不起来**。

      ⭐ 而这个异常被 `_diagnose_with_agent` 的 `except Exception` 吞成一段
        "诊断模式启动失败" 的文案 ⇒ `waiting_for_user` 恒 False ⇒
        **图永远不会挂起** ⇒ HITL 诊断追问这条链路从来没真正工作过,
        而且**不会让任何既有测试变红**(症状是"用户看到一段错误文案",
        看起来像"模型答不上来")。

      ⇒ 闭包函数是**真函数**, `get_type_hints` 正常, 注入参数探测也正常。
      ⚠️ 别改回 partial —— 那条路只在"不进 ToolNode"的调用点(比如 bind_tools)上侥幸没事。
    """
    # ⭐ scope 取**快照**: 检索范围是**权限边界**, 必须是构造那一刻的值。
    #   之前 partial 抓的是**引用** —— 调用方事后改列表, 工具看到的范围会跟着变。
    #   ⚠️ `[]` 与 `None` 语义不同: `[]` = "对所有文档都无权",
    #   `None` = "不过滤"。所以**不能**用 `or None` 那种写法糊弄过去。
    scope = list(permitted_doc_ids) if permitted_doc_ids is not None else None

    def _search_kb(query: str) -> str:
        """搜索知识库(检索范围已在构造期绑定, 模型看不见也改不了)。"""
        return _kb_search(query, permitted_doc_ids=scope, evidence_override=evidence_override)

    return StructuredTool(
        name="search_kb_tool",
        description="搜索知识库（历史故障记录 + FAQ），返回相关条目。",
        args_schema=_SearchKbInput,
        func=_search_kb,
    )


def build_diagnostic_tools(
    permitted_doc_ids: list | None,
    evidence_override: EvidenceOverride | None = None,
) -> list:
    """诊断 Agent 的 8 件套, 其中 search_kb_tool 携带调用者的检索范围。

    这里是 scope 进入工具层的**唯一**入口: 范围在构造期绑定, 模型不可见、不可改。
    调用方(troubleshoot.py)有 state, 所以它必须把 scope 传进来; 工具层自己
    不再去猜"没有 state 就不过滤"。

    ⚠️ evidence_override 同理: 检索证据态注入档位也在构造期绑定,
      让诊断 KB 通道与主检索口看到同一个档位(契约见 evidence_injection.py)。
    """
    return [
        search_code_tool,
        read_file_tool,
        build_search_kb_tool(permitted_doc_ids, evidence_override=evidence_override),
        query_db_tool,
        search_log_tool,
        conclude_tool,
        ask_user_tool,
        give_up_tool,
    ]


# 兼容导出: 供 tools/registry.py 列举工具名与 DomainProfile 校验使用。
# ⚠️ 这里的 search_kb_tool 是**无范围**版本, 只用于"列出有哪些工具", 不应被直接
#    执行 —— 真实执行路径一律走 build_diagnostic_tools(scope)。
search_kb_tool = build_search_kb_tool(None)


# ============================================================
# 人工执行工具（Agent 生成指令，用户执行后贴回结果）
# ============================================================

_FORBIDDEN_DML_KEYWORDS = ["DROP", "DELETE", "UPDATE", "INSERT", "TRUNCATE", "ALTER", "MERGE", "CREATE", "GRANT", "REVOKE"]


@tool
def query_db_tool(sql: str, expected: str) -> str:
    """
    生成数据库查询指令（不直接执行）。Agent 输出指令，用户在数据库工具中执行后贴回结果。

    架构层安全: 只允许 SELECT，禁止 DML/DDL（即使 LLM 生成也被拦截）。

    Args:
        sql: SQL 查询语句（必须只读 SELECT）
        expected: 预期结果描述（用于让用户判断查询是否符合预期）

    Returns:
        指令文本（包含 [WAITING_FOR_USER_INPUT] 标记，Agent 看到此标记停止循环等待用户）
    """
    # 架构层安全：阻断写操作（不仅是 SELECT）
    sql_stripped = sql.strip().upper()
    sql_clean = re.sub(r'--[^\n]*', '', sql_stripped)  # 去掉注释
    sql_clean = re.sub(r'\s+', ' ', sql_clean)

    for forbidden in _FORBIDDEN_DML_KEYWORDS:
        # 检查是否以禁止词开头（允许子查询中含 SELECT，但顶层不允许写操作）
        if sql_clean.startswith(forbidden + " ") or sql_clean == forbidden:
            return f"[BLOCKED] SQL 含禁止关键字 '{forbidden}'。query_db 工具只允许 SELECT。{('[WAITING_FOR_USER_INPUT] 请修改 SQL 为只读查询', '')[1]}"

    # 不是 SELECT 开头的也阻断（防 EXEC/动态 SQL）
    if not sql_clean.startswith("SELECT") and not sql_clean.startswith("WITH"):
        return f"[BLOCKED] query_db 只允许 SELECT/WITH 查询语句，收到: {sql[:50]}"

    return (
        f"请执行以下 SQL 查询:\n```sql\n{sql}\n```\n\n"
        f"预期: {expected}\n\n"
        f"请将查询结果贴回给我。[WAITING_FOR_USER_INPUT]"
    )


@tool
def search_log_tool(keywords: str, time_window: str) -> str:
    """
    生成日志搜索指令（不直接执行）。Agent 输出指令，用户在日志平台执行后贴回结果。

    Args:
        keywords: 搜索关键词（如错误类名/traceId/业务ID）
        time_window: 时间范围（如 "2026-09-01 00:00~23:59"）

    Returns:
        指令文本（包含 [WAITING_FOR_USER_INPUT] 标记 + 降级指引）
    """
    return (
        f"请在日志平台搜索以下信息:\n\n"
        f"**关键词**: `{keywords}`\n"
        f"**时间范围**: `{time_window}`\n\n"
        f"如果日志平台查询不到、或日志已过保留期、或没有 traceId 无法精确定位，"
        f"请在回复中说明，我会标记为「未取证项」。\n\n"
        f"请将查询结果（或'查不到'说明）贴回给我。[WAITING_FOR_USER_INPUT]"
    )


# ============================================================
# 元工具（控制诊断流程）
# ============================================================

@tool
def conclude_tool(evidence_chain: str, root_cause: str, confidence: str, unverified: str) -> str:
    """
    生成最终诊断报告。诊断完成后调用（终止 ReAct 循环）。

    Args:
        evidence_chain: 证据链（每条证据带来源标注，如 "[代码] ClaimCaseController.java:2972 ..."）
        root_cause: 根因描述（一两句话）
        confidence: 置信度（high/medium/low）
        unverified: 未取证项（必填，不得为空。说明哪些维度未能取证）

    Returns:
        结构化 Markdown 报告（L1-L4 格式，根据 confidence 自动适配）
        [DIAGNOSTIC_ENDED] 标记，Agent 看到此标记停止循环
    """
    confidence_lower = confidence.lower().strip()

    if confidence_lower == "high":
        level = "L4 完整取证链"
    elif confidence_lower == "medium":
        level = "L3 根因结论"
    elif confidence_lower == "low":
        level = "L2 定位方向"
    else:
        level = "L1 信息不足"

    report = f"""## 故障定位报告（{level}）

### 根因（置信度: {confidence}）
{root_cause}

### 证据链
{evidence_chain}

### 修复建议（需人工执行，Agent 不执行写操作）
"""
    if confidence_lower == "high":
        report += "- [ ] [按证据链根因设计的修复方案]  风险: 待评估\n"

    report += f"""
### 未取证项
{unverified}

---
以上报告由诊断 Agent 自动生成。Agent 不执行任何写操作——所有写操作（如改数据、删数据、回滚、重启）需人工执行并经审批链。
[DIAGNOSTIC_ENDED]"""

    return report


@tool
def ask_user_tool(question: str) -> str:
    """
    向用户追问补全信息（当输入缺少可定位标识时调用）。

    Args:
        question: 追问内容（如 "请提供案件号/保单号/错误码"）

    Returns:
        追问文本（包含 [WAITING_FOR_USER_INPUT] 标记）
    """
    return f"{question}\n\n[WAITING_FOR_USER_INPUT]"


@tool
def give_up_tool(reason: str) -> str:
    """
    显式退出诊断循环（无法继续时）。Agent 不得静默放弃，必须说明原因。

    Args:
        reason: 退出原因（日志过期/无权限/线索不足等具体原因）

    Returns:
        退出确认 + 强制 reason 校验 + [DIAGNOSTIC_ENDED] 标记
    """
    if not reason or not reason.strip():
        return (
            "[WARNING] give_up 必须提供具体原因（如'日志已过期'或'无法访问代码仓'）。\n"
            "Agent 不得静默放弃——这会导致用户以为排查已完成。\n"
            "[DIAGNOSTIC_ENDED]"
        )
    return f"诊断已退出。原因: {reason}\n[DIAGNOSTIC_ENDED]"


# ============================================================
# 工具集导出
# ============================================================

DIAGNOSTIC_TOOLS = [
    search_code_tool,
    read_file_tool,
    search_kb_tool,
    query_db_tool,
    search_log_tool,
    conclude_tool,
    ask_user_tool,
    give_up_tool,
]
