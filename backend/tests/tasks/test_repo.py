"""
================================================================
测试: 任务域四表 + repo
================================================================
Slice 3 of the "企业智能员工" refactor。

在 LangGraph 的世界里, 任务不是"对话的第 N 轮"。对话随时可以被关掉、
可以被重开, 而任务是**有状态、有验收标准、要走审批、要在无人值守时
继续往下走**的东西。所以它必须是一等公民, 落在库里。

本 slice 交付:
  - ensure_schema(): 四张表 + 索引 (幂等)
  - tasks: create / get / list
  - task_events: append-only 的状态迁移审计
  - compare_and_set_status(): 乐观并发迁移原语 (Slice 4 状态机建在它上面)
  - insert_action(): 带 UNIQUE 幂等键的动作落库 (Slice 5 幂等重放建在它上面)

本文件守的不变量:

  T1  状态迁移用**乐观并发**: UPDATE ... WHERE status=? , 影响行数为 0
      就必须判失败。不能让两个 worker 同时把一个任务推进两步 ——
      少了这一条, 审批与执行会互相踩, 而状态看起来仍然"正常"。
  T2  每次成功的迁移必须**恰好**写一行 task_events。事件表是审计与
      调试的唯一真相; 迁移成功却没留下痕迹 = 无法复盘。
  T3  task_events 是 append-only: 同样的 (from,to,actor,reason) 再来一次
      必须是**新的一行**, 不是覆盖旧行。
  T4  task_actions.idempotency_key 必须 UNIQUE —— 这是"重放不重复执行"
      的**唯一**保证来源, 没有它, 审批后重试会真的再执行一遍。
  T5  ensure_schema 幂等: 重复调用不得抛, 也不得把已有数据清掉。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _repo(tmp_db_path):
    """取 repo 模块。必须**在测试体内**导入 —— conftest 的 _reset_app_modules
    会在每个测试前后清掉 sys.modules 里的 app.*, 函数级 import 拿到的才是
    本次测试对应的模块实例。"""
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo


def _mk_task(repo, **over):
    kw = {
        "title": "报销差旅",
        "goal": "提交 8 月差旅报销并通知财务",
        "acceptance_criteria": "工单已创建且财务已收到通知",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


# ============================================================
# T5 —— 建表幂等
# ============================================================


class TestSchemaIsIdempotent:
    def test_ensure_schema_twice_does_not_raise(self, tmp_db_path):
        from app.agent.tasks import repo

        repo.ensure_schema()
        repo.ensure_schema()

    def test_all_four_tables_exist(self, tmp_db_path):
        """四张表必须**真的在库里**（切片 5.3: schema 由 Alembic 建, 不是业务代码建）。

        ⚠️ 判据从"sqlite_master 里有这张表"改成"PG 的 to_regclass 能解析出来"
           —— 迁移前后的 schema 真相源变了, 但**要验的东西没变**: 表在不在。
        """
        from app.agent.tasks import repo

        assert repo is not None
        # ⚠️ 同上: 必须在测试体内 import（模块级 import 拿到的是旧实例）。
        from app.storage import dbx

        conn = dbx.connect()
        try:
            resolved = set()
            for t in ("tasks", "task_events", "task_actions", "task_approvals"):
                row = conn.execute("SELECT to_regclass(?)", (f"public.{t}",)).fetchone()
                if row is not None and row[0] is not None:
                    resolved.add(str(row[0]))
        finally:
            conn.close()
        for t in ("tasks", "task_events", "task_actions", "task_approvals"):
            assert t in resolved, f"缺表 {t}; 实际有 {sorted(resolved)}"

    def test_rerunning_schema_keeps_existing_rows(self, tmp_db_path):
        """重建表结构不能顺手把已落的数据清了。"""
        repo = _repo(tmp_db_path)
        _mk_task(repo)
        repo.ensure_schema()
        assert repo.get_task([r["task_id"] for r in repo.list_tasks()][0]) is not None


# ============================================================
# tasks CRUD
# ============================================================


class TestTaskCrud:
    def test_create_returns_a_usable_id(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        assert isinstance(tid, str) and tid

        row = repo.get_task(tid)
        assert row is not None, "建完立刻查不到 —— 事务没提交?"
        assert row["title"] == "报销差旅"
        assert row["employee_id"] == "hr_assistant"
        assert row["status"] == "PENDING", (
            f"新任务应落在 PENDING, 实际 {row['status']!r} —— "
            "状态机的起点错了, 后面每次迁移都会偏移"
        )

    def test_ids_are_unique(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        ids = {_mk_task(repo) for _ in range(5)}
        assert len(ids) == 5, "两次建任务拿到同一个 id"

    def test_get_missing_returns_none(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        assert repo.get_task("task_does_not_exist") is None

    def test_list_filters_by_status_and_employee(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        a = _mk_task(repo, title="A")
        _mk_task(repo, title="B", employee_id="it_support")
        repo.compare_and_set_status(a, from_status="PENDING", to_status="PLANNING")

        assert len(repo.list_tasks()) == 2
        assert len(repo.list_tasks(status="PLANNING")) == 1
        assert len(repo.list_tasks(employee_id="it_support")) == 1
        assert len(repo.list_tasks(employee_id="nobody")) == 0


# ============================================================
# T1 / T2 —— 乐观并发迁移
# ============================================================


class TestOptimisticTransition:
    def test_transition_succeeds_when_status_matches(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        assert repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING") is True
        assert repo.get_task(tid)["status"] == "PLANNING"

    def test_transition_fails_when_status_differs(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        # 用**合法**的转移对制造状态不匹配: 任务在 PENDING, 却声称从 PLANNING 迁。
        # (非法转移对本身会被 compare_and_set_status 直接抛 ValueError, 见下一条)
        assert repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED") is False
        assert repo.get_task(tid)["status"] == "PENDING", (
            "状态不匹配时却改了状态 —— 两个 worker 会同时把任务推进两步"
        )

    def test_illegal_transition_raises(self, tmp_db_path):
        """非法迁移必须大声炸, 而不是静默返回 False 被误读成"有人抢先了"。

        合法性与并发是两个独立的失败轴: EXECUTING→DONE 不在转移表里, 是
        调用方的 bug —— 穷尽的转移表若不在唯一写入口强制, 就形同虚设。
        """
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        with pytest.raises(ValueError, match="非法状态迁移"):
            repo.compare_and_set_status(tid, from_status="EXECUTING", to_status="DONE")
        assert repo.get_task(tid)["status"] == "PENDING"

    def test_only_one_of_two_racing_transitions_wins(self, tmp_db_path):
        """T1: 同一目标状态并发推进, 只能有一个成功。

        这是审批与执行互相踩的根场景: 审批通过把任务推回 EXECUTING 的同时,
        worker 也在推。不加这个条件就会双执行。
        """
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        first = repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        second = repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        assert (first, second) == (True, False), (
            f"并发迁移结果 {first}/{second} —— 必须恰好一个成功"
        )

    def test_transition_fails_on_unknown_task(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        assert (
            repo.compare_and_set_status("nope", from_status="PENDING", to_status="PLANNING")
            is False
        )

    def test_successful_transition_writes_exactly_one_event(self, tmp_db_path):
        """T2"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        repo.compare_and_set_status(
            tid, from_status="PENDING", to_status="PLANNING", actor="system", reason="开始规划"
        )
        events = repo.list_events(tid)
        assert len(events) == 1, f"应恰好一条事件, 实际 {events}"
        ev = events[0]
        assert ev["from_status"] == "PENDING"
        assert ev["to_status"] == "PLANNING"
        assert ev["actor"] == "system"
        assert ev["reason"] == "开始规划"

    def test_failed_transition_writes_no_event(self, tmp_db_path):
        """T2 反面: 失败的迁移不能留下事件, 否则审计里会有一段不存在的历史"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        assert repo.list_events(tid) == []


# ============================================================
# T3 —— task_events 是 append-only
# ============================================================


class TestEventsAreAppendOnly:
    def test_identical_events_accumulate(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        for _ in range(3):
            repo.record_event(tid, from_status="PENDING", to_status="PLANNING", actor="system")
        assert len(repo.list_events(tid)) == 3, (
            "同样的事件重复写入被覆盖了 —— 事件表必须 append-only, 否则重试/回滚会抹掉真实历史"
        )

    def test_events_are_ordered_oldest_first(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        for i, to in enumerate(["PLANNING", "PLANNED", "EXECUTING"]):
            repo.record_event(
                tid, from_status="PENDING", to_status=to, actor="system", reason=f"s{i}"
            )
        reasons = [e["reason"] for e in repo.list_events(tid)]
        assert reasons == ["s0", "s1", "s2"], f"事件顺序错了: {reasons}"

    def test_events_accept_empty_actor_reason_defaults(self, tmp_db_path):
        """actor/reason 允许缺省 —— 迁移本身是事实, 叙述可以后补"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        repo.record_event(tid, from_status="PENDING", to_status="PLANNING")
        ev = repo.list_events(tid)[0]
        assert ev["actor"] and ev["reason"] is not None
        assert ev["created_at"]


# ============================================================
# T4 —— 幂等键 UNIQUE (Slice 5 的地基)
# ============================================================


class TestIdempotencyKeyIsUnique:
    def test_duplicate_key_is_rejected(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        args = {
            "task_id": tid,
            "step_index": 0,
            "server_id": "ext_hr",
            "tool_name": "create_ticket",
            "args_json": '{"amount": 100}',
            "risk_level": "EXTERNAL",
            "idempotency_key": "k-1",
        }
        first = repo.insert_action(**args)
        assert first

        # ⚠️ 必须在**测试体内** import: 全局 conftest 每个用例前后会清空
        #   sys.modules 里的 app.* ⇒ 模块级 import 拿到的是**上一个用例**的
        #   旧实例, 异常类对象身份对不上, pytest.raises 就会漏判。
        from app.storage import dbx

        with pytest.raises(dbx.IntegrityError):
            repo.insert_action(**args)
        assert len(repo.list_actions(tid)) == 1, "重复幂等键竟然落了两行"

    def test_distinct_keys_coexist(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        base = {
            "task_id": tid,
            "step_index": 0,
            "server_id": "ext_hr",
            "tool_name": "create_ticket",
            "args_json": "{}",
            "risk_level": "EXTERNAL",
        }
        repo.insert_action(**base, idempotency_key="k-1")
        repo.insert_action(**base, idempotency_key="k-2")
        assert len(repo.list_actions(tid)) == 2

    def test_default_status_is_pending_approval_for_high_risk(self, tmp_db_path):
        """高风险动作入库即标 PENDING_APPROVAL, 不能默认成已执行。"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        aid = repo.insert_action(
            task_id=tid,
            step_index=0,
            server_id="ext_hr",
            tool_name="create_ticket",
            args_json="{}",
            risk_level="DESTRUCTIVE",
            idempotency_key="k-d",
        )
        row = repo.get_action(aid)
        assert row["status"] == "PENDING_APPROVAL", (
            f"不可逆动作入库状态是 {row['status']!r} —— 默认成已执行的话, 审批就成了摆设"
        )


# ============================================================
# T6 —— 风险档位是单一真相源, 且落库前必须归一化
# ============================================================


class TestRiskLevelIsCanonical:
    def test_default_status_follows_the_risk_module(self, tmp_db_path):
        """repo 的缺省状态判定必须**问** risk 模块, 不能自己抄一份档位名单。

        两处各写一份的后果不是"重复", 是**静默分叉**: 加第五档或改规则时
        repo 不会跟着变, 而分叉出来的偏差正好落在危险那一侧 ——
        该等人批的动作被记成已执行。
        """
        from app.agent.actions.risk import APPROVAL_REQUIRED, RiskLevel

        repo = _repo(tmp_db_path)
        for level in RiskLevel:
            expected = "PENDING_APPROVAL" if level in APPROVAL_REQUIRED else "EXECUTED"
            assert repo._default_action_status(level) == expected, (
                f"{level.value} 档的缺省状态与 risk.APPROVAL_REQUIRED 不一致 —— 两处判定已经分叉"
            )

    def test_garbage_risk_level_is_normalized_not_trusted(self, tmp_db_path):
        """脏档位必须降级为 DESTRUCTIVE 并**等审批**, 而不是按未知处理成已执行。"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        aid = repo.insert_action(
            task_id=tid,
            step_index=0,
            server_id="ext_hr",
            tool_name="create_ticket",
            args_json="{}",
            risk_level="SUPER_SAFE",
            idempotency_key="k-junk",
        )
        row = repo.get_action(aid)
        assert row["risk_level"] == "DESTRUCTIVE", (
            f"库里存下了 {row['risk_level']!r} —— 审计无法按档位聚合, "
            "且非规范档名会让任何按档位统计的下游判断失真"
        )
        assert row["status"] == "PENDING_APPROVAL"

    def test_non_string_risk_level_does_not_crash(self, tmp_db_path):
        """类型错误的档位不能让落库炸掉(与 risk.normalize_risk 的约定一致)"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        aid = repo.insert_action(
            task_id=tid,
            step_index=0,
            tool_name="t",
            args_json="{}",
            risk_level=["EXTERNAL"],
            idempotency_key="k-list",
        )
        assert repo.get_action(aid)["risk_level"] == "DESTRUCTIVE"

    def test_caller_may_override_the_default_status(self, tmp_db_path):
        """显式传 status 时以调用方为准(低风险动作落库即已执行)"""
        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)
        aid = repo.insert_action(
            task_id=tid,
            step_index=0,
            tool_name="t",
            args_json="{}",
            risk_level="READ",
            idempotency_key="k-r",
            status="EXECUTED",
        )
        assert repo.get_action(aid)["status"] == "EXECUTED"


# ============================================================
# T1 (真并发) —— 切片 5.3 迁移 PG 后的 CAS 仲裁
# ============================================================


class TestCasUnderRealConcurrency:
    """⭐ 乐观并发在**真并发**下仍必须只有一条成功。

    为什么要补这一条: 迁移到 PG 之后, "UPDATE ... WHERE status=?" 的
    仲裁判据从 SQLite 换成了 PG 的 rowcount —— 两者语义一致（受影响行数）,
    但那是**文档上的断言**; 这里用两条真连接同时推进同一个任务, 把"只有
    一条成功 + 只写一条事件"钉成可执行的证据。

    ⚠️ 为什么不能省: 这条不变量一旦破了, 审批与执行会互相踩, 而状态
    看起来仍然"正常" —— 是最安静也最贵的一类回归。
    """

    def test_two_workers_racing_leave_exactly_one_winner(self, tmp_db_path):
        import threading

        repo = _repo(tmp_db_path)
        tid = _mk_task(repo)

        barrier = threading.Barrier(2)
        results: list[bool] = []
        lock = threading.Lock()

        def _worker() -> None:
            barrier.wait()  # ⭐ 让两个 worker 尽量同时发起 UPDATE
            ok = repo.compare_and_set_status(
                tid, from_status="PENDING", to_status="PLANNING", actor="worker"
            )
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=_worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert len(results) == 2, "两个 worker 都没返回 —— CAS 卡住了"
        assert sorted(results) == [False, True], (
            f"并发迁移结果 {results} —— 必须恰好一个成功"
        )
        assert repo.get_task(tid)["status"] == "PLANNING"
        assert len(repo.list_events(tid)) == 1, (
            "并发下写了不止一条事件 —— 审计里会出现不存在的历史"
        )
