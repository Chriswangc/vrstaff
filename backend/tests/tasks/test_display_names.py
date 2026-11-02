"""
================================================================
测试: 账本里的原始标识 → 人能读懂的名字 (2026-10-30 批次 8-N)
================================================================
缺陷背景:
  界面把**系统内部的标识/原始枚举**当人话显示 ——
    · 审批中心「发起人」= 裸 requested_by(user_id / username)
    · 审批中心「任务」  = 裸 task_id
    · 动作账本「审批人」= 裸 approved_by
    · 动作账本「结果」  = 原始英文枚举(EXECUTED/FAILED/…)
    · 员工工作台「结果」= 同样
    · 状态流转 Timeline 的 actor = 裸 id(user:xxx / employee:hr / system)
    · 任务台「来源」    = 原始 manual|event|schedule|demo
  ⇒ 同一张表里「状态」列已是中文、「发起人」列却是裸 id = 同表两个口径。

本文件守的不变量:
  N1  用户名解析**两套口径都认**(存量 username / 新数据 user_id)
  N2  解析不出来 ⇒ **不进映射**(不编名字)。界面回落到原始值, 那至少是真的
  N3  actor 的三种形态: user:<id> / employee:<id> / 保留标识(system/queue/unknown)
  N4  审批列表带 task_title(JOIN tasks), 且 status 过滤仍然生效
  N5  API 层三处响应补 *_name(审批 / 动作 / 事件)
  N6  G-19: 图谱 stats 必须带**真实总数**与**截断标记**, 且算不出来时是
      None 而不是 0(0 会被读成"图谱是空的")
  N7  跨源: 前端的动作状态/任务来源文案表**覆盖**后端的取值全集
================================================================
"""

import os
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


# ============================================================
# 工具
# ============================================================


def _make_user(username: str = "zhangsan") -> str:
    """建一个用户, 返回 user_id。"""
    from app.auth.user_repo import create_user

    return create_user(username, "hash-not-used-here", role_ids=None)


# ============================================================
# N1 / N2 —— 用户名解析: 两套口径 + 不编名字
# ============================================================


class TestUserDisplayNameResolution:
    def test_n1_resolves_by_user_id(self):
        from app.auth.user_repo import resolve_user_display_names

        uid = _make_user("lisi")
        out = resolve_user_display_names([uid])
        assert out.get(uid) == "lisi", (
            f"按 user_id 也必须解析得出用户名 —— 库里两套口径都落过(新数据存 id), "
            f"只认一种就有一半永远显示成裸 id。实际: {out!r}"
        )

    def test_n1_resolves_by_username(self):
        """存量数据存的是 username —— 那一半也必须解析得出来。"""
        from app.auth.user_repo import resolve_user_display_names

        _ = _make_user("wangwu")
        out = resolve_user_display_names(["wangwu"])
        assert out.get("wangwu") == "wangwu"

    def test_n1_both_calibers_resolve_to_the_same_name(self):
        """同一个人的两种口径必须指向**同一个名字**。"""
        from app.auth.user_repo import resolve_user_display_names

        uid = _make_user("zhaoliu")
        out = resolve_user_display_names([uid, "zhaoliu"])
        assert out.get(uid) == "zhaoliu"
        assert out.get("zhaoliu") == "zhaoliu"

    def test_n2_unknown_ref_is_absent_from_the_map(self):
        """⭐ 认不出来的引用**不进映射** —— 不是占位符、不是空串。

        界面上"显示裸 id"是可接受的(难看但为真);"显示编出来的名字"不可接受。
        """
        from app.auth.user_repo import resolve_user_display_names

        out = resolve_user_display_names(["no_such_user_xyz"])
        assert "no_such_user_xyz" not in out, (
            f"解析不出来的引用不得进映射(否则界面会显示一个编出来的名字)。实际: {out!r}"
        )

    def test_n2_empty_input_returns_empty_map(self):
        from app.auth.user_repo import resolve_user_display_names

        assert resolve_user_display_names([]) == {}
        assert resolve_user_display_names(["", ""]) == {}


# ============================================================
# N3 —— actor 的三种形态
# ============================================================


class TestActorNameResolution:
    def test_n3_user_prefixed_actor(self):
        from app.tasks.display import resolve_actor_names

        uid = _make_user("sunqi")
        out = resolve_actor_names([f"user:{uid}"])
        assert out.get(f"user:{uid}") == "sunqi", (
            f"user:<id> 形态必须解析成用户名。实际: {out!r}"
        )

    def test_n3_user_prefixed_actor_with_username(self):
        """user:<username> 也是历史形态之一。"""
        from app.tasks.display import resolve_actor_names

        _make_user("zhouba")
        out = resolve_actor_names(["user:zhouba"])
        assert out.get("user:zhouba") == "zhouba"

    def test_n3_reserved_actors_are_translated_not_looked_up(self):
        """system / queue / unknown 是**非人类行为体** —— 直译, 不去用户表找。

        ⚠ 若去 users 表里找, 一个恰好叫 "system" 的**人**会被显示成"系统"。
        """
        from app.tasks.display import resolve_actor_names

        out = resolve_actor_names(["system", "queue", "unknown"])
        assert out.get("system") == "系统"
        assert out.get("queue") == "队列"
        assert out.get("unknown") == "未知"

    def test_n3_employee_actor_resolves_to_display_name(self):
        from app.domain.employees import load_employees
        from app.tasks.display import resolve_actor_names

        specs = load_employees()
        assert specs, "员工名册不该是空的 —— 否则这条守卫测不出东西"
        eid = next(iter(specs))
        expected = specs[eid].display_name
        out = resolve_actor_names([f"employee:{eid}"])
        assert out.get(f"employee:{eid}") == expected, (
            f"employee:<id> 必须解析成员工显示名。实际: {out!r} 期望: {expected!r}"
        )

    def test_n3_unknown_actor_is_absent(self):
        from app.tasks.display import resolve_actor_names

        out = resolve_actor_names(["user:no_such_person_xyz", "employee:no_such_emp_xyz"])
        assert out == {}, f"认不出来的 actor 不得进映射(不编名字)。实际: {out!r}"


# ============================================================
# N4 —— 审批列表带 task_title
# ============================================================


def _task_with_approval(*, title: str = "报销差旅", requested_by: str = "u1"):
    """造一个任务 + 一条待审批动作 + 一张审批单。"""
    from app.tasks import repo

    repo.ensure_schema()
    tid = repo.create_task(
        title=title, employee_id="hr_assistant", source="manual", created_by=requested_by
    )
    aid = repo.insert_action(
        task_id=tid,
        tool_name="create_ticket",
        idempotency_key=f"k-{tid}",
        risk_level="DESTRUCTIVE",
    )
    approval_id = repo.create_approval(tid, aid, requested_by=requested_by)
    return tid, aid, approval_id


class TestApprovalListCarriesTaskTitle:
    def test_n4_list_approvals_has_task_title(self, tmp_db_path):
        from app.tasks import repo

        _task_with_approval(title="采购显示器")
        rows = repo.list_approvals(status="pending")
        assert rows, "审批单应当存在"
        assert rows[0].get("task_title") == "采购显示器", (
            f"审批列表必须带 task_title —— 审批人拿到的应当是标题, 不是 task_id。实际: {rows[0]!r}"
        )

    def test_n4_status_filter_still_applies_after_the_join(self, tmp_db_path):
        """⭐ JOIN 之后过滤条件**必须仍然生效**(否则待批页签会混进已批的单子)。"""
        from app.tasks import repo

        tid, _aid, approval_id = _task_with_approval(title="过滤检查")
        repo.decide_approval(
            approval_id, decided_by="u_admin", approve=True, decider_aliases=("u_admin",)
        )
        pending = {r["id"] for r in repo.list_approvals(status="pending")}
        all_rows = {r["id"] for r in repo.list_approvals()}
        assert approval_id not in pending, "已批的单子不得出现在待批列表里"
        assert approval_id in all_rows, "不带过滤时应当能查到"

    def test_n4_task_title_is_none_when_task_row_missing(self, tmp_db_path):
        """⭐ LEFT JOIN 的退化形态: 任务行缺失 ⇒ title 为 None, **审批单仍在**。

        少一条待办比显示半条更危险 —— 所以退化的是标题, 不是这一行。
        """
        from app.tasks import repo

        tid, _aid, _approval_id = _task_with_approval(title="会被删掉的任务")
        conn = repo._conn()
        try:
            conn.execute("DELETE FROM tasks WHERE task_id = ?", (tid,))
            conn.commit()
        finally:
            conn.close()
        rows = repo.list_approvals(status="pending")
        assert rows, "任务行没了也不能让审批单消失"
        assert rows[0].get("task_title") is None, (
            f"任务行缺失时 task_title 应为 None(而不是空串/漏掉键)。实际: {rows[0]!r}"
        )


# ============================================================
# N5 —— API 层三处 *_name
# ============================================================


@pytest.fixture
def client(tmp_db_path):
    from app.api import admin as admin_api
    from app.api import auth as auth_api
    from app.api import tasks as tasks_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(tasks_api.router)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers(client):
    from app.api import admin as admin_api
    from app.auth.user_repo import get_user_by_username

    pwd = admin_api.seed_initial_admin()
    assert pwd is not None
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    admin_id = get_user_by_username("admin")["id"]
    return {"Authorization": f"Bearer {token}"}, admin_id


class TestApiCarriesDisplayNames:
    def test_n5_approvals_carry_requested_by_name_and_task_title(self, client, admin_headers):
        headers, admin_id = admin_headers
        _task_with_approval(title="端到端任务", requested_by=admin_id)

        r = client.get("/api/approvals?status_filter=pending", headers=headers)
        assert r.status_code == 200, r.text
        rows = r.json()["approvals"]
        assert rows, "待批列表不该是空的"
        row = rows[0]
        assert row["requested_by_name"] == "admin", (
            f"发起人必须是人名, 不是裸 id。实际: {row!r}"
        )
        assert row["requested_by"] == admin_id, "原始 id 必须保留(审计/排障要用)"
        assert row["task_title"] == "端到端任务", (
            f"审批行必须带任务标题。实际: {row!r}"
        )

    def test_n5_actions_carry_approved_by_name(self, client, admin_headers):
        from app.tasks import repo

        headers, admin_id = admin_headers
        _tid, aid, _approval_id = _task_with_approval(requested_by="someone_else")
        repo.mark_action_approved(aid, approved_by=admin_id, approved_at="2026-10-30T00:00:00+00:00")

        r = client.get(f"/api/tasks/{_tid}/actions", headers=headers)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert rows, "动作账本不该是空的"
        assert rows[0]["approved_by_name"] == "admin", (
            f"审批人必须是人名, 不是裸 id。实际: {rows[0]!r}"
        )
        assert rows[0]["approved_by"] == admin_id, "原始 id 必须保留"

    def test_n5_events_carry_actor_name(self, client, admin_headers):
        from app.tasks import repo

        headers, admin_id = admin_headers
        tid, _aid, _approval_id = _task_with_approval()
        repo.compare_and_set_status(
            tid,
            from_status="PENDING",
            to_status="PLANNING",
            actor=f"user:{admin_id}",
            reason="人工推进",
        )

        r = client.get(f"/api/tasks/{tid}/events", headers=headers)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert rows, "事件列表不该是空的"
        assert rows[0]["actor_name"] == "admin", (
            f"操作者必须是人名, 不是 user:<id>。实际: {rows[0]!r}"
        )
        assert rows[0]["actor"] == f"user:{admin_id}", "原始 actor 必须保留"

    def test_n5_system_actor_is_translated(self, client, admin_headers):
        from app.tasks import repo

        headers, _admin_id = admin_headers
        tid, _aid, _approval_id = _task_with_approval()
        repo.compare_and_set_status(
            tid, from_status="PENDING", to_status="PLANNING", actor="system", reason="闸"
        )

        r = client.get(f"/api/tasks/{tid}/events", headers=headers)
        rows = r.json()
        assert rows[0]["actor_name"] == "系统", (
            f"system 是非人类行为体, 直译成「系统」。实际: {rows[0]!r}"
        )

    def test_n5_unresolvable_actor_is_none_not_a_guess(self, client, admin_headers):
        """⭐ 解析不出来 ⇒ *_name 是 None(原始值仍在)。

        界面据此回落到原始值 —— **不显示编出来的名字**。
        """
        from app.tasks import repo

        headers, _admin_id = admin_headers
        tid, _aid, _approval_id = _task_with_approval()
        repo.compare_and_set_status(
            tid, from_status="PENDING", to_status="PLANNING", actor="user:ghost_xyz", reason="?"
        )

        r = client.get(f"/api/tasks/{tid}/events", headers=headers)
        rows = r.json()
        assert rows[0]["actor_name"] is None, (
            f"认不出来的人不得被编一个名字。实际: {rows[0]!r}"
        )
        assert rows[0]["actor"] == "user:ghost_xyz", "原始值必须保留"


# ============================================================
# N6 —— G-19: 图谱的"全量"口径
# ============================================================


def _mock_driver(records, total):
    """造一个只回主查询 + 总数查询的假 session(记录里 dst_id=None ⇒ 不触发 dst 查询)。"""
    sess = MagicMock()
    main_run = MagicMock()
    main_run.__iter__.side_effect = lambda: iter(records)
    count_run = MagicMock()
    count_run.single.return_value = {"total": total}
    sess.run.side_effect = [main_run, count_run]
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    return driver, sess


class TestGraphTotalNodeCount:
    def test_n6_stats_carry_total_node_count(self):
        from app.kg import queries

        driver, _sess = _mock_driver(
            [{"src_id": "n1", "src_name": "支付网关", "src_labels": ["Product"], "dst_id": None,
              "rel_type": None}],
            total=1234,
        )
        with patch.object(queries, "get_neo4j_driver", return_value=driver):
            out = queries.get_graph_for_visualization(permitted_doc_ids=None, user_id="u1")

        stats = out["stats"]
        assert stats["node_count"] == 1, "node_count 是**实际加载**的节点数"
        assert stats["total_node_count"] == 1234, (
            f"total_node_count 必须是可见节点的真实总数。实际: {stats!r}"
        )
        assert stats["truncated"] is True, (
            f"总数 > 加载数 ⇒ 必须标出「截断了」。实际: {stats!r}"
        )

    def test_n6_not_truncated_when_all_loaded(self):
        from app.kg import queries

        records = [
            {"src_id": "n1", "src_name": "a", "src_labels": ["Product"], "dst_id": None,
             "rel_type": None},
            {"src_id": "n2", "src_name": "b", "src_labels": ["Product"], "dst_id": None,
             "rel_type": None},
        ]
        driver, _sess = _mock_driver(records, total=2)
        with patch.object(queries, "get_neo4j_driver", return_value=driver):
            out = queries.get_graph_for_visualization(permitted_doc_ids=None, user_id="u1")

        stats = out["stats"]
        assert stats["total_node_count"] == 2
        assert stats["truncated"] is False, f"全部加载完 ⇒ 不该说截断。实际: {stats!r}"

    def test_n6_total_is_none_when_count_fails(self):
        """⭐⭐ 总数算不出来 ⇒ **None**, 不是 0。

        0 会被界面读成"图谱是空的" —— 那正是"降级把故障伪装成正常"。
        """
        from app.kg import queries

        sess = MagicMock()
        main_run = MagicMock()
        main_run.__iter__.side_effect = lambda: iter([])
        sess.run.side_effect = [main_run, RuntimeError("Neo4j 不可达")]
        driver = MagicMock()
        driver.session.return_value.__enter__.return_value = sess

        with patch.object(queries, "get_neo4j_driver", return_value=driver):
            out = queries.get_graph_for_visualization(permitted_doc_ids=None, user_id="u1")

        stats = out["stats"]
        assert stats["total_node_count"] is None, (
            f"总数算不出来必须是 None(0 会被读成「图谱是空的」)。实际: {stats!r}"
        )
        assert stats["truncated"] is None, f"总数未知 ⇒ 截断与否也未知。实际: {stats!r}"

    def test_n6_total_uses_the_same_visibility_predicate(self):
        """⭐ 总数查询必须用**与主查询同一份**可见性谓词。

        换一套谓词 = 两个口径互相顶替(一个按权限过滤, 另一个不过滤)。
        """
        from app.kg import queries

        driver, sess = _mock_driver([], total=7)
        with patch.object(queries, "get_neo4j_driver", return_value=driver):
            queries.get_graph_for_visualization(permitted_doc_ids=["d1"], user_id="u1")

        count_cypher = sess.run.call_args_list[-1].args[0]
        assert "doc_id IN $permitted_doc_ids" in count_cypher, (
            f"总数查询必须带权限谓词, 实际: {count_cypher!r}"
        )
        assert "limit" not in count_cypher.lower(), (
            f"总数查询**不能**带 LIMIT(带了就还是截断后的数)。实际: {count_cypher!r}"
        )


# ============================================================
# N7 —— 跨源: 前端文案表覆盖后端取值全集
# ============================================================


def _frontend_label_keys(block_name: str) -> set[str]:
    """从 frontend/src/stores/workforce.ts 里读出某张文案表的键。"""
    src = (REPO_DIR / "frontend" / "src" / "stores" / "workforce.ts").read_text(encoding="utf-8")
    m = re.search(
        rf"export const {block_name}[^=]*=\s*\{{(.*?)\n\}}", src, re.S
    )
    assert m, f"前端源码里找不到 {block_name} 表"
    return set(re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:", m.group(1), re.M))


class TestFrontendLabelTablesCoverBackendVocabulary:
    def test_n7_action_status_labels_cover_every_backend_status(self):
        """⭐ 动作状态文案表必须覆盖后端 app/actions/bus.py 的**全部**状态常量。

        少一个, 那个状态就会以英文原样漏到界面上(而同表"风险"列已是中文)。
        """
        from app.actions import bus

        backend_statuses = {
            getattr(bus, name) for name in dir(bus) if name.startswith("STATUS_")
        }
        assert backend_statuses, "后端动作状态常量不该是空的"
        frontend_keys = _frontend_label_keys("ACTION_LABELS")
        missing = backend_statuses - frontend_keys
        assert not missing, (
            f"前端 ACTION_LABELS 漏了这些后端动作状态: {sorted(missing)} —— "
            f"它们会以英文原样漏到界面上"
        )

    def test_n7_source_labels_cover_every_backend_source(self):
        """⭐ 任务来源文案表必须覆盖后端**两个独立来源**给出的取值全集。

          · backend/app/api/tasks.py 的 CreateTaskRequest.source 描述(API 契约)
          · backend/scripts/dev/seed_demo_tasks.py 的 DEMO_SOURCE(演示夹具)
        """
        api_src = (BACKEND_DIR / "app" / "api" / "tasks.py").read_text(encoding="utf-8")
        m = re.search(r"source:\s*str\s*=\s*Field\([^)]*description=\"([^\"]+)\"", api_src)
        assert m, "后端 API 契约里找不到 source 的取值说明"
        sources = set(re.findall(r"[a-z_]+", m.group(1)))

        seed_src = (BACKEND_DIR / "scripts" / "dev" / "seed_demo_tasks.py").read_text(
            encoding="utf-8"
        )
        m2 = re.search(r"DEMO_SOURCE\s*=\s*\"([a-z_]+)\"", seed_src)
        assert m2, "演示种子脚本里找不到 DEMO_SOURCE"
        sources.add(m2.group(1))

        assert sources, "后端来源取值全集不该是空的"
        frontend_keys = _frontend_label_keys("SOURCE_LABELS")
        missing = sources - frontend_keys
        assert not missing, (
            f"前端 SOURCE_LABELS 漏了这些后端任务来源: {sorted(missing)} —— "
            f"它们会以英文原样漏到界面上"
        )
