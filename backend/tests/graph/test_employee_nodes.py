"""
================================================================
测试: 员工节点接入图拓扑 (P0-C2b)
================================================================
把 handoff 从"一个纯函数"变成"图里真实走得通的一条边"。

本 slice 的关键风险不是逻辑写错, 而是**静默失效**:
  1. AgentState 少声明一个字段 → LangGraph **静默丢弃**节点返回的同名 key,
     看起来一切正常, 但 handoff 永远不生效(Phase 3 踩过, AGENTS.md §11)
  2. 新节点加进图但没进 GRAPH_NODES → profile 校验与路由两处不一致
  3. 员工节点的答案没进 agent_outputs / fusion_priority → 答案选不中,
     前端看到兜底文案
上面三条都会被下面的用例钉住, 因为它们**都不会报错**。

本文件守的不变量:
  V1  AgentState 声明了 task_id / current_employee / requested_employee /
      handoff_hops 四个字段(防静默丢弃)
  V2  图里存在 employee_dispatch / 两个员工节点 / handoff 四个节点
  V3  GRAPH_NODES 白名单与图里实际注册的节点一致
  V4  task 形态的 state 路由到 employee_dispatch; 非 task 形态走**原路径**
      (既有 48 条 Q&A 用例不受影响, 这是本 slice 不破坏回归的关键)
  V5  dispatch 按任务声明的员工 id 选出节点
  V6  员工请求转交 → 走 handoff; 不请求 → 直达 safety_compliance(红线不被绕)
  V7  handoff 节点更新 current_employee / handoff_hops, 并写一条 task_event
  V8  非法转交目标被拒, 员工保持不变
  V9  ⭐ 端到端: 派单 → 员工A → 转交 → 员工B → 安全层, 全程只跑真图
  V10 转交跳数用尽后不再转交(与 handoff.plan_handoff 的上限一致)
================================================================
"""

import importlib
import os
import sys

import pytest
from tests._hermetic import no_extensions

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ⭐ 测试期「没配扩展源」闸门（批次 7-AD）—— 本文件实测会拉起 MCP stdio
#   子进程: 员工节点建工具时逐个真跑内置 demo MCP server
#   ⇒ 每个拉起一个 stdio 子进程(2026-10-24 全量审计: 整个 backend/tests
#   共 108 次, 其中 70 次是「意外」)。
#   本文件测的不是扩展源 ⇒ 清单置空(语义 = "没配扩展源")。
#   ⭐ 为什么闸门在**文件里**不在 conftest 里: conftest 的
#   `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
#   ⇒ conftest 级 autouse 装在 app.* 上的补丁**活不过一个用例**
#   (实测: 补丁装上了, 下一个用例模块对象被换掉, 补丁随旧对象被丢弃)。
#   文件级 fixture 晚于它 ⇒ 补丁打在**活着的**模块对象上。
#   详见 tests/test_mcp_spawn_guard.py。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 工具注册中心不起 MCP 子进程。"""
    with no_extensions():
        yield


# ============================================================
# 共享替身: 让"带 task_id 的员工节点"不依赖付费 LLM
# ============================================================

def _stub_llm_no_tools(monkeypatch) -> None:
    """把 `get_llm()` 换成"永不请求工具"的假 LLM。

    为什么需要它: 员工节点只要带 task_id 就会进 `_run_tool_loop`
    (employees.py:474-480), 那里**直接调真供应商**
    (`get_llm().bind_tools(tools).invoke()`)。于是这类用例在没有 LLM 配额的
    环境里必然 429 —— 2026-10-10 实测三条这类用例一起红, 而它们真正要验的
    是"动作上下文的绑定/复原"或"检索调用契约", 与 LLM 毫无关系。

    ⚠️ 必须 patch **app.utils.llm.get_llm**(源头), 而不是
       `app.agents.employees.get_llm` —— employees.py 的 get_llm 是
       **函数内 import**(第 458 行), 调用时才从源头取; patch 模块属性
       根本打不到。踩过一次: stub 写对了、调用了, 但测试照旧 429。

    ⚠️ 假 LLM 回一个**无 tool_calls** 的消息: 于是 `_run_tool_loop` 走
    `if not calls: return content` 正常收尾 —— 既不调工具、也不发请求,
    而被验的那段逻辑(上下文绑定 / 检索契约)照样执行到了。
    """
    from types import SimpleNamespace

    class _FakeLLM:
        def bind_tools(self, tools):  # noqa: ARG002 - 与真签名同形
            return self

        def invoke(self, messages):  # noqa: ARG002
            return SimpleNamespace(content="（替身）答复", tool_calls=[])

    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: _FakeLLM())


# ============================================================
# V1 / V2 / V3 —— 结构
# ============================================================

class TestGraphStructure:
    def test_state_declares_the_four_fields(self):
        """V1: 少声明一个, LangGraph 就静默丢弃节点的返回 —— 不报错, 只是不生效。"""
        from app.graph.state import AgentState

        for f in ("task_id", "current_employee", "requested_employee", "handoff_hops"):
            assert f in AgentState.__annotations__, (
                f"AgentState 缺 {f} —— 节点返回的同名 key 会被 LangGraph 静默丢弃"
            )

    def test_initial_state_has_defaults(self):
        from app.graph.state import create_initial_state

        st = create_initial_state("hi")
        assert st["task_id"] == ""
        assert st["current_employee"] == ""
        assert st["requested_employee"] == ""
        assert st["handoff_hops"] == 0

    def test_graph_registers_the_employee_nodes(self):
        """V2"""
        from app.graph.supervisor import EMPLOYEE_NODES

        for n in ("employee_dispatch", "it_support_employee", "hr_assistant_employee", "handoff"):
            assert n in EMPLOYEE_NODES, f"图里没有 {n} 节点"

    def test_graph_nodes_whitelist_covers_them(self):
        """V3: 白名单与实际注册必须一致, 否则两处各说各话。"""
        from app.domain.loader import GRAPH_NODES
        from app.graph.supervisor import EMPLOYEE_NODES

        missing = [n for n in EMPLOYEE_NODES if n not in GRAPH_NODES]
        assert not missing, f"这些节点在图里但不在 GRAPH_NODES 白名单: {missing}"

    def test_employees_have_output_keys(self):
        """员工节点的答案必须声明 output_key 并登记进 fusion_priority,
        否则写进 agent_outputs 的答案永远选不中(V2 第 3 条风险)。"""
        from app.agents.employees import HrAssistantEmployee, ItSupportEmployee
        from app.domain.loader import get_profile

        profile = get_profile()
        for cls in (ItSupportEmployee, HrAssistantEmployee):
            assert cls.output_key, f"{cls.__name__} 没声明 output_key"
            assert cls.output_key in profile.fusion_priority, (
                f"{cls.output_key} 不在 fusion_priority 里 —— 它的答案永远选不中"
            )


# ============================================================
# V4 —— 路由: task 形态 vs 原有 Q&A 形态
# ============================================================

class TestRouting:
    def test_task_state_routes_to_dispatch(self):
        from app.graph.supervisor import route_after_intent

        assert route_after_intent({"task_id": "t1", "intent": "knowledge"}) == (
            "employee_dispatch"
        )

    def test_qa_state_keeps_the_old_route(self):
        """V4: 非 task 形态必须**一字不变** —— 48 条 Q&A 回归靠它。"""
        from app.graph.supervisor import route_after_intent

        assert route_after_intent({"task_id": "", "intent": "knowledge"}) == (
            "entity_extraction"
        )
        assert route_after_intent({"task_id": "", "intent": "general"}) == (
            "general_conversation"
        )
        assert route_after_intent({"task_id": "", "intent": "transfer"}) == "answer_fusion"

    def test_employee_routes_to_handoff_or_safety(self):
        from app.graph.supervisor import route_after_employee

        assert route_after_employee({"requested_employee": "hr_assistant"}) == "handoff"
        assert route_after_employee({"requested_employee": ""}) == "safety_compliance"
        assert route_after_employee({}) == "safety_compliance"

    def test_handoff_routes_back_to_an_employee(self):
        """返回值必须是 **employee_id**, 不是节点名。

        add_conditional_edges 的映射表以 employee_id 为键、节点名为值。
        曾在这里返回节点名, 于是 LangGraph 查表落空并抛
        KeyError: 'it_support_employee' —— 而那个节点明明刚 add_node 过,
        报错信息极具误导性(像是图没接好, 实际是两个命名空间混了)。
        """
        from app.graph.supervisor import _EMPLOYEE_BY_ID, route_after_handoff

        assert route_after_handoff({"current_employee": "it_support"}) == "it_support"
        assert route_after_handoff({"current_employee": "hr_assistant"}) == "hr_assistant"
        # 返回值必须真的是映射表的键
        for returned in ("it_support", "hr_assistant"):
            assert returned in _EMPLOYEE_BY_ID
            assert _EMPLOYEE_BY_ID[returned].endswith("_employee")

    def test_handoff_to_unknown_employee_falls_back_to_safety(self):
        """路由到一个没注册的员工会让 LangGraph 运行时炸 —— 这里兜住。"""
        from app.graph.supervisor import route_after_handoff

        assert route_after_handoff({"current_employee": "nobody"}) == "safety_compliance"


# ============================================================
# V5 / V7 / V8 —— 节点行为
# ============================================================

def _task(current="it_support", employee_id="it_support"):
    from app.tasks import repo

    repo.ensure_schema()
    return repo.create_task(
        title="报销差旅", employee_id=employee_id, source="manual", created_by="u1"
    )


class TestDispatchNode:
    def test_dispatch_selects_the_task_employee(self):
        from app.agents.employees import EmployeeDispatchAgent

        tid = _task(employee_id="hr_assistant")
        out = EmployeeDispatchAgent()({"task_id": tid, "requested_employee": ""})
        assert out["current_employee"] == "hr_assistant"

    def test_dispatch_falls_back_to_it_support(self):
        from app.agents.employees import EmployeeDispatchAgent

        assert EmployeeDispatchAgent()({"task_id": "", "requested_employee": ""})[
            "current_employee"
        ] == "it_support"

    def test_dispatch_of_unknown_employee_falls_back(self):
        from app.agents.employees import EmployeeDispatchAgent

        tid = _task(employee_id="ghost")
        assert EmployeeDispatchAgent()({"task_id": tid, "requested_employee": ""})[
            "current_employee"
        ] == "it_support"


class TestHandoffNode:
    def test_handoff_switches_employee_and_counts(self):
        from app.agents.employees import HandoffAgent

        tid = _task(current="it_support")
        out = HandoffAgent()(
            {
                "task_id": tid,
                "current_employee": "it_support",
                "requested_employee": "hr_assistant",
                "handoff_hops": 0,
            }
        )
        assert out["current_employee"] == "hr_assistant"
        assert out["handoff_hops"] == 1
        assert out["requested_employee"] == "", "转交后必须清空请求, 否则会连锁转交"

    def test_handoff_writes_a_task_event(self):
        """V7: 转交必须留痕, 否则事后查不出这个任务被谁接手过。"""
        from app.agents.employees import HandoffAgent
        from app.tasks import repo

        tid = _task()
        before = len(repo.list_events(tid))
        HandoffAgent()(
            {
                "task_id": tid,
                "current_employee": "it_support",
                "requested_employee": "hr_assistant",
                "handoff_hops": 0,
            }
        )
        assert len(repo.list_events(tid)) == before + 1

    def test_illegal_target_keeps_current_employee(self):
        """V8"""
        from app.agents.employees import HandoffAgent

        tid = _task()
        out = HandoffAgent()(
            {
                "task_id": tid,
                "current_employee": "it_support",
                "requested_employee": "finance",  # it_support 未声明可转 finance
                "handoff_hops": 0,
            }
        )
        assert out["current_employee"] == "it_support"
        assert out["handoff_hops"] == 0

    def test_hop_exhaustion_stops_handoff(self):
        """V10: 跳数用尽后不再转交 —— 成本刹车。"""
        from app.agents.employees import HandoffAgent
        from app.tasks.handoff import DEFAULT_MAX_HOPS

        tid = _task()
        out = HandoffAgent()(
            {
                "task_id": tid,
                "current_employee": "it_support",
                "requested_employee": "hr_assistant",
                "handoff_hops": DEFAULT_MAX_HOPS,
            }
        )
        assert out["current_employee"] == "it_support"
        assert out["handoff_hops"] == DEFAULT_MAX_HOPS


# ============================================================
# V11 —— 员工必须绑动作上下文(回归)
# ============================================================

class TestEmployeeBindsActionContext:
    """⭐ 少了 action_scope 这一层, 经 ActionBus 的 MCP 工具会因
    require_action_context() 抛错 —— 症状是"员工一调工具就 500", 而员工本身
    看起来完全正常(能检索能作答), 排查方向很容易跑偏到 MCP server 本身。
    """

    @staticmethod
    def _probe(seen: list):
        from app.actions.bus import current_action_context

        seen.append(current_action_context() is not None)
        return "答复"

    def test_context_is_bound_while_answering(self, monkeypatch, tmp_db_path):
        """it_support 现在绑了 workspace_server + shell_server, _run_turn 走
        工具循环; 当 task_id 为空时**降级**到 _answer 单趟作答(无工具路径)。
        这一测保持原断言(单趟路径上下文绑定), 工具循环的上下文绑定在
        actions/test_workspace_server.py / test_shell_server.py 的真实通路里
        直接覆盖 (D3/D5)。
        """
        from app.agents import employees as emp

        seen: list = []

        # ⚠️ 替身签名必须与真身 grounded_retrieve(question, linked_entities,
        #    top_k=5, *, permitted_doc_ids, ...) 一致: 替身比生产宽容 = 假绿(生产签名
        #    改了测试照样过, 上线第一次跑员工节点才 TypeError)。
        #    ⚠️ 2026-10-22(批次 7-F): 补上 `top_k` —— 替身比生产**更窄**同样会炸,
        #    检索装配统一到 app/agents/retrieval_args.py 之后它就显式传了这一项。
        def _fake_grounded(question, linked_entities=None, top_k=None, *,
                           permitted_doc_ids=None, user_id=None, user_roles=None):
            return {
                "merged": [{"content": "制度条文", "source": "policy"}],
                "context_text": "制度条文",
                "has_results": True,
                "is_high_risk": False,
                "vector_results": [],
                "bm25_results": [],
                "graph_results": [],
                "weknora_results": [],
                "reranked": False,
            }

        monkeypatch.setattr(emp, "grounded_retrieve", _fake_grounded)
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: self._probe(seen)  # type: ignore[method-assign]

        # ⭐ task_id 为空 → 走 _answer 单趟路径 (工具循环需要 task_id)
        # 旧测试建了 task_id 是因为当时 it_support 无工具, 单趟路径不需要 task_id;
        # 新能力绑定后, 任何有 task_id 的调用都会进工具循环, 故须显式走单趟分支
        out = agent({
            "messages": [], "task_id": "", "current_employee": "it_support",
            "user_id": "u1", "status": "EXECUTING",
        })
        assert seen, "作答路径没被走到"
        assert all(seen), "作答时动作上下文**没有**绑定 —— 经 ActionBus 的工具会抛错"
        assert "knowledge" in (out.get("agent_outputs") or {})

    def test_context_is_released_afterwards(self, monkeypatch, tmp_db_path):
        """作用域退出必须复原 —— 否则会泄漏给下一个请求(跨任务串味)。"""
        from app.actions.bus import current_action_context
        from app.agents import employees as emp

        monkeypatch.setattr(emp, "grounded_retrieve", lambda question, linked_entities=None, top_k=None, *,
                            permitted_doc_ids=None, user_id=None, user_roles=None: {
            "merged": [], "context_text": "条文", "has_results": True, "is_high_risk": False,
            "vector_results": [], "bm25_results": [], "graph_results": [],
            "weknora_results": [], "reranked": False,
        })
        # ⚠️ 必须 stub 掉 LLM: 这条用例验的是"动作上下文的绑定与复原",
        #   而 agent 带 task_id 会进 `_run_tool_loop` —— 那里**直接调真供应商**
        #   (`get_llm().bind_tools(tools).invoke()`)。
        #   2026-10-10 实测: 配额耗尽时这三条一起红(429 Token Plan 上限),
        #   报错指向 LLM 调用, 与它们真正要验的东西毫无关系 ——
        #   **依赖付费 API 的测试必然在无配额环境里假红**。
        _stub_llm_no_tools(monkeypatch)
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]
        agent({"messages": [], "task_id": _task(), "current_employee": "it_support"})

        assert current_action_context() is None, "作用域退出后上下文泄漏了"


# ============================================================
# V12 —— 员工检索调用契约(实施验证补全)
# ============================================================

class TestEmployeeRetrievalContract:
    """⭐ 员工节点调 grounded_retrieve 必须**兼容真身签名**且遵守三态纪律。

    曾经的调用形状是 `grounded_retrieve(query=..., permitted_doc_ids=...)`:
    真身签名是 (question, linked_entities, *, permitted_doc_ids, ...) ——
    query 不是合法关键字、linked_entities 是漏掉的必填位置参数, 员工节点
    一执行就 TypeError。而全部测试都替身了本模块的 grounded_retrieve,
    替身签名比生产宽容, 于是全绿、上线第一次跑员工节点就崩 ——
    "加载期全绿、运行期才炸"的同款形态(约定 #14: 替身必须与生产的
    运行时契约一致)。

    本守卫的做法: 用**真函数的签名**去 bind 替身收到的实参 —— 签名漂移
    (无论生产侧还是调用侧)立即红, 而不是等运行期。
    """

    @staticmethod
    def _run_agent(monkeypatch, state_overrides, calls):
        import inspect

        from app.agents import employees as emp
        from app.retrieval.graph_rag import grounded_retrieve as real_grounded

        real_sig = inspect.signature(real_grounded)

        def _spy(question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
                 user_id=None, user_roles=None):
            # 兼容性断言: 实参必须能绑到真身签名上
            # ⚠️ top_k 也要绑 (2026-10-22, 批次 7-F): 真身本来就有这个参数,
            #   检索装配统一之后**显式**传了它 ⇒ 漏绑就等于漏验一个真参数。
            real_sig.bind(question, linked_entities, top_k,
                          permitted_doc_ids=permitted_doc_ids,
                          user_id=user_id, user_roles=user_roles)
            calls.append({
                "question": question,
                "linked_entities": linked_entities,
                "top_k": top_k,
                "permitted_doc_ids": permitted_doc_ids,
            })
            return {
                "merged": [{"content": "条文"}], "context_text": "条文",
                "has_results": True, "is_high_risk": False,
                "vector_results": [], "bm25_results": [], "graph_results": [],
                "weknora_results": [], "reranked": False,
            }

        monkeypatch.setattr(emp, "grounded_retrieve", _spy)
        # ⚠️ 同 _stub_llm_no_tools 的理由: 带 task_id 会进工具循环, 那里直接
        #   打真供应商 —— 这两条要验的是"检索调用契约", 不该依赖 LLM 配额。
        _stub_llm_no_tools(monkeypatch)
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]
        return agent(state_overrides)

    def test_call_matches_real_signature(self, monkeypatch, tmp_db_path):
        from langchain_core.messages import HumanMessage

        calls: list[dict] = []
        state = {
            "messages": [HumanMessage(content="报销流程是什么")],
            "task_id": _task(employee_id="it_support"),
            "current_employee": "it_support",
            "user_id": "u1",
            "status": "EXECUTING",
            "entities": [{"value": "报销", "type": "policy"}],
            "permitted_doc_ids": ["doc_a"],
        }
        out = self._run_agent(monkeypatch, state, calls)
        assert calls, "员工节点没有调检索"
        assert calls[0]["question"] == "报销流程是什么"
        assert calls[0]["linked_entities"] == [{"value": "报销", "type": "policy"}]
        assert calls[0]["permitted_doc_ids"] == ["doc_a"]
        assert "knowledge" in (out.get("agent_outputs") or {})

    def test_empty_permitted_list_is_not_coerced_to_none(self, monkeypatch, tmp_db_path):
        """三态纪律: `[]` = 零权限, 必须原样下传; `[] or None` 会把它改写成
        "不过滤" —— 最该被拦住的零权限用户反而拿到全量语料(曾在本路径上
        原样复活的活跃越权漏洞, knowledge.py 的注释里点名过)。"""
        calls: list[dict] = []
        state = {
            "messages": [], "task_id": _task(employee_id="it_support"),
            "current_employee": "it_support", "user_id": "u1",
            "status": "EXECUTING", "entities": [],
            "permitted_doc_ids": [],
        }
        self._run_agent(monkeypatch, state, calls)
        assert calls[0]["permitted_doc_ids"] == [], (
            "零权限 [] 被改写成了别的值 —— 员工路径的权限过滤被静默绕过"
        )


# ============================================================
# V9 —— 端到端跑真图
# ============================================================

class TestEndToEnd:
    def _graph(self):
        from app.graph.router import get_graph

        return get_graph()

    def test_handoff_path_runs_end_to_end(self, monkeypatch, tmp_db_path):
        """⭐ 派单 → 员工A → 请求转交 → handoff 节点 → 员工B → 安全层。

        用真 StateGraph 跑(不用 checkpointer), 员工与融合的 LLM/检索
        全部 mock —— 我们验的是**图的走向**, 不是答案质量。
        """
        from app.agents import employees as emp
        from app.graph import router
        from app.graph import supervisor as sup
        from langchain_core.messages import HumanMessage

        def _no_intent(state):
            # 员工分支从 employee_dispatch 入场, 不经过 intent_recognition;
            # 但**入口点仍是它**, 所以必须让它放行(否则短路到 answer_fusion,
            # 员工节点一次都不会跑 —— 症状是 calls==0, 看着像图没接上)。
            return {"intent": "knowledge"}

        def _fresh_graph():
            """每次都从**当前**的模块状态下重建整图。

            ⚠️ 踩过的坑: 一开始只 reload(sup) + reset_graph_cache(), 结果报
            "Unknown node: it_support_employee" —— 因为 router 在 reload 之前
            就已经编译并缓存过一张**旧**图, 而 reset_graph_cache() 清的是 router
            自己的模块级变量, 对已传给调用方的那个对象无效(它是被 build 出来的
            局部绑定)。
            可靠做法: 让 router 的缓存与 supervisor 的模块状态**同步刷新** ——
            改 sup 就重建图, 不依赖任何一层"记得失效"。
            """
            importlib.reload(sup)
            router.reset_graph_cache()  # ⚠️ 公共 API, 不戳内部变量 (S1 起缓存已拆双份)
            sup.IntentRecognitionAgent = _NoopIntent
            return sup.build_supervisor_graph()

        # 图在**导入期**就把员工实例固化进节点了, 所以必须清掉已编译的图
        # 再重建, 否则替身永远不生效 —— 而症状是"断言说没调用, 其实调了"。
        # 员工: 检索命中, 第一个员工请求转交, 第二个不请求
        calls = {"n": 0}

        class _FakeEmployee:
            output_key = "knowledge"
            name = "fake"
            # 节点名与 employee_id **不是**一回事(同 ADR-0004): 图节点靠
            # node.name 自我标识, 员工身份靠 state.current_employee。混用两者
            # 会让转交后的第二次调用算错员工 —— 而症状是"转交次数对、员工错",
            # 极难定位。这里显式用 state 而不是 name 来判定身份。
            def __init__(self, emp_id):
                self.emp_id = emp_id

            def __call__(self, state):
                calls["n"] += 1
                emp_id = state.get("current_employee") or self.emp_id
                request = "hr_assistant" if emp_id == "it_support" else ""
                return {
                    "agent_outputs": {self.output_key: f"{emp_id} 的答复"},
                    "requested_employee": request,
                }

        # ⚠️ 替身签名必须与真身 grounded_retrieve(question, linked_entities,
        #    top_k=5, *, permitted_doc_ids, ...) 一致: 替身比生产宽容 = 假绿(生产签名
        #    改了测试照样过, 上线第一次跑员工节点才 TypeError)。
        #    ⚠️ 2026-10-22(批次 7-F): 补上 `top_k` —— 替身比生产**更窄**同样会炸,
        #    检索装配统一到 app/agents/retrieval_args.py 之后它就显式传了这一项。
        def _fake_grounded(question, linked_entities=None, top_k=None, *,
                           permitted_doc_ids=None, user_id=None, user_roles=None):
            return {
                "merged": [{"content": "制度条文", "source": "policy"}],
                "context_text": "制度条文",
                "has_results": True,
                "is_high_risk": False,
                "vector_results": [],
                "bm25_results": [],
                "graph_results": [],
                "weknora_results": [],
                "reranked": False,
            }

        monkeypatch.setattr(emp, "grounded_retrieve", _fake_grounded)
        # ⚠️ 节点实例在 supervisor 的 **import 期**就被 employee_instance()
        # 取走交给 add_node 了, 所以之后改字典无效 —— 必须 reload supervisor
        # 让它重新读到被 patch 的字典, 再清掉已编译的图。
        # ⚠️ 替身必须**覆盖注册表里的全部员工**。
        #   图的边是按 _EMPLOYEE_BY_ID(从注册表派生) 建的, 只替身两个员工
        #   就会引用到不存在的 sales_employee, 报
        #   "Found edge starting at unknown node" —— 症状看着像图没接好,
        #   真因是替身与生产派生的**契约不一致**。
        #   这里按注册表逐个生成替身, 替身集合与生产集合同源, 就不再有缺口。
        from app.domain.employees import load_employees

        fakes = {eid: _FakeEmployee(eid) for eid in load_employees()}
        monkeypatch.setattr(emp, "_EMPLOYEE_INSTANCES", fakes)
        # ⚠️ reload(sup) 之后, router._graph 里**旧**那张编译好的图仍持有旧的
        #   节点表(它是在 reload 之前 build 的)。reset_graph_cache() 只清 router
        #   自己的模块级变量, 而 router 也持有旧引用 —— 所以必须连 router 一起
        #   reload, 它才会在下次 get_graph() 时用**新的** build_supervisor_graph。
        #   症状: "Unknown node: it_support_employee", 出现在 employee_dispatch
        #   之后 —— 看着像路由错了, 实际是图是旧的。
        graph = _fresh_graph()

        tid = _task(employee_id="it_support")
        out = graph.invoke(
            {
                "messages": [HumanMessage(content="我要报销差旅")],
                "task_id": tid,
                "current_employee": "",
                "requested_employee": "",
                "handoff_hops": 0,
                "agent_outputs": {},
            }
        )
        assert calls["n"] == 2, f"两个员工应各执行一次, 实际 {calls['n']} 次"
        assert out["current_employee"] == "hr_assistant"
        assert out["handoff_hops"] == 1
        assert "safety_checks" in out, "员工路径必须收敛到安全层(红线不可绕)"

    def test_qa_path_is_untouched(self, monkeypatch, tmp_db_path):
        """V4 的端到端确认: 无 task 的 state 仍走原 Q&A 路径。

        ⚠️ 断言用的是 **route_after_intent 的返回值**而不是跑完图的 state:
        真实 IntentRecognitionAgent 会调 LLM 分类, 在测试环境里它的输出与本用例
        无关(P0 不测分类质量), 拿它当断言对象只会让用例因 LLM 不可用而红 ——
        那是"测试依赖了它不验证的东西"。路由函数才是这里真正的不变量。
        """
        from app.graph.supervisor import route_after_intent

        assert route_after_intent({"task_id": "", "intent": "general"}) == (
            "general_conversation"
        )
        assert route_after_intent({"task_id": "", "intent": "knowledge"}) == (
            "entity_extraction"
        )
        assert route_after_intent({"task_id": "", "intent": "transfer"}) == "answer_fusion"


# ============================================================
# 替身
# ============================================================

class _NoopSafety:
    name = "noop_safety"
    output_key = ""

    def __call__(self, state):
        return {"safety_checks": {"disclaimer_added": True, "sensitive_masked": False}}


class _NoopFusion:
    name = "noop_fusion"
    output_key = "final"

    def __call__(self, state):
        outs = state.get("agent_outputs") or {}
        return {"agent_outputs": {**outs, "final": "整合后的答案"}}


class _NoopIntent:
    name = "noop_intent"
    output_key = ""

    def __call__(self, state):
        return {"intent": state.get("intent") or "general"}
