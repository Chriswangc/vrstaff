"""
================================================================
守卫: 工具循环的降级必须**留痕**且**看得见**（审计 P7）
================================================================

批次 7-L · P7。守的不变量:

  D1  bind_tools 失败(工具循环退化为单趟作答)⇒ 节点返回值里必须有
      **结构化**的降级记录(stage=tool_loop / reason=bind_tools_failed /
      fallback=single_pass)
  D2  降级记录必须**并进**已有的 degradations ⇒ 不能把上游(上一轮/
      supervisor)写的记录清空
  D3  **没有**降级时不得写 degradations 键 ⇒ state 更新是按键覆盖的,
      无脑写空列表等于替上游"擦掉"记录
  D4  降级必须落进 **span meta** ⇒ `/api/traces` 能读到(可观测, 不只是
      "可计算")
  D5  没有降级时 span meta 里**不得**出现降级字段 ⇒ "没有"与"是 0"必须
      能区分(与 _citation_meta / _dispatch_meta 同款语义)
  D6  降级记录的形状必须稳定(纯函数, 逐字可断言)
  D7  所有 `_run_turn` / `_run_deep_agent` 的返回注解都必须是元组 ⇒
      "重写父类方法的人必须与父类同契约"
  D8  研究员员工(deepagents 路径)的降级也必须留痕 ⇒ 它的三条退化路径
      (LLM 取不到 / 工厂失败 / invoke 失败)各有各的 reason

⚠️ 为什么 D1 这条值得单独守:
  工具循环降级后的症状是"**用户的答案看起来完全正常**" —— 员工照常检索、
  照常作答, 只是这一轮**一个工具都没调**。而员工 prompt 里恰好写着
  "必须调用工具, 不要只口头描述已经做了" ⇒ 用户拿到的答案可能在描述一件
  **从未发生**的事。此前只有一行 warning 日志 ⇒ 无人观测得到。

⚠️⚠️ 为什么本文件**不在模块级** import app.* 的被测对象:
  `tests/conftest.py::_reset_app_modules` 在**每个测试前**把 sys.modules 里的
  `app.*` **整个清掉**(为的是防上一个测试的 fake state 污染下一个)。
  ⇒ 模块级 import 拿到的引用是**会被丢弃的旧模块对象**;
    monkeypatch 打在那份旧对象上 = **打空**。
  ⇒ 症状: 替身没装上 ⇒ 真检索/真 MCP 工具被调到(日志里能看到
    graph_rag / weknora / milvus 的真调用)⇒ 断言"没有降级记录"看着像
    "生产没留痕", 其实是"替身根本没装上" ⇒ **假红**, 且根因离症状极远。
  ⇒ 所以本文件一律通过 `employees_module` fixture **现取**活模块。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 降级不写进 state          → test_bind_tools_failure_records_degradation 变红
  · 降级用增量覆盖而非并入   → test_degradation_keeps_existing_records 变红
  · 无降级也写 degradations   → test_no_degradation_leaves_key_absent 变红
  · 降级不并进 span meta      → test_span_meta_contains_degradation 变红
  · 把"没有降级"写成全 0     → test_span_meta_has_no_degradation_when_absent 变红
  · 研究员路径不留痕          → test_researcher_degradation_is_recorded 变红
  · 重写者不返回元组          → test_run_turn_overrides_share_the_tuple_contract 变红
================================================================
"""

import pytest
from langchain_core.messages import HumanMessage


def _state(**over):
    base = {
        "messages": [HumanMessage(content="帮我建个工单")],
        "task_id": "task_p7",
        "current_employee": "it_support",
        "user_id": "u1",
        "status": "EXECUTING",
        "entities": [],
        "permitted_doc_ids": [],
    }
    base.update(over)
    return base


class _BrokenBindToolsLLM:
    """bind_tools 一调用就炸 —— 制造"工具循环退化"的现场。"""

    def bind_tools(self, _tools):
        raise RuntimeError("bind_tools 炸了")


class _FakeTool:
    """工具替身: 工具循环只用得到它的 `name`(拼进 prompt 的工具清单)。"""

    name = "probe_tool"
    description = "probe"


def _fake_retrieve(
    question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
    user_id=None, user_roles=None,
):
    """检索替身 —— 形状必须与真身 grounded_retrieve 同形(少一个参数就 TypeError)。"""
    return {
        "merged": [], "context_text": "条文", "has_results": True,
        "is_high_risk": False, "vector_results": [], "bm25_results": [],
        "graph_results": [], "weknora_results": [], "reranked": False,
    }


@pytest.fixture
def employees_module():
    """**当前这一轮**的 app.agents.employees 模块(不是模块级那份)。

    ⚠️ 见文件头: conftest 会清 sys.modules 里的 app.* ⇒ 模块级引用会过期。
    ⇒ 本 fixture 现取一份**活的**, 它会进 sys.modules ⇒
      · 测试里 monkeypatch 它 ⇒ 被测代码(调用时解析全局名)拿到的就是替身;
      · 之后 test body 里 import app.agents.deep_employee 时, 它顶层的
        `from app.agents.employees import BaseEmployeeAgent` 拿到的也是
        **这一份**(已被 monkeypatch)⇒ 基类的方法解析到同一份全局名
        ⇒ 替身对研究员路径同样生效。
    """
    from app.agents import employees

    return employees


@pytest.fixture
def employee_env(employees_module, monkeypatch):
    """员工节点的可跑环境: 检索替身 + 工具装配替身(打在**活**模块上)。"""
    monkeypatch.setattr(employees_module, "grounded_retrieve", _fake_retrieve)
    monkeypatch.setattr(
        employees_module, "_mcp_tools_for_employee", lambda eid: [_FakeTool()]
    )
    return employees_module


def _agent_with_broken_bind_tools(employees_module, monkeypatch) -> object:
    """造一个"bind_tools 必炸"的员工 agent(单趟作答被替身, 不打真 LLM)。"""
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda: _BrokenBindToolsLLM())
    agent = employees_module.ItSupportEmployee()
    agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
    return agent


class TestDegradationIsRecorded:
    def test_bind_tools_failure_records_degradation(self, employee_env, monkeypatch):
        """D1: 工具循环退化必须留痕。"""
        agent = _agent_with_broken_bind_tools(employee_env, monkeypatch)
        out = agent(_state())

        degradations = out.get("degradations") or []
        assert degradations, (
            "bind_tools 失败后没有任何降级记录 ⇒ 这一轮一个工具都没调, 却无人观测得到"
        )
        record = degradations[-1]
        assert record.get("stage") == "tool_loop", f"降级记录的 stage 不对: {record}"
        assert record.get("reason") == "bind_tools_failed", f"降级记录的 reason 不对: {record}"
        assert record.get("fallback") == "single_pass", f"降级记录的 fallback 不对: {record}"

    def test_answer_is_still_produced(self, employee_env, monkeypatch):
        """降级**不改变**用户拿到的东西: 仍然照常作答(只是降级留痕)。

        ⚠️ 反向风险: 为了"可观测"把降级变成硬失败 ⇒ 用户的活直接干不成。
        降级的方向必须是"照常降级 + 留痕", 不是"拒绝服务"。
        """
        agent = _agent_with_broken_bind_tools(employee_env, monkeypatch)
        out = agent(_state())
        assert out["agent_outputs"]["knowledge"] == "单趟答案"

    def test_degradation_keeps_existing_records(self, employee_env, monkeypatch):
        """D2: 降级必须**并进**已有记录, 不能把上游写的清空。

        ⚠️ LangGraph 的 state 更新是**按键覆盖**的 ⇒ 只回传增量会把
        上一轮/上游的降级记录抹掉 —— 症状是"上一轮的降级不见了",
        而那恰恰是排查降级时最需要看的那条。
        """
        agent = _agent_with_broken_bind_tools(employee_env, monkeypatch)
        out = agent(
            _state(
                degradations=[
                    {"stage": "supervisor", "reason": "llm_failed", "round": 1}
                ]
            )
        )

        degradations = out.get("degradations") or []
        reasons = [d.get("reason") for d in degradations]
        assert "llm_failed" in reasons, f"上游的降级记录被清空了: {degradations}"
        assert "bind_tools_failed" in reasons, f"本轮的降级记录没写进去: {degradations}"

    def test_no_degradation_leaves_key_absent(self, employee_env, monkeypatch):
        """D3: 没有降级时**不写** degradations 键。

        ⚠️ 写一个空列表同样会覆盖上游的记录(LangGraph 按键覆盖)⇒
        "没发生降级"必须表现为"不碰这个键", 而不是"写个空的"。
        """
        agent = employee_env.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        # 没有工具 ⇒ 不进工具循环 ⇒ 不可能有降级
        monkeypatch.setattr(employee_env, "_mcp_tools_for_employee", lambda eid: [])
        out = agent(_state())

        assert "degradations" not in out, (
            f"没有降级却写了 degradations 键: {out.get('degradations')}"
        )

    def test_degradation_record_shape_is_stable(self, employees_module):
        """D6: 降级记录是**纯函数**产物, 形状可逐字断言。"""
        record = employees_module.tool_loop_degradation(ValueError("内部细节不要外泄"))
        assert record == {
            "stage": "tool_loop",
            "reason": "bind_tools_failed",
            "fallback": "single_pass",
            "error": "ValueError",
        }, f"降级记录形状变了: {record}"
        # ⚠️ 只记异常**类型**, 不记消息(消息可能带内部细节)
        assert "内部细节" not in str(record)


class TestDegradationIsVisible:
    def test_degradation_meta_exposes_stage_and_reason(self, employees_module):
        from app.observability.tracer import _degradation_meta

        meta = _degradation_meta(
            {"degradations": [employees_module.tool_loop_degradation(RuntimeError("x"))]}
        )
        assert meta is not None, "降级摘要没被提取出来"
        assert meta["degradation_stages"] == ["tool_loop"]
        assert meta["degradation_reasons"] == ["bind_tools_failed"]
        assert meta["degradation_count"] == 1

    def test_span_meta_contains_degradation(self, employees_module):
        """D4: 降级必须并进 span meta —— 不并 = 仍然看不见。

        ⚠️ 降级侧车此前**没有任何 API 暴露** ⇒ 只落在图状态里 ⇒ 只是
        "可计算", 不是"看得见"(7-I 的同款教训)。
        """
        from app.observability.tracer import _span_meta

        meta = _span_meta(
            {"degradations": [employees_module.tool_loop_degradation(RuntimeError("x"))]}
        )
        assert meta is not None
        assert "degradation_stages" in meta, f"span meta 里没有降级信息: {meta}"
        assert meta["degradation_count"] == 1

    def test_span_meta_has_no_degradation_when_absent(self):
        """D5: 没有降级时, span meta 里不得出现降级字段。

        ⚠️ 与 `_citation_meta` / `_dispatch_meta` 同款语义: "没有"与"是 0"
        必须能区分 —— 否则聚合时会把没信息的 span 当 0 计入分母。
        """
        from app.observability.tracer import _span_meta

        assert _span_meta({}) is None
        assert _span_meta({"degradations": []}) is None
        meta = _span_meta({"agent_outputs": {}})
        assert meta is None or "degradation_count" not in meta


class TestResearcherPath:
    """⭐ 研究员员工(deepagents 路径)与普通员工**同款**的降级留痕。

    ⚠️ 为什么单独守: 研究员员工**重写**了 `_run_turn`, 而重写者最初还返回
    旧的 ``str`` ⇒ 父类节点里 `answer, degradations = self._run_turn(...)`
    一解包就 TypeError ⇒ 研究员员工一进节点就崩。
    ⇒ "重写者必须与父类同契约"这件事本身要有守卫, 否则下一个重写者还会踩。
    """

    def _state(self):
        return _state(task_id="task_p7_deep", current_employee="researcher")

    def test_run_turn_overrides_share_the_tuple_contract(self, employees_module):
        """D7: 所有 `_run_turn` / `_run_deep_agent` 的返回注解都必须是元组。

        ⚠️ 用 **AST** 扫, 不用文本搜索: 文本搜索会被注释与 docstring 里的
        同名字样带偏(本模块自己的注释就提到 `_run_turn`)。
        """
        import ast
        from pathlib import Path

        agents_dir = Path(employees_module.__file__).parent
        offenders: list[str] = []
        for path in sorted(agents_dir.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef):
                    continue
                if node.name not in {"_run_turn", "_run_deep_agent"}:
                    continue
                ann = ast.unparse(node.returns) if node.returns else "(无注解)"
                if "tuple" not in ann:
                    offenders.append(f"{path.name}::{node.name} -> {ann}")
        assert not offenders, (
            "这些方法与父类契约不一致(必须返回 (答案, 降级记录)): " + "; ".join(offenders)
        )

    @pytest.mark.parametrize(
        ("scenario", "expected_reason"),
        [
            ("llm_unavailable", "llm_unavailable"),
            ("deep_agent_factory_failed", "deep_agent_factory_failed"),
            ("deep_agent_invoke_failed", "deep_agent_invoke_failed"),
            ("deep_agent_budget_exceeded", "deep_agent_budget_exceeded"),
        ],
    )
    def test_researcher_degradation_is_recorded(
        self, employees_module, monkeypatch, scenario, expected_reason
    ):
        """D8: 研究员路径的退化也必须留痕, 且**四条路径要能区分**。

        研究员的工具循环有**四条**不同的退化路径(LLM 取不到 / deepagents
        工厂失败 / invoke 失败 / **预算超限**) ⇒ reason 必须能区分,
        否则排查者只能靠猜。

        ⚠️ 四条**都要跑**: 只跑一条的话, "四条路径都留痕"这句话就只是
        注释里的愿望 —— 另外三条不写记录, 这条用例照样绿。
        ⇒ 参数化覆盖四条, 并为每条登记一条能变红的变异。

        ⭐ 第 4 条（预算超限）是 2026-12-03 补的: 墙钟/轮数闸把这一轮
          掐断时, 交出去的是**单趟作答** ⇒ 它必须与"invoke 失败"区分开,
          否则用户与运维都看不出"这一轮是被掐断的、不是出错了"。
        """
        from app.agents import deep_employee as deep_mod
        from app.agents.deep_employee import DeepAgentEmployee

        agent = DeepAgentEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        monkeypatch.setattr(employees_module, "grounded_retrieve", _fake_retrieve)
        monkeypatch.setattr(
            employees_module, "_mcp_tools_for_employee", lambda eid: [_FakeTool()]
        )

        if scenario == "llm_unavailable":
            def _boom():
                raise RuntimeError("LLM 取不到")

            monkeypatch.setattr("app.utils.llm.get_llm", _boom)
        else:
            # 计量壳会把假 LLM 包一层, 这里换回原样 ⇒ 替身能真的走到工厂/invoke
            monkeypatch.setattr("app.utils.llm.get_llm", lambda: object())
            monkeypatch.setattr(
                "app.utils.llm.metered_model", lambda model, node=None: model
            )
            if scenario == "deep_agent_factory_failed":
                def _factory_boom(**_kw):
                    raise RuntimeError("工厂炸了")

                monkeypatch.setattr(deep_mod, "build_deep_agent", _factory_boom)
            elif scenario == "deep_agent_budget_exceeded":
                # ⭐ 预算闸在模型/工具侧抛出 AgentBudgetExceeded ⇒ 走
                #   _run_deep_agent 的"except AgentBudgetExceeded"分支。
                from app.agents.diagnostic_budget import KIND_TOTAL, AgentBudgetExceeded

                class _FakeBudgetDeepAgent:
                    def invoke(self, *_a, **_kw):
                        raise AgentBudgetExceeded(
                            KIND_TOTAL, limit=60.0, detail="总预算用尽"
                        )

                monkeypatch.setattr(
                    deep_mod, "build_deep_agent", lambda **_kw: _FakeBudgetDeepAgent()
                )
            else:  # deep_agent_invoke_failed
                class _FakeDeepAgent:
                    def invoke(self, *_a, **_kw):
                        raise RuntimeError("invoke 炸了")

                monkeypatch.setattr(
                    deep_mod, "build_deep_agent", lambda **_kw: _FakeDeepAgent()
                )

        out = agent(self._state())

        degradations = out.get("degradations") or []
        assert degradations, "研究员路径的退化没有留痕 ⇒ 这一轮一个工具都没调"
        assert degradations[-1].get("stage") == "tool_loop"
        assert degradations[-1].get("reason") == expected_reason, (
            f"退化原因不对(三条路径必须能区分): {degradations[-1]}"
        )
