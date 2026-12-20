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
  ① conversations 表有 pending_interrupt 列 (⭐ 切片 5.3 后由 **Alembic** 建,
     不再由业务代码"发现缺列就 ALTER TABLE 补齐" —— 那样就有第二份 schema 真相源)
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


# ⚠️ 种子助手直连 PG（SQLite 时代的 admin_api._conn() 写在别的库里 ⇒ 鉴权查不到人）
from tests._conv_pg import _isolate_conv_pg, conv_pg_dsn  # noqa: F401
from tests._conv_pg import seed_conv as _seed_conv
from tests._conv_pg import seed_user as _seed_user

# ============================================================
# 夹具
# ============================================================


@pytest.fixture
def conv_client():
    """最小 FastAPI 子应用, 仅挂 conversation 路由."""
    from app.modules.conversation import router as conversation_api

    conversation_api._db_initialized = False
    conversation_api._conn_mgr.reset_for_tests()

    app = FastAPI()
    app.include_router(conversation_api.router)
    with TestClient(app) as client:
        yield client


def _list(client: TestClient, token: str) -> dict:
    r = client.get("/api/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return r.json()


# ============================================================
# ① schema
# ============================================================


def _column_names(table: str) -> set[str]:
    """PG 里某张表的列名集合（schema 的真相源 = Alembic）。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            (table,),
        ).fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows}


def test_schema_has_pending_interrupt_column():
    """conversations 表必须有 pending_interrupt 列 (默认 FALSE = 不是挂起态).

    ⭐ 切片 5.3: 这一列由 **Alembic** 建（backend/alembic/versions/0001_baseline.py），
      不再由业务代码"发现缺列就 ALTER TABLE 补齐" —— 那样就出现了第二份 schema 真相源。
    """
    assert "pending_interrupt" in _column_names("conversations"), (
        "conversations 表缺 pending_interrupt 列 ⇒ 列表接口没法告诉前端"
        "「这条在等你补充」⇒ 前端就会自动选中它 ⇒ D-8 复发。"
    )


# ============================================================
# ② set_pending_interrupt
# ============================================================


def test_set_pending_interrupt_true_then_false():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c1", title="排障")
    conversation.set_pending_interrupt("c1", True)
    assert conversation._read_pending_interrupt("c1") is True

    conversation.set_pending_interrupt("c1", False)
    assert conversation._read_pending_interrupt("c1") is False


def test_set_pending_interrupt_is_idempotent():
    """重复置位/清零不能报错, 也不能把行搞没。"""
    from app.modules.conversation import router as conversation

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


def test_get_pending_interrupt_default_false():
    """没置过位的老会话必须读成 False (而不是 None / 抛错)."""
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c3", title="普通会话")
    assert conversation._read_pending_interrupt("c3") is False


def test_get_pending_interrupt_unknown_id():
    """查一个不存在的会话 ⇒ False, 不抛异常 (列表里可能有刚被删的会话)."""
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    assert conversation._read_pending_interrupt("nope") is False


# ============================================================
# ③ 列表接口暴露标记
# ============================================================


def test_list_exposes_pending_interrupt_as_bool(conv_client):
    """⭐ 标记必须以 **bool** 暴露 —— 0/1 会让前端 `if (c.pending_interrupt)`
    虽然也成立, 但 JSON 里混着数字会让"字段有没有"这种判断变得含糊。"""
    from app.modules.conversation import router as conversation

    uid = _seed_user("pi_admin", ["admin"])
    _seed_conv("c1", "排障会话", uid)
    conversation.set_pending_interrupt("c1", True)

    from app.auth.jwt_handler import issue_access_token

    token = issue_access_token(uid, "pi_admin", ["admin"])
    data = _list(conv_client, token)
    row = next(c for c in data["conversations"] if c["id"] == "c1")
    assert row["pending_interrupt"] is True
    assert isinstance(row["pending_interrupt"], bool)


def test_list_pending_interrupt_defaults_false(conv_client):
    uid = _seed_user("pi_admin2", ["admin"])
    _seed_conv("c2", "普通会话", uid)

    from app.auth.jwt_handler import issue_access_token

    token = issue_access_token(uid, "pi_admin2", ["admin"])
    data = _list(conv_client, token)
    row = next(c for c in data["conversations"] if c["id"] == "c2")
    assert row["pending_interrupt"] is False


def test_list_exposes_pending_flag_per_conversation(conv_client):
    """⭐ 每条会话各带各的标记 —— 不能整批一个值。"""
    from app.modules.conversation import router as conversation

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

    src = (Path(__file__).resolve().parents[1] / "app" / "modules" / "chat" / "router.py").read_text(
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
