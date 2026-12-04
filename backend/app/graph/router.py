"""
================================================================
模块名: router.py
作用: LangGraph 编排入口 — Supervisor 多智能体图 + Checkpointer 单例
级别: L0 工业基线 (Phase 3 从静态路由升级为 LLM Supervisor)

对应 SPEC: 多智能体编排 / 意图→Agent 路由
对应面试题: Supervisor 模式 / checkpoint 短期记忆 / thread_id
对比课程: l4_03 Multi-Agent Supervisor / l3_06 Checkpoint

路由结构 (Phase 3):
  intent_recognition →(条件)
    ├─→ general_conversation → safety_compliance → answer_fusion → END
    ├─→ answer_fusion → END                       (transfer 短路)
    └─→ entity_extraction → supervisor →(条件)
          ├─→ knowledge_agent   ─┐
          ├─→ business_agent    ─┤
          ├─→ troubleshooting   ─┼→ diagnostic_gate → safety_compliance → answer_fusion → END
          ├─→ claim_agent       ─┘
          └─→ safety_compliance (supervisor 直接作答)

设计思路:
  1. supervisor 用 LLM bind_tools 做 subagent 选择 (语义路由), 静态
     intent→agent 映射仅作为 LLM 失败时的降级路径 (见 supervisor.py)
  2. 红线不变: 所有业务路径强制收敛 safety_compliance (4 条合规规则)
  3. Checkpointer: AsyncSqliteSaver 单例, thread_id = conversation_id —
     ⚠️ 必须用 async 版: 图通过 astream_events/ainvoke 异步执行,
     同步 SqliteSaver 会直接 NotImplementedError (黄金集回归抓出的 bug);
     连接懒初始化 (首次异步调用时建), 进程内复用
  4. get_graph() (同步) 编译不带 checkpointer 的图 — 仅供同步测试场景;
     生产入口 (chat.py / evaluation.runner) 一律 await get_graph_async()
  5. ⭐ 同步图与异步图的缓存**必须隔离** (SPEC orchestration-review-fix-spec
     S1 · A1/P0) —— 完整事故链见下方 _graph_sync/_graph_async 的模块级注释;
     守卫: tests/graph/test_router_cache_separation.py (双方向断言)

LangChain/LangGraph 抽象映射:
  - workflow.compile(checkpointer=...): 图编译时注入持久化
  - config={"configurable": {"thread_id": ...}}: 按会话隔离状态
  - 静态降级映射 (route_after_entity 旧逻辑) 收编进 supervisor.INTENT_TO_NODE
================================================================
"""

from app.config import settings
from app.graph.supervisor import (
    build_supervisor_graph,
    # ⚠️ 这两个是**兼容性再导出**: 本模块内没有调用它们, 但 router.py 是
    #   图构建的对外入口, 调用方(含 tests/test_graph_router.py)从这里 import。
    #   ruff F401 会把它们当"未使用导入"删掉 —— 那会打断再导出, 且测试只在
    #   import 时报错, 静态检查看不出来。删之前必须确认没有外部 import 本模块的这两个名字。
    route_after_intent,  # noqa: F401  (再导出, 见上)
    route_after_supervisor,  # noqa: F401  (再导出, 见上)
)

# ⭐ 两份缓存, 语义不同, 绝不共享 (SPEC orchestration-review-fix-spec S1 · A1/P0):
#   _graph_async  生产入口 get_graph_async() 编译的图, 编译时挂 AsyncSqliteSaver,
#                 多轮记忆由它承载;
#   _graph_sync   同步 get_graph() 编译的裸图, 无 checkpointer, 仅同步测试场景。
#   曾经两者共享同一个 _graph: 同步路径先调用 → 异步路径拿到未挂 checkpointer
#   的图 → 多轮记忆静默失效, 无报错 (症状与 "恢复轮读不到历史" 同形, 极难定位)。
#   两个方向都必须隔离 —— 反过来 "先异步后同步" 时同步测试会意外写 checkpoint 库。
#   守卫: tests/graph/test_router_cache_separation.py
_graph_async = None
_graph_sync = None
_checkpointer = None


async def get_checkpointer():
    """
    AsyncSqliteSaver 进程级单例 (懒初始化)

    为什么 Async 而不是 Sync SqliteSaver:
      图以 astream_events/ainvoke 异步执行, LangGraph 对异步执行中
      的同步 checkpointer 直接抛 NotImplementedError — 这是黄金集
      回归 (runner --limit 5) 抓出的真实 bug。
    为什么懒初始化: aiosqlite 连接的建立需要事件循环 (await),
      而 import 期没有 loop — 首次异步调用时再建。
    """
    global _checkpointer
    if _checkpointer is None:
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        conn = await aiosqlite.connect(settings.CHECKPOINT_DB_PATH)
        saver = AsyncSqliteSaver(conn)
        await saver.setup()  # 建 checkpoints 表
        _checkpointer = saver
    return _checkpointer


async def get_graph_async():
    """生产入口: 编译带 checkpointer 的图 (chat.py / evaluation.runner)

    ⭐ 缓存独立于同步路径 (_graph_async), 见模块级注释 A1。
    """
    global _graph_async
    if _graph_async is None:
        cp = await get_checkpointer()
        _graph_async = build_supervisor_graph(checkpointer=cp)
    return _graph_async


def build_graph():
    """同步编译 (不带 checkpointer) — 测试/同步兼容场景"""
    return build_supervisor_graph()


def get_graph():
    """同步获取编译图 (无 checkpointer; 生产代码请用 get_graph_async)

    ⭐ 缓存独立于异步路径 (_graph_sync), 见模块级注释 A1。
    """
    global _graph_sync
    if _graph_sync is None:
        _graph_sync = build_graph()
    return _graph_sync


def reset_graph_cache() -> None:
    """清掉已编译的图 (测试用)。

    为什么需要: 节点实例在 **build 时**就被固化进图里了, 所以测试里替换
    app.agents.employees._EMPLOYEE_INSTANCES 之后必须重建图, 否则替身永远
    不生效 —— 而症状是"断言说没被调用, 其实真图里调的还是旧实例", 极难定位。

    ⚠️ 测试请一律走本函数, 不要直接戳 _graph_sync/_graph_async 模块变量 ——
    变量名会随重构漂移 (S1 把共享 _graph 拆成双缓存时, 戳旧名的测试静默失效),
    公共 API 才是稳定面。
    """
    global _graph_async, _graph_sync, _checkpointer
    _graph_async = None
    _graph_sync = None
    _checkpointer = None


async def close_checkpointer() -> None:
    """关闭 checkpointer 持有的 aiosqlite 连接。**进程退出前必须调。**

    ⭐⭐ 2026-10-21 实测: 不调的话进程**永远不退出** ——
      aiosqlite 的 Connection 背后是一个**非守护线程**, 它在
      `close()` 之前会一直跑 `run()` 循环; 而 CPython 退出时要 join
      所有非守护线程 → 进程卡在解释器关闭阶段, CPU 归零、什么都不再发生。
      症状极具误导性: 评估的活**全都干完了**(最后一条 llm span 已经落库),
      报告也算了, 但 stdout 因为缓冲**从没 flush** 出来 —— 看上去像
      "评估跑了一半卡住", 实际是"跑完了但退不出去"。
      ⚠️ 排查抓手: 看 agent_traces 的最后一条时间戳 vs 当前时间 ——
      两者相差几分钟且 CPU 为 0 → 不是"还在跑", 是"退不出去"。

    为什么之前没人发现: 服务端进程是被外部 kill 的(不需要自己退出),
    只有**一次性脚本**(app/evaluation/runner.py) 才会撞上 ——
    而它恰好是 AGENTS.md 里写着"评估黄金集"的那条命令。
    """
    global _checkpointer
    saver = _checkpointer
    _checkpointer = None
    if saver is None:
        return
    conn = getattr(saver, "conn", None)
    if conn is None:
        return
    try:
        await conn.close()
    except Exception:
        # 关闭失败不该影响退出 —— 进程本来就要结束了
        pass
