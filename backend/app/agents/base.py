"""
================================================================
模块名: base.py
作用: Agent 基类 — 定义所有 Agent 的公共接口

设计思路:
  1. 为什么需要基类？
     → 9 个 Agent 有共同的模式：接收 State → 处理 → 返回 State
     → 基类强制统一接口，方便 LangGraph 编排
  2. 为什么用 __call__ 而不是 run()？
     → LangGraph 的节点函数签名是 (state) -> dict，__call__ 自然适配
================================================================
"""

import logging
from abc import ABC, abstractmethod

from app.graph.state import AgentState
from app.utils.text_guard import strip_control_chars

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """
    Agent 基类

    所有 Agent 必须实现 __call__ 方法，接收 State 返回部分 State 更新

    使用示例:
        class MyAgent(BaseAgent):
            name = "my_agent"
            description = "我的 Agent"

            def __call__(self, state: AgentState) -> dict:
                # 处理逻辑
                return {"agent_outputs": {"my_agent": "result"}}
    """

    # Agent 名称（用于日志和调试）
    name: str = "base"

    # ⭐ 本 Agent 往 `agent_outputs` 里写的键（ADR-0004）
    #
    # 为什么要显式声明: 程序里有**三套**名字在流通 ——
    #   图节点名  knowledge_agent / troubleshooting / general_conversation …
    #   输出键    knowledge / troubleshoot / general …
    #   白名单    ANSWER_STREAM_NODES(节点名) 与 fusion_priority(输出键)
    # 以前 `astream` 靠 `name.replace("_agent", "")` **猜**这个映射, 5 个里错 2 个
    # (troubleshooting→troubleshoot 少个 i, general_conversation→general)。
    # 而且 supervisor.py 曾把节点名当输出键写进 agent_outputs, fusion 永远读不到。
    #
    # 键是**写它的那一方**的责任, 所以声明放在 agent 旁边: 把映射挪到集中注册表
    # 正是当初 replace() 那个 bug 的成因 —— 知识离开使用点就会漂移。
    # 留空表示本 Agent 不写 agent_outputs(intent/entity/safety 等)。
    output_key: str = ""

    # Agent 描述
    description: str = "Base agent"

    @abstractmethod
    def __call__(self, state: AgentState) -> dict:
        """
        执行 Agent 逻辑

        参数:
            state: 当前 AgentState

        返回:
            部分 State 更新的字典（不需要返回完整 State）
            例如: {"intent": "product", "entities": [...]}
        """
        pass

# ⚠️ 原来的 `astream` 已删除 (ADR-0004)。它做过的三件事没有一件是活的:
#   1. LangGraph 对普通对象节点**只调 `__call__`** —— 探针脚本 (真实 StateGraph
#      + astream_events) 实测 astream 从未被触发, 整段是死代码。
#   2. 它的键推导 `name.replace("_agent", "")` 在 5 个产答案的 agent 里错 2 个。
#   3. 兜底 `get("final_answer", "")` 里的 `final_answer` 键**全仓无人写入**
#      (fusion 写的真键是 "final"), 即使被调用也永远不触发。
#
# 真流式来自 llm.py 的 `streaming=True` + astream_events 的 on_chat_model_stream,
# 按**节点名**过滤 (ANSWER_STREAM_NODES)。保留"把已生成的答案按 4 字符切块 +
# sleep 5ms"的模拟流式, 只会让人以为可以删掉 streaming=True。

    def log(self, message: str):
        """统一日志输出

        ⚠️ 走 logger 而非 print: Agent 的每一次调度都会打一行, 而 print
        不受日志级别控制、无法被任何采集器收到。生产部署里这些行要么淹没在
        stdout 里没人看, 要么在 DEBUG 关闭后仍然刷屏 —— 两种都让人无法
        用"关掉日志"来降噪。

        ⭐ 日志里的用户原文一律**单行化** (2026-11-19 B-02):
          多个 agent 会把用户消息摘录进日志 (如 `user_message[:50]`),
          而用户可以在消息里塞 `\\n` —— 那样就能**伪造出一整行日志**
          ("[Agent:supervisor] 派单成功")。日志是按行读的, 于是"发生过"
          与"没发生过"变成同一种东西, 排障时读到的可能是用户写的。
          ⇒ 出口统一把控制字符与 ANSI 转义序列换成空格。
        """
        logger.info("[Agent:%s] %s", self.name, strip_control_chars(message))

    # ============================================================
    # 生产者归因 (2026-10-21, 方案 E2)
    # ============================================================

    def with_producer(self, state: AgentState, result: dict) -> dict:
        """在返回值里补一条 "谁写了哪个输出键" 的记录。

        ⭐ 为什么由**写答案的一方**自己记, 而不是由派单方(supervisor)记:
          派单方只覆盖"经它派出去"的路径。而**直连路由**
          (route_after_entity 的 direct_route)与**员工路径**都不经过
          supervisor —— 派单方在那两条路上记不到, 溯源就断在那儿,
          而断掉的那段恰恰最需要溯源(员工转交时的答案覆盖)。
          "谁写谁记" 没有盲区。

        ⚠️ 记 type="produce" 而不是 type="dispatch":
          dispatch 的 decision 字段装的是"派了谁"(节点名), produce 的
          node 字段装的是"写了答案的是谁", 两者在员工路径上**不是**一回事
          (派单方 = employee_dispatch, 生产者 = 具体岗位员工)。
          分开记, used_agents() 不会被污染。

        ⚠️ output_key 为空的 Agent(intent/entity/safety/fusion)不写答案,
          所以不记 —— 记了就是噪声, 还会把"生产者"的语义搞脏。
        """
        key = self.output_key
        if not key:
            return result
        from app.graph.dispatch_log import current_hop
        from app.graph.dispatch_log import entries as _entries

        record = {
            "type": "produce",
            "node": self.name,
            "output_key": key,
            "hop": current_hop(state),
        }
        # ⚠️ 必须**合并**而不是覆盖: 调用方可能已经在 result 里带了
        #   dispatch_log (supervisor 的 direct 分支就是先记一条派单,
        #   再写答案)。直接覆盖会**静默丢掉**那条派单记录 ——
        #   而那条记录正是"派了谁"的事实, 丢了就只剩"谁写了"。
        base = result.get("dispatch_log")
        if not isinstance(base, list):
            base = _entries(state)
        out = dict(result)
        out["dispatch_log"] = [*base, record]
        return out


def message_text(content: object) -> str:
    """msg.content 的 str 收窄 (8-AI 类型组共享)。

    langchain 的 content 联合是 `str | list[str | dict]`(多模态形态);
    本项目全部按纯文本使用 —— list 形态取各段 text 拼接, 其余 str()。
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            p.get("text", "") for p in content if isinstance(p, dict)
        )
    return str(content)
