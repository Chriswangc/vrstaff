"""
================================================================
模块名: learn/l5_typed_judgment/_impl/intent_specs.py
作用: 判定层教学副本的意图闭集字面数据 (id / criteria / instructions)
级别: L5 结构化判定 (判定层自足副本)

对应 SPEC: 判定层切入点 1 (意图分类)
对比课程: L5.01 l5_01_choice_intent (Choice 演示)

设计思路:
  1. 为什么这份数据要内联在教学包里?
     → 判定层的意图闭集原本派生自产品侧的领域画像 (app/domain/profiles/
        it_support.py)。产品层在重构中会被删除, 而判定层**整体搬进教学包**
        (specs/anthropic-alignment-refactor-spec.md: 切片 1 删除
        "判定层（搬进教学包）" 与 "Python 领域画像") ⇒ 教学包必须自足。
     → 于是把 id / criteria / instructions 三样**逐字**抄成字面数据。
  2. ⭐ 抄写必须一字不差:
     → 这些文案是**领域知识**, 不是实现细节。判定模型的 criteria 措辞
        对准确率敏感 (knowledge/business 边界用例), 自行改写或简化会
        让教学结论失真。所以这里是搬运, 不是重写。
  3. 为什么保留 INTENT_SPECS 这个 dict 而不是三个平行常量?
     → criteria 是"id → 选项说明"的映射, 与 id 同源; 把它们放一起,
        就不可能只改 id 忘了改 criteria (或反之)。

LangChain/LangGraph 抽象映射:
  - INTENT_SPECS → 判定模型 Choice 问题的 criteria (选项说明), 即
    langchain 里 Literal 分类任务的"类目说明表", 只不过这里的类目
    由一份可读文案承载, 而不是枚举名
  - INTENT_INSTRUCTIONS → 与 with_structured_output 的 instructions 字段同位

运行方式:
  python -m app.learn.l5_typed_judgment._impl.intent_specs   # 打印意图闭集

================================================================
"""

# ============================================================
# 6 意图闭集 —— id → criteria (选项说明)
# ============================================================
# ⚠️ 字面量与原 app/domain/profiles/it_support.py 的 IntentSpec.criteria 逐字一致。
#    顺序与原 profile 的 intents 声明顺序一致 (knowledge → business →
#    troubleshoot → claim → transfer → general)。

INTENT_SPECS: dict[str, str] = {
    "knowledge": (
        "系统知识查询:系统功能、配置项清单、参数说明、接口文档、SLA等级、系统职责分工"
    ),
    "business": (
        "业务流程与运维制度:业务流程怎么跑、权限申请流程、灰度发布流程、"
        "发布管理制度、告警规则、状态流转、业务规则"
    ),
    "troubleshoot": "故障排查:系统报错、错误码、服务异常、性能问题、登录失败",
    "claim": "工单服务:提交工单、查询工单进度、工单处理时效、工单升级、催办、工单提交渠道",
    "transfer": "转人工:明确要求人工、投诉、抱怨机器人解决不了",
    "general": "闲聊:问候、无关话题、超出能力范围",
}


# ============================================================
# 跨意图的通用判定边界 (判定模型的 instructions)
# ============================================================
# ⚠️ 字面量与原 it_support profile 的 INTENT_INSTRUCTIONS 逐字一致。
#    这里承载 knowledge/business 的边界规则 —— 判定层与图内节点讲的是
#    **同一件事**, 只是写法不同 (判定层用『』+ 散文)。

INTENT_INSTRUCTIONS = (
    "判断这条企业内部知识库用户消息的主要意图。"
    "关键边界:knowledge 回答『系统的事实』(有哪些功能/有哪些配置项/参数是多少/接口文档/SLA等级/两个系统怎么分工);"
    "business 回答『流程与制度』(流程怎么走/权限申请流程/灰度发布流程/发布管理制度/告警规则怎么配置)。"
    "判据:问『是什么/有哪些/有多少/怎么分工/有什么区别』→ knowledge;"
    "问『流程怎么走/制度怎么规定/规则怎么配置』→ business。"
    "另外: 出现错误码 (ERR-XXXX) → troubleshoot; 出现工单编号 (TKT-) 或"
    "提交/催办工单/问工单时效或工单入口 → claim; 明确要求人工或真人 → transfer; 问候或无关闲聊 → general。"
)
