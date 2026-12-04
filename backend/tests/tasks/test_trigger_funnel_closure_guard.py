"""
============================================================
守卫: Trigger 漏斗口径**闭合**(批次 B3)
============================================================

问题(AI 应用工程师《投机/Trigger 展示数据形态规约》§1.3 的两个口径警告):
  1. `task_created` 与 `llm_accepted` 曾是**同一个 COUNT**(都是
     status=ACCEPTED 的行数) ⇒ 面板把两者并排画成两段, 就暗示
     "二筛采纳了却没建出任务" —— 而事实上它们是同一批行。
  2. `STATUS_FAILED_CREATE`(二筛采纳但建任务失败)曾**不进任何桶**,
     只体现在 received 里 ⇒ 漏斗不闭合。
  3. `prefilter_rejected` 曾用 `prefilter_result LIKE '%预筛%'` 判定 ——
     而"预筛通过"也以"预筛"开头 ⇒ **二筛拒绝的行被重复计进预筛拒绝**
     (同一行既算预筛拒又算二筛拒) ⇒ 预筛通过率是假的。

守的不变量:
  F1  ⭐ 二筛拒绝的行**不得**进 prefilter_rejected(预筛通过率必须是真的)
  F2  ⭐ 二筛采纳但建任务失败 ⇒ 进 `task_create_failed` 桶(失败看得见)
  F3  ⭐ llm_accepted = task_created + task_create_failed
      (二筛"采纳"与"真建出任务"是两个真口径, 不是同一个数)
  F4  ⭐ 三条恒等式在混合数据下同时成立(漏斗闭合)
  F5  ⭐ 桶名只增不改: 既有键名与类型全部保留

⚠️ 本文件**不用** settings_store.set_switch: 漏斗口径与开关无关,
   直接落行即可(开关只影响二筛是否真的跑)。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app.tasks import trigger_inbox

    trigger_inbox.ensure_schema()
    yield


def _seed_mixed_rows():
    """铺一套混合数据: 预筛拒 / 二筛拒 / 建成 / 建任务失败 / 待二筛。"""
    from app.tasks import trigger_inbox

    trigger_inbox.record(
        source="web",
        event_id="pre-rejected",
        payload={"title": "噪音"},
        prefilter_result="预筛rejected: 命中噪音词",
        status=trigger_inbox.STATUS_SKIPPED,
    )
    trigger_inbox.record(
        source="web",
        event_id="llm-rejected",
        payload={"title": "闲聊"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    trigger_inbox.record(
        source="web",
        event_id="accepted",
        payload={"title": "修打印机"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    trigger_inbox.record(
        source="web",
        event_id="create-failed",
        payload={"title": "建任务炸了"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    trigger_inbox.record(
        source="web",
        event_id="pending",
        payload={"title": "还没筛"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    # 二筛结果: 拒 / 采纳建成 / 采纳但建任务失败
    trigger_inbox.set_screened(
        _row_id("llm-rejected"),
        status=trigger_inbox.STATUS_SKIPPED,
        llm_result="LLM 拒绝: 纯闲聊",
    )
    trigger_inbox.set_screened(
        _row_id("accepted"),
        status=trigger_inbox.STATUS_ACCEPTED,
        llm_result="LLM 采纳: 明确请求",
        task_id="task_accepted_1",
    )
    trigger_inbox.set_screened(
        _row_id("create-failed"),
        status=trigger_inbox.STATUS_FAILED_CREATE,
        llm_result="create_failed: RuntimeError: boom",
    )


def _row_id(event_id: str) -> int:

    import sqlite3

    from app.config import settings as cfg

    conn = sqlite3.connect(cfg.SQLITE_PATH)
    try:
        row = conn.execute(
            "SELECT id FROM trigger_inbox WHERE event_id = ?", (event_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row is not None, f"收件行必须存在: {event_id}"
    return int(row[0])


# ---------------------------------------------------------------- F1
def test_llm_rejected_row_is_not_counted_as_prefilter_rejected():
    """F1: 二筛拒绝的行**不得**进 prefilter_rejected(否则预筛通过率是假的)。"""
    from app.tasks import trigger_inbox

    _seed_mixed_rows()
    counts = trigger_inbox.funnel_counts()

    assert counts["llm_rejected"] == 1, f"二筛拒绝没被计进 llm_rejected: {counts}"
    assert counts["prefilter_rejected"] == 1, (
        f"预筛拒绝数不对(应只有那条预筛拒的行): {counts} —— "
        "二筛拒绝的行被重复计进预筛拒绝了 ⇒ 预筛通过率是假的"
    )
    assert counts["prefilter_passed"] == 4, f"预筛通过数不对: {counts}"


# ---------------------------------------------------------------- F2
def test_failed_create_gets_its_own_bucket():
    """F2: 二筛采纳但建任务失败 ⇒ 进 task_create_failed 桶(失败看得见)。"""
    from app.tasks import trigger_inbox

    _seed_mixed_rows()
    counts = trigger_inbox.funnel_counts()

    assert counts["task_create_failed"] == 1, (
        f"建任务失败的行没有单独成桶: {counts} —— "
        "漏斗不闭合(失败只体现在 received 里)"
    )
    # 它**不是**建成任务
    assert counts["task_created"] == 1, f"建成任务数不对: {counts}"


# ---------------------------------------------------------------- F3
def test_llm_accepted_and_task_created_are_two_real_buckets():
    """F3: llm_accepted = task_created + task_create_failed(不是同一个数)。"""
    from app.tasks import trigger_inbox

    _seed_mixed_rows()
    counts = trigger_inbox.funnel_counts()

    assert counts["llm_accepted"] == 2, (
        f"二筛采纳数不对(采纳了 2 条: 建成 1 + 建任务失败 1): {counts}"
    )
    assert counts["task_created"] == 1, f"建成任务数不对: {counts}"
    assert counts["llm_accepted"] == counts["task_created"] + counts["task_create_failed"]
    assert counts["llm_accepted"] != counts["task_created"], (
        "两个桶还是同一个数 ⇒ 面板会把它们画成两段, 暗示'采纳了却没建出任务'"
    )


# ---------------------------------------------------------------- F4
def test_funnel_closes_on_mixed_rows():
    """F4: 三条恒等式在混合数据下同时成立。"""
    from app.tasks import trigger_inbox

    _seed_mixed_rows()
    counts = trigger_inbox.funnel_counts()

    # ① received = 预筛拒 + 预筛通过
    assert counts["received"] == counts["prefilter_rejected"] + counts["prefilter_passed"], (
        f"恒等式①不成立: {counts}"
    )
    # ② 预筛通过 = 待二筛 + 二筛采纳 + 二筛拒绝 + 其它跳过
    assert counts["prefilter_passed"] == (
        counts["llm_pending"]
        + counts["llm_accepted"]
        + counts["llm_rejected"]
        + counts["skipped_other"]
    ), f"恒等式②不成立: {counts}"
    # ③ 二筛采纳 = 建成任务 + 建任务失败
    assert counts["llm_accepted"] == counts["task_created"] + counts["task_create_failed"], (
        f"恒等式③不成立: {counts}"
    )
    # 收件总数对得上铺的数据
    assert counts["received"] == 5, counts
    assert counts["skipped"] == 2, counts


# ---------------------------------------------------------------- F5
def test_bucket_names_are_additive_only():
    """F5: 既有桶名与类型全部保留(只增不改)。"""
    from app.tasks import trigger_inbox

    counts = trigger_inbox.funnel_counts()
    for key in (
        "received",
        "prefilter_passed",
        "prefilter_rejected",
        "llm_accepted",
        "llm_pending",
        "llm_rejected",
        "task_created",
        "skipped",
    ):
        assert key in counts, f"既有桶 {key} 没了 —— 对外契约只增不改"
        assert isinstance(counts[key], int), f"{key} 的类型变了"
    # 本批新增的两个桶
    for key in ("task_create_failed", "skipped_other"):
        assert key in counts, f"新增桶 {key} 不在返回里"
        assert isinstance(counts[key], int), f"{key} 的类型错了"


# ---------------------------------------------------------------- F6
def test_dedup_conflict_row_lands_in_skipped_other_not_prefilter_rejected(monkeypatch):
    """F6: dedup 冲突 ⇒ 进 skipped_other, **不得**进 prefilter_rejected。

    ⭐ 这条同时把 `prefilter_rejected` 的判定前提**钉成可执行的**:
      判据是「status=SKIPPED 且 llm_result 为空」⇒ 预筛放行后的每一次跳过
      都**必须**写非空 llm_result。dedup 冲突这条路(llm_result="dedup_conflict: …")
      正是最容易漏的那条 ⇒ 走真实 screen_pending_with_llm 路径验一遍。
    """
    from app import settings_store
    from app.tasks import queue as task_queue
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    # 先造一条同 dedup_key 的任务(载荷不同 ⇒ 后面 enqueue 会撞 QueueConflict)
    task_queue.enqueue(
        title="已有任务",
        goal="g",
        employee_id="it_support",
        source="event",
        created_by="u1",
        dedup_key="hook:web:dedup-1",
    )
    trigger_inbox.record(
        source="web",
        event_id="dedup-1",
        payload={"employee_id": "it_support", "title": "另一个标题", "goal": "g"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    monkeypatch.setattr(
        trigger_inbox,
        "_judge_with_llm",
        lambda t, g: {"accept": True, "reason": "明确请求"},
    )
    result = trigger_inbox.screen_pending_with_llm(limit=5)
    counts = trigger_inbox.funnel_counts()

    assert result["skipped"] == 1, f"dedup 冲突应被记成跳过: {result}"
    assert counts["prefilter_rejected"] == 0, (
        f"dedup 冲突(预筛放行后被跳过)被算成预筛拒绝了: {counts} —— "
        "prefilter_rejected 的判定前提被破坏"
    )
    assert counts["skipped_other"] == 1, f"dedup 冲突应进 skipped_other: {counts}"
    assert counts["llm_accepted"] == 0, f"dedup 冲突没建出任务, 不算采纳: {counts}"
    assert counts["task_created"] == 0, counts
    # 恒等式②在有 skipped_other 时仍成立
    assert counts["prefilter_passed"] == (
        counts["llm_pending"]
        + counts["llm_accepted"]
        + counts["llm_rejected"]
        + counts["skipped_other"]
    ), f"恒等式②不成立: {counts}"


# ============================================================
# F6 无 event_id 的投递不去重 (2026-12-05 评审修复, P1)
#
# event_id 列是 NOT NULL, 而端点在没给 event_id 时传的是空串 ''。空串与空串
# **相等** ⇒ 同一个 source 的第二条无 id 投递撞上 UNIQUE(source, event_id),
# INSERT OR IGNORE 把它当重复丢弃 (record 返回 None) —— 端点照样 202、
# duplicate=false, 上游以为收下了, 事件无声消失; 此后这个 source 的所有
# 无 id 投递全都这样丢。
# ============================================================


def _record_web(event_id: str, title: str = "t"):
    from app.tasks import trigger_inbox

    return trigger_inbox.record(
        source="web",
        event_id=event_id,
        payload={"title": title},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )


def test_deliveries_without_event_id_never_collide():
    """同一个 source 连来三条无 id 的投递 ⇒ 三条都落收件箱。"""
    from app.tasks import trigger_inbox

    ids = [_record_web("", title=f"t{i}") for i in range(3)]

    assert all(i is not None for i in ids), f"无 id 的投递被当成重复丢弃了: {ids}"
    assert len(set(ids)) == 3
    assert trigger_inbox.funnel_counts()["received"] == 3


def test_real_event_id_is_still_deduplicated():
    """正向对照: 带了同一个上游 id 的重复投递仍然只落一条 (幂等不变)。"""
    assert _record_web("evt-1") is not None
    assert _record_web("evt-1") is None, "同一上游 id 的重复投递必须被挡住"


def test_placeholder_ids_are_distinct_and_recognisable():
    """占位 id 每次不同 (所以不撞 UNIQUE), 且能被认出「不是上游事件的标识」。"""
    from app.tasks import trigger_inbox

    _record_web("")
    _record_web("")

    placeholders = [
        row["event_id"] for row in trigger_inbox.claim_pending_llm(limit=10)
        if trigger_inbox.is_synthetic_event_id(row["event_id"])
    ]
    assert len(placeholders) == 2 and len(set(placeholders)) == 2
    assert all(p.startswith(trigger_inbox.SYNTHETIC_EVENT_PREFIX) for p in placeholders)
    assert trigger_inbox.is_synthetic_event_id("evt-1") is False
