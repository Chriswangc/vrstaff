"""
================================================================
脚本名: scripts/dev/probe_pg_checkpointer_compat.py
作用: 验证 langgraph-checkpoint-postgres 与本项目 langgraph 1.2.12 兼容
级别: 切片 5.1 · 可行性 spike（整个方案的门禁）
================================================================

为什么这个探针是**门禁**:
  切片 5.4 要把 AsyncSqliteSaver 换成 AsyncPostgresSaver。而:
    · AsyncPostgresSaver 只支持 psycopg（与业务侧同一套驱动）;
    · 本机 langgraph 是 1.2.12, 而 langgraph-checkpoint-postgres 3.2.1
      要求 langgraph-checkpoint>=4.3（装完确实被抬到了 4.3.2）;
    · 官方示例是 `from_conn_string`, 我们要**自建连接池**喂给它
      （行工厂必须 dict_row, 否则 saver 读到的行键名异常,
       表现为"记忆写进去读不出来"）。
  ⇒ 这三点任一不成立, 切片 5.4 的写法就得改 —— 所以先跑这个探针。

它证明四件事:
  ① saver 能用我们自建的 AsyncConnectionPool 跑 setup() 并建出表;
  ② 一个**最小 LangGraph 图**能带着这个 checkpointer 跑完并把状态读回来
     （端到端, 但不碰 LLM —— 不发任何外部请求）;
  ③ thread_id 加包前缀后的**隔离语义**成立:
     同一个 conversation_id 在不同 pack 前缀下**互相看不见**;
  ④ 关闭路径**不再依赖 saver.conn.close()**
     （sqlite 时代 saver.conn 是 aiosqlite 连接, PG 时代 saver.conn 是连接池,
      池的 close 是协程 ⇒ 旧写法必然坏）。

退出码:
  0 = 四件事全部成立（可以按计划推进切片 5.4）
  1 = 有断言不成立（方案要改）
  4 = **没跑到**（PG 连不上 / 依赖缺失）—— 按项目纪律, "没跑到"算失败
================================================================
"""

import asyncio
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

#: 没跑到 = 失败（与 scripts/dev/probe_*_red.py 的约定一致）
EXIT_NOT_RUN = 4


async def _probe() -> int:
    from app.storage import get_async_pool
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.message import MessagesState

    pool = await get_async_pool()
    print(f"[probe] 连接池已建: {pool!r}")

    # ---------- ① setup() 建表 ----------
    saver = AsyncPostgresSaver(conn=pool)
    await saver.setup()
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' ORDER BY table_name"
        )
        # ⚠️ 异步池的行工厂是 dict_row（saver 要求）⇒ 行是 dict, 不能按 r[0] 取
        tables = [r["table_name"] for r in await cur.fetchall()]
    print(f"[probe] public 表: {tables}")
    for required in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        if required not in tables:
            print(f"[probe] ❌ 缺表 {required} —— saver.setup() 没建出来")
            return 1
    print("[probe] ① setup() 建表 OK")

    # ---------- ② 最小图端到端 ----------
    def _node(state: MessagesState) -> dict:
        return {"messages": [("ai", "pong-from-probe")]}

    graph = StateGraph(MessagesState)
    graph.add_node("probe_node", _node)
    graph.add_edge(START, "probe_node")
    graph.add_edge("probe_node", END)
    compiled = graph.compile(checkpointer=saver)

    conv_id = f"probe_conv_{uuid.uuid4().hex[:8]}"
    thread_a = f"it_support:{conv_id}"
    thread_b = f"hr:{conv_id}"

    await compiled.ainvoke(
        {"messages": [("user", "ping")]},
        config={"configurable": {"thread_id": thread_a}},
    )
    state = await saver.aget({"configurable": {"thread_id": thread_a}})
    if not state:
        print("[probe] ❌ aget 读不回刚写入的 checkpoint")
        return 1
    values = state.get("channel_values", {})
    texts = [str(getattr(m, "content", m)) for m in values.get("messages", [])]
    if not any("pong-from-probe" in t for t in texts):
        print(f"[probe] ❌ 读回的消息里没有节点输出: {texts}")
        return 1
    print(f"[probe] ② 最小图端到端 OK (messages={texts})")

    # ---------- ③ 包前缀隔离 ----------
    other = await saver.aget({"configurable": {"thread_id": thread_b}})
    if other:
        print("[probe] ❌ 换包前缀后仍读得到上一个包的状态 —— 隔离不成立")
        return 1
    print("[probe] ③ thread_id 包前缀隔离 OK")

    # ---------- ④ 关闭路径 ----------
    # sqlite 时代: saver.conn 是 aiosqlite 连接 ⇒ await saver.conn.close()
    # pg 时代:     saver.conn 是连接池 ⇒ 池的 close() 是协程, 旧写法必然坏
    if not hasattr(saver, "conn"):
        print("[probe] ❌ saver 没有 conn 属性 —— 与预期不符")
        return 1
    has_async_close = asyncio.iscoroutinefunction(getattr(saver.conn, "close", None))
    print(f"[probe] ④ saver.conn = {type(saver.conn).__name__}, close 是协程 = {has_async_close}")
    if not has_async_close:
        print("[probe] ❌ 池的 close() 不是协程 —— 关闭路径需要另写")
        return 1

    await pool.close()
    print("[probe] ✅ 四件事全部成立 —— 切片 5.4 可按计划推进")
    return 0


def main() -> int:
    # ⚠️ Windows: psycopg3 异步驱动不支持 ProactorEventLoop（Windows 默认策略）
    #   ⇒ 必须在事件循环创建**之前**切到 Selector（见 app/storage/loop.py）。
    from app.storage.loop import ensure_selector_loop_policy

    ensure_selector_loop_policy()
    try:
        return asyncio.run(_probe())
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] 没跑到: {type(exc).__name__}: {exc}")
        print("[probe] 常见原因: PG 没起（docker compose up -d postgres）/ DSN 不对")
        return EXIT_NOT_RUN


if __name__ == "__main__":
    raise SystemExit(main())
