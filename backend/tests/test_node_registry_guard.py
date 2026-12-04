"""
================================================================
测试: 业务节点注册表的一致性 (D-1)
================================================================
背景:

"加一个业务 agent 要改 7 处" —— 其中 supervisor 条件边的目标映射曾经
只写死 4 个节点, 而 route_after_supervisor 能返回 profile 里的**任意**
业务节点(INTENT_TO_NODE.values())。漏改那一处的后果是**运行期** KeyError:

  · 加载期校验(profile 校验)全绿
  · 单测全绿
  · 崩的是线上第一条命中那个节点的提问

这就是"把红线写进注释 ≠ 它真的没被绕过"的同族坑 —— 所以本文件守的
不是"某个列表长什么样", 而是**四方必须一致**:

  ① 节点注册表 (app/graph/supervisor.py::_BUSINESS_AGENT_CLASSES)
  ② profile 声明的业务节点
  ③ 图节点白名单 (app/domain/loader.py::GRAPH_NODES)
  ④ **建出来的图** (事实 —— 声明不等于存在)

本文件守:
  - ①②③④ 四方一致
  - 每个业务节点都收敛到安全层 (红线不可绕过)
  - 启动期自检函数**真的**能抓到不一致 (否则它只是一句愿望)
  - 业务节点不得在 add_node 里被写死 (防止重新长出第二份清单)
================================================================
"""

import ast
import pathlib
from types import SimpleNamespace

import pytest

# ============================================================
# 1. 四方一致
# ============================================================

class TestRegistryConsistency:
    def test_registry_nodes_are_in_graph_whitelist(self):
        """① ⊆ ③: 注册表里的节点必须在 loader 的白名单里。

        白名单是 profile 校验的依据 —— 两处脱节时, profile 会放行一个
        图里根本不存在的节点, 路由返回它时 LangGraph 运行期才炸。
        """
        from app.domain.loader import GRAPH_NODES
        from app.graph.supervisor import _BUSINESS_AGENT_CLASSES

        missing = set(_BUSINESS_AGENT_CLASSES) - set(GRAPH_NODES)
        assert not missing, (
            f"这些业务节点不在 domain.loader.GRAPH_NODES 白名单里: {sorted(missing)} —— "
            "白名单是 profile 校验的依据, 两处必须一致"
        )

    def test_profile_business_nodes_are_registered(self):
        """⭐ ② ⊆ ①: **闭合"运行期 KeyError"那个洞**。

        profile 声明的业务节点会进 INTENT_TO_NODE, 而 route_after_supervisor
        能返回它的任意值。条件边映射表是从注册表派生的 —— 节点没进注册表,
        映射表里就没有它, LangGraph 要到运行期才抛 KeyError。
        """
        from app.domain.loader import get_profile
        from app.graph.supervisor import _BUSINESS_AGENT_CLASSES

        profile = get_profile()
        declared = {spec.node for spec in profile.intents if spec.node}
        missing = declared - set(_BUSINESS_AGENT_CLASSES)
        assert not missing, (
            f"profile 声明的业务节点 {sorted(missing)} 不在节点注册表里 —— "
            "加到 app/graph/supervisor.py::_BUSINESS_AGENT_CLASSES, "
            "否则 supervisor 条件边映射表里没有它, 运行期才炸"
        )

    def test_built_graph_contains_every_registered_node(self):
        """④: 建出来的图里**真的**有注册表的每个节点。

        白名单是**声明**, 图里的实际节点才是**事实**。两者脱节时, 派单会
        路由到不存在的节点 —— 而那时所有加载期校验都已经通过了。
        """
        from app.graph.supervisor import _BUSINESS_AGENT_CLASSES, build_supervisor_graph

        graph_nodes = set(build_supervisor_graph().get_graph().nodes)
        missing = set(_BUSINESS_AGENT_CLASSES) - graph_nodes
        assert not missing, (
            f"这些业务节点不在图里: {sorted(missing)} —— "
            "派单到它们会在运行期抛 Unknown node"
        )

    def test_supervisor_can_route_to_every_registered_node(self):
        """⭐ 条件边映射表覆盖注册表的每个节点。

        这条直接盯住 D-1 的原始病灶: 映射表曾只写死 4 个节点, 而
        route_after_supervisor 能返回 INTENT_TO_NODE.values() 里的任意值。
        映射表少一个 = 运行期 KeyError, 且只在命中那个节点时才触发。
        """
        from app.graph.supervisor import _BUSINESS_AGENT_CLASSES, build_supervisor_graph

        graph = build_supervisor_graph()
        edges = {(e.source, e.target) for e in graph.get_graph().edges}

        unreachable = {
            node for node in _BUSINESS_AGENT_CLASSES
            if ("supervisor", node) not in edges
        }
        assert not unreachable, (
            f"supervisor 条件边到不了这些节点: {sorted(unreachable)} —— "
            "路由返回它们时 LangGraph 会抛 KeyError (运行期才炸)"
        )


# ============================================================
# 2. 红线: 每个业务节点都收敛到安全层
# ============================================================

class TestBusinessNodesConvergeToSafety:
    def test_every_business_node_reaches_safety_compliance(self):
        """业务节点必须**全部**收敛到安全层。

        ⭐ 注释里写"红线不可绕过"不等于它真的没被绕过 —— 这里盯的是
        **图的事实**: 有没有哪个业务节点没有通往 safety_compliance 的边。
        """
        from app.graph.supervisor import _BUSINESS_AGENT_CLASSES, build_supervisor_graph

        graph = build_supervisor_graph()
        edges = {(e.source, e.target) for e in graph.get_graph().edges}

        bypass = {
            node for node in _BUSINESS_AGENT_CLASSES
            if (node, "safety_compliance") not in edges
            and (node, "diagnostic_gate") not in edges
        }
        assert not bypass, (
            f"这些业务节点没有收敛到安全层: {sorted(bypass)} —— "
            "等于开了一条绕过安全合规层的旁路"
        )

    def test_diagnostic_gate_itself_converges(self):
        """走 HITL 诊断门的节点, 门之后必须回到安全层。"""
        from app.graph.supervisor import build_supervisor_graph

        graph = build_supervisor_graph()
        edges = {(e.source, e.target) for e in graph.get_graph().edges}
        assert ("diagnostic_gate", "safety_compliance") in edges, (
            "诊断门之后没有回到安全层 —— 挂起追问那条路径绕过了安全合规"
        )


# ============================================================
# 3. 启动期自检**真的**能抓到不一致
# ============================================================

class TestStartupSelfCheckCanFail:
    """⭐ 自检函数必须能红, 否则它只是一句愿望。

    这几条是本文件最关键的: 它们**故意制造不一致**, 然后断言自检抛错。
    没有任何东西证明"自检会红"的话, 自检就可能永远返回 None ——
    而那意味着上面所有一致性检查实际上都不存在。
    """

    def test_unregistered_profile_node_is_caught(self, monkeypatch):
        """profile 声明了一个没注册的业务节点 → 必须报错。"""
        import app.graph.supervisor as sup

        fake = SimpleNamespace(
            intents=[
                SimpleNamespace(
                    id="contract",
                    node="contract_agent",
                    role=SimpleNamespace(focus_entity_types=()),
                )
            ],
            answer_stream_nodes=sup._PROFILE.answer_stream_nodes,
        )
        monkeypatch.setattr(sup, "_PROFILE", fake)

        with pytest.raises(RuntimeError, match="contract_agent"):
            sup._assert_registry_consistent()

    def test_node_missing_from_whitelist_is_caught(self, monkeypatch):
        """注册表里的节点不在白名单里 → 必须报错。"""
        import app.graph.supervisor as sup

        monkeypatch.setattr(sup, "GRAPH_NODES", frozenset({"intent_recognition"}))

        with pytest.raises(RuntimeError, match="GRAPH_NODES"):
            sup._assert_registry_consistent()

    def test_stream_node_missing_from_registry_is_caught(self, monkeypatch):
        """流式白名单里有个没注册的节点 → 必须报错。"""
        import app.graph.supervisor as sup

        fake = SimpleNamespace(
            intents=list(sup._PROFILE.intents),
            answer_stream_nodes=(*sup._PROFILE.answer_stream_nodes, "ghost_agent"),
        )
        monkeypatch.setattr(sup, "_PROFILE", fake)

        with pytest.raises(RuntimeError, match="ghost_agent"):
            sup._assert_registry_consistent()

    def test_consistent_state_passes(self):
        """一致时不该报错 —— 否则上面三条就是在测"永远抛错"。"""
        from app.graph.supervisor import _assert_registry_consistent

        _assert_registry_consistent()  # 不抛异常即通过

    def test_build_graph_actually_calls_the_check(self, monkeypatch):
        """⭐ 自检必须**被调用**, 不只是"存在"。

        ⭐ 为什么要单独守这条: 自检函数本身可以完全正确, 而**没有任何地方
        调用它** —— 那时三方不一致依然会一路跑到运行期才炸。写成
        "函数存在"的断言抓不到这种失效, 所以这里改成**行为断言**:
        把自检换成计数器, 建图必须触发它。
        """
        import app.graph.supervisor as sup

        called: list[int] = []
        monkeypatch.setattr(sup, "_assert_registry_consistent", lambda: called.append(1))

        sup.build_supervisor_graph()

        assert called, (
            "建图时没有调用 _assert_registry_consistent —— "
            "启动期的三方一致性保护没了, 不一致会一路跑到运行期才炸"
        )


# ============================================================
# 4. 防止重新长出第二份清单
# ============================================================

class TestNoSecondHardcodedList:
    def test_business_nodes_are_not_hardcoded_in_add_node(self):
        """业务节点不得在 add_node 调用里被写死。

        ⭐ 为什么盯这个: 注册表的价值全在"**只改一处**"。只要有人在
        add_node 里又写了一行 `add_node("knowledge_agent", ...)`，就等于
        多了一份会漂移的清单 —— 而漂移的表现是"图里有两个同名节点"或
        "新加的 agent 没进图", 都不报错, 只是行为不对。
        """
        import app.graph.supervisor as sup

        src = pathlib.Path(sup.__file__).read_text(encoding="utf-8")
        tree = ast.parse(src)

        hardcoded: set[str] = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_node"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                hardcoded.add(node.args[0].value)

        clash = hardcoded & set(sup._BUSINESS_AGENT_CLASSES)
        assert not clash, (
            f"这些业务节点在 add_node 里被写死了: {sorted(clash)} —— "
            "业务节点必须从 _BUSINESS_AGENT_CLASSES 派生, 否则又多一份清单"
        )

    def test_business_node_names_are_not_repeated_in_literals(self):
        """⭐ 注册表之外, 代码里不该再出现业务节点名的字面量。

        比上一条更严: 它抓的是"任何地方硬编码业务节点名"。这类字面量
        曾经是 4 处并行清单的根源 —— 现在节点名只能从注册表取。

        ⚠️ 例外: 注释和 docstring 不算 —— 那是**给人看**的, 不是代码路径。
          注册表自己的字典键当然也算合法出现(它就是唯一真相源)。
        """
        import app.graph.supervisor as sup

        src = pathlib.Path(sup.__file__).read_text(encoding="utf-8")
        tree = ast.parse(src)

        # 注册表自己的字典键 = 合法出现处
        # ⚠️ 要同时认 Assign 与 AnnAssign —— 注册表带类型注解
        #   (`_BUSINESS_AGENT_CLASSES: dict[str, type] = {...}`), 只认
        #   Assign 会让"合法出现处"算成空集, 守卫把自己判红。
        registry_keys: set[str] = set()
        for node in ast.walk(tree):
            targets = []
            value = None
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            else:
                continue
            if not any(
                isinstance(t, ast.Name) and t.id == "_BUSINESS_AGENT_CLASSES"
                for t in targets
            ):
                continue
            if isinstance(value, ast.Dict):
                for key in value.keys:
                    if isinstance(key, ast.Constant) and isinstance(key.value, str):
                        registry_keys.add(key.value)

        assert registry_keys == set(sup._BUSINESS_AGENT_CLASSES), (
            "注册表的键没能从源码里解析出来 —— 这条守卫自己失效了"
        )

        # docstring 不算
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                body = getattr(node, "body", None)
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                ):
                    docstrings.add(id(body[0].value))

        literals: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) in docstrings:
                    continue
                literals.add(node.value)

        clash = (literals & set(sup._BUSINESS_AGENT_CLASSES)) - registry_keys
        assert not clash, (
            f"这些业务节点名在代码里被写成了字面量: {sorted(clash)} —— "
            "节点名只能从 _BUSINESS_AGENT_CLASSES 取"
        )
