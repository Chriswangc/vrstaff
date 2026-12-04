"""
================================================================
模块名: dispatch_log.py
作用: 侧车字段 dispatch_log 的读写 (轮次 / 已用 agent / 追加记录)
级别: L0 工业基线（与 app/graph/escalation.py 同级）
对应 SPEC: specs/agents-spec.md（多跳编排 · 侧车字段）

设计思路:
  1. ⭐ 为什么单独一个模块, 而不是放在 supervisor.py 里:
     supervisor.py **import** 了 app/agents/safety.py (安全层是收敛红线),
     所以 safety.py **不能**反过来 import supervisor.py —— 那是循环导入。
     而"这一轮是第几轮 / 已经派过谁"这两个问题, safety 与 supervisor
     都要回答(前者要判预算, 后者要摘工具)。
     于是把这两个问题下沉到这里: 本模块**不 import 任何 app.* 的业务模块**,
     只依赖 app.graph.state(纯 TypedDict), 两侧都能安全地依赖它。

  2. ⭐ 轮次的定义是"**完成的承接轮数**", 不是"dispatch 次数":
       · 每条业务路径的终点都是 safety 层, 所以 safety 执行一次 = 一轮结束。
       · safety 每执行一次就往 dispatch_log 追加一条 type="escalation" 的记录,
         于是"已完成的轮数" = escalation 记录数。
     为什么不用 dispatch 次数: 闲聊/转人工短路路径**没有 dispatch 记录**
     (它不经过 supervisor), 用 dispatch 计数会让那条路径永远停在第 0 轮,
     于是硬上限对它无效 —— 表现为"闲聊问题被反复重试"。

  3. 轮次编号是 1-based: current_hop() 返回"本轮是第几轮"。
     第 1 轮 = 第一次进业务节点。跳数上限 SUPERVISOR_MAX_HOPS=1 时,
     第 1 轮就判定"预算用完" → 行为与重构前逐字一致(回滚开关);
     =2 时最多两轮。

运行方式:
  python -m app.graph.dispatch_log
================================================================
"""

from app.graph.state import AgentState


def entries(state: AgentState) -> list[dict]:
    """state 里的调度轨迹。

    ⚠️ 脏值一律归一成空列表: state 可能来自 checkpoint 反序列化,
      也可能被上游节点写成 None(AGENTS.md §11.2 那个坑)。
      这里返回**副本**, 调用方随便改都不会污染 state 里的原列表。
    """
    log = state.get("dispatch_log")
    return list(log) if isinstance(log, list) else []


def pass_count(state: AgentState) -> int:
    """已完成的**承接轮数**(= safety 层已执行过的次数)。"""
    return sum(1 for e in entries(state) if e.get("type") == "escalation")


def current_hop(state: AgentState) -> int:
    """本轮是第几轮 (1-based)。

    ⚠️ 调用方拿到的永远是">= 1" —— 因为调用它的时候, 本轮已经开始了。
    """
    return pass_count(state) + 1


def latest_produce_hop(state: AgentState) -> int:
    """**最近一批产出**属于第几轮 (没有产出记录时返回 0)。

    ⭐⭐ 为什么"本跳产出优先"不能用 current_hop 判 (2026-10-25 实测 off-by-one):

      pass_count 数的是 escalation 记录, 而 safety 节点在返回时
      **无条件**追加一条本跳的 escalation 记录 (escalate=False 也记)。
      于是"刚跑完的那一轮"在两个调用点上的 current_hop 不一样:

        · safety 调 select_primary_for_state 时: escalation 还没追加
          → current_hop == 产出记录的 hop (匹配 ✓)
        · fusion (answer_fusion 在 safety 之后) 调它时: escalation
          **已经追加** → current_hop == 产出 hop + 1 (永远匹配不上 ✗)

      后果: fusion 里"本跳产出优先"恒失效, 悄悄退回静态 fusion_priority ——
      回环第二跳的新答案被降成"补充要点", 与"第二跳产出优先"的人工决策
      (2026-10-21, D5/E2) 相反。单测夹具若不复现"safety 先追加"的真实
      时序, 这类缺陷全绿通过。

      ⇒ "本跳产出"的正确判据是**产出记录自身的最大 hop** ——
        它与调用点在 safety 之前还是之后无关, 两个调用点语义一致。
    """
    # 显式循环而非 comprehension: isinstance 收窄发生在条件里,
    #   输出表达式 e.get("hop") 仍是 int | None (mypy [return-value])
    hops: list[int] = []
    for e in entries(state):
        hop = e.get("hop")
        if e.get("type") == ENTRY_PRODUCE and isinstance(hop, int):
            hops.append(hop)
    return max(hops) if hops else 0


def used_agents(state: AgentState) -> list[str]:
    """已经**承接过问题**的节点 (节点名)。

    ⚠️ 只认 type=="dispatch" 的记录 —— 升级判定记录(type=="escalation")
      里的 decision 字段装的是"要不要再跳", 不是节点名, 混进来会让
      "已派过谁"变成一个永远匹配不上的垃圾值。

    ⭐⭐ 2026-10-21: **生产记录(type=="produce")也要算**。
      原因: 有一条路径**根本不经过 supervisor** —— 方案 D2 的
      `route_after_entity` 直连路由(意图落点唯一 + 置信度够高 →
      直接进业务节点, 省掉 supervisor 的 LLM 往返)。
      于是那条路径上**没有任何 dispatch 记录**, 只有业务 agent 自己
      写的 produce 记录。

      后果实测(黄金集第三轮): 直连路径跑完第一跳后,
      `used_agents` 返回空列表 → supervisor 的"第二跳必须换人"
      过滤**摘不掉任何工具** → LLM 重新挑了**同一个** agent →
      同一个输出键被**新答案覆盖** → 而安全层的声明标志是整轮次的,
      新答案跳过了免责声明 → **对外答案一条合规声明都没有**。

      也就是说: "已派过谁"的口径必须是"**谁承接过**", 而不是
      "谁被 supervisor 派过" —— 后者漏掉了直连路径, 而那正是
      回环判据里"还有没有人能接"的依据。
    """
    out: list[str] = []
    for e in entries(state):
        node = ""
        if e.get("type") == "dispatch" and e.get("decision"):
            node = e["decision"]
        elif e.get("type") == ENTRY_PRODUCE and e.get("node"):
            node = e["node"]
        if node and node not in out:
            out.append(node)
    return out


# ============================================================
# 生产者归因 (2026-10-21, 方案 E2)
# ============================================================
# ⭐ 为什么需要:
#   agent_outputs 是一个**扁平 dict**, 多个节点可以写**同一个键** ——
#   而且这不是意外, 是**有意为之**: 三个员工(it_support/finance/ops)
#   都写 "knowledge", 两个员工(hr_assistant/sales)都写 "business",
#   因为 fusion_priority 里只有这几档, 员工复用它们才能被选中。
#
#   于是"答案被覆盖"是常态而非异常: 员工转交(handoff)时, 接手人
#   写的键与转交人**完全相同** → 覆盖 → 前一个答案静默消失。
#
#   后果不是"答案错了"(覆盖正是期望行为), 而是**没人说得清答案是谁写的**:
#   排查时看到 agent_outputs["knowledge"], 无法区分是知识管家写的、
#   还是财务员工写的、还是转交后的 IT 员工写的。
#
#   处置不是"禁止碰撞"(那会推翻员工复用键的设计), 而是**记录生产者**:
#   谁写谁记, 于是 collisions() 能明确回答"这个键被谁覆盖过"。

#: 记录类型: 生产者(某个节点写了某个输出键)
ENTRY_PRODUCE = "produce"


def producers(state: AgentState) -> dict[str, list[str]]:
    """output_key → 写过它的节点列表 (按时间顺序)。

    ⚠️ 一个键可能有**多个**生产者 —— 那正是碰撞, 见 collisions()。
    """
    out: dict[str, list[str]] = {}
    for e in entries(state):
        if e.get("type") != ENTRY_PRODUCE:
            continue
        key = e.get("output_key")
        node = e.get("node")
        if not key or not node:
            continue
        out.setdefault(key, []).append(node)
    return out


def producer_of(state: AgentState, output_key: str) -> str:
    """最后写过该输出键的节点名 (没有记录时返回空串)。

    ⚠️ "最后一个"才是当前生效的答案 —— 覆盖是**后写赢**。
    """
    nodes = producers(state).get(output_key) or []
    return nodes[-1] if nodes else ""


def collisions(state: AgentState) -> list[dict]:
    """同一个输出键被**多个不同节点**写过的记录 (覆盖发生了)。

    返回 [{"output_key": ..., "nodes": [...]}], 按首次出现顺序。

    ⚠️ 这是**观测**, 不是错误 —— 员工复用键是设计意图。
       它的用处是: 出现"答案莫名其妙变了"时, 能立刻定位到是谁覆盖的。
    """
    out: list[dict] = []
    seen: set[str] = set()
    for key, nodes in producers(state).items():
        distinct = list(dict.fromkeys(nodes))
        if len(distinct) > 1:
            out.append({"output_key": key, "nodes": distinct})
            seen.add(key)
    return out


def append(state: AgentState, entry: dict) -> list[dict]:
    """在现有轨迹后追加一条。

    ⚠️ 返回的是**完整列表**, 不是增量 —— LangGraph 的 state 更新是
    覆盖式的, 节点只回传增量会把之前的记录**清空**(这正是本函数
    存在的理由: 两侧都容易写错, 所以只留一个入口)。
    """
    return [*entries(state), entry]


# ============================================================
# 派单上下文 (2026-10-23, 批次 7-I · D-4 的可观测那一半)
# ============================================================
# ⭐ 背景: 审计 D-4 指出"supervisor 的 prompt 拿不到 intent 与 entities",
#   于是**同一个问题被分类两次**(上游 intent 节点已经抽出了错误码/工单号,
#   supervisor 只能让模型重新从字符串里认一遍), 而
#   "intent 与 supervisor 决策不一致"这件事**无人观测**(本模块只记 decision)。
#
#   本批的处置(经用户拍板): **不动 prompt 模板、不动黄金集基线** ——
#   黄金集跑的是**整图**(含 supervisor), 任何 prompt 改动都会动基线。
#   ⇒ 能做的是把上游已经产出的结构化证据**带进派单上下文**:
#     · 每条派单记录都带上 intent + entities(不再丢弃上游证据)
#     · 每条派单记录都带上 intent_node(该 intent 映射到哪个节点)
#       ⇒ "决策与 intent 不一致"这件事变成**可读的事实**, 而不是猜测
#
#   ⚠️ 为什么"不一致"要能被看见: 它是"上游分类与下游派单打架"的唯一信号。
#     打架时不一定出错(LLM 可能更懂), 但**没有人知道它发生了**。


def upstream_context(state: AgentState) -> dict:
    """上游已产出的结构化证据(intent + entities) —— 派单上下文的公共部分。

    ⚠️ entities 必须是**列表**: state.get("entities") 在"键存在但值为 None"
      时返回 None, 直接透传会让下游遍历炸掉(AGENTS.md §11.2 那个坑)。
    """
    entities = state.get("entities") or []
    if not isinstance(entities, list):
        entities = []
    return {
        "intent": state.get("intent") or "",
        "entities": list(entities),
    }


def append_dispatch(state: AgentState, entry: dict) -> list[dict]:
    """追加一条**派单**记录 —— 自动带上上游结构化证据(intent/entities)。

    ⚠️ 上下文放在**前**面: 调用方显式给的键优先(不许被上下文覆盖)。
    """
    return append(state, {**upstream_context(state), **entry})


def intent_mismatches(state: AgentState) -> list[dict]:
    """intent 与派单决策**不一致**的记录 (D-4 的可观测出口)。

    判据: 决策节点 ≠ 该 intent 映射到的节点(intent_node)。
      · "direct"(supervisor 直接作答)是**合法分支**, 不算不一致。
      · 员工节点派单不算不一致 (2026-10-26): 主管的落点是**岗位**而不是
        intent→节点映射表里的业务节点 —— 岗位与意图是两个正交维度,
        "intent=business 却派给了 finance_employee"恰恰是岗位维度在正确
        工作。此处曾**没有**豁免: 旧注释写着"员工派单不参与"而代码里没有
        任何豁免逻辑, 主管经 consult 工具派员工时每一条都会被记成
        "上游分类与下游派单打架"的假告警。

    ⚠️ 员工节点集合从注册表**派生**, 不手写第二份清单 —— 加员工忘更新
      豁免集合时, 假告警会静默回来。

    返回: [{"hop", "intent", "intent_node", "decision", "source"}, ...]
    """
    # 惰性 import: 本模块刻意不 import 任何 app.* 业务模块(见模块 docstring
    # 第 1 点 —— supervisor 与 safety 两侧都要能安全依赖它), 注册表在
    # **调用时**才解析。domain.employees 不反向依赖 graph.*, 无成环风险。
    from app.domain.employees import load_employees

    employee_nodes = {spec.node for spec in load_employees().values() if spec.node}
    out: list[dict] = []
    for e in entries(state):
        if e.get("type") != "dispatch":
            continue
        decision = e.get("decision") or ""
        intent_node = e.get("intent_node") or ""
        if not decision or not intent_node:
            continue
        if decision == intent_node or decision == "direct":
            continue
        if decision in employee_nodes:
            continue
        out.append(
            {
                "hop": e.get("hop"),
                "intent": e.get("intent") or "",
                "intent_node": intent_node,
                "decision": decision,
                "source": e.get("source") or "",
            }
        )
    return out
