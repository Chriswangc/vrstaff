"""
=============================================================
`_llm_http_guard` — 运行时守卫: 测试**不得**真的向 LLM 供应商发请求
=============================================================

⭐ 为什么是**运行时**而不是静态

    静态判据（「这个文件执行了 agent ⇒ 可能真连」）只能回答「**结构上**
    可能连」, 回答不了「**这次**连没连」:

      · `SafetyComplianceAgent` 纯规则不调 LLM —— 但静态判据看不出「纯规则」
      · `KnowledgeAgent` 的高风险早退分支不调 LLM —— 静态判据也看不出「早退」
      · `TroubleshootingAgent` 真调 LLM —— 同一个类, 不同分支结论相反

    ⇒ 静态判据只能当**提交前的提示网**, 真正的裁决必须落在**实际发生的
      请求**上: 在 httpx 层拦一道, 记录「哪个用例发往了 LLM 供应商」。

⭐ 为什么拦在 httpx 层

    业务 LLM 出口虽然名义上是 `app.utils.llm::chat_invoke`, 但它下面还有
    langchain → openai SDK → httpx 一整条链, 且诊断 agent 的 react 循环
    还会绕过 `chat_invoke` 直接 invoke。
    ⇒ 拦 httpx 是**唯一**能覆盖「所有真发出去的 LLM 请求」的位置。

⭐ 判据

    · URL 路径像 LLM 端点（`/chat/completions` / `/completions` /
      `/messages` / `/responses` / `/embeddings`）
    · 且**不是**回环地址（`localhost` / `127.0.0.1` / `::1`）
      —— 本地假 LLM server（`scripts/dev/fake_llm_server.py`）是**允许**的,
         它不花额度、不依赖外部; 它走回环 ⇒ 不算违规
    ⇒ 命中即该用例失败（fail-closed）

⚠️ 与 `_mcp_guard` 同款分层: **逻辑住独立模块, conftest 只做接线** ——
   变异注册表里会有直接改测试文件的变异 ⇒ 探针与被测对象同生共死,
   变异一旦顺手删掉它, 变异就变成 no-op。
"""

from __future__ import annotations

from typing import Any

from tests._hermetic import _SEAM_TARGETS, SEAM_HTTP_SEND

EXEMPT_MARKER = "real_llm"

#: 路径里出现这些片段 ⇒ 这是 LLM 供应商的端点
_LLM_PATH_MARKERS = (
    "/chat/completions",
    "/completions",
    "/messages",
    "/responses",
    "/embeddings",
)

#: 回环地址 ⇒ 本地服务（假 LLM / Milvus / Neo4j）⇒ 不算违规
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"}

_current = {"nodeid": "<none>"}
_hits: list[tuple[str, str]] = []
_installed = False


def _is_llm_url(url: str) -> bool:
    low = url.lower()
    if not any(marker in low for marker in _LLM_PATH_MARKERS):
        return False
    host = low.split("//", 1)[-1].split("/", 1)[0].split(":")[0]
    return host not in _LOOPBACK_HOSTS


def install() -> None:
    """装 httpx 探针（幂等）。

    ⭐ 接缝目标**不在这里硬编码** —— 取自 `tests/_hermetic.py` 的接缝登记表
      （`SEAM_HTTP_SEND`）⇒ 「httpx 是出站 HTTP 的接缝」只有**一处**真相源。
      本守卫与 `hermetic(...)` 探针装的是**同一个**接缝。
    """
    global _installed
    if _installed:
        return
    try:
        import httpx
    except ImportError:  # pragma: no cover —— 裸环境没 httpx 就跳过
        return

    targets = _SEAM_TARGETS[SEAM_HTTP_SEND]
    orig_send = httpx.Client.send
    orig_asend = httpx.AsyncClient.send

    def _record(url: object) -> None:
        text = str(url)
        if _is_llm_url(text):
            _hits.append((_current["nodeid"], text))

    def send(self: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
        _record(getattr(request, "url", ""))
        return orig_send(self, request, *args, **kwargs)

    async def asend(self: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
        _record(getattr(request, "url", ""))
        return await orig_asend(self, request, *args, **kwargs)

    for target in targets:
        if target == "httpx.Client.send":
            httpx.Client.send = send  # type: ignore[method-assign]
        elif target == "httpx.AsyncClient.send":
            httpx.AsyncClient.send = asend  # type: ignore[method-assign]
    _installed = True


def begin(nodeid: str) -> None:
    """开一个新用例的账。"""
    _current["nodeid"] = nodeid


def check(nodeid: str, exempt: bool) -> str | None:
    """该用例是否真发过 LLM 请求？返回错误文案（None = 没问题）。"""
    if exempt:
        return None
    mine = [(n, u) for n, u in _hits if n == nodeid]
    if not mine:
        return None
    urls = sorted({u for _, u in mine})
    return (
        f"❌ 本用例**真的向 LLM 供应商发了请求**（{len(mine)} 次）⇒ "
        "测试的结论由额度决定, 不由代码决定（额度用尽 ⇒ 429 ⇒ 门禁红）。\n"
        f"  urls: {urls}\n"
        "  ⇒ 修法: 替身 `get_llm` 与 `chat_invoke`"
        "（同款做法见 tests/agents/test_retrieval_truth_guard.py）；\n"
        "  ⇒ 确实要真模型的用例请显式标 `@pytest.mark.real_llm`。"
    )


def hits() -> list[tuple[str, str]]:
    """全部命中记录（供调试）。"""
    return list(_hits)
