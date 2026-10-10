"""
workspace_server (demo MCP, stdio) —— it_support 员工的"文件三件套"。

绑定: extensions.id = "workspace_server" (风险档 WRITE —— 可逆写,
        自动执行 + 审计; read 也骑在同 server 上避免拆三个 stdio)。
工具: read / write / edit。路径严格落在 WORKSPACE_DIR 之内, 任何
        越界尝试经 _workspace.WorkspaceError 抛错(总线下变 FAILED 审计)。

由 extensions 表种子自动注册, 不手工运行。
"""

from pathlib import Path

from mcp.server.mcpserver import MCPServer

from _workspace import (
    MAX_READ_BYTES,
    WorkspaceError,
    ensure_workspace_root,
    resolve_workspace_path,
    truncate_bytes,
)

srv = MCPServer("workspace-server")

#: server 启动时建根(server 是按需拉起的 stdio 子进程, 启动即初始化)。
ensure_workspace_root()


@srv.tool()
def read(path: str, start_line: int = 1, end_line: int = 0) -> str:
    """读取工作区文件, 支持行号区间 (start_line/end_line, 1-based; 0=到末尾).
    输出超过 256KB 自动截断并在末尾标注。
    路径越界 → WorkspaceError。
    """
    full = resolve_workspace_path(path)
    if not full.exists() or not full.is_file():
        return f"文件不存在: {path!r}"
    raw = full.read_bytes()
    text, truncated = truncate_bytes(raw.decode("utf-8", errors="replace"), MAX_READ_BYTES)
    lines = text.splitlines()
    total = len(lines)
    if end_line <= 0 or end_line > total:
        end_line = total
    if start_line < 1:
        start_line = 1
    if start_line > end_line:
        return f"start_line({start_line}) > end_line({end_line})"
    picked = lines[start_line - 1 : end_line]
    head = f"--- {path} (行 {start_line}-{end_line}/共 {total} 行) ---"
    tail = "(输出超过 256KB, 已截断)" if truncated else ""
    body = "\n".join(f"{start_line + i:>5}  {ln}" for i, ln in enumerate(picked))
    return f"{head}\n{body}\n{tail}".rstrip()


@srv.tool()
def write(path: str, content: str) -> str:
    """在工作区写入文件。父目录会自动创建。原子写 (临时文件 + replace),
    写一半被 kill 不会留下半个文件。覆盖式 (不追加)。路径越界 → WorkspaceError。
    """
    full = resolve_workspace_path(path)
    full.parent.mkdir(parents=True, exist_ok=True)
    tmp = full.with_suffix(full.suffix + ".tmp")
    tmp.write_bytes(content.encode("utf-8"))
    import os
    os.replace(tmp, full)
    return f"已写入 {full} (字节 {len(content.encode('utf-8'))})"


@srv.tool()
def edit(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
    """在工作区文件里精确替换文本。old_string 出现 0 次或 ≥2 次时拒绝
    (避免误改); replace_all=True 时跳过该校验并全部替换。路径越界 → WorkspaceError。
    """
    full = resolve_workspace_path(path)
    if not full.exists() or not full.is_file():
        return f"文件不存在: {path!r}"
    text = full.read_text(encoding="utf-8")
    count = text.count(old_string)
    if not replace_all and count != 1:
        return f"old_string 出现 {count} 次, 非 1 (replace_all=False 时拒绝); 编辑失败, 未改动文件"
    if count == 0:
        return "old_string 出现 0 次; 编辑失败, 未改动文件"
    if replace_all:
        new_text = text.replace(old_string, new_string)
    else:
        # count == 1 时 replace 与 replace 行为一致(只替第一个), 用它即可
        new_text = text.replace(old_string, new_string, 1)
    tmp = full.with_suffix(full.suffix + ".tmp")
    tmp.write_bytes(new_text.encode("utf-8"))
    import os
    os.replace(tmp, full)
    return f"已编辑 {full} (替换 {count if replace_all else 1} 处)"


if __name__ == "__main__":
    srv.run()