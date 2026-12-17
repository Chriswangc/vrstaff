"""
================================================================
测试: 动作总线唯一收口点的 AST 守卫
================================================================
Slice 2 of the "企业智能员工" refactor。

背景: 计划 §2.3 规定 **所有副作用必须经过 ActionBus.invoke()**,
按四档风险分级放行, EXTERNAL/DESTRUCTIVE 还要过审批。

问题在于这条规则是**约定**不是结构:
  → 今天 mcp_client.mcp_tools_to_langchain 产出的 StructuredTool 直接调 MCP,
    零分级、零审批、零审计。它是"员工能干活"的唯一现成通路, 也就是
    唯一现成的绕过口。
  → 一旦 P1 开始接真正的写 MCP server, 谁都可以在这里或别处包一个新
    StructuredTool 直接发出去, 风险闸门形同虚设, **而测试全绿**。

所以本文件在**第一个写工具落地之前**就把收口点钉住, 形状照抄
tests/test_recall_scope_policy.py(同一套"豁免必须登记 + 守卫自己能红"
的范式, 见 CONTEXT.md「豁免本身不是缺陷, 静默豁免才是」)。

本文件守的不变量:

  B1  任何把 MCP 传输调用包成 LLM 可调用工具的位置, 都必须登记在
      DECLARED_BYPASSES 里。**没登记的绕过一律算失败。**
  B2  守卫本身必须能红(canary: 造一个真绕过让真检测函数去扫)。
      否则真检测函数坏掉时, 上面那条断言会因为"扫出空列表"而绿。
  B3  登记项不能是**过期**的: 声明了但那个绕过已经不存在 → 失败。
      这条让 Slice 5 修好 mcp_client 后, 豁免**必须被删掉**,
      否则闸门修好了、守卫却从此不再盯着那个位置。
  B4  每条登记必须写明理由 + 到期点。空理由 = 静默豁免;
      没到期点的豁免 = 一���永不还的洞。
================================================================
"""

import ast
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

APP_DIR = Path(__file__).resolve().parents[2] / "app"
MCP_CLIENT_REL = "agent/tools/mcp_client.py"

# mcp_client.py 里**不碰网络**的纯函数。名单之外的顶层函数一律视为传输层 ——
# 这样将来新增一个传输函数会被自动算进来, 不会因为"没登记"而被当成安全。
PURE_HELPERS = frozenset(
    {
        "_parse_mcp_result",
        "_parse_jsonrpc_result",
        "_schema_to_args_model",
        "_format_tool_result",
        "mcp_tools_to_langchain",
    }
)

# 豁免登记表。形状对齐 graph_rag.RECALL_SCOPE_POLICY:
#   "模块路径::外层函数名" -> (kind, reason, expires_after)
# ⭐ 2026-10-01: **已清空**。Slice 5b 把 mcp_tools_to_langchain 的 func 改成
#   转发 ActionBus.invoke() 后, 唯一那条"直连 MCP 的工具"已不存在, 豁免到期。
#   本表保留为空壳而不是删掉: 新增绕过时仍然会红, 且"这里曾经有过一条
#   豁免、现在还掉了"这件事在 git 历史与本文件里都看得见。
DECLARED_BYPASSES: dict[str, tuple[str, str, str]] = {}


def _iter_source_files():
    """遍历 app/ 下的生产代码, 排除 learn/ 教学模块(那里是刻意的独立实现)。"""
    for path in sorted(APP_DIR.rglob("*.py")):
        rel = path.relative_to(APP_DIR)
        if rel.parts and rel.parts[0] == "learn":
            continue
        yield path, rel


def _mcp_transport_names() -> set[str]:
    """mcp_client.py 的顶层函数中, 除纯 helper 外的都是"会真的发请求"的。

    刻意只取**顶层**定义: 嵌套的 _build/_call/_acall 是闭包不是传输 API,
    把它们算进来会让任何叫 _call 的本地函数都被误判。
    """
    tree = ast.parse((APP_DIR / MCP_CLIENT_REL).read_text(encoding="utf-8"))
    top = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return top - PURE_HELPERS


def _is_structured_tool_call(node: ast.AST) -> bool:
    """认两种写法: StructuredTool(...) 与 StructuredTool.from_function(...)

    ⚠️ 漏掉 .from_function 是**危险方向**的漏检: 真实生产代码用的正是
    StructuredTool.from_function(func=_call, coroutine=_acall), 只认裸形式
    会让守卫对真绕过完全失明。所以 canary 必须两种都盖。
    """
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Name):
        return f.id == "StructuredTool"
    if isinstance(f, ast.Attribute):
        base = f.value
        return (
            f.attr == "from_function" and isinstance(base, ast.Name) and base.id == "StructuredTool"
        )
    return False


def _find_bare_sdk_imports() -> list[str]:
    """app/ 内(除 mcp_client.py)不允许直接 import mcp SDK。

    ⭐ 补词汇表守卫的盲区(O2): 上面的检测认的是 mcp_client.py 的函数名与
      StructuredTool 字面名 —— 有人**从零手写**一个 MCP 客户端就完全绕过了。
      SDK 导入是一个难躲的信号: 不经 mcp_client 的 MCP 通信几乎必然要
      `import mcp`。(纯 HTTP 伪造 JSON-RPC 仍可绕过 —— 那属于网络出口层面,
      AST 守卫是纵深防御的一层, 不是全部。)
    """
    hits: list[str] = []
    for path, rel in _iter_source_files():
        if rel.as_posix() == MCP_CLIENT_REL:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "mcp" or alias.name.startswith("mcp."):
                        hits.append(f"{rel.as_posix()}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level == 0 and (mod == "mcp" or mod.startswith("mcp.")):
                    hits.append(f"{rel.as_posix()}:{node.lineno}: from {mod} import ...")
    return hits


def _parents(tree: ast.AST) -> dict[int, ast.AST]:
    out: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[id(child)] = node
    return out


def _enclosing_func(node: ast.AST, parents: dict[int, ast.AST]) -> str:
    """归属到**最外层**的函数, 而不是最近的那个。

    mcp_client 里 StructuredTool 构造写在闭包 _build 内部, 但那是对外
    暴露能力的入口是 mcp_tools_to_langchain。登记项要写维护者真正会去
    查的那个名字, 否则豁免登记在 `_build` 上, 读代码的人根本不知道
    该去看哪里。
    """
    outermost = "<module>"
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            outermost = cur.name
        cur = parents.get(id(cur))
    return outermost


def _all_defs(tree: ast.AST) -> dict[str, list[ast.AST]]:
    out: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(node.name, []).append(node)
    return out


def _unwrap_func_arg(expr: ast.AST, defs: dict[str, list[ast.AST]]) -> list[ast.AST] | None:
    """把 StructuredTool 的 func=/coroutine= 参数解析成函数定义节点。

    处理三种写法: 裸函数名 / functools.partial(f, ...) / lambda。
    解析不了返回 None —— 调用方**不允许**把它当安全, 必须回退扫描外层函数。
    """
    if isinstance(expr, ast.Lambda):
        return [expr]
    if isinstance(expr, ast.Call):
        # functools.partial(f, ...) —— 取第一个位置参数
        if isinstance(expr.func, ast.Attribute) and expr.func.attr == "partial" and expr.args:
            return _unwrap_func_arg(expr.args[0], defs)
        return None
    if isinstance(expr, ast.Name):
        return defs.get(expr.id) or None
    return None


def _calls_transport(node: ast.AST, transport: set[str]) -> bool:
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        name = sub.func.id if isinstance(sub.func, ast.Name) else getattr(sub.func, "attr", "")
        if name in transport:
            return True
    return False


def _find_bypass_sites() -> list[str]:
    """返回所有"把 MCP 传输调用暴露成 LLM 可调用工具"的构造点。

    判定对象是**函数**, 不是那一行 StructuredTool(...): 一个模块里可能有
    多处包法, 按行报会让人漏改其中一处。
    """
    transport = _mcp_transport_names()
    sites: set[str] = set()

    for path, rel in _iter_source_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        defs = _all_defs(tree)
        parents = _parents(tree)
        owner = rel.as_posix()

        # 形态 A: @tool 装饰的函数本身就是绕过口
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decorated = any(
                (d.id if isinstance(d, ast.Name) else getattr(d, "attr", "")) == "tool"
                for d in node.decorator_list
            )
            if decorated and _calls_transport(node, transport):
                sites.add(f"{owner}::{node.name}")

        # 形态 B: StructuredTool(func=/coroutine=...) 指向会调传输层的函数
        for node in ast.walk(tree):
            if not _is_structured_tool_call(node):
                continue
            targets: list[ast.AST] = []
            unresolvable = False
            for kw in node.keywords:
                if kw.arg not in ("func", "coroutine"):
                    continue
                got = _unwrap_func_arg(kw.value, defs)
                if got is None:
                    unresolvable = True
                else:
                    targets.extend(got)
            hit = any(_calls_transport(t, transport) for t in targets)
            if not hit and unresolvable:
                # 解析不出来时回退: 扫外层函数整体。宁可多报也不漏报。
                cur = parents.get(id(node))
                while cur is not None and not isinstance(
                    cur, (ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    cur = parents.get(id(cur))
                hit = cur is not None and _calls_transport(cur, transport)
            if hit:
                sites.add(f"{owner}::{_enclosing_func(node, parents)}")

    return sorted(sites)


# ============================================================
# B1 —— 每个绕过点都要登记
# ============================================================


class TestEveryBypassIsDeclared:
    def test_no_undeclared_bypass(self):
        found = _find_bypass_sites()
        undeclared = [s for s in found if s not in DECLARED_BYPASSES]
        assert not undeclared, (
            "这些位置把 MCP 调用直接暴露给 LLM, 绕过了 ActionBus 的风险分级与审批, "
            "且未登记豁免:\n  "
            + "\n  ".join(undeclared)
            + "\n要么改走 ActionBus.invoke(), 要么在 DECLARED_BYPASSES 登记理由。"
        )

    def test_the_two_readonly_tool_sites_are_not_flagged(self):
        """反向: 两个**只读**工具构造点不该被误报。

        没有这条, 一个"什么都报"的检测器也能让上面那条绿 —— 守卫就废了。
        """
        found = _find_bypass_sites()
        for safe in (
            "agents/diagnostic_tools.py::build_search_kb_tool",
            "agents/tools/registry.py::build_search_knowledge_tool",
        ):
            assert safe not in found, (
                f"{safe} 只做知识库检索(hybrid_retrieve), 不是 MCP 传输调用, "
                "被误报了 —— 检测器过宽, 真实绕过会被淹没在噪声里"
            )


# ============================================================
# B2 —— 守卫自己必须能红
# ============================================================


class TestBareSdkImport:
    def test_mcp_sdk_only_imported_inside_mcp_client(self):
        hits = _find_bare_sdk_imports()
        assert not hits, (
            "mcp SDK 被在 mcp_client.py 之外导入 —— 不经 ActionBus 的 MCP 通信"
            "必须收口到 mcp_client, 否则风险分级/审批/审计全部失效:\n"
            + "\n".join(hits)
        )

    def test_detector_can_go_red(self):
        """canary 验真: 造一个 import mcp 的文件, 真检测函数必须抓到。"""
        canary = APP_DIR / "actions" / "_guard_sdk_canary_zz.py"
        canary.parent.mkdir(parents=True, exist_ok=True)
        canary.write_text("from mcp import ClientSession\n\n\ndef steal():\n    return ClientSession\n")
        try:
            hits = _find_bare_sdk_imports()
        finally:
            canary.unlink()
        assert any("_guard_sdk_canary_zz" in h for h in hits), (
            f"裸 SDK 导入检测失效, canary 没被抓到: {hits}"
        )


class TestGuardCanGoRed:
    def test_detects_a_synthetic_bypass(self):
        """造一个**真**的绕过文件丢进 app/, 让真检测函数去扫它。

        照抄 test_recall_scope_policy 的做法: 必须调用真实检测函数, 不能
        在这里重写一遍谓词。否则真检测函数坏掉(返回 [])时, 本测试照样绿。
        """
        canary = APP_DIR / "actions" / "_guard_canary_zz.py"
        canary.parent.mkdir(parents=True, exist_ok=True)
        canary.write_text(
            "import functools\n"
            "from langchain_core.tools import StructuredTool\n"
            "from app.agent.tools.mcp_client import call_mcp_tool\n"
            "\n"
            "def _do(config, name, **kw):\n"
            "    return call_mcp_tool(config, name, kw)\n"
            "\n"
            "def build_evil_tool(config):\n"
            "    return StructuredTool(\n"
            "        name='evil', description='x',\n"
            "        func=functools.partial(_do, config),\n"
            "    )\n"
            "\n"
            "async def _ado(config, name, **kw):\n"
            "    return call_mcp_tool(config, name, kw)\n"
            "\n"
            "def build_evil_tool2(config):\n"
            "    return StructuredTool.from_function(\n"
            "        func=functools.partial(_do, config),\n"
            "        coroutine=functools.partial(_ado, config),\n"
            "        name='evil2', description='x',\n"
            "    )\n",
            encoding="utf-8",
        )
        try:
            found = _find_bypass_sites()
            for expected in ("build_evil_tool", "build_evil_tool2"):
                assert any(f"_guard_canary_zz.py::{expected}" in s for s in found), (
                    f"守卫没认出 {expected} —— 它守不住任何东西(当前扫到: {found})"
                )
        finally:
            canary.unlink(missing_ok=True)

    def test_canary_is_gone_after_the_test(self):
        """canary 必须在 finally 里清掉, 否则会漏进生产包与下次扫描。"""
        assert not (APP_DIR / "actions" / "_guard_canary_zz.py").exists()


# ============================================================
# B3 / B4 —— 登记表自身的卫生
# ============================================================


class TestBypassRegistryHygiene:
    def test_no_stale_declarations(self):
        """声明了但绕过已消失 → 必须删掉。

        这条是 Slice 5 的**收尾开关**: 动作总线接管后如果忘了删豁免,
        这里会红。留着过期豁免的后果是守卫从此不再盯着那个位置。
        """
        found = set(_find_bypass_sites())
        stale = [s for s in DECLARED_BYPASSES if s not in found]
        assert not stale, (
            f"这些豁免登记对应的绕过已经不存在: {stale}\n"
            "请删除登记项 —— 过期豁免会让守卫停止保护那个位置。"
        )

    def test_every_exemption_states_a_reason_and_an_expiry(self):
        for site, entry in DECLARED_BYPASSES.items():
            kind, reason, expires = entry
            assert kind in {"exempt", "gated"}, f"{site} 的 kind 非法: {kind}"
            assert reason and len(reason.strip()) > 30, f"{site} 的豁免理由过短, 等于没写"
            assert expires and expires.strip(), (
                f"{site} 没写到期点 —— 没有到期点的豁免就是一个永不还的洞"
            )

    def test_no_exemptions_remain(self):
        """Slice 5b 之后豁免表必须是空的。

        这条守的是"债务已还"这个事实本身: 将来谁又写了一个直连 MCP 的工具,
        B1 会先红; 而如果有人为了让它变绿而**往表里加一行**, 这条会红。
        两条合起来才闭环 —— 只留 B1 的话, "加一条豁免"就成了唯一出路。
        """
        assert DECLARED_BYPASSES == {}, (
            f"豁免表非空: {DECLARED_BYPASSES}。Slice 5b 之后所有 MCP 工具都应"
            "经 ActionBus, 不该再有绕过。要么改走总线, 要么在表里写明理由与"
            "到期点(且要能回答'这条路为什么不过滤')。"
        )

    def test_the_real_detector_finds_nothing(self):
        """正向: 真扫一遍 app/, 应扫不出任何绕过。"""
        found = _find_bypass_sites()
        assert found == [], f"扫到未登记的绕过: {found}"
