"""
================================================================
测试: 会话删除语义 (8-V · 2026-10-31)
================================================================
这个守卫守的是 8-V 探针坐实的两条**高危**缺陷:

  D2「删除流式中的会话 ⇒ 后端把它复活成孤儿行」
     流的收尾处写着 `ensure_conversation(conversation_id)` —— 建行用的
     INSERT OR IGNORE。而用户可能在这一轮跑完**之前**就把会话删了 ⇒
     收尾时那行被**建回来**, 且那次调用**没带 user_id** ⇒
     复活出来的是一行 `user_id=NULL` 的孤儿:
       · 原属主在列表里看不见它 (列表按 user_id 过滤)
       · admin 看得见它
       · ⭐ 原属主**再也删不掉它** (删除端点的归属判据不匹配 ⇒ 404)

  D3「删除会话不清 LangGraph checkpoint」
     会话的"删除"此前只定义在**业务库两张表**上, 而跨轮状态(checkpoint)
     住在**另一个 SQLite 文件**里 (thread_id = conversation_id) ⇒
     删掉一条**挂起中**的会话后, 那个 thread 仍处于"挂着追问"的状态;
     此后发给这个 conversation_id 的任何消息都会走 Command(resume=message)
     ⇒ 用户的新问题被当成对旧追问的补充**吞掉**, 回答的是旧问题。
     ⭐ 而且 checkpoint 里存着**完整对话正文** ⇒ 不删它 = 界面说"已删除",
       正文还躺在库里 (隐私/合规面)。

本文件守**后端契约**:
  ① 收尾落库走 persist_turn: 会话已被删除 ⇒ 这一轮**整轮跳过** (不复活)
  ② persist_turn 对"还在的会话"照常落库 (正向对照 —— 只守否定式会被
     "整段删掉"骗过)
  ③ 删除端点**连带清 checkpoint**
  ④ 删除端点仍是"非 owner 非 admin ⇒ 404" (不许因为改成 async 就放松隔离)
  ⑤ chat.py 的两个落库点**不许**再直接调 ensure_conversation (源码断言)

⚠️ 为什么 checkpoint 那部分用**真 AsyncSqliteSaver**:
   判据必须落在"另一个 SQLite 文件里没有该 thread 的行"这个**效果**上,
   而不是"代码里调了 adelete_thread" —— 后者只证明调用存在, 不证明它删掉了。
   ⇒ 这里用真 saver 写入真 checkpoint, 删会话后断言 thread 真的没了。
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


class _FakeUser:
    """最小 UserContext 替身 (只需要 id 与权限判定)."""

    def __init__(self, uid: str):
        self.id = uid

    def has_permission(self, _perm: str) -> bool:
        return False


def _seed_user(username: str, roles: list[str]) -> str:
    """建用户行并返回 id (与 test_conversation_pending_interrupt.py 同款)."""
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
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _login(client: TestClient, username: str, password: str = "x") -> str:
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _conv_row(cid: str):
    """读会话行 (不存在返回 None)."""
    from app.api.conversation import get_db

    conn = get_db()
    try:
        return conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    finally:
        conn.close()


def _message_count(cid: str) -> int:
    from app.api.conversation import get_db

    conn = get_db()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (cid,)
        ).fetchone()[0]
    finally:
        conn.close()


# ============================================================
# ① persist_turn: 会话已被删除 ⇒ 整轮跳过 (不复活)
# ============================================================


def test_persist_turn_skips_deleted_conversation(tmp_db_path):
    """⭐⭐⭐ 核心: 会话被删后, 那一轮的落库必须**跳过**, 不许把行建回来."""
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c_deleted", title="将被删除", user_id="u1")
    # 用户删掉了它
    conn = conversation.get_db()
    try:
        conn.execute("DELETE FROM conversations WHERE id = ?", ("c_deleted",))
        conn.commit()
    finally:
        conn.close()

    # 那一轮的收尾照常跑 (模拟 chat.py 的第 5 步)
    saved = conversation.persist_turn("c_deleted", "m1", "问题", "回答")

    assert saved is False, "会话已删除时 persist_turn 必须返回 False (这一轮被丢弃)"
    assert _conv_row("c_deleted") is None, (
        "persist_turn 把已删除的会话**复活**了 ⇒ 用户删掉的东西又回来了 "
        "(而且复活行 user_id=NULL ⇒ 属主再也删不掉它)"
    )
    assert _message_count("c_deleted") == 0, "会话已删除时不该留下任何消息"


def test_persist_turn_does_not_resurrect_with_null_user(tmp_db_path):
    """⭐⭐ 复活行必须是 user_id=NULL —— 那正是"属主再也删不掉它"的成因.

    ⇒ 这里直接断言: 走完"删 → 落库"之后, 库里**根本没有这一行**
    (而不是"有一行但 user_id 是 NULL") —— 后者仍然是复活。
    """
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c_null", title="x", user_id="owner_u")
    conn = conversation.get_db()
    try:
        conn.execute("DELETE FROM conversations WHERE id = ?", ("c_null",))
        conn.commit()
    finally:
        conn.close()

    conversation.persist_turn("c_null", "m1", "q", "a")

    row = _conv_row("c_null")
    assert row is None, f"复活了一行: {dict(row) if row else None}"


# ============================================================
# ② 正向对照: 会话还在 ⇒ 照常落库
# ============================================================


def test_persist_turn_writes_when_conversation_exists(tmp_db_path):
    """⭐⭐⭐ 正向对照 —— 只守否定式会被"整段删掉"骗过.

    persist_turn 必须在会话还在时**照常**落库 (否则这条守卫守的是个空壳)。
    """
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c_alive", title="正常会话", user_id="u1")

    saved = conversation.persist_turn("c_alive", "m1", "问题", "回答")

    assert saved is True, "会话还在时 persist_turn 必须落库"
    assert _message_count("c_alive") == 2, "应写入 1 条用户消息 + 1 条助手消息"
    row = _conv_row("c_alive")
    assert row is not None and row["user_id"] == "u1", "属主不该变"


def test_conversation_exists_reflects_reality(tmp_db_path):
    """conversation_exists 是"该不该落库"的唯一判据 ⇒ 它必须说真话."""
    from app.api import conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c_x", title="x", user_id="u1")
    assert conversation.conversation_exists("c_x") is True

    conn = conversation.get_db()
    try:
        conn.execute("DELETE FROM conversations WHERE id = ?", ("c_x",))
        conn.commit()
    finally:
        conn.close()

    assert conversation.conversation_exists("c_x") is False, (
        "会话已删但 conversation_exists 说它还在 ⇒ 落库判据在骗人"
    )


# ============================================================
# ③ 删除端点连带清 checkpoint
# ============================================================


def test_delete_conversation_clears_checkpoint(tmp_db_path, monkeypatch):
    """⭐⭐⭐ 删除会话 ⇒ checkpoint 里的那个 thread 也必须消失.

    ⭐ 用**真 AsyncSqliteSaver** (不是 mock) —— 判据落在"另一个 SQLite 文件里
      没有该 thread 的行"这个**效果**上, 而不是"代码里调了 adelete_thread"。
    """
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router

    async def _drive():
        # ⭐ checkpoint 库指向临时目录 (绝不碰生产库!)
        # ⚠️ 切片 1: 库路径**按包隔离**（app/packs/storage.py::checkpoint_db_path），
        #    `settings.CHECKPOINT_DB_PATH` 只是兜底 ⇒ 这里不用它,
        #    而是直接把 saver 建在临时路径上（下面的 saver 即端点用的那个）。
        ckpt_path = str(tmp_db_path) + ".ckpt"

        # 造一个真 saver, 写进该 thread 的 checkpoint (模拟"这条会话挂起过")
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        conn = await aiosqlite.connect(ckpt_path)
        saver = AsyncSqliteSaver(conn)
        await saver.setup()
        await saver.adelete_thread("c_ckpt")
        # ⭐ 直接往 checkpoints 表插一行 (判据只关心"这个 thread 有没有行";
        #   走 aput 需要完整的 checkpoint 结构(含 id/versions), 与判据无关)。
        await conn.execute(
            "INSERT OR REPLACE INTO checkpoints "
            "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
            " type, checkpoint, metadata) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("c_ckpt", "", "ckpt-1", None, "json", "{}", "{}"),
        )
        await conn.commit()

        # 断言前置: checkpoint 确实存在 (否则下面全是空断言)
        state = await saver.aget_tuple({"configurable": {"thread_id": "c_ckpt"}})
        assert state is not None, (
            "前置条件失败: checkpoint 本来就不存在 ⇒ 这条守卫是空断言"
        )

        # 让删除端点用这个 saver (替换进程级单例)
        async def _fake_get_checkpointer():
            return saver

        monkeypatch.setattr(kernel_router, "get_checkpointer", _fake_get_checkpointer)

        # 删会话
        conversation_api.ensure_db()
        conversation_api.ensure_conversation("c_ckpt", title="挂起的会话", user_id="u1")

        await conversation_api.delete_conversation("c_ckpt", user=_FakeUser("u1"))

        # ⭐ 效果断言: checkpoint 里的 thread 真的没了
        after = await saver.aget_tuple({"configurable": {"thread_id": "c_ckpt"}})
        assert after is None, (
            "删除会话后 checkpoint 里仍留着该 thread ⇒ "
            "① 挂起态残留 ⇒ 用户的新问题会被当成对旧追问的回复吞掉; "
            "② 完整对话正文还躺在库里 (界面说'已删除', 正文还在)"
        )

        await conn.close()

    asyncio.run(_drive())


def test_delete_conversation_still_404s_for_non_owner(tmp_db_path, monkeypatch):
    """⭐ 删除改成 async 之后, 隔离不许被放松 (非 owner ⇒ 404)."""
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router
    from fastapi import HTTPException

    async def _fake_get_checkpointer():
        raise AssertionError("不该走到清 checkpoint 那一步 (归属判据应先拦住)")

    monkeypatch.setattr(kernel_router, "get_checkpointer", _fake_get_checkpointer)

    conversation_api.ensure_db()
    conversation_api.ensure_conversation("c_other", title="别人的", user_id="owner_u")

    with pytest.raises(HTTPException) as ei:
        asyncio.run(conversation_api.delete_conversation("c_other", user=_FakeUser("other_u")))
    assert ei.value.status_code == 404

    # 会话不该被删掉
    assert _conv_row("c_other") is not None, "归属判据没过就把别人的会话删了"


def test_delete_conversation_404_for_missing(tmp_db_path, monkeypatch):
    """⭐ 删不存在的会话 ⇒ 404 (不是静默成功)."""
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router
    from fastapi import HTTPException

    async def _fake_get_checkpointer():
        raise AssertionError("不该走到清 checkpoint 那一步")

    monkeypatch.setattr(kernel_router, "get_checkpointer", _fake_get_checkpointer)

    with pytest.raises(HTTPException) as ei:
        asyncio.run(conversation_api.delete_conversation("c_nope", user=_FakeUser("u1")))
    assert ei.value.status_code == 404


# ============================================================
# ③b 改动**别人**的会话需要 user:manage —— 读权限 user:read:any 不够
#     (2026-12-05 评审修复, P1)
#
# user:read:any 的定义是「查所有用户对话」。删除与改名此前也拿它放行 ⇒
# 一个只配了「查看所有对话」的角色 (审计 / 质检) 顺手就能删掉、改掉任何人的
# 会话。读权限不该自带写能力。
# ============================================================


class _PermUser:
    """带权限集合的用户替身."""

    def __init__(self, uid: str, *permissions: str):
        self.id = uid
        self._perms = set(permissions)

    def has_permission(self, perm: str) -> bool:
        return perm in self._perms


def test_read_any_permission_cannot_delete_or_rename_a_foreign_conversation(tmp_db_path, monkeypatch):
    """只有 user:read:any ⇒ 删除 / 改名别人的会话都是 404, 会话原封不动."""
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router
    from fastapi import HTTPException

    async def _must_not_reach():
        raise AssertionError("读权限不该走到清 checkpoint 这一步 (归属判据应先拦住)")

    monkeypatch.setattr(kernel_router, "get_checkpointer", _must_not_reach)
    conversation_api.ensure_db()
    conversation_api.ensure_conversation("c_audit", title="别人的会话", user_id="owner_u")
    auditor = _PermUser("auditor_u", "user:read:any")

    with pytest.raises(HTTPException) as ei:
        asyncio.run(conversation_api.delete_conversation("c_audit", user=auditor))
    assert ei.value.status_code == 404
    assert _conv_row("c_audit") is not None, "只读角色把别人的会话删了"

    with pytest.raises(HTTPException) as ei:
        conversation_api.rename_conversation(
            "c_audit", conversation_api.RenameConversationRequest(title="被改掉的标题"),
            user=auditor,
        )
    assert ei.value.status_code == 404
    assert _conv_row("c_audit")["title"] == "别人的会话", "只读角色改了别人的会话标题"


def test_user_manage_permission_may_delete_and_rename_a_foreign_conversation(tmp_db_path, monkeypatch):
    """正向对照: user:manage 照常可以 (管理员的日常操作不受这次修复影响)."""
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router

    class _Saver:
        deleted: list[str] = []

        async def adelete_thread(self, thread_id: str) -> None:
            self.deleted.append(thread_id)

    saver = _Saver()

    async def _get_checkpointer():
        return saver

    monkeypatch.setattr(kernel_router, "get_checkpointer", _get_checkpointer)
    conversation_api.ensure_db()
    conversation_api.ensure_conversation("c_manage", title="待删除", user_id="owner_u")
    conversation_api.ensure_conversation("c_rename", title="原标题", user_id="owner_u")
    manager = _PermUser("manager_u", "user:manage")

    asyncio.run(conversation_api.delete_conversation("c_manage", user=manager))
    renamed = conversation_api.rename_conversation(
        "c_rename", conversation_api.RenameConversationRequest(title="新标题"), user=manager,
    )

    assert _conv_row("c_manage") is None, "有 user:manage 却删不掉别人的会话 (保护误伤)"
    assert saver.deleted == ["c_manage"], "checkpoint 必须随会话一起清 (8-V)"
    assert renamed["ok"] is True and _conv_row("c_rename")["title"] == "新标题"


def test_owner_needs_no_permission_to_delete_their_own_conversation(tmp_db_path, monkeypatch):
    """属主本人不需要任何权限 (与修复前一致)."""
    import asyncio

    from app.api import conversation as conversation_api
    from app.kernel import router as kernel_router

    class _Saver:
        async def adelete_thread(self, thread_id: str) -> None:
            return None

    async def _get_checkpointer():
        return _Saver()

    monkeypatch.setattr(kernel_router, "get_checkpointer", _get_checkpointer)
    conversation_api.ensure_db()
    conversation_api.ensure_conversation("c_mine", title="我的", user_id="u1")

    asyncio.run(conversation_api.delete_conversation("c_mine", user=_FakeUser("u1")))

    assert _conv_row("c_mine") is None


# ============================================================
# ④ chat.py 的落库点不许再直接建行 (源码断言)
# ============================================================


def _strip_py_comments(src: str) -> str:
    """剥掉 Python 注释, 只留代码。

    ⭐⭐⭐ 为什么必须剥: 判据要数"**代码里**出现几处 ensure_conversation",
      而 chat.py 的注释里**大量**引用了这个函数名 (解释历史写法)。
      不剥注释 ⇒ 计数把注释也算进去 ⇒ 判据失明
      (抽取器失明 = 判据失明 —— 8-V 实测踩到: 剥之前恒为 2 ⇒ 假红)。

    ⚠️ 行尾注释的截断只在"前面引号成对"时做 —— 否则字符串里的 '#' 会被误切。
    """
    out = []
    for line in src.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        hash_pos = line.find("#")
        if hash_pos >= 0:
            before = line[:hash_pos]
            if before.count("'") % 2 == 0 and before.count('"') % 2 == 0:
                line = before
        out.append(line)
    return "\n".join(out)


def test_chat_stream_never_recreates_a_deleted_conversation():
    """⭐⭐⭐ chat.py 的两个落库点**不许**再调 ensure_conversation.

    为什么是源码断言而不是行为断言:
      行为断言要真跑一轮流 (需要整套图 + 假 LLM), 那是浏览器级的地盘。
      这里守的是"**建行只允许发生在请求入口**"这条不变量 ——
      而它正是 D2 的病根: 收尾处那次 ensure_conversation 会复活孤儿行。

    ⭐ 判据用"**收尾落库走 persist_turn**"这个**肯定式**,
      不是"没有 ensure_conversation"这个否定式 ——
      否则有人把整段落库删掉, 否定式照样绿。

    ⭐⭐⭐ 计数前**必须剥注释**: chat.py 的注释里大量引用 ensure_conversation
      (解释历史写法) ⇒ 不剥的话计数为 2 ⇒ 假红;
      而只看"代码里没有 ensure_conversation"这种否定式, 又会被
      "把整段代码删掉"骗过 ⇒ 两边都要: 剥注释后数代码里的调用点。
    """
    from pathlib import Path

    chat_py = Path(__file__).resolve().parents[1] / "app" / "api" / "chat.py"
    src = _strip_py_comments(chat_py.read_text(encoding="utf-8"))

    persist_calls = src.count("persist_turn")
    assert persist_calls >= 2, (
        f"chat.py 里 persist_turn 只出现 {persist_calls} 次 ⇒ "
        "收尾落库没走 persist_turn ⇒ 会话被删后可能被复活 (D2 复发)"
    )

    # ⭐ 建行只允许有**一处** (请求入口那处, 带 user_id)
    #   ⚠️ 真实形态是 `to_thread(ensure_conversation, conversation_id, ...)` ——
    #     参数是逗号分隔的, **不是** `ensure_conversation(conversation_id`。
    #     (第一版判据写成括号形态 ⇒ 计数恒为 0 ⇒ 假红 —— 与"抽取器失明"同源。)
    ensure_calls = src.count("ensure_conversation, conversation_id")
    assert ensure_calls == 1, (
        f"chat.py 的**代码**里出现 {ensure_calls} 处 'ensure_conversation, conversation_id' ⇒ "
        "建行不止发生在请求入口 ⇒ 收尾处会把用户刚删掉的会话复活成孤儿行 (D2 复发)"
    )

    # ⭐ 请求入口那处必须带 user_id (复活行之所以是孤儿, 就是因为少了它)
    assert "ensure_conversation, conversation_id, user_id=user.id" in src, (
        "请求入口建行必须带 user_id ⇒ 否则新会话也是孤儿行"
    )
