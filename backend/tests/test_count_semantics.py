"""
================================================================
测试: 全站「计数 / 信号」口径 (2026-10-30 批次 8-L)
================================================================
为什么要有这一组:

  这一批是**逐个数一遍全站计数口径**的审查 —— 关注的是
  「界面声称的集合」与「后端真实统计的范围」是否一致。
  探针实测(backend/tests/zzprobe_counts.py, 收工后删)抓到 4 个真缺陷:

  ① 任务/审批徽标封顶在 50:
     GET /api/tasks 与 GET /api/approvals 都是 limit=50 的裸 list,
     响应体**没有 total** ⇒ 前端只能拿 .length 当"总数"
     ⇒ 真实 60 条时界面写「任务台 (50)」。
  ② trace「近 30 天」名不副实:
     trace 保留期只有 7 天(TRACE_RETENTION_DAYS), 30 天窗口里
     后 23 天**恒为空** ⇒ 面板写「近 30 天」是在撒谎。
  ③ 大盘「文档总数」两个口径:
     大盘走 COUNT(*) FROM documents(无权限过滤), 文档管理页走
     permitted 过滤 ⇒ 探针实测 大盘 4 / 文档页 3。
  ④ 大盘同屏三个"提问量"三个范围:
     KPI=全量 / 趋势=30 天 / 热点=LIMIT 5000 采样,
     而顶栏副标题声称「每 30 天滚动窗口」。

这一组钉住**修完之后**的契约:
  · tasks / approvals 端点必须返回 total(且与列表同过滤条件)
  · trace 窗口必须按保留期收敛, 且**把实际窗口下发**
  · 大盘文档数必须与文档管理页同集合(同一套**权限**过滤)
    —— ⚠️ 但**不按 status 过滤**: 失败文档要在"总数"里, 也要在
      「按状态」分布里看得见(否则一次导入失败在大盘上彻底隐身)
  · 大盘"提问量"必须同窗口, 且采样截断要如实告知
"""

import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 夹具
# ============================================================

@pytest.fixture
def iso_db():
    """⭐ 切片 5.5：隔离靠**换库**（`PG_DSN` → `<生产库名>_test`，见 tests/conftest.py）。

    ⇒ 这里**不再**造临时库文件 ⇒ 只做两件事:
      ① 确保参考数据（团队 / 角色 / 权限码）已 seed（`_ensure_tables` 幂等）；
      ② 保证业务表已就位（schema 归 Alembic，测试库由 conftest 建好 + 迁移过）。
    """
    from app.modules.admin import router as admin_api

    admin_api._ensure_tables()

    yield "pg://test"


def _seed_user(username: str, roles: list[str]) -> str:
    import uuid

    from app.modules.admin import router as admin_api

    admin_api._ensure_tables()
    uid = f"user_{uuid.uuid4().hex[:12]}"
    conn = admin_api._conn()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, FALSE, 'active', 'team_default', ?, ?)",
            # ⚠️ PG 的 must_change_password 是 boolean（写 0 会被拒）；
            #   created_at/updated_at 是 timestamptz ⇒ 必须带时区。
            (
                uid,
                username,
                "x",
                datetime.now(UTC),
                datetime.now(UTC),
            ),
        )
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _headers(uid: str, username: str, roles: list[str]) -> dict:
    from app.auth.jwt_handler import issue_access_token

    return {"Authorization": f"Bearer {issue_access_token(uid, username, roles)}"}


def _seed_tasks(count: int, employee_id: str = "hr_assistant") -> None:
    from app.agent.tasks import repo

    repo.ensure_schema()
    for i in range(count):
        repo.create_task(
            title=f"任务{i}", employee_id=employee_id, source="manual", created_by="u1",
        )


# ============================================================
# ① 任务 / 审批端点必须返回 total
# ============================================================

class TestTaskListTotal:
    """⭐ 徽标数必须是**总数**, 不是"这一页有几条"."""

    def test_total_is_reported_and_exceeds_page(self, iso_db):
        """真实 60 条 ⇒ 返回 50 行但 total 必须是 60."""
        _seed_tasks(60)
        from app.agent.tasks import repo

        rows = repo.list_tasks(limit=50)
        total = repo.count_tasks()
        assert len(rows) == 50, "列表本身应受 limit 约束"
        assert total == 60, f"total 应是真实总数 60, 实际 {total}"

    def test_total_respects_the_same_filter_as_the_list(self, iso_db):
        """⭐ total 与列表必须是**同一个集合** —— 否则两个数会互相顶替."""
        from app.agent.tasks import repo

        repo.ensure_schema()
        for i in range(5):
            repo.create_task(
                title=f"hr{i}", employee_id="hr_assistant", source="manual", created_by="u1",
            )
        for i in range(3):
            repo.create_task(
                title=f"it{i}", employee_id="it_support", source="manual", created_by="u1",
            )

        for emp in ("hr_assistant", "it_support"):
            rows = repo.list_tasks(employee_id=emp, limit=50)
            total = repo.count_tasks(employee_id=emp)
            assert total == len(rows), (
                f"employee_id={emp}: total({total}) 与列表条数({len(rows)}) 不一致 "
                "⇒ 两个数不是同一个集合"
            )

    def test_active_total_is_subset_of_total(self, iso_db):
        """非终态数必须 ≤ 总数 (两个数同源的基本自洽)."""
        _seed_tasks(5)
        from app.agent.tasks import repo

        assert repo.count_active_tasks() <= repo.count_tasks()


# ============================================================
# ①-bis 端点层的 total 下发（切片 1 已下线）
# ============================================================
#
# ⚠️⚠️ 切片 1: `/api/tasks` 与 `/api/approvals` 已被**停用闸门**关掉
#    （恒 503 + 迁移标记）⇒ 「端点必须下发 total」那几条 HTTP 用例
#    随被停用的功能一起下线，切片 3 恢复端点时随新实现重写。
#
#    ⇒ 但「total 是**真总数**而不是这一页的长度」这条语义**没丢**:
#      它由上面 `TestTaskListTotal` 的**数据层**用例
#      （repo.list_tasks / repo.count_tasks / repo.count_active_tasks）
#      原样守着 —— 那才是两个数的真相源。


class TestApprovalListTotal:
    """⭐「待我审批 N」也必须是总数."""

    def test_approval_total_respects_status_filter(self, iso_db):
        """⭐ total 必须按**与列表相同的 status**算 —— 否则"待批总数"是假的."""
        from app.agent.tasks import repo

        repo.ensure_schema()
        for i in range(3):
            tid = repo.create_task(
                title=f"审批{i}", employee_id="hr_assistant", source="manual", created_by="u1",
            )
            repo.create_approval(tid, i + 1, requested_by="u1")

        pending = repo.count_approvals(status="pending")
        all_rows = repo.count_approvals()
        assert pending == 3
        assert all_rows == 3


# ============================================================
# ② trace 窗口必须按保留期收敛并下发
# ============================================================

class TestTraceWindowHonesty:
    """⭐「近 30 天」必须是真的那个窗口."""

    def test_window_is_capped_by_retention(self, iso_db):
        """保留期 7 天 ⇒ 查 30 天的实际窗口是 7 天."""
        from app.config import settings
        from app.observability.tracer import effective_trace_window_days

        assert settings.TRACE_RETENTION_ENABLED is True
        assert effective_trace_window_days(30) == settings.TRACE_RETENTION_DAYS

    def test_window_equals_request_when_retention_disabled(self, iso_db, monkeypatch):
        """保留期关掉 ⇒ 数据不会过期 ⇒ 窗口就是请求的那个数."""
        from app.config import settings
        from app.observability import tracer

        monkeypatch.setattr(settings, "TRACE_RETENTION_ENABLED", False)
        assert tracer.effective_trace_window_days(30) == 30

    def test_window_never_exceeds_request(self, iso_db):
        """请求 3 天不该被放大成 7 天."""
        from app.observability.tracer import effective_trace_window_days

        assert effective_trace_window_days(3) <= 3

    def test_summary_reports_the_window_it_used(self, iso_db):
        """⭐ 聚合结果必须把**实际用的窗口**下发 —— 否则界面无从说真话."""
        from app.observability import tracer
        from app.storage import dbx

        conn = dbx.connect()
        try:
            conn.execute(
                "INSERT INTO agent_traces (run_id, kind, name, duration_ms, "
                "status, tokens_in, tokens_out, meta, created_at) "
                "VALUES ('r1','llm','x',10,'ok',1,1,'{}',?)",
                (datetime.now(UTC),),
            )
            conn.commit()
        finally:
            conn.close()

        out = tracer.aggregate_traces(days=30)
        assert "window_days" in out, "聚合结果必须带 window_days"
        assert out["window_days"] == tracer.effective_trace_window_days(30)

    def test_cost_breakdown_uses_the_same_window(self, iso_db):
        """⭐ 成本面板与引用面板同屏 ⇒ 两个 N 必须一致."""
        from app.observability import tracer

        summary = tracer.aggregate_traces(days=30)
        cost = tracer.aggregate_llm_cost(days=30)
        assert cost["days"] == summary["window_days"], (
            f"成本窗口 {cost['days']} 与引用窗口 {summary['window_days']} 不一致 "
            "⇒ 同屏两个「近 N 天」会打架"
        )

    def test_data_older_than_retention_is_not_counted(self, iso_db):
        """⭐ 保留期外的旧数据不该被算进"近 30 天"."""
        from app.observability import tracer
        from app.storage import dbx

        conn = dbx.connect()
        try:
            conn.execute(
                "INSERT INTO agent_traces (run_id, kind, name, duration_ms, "
                "status, tokens_in, tokens_out, meta, created_at) "
                "VALUES ('old','llm','x',10,'ok',1,1,'{}',?)",
                ((datetime.now(UTC) - timedelta(days=20)),),
            )
            conn.commit()
        finally:
            conn.close()

        out = tracer.aggregate_traces(days=30)
        assert out["runs"] == 0, (
            f"20 天前的数据不该出现在窗口里(实际窗口 {out['window_days']} 天), "
            f"实际 runs={out['runs']}"
        )


# ============================================================
# ③ 大盘文档数必须与文档管理页同集合
# ============================================================

def _seed_docs(rows: list[tuple]) -> None:
    """rows = [(id, name, status, chunk_count, doc_status, read_deny_user)]"""
    import json

    from app.storage import dbx

    conn = dbx.connect()
    try:
        for doc_id, name, status, chunks, doc_status, deny in rows:
            conn.execute(
                "INSERT INTO documents (id, name, type, size, chunk_count, "
                "entity_count, relation_count, status, created_at, doc_status, read_deny_user) "
                "VALUES (?, ?, 'pdf', 10, ?, 0, 0, ?, ?, ?, ?)",
                (
                    doc_id,
                    name,
                    chunks,
                    status,
                    datetime.now(UTC),
                    doc_status,
                    json.dumps(deny),
                ),
            )
        conn.commit()
    finally:
        conn.close()


class TestDashboardDocCount:
    """⭐ 同一产品不能有两个「文档总数」."""

    def test_doc_count_matches_documents_page(self, iso_db, monkeypatch):
        """⭐ 大盘的文档数必须与 GET /api/documents 对同一用户给出**同一个数**."""
        uid = _seed_user("dd_viewer", ["viewer"])
        _seed_docs(
            [
                ("pub0", "公开0", "ok", 5, "published", []),
                ("pub1", "公开1", "ok", 5, "published", []),
                ("priv", "私有", "ok", 5, "published", [uid]),
            ],
        )

        import app.modules.dashboard.router as dash
        from app.modules.documents import router as documents_api

        class _U:
            id = uid
            username = "dd_viewer"
            roles = ["viewer"]
            team_id = "team_default"

            def has_permission(self, _p: str) -> bool:
                return True

        dash_data = dash.get_dashboard_stats(_user=_U())

        app = FastAPI()
        app.include_router(documents_api.router)
        with TestClient(app) as client:
            r = client.get(
                "/api/documents", headers=_headers(uid, "dd_viewer", ["viewer"])
            )
            assert r.status_code == 200, r.text
            visible = r.json()["documents"]

        assert dash_data["kpi"]["doc_count"] == len(visible), (
            f"大盘 {dash_data['kpi']['doc_count']} vs 文档页 {len(visible)} "
            "⇒ 同一产品两个「文档总数」"
        )

    def test_failed_documents_are_counted_but_contribute_no_chunks(self, iso_db, monkeypatch):
        """⭐ 失败文档**计入**"文档总数", 但对"知识分片"贡献 0.

        ⚠️⚠️ 这条曾经写成"失败文档不该计入文档总数" —— 那个判断是**错的**,
          代价有两处:
            ① 大盘写「文档总数 3」而文档管理页列着 4 份
               ⇒ 同一产品两个同名不同义的「文档总数」(8-L 要消灭的正是它);
            ② doc_status 分布里**永远不可能出现"失败"**
               ⇒ 一次导入失败在大盘上变成了"这份文档不存在",
                  用户连"该去修"都不知道。
          ⇒ 失败文档确实在知识库里(带"失败"徽标), 就该计入总数;
            它对分片的贡献天然是 0(失败路径不写 chunk_count, 探针实测)。
        """
        uid = _seed_user("df_admin", ["admin"])
        _seed_docs(
            [
                ("ok0", "成功", "ok", 5, "published", []),
                ("err0", "失败", "error", 0, "published", []),
                ("proc0", "导入中", "processing", 0, "published", []),
                ("part0", "部分成功", "partial", 3, "published", []),
            ],
        )

        import app.modules.dashboard.router as dash

        class _U:
            id = uid
            username = "df_admin"
            roles = ["admin"]
            team_id = "team_default"

            def has_permission(self, _p: str) -> bool:
                return True

        data = dash.get_dashboard_stats(_user=_U())
        assert data["kpi"]["doc_count"] == 4, (
            f"4 份可见文档都该计入总数(实际 {data['kpi']['doc_count']})"
        )
        assert data["kpi"]["chunk_count"] == 8, (
            f"分片只该来自真正切出分片的文档(5+3=8), 实际 {data['kpi']['chunk_count']}"
        )

        # ⭐⭐ 失败与导入中必须在「按状态」分布里**看得见** ——
        #   否则一次导入失败在大盘上完全隐身, 用户没有抓手。
        status_counts = {x["status"]: x["count"] for x in data["doc_status"]}
        assert status_counts.get("error") == 1, (
            f"「按状态」分布里没有出现失败文档: {status_counts}"
        )
        assert status_counts.get("processing") == 1, (
            f"「按状态」分布里没有出现导入中的文档: {status_counts}"
        )

    def test_doc_breakdowns_share_the_same_set(self, iso_db, monkeypatch):
        """⭐ doc_types / doc_status / doc_count 必须同源 —— 否则加起来对不上."""
        uid = _seed_user("db_admin", ["admin"])
        _seed_docs(
            [
                ("a", "A", "ok", 5, "published", []),
                ("b", "B", "ok", 5, "published", []),
                ("c", "C", "error", 0, "published", []),
            ],
        )

        import app.modules.dashboard.router as dash

        class _U:
            id = uid
            username = "db_admin"
            roles = ["admin"]
            team_id = "team_default"

            def has_permission(self, _p: str) -> bool:
                return True

        data = dash.get_dashboard_stats(_user=_U())
        n = data["kpi"]["doc_count"]
        assert sum(x["count"] for x in data["doc_types"]) == n, "按格式分布与文档总数对不上"
        assert sum(x["count"] for x in data["doc_status"]) == n, "按状态分布与文档总数对不上"
        assert len(data["recent_docs"]) <= n, "最近导入不该超过文档总数"


# ============================================================
# ④ 大盘"提问量"必须同窗口
# ============================================================

class TestDashboardQuestionWindow:
    """⭐ 同屏三个"提问量"必须是同一个范围."""

    def test_question_count_and_trend_share_the_same_window(self, iso_db, monkeypatch):
        """⭐ KPI 提问数 == 趋势图 30 天窗口之和 —— 否则读者无从判断该信哪个."""
        from app.storage import dbx

        now = datetime.now(UTC)
        conn = dbx.connect()
        try:
            # ⭐ PG 的 messages 有**真外键**（conversation_id → conversations.id，
            #   ON DELETE CASCADE）—— SQLite 时代没开 PRAGMA foreign_keys ⇒
            #   那边可以直接插孤儿消息。这里必须先造出会话行。
            for cid in ("c0", "c1", "c2"):
                conn.execute(
                    "INSERT INTO conversations (id, title, user_id, created_at, updated_at) "
                    "VALUES (?, 't', 'u1', ?, ?)",
                    (cid, now, now),
                )
            for i, (cid, when) in enumerate([
                ("c0", now - timedelta(days=40)),   # 窗口外
                ("c1", now),
                ("c2", now),
            ]):
                conn.execute(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                    "VALUES (?, ?, 'user', ?, ?)",
                    (f"m{i}", cid, "提问", when),
                )
            conn.commit()
        finally:
            conn.close()

        import app.modules.dashboard.router as dash

        class _U:
            id = "u1"
            username = "probe"
            roles = ["admin"]

            def has_permission(self, _p: str) -> bool:
                return True

        data = dash.get_dashboard_stats(_user=_U())
        trend_sum = sum(t["count"] for t in data["trend"])
        assert data["kpi"]["question_count"] == trend_sum, (
            f"KPI 提问数 {data['kpi']['question_count']} 与趋势窗口和 {trend_sum} 不一致 "
            "⇒ 同屏两个「提问量」两个范围"
        )
        # ⭐⭐ 趋势图的**跨度**必须正好等于声称的窗口 ——
        #   趋势的数据受 cutoff 约束(所以只把 days 改大**看不出**差别),
        #   但图表的横轴会多出一段**空**日期 ⇒ 界面上就是"近 30 天"那张图
        #   铺着 45 天的刻度 ⇒ 读者会以为 45 天里都有数据。
        #   ⚠️ 这条断言是补出来的: 有一条变异("趋势图用了另一个窗口")
        #   实测**变绿** —— 因为它没破坏"数相等"这条性质, 只破坏了"跨度"。
        assert len(data["trend"]) == data["window_days"], (
            f"趋势图有 {len(data['trend'])} 天, 而声称的窗口是 {data['window_days']} 天 "
            "⇒ 横轴与窗口对不上"
        )

    def test_hot_sample_is_reported_and_truncation_is_flagged(self, iso_db, monkeypatch):
        """⭐ 采样上限 5000 被截断时必须**如实告知**."""
        from app.storage import dbx

        now = datetime.now(UTC)
        conn = dbx.connect()
        try:
            # ⭐ 同上: 先造会话行（PG 的 messages 有真外键）
            conn.execute(
                "INSERT INTO conversations (id, title, user_id, created_at, updated_at) "
                "VALUES ('c1', 't', 'u1', ?, ?)",
                (now, now),
            )
            rows = [
                (f"bulk{i}", "c1", "常规业务咨询内容", now - timedelta(seconds=i))
                for i in range(5001)
            ]
            # ⚠️ 逐行插（不用 executemany）: dbx 的批量接口在 PG 侧
            #   的语义与 sqlite3 不同 ⇒ 这里走最朴素的逐行, 5001 行够快。
            for row in rows:
                conn.execute(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                    "VALUES (?, ?, 'user', ?, ?)",
                    row,
                )
            conn.commit()
        finally:
            conn.close()

        import app.modules.dashboard.router as dash

        class _U:
            id = "u1"
            username = "probe"
            roles = ["admin"]

            def has_permission(self, _p: str) -> bool:
                return True

        data = dash.get_dashboard_stats(_user=_U())
        assert data["hot_sampled"] == 5000, f"采样数应是上限 5000, 实际 {data['hot_sampled']}"
        assert data["hot_truncated"] is True, "窗口内 5001 条 > 采样 5000 ⇒ 必须标记截断"
        assert data["window_question_count"] == 5001, (
            f"窗口内提问总数应是 5001, 实际 {data['window_question_count']}"
        )

    def test_window_metadata_is_published(self, iso_db, monkeypatch):
        """⭐ 前端要渲染"N 天"就必须有 window_days 这个字段."""
        import app.modules.dashboard.router as dash

        class _U:
            id = "u1"
            username = "probe"
            roles = ["admin"]

            def has_permission(self, _p: str) -> bool:
                return True

        data = dash.get_dashboard_stats(_user=_U())
        for key in ("window_days", "window_question_count", "hot_sampled", "hot_truncated"):
            assert key in data, f"大盘响应缺口径字段 {key}"
