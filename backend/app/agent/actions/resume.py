"""
================================================================
模块名: app/agent/actions/resume.py
作用: 审批恢复驱动 —— 审批定案后, 把任务从"等人批"推进回执行与验收
级别: 数字员工重构 · 实施验证补全(计划 §2.2 审批语义 / §4 恢复语义)
对应 SPEC: 重构计划 §2.3 失败语义 / §5.2 P0 主线(审批后恢复执行)
对应测试: tests/actions/test_resume.py

设计思路:
  1. 为什么需要独立驱动器?
     → ActionBus 的重放恢复是**被动**的: 只有同一个幂等键的动作再次被
       调用时才会读审批状态并执行。没有任何东西保证"有人会再调一次" ——
       结果是 render_outcome 对模型承诺"等人工批准后自动继续", 而现实中
       审批批完什么都不会发生。本模块让承诺成立: 批准端点定案后主动
       重放已批动作、落账被拒动作、收敛任务状态。
  2. 为什么重放要走 bus.invoke 而不是直接调执行器?
     → 总线持有全部闸门与审计(claim 仲裁 / 终态守卫 / 审批人回写 /
       动作行状态迁移)。绕过它重放等于在"唯一收口点"之外又开了一条
       执行路径 —— 那正是 bypass 守卫要防的事。
  3. 为什么拒绝也要驱动(而不只是批准)?
     → 拒绝后动作行停在 PENDING_APPROVAL 的话, 账本永远不闭合:
       G3(已批准的动作必须落 EXECUTED/FAILED)与"已完成/未完成两段交付"
       都对不上。被拒 → 动作行落 REJECTED; 任务在 WAITING_APPROVAL 且
       没有其他待审动作 → CANCELLED(转移表允许, 计划 §2.3 的语义)。

LangChain/LangGraph 抽象映射:
  - 与 LangGraph 无耦合: 恢复不 resume 图(WAITING_APPROVAL 是纯数据态),
    靠 ActionBus + repo 状态机推进, 见计划 §4
  - 执行器经 mcp_client.make_server_executor 按 server_id 重建 —— 与
    工具包装共用同一工厂, 不复制执行语义

运行方式:
  python -m app.agent.actions.resume   (自检: 批准恢复 / 拒绝落账 / 终态守卫)
================================================================
"""

from __future__ import annotations

import json
import logging

from app.agent.actions.bus import ActionBus, ActionRequest
from app.agent.tasks import repo
from app.agent.tasks.state_machine import TERMINAL_STATES

logger = logging.getLogger(__name__)


def _server_executor(server_id: str):
    """按动作行上的 server_id 重建执行器。**惰性解析**: 查不到在调用时抛,
    让 ActionBus 把它记成 FAILED(带清晰 error), 而不是在恢复入口崩。

    ⭐ 配置来自**包**（规约决策 49/65/80：server 的归属随包走，
    不再有数据库副本）⇒ 与拓展页显示的是**同一份**。
    """

    def _exec(tool_name: str, args: dict) -> str:
        from app.packs.runtime import get_active_pack
        from app.agent.tools.toolbinding import server_binding
        from app.agent.tools.mcp_client import make_server_executor

        binding = server_binding(get_active_pack(), server_id) if server_id else None
        if binding is None or binding.error:
            raise RuntimeError(
                f"扩展源 {server_id or '(空)'} 不存在或不可用, 动作无法执行"
            )
        return make_server_executor(binding.config)(tool_name, args)

    return _exec


def _replay(bus_cache: dict, row: dict, requested_by: str, approved_by: str | None) -> str:
    """用动作行自身的数据重放(幂等键必然命中原行, 走审批恢复分支)。"""
    server_id = row.get("server_id") or ""
    if server_id not in bus_cache:
        bus_cache[server_id] = ActionBus(executor=_server_executor(server_id))
    try:
        args = json.loads(row.get("args_json") or "{}")
    except (TypeError, ValueError):
        args = {}
    out = bus_cache[server_id].invoke(
        ActionRequest(
            task_id=row.get("task_id") or "",
            tool_name=row.get("tool_name") or "",
            args=args,
            step_index=int(row.get("step_index") or 0),
            server_id=server_id,
            declared_risk=row.get("risk_level"),
            requested_by=requested_by,
            approved_by=approved_by,
        )
    )
    return out.status


def resume_after_decision(task_id: str, *, actor: str = "approver") -> dict:
    """审批定案后的恢复入口: 批准 → 重放 + 重入当前步骤; 拒绝 → 落账 + 取消。

    由 POST /api/approvals/{id} 在 decide_approval 成功后调用; 也供定时
    巡检对"已批但没跑"的遗留动作做兜底。幂等: 重放命中总线幂等键, 重复
    调用不会重复执行任何动作。

    ⭐ 决策 36 的口径（切片 3）：
      · **批准** ⇒ 动作重放（经 ActionBus，副作用只发生一次）+
        **重入当前步骤**（全新上下文；已批动作的结果从动作账本读）。
        重入由 `app/agent/tasks/harness_run.reenter_after_approval` 驱动。
      · **拒绝** ⇒ 动作落 REJECTED；没有别的待审动作 ⇒ 任务 **CANCELLED**
        （拒绝是"这条路被封了"，FAILED 是"努力过没成"，审计上必须可区分）。
    """
    task = repo.get_task(task_id)
    if task is None:
        return {"resumed": [], "settled": [], "final": {"task_id": task_id, "skipped": "no_task"}}
    # ⭐ S4 · C4 (SPEC): 终态清单以 state_machine.TERMINAL_STATES 为唯一真相源 ——
    #   此前这里硬编码元组, 状态机加终态时这边必然漏(两份真相迟早漂)。
    if (task.get("status") or "") in TERMINAL_STATES:
        return {
            "resumed": [],
            "settled": [],
            "final": {"task_id": task_id, "skipped": "already_terminal"},
        }

    resumed: list[dict] = []
    settled: list[dict] = []
    bus_cache: dict[str, ActionBus] = {}

    # ⭐ A1: 一次审批恢复（含领域闸重查 + 执行后复核）冻结同一契约版本。
    from app.ontology import loader

    with loader.frozen_bundle():
        for row in repo.list_actions(task_id):
            if (row.get("status") or "") != "PENDING_APPROVAL":
                continue
            approval = repo.find_pending_approval_by_action(row["id"])
            if approval is None:
                # 动作在等人批却没有审批单 —— 总线的自动建单若失效过, 这里兜底:
                # 不批也不跑, 落 REJECTED 留审计, 宁可停也不要无审批地执行。
                repo.finish_action(row["id"], "REJECTED", error="找不到审批单, 按未获批处理")
                settled.append({"action_id": row["id"], "status": "REJECTED"})
                continue
            st = approval.get("status")
            if st == repo.APPROVAL_APPROVED:
                new_status = _replay(
                    bus_cache,
                    row,
                    requested_by=approval.get("requested_by") or "",
                    approved_by=approval.get("decided_by"),
                )
                resumed.append({"action_id": row["id"], "status": new_status})
            elif st == repo.APPROVAL_REJECTED:
                repo.finish_action(
                    row["id"],
                    "REJECTED",
                    error=approval.get("decision_note") or "审批被拒",
                )
                settled.append({"action_id": row["id"], "status": "REJECTED"})
            # pending / expired: 仍在等人批, 不动

    # 有被拒动作且没有别的在等 → 任务 CANCELLED(WAITING_APPROVAL→CANCELLED
    # 是转移表里的合法迁移)。
    if settled and not _still_pending(task_id):
        cancelled = _cancel_on_rejection(task_id, actor=actor)
        if cancelled is not None:
            return {"resumed": resumed, "settled": settled, "final": cancelled}

    # ⭐ 批准 ⇒ **重入当前步骤**（决策 36）—— 不是"直接判完成"。
    from app.agent.tasks.harness_run import reenter_after_approval

    final = reenter_after_approval(task_id, actor=actor)
    return {"resumed": resumed, "settled": settled, "final": final}


def _still_pending(task_id: str) -> bool:
    return any(
        (a.get("status") or "") == "PENDING_APPROVAL" for a in repo.list_actions(task_id)
    )


def _cancel_on_rejection(task_id: str, *, actor: str) -> dict | None:
    """被拒且没有别的在等 ⇒ 任务 CANCELLED（决策 36）。

    ⭐⭐ **分叉口径只有一个真相源**：`app/agent/tasks/harness.py::approval_transition`
    （纯函数）说了算 —— 这里**不许**再自己写一份「拒绝 ⇒ cancel」的判断。
    为什么要钉死：切片 4 · 4-2 摘掉死代码时发现，这里曾经与
    `app/agent/tasks/harness_run.py::cancel_after_rejection` **各写一份**拒绝分支
    ⇒ 改了一处、另一处不动 ⇒ 两套口径悄悄分叉。
    ⇒ 现在活路径只有这一条，且它**必须**问那个纯函数。
    """
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks.harness import APPROVAL_CANCEL, approval_transition
    from app.agent.tasks.state_machine import TaskStatus

    branch, reason = approval_transition("rejected")
    if branch != APPROVAL_CANCEL:
        # 纯函数改了口径（不再是 cancel）⇒ 这里不许自作主张 ⇒ 返回 None 让人来查。
        return None

    status = (repo.get_task(task_id) or {}).get("status") or ""
    if status != TaskStatus.WAITING_APPROVAL.value:
        return None
    if not repo.compare_and_set_status(
        task_id,
        from_status=TaskStatus.WAITING_APPROVAL.value,
        to_status=TaskStatus.CANCELLED.value,
        actor=actor,
        reason=reason,
    ):
        return None
    repo.set_result(task_id, {"verdict": reason}, finished=True)
    task_queue.release(task_id, outcome="cancelled")
    return {"task_id": task_id, "status": TaskStatus.CANCELLED.value}


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    # ⭐ 2026-12-08（切片 4 · 4-7）：这里原先是
    #   `TemporaryDirectory(..., ignore_cleanup_errors=True)` —— 因为当时
    #   **根因未定位**（临时库删不掉 ⇒ 自检在报结论之前就崩 ⇒ 死剧本）。
    #   ⇒ 根因已定位并修掉（`app/modules/conversation/router.py::_ConnMgr.ensure_db`
    #   的**提前 return 路径不关连接** ⇒ 每次 `get_db()` 漏一个连接
    #   ⇒ 文件被锁）⇒ 这里恢复**真口径**：清理失败就该红，不该被吞掉。
    with tempfile.TemporaryDirectory(prefix="vrstaff_resume_") as tmp:
        with repo.using_db(str(Path(tmp) / "resume.db")):
            repo.ensure_schema()
            # 打桩执行器解析: 自检环境没有真实的包 / MCP 传输,
            # 不打桩的话 _server_executor 会因"server 不存在"把动作记 FAILED
            # —— 那是打桩缺失, 不是被测逻辑的信号。
            # ⭐ 切片 2: server 配置来自**包**（不再是 extensions 表）
            #   ⇒ 打桩点也搬到 `app.agent.tools.toolbinding.server_binding`。
            import app.agent.tools.toolbinding as binding_mod
            import app.agent.tools.mcp_client as mcp_mod
            from app.agent.tasks import state_machine as sm

            def _stub_mcp_executor(t: str, a: dict) -> str:
                # (曾写成 `seen.append(...) or "TKT-1"` 的单行 lambda ——
                #  append 返回 None, mypy [func-returns-value] 报正当)
                seen.append(f"resume:{t}")
                return "TKT-1"

            binding_mod.server_binding = lambda pack, server_id: type(
                "Binding", (), {"server_id": server_id, "config": {}, "error": ""}
            )()
            mcp_mod.make_server_executor = lambda config: _stub_mcp_executor

            tid = repo.create_task(
                title="t", employee_id="emp_selfcheck", source="manual", created_by="u1"
            )
            # ⭐ 夹具的计划：**一步，且已经通过**。
            #   为什么要有它（切片 4 · 4-7 修的过期期望）：
            #     切片 3 之后 `harness_run._finalize` 有「**计划没全通过不许判 DONE**」
            #     这条承重闸 ⇒ 自检原来建的任务**没有计划** ⇒ 批准后重入时
            #     必然落到 FAILED ⇒ 自检**永远红**（= 过期剧本，不是产品缺陷）。
            #   ⇒ 现在给一个「步骤已通过」的计划 ⇒ 重入时 `next_step` 返回 None
            #     ⇒ 直接进 VERIFYING ⇒ 按契约收敛到 **DONE** ✔
            #     （自检要验的是「批准 ⇒ 动作重放 + 任务收敛」，不是「工作者怎么跑」）。
            repo.set_plan(
                tid,
                {
                    "steps": [
                        {
                            "index": 1,
                            "title": "自检步",
                            "acceptance": "动作已执行",
                            "status": "passed",
                            "summary": "自检夹具：这一步视为已完成",
                        }
                    ]
                },
            )
            repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
            repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
            repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")

            from app.agent.actions.bus import ActionBus, ActionRequest
            from app.agent.validation.action_gate import GateDecision

            # ⚠️ C1 之后审批恢复会**无条件重查领域校验闸**；自检环境没有激活包 /
            #   契约动作声明（工具是通用 `notify`）⇒ 真实闸会返回
            #   `domain:missing_action` 拒绝，而本自检要验的是「批准 ⇒ 重放 + 收敛」。
            #   ⇒ 显式注入测试闸放行（与 tests/actions/test_resume.py 同一做法）。
            ActionBus._domain_gate = lambda self, action_id, args: GateDecision(  # type: ignore[method-assign]
                allowed=True, action_id=str(action_id or "")
            )

            seen: list[str] = []

            def _stub_bus_executor(t: str, a: dict) -> str:
                seen.append(t)
                return "ok-1"

            bus = ActionBus(executor=_stub_bus_executor)
            out = bus.invoke(
                ActionRequest(
                    task_id=tid,
                    tool_name="notify",
                    args={"to": "team_selfcheck"},
                    server_id="ext_x",
                    declared_risk="EXTERNAL",
                    requested_by="u1",
                    task_status="EXECUTING",
                )
            )
            if not out.needs_approval:
                problems.append("EXTERNAL 动作没有进入待审批")
            _t = repo.get_task(tid)
            assert _t is not None, "自检任务必然存在"
            if _t["status"] != "WAITING_APPROVAL":
                problems.append("任务没有被总线挂起为 WAITING_APPROVAL")

            assert out.action_id is not None, "已落账动作必有 id"
            _pa = repo.find_pending_approval_by_action(out.action_id)
            assert _pa is not None, "EXTERNAL 动作必有待审批单"
            approval_id = _pa["id"]
            decision = repo.decide_approval(approval_id, decided_by="boss", approve=True)
            if decision["status"] != repo.APPROVAL_APPROVED:
                problems.append(f"审批没有落 approved: {decision['status']}")

            result = resume_after_decision(tid)
            # ⚠️ 这里的期望是**现行契约**（切片 4 · 4-7 已按契约重写夹具）：
            #   批准 ⇒ 动作重放（EXECUTED）+ 任务收敛到 DONE
            #   （夹具的计划是「一步已通过」⇒ 按「计划没全通过不许判 DONE」这条闸，
            #     DONE 是**唯一**正确的终态 ⇒ 判据不是放宽，是对准）。
            if result["final"].get("status") != "DONE":
                problems.append(f"批准恢复后任务应 DONE, 实际 {result}")
            if not seen:
                problems.append("批准后动作没有真正执行")
            action_row = repo.get_action(out.action_id)
            assert action_row is not None, "已执行动作必有行"
            if action_row["status"] != "EXECUTED" or action_row["approved_by"] != "boss":
                problems.append(
                    f"动作行状态/审批人不对: {action_row['status']}/{action_row['approved_by']}"
                )
            _t2 = repo.get_task(tid)
            assert _t2 is not None, "自检任务必然存在"
            if sm.TaskStatus.DONE.value != _t2["status"]:
                problems.append("任务状态与预期不符")
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: 批准挂起 / 恢复执行 / 审批人回写 / 收敛 DONE 全部通过")
