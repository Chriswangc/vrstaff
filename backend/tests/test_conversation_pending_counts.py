"""
================================================================
测试: 会话列表接口的「挂起追问」聚合 (2026-10-30 批次 8-I)
================================================================
为什么要有这一组:

  侧栏顶部横幅写「有 N 个对话在等你补充信息」⇒ 用户读作**全部**等他补充的对话。
  而 8-I 探针实测 (backend/tests/zzprobe_pending.py):
    · admin 自己 60 条会话, 其中**排在第一页之外**的那 1 条 pending_interrupt=1
    · 第一页 50 行里 pending=True 的有 **0** 条
    · 响应顶层**没有任何** pending 聚合字段
  ⇒ 前端只能数**已加载的那一页** ⇒ 挂起会话排在第一页之外时
    **横幅整个不渲染** ⇒ 那条对话从此"半死不活" ——
    而这个横幅存在的理由正是让它可见。

  ⇒ 所以后端必须给出: **真总数**(pending_count) + **可跳过去的摘要**(pending_conversations)。

这一组钉住那个口径 —— 它是前端能不能说真话的前提。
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
    """直接建用户行并返回 id (与 test_conversation_owner_counts.py 同款做法)."""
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


def _seed_many(prefix: str, count: int, user_id, newest_first: bool = True) -> None:
    """造 count 条会话 —— 默认让**前面**的更新(排在列表前部), 后面的一条最旧。"""
    for i in range(count):
        if newest_first:
            day = 1 + (count - i) % 28
        else:
            day = 1 + i % 28
        _seed_conv(f"{prefix}{i:03d}", f"会话{i}", user_id, f"2026-05-{day:02d}T00:00:00")


# ============================================================
# 1. 核心: 排在第一页之外的挂起会话, **也要**被算出来
# ============================================================


def test_pending_beyond_first_page_is_still_reported(conv_client, tmp_db_path):
    """⭐⭐⭐ 挂起会话排在**第一页之外**时, 前端必须**依然知道**它。

    这正是 8-I 的缺陷现场: 第一页 50 行里 pending=True 的有 **0** 条
    ⇒ 前端数已加载的那一页 ⇒ 横幅**整个不出现**。
    ⇒ 后端必须给出**不受分页限制**的 pending_count。
    """
    admin_id = _seed_user("pc_admin", ["admin"])
    # 前 50 条是"新的", 后 10 条是"旧的"; 挂起的那条在最旧 ⇒ 落在第二页
    for i in range(50):
        _seed_conv(f"pc_new{i:03d}", f"新会话{i}", admin_id, f"2026-06-{i % 28 + 1:02d}T00:00:00")
    for i in range(10):
        pending = 1 if i == 9 else 0
        _seed_conv(f"pc_old{i:03d}", f"旧会话{i}", admin_id, f"2026-01-{i + 1:02d}T00:00:00", pending)

    token = _token(admin_id, "pc_admin", ["admin"])
    body = _list(conv_client, token, "?limit=50&offset=0")

    # 前置校验: 挂起那条**确实不在第一页里** —— 否则这条用例碰不到它要守的性质
    assert sum(1 for c in body["conversations"] if c.get("pending_interrupt")) == 0, (
        "夹具没造对 —— 挂起会话必须落在第一页之外, 否则测不到'分页外也要报'"
    )
    assert body["pending_count"] == 1, "挂起会话在第二页, 但 pending_count 必须是 1"
    assert [p["id"] for p in body["pending_conversations"]] == ["pc_old009"], (
        "摘要列表必须给出那条挂起会话的 id —— 前端要靠它跳过去"
    )


def test_pending_count_ignores_pagination(conv_client, tmp_db_path):
    """⭐ pending_count **不受分页限制** —— 这是它能当"总数"用的前提."""
    admin_id = _seed_user("pc_admin2", ["admin"])
    _seed_many("pc2_", 60, admin_id)
    _seed_conv("pc2_pending", "挂起的", admin_id, "2026-01-01T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin2", ["admin"])
    body = _list(conv_client, token, "?limit=1&offset=0")

    assert len(body["conversations"]) == 1
    assert body["pending_count"] == 1, "只返回 1 行, 但挂起总数必须是 1"


# ============================================================
# 2. 口径: 横幅说的是"等**我**补充"
# ============================================================


def test_other_users_pending_is_not_counted_for_admin(conv_client, tmp_db_path):
    """⭐⭐ **别人的挂起不算**admin 的 —— 横幅写的是"等**我**补充"。

    admin 看得见别人的会话(admin_flag=1) ⇒ 若只按可见范围过滤,
    admin 会看到"有 3 个对话在等你补充信息", 而那 3 条**根本不是等 admin 补的**
    ⇒ 用户点「去补充」跳过去也是别人的对话 ⇒ 又一处"显示与实际不符"。
    """
    admin_id = _seed_user("pc_admin3", ["admin"])
    viewer_id = _seed_user("pc_viewer3", ["viewer"])
    _seed_conv("pc3_mine", "我的挂起", admin_id, "2026-06-01T00:00:00", pending=1)
    _seed_conv("pc3_theirs", "别人的挂起", viewer_id, "2026-06-02T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin3", ["admin"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 1, "只算等 admin 自己补的那条"
    assert [p["id"] for p in body["pending_conversations"]] == ["pc3_mine"]


def test_normal_user_pending_count_only_own(conv_client, tmp_db_path):
    """普通用户: pending_count = 自己的挂起条数, 别人的看不见。"""
    viewer_id = _seed_user("pc_viewer4", ["viewer"])
    other_id = _seed_user("pc_other4", ["viewer"])
    _seed_conv("pc4_v1", "我的挂起1", viewer_id, "2026-06-01T00:00:00", pending=1)
    _seed_conv("pc4_v2", "我的挂起2", viewer_id, "2026-06-02T00:00:00", pending=1)
    _seed_conv("pc4_o", "别人的挂起", other_id, "2026-06-03T00:00:00", pending=1)

    token = _token(viewer_id, "pc_viewer4", ["viewer"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 2, "只算自己的两条"
    assert {p["id"] for p in body["pending_conversations"]} == {"pc4_v1", "pc4_v2"}


def test_unowned_pending_not_counted_for_normal_user(conv_client, tmp_db_path):
    """⭐⭐⭐ 无归属的挂起会话对普通用户**不可见** ⇒ **不能**计入。

    ⚠️ 这是 8-H 踩过的同款坑(others_count 被减成负数):
    产品的归属口径是「缺省即自己」, 但**可见范围**对普通用户是 `user_id = ?`
    ⇒ 无归属那条普通用户**根本看不到** ⇒ 若计入, 横幅会写"有 1 个"
    而用户永远找不到那条 ⇒ 显示与实际不符。
    ⇒ 口径必须**可见范围 × 归属**两个条件**复合**。
    """
    viewer_id = _seed_user("pc_viewer5", ["viewer"])
    _seed_conv("pc5_v", "我的挂起", viewer_id, "2026-06-01T00:00:00", pending=1)
    _seed_conv("pc5_orphan", "无归属挂起", None, "2026-06-02T00:00:00", pending=1)

    token = _token(viewer_id, "pc_viewer5", ["viewer"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 1, "不可见的无归属挂起不能算进去"
    assert [p["id"] for p in body["pending_conversations"]] == ["pc5_v"]


def test_admin_counts_unowned_pending_as_own(conv_client, tmp_db_path):
    """admin 看得见无归属会话 ⇒ 按「缺省即自己」它算 admin 的。"""
    admin_id = _seed_user("pc_admin6", ["admin"])
    _seed_conv("pc6_orphan", "无归属挂起", None, "2026-06-01T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin6", ["admin"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 1, "admin 看得见 ⇒ 缺省即自己 ⇒ 算它的"
    assert [p["id"] for p in body["pending_conversations"]] == ["pc6_orphan"]


# ============================================================
# 3. 摘要列表的形状与上限
# ============================================================


def test_no_pending_gives_zero_and_empty_list(conv_client, tmp_db_path):
    """没有挂起时: 计数必须是 0、列表必须为空(不是 null —— 前端要直接 .length)."""
    admin_id = _seed_user("pc_admin7", ["admin"])
    _seed_many("pc7_", 3, admin_id)

    token = _token(admin_id, "pc_admin7", ["admin"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 0
    assert body["pending_conversations"] == []


def test_pending_summary_is_ordered_by_updated_at_desc(conv_client, tmp_db_path):
    """⭐ 摘要列表按 **updated_at DESC** 排 ⇒ 前端跳过去的是**最近**那条。

    ⚠️ 与列表同序 ⇒ 与旧行为(跳已加载列表里的第一条)一致 ⇒ 用户看到的还是同一条。
    """
    admin_id = _seed_user("pc_admin8", ["admin"])
    _seed_conv("pc8_old", "早的挂起", admin_id, "2026-01-01T00:00:00", pending=1)
    _seed_conv("pc8_mid", "中的挂起", admin_id, "2026-03-01T00:00:00", pending=1)
    _seed_conv("pc8_new", "晚的挂起", admin_id, "2026-06-01T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin8", ["admin"])
    body = _list(conv_client, token)

    assert [p["id"] for p in body["pending_conversations"]] == ["pc8_new", "pc8_mid", "pc8_old"]


def test_pending_summary_is_capped_but_count_is_not(conv_client, tmp_db_path):
    """⭐ 摘要列表有上限(**20**), 但 **pending_count 仍是真总数**。

    ⇒ 挂起 25 条时: 横幅写 25(真), 跳转目标来自列表第一条(能跳) ⇒ 两边都不说谎。

    ⚠️⚠️ 上限**写字面量 20**, 不 import 产品里的常量 ——
    那样就成了"产品写 20 ⇒ 断言写 20 ⇒ 断言自己" ⇒ 上限改成 5 守卫照样绿
    ⇒ **那条性质就没人守了**(这正是本仓库反复踩的坑: 断言自己)。
    """
    admin_id = _seed_user("pc_admin9", ["admin"])
    for i in range(25):
        _seed_conv(f"pc9_{i:03d}", f"挂起{i}", admin_id, f"2026-06-{i + 1:02d}T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin9", ["admin"])
    body = _list(conv_client, token)

    assert body["pending_count"] == 25, "真总数不能被上限截断"
    assert len(body["pending_conversations"]) == 20, "摘要列表被截断到 20 条"


def test_pending_summary_rows_carry_what_the_frontend_needs(conv_client, tmp_db_path):
    """⭐ 摘要行必须带齐前端补行所需的字段(id/标题/时间/消息数/归属)。

    ⚠️ 前端要把这条补进列表才能"跳过去"(否则 fetchMessages 直接 return ⇒ 空白),
    ⇒ 字段缺一个, 补出来的行就不合法。
    """
    admin_id = _seed_user("pc_admin10", ["admin"])
    _seed_conv("pc10_pending", "挂起的", admin_id, "2026-06-01T00:00:00", pending=1)

    token = _token(admin_id, "pc_admin10", ["admin"])
    body = _list(conv_client, token)

    row = body["pending_conversations"][0]
    assert row["id"] == "pc10_pending"
    assert row["title"] == "挂起的"
    assert row["created_at"]
    assert row["updated_at"]
    assert row["pending_interrupt"] is True, "必须是 bool(前端按真值判挂起态)"
    assert "message_count" in row
    assert "owner_id" in row, "归属要带 —— 前端据此判断是不是自己的"
