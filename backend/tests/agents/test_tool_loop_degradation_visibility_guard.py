"""
================================================================
守卫: 工具循环的降级必须**留痕**且**看得见**（审计 P7）
================================================================

批次 7-J · P7。守的不变量:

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

⚠️ 为什么 D1 这条值得单独守:
  工具循环降级后的症状是"**用户的答案看起来完全正常**" —— 员工照常检索、
  照常作答, 只是这一轮**一个工具都没调**。而员工 prompt 里恰好写着
  "必须调用工具, 不要只口头描述已经做了" ⇒ 用户拿到的答案可能在描述一件
  **从未发生**的事。此前只有一行 warning 日志 ⇒ 无人观测得到。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 降级不写进 state          → test_bind_tools_failure_records_degradation 变红
  · 降级用增量覆盖而非并入   → test_degradation_keeps_existing_records 变红
  · 无降级也写 degradations   → test_no_degradation_leaves_key_absent 变红
  · 降级不并进 span meta      → test_span_meta_contains_degradation 变红
  · 把"没有降级"写成全 0     → test_span_meta_has_no_degradation_when_absent 变红
================================================================
"""

import pytest
from app.agents import employees as emp
from app.agents.employees import tool_loop_degradation
from app.observability.tracer import _degradation_meta, _span_meta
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


@pytest.fixture
def employee_env(monkeypatch):
    """员工节点的可跑环境: 检索替身 + 工具装配替身。"""
    monkeypatch.setattr(
        emp,
        "grounded_retrieve",
        lambda question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
        user_id=None, user_roles=None: {
            "merged": [], "context_text": "条文", "has_results": True,
            "is_high_risk": False, "vector_results": [], "bm25_results": [],
            "graph_results": [], "weknora_results": [], "reranked": False,
        },
    )
    monkeypatch.setattr(
        emp, "_mcp_tools_for_employee", lambda eid: [_FakeTool()]
    )
    return emp


def _agent_with_broken_bind_tools(monkeypatch) -> object:
    """造一个"bind_tools 必炸"的员工 agent(单趟作答被替身, 不打真 LLM)。"""
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda: _BrokenBindToolsLLM())
    agent = emp.ItSupportEmployee()
    agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
    return agent


class TestDegradationIsRecorded:
    def test_bind_tools_failure_records_degradation(self, employee_env, monkeypatch):
        """D1: 工具循环退化必须留痕。"""
        agent = _agent_with_broken_bind_tools(monkeypatch)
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
        agent = _agent_with_broken_bind_tools(monkeypatch)
        out = agent(_state())
        assert out["agent_outputs"]["knowledge"] == "单趟答案"

    def test_degradation_keeps_existing_records(self, employee_env, monkeypatch):
        """D2: 降级必须**并进**已有记录, 不能把上游写的清空。

        ⚠️ LangGraph 的 state 更新是**按键覆盖**的 ⇒ 只回传增量会把
        上一轮/上游的降级记录抹掉 —— 症状是"上一轮的降级不见了",
        而那恰恰是排查降级时最需要看的那条。
        """
        agent = _agent_with_broken_bind_tools(monkeypatch)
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
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        # 没有工具 ⇒ 不进工具循环 ⇒ 不可能有降级
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: [])
        out = agent(_state())

        assert "degradations" not in out, (
            f"没有降级却写了 degradations 键: {out.get('degradations')}"
        )

    def test_degradation_record_shape_is_stable(self):
        """D6: 降级记录是**纯函数**产物, 形状可逐字断言。"""
        record = tool_loop_degradation(ValueError("内部细节不要外泄"))
        assert record == {
            "stage": "tool_loop",
            "reason": "bind_tools_failed",
            "fallback": "single_pass",
            "error": "ValueError",
        }, f"降级记录形状变了: {record}"
        # ⚠️ 只记异常**类型**, 不记消息(消息可能带内部细节)
        assert "内部细节" not in str(record)


class TestDegradationIsVisible:
    def test_degradation_meta_exposes_stage_and_reason(self):
        meta = _degradation_meta(
            {"degradations": [tool_loop_degradation(RuntimeError("x"))]}
        )
        assert meta is not None, "降级摘要没被提取出来"
        assert meta["degradation_stages"] == ["tool_loop"]
        assert meta["degradation_reasons"] == ["bind_tools_failed"]
        assert meta["degradation_count"] == 1

    def test_span_meta_contains_degradation(self):
        """D4: 降级必须并进 span meta —— 不并 = 仍然看不见。

        ⚠️ 降级侧车此前**没有任何 API 暴露** ⇒ 只落在图状态里 ⇒ 只是
        "可计算", 不是"看得见"(7-I 的同款教训)。
        """
        meta = _span_meta(
            {"degradations": [tool_loop_degradation(RuntimeError("x"))]}
        )
        assert meta is not None
        assert "degradation_stages" in meta, f"span meta 里没有降级信息: {meta}"
        assert meta["degradation_count"] == 1

    def test_span_meta_has_no_degradation_when_absent(self):
        """D5: 没有降级时, span meta 里不得出现降级字段。

        ⚠️ 与 `_citation_meta` / `_dispatch_meta` 同款语义: "没有"与"是 0"
        必须能区分 —— 否则聚合时会把没信息的 span 当 0 计入分母。
        """
        assert _span_meta({}) is None
        assert _span_meta({"degradations": []}) is None
        meta = _span_meta({"agent_outputs": {}})
        assert meta is None or "degradation_count" not in meta
