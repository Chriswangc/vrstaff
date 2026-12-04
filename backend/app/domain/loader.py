"""
================================================================
模块名: app/domain/loader.py
作用: DomainProfile 启动期加载 + 全量校验（fail fast，不降级）
================================================================
设计思路:
  1. ⭐ **fail fast**: profile 缺失 / 导入异常 / 校验不过 → 进程启动失败。
     绝不"加载失败就回落到硬编码默认值" —— 那等于泛化没做, 只是多包了一层,
     而且是最坏的一种: 配置写错时系统照常启动, 于是所有人花一天排查
     "为什么改了配置没效果", 而真因是三行之前的 ImportError。

  2. 校验必须在**启动期**完成, 不能推迟到请求期:
     下面每一条漏掉, 后果都是"接口照常返回, 但结果是错的":
       - intents[].id 重复      → INTENT_TO_NODE 静默取错节点
       - node 不在图白名单       → 条件边返回未注册节点, LangGraph 运行时炸
       - role.node ≠ intent.node → 思考面板显示"知识管家"而答案出自另一 agent
       - 实体类型与 KG 标签不对齐 → 抽出的实体连不上图谱, GraphRAG 静默退化为纯向量
       - disclaimer 缺评估关键词  → CI 一票否决, 报错无域中立措辞
       - 声明了 focus_entity_types 却没开诊断 → 走诊断路径但无工具可用, 静默无门
       - transfer.groups 键越界   → 转人工时找不到受理组, 用户被转给空气
     这最后一条把"配置漏了"从运行时的静默故障变成启动期的显式失败 ——
     正是 AGENTS.md #14「把故障伪装成未命中, 比崩溃更糟」的正面应用。

  3. 归属: @lru_cache 单例, 启动期构造一次。单域单部署 → 无并发写、无锁需求。

运行方式:
  python -m app.domain.loader
================================================================
"""

import importlib
import logging
from functools import lru_cache

from app.config import settings
from app.domain.spec import REQUIRED_DISCLAIMER_KEYWORDS, DomainProfile

logger = logging.getLogger(__name__)

# 图节点白名单 —— ⚠️ 这是**内核拓扑常量**, 不是领域配置。
#   Q1-A 决策: 11 节点图拓扑固定不变, profile 只能声明"落到哪个已注册节点",
#   不能凭空发明节点。改这个集合 = 改架构, 走 PR 而不是改 profile。
#
# ⭐ 与"业务节点注册表"(app/graph/supervisor.py::_BUSINESS_AGENT_CLASSES)
#   的关系是**单向**的: 本白名单 ⊇ 注册表, 由 supervisor 在**建图期**做
#   交叉自检(supervisor._assert_registry_consistent)。
#   为什么不能反过来从这里派生注册表: 本模块的 _validate 要用这个白名单,
#   而注册表要 import 业务 agent → agent 链最终 import 本模块 → **import 期成环**
#   (症状: "cannot import name 'get_profile' from partially initialized module")。
#   两边各写一份 + 建图期自检, 是这个环下唯一不靠运气的做法。
GRAPH_NODES: frozenset[str] = frozenset({
    "intent_recognition",
    "entity_extraction",
    "supervisor",
    "knowledge_agent",
    "business_agent",
    "troubleshooting",
    "diagnostic_gate",
    "claim_agent",
    "safety_compliance",
    "answer_fusion",
    "general_conversation",
})

# 数字员工分支 (P0-C2b/P1-3)。员工节点是**新增**的独立分支, 不替换上面任何一个 ——
# 上面 4 个 subagent 是意图维度切分的, 员工是岗位维度切分的。
#
# ⚠️ 白名单必须与 supervisor.EMPLOYEE_NODES 一致, 而两边都从**员工注册表**
#   派生, 所以加员工时不可能漏。曾经两边各写一份: 加三个员工时注册表多了
#   3 个、白名单没跟上 → test_graph_nodes_whitelist_covers_them 立刻红了。
#   这正是那条交叉校验存在的意义。
#
# ⚠️ 从 domain.employees 派生而**不是**从 graph.supervisor 派生:
#   supervisor import loader, 若 loader 反过来 import supervisor 就成环。
#   源头必须是数据(注册表), 两个消费方各自从它派生。
from app.domain.employees import load_employees as _load_employees  # noqa: E402

GRAPH_NODES = GRAPH_NODES | (
    frozenset({"employee_dispatch", "handoff"})
    | frozenset(spec.node for spec in _load_employees().values())
)

# 短路终点（不属于 subagent，但同样是已注册节点）
SHORT_CIRCUIT_NODES: frozenset[str] = frozenset({
    "general_conversation",
    "answer_fusion",
})


class DomainProfileError(RuntimeError):
    """profile 非法 —— 必须在启动期暴露，不允许推迟到请求期"""


def _validate(profile: DomainProfile) -> None:
    """全量校验。任何一条不过都抛 DomainProfileError。"""
    errors: list[str] = []

    if not profile.name:
        errors.append("profile.name 不能为空")
    if profile.schema_version < 1:
        errors.append(f"schema_version 必须 ≥1, 实际 {profile.schema_version}")
    if not profile.intents:
        errors.append("profile 至少要声明一个意图")

    # ---- 1. intents[].id 唯一 ----
    seen: set[str] = set()
    for spec in profile.intents:
        if spec.id in seen:
            errors.append(f"意图 id 重复: {spec.id!r}（会静默取错节点）")
        seen.add(spec.id)

    # ---- 2/3. node 合法性 + role.node 与 intent.node 一致 ----
    for spec in profile.intents:
        if spec.node is not None and spec.node not in GRAPH_NODES:
            errors.append(
                f"意图 {spec.id!r} 的 node={spec.node!r} 不在图节点白名单内 —— "
                "条件边会返回未注册节点, LangGraph 运行时炸"
            )
        if spec.short_circuit is not None and spec.short_circuit not in SHORT_CIRCUIT_NODES:
            errors.append(
                f"意图 {spec.id!r} 的 short_circuit={spec.short_circuit!r} 不是合法的短路终点 "
                f"(合法: {sorted(SHORT_CIRCUIT_NODES)})"
            )
        # 角色的 step_label 应当与 node 的展示步骤一致（role 内带 step_label，
        # 步骤文案由 profile.steps 提供；这里只查 role 有没有配齐展示名）
        if not spec.role.name or not spec.role.badge:
            errors.append(f"意图 {spec.id!r} 的 role 缺少 name/badge")
        if spec.node and spec.node != "answer_fusion" and not spec.role.no_result_text:
            errors.append(
                f"意图 {spec.id!r} 有业务节点 {spec.node!r} 但 role.no_result_text 为空 —— "
                "检索无结果时会给用户一个空回答"
            )
        # tool_name 与 node 必须同时有或同时无：有 node 却没有派单工具，
        # LLM supervisor 只能靠静态降级；反之则工具永远调不到
        if bool(spec.node) != bool(spec.tool_name):
            errors.append(
                f"意图 {spec.id!r} 的 node 与 tool_name 必须同时有或同时无 "
                f"(node={spec.node!r}, tool_name={spec.tool_name!r})"
            )
        if not spec.criteria:
            errors.append(f"意图 {spec.id!r} 缺少 criteria（判定 prompt 会退化）")
        # ⭐ direct_route 的前置条件 (2026-10-21):
        #   直连 = "这个意图的落点是唯一的, 不用再问 LLM 叫谁"。落点唯一
        #   的前提是**它有且只有一个业务节点**。
        #   · 没有节点 → 直连无处可去, 条件边会返回未注册节点
        #   · 有 short_circuit → 那一跳压根不走 supervisor, 标 direct_route
        #     是自相矛盾(两个字段会打架, 且没人知道哪个赢)
        if spec.direct_route and not spec.node:
            errors.append(
                f"意图 {spec.id!r} 声明了 direct_route 但没有 node —— "
                "直连需要一个确定的落点, 否则条件边无处可去"
            )
        if spec.direct_route and spec.short_circuit:
            errors.append(
                f"意图 {spec.id!r} 同时声明了 direct_route 与 short_circuit —— "
                "两者都在决定「跳过 supervisor」, 语义冲突, 必须只留一个"
            )
        # 空态推荐词: 有 node 的意图（= 有 subagent 承接）必须给出一个可答的
        # 引导问题。前端 /api/profile 直接按 node 非空派生列表, 漏填 = 少一条
        # 引导, 而界面上只是"推荐少了一个", 没有任何报错。
        # ⚠️ 用 strip() 而不是 `not x`: 纯空白串是 truthy, 直接判空会让
        #   "sample_question='   '" 这种等价于没填的情况混过去 —— 而它
        #   在界面上就是一个空白推荐方块, 比少一条更难被注意到。
        if spec.node and not spec.sample_question.strip():
            errors.append(
                f"意图 {spec.id!r} 有业务节点 {spec.node!r} 但 sample_question 为空 —— "
                "空态推荐词会少一条, 换域时漏写不会有人发现"
            )

    # ---- 3b. 空态欢迎区文案 ----
    # 同样来自 profile（前端不再持有领域文案）。空态没有它 = 用户对
    # "这套系统能干什么"零信息, 而这正是空态存在的意义。
    if not profile.welcome_title.strip():
        errors.append("welcome_title 不能为空（空态标题来自 profile）")
    if not profile.welcome_description.strip():
        errors.append("welcome_description 不能为空（空态说明里的能力清单来自 profile）")

    # ---- 4. 实体类型与 KG 标签对齐 ----
    if not profile.entity_types:
        errors.append("profile 至少要声明一种实体类型")
    for et in profile.entity_types:
        if et.kg_label not in profile.kg.node_labels:
            errors.append(
                f"实体类型 {et.type!r} 的 kg_label={et.kg_label!r} 不在 kg.node_labels 内 —— "
                "抽出的实体连不上图谱, GraphRAG 会静默退化为纯向量"
            )
    for rel in profile.kg.relations:
        if not rel:
            errors.append("kg.relations 含空字符串")

    # ---- 5. disclaimer 关键词（与评估门禁同源）----
    # ⚠️ 关键词表来自 domain.spec 而**不是** import evaluation.rules:
    #   那是反向依赖(domain → evaluation), 会在评估链被替换/打桩时炸掉。
    #   evaluation/rules.py 反而 import 这里, 保证两侧永远一致。
    missing = [
        kw for kw in REQUIRED_DISCLAIMER_KEYWORDS
        if kw not in profile.safety.disclaimer
    ]
    if missing:
        errors.append(
            f"safety.disclaimer 缺少评估门禁要求的关键词 {missing} —— "
            "CI 会一票否决, 且报错信息没有域中立措辞"
        )

    # ---- 6. 声明了 focus_entity_types 就必须开诊断 ----
    diagnostic_on = profile.diagnostic is not None and profile.diagnostic.enabled
    for spec in profile.intents:
        if spec.role.focus_entity_types and not diagnostic_on:
            errors.append(
                f"意图 {spec.id!r} 声明了 focus_entity_types="
                f"{list(spec.role.focus_entity_types)} 却未开启 diagnostic —— "
                "会走诊断路径但没有工具可用, 表现为静默不追问"
            )

    # ---- 7. transfer.groups 的键必须是已声明的意图 ----
    for key in profile.transfer.groups:
        if key not in seen:
            errors.append(
                f"transfer.groups 含未声明的意图 {key!r} —— "
                "转人工时找不到受理组, 用户被转给空气"
            )

    # ---- 7b. 诊断工具名必须是**真实注册**的 ----
    # ⚠️ 这条校验是被一次真实事故逼出来的: profile 里曾写着
    #   log_analyzer / code_search / metric_query 这类"看起来像"的名字,
    #   而实际注册名是 search_log_tool / search_code_tool / query_db_tool。
    #   8 个名字**全部不存在**, 而没有任何东西会报错 —— 直到真的调用工具时
    #   才炸在运行期。这就是"僵尸配置"的典型: 看起来是配置, 实际没人验证。
    if profile.diagnostic is not None and profile.diagnostic.enabled:
        from app.agents.tools.registry import builtin_tools

        # ⚠️ 开启诊断却**一个工具都不给** = 诊断 Agent 进去了却什么都问不到。
        #   表现是"agent 跑了但每轮都空转", 而它的答案里还带着诊断口吻,
        #   用户看不出异常 —— 这正是 E3 之前那 6 个僵尸字段的同族问题:
        #   配置看着填了, 实际那份能力根本不存在。
        #   这里要求 tools 非空, 是把"诊断开着"从**声明**变成**可兑现**。
        if not profile.diagnostic.tools:
            errors.append(
                "diagnostic.enabled=True 但 diagnostic.tools 为空 —— "
                "诊断 Agent 会被调度但无工具可用, 表现为'跑了却答不出'"
            )

        actual = {t.name for t in builtin_tools()}
        unknown = [t for t in profile.diagnostic.tools if t not in actual]
        if unknown:
            errors.append(
                f"diagnostic.tools 含未注册的工具名 {unknown} —— "
                f"实际注册: {sorted(actual)}"
            )
        not_subset = [
            t for t in profile.diagnostic.read_only_tools
            if t not in profile.diagnostic.tools
        ]
        if not_subset:
            errors.append(
                f"diagnostic.read_only_tools 必须是 diagnostic.tools 的子集, "
                f"越界项: {not_subset} —— 只读白名单是判定调度的安全边界, "
                "含终止/挂起语义的工具混进去会让判定模型建议中断流程的调用"
            )

    # ---- 8. 熔断：无短路意图时 fusion 优先级不能为空 ----
    if not profile.fusion_priority:
        errors.append("fusion_priority 不能为空（否则所有回答都走兜底话术）")
    known_outputs = {i.id for i in profile.intents} | {"supervisor", "final"}
    for key in profile.fusion_priority:
        if key not in known_outputs:
            errors.append(
                f"fusion_priority 含未知输出键 {key!r} —— 该优先级永远匹配不到, "
                "实际效果等于这一级被跳过"
            )

    if errors:
        raise DomainProfileError(
            f"domain profile {profile.name!r} 校验失败（{len(errors)} 项）:\n  - "
            + "\n  - ".join(errors)
        )


@lru_cache(maxsize=1)
def get_profile() -> DomainProfile:
    """加载并校验当前配置的 domain profile（启动期单例）。

    ⚠️ 失败即抛 —— 不降级、不回落默认 profile。见模块 docstring 设计思路 1。
    """
    name = getattr(settings, "DOMAIN_PROFILE", "it_support")

    try:
        module = importlib.import_module(f"app.domain.profiles.{name}")
    except ImportError as e:
        raise DomainProfileError(
            f"无法导入 domain profile {name!r}: {type(e).__name__}: {e}。"
            f"可用: {available_profiles()}"
        ) from e

    try:
        profile: DomainProfile = module.PROFILE
    except AttributeError as e:
        raise DomainProfileError(
            f"domain profile 模块 {name!r} 未导出 PROFILE 常量"
        ) from e

    _validate(profile)
    logger.info(
        "[domain] profile=%s schema_version=%d 意图=%d 实体类型=%d",
        profile.name, profile.schema_version,
        len(profile.intents), len(profile.entity_types),
    )
    return profile


def available_profiles() -> tuple[str, ...]:
    """已安装的 profile 名（供报错信息与文档使用）"""
    return ("it_support",)


def reset_cache() -> None:
    """测试用: 清空 profile 单例缓存"""
    get_profile.cache_clear()


if __name__ == "__main__":  # pragma: no cover - 手工自检入口
    p = get_profile()
    print(f"profile: {p.name} (schema_version={p.schema_version})")
    print(f"意图: {', '.join(p.intent_ids)}")
    print(f"实体类型: {', '.join(e.type for e in p.entity_types)}")
    print(f"诊断能力: {'开启' if p.diagnostic and p.diagnostic.enabled else '关闭'}")
