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
          ├─→ troubleshooting   ─┼→ safety_compliance → answer_fusion → END
          ├─→ claim_agent       ─┘
          └─→ safety_compliance (supervisor 直接作答)

设计思路:
  1. supervisor 用 LLM bind_tools 做 subagent 选择 (语义路由), 静态
     intent→agent 映射仅作为 LLM 失败时的降级路径 (见 supervisor.py)
  2. 红线不变: 所有业务路径强制收敛 safety_compliance (4 条合规规则)
  3. Checkpointer: SqliteSaver 单例, thread_id = conversation_id —
     多轮记忆从"前端每轮回传 history"改为"服务端 checkpoint 承载",
     前端 history 参数保留但仅在无 checkpointer 的测试场景生效
  4. 全局单例 _graph: 进程级缓存; _checkpointer: sqlite 连接进程级复用

LangChain/LangGraph 抽象映射:
  - workflow.compile(checkpointer=...): 图编译时注入持久化
  - config={"configurable": {"thread_id": ...}}: 按会话隔离状态
  - 静态降级映射 (route_after_entity 旧逻辑) 收编进 supervisor.INTENT_TO_NODE
================================================================
"""

import sqlite3

from app.graph.state import AgentState
from app.graph.supervisor import (
    build_supervisor_graph,
    route_after_intent,
    route_after_supervisor,
)
from app.config import settings


_graph = None
_checkpointer = None
_checkpointer_conn = None


def get_checkpointer():
    """
    SqliteSaver 进程级单例 (Phase 3)

    为什么用 sync 版而不是 AsyncSqliteSaver: 图节点是同步函数,
    astream_events 对 sync checkpointer 的调用在 executor 中执行,
    单文件 sqlite 的写放大可接受; 换 AsyncSqliteSaver 需要托管
    aiosqlite 连接生命周期, 复杂度收益不成比例 (面试加分: 讲清这个权衡)。
    """
    global _checkpointer, _checkpointer_conn
    if _checkpointer is None:
        from langgraph.checkpoint.sqlite import SqliteSaver

        conn = sqlite3.connect(
            settings.CHECKPOINT_DB_PATH,
            check_same_thread=False,
        )
        _checkpointer_conn = conn
        _checkpointer = SqliteSaver(conn)
    return _checkpointer


def build_graph():
    """构建 Supervisor 编排图 (含 checkpointer 持久化)"""
    return build_supervisor_graph(checkpointer=get_checkpointer())


def get_graph():
    """获取编译后的 LangGraph 单例"""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph
