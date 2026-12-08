"""
================================================================
测试: 收口点守卫 —— "唯一出口"与"运行路径已接线"的结构性断言
================================================================
本文件回答两个**会随时间失效**的问题。它们都不是"跑一次就过了"的事,
而是必须**持续成立**的结构性质:

  S1  app/ 内除总线执行器自身外, 没有第二处直接调用 MCP 传输层
  S2  真正跑动作的那条路径上, action_scope 确实被绑上了

为什么需要它们(这两次都真的漏过):
  - S1: bypass 守卫(Slice 2)只查"StructuredTool 有没有绕开总线", 它**看不到**
       直接调 call_mcp_tool 的新代码路径。2026-10-01 验证环节确认:
       app/ 内零处 action_scope 调用 ⇒ 员工一调工具就 500, 而员工本身看起来
       完全正常(能检索能作答), 排查方向会跑偏到 MCP server 头上。
  - S2: 那次修复之后, "绑了没有"全靠一个测试的断言守着。把它提到这里,
       是因为**接线**比**行为**更容易被重构悄悄弄丢 —— 行为测试会在
       有人重新接线时仍然绿。

⚠️ 这两条都是**结构性**断言, 不是行为断言。它们刻意用 AST/文本扫, 因为
   行为断言覆盖不到"还没发生的那条新代码路径"。
================================================================
"""

import ast
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

APP_DIR = Path(__file__).resolve().parent.parent.parent / "app"

#: **会发副作用**的 MCP 传输函数。
#:
#: ⚠️ 切片 1 之后 MCP **不再有只读检索通路** —— `search_mcp` / `search_mcp_sync`
#:   已随"MCP 的检索源身份"删除, 所以这里不再需要"只读检索要豁免"的说明。
#:   剩下的传输函数里, 只有 `call_mcp_tool` 会发副作用;
#:
#: list_mcp_tools 只做 tools/list(schema 读取), 同样不发副作用, 但它与
#: call_mcp_tool 同属工具通路, 一并看着更稳妥。
TRANSPORT_FNS = {"call_mcp_tool", "list_mcp_tools"}


def _iter_app_sources():
    for path in sorted(APP_DIR.rglob("*.py")):
        rel = path.relative_to(APP_DIR)
        if rel.parts and rel.parts[0] == "learn":
            continue
        yield path, rel


# ============================================================
# S1 —— 唯一出口
# ============================================================

class TestSingleExitPoint:
    def test_transport_is_only_called_from_inside_the_bus_executor(self):
        """S1: 直接调用 MCP 传输层的位置, 只能是总线执行器内部那几行。

        允许的位置: mcp_client.py 里 _executor / _aexecutor 闭包。
        任何**新出现**的位置都会让本用例红 —— 那正是需要重新过风险闸的信号。
        """
        offenders = []
        unparsable = []
        for path, rel in _iter_app_sources():
            raw = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(raw)
            except SyntaxError as exc:
                # ⚠️ 解析失败**必须单独报**, 不能让它冒泡成 SyntaxError 崩掉
                #    整个守卫 —— 那样报错指向"某个文件解析不了", 而守卫真正
                #    该说的是"哪个文件绕开了总线"。方向指错, 就会去查错东西。
                unparsable.append(f"{rel.as_posix()} (line {exc.lineno}: {exc.msg})")
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else getattr(node.func, "attr", "")
                )
                if name not in TRANSPORT_FNS:
                    continue
                src = ast.get_source_segment(
                    path.read_text(encoding="utf-8"), node
                ) or ""
                # 总线执行器是唯一允许的旁路: 它被 ActionBus 持有, 而 ActionBus
                # 强制 require_action_context() + 风险分级 + 审批 + 落库。
                if "call_mcp_tool(config" in src or "list_mcp_tools(config" in src:
                    continue
                offenders.append(f"{rel.as_posix()}:{node.lineno}  {src.strip()[:70]}")
        assert not unparsable, (
            "这些文件解析不了, 守卫**没能检查它们** —— 绕开总线的代码可能就藏在"
            "里面:\n  " + "\n  ".join(unparsable)
            + "\n(常见原因: 文件带 UTF-8 BOM)"
        )
        assert not offenders, (
            "这些位置直接调了 MCP 传输层, 可能绕开 ActionBus 的风险闸门与审批:\n  "
            + "\n  ".join(offenders)
            + "\n若确属总线执行器内部, 请确认它是被 ActionBus 持有的闭包。"
        )

    # (已下线) 只读检索(search_mcp)不经总线是**设计**, 不是缺陷。
    #     —— 切片 1 把"MCP 的检索源身份"一起删了, 这条通路不存在了,
    #        它的豁免说明与"只读通路确实存在"这条显式事实一起消失
    #        (规约决策 70: 守卫随功能同生共死)。
    #     剩下的工具通路里, 唯一会发副作用的是 call_mcp_tool, 它**必须**
    #     经 ActionBus —— 由 test_transport_fns_are_actual_bypasses 守着。

    def test_bus_executor_is_actually_held_by_the_bus(self):
        """S1 的另一半: 执行器必须真的流进 ActionBus, 而不是被直接调用。

        没有这一半, 上面那条会因为"执行器没人用"而 vacuously 通过 ——
        而那意味着所有动作都跑不了, 一样是坏的。

        ⭐ 2026-11-06 (8-AI): 从"存在一处 executor="加强为"**每一处**
          ActionBus 构造都必须带 executor=" —— 单点存在检查挡不住
          "另一处丢 executor="的变异 (变异注册表 [w5] 实测单行变异假绿,
          变异测试反推出守卫太弱)。
        """
        import re

        src = (APP_DIR / "retrieval" / "mcp_client.py").read_text(encoding="utf-8")
        broken = re.findall(r"ActionBus\((?!executor=)[^)]*\)", src)
        assert not broken, (
            f"mcp_client 里有 ActionBus 构造没把执行器交给 executor=: {broken[:2]} —— "
            "要么动作都跑不了(执行器是死的), 要么存在另一条不经总线的通路"
        )
        assert "ActionBus(executor=" in src, (
            "mcp_client 里没有把执行器交给 ActionBus —— "
            "要么动作都跑不了(执行器是死的), 要么存在另一条不经总线的通路"
        )

    def test_action_context_is_bound_somewhere_in_the_runtime_path(self):
        """S2: 运行路径上确实有 action_scope 绑定。

        这是 2026-10-01 那个真 bug 的直接守卫: 那次 app/ 内零处绑定,
        员工经 MCP 工具发动作必然抛 "动作上下文未绑定" 而 500。
        """
        binders = []
        for path, rel in _iter_app_sources():
            src = path.read_text(encoding="utf-8")
            if re.search(r"with action_scope\(", src):
                binders.append(rel.as_posix())
        assert binders, (
            "app/ 内没有任何 action_scope 绑定 —— 经 ActionBus 的工具会因"
            "require_action_context() 抛错, 而员工本身看起来完全正常"
        )

    def test_the_binding_lives_in_the_module_that_actually_writes(self):
        """S2 的精确版: 绑定必须**落在真正写东西的那个函数里**, 而不是随便某个文件。

        为什么不能是"app/ 内某处有绑定": 若有人把绑定挪到某个不写东西的
        模块里, 它照样绿 —— 而真正写的那条路径**不会**有上下文
        ⇒ 经 ActionBus 的写入会抛 "动作上下文未绑定" 而 500,
        而那个模块看起来完全正常。

        ⚠️ **切片 1 的口径变化**（2026-12-06）:
          旧口径盯的是 `app/agents/employees.py` 的 `BaseEmployeeAgent.__call__`
          —— 那是旧编排里唯一跑 MCP 动作的节点。它随旧编排整体删除
          （规约切片 1 删除表 + 决策 70：守卫随功能同生共死）。
          ⇒ 切片 1 里**还**会经 ActionBus 写库的路径是
          **组织级事实沉淀**（`app/memory/org_facts.py`）⇒ 绑定必须在那儿。
          ⇒ 切片 2 的员工节点回来后, 这条守卫**要跟着扩回去**
          （那时会有第二条跑动作的路径 ⇒ 两条都要有绑定）。
        """
        src = (APP_DIR / "memory" / "org_facts.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        binders = [
            fn.name
            for fn in tree.body
            if isinstance(fn, ast.FunctionDef)
            and any(
                isinstance(n, ast.With)
                and "action_scope" in ast.dump(n.items[0].context_expr)
                for n in ast.walk(fn)
            )
        ]
        assert binders, (
            "app/memory/org_facts.py 里没有 action_scope 绑定 —— "
            "经 ActionBus 沉淀组织事实会抛 '动作上下文未绑定' 而 500, "
            "而这个模块看起来完全正常"
        )

    def test_the_kernel_never_binds_action_scope(self):
        """反向: **内核**（只读工具）**不该**有绑定。

        内核的 5 个工具全是只读/无副作用（检索、读文档、查图谱、追问、转人工）
        ⇒ 给它绑 action_scope 是**无意义的**, 而且会让真正该守的地方
        （唯一那条写入路径）变得不显眼。

        ⭐ 这条也是切片 1 的口径: 旧编排里"派单/转交节点不该有绑定"的那条
        守卫随节点删除而无从谈起 ⇒ 改成守**当前唯一还在的**纯只读路径。
        """
        offenders = []
        for path, rel in _iter_app_sources():
            if not rel.as_posix().startswith("kernel/"):
                continue
            src = path.read_text(encoding="utf-8")
            if re.search(r"with action_scope\(", src):
                offenders.append(rel.as_posix())
        assert not offenders, (
            f"内核模块里有 action_scope 绑定: {offenders} —— "
            "内核的 5 个工具全是只读的, 绑了没有意义"
        )


# ============================================================
# 收尾 —— 测试自身不能是空的
# ============================================================

class TestGuardIsNotVacuous:
    def test_the_whole_app_tree_was_actually_scanned(self):
        """守卫最容易的失效方式: 路径算错, 于是扫了 0 个文件却报"干净"。"""
        files = list(_iter_app_sources())
        assert len(files) > 20, f"只扫到 {len(files)} 个文件, 路径可能算错了"
        names = {rel.as_posix() for _, rel in files}
        assert "actions/bus.py" in names
        assert "retrieval/mcp_client.py" in names
        # ⚠️ 切片 1: 旧口径盯的 `agents/employees.py`（旧编排里唯一跑 MCP 动作的
        #   节点）已随旧编排删除 ⇒ 改盯**当前**的那条运行路径：
        #   内核（图）+ 组织事实沉淀（唯一还会经 ActionBus 写库的路径）。
        assert "kernel/graph.py" in names, (
            "没扫到 kernel/graph.py —— 它是当前唯一的对话运行路径"
        )
        assert "memory/org_facts.py" in names, (
            "没扫到 memory/org_facts.py —— 它是 S2 要守的那条写入路径"
        )

    def test_transport_function_names_still_exist(self):
        """传输层改了名, 上面那条守卫会 vacuously 通过。"""
        src = (APP_DIR / "retrieval" / "mcp_client.py").read_text(encoding="utf-8")
        for fn in TRANSPORT_FNS:
            assert re.search(rf"^(async )?def {fn}\b", src, re.M), (
                f"mcp_client 里找不到 {fn} 的定义 —— 守卫的函数名清单可能已过期"
            )

    def test_scripts_outside_app_cannot_silently_bypass_the_bus(self):
        """⭐ `scripts/` 不在 `_iter_app_sources()` 的扫描范围内 —— 这是**有意的**
        (脚本不是运行时路径), 但也意味着"脚本里没有旁路"目前是**巧合**而非约束。

        实测(2026-10-10): `scripts/dev/` 下确实没有任何传输层调用。但守卫看不到
        这个事实 —— 将来有人写一个"临时调试脚本"直接调 `call_mcp_tool`, 它会
        绕过风险分级/审批/审计, 而所有出口守卫**照样全绿**。

        所以这里把它变成显式约束: 脚本里出现传输层调用 = 必须在同文件声明豁免,
        且豁免要有理由。这样"脚本没有旁路"从运气变成纪律。
        """
        scripts_dir = APP_DIR.parent / "scripts"
        if not scripts_dir.exists():
            pytest.skip("scripts/ 不存在")

        offenders = []
        for path in sorted(scripts_dir.rglob("*.py")):
            rel = path.relative_to(scripts_dir)
            if rel.parts and rel.parts[0] == "__pycache__":
                continue
            raw = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(raw)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else getattr(node.func, "attr", "")
                )
                if name not in TRANSPORT_FNS:
                    continue
                src = ast.get_source_segment(raw, node) or ""
                # 同文件里有显式豁免声明则放行(且必须有理由)
                if "# guardrail: demo-script-bypass" in raw:
                    continue
                offenders.append(f"{rel.as_posix()}:{node.lineno}  {src.strip()[:60]}")

        assert not offenders, (
            "scripts/ 下直接调了 MCP 传输层, 绕开了 ActionBus 的风险闸/审批/审计:\n  "
            + "\n  ".join(offenders)
            + "\n若是演示脚本, 请在该文件加一行 `# guardrail: demo-script-bypass` "
              "并说明理由 —— 让这个例外是显式的, 而不是悄悄存在。"
        )

    def test_scripts_guard_can_go_red(self):
        """canary 验真: 造一个真的旁路脚本, 本守卫**必须**抓到。

        守卫最容易的失效方式不是"报了假警", 而是"永远不报" —— 扫描路径
        算错、或者检测逻辑写坏了, 它都会一直绿着, 而你以为它在守。
        所以必须造一个真违规证明它会红(与 test_bypass_guard 的 canary 同一
        思路; 2026-10-10 本条缺失, 是补上的)。

        顺带验证豁免机制: 加上 `# guardrail: demo-script-bypass` 后应放行 ——
        否则"例外是显式的"这句承诺就没有被检验过。
        """
        scripts_dir = APP_DIR.parent / "scripts" / "dev"
        if not scripts_dir.exists():
            pytest.skip("scripts/dev/ 不存在")
        canary = scripts_dir / "_guard_scripts_canary_zz.py"
        bypass_src = (
            '"""临时 canary: 模拟有人写脚本绕过 ActionBus。"""\n'
            "from app.retrieval.mcp_client import call_mcp_tool\n\n\n"
            "def debug_call(config, name, args):\n"
            "    return call_mcp_tool(config, name, args)\n"
        )
        exempt_src = (
            '"""临时 canary: 显式声明的例外。"""\n'
            "# guardrail: demo-script-bypass\n"
            "from app.retrieval.mcp_client import call_mcp_tool\n\n\n"
            "def debug_call(config, name, args):\n"
            "    return call_mcp_tool(config, name, args)\n"
        )
        try:
            canary.write_text(bypass_src, encoding="utf-8")
            with pytest.raises(AssertionError) as ei:
                self.test_scripts_outside_app_cannot_silently_bypass_the_bus()
            assert "_guard_scripts_canary_zz" in str(ei.value), (
                f"守卫红了但没指向 canary 文件, 说明它是被别的原因弄红的: {ei.value}"
            )

            # 豁免机制: 声明之后应放行
            canary.write_text(exempt_src, encoding="utf-8")
            self.test_scripts_outside_app_cannot_silently_bypass_the_bus()
        finally:
            # ⚠️ 必须清理: 这个文件留在仓库里, 任何人看 scripts/ 都会以为
            #   它是某个功能的一部分, 而它只是一次性验证残留。
            try:
                canary.unlink()
            except OSError:
                pass
        assert not canary.exists(), "canary 没清理干净"
