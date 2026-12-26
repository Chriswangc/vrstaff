"""
================================================================
测试: A1 · 契约版本按轮/任务冻结（frozen_bundle 接线）
================================================================
覆盖:
  · 冻结期内所有读路径（`loader.get_bundle` / `ContractService.bundle`）返回
    同一版本，即使有人保存了新契约；退出后看到新版本；
  · 冻结期内的 `save_yaml` 以**文件真相**判乐观并发（不会误 409）；
  · 嵌套冻结继承外层版本（主管 → 专家子运行同一口径）；
  · 生产接线：对话流 `_iter_graph_events` / `run_task` / 审批恢复 /
    复核对账都在冻结上下文中执行。
================================================================
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
PACK_SRC = REPO_ROOT / "packs" / "equipment_ops"


def _make_pack(tmp_path: Path) -> Path:
    root = tmp_path / "freeze_pack"
    root.mkdir()
    (root / "pack.yaml").write_text(
        "id: freeze_test\nname: 冻结测试包\ndescription: 最小包\n"
        "ontology:\n  contract: ontology.yaml\n",
        encoding="utf-8",
    )
    shutil.copy(PACK_SRC / "ontology.yaml", root / "ontology.yaml")
    return root


def test_frozen_bundle_keeps_old_version_until_context_exits(tmp_path):
    from app.ontology import loader
    from app.ontology.service import ContractService

    root = _make_pack(tmp_path)
    svc = ContractService(
        pack_root=root,
        snapshot_root=tmp_path / "snapshots",
        draft_root=tmp_path / "drafts",
    )
    v1 = svc.bundle().version
    changed = (root / "ontology.yaml").read_text(encoding="utf-8") + "\n# frozen-test\n"

    with svc.frozen() as frozen:
        assert frozen is not None and frozen.version == v1
        # 冻结期内保存新版本：必须相对文件真相判版本（不误 409）
        saved = svc.save_yaml(changed, base_version=v1, actor="tester")
        assert saved.version != v1
        # 冻结期内所有读路径仍返回旧版本
        assert svc.bundle().version == v1
        assert loader.get_bundle(root).version == v1
        # 文件真相已切到新版本
        assert loader.get_bundle(root, use_frozen=False).version == saved.version

    # 退出冻结后，新轮次看到新版本
    assert loader.get_bundle(root).version == saved.version
    assert svc.bundle().version == saved.version


def test_frozen_bundle_is_inherited_by_nested_context(tmp_path):
    from app.ontology import loader

    root = _make_pack(tmp_path)
    v1 = loader.get_bundle(root).version
    with loader.frozen_bundle(pack_root=root) as outer:
        assert outer is not None and outer.version == v1
        # 外层冻结后再改文件：内层（主管→专家 / 悬挂子运行）继承外层版本
        (root / "ontology.yaml").write_text(
            (root / "ontology.yaml").read_text(encoding="utf-8") + "\n# next-version\n",
            encoding="utf-8",
        )
        with loader.frozen_bundle(pack_root=root) as inner:
            assert inner is outer
            assert inner.version == v1


def test_chat_stream_iter_freezes_contract_during_turn():
    from app.modules.chat.router import _iter_graph_events

    class _FakeGraph:
        def __init__(self) -> None:
            self.saw_frozen = False

        async def astream(self, state, stream_mode="updates"):
            from app.ontology import loader

            self.saw_frozen = loader.current_frozen_bundle() is not None
            yield {"agent": {"answer": "ok"}}

    graph = _FakeGraph()

    async def _collect():
        return [item async for item in _iter_graph_events(graph, {}, {})]

    events = asyncio.run(_collect())
    assert events, "fake graph 应产出 state 事件"
    assert graph.saw_frozen is True, "对话轮流式期间没有冻结契约版本"


def test_run_task_freezes_contract(monkeypatch):
    from app.agent.tasks import harness_run
    from app.ontology import loader

    seen: dict[str, object] = {}

    def _fake_inner(task_id, *, actor="system"):
        seen["frozen"] = loader.current_frozen_bundle()
        return {"task_id": task_id, "status": "DONE"}

    monkeypatch.setattr(harness_run, "_run_task_inner", _fake_inner)
    result = harness_run.run_task("task-freeze")
    assert result["status"] == "DONE"
    assert seen["frozen"] is not None, "run_task 执行期没有冻结契约版本"


def test_resume_after_decision_freezes_contract(monkeypatch):
    from app.agent.actions import resume
    from app.agent.tasks import repo
    from app.ontology import loader

    seen: dict[str, object] = {}

    monkeypatch.setattr(
        repo, "get_task", lambda task_id: {"task_id": task_id, "status": "EXECUTING"}
    )

    def _list_actions(task_id):
        seen["frozen"] = loader.current_frozen_bundle()
        return []

    monkeypatch.setattr(repo, "list_actions", _list_actions)

    import app.agent.tasks.harness_run as harness_run

    monkeypatch.setattr(
        harness_run, "reenter_after_approval", lambda task_id, *, actor: {"status": "EXECUTING"}
    )
    resume.resume_after_decision("task-freeze")

    assert seen["frozen"] is not None, "审批恢复期没有冻结契约版本"


def test_reconcile_verifications_freezes_contract(monkeypatch):
    from app.agent.validation import post_check
    from app.ontology import loader
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()

    class _Cur:
        def fetchall(self):
            return [
                {
                    "id": 1,
                    "task_id": "t1",
                    "tool_name": "mcp_work_order_ops_create_work_order",
                    "args_json": '{"asset_no": "EQ-0001"}',
                    "result_json": "{}",
                }
            ]

    class _Conn:
        def execute(self, *args, **kwargs):
            return _Cur()

        def close(self):
            pass

    seen: dict[str, object] = {}

    def _fake_run_post_check(action_id, **kwargs):
        seen["frozen"] = loader.current_frozen_bundle()
        seen["action_id"] = action_id
        return {"verdict": post_check.VERDICT_SKIPPED}

    monkeypatch.setattr(post_check.dbx, "connect", lambda: _Conn())
    monkeypatch.setattr(post_check, "run_post_check", _fake_run_post_check)

    summary = post_check.reconcile_verifications(pack=pack, pack_root=pack.root)
    assert summary["checked"] == 1
    assert seen["action_id"] == "create_work_order"
    assert seen["frozen"] is not None, "复核对账期间没有冻结契约版本"
