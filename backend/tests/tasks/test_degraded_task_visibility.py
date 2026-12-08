"""
============================================================
测试: 带降级的任务, 降级明细必须到达「用户可见的那一侧」
============================================================
批次: P1 · 2026-12-04（⭐ 2026-12-07 切片 3 重写）
PRD:  dev-team/prd-vrstaff-degraded-task-status-2026-12-04.md

⭐ 切片 3 为什么整份重写
------------------------
  这一份原本守的是「旧单步执行路径」（`app/tasks/runner.py`）的降级侧车：
  任务跑图 → 图把降级记录放进 state["degradations"] → `finalize_task` 落库。
  ⇒ 旧运行器随切片 3 的删除清单退场 ⇒ 那条链**不存在了** ⇒ 原文的断言
    全部打在**已删掉的函数**上（`runner._run_graph` / `runner.execute_task`）。

  切片 3 之后的真实口径（**这就是本文件现在守的东西**）：
    · 执行链 = harness（`app/tasks/harness_run.py`）：初始化器 → 工作者 →
      验收；**不再经过内核那张 3 节点图** ⇒ 图侧的降级侧车不在任务路径上；
    · harness 收敛（`_finalize`）是**整体覆盖**写 `result_json`
      ⇒ 若它不把先前落库的降级明细带过去，**降级会被抹掉**；
    · 没有降级 ⇒ **不落那个键**（别把降级做成"总是显示"）。

  ⇒ 保留的性质：N-D1（逐字保留）/ N-D2（用户看得见的那一侧）/ N-D3（反向）/
    N-D5（repo 层 merge/get 语义）。N-D4（审批往返后不丢）**降级为**收敛路径
    的覆盖语义（`_finalize` 就是审批往返后的那条收敛路径）—— 见用例名。

⚠️ 诚实边界（写在这里，别让人误读）
  「harness 在任务路径上**产出**降级明细」这件事**当前没有**：
  降级的**产出**方（内核图的侧车）不在任务路径上，本文件守的是
  **保全**（已经落库的降级不许被收敛抹掉）与**形状**（没降级就不落键）。
  ⇒ 真正的「产出侧」缺口记在台账 §2.31 的剩余项里。
============================================================
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

#: 一条降级记录 —— 形状取自侧车（stage/reason 两个字段，逐字保留）。
DEGRADATION = {"stage": "tool_loop", "reason": "步数用满, 工具调用未完成"}


# ============================================================
# 夹具
# ============================================================


@pytest.fixture
def runner_env(tmp_db_path):
    from app.tasks import queue as task_queue
    from app.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    return {"repo": repo, "queue": task_queue}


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


def _passing_plan():
    """一份**全部通过**的计划（harness 收敛的前提）。"""
    from app.tasks.harness import Plan, Step

    return Plan(
        steps=(
            Step(
                index=1,
                title="查清现状",
                acceptance="有结论",
                status="passed",
                summary="已查清",
            ),
        )
    )


def _mk_verifying_task(repo):
    """造一个**处于 VERIFYING** 的任务（harness 收敛的入口状态）。"""
    tid = _mk_task(repo)
    for src, dst in (
        ("PENDING", "PLANNING"),
        ("PLANNING", "PLANNED"),
        ("PLANNED", "EXECUTING"),
        ("EXECUTING", "VERIFYING"),
    ):
        assert repo.compare_and_set_status(tid, from_status=src, to_status=dst, actor="t", reason="t")
    repo.set_plan(tid, _passing_plan().to_dict())
    return tid


# ============================================================
# N-D1 / N-D3: harness 收敛对降级明细的态度
# ============================================================


class TestHarnessFinalizeKeepsDegradations:
    """harness 收敛（`_finalize`）是**整体覆盖**写 result_json ⇒ 降级会被抹掉。"""

    def test_收敛时保留已有的降级明细(self, runner_env):
        """⭐ N-D1：先前落库的降级必须被带过去（逐字保留 stage/reason）。"""
        from app.tasks import harness_run

        repo = runner_env["repo"]
        tid = _mk_verifying_task(repo)
        repo.set_result(tid, {"degradations": [dict(DEGRADATION)]})

        out = harness_run._finalize(repo.get_task(tid), actor="t")
        assert out["status"] == "DONE", out

        res = json.loads(repo.get_task(tid)["result_json"])
        assert res.get("degradations"), f"harness 收敛把降级抹掉了: {res}"
        assert res["degradations"][0]["stage"] == DEGRADATION["stage"]
        assert res["degradations"][0]["reason"] == DEGRADATION["reason"]

    def test_没有降级时不落该键(self, runner_env):
        """⭐ N-D3（反向）：别把降级做成"总是显示"。"""
        from app.tasks import harness_run

        repo = runner_env["repo"]
        tid = _mk_verifying_task(repo)

        out = harness_run._finalize(repo.get_task(tid), actor="t")
        assert out["status"] == "DONE", out

        res = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in res, f"正常任务不该带 degradations: {res}"

    def test_空降级列表不落该键(self, runner_env):
        """空列表 = 没有降级 ⇒ 与"不落键"同形。"""
        from app.tasks import harness_run

        repo = runner_env["repo"]
        tid = _mk_verifying_task(repo)
        repo.set_result(tid, {"degradations": []})

        harness_run._finalize(repo.get_task(tid), actor="t")

        res = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in res, f"空降级不该落键: {res}"


# ============================================================
# N-D2: 用户看得见的那一侧（任务列表行）
# ============================================================


class TestListRowsCarryDegradations:
    def test_任务列表行里能读到降级(self, runner_env):
        """用户读的就是列表那一行的 result_json ⇒ 降级必须在里面。"""
        repo = runner_env["repo"]
        tid = _mk_task(repo)
        repo.set_result(tid, {"degradations": [dict(DEGRADATION)]})

        rows = [row for row in repo.list_tasks(limit=50) if row["task_id"] == tid]
        assert rows, "任务列表里没有这个任务"
        payload = json.loads(rows[0]["result_json"])
        assert payload.get("degradations"), f"列表行的 result_json 里没有降级: {payload}"
        assert payload["degradations"][0]["reason"] == DEGRADATION["reason"]


# ============================================================
# N-D5: repo 层语义
# ============================================================


class TestRepoResultMerge:
    """N-D5: repo 层语义。"""

    def test_merge_result_preserves_existing_keys(self, runner_env):
        """merge 是读-改-写 ⇒ 先落的键不会被抹。"""
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        repo.set_result(tid, {"answer": "旧答案"})
        repo.merge_result(tid, {"degradations": [dict(DEGRADATION)]})
        res = repo.get_result(tid)
        assert res["answer"] == "旧答案"
        assert res["degradations"][0]["reason"] == DEGRADATION["reason"]

    def test_merge_result_overwrites_same_key(self, runner_env):
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        repo.merge_result(tid, {"degradations": [{"stage": "a", "reason": "1"}]})
        repo.merge_result(tid, {"degradations": [{"stage": "b", "reason": "2"}]})
        assert repo.get_result(tid)["degradations"][0]["stage"] == "b"

    def test_get_result_tolerates_broken_json(self, runner_env):
        """坏 result_json ⇒ 返回 {} 而不是抛 —— 结果字段是展示用的。"""
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        import sqlite3

        from app.config import settings as cfg

        conn = sqlite3.connect(cfg.SQLITE_PATH)
        try:
            conn.execute(
                "UPDATE tasks SET result_json = ? WHERE task_id = ?",
                ("{不是合法 JSON", tid),
            )
            conn.commit()
        finally:
            conn.close()

        assert repo.get_result(tid) == {}

    def test_get_result_of_missing_task_is_empty(self, runner_env):
        repo = runner_env["repo"]
        assert repo.get_result("task_does_not_exist") == {}
