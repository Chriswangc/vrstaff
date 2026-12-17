"""
================================================================
守卫: 任务/审批动作族 —— 落点、口径与「不可改判」
                        (2026-11-01, 批次 8-X)
================================================================

这一族守三件**审计语义**上的事:

  G1 审批的「不可改判」必须由**数据库**仲裁, 不是由注释承诺。
     旧写法是「读 → 判断 → 写」三步, 每步各开一条连接, 而那条 UPDATE
     **没有 status 条件** ⇒ 并发的两个决定(批准 vs 拒绝)都能通过判断,
     后写者覆盖先写者。
     ⇒ 后果不是"多弹一次提示", 而是**审批闸的审计语义整个反了**:
       审批行写着「已拒绝」, 而动作账本里那一行已经被执行成 EXECUTED。

  G2 过期清扫只报**真的**被置成 expired 的行。
     上游(runner)照着这份清单去把任务收敛成 CANCELLED
     ⇒ 报错的行 = 取消一个正在跑的任务。

  G3 终态集只有**一份**真相源(state_machine.TERMINAL_STATES)。
     同一文件的另一个函数早就写着"终态集不在这里另写一份",
     而这个函数偏偏又抄了一份 ⇒ 状态机新增一个终态时,
     它会把它当成"进行中", 而名册/办公室(走真源)判成 idle。

另外两条是接口层的诚实性:

  G4 不存在的任务 ⇒ **404**, 不是 200 + []。
     "这个任务不存在" 与 "这个任务还没有任何动作" 是两件事,
     200 + [] 会让前端把前者演成后者。

  G5 同一任务**并发**跑第二次 ⇒ skipped="任务正在运行中"(不进图)。
     EXECUTING 的重入是给"进程重启后恢复"留的口子, 但并发第二次也会
     命中同一条路径 ⇒ 两次 graph.ainvoke 写同一个 thread_id 的 checkpoint。

⭐ 竞态怎么造:
  · G1 用**旧快照**注入(第一次读返回 pending 的过期副本)⇒ 完全确定;
  · G2 把"别人抢先批了"这件事放进 CAS 的调用点(包装器)⇒ 完全确定;
  · G5 用 asyncio.Event 让第一次执行**卡在图里**, 第二次同步跑 ⇒ 完全确定。
  ⇒ 不用计时器, 不靠概率。
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

BACKEND_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo_env(tmp_db_path):
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo


def _mk_task(repo, **over):
    kw = {
        "title": "报销差旅",
        "goal": "提交 8 月差旅报销",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


# ============================================================
# G1: 审批定案必须由数据库仲裁
# ============================================================


class TestDecideIsAtomic:
    def test_已定案的审批单不得被后到的决定改写(self, repo_env):
        """G1: 读到的快照过期时, CAS 必须挡住改写。"""
        repo = repo_env
        tid = _mk_task(repo)
        aid = repo.create_approval(tid, 1, requested_by="u1")

        repo.decide_approval(aid, decided_by="admin_a", approve=True)
        assert repo.get_approval(aid)["status"] == "approved"

        # ⭐ 制造竞态: 第一次读拿到的是**旧快照**(pending),
        #   而库里那一行其实已经是 approved。
        real_get = repo.get_approval
        stale = dict(real_get(aid))
        stale["status"] = "pending"
        calls = {"n": 0}

        def fake_get(approval_id):
            calls["n"] += 1
            return dict(stale) if calls["n"] == 1 else real_get(approval_id)

        repo.get_approval = fake_get
        try:
            repo.decide_approval(aid, decided_by="admin_b", approve=False)
        finally:
            repo.get_approval = real_get

        final = repo.get_approval(aid)
        # ⚠️ 写法纪律: 消息**不许**裹在条件外面的括号里 ——
        #   `assert (cond, "msg")` 断言的是**元组**(恒真) ⇒ 空断言, 永不红。
        assert final["status"] == "approved", (
            f"已定案的审批单被后到的决定改写成 {final['status']!r} ⇒ 审计语义整个反了"
        )
        assert final["decided_by"] == "admin_a", "决定人也被覆盖了"

    def test_并发批准只有一次能落库(self, repo_env):
        """G1: 两次 CAS 只有一次成功 ⇒ decided_by 不会被后写者覆盖。"""
        repo = repo_env
        tid = _mk_task(repo)
        aid = repo.create_approval(tid, 1, requested_by="u1")

        first = repo._cas_approval_status(
            aid,
            from_status=repo.APPROVAL_PENDING,
            to_status=repo.APPROVAL_APPROVED,
            decided_by="admin_a",
        )
        second = repo._cas_approval_status(
            aid,
            from_status=repo.APPROVAL_PENDING,
            to_status=repo.APPROVAL_REJECTED,
            decided_by="admin_b",
        )

        assert first is True, "第一次 CAS 应当成功"
        assert second is False, "已定案的行第二次 CAS 仍然成功 ⇒ 改判没有被挡住"
        assert repo.get_approval(aid)["decided_by"] == "admin_a"


# ============================================================
# G2: 过期清扫只报真的过期的行
# ============================================================


class TestSweepIsHonest:
    def test_被人抢先批了的行不得报成过期(self, repo_env, monkeypatch):
        """G2: 清扫读到快照之后有人抢先批了 ⇒ 不得进清单。

        为什么要紧: 上游照着这份清单把任务收敛成 CANCELLED
        ⇒ 报错一行 = 取消一个**正在跑**的任务。
        """
        repo = repo_env
        tid = _mk_task(repo)
        aid = repo.create_approval(tid, 1, requested_by="u1")
        repo.set_approval_expiry(aid, "2020-01-01T00:00:00+00:00")

        real_cas = repo._cas_approval_status

        def racing_cas(approval_id, *, from_status, to_status, **kw):
            if to_status == repo.APPROVAL_EXPIRED:
                # 模拟"清扫读到快照之后, 有人抢先批了"
                real_cas(
                    approval_id,
                    from_status=from_status,
                    to_status=repo.APPROVAL_APPROVED,
                    decided_by="admin_a",
                )
            return real_cas(approval_id, from_status=from_status, to_status=to_status, **kw)

        monkeypatch.setattr(repo, "_cas_approval_status", racing_cas)

        expired = repo.sweep_expired_approvals()
        assert expired == [], f"被抢先批了的行被报成过期: {expired}"
        assert repo.get_approval(aid)["status"] == "approved"


# ============================================================
# G3: 终态集只有一份真相源
# ============================================================


class TestTerminalStatesSingleSource:
    def test_count_active_tasks_不得硬编码终态名单(self):
        """G3: 终态集必须来自 state_machine.TERMINAL_STATES。

        ⭐ 为什么用 **AST** 而不是裸文本扫:
          否定式源码判据必须**先剥注释** —— 而"函数体里出现 DONE 这个词"
          与"函数体里**硬编码**了终态名单"是两件事:
          本函数自己的注释就写着"原来这里硬编码 ("DONE", ...)"。
          ⇒ 用裸文本扫 ⇒ 注释把自己判成违规(实测踩到)。
          ⇒ AST 的字符串常量**不含注释** ⇒ 判据落在事实上。
        """
        import ast

        src = (BACKEND_ROOT / "app" / "agent" / "tasks" / "repo.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == "count_active_tasks"
        )

        literals = {
            n.value
            for n in ast.walk(fn)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        }
        hardcoded = literals & {"DONE", "FAILED", "CANCELLED"}
        assert not hardcoded, (
            f"count_active_tasks 里写死了终态名 {sorted(hardcoded)} ⇒ 同一份规则有两个真相源"
        )

        referenced = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        referenced |= {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
        assert "TERMINAL_STATES" in referenced, (
            "count_active_tasks 没有从 state_machine.TERMINAL_STATES 取终态集 "
            "⇒ 状态机新增终态时它会把它当成「进行中」"
        )


# ============================================================
# G4: 不存在的任务 ⇒ 404
# ============================================================


class TestPendingSetExcludesExpired:
    """G6: 「待批」这个集合**必须排除已过期的单**。

    为什么要紧:
      过期单在库里还是 pending —— 过期清扫只由巡检触发, 而调度器默认关
      ⇒ 没人扫就永远是 pending ⇒ 「待我审批 N」把**谁都批不了**的单算进去,
      用户点它只会拿到「该审批单已过期」⇒ 待办数与可批数长期不等,
      而那个数是**后端**算的, 前端无从察觉。

    ⚠️ 只对 pending 口径生效: 已定案的行哪怕 expires_at 早就过了,
      它也**已经定案**, 必须照常出现在历史里(否则审计记录会凭空消失)。
    """

    def test_待批集合不含已过期的单(self, repo_env):
        repo = repo_env
        tid = _mk_task(repo)
        aid = repo.create_approval(tid, 1, requested_by="u1")
        repo.set_approval_expiry(aid, "2020-01-01T00:00:00+00:00")

        rows = repo.list_approvals(status=repo.APPROVAL_PENDING)
        assert all(r["id"] != aid for r in rows), "已过期的单还挂在待批列表里"
        assert (
            repo.count_approvals(status=repo.APPROVAL_PENDING) == 0
        ), "已过期的单还被算进「待我审批 N」"

        # ⭐ 顺便把另一件事实钉住: **过期单批不了** ——
        #   decide_approval 看到 expires_at 已过 ⇒ 直接把它置 expired 并原样返回。
        #   (⇒ 「过期」不是"待批", 也不是"可批" ⇒ 它哪儿都不是。)
        repo.decide_approval(aid, decided_by="admin_a", approve=True)
        assert repo.get_approval(aid)["status"] == "expired"

    def test_已定案的行即便过期也仍在历史里(self, repo_env):
        repo = repo_env
        tid = _mk_task(repo)
        aid = repo.create_approval(tid, 1, requested_by="u1")
        # ⚠️ 顺序很重要: **先定案**, 再让时间过去。
        #   反过来(先过期再批准)那条单根本批不了 —— decide_approval 见到
        #   过期就把它置 expired ⇒ 「已批准且过期」这个状态**不存在**。
        repo.decide_approval(aid, decided_by="admin_a", approve=True)
        repo.set_approval_expiry(aid, "2020-01-01T00:00:00+00:00")

        rows = repo.list_approvals(status=repo.APPROVAL_APPROVED)
        assert any(r["id"] == aid for r in rows), "已定案的行从历史里消失了 ⇒ 审计记录凭空不见"

# ============================================================
# G4: 动作/事件端点对不存在的任务返 404
# ============================================================
#
# ⚠️⚠️ 切片 1: 动作/事件端点(`/api/tasks/{id}/actions` / `events`)已被
#    **停用闸门**关掉（恒 503 + 迁移标记）⇒ 这一节的 HTTP 用例随被停用的
#    功能一起下线，切片 3 恢复端点时随新实现重写。
#
#    ⇒ 本文件其余各节（审批"不可改判"由 DB CAS 仲裁 / 终态名单单一真相源 /
#      待批集合排除过期 / 并发跑只进一次图）守的是**数据层与运行器层**的
#      语义，与被停用的 HTTP 端点无关 ⇒ **原样保留**。


# ============================================================
# G5: 同一任务并发跑第二次 ⇒ 跳过
# ============================================================


class TestConcurrentRunIsSkipped:
    def test_并发跑同一个任务只进一次(self, repo_env, monkeypatch):
        """G5: 并发第二次必须**跳过**，不许两路同时写同一份计划。

        ⭐ 切片 3：并发护栏从旧的 `runner.execute_task` 迁到
          `harness_run.run_task`（**同步**实现 ⇒ 并发靠**线程**制造，
          不用 asyncio —— 在同步函数里 asyncio.run 会直接抛）。
        """
        import threading

        import app.agent.tasks.harness_run as harness_run

        repo = repo_env
        tid = _mk_task(repo)

        started = threading.Event()
        release = threading.Event()
        bodies: list[str] = []

        def _fake_body(task_id: str, *, actor: str = "system") -> dict:
            bodies.append(task_id)
            # ⭐⭐⭐ 只有**第一次**进体才卡住等 release。
            #   理由: 这条守卫的失败模式必须是「**红**」，不是「挂死」。
            #   ⇒ 第二次**立即返回** ⇒ 护栏被摘掉时它照样进体，
            #     但**快速**返回 ⇒ 下面的断言当场失败 ⇒ 红。
            if len(bodies) == 1:
                started.set()
                release.wait(timeout=30)
            return {"task_id": task_id, "status": "DONE"}

        monkeypatch.setattr(harness_run, "_run_task_body", _fake_body)

        first_result: dict = {}

        def _first():
            first_result.update(harness_run.run_task(tid))

        worker = threading.Thread(target=_first, daemon=True)
        worker.start()
        assert started.wait(timeout=30), "第一次执行没进体（前置不满足）"

        try:
            second = harness_run.run_task(tid)
        finally:
            release.set()
        worker.join(timeout=30)

        assert second.get("skipped") == "任务正在运行中", (
            f"并发第二次没有跳过, 而是进了执行体: {second}"
        )
        assert len(bodies) == 1, f"同一个任务进了 {len(bodies)} 次执行体 ⇒ 并发写同一份计划"
        assert first_result.get("status") == "DONE", first_result
