"""
=============================================================
守卫: 自定义工作流模式（定义 → 快照 → 任务执行）
=============================================================

⭐ 这条守卫守的是**工作流模式的判据**：

  1. 定义校验：名称 / 每步非空验收标准 / 步数上限 / 序号唯一且递增
     —— 与 `harness.validate_plan` **同一把尺子**；
  2. **快照**：建任务那一刻冻结步骤；之后编辑工作流，已建任务不变；
  3. **跳过初始化器**：工作流模式一次 LLM 都不发（初始化器调用数 = 0），
     状态迁移仍是 `PENDING → PLANNING → PLANNED`（状态机零改动）；
  4. **按包隔离**：别的包的工作流既列不出来也建不了任务；
  5. **删除保护**：被任务引用过的工作流只能停用，不能硬删；
  6. **权限**：写工作流要 `workflow:manage`（admin + editor），
     审批权仍只归 admin；
  7. **执行说明**进工作者提示词，且三个 system prompt 的**首行特征串不变**
     （假 LLM 按首行匹配剧本）。

⚠️ 判据必须能**变红**才算有效守卫：
  探针 `scripts/dev/probe_workflow_red.py` 对产品代码做真实变异 ⇒ 必须红。
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ============================================================
# 夹具与工具
# ============================================================


@pytest.fixture(autouse=True)
def _fixed_pack(monkeypatch):
    """把「当前激活包」固定成 `it_support`。

    ⭐ 为什么固定: 包隔离的判据需要**一个确定的当前包**;
      而真包目录（packs/it_support）在探针的隔离副本里也可能缺席
      ⇒ 用桩固定 ⇒ 判据不依赖外部文件。
    """
    import app.packs.runtime as runtime

    monkeypatch.setattr(runtime, "active_pack_id", lambda: "it_support")


@pytest.fixture
def wf_env(tmp_db_path):
    from app.tasks import queue as task_queue
    from app.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    return {"repo": repo, "queue": task_queue}


@pytest.fixture
def api_client(tmp_db_path):
    from app.api import tasks as tasks_api
    from app.api import workflows as workflows_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(tasks_api.router)
    app.include_router(workflows_api.router)
    with TestClient(app) as c:
        yield c


def _as_user(client, permissions, *, uid="u_test", username="tester"):
    """把「当前用户」固定成给定权限集合（直接走权限码，不绕真实登录）。"""
    from app.api.deps import UserContext, get_current_user

    client.app.dependency_overrides[get_current_user] = lambda: UserContext(
        id=uid, username=username, permissions=set(permissions)
    )
    return client


def _steps_json(steps=None) -> str:
    steps = steps or [
        {"index": 1, "title": "查清现状", "acceptance": "现状写清楚了"},
        {"index": 2, "title": "动手处理", "acceptance": "处理完成", "instructions": "先看工单再动手"},
    ]
    return json.dumps(steps, ensure_ascii=False)


def _mk_workflow(repo, *, workflow_id="wf_test", pack_id="it_support", active=True, steps=None):
    repo.create_workflow(
        workflow_id=workflow_id,
        pack_id=pack_id,
        name="测试工作流",
        description="测试用",
        steps_json=_steps_json(steps),
        default_employee_id="it_support",
        created_by="u_test",
    )
    if not active:
        repo.set_workflow_active(workflow_id, False)
    return workflow_id


# ============================================================
# 1. 定义校验（复用 validate_plan 的硬判据）
# ============================================================


class TestDefinitionValidation:
    def test_valid_definition_is_accepted(self):
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {
                "name": "排障流程",
                "steps": [
                    {"title": "查现状", "acceptance": "写清楚了"},
                    {"title": "修", "acceptance": "修好了", "instructions": "先看工单"},
                ],
            },
            pack_id="it_support",
        )
        assert problems == [], problems
        assert defn is not None and defn.name == "排障流程"
        assert [s.index for s in defn.steps] == [1, 2]
        assert defn.steps[1].instructions == "先看工单"

    def test_empty_name_is_rejected(self):
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {"name": "  ", "steps": [{"title": "t", "acceptance": "a"}]},
            pack_id="it_support",
        )
        assert defn is None
        assert any("名称" in p for p in problems), problems

    def test_empty_acceptance_is_rejected(self):
        """每步必须有非空验收标准 —— 与自动计划同一把尺子。"""
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {"name": "n", "steps": [{"title": "t", "acceptance": "  "}]},
            pack_id="it_support",
        )
        assert defn is None
        assert any("验收标准" in p for p in problems), problems

    def test_too_many_steps_is_rejected(self):
        """步数上限**共用** `harness.MAX_STEPS`（10）。"""
        from app.tasks.harness import MAX_STEPS
        from app.tasks.workflow import validate_workflow

        steps = [{"title": f"t{i}", "acceptance": "a"} for i in range(MAX_STEPS + 1)]
        defn, problems = validate_workflow(
            {"name": "n", "steps": steps},
            pack_id="it_support",
        )
        assert defn is None
        assert any("超过上限" in p for p in problems), problems

    def test_duplicate_indices_are_rejected(self):
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {
                "name": "n",
                "steps": [
                    {"index": 1, "title": "a", "acceptance": "x"},
                    {"index": 1, "title": "b", "acceptance": "y"},
                ],
            },
            pack_id="it_support",
        )
        assert defn is None
        assert any("重复" in p for p in problems), problems

    def test_non_increasing_indices_are_rejected(self):
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {
                "name": "n",
                "steps": [
                    {"index": 2, "title": "a", "acceptance": "x"},
                    {"index": 1, "title": "b", "acceptance": "y"},
                ],
            },
            pack_id="it_support",
        )
        assert defn is None
        assert any("递增" in p for p in problems), problems

    def test_missing_pack_is_rejected(self):
        from app.tasks.workflow import validate_workflow

        defn, problems = validate_workflow(
            {"name": "n", "steps": [{"title": "a", "acceptance": "x"}]},
            pack_id="",
        )
        assert defn is None
        assert any("pack" in p for p in problems), problems


# ============================================================
# 2. Step 结构：位置参数兼容 + instructions 保真
# ============================================================


class TestStepStructure:
    def test_positional_construction_still_works(self):
        """⚠️ `instructions` 追加在**最后** ⇒ 既有位置参数构造不受影响。"""
        from app.tasks.harness import Step

        s = Step(1, "标题", "验收")
        assert (s.index, s.title, s.acceptance) == (1, "标题", "验收")
        assert s.instructions == ""
        assert s.status == "pending"

    def test_instructions_survive_roundtrip(self):
        from app.tasks.harness import Plan, Step

        plan = Plan(steps=(Step(1, "t", "a", instructions="先看工单"),))
        again = Plan.from_dict(plan.to_dict())
        assert again.steps[0].instructions == "先看工单"

    def test_advance_keeps_instructions(self):
        from app.tasks.harness import Plan, Step, advance

        plan = Plan(steps=(Step(1, "t", "a", instructions="别忘了截图"),))
        moved = advance(plan, 1, status="passed", summary="done")
        assert moved.steps[0].instructions == "别忘了截图"


# ============================================================
# 3. 快照（建任务那一刻冻结）
# ============================================================


class TestSnapshot:
    def test_snapshot_roundtrip(self):
        from app.tasks.workflow import (
            plan_from_snapshot,
            snapshot_of,
            validate_workflow,
        )

        defn, _ = validate_workflow(
            {
                "name": "n",
                "steps": [{"title": "t", "acceptance": "a", "instructions": "照做"}],
            },
            pack_id="it_support",
        )
        assert defn is not None
        snap = snapshot_of(defn)
        plan, problems = plan_from_snapshot(snap)
        assert problems == [], problems
        assert plan is not None
        assert plan.steps[0].instructions == "照做"
        assert plan.steps[0].status == "pending"

    def test_broken_snapshot_is_rejected(self):
        from app.tasks.workflow import plan_from_snapshot

        plan, problems = plan_from_snapshot({"steps": "not a list"})
        assert plan is None and problems

    def test_task_snapshot_is_independent_of_later_edits(self, wf_env):
        """编辑工作流之后, **已建任务**的快照与计划都不变。"""
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        snapshot = json.dumps(
            {
                "workflow_id": wid,
                "workflow_version": 1,
                "steps": [{"index": 1, "title": "旧标题", "acceptance": "旧验收"}],
            },
            ensure_ascii=False,
        )
        tid = repo.create_task(
            title="t",
            goal="g",
            employee_id="it_support",
            source="manual",
            created_by="u1",
            workflow_id=wid,
            workflow_version=1,
            workflow_snapshot_json=snapshot,
        )
        repo.update_workflow(
            wid, name="改了名", description="", steps_json=_steps_json(), default_employee_id=""
        )
        task = repo.get_task(tid)
        assert task is not None
        snap = json.loads(task["workflow_snapshot_json"])
        assert snap["steps"][0]["title"] == "旧标题", "编辑工作流改动了已建任务的快照"
        assert repo.get_workflow(wid)["version"] == 2

    def test_new_task_has_empty_plan_json(self, wf_env):
        """建任务时**不**写 plan_json —— 计划只在 PLANNING 阶段落库（既有不变量）。"""
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        tid = repo.create_task(
            title="t",
            goal="g",
            employee_id="it_support",
            source="manual",
            created_by="u1",
            workflow_id=wid,
            workflow_version=1,
            workflow_snapshot_json=json.dumps({"steps": []}),
        )
        task = repo.get_task(tid)
        assert task is not None
        assert json.loads(task["plan_json"]) == {}


# ============================================================
# 4. 编排器分叉：工作流模式跳过初始化器
# ============================================================


class TestWorkflowModeRun:
    def _patch(self, monkeypatch):
        import app.tasks.harness_run as run_mod
        from app.tasks.harness_llm import WorkerResult

        calls = {"init": 0, "worker": 0, "accept": 0}

        def _init(**kwargs):
            calls["init"] += 1
            return None, ["不该被调用"]

        def _worker(**kwargs):
            calls["worker"] += 1
            return WorkerResult(ok=True, summary="做完了", notes=(), artifacts=())

        def _accept(**kwargs):
            calls["accept"] += 1
            return True, "可以"

        monkeypatch.setattr(run_mod, "initializer", _init)
        monkeypatch.setattr(run_mod, "worker_step", _worker)
        monkeypatch.setattr(run_mod, "acceptance", _accept)
        return calls

    def _mk_workflow_task(self, repo):
        wid = _mk_workflow(repo)
        snapshot = {
            "workflow_id": wid,
            "workflow_version": 1,
            "steps": [
                {"index": 1, "title": "查清现状", "acceptance": "写清楚了"},
                {"index": 2, "title": "动手处理", "acceptance": "处理完成"},
            ],
        }
        tid = repo.create_task(
            title="t",
            goal="g",
            employee_id="it_support",
            source="manual",
            created_by="u1",
            workflow_id=wid,
            workflow_version=1,
            workflow_snapshot_json=json.dumps(snapshot, ensure_ascii=False),
        )
        return tid, wid

    def test_initializer_is_never_called(self, wf_env, monkeypatch):
        repo = wf_env["repo"]
        tid, _ = self._mk_workflow_task(repo)
        calls = self._patch(monkeypatch)

        from app.tasks.harness_run import run_task

        out = run_task(tid, actor="test")
        assert out.get("status") == "DONE", out
        assert calls["init"] == 0, f"工作流模式仍调了初始化器 {calls['init']} 次"
        assert calls["worker"] == 2, calls
        assert calls["accept"] == 2, calls

    def test_state_transitions_are_unchanged(self, wf_env, monkeypatch):
        """状态机零改动: 仍是 PENDING → PLANNING → PLANNED → EXECUTING → …"""
        repo = wf_env["repo"]
        tid, _ = self._mk_workflow_task(repo)
        self._patch(monkeypatch)

        from app.tasks.harness_run import run_task

        run_task(tid, actor="test")
        events = repo.list_events(tid)
        pairs = [(e["from_status"], e["to_status"]) for e in events]
        assert ("PENDING", "PLANNING") in pairs, pairs
        assert ("PLANNING", "PLANNED") in pairs, pairs
        assert ("PLANNED", "EXECUTING") in pairs, pairs
        assert ("EXECUTING", "VERIFYING") in pairs, pairs
        assert ("VERIFYING", "DONE") in pairs, pairs

    def test_plan_comes_from_the_snapshot(self, wf_env, monkeypatch):
        repo = wf_env["repo"]
        tid, _ = self._mk_workflow_task(repo)
        self._patch(monkeypatch)

        from app.tasks.harness_run import run_task

        run_task(tid, actor="test")
        plan = json.loads(repo.get_task(tid)["plan_json"])
        assert [s["title"] for s in plan["steps"]] == ["查清现状", "动手处理"]
        assert all(s["status"] == "passed" for s in plan["steps"]), plan

    def test_broken_snapshot_fails_the_task(self, wf_env, monkeypatch):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        tid = repo.create_task(
            title="t",
            goal="g",
            employee_id="it_support",
            source="manual",
            created_by="u1",
            workflow_id=wid,
            workflow_version=1,
            workflow_snapshot_json=json.dumps({"steps": [{"index": 1, "title": "t"}]}),
        )
        calls = self._patch(monkeypatch)

        from app.tasks.harness_run import run_task

        out = run_task(tid, actor="test")
        assert out.get("status") == "FAILED", out
        assert calls["init"] == 0, "快照坏了却去调初始化器"
        result = repo.get_result(tid)
        assert "快照" in str(result.get("verdict")), result


# ============================================================
# 5. REST 面
# ============================================================


class TestWorkflowApi:
    def test_list_requires_task_read(self, api_client):
        _as_user(api_client, [])
        r = api_client.get("/api/workflows")
        assert r.status_code == 403, r.text

    def test_create_requires_workflow_manage(self, api_client):
        _as_user(api_client, ["task:read"])
        r = api_client.post(
            "/api/workflows",
            json={"name": "n", "steps": [{"title": "t", "acceptance": "a"}]},
        )
        assert r.status_code == 403, r.text

    def test_editor_may_manage_workflows(self, api_client):
        _as_user(api_client, ["task:read", "workflow:manage"])
        r = api_client.post(
            "/api/workflows",
            json={"name": "n", "steps": [{"title": "t", "acceptance": "a"}]},
        )
        assert r.status_code == 201, r.text
        assert r.json()["workflow_id"].startswith("wf_")

    def test_invalid_definition_is_rejected_with_problems(self, api_client):
        _as_user(api_client, ["workflow:manage"])
        r = api_client.post(
            "/api/workflows",
            json={"name": "n", "steps": [{"title": "t", "acceptance": ""}]},
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["problems"], r.text

    def test_list_is_scoped_to_the_active_pack(self, api_client, wf_env):
        repo = wf_env["repo"]
        _mk_workflow(repo, workflow_id="wf_mine", pack_id="it_support")
        _mk_workflow(repo, workflow_id="wf_other", pack_id="other_pack")
        _as_user(api_client, ["task:read"])
        r = api_client.get("/api/workflows")
        assert r.status_code == 200, r.text
        ids = {w["workflow_id"] for w in r.json()["workflows"]}
        assert "wf_mine" in ids
        assert "wf_other" not in ids, "别的包的工作流漏进来了"

    def test_delete_is_protected_once_referenced(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        repo.create_task(
            title="t",
            goal="g",
            employee_id="it_support",
            source="manual",
            created_by="u1",
            workflow_id=wid,
            workflow_version=1,
            workflow_snapshot_json="{}",
        )
        _as_user(api_client, ["workflow:manage"])
        r = api_client.delete(f"/api/workflows/{wid}")
        assert r.status_code == 409, r.text
        assert repo.get_workflow(wid) is not None

    def test_unreferenced_workflow_can_be_deleted(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        _as_user(api_client, ["workflow:manage"])
        r = api_client.delete(f"/api/workflows/{wid}")
        assert r.status_code == 204, r.text
        assert repo.get_workflow(wid) is None

    def test_disable_keeps_the_row(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        _as_user(api_client, ["workflow:manage"])
        r = api_client.patch(f"/api/workflows/{wid}", json={"active": False})
        assert r.status_code == 200, r.text
        row = repo.get_workflow(wid)
        assert row is not None and not row["active"]


class TestCreateTaskWithWorkflow:
    def _create(self, api_client, body):
        return api_client.post("/api/tasks", json=body)

    def test_task_carries_the_frozen_snapshot(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo)
        _as_user(api_client, ["task:create", "task:read"])
        r = self._create(
            api_client,
            {
                "title": "按流程干活",
                "goal": "把工单处理掉",
                "employee_id": "it_support",
                "workflow_id": wid,
            },
        )
        assert r.status_code == 201, r.text
        task = r.json()
        assert task["workflow_id"] == wid
        assert task["workflow_version"] == 1
        snap = json.loads(task["workflow_snapshot_json"])
        assert snap["steps"][0]["title"] == "查清现状"
        assert json.loads(task["plan_json"]) == {}, "建任务时不该写 plan_json"

    def test_disabled_workflow_is_refused(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo, active=False)
        _as_user(api_client, ["task:create"])
        r = self._create(
            api_client,
            {"title": "t", "goal": "g", "employee_id": "it_support", "workflow_id": wid},
        )
        assert r.status_code == 409, r.text

    def test_foreign_pack_workflow_is_not_found(self, api_client, wf_env):
        repo = wf_env["repo"]
        wid = _mk_workflow(repo, pack_id="other_pack")
        _as_user(api_client, ["task:create"])
        r = self._create(
            api_client,
            {"title": "t", "goal": "g", "employee_id": "it_support", "workflow_id": wid},
        )
        assert r.status_code == 404, r.text

    def test_unknown_workflow_is_not_found(self, api_client):
        _as_user(api_client, ["task:create"])
        r = self._create(
            api_client,
            {"title": "t", "goal": "g", "employee_id": "it_support", "workflow_id": "wf_nope"},
        )
        assert r.status_code == 404, r.text


# ============================================================
# 6. 工作者提示词
# ============================================================


class TestWorkerPrompt:
    def test_current_step_instructions_reach_the_worker(self):
        from app.tasks.harness import Plan, Step, StepContext
        from app.tasks.harness_llm import _current_step_instructions

        plan = Plan(steps=(Step(1, "t", "a", instructions="先看工单再动手"),))
        ctx = StepContext(goal="g", plan=plan, current_index=1)
        text = _current_step_instructions(ctx)
        assert "先看工单再动手" in text, text

    def test_missing_instructions_render_as_none(self):
        from app.tasks.harness import Plan, Step, StepContext
        from app.tasks.harness_llm import _current_step_instructions

        plan = Plan(steps=(Step(1, "t", "a"),))
        ctx = StepContext(goal="g", plan=plan, current_index=1)
        assert "(无)" in _current_step_instructions(ctx)

    def test_prompt_markers_are_unchanged(self):
        """⭐ 假 LLM 按 system prompt 的**首行**匹配剧本 ⇒ 首行不许动。"""
        from app.tasks.harness_llm import (
            ACCEPTANCE_SYSTEM_PROMPT,
            INITIALIZER_SYSTEM_PROMPT,
            WORKER_SYSTEM_PROMPT,
        )

        assert INITIALIZER_SYSTEM_PROMPT.startswith("[harness:initializer]")
        assert WORKER_SYSTEM_PROMPT.startswith("[harness:worker]")
        assert ACCEPTANCE_SYSTEM_PROMPT.startswith("[harness:acceptance]")


# ============================================================
# 7. 权限矩阵（系统角色）
# ============================================================


class TestPermissionMatrix:
    def test_editor_can_manage_workflows_but_cannot_approve(self):
        from app.rbac import get_user_permissions

        perms = get_user_permissions(["editor"])
        assert "workflow:manage" in perms
        assert "task:create" in perms
        assert "action:approve" not in perms, "审批权与执行权分离被破坏了"

    def test_viewer_cannot_manage_workflows(self):
        from app.rbac import get_user_permissions

        perms = get_user_permissions(["viewer"])
        assert "workflow:manage" not in perms
        assert "task:read" in perms

    def test_admin_can_manage_workflows(self):
        from app.rbac import get_user_permissions

        assert "workflow:manage" in get_user_permissions(["admin"])


# ============================================================
# 8. 前端门控点登记（8-O 规矩：新增能力门控点必须登记）
# ============================================================


def test_workflow_gate_files_are_registered():
    """前端用 `workflow:manage` 做门控 ⇒ 那些文件必须登记进门控点清单。

    ⭐ 否则「改错了也没人红」—— 与 8-N 漏掉第三个渲染点同族。
    """
    from tests import render_points as rp

    listed = set(rp.GATE_FILES["permission"])
    assert "components/pages/WorkflowsPanel.tsx" in listed, (
        "工作流面板用了权限码却没登记进门控点清单 ⇒ 它的门控逻辑没人管"
    )
