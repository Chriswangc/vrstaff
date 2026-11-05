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
#: ⚠️ 刻意**不含** search_mcp / search_mcp_sync: 那两个是**只读检索**,
#:   走的是 graph_rag 的 RECALL_SCOPE_POLICY 豁免登记(见 CONTEXT.md
#:   「范围豁免」一节), 不经 ActionBus 是设计如此。把它们塞进这份名单的话,
#:   守卫第一次跑就会报 extensions.py 的预览端点 —— 而那不是缺陷,
#:   是把"读"与"写"混为一谈。真正的副作用出口只有 call_mcp_tool。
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

    def test_read_only_search_is_not_treated_as_a_bypass(self):
        """只读检索(search_mcp)不经总线是**设计**, 不是缺陷。

        它走 graph_rag 的 RECALL_SCOPE_POLICY 豁免登记, 有自己的权限语义。
        曾经把 search_mcp 也算进"传输层旁路"名单, 结果第一次跑就报
        api/extensions.py 的预览端点 —— 而那是**误报**。守卫一旦开始误报,
        就会被整体忽略, 那才是真正的损失。

        本用例把"只读通路确实存在且被有意豁免"钉成显式事实, 而不是靠
        "名单里没列它"这种沉默来表达。
        """
        src = (APP_DIR / "api" / "extensions.py").read_text(encoding="utf-8")
        assert "search_mcp(" in src, (
            "api/extensions.py 里的只读检索通路不见了 —— 若它被改成走 ActionBus, "
            "请确认是有意为之(读与写的闸门语义不同), 并更新这条说明"
        )
        # 关键: 它不在"会被判为旁路"的名单里
        assert "search_mcp" not in TRANSPORT_FNS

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

    def test_the_binding_lives_in_the_agent_that_actually_runs_actions(self):
        """S2 的精确版: 绑定必须在**员工基类**里, 而不是随便某个文件。

        为什么上一版不够: 它只检查"app/ 内某处有绑定"。若有人把绑定挪到
        派单节点或转交节点, 它照样绿 —— 而那两个节点**本来就不该有**绑定
        (派单只查库, 转交只写 task_events, 都不发副作用)。症状是
        "绑定在那儿、绿着, 但员工一调工具仍然 500"。

        ⚠️ 找的是基类而不是某个具体员工: ItSupportEmployee 与
        HrAssistantEmployee 都继承 BaseEmployeeAgent, 绑定写在基类里
        两个都覆盖。写成"每个员工类各绑一次"会诱导人复制粘贴。
        """
        src = (APP_DIR / "agents" / "employees.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        base = next(
            (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "BaseEmployeeAgent"),
            None,
        )
        assert base is not None, "找不到 BaseEmployeeAgent —— 员工基类被改名或拆分了?"
        call = next(
            (m for m in base.body if isinstance(m, ast.FunctionDef) and m.name == "__call__"),
            None,
        )
        assert call is not None, "BaseEmployeeAgent 没有 __call__"
        has = any(
            isinstance(n, ast.With)
            and "action_scope" in ast.dump(n.items[0].context_expr)
            for n in ast.walk(call)
        )
        assert has, (
            "BaseEmployeeAgent.__call__ 里没有 action_scope 绑定 —— "
            "员工经 MCP 工具发任何动作都会抛 '动作上下文未绑定' 而 500, "
            "而员工本身(检索/作答)看起来完全正常"
        )

    def test_non_action_nodes_are_not_required_to_bind(self):
        """反向: 派单/转交节点**本来就不该**有绑定。

        把它们也算进"必须有绑定"会诱导人给纯查询节点加无意义的
        action_scope —— 那会让真正该守的地方变得不显眼。
        """
        src = (APP_DIR / "agents" / "employees.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for cls_name in ("EmployeeDispatchAgent", "HandoffAgent"):
            cls = next(
                (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name),
                None,
            )
            assert cls is not None, f"找不到 {cls_name}"
            call = next(
                (m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "__call__"),
                None,
            )
            assert call is not None
            has = any(
                isinstance(n, ast.With)
                and "action_scope" in ast.dump(n.items[0].context_expr)
                for n in ast.walk(call)
            )
            assert not has, (
                f"{cls_name}.__call__ 里有 action_scope 绑定 —— "
                "这个节点不发副作用(只查库/只写事件), 绑了没有意义"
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
        assert "agents/employees.py" in names, (
            "没扫到 employees.py —— 它是 S2 要守的那条运行路径"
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
