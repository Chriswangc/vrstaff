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
    # ⭐ 切片 3（2026-12-07）：迁移期结束（`DISABLED_PATHS` 为空）⇒
    #   事件入口与队列巡检**已恢复** ⇒ 摘掉切片 1 的 xfail marker
    #   （strict=False 会在功能回来时报 XPASS 提醒 ⇒ 现在已摘）。
    #   ⭐ 切片 4：停用闸门机制**已彻底摘除** ⇒ 端点一律先走鉴权；
    #   「闸门不许复活」由 `tests/test_migration_gate_retired_guard.py` 守。
]


#: 事件源名（只作去重命名空间 `hook:{source}:{event_id}`）—— S6 换域后不再叫 it_ticket。
HOOK_SOURCE = "equipment_ops"
#: 受理智能体（equipment_ops 包的主管；必须是包名册里注册过的 id，否则 400）。
TASK_AGENT = "ops_lead"


def _hook_payload(goal: str, event_id: str) -> dict:
    return {
        "employee_id": TASK_AGENT,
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
            f"/api/tasks/hooks/{HOOK_SOURCE}",
            json=_hook_payload("说明 EQ-0001 的日常巡检要点", event_id),
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["task_id"], first_body
        assert first_body["deduped"] is False, first_body
        assert first_body["dedup_conflict"] is False, first_body

        second = editor.post(
            f"/api/tasks/hooks/{HOOK_SOURCE}",
            json=_hook_payload("说明 EQ-0001 的日常巡检要点", event_id),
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
            f"/api/tasks/hooks/{HOOK_SOURCE}",
            json=_hook_payload("查询 EQ-0001 当前运行状态", event_id),
        )
        assert first.status_code == 200
        assert first.json()["task_id"], first.json()

        second = editor.post(
            f"/api/tasks/hooks/{HOOK_SOURCE}",
            json=_hook_payload("完全不同的 B 事项：EQ-0002 的历史报警统计", event_id),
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
            f"/api/tasks/hooks/{HOOK_SOURCE}",
            json=_hook_payload("请查询: EQ-0001 轴承温度过高应如何处置", event_id),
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
