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
    (checkpoint 与业务表**同在 PostgreSQL**; chat.py 的 resume 判定**只看**
     checkpointer ⇒ 残留的 interrupt 会让下一条消息被当成"对旧追问的回复")

⭐ 切片 5.5：SQLite 已整体退役 ⇒ 本探针的两条前提都变了:
  · 会话/消息在 **PG 的 conversations / messages 表**（app.modules.conversation.router）
  · checkpoint 在 **PG 的 checkpoints / checkpoint_blobs / checkpoint_writes**
    （LangGraph 自建的表, thread_id 形如 `{pack_id}:{conversation_id}`）
  ⇒ 隔离不再是"把路径指到临时目录"，而是"**换库**"：本探针跑在
    `<生产库名>_probe` 这个专用库里，绝不碰生产库。

⚠️ 本探针**不碰** Milvus / Neo4j / 任何模型 —— 只用 PG + langgraph
   的 checkpointer ⇒ 本机检索链路不可用也能跑。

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
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

#: 探针专用库的后缀（绝不与生产库 / 单测库 / E2E 库共用）
PROBE_DB_SUFFIX = "_probe"

#: 生产库 DSN 的兜底（与 backend/.env 的 PG_DSN 同口径）
DEFAULT_PG_DSN = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"


def _probe_dsn(base_dsn: str | None = None) -> str:
    """生产库 DSN → **探针专用库** DSN（只换库名，其余原样）。"""
    raw = (base_dsn or os.environ.get("PG_DSN") or DEFAULT_PG_DSN).strip()
    parts = urlsplit(raw)
    db_name = parts.path.lstrip("/") or "vrstaff"
    if not db_name.endswith(PROBE_DB_SUFFIX):
        db_name += PROBE_DB_SUFFIX
    return urlunsplit((parts.scheme, parts.netloc, "/" + db_name, parts.query, parts.fragment))


def _isolate_database() -> str:
    """把本进程指向**探针专用库**并把 schema 建好。

    ⚠️ 必须用**环境变量**注入: app.config 的 settings 是 import 期建的单例,
       之后只改 settings 属性对"还没 import 的模块"无效 ⇒ 环境变量才是
       跨实例生效的注入点（与 tests/conftest.py 同一条纪律）。
    """
    dsn = _probe_dsn()
    os.environ["PG_DSN"] = dsn
    _ensure_probe_database(dsn)
    return dsn


def _ensure_probe_database(dsn: str) -> None:
    """建库 + 跑 Alembic（幂等）。失败**不抛** —— 探针自己会报"库不可用"。"""
    import psycopg

    parts = urlsplit(dsn)
    db_name = parts.path.lstrip("/")
    admin_dsn = urlunsplit(
        (parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment)
    )
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
                if cur.fetchone() is None:
                    # ⚠️ CREATE DATABASE 不支持参数绑定 ⇒ 库名自己转义
                    safe = "".join(ch for ch in db_name if ch.isalnum() or ch == "_")
                    cur.execute(f'CREATE DATABASE "{safe}"')
    except Exception as exc:  # noqa: BLE001 —— 建库失败不该让探针崩在导入期
        print(f"[probe] ⚠️ 探针库 {db_name} 不可用（{type(exc).__name__}: {exc}）")
        return

    try:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        # alembic/env.py 从 settings.PG_DSN 取连接串 ⇒ 环境变量已指到探针库
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] ⚠️ 探针库 schema 迁移失败（{type(exc).__name__}: {exc}）")


def _checkpoint_thread_counts(thread_id: str) -> dict[str, int]:
    """checkpoint 表里该 thread 的残留行数（按表分列）。

    ⭐ 表名/列名**不猜**: 用 information_schema 现查
      （langgraph-checkpoint-postgres 的真实 DDL 是 checkpoints /
      checkpoint_blobs / checkpoint_writes，各带 thread_id 列；
      checkpoint_migrations 没有 thread_id ⇒ 跳过）。
    ⇒ 库升级后表名变了，这里照样对得上。
    """
    import psycopg
    from app.config import settings

    sql = psycopg.sql
    counts: dict[str, int] = {}
    with psycopg.connect(settings.PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name LIKE 'checkpoint%' "
                "ORDER BY table_name"
            )
            tables = [r[0] for r in cur.fetchall()]
            for table in tables:
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = %s "
                    "AND column_name = 'thread_id'",
                    (table,),
                )
                if cur.fetchone()[0] == 0:
                    continue
                cur.execute(
                    sql.SQL("SELECT COUNT(*) FROM {} WHERE thread_id = %s").format(
                        sql.Identifier(table)
                    ),
                    (thread_id,),
                )
                counts[table] = cur.fetchone()[0]
    return counts


def _row(conv_id: str):
    from app.modules.conversation.router import get_db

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
    from app.modules.conversation.router import get_db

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
    from app.modules.conversation.router import get_db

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
    """调**真的** DELETE 端点(app/modules/conversation/router.py::delete_conversation), 返回 HTTP 码。

    ⭐⭐⭐ 8-V 收尾修正(2026-10-31): 旧版这里"**复刻**"了端点的两条 SQL ⇒
      修好 D2/D3 之后, 这个探针**仍然报"缺陷还在"**
      ⇒ 一个**会说谎**的诊断器(它报告的是"它自己写的那套逻辑", 不是产品)。
      ⇒ 探针必须打**真路径** —— 否则它测的是副本, 而副本永远是旧的。
    """
    from app.modules.conversation.router import delete_conversation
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
    from app.modules.conversation.router import ensure_conversation, persist_turn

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

    from app.agent.kernel.checkpointer import scope_thread_id
    from app.agent.kernel.router import get_checkpointer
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

    # ⭐ 用**产品自己的** checkpointer（app/agent/kernel/router.py）——
    #   它带包前缀（{pack_id}:{thread_id}）⇒ 探针看到的与线上完全一致。
    saver = await get_checkpointer()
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
    from app.modules.conversation.router import ensure_conversation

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

    # checkpoint 表里该 thread 的残留行（thread_id 带包前缀 ⇒ 用产品口径算）
    scoped = scope_thread_id(conv_id)
    counts = _checkpoint_thread_counts(scoped)
    print(f"[probe] checkpoint 表里 thread_id={scoped!r} 的残留行: {counts}")

    return {"pending_after_delete": pending_after, "interrupts": interrupts_after}


async def _probe_truncate_regenerate(conv_id: str) -> dict:
    """Q4: "截断式重新生成" 只截本地 ⇒ 后端历史与 checkpoint 上下文都留着旧轮次。

    复刻前端 handleRegenerate: truncateFrom(本地) + sendMessage(重发)。
    后端**没有任何**删消息的接口(只有整会话删除与孤儿清理) ⇒ 旧轮次必然留着。
    """
    from app.modules.conversation.router import ensure_conversation, load_messages, save_message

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

    from app.agent.kernel.router import get_checkpointer
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.message import add_messages

    class S(TypedDict, total=False):
        # ⭐ 用 add_messages reducer —— 与真内核图同款
        messages: Annotated[list, add_messages]

    def note(state: S):
        return {"messages": [f"答:{len(state.get('messages', []))}"]}

    g = StateGraph(S)
    g.add_node("note", note)
    g.add_edge(START, "note")
    g.add_edge("note", END)
    saver = await get_checkpointer()
    graph = g.compile(checkpointer=saver)
    cfg = {"configurable": {"thread_id": conv_id + "_ckpt2"}}
    await graph.ainvoke({"messages": ["第一轮问题"]}, config=cfg)
    await graph.ainvoke({"messages": ["第一轮问题(重发)"]}, config=cfg)
    snap = await graph.aget_state(cfg)
    kept = [str(m) for m in (snap.values or {}).get("messages", [])]
    print(f"[probe] Q4 checkpoint 里留下的轮次 = {kept}")
    return {"db_turns": len(msgs), "ckpt_turns": len(kept)}


async def _close_checkpointer() -> None:
    """关掉**进程级 checkpointer 单例**与连接池。

    ⭐ PG 时代的关法与 SQLite 不同: saver 持有的是**连接池**
      （不是 aiosqlite 的后台线程）⇒ 池不关的话进程也可能挂着不退。
    """
    try:
        from app.agent.kernel.router import close_checkpointer
        from app.storage.pool import close_async_pool, close_pools

        await close_checkpointer()
        await close_async_pool()
        close_pools()
        print("[probe] checkpointer 已关闭")
    except Exception as e:  # noqa: BLE001 —— 清理失败不该影响探针结论
        print(f"[probe] 关 checkpointer 失败(不影响结论): {e}")


def main() -> int:
    dsn = _isolate_database()
    # ⚠️ 凭据不回显: 只打库名
    print(f"[probe] 探针库: {dsn.split('@')[-1]}")

    # ⭐ Windows 上必须先切事件循环策略: psycopg3 的异步驱动不支持
    #   ProactorEventLoop ⇒ 异步池建不起来（实测: pool initialization
    #   incomplete after 30s）。见 app/storage/loop.py。
    from app.storage.loop import ensure_selector_loop_policy

    ensure_selector_loop_policy()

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
