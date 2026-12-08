"""
============================================================
守卫: 投机段的**退役口径**必须说真话（切片 1 改写）
============================================================
⚠ 切片 1 改写说明（2026-12-06）:
    本文件原守的是「投机执行」的**交付占位观测**（批次 B0-3）:
      S1  判据一次都没被调用 ⇒ 命中率是**未知**(None)，不是 0%。
      S2  判据每被调用一次就记一次（命中 / 未命中分两个数）。
      S3  「建了多少」从**任务表**数（真事实），不从计数推。
      S4  交付占位必须说「**未实现**」+ 引用数**未知**(None)，不得说 0。
      S5  投机开关关闭 ⇒ 判据**不被调用** ⇒ 零计数、零任务。

    ⭐ 投机执行机制**已随旧编排删除**（规约：投机执行不在本次重构范围内），
      `app/api/autonomy.py::_speculative_tasks()` 已改成「**机制已退役**」口径。
      ⇒ S2/S3/S5 守的是**已被退役的机制**，随之删除（不是被弱化）。

    ⇒ 但 S1/S4 守的那条**纪律**仍然成立，而且更重要:
        **「未知 / 不存在」必须说成 None，不得说成 0 或 False。**
      在「已退役」的新前提下，这句话的含义变了:
        · 旧: 「一次都没判过」是未知（说成 0% 就是在骗人）；
        · 新: 「机制压根不存在」是未知（说成 0 条意味着「跑过、一条没建出来」
          ⇒ **谎报**；说成 usable=False 意味着「机制在跑但跑不出东西」⇒ 也是谎报）。

守的不变量（落点: app/api/autonomy.py::_speculative_tasks）:
    T1  ⭐ 段首必须说「**已退役**」（`retired is True`）——
        机制不存在 ≠ 没跑过 ≠ 读不出来，三者必须分开。
    T2  ⭐ 计数一律 **None**（未知），**不得**是 0：
        created_total / judge_hit / judge_miss / judge_hit_rate。
    T3  ⭐ 交付占位：`implemented is False` + `referenced_count is None`
        （未知，不是 0）+ 留一句人话说明。
    T4  ⭐ read_policy：`usable is None`（未知，不是 False）、
        `allowed_tools is None`、`blocked_reason` 说清「退役」。
    T5  ⭐ 反向断言：**退役 ≠ 降级** —— `degraded is False`
        （降级 = 读不出来；退役 = 机制不存在，混起来同样是谎报）。
    T6  ⭐ 端点读侧同一口径：`GET /api/observability/autonomy` 的
        `speculative` 段与内部函数**逐字一致**（不许端点另算一套）。

变异锚点: scripts/dev/probe_autonomy_retired_counters_red.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402


def _segment() -> dict:
    """投机段（真读侧，不用内部常量冒充）。"""
    from app.api.autonomy import _speculative_tasks

    return _speculative_tasks()


# ============================================================
# T1: 已退役 ≠ 没跑过
# ============================================================


class TestRetiredIsStated:
    def test_segment_says_it_is_retired(self):
        seg = _segment()

        assert seg["retired"] is True, (
            f"投机段没说「已退役」: {seg} —— "
            "前端会把它渲染成「没有数据」⇒ 用户以为投机没跑过（事实错误）"
        )

    def test_retirement_reason_is_explained(self):
        seg = _segment()

        assert seg.get("reason"), "已退役必须给一句人话原因（面板要显示为什么）"


# ============================================================
# T2: 计数一律 None（未知），不得说成 0
# ============================================================


class TestCountersAreUnknownNotZero:
    def test_all_counters_are_none(self):
        counters = _segment()["counters"]

        for key in ("created_total", "judge_hit", "judge_miss", "judge_hit_rate"):
            assert counters[key] is None, (
                f"{key} 被报成了 {counters[key]!r} —— "
                "机制已退役 ⇒ 「0 条」意味着「跑过、一条没建出来」⇒ **谎报**"
            )

    def test_no_counter_is_reported_as_zero(self):
        """⭐ 反向断言：任何计数都不得是 0。"""
        counters = _segment()["counters"]

        zeros = {k: v for k, v in counters.items() if v == 0}
        assert not zeros, f"计数被说成了 0: {zeros}"


# ============================================================
# T3: 交付占位
# ============================================================


class TestDeliveryPlaceholder:
    def test_delivery_is_not_implemented_and_count_is_unknown(self):
        delivery = _segment()["delivery"]

        assert delivery["implemented"] is False, "交付链没实现, 不许说已实现"
        assert delivery["referenced_count"] is None, (
            f"引用数被报成了 {delivery['referenced_count']!r} —— "
            "机制已退役 ⇒ 引用数**未知**, 说成 0 就是在骗人"
        )

    def test_delivery_keeps_a_human_readable_note(self):
        delivery = _segment()["delivery"]

        assert delivery["note"], "占位必须留一句说明（面板要显示「为什么是未知」）"


# ============================================================
# T4: read_policy 的「未知」口径
# ============================================================


class TestReadPolicyIsUnknownNotFalse:
    def test_usable_is_none_not_false(self):
        policy = _segment()["read_policy"]

        assert policy["usable"] is None, (
            f"usable 被报成了 {policy['usable']!r} —— "
            "False 意味着「机制在跑但跑不出东西」，而真相是「机制不存在」"
        )

    def test_allowed_tools_is_none(self):
        policy = _segment()["read_policy"]

        assert policy["allowed_tools"] is None, (
            f"allowed_tools 被报成了 {policy['allowed_tools']!r} —— "
            "空列表会让人以为「查过、什么都没有」"
        )

    def test_blocked_reason_names_the_retirement(self):
        policy = _segment()["read_policy"]

        reason = policy["blocked_reason"]
        assert reason, "不可用时必须给出人话原因(前端原文展示)"
        assert "退役" in reason, f"阻塞原因没说清是「退役」: {reason!r}"


# ============================================================
# T5: 退役 ≠ 降级
# ============================================================


class TestRetiredIsNotDegraded:
    def test_segment_is_not_marked_degraded(self):
        seg = _segment()

        assert seg["degraded"] is False, (
            "「已退役」不是「读不出来」—— 混起来同样是谎报"
        )

    def test_no_task_is_listed(self):
        seg = _segment()

        assert seg["tasks"] == [], "机制已退役 ⇒ 不该有任务行"


# ============================================================
# T6: 端点读侧同一口径
# ============================================================


@pytest.fixture
def client(tmp_db_path):
    from app.api import auth as auth_api
    from app.api import autonomy as autonomy_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(autonomy_api.router)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers(client):
    from app.api import admin as admin_api

    pwd = admin_api.seed_initial_admin()
    assert pwd is not None
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class TestEndpointMatchesInternalSegment:
    def test_endpoint_speculative_segment_matches(self, client, admin_headers):
        r = client.get("/api/observability/autonomy", headers=admin_headers)

        assert r.status_code == 200, r.text
        body = r.json()
        assert body["speculative"] == _segment(), (
            "端点与内部函数的投机段口径不一致 —— 端点不许另算一套"
        )

    def test_endpoint_also_says_retired(self, client, admin_headers):
        r = client.get("/api/observability/autonomy", headers=admin_headers)

        seg = r.json()["speculative"]
        assert seg["retired"] is True
        assert seg["counters"]["judge_hit_rate"] is None
        assert seg["delivery"]["referenced_count"] is None
        assert seg["read_policy"]["usable"] is None
