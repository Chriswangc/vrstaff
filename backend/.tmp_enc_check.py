"""临时：检查我改过的文件的编码 / BOM / 换行 / 替换字符。"""

import sys

FILES = [
    "tests/actions/test_workspace_server.py",
    "tests/actions/test_shell_server.py",
    "tests/_hermetic.py",
    "tests/_mcp_guard.py",
    "tests/conftest.py",
    "tests/test_extension_gate_guard.py",
    "tests/test_mcp_tool_discovery_cache.py",
    "scripts/dev/probe_extension_readonly_test_red.py",
]

BOM = b"\xef\xbb\xbf"
CRLF = b"\r\n"

bad = 0
for p in FILES:
    b = open(p, "rb").read()
    t = b.decode("utf-8")
    has_bom = b.startswith(BOM)
    crlf = b.count(CRLF)
    bad_char = "\ufffd" in t
    flag = "OK"
    if has_bom or crlf or bad_char:
        flag = "❌"
        bad += 1
    print(f"{flag} {p}: BOM={has_bom} CRLF={crlf} ufffd={bad_char}")

sys.exit(1 if bad else 0)
