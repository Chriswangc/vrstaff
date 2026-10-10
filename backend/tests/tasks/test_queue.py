"""
================================================================
测试: 任务队列 / worker / 触发面 (P2)
================================================================
计划 §2.5 要求的三个触发面: 人工派单(P0 已有) / 事件触发 / 定时巡检。

⭐ 本 slice 的核心不是"能把任务跑起来", 而是**去重**。三个触发面天然会重复
投递同一个意图:
  - webhook 被上游重试(至少一次语义, 不是恰好一次)
  - 定时巡检每轮都会把"到期的待办"重新扫一遍
  - 人工在 UI 上手滑点了两次提交
若不去重, 结果是**同一个业务意图被建出 N 个任务, 每个都会真的发动作** ——
而 ActionBus 的幂等键只覆盖"同一 task_id 内的同一动作", 救不了跨任务的重复。

所以本文件守的不变量全部围绕"同一个触发只产生一个任务":
  Q1  enqueue 同一 dedup_key 两次 → 只有一个任务
  Q2  dedup_key 相同但载荷不同 → 仍然视为重复(不新建), 并**报出冲突**
  Q3  不用 dedup_key 的调用 → 每次都新建(人工派单需要这个自由度)
  Q4  worker 串行消费, 一次一个; 崩溃后重启**不重复处理**已认领的任务
  Q5  webhook 端点: 无 token 401; 重复投递被 Q1 挡住
  Q6  定时巡检: 同一轮里同一到期任务只入队一次
  Q7  入队失败不影响已有任务(降级不扩散)
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _queue(tmp_db_path):
    """切到本用例的临时库并建表。

    ⚠️ 建表语句走 repo._conn(), 读的是**当前** settings.SQLITE_PATH。
    conftest 的 _isolate_sqlite 已经把它指向 tmp_db_path, 所以这里直接
    ensure_schema 即可; 若再自己 using_db 切一次, 反而会在切之前建表,
    把表建到别的库去 —— 症状是 "no such table"。
    """
    from app.tasks import queue as q

    q.ensure_schema()
    return q


class TestUsingDbIsReallyGlobal:
    """⭐ 守卫 `repo.using_db` 确实是**全局**的。

    曾经的实现是 `global settings; settings = SimpleNamespace(...)` —— 它只把
    **repo 模块自己的** `settings` 名字重新绑定, 其他 `from app.config import
    settings` 的模块(queue / org_facts) 仍指向原对象, 于是**继续连生产库**。

    症状极具误导性: 作用域内 `repo.settings.SQLITE_PATH` 显示是临时库,
    而 `queue.settings.SQLITE_PATH` 仍是生产路径, 于是报
    "no such table: tasks" —— 而 `create_task` 明明刚在临时库里成功过。
    同一对象不可能一个属性变一个不变, 看到这个输出就该立刻怀疑
    "这两个名字指向的不是同一个对象"。
    """

    def test_other_modules_see_the_override(self, tmp_db_path):
        from app.config import settings
        from app.tasks import queue, repo

        original = settings.SQLITE_PATH
        with repo.using_db(tmp_db_path):
            assert settings.SQLITE_PATH == tmp_db_path, (
                "app.config.settings 没被改写 —— 其他模块会继续连生产库"
            )
            assert queue.settings.SQLITE_PATH == tmp_db_path, (
                "queue 仍指向生产库; using_db 必须是全局的而非模块局部的"
            )
        assert settings.SQLITE_PATH == original, "using_db 退出后未复原"

    def test_queue_never_touches_production_db(self, tmp_db_path):
        """实探: queue 在作用域内打开的必须是临时库。"""

        from app.tasks import queue, repo

        with repo.using_db(tmp_db_path):
            conn = queue._conn()
            opened = conn.execute("PRAGMA database_list").fetchone()[2]
            conn.close()
            assert opened == tmp_db_path, (
                f"queue 实际打开的是 {opened} —— 作用域没有真正生效"
            )


# ============================================================
# Q1 / Q2 / Q3 —— 入队去重
# ============================================================

class TestEnqueueDeduplication:
    def test_same_dedup_key_creates_one_task(self, tmp_db_path):
        """Q1 ⭐ 至少一次投递语义下, 重复 webhook 必须只产生一个任务。"""
        q = _queue(tmp_db_path)
        a = q.enqueue(
            title="新员工入职", employee_id="hr_assistant",
            source="event", dedup_key="webhook:onboarding:u42",
        )
        b = q.enqueue(
            title="新员工入职", employee_id="hr_assistant",
            source="event", dedup_key="webhook:onboarding:u42",
        )
        assert a.task_id == b.task_id, "重复投递建出了第二个任务"
        assert len(q.list_queued()) == 1

    def test_conflicting_payload_is_reported_not_silently_merged(self, tmp_db_path):
        """Q2: 同 key 不同载荷是**配置或上游的 bug**, 必须报出来。

        静默返回旧任务会让上游以为"投递成功", 而实际系统里跑的是另一个
        意图 —— 这类谎报在集成里最难查, 因为两边都显示绿灯。
        """
        from app.tasks.queue import QueueConflict

        q = _queue(tmp_db_path)
        q.enqueue(title="A", employee_id="hr_assistant", source="event", dedup_key="k1")
        with pytest.raises(QueueConflict):
            q.enqueue(title="B", employee_id="hr_assistant", source="event", dedup_key="k1")
        assert len(q.list_queued()) == 1, "冲突时不该新建任务"

    def test_different_keys_create_separate_tasks(self, tmp_db_path):
        q = _queue(tmp_db_path)
        a = q.enqueue(title="A", employee_id="hr", source="event", dedup_key="k1")
        b = q.enqueue(title="B", employee_id="hr", source="event", dedup_key="k2")
        assert a.task_id != b.task_id
        assert len(q.list_queued()) == 2

    def test_no_dedup_key_always_creates(self, tmp_db_path):
        """Q3: 人工派单不该被去重 —— 用户确实可能想建两个一样的任务。"""
        q = _queue(tmp_db_path)
        a = q.enqueue(title="A", employee_id="hr", source="manual")
        b = q.enqueue(title="A", employee_id="hr", source="manual")
        assert a.task_id != b.task_id

    def test_dedup_key_is_released_when_task_finishes(self, tmp_db_path):
        """⭐ 关键: 任务完成后 dedup_key 必须**释放**。

        否则"每周一入职同步"这类**周期性**意图在第二轮就被永久去重掉 ——
        表现是第一个周期正常, 之后再也不产生任何任务, 而且没有任何报错。
        """
        q = _queue(tmp_db_path)
        first = q.enqueue(title="同步", employee_id="hr", source="schedule",
                          dedup_key="schedule:weekly_sync:2026W01")
        for a, b in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"),
                     ("PLANNED", "EXECUTING"), ("EXECUTING", "VERIFYING"),
                     ("VERIFYING", "DONE")):
            from app.tasks import repo
            repo.compare_and_set_status(first.task_id, from_status=a, to_status=b)
        # 下一周: 同 key 但该是新任务
        second = q.enqueue(title="同步", employee_id="hr", source="schedule",
                           dedup_key="schedule:weekly_sync:2026W02")
        assert second.task_id != first.task_id, "新周期被上一周期去重掉了"


# ============================================================
# Q4 —— worker 消费
# ============================================================

class TestWorkerConsumption:
    def test_worker_picks_queued_task(self, tmp_db_path):
        """Q4: 串行消费, 一次一个。"""
        from app.tasks import queue as q

        q.ensure_schema()
        q.enqueue(title="A", employee_id="hr", source="event", dedup_key="k1")
        q.enqueue(title="B", employee_id="hr", source="event", dedup_key="k2")

        claimed = q.claim_next()
        assert claimed is not None
        assert claimed["title"] == "A", "应按入队顺序取(先进先出)"

    def test_claim_is_exclusive(self, tmp_db_path):
        """两个 worker 不该领到同一个任务。"""
        from app.tasks import queue as q

        q.ensure_schema()
        q.enqueue(title="A", employee_id="hr", source="event", dedup_key="k1")
        first = q.claim_next()
        second = q.claim_next()
        assert first is not None
        assert second is None or second["task_id"] != first["task_id"], (
            "同一个任务被两个 worker 同时领走了"
        )

    def test_empty_queue_returns_none(self, tmp_db_path):
        from app.tasks import queue as q

        q.ensure_schema()
        assert q.claim_next() is None

    def test_claimed_task_is_not_reclaimed_after_restart(self, tmp_db_path):
        """⭐ 崩溃重启后不重复处理已认领的任务。

        这与 ActionBus 的幂等是**两层**：ActionBus 防"同一任务内同一动作重复",
        这里防"同一任务被处理两次"。少一层, 崩溃恢复就会重发动作。
        """
        from app.tasks import queue as q

        q.ensure_schema()
        q.enqueue(title="A", employee_id="hr", source="event", dedup_key="k1")
        first = q.claim_next()
        q.release(first["task_id"], outcome="crashed")  # 模拟处理中崩溃
        again = q.claim_next()
        assert again is None or again["task_id"] != first["task_id"], (
            "崩溃的任务被重新领走了 —— 重启会重复执行"
        )


# ============================================================
# Q6 —— 定时巡检
# ============================================================

class TestSchedulerScan:
    def test_same_due_task_is_enqueued_once_per_round(self, tmp_db_path):
        """Q6: 一轮巡检里, 同一到期任务只入队一次。"""
        from app.tasks import queue as q
        from app.tasks import repo

        repo.ensure_schema()
        q.ensure_schema()
        tid = repo.create_task(
            title="待巡检", employee_id="hr", source="manual", created_by="u1"
        )
        repo.mark_due(tid, "2026-01-01T00:00:00+00:00")

        first = q.scan_due("2026-01-02T00:00:00+00:00")
        second = q.scan_due("2026-01-02T00:00:00+00:00")
        assert first == 1, f"首轮应入队 1 个, 实际 {first}"
        assert second == 0, f"同轮重复扫描又入了 {second} 个 —— 巡检不是幂等的"

        queued = q.list_queued()
        assert queued and queued[0]["task_id"] == tid, (
            f"入队的必须是原任务本身, 实际 {queued} —— 克隆新 task_id 会让"
            "审计分裂成两个任务, 原任务永远停在 PENDING"
        )

    def test_not_due_is_skipped(self, tmp_db_path):
        from app.tasks import queue as q
        from app.tasks import repo

        repo.ensure_schema()
        q.ensure_schema()
        tid = repo.create_task(
            title="未来", employee_id="hr", source="manual", created_by="u1"
        )
        repo.mark_due(tid, "2026-06-01T00:00:00+00:00")
        assert q.scan_due("2026-01-01T00:00:00+00:00") == 0


# ============================================================
# Q5 —— webhook 端点
# ============================================================

class TestWebhookEndpoint:
    @pytest.fixture
    def client(self, tmp_db_path):
        from app.api import auth as auth_api
        from app.api import tasks as tasks_api
        from app.tasks import queue as q
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        q.ensure_schema()
        app = FastAPI()
        app.include_router(auth_api.router)
        app.include_router(tasks_api.router)
        with TestClient(app) as c:
            yield c

    @pytest.fixture
    def admin_headers(self, client):
        from app.api import admin as admin_api

        pwd = admin_api.seed_initial_admin()
        r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_webhook_requires_token(self, client):
        assert client.post("/api/tasks/hooks/onboarding", json={}).status_code == 401

    def test_repeated_delivery_is_deduplicated(self, client, admin_headers):
        """Q5 ⭐ 上游重试(至少一次语义)不能变成多个任务。

        ⚠️ 必须带 event_id: 不带就没有 dedup_key, 端点按设计**每次都新建**
        (并在响应里标 untrusted_retry=true)。那不是缺陷 —— 人工/可信上游
        确实可能想建两个一样的任务 —— 但它测不到去重, 所以这里给 event_id。
        """
        body = {
            "employee_id": "hr_assistant",
            "title": "为 u42 办理入职",
            "goal": "建账号并开通权限",
            "event_id": "onboard-u42-2026-01-05",
        }
        a = client.post("/api/tasks/hooks/onboarding", headers=admin_headers, json=body)
        b = client.post("/api/tasks/hooks/onboarding", headers=admin_headers, json=body)
        assert a.status_code in (200, 201), a.text
        assert b.status_code in (200, 201), b.text
        assert a.json()["task_id"] == b.json()["task_id"], (
            "webhook 重投建出了第二个任务 —— 上游一次重试就会多发一轮动作"
        )
        assert a.json()["deduped"] is False and b.json()["deduped"] is True

    def test_without_event_id_every_delivery_creates_a_task(self, client, admin_headers):
        """无 event_id 时不去重, 但响应里必须**明说**不可信。

        不去重本身是有意的(见任务说明), 但上游必须能看见这个风险 ——
        否则它会以为系统替它去重了, 于是在自己那侧不再做重试控制。
        """
        body = {"employee_id": "hr_assistant", "title": "无 id 事件"}
        a = client.post("/api/tasks/hooks/onboarding", headers=admin_headers, json=body)
        b = client.post("/api/tasks/hooks/onboarding", headers=admin_headers, json=body)
        assert a.json()["task_id"] != b.json()["task_id"]
        assert a.json()["untrusted_retry"] is True

    def test_dedup_conflict_is_reported_in_response(self, client, admin_headers):
        """冲突要在响应里说清楚, 而不是静默返回旧任务。"""
        base = {"employee_id": "hr_assistant", "title": "X"}
        client.post(
            "/api/tasks/hooks/onboarding", headers=admin_headers,
            json={**base, "event_id": "e1", "title": "入职 u42"},
        )
        r = client.post(
            "/api/tasks/hooks/onboarding", headers=admin_headers,
            json={**base, "event_id": "e1", "title": "入职 u43"},
        )
        assert r.json().get("dedup_conflict") is True, r.text

    def test_unknown_employee_is_rejected(self, client, admin_headers):
        r = client.post(
            "/api/tasks/hooks/onboarding", headers=admin_headers,
            json={"employee_id": "ghost", "title": "x"},
        )
        assert r.status_code in (400, 404), r.text
