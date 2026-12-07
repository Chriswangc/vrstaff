"""
================================================================
守卫: 内核**换身份**时，SSE 必须下发 `employee` 事件（切片 4 · 4-9 新）
================================================================

⭐ 这条守卫补的是一个**真实的功能回退**
------------------------------------------------
切片 1 之前，后端在「员工受理」时**真的在下发** `employee` 事件
（`master:backend/app/api/chat.py:1206`，当时的注释写着
「员工受理就是角色，这里补发」）⇒ 前端的**受理人条**因此亮着。

切片 1 换成单 agent 内核后，这条事件**没有被补回来** ⇒ 前端那块 UI 变成
**永远不会亮起的死 UI**：用户看着一个「财务专员」在回答，却看不到是谁在答。
（内核其实知道：规约决策 6/7 的 `current_employee`。）

⇒ 4-9 把通告补回来：`tools` 节点把新身份写进 state 的 `current_employee`
⇒ SSE 层在状态事件里认出来 ⇒ 告知前端「现在是谁在答」。

⚠️ **判据落在效果层**：本守卫打的是**真的 SSE 字节流**（`_stream_response`
   产出的 `data: {...}` 行），不是「某个函数被调用了」——
   接线断了（函数在、事件没发）时，本守卫必须红。

判据：
  **R1** 内核把身份换成某个岗位 ⇒ 流里有一条 `employee` 事件，
       且 **display_name / title 来自包的名册**（不是硬编码）。
  **R2** 同一个身份**不重复通告**（否则每步都刷一遍）。
  **R3** 切回主管（`current_employee = ""`）⇒ 有一条 **空 id** 的 `employee` 事件
       （前端据此把受理人条清掉，而不是留着一个已经不受理的人）。
  **R4** 本轮**一开始**就是某个岗位在答（员工工作台入口带的 `employee_id`）
       ⇒ 第一条通告就是它（否则第一轮就不知道谁在答）。

⚠️ 这些用例必须能**变红**才算有效守卫
（探针：`backend/scripts/dev/probe_chat_employee_event_red.py`）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402

#: ⭐ 包里的真实岗位 id（名册由包派生 ⇒ 这里用**包里真的有的**那个）
EMPLOYEE_ID = "hr_assistant"
EMPLOYEE_NAME = "HR 助理"
EMPLOYEE_TITLE = "人事行政专员"


class _FakeGraph:
    """替身图：走 `astream` 的 updates 通道（`_iter_graph_events` 的回退路径）。

    ⚠️ **不能**用 `MagicMock`：它会自动生成任意属性 ⇒ `isinstance` 检查
    与 `astream` 的调用形状都会变得不可控（项目里已经踩过这个坑，见
    `chat.py::_get_graph_for_stream` 的注释）。
    """

    def __init__(self, updates: list[dict]) -> None:
        self._updates = updates

    async def astream(self, state, stream_mode=None):  # type: ignore[no-untyped-def]
        for update in self._updates:
            yield update


def _events(chunks: list[str]) -> list[dict]:
    """把 SSE 字节流解析成事件列表。"""
    out: list[dict] = []
    for chunk in chunks:
        if not isinstance(chunk, str):
            continue
        for line in chunk.splitlines():
            if not line.startswith("data: "):
                continue
            out.append(json.loads(line[len("data: ") :]))
    return out


def _employee_events(chunks: list[str]) -> list[dict]:
    return [e for e in _events(chunks) if e.get("type") == "employee"]


async def _run_stream(monkeypatch, updates: list[dict], **kwargs) -> list[str]:
    """跑一次真的 SSE 流（替身图），返回原始字节块。"""
    from app.api import chat

    async def _fake_get_graph():  # type: ignore[no-untyped-def]
        return _FakeGraph(updates)

    monkeypatch.setattr(chat, "_get_graph_for_stream", _fake_get_graph)
    chunks: list[str] = []
    async for chunk in chat._stream_response("谁在答？", "conv-employee-probe", **kwargs):
        chunks.append(chunk)
    return chunks


@pytest.mark.asyncio
class TestEmployeeAnnouncement:
    async def test_identity_switch_emits_employee_event(self, monkeypatch):
        """⭐ R1：内核换了身份 ⇒ 流里有一条 `employee` 事件，名字来自**包的名册**。"""
        chunks = await _run_stream(
            monkeypatch,
            [{"tools": {"current_employee": EMPLOYEE_ID}}],
        )
        employees = _employee_events(chunks)
        assert employees, (
            "内核换了身份，流里却没有 employee 事件 ⇒ 前端的受理人条永远不会亮"
            "（这正是切片 1 之后那个回退）"
        )
        assert employees[0]["employee_id"] == EMPLOYEE_ID
        # ⭐ 名字必须来自**包**（名册由包派生），不是硬编码
        assert employees[0]["display_name"] == EMPLOYEE_NAME, (
            f"display_name 应当来自包的名册（{EMPLOYEE_NAME}），实际 {employees[0]!r}"
        )
        assert employees[0]["title"] == EMPLOYEE_TITLE

    async def test_same_identity_is_announced_once(self, monkeypatch):
        """⭐ R2：同一个身份不重复通告（否则每一步都刷一遍）。"""
        chunks = await _run_stream(
            monkeypatch,
            [
                {"tools": {"current_employee": EMPLOYEE_ID}},
                {"tools": {"current_employee": EMPLOYEE_ID}},
            ],
        )
        assert len(_employee_events(chunks)) == 1, (
            "同一身份被通告了多次 ⇒ 前端会反复刷新受理人条"
        )

    async def test_switch_back_to_chief_clears_the_employee(self, monkeypatch):
        """⭐ R3：切回主管（空 id）⇒ 有一条**空 id**的 employee 事件。"""
        chunks = await _run_stream(
            monkeypatch,
            [
                {"tools": {"current_employee": EMPLOYEE_ID}},
                {"tools": {"current_employee": ""}},
            ],
        )
        employees = _employee_events(chunks)
        assert len(employees) == 2, f"应有两条通告（切过去 + 切回来），实际 {employees!r}"
        assert employees[1]["employee_id"] == "", (
            "切回主管必须发**空 id** 的 employee 事件 ⇒ 前端据此清掉受理人条"
        )

    async def test_request_started_with_an_employee_announces_immediately(
        self, monkeypatch
    ):
        """⭐ R4：本轮一开始就是某岗位在答（员工工作台入口）⇒ 立刻通告。"""
        chunks = await _run_stream(
            monkeypatch,
            [{"tools": {}}],  # 内核这一轮**没有**再切身份
            employee_id=EMPLOYEE_ID,
        )
        employees = _employee_events(chunks)
        assert employees, (
            "请求本来就带着 employee_id ⇒ 却没有任何通告 ⇒ 第一轮用户就不知道谁在答"
        )
        assert employees[0]["employee_id"] == EMPLOYEE_ID
        assert employees[0]["display_name"] == EMPLOYEE_NAME


# ============================================================
# R5–R7: 忙闲点（status）—— 只认办公室那套判据
# ============================================================


def _make_task(status: str, employee_id: str = EMPLOYEE_ID) -> str:
    from app.tasks import repo

    repo.ensure_schema()
    return repo.create_task(
        title="受理人条忙闲判据自检",
        employee_id=employee_id,
        source="webhook",
        status=status,
    )


@pytest.mark.asyncio
class TestEmployeeBusyStatus:
    async def test_no_running_task_means_no_status(self, monkeypatch, tmp_db_path):
        """⭐ R5：这个岗位**没有在跑**的活 ⇒ **不下发 status**（前端不画点，不猜）。"""
        chunks = await _run_stream(monkeypatch, [{"tools": {"current_employee": EMPLOYEE_ID}}])
        employees = _employee_events(chunks)
        assert employees
        assert "status" not in employees[0], (
            f"没有在跑的活却带了 status ⇒ 界面会画一个假的忙碌点: {employees[0]!r}"
        )

    async def test_running_task_means_busy(self, monkeypatch, tmp_db_path):
        """⭐ R6：他在**跑**一个活 ⇒ status = busy。"""
        _make_task("EXECUTING")
        chunks = await _run_stream(monkeypatch, [{"tools": {"current_employee": EMPLOYEE_ID}}])
        employees = _employee_events(chunks)
        assert employees
        assert employees[0].get("status") == "busy", employees[0]

    async def test_waiting_approval_is_not_busy(self, monkeypatch, tmp_db_path):
        """⭐⭐ R7：**等审批 ≠ 在忙**（办公室四态的纪律）。

        他只是被审批闸挡住了，其实什么都没在做 ⇒ 把他画成"在忙"就是
        「把等待演成日常」⇒ **不许**下发 busy。
        """
        _make_task("WAITING_APPROVAL")
        chunks = await _run_stream(monkeypatch, [{"tools": {"current_employee": EMPLOYEE_ID}}])
        employees = _employee_events(chunks)
        assert employees
        assert employees[0].get("status") != "busy", (
            f"等审批被算成在忙 ⇒ 界面在演日常: {employees[0]!r}"
        )

