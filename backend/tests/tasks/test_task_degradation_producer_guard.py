"""
=============================================================
守卫: 任务路径上的**降级侧车**必须有**产出方**（切片 4 · 4-16 新）
=============================================================

⭐ 这条守卫补的是台账里记了很久的那笔欠账
------------------------------------------------------
「**任务路径上的降级侧车没有产出方**」：

  · 任务执行链 = harness（`app/agent/tasks/harness_run.py`：初始化器 → 工作者 → 验收），
    **不经**内核那张 3 节点图 ⇒ 图侧的 `degradations` 侧车**不在**任务路径上；
  · ⇒ 以前**没有任何代码**往任务的 `result_json` 写 `degradations`
    ⇒ 前端的「有降级」标记（`frontend/src/components/DegradedBadge.tsx`）
    在真实任务上**永远不出现** ——
    守卫守的是"读得懂这份数据"，而**没人写这份数据**
    ⇒ 「可计算」≠「看得见」同族；
  · 旧的 `tests/tasks/test_degraded_task_visibility.py` 守的是**保全**
    （已经落库的降级不许被收敛抹掉）与**形状**（没降级就不落键），
    **不是产出** ⇒ 那一条守卫**当时是对的**，缺口记在台账里。

⭐ 这条守卫守的是**产出侧**的三件事
------------------------------------------------------
  **N-P1 产出方存在**：工作者跑工具时若观察到检索降级 ⇒ 这一步的
      `WorkerResult.degradations` 里**必须**有它。
  **N-P2 落库**：执行链必须把降级**写进**任务的 `result_json`
      ⇒ 前端「有降级」标记才有数据可读。
  **N-P3 口径唯一**：⭐⭐「什么算降级」的判定**只有一处**
      （`app/agent/kernel/knowledge.py::search_degradations`）——
      内核图路与任务路径**共用**它。
      ⇒ 否则两条路径对同一件事的判断迟早漂 ⇒ 界面上会出现
      「同一个降级，对话里标了、任务里没标」。

⭐⭐ 为什么「口径唯一」这条要用**源码扫描**来守
------------------------------------------------------
  「两处调用同一个函数」这件事，用运行时断言很难写（要同时跑两条路径）；
  而它恰恰是**最容易漂**的地方（有人在新路径上顺手写一份判断）。
  ⇒ 判据落在**源码结构**上：任务路径**不许**自己判断 `failed_paths`，
  必须调 `search_degradations`。
  ⚠️ 判据必须能定位到**调用点**（不是「文件里有没有那个词」——
  注释里也会出现那个词 ⇒ 那样这条守卫永远是绿的）。

⚠️ 判据必须能**变红**才算有效守卫：
  探针 `scripts/dev/probe_task_degradation_producer_red.py` 对产品代码做真实变异 ⇒ 必须红。
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

APP_ROOT = Path(__file__).resolve().parents[2]
HARNESS_RUN = APP_ROOT / "app" / "agent" / "tasks" / "harness_run.py"
HARNESS_LLM = APP_ROOT / "app" / "agent" / "tasks" / "harness_llm.py"
KERNEL_GRAPH = APP_ROOT / "app" / "agent" / "kernel" / "graph.py"
KNOWLEDGE = APP_ROOT / "app" / "agent" / "kernel" / "knowledge.py"


@pytest.fixture
def task_env(tmp_db_path):
    """任务域的库（与 `test_harness_run_guard.py` 同款）。

    ⚠️ 为什么在本文件**再定义**一份，而不是从那边 import:
      pytest 的 fixture 只有在**定义它的模块**里才可见 ⇒ 跨文件 import fixture
      不生效（`fixture 'task_env' not found`）。
      ⇒ 两份**内容相同**的 fixture 是这份仓库的既有做法
      （守卫随功能同生共死 ⇒ 不把守卫的夹具寄居在别的守卫文件里）。
    """
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    return {"repo": repo, "queue": task_queue}


# ============================================================
# N-P3: 口径唯一（源码扫描）
# ============================================================


def _failed_paths_reads(path: Path) -> list[int]:
    """文件里**自己读** `failed_paths` 的行号（AST 判据，不是文本匹配）。

    ⭐ 为什么不按文本找 `failed_paths`:
      注释与 docstring 里也会出现那个词 ⇒ 文本扫描会把
      「我只是解释了为什么不自己判断」误判成「我自己判断了」。
      ⇒ 必须走 AST，只看**属性/下标/取属性调用**。

    ⭐⭐ 三种读法都要挡住（**探针当场抓到的漏网**）:
      ① `x.failed_paths`        —— 属性读取
      ② `x["failed_paths"]`     —— 字符串下标
      ③ ⭐ `getattr(x, "failed_paths", None)` —— 取属性调用
         ⚠️ 第三种最阴：前两种的 AST 判据都看不见它 ⇒ 只挡前两种的守卫
         是**松判据**（探针当场证过：只挡前两种时，变异③ 守卫仍然绿）。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "failed_paths":
            hits.append(node.lineno)
        elif isinstance(node, ast.Subscript):
            # `x["failed_paths"]` —— 字符串下标
            sl = node.slice
            if isinstance(sl, ast.Constant) and sl.value == "failed_paths":
                hits.append(node.lineno)
        elif isinstance(node, ast.Call):
            # ⭐ `getattr(x, "failed_paths", ...)` —— 取属性调用
            func = node.func
            fname = getattr(func, "id", None) or getattr(func, "attr", None)
            if fname != "getattr":
                continue
            for arg in node.args[1:]:
                if isinstance(arg, ast.Constant) and arg.value == "failed_paths":
                    hits.append(node.lineno)
                    break
    return hits


def _calls_search_degradations(path: Path) -> list[int]:
    """文件里调用 `search_degradations(...)` 的行号。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name == "search_degradations":
                hits.append(node.lineno)
    return hits


def _defines_search_degradations(path: Path) -> list[int]:
    """文件里**定义** `search_degradations` 的行号。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "search_degradations":
                hits.append(node.lineno)
    return hits


def _reads_degradations_attr(path: Path) -> list[int]:
    """文件里**读** `x.degradations` 的行号（任务路径从内核运行结果取降级）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "degradations":
            hits.append(node.lineno)
    return hits


class TestDegradationCaliberIsSingle:
    """⭐ N-P3：判定口径**只有一处**。"""

    def test_共享判定函数存在(self):
        """⭐ 口径的**唯一出处**必须存在（否则下面两条扫描都是空的 ⇒ 恒绿）。"""
        assert KNOWLEDGE.exists(), "knowledge.py 不在了 ⇒ 口径的出处没了"
        assert _defines_search_degradations(KNOWLEDGE), (
            "kernel/knowledge.py 里没有 `search_degradations` 的定义"
            " ⇒ 「什么算降级」没有了唯一的出处"
        )

    def test_内核图路调用共享口径(self):
        assert _calls_search_degradations(KERNEL_GRAPH), (
            "内核图路不再调用共享口径 ⇒ 对话路径与任务路径的判定可能漂了"
        )

    def test_任务路径从内核结果里取降级(self):
        """⭐ S4 起工作者走 `run_agent`（3 节点内核）⇒ 降级由内核按共享口径算出，
        任务路径只**取结果**（`result.degradations`），不自己判断。"""
        assert _reads_degradations_attr(HARNESS_LLM), (
            "任务路径没有从内核运行结果里取 degradations"
            " ⇒ 任务路径的降级侧车没有产出方"
        )

    @pytest.mark.parametrize("path", [HARNESS_RUN, HARNESS_LLM, KERNEL_GRAPH])
    def test_不许自己读_failed_paths(self, path: Path):
        """⭐ 判据落在**自己读 `failed_paths`** 上。

        ⚠️ 为什么不是「文件里有没有 `failed_paths` 这个词」:
          注释/docstring 里也会出现 ⇒ 那样这条守卫永远是绿的
          ⇒ 必须 AST 判「是不是**代码**在读它」。
        """
        hits = _failed_paths_reads(path)
        assert hits == [], (
            f"{path.name} 自己读了 failed_paths（第 {hits} 行）"
            " ⇒ 「什么算降级」有了第二份判断"
            " ⇒ 必须改用 kernel.knowledge.search_degradations"
        )


# ============================================================
# N-P1: 工作者观察到降级 ⇒ 这一步的结论里必须带它
# ============================================================


class TestWorkerReportsDegradations:
    def test_共享口径对失败路径给出一条降级(self):
        """⭐ 口径本身：检索挂了 ⇒ 一条 `{stage, reason}`。"""
        from app.agent.kernel.knowledge import search_degradations

        out = search_degradations({"failed_paths": ["vector"], "entries": []})
        assert len(out) == 1, out
        assert out[0]["stage"] == "retrieval"
        assert "vector" in out[0]["reason"]

    def test_没有失败路径就没有降级(self):
        from app.agent.kernel.knowledge import search_degradations

        assert search_degradations({"failed_paths": [], "entries": []}) == []
        assert search_degradations(None) == []

    def test_工作者把降级带进结论(self, monkeypatch):
        """⭐ N-P1：工作者跑过检索且检索降级 ⇒ `WorkerResult.degradations` 非空。

        ⚠️ 怎么造这个场景: 不去碰真的 Milvus/模型（那既是环境事实，
          又会让这条守卫变成"环境守卫"）⇒ 直接**替掉工具上下文**
          里的 `last_search`（那正是工具挂检索结果的地方）。
        """
        from app.agent.tasks.harness import Plan, Step, StepContext
        from app.agent.tasks.harness_llm import FINISH_STEP_TOOL, worker_step
        from langchain_core.messages import AIMessage
        from tests.tasks.test_harness_llm_guard import _ScriptedModel

        finish = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": FINISH_STEP_TOOL,
                    "args": {"summary": "查完了", "notes": [], "artifacts": []},
                    "id": "call_1",
                }
            ],
        )
        model = _ScriptedModel(script=[finish], seen=[])

        ctx = StepContext(
            goal="提交报销",
            plan=Plan(steps=(Step(1, "第 1 步", "做完"),)),
            current_index=1,
            employee_id="",
            employee_name="小 IT",
        )

        # 让工具上下文里的 `last_search` 带上失败路径
        import app.agent.kernel.graph as graph_mod
        import app.agent.tools.builtin as tools_mod

        real_build = tools_mod.build_builtin_tools

        def _patched(tool_ctx):
            tools = real_build(tool_ctx)
            tool_ctx.last_search = {"failed_paths": ["vector"], "entries": []}
            return tools

        monkeypatch.setattr(tools_mod, "build_builtin_tools", _patched)
        monkeypatch.setattr(graph_mod, "build_builtin_tools", _patched)

        from app.packs.runtime import get_active_pack

        result = worker_step(ctx=ctx, pack=get_active_pack(), llm=model)
        assert result.ok, result.reason
        assert result.degradations, (
            "工作者观察到检索降级，但结论里没有 degradations"
            " ⇒ 任务路径的降级侧车**没有产出方**"
        )
        assert result.degradations[0]["stage"] == "retrieval"


# ============================================================
# N-P2: 落库（任务结果里必须有降级明细）
# ============================================================


class TestDegradationsReachTaskResult:
    def test_记录函数把降级写进任务结果(self, tmp_db_path):
        """⭐ N-P2：`_record_degradations` ⇒ `result_json.degradations` 里有它。"""
        import json

        from app.agent.tasks import repo
        from app.agent.tasks.harness_run import _record_degradations

        repo.ensure_schema()
        tid = repo.create_task(
            title="降级探针",
            goal="造一份带降级的任务",
            employee_id="hr_assistant",
            source="manual",
            created_by="u1",
        )

        _record_degradations(tid, [{"stage": "retrieval", "reason": "检索路径不可用: vector"}])

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert payload.get("degradations"), f"降级没落进任务结果: {payload}"
        assert payload["degradations"][0]["reason"] == "检索路径不可用: vector"

    def test_同一条降级不重复落(self, tmp_db_path):
        """⭐ 去重：重做一步会观察两次 ⇒ 界面上不该显示「2 条」其实是 1 种。"""
        import json

        from app.agent.tasks import repo
        from app.agent.tasks.harness_run import _record_degradations

        repo.ensure_schema()
        tid = repo.create_task(
            title="降级去重探针",
            goal="同一条降级落两次",
            employee_id="hr_assistant",
            source="manual",
            created_by="u1",
        )

        entry = {"stage": "retrieval", "reason": "检索路径不可用: vector"}
        _record_degradations(tid, [entry])
        _record_degradations(tid, [entry])

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert len(payload["degradations"]) == 1, payload

    def test_没有降级时不落那个键(self, tmp_db_path):
        """⭐ 别把降级做成「总是显示」（旧守卫的 N-D3 同款纪律）。"""
        import json

        from app.agent.tasks import repo
        from app.agent.tasks.harness_run import _record_degradations

        repo.ensure_schema()
        tid = repo.create_task(
            title="无降级探针",
            goal="不该有降级",
            employee_id="hr_assistant",
            source="manual",
            created_by="u1",
        )

        _record_degradations(tid, [])

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in payload, f"不该落降级键: {payload}"

    def test_失败路径不抹掉已落的降级(self, tmp_db_path):
        """⭐ 失败路径用 `set_result`（整体覆盖）⇒ 必须显式带上降级。"""
        import json

        from app.agent.tasks import repo
        from app.agent.tasks.harness_run import _record_degradations

        repo.ensure_schema()
        tid = repo.create_task(
            title="失败保全探针",
            goal="失败也不许抹掉降级",
            employee_id="hr_assistant",
            source="manual",
            created_by="u1",
        )

        _record_degradations(tid, [{"stage": "retrieval", "reason": "检索路径不可用: vector"}])
        # 模拟失败路径的整体覆盖写
        existing = repo.get_result(tid).get("degradations")
        failed_result = {"verdict": "boom", "failed_step": 1, "answer": ""}
        if isinstance(existing, list) and existing:
            failed_result["degradations"] = existing
        repo.set_result(tid, failed_result, finished=True)

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert payload.get("degradations"), f"失败路径把降级抹掉了: {payload}"


# ============================================================
# 端到端：真跑一次任务 ⇒ 降级真的到达 result_json
# ============================================================


class TestEndToEndDegradationReachesResult:
    def test_跑完的任务带着降级明细(self, task_env, monkeypatch):
        """⭐⭐ 端到端：任务跑到 DONE ⇒ `result_json.degradations` 里必须有降级。

        ⚠️ 为什么必须端到端（而不是只测 `_record_degradations`）:
          产出链有**三段**（工作者观察 → 编排器落库 → 收敛不抹掉），
          只测中间那段 ⇒ 前一段断了/后一段断了都照样绿
          ⇒ 「每一段都对」不等于「**串起来**对」。
        """
        import json

        from app.agent.tasks.harness_llm import WorkerResult
        from app.agent.tasks.harness_run import run_task
        from tests.tasks.test_harness_run_guard import _mk_task, _patch, _plan_json

        repo = task_env["repo"]
        tid = _mk_task(repo)

        def _worker(kwargs):
            return WorkerResult(
                ok=True,
                summary="做完了",
                notes=(),
                artifacts=(),
                degradations=({"stage": "retrieval", "reason": "检索路径不可用: vector"},),
            )

        _patch(monkeypatch, plan_json=_plan_json(1), worker=_worker)

        out = run_task(tid)
        assert out["status"] == "DONE", out

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert payload.get("degradations"), f"跑完的任务没有降级明细: {payload}"
        assert payload["degradations"][0]["reason"] == "检索路径不可用: vector"

    def test_没有降级的任务不落该键(self, task_env, monkeypatch):
        """⭐ 反向：正常任务**不许**带降级（别把降级做成「总是显示」）。"""
        import json

        from app.agent.tasks.harness_run import run_task
        from tests.tasks.test_harness_run_guard import _mk_task, _patch, _plan_json

        repo = task_env["repo"]
        tid = _mk_task(repo)

        _patch(monkeypatch, plan_json=_plan_json(1))

        out = run_task(tid)
        assert out["status"] == "DONE", out

        payload = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in payload, f"正常任务不该带降级: {payload}"
