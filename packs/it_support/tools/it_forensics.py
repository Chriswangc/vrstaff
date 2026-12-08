"""
================================================================
IT 取证工具（**包自带**的只读 MCP server，stdio）
================================================================
为什么它在**包里**而不是内核里
------------------------------
  规约决策 25：「**IT 取证工具移出内核**（搜代码、读文件、查库、搜日志），
  做成 IT 运维包自带的**只读** MCP server，同时示范『领域包可以带自己的工具』」。

  ⇒ 内核只认「领域无关」的工具；取证是**IT 领域特有**的 ⇒ 放进包。
  ⇒ 换垂类（HR / 财务）时，这套工具**整体不出现** —— 不改一行产品代码。

它做什么（**全部只读**）
------------------------
  · `search_code`     在代码仓里搜字符串（受限目录）
  · `read_source_file`读代码仓里的一个文件（受限目录）
  · `query_error_code`查 IT 知识库里的错误码（读包内的图谱种子）

⚠️ 目录边界（安全）
------------------
  代码仓根由环境变量 `VRSTAFF_CODE_ROOT` 注入（**模型不可填**，ADR-0002 的精神）：
  · 路径必须是绝对路径或相对于代码仓根；
  · 解析后必须仍在代码仓根内（防 `../` 穿越）；
  · 根没注入 ⇒ 工具**如实说接不了**（而不是去读任意路径）。

  包根由 `VRSTAFF_PACK_ROOT` 注入 ⇒ 查错误码时读包内的图谱种子。

⚠️ 信任模型
------------
  规约决策 52：领域包是**受信任配置**，包自带的 MCP server 脚本等同于代码。
  ⇒ 本脚本只读、不写、不联网。
================================================================
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from mcp.server.mcpserver import MCPServer

srv = MCPServer("it-forensics")

#: 单次搜索返回的最大命中数（防止把模型上下文撑爆）
MAX_HITS = 20
#: 单个文件读取的最大字节数
MAX_FILE_BYTES = 64 * 1024


def _code_root() -> Path | None:
    """代码仓根（环境变量注入；没注入 ⇒ 接不了这台机器上的代码仓）。"""
    raw = os.environ.get("VRSTAFF_CODE_ROOT", "").strip()
    if not raw:
        return None
    root = Path(raw).expanduser().resolve()
    return root if root.is_dir() else None


def _resolve_in_root(root: Path, candidate: str) -> Path | None:
    """把候选路径解析到 `root` 之内；越界 ⇒ `None`。

    ⚠️ 这是**唯一**的路径安全闸：包自带脚本仍可能被模型喂进 `../../etc/passwd`
    ⇒ 解析后必须仍在 root 内（用 `is_relative_to` 判，Python 3.9+ 有）。
    """
    raw = Path(candidate).expanduser()
    target = raw if raw.is_absolute() else (root / raw)
    try:
        resolved = target.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(root):
        return None
    return resolved


def _pack_root() -> Path | None:
    raw = os.environ.get("VRSTAFF_PACK_ROOT", "").strip()
    if not raw:
        return None
    root = Path(raw).expanduser().resolve()
    return root if root.is_dir() else None


@srv.tool()
def search_code(pattern: str, subdirectory: str = "") -> str:
    """在代码仓里搜字符串（只读）。

    **何时用**：用户问「这个报错来自哪段代码」「谁调了这个函数」这类要落到代码的问题。
    **怎么用**：传要搜的字面量（正则元字符按字面处理），可选 `subdirectory` 缩小范围。
    **返回什么**：命中列表，每条形如 `相对路径:行号: 该行内容`（最多 20 条）。
    **出错怎么办**：返回「未注入代码仓路径」时，说明这台机器上没有代码仓可搜。
    """
    root = _code_root()
    if root is None:
        return "未注入代码仓路径（VRSTAFF_CODE_ROOT）—— 这台机器上没有可搜的代码仓。"
    needle = (pattern or "").strip()
    if not needle:
        return "缺少要搜索的内容。"

    base = root
    if subdirectory:
        resolved = _resolve_in_root(root, subdirectory)
        if resolved is None or not resolved.is_dir():
            return f"目录不在代码仓内或不存在: {subdirectory!r}"
        base = resolved

    hits: list[str] = []
    needle_lower = needle.lower()
    try:
        for path in sorted(base.rglob("*")):
            if len(hits) >= MAX_HITS:
                break
            if not path.is_file():
                continue
            if path.suffix.lower() in {".pyc", ".png", ".jpg", ".zip", ".pdf"}:
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), start=1):
                if needle_lower in line.lower():
                    rel = path.relative_to(root).as_posix()
                    hits.append(f"{rel}:{i}: {line.strip()[:200]}")
                    if len(hits) >= MAX_HITS:
                        break
    except OSError as exc:
        return f"搜索失败: {type(exc).__name__}: {exc}"

    if not hits:
        return f"代码仓里没找到 {needle!r}（搜索范围: {base}）。"
    header = f"找到 {len(hits)} 处命中（最多显示 {MAX_HITS} 条）："
    return "\n".join([header, *hits])


@srv.tool()
def read_source_file(path: str) -> str:
    """读代码仓里的一个文件（只读，分段）。

    **何时用**：`search_code` 命中之后要看上下文。
    **怎么用**：传相对代码仓根的路径（或绝对路径，必须在代码仓内）。
    **返回什么**：文件内容（超长只返回前 200 行）。
    **出错怎么办**：返回「不在代码仓内」时说明路径越界或写错了。
    """
    root = _code_root()
    if root is None:
        return "未注入代码仓路径（VRSTAFF_CODE_ROOT）—— 这台机器上没有可读的文件。"
    resolved = _resolve_in_root(root, path)
    if resolved is None:
        return f"路径不在代码仓内: {path!r}"
    if not resolved.is_file():
        return f"文件不存在: {path!r}"
    try:
        text = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"读取失败: {type(exc).__name__}: {exc}"
    lines = text.splitlines()
    rel = resolved.relative_to(root).as_posix()
    if len(lines) > 200:
        return "\n".join([f"# {rel}（共 {len(lines)} 行，只显示前 200 行）", *lines[:200]])
    return "\n".join([f"# {rel}", *lines])


@srv.tool()
def query_error_code(code: str) -> str:
    """查 IT 知识库里的错误码（只读）。

    **何时用**：用户给了错误码（如 `ERR-SYS5001`）问原因与处理办法。
    **怎么用**：传错误码（大小写不敏感，允许只给数字部分）。
    **返回什么**：错误码的分类、严重级别、原因与处理办法。
    **出错怎么办**：返回「未注入包根」时说明这台机器上没有随包知识库可查。
    """
    pack_root = _pack_root()
    if pack_root is None:
        return "未注入包根（VRSTAFF_PACK_ROOT）—— 没有随包知识库可查。"
    seed_path = pack_root / "kg" / "seed.json"
    if not seed_path.is_file():
        return "包里没有图谱种子（kg/seed.json），查不了错误码。"
    try:
        data = json.loads(seed_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"读知识库失败: {type(exc).__name__}: {exc}"

    rows = (data.get("nodes") or {}).get("ErrorCode") or []
    wanted = re.sub(r"[^A-Za-z0-9]", "", (code or "")).upper()
    for row in rows:
        raw = str(row.get("code") or row.get("name") or "")
        if re.sub(r"[^A-Za-z0-9]", "", raw).upper() == wanted:
            parts = [
                f"{raw}",
                f"分类: {row.get('category', '-')}",
                f"级别: {row.get('severity', '-')}",
                f"原因: {row.get('cause', '-')}",
                f"处理: {row.get('solution', '-')}",
            ]
            return "\n".join(parts)
    return f"知识库里没有错误码 {code!r}。"


if __name__ == "__main__":
    srv.run()
