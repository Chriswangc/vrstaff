"""自证红探针: 运行时 LLM HTTP 守卫**必须能红**。

做法: 临时在 `backend/tests/` 放一个 canary 测试文件 —— 它用
`httpx.MockTransport` 向一个**假外部** LLM URL（`api.minimax.cn`）发请求
（不发真网络请求, MockTransport 拦掉了）⇒ 运行时守卫应当**当场让它红**。

⚠️ canary 必须放在 `backend/tests/` 下 —— 因为守卫的接线在
   `tests/conftest.py` 里, 只对 tests/ 目录生效。

用法:
    python scripts/dev/probe_llm_http_guard_red.py
退出码: 0 = 守卫有效（canary 红了）; 1 = 守卫失灵（canary 没红）
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
CANARY = BACKEND_ROOT / "tests" / "test_zzz_llm_http_canary.py"

CANARY_SRC = '''"""⚠️ 自证红 canary —— 由 scripts/dev/probe_llm_http_guard_red.py 生成并自动删除。"""

import httpx


def test_fake_external_llm_request():
    """向一个「假外部」LLM 端点发请求 ⇒ 运行时守卫必须让本用例失败。"""

    def handler(request):
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        resp = client.get("https://api.minimax.cn/v1/chat/completions")
    assert resp.status_code == 200
'''


def main() -> int:
    CANARY.write_bytes(CANARY_SRC.encode("utf-8"))
    try:
        proc = subprocess.run(
            [
                str(BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"),
                "-m",
                "pytest",
                str(CANARY),
                "-q",
                "--no-header",
                "-p",
                "no:cacheprovider",
            ],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    finally:
        if CANARY.exists():
            CANARY.unlink()

    out = proc.stdout or ""
    err = proc.stderr or ""
    print(out[-4000:])
    if err.strip():
        print(err[-2000:])

    marker = "真的向 LLM 供应商发了请求"
    if proc.returncode != 0 and marker in out:
        print(f"\n✅ 守卫有效: canary 被运行时守卫打红（退出码 {proc.returncode}）")
        return 0
    print(
        "\n❌ 守卫失灵: canary 应当因 '真连 LLM' 被打红, "
        f"但退出码={proc.returncode}, 命中标记={marker in out}"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
