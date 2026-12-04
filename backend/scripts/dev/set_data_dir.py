"""
把 backend/.env 的运行时数据根改成指定值（幂等，不动其他键与行尾）。

⚠️ 为什么要字节级处理:
   本机 backend/.env 是**混合行尾**(实测 61 个 CRLF + 11 个 LF)且**带 UTF-8 BOM**。
   - 整篇 split("\r\n") / join("\r\n") 会给那些 LF 行加上多余的 \r;
   - 纯文本读写会把 BOM 吃掉。
   所以这里按"行 + 原始行尾"逐行处理, 只改目标那一行, 其余**逐字节不动**。

用法:
    python scripts/dev/set_data_dir.py [C:/vrstaff-data]
"""
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parents[2] / ".env"
KEY = "VRSTAFF_DATA_DIR"
VALUE = sys.argv[1] if len(sys.argv) > 1 else "C:/vrstaff-data"

raw = ENV.read_bytes()
bom = b""
if raw.startswith(b"\xef\xbb\xbf"):
    bom, raw = raw[:3], raw[3:]

text = raw.decode("utf-8")
lines = text.splitlines(keepends=True)

# 该文件的主导行尾（追加新行时用；混合行尾下按 CRLF 优先）
crlf = sum(1 for ln in lines if ln.endswith("\r\n"))
lf = sum(1 for ln in lines if ln.endswith("\n") and not ln.endswith("\r\n"))
ending = "\r\n" if crlf >= lf else "\n"


def split_ending(line: str) -> tuple[str, str]:
    for e in ("\r\n", "\n", "\r"):
        if line.endswith(e):
            return line[: -len(e)], e
    return line, ""


out: list[str] = []
replaced = False
for line in lines:
    body, eol = split_ending(line)
    stripped = body.strip()
    if stripped.startswith(KEY + "=") and not stripped.startswith("#"):
        if not replaced:
            out.append(f"{KEY}={VALUE}{eol}")
            replaced = True
        continue
    out.append(line)

if not replaced:
    if out and not out[-1].endswith(("\n", "\r")):
        out[-1] = out[-1] + ending
    out.append(f"{KEY}={VALUE}{ending}")

ENV.write_bytes(bom + "".join(out).encode("utf-8"))

# 回读确认（并核对行尾/ BOM 没被破坏）
check = ENV.read_bytes()
bom_ok = check.startswith(b"\xef\xbb\xbf")
c2 = sum(1 for ln in check.decode("utf-8-sig").splitlines(keepends=True) if ln.endswith("\r\n"))
l2 = sum(1 for ln in check.decode("utf-8-sig").splitlines(keepends=True) if ln.endswith("\n") and not ln.endswith("\r\n"))
value = ""
for ln in check.decode("utf-8-sig").splitlines():
    if ln.strip().startswith(KEY + "="):
        value = ln.strip()
print(f"{ENV.name}: {value}  replaced={replaced}  BOM保留={bom_ok}  行尾 CRLF={c2} LF={l2}")
