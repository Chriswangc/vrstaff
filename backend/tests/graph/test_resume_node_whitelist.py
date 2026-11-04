"""
================================================================
守卫: 诊断恢复轮 resume_node 白名单 + 兜底
(SPEC orchestration-review-fix-spec S3 · A2)
================================================================

历史缺陷: DiagnosticGateAgent.__call__ 直接 `_AGENT_BY_NODE[target_node]`
取恢复目标, 而 target_node 来自**挂起时刻写进 checkpoint 的数据** ——
旧数据/异常状态里存了未注册节点名时, 恢复轮 KeyError, 全图唯一一条
无兜底的崩溃路径。

修复后语义: 非法值 → dispatch_log 记 error 条目 + 兜底回默认诊断节点
(troubleshooting), 恢复轮继续而不是崩。⚠️ error 条目必须随返回值回传
(state 更新是覆盖式的, 只在局部追加 = 静默丢弃)。

能红证明: 把 supervisor.py 白名单条件改成恒 False(跳过校验) → 本文件红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

import os
import sys

import pytest
from langchain_core.messages import HumanMessage

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


class _FakeTroubleshooter:
    """替身诊断 agent: 零参构造, 记下收到的 state。"""

    output_key = "troubleshoot"
    instances: list["_FakeTroubleshooter"] = []

    def __init__(self):
        _FakeTroubleshooter.instances.append(self)
        self.seen_state: dict | None = None

    def __call__(self, state: dict) -> dict:
        self.seen_state = state
        return {"agent_outputs": {"troubleshoot": "排查回答"}, "retrieval_results": {}}


@pytest.fixture()
def resume_env(monkeypatch):
    """替身 agent + interrupt 桩(免真挂图)。"""
    from app.graph import supervisor as sup

    _FakeTroubleshooter.instances = []
    monkeypatch.setattr(sup, "TroubleshootingAgent", _FakeTroubleshooter)
    # supervisor 在 __call__ 内 `from langgraph.types import interrupt`,
    # import 在调用时解析 ⇒ 打桩在源头即可拦住。
    import langgraph.types as lg_types

    monkeypatch.setattr(lg_types, "interrupt", lambda payload: "用户补充: 现在报错 500")
    return sup


def _state(resume_node: str) -> dict:
    return {
        "messages": [HumanMessage(content="系统报错")],
        "intent": "troubleshoot",
        "diagnostic_pending": {"question": "什么操作触发的?", "resume_node": resume_node},
    }


def test_invalid_resume_node_falls_back_and_records_error(resume_env):
    """未注册节点名 → 不抛 KeyError, 兜底回 troubleshooting 并记 error 条目。"""
    gate = resume_env.DiagnosticGateAgent()
    out = gate(_state("definitely_not_a_node"))

    assert out.get("agent_outputs", {}).get("troubleshoot") == "排查回答", (
        "恢复轮必须兜底继续, 不能 KeyError 崩掉"
    )
    error_entries = [
        e for e in (out.get("dispatch_log") or []) if e.get("type") == "error"
    ]
    assert error_entries, "非法 resume_node 必须在 dispatch_log 留 error 条目(可观测)"
    assert "definitely_not_a_node" in error_entries[0].get("reason", "")
    assert error_entries[0].get("node") == "diagnostic_gate"


def test_valid_resume_node_runs_without_error_entry(resume_env):
    """合法节点名 → 正常恢复, 不留 error 条目(防守卫误伤正常路径)。"""
    gate = resume_env.DiagnosticGateAgent()
    out = gate(_state("troubleshooting"))

    assert out.get("agent_outputs", {}).get("troubleshoot") == "排查回答"
    error_entries = [
        e for e in (out.get("dispatch_log") or []) if e.get("type") == "error"
    ]
    assert error_entries == []


def test_error_entry_reaches_the_resume_agent(resume_env):
    """error 条目要传进恢复 agent 的 state(下游可读), 不只留在返回值。"""
    gate = resume_env.DiagnosticGateAgent()
    gate(_state("definitely_not_a_node"))

    assert _FakeTroubleshooter.instances, "替身 agent 未被调用"
    seen = _FakeTroubleshooter.instances[0].seen_state or {}
    logs = seen.get("dispatch_log") or []
    assert any(
        e.get("type") == "error" and "definitely_not_a_node" in (e.get("reason") or "")
        for e in logs
    ), "error 条目必须进入传给恢复 agent 的 state"


def test_agent_returned_dispatch_log_survives_resume_extra(monkeypatch, resume_env):
    """恢复 agent 自带的 dispatch_log(含它的 produce 记录)不得被 error 路径覆盖。

    背景 (2026-11-05 审查): with_producer 是**合并**——agent 返回值里的
    dispatch_log = 输入(error 条目已在内) + 它自己的 produce 条目, 是超集。
    若返回值用 `**resume_extra` 收尾, 超集被旧份覆盖 ⇒ produce 归属静默丢失。
    """
    from app.graph import supervisor as sup

    class _ProducingTroubleshooter(_FakeTroubleshooter):
        def __call__(self, state: dict) -> dict:
            self.seen_state = state
            return {
                "agent_outputs": {"troubleshoot": "排查回答"},
                "retrieval_results": {},
                # 模拟 with_producer 合并后的产物: 输入日志 + 自己的 produce 条目
                "dispatch_log": [
                    *(state.get("dispatch_log") or []),
                    {"type": "produce", "node": "troubleshooting", "output_key": "troubleshoot"},
                ],
            }

    monkeypatch.setattr(sup, "TroubleshootingAgent", _ProducingTroubleshooter)
    gate = sup.DiagnosticGateAgent()
    out = gate(_state("definitely_not_a_node"))

    logs = out.get("dispatch_log") or []
    assert any(e.get("type") == "error" for e in logs), "error 条目必须存活"
    assert any(
        e.get("type") == "produce" and e.get("output_key") == "troubleshoot"
        for e in logs
    ), "恢复 agent 自己的 produce 条目被 resume_extra 覆盖掉了 —— 归属丢失"
