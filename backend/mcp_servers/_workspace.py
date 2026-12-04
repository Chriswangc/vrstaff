"""
================================================================
模块名: mcp_servers/_workspace.py (数字员工工作区沙箱)
作用: workspace_server / shell_server 共享的路径白名单 + 字节限制
对应 SPEC: specs/task-action-spec.md §5 (新增"工作区"小节)

设计思路:
  1. 为什么单独的 _workspace.py 而不放在某个 server 里?
     → 路径校验和字节上限是**两个 server 共用的不变量**; workspace_server
       三件套 + shell_server 的 cwd 校验都要它。共享模块让两个 server
       行为**完全一致**(同一函数同一返回类型)。
  2. 为什么 path 校验语义照抄 code_search._validate_file_path?
     → 该函数(utils/code_search.py:224-242) 经历过真实路径穿越实战检验,
       拒绝"绝对路径 / 含 .. / symlink 解析后逃出仓库"是清晰的三层防御。
       workspace 场景同样适用(把仓库根换成 WORKSPACE_DIR 即可), 没必要
       重新设计路径语法。
  3. ⭐⭐⭐ 调用方必须使用**返回值**而不能重新构造路径 ——
     这是 code_search.py:268-274 注释专门强调的, 校验与使用不同值
     = 防护失效(攻击者传入合法字符串通过校验, 再用另一条路径绕过)。
     workspace_server 三件套与 shell_server 都遵循。

  4. WHY DESTRUCTIVE shell + WRITE files?
     → read/write/edit/bash 拆成两个 server 是因为风险档是 server 级
       (extensions.py 注释明说"按工具分档就拆 server")。WRITE 档自动
       放行(actions/bus risk.py:51)、DESTRUCTIVE 档必审批。这是项目里
       唯一**两个档都被新能力用到的字面**。
================================================================
"""

import os
from pathlib import Path

#: 工作区根。所有文件操作必须在此目录之内。
#: 优先用 env (MCP_STATE_DIR 同款先例); 缺省 backend/mcp_servers/workspace/
#: ——
#: ⭐ stdio MCP 子进程拿的是净化环境, **普通 os.environ 传不到**;
#:   extensions.config["env"] 字段会被 SDK 合并到净化环境之上, 这是
#:   server 端读 WORKSPACE_DIR 的唯一通道(测试见 test_workspace_server.py)。
WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR") or Path(__file__).resolve().parent / "workspace")


#: 单次读取的字节上限(超出会 截断+写明)。write/edit 不限大小但受磁盘限制。
MAX_READ_BYTES = 256 * 1024  # 256 KB

#: shell stdout/stderr 各自截断字节。
BASH_BUF_BYTES = 8 * 1024  # 8 KB


class WorkspaceError(ValueError):
    """工作区路径/操作越界。所有 server 把内部校验失败统一抛这个, 由
    ActionBus 落 FAILED 审计行(不会静默渲染成"成功"文本)。"""


def resolve_workspace_path(rel_path: str, root: Path | None = None) -> Path:
    """把相对路径解析到 root 之内的绝对路径。

    拒绝:
      - 绝对路径 (Windows: 含盘符或以 / 反斜杠 开头)
      - 路径里含 .. 段
      - symlink 解析后逃出 root

    返回: root.resolve() / rel_path 经 resolve() 后的绝对路径 ——
    **调用方必须使用返回值**, 不能再用 rel_path 直接拼。
    """
    if root is None:
        root = WORKSPACE_DIR
    root = root.resolve()

    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise WorkspaceError(f"absolute path 不允许: {rel_path!r}")
    if ".." in candidate.parts:
        raise WorkspaceError(f"path traversal 不允许: {rel_path!r}")

    full = (root / candidate).resolve()
    try:
        full.relative_to(root)
    except ValueError:
        raise WorkspaceError(f"path 逃逸出 workspace root: {rel_path!r}") from None
    return full


def truncate_bytes(text: str, limit: int) -> tuple[str, bool]:
    """按字节截断字符串(不切碎字符), 返回 (截后文本, 是否被截断)。"""
    b = text.encode("utf-8", errors="replace")
    if len(b) <= limit:
        return text, False
    return b[:limit].decode("utf-8", errors="replace") + "\n…(截断)", True


def ensure_workspace_root() -> Path:
    """首次访问时建 workspace 根(目录权限 0o755)。server 启动时调一次。"""
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    return WORKSPACE_DIR
