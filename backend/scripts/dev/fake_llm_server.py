"""
================================================================
脚本名: scripts/dev/fake_llm_server.py
作用: OpenAI 兼容的**假 LLM 服务**, 让 @llm 的 E2E 用例离线确定性运行

设计思路:
  现状 (docs/e2e-testing.md §7 第 2 项): 审批闭环 / 任务 DONE / SSE token 三条链路是"全绿的测试 ≠ 链路是通的"里
  最关键的三条, 但它们**只能**在有真实 LLM key 时跑 —— CI 没有 key, 于是
  CI 长期只能跑不含 LLM 的那部分, 最要命的接缝
  (approve 之后到底有没有东西恢复执行) 无人看守。

  本模块提供最小可用的 OpenAI 兼容端点, 由 conftest 起在**子进程内**,
  通过 LLM_BASE_URL 指向它。三个必须支持的能力 (缺一个, 对应用例就假红):
    1. 非流式 /v1/chat/completions —— 普通作答、intent 分类
    2. 流式 (stream=true) SSE —— 真流式用例的 token 增量断言
    3. tool_calls / function_calling —— supervisor 的 bind_tools 派单、
       以及 with_structured_output(method="function_calling") 的结构化输出
       (config.py: LLM_STRUCTURED_METHOD 默认就是 function_calling,
        因为 MiniMax 不支持 response_format —— 这个默认值让 stub 必须
        支持 function_calling 才能覆盖线上真实协议)

  行为策略: **按 tool 名字匹配脚本**, 匹配不到就回一个纯文本。
  脚本用 "tool 名 → 固定入参" 的表驱动 (见 ScriptedToolCall), 因为
  这些用例断言的是**状态机/审批/账本**, 不是答案文本 —— 答案越确定,
  断言越不可能漂。

⚠️ 为什么不用 mock 掉 app.utils.llm.get_llm: 那样做就又是进程内 TestClient
   了, 被测的链路(Lifespan / 真 HTTP / 真流式 / 真 MCP 子进程)全都绕开,
   等于把 E2E 降级成单测 —— 那正是本目录存在的理由。

运行方式 (一般不由人直接跑, 由 tests_e2e/conftest.py 的 fixture 拉起):
    cd backend && python scripts/dev/fake_llm_server.py --port 18099
================================================================
"""

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

#: 假 LLM 自报身份。langchain-openai 会打 /v1/models 之外的路径,
#: 这里保持字段形状与真实端点一致即可, 不需要真模型。
MODEL_NAME = "fake-llm-e2e"

#: ⭐⭐ 排障链路的**触发口令** (2026-10-29 加, 批次 8-E)。
#:
#:   为什么需要它: HITL 诊断门要靠**意图分流**才进得去 ——
#:   同一个节点, 问"报销流程"与问"服务报错怎么排查"必须去不同的下游。
#:   假 LLM 若对所有提问都回同一个 tool_call ⇒ 诊断路径**结构性不可达**。
#:
#:   ⭐ 为什么是**一个不可能自然出现的口令**而不是"排查"这种词:
#:   条件剧本一旦命中就会改变**意图分类** —— 若用常见词,
#:   将来任何一条恰好含这个词的用例都会被悄悄改道(症状极难定位)。
#:   口令式触发把影响面**锁死在这一条用例**上。
#:
#:   ⭐ 单一真相源: 这个常量由 `fake_llm_bridge.py` 写进端口文件,
#:   再由 globalSetup 放进 `E2E_DIAG_TRIGGER` 环境变量 ⇒ 用例侧**不复制**它。
DIAG_TRIGGER_TOKEN = "ERR-E2E-DIAG"

#: ⭐⭐ 内核（`app/kernel`）工具链的**条件口令**（2026-12-06 加，切片 1.7 前置）
#:
#:   内核的工具名与旧编排**完全不同**（knowledge_search / document_read /
#:   graph_query / ask_user / transfer_to_human）⇒ 旧剧本一条都匹配不上
#:   ⇒ 假 LLM 会**静默回落纯文本** ⇒ 离线档"看起来绿"，实际**根本没走工具**
#:   （症状与产品缺陷难以区分，与 2026-10-10「工具名拼错 → 风险闸失效」同族）。
#:
#:   ⭐ 口令纪律与 `DIAG_TRIGGER_TOKEN` 同款：纯 ASCII、≥8 字符、不含空格 ——
#:     中文词太容易与真实提问撞车，撞车后用例会**被悄悄改道**。
KERNEL_ASK_TOKEN = "ERR-E2E-ASK"
KERNEL_TRANSFER_TOKEN = "ERR-E2E-TRANSFER"
KERNEL_GRAPH_TOKEN = "ERR-E2E-GRAPH"
KERNEL_DOC_TOKEN = "ERR-E2E-DOC"

#: ⭐⭐ 弱证据标记 (2026-11-23 · 「检索半残」不许冒充命中)
#:
#:   后端 `app/agents/diagnostic_tools.py::_kb_search` 在「语义向量路故障 +
#:   只剩关键词路命中」时, 给工具返回值加这个前缀 ⇒ 上层
#:   (`app/agents/diagnostic.py::run`) 才会**跳过 KB 快通道**、继续走取证循环。
#:   ⇒ 这个字面量是「那条分支真的被走到过」的**唯一凭据**。
#:
#: ⚠️ 为什么这里**抄一份**而不是从产品模块 import:
#:   `diagnostic_tools` 在 import 期会拉起 langchain + app.config(读 .env),
#:   而假 LLM 的职责是"在**任何**后端环境里替掉真 LLM" —— 它自己起不来就全完了。
#:   ⇒ 只抄**标记字面量**, 并由 `frontend/e2e/hitl.spec.ts` 的
#:   「标记仍在后端源码里」断言把两份真相源钉在一起(抄了就漂会被抓到)。
KB_UNRELIABLE_MARKER = "[KB_UNRELIABLE]"


@dataclass
class ScriptedToolCall:
    """一条"当请求里出现 tools 里的这个名字, 就回这个 tool_call"的规则。

    args 为 None 表示"不带参数"(有些工具全可选)。
    """

    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)
    #: 只在该名称出现于 tools 时才生效; None = 匹配任意带 tools 的请求
    when_no_tool_name: str | None = None
    #: ⭐⭐ 只在**用户最后一条消息**含这个片段时才生效 (2026-10-29 加)。
    #:
    #:   为什么要它: 有些链路的入口是**按提问内容分流**的 ——
    #:   同一个节点, 问"报销流程"与问"报错怎么排查"要去**不同的下游**。
    #:   没有条件剧本时, 假 LLM 只能对所有提问回同一个 tool_call ⇒
    #:   其中一条链路**在浏览器层结构性不可达**(2026-10-29 实测:
    #:   HITL 诊断门零覆盖, 根因就是意图剧本无条件判成 knowledge)。
    #:
    #:   ⚠️ 匹配按**列表顺序**, 条件剧本必须排在无条件剧本**前面**;
    #:   条件不命中时要能**落回**后面的无条件剧本 —— 这就是
    #:   "加条件剧本但不改默认行为"的具体含义。
    when_user_text_contains: str | None = None

    #: ⭐⭐ 同一个工具被调过之后, 剧本**继续往后找**而不是就此收尾 (2026-11-23 加)。
    #:
    #:   为什么需要它: 诊断链路要**连着调两个工具** —— 先 `search_kb_tool`
    #:   (把知识库那条分支真走一遍), 再 `ask_user_tool` (向用户取证)。
    #:   而 `_script_or_none` 的旧语义是「第一个命中的剧本, 一旦被调过就回纯文本收尾」。
    #:
    #:   ⚠️ 那条旧语义对**员工工具循环**是对的(见 `_already_called` 的注释:
    #:     真实 LLM 看到工具结果就总结收尾), 所以**不能**改默认值。
    #:   ⇒ 用**显式开关**: 默认 False ⇒ 既有行为一字不变
    #:     (员工工具循环 / backend/tests_e2e 全部不受影响),
    #:     只有显式声明 advance_when_called 的剧本才会"往后找"。
    advance_when_called: bool = False


@dataclass
class ScriptedTextReply:
    """按**提示词**匹配的纯文本回复规则。

    ⭐ 为什么需要它（2026-10-22 加）：图谱抽取（`app/ingestion/extractor.py`）
    用的是**无 tools 的普通 invoke** —— 上面那套"按工具名匹配"永远命中不了 →
    假 LLM 只能回纯文本 → 抽取 JSON 解析失败 → **每一块都被跳过** →
    抽取零产出 → 摄取 `status=ok` 却图谱为空 → fullstack 档那条用例恒红。

    ⭐ 这类缺口的症状**极像产品缺陷**（"图谱抽取坏了"），真相却在测试基础设施里 ——
    与 2026-10-10 那次"工具名拼错 → 风险闸失效"同族。
    """

    #: 出现在 **system 提示词**里的特征串（用它识别"这条请求是干什么的"）
    marker: str
    #: 直接回的正文 —— 必须是调用方期待的**原文格式**（这里是抽取 JSON）
    text: str


def _extraction_marker() -> str:
    """抽取提示词的特征串。

    ⭐ 从**产品常量**取，不手抄 —— 手抄的产品字符串一改，假 LLM 就**静默失配**，
    症状是"抽取零产出"，看起来像产品坏了，实际是测试基础设施过期了。
    （延迟 import：避免这个脚本被 import 时就把 app 整包拉起来。）
    """
    from app.ingestion.extractor import EXTRACT_SYSTEM_PROMPT

    return EXTRACT_SYSTEM_PROMPT.splitlines()[0].strip()


def _diagnostic_marker() -> str:
    """诊断 Agent 提示词的特征串（与 `_extraction_marker` 同款纪律：从产品常量取）。"""
    from app.agents.diagnostic_prompt import DIAGNOSTIC_SYSTEM_PROMPT

    return DIAGNOSTIC_SYSTEM_PROMPT.splitlines()[0].strip()


#: 假 LLM 在**诊断**链路里回的内容。
#:
#: ⭐⭐ 关键点: 必须带上 `[WAITING_FOR_USER_INPUT]` 标记 ——
#:   它是 DiagnosticAgent 判定"要等用户补充信息"的**唯一依据**
#:   (app/agents/diagnostic.py::WAITING_MARKER)。
#:   没有它 ⇒ waiting_for_user 恒 False ⇒ 图**永远不会**挂起 ⇒
#:   interrupt() 这条路在浏览器层**结构性不可达**。
#:
#: ⭐ 还要带 "## 需要补充信息": DiagnosticAgent 只在正文含
#:   「## 故障定位报告 / ## 故障定位方向 / ## 需要补充信息」之一时
#:   才把正文当作**报告**收下(否则 report 为空 ⇒ 追问是空的)。
#:
#: ⭐ 标记从**产品常量**取(见 diagnostic.py), 不手抄 —— 手抄的产品常量
#:   一改, 假 LLM 就静默失配, 症状是"追问是空的", 看起来像产品缺陷。
_FAKE_DIAGNOSTIC_WAITING = (
    "## 需要补充信息\n\n"
    "当前证据不足以定位根因, 需要人工补充信息:\n"
    "- 故障发生时间段的**服务日志**片段\n"
    "- 最近一次**配置或发布变更**记录\n\n"
    "请把上面的信息贴回来, 我继续定位。\n\n"
    "[WAITING_FOR_USER_INPUT]"
)


#: 假 LLM 回的抽取结果。标签/关系必须取自 app.kg.schema 的白名单
#: （`extractor._validate` 会把不认识的标签丢掉、关系降级为 RELATES_TO）。
_FAKE_EXTRACTION_JSON = json.dumps(
    {
        "entities": [
            {"name": "运维平台", "label": "Product", "description": "承载监控与告警的核心平台"},
            {"name": "监控服务器", "label": "Feature", "description": "采集主机与业务指标的采集节点"},
            {"name": "Prometheus", "label": "Product", "description": "指标存储与查询系统"},
        ],
        "relations": [
            {"from": "运维平台", "to": "监控服务器", "type": "HAS_FEATURE"},
            {"from": "监控服务器", "to": "Prometheus", "type": "REQUIRES"},
        ],
    },
    ensure_ascii=False,
)

#: 默认的**提示词剧本**：覆盖"无 tools 的结构化文本产出"这类链路。
#:
#: ⚠️ 做成**工厂函数**而不是模块级常量：构造它要 import 产品模块取特征串，
#: 放在模块级会让"import 这个脚本"也依赖 app 能不能 import 成功 ——
#: 一个测试工具不该因为产品模块的依赖问题整个起不来。
def default_text_replies() -> list[ScriptedTextReply]:
    """默认的提示词剧本（每次构造 server 时现取特征串）。"""
    return [
        ScriptedTextReply(marker=_extraction_marker(), text=_FAKE_EXTRACTION_JSON),
        # ⭐ 诊断剧本 (2026-10-29): 让 HITL 诊断门在浏览器层**可达**。
        #   ⚠️ 它只命中"系统提示词是诊断 prompt"的请求 ——
        #   在此之前那条请求回的是**回声**(纯文本, 没有 WAITING 标记),
        #   于是 waiting_for_user 恒 False ⇒ 图永远不挂起。
        #   ⇒ 只影响诊断链路, 不碰其它任何链路(默认行为不变)。
        ScriptedTextReply(marker=_diagnostic_marker(), text=_FAKE_DIAGNOSTIC_WAITING),
    ]


#: 默认脚本: 覆盖三条 E2E 链路各自需要的派单决定。
#:
#: ⚠️ 工具名必须与**模型实际看到的名字**一致, 而那不等于源码里的函数名:
#:    MCP 工具装配时被加了命名空间前缀 `mcp_{server_label}_{tool}`
#:    (mcp_client.py:550), 模型看到的是 `mcp_finance_server_submit_reimbursement`。
#:    写裸名 finance 的 submit_reimbursement **不会报错**, 只是永远不命中
#:    → 回落纯文本 → 员工不调任何动作 → 没人卡审批 → 任务直接 DONE,
#:    用例于是报出"风险闸失效"这种完全指错方向的结论。
#:    (2026-10-10 实测连踩两次: 先写 finance_submit_expense, 后写裸名。)
#:    守卫见 backend/tests/test_fake_llm_scripts.py —— 它按**同一套前缀规则**
#:    展开真实工具名, 拼错与漏前缀都会红。
DEFAULT_SCRIPTS: list[ScriptedToolCall] = [
    # ============================================================
    # ⭐⭐⭐ 内核（`app/kernel`）工具链的剧本 —— 切片 1.7 的前置
    # ============================================================
    #
    #   ⭐ 为什么排在最前面: 内核的 agent 节点 bind 的就是这 5 个工具，
    #     匹配靠「工具名出现在请求的 tools 里」⇒ 命中哪条由**列表顺序**决定。
    #     放在最前面 = 内核请求**一定**先命中内核剧本，不会被旧剧本抢走。
    #
    #   ⚠️ 旧剧本（ask_knowledge / ask_troubleshoot / mcp_*）在**内核请求**里
    #     一个都匹配不上 ⇒ 顺序上互不干扰 ⇒ 旧链路的默认行为一字不变。
    #
    #   ⭐ `advance_when_called=True` 的理由: 内核是「模型一步 ↔ 工具一步」的
    #     循环 —— 第一步调 knowledge_search，第二步要**接着**看有没有别的工具
    #     该调（ask_user / graph_query / document_read）。
    #     默认语义是「同一个工具被调过 ⇒ 收尾纯文本」⇒ 那会让第二步永远回纯文本，
    #     条件剧本（ask_user 等）**永远不可达**。
    #     ⚠️ 这个开关只加在内核剧本上 ⇒ 旧链路的收尾语义不变。
    ScriptedToolCall(
        tool_name="knowledge_search",
        # ⭐ `{user_text}` 是**占位符**: 在 `_tool_call_message` 里替换成用户原话
        #   ⇒ 检索用的 query 与用户真的问的内容一致（否则 sources 事件会指向
        #   与问题无关的文档，引用面板看起来是坏的）。
        args={"query": "{user_text}"},
        advance_when_called=True,
    ),
    # 追问（触发内核的 `interrupt()` ⇒ 挂起 → 用户下一条消息恢复）
    ScriptedToolCall(
        tool_name="ask_user",
        args={"question": "请补充一下具体现象与出现时间。"},
        when_user_text_contains=KERNEL_ASK_TOKEN,
        advance_when_called=True,
    ),
    # 转人工（内核的 transfer_to_human）
    ScriptedToolCall(
        tool_name="transfer_to_human",
        args={"group_id": "", "reason": "用户要求人工"},
        when_user_text_contains=KERNEL_TRANSFER_TOKEN,
        advance_when_called=True,
    ),
    # 图谱查询（关系型事实）
    ScriptedToolCall(
        tool_name="graph_query",
        args={"question": "{user_text}"},
        when_user_text_contains=KERNEL_GRAPH_TOKEN,
        advance_when_called=True,
    ),
    # 文档深读
    ScriptedToolCall(
        tool_name="document_read",
        args={"doc_id": "", "chunk_offset": 0},
        when_user_text_contains=KERNEL_DOC_TOKEN,
        advance_when_called=True,
    ),
    # ⭐⭐⭐ 排障意图 (2026-10-29 加, 批次 8-E) —— **必须排在下面那条知识剧本前面**。
    #
    #   背景: HITL 诊断门(troubleshoot → diagnostic_gate → interrupt)在浏览器层
    #   **零覆盖**, 而且不是"没人写测试", 是**结构性不可达** ——
    #   本文件里的 intent 剧本**无条件**判成 knowledge ⇒ 诊断路径永远进不去。
    #   (这个缺口在 2026-10-29 用 Playwright 逐模块走查时被抓出来。)
    #
    #   ⚠️ 为什么是**条件**剧本而不是直接把默认改成 troubleshoot:
    #   默认剧本服务的是**其它所有**用例(检索/派单/落库),
    #   把它改掉会连带改变那些用例的行为 ⇒ 违反"只加条件剧本, 不改默认行为"。
    #   ⇒ 条件不命中时, 匹配会**落回**下面那条无条件剧本。
    #
    #   ⚠️ 为什么口令要长这样: 条件剧本命中后会改变**意图分类**,
    #   用常见词(如"排查")会让将来**恰好含这个词**的用例被悄悄改道,
    #   症状极难定位。口令把影响面锁死在这一条用例上。
    ScriptedToolCall(
        tool_name="IntentResult",
        args={
            "intent": "troubleshoot",
            "confidence": 0.95,
            "reason": "假 LLM: 提问带排障口令 ⇒ 判为故障排查(让链路进 diagnostic_gate)",
            "entities": [],
        },
        when_no_tool_name="IntentResult",
        when_user_text_contains=DIAG_TRIGGER_TOKEN,
    ),
    # ⭐⭐ supervisor 派单到排障 agent (同上, 必须排在 ask_knowledge 前面)。
    #   ⚠️ 工具名取自 **profile 声明**的 tool_name(it_support.py::TROUBLESHOOT),
    #   不是手抄 —— 手抄的名字改了, 假 LLM 会静默回落纯文本,
    #   症状是"派单没发生", 与产品缺陷难以区分。
    ScriptedToolCall(
        tool_name="ask_troubleshoot",
        args={},
        when_user_text_contains=DIAG_TRIGGER_TOKEN,
    ),
    # ⭐ intent 分类节点 (2026-10-10 加): tools 里出现 IntentResult 时,
    #   必须回**带 intent 的 tool_call**, 否则回落纯文本 →
    #   intent 节点拿不到分类结果 → 一律落 general_conversation 短路 →
    #   整条链里**没有检索节点** → 对话永远不发 sources 事件。
    #   症状极像"检索链路坏了", 真因只是分类这一步没喂对。
    #
    #   字段契约取自 app/agents/intent.py::IntentResult (intent/confidence/
    #   reason/entities), **不是猜的** —— 少字段会被 pydantic 校验拒掉,
    #   表现为 with_structured_output 返回 None, 同样是静默回落。
    #   confidence 给 0.95: 太低会被判定层当低置信度而拒收, 于是又落兜底分支。
    ScriptedToolCall(
        tool_name="IntentResult",
        args={
            "intent": "knowledge",
            "confidence": 0.95,
            "reason": "假 LLM 固定判为知识查询(让链路进检索节点)",
            "entities": [],
        },
        # ⭐ 用 when_no_tool_name 而不是裸 tool_name 匹配: IntentResult 是
        #   **结构化输出**用的名字(method="function_calling"), 与业务工具
        #   不同来源, 显式声明意图更清楚, 也避免将来出现同名工具时误配。
        when_no_tool_name="IntentResult",
    ),
    # supervisor 派单: 通用问题走知识管家
    ScriptedToolCall(tool_name="ask_knowledge", args={}),
    # 员工工具循环: finance 写业务系统 = EXTERNAL 动作(审批闭环的前置)
    # ⚠️ 带 mcp_ 命名空间前缀 —— 与模型看到的名字逐字一致
    ScriptedToolCall(
        tool_name="mcp_finance_server_submit_reimbursement",
        args={"employee_name": "张三", "amount": 899.0, "category": "餐饮费"},
    ),
    # 其余只读动作: 让需要它们的用例也能走到工具循环
    ScriptedToolCall(
        tool_name="mcp_finance_server_query_reimbursement_policy",
        args={"category": "餐饮费"},
    ),
    ScriptedToolCall(
        tool_name="mcp_finance_server_list_reimbursements", args={}
    ),
]


def _last_user_text(body: dict) -> str:
    """用户最后一条消息的纯文本。

    ⭐ 为什么取"最后一条": 多轮对话里第一条 user 消息可能是很早以前的提问,
    而剧本要匹配的是**当前这一轮**问的是什么。
    """
    for msg in reversed(body.get("messages") or []):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            return content
        break
    return ""


def _condition_holds(script: ScriptedToolCall, body: dict) -> bool:
    """这条剧本的**用户文本条件**是否成立。"""
    if not script.when_user_text_contains:
        return True
    return script.when_user_text_contains in _last_user_text(body)


def _match_script(
    scripts: list[ScriptedToolCall], tools: list[dict] | None, body: dict | None = None
) -> ScriptedToolCall | None:
    """按 tool 名字匹配脚本。

    优先级: 显式 when_no_tool_name 的规则 > 第一个在 tools 里出现的规则。
    匹配不到返回 None (调用方回纯文本) —— **不要在这里抛错**, 那会把
    "脚本没覆盖" 变成一次 500, 排查成本远高于让它回落纯文本。

    ⚠️ **条件剧本优先**: 带 `when_user_text_contains` 的剧本只在条件成立时
    参与匹配; 条件不成立就**跳过**, 让后面无条件的老剧本接管。
    """
    if not tools:
        return None
    body = body or {}
    names = [
        (t.get("function") or {}).get("name", "") for t in tools if isinstance(t, dict)
    ]
    named = {n for n in names if n}
    for script in scripts:
        if not _condition_holds(script, body):
            continue
        if script.when_no_tool_name and script.when_no_tool_name in named:
            return script
    for script in scripts:
        if not _condition_holds(script, body):
            continue
        if script.tool_name in named:
            return script
    return None


def _already_called(body: dict, tool_name: str) -> bool:
    """本轮对话历史里是否已经有**这个工具的调用结果**。

    ⭐ 这是假 LLM 必须有状态的原因 (2026-10-10 实测踩出来的):
    无状态的假 LLM 会对每一步都回同一个 tool_call, 于是员工工具循环
    永远不收敛 —— 真实表现是 `超出最大工具步数(8), 任务终止`。
    真实 LLM 的行为是"看到工具结果就总结收尾", 所以这里照抄它:
    一旦发现该工具已被调用过, 就改回纯文本, 让循环自然结束。

    ⚠️ 判定必须走 **tool_call_id → assistant.tool_calls** 这条链, 不能
    直接看 ToolMessage.name —— 实测 employees.py:506 构造的是
    `ToolMessage(content=..., tool_call_id=...)`, **没有 name 字段**,
    序列化后是 null。按 name 判会永远判成"没调过", 于是循环打满 8 步。

    为什么不用服务端全局计数器: 同一 pytest 进程会连着跑多个用例/多轮
    对话, 全局计数会把**上一次**对话的调用算到这一次头上, 于是第一步
    就收尾、动作压根不发生。判断必须基于**本次请求带回来的历史**, 那
    是模型自己看得见的东西, 也是真实 LLM 唯一能依据的东西。
    """
    # 收集 assistant 消息里已发出的 tool_call id → 工具名
    called_ids: dict[str, str] = {}
    for msg in body.get("messages") or []:
        if msg.get("role") != "assistant":
            continue
        for call in msg.get("tool_calls") or []:
            cid = str(call.get("id") or "")
            fname = ((call.get("function") or {}).get("name")) or ""
            if cid and fname:
                called_ids[cid] = fname

    # 出现 tool 结果即说明该调用已完成
    for msg in body.get("messages") or []:
        if msg.get("role") != "tool":
            continue
        cid = str(msg.get("tool_call_id") or "")
        name = msg.get("name") or called_ids.get(cid) or ""
        if name and (name == tool_name or tool_name.endswith(name)):
            return True
    return False


def _matching_scripts(
    scripts: list[ScriptedToolCall], tools: list[dict] | None, body: dict | None = None
) -> list[ScriptedToolCall]:
    """列出**全部**候选剧本, 顺序与 `_match_script` 的优先级完全一致。

    ⭐ 为什么要有"全部"而不是"第一个" (2026-11-23 加):
      `_match_script` 只回**第一个**命中, 于是"同一工具被调过 ⇒ 收尾"的语义
      让诊断链路**只调得动一个工具**。而诊断链路需要连着调两个
      (search_kb_tool → ask_user_tool)。
      ⇒ 这里把候选按同样的优先级**列全**, 由 `_script_or_none` 决定取哪个。

    优先级(与 `_match_script` 一字不差):
      1. 显式 `when_no_tool_name` 的规则
      2. 第一个出现在 tools 里的规则
    条件不成立的剧本直接跳过(与 `_match_script` 同纪律)。
    """
    if not tools:
        return []
    body = body or {}
    names = [
        (t.get("function") or {}).get("name", "") for t in tools if isinstance(t, dict)
    ]
    named = {n for n in names if n}
    candidates: list[ScriptedToolCall] = []
    for script in scripts:
        if not _condition_holds(script, body):
            continue
        if script.when_no_tool_name and script.when_no_tool_name in named:
            candidates.append(script)
    for script in scripts:
        if not _condition_holds(script, body):
            continue
        if script.tool_name in named:
            candidates.append(script)
    return candidates


def _script_or_none(body: dict, scripts: list[ScriptedToolCall]) -> ScriptedToolCall | None:
    """选本步该回什么: 该工具已经在历史里被调过 → 收尾(纯文本)。

    ⭐⭐ `advance_when_called` (2026-11-23 加) 是这里唯一的分支:
      · 默认 False ⇒ 与改前**逐字同义**: 第一个命中的剧本若已被调过, 就此收尾。
      · True ⇒ 这个剧本已被调过时**继续往后找**下一个候选
        (诊断链路要连着调 search_kb_tool → ask_user_tool)。
    """
    candidates = _matching_scripts(scripts, (body or {}).get("tools"), body)
    for script in candidates:
        if not _already_called(body, script.tool_name):
            return script
        if not script.advance_when_called:
            # 旧语义: 同一个工具被调过 ⇒ 收尾(纯文本), 不再派单。
            return None
    return None


def _text_content(text: str) -> dict:
    return {"role": "assistant", "content": text}


def kernel_tool_names() -> set[str]:
    """内核（`app/kernel/tools.py`）bind 的全部内置工具名。

    ⭐ **从源码 AST 抽取，不手抄** —— 手抄的名单会随内核演进悄悄过期，
      而过期的症状是「静默回落纯文本」，没有任何报错。
    """
    import ast
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "app" / "kernel" / "tools.py"
    try:
        tree = ast.parse(src.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError):  # pragma: no cover
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "_make"):
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            value = node.args[0].value
            if isinstance(value, str):
                names.add(value)
    return names


def _tool_call_message(script: ScriptedToolCall, call_id: str, body: dict | None = None) -> dict:
    """把一条剧本变成 assistant 的 tool_calls 消息。

    ⭐ 支持 `{user_text}` 占位符: 参数里写这个串, 运行时替换成**用户原话**。
      为什么需要: 内核的 `knowledge_search` 的 query 必须与用户真问的一致 ——
      否则检索会命中不相干的文档 ⇒ `sources` 事件指向错误的来源，
      引用面板看起来像坏了（而真因在测试基础设施里）。
    """
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": script.tool_name,
                    "arguments": json.dumps(
                        _fill_user_text(script.args, body), ensure_ascii=False
                    ),
                },
            }
        ],
    }


def _fill_user_text(args: dict[str, Any], body: dict | None) -> dict[str, Any]:
    """把参数里的 `{user_text}` 换成用户最后一条消息的纯文本。"""
    if not isinstance(args, dict):
        return args
    if not any(
        isinstance(v, str) and "{user_text}" in v for v in args.values()
    ):
        return args
    text = _last_user_text(body or {})
    out: dict[str, Any] = {}
    for key, value in args.items():
        if isinstance(value, str) and "{user_text}" in value:
            out[key] = value.replace("{user_text}", text)
        else:
            out[key] = value
    return out


def _completion_id() -> str:
    return f"chatcmpl-fake-{int(time.time() * 1000)}"


def _sse_chunk(delta: dict, finish_reason: str | None = None) -> str:
    """拼一个 OpenAI 兼容的流式 chunk。"""
    payload = {
        "id": _completion_id(),
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": MODEL_NAME,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _match_text_reply(
    body: dict, replies: list[ScriptedTextReply] | None
) -> ScriptedTextReply | None:
    """按 **system 提示词**里的特征串匹配纯文本剧本。

    ⭐ 为什么按 system 而不是 user：system 提示词是**契约**（"你是知识图谱构建专家…"），
    user 里是**待处理的数据**（每次都不同）。拿数据做匹配键 = 每次都要改剧本。

    匹配不到返回 None（调用方回默认正文）—— 与 `_match_script` 同样的纪律：
    **不要在这里抛错**，把"剧本没覆盖"变成一次 500，排查成本远高于让它回落。
    """
    if not replies:
        return None
    sys_text = "\n".join(
        str(m.get("content") or "")
        for m in (body.get("messages") or [])
        if isinstance(m, dict) and m.get("role") == "system"
    )
    if not sys_text:
        return None
    for rule in replies:
        if rule.marker and rule.marker in sys_text:
            return rule
    return None


def _derive_reply(body: dict, text_replies: list[ScriptedTextReply] | None = None) -> str:
    """无 tool_calls 时的兜底正文。

    顺序: **先看提示词剧本**，没有命中才回声。
    ⚠️ 顺序不能反 —— 回声是兜底, 剧本是契约:
    先回声的话, 抽取链路永远拿到"（假 LLM）已收到: …" → JSON 解析失败 →
    抽取零产出 → 症状像"图谱抽取坏了"。

    用**最后一条 user 消息**做回声, 而不是固定串 —— 纯固定串也能过
    "token 非空" 断言, 但回声能让"模型确实看见了这句提问"这件事
    在用例出错时更容易被肉眼定位。
    """
    rule = _match_text_reply(body, text_replies)
    if rule is not None:
        return rule.text
    for msg in reversed(body.get("messages") or []):
        if msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return f"（假 LLM）已收到: {content.strip()[:80]}"
            break
    return "（假 LLM）ok"


def _count_marker_in_messages(body: dict, marker: str) -> int:
    """本次请求里, 工具结果(以及任何消息)出现了几次该标记。

    ⭐ 为什么数「**模型看见的**」而不是「后端产生的」:
      标记是后端 `search_kb_tool` 的**返回值**, 后端自己不打印它(实测 grep=0)
      ⇒ 只有把它数在**下一次请求的 messages 里**, 才证明
      「那条分支真的被走到过, 而且结果真的回到了模型面前」。
    """
    if not marker:
        return 0
    count = 0
    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str) and marker in content:
            count += content.count(marker)
    return count


def _write_stats_file(path: str | None, stats: dict) -> None:
    """把统计写到文件(给浏览器级用例读)。

    ⚠️ 写失败**不许**影响假 LLM 本身: 它只是观测手段, 挂了也照样回剧本。
    """
    if not path:
        return
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


class _Handler(BaseHTTPRequestHandler):
    # 由 FakeLLMServer 注入(见 FakeLLMServer.__init__ 的 type(...))
    scripts: list[ScriptedToolCall] = DEFAULT_SCRIPTS
    #: 提示词剧本（按 system 提示词匹配 → 回纯文本；见 ScriptedTextReply）
    text_replies: list[ScriptedTextReply] = []
    #: 记录收到的请求, 供用例断言"确实打到了假 LLM"(而非静默走了别的路)
    calls: list[dict] = []
    #: 最近一次请求体(流式路径要用 messages 兜底回声)
    last_body: dict = {}
    #: ⭐ 本次运行的统计(工具调用计数 / 弱证据标记出现次数)
    stats: dict = {}
    #: 统计文件落盘路径(None = 不落盘)
    stats_path: str | None = None

    # ---- 基础设施 ----

    def log_message(self, fmt, *args):  # noqa: A003 - 覆盖父类, 静默访问日志
        pass

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _send_json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth_ok(self) -> bool:
        """key 随便收 —— 假 LLM 不做鉴权, 但**要求有**。

        ⚠️ 这里刻意要求 Authorization 存在: langchain-openai 在没有 key 时
        会先在客户端侧报错, 那样"假 LLM 可用"会被误读成"配置有问题"。
        收下即通过, 能确保请求真的走到了服务端。
        """
        return bool(self.headers.get("Authorization"))

    # ---- 路由 ----

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(
                {
                    "object": "list",
                    "data": [
                        {"id": MODEL_NAME, "object": "model", "created": 0,
                         "owned_by": "e2e"}
                    ],
                }
            )
            return
        self._send_json({"error": {"message": "not found"}}, status=404)

    def do_POST(self):  # noqa: N802
        """**body 只读一次**, 然后分流到流式/非流式响应。

        ⚠️ 踩过的坑: 早期版本让 do_POST 读一遍、响应构造里又读一遍, 流式分支
        读到的永远是空 body → 兜底回声退化成固定串。body 必须先落到
        type(self).last_body 再走响应分支。
        """
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json({"error": {"message": "not found"}}, status=404)
            return
        if not self._auth_ok():
            self._send_json(
                {"error": {"message": "missing Authorization"}}, status=401
            )
            return

        body = self._read_json()
        type(self).last_body = body
        tools = body.get("tools")
        script = _script_or_none(body, type(self).scripts)
        type(self).calls.append(
            {
                "stream": bool(body.get("stream")),
                "tools": [t.get("function", {}).get("name") for t in (tools or [])],
                "tool_name": script.tool_name if script else None,
            }
        )
        self._collect_stats(body, script)

        if body.get("stream"):
            self._stream_reply(script)
        else:
            self._send_json(self._blocking_reply(script))

    # ---- 统计(给浏览器级用例当证据用) ----

    def _collect_stats(self, body: dict, script: ScriptedToolCall | None) -> None:
        """把「这次请求里发生了什么」记进统计, 并在看到弱证据标记时喊一声。

        ⭐⭐ 为什么要统计「模型看见的标记」而不是「后端打了日志」:
          `KB_UNRELIABLE` 是**工具返回值**里的字面量, 后端自己从不打印它
          (实测 `grep KB_UNRELIABLE .backend.log` = 0) ⇒ 想证明
          「那条分支在浏览器这一轮里真的被走到过」, 唯一的凭据就是
          **它出现在下一次请求的 messages 里** —— 也就是模型真的看见了它。
        """
        stats = type(self).stats
        stats["requests"] = int(stats.get("requests") or 0) + 1
        if script is not None:
            calls = stats.setdefault("tool_calls", {})
            calls[script.tool_name] = int(calls.get(script.tool_name) or 0) + 1
        seen = _count_marker_in_messages(body, KB_UNRELIABLE_MARKER)
        if seen:
            total = int(stats.get("kb_unreliable_markers") or 0) + seen
            stats["kb_unreliable_markers"] = total
            samples = stats.setdefault("marker_samples", [])
            if len(samples) < 5:
                samples.append(
                    "".join(
                        str(m.get("content") or "")
                        for m in (body.get("messages") or [])
                        if isinstance(m, dict) and m.get("role") == "tool"
                    )[:200]
                )
            # ⚠️ 这行会进假 LLM 的 stdout ⇒ globalSetup 把它写进 .backend.log
            #   (统一加 [fake-llm] 前缀)。**出处必须写清楚**: 这不是后端打的,
            #   是测试替身看到的后端工具返回值。
            print(
                f"收到工具结果含 {KB_UNRELIABLE_MARKER} 标记 "
                f"(本轮 {seen} 次 / 累计 {total} 次) —— 该标记由后端 "
                f"app/agents/diagnostic_tools.py::_kb_search 产生",
                flush=True,
            )
        _write_stats_file(type(self).stats_path, stats)

    # ---- 两种响应形态 ----

    def _blocking_reply(self, script: ScriptedToolCall | None) -> dict:
        if script is not None:
            msg = _tool_call_message(
                script, f"call_{_completion_id()}", type(self).last_body
            )
            finish = "tool_calls"
        else:
            msg = _text_content(_derive_reply(type(self).last_body, type(self).text_replies))
            finish = "stop"
        return {
            "id": _completion_id(),
            "object": "chat.completion",
            "created": int(time.time()),
            "model": MODEL_NAME,
            "choices": [
                {"index": 0, "message": msg, "finish_reason": finish}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    def _stream_reply(self, script: ScriptedToolCall | None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            if script is not None:
                self.wfile.write(
                    _sse_chunk(
                        {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": f"call_{_completion_id()}",
                                    "type": "function",
                                    "function": {
                                        "name": script.tool_name,
                                        # 流式下 arguments 分片到达; 单片即可
                                        "arguments": json.dumps(
                                            _fill_user_text(
                                                script.args, type(self).last_body
                                            ),
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    ).encode("utf-8")
                )
                self.wfile.write(_sse_chunk({}, "tool_calls").encode("utf-8"))
            else:
                text = _derive_reply(type(self).last_body, type(self).text_replies)
                self.wfile.write(_sse_chunk({"role": "assistant"}).encode("utf-8"))
                # 逐字分片: 真流式用例断言的是"token 增量非空且能拼出正文",
                # 分片粒度太粗会让它测不到"多段拼接"这条真实路径
                for ch in text:
                    self.wfile.write(_sse_chunk({"content": ch}).encode("utf-8"))
                self.wfile.write(_sse_chunk({}, "stop").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # 客户端提前断开(SSE 场景常见) —— 不是错误, 静默收工
            pass


class FakeLLMServer:
    """线程化的假 LLM。`base_url` 直接喂给 LLM_BASE_URL。

    用法:
        with FakeLLMServer() as srv:
            env["LLM_BASE_URL"] = srv.base_url
    """

    def __init__(
        self,
        scripts: list[ScriptedToolCall] | None = None,
        text_replies: list[ScriptedTextReply] | None = None,
        port: int = 0,
        stats_path: str | None = None,
    ):
        self._scripts = scripts if scripts is not None else list(DEFAULT_SCRIPTS)
        self._text_replies = (
            text_replies if text_replies is not None else default_text_replies()
        )
        self._handler = type(
            "_BoundHandler",
            (_Handler,),
            {
                "scripts": self._scripts,
                "text_replies": self._text_replies,
                "calls": [],
                "last_body": {},
                # ⭐ 统计(默认空 dict —— 每个 server 实例一份, 不共享)
                "stats": {},
                "stats_path": stats_path,
            },
        )
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, daemon=True
        )

    # -- 生命周期 --

    def start(self) -> "FakeLLMServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "FakeLLMServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    # -- 对外 --

    @property
    def port(self) -> int:
        return self._httpd.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def calls(self) -> list[dict]:
        """收到的请求记录(断言"确实走了假 LLM")。"""
        return self._handler.calls

    @property
    def stats(self) -> dict:
        """本次运行的统计(工具调用计数 / 弱证据标记出现次数)。

        ⭐ 浏览器级用例拿它当**证据**: 「KB_UNRELIABLE 那条分支被走到过」
        在浏览器层唯一能观测到的凭据就是它(后端自己不打印那个标记)。
        """
        return self._handler.stats

    def reset_calls(self) -> None:
        self._handler.calls.clear()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="OpenAI 兼容的假 LLM (E2E 用)")
    ap.add_argument("--port", type=int, default=18099)
    args = ap.parse_args()
    srv = FakeLLMServer(port=args.port).start()
    print(f"[fake-llm] 监听 {srv.base_url} (Ctrl-C 退出)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.stop()
