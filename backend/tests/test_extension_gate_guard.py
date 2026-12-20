"""
================================================================
test_extension_gate_guard.py — 「扩展源闸门」的**静态**断言层
================================================================

背景 (2026-10-24 批次 7-AB / 7-AD 实测):

  agent 工具注册中心 靠"扩展源清单"决定"要不要真跑扩展源"。
  ⚠️ 切片 2 · 2d 之后清单的真身换成了**领域包**
  （`app.agent.tools.toolbinding.server_configs(pack)`）⇒ 闸门也换目标
  （`no_extensions` → `no_domain_servers`）⇒ 这道闸门**继续有效**。

  ⚠️ 切片 1 之后: 扩展源**不再参与检索**（WeKnora 路 / API 扩展源路 /
     MCP 的检索源身份都被删了）; 切片 2 · 2d 之后 extensions 表与它的种子
     也下线了 ⇒ 清单改由**领域包**给出 ⇒ 这道闸门**继续有效**,
     不是随功能一起删的死规则。

  全量实测: 整个 `backend/tests` 共拉起 **108 次**子进程 ——
  其中 **70 次是「意外」**(6 个文件 / 17 条测试), 38 次是合法的。

  症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
  ⇒ 光"改快它"没用: 缺的是**闸门**。

⭐ 7-AD 的设计定稿（**踩过一次坑才定下来的**）:

  ❌ 第一版: conftest 级 autouse 闸门（全局把清单置空）。
     实测**无效**: conftest 的 `_reset_app_modules` 每个用例前后把
     sys.modules 里的 app.* 整个清掉 ⇒ 补丁装在**会被丢弃的模块实例**上
     ⇒ 下一个用例模块对象被换掉, 补丁随旧对象一起消失。
     实测证据: [GATE] 补丁装上了(<MagicMock>) → [RESET] 清 sys.modules
     → [PROBE] list_enabled 又变回真函数。
     ⚠️ 更深的坑: **同文件 autouse fixture 的建立顺序 ≠ 定义序** ——
     `_reset_app_modules`(第 236 行) 实跑在闸门(第 428 行)**之前**。
     ⇒ 而且全局闸门每用例要 import app.modules.extensions.router(≈30ms × 2700 ≈ 80 秒),
       几乎抵掉省下的 ~84 秒 —— 在经济上也不成立。

  ✅ 定稿: **局部预防 + 全局检测**
     ① 局部: 每个「意外」文件各带一个**模块级** autouse 闸门
        (文件级 fixture 晚于 `_reset_app_modules` ⇒ 补丁打在活着的对象上;
          实测 `list_enabled()` 返回空)。
     ② 全局: 会话级在**第三方包** `mcp.client.stdio.stdio_client` 上装
        「记账 + 放行」探针, 逐用例裁决(没豁免却起了子进程 ⇒ 该用例红)。
        第三方包不在 `_reset_app_modules` 的清理范围 ⇒ 装一次活全程。

⭐ 本文件是**静态层**; 运行时守恒律(探针在位/记账/放行/裁决)在
  `tests/test_mcp_spawn_guard.py`。
  ⚠️ 两者**必须分在不同文件**（7-AA 实测纪律）: 同一条变异会被同一文件里
  两条用例认领 ⇒ 覆盖矩阵的「一对一」判据就不成立了。

本文件钉住的不变量:

  1. ⭐ 每个「意外」文件必须各自带**模块级**闸门
     (局部闸门被摘掉时, 运行时那条由全局检测兜底, 这里再钉一道。)

  2. ⭐ 豁免白名单 ↔ 实际 marker 用法**对账**
     (豁免口对着唯一真相源核对 —— 否则它就是「贴个标签就能绕过后门」。)

================================================================
"""

from __future__ import annotations

import re
from pathlib import Path

#: backend/ 的上一级 = 仓库根。
BACKEND_ROOT = Path(__file__).resolve().parents[1]
TESTS_ROOT = BACKEND_ROOT / "tests"

#: ⭐ 豁免白名单 —— **唯一真相源**。
#:
#: 判据: 该文件**就是要真起 MCP stdio 子进程**（测 MCP server 本体 /
#: 真实通路 / 工具发现）。
#:
#: ⚠️ 这份名单必须与「实际用了 marker 的文件」**完全一致**（第 2 条守卫对账）:
#:   多一个 ⇒ 那个文件可以贴个标签就绕过闸门（后门）;
#:   少一个 ⇒ 那个文件会在闸门处当场红（报错点离根因很远）。
ALLOWED_OPT_OUT_FILES: tuple[str, ...] = (
    # 真实 stdio MCP server 本体 + 动作总线的真实通路
    "actions/test_workspace_server.py",
    "actions/test_real_mcp_path.py",
    "actions/test_shell_server.py",
    # 扩展源状态必须是真的（探活要真起子进程）
    "test_extension_status_truth.py",
    # stdio 传输的**客户端超时**（2026-12-04 P0）: 真起一个挂死的子进程,
    # 验「超时真的中断了调用」与「超时后子进程被收掉」 —— 只有真进程验得到
    "test_mcp_stdio_timeout.py",
)

#: ⭐ 「意外」文件 —— 2026-10-24 全量审计实测每个都起过 MCP 子进程。
#:
#: ⚠️ 2026-12-06 (切片 1 台账 F): 这份清单**随文件本身的增删而增删** ——
#:   · graph/test_employee_nodes.py —— 随旧编排整体删除 ⇒ 条目移除;
#:   · test_state_get_default_trap.py —— 已改写成内核版, 不再触碰扩展源
#:     ⇒ 它不再起子进程 ⇒ 条目移除;
#:   · (2026-12-10, 切片 5) test_chat_retrieval_filter.py / test_graph_rag.py /
#:     test_graph_rag_extra.py —— 这三个文件原来测的是已退休的
#:     `app/knowledge/retrieval/graph_rag.py`; 切片 5 把它改写成「内核检索路」版本
#:     (app.agent.kernel.knowledge / app.knowledge.retrieval.context_index),
#:     **不再起扩展源子进程** ⇒ 按上面的判据条目移除。
#:   判据: 清单里**只留当前真实存在、且仍会真起扩展源**的文件。
#:   留着已删文件 ⇒ 守卫去读不存在的路径 (FileNotFoundError, 报错点离根因很远);
#:   留着已改写的文件 ⇒ 给一条**不存在的风险**发通行证, 清单名不副实。
FILES_WITH_LOCAL_GATE: tuple[str, ...] = (
    "agents/test_employee_retrieval_results_guard.py",
)

#: marker 的**精确**用法。⚠️ 必须是「赋值」形态, 不能只搜子串 ——
#:   本文件正文里就会出现 "real_mcp" 这个名字, 只搜子串会把自己算进去
#:   (2026-10-24 实测踩过: 白名单扫描把守卫文件自己算成了豁免文件)。
_MARKER_ASSIGN_RE = re.compile(r"^pytestmark\s*=\s*pytest\.mark\.real_mcp\s*$")


def _rel(path: Path) -> str:
    """相对 backend/tests 的路径（用 / 分隔）。"""
    return path.relative_to(TESTS_ROOT).as_posix()


def _files_using_marker() -> set[str]:
    """实际用了豁免 marker 的文件集合。"""
    out: set[str] = set()
    for p in sorted(TESTS_ROOT.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        text = p.read_text(encoding="utf-8-sig")
        for line in text.splitlines():
            if _MARKER_ASSIGN_RE.match(line.strip()):
                out.add(_rel(p))
                break
    return out


def _local_gate_present(path: Path) -> bool:
    """该文件里有没有「模块级 autouse 闸门 + 调 no_domain_servers()」。

    ⭐ 切片 2 · 2d: 闸门的目标从 **extensions 表**换成了**领域包**
      （`no_extensions` → `no_domain_servers`）⇒ 判据里的调用名必须跟着换,
      否则闸门被摘掉时这条守卫**照样绿**（它找的是一个已经不存在的名字）。
    """
    text = path.read_text(encoding="utf-8-sig")
    has_fixture = "def _no_extension_sources(" in text
    has_call = "no_domain_servers()" in text
    return has_fixture and has_call


# ============================================================
# 1. 「意外」文件必须各自带局部闸门
# ============================================================


def test_unexpected_spawn_files_have_local_gate():
    """⭐ 实测起过子进程的文件, 各自必须带**模块级**闸门。

    ⭐ 为什么这些文件不放进**全局**闸门:
      - conftest 级 autouse 的补丁活不过 `_reset_app_modules`（实测失效）;
      - 全局闸门还要每用例 import app.modules.extensions.router（≈30ms × 2700 ≈ 80 秒）,
        几乎抵掉省下的 ~84 秒 —— 在经济上不成立。
    ⇒ 局部闸门 + 全局**检测** = 又快又不会静默复发。
    """
    missing = [
        rel for rel in FILES_WITH_LOCAL_GATE if not _local_gate_present(TESTS_ROOT / rel)
    ]
    assert not missing, (
        "这些文件没有模块级闸门 ⇒ 它们会重新去真跑扩展源 ⇒ "
        f"每个拉起一个 MCP stdio 子进程: {missing}"
    )


# ============================================================
# 2. 豁免白名单 ↔ 实际用法 对账
# ============================================================


def test_opt_out_whitelist_matches_actual_usage():
    """⭐ 白名单与实际 marker 用法**完全一致**。

    多一个 ⇒ 那个文件贴个标签就能绕过闸门（后门）;
    少一个 ⇒ 那个文件会在闸门处当场红（报错点离根因很远）。
    """
    actual = _files_using_marker()
    allowed = set(ALLOWED_OPT_OUT_FILES)

    extra = sorted(actual - allowed)
    missing = sorted(allowed - actual)
    assert not extra, (
        "这些文件用了豁免 marker 但**不在白名单**里 —— 闸门成了"
        f"「贴个标签就能绕过去」的后门: {extra}"
    )
    assert not missing, (
        "白名单里的文件**没有**用豁免 marker —— 名单与实际用法脱节了: "
        f"{missing}"
    )
