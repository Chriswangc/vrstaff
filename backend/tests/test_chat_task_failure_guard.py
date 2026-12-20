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

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _make_task(status: str) -> str:
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo.create_task(
        title="对话路径失败落账守卫",
        employee_id="it_support",
        source="webhook",
        status=status,
    )


def _task_row(task_id: str) -> dict:
    from app.agent.tasks import repo

    row = repo.get_task(task_id) or {}
    return row


class TestChatTaskFailureRecorded:
    def test_executing_task_becomes_failed_with_result(self, tmp_db_path):
        from app.modules.chat.router import _fail_task_record
        from app.agent.tasks import queue as task_queue
        from app.agent.tasks.state_machine import TaskStatus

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
        from app.modules.chat.router import _fail_task_record

        task_id = _make_task("PENDING")
        _fail_task_record(task_id, "RuntimeError: 随便一个异常", actor="user-1")
        assert _task_row(task_id)["status"] == "PENDING"

    def test_done_task_is_untouched(self, tmp_db_path):
        from app.modules.chat.router import _fail_task_record

        task_id = _make_task("DONE")
        _fail_task_record(task_id, "RuntimeError: 随便一个异常", actor="user-1")
        assert _task_row(task_id)["status"] == "DONE"


class TestTaskChatAuthorization:
    """带 task_id 的对话必须在 HTTP 入口过校验 (2026-12-05 评审修复, P0)。

    此前 body.task_id 原样进图 —— 任务在不在、是谁的、调用者有没有 action:execute
    一概不查; state.status 仅凭「带了 task_id」就被断言成 EXECUTING:
      · 任何登录用户编一个 task_id, 就能让员工以任务身份跑 READ/WRITE 档工具
        (动作总线的状态闸读的正是这个断言值; 审批只拦 EXTERNAL/DESTRUCTIVE);
      · 带着别人的 task_id 发一轮失败的对话, 会把对方执行中的任务打成 FAILED;
      · 已终态的任务被洗成 EXECUTING, 总线的终态闸形同虚设。
    前 6 条直接打判据函数 _authorize_task_chat (读一次库的纯规则);
    后 4 条守**接线**: 入口真的调了它, 真实状态真的流到了 state ——
    只守纯函数不守接线, 等于守着一个入口不调的函数 (AGENTS.md 8-I §21)。
    """

    @staticmethod
    def _user(uid: str, *permissions: str):
        from app.api.deps import UserContext

        return UserContext(id=uid, username=uid, permissions=set(permissions))

    @staticmethod
    def _task(status: str, created_by: str = "") -> str:
        from app.agent.tasks import repo

        repo.ensure_schema()
        return repo.create_task(
            title="任务身份对话鉴权守卫", employee_id="it_support",
            source="webhook", status=status, created_by=created_by,
        )

    def test_phantom_task_is_rejected(self, tmp_db_path):
        """任务不存在 ⇒ 404 —— 有 action:execute 也不能拿幻影任务进图。"""
        from app.modules.chat.router import _authorize_task_chat
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            _authorize_task_chat(
                "task_does_not_exist", self._user("u1", "action:execute")
            )
        assert exc.value.status_code == 404

    def test_viewer_cannot_drive_someone_elses_task(self, tmp_db_path):
        """没有 action:execute、也不是创建者 ⇒ 404 —— 哪怕任务真实存在且正在执行。"""
        from app.modules.chat.router import _authorize_task_chat
        from fastapi import HTTPException

        task_id = self._task("EXECUTING", created_by="owner-1")
        with pytest.raises(HTTPException) as exc:
            _authorize_task_chat(task_id, self._user("viewer-1", "task:read"))
        assert exc.value.status_code == 404

    def test_creator_without_execute_permission_may_chat_with_own_task(self, tmp_db_path):
        """创建者即便没有 action:execute 也能对着**自己的**任务说话 (他发起的)。"""
        from app.modules.chat.router import _authorize_task_chat

        task_id = self._task("PENDING", created_by="owner-1")
        assert _authorize_task_chat(task_id, self._user("owner-1")) == "PENDING"

    def test_action_execute_permission_may_drive_foreign_task(self, tmp_db_path):
        """action:execute = 驱动任务的权限 (与 POST /tasks/{id}/run 同一口径)。"""
        from app.modules.chat.router import _authorize_task_chat

        task_id = self._task("EXECUTING", created_by="owner-1")
        user = self._user("op-1", "action:execute")
        assert _authorize_task_chat(task_id, user) == "EXECUTING"

    def test_real_status_is_returned_not_asserted_executing(self, tmp_db_path):
        """返回的是任务**在库里**的状态: 终态就是终态, 不被洗成 EXECUTING。"""
        from app.modules.chat.router import _authorize_task_chat

        user = self._user("op-1", "action:execute")
        done = self._task("DONE", created_by="owner-1")
        waiting = self._task("WAITING_APPROVAL", created_by="owner-1")
        assert _authorize_task_chat(done, user) == "DONE"
        assert _authorize_task_chat(waiting, user) == "WAITING_APPROVAL"

    def test_unrecognised_status_is_rejected_not_guessed(self, tmp_db_path):
        """脏状态 (旧库残留 / 人工改库) ⇒ 409 —— 认不出就拒绝, 绝不猜成执行中。"""
        from app.modules.chat.router import _authorize_task_chat
        from fastapi import HTTPException

        task_id = self._task("EXECUTING", created_by="owner-1")
        # ⭐ 切片 5.5: 库底座是 PostgreSQL ⇒ 直接改库走 PG 通道
        #   （SQLite 时代是裸 sqlite3.connect(库文件路径)）。
        from app.storage import dbx

        conn = dbx.connect()
        try:
            conn.execute("UPDATE tasks SET status = 'WEIRD' WHERE task_id = ?", (task_id,))
            conn.commit()
        finally:
            conn.close()
        with pytest.raises(HTTPException) as exc:
            _authorize_task_chat(task_id, self._user("op-1", "action:execute"))
        assert exc.value.status_code == 409

    # ---------- 接线: 入口 → 判据 → 流 ----------

    def _client(self, monkeypatch, user, stream_calls: list):
        """最小应用: 只挂 chat 路由, 固定当前用户, 把流换成记录参数的替身。"""
        from app.modules.chat import router as chat_api
        from app.api.deps import get_current_user
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        async def _fake_stream(message, conversation_id, history=None, **kwargs):
            stream_calls.append(
                {"message": message, "conversation_id": conversation_id, **kwargs}
            )
            yield ""

        monkeypatch.setattr(chat_api, "_stream_with_actions", _fake_stream)
        app = FastAPI()
        app.include_router(chat_api.router)
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app)

    def test_endpoint_rejects_before_streaming(self, tmp_db_path, monkeypatch):
        """⭐ 任务身份对话恢复（切片 3）⇒ 入口鉴权重新生效：**404**，流一次都不许被起。

        ⚠️ 切片 1~2 这条路径在**路由层**被停用闸门挡掉（恒 503 + 迁移标记）⇒
        入口鉴权根本不会被执行到。切片 3 起迁移期结束 ⇒ 闸门清单为空 ⇒
        鉴权**回到入口层**：带 task_id 但没权限 ⇒ 404（不是 401/403 ——
        任务不存在与无权访问**对外同形**，避免泄漏任务是否存在）。
        ⭐ 守的性质**没变**：被拒的请求**不许进流** —— 进了流动作就可能已经执行。
        """
        task_id = self._task("EXECUTING", created_by="owner-1")
        calls: list[dict] = []
        client = self._client(monkeypatch, self._user("viewer-1", "task:read"), calls)

        resp = client.post("/api/chat", json={"message": "帮我跑一下", "task_id": task_id})

        assert resp.status_code == 404, resp.text
        assert calls == [], "被拒的请求不许进流 —— 进了流动作就可能已经执行"

    def test_endpoint_never_streams_task_identity(self, tmp_db_path, monkeypatch):
        """⭐ 任务身份对话恢复（切片 3）⇒ 授权细则回到入口层，且**绝不进流**。

        以前这条守的是「有 action:execute 的人**可以**驱动别人的任务，
        且交给流的状态必须是任务在库里的真实值」。
        切片 3 起：这里守两件事 ——
          ① 无权者（连同幻影任务）⇒ **404**，流一次都不许起；
          ② 有权者 ⇒ 交给流的 `task_status` 必须是**任务在库里的真实值**
             （不是「凭带了 task_id 就断言成 EXECUTING」）。
        """
        task_id = self._task("EXECUTING", created_by="owner-1")
        calls: list[dict] = []
        client = self._client(monkeypatch, self._user("op-1", "action:execute"), calls)

        resp = client.post("/api/chat", json={"message": "总结一下", "task_id": task_id})

        assert resp.status_code == 200, resp.text
        assert calls, "有 action:execute 的人驱动别人的任务应当进流"
        assert calls[0]["task_status"] == "EXECUTING", (
            f"交给流的状态必须是任务在库里的真实值, 实际 {calls[0]['task_status']!r}"
        )

    def test_endpoint_without_task_carries_no_status(self, tmp_db_path, monkeypatch):
        """不带 task_id 的普通对话行为一字不变: task_id / status 都为空。"""
        calls: list[dict] = []
        client = self._client(monkeypatch, self._user("u1"), calls)

        resp = client.post("/api/chat", json={"message": "你好"})

        assert resp.status_code == 200, resp.text
        assert calls[0]["task_id"] == "" and calls[0]["task_status"] == ""

    def test_stream_state_uses_the_passed_status(self):
        """流的末段接线: create_initial_state 的 status 只能来自入参 task_status。

        ⚠️ 结构断言 (这一段在 async generator 里, 单测的替身流进不去):
        源码里不许再出现「凭 task_id 断言 EXECUTING」的写法。
        """
        import inspect

        from app.modules.chat import router as chat_api

        src = inspect.getsource(chat_api._stream_response)
        # 只看代码行: 注释里为了讲清「以前错在哪」会原样引用旧写法
        code = "\n".join(
            line for line in src.splitlines() if not line.strip().startswith("#")
        )
        assert "status=task_status" in code, "流必须把入口给的 task_status 原样交给 state"
        assert '"EXECUTING" if task_id' not in code, (
            "不许再凭「带了 task_id」把状态断言成 EXECUTING —— 那是客户端能操纵的值"
        )
