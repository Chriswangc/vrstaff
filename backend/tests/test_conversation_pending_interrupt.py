"""
================================================================
测试: 会话「挂起追问」标记 (D-8 · 2026-10-29)
================================================================
这个守卫守的是 8-E 浏览器级实测抓到的真缺陷:

  后端 HITL 语义是「pending ⇒ 下一条消息走 Command(resume)」——
  也就是**发到这条会话的下一条消息**会被当成「对追问的补充信息」。
  ⇒ 前端一旦自动选中这条挂起会话, 用户在**任何别的上下文**
    (员工工作台 / 换个话题)问的任何问题都会被吞成旧追问的回复。

  修法 (方案 A): 后端在会话列表里暴露 pending_interrupt 标记,
  前端加载时不自动选中带标记的会话。

本文件守**后端契约**那一半:
  ① conversations 表有 pending_interrupt 列 (且老库迁移会补上)
  ② set_pending_interrupt() 写得进 / 清得掉
  ③ 列表接口把标记以 **bool** 暴露出去 (不是 0/1 —— 前端 if 判断会踩)
  ④ chat.py 在「真的挂起」时置位、在「这一轮跑完」时清零

⚠️ 为什么 ④ 是**源码断言**而不是行为断言:
  真的跑一遍"发消息 → 图挂起 → 列表带标记"需要整套图 + 假 LLM,
  那是**浏览器级**测试的地盘 (frontend/e2e/hitl.spec.ts)。
  这条守的是"两处调用点不许消失", 与那条效果断言互补。
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 夹具
# ============================================================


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
    """直接建用户行并返回 id (与 test_conversation_pagination.py 同款做法)."""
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
        # ⚠️ 必须同时写 user_roles: 权限来自查库, 不看 JWT 里的 roles
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _seed_conv(cid: str, title: str, user_id: str) -> None:
    from app.api.conversation import ensure_conversation

    ensure_conversation(cid, title, user_id=user_id)


def _list(client: TestClient, token: str) -> dict:
    r = client.get("/api/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return r.json()


# ============================================================
# ① schema
# ============================================================


def test_schema_has_pending_interrupt_column(tmp_db_path):
    """conversations 表必须有 pending_interrupt 列 (默认 0 = 不是挂起态)."""
    from app.api import conversation

    conversation.ensure_db()
    cols = conversation.get_db().execute("PRAGMA table_info(conversations)").fetchall()
    names = [c[1] for c in cols]
    assert "pending_interrupt" in names, (
        f"conversations 表缺 pending_interrupt 列 ⇒ 列表接口没法告诉前端"
        f"「这条在等你补充」⇒ 前端就会自动选中它 ⇒ D-8 复发。现有列: {names}"
    )


def test_migration_adds_pending_interrupt_to_old_db(tmp_db_path):
    """老库(无该列)迁移后要补上 —— 否则升级上来的用户直接崩。"""
    import sqlite3 as _sqlite3

    conn = _sqlite3.connect(str(tmp_db_path))
    conn.execute("""CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        user_id TEXT,
        created_at TEXT,
        updated_at TEXT
    )""")
    conn.commit()
    conn.close()

    from app.api import conversation

    conversation._conn_mgr.reset_for_tests()
    conversation.ensure_db()
    cols = conversation.get_db().execute("PRAGMA table_info(conversations)").fetchall()
    assert "pending_interrupt" in [c[1] for c in cols]


# ============================================================
# ② set_pending_interrupt
# ============================================================


def test_set_pending_interrupt_true_then_false(tmp_db_path):
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c1", title="排障")
    conversation.set_pending_interrupt("c1", True)
    assert conversation._read_pending_interrupt("c1") is True

    conversation.set_pending_interrupt("c1", False)
    assert conversation._read_pending_interrupt("c1") is False


def test_set_pending_interrupt_is_idempotent(tmp_db_path):
    """重复置位/清零不能报错, 也不能把行搞没。"""
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c2", title="排障")
    conversation.set_pending_interrupt("c2", True)
    conversation.set_pending_interrupt("c2", True)
    assert conversation._read_pending_interrupt("c2") is True
    conversation.set_pending_interrupt("c2", False)
    conversation.set_pending_interrupt("c2", False)
    assert conversation._read_pending_interrupt("c2") is False
    assert conversation.get_db().execute(
        "SELECT COUNT(*) FROM conversations WHERE id=?", ("c2",)
    ).fetchone()[0] == 1


def test_get_pending_interrupt_default_false(tmp_db_path):
    """没置过位的老会话必须读成 False (而不是 None / 抛错)."""
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c3", title="普通会话")
    assert conversation._read_pending_interrupt("c3") is False


def test_get_pending_interrupt_unknown_id(tmp_db_path):
    """查一个不存在的会话 ⇒ False, 不抛异常 (列表里可能有刚被删的会话)."""
    from app.api import conversation

    conversation.ensure_db()
    assert conversation._read_pending_interrupt("nope") is False


# ============================================================
# ③ 列表接口暴露标记
# ============================================================


def test_list_exposes_pending_interrupt_as_bool(conv_client, tmp_db_path):
    """⭐ 标记必须以 **bool** 暴露 —— 0/1 会让前端 `if (c.pending_interrupt)`
    虽然也成立, 但 JSON 里混着数字会让"字段有没有"这种判断变得含糊。"""
    from app.api import conversation

    uid = _seed_user("pi_admin", ["admin"])
    _seed_conv("c1", "排障会话", uid)
    conversation.set_pending_interrupt("c1", True)

    from app.auth.jwt_handler import issue_access_token

    token = issue_access_token(uid, "pi_admin", ["admin"])
    data = _list(conv_client, token)
    row = next(c for c in data["conversations"] if c["id"] == "c1")
    assert row["pending_interrupt"] is True
    assert isinstance(row["pending_interrupt"], bool)


def test_list_pending_interrupt_defaults_false(conv_client, tmp_db_path):
    uid = _seed_user("pi_admin2", ["admin"])
    _seed_conv("c2", "普通会话", uid)

    from app.auth.jwt_handler import issue_access_token

    token = issue_access_token(uid, "pi_admin2", ["admin"])
    data = _list(conv_client, token)
    row = next(c for c in data["conversations"] if c["id"] == "c2")
    assert row["pending_interrupt"] is False


def test_list_exposes_pending_flag_per_conversation(conv_client, tmp_db_path):
    """⭐ 每条会话各带各的标记 —— 不能整批一个值。"""
    from app.api import conversation

    uid = _seed_user("pi_admin3", ["admin"])
    _seed_conv("c3", "挂起的", uid)
    _seed_conv("c4", "正常的", uid)
    conversation.set_pending_interrupt("c3", True)

    from app.auth.jwt_handler import issue_access_token

    token = issue_access_token(uid, "pi_admin3", ["admin"])
    data = _list(conv_client, token)
    by_id = {c["id"]: c for c in data["conversations"]}
    assert by_id["c3"]["pending_interrupt"] is True
    assert by_id["c4"]["pending_interrupt"] is False


# ============================================================
# ④ chat.py 接线 (源码断言 —— 效果断言在浏览器级)
# ============================================================


def test_chat_wires_pending_flag_both_directions():
    """chat.py 必须两处都接: 挂起时置位, 跑完时清零。

    ⚠️ 少任何一处都会留下"挂起标记永不消失/永不出现"的谎:
      · 只置位不清零 ⇒ 用户答完了, 侧栏还挂着"等你补充" ⇒ 徽标在骗人
      · 只清零不置位 ⇒ 前端永远不知道哪条在等他 ⇒ 自动选中照旧 ⇒ D-8 复发

    ⭐ 用 AST 找调用点, 不做字符串匹配:
      真实写法是 `asyncio.to_thread(set_pending_interrupt, conversation_id, True)`
      —— 字符串匹配会随写法微调(加个关键字参数/换个线程包装)就失效,
      那种守卫守的是"写法"而不是"行为"。
      ⇒ 这里只断言**语义**: 有没有把 True 传进去、有没有把 False 传进去。
    """
    import ast
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "api" / "chat.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(src)

    found: list[bool] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        # 匹配 `set_pending_interrupt(...)` 与 `to_thread(set_pending_interrupt, ..., True)`
        func = node.func
        name = getattr(func, "id", None) or getattr(func, "attr", None)
        args = list(node.args)
        if name == "set_pending_interrupt":
            pass
        elif name == "to_thread" and args and getattr(args[0], "id", None) == (
            "set_pending_interrupt"
        ):
            args = args[1:]
        else:
            continue
        # 找那个字面量布尔参数 (True / False)
        for a in args:
            if isinstance(a, ast.Constant) and isinstance(a.value, bool):
                found.append(a.value)

    assert found.count(True) == 1, (
        "chat.py 缺少「挂起时置位(True)」的调用点(或出现了多处) ⇒ "
        "列表里永远没有挂起标记 ⇒ 前端无从避开它 ⇒ D-8 复发。"
        f"当前找到的布尔实参: {found}"
    )
    assert found.count(False) == 1, (
        "chat.py 缺少「这一轮跑完时清零(False)」的调用点(或出现了多处) ⇒ "
        "用户答完了侧栏还挂着「等你补充」。"
        f"当前找到的布尔实参: {found}"
    )
    # ⭐⭐ 为什么判据是"**恰好一次**"而不是"存在一个":
    #   实测踩过 —— 清零点原本写了两处(主路径 + 无 checkpointer 分支),
    #   判据写成"存在 False 实参"时, 变异删掉主路径那一处, 另一处照样
    #   被找到 ⇒ 守卫**全绿** ⇒ 它其实什么都没守。
    #   ⇒ 判据必须**唯一**: 多一处就多一份"删了也没人发现"的盲区。
    #   (清零点已经收敛成一处, 见 chat.py 里的说明。)
