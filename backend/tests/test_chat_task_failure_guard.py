"""守卫: 对话路径的图执行失败必须把任务落账成 FAILED (与 runner 同款)。

================================================================
背景 (2026-10-25, 审计实测)
================================================================
    POST /api/chat 带 task_id 时, state.status="EXECUTING" 进图。
    图内异常(最典型: 员工工具循环超 MAX_TOOL_STEPS=8 抛 RuntimeError)
    此前在 _stream_response 的 except 里只发一条 error SSE ——
    runner 路径(runner._run_one)会 CAS EXECUTING→FAILED + set_result
    + release, 对话路径却什么都不做 ⇒ 任务在 DB 里永远停在 EXECUTING,
    界面上是一个不会再动的"执行中", 与"失败"在数据上无法区分。

    修法: chat._fail_task_record —— 同款 CAS。⚠️ CAS(EXECUTING→FAILED)
    对非 EXECUTING 的任务是 no-op: 对着排队中/已完成的任务闲聊失败,
    不会误伤它的状态 (第二条用例守这个边界)。
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _make_task(status: str) -> str:
    from app.tasks import repo

    repo.ensure_schema()
    return repo.create_task(
        title="对话路径失败落账守卫",
        employee_id="it_support",
        source="webhook",
        status=status,
    )


def _task_row(task_id: str) -> dict:
    from app.tasks import repo

    row = repo.get_task(task_id) or {}
    return row


class TestChatTaskFailureRecorded:
    def test_executing_task_becomes_failed_with_result(self, tmp_db_path):
        from app.api.chat import _fail_task_record
        from app.tasks import queue as task_queue
        from app.tasks.state_machine import TaskStatus

        task_id = _make_task("EXECUTING")
        task_queue.enqueue(
            title="对话路径失败落账守卫", employee_id="it_support",
            source="webhook", dedup_key=f"guard:{task_id}",
        )

        _fail_task_record(task_id, "RuntimeError: 工具循环超限", actor="user-1")

        row = _task_row(task_id)
        assert row["status"] == TaskStatus.FAILED.value, (
            "任务失败后必须落账 FAILED; 若仍是 EXECUTING, 对话路径的失败落账回归了"
        )
        result = json.loads(row.get("result_json") or "{}")
        assert "RuntimeError" in result.get("error", "")
        # 队列生命周期同步关闭 (release)
        queued = [r for r in task_queue.list_queued() if r["task_id"] == task_id]
        assert queued == [], "队列条目必须随失败一起 release, 否则认领视图永远看到它"

    def test_non_executing_task_is_untouched(self, tmp_db_path):
        """对着排队中的任务闲聊失败 → CAS no-op, 任务状态不被误伤。"""
        from app.api.chat import _fail_task_record

        task_id = _make_task("PENDING")
        _fail_task_record(task_id, "RuntimeError: 随便一个异常", actor="user-1")
        assert _task_row(task_id)["status"] == "PENDING"

    def test_done_task_is_untouched(self, tmp_db_path):
        from app.api.chat import _fail_task_record

        task_id = _make_task("DONE")
        _fail_task_record(task_id, "RuntimeError: 随便一个异常", actor="user-1")
        assert _task_row(task_id)["status"] == "DONE"
