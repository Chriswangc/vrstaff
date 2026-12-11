"""
================================================================
本体语义层工具（**包自带**的只读 MCP server，stdio）
================================================================
为什么它在**包里**而不是内核里
------------------------------
  规约决策 25 的同款口径：「领域私有工具随包携带、绑给岗位」。
  本体（AO 旁路部署）是**这个垂类**接的东西 ⇒ 换垂类时这套工具整体不出现,
  内核一行不改。

  ⚠️ server id 刻意叫 `ao_semantic` 而不是 `ontology` ——
    `tests/test_domain_literal_scan.py` 会把包里声明的 server id / 名称
    算成**领域字面量**，产品代码里零容忍。叫 `ontology` 会让
    `app/api/ontology.py` 里的 `tags=["ontology"]` 之类直接红。
    （server id 越不像通用词，误伤产品代码的概率越低。）

它做什么（**全部只读**）
------------------------
  · `search_ontology_terms`  按关键词搜术语
  · `get_ontology_term`      读一个术语的详情
  · `describe_ontology_table`读一张表的语义层描述

⚠️ 信任模型与边界
------------------
  · 本脚本**只读、不写、不执行 SQL**（决策 Q4：agent 只读语义层、不跑 SQL）。
  · 凭据（`AO_API_TOKEN`）**只从进程环境读**（`toolbinding._base_env` 把进程
    环境透传给子进程）⇒ 不写进 `pack.yaml`（写进去会被 loader 的 `${VAR}`
    校验绑死，且等于把凭据声明进受版本控制的文件）。
  · ⚠️ **凭据永不进返回值 / 异常 / 日志**。
  · **自足**：只用 stdlib，不 import `app.*`（包可以被整体搬走）。

⚠️ 已知的上游事实（影响返回值，不是 bug）
----------------------------------------
  · `GET /api/sql-attributes` 是**全量列表、没有 term 过滤** ⇒
    本脚本不提供"按术语列 SQL 属性"的工具（不假装后端能筛）。
  · 术语的入参面**没有 synonyms**（AO 侧就没有这个字段）。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from mcp.server.mcpserver import MCPServer

srv = MCPServer("ao-semantic")

#: 单次返回的术语条数上限（防止把模型上下文撑爆）
MAX_TERMS = 20
#: 单次返回的字符上限（超了截断并明说截断了）
MAX_CHARS = 8000
#: 单次调用的墙钟预算（秒）。AO 不可达时**到点就放弃** ——
#: 没有这道闸，一个挂死的上游能把 MCP 调用拖到客户端的 300s 默认超时。
TIMEOUT_S = 20.0


def _base_url() -> str:
    return (os.environ.get("AO_BASE_URL") or "").strip().rstrip("/")


def _api_token() -> str:
    return (os.environ.get("AO_API_TOKEN") or "").strip()


def _not_configured() -> str:
    """没配就**如实说接不了**（而不是去连一个空地址）。"""
    missing = []
    if not _base_url():
        missing.append("AO_BASE_URL")
    if not _api_token():
        missing.append("AO_API_TOKEN")
    return (
        "本体服务未配置（缺 " + "、".join(missing) + "）—— 这台机器上接不了本体语义层。"
    )


def _get(path: str, params: dict[str, Any] | None = None) -> str:
    """发一次只读 GET，返回**给模型看的文本**。

    ⚠️ 任何失败都转成一句**可行动的中文说明**，不抛异常 ——
      抛出去模型只会看到一段堆栈，答不出"为什么查不到"。
    """
    base = _base_url()
    token = _api_token()
    if not base or not token:
        return _not_configured()

    url = base + (path if path.startswith("/") else f"/{path}")
    if params:
        cleaned = {k: v for k, v in params.items() if v is not None and v != ""}
        if cleaned:
            url = f"{url}?{urllib.parse.urlencode(cleaned, doseq=True)}"

    request = urllib.request.Request(url, method="GET")
    request.add_header("Accept", "application/json")
    request.add_header("x-api-key", token)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:  # noqa: S310 - base_url 是部署配置
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        # ⚠️ 不回显 token；只回状态码 + AO 的错误体前 300 字（够定位, 不够泄露）
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # noqa: BLE001 - 读不到错误体不影响主结论
            detail = ""
        return f"本体服务返回 {exc.code}（{path}）。{detail}".strip()
    except urllib.error.URLError as exc:
        return f"本体服务不可达（{exc.reason}）—— 查不了 {path}。"
    except TimeoutError:
        return f"本体服务调用超时（{TIMEOUT_S:.0f}s）—— 查不了 {path}。"
    except OSError as exc:
        return f"本体服务连接失败（{type(exc).__name__}）—— 查不了 {path}。"

    try:
        return json.dumps(json.loads(raw or "null"), ensure_ascii=False, indent=2)[:MAX_CHARS]
    except ValueError:
        return raw[:MAX_CHARS]


@srv.tool()
def search_ontology_terms(query: str, limit: int = 10) -> str:
    """在本体语义层里按关键词搜**术语**（只读）。

    **何时用**：用户问「这个业务概念在数据里叫什么」「有哪些跟 X 相关的指标/维度」。
    **怎么用**：传自然语言关键词；`limit` 1~20，缺省 10。
    **返回什么**：术语列表 JSON（含 `terms` / `total` / 各计数）。
    **出错怎么办**：返回「本体服务未配置」时，说明这台机器没接本体；
    返回「不可达 / 超时」时，说明本体服务此刻连不上 —— **不要编造术语**。
    """
    needle = (query or "").strip()
    if not needle:
        return "缺少要搜索的关键词。"
    capped = max(1, min(int(limit or 10), MAX_TERMS))
    return _get("/api/terms", {"query": needle, "limit": capped})


@srv.tool()
def get_ontology_term(term_id: str) -> str:
    """读一个**术语**的详情（只读）。

    **何时用**：`search_ontology_terms` 命中之后要看它的定义、负责人与认证状态。
    **怎么用**：传术语 id（`search_ontology_terms` 返回的每条里带）。
    **返回什么**：术语详情 JSON（`{"data": {...}}`）。
    **出错怎么办**：返回 404 说明该 id 不存在 —— 如实说"没这个术语", 别猜。
    """
    tid = (term_id or "").strip()
    if not tid:
        return "缺少术语 id。"
    return _get(f"/api/terms/{urllib.parse.quote(tid, safe='')}")


@srv.tool()
def describe_ontology_table(table_id: str) -> str:
    """读一张**表**在本体语义层里的描述（只读）。

    **何时用**：用户问「这张表是干什么的 / 有哪些列 / 列的含义」。
    **怎么用**：传表 id（`get_ontology_term` 的 `details.tables[].id` 里带）。
    **返回什么**：表详情 JSON（`{"data": {...}}`）。
    **出错怎么办**：返回 404 说明该 id 不存在；**不要**据此去猜表结构。
    """
    tid = (table_id or "").strip()
    if not tid:
        return "缺少表 id。"
    return _get(f"/api/tables/{urllib.parse.quote(tid, safe='')}/details")


if __name__ == "__main__":
    srv.run()
