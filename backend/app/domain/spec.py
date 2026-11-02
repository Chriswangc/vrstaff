"""
================================================================
模块名: app/domain/spec.py
作用: DomainProfile —— 领域中立的企业多角色 Agent 配置契约（纯数据结构，无 I/O）
================================================================
设计思路:
  1. 为什么需要它?
     领域硬编码此前被独立写死了 **8 份** 且已开始漂移:
     6 个意图散落在 intent.py 的 Literal / INTENT_SYSTEM_PROMPT、
     judgment/intent.py 的 VALID_INTENTS+INTENT_CRITERIA+INTENT_INSTRUCTIONS、
     supervisor.py 的 @tool docstring + TOOL_NODE + INTENT_TO_NODE + 派单 prompt、
     chat.py 的 ROLE_MAP。前端还有 3 份（chat.ts 的默认受理组、
     ThinkingProcess 的 INTENT_LABEL、TraceRail 的 INTENT_LABEL —— 两份
     甚至对 troubleshoot 给出不同中文："排障" vs "故障排查"）。
     泛化的真实卡点不是架构（共享 RAG 层代码里已经成立）,
     而是**没有单一真相源**。本模块就是那个真相源。

  2. 字段边界按「≥2 处调用点」推导
     每个字段都能在今天的副本里找到 ≥2 个消费点。找不到的字段不放进来 ——
     放进来的字段迟早会变成"只有 IT 域填了、其他域留空"的僵尸配置。

  3. ⭐ 刻意**不含**: 检索参数(top_k/n_results/RRF k)、I/O 参数、图拓扑。
     拓扑是内核常量（11 节点固定），检索参数是工程调优不是领域语义。
     把它们塞进 profile 会让"换领域"变成"重写整个系统"。

  4. 全部 frozen dataclass: profile 是**只读**的全局单例，
     任何请求期修改都会造成跨会话串味（约定 #14 关心的那类静默故障）。

LangChain/LangGraph 抽象映射:
  - DomainProfile 之于本项目 ≈ LangChain 的 configurable_fields（运行时可配置部分）
    与结构性配置（不可配置部分）的分界: 本 profile 只承载**语义**配置
================================================================
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

# ============================================================
# 合规声明的强制关键词
# ============================================================
# ⚠️ 放在 domain 层而不是 evaluation 层, 是为了**依赖方向**:
#   评估规则(app/evaluation/rules.py)反过来 import 这里。
#   之前是 loader 在校验时 import evaluation.rules, 形成 domain → evaluation 的
#   反向依赖 —— 既不干净, 又会在 evaluation 的依赖链被替换/打桩时炸掉
#   (test_chat_sse_auth 用替身替换 app.utils.security, 于是整个 app.api.chat
#   import 失败, 5 条用例直接 ERROR)。
#   "这条声明必须包含哪些词"是**领域契约**(每个域的声明都得覆盖),
#   评估只是它的检查方之一, 所以定义权在 domain。
#
# ⭐ 改 disclaimer 措辞时, 这里与各 profile 必须同步 —— 少任何一个词,
#   评估门禁就会一票否决, 而报错信息完全看不出是两个文件没同步。
REQUIRED_DISCLAIMER_KEYWORDS: tuple[str, ...] = (
    "以上信息仅供参考",
    "技术文档",
    "系统实际配置",
    "联系运维",
)


# ============================================================
# 角色（Agent 的人格化呈现）
# ============================================================

@dataclass(frozen=True)
class RoleSpec:
    """一个客服角色。

    ⚠️ name 与 agent_label 是**两个**字段, 不要合并:
       ROLE_MAP 写 "IT工程师"（无空格）, _AGENT_LABELS 写 "IT 工程师"（有空格）,
       前端两处分别消费。合并会让其中一处的显示被改掉。
    """
    name: str                      # 对外展示名（ROLE_MAP）
    badge: str                     # 单字徽标
    color: str                     # 徽标颜色
    step_label: str = ""           # 思考面板步骤名（STEP_INFO）
    step_desc: str = ""            # 思考面板步骤说明
    no_result_text: str = ""       # 检索无结果时的兜底话术
    agent_label: str = ""          # a2a 调度面板里的 Agent 名（_AGENT_LABELS）
    focus_entity_types: tuple[str, ...] = ()   # 需要触发诊断追问的实体类型


# ============================================================
# 意图
# ============================================================

@dataclass(frozen=True)
class IntentSpec:
    """一个意图 —— 图路由 + 派单 + 分类 prompt 的唯一真相源。

    ⚠️ node 是**图节点名**（内核拓扑常量），不是 Agent 类名。
       拓扑固定（Q1-A 决策），profile 只声明"哪个意图落到哪个已注册节点"。
    """
    id: str
    role: RoleSpec
    node: str | None = None                    # None = 短路/由 supervisor 直答
    tool_name: str | None = None               # supervisor bind_tools 用的工具名
    routing_desc: str = ""                     # @tool docstring + 派单规则行
    criteria: str = ""                         # 判定模型 Choice 的紧凑描述
    # prompt 里 "- {id}: ..." 那一行的描述部分（与 criteria 同义不同措辞）
    prompt_description_line: str = ""
    few_shots: tuple[str, ...] = ()            # 分类示例，只讲判定依据
    short_circuit: str | None = None           # 跳过 subagent 直达的节点
    # ⭐ 是否可**确定性直连** (2026-10-21, 方案 D2):
    #   True = 该意图的落点是唯一的, 不需要 LLM 再判一次"叫谁" →
    #   supervisor 这一跳可以**跳过**, 直接进该意图的业务节点。
    #
    # ⚠️ 为什么这是**领域判断**而不是技术判断:
    #   "knowledge 与 business 的边界永远重叠" → 两者**永不**直连;
    #   "troubleshoot 就是 troubleshooting" / "claim 就是 claim_agent"
    #   → 落点唯一, 直连零损失。
    #   把这个判断塞进代码里等于把领域知识写死在编排层, 换域就错。
    #
    # ⚠️ 直连的**代价**必须写清楚: 直连**绕过**了 supervisor 的"无 tool_call
    #   时正文兜底直答"能力。也就是说, 走直连的意图拿不到"supervisor 直接
    #   作答"这条路 —— 这是**可接受的取舍**(这些意图本就不该直答),
    #   但它是本字段存在代价, 不是纯粹的优化。
    direct_route: bool = False
    # 空态推荐词：用户在空白对话框里点的第一个问题，原样当 user 消息发出。
    # ⭐ 之所以是**每个意图一个**而不是一个自由列表:
    #   "推荐的这些问题, 系统答得了吗" 由结构保证 —— 有 node 的意图才需要填,
    #   漏填在启动期被 loader 拦下（§8.2: 不能验证的字段等于没写）。
    #   若做成一个独立列表, 写错的 intent_id 要靠额外的对应性校验才拦得住。
    sample_question: str = ""


# ============================================================
# 实体与知识图谱
# ============================================================

@dataclass(frozen=True)
class EntityTypeSpec:
    """一种可抽取的实体类型及其图谱标签。"""
    type: str            # 抽取输出的 type 值
    kg_label: str        # Neo4j 节点标签
    description: str     # 抽取 prompt 里的描述行
    examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class KGSpec:
    """图谱标签集与关系集。"""
    node_labels: Mapping[str, str] = field(default_factory=dict)  # label → 中文显示名
    relations: tuple[str, ...] = ()


# ============================================================
# 转人工 / 安全
# ============================================================

@dataclass(frozen=True)
class TransferSpec:
    """转人工的受理组、热线与可执行的下一步。

    ⚠️ 受理组必须**按 intent 分流**（troubleshoot→技术支持 / claim→工单中心）。
       统一转 IT 服务台会让用户"转了还是找不到人"。
    """
    groups: Mapping[str, str] = field(default_factory=dict)   # intent → 受理组
    hotline: str = ""
    hours: str = ""
    next_steps: str = ""          # 规则 3 的可执行下一步全文
    handoff_text: str = ""        # fusion 的转人工正文
    # ⭐⭐ 响应时限 (2026-10-30 批次 8-P): 此前这句只出现在 next_steps 的正文里,
    #   前端转人工卡片**另写了一份**("紧急故障 15 分钟内响应") ⇒ 同一句承诺有两个副本,
    #   改 profile 只会改到一半 ⇒ 界面可能显示一个**已经不承诺**的时限。
    # ⇒ 现在它是本 spec 的一个字段, 由 profile 单点声明, 后端下发, 前端只读。
    sla_text: str = ""


@dataclass(frozen=True)
class SafetySpec:
    """5 条确定性规则的文案与关键词。

    ⚠️ disclaimer 必须与 evaluation/rules.py 的关键词保持一致，
       否则 CI 门禁一票否决（见 tests/test_disclaimer_eval_consistency.py）。
    """
    disclaimer: str = ""
    ticket_timeline_notice: str = ""
    privacy_notice: str = ""
    confidential_notice: str = ""
    transfer_keywords: tuple[str, ...] = ()
    confidential_keywords: tuple[str, ...] = ()


# ============================================================
# 诊断能力（Q7：编排留内核，内容进 profile）
# ============================================================

@dataclass(frozen=True)
class DiagnosticSpec:
    """诊断 Agent 的**能力声明**（不是内容配置 —— 见下方"为什么没有内容字段"）。

    编排本身（ReAct 循环 + recursion_limit + interrupt gate）留在内核
    —— 那是面试讲点且与领域无关。未声明 diagnostic 的域，
    diagnostic_gate 节点直通，不挂起。

    ⭐⭐ 为什么这里**只有能力、没有内容**（2026-10-21, 方案 E3）:
      此前这里还有 6 个"内容字段" —— system_prompt / repo_inventory /
      sample_cases / report_templates / report_markers / confidence_markers。
      它们**全部是僵尸字段**: 全项目没有任何一处读它们 (真实内容硬编码在
      agents/diagnostic_prompt.py 的 IT 文案里)。

      "僵尸字段"是最阴的一类配置腐烂 —— 它**看起来是配置**(有名字、有类型、
      profile 里还填了值), 于是人以为"改这里就能改行为", 改了却毫无反应;
      而真正生效的那份文案在另一个文件里, 两份慢慢漂移。加载期没有任何东西
      会报错, 因为"字段有值"这件事本身没毛病。

      处置: **删字段**而不是"要求它非空" ——
      删掉之后这类僵尸在**结构上**就不可能再出现 (没有字段可填)。
      真要把诊断文案搬进 profile, 那是一次单独的迁移 (300+ 行 IT 语义),
      搬的时候连同"谁读它"一起搬, 不留半截。

    ⭐ 因此本 dataclass 的字段**一律无默认值**: 加一个带默认值的字段 =
      重新打开僵尸的口子。守卫: tests/domain/test_diagnostic_profile_not_empty.py
    """
    enabled: bool
    tools: tuple[str, ...]
    read_only_tools: tuple[str, ...]


# ============================================================
# 顶层
# ============================================================

@dataclass(frozen=True)
class DomainProfile:
    """一个领域的完整配置。

    ⚠️ schema_version 与图谱数据版本必须配套升级: 标签集变了但库里还是旧数据,
       会进入半旧半新状态且不会报错。
    """
    name: str
    schema_version: int
    intents: tuple[IntentSpec, ...]
    entity_types: tuple[EntityTypeSpec, ...]
    kg: KGSpec
    transfer: TransferSpec
    safety: SafetySpec
    # 跨意图的通用判定边界（判定模型的 instructions 用）。
    # ⚠️ 放 profile 顶层而不是每个 IntentSpec: 它描述的是意图**之间**的边界
    #   （"主语是业务对象→business, 主语是操作→knowledge"）,
    #   塞进单个意图会让 6 份副本各自漂移。
    intent_instructions: str = ""
    intent_notes: tuple[str, ...] = ()      # 分类 prompt 的"注意事项"补充规则
    # ⚠️ 下面这个字段与 IntentSpec.prompt_description_line 配套: prompt 里的
    #   跨意图边界小节(整段, 含 "## ..." 标题行)。放顶层是因为它横跨所有意图。
    intent_boundary_section: str = ""
    entity_instructions: str = ""
    fusion_priority: tuple[str, ...] = ()
    diagnostic: DiagnosticSpec | None = None
    steps: Mapping[str, tuple[str, str]] = field(default_factory=dict)  # 节点 → (label, desc)
    answer_stream_nodes: tuple[str, ...] = ()   # 允许真流式下发的节点
    # 空态欢迎区的标题与说明。description 里的能力清单（"知识查询 · 业务流程…"）
    # 是**领域文案** —— 写死在前端就等于换域后欢迎语还在说旧领域的话,
    # 与意图中文名当初被判为"前端第二真相源"是同一类问题。
    welcome_title: str = ""
    welcome_description: str = ""

    # ---- 便捷索引（构造时一次性算好，domain 中立）----

    @property
    def intent_ids(self) -> tuple[str, ...]:
        return tuple(i.id for i in self.intents)

    def intent(self, intent_id: str) -> IntentSpec | None:
        return next((i for i in self.intents if i.id == intent_id), None)

    def intent_by_node(self, node: str) -> IntentSpec | None:
        return next((i for i in self.intents if i.node == node), None)
