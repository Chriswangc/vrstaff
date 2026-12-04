"""
================================================================
模块名: app/domain/employees_profiles/researcher.py
作用: 深度研究员岗位声明（基于 deepagents 的第六个虚拟员工）

设计思路:
  1. ⭐ 为什么研究员独立于 HR/财务/销售/运营 profile?
     → 这不是一个"新领域", 而是"一种新的工作方式"。deepagents 提供
       sub-agent 委派 / 上下文管理 / skills / 跨会话 memory, 适合长程
       多步任务 —— 例如"调研 X 系统在我们公司的集成方式, 涉及 IT/
       HR/财务三个流程, 给我一份整合说明"。
     → 复用 it_support 域的共享知识库(同 BaseEmployeeAgent 默认行为),
       检索走 grounded_retrieve, 不重复造 KG schema; 真正的差异在
       _run_turn —— 由 deepagents.create_deep_agent 接管循环(见
       app/agents/deep_employee.py)。
     → handoff_targets 是**完全图**: 5 个现有员工 + 自身 = 6 个。
       研究员是"兜底升级" —— 当一个跨岗位问题被识别为"长程研究",
       派单给它, 它内部用 sub-agent 把活再拆给具体岗位。环由
       find_cycle 在加载期拒, 不靠运行期跳数兜底。

  2. 风险档:
     → 它默认是"研究"角色, 不写入业务系统; 真正要写(创建工单 / 跑
       pipeline)仍由具体岗位员工在 _run_tool_loop 里经 ActionBus 落账。
       这里 risk_overrides 留空 —— 不收紧, 不放宽, 让基线生效。
================================================================
"""

EMPLOYEE = {
    "employee_id": "researcher",
    "display_name": "深度研究员",
    "title": "深度研究员",
    "node": "researcher_employee",
    # ⭐ 员工的确定性意图 (2026-10-21): 研究员承接跨岗位的**资料与流程**调研
    #   → business。⚠️ 它是"兜底升级"岗位, 真正的执行仍由具体岗位做。
    "intent": "business",
    # ⭐ 完全图: 与 5 个现有员工互相可转交, 构成 6 节点对称网络。
    #   find_cycle 在加载期拒掉任何长度 ≥ 3 的环(a↔b 双向是合法场景)。
    #   真实运行期跳数由 tasks/handoff.py::DEFAULT_MAX_HOPS 兜底。
    "handoff_targets": (
        "it_support",
        "hr_assistant",
        "finance",
        "sales",
        "ops",
    ),
    "risk_overrides": {},
    "avatar": "researcher",
    "description": "长程多步研究 / 子任务委派 / 上下文管理 / 跨岗位整合",
    "duties": (
        "长程多步任务规划: 把用户的大问题拆成可逐步验证的小任务",
        "子任务委派: 通过 deepagents 的 task 工具委派子 agent, 上下文隔离",
        "检索/阅读/总结的迭代循环: 检索 → 阅读 → 总结 → 再检索, 直到答完",
        "跨岗位资料整合: 整合 IT/HR/财务/销售/运营多岗位资料, 形成统一答复",
        "持久化跨会话记忆: 与历史研究的项目记忆保留, 跨会话复用",
    ),
}
