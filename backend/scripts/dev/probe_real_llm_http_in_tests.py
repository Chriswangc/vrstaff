"""临时探针：在 HTTP 层拦截，跑指定测试文件，看**哪些测试真的发出了 LLM 请求**。

用途：静态判据（守卫）无法确定「执行了 agent」是否真会发请求 ⇒ 用运行时实证裁决。

用法:
    python scripts/dev/probe_real_llm_http_in_tests.py agents/test_highrisk_retrieval_return.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

LLM_HOST_HINTS = ("minimax", "deepseek", "openai.com", "anthropic", "dashscope", "moonshot")

HITS: list[tuple[str, str]] = []
_current = {"name": "<none>"}


class _Probe:
    """pytest 插件：记录真发往 LLM 供应商的 HTTP 请求。"""

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item, nextitem):  # noqa: ANN001, ANN201
        _current["name"] = item.nodeid
        yield

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):  # noqa: ANN001, ANN201
        print("\n===== 真 LLM HTTP 请求 =====")
        if not HITS:
            print("(无)")
        for name, url in HITS:
            print(f"  {name}  ->  {url}")


def _install_httpx_probe() -> None:
    import httpx

    orig_send = httpx.Client.send
    orig_asend = httpx.AsyncClient.send

    def _record(url: object) -> None:
        low = str(url).lower()
        if any(h in low for h in LLM_HOST_HINTS):
            HITS.append((_current["name"], str(url)))

    def send(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
        _record(request.url)
        return orig_send(self, request, *args, **kwargs)

    async def asend(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
        _record(request.url)
        return await orig_asend(self, request, *args, **kwargs)

    httpx.Client.send = send  # type: ignore[method-assign]
    httpx.AsyncClient.send = asend  # type: ignore[method-assign]


def _resolve(target: str) -> str:
    p = Path(target)
    if p.exists():
        return str(p)
    candidate = BACKEND_ROOT / "tests" / target
    if candidate.exists():
        return str(candidate)
    return target


def main() -> int:
    targets = sys.argv[1:]
    if not targets:
        print("用法: probe_real_llm_http_in_tests.py <test file> [...]")
        return 2
    _install_httpx_probe()
    args = ["-q", "--no-header", "-p", "no:cacheprovider", *(_resolve(t) for t in targets)]
    code = pytest.main(args, plugins=[_Probe()])
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
