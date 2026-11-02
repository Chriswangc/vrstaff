"""
================================================================
测试: 会话列表接口的**搜索** (2026-10-30 批次 8-K)
================================================================
为什么要有这一组:

  侧栏搜索框写「搜索历史会话」⇒ 用户读作**我能搜到我所有的会话**。
  而旧实现是**前端**对**已加载的那一页**(≤50)做的客户端过滤
  ⇒ 排在第一页之外的会话**根本搜不到** ⇒ 用户以为对话丢了。

  ⭐ 探针实测(backend/tests/zzprobe_search.py, 收工后删):
    · 第一页 50 行里含关键字的标题 = **0** 条(目标那条排在第 56 位);
    · 带 `?q=` 的请求 **HTTP 200**, 返回**同样** 50 行、**同样** total=60
      ⇒ 后端**完全不认识**搜索参数(FastAPI 静默忽略未知参数)。

这一组钉住四件事:
  ① 搜索必须**覆盖全部可见行**(不受分页限制);
  ② 搜索时**三个计数也必须过滤**(否则界面写"命中 3 条"而实际命中 30 条);
  ③ 通配符必须被**转义**(搜 "100%" 不能命中 "1000");
  ④ 挂起横幅的 pending_count 是**全局**信号 ⇒ **不受** q 影响。
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def conv_client(tmp_db_path):
    """最小 FastAPI 子应用, 仅挂 conversation 路由."""
    from app.api import conversation as conversation_api

    conversation_api._db_initialized = False
    conversation_api._conn_mgr.reset_for_tests()

    app = FastAPI()
    app.include_router(conversation_api.router)
    with TestClient(app) as client:
        yield client


def _seed_user(username: str, roles: list[str]) -> str:
    import uuid

    from app.api import admin as admin_api

    admin_api._ensure_tables()
    uid = f"user_{uuid.uuid4().hex[:12]}"
    conn = admin_api._conn()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, 0, 'active', ?, ?, ?)",
            (uid, username, "x", "team_default", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
        )
        # ⚠️ 必须同时写 user_roles 关联: 权限来自查库, 不看 JWT 里的 roles
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _seed_conv(cid: str, title: str, user_id, updated_at: str, pending: int = 0) -> None:
    from app.api.conversation import ensure_conversation, get_db

    ensure_conversation(cid, title, user_id=user_id)
    conn = get_db()
    try:
        conn.execute(
            "UPDATE conversations SET updated_at=?, pending_interrupt=? WHERE id=?",
            (updated_at, pending, cid),
        )
        conn.commit()
    finally:
        conn.close()


def _token(uid: str, username: str, roles: list[str]) -> str:
    from app.auth.jwt_handler import issue_access_token

    return issue_access_token(uid, username, roles)


def _list(client: TestClient, token: str, query: str = "") -> dict:
    r = client.get(f"/api/conversations{query}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    return r.json()


def _seed_60_with_keyword(admin_id: str, keyword: str, target_index: int = 55) -> None:
    """造 60 条会话, 其中第 target_index 条的标题含 keyword.

    ⚠️ updated_at **递减** ⇒ 最新的排最前 ⇒ target_index=55 落在第一页(50)之外。
    """
    for i in range(60):
        title = f"第{i}条会话" + (f"-{keyword}" if i == target_index else "")
        _seed_conv(f"sk_{i:03d}", title, admin_id, f"2026-01-01T00:00:{59 - i:02d}")


# ============================================================
# 1. ⭐⭐⭐ 搜索必须**覆盖全部可见行**(不受分页限制)
# ============================================================


def test_search_finds_conversation_beyond_first_page(conv_client, tmp_db_path):
    """⭐⭐⭐ 核心: 目标那条排在第 56 位(第一页之外) ⇒ 搜得到."""
    admin_id = _seed_user("sk_admin1", ["admin"])
    _seed_60_with_keyword(admin_id, "zebrafish")

    token = _token(admin_id, "sk_admin1", ["admin"])
    body = _list(conv_client, token, "?q=zebrafish")

    titles = [c["title"] for c in body["conversations"]]
    assert any("zebrafish" in t for t in titles), (
        f"搜不到第一页之外的那条 —— 用户以为对话丢了。实得: {titles}"
    )
    assert len(body["conversations"]) == 1, "只该有 1 条命中"


def test_search_does_not_break_pagination_ordering(conv_client, tmp_db_path):
    """⭐ 搜索后仍按 updated_at DESC 排(与不搜索时同序)."""
    admin_id = _seed_user("sk_admin2", ["admin"])
    for i in range(10):
        _seed_conv(f"sk2_{i:03d}", f"报销流程{i}", admin_id, f"2026-01-01T00:00:{59 - i:02d}")

    token = _token(admin_id, "sk_admin2", ["admin"])
    body = _list(conv_client, token, "?q=报销")

    titles = [c["title"] for c in body["conversations"]]
    assert titles == [f"报销流程{i}" for i in range(10)], f"顺序变了: {titles}"


# ============================================================
# 2. ⭐⭐ 搜索时**三个计数**也必须过滤
# ============================================================


def test_counts_follow_the_search_filter(conv_client, tmp_db_path):
    """⭐⭐ 搜索时 total / mine_count / others_count 必须都是**命中数**.

    ⚠️ 不然界面会写「我的会话 (61)」而实际只命中 2 条 ⇒ 又一处"显示与实际不符"
    (前端旧实现是"数已加载页里的命中行" ⇒ 同样是说谎, 只是范围不同)。
    """
    admin_id = _seed_user("sk_admin3", ["admin"])
    viewer_id = _seed_user("sk_viewer3", ["viewer"])
    for i in range(60):
        title = f"我的会话{i}" + ("-报销" if i < 2 else "")
        _seed_conv(f"sk3_{i:03d}", title, admin_id, f"2026-01-01T00:00:{59 - i:02d}")
    for i in range(10):
        title = f"他人会话{i}" + ("-报销" if i < 3 else "")
        _seed_conv(f"sk3v_{i:03d}", title, viewer_id, f"2026-02-01T00:00:{59 - i:02d}")

    token = _token(admin_id, "sk_admin3", ["admin"])
    body = _list(conv_client, token, "?q=报销")

    assert body["total"] == 5, f"命中数(2 自己 + 3 别人) 应为 5, 实得 {body['total']}"
    assert body["mine_count"] == 2, f"我名下命中 2 条, 实得 {body['mine_count']}"
    assert body["others_count"] == 3, f"别人名下命中 3 条, 实得 {body['others_count']}"
    assert body["mine_count"] + body["others_count"] == body["total"]


def test_empty_query_keeps_original_behavior(conv_client, tmp_db_path):
    """⭐ 空搜索 ⇒ **完全不过滤**(与 8-H/8-I 的口径逐字一致, 老前端不受影响)."""
    admin_id = _seed_user("sk_admin4", ["admin"])
    _seed_60_with_keyword(admin_id, "zebrafish")

    token = _token(admin_id, "sk_admin4", ["admin"])
    body = _list(conv_client, token, "")

    assert len(body["conversations"]) == 50, "空搜索仍只给一页"
    assert body["total"] == 60, "空搜索的 total 是全部可见行数"
    assert body["mine_count"] == 60


# ============================================================
# 3. ⭐⭐ 通配符必须被**转义**
# ============================================================


def test_wildcards_in_query_are_escaped(conv_client, tmp_db_path):
    """⭐⭐ 搜 `100%` 必须只命中字面量 "100%", **不能**命中 "1000".

    ⚠️ 不转义的话 `%` 是 LIKE 的通配符 ⇒ 搜"100%"会命中"1000"、"1001"…
    ⇒ 搜出来的东西**与用户要的完全无关** —— 而界面**不会报错**。
    """
    admin_id = _seed_user("sk_admin5", ["admin"])
    _seed_conv("sk5_literal", "预算 100% 说明", admin_id, "2026-01-01T00:00:10")
    _seed_conv("sk5_other", "预算 1000 说明", admin_id, "2026-01-01T00:00:09")
    _seed_conv("sk5_under", "预算 100_1 说明", admin_id, "2026-01-01T00:00:08")

    token = _token(admin_id, "sk_admin5", ["admin"])
    body = _list(conv_client, token, "?q=100%25")  # %25 = URL 编码后的 %

    titles = [c["title"] for c in body["conversations"]]
    assert titles == ["预算 100% 说明"], f"通配符没被转义 ⇒ 搜出了无关的: {titles}"


def test_underscore_in_query_is_escaped(conv_client, tmp_db_path):
    """⭐ `_` 也是 LIKE 通配符 ⇒ 同样必须被转义."""
    admin_id = _seed_user("sk_admin6", ["admin"])
    _seed_conv("sk6_literal", "编号 A_B", admin_id, "2026-01-01T00:00:10")
    _seed_conv("sk6_other", "编号 AxB", admin_id, "2026-01-01T00:00:09")

    token = _token(admin_id, "sk_admin6", ["admin"])
    body = _list(conv_client, token, "?q=A_B")

    titles = [c["title"] for c in body["conversations"]]
    assert titles == ["编号 A_B"], f"下划线没被转义 ⇒ 搜出了无关的: {titles}"


# ============================================================
# 4. ⭐⭐ 挂起横幅是**全局**信号 ⇒ 不受 q 影响
# ============================================================


def test_pending_count_is_not_affected_by_query(conv_client, tmp_db_path):
    """⭐⭐ 横幅说的是"有 N 个对话在等你补充信息"(**全局**信号), 与当前搜索无关.

    ⚠️ 而且「去补充」要跳的那条**未必匹配**当前关键词
    ⇒ 过滤掉它反而**跳不过去** ⇒ pending_* 必须保持**未过滤**。
    """
    admin_id = _seed_user("sk_admin7", ["admin"])
    _seed_60_with_keyword(admin_id, "zebrafish")
    _seed_conv("sk7_pending", "挂起的那条", admin_id, "2026-01-01T00:00:01", pending=1)

    token = _token(admin_id, "sk_admin7", ["admin"])
    body = _list(conv_client, token, "?q=zebrafish")

    assert body["pending_count"] == 1, "挂起数是全局的 ⇒ 搜索时也必须是 1"
    assert len(body["pending_conversations"]) == 1, "摘要也不该被搜索过滤掉"
    assert body["pending_conversations"][0]["id"] == "sk7_pending"


# ============================================================
# 5. ⭐ 可见范围: 搜不到**看不见**的会话
# ============================================================


def test_search_respects_visibility_scope(conv_client, tmp_db_path):
    """⭐ 普通用户搜**别人**的会话 ⇒ 搜不到(不可见的东西不能算).

    ⚠️ 种子命名必须**按请求者的视角**命名, 否则断言会写反:
      「我的 / 别人的」这种相对命名在两个用户之间是**歧义源**
      (本条初版就踩了: admin 拥有"我的报销单"、viewer 拥有"别人的报销单",
       断言却按 viewer 视角期待"我的报销单" ⇒ 守卫红, 但产品是对的)。
    ⇒ 一律用**角色名**命名: "viewer的…" / "admin的…"。
    """
    admin_id = _seed_user("sk_admin8", ["admin"])
    viewer_id = _seed_user("sk_viewer8", ["viewer"])
    _seed_conv("sk8_admin_owned", "admin的报销单", admin_id, "2026-01-01T00:00:10")
    _seed_conv("sk8_viewer_owned", "viewer的报销单", viewer_id, "2026-01-01T00:00:09")

    token = _token(viewer_id, "sk_viewer8", ["viewer"])
    body = _list(conv_client, token, "?q=报销")

    titles = [c["title"] for c in body["conversations"]]
    assert titles == ["viewer的报销单"], f"普通用户搜到了别人的会话: {titles}"
    assert body["total"] == 1
    assert body["others_count"] == 0, "普通用户看不见别人的 ⇒ 别人的命中数不该算进来"


def test_search_is_case_insensitive_for_ascii(conv_client, tmp_db_path):
    """⭐ 英文标题大小写不敏感(SQLite LIKE 对 ASCII 默认不区分大小写)."""
    admin_id = _seed_user("sk_admin9", ["admin"])
    _seed_conv("sk9", "ZebraFish Report", admin_id, "2026-01-01T00:00:10")

    token = _token(admin_id, "sk_admin9", ["admin"])
    body = _list(conv_client, token, "?q=zebrafish")

    assert len(body["conversations"]) == 1, "大小写不同就该搜不到 ⇒ 搜索太严了"
