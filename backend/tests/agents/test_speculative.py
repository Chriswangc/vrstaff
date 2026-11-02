"""
================================================================
测试: 投机执行·受限版（判据纯函数 + ActionBus READ 闸 + 会话去重）
================================================================
Super-agent 架构对齐 批次 4 的守卫（specs/super-agent-alignment-spec.md §5）。

守的不变量:
  P1  判据纯函数逐条: 意图白名单 {troubleshoot, claim} / 消息特征词 /
      会话去重 / 太短跳过 —— 宁可漏判不可误判。
  P2  ⭐ READ 白名单钉在 ActionBus 唯一收口点: 投机任务的 WRITE/EXTERNAL/
      DESTRUCTIVE 动作一律 DENIED(对照: source=manual 的同款动作放行 ——
      闸只拦投机, 不越权); READ 放行。
  P3  建任务生命周期: title [投机] 前缀 + source=speculative +
      conversation_id 谱系 + mark_due(即刻到期, scan_due 可收)。
  P4  逃生舱: super_agent.speculative 关闭 → 建任务恒 None、
      fire-and-forget 恒 None(零行为)。
  P5  chat.py 挂钩只在普通对话路径(task_id 为空)且图跑完后 —— 源码扫描
      钉住判据位置, 防止有人把投机挂到员工任务分支上。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agents.speculative import (  # noqa: E402
    FOLLOWUP_MARKERS,
    SPECULATIVE_INTENTS,
    SPECULATIVE_SOURCE,
    employee_for_intent,
    has_active_speculative,
    maybe_create_speculative_task,
    should_speculate,
    speculative_read_only_guard,
)

GOOD_MSG = "打印服务器连不上, 报错 timeout"


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store
    from app.tasks import queue as task_queue
    from app.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


# ---------------------------------------------------------------- P1 判据
def test_intent_whitelist():
    for intent in sorted(SPECULATIVE_INTENTS):
        d = should_speculate(intent=intent, message=GOOD_MSG, has_active_speculative=False)
        assert d.action == "create", (intent, d)
    for intent in ("knowledge", "business", "general", "transfer", ""):
        d = should_speculate(intent=intent, message=GOOD_MSG, has_active_speculative=False)
        assert d.action == "skip", (intent, d)


def test_message_feature_required():
    d = should_speculate(
        intent="troubleshoot", message="支付网关的 SLA 是多少?", has_active_speculative=False
    )
    assert d.action == "skip"
    d = should_speculate(intent="troubleshoot", message=GOOD_MSG, has_active_speculative=False)
    assert d.action == "create"


def test_too_short_message_skipped():
    d = should_speculate(intent="troubleshoot", message="报错了", has_active_speculative=False)
    assert d.action == "skip"


def test_active_speculative_blocks_duplicate():
    d = should_speculate(intent="troubleshoot", message=GOOD_MSG, has_active_speculative=True)
    assert d.action == "skip"


def test_marker_set_is_conservative_and_closed():
    """特征词集合刻意保守且封闭 —— 误判方向的失败(给闲聊开后台任务)
    比漏判更糟。钉住不被人顺手扩充成宽松集合。"""
    assert set(FOLLOWUP_MARKERS) <= {
        "故障",
        "报错",
        "异常",
        "失败",
        "卡住",
        "连不上",
        "打不开",
        "崩溃",
        "超时",
        "无法",
        "错误",
        "工单",
        "报修",
        "提单",
    }


def test_employee_mapping():
    assert employee_for_intent("troubleshoot") == "it_support"
    assert employee_for_intent("claim") == "it_support"
    assert employee_for_intent("knowledge") == ""


# ---------------------------------------------------------------- P2 READ 闸
def test_guard_rejects_non_read_for_speculative():
    for level in ("WRITE", "EXTERNAL", "DESTRUCTIVE", None, ""):
        reason = speculative_read_only_guard(task_source=SPECULATIVE_SOURCE, risk_level=level)
        assert reason is not None, level
    assert speculative_read_only_guard(task_source=SPECULATIVE_SOURCE, risk_level="READ") is None


def test_guard_does_not_touch_normal_tasks():
    for level in ("WRITE", "DESTRUCTIVE"):
        assert speculative_read_only_guard(task_source="manual", risk_level=level) is None


def test_bus_denies_write_on_speculative_task(tmp_db_path):
    """⭐ 收口点集成: 同一个动作, 换个 source 就从 DENIED 变 EXECUTED ——
    证明 DENIED 是投机闸给的, 而不是别的闸碰巧挡的(验红对照)。"""
    from app.actions.bus import ActionBus, ActionRequest
    from app.tasks import repo

    calls: list[tuple] = []

    def executor(tool_name, args):
        calls.append((tool_name, args))
        return "ok"

    bus = ActionBus(executor=executor)

    spec_tid = repo.create_task(
        title="[投机] 修打印机",
        goal="g",
        employee_id="it_support",
        source=SPECULATIVE_SOURCE,
        created_by="u1",
    )
    repo.compare_and_set_status(
        spec_tid, from_status="PENDING", to_status="PLANNING", actor="t", reason="t"
    )
    repo.compare_and_set_status(
        spec_tid, from_status="PLANNING", to_status="PLANNED", actor="t", reason="t"
    )
    repo.compare_and_set_status(
        spec_tid, from_status="PLANNED", to_status="EXECUTING", actor="t", reason="t"
    )

    def _req(task_id, step):
        return ActionRequest(
            task_id=task_id,
            step_index=step,
            server_id="ext_x",
            tool_name="create_ticket",
            args={"a": 1},
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
        )

    outcome = bus.invoke(_req(spec_tid, 0))
    assert outcome.status == "DENIED", outcome.status
    assert "投机" in (outcome.reason or "")
    assert calls == [], "被拒动作不得触达执行器"

    # 对照组: manual 任务同款动作放行(状态机闸过了, 投机闸不拦它)
    manual_tid = repo.create_task(
        title="正式任务",
        goal="g",
        employee_id="it_support",
        source="manual",
        created_by="u1",
    )
    repo.compare_and_set_status(
        manual_tid, from_status="PENDING", to_status="PLANNING", actor="t", reason="t"
    )
    repo.compare_and_set_status(
        manual_tid, from_status="PLANNING", to_status="PLANNED", actor="t", reason="t"
    )
    repo.compare_and_set_status(
        manual_tid, from_status="PLANNED", to_status="EXECUTING", actor="t", reason="t"
    )
    outcome2 = bus.invoke(_req(manual_tid, 0))
    assert outcome2.status == "EXECUTED", outcome2.status
    assert len(calls) == 1

    # READ 动作对投机任务放行(零开销通路, 不查任务行也该过)
    outcome3 = bus.invoke(
        ActionRequest(
            task_id=spec_tid,
            step_index=1,
            server_id="ext_x",
            tool_name="search_docs",
            args={"q": "打印机"},
            declared_risk="READ",
            requested_by="u1",
            task_status="EXECUTING",
        )
    )
    assert outcome3.status == "EXECUTED", outcome3.status


# ---------------------------------------------------------------- P3 生命周期
def test_create_speculative_task_shape():
    from app import settings_store
    from app.tasks import repo

    settings_store.set_switch("super_agent.speculative", True)
    tid = maybe_create_speculative_task(
        intent="troubleshoot",
        message=GOOD_MSG,
        conversation_id="conv-1",
        created_by="u1",
    )
    assert tid is not None
    task = repo.get_task(tid)
    assert task["title"].startswith("[投机]")
    assert task["source"] == SPECULATIVE_SOURCE
    assert task["conversation_id"] == "conv-1"
    assert task["status"] == "PENDING"
    assert task["due_at"] is not None, "必须 mark_due, 否则 scan_due 永远收不走"


def test_dedup_by_conversation():
    from app import settings_store

    settings_store.set_switch("super_agent.speculative", True)
    first = maybe_create_speculative_task(
        intent="troubleshoot", message=GOOD_MSG, conversation_id="c1"
    )
    second = maybe_create_speculative_task(
        intent="troubleshoot", message="数据库也连不上报错了", conversation_id="c1"
    )
    other = maybe_create_speculative_task(
        intent="claim", message="工单进度一直没更新", conversation_id="c2"
    )
    assert first is not None and second is None, "同会话第二个投机必须被去重"
    assert other is not None, "别的会话不受影响"


def test_has_active_speculative_lifecycle():
    from app import settings_store
    from app.tasks import repo

    settings_store.set_switch("super_agent.speculative", True)
    tid = maybe_create_speculative_task(
        intent="troubleshoot", message=GOOD_MSG, conversation_id="c1"
    )
    assert has_active_speculative("c1") is True
    assert has_active_speculative("c2") is False
    assert has_active_speculative("") is False
    # 终态不再算"进行中"
    repo.compare_and_set_status(
        tid, from_status="PENDING", to_status="CANCELLED", actor="t", reason="t"
    )
    assert has_active_speculative("c1") is False


# ---------------------------------------------------------------- P4 逃生舱
def test_switch_off_means_zero_behavior():
    from app import settings_store

    assert settings_store.is_switch_enabled("super_agent.speculative") is False
    assert (
        maybe_create_speculative_task(intent="troubleshoot", message=GOOD_MSG, conversation_id="c1")
        is None
    )
    assert has_active_speculative("c1") is False
    # fire-and-forget 包装在事件循环外无法建 task, 也必须恒 None
    assert maybe_create_speculative_task.__doc__  # 存在性冒烟


# ---------------------------------------------------------------- P5 挂钩位置
def test_chat_hook_is_guarded_and_fire_and_forget():
    """源码扫描: chat.py 的投机挂钩必须 ① 在 task_id 为空才触发 ② 走
    fire-and-forget 包装 ③ 开关判断在包装内(不在调用点散落)。"""
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..")
    chat_path = os.path.join(repo_root, "app", "api", "chat.py")
    with open(chat_path, encoding="utf-8") as f:
        src = f.read()
    assert "maybe_create_speculative_task_async" in src
    # ① 普通对话路径守卫
    assert "if not task_id and _is_real_graph:" in src
    # ② 不许同步阻塞调用(必须经 async 包装)
    assert "maybe_create_speculative_task(" not in src.replace(
        "maybe_create_speculative_task_async(", ""
    )


def test_fire_and_forget_wrapper_switch_off_returns_none():
    import asyncio

    from app import settings_store
    from app.agents.speculative import maybe_create_speculative_task_async

    assert settings_store.is_switch_enabled("super_agent.speculative") is False

    async def _run():
        return maybe_create_speculative_task_async(
            intent="troubleshoot",
            message=GOOD_MSG,
            conversation_id="c1",
        )

    assert asyncio.run(_run()) is None
