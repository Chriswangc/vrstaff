"""
============================================================
守卫: 投机机制的**交付占位观测**（批次 B0-3）
============================================================

问题（AI 应用工程师 §4.2 的前置 + 差距表②-3）:
  投机机制当前只有「写任务域」这一半, **交付链是断的** —— 投机结果只躺在
  `tasks.result_json` 里, 用户在对话里永远看不到 ⇒ 投机执行对用户零价值。
  ⇒ 而"建了多少 / 判据命中率 / 结果有没有被引用"三个数**一个都不进面板**
    ⇒ 投机只是个**没有反馈的开关**: 建得更多也白建。

本批做的是**占位观测**（不实现完整 fusion 引用链, 那是 B3）:
  · 判据计数（命中 / 未命中 / 命中率）—— 真数据
  · 实际建出来的投机任务数 —— 真数据（从任务表数）
  · 交付状态 —— **占位**: implemented=false 且 referenced_count=None
    ⇒ 「引用数**未知**」, 不是 0（说成 0 就是谎报）

守的不变量:
  S1  判据**一次都没被调用过** ⇒ 命中率是**未知**(None), 不是 0%。
  S2  判据每被调用一次就**记一次**（命中 / 未命中分两个数）。
  S3  「建了多少」从**任务表**数（真事实）, 不从计数推。
  S4  交付占位必须说「**未实现**」+ 引用数**未知**(None), 不得说 0。
  S5  投机开关关闭 ⇒ 判据**不被调用** ⇒ 零计数、零任务（与现状逐字一致）。

⚠️ 开关纪律: 每个用例都用 `settings_store.set_switch` 写开关
  （**不直接写库** —— `is_switch_enabled` 有 5s TTL 缓存, 直接写库会读到
  旧值 ⇒ 假绿), 且 autouse fixture 每个用例先 `reset_for_tests()`。
============================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store
    from app.tasks import repo

    repo.ensure_schema()
    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


def _snapshot():
    """观测端点的投机段（真端点读侧, 不用内部函数冒充）。"""
    from app.api.autonomy import _speculative_tasks

    return _speculative_tasks()


#: 一条**判据该命中**的消息（意图可跟进 + 含特征词 + 够长）
_HIT_MESSAGE = "打印服务器连不上, 报错 timeout, 需要现场处理"
#: 一条**判据不该命中**的消息（意图在投机范围, 但没有"可独立跟进"的问题特征）
#:
#: ⚠️ 注意: 意图**不在**投机范围的消息**不会**走到判据（`employee_for_intent`
#:   先返回空串就短路了）⇒ 那条路**不产生**判据计数 —— 计数记的是
#:   「判据被调用后怎么说」, 不是「消息进来了没有」。
_MISS_MESSAGE = "打印机在机房三号楼, 联系人张工"


# ---------------------------------------------------------------- S1
def test_speculative_hit_rate_is_unknown_before_any_judgement():
    """S1: 判据一次都没被调用 ⇒ 命中率**未知**(None), 不是 0%。"""
    from app import settings_store

    settings_store.set_switch("super_agent.speculative", True)

    counters = _snapshot()["counters"]

    assert counters["judge_hit"] == 0
    assert counters["judge_miss"] == 0
    assert counters["judge_hit_rate"] is None, (
        f"命中率被报成 {counters['judge_hit_rate']} —— "
        "「一次都没判过」是**未知**, 不是 0%（说成 0% 就是在骗人）"
    )


# ---------------------------------------------------------------- S2
def test_speculative_judge_hit_and_miss_are_counted():
    """S2: 判据每被调用一次就记一次（命中 / 未命中分两个数）。"""
    from app import settings_store
    from app.agents import speculative

    settings_store.set_switch("super_agent.speculative", True)

    hit_id = speculative.maybe_create_speculative_task(
        intent="troubleshoot", message=_HIT_MESSAGE, conversation_id="c1", created_by="u1"
    )
    miss_id = speculative.maybe_create_speculative_task(
        intent="troubleshoot", message=_MISS_MESSAGE, conversation_id="c2", created_by="u1"
    )

    assert hit_id, "判据命中就该建出投机任务"
    assert miss_id is None, "判据未命中就不该建任务"

    counters = _snapshot()["counters"]
    assert counters["judge_hit"] == 1, f"命中计数不对: {counters}"
    assert counters["judge_miss"] == 1, f"未命中计数不对: {counters}"
    assert counters["judge_hit_rate"] == pytest.approx(0.5)


# ---------------------------------------------------------------- S3
def test_speculative_created_count_comes_from_task_table():
    """S3: 「建了多少」从**任务表**数（真事实）, 不从计数推。"""
    from app import settings_store
    from app.agents import speculative

    settings_store.set_switch("super_agent.speculative", True)

    speculative.maybe_create_speculative_task(
        intent="troubleshoot", message=_HIT_MESSAGE, conversation_id="c1", created_by="u1"
    )

    counters = _snapshot()["counters"]
    assert counters["created_total"] == 1, (
        f"任务表里明明有 1 条投机任务, 面板却说 {counters['created_total']} 条"
    )


# ---------------------------------------------------------------- S4
def test_speculative_delivery_placeholder_says_unknown_not_zero():
    """S4: 交付占位必须说「未实现」+ 引用数**未知**(None), 不得说 0。"""
    from app import settings_store

    settings_store.set_switch("super_agent.speculative", True)

    delivery = _snapshot()["delivery"]

    assert delivery["implemented"] is False, "交付链还没实现, 不许说已实现"
    assert delivery["referenced_count"] is None, (
        f"引用数被报成 {delivery['referenced_count']} —— "
        "交付链没实现 ⇒ 引用数**未知**, 说成 0 就是在骗人"
    )
    assert delivery["note"], "占位必须留一句说明（面板要显示「为什么是未知」）"


# ---------------------------------------------------------------- S5
def test_speculative_switch_off_means_zero_judgement_and_zero_task():
    """S5: 投机开关关闭 ⇒ 判据不被调用 ⇒ 零计数、零任务（与现状逐字一致）。"""
    from app import settings_store
    from app.agents import speculative

    settings_store.set_switch("super_agent.speculative", False)

    out = speculative.maybe_create_speculative_task(
        intent="troubleshoot", message=_HIT_MESSAGE, conversation_id="c1", created_by="u1"
    )

    assert out is None, "开关关闭却建出了投机任务"
    counters = _snapshot()["counters"]
    assert counters["judge_hit"] == 0
    assert counters["judge_miss"] == 0
    assert counters["created_total"] == 0
