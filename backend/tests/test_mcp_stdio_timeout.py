"""
================================================================
测试: stdio 传输的 MCP 调用**必须有客户端超时**（2026-12-04 P0）
================================================================
背景（缺陷，不是设想）:
  `app/retrieval/mcp_client.py` 的 stdio 分支原来**一个上限都没有** ——
  `async with stdio_client(params): await session.call_tool(...)` 裸等。
  而 SSE/HTTP 分支有 httpx 的客户端超时（读超时默认 300s）。
  ⇒ 一个挂死的 MCP server ⇒ 请求挂到**永远**。
  ⚠️ 上一批评审把这条写成「在途写工具挂死仍会吃满 300s」——**那是错的**:
  300s 只作用于 HTTP 分支, stdio 分支没有上限（2026-12-04 由技术总监更正）。

本文件守的不变量（**效果级**为主 —— 真起 stdio 子进程, 真让它挂死）:

  T1  挂死的 stdio server ⇒ 调用在超时内**返回**并抛 action_timeout_error
      形状的错（"可能已生效 / 勿重试"）, 不是挂住
  T2  反向: 正常返回的 stdio server **不受影响**（结果逐字一致, 不被误判超时）
  T3  AST 守卫: stdio 分支确实有超时包装, 且**包住的是 call_tool**
      （⚠️ 用 AST 取真的调用, 不用文本子串 —— 注释也能满足子串匹配）
  T4  额度口径: stdio 动作超时 60s, 且与总预算同值; HTTP 的 300s 不得被改
  T5  子进程去向: 超时后 stdio server 子进程**确实被收掉**（不留孤儿）

本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」
（豁免名单由 tests/test_extension_gate_guard.py 与实际用法对账）。
"""

from __future__ import annotations

import ast
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」。
#   判据: 这个文件测的就是 MCP 传输层本体 / 真实通路。
pytestmark = pytest.mark.real_mcp

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 最小真实 MCP server: 一个立刻返回的工具 + 一个永远不返回的工具。
#:
#: ⚠️ 为什么用**真 server**而不是假执行器: 本批要证明的是"传输层有没有上限"
#:   与"超时后子进程有没有被收掉" —— 这两件事只有真起子进程才验得到。
SERVER_SRC = '''
"""最小真实 MCP server —— 只为验证 stdio 超时与子进程去向。"""
import os
import sys
import time

from mcp.server.mcpserver import MCPServer

srv = MCPServer("vrstaff-timeout-probe")


@srv.tool()
def echo(text: str = "ok") -> str:
    """立刻返回(反向用例: 正常调用不受影响)"""
    return f"ECHO:{text}"


@srv.tool()
def hang(text: str = "") -> str:
    """永远不返回(挂死用例)"""
    # 留下"工具真的被调用过"的痕迹 ⇒ 测试能证明超时发生在**等结果**那一步,
    # 而不是卡在握手(initialize)那一步。
    marker = sys.argv[2] if len(sys.argv) > 2 else ""
    if marker:
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("TOOL_STARTED")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    # 把 PID 写出去, 供测试核对"超时后子进程有没有被收掉"
    pid_file = sys.argv[1] if len(sys.argv) > 1 else ""
    if pid_file:
        with open(pid_file, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
    srv.run()
'''


@pytest.fixture(scope="module")
def mcp_server(tmp_path_factory):
    """把最小 server 脚本落盘, 返回 (config, pid_file, marker_file)。"""
    d = tmp_path_factory.mktemp("mcp_stdio_timeout")
    script = d / "timeout_server.py"
    script.write_text(SERVER_SRC, encoding="utf-8")
    pid_file = d / "server.pid"
    marker_file = d / "tool_started.marker"
    cfg = {
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(script), str(pid_file), str(marker_file)],
        "env": None,
    }
    return cfg, pid_file, marker_file


def _pid_alive(pid: int) -> bool:
    """这个 PID 还是活进程吗（**不杀它**）。

    ⚠️ 为什么不用 `os.kill(pid, 0)`: Windows 上 `os.kill(pid, 0)` 走的是
    TerminateProcess ⇒ **会把被测进程杀掉** ⇒ 那样"进程没了"就成了我们自己
    造的假象。所以 Windows 走 tasklist, POSIX 走 os.kill(pid, 0)。
    """
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # 存在但我们无权发信号 ⇒ 它还活着
        return True
    return True


class TestStdioTimeoutIsEffective:
    """T1 + T2: 效果级 —— 真起子进程, 真挂死。"""

    def test_hanging_server_returns_within_the_timeout(self, mcp_server):
        """T1 ⭐ 挂死的 server ⇒ 调用在超时内抛 action_timeout_error, 不是挂住。

        ⚠️ 用例**自带超时保护**: 万一超时包装被摘掉, 外层 30s 的 wait_for
          会抛 TimeoutError 让这条用例**红**, 而不是把整个测试套件挂住。
        """
        from app.retrieval.mcp_client import call_mcp_tool

        cfg, _pid_file, marker = mcp_server
        # 3s: 足够走完握手(子进程冷启动 + initialize), 让超时落在**等结果**那一步
        call_cfg = {**cfg, "timeout": 3.0}

        t0 = time.monotonic()
        with pytest.raises(RuntimeError) as ei:
            asyncio.run(
                asyncio.wait_for(call_mcp_tool(call_cfg, "hang", {}), timeout=30)
            )
        elapsed = time.monotonic() - t0

        assert elapsed < 20, f"调用没有在超时内返回(等了 {elapsed:.1f}s)"
        msg = str(ei.value)
        assert "超过" in msg and "未返回" in msg, f"超时文案形状不对: {msg}"
        assert "勿直接重试" in msg, f"超时文案缺少「勿重试」警告: {msg}"
        # 工具**真的被调用过** ⇒ 超时发生在等结果那一步, 不是卡在握手
        assert marker.exists(), "工具没被调用过 —— 超时可能发生在 initialize, 验的不是这件事"

    def test_normal_server_call_is_unaffected(self, mcp_server):
        """T2 反向用例: 正常返回时结果逐字一致, 且不被误判为超时。"""
        from app.retrieval.mcp_client import call_mcp_tool

        cfg, _pid_file, _marker = mcp_server
        call_cfg = {**cfg, "timeout": 10.0}

        t0 = time.monotonic()
        out = asyncio.run(call_mcp_tool(call_cfg, "echo", {"text": "hello"}))
        elapsed = time.monotonic() - t0

        assert isinstance(out, list) and out, f"正常调用没有返回结果: {out}"
        assert out[0]["content"] == "ECHO:hello", f"结果内容变了: {out}"
        assert elapsed < 10.0, f"正常调用被误判为超时(耗时 {elapsed:.1f}s)"


class TestTimeoutWrapperIsReal:
    """T3 + T4: 守卫 —— AST 取真的调用, 不靠文本子串。"""

    @staticmethod
    def _func_ast(name: str) -> ast.AsyncFunctionDef:
        src = (BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
                return node
        raise AssertionError(f"app/retrieval/mcp_client.py 里找不到 {name}")

    @staticmethod
    def _waits(fn: ast.AsyncFunctionDef) -> list[ast.Call]:
        """函数里真的 asyncio.wait_for / asyncio.timeout 调用（AST 取真调用）。"""
        out = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in ("wait_for", "timeout")
                and isinstance(func.value, ast.Name)
                and func.value.id == "asyncio"
            ):
                out.append(node)
        return out

    @pytest.mark.parametrize(
        ("func_name", "wrapped_attr"),
        [
            # 三个 stdio 调用点都要有上限 —— 少一个, 那个调用点就能挂到永远
            ("call_mcp_tool", "call_tool"),      # 动作（副作用）
            ("_search_stdio", "call_tool"),       # 检索（只读）
            ("list_mcp_tools", "list_tools"),     # 工具发现（只读枚举）
        ],
    )
    def test_stdio_branch_has_a_timeout_wrapper_around_the_call(self, func_name, wrapped_attr):
        """T3 ⭐ 每个 stdio 调用点都必须**真的**有超时包装, 且包住的是那一步调用。

        ⚠️ 为什么用 AST 而不是文本子串: 方法里的**注释**就能满足
          `"asyncio.wait_for" in source` ⇒ 探针咬不住 ⇒ 守卫是假绿
          （团队已踩过这个坑）。这里取**真的** ast.Call 节点, 并检查
          它包住的那个调用**是不是**真正在等的这一步。
        """
        fn = self._func_ast(func_name)
        waits = self._waits(fn)
        assert waits, (
            f"{func_name} 里没有 asyncio.wait_for / asyncio.timeout ⇒ "
            "这个 stdio 调用点仍然没有客户端上限（挂死的 server 会让请求挂到永远）"
        )
        wrapping = [
            w
            for w in waits
            for arg in w.args
            if isinstance(arg, ast.Call)
            and isinstance(arg.func, ast.Attribute)
            and arg.func.attr == wrapped_attr
        ]
        assert wrapping, (
            f"{func_name} 里的 asyncio.wait_for 没有包住 session.{wrapped_attr}(...) ⇒ "
            "超时管不住真正在等的那一步"
        )

    def test_stdio_action_timeout_is_60s_and_matches_the_total_budget(self):
        """T4 额度口径: 60s, 且与员工路径的总预算同值（一个上限只有一个来源）。

        ⚠️ 同时钉住"HTTP 的 300s 不得被本批改动" —— 收短 HTTP 超时是另一个
          批次（前置是先收一周生产写操作 p99）。
        """
        from app.config import settings
        from app.retrieval.mcp_client import (
            DEFAULT_ACTION_TIMEOUT,
            DEFAULT_STDIO_ACTION_TIMEOUT,
        )

        assert DEFAULT_STDIO_ACTION_TIMEOUT == 60.0, (
            f"stdio 动作超时应为 60s, 实际 {DEFAULT_STDIO_ACTION_TIMEOUT}"
        )
        assert DEFAULT_STDIO_ACTION_TIMEOUT == settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT, (
            "stdio 动作超时必须与员工路径的总预算同值（一次在途调用最长 = 总预算）"
        )
        assert DEFAULT_ACTION_TIMEOUT == 300.0, (
            "SSE/HTTP 的动作超时 300s 不属于本批, 不得被改动"
        )


class TestSubprocessIsReaped:
    """T5: 超时后 stdio server 子进程的去向（不留孤儿）。"""

    def test_server_process_is_gone_after_the_timeout(self, mcp_server):
        """T5 ⭐ 超时 ⇒ 关会话 ⇒ 子进程随之退出（不留孤儿 server 进程）。

        ⚠️ 这条是"超时真的中断了调用"的**外部**证据: 光看抛了错不够 ——
          如果 SDK 只是放弃了等待而把子进程留在后台, 那台机器上就会慢慢堆
          一堆挂死的 MCP server。
        """
        from app.retrieval.mcp_client import call_mcp_tool

        cfg, pid_file, _marker = mcp_server
        call_cfg = {**cfg, "timeout": 3.0}

        with pytest.raises(RuntimeError):
            asyncio.run(
                asyncio.wait_for(call_mcp_tool(call_cfg, "hang", {}), timeout=30)
            )

        assert pid_file.exists(), "server 没写 PID 文件 —— 根本没起来, 测试没意义"
        pid = int(pid_file.read_text(encoding="utf-8").strip())

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _pid_alive(pid):
            time.sleep(0.2)
        assert not _pid_alive(pid), (
            f"超时后 MCP server 子进程 {pid} 还活着 ⇒ 留了孤儿进程"
        )
