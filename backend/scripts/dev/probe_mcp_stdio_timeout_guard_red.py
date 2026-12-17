"""
================================================================
探针: 证明「stdio 客户端超时」的守卫能红（逐条破坏实现 → 守卫必须变红）
================================================================
2026-12-04 · P0 批次（后端工程师）

⭐ 为什么要有这个探针（QA 评审 C3 的教训）:
  结构级守卫认不出"数值被改大"、也认不出"超时包装被挪位" ⇒
  只有**逐条破坏实现**并确认守卫变红, 才能说守卫真的在守。
  ⇒ 每条变异都**另起炉灶**地改实现, 跑完必须逐条变红; 仍绿的记成"洞"
    并以非零退出码报出来。

用法（用主仓 venv 的解释器, 在 worktree 的 backend 目录下跑）:
    cd backend
    & "C:\\codePlace\\VRstaff\\backend\\.venv\\Scripts\\python.exe" \
        scripts/dev/probe_mcp_stdio_timeout_guard_red.py

退出码: 0 = 所有变异都被咬住; 1 = 有洞（必须补守卫后重跑）
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TARGET = BACKEND / "app" / "agent" / "tools" / "mcp_client.py"
GUARD = "tests/test_mcp_stdio_timeout.py"

#: (编号, 说明, 旧串, 新串) —— 每条都必须在 TARGET 里**唯一**出现
#:
#: ⚠️ 锚点必须带**上下文**(注释/except 行), 不能只锚 `asyncio.wait_for(`:
#:   三个调用点(动作/检索/工具发现)的代码形状几乎一样 ⇒ 只锚一行会命中多处,
#:   变异就落到**别的**调用点上去了(本探针第一版就踩了: 3 条锚点命中 2 处)。
_M1_OLD = (
    "                try:\n"
    "                    result = await asyncio.wait_for(\n"
    "                        session.call_tool(tool_name, tool_args),\n"
    "                        timeout=timeout_s,\n"
    "                    )\n"
    "                except TimeoutError as exc:\n"
    "                    # ⚠️ 换掉裸 TimeoutError: 操作者看到\"超时\"会当成\"没执行\"\n"
    "                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。\n"
    "                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc"
)
_M3_OLD = (
    "                    # ⚠️ 换掉裸 TimeoutError: 操作者看到\"超时\"会当成\"没执行\"\n"
    "                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。\n"
    "                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc"
)

MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "M1",
        "动作分支的超时包装被摘掉（挂死的 server 又能挂到永远）",
        _M1_OLD,
        "                try:\n"
        "                    result = await session.call_tool(tool_name, tool_args)\n"
        "                except TimeoutError as exc:\n"
        "                    # ⚠️ 换掉裸 TimeoutError: 操作者看到\"超时\"会当成\"没执行\"\n"
        "                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。\n"
        "                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc",
    ),
    (
        "M2",
        "超时包装挪位（包住 initialize 而不是 call_tool）",
        _M1_OLD,
        "                try:\n"
        "                    result = await asyncio.wait_for(\n"
        "                        session.initialize(),\n"
        "                        timeout=timeout_s,\n"
        "                    )\n"
        "                except TimeoutError as exc:\n"
        "                    # ⚠️ 换掉裸 TimeoutError: 操作者看到\"超时\"会当成\"没执行\"\n"
        "                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。\n"
        "                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc",
    ),
    (
        "M3",
        "超时改抛裸 TimeoutError（丢掉「可能已生效 / 勿重试」警告）",
        _M3_OLD,
        "                    # ⚠️ 换掉裸 TimeoutError: 操作者看到\"超时\"会当成\"没执行\"\n"
        "                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。\n"
        "                    raise TimeoutError(f'stdio 调用超时: {tool_name}') from exc",
    ),
    (
        "M4",
        "stdio 动作超时的默认值被改大（60s → 300s）",
        "DEFAULT_STDIO_ACTION_TIMEOUT: float = 60.0",
        "DEFAULT_STDIO_ACTION_TIMEOUT: float = 300.0",
    ),
    (
        "M6",
        "工具发现路径(stdio)的超时包装被摘掉",
        "            try:\n"
        "                await asyncio.wait_for(session.initialize(), timeout=timeout_s)\n"
        "                tools = await asyncio.wait_for(session.list_tools(), timeout=timeout_s)\n"
        "            except TimeoutError as exc:\n"
        "                raise RuntimeError(_read_timeout_error(\"tools/list\", timeout_s)) from exc",
        "            await session.initialize()\n"
        "            tools = await session.list_tools()",
    ),
]

#: **整条退役**的变异（性质随功能一起没了，原地写明原因 ——
#:   与变异矩阵里那 4 条「整条退役」同一处置）。
#:
#: ⭐ M5「检索路径(stdio)的超时包装被摘掉」——
#:   它锚的是「MCP 作为**第 5 路检索源**」时的 `call_tool` 调用点。
#:   切片 1 把扩展源检索路下线（生产召回只剩 vector / bm25 / graph 三路）
#:   ⇒ 那个调用点**不存在了** ⇒ 性质随功能一起没了，
#:   留着一个永远锚不上的变异只会让探针**永远报洞**（假的）。
#:   ⇒ 现存 stdio 调用点只剩两个，**都已被覆盖**：
#:     · `call_mcp_tool`（动作分支）→ M1 / M2 / M3 / M4
#:     · `list_mcp_tools`（工具发现）→ M6
RETIRED_MUTATIONS: tuple[str, ...] = (
    "M5 检索路径(stdio)的超时包装被摘掉 —— "
    "性质随「MCP 作为第 5 路检索源」在切片 1 下线而消失（现存两个 stdio 调用点已覆盖）",
)


def _run_guard() -> tuple[bool, str]:
    """跑守卫。返回 (是否全绿, 输出尾部)。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", GUARD, "-q", "--no-header", "-x"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    tail = "\n".join((proc.stdout or "").splitlines()[-14:])
    return proc.returncode == 0, tail


def main() -> int:
    # ⚠️ Windows 控制台默认 GBK ⇒ emoji/中文会 UnicodeEncodeError 崩掉探针
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老解释器没有 reconfigure 就退回默认
        pass

    if not TARGET.exists():
        print(f"FAIL: 找不到实现文件 {TARGET}", file=sys.stderr)
        return 2

    backup = Path(tempfile.mkdtemp(prefix="wtstdio_probe_")) / TARGET.name
    shutil.copy2(TARGET, backup)

    ok, tail = _run_guard()
    print(f"{'✅' if ok else '❌'} 基线: {GUARD} → {'全绿' if ok else '红'}")
    if not ok:
        print(tail)
        shutil.copy2(backup, TARGET)
        return 2

    holes: list[str] = []
    try:
        for code, desc, old, new in MUTATIONS:
            text = TARGET.read_text(encoding="utf-8")
            count = text.count(old)
            if count != 1:
                holes.append(f"{code}: 锚点在实现里出现 {count} 次（不是唯一一处）")
                print(f"⚠️  {code} {desc}: 锚点出现 {count} 次, 跳过")
                continue
            # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
            #   ⇒ 变异期间产品文件的行尾变了 ⇒ 靠行锚点的守卫会失配
            #   ⇒ 「变异没咬住」可能只是行尾问题，不是守卫的洞。
            TARGET.write_bytes(text.replace(old, new).encode("utf-8"))
            red, tail = _run_guard()
            print(
                f"{'✅' if not red else '❌'} {code} {desc}: "
                f"守卫{'变红（咬住）' if not red else '仍绿（洞！）'}"
            )
            if red:
                holes.append(f"{code}: 变异后守卫仍全绿")
            else:
                for line in tail.splitlines():
                    if "Error" in line or "assert" in line:
                        print(f"      红因: {line.strip()[:160]}")
                        break
            shutil.copy2(backup, TARGET)
    finally:
        shutil.copy2(backup, TARGET)

    ok, tail = _run_guard()
    print(f"{'✅' if ok else '❌'} 还原后: 守卫{'重新全绿' if ok else '仍然红（工作区被改坏了！）'}")
    if not ok:
        print(tail)
        return 2

    if holes:
        print("\n⚠️ 发现的洞（守卫链抓不住 ⇒ 必须补守卫）:")
        for h in holes:
            print(f"   - {h}")
        return 1
    if RETIRED_MUTATIONS:
        print(f"\nℹ️ 整条退役的变异（性质随功能没了，原地写明原因）: {len(RETIRED_MUTATIONS)} 条")
        for r in RETIRED_MUTATIONS:
            print(f"   - {r}")
    print(f"\n✅ 探针跑完: {len(MUTATIONS)} 条变异，洞 0 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
