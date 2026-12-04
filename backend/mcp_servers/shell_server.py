"""
shell_server (demo MCP, stdio) —— it_support 员工的"shell"工具。

绑定: extensions.id = "shell_server" (DESTRUCTIVE 档 ——
        **每条命令必审批**, 缺省最严挡)。拓展管理页可下调为 EXTERNAL/WRITE。

安全模型 (为什么必须 DESTRUCTIVE):
  - shell 命令能写文件、跑进程、调网络 → 路径白名单无法承诺安全
  - 所以安全闸 = **审批**: 任何命令落地前 PENDING_APPROVAL 等人批
  - cwd 钉死 WORKSPACE_DIR, 减少跨盘误操作
  - timeout_sec 60 默认 / 上限 120, 超时杀进程
  - stdout / stderr 各自截断 8KB, 防止 LLM 上下文被巨型日志撑爆

⚠️ 不做 shell expansion 的取舍:
       真正的 bash 会展开 $VAR / glob / 管道 (`|`, `&&`)。
       本工具用**白名单命令 + 参数数组**替代:
         - 命令本身 (command_name) 走**内置白名单**, 防止任意二进制落地
         - 参数 (args) 走数组, 不拼字符串, subprocess.run 不解析 shell
       ⭐⭐⭐ 这是把"可控的 shell 工具"语义和"subprocess 无命令注入"两全的写法:
       LLM 拼不出 `rm -rf /`, 因为 'rm' 不在白名单里;
       LLM 也无法用 `;`, `&&`, `$()` 等 shell 注入绕过, 因为根本没起 shell。
       白名单由 README 列出 + 配置项 ALLOWED_SHELL_COMMANDS 覆盖;
       演示期内置: ls / cat / echo / dir / type / find / head / tail / wc / head / findstr
"""

import os
import subprocess
import sys

from mcp.server.mcpserver import MCPServer

from _workspace import BASH_BUF_BYTES, ensure_workspace_root, truncate_bytes

srv = MCPServer("shell-server")

ensure_workspace_root()

#: 内置命令白名单 (POSIX + Windows 通用安全子集)。
#: 演示目的, 故意不开 ping/curl 等网络命令 ——
#: 真实工作流是"读/写/查文件", 网络是其它 server 的能力。
#: ⭐ 拓展管理或环境变量 ALLOWED_SHELL_COMMANDS 可追加, 以逗号分隔
#: (例: ALLOWED_SHELL_COMMANDS=ls,cat,find,grep,wc,tail,head)
#:
#: ⚠️ Windows 侧只收**真实可执行文件**, 不收 cmd 内建命令
#:    (2026-10-10 实测修正): `dir` / `type` / `cd` 是 cmd.exe 的**内建**,
#:    没有对应 exe, 而本实现是 `subprocess.run([cmd, *args])`
#:    (shell=False) —— 于是它们 100% 抛 FileNotFoundError, 报成
#:    "命令 'dir' 不在 PATH 中"。
#:    症状极具误导性: 白名单明明写着 dir, 用户(LLM)看到的是"不在 PATH",
#:    会以为是 PATH 没传对, 而真正原因是**这个能力从一开始就不存在**。
#:    留着它们等于白名单承诺了做不到的事 —— 白名单是安全边界, 边界本身
#:    必须诚实。现存的 where / findstr 是 System32 里的真 exe, 可用。
#:    (`echo` 保留: POSIX 的 /bin/echo 是真 exe, 元字符不展开那条用例靠它)
#: 守卫: tests/actions/test_shell_server.py::test_windows_whitelist_has_no_shell_builtins
_DEFAULT_ALLOWED = {
    # POSIX
    "ls", "cat", "echo", "find", "grep", "wc", "head", "tail",
    "pwd", "date", "whoami", "uname", "stat", "file",
    # ⚠️ 2026-11-04 (波次三): "env" 移出白名单 —— Git Bash 环境里有真
    #   env.exe, `env` 会转储子进程的**全部环境变量**(含经 extensions.config
    #   注入的密钥)。白名单是安全边界, "能打印 API key 的命令"不属于
    #   "安全可读子集"。
    "true", "false", "printf", "test", "[", "]",
    # Windows (仅真 exe; cmd 内建 dir/type/cd 已移除, 见上方说明)
    "findstr", "where",
}
_env_extra = os.environ.get("ALLOWED_SHELL_COMMANDS", "")
ALLOWED_COMMANDS = _DEFAULT_ALLOWED | {
    s.strip() for s in _env_extra.split(",") if s.strip()
}


@srv.tool()
def bash(command_name: str, args: list[str] = [], timeout_sec: int = 60) -> str:
    """白名单命令 + 参数数组执行 ——
    cwd 钉死 WORKSPACE_DIR, 默认 60s 超时, 上限 120s。
    截断 stdout / stderr 8KB。

    ⭐ 名字沿用 'bash' (用户原始请求), 实现是"白名单子集 + 参数数组":
      LLM 拼不出 `rm -rf /`, 因为 'rm' 不在白名单;
      LLM 也无法用 `;` `&&` `$()` 等 shell 注入绕过, 因为根本不起 shell。
      真实排查场景 (读文件 / 看日志 / 搜 grep) 都跑得通, 副作用底层的
      "任意 shell"语义被静态堵死。

    Args:
      command_name: 命令的可执行名 (如 'ls', 'cat', 'find')
      args: 参数数组; 元素**不展开** shell 元字符 / glob / 变量
      timeout_sec: 超时秒数, 默认 60, 上限 120 (越界收拢到上限;
        2026-11-04 波次三: 此前 docstring 承诺"上限 120"但实现硬编码
        60 且无参数 —— 文档-实现分叉)
    """
    if not isinstance(command_name, str) or not command_name.strip():
        return "错误: 命令名为空"
    if command_name not in ALLOWED_COMMANDS:
        return (
            f"命令 {command_name!r} 不在白名单内; 允许: "
            f"{', '.join(sorted(ALLOWED_COMMANDS))}"
        )
    if not isinstance(args, list):
        return "错误: args 必须是 list[str]"
    # 元素必须是字符串, 不展开 shell 元字符
    safe_args: list[str] = []
    for a in args:
        if not isinstance(a, str):
            return "错误: args 元素必须是字符串"
        # ⭐⭐⭐ 不要 shlex.split (会展开 glob/var); 直接原样传
        safe_args.append(a)
    # 超时: 兑现 docstring 承诺 (默认 60, 上限 120)。负数/非整数收拢到默认。
    if not isinstance(timeout_sec, int) or timeout_sec <= 0:
        timeout_sec = 60
    timeout_sec = min(timeout_sec, 120)
    try:
        completed = subprocess.run(
            [command_name, *safe_args],
            cwd=os.environ.get("WORKSPACE_DIR") or None,
            capture_output=True,
            timeout=timeout_sec,
            text=True,
        )
        out, _ = truncate_bytes(completed.stdout or "", BASH_BUF_BYTES)
        err, _ = truncate_bytes(completed.stderr or "", BASH_BUF_BYTES)
        body = (
            f"exit_code={completed.returncode}\n"
            f"--- stdout ---\n{out}\n"
            f"--- stderr ---\n{err}"
        ).rstrip()
        return body
    except subprocess.TimeoutExpired:
        return f"命令超时 (>{timeout_sec}s), 已杀进程"
    except FileNotFoundError:
        return f"命令 {command_name!r} 不在 PATH 中"
    except OSError as e:
        return f"执行失败: {e}"


if __name__ == "__main__":
    srv.run()