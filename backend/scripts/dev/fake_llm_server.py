"""
================================================================
脚本名: scripts/dev/fake_llm_server.py
作用: OpenAI 兼容的**假 LLM 服务**, 让 @llm 的 E2E 用例离线确定性运行

设计思路:
  现状 (docs/e2e-testing.md §7 第 2 项): 审批闭环 / 任务 DONE / SSE token
  三条链路是"全绿的测试 ≠ 链路是通的"里最关键的三条, 但它们**只能**在有
  真实 LLM key 时跑 —— CI 没有 key, 于是 CI 长期只能跑不含 LLM 的 23 条,
  最要命的接缝 (approve 之后到底有没有东西恢复执行) 无人看守。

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
from typing import Any

#: 假 LLM 自报身份。langchain-openai 会打 /v1/models 之外的路径,
#: 这里保持字段形状与真实端点一致即可, 不需要真模型。
MODEL_NAME = "fake-llm-e2e"


@dataclass
class ScriptedToolCall:
    """一条"当请求里出现 tools 里的这个名字, 就回这个 tool_call"的规则。

    args 为 None 表示"不带参数"(有些工具全可选)。
    """

    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)
    #: 只在该名称出现于 tools 时才生效; None = 匹配任意带 tools 的请求
    when_no_tool_name: str | None = None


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


def _match_script(
    scripts: list[ScriptedToolCall], tools: list[dict] | None
) -> ScriptedToolCall | None:
    """按 tool 名字匹配脚本。

    优先级: 显式 when_no_tool_name 的规则 > 第一个在 tools 里出现的规则。
    匹配不到返回 None (调用方回纯文本) —— **不要在这里抛错**, 那会把
    "脚本没覆盖" 变成一次 500, 排查成本远高于让它回落纯文本。
    """
    if not tools:
        return None
    names = [
        (t.get("function") or {}).get("name", "") for t in tools if isinstance(t, dict)
    ]
    named = {n for n in names if n}
    for script in scripts:
        if script.when_no_tool_name and script.when_no_tool_name in named:
            return script
    for script in scripts:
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


def _script_or_none(body: dict, scripts: list[ScriptedToolCall]) -> ScriptedToolCall | None:
    """选本步该回什么: 该工具已经在历史里被调过 → 收尾(纯文本)。"""
    script = _match_script(scripts, body.get("tools"))
    if script is None:
        return None
    if _already_called(body, script.tool_name):
        return None
    return script


def _text_content(text: str) -> dict:
    return {"role": "assistant", "content": text}


def _tool_call_message(script: ScriptedToolCall, call_id: str) -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": script.tool_name,
                    "arguments": json.dumps(script.args, ensure_ascii=False),
                },
            }
        ],
    }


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


def _derive_reply(body: dict) -> str:
    """无 tool_calls 时的兜底正文。

    用**最后一条 user 消息**做回声, 而不是固定串 —— 纯固定串也能过
    "token 非空" 断言, 但回声能让"模型确实看见了这句提问"这件事
    在用例出错时更容易被肉眼定位。
    """
    for msg in reversed(body.get("messages") or []):
        if msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return f"（假 LLM）已收到: {content.strip()[:80]}"
            break
    return "（假 LLM）ok"


class _Handler(BaseHTTPRequestHandler):
    # 由 FakeLLMServer 注入(见 FakeLLMServer.__init__ 的 type(...))
    scripts: list[ScriptedToolCall] = DEFAULT_SCRIPTS
    #: 记录收到的请求, 供用例断言"确实打到了假 LLM"(而非静默走了别的路)
    calls: list[dict] = []
    #: 最近一次请求体(流式路径要用 messages 兜底回声)
    last_body: dict = {}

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

        if body.get("stream"):
            self._stream_reply(script)
        else:
            self._send_json(self._blocking_reply(script))

    # ---- 两种响应形态 ----

    def _blocking_reply(self, script: ScriptedToolCall | None) -> dict:
        if script is not None:
            msg = _tool_call_message(script, f"call_{_completion_id()}")
            finish = "tool_calls"
        else:
            msg = _text_content(_derive_reply(type(self).last_body))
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
                                            script.args, ensure_ascii=False
                                        ),
                                    },
                                }
                            ],
                        }
                    ).encode("utf-8")
                )
                self.wfile.write(_sse_chunk({}, "tool_calls").encode("utf-8"))
            else:
                text = _derive_reply(type(self).last_body)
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

    def __init__(self, scripts: list[ScriptedToolCall] | None = None, port: int = 0):
        self._scripts = scripts if scripts is not None else list(DEFAULT_SCRIPTS)
        self._handler = type(
            "_BoundHandler",
            (_Handler,),
            {"scripts": self._scripts, "calls": [], "last_body": {}},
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
