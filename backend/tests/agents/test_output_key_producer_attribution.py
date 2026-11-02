"""E2 守卫: output_key 碰撞的**生产者归因**。

背景 (方案 E2):
    agent_outputs 是一个**扁平 dict**, 多个节点可以写**同一个键**。
    而这在本项目里是**有意为之**, 不是配置错误:

        knowledge ← knowledge_agent + it_support_employee
                    + finance_employee + ops_employee + researcher_employee
        business  ← business_agent + hr_assistant_employee + sales_employee

    员工复用 fusion_priority 里已有的键, 是因为 fusion 只认那几个键 ——
    员工写自己的新键就永远选不中(见 employees.py 的 "复用现有 fusion 优先级里的键")。

    代价是: **覆盖是常态**。员工转交(handoff)时, 接手人写的键与转交人
    **完全相同** → 覆盖 → 前一个答案静默消失。

    覆盖本身是对的(用户就该看到最终接手人的答案), 但"没人说得清答案是谁写的"
    是真的问题: 排查时看到 agent_outputs["knowledge"], 分不清是知识管家、
    财务员工, 还是转交后的 IT 员工。

⭐ 处置不是"禁止碰撞"(那会推翻员工复用键的设计), 而是**记录生产者**:
    谁写谁记 → collisions() 能明确回答"这个键被谁覆盖过"。

⭐ 本文件守三件事:
    1. **静态**: 节点 → output_key 的映射与**已知清单**一致,
       且碰撞集合与**已知碰撞清单**一致 ——
       新增一个复用键的员工却没登记, 就红。否则"碰撞"会从
       "有意的设计" 慢慢变成 "谁也说不清的历史遗留"。
    2. **行为**: 写答案的 agent 确实自记了生产者记录。
    3. **不污染**: produce 记录**不得**影响回环判据
       (pass_count 数 escalation、used_agents 数 dispatch)。
"""

from __future__ import annotations

import ast
import pathlib

import pytest

# ============================================================
# 1. 静态清单: 节点 → output_key
# ============================================================

#: 业务 agent: 图节点名 → output_key (节点名 == agent.name)
EXPECTED_BUSINESS_KEYS: dict[str, str] = {
    "knowledge_agent": "knowledge",
    "business_agent": "business",
    "troubleshooting": "troubleshoot",
    "claim_agent": "claim",
    "general_conversation": "general",
}

#: 员工: 员工节点名 → output_key (节点名 == 员工 agent.name)
EXPECTED_EMPLOYEE_KEYS: dict[str, str] = {
    "it_support_employee": "knowledge",
    "finance_employee": "knowledge",
    "ops_employee": "knowledge",
    "researcher_employee": "knowledge",
    "hr_assistant_employee": "business",
    "sales_employee": "business",
    # 2026-10-26: 虚拟前台复用 "general"(fusion_priority 最低档) ——
    # 引导话术与通用闲聊同属"非业务答案", 不压业务产出。
    "front_desk_employee": "general",
}

#: ⭐ 已知碰撞清单 —— output_key → 共享它的节点们。
#:   新增节点复用某个键却没登记这里 → 守卫变红 → 逼人回答
#:   "这次复用是有意的吗, 答案会被覆盖吗"。
EXPECTED_COLLISIONS: dict[str, set[str]] = {
    "knowledge": {
        "knowledge_agent",
        "it_support_employee",
        "finance_employee",
        "ops_employee",
        "researcher_employee",
    },
    "business": {
        "business_agent",
        "hr_assistant_employee",
        "sales_employee",
    },
    # 2026-10-26: front_desk 复用 general —— 与 general_conversation 碰撞。
    # 前台只在被主管咨询/指定受理时产出, 与通用闲聊节点不在同一条路径上,
    # 覆盖不会发生; 登记在册是为了让"谁写了 general"永远可回答。
    "general": {
        "general_conversation",
        "front_desk_employee",
    },
}


def _collect_declared_keys() -> dict[str, str]:
    """从**运行中的注册表**收集 节点名 → output_key (不手写第二份真相源)"""
    from app.graph.supervisor import _AGENT_CLASS_BY_NODE

    out = {node: cls.output_key for node, cls in _AGENT_CLASS_BY_NODE.items()}
    from app.agents.employees import _EMPLOYEE_INSTANCES

    for inst in _EMPLOYEE_INSTANCES.values():
        if inst.output_key:
            out[inst.name] = inst.output_key
    return out


class TestDeclaredKeyInventory:
    def test_business_agent_keys_match_inventory(self):
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        actual = {node: cls.output_key for node, cls in _AGENT_CLASS_BY_NODE.items()}
        assert actual == EXPECTED_BUSINESS_KEYS, (
            f"业务 agent 的 output_key 清单变了: 期望 {EXPECTED_BUSINESS_KEYS}, 实际 {actual}。"
            "改 output_key 会影响 fusion 选中哪一份答案, 必须同步更新本清单并确认下游"
        )

    def test_employee_keys_match_inventory(self):
        from app.agents.employees import _EMPLOYEE_INSTANCES

        actual = {
            inst.name: inst.output_key
            for inst in _EMPLOYEE_INSTANCES.values()
            if inst.output_key
        }
        assert actual == EXPECTED_EMPLOYEE_KEYS, (
            f"员工的 output_key 清单变了: 期望 {EXPECTED_EMPLOYEE_KEYS}, 实际 {actual}。"
            "员工复用 fusion 的键是有意设计, 但复用关系必须登记在册"
        )

    def test_collision_set_matches_known_inventory(self):
        """⭐ 碰撞集合必须与已知清单**完全一致**

        新增碰撞(没登记) → 红; 消除了碰撞(登记还在) → 也红。
        两种方向都要红 —— 只查"新增"会让清单慢慢过期, 只查"精确相等"
        才能保证清单描述的是**当前事实**。
        """
        declared = _collect_declared_keys()
        by_key: dict[str, set[str]] = {}
        for node, key in declared.items():
            by_key.setdefault(key, set()).add(node)

        actual_collisions = {
            key: nodes for key, nodes in by_key.items() if len(nodes) > 1
        }
        assert actual_collisions == EXPECTED_COLLISIONS, (
            f"output_key 碰撞集合变了:\n期望 {EXPECTED_COLLISIONS}\n实际 {actual_collisions}。"
            "复用键是有意设计, 但新增/移除复用必须显式登记 —— "
            "否则'谁覆盖了答案'这个问题永远查不清"
        )

    def test_every_collision_key_is_in_fusion_priority(self):
        """共享的键必须在 fusion_priority 里, 否则写进去也选不中"""
        from app.domain.loader import get_profile

        profile = get_profile()
        for key in EXPECTED_COLLISIONS:
            assert key in profile.fusion_priority, (
                f"{key} 有多个节点在写, 却不在 fusion_priority 里 —— "
                "这些答案永远不会被选中"
            )


# ============================================================
# 2. 行为: 写答案的 agent 自记生产者
# ============================================================

class TestProducerRecording:
    def test_knowledge_agent_records_producer(self):
        """无结果分支(不需要 LLM)也要记 —— 那条路径最容易被漏掉"""
        from app.agents import knowledge as kn_mod
        from app.agents.knowledge import KnowledgeAgent
        from langchain_core.messages import HumanMessage

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(kn_mod, "grounded_retrieve", lambda **kw: {
                "merged": [], "context_text": "", "has_results": False,
                "is_high_risk": True, "vector_results": [], "bm25_results": [],
                "graph_results": [], "weknora_results": [], "reranked": False,
            })
            out = KnowledgeAgent()({
                "messages": [HumanMessage(content="无关问题")], "entities": [],
            })

        produces = [
            e for e in (out.get("dispatch_log") or []) if e.get("type") == "produce"
        ]
        assert len(produces) == 1, f"知识管家没记生产者: {out.get('dispatch_log')}"
        assert produces[0]["node"] == "knowledge_agent"
        assert produces[0]["output_key"] == "knowledge"

    def test_producer_record_matches_declared_output_key(self):
        """produce 记录里的键必须来自**声明**, 不是硬编码"""
        from app.agents import business as biz_mod
        from app.agents.business import BusinessAgent
        from langchain_core.messages import HumanMessage

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(biz_mod, "grounded_retrieve", lambda *a, **kw: {
                "merged": [], "context_text": "", "has_results": False,
                "is_high_risk": True, "vector_results": [], "bm25_results": [],
                "graph_results": [], "weknora_results": [], "reranked": False,
            })
            out = BusinessAgent()({
                "messages": [HumanMessage(content="无关问题")], "entities": [],
            })

        produces = [
            e for e in (out.get("dispatch_log") or []) if e.get("type") == "produce"
        ]
        assert len(produces) == 1
        assert produces[0]["output_key"] == BusinessAgent.output_key

    def test_with_producer_keeps_existing_dispatch_log(self):
        """⭐ 合并而不是覆盖 —— 调用方自带的派单记录不能被吞掉

        supervisor 的 direct 分支就是这种形状: 先记一条派单, 再写答案。
        覆盖会让"派了谁"这条事实消失, 溯源只剩半边。
        """
        from app.agents.knowledge import KnowledgeAgent

        agent = KnowledgeAgent()
        existing = [{"type": "dispatch", "decision": "knowledge_agent"}]
        out = agent.with_producer(
            {"dispatch_log": existing},
            {"agent_outputs": {"knowledge": "x"}, "dispatch_log": list(existing)},
        )
        types = [e.get("type") for e in out["dispatch_log"]]
        assert types == ["dispatch", "produce"], f"记录被覆盖或顺序错了: {out['dispatch_log']}"

    def test_with_producer_reads_state_when_result_has_no_log(self):
        """result 没带 dispatch_log 时, 应从 state 里接着写"""
        from app.agents.knowledge import KnowledgeAgent

        agent = KnowledgeAgent()
        state = {"dispatch_log": [{"type": "dispatch", "decision": "knowledge_agent"}]}
        out = agent.with_producer(state, {"agent_outputs": {"knowledge": "x"}})
        assert [e.get("type") for e in out["dispatch_log"]] == ["dispatch", "produce"]

    def test_agent_without_output_key_records_nothing(self):
        """不写答案的 agent(intent/entity/safety)不该产生生产者记录"""
        from app.agents.intent import IntentRecognitionAgent

        out = IntentRecognitionAgent().with_producer({}, {"intent": "knowledge"})
        assert "dispatch_log" not in out


# ============================================================
# 3. AST 守卫: 每个产答案的 agent 都调用了 with_producer
# ============================================================

_AGENTS_DIR = pathlib.Path(__file__).resolve().parents[2] / "app" / "agents"
_GRAPH_DIR = pathlib.Path(__file__).resolve().parents[2] / "app" / "graph"


def _scan_paths() -> list[pathlib.Path]:
    """要扫的源码: 业务 agent + graph 下的 supervisor(它也写 agent_outputs)"""
    return sorted(_AGENTS_DIR.glob("*.py")) + [_GRAPH_DIR / "supervisor.py"]


def _class_infos(paths: list[pathlib.Path]) -> dict[str, dict]:
    """class 名 → {"bases": [...], "calls": True/False/None(未定义 __call__)}"""
    info: dict[str, dict] = {}
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases: list[str] = []
            for b in node.bases:
                if isinstance(b, ast.Name):
                    bases.append(b.id)
                elif isinstance(b, ast.Attribute):
                    bases.append(b.attr)
            calls: bool | None = None
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "__call__":
                    calls = any(
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr == "with_producer"
                        for sub in ast.walk(fn)
                    )
            info[node.name] = {"bases": bases, "calls": calls}
    return info


def _resolves_calls_with_producer(
    info: dict[str, dict], name: str, seen: frozenset[str] = frozenset()
) -> bool | None:
    """该类**最终生效**的 __call__ 是否调用 with_producer (沿继承链回溯)。

    ⚠️ 必须回溯继承链: 员工类(ItSupportEmployee 等)自己不定义 __call__,
      它继承 BaseEmployeeAgent.__call__ —— 只看类自己的定义会把
      **全部员工**判成"没记生产者", 守卫从此只会误报。
      None = 找不到定义(非本题材, 当作未覆盖)。
    """
    if name in seen:
        return None
    seen = seen | {name}
    d = info.get(name)
    if d is None:
        return None
    if d["calls"] is not None:
        return d["calls"]
    for base in d["bases"]:
        found = _resolves_calls_with_producer(info, base, seen)
        if found is not None:
            return found
    return None


def test_every_answer_agent_calls_with_producer():
    """⭐ 静态兜底: 漏掉一个 agent, 行为守卫未必覆盖得到

    行为守卫只覆盖了"不需要 LLM"的那条路径(无结果分支);
    这条 AST 守卫把**所有**产答案的 agent 都圈住 ——
    新加一个 agent 忘了自记生产者, 这里立刻红。

    ⚠️ 用 AST 而不是扫字符串: 字符串扫描会被注释与 docstring 里的
    "with_producer" 骗过, 也会漏掉换行/别名调用。
    ⚠️ 沿继承链回溯: 员工类不自己定义 __call__, 继承基类的。
    """
    declared = _collect_declared_keys()
    from app.graph.supervisor import _AGENT_CLASS_BY_NODE

    expected_classes: set[str] = {cls.__name__ for cls in _AGENT_CLASS_BY_NODE.values()}
    from app.agents.employees import _EMPLOYEE_INSTANCES

    expected_classes |= {type(inst).__name__ for inst in _EMPLOYEE_INSTANCES.values()}
    expected_classes.add("SupervisorAgent")

    info = _class_infos(_scan_paths())
    missing = sorted(
        name
        for name in expected_classes
        if _resolves_calls_with_producer(info, name) is not True
    )
    assert not missing, (
        f"这些产答案的 agent 没调用 with_producer: {missing}。"
        "它们写的 agent_outputs 会**没有生产者**, 覆盖发生时无从追溯。"
        "产答案的 agent 必须自记生产者(见 BaseAgent.with_producer)"
    )
    assert declared, "节点清单为空 —— 这条测试会空跑"


# ============================================================
# 4. 侧车查询函数
# ============================================================

class TestProducerQueries:
    def test_producers_groups_by_output_key(self):
        from app.graph.dispatch_log import producers

        state = {
            "dispatch_log": [
                {"type": "produce", "node": "knowledge_agent", "output_key": "knowledge"},
                {"type": "produce", "node": "it_support_employee", "output_key": "knowledge"},
                {"type": "produce", "node": "business_agent", "output_key": "business"},
            ]
        }
        p = producers(state)
        assert p["knowledge"] == ["knowledge_agent", "it_support_employee"]
        assert p["business"] == ["business_agent"]

    def test_producer_of_returns_last_writer(self):
        """后写赢 —— 覆盖语义"""
        from app.graph.dispatch_log import producer_of

        state = {
            "dispatch_log": [
                {"type": "produce", "node": "it_support_employee", "output_key": "knowledge"},
                {"type": "produce", "node": "finance_employee", "output_key": "knowledge"},
            ]
        }
        assert producer_of(state, "knowledge") == "finance_employee"

    def test_producer_of_unknown_key_is_empty(self):
        from app.graph.dispatch_log import producer_of

        assert producer_of({"dispatch_log": []}, "knowledge") == ""

    def test_collisions_reports_multiple_producers(self):
        from app.graph.dispatch_log import collisions

        state = {
            "dispatch_log": [
                {"type": "produce", "node": "knowledge_agent", "output_key": "knowledge"},
                {"type": "produce", "node": "finance_employee", "output_key": "knowledge"},
                {"type": "produce", "node": "claim_agent", "output_key": "claim"},
            ]
        }
        c = collisions(state)
        assert len(c) == 1
        assert c[0]["output_key"] == "knowledge"
        assert set(c[0]["nodes"]) == {"knowledge_agent", "finance_employee"}

    def test_collisions_ignores_repeated_same_node(self):
        """同一个节点写两次不叫碰撞"""
        from app.graph.dispatch_log import collisions

        state = {
            "dispatch_log": [
                {"type": "produce", "node": "knowledge_agent", "output_key": "knowledge"},
                {"type": "produce", "node": "knowledge_agent", "output_key": "knowledge"},
            ]
        }
        assert collisions(state) == []

    def test_dispatch_entries_are_not_counted_as_producers(self):
        """⚠️ dispatch 记录(派了谁)不能被当成生产者(谁写了)"""
        from app.graph.dispatch_log import producers

        state = {
            "dispatch_log": [
                {"type": "dispatch", "decision": "knowledge_agent"},
                {"type": "escalation", "decision": "yes"},
            ]
        }
        assert producers(state) == {}

    def test_produce_entries_do_not_pollute_hop_counters(self):
        """⭐ produce 记录**不得**影响回环判据

        pass_count 数 escalation、used_agents 数 dispatch —— 若 produce
        混进去, 回环的跳数上限与"已派过谁"会算错, 而症状是
        "多跳了几轮"这种很难定位的行为漂移。
        """
        from app.graph.dispatch_log import current_hop, pass_count, used_agents

        state = {
            "dispatch_log": [
                {"type": "produce", "node": "knowledge_agent", "output_key": "knowledge"},
                {"type": "dispatch", "decision": "knowledge_agent"},
                {"type": "escalation", "decision": "yes"},
            ]
        }
        assert pass_count(state) == 1
        assert current_hop(state) == 2
        assert used_agents(state) == ["knowledge_agent"]
