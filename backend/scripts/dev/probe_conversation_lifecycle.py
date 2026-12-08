"""
================================================================
脚本名: scripts/dev/probe_conversation_lifecycle.py — 会话删除之后的"残留"
================================================================

要回答**三个**互不相同的问题(不要混为一谈):

  Q1 复活: 用户在**流式生成途中**删掉会话, 那一轮跑完后后端会不会把
     它**重新建出来**? (chat.py 收尾处 ensure_conversation 是 INSERT OR IGNORE)
  Q2 可见: 复活出来的那一行**给谁看**? (user_id 丢了 ⇒ 普通用户看不见,
     admin 看得见 ⇒ "删掉了"却还在库里)
  Q3 残留: 删除会话**清不清 LangGraph 的 checkpoint**?
     (checkpoint 库是另一个 SQLite 文件; chat.py 的 resume 判定**只看**
      checkpointer ⇒ 残留的 interrupt 会让下一条消息被当成"对旧追问的回复")

⚠️ 本探针**不碰** Milvus / Neo4j / 任何模型 —— 只用 sqlite3 + langgraph
   的 checkpointer ⇒ 本机检索链路不可用也能跑。

⚠️ 全程把 SQLITE_PATH / CHECKPOINT_DB_PATH 指到**临时目录** ⇒ 不污染真实库。

⚠️⚠️ 2026-10-31 (8-V 收尾): 本探针现在打的是**真路径** ——
   删除走真的 delete_conversation 端点, 收尾落库走真的 persist_turn。
   旧版"复刻"了端点的 SQL ⇒ 修好缺陷之后它**仍然报缺陷还在**
   ⇒ 一个会说谎的诊断器 ⇒ 探针一旦开始复刻产品逻辑, 它就会过期。
   ⇒ 判据: 探针报告的必须是**产品当前的行为**, 而不是"探针自己写的那套"。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_conversation_lifecycle.py
================================================================
"""

import asyncio
import sqlite3
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def _redirect_paths(tmp_root: Path) -> None:
    """把两个 SQLite 路径指到临时目录(必须在 import app.* 之前做)。"""
    from app.config import settings

    sqlite_dir = tmp_root / "sqlite"
    sqlite_dir.mkdir(parents=True, exist_ok=True)
    settings.SQLITE_PATH = str(sqlite_dir / "conversations.db")
    settings.CHECKPOINT_DB_PATH = str(sqlite_dir / "checkpoints.db")


def _row(conv_id: str):
    from app.api.conversation import get_db

    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, title, user_id, pending_interrupt FROM conversations WHERE id = ?",
            (conv_id,),
        ).fetchone()
    finally:
        conn.close()


async def _delete_guard(conv_id: str, viewer_id: str, is_admin: bool) -> int:
    """走**真的**删除端点, 返回 HTTP 码(404 = 不是 owner 且不是 admin)。"""
    return await _delete_via_endpoint(conv_id, viewer_id, is_admin)


def _msg_count(conv_id: str) -> int:
    """这条会话下的消息条数 —— 回答"删掉的内容是不是也回来了"。"""
    from app.api.conversation import get_db

    conn = get_db()
    try:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (conv_id,)
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _visible_to(conv_id: str, viewer_id: str, is_admin: bool) -> bool:
    """复刻 list_conversations 的可见性判据(同一条 WHERE, 同参数序)。"""
    from app.api.conversation import get_db

    admin_flag = 1 if is_admin else 0
    conn = get_db()
    try:
        r = conn.execute(
            "SELECT COUNT(*) FROM conversations c "
            "WHERE (? = 0 OR c.title LIKE ? ESCAPE '\\') "
            "AND (? = 1 OR c.user_id = ?)",
            (0, "", admin_flag, viewer_id),
        ).fetchone()[0]
        return int(r) > 0
    finally:
        conn.close()


async def _delete_via_endpoint(conv_id: str, viewer_id: str, is_admin: bool) -> int:
    """调**真的** DELETE 端点(app/api/conversation.py::delete_conversation), 返回 HTTP 码。

    ⭐⭐⭐ 8-V 收尾修正(2026-10-31): 旧版这里"**复刻**"了端点的两条 SQL ⇒
      修好 D2/D3 之后, 这个探针**仍然报"缺陷还在"**
      ⇒ 一个**会说谎**的诊断器(它报告的是"它自己写的那套逻辑", 不是产品)。
      ⇒ 探针必须打**真路径** —— 否则它测的是副本, 而副本永远是旧的。
    """
    from app.api.conversation import delete_conversation
    from app.api.deps import UserContext
    from fastapi import HTTPException

    ctx = UserContext(
        id=viewer_id,
        username=viewer_id,
        permissions={"user:read:any"} if is_admin else set(),
    )
    try:
        await delete_conversation(conv_id, user=ctx)
    except HTTPException as e:
        return int(e.status_code)
    return 200


async def _probe_resurrection(conv_id: str, owner: str) -> dict:
    """Q1+Q2: 删除之后, 这一轮流式生成的收尾动作会不会把它建回来?"""
    from app.api.conversation import ensure_conversation, persist_turn

    # —— 流式开始: chat.py 入口处的 ensure(带 user_id) ——
    ensure_conversation(conv_id, title="新对话", user_id=owner)
    before = _row(conv_id)
    print(f"[probe] 流开始: 行存在={before is not None} user_id={before['user_id']!r}")

    # —— 用户在流式途中点了删除 (走**真的**删除端点) ——
    code = await _delete_via_endpoint(conv_id, owner, False)
    print(f"[probe] 删除后: 行存在={_row(conv_id) is not None} (DELETE HTTP {code})")

    # —— 那一轮跑完: 走**真的**收尾落库路径 (chat.py 收尾处调 persist_turn) ——
    persisted = await asyncio.to_thread(persist_turn, conv_id, "msg_probe_a", "问题", "答案")
    after = _row(conv_id)
    print(f"[probe] 那一轮收尾后: persist_turn 返回 {persisted}, 行存在={after is not None}")
    if after is not None:
        print(
            f"[probe]   复活行的 id={after['id']!r} title={after['title']!r} "
            f"user_id={after['user_id']!r} pending_interrupt={after['pending_interrupt']!r}"
        )
        print(
            f"[probe]   原属主 {owner!r} 看得见吗? {_visible_to(conv_id, owner, False)}"
        )
        print(f"[probe]   admin 看得见吗?   {_visible_to(conv_id, owner, True)}")
        print(f"[probe]   复活后 messages 行数 = {_msg_count(conv_id)} (内容也回来了)")
        owner_visible = _visible_to(conv_id, owner, False)
        admin_visible = _visible_to(conv_id, owner, True)
        code_owner = await _delete_guard(conv_id, owner, False)
        print(f"[probe]   原属主再删一次 => HTTP {code_owner} (404 = 复活行对属主不可删)")
        code_admin = await _delete_guard(conv_id, owner, True)
        print(f"[probe]   admin 再删一次 => HTTP {code_admin}")
    else:
        owner_visible = False
        admin_visible = False
    return {
        "resurrected": after is not None,
        "owner_visible": owner_visible,
        "admin_visible": admin_visible,
    }


async def _probe_checkpoint_residue(conv_id: str) -> dict:
    """Q3: 删除会话后, checkpoint 里的 interrupt 还在不在?"""
    from typing import TypedDict

    import aiosqlite
    from app.config import settings
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    class S(TypedDict, total=False):
        messages: list

    async def ask(state: S):
        v = interrupt({"question": "补充一下?"})
        return {"messages": [f"答复:{v}"]}

    g = StateGraph(S)
    g.add_node("ask", ask)
    g.add_edge(START, "ask")
    g.add_edge("ask", END)

    conn = await aiosqlite.connect(settings.CHECKPOINT_DB_PATH)
    saver = AsyncSqliteSaver(conn)
    await saver.setup()
    graph = g.compile(checkpointer=saver)
    cfg = {"configurable": {"thread_id": conv_id}}
    try:
        await graph.ainvoke({"messages": []}, config=cfg)
    except Exception as e:  # noqa: BLE001 — interrupt() 就是靠抛异常实现的
        print(f"[probe] 图挂起(预期): {type(e).__name__}")

    snap = await graph.aget_state(cfg)
    pending_before = bool(getattr(snap, "next", None))
    print(f"[probe] checkpoint: 挂起中={pending_before} next={getattr(snap, 'next', None)}")

    # —— 用户删掉了会话 ——
    #   ⚠️ 必须先有**业务库里的那一行**, 否则真端点会 404("对话不存在")
    #   ⇒ 也就不会走到"清 checkpoint"那一步 ⇒ 探针会误报"缺陷还在"。
    from app.api.conversation import ensure_conversation

    ensure_conversation(conv_id, title="新对话", user_id="user_probe_1")
    code = await _delete_via_endpoint(conv_id, "user_probe_1", False)
    print(f"[probe] 删除会话后: 会话行存在={_row(conv_id) is not None} (DELETE HTTP {code})")

    snap2 = await graph.aget_state(cfg)
    pending_after = bool(getattr(snap2, "next", None))
    interrupts_after = []
    for task in (getattr(snap2, "tasks", None) or []):
        for intr in (getattr(task, "interrupts", None) or []):
            interrupts_after.append(getattr(intr, "value", None))
    print(
        f"[probe] 删除会话后 checkpoint: 挂起中={pending_after} "
        f"interrupts={interrupts_after}"
    )

    # checkpoint 库里该 thread 的行数
    c2 = sqlite3.connect(settings.CHECKPOINT_DB_PATH)
    try:
        tables = [
            r[0]
            for r in c2.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
        counts = {}
        for t in tables:
            try:
                counts[t] = c2.execute(
                    f"SELECT COUNT(*) FROM {t} WHERE thread_id = ?", (conv_id,)
                ).fetchone()[0]
            except sqlite3.Error:
                continue
    finally:
        c2.close()
    print(f"[probe] checkpoint 库里 thread_id={conv_id!r} 的残留行: {counts}")

    await conn.close()
    return {"pending_after_delete": pending_after, "interrupts": interrupts_after}


async def _probe_truncate_regenerate(conv_id: str) -> dict:
    """Q4: "截断式重新生成" 只截本地 ⇒ 后端历史与 checkpoint 上下文都留着旧轮次。

    复刻前端 handleRegenerate: truncateFrom(本地) + sendMessage(重发)。
    后端**没有任何**删消息的接口(只有整会话删除与孤儿清理) ⇒ 旧轮次必然留着。
    """
    from app.api.conversation import ensure_conversation, load_messages, save_message

    ensure_conversation(conv_id, title="新对话", user_id="user_probe_1")
    # 第一轮
    save_message(conv_id, "m1_u", "user", "第一个问题")
    save_message(conv_id, "m1_a", "assistant", "第一个答案")
    # "重新生成": 前端只截本地, 后端收到的是**追加**
    save_message(conv_id, "m2_u", "user", "第一个问题(重发)")
    save_message(conv_id, "m2_a", "assistant", "第二个答案")

    msgs = load_messages(conv_id)
    print(f"[probe] Q4 重新生成后 messages 表里的轮次 = {len(msgs)} 条")
    for m in msgs:
        print(f"[probe]   - {m['role']}: {m['content']}")

    # checkpoint 侧: 旧轮次还在不在图状态里(跨轮记忆载体)
    from typing import Annotated, TypedDict

    import aiosqlite
    from app.config import settings
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.message import add_messages

    class S(TypedDict, total=False):
        # ⭐ 用 add_messages reducer —— 与真 supervisor 图同款 (chat.py:848 的说明)
        messages: Annotated[list, add_messages]

    def note(state: S):
        return {"messages": [f"答:{len(state.get('messages', []))}"]}

    g = StateGraph(S)
    g.add_node("note", note)
    g.add_edge(START, "note")
    g.add_edge("note", END)
    conn = await aiosqlite.connect(settings.CHECKPOINT_DB_PATH)
    saver = AsyncSqliteSaver(conn)
    await saver.setup()
    graph = g.compile(checkpointer=saver)
    cfg = {"configurable": {"thread_id": conv_id + "_ckpt2"}}
    await graph.ainvoke({"messages": ["第一轮问题"]}, config=cfg)
    await graph.ainvoke({"messages": ["第一轮问题(重发)"]}, config=cfg)
    snap = await graph.aget_state(cfg)
    kept = [str(m) for m in (snap.values or {}).get("messages", [])]
    print(f"[probe] Q4 checkpoint 里留下的轮次 = {kept}")
    await conn.close()
    return {"db_turns": len(msgs), "ckpt_turns": len(kept)}


async def _close_checkpointer() -> None:
    """关掉**进程级 checkpointer 单例**(router.py::_checkpointer)。

    ⭐ 真端点(delete_conversation)会走 `get_checkpointer()` ⇒ 懒初始化出
    一个 AsyncSqliteSaver ⇒ 它的 aiosqlite 连接跑着**后台线程**
    ⇒ 不显式关掉的话, 探针**打完结论也不退出**。
    """
    try:
        from app.kernel.router import _checkpointer

        if _checkpointer is not None:
            await _checkpointer.conn.close()
            print("[probe] checkpointer 已关闭")
    except Exception as e:  # noqa: BLE001 —— 清理失败不该影响探针结论
        print(f"[probe] 关 checkpointer 失败(不影响结论): {e}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="probe_conv_lifecycle_", ignore_cleanup_errors=True) as td:
        _redirect_paths(Path(td))
        conv_id = "conv_probe_lifecycle_1"
        owner = "user_probe_1"

        print("\n[probe] ===== Q1/Q2: 删除正在流式的会话 =====")
        res = asyncio.run(_probe_resurrection(conv_id, owner))

        print("\n[probe] ===== Q3: 删除会话后 checkpoint 的残留 =====")
        ck = asyncio.run(_probe_checkpoint_residue(conv_id + "_ckpt"))

        print("\n[probe] ===== Q4: 截断式重新生成 =====")
        tr = asyncio.run(_probe_truncate_regenerate(conv_id + "_trunc"))

        print("\n[probe] ==== SUMMARY ====")
        print(
            f"[probe] Q1 resurrect_after_delete = {res['resurrected']}"
        )
        print(
            f"[probe] Q2 owner_can_see_resurrected = {res['owner_visible']}, "
            f"admin_can_see = {res['admin_visible']}"
        )
        print(
            f"[probe] Q3 checkpoint_interrupt_survives_delete = "
            f"{ck['pending_after_delete']} interrupts={ck['interrupts']}"
        )
        print(
            f"[probe] Q4 regenerate_leaves_db_turns = {tr['db_turns']}, "
            f"ckpt_turns = {tr['ckpt_turns']}"
        )

        # 关掉进程级 checkpointer ⇒ 否则探针打完结论也不退出
        asyncio.run(_close_checkpointer())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
