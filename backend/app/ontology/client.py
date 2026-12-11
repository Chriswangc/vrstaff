"""
================================================================
模块名: app/ontology/client.py
作用: 对 NVIDIA Auto Ontology（AO）的**唯一** HTTP 传输层
级别: 知识库 · 本体
================================================================

设计思路:
  1. ⭐ **传输层不含业务语义**: 一个公开方法 = 一次 HTTP 往返, 返回
     `AoResponse`（状态码 + 头 + 原始字节）。「哪些状态码要翻译成什么」
     全部留给上层（`app/api/ontology.py`）—— 传输层一旦开始做映射,
     两条路就会各算一遍。
  2. ⭐ **不引新依赖**: 用 stdlib `urllib`。AO 调用是低频管理面调用,
     连接池带来的收益远小于「多一个依赖要审计」的成本。
  3. ⭐ **可注入的 transport**: 传进来的 `transport` 是一个
     `(method, url, headers, body, timeout) -> (status, headers, bytes)`
     纯函数 ⇒ 测试**不需要**真起 HTTP 服务就能覆盖全部错误映射
     （"自动化全打桩"这条纪律的落点）。
  4. ⚠️ **凭据只进 header, 不进任何输出**: 异常信息里只出现
     变量名与 URL, 绝不出现 token 值（`_redact`）。

⚠️ 为什么有两个 base url
------------------------
  AO 拆成两个服务: `auto-ontology`(:3001, **带 x-api-key 鉴权**) 与
  `ingestion-service`(:3002, **无鉴权**)。生成（ingest / semantic compile）
  走后者, 其余全走前者 ⇒ 走错 base 会得到"401/404 但看不出为什么"的假象。

抽象映射:
  `AoClient.request()` ──▶ transport ──▶ `AoResponse`
                          ▲ 注入点（测试用）

运行方式: 无独立入口。
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

#: 传输函数签名: (method, url, headers, body|None, timeout) -> (status, headers, bytes)
Transport = Callable[
    [str, str, dict[str, str], bytes | None, float],
    tuple[int, dict[str, str], bytes],
]

#: 公开网关的鉴权头（AO 的公开网关用 `x-api-key`）
AUTH_HEADER = "x-api-key"

#: AO 后端信任的私网身份头（AO 本身不鉴权, 网关替它鉴权）
USER_HEADER = "x-auto-ontology-user-id"

#: 凭据键名 —— 只用于**脱敏**, 值永远不进日志/异常
_SECRET_KEYS = frozenset({AUTH_HEADER.lower(), "authorization", "cookie", "password"})


class AoNotConfigured(RuntimeError):
    """AO 没配（缺 base url 或 token）—— 上层翻译成 503。

    ⚠️ 错误信息里**只有变量名**, 没有值。
    """


class AoUpstreamError(RuntimeError):
    """AO 不可达 / 超时 / 协议层失败 —— 上层翻译成 502。

    `status == 0` 表示"根本没拿到响应"（连接失败、超时、DNS 失败）。
    """

    def __init__(self, message: str, *, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class AoResponse:
    """一次 AO 往返的原始结果（**不做任何翻译**）。"""

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    content: bytes = b""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        """解析 JSON 体；不是 JSON ⇒ 抛 `ValueError`（由调用方决定怎么办）。"""
        return json.loads(self.text() or "null")

    def content_type(self) -> str:
        for key, value in self.headers.items():
            if key.lower() == "content-type":
                return value
        return ""


def _redact(headers: Mapping[str, str]) -> dict[str, str]:
    """把凭据头换成占位符（用于日志与错误信息）。"""
    out: dict[str, str] = {}
    for key, value in headers.items():
        out[key] = "***" if key.lower() in _SECRET_KEYS else value
    return out


def default_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, dict[str, str], bytes]:
    """stdlib `urllib` 实现（**唯一**真正出网的地方）。

    ⚠️ `urllib` 把 4xx/5xx 当成异常抛（`HTTPError`），但它们**是正常响应**
      —— 必须原样返回状态码与响应体，否则上层拿不到 AO 的 409/422 详情。
    """
    request = urllib.request.Request(url, data=body, method=method.upper())
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - base_url 是受信任配置
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as exc:
        # ⭐ 4xx/5xx 是**响应**, 不是故障 —— 原样上抛给上层做映射
        headers = dict(exc.headers.items()) if exc.headers else {}
        return exc.code, headers, exc.read()
    except urllib.error.URLError as exc:
        raise AoUpstreamError(f"AO 不可达: {exc.reason}") from exc
    except TimeoutError as exc:  # pragma: no cover - socket 超时的具体类型随平台
        raise AoUpstreamError("AO 调用超时") from exc
    except OSError as exc:
        raise AoUpstreamError(f"AO 连接失败: {type(exc).__name__}: {exc}") from exc


class AoClient:
    """AO 的 HTTP 客户端。

    :param base_url: AO 主服务地址（如 `http://localhost:3001`）
    :param ingestion_url: ingestion 服务地址（留空则由 base_url 推导）
    :param api_token: 服务账号 token（**只进 header**）
    :param user_id: AO 用户 id（zones 那组端点要它）
    :param timeout_s: 单次调用的墙钟预算
    :param transport: 注入的传输实现（测试用）
    """

    def __init__(
        self,
        *,
        base_url: str,
        ingestion_url: str = "",
        api_token: str = "",
        user_id: str = "",
        timeout_s: float = 30.0,
        transport: Transport | None = None,
    ) -> None:
        self._base_url = (base_url or "").rstrip("/")
        self._ingestion_url = (ingestion_url or "").rstrip("/")
        self._api_token = api_token or ""
        self._user_id = user_id or ""
        self._timeout_s = float(timeout_s)
        self._transport = transport or default_transport

    # ------------------------------------------------------------------
    # 配置态
    # ------------------------------------------------------------------

    @property
    def configured(self) -> bool:
        """配齐了就能调 AO（base url + token 都在）。

        ⚠️ 这是**能不能发请求**的判据, 不是**AO 是否可达**的判据 ——
          后者要真发一次（见 `app/ontology/service.py::status`）。
        """
        return bool(self._base_url and self._api_token)

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def user_id(self) -> str:
        return self._user_id

    @property
    def ingestion_base(self) -> str:
        """ingestion 服务地址（留空则按 `base_url` 的主机 + 3002 推导）。

        ⚠️ 推导是**兜底**, 不是契约: AO 的 compose 里两个服务端口固定
          (:3001 / :3002), 但有人把两者放不同主机时必须显式配
          `AO_INGESTION_URL` —— 推错了症状是"生成接口 404"。
        """
        if self._ingestion_url:
            return self._ingestion_url
        if not self._base_url:
            return ""
        parsed = urllib.parse.urlsplit(self._base_url)
        if not parsed.hostname:
            return ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port == 3001:
            port = 3002
        netloc = f"{parsed.hostname}:{port}"
        return f"{parsed.scheme}://{netloc}"

    # ------------------------------------------------------------------
    # 唯一出口
    # ------------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        raw_body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        base: str = "api",
        timeout: float | None = None,
    ) -> AoResponse:
        """发一次请求并返回原始响应。

        :param base: `"api"`（默认, 带鉴权）或 `"ingestion"`（无鉴权）
        :raises AoNotConfigured: 没配 base url / token
        :raises AoUpstreamError: 连不上 / 超时
        """
        if not self._base_url:
            raise AoNotConfigured("AO_BASE_URL 未配置")
        if base == "ingestion":
            root = self.ingestion_base
            if not root:
                raise AoNotConfigured("AO_INGESTION_URL 未配置且无法从 AO_BASE_URL 推导")
        else:
            if not self._api_token:
                raise AoNotConfigured("AO_API_TOKEN 未配置")
            root = self._base_url

        url = root + (path if path.startswith("/") else f"/{path}")
        if params:
            # ⚠️ `doseq=True`: AO 的 filter_* 参数是**多值**的（同一个 key 重复出现）
            cleaned = {k: v for k, v in params.items() if v is not None and v != ""}
            if cleaned:
                url = f"{url}?{urllib.parse.urlencode(cleaned, doseq=True)}"

        request_headers: dict[str, str] = {"Accept": "application/json"}
        body: bytes | None = None
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        elif raw_body is not None:
            body = raw_body
        if base != "ingestion":
            request_headers[AUTH_HEADER] = self._api_token
            if self._user_id:
                request_headers[USER_HEADER] = self._user_id
        if headers:
            request_headers.update(headers)

        budget = self._timeout_s if timeout is None else float(timeout)
        logger.debug(
            "[ontology.client] %s %s (headers=%s, timeout=%.1fs)",
            method.upper(),
            url,
            _redact(request_headers),
            budget,
        )
        status, resp_headers, content = self._transport(
            method.upper(), url, request_headers, body, budget
        )
        return AoResponse(status=status, headers=resp_headers, content=content)

    # ------------------------------------------------------------------
    # 便捷封装（只做「路径拼接」, 不做业务判断）
    # ------------------------------------------------------------------

    def get(self, path: str, **kwargs: Any) -> AoResponse:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> AoResponse:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> AoResponse:
        return self.request("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> AoResponse:
        return self.request("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> AoResponse:
        return self.request("DELETE", path, **kwargs)
