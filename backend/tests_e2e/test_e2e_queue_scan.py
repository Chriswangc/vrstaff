"""
================================================================
test_e2e_queue_scan.py — 事件触发 → 队列去重 → 巡检排空 端到端
================================================================

级别: E2E (marker=e2e + llm: 排空会真执行任务, 需 LLM 走员工图)
对应 SPEC: AGENTS.md §B「队列」: dedup_key 跨任务幂等、终态必须
          release、TASK_SCHEDULER_ENABLED=false 时 scan 是唯一驱动

设计思路:
1. webhook"至少一次"语义的回归 —— 同一 event_id 重复投递必须
   deduped 且**是同一个任务** (跨任务重复救不了: ActionBus 幂等键
   只覆盖同一 task_id 内的动作)。
2. 巡检排空是"无人值守完成"的最后一公里 —— E2E 环境关掉常驻调度器
   (TASK_SCHEDULER_ENABLED=false), POST /api/tasks/hooks/scan 就是
   生产等价入口, 断言: 入队 → 认领执行 → 任务终态 → 队列条目
   release (不 release 的话周期任务第二轮被永久去重, §B 的坑)。
3. 载荷冲突要说出来 —— 同 event_id 不同载荷是上游谎言, 必须
   dedup_conflict 显式暴露, 不许静默跑旧任务。

运行方式: cd backend && pytest tests_e2e/test_e2e_queue_scan.py -v
================================================================
"""

import uuid

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.llm,
    # ⭐ 切片 1（2026-12-06）：`/api/tasks/**` 在迁移期**显式 503**
    #   （决策 71；闸门落点 `backend/app/api/migration.py`）⇒ 事件入口与队列巡检
    #   在切片 1 不存在（切片 3 恢复；规约里 Trigger 收件箱也归切片 3 删）。
    #   文件原样保留 + strict=False ⇒ 功能回来时 pytest 报 XPASS 提醒摘 marker。
    pytest.mark.xfail(
        strict=False,
        reason="切片 1 停用 /api/tasks（迁移期显式 503），切片 3 事件入口与任务 harness 恢复",
    ),
]


def _hook_payload(goal: str, event_id: str) -> dict:
    return {
        "employee_id": "it_support",
        "title": f"E2E webhook 任务 {event_id[:12]}",
        "goal": goal,
        "event_id": event_id,
    }


class TestQueueScan:
    def test_webhook_dedup_same_event_id(
        self, make_user, run_to_completion
    ):
        """同一 event_id 重复投递: 第二次 deduped=True 且是同一个任务。"""
        editor, _info = make_user("role_editor")
        event_id = f"e2e-{uuid.uuid4().hex}"

        first = editor.post(
            "/api/tasks/hooks/it_ticket", json=_hook_payload("查询 VPN 使用说明", event_id)
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["task_id"], first_body
        assert first_body["deduped"] is False, first_body
        assert first_body["dedup_conflict"] is False, first_body

        second = editor.post(
            "/api/tasks/hooks/it_ticket", json=_hook_payload("查询 VPN 使用说明", event_id)
        )
        assert second.status_code == 200, second.text
        second_body = second.json()
        assert second_body["deduped"] is True, second_body
        assert second_body["task_id"] == first_body["task_id"], (
            f"重复投递生成了新任务 —— 跨任务去重失效: {first_body} vs {second_body}"
        )

    def test_webhook_payload_conflict_is_explicit(self, make_user):
        """同 event_id 不同载荷 = 上游谎言, 必须 dedup_conflict 显式报出。"""
        editor, _info = make_user("role_editor")
        event_id = f"e2e-{uuid.uuid4().hex}"

        first = editor.post(
            "/api/tasks/hooks/it_ticket", json=_hook_payload("查询 A 事项", event_id)
        )
        assert first.status_code == 200
        assert first.json()["task_id"], first.json()

        second = editor.post(
            "/api/tasks/hooks/it_ticket", json=_hook_payload("完全不同的 B 事项", event_id)
        )
        assert second.status_code == 200
        body = second.json()
        assert body["dedup_conflict"] is True, (
            f"载荷冲突未显式暴露 (静默跑旧意图): {body}"
        )

    def test_scan_drains_queue_to_terminal_and_releases(
        self, make_user, admin_client
    ):
        """webhook 入队 → scan 排空执行 → 任务终态 → 队列条目 release。"""
        editor, _info = make_user("role_editor")
        event_id = f"e2e-{uuid.uuid4().hex}"
        created = editor.post(
            "/api/tasks/hooks/it_ticket",
            json=_hook_payload("请查询: 密码连续输错被锁定如何解锁", event_id),
        )
        task_id = created.json()["task_id"]
        assert task_id, created.json()

        # 入队后应在队列里 (任务本体 PENDING)
        queue_before = admin_client.get("/api/tasks/queue").json()
        queued_ids = {row.get("task_id") for row in queue_before}
        assert task_id in queued_ids, f"webhook 后任务不在队列: {queue_before}"

        # 巡检一轮: 到期入队 + 排空执行
        scan = admin_client.post("/api/tasks/hooks/scan")
        assert scan.status_code == 200, scan.text

        # 任务必须到终态 (scan 是同步排空, 兜底轮询防异步实现变化)
        import time

        deadline = time.monotonic() + 420
        status = ""
        while time.monotonic() < deadline:
            status = admin_client.get(f"/api/tasks/{task_id}").json()["status"]
            if status in {"DONE", "FAILED", "CANCELLED"}:
                break
            time.sleep(1.0)
        assert status in {"DONE", "FAILED", "CANCELLED"}, (
            f"scan 后任务未到终态 (卡在 {status}) —— 无人值守完成断链"
        )

        # 终态必须 release dedup_key: 队列里不再有该任务的条目
        queue_after = admin_client.get("/api/tasks/queue").json()
        assert task_id not in {row.get("task_id") for row in queue_after}, (
            f"终态任务未从队列 release —— 周期任务第二轮会被永久去重: {queue_after}"
        )
