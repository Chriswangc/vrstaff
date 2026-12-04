"""
================================================================
模块名: app/domain/employees.py
作用: 虚拟员工注册表 + handoff 路由判定（纯逻辑，加载期校验 fail fast）
级别: 数字员工重构 P0-C1
对应 SPEC: 重构计划 §2.4 多员工与 handoff
对应测试: tests/domain/test_employee_registry.py

设计思路:
  1. 为什么「员工」独立于 DomainProfile?
     → DomainProfile 描述的是**一个领域的知识与话术**(意图/实体/图谱标签/
       合规文案); 员工额外需要的是**它是谁、落在哪个节点、能转给谁、能调
       哪些 MCP server**。后者是编排概念, 与领域内容正交, 硬塞进 profile
       会让"加一个员工"变成"改一份领域配置"。
       本模块用 EmployeeSpec(薄声明) + build_registry(纯函数) 表达它,
       加载器再把 DomainProfile 映射过来 —— 两层都不互相污染。

  2. ⭐ 为什么必须在**加载期**拒掉 handoff 成环?
     → 环一旦形成, 症状极具迷惑性: 每个节点都在正常执行、每步都有日志、
       任务状态也在推进 —— 只是永远完不成, 而且日志越刷越多。运行时兜底
       (比如"转交超过 N 次就失败")是最后一道网, 但它只在**已经浪费了资源**
       之后才生效。加载期拒绝是唯一"在第一次弹跳发生之前就拦住"的做法,
       延续 loader.py 的 fail-fast 纪律。

  3. 为什么 can_handoff 只认**直接边**, 不做传递闭包?
     → A→B→C 存在不代表 A 能直接转 C。绕一跳就得走一次 handoff, 好让
       交接摘要与 task_events 被记录下来; 直接跳过会让"这个任务被谁接手过"
       查不出来 —— 而那正是 handoff 这个机制的审计价值所在。

  4. 为什么 risk_overrides **只能收紧**?
     → 若某员工能把工具的 DESTRUCTIVE 报成 READ, 它就等于自己给自己发了
       一张绕开审批的通行证。系统级闸门不允许被配置削弱。

LangChain/LangGraph 抽象映射:
  - EmployeeSpec.node 指向 graph.supervisor 里已注册的节点(受 GRAPH_NODES
    白名单约束), 本模块不新增图拓扑
  - can_handoff 供 supervisor 的条件边做路由判定

运行方式:
  python -m app.domain.employees
================================================================
"""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache

from app.actions.risk import RiskLevel

#: 风险档位序, 用于"收紧 vs 放宽"的比较。
_RISK_ORDER: dict[str, int] = {
    RiskLevel.READ.value: 0,
    RiskLevel.WRITE.value: 1,
    RiskLevel.EXTERNAL.value: 2,
    RiskLevel.DESTRUCTIVE.value: 3,
}


class EmployeeRegistryError(Exception):
    """员工注册表不合法。**加载期即抛**, 不降级。"""


@dataclass(frozen=True)
class EmployeeSpec:
    """一个虚拟员工的薄声明。领域内容仍在 DomainProfile 里。"""

    employee_id: str
    display_name: str
    title: str = ""
    #: 落到哪个**已注册**的图节点。受 GRAPH_NODES 白名单约束。
    node: str = ""
    #: 可转交的员工 id
    handoff_targets: tuple[str, ...] = ()
    #: ⭐ 员工的**确定性意图** (2026-10-21, 方案 D2):
    #:   员工路径会**跳过 intent 节点的 LLM 调用**, 于是必须有一个
    #:   非 LLM 来源的 intent —— 否则整条链路拿不到 intent,
    #:   而 safety 层要按 intent 决定转给哪个受理组
    #:   (safety.build_transfer_hint(intent))。
    #:
    #: ⚠️ 为什么**强制声明**而不是"按 output_key 兜底推导":
    #:   兜底推导会把"输出键的名字"当成"业务意图", 而这两者只是碰巧同名。
    #:   错配的症状是静默的 —— 转人工时被转给错误的受理组
    #:   (统一转 IT 服务台), 用户"转了还是找不到人"。
    #:   显式声明让配错在加载期就暴露。
    intent: str = ""
    #: ⭐ 员工↔MCP server 的绑定**不在 profile 里**(计划 §3): 唯一真相是
    #:   extensions.config 的 employee_id 字段, 在拓展管理里维护 —— 改绑定/
    #:   启停即改员工能力, 运行期生效。名册 API 从那里派生只读视图。
    #: 员工级风险**收紧**(只允许比基线更严), 见设计思路 4
    risk_overrides: Mapping[str, str] = field(default_factory=dict)

    #: 头像键 (形如 "it_support", 通常等于 employee_id)。前端拿它映射到
    #: 手绘 SVG; 认不出的值走前端 identicon 兜底, 所以这里**不**校验存在性 ——
    #: 员工注册表是运行时发现的, 前端不该被后端的取值绑死。
    avatar: str = ""
    #: 一句话职责, 供名册卡与员工工作台 header 展示。空串是合法值
    #: (前端有兜底文案), 不在加载期强校验 —— 这里的纪律是"缺省宽松只允许
    #: 发生在纯展示字段上", 与风险档的"缺省最严"是相反的方向。
    description: str = ""
    #: ⭐ 岗位职责清单: 用户问"你能干什么"时逐条作答, 同时是 system_prompt
    #:   的**唯一真相源**(见 agents/employee_prompt.py —— prompt 由它组合生成,
    #:   不再是各员工类里各写一段的硬编码, 那 5 段已经和本注册表脱节过一次:
    #:   名册上写着"报销/发票/结算/预算口径", 问它却答"我是企业内部知识库助手")。
    #:
    #:   ⚠️ 名字叫 duties 而**不是** capabilities, 是刻意的: `GET /api/employees`
    #:   已经把 capabilities 用掉了, 指的是"绑了哪些 MCP server"(从 extensions
    #:   派生的只读视图), 那个位置的 docstring 里还专门警告"绝不要把员工职责
    #:   塞进 capabilities"。同名不同义放在相邻代码里, 下一个人一定会搞混,
    #:   而搞混的后果是名册页显示的"能力"和员工自称的能力对不上 —— 正是
    #:   本次事故的形态。
    #:
    #:   这里允许空元组(不炸), 但 tests 里有守卫要求每个上岗员工非空 ——
    #:   加载期不拦是因为 profile 可能来自 _spec_from_profile 派生,
    #:   那条路径的文案归 DomainProfile 所有, 强校验会把它也堵死。
    duties: tuple[str, ...] = ()


def _level(name: object) -> str:
    """档位归一; 认不出来当最严 —— 缺省宽松 = 静默越权。"""
    if isinstance(name, RiskLevel):
        return name.value
    if not isinstance(name, str):
        return RiskLevel.DESTRUCTIVE.value
    key = name.strip().upper()
    return key if key in _RISK_ORDER else RiskLevel.DESTRUCTIVE.value


def _strict_level(name: object) -> str:
    """配置里**显式**写的档位: 不认识就直接拒。

    为什么不能像 _level 那样降级为最严:
      _level 用于**读运行时数据**(账本里冒出未知档位 → 按最严处理, 安全)。
      而这里是**读配置**(某员工声明它能把某工具报成什么档)。配置里写错档位
      名, 说明写的人以为它会生效 —— 静默降级成 DESTRUCTIVE 会让"想放宽"
      变成"最严"(安全但费解), 而"想收紧"写成错档名则永远收不紧。
      两种都不该被默默接受: 响亮地报错, 让人改对。
    """
    if isinstance(name, RiskLevel):
        return name.value
    if isinstance(name, str) and name.strip().upper() in _RISK_ORDER:
        return name.strip().upper()
    raise EmployeeRegistryError(f"非法的风险档位: {name!r}; 合法值 {sorted(_RISK_ORDER)}")


def find_cycle(graph: Mapping[str, tuple[str, ...]]) -> list[str] | None:
    """在有向图里找一条回路。找到返回环上的节点序列, 没有返回 None。

    迭代式 DFS(不是递归): 员工数会随 P1 的 5 员工增长, 递归深度不该
    成为隐患; 顺带能原样报出"从哪条边进去的", 便于定位配置错误。
    """
    WHITE, GREY, BLACK = 0, 1, 2
    color: dict[str, int] = {}
    parent: dict[str, str | None] = {}

    for start in graph:
        if color.get(start, WHITE) != WHITE:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        color[start] = GREY
        parent[start] = None
        while stack:
            node, idx = stack[-1]
            nbrs = graph.get(node, ())
            if idx < len(nbrs):
                stack[-1] = (node, idx + 1)
                nxt = nbrs[idx]
                state = color.get(nxt, WHITE)
                if state == GREY:  # 回边 → 有向回路
                    # ⚠️ 长度 2 的往返(a→b→a)**不算**环。
                    #   图论上它是长度 2 的环, 但对 handoff 语义它恰恰是
                    #   最常见且合法的形态: 两个人工岗位互相转办(问 IT「我能休
                    #   几天假」→ IT 发现自己不对 → 转回 HR)。
                    #   真正要拦的是"转来转去回不到起点"的有向回路 A→B→C→A
                    #   —— 那种会让任务在几个岗位间无限弹跳。
                    #   曾经不区分两者, 后果是唯一符合直觉的 handoff 配置在
                    #   加载期起不来, 而报错只说"成环", 指不出真正的问题。
                    if nxt != parent.get(node):
                        path = [nxt]
                        cur: str | None = node
                        while cur is not None and cur != nxt:
                            path.append(cur)
                            cur = parent.get(cur)
                        path.append(nxt)
                        return list(reversed(path))
                if state == WHITE:
                    color[nxt] = GREY
                    parent[nxt] = node
                    stack.append((nxt, 0))
                continue
            color[node] = BLACK
            stack.pop()
    return None


def build_registry(
    specs: list[EmployeeSpec], baseline_risks: Mapping[str, str] | None = None
) -> dict[str, EmployeeSpec]:
    """校验并构建注册表。任何不合法都**抛**, 不静默丢弃。

    Raises:
        EmployeeRegistryError: 重复 id / 缺字段 / 目标不存在 / 自环 / 成环 /
                               risk_override 放宽了风险。
    """
    registry: dict[str, EmployeeSpec] = {}

    for spec in specs:
        if not spec.employee_id:
            raise EmployeeRegistryError("EmployeeSpec 缺 employee_id")
        if not spec.node:
            raise EmployeeRegistryError(
                f"员工 {spec.employee_id!r} 没有声明 node —— "
                "它不知道该落到哪个已注册的图节点"
            )
        # ⭐ intent 必填: 员工路径跳过 intent 的 LLM 调用, 它的 intent
        #   只有这一个来源。缺了它 → 整条链路拿不到 intent → safety 层
        #   按 "general" 转人工 → 用户被转给错误的受理组, 且**不报错**。
        #   (与 node 必填同款: 缺字段要在加载期炸, 不能靠运行期兜底。)
        if not spec.intent:
            raise EmployeeRegistryError(
                f"员工 {spec.employee_id!r} 没有声明 intent —— "
                "员工路径不跑 intent 的 LLM, 它的意图只能从这里来"
            )
        if spec.employee_id in registry:
            raise EmployeeRegistryError(f"员工 id 重复: {spec.employee_id}")
        registry[spec.employee_id] = spec

    # --- 目标存在性 + 自环 ---
    for spec in registry.values():
        for target in spec.handoff_targets:
            if target == spec.employee_id:
                raise EmployeeRegistryError(f"{spec.employee_id} 存在自环 handoff")
            if target not in registry:
                raise EmployeeRegistryError(
                    f"{spec.employee_id} 的 handoff 目标 {target!r} 不存在 —— "
                    f"已注册: {sorted(registry)}"
                )

    # --- 成环 ---
    cycle = find_cycle({k: v.handoff_targets for k, v in registry.items()})
    if cycle:
        raise EmployeeRegistryError(
            f"handoff 成环: {' -> '.join(cycle)}。"
            "转交成环的症状极具迷惑性(每步都在正常跑、只是永远完不成), "
            "必须在加载期拦下, 不能靠运行时跳数兜底"
        )

    # --- risk_override 只能收紧 ---
    base = baseline_risks or {}
    for spec in registry.values():
        for tool, declared in spec.risk_overrides.items():
            got = _strict_level(declared)
            want = _level(base.get(tool))
            if _RISK_ORDER[got] < _RISK_ORDER[want]:
                raise EmployeeRegistryError(
                    f"{spec.employee_id} 试图把 {tool!r} 的风险从 {want} **放宽**到 {got}。"
                    "系统级闸门不允许被单个员工的配置削弱"
                )
    return registry


def can_handoff(registry: Mapping[str, EmployeeSpec], src: str, dst: str) -> bool:
    """是否存在**直接** handoff 边。未知员工/自环一律 False(防御纵深)。"""
    if src == dst:
        return False
    spec = registry.get(src)
    if spec is None or dst not in spec.handoff_targets:
        return False
    return dst in registry


# ============================================================
# 加载器
# ============================================================

def _spec_from_module(name: str) -> EmployeeSpec | None:
    """把一个 profile 模块映射成 EmployeeSpec。

    优先读模块级 EMPLOYEE 声明(完整控制); 没声明就从 PROFILE 派生 ——
    这样**现有 profile 不用改一行**也能被当作员工注册, 不必为了接入数字
    员工就先把已有资产改一遍。
    """
    declared = _declared_employee(f"app.domain.profiles.{name}")
    if declared is not None:
        return _spec_from_declared(declared, name)

    # 员工**不是** domain profile 时(HR 助理这类新岗位本来就没有 IT 域的
    # 意图/图谱标签), 从 app/domain/employees_profiles/ 读。两者共用同一个
    # EMPLOYEE 形状, 所以"员工从哪来"对注册表完全透明。
    declared = _declared_employee(f"app.domain.employees_profiles.{name}")
    if declared is not None:
        return _spec_from_declared(declared, name)

    return _spec_from_profile(name)


def _declared_employee(module_path: str) -> dict | None:
    try:
        module = importlib.import_module(module_path)
    except ImportError:
        return None
    return getattr(module, "EMPLOYEE", None)


def _spec_from_declared(declared: dict, fallback_id: str) -> EmployeeSpec:
    """从 profile 里的 EMPLOYEE 字面量建 spec。

    ⚠️⚠️ 这里用 declared.get() **逐键**取值, 没有任何 schema 校验:
    给 EmployeeSpec 加了字段却忘了在这里读, 那个字段就永远是默认值,
    **而且不报任何错** —— profile 里明明写着值, API 却返回空串。
    tests/tasks/test_employee_registry.py 里的 TestSpecFieldsSurviveDeclaration
    就是为拦这个而存在的, 加字段时务必同步这里。
    """
    return EmployeeSpec(
        employee_id=declared.get("employee_id", fallback_id),
        display_name=declared.get("display_name", fallback_id),
        title=declared.get("title", ""),
        node=declared.get("node", ""),
        handoff_targets=tuple(declared.get("handoff_targets", ())),
        intent=declared.get("intent", ""),
        risk_overrides=dict(declared.get("risk_overrides") or {}),
        avatar=declared.get("avatar", ""),
        description=declared.get("description", ""),
        duties=tuple(declared.get("duties", ())),
    )


def _spec_from_profile(name: str) -> EmployeeSpec | None:
    """从 DomainProfile 派生一个员工 spec(现有 profile 无需改动即可注册)。"""
    module = importlib.import_module(f"app.domain.profiles.{name}")
    profile = getattr(module, "PROFILE", None)
    if profile is None:
        return None
    primary = next(
        (i for i in profile.intents if i.role and i.role.agent_label),
        profile.intents[0] if profile.intents else None,
    )
    return EmployeeSpec(
        employee_id=name,
        display_name=(primary.role.agent_label if primary else name) or name,
        title=primary.role.name if primary else "",
        # ⚠️ 落到**员工自己的**图节点, 不是 profile 里的第一个业务节点。
        #   派生自 profile 时员工与 profile 同名(都是 it_support), 节点名
        #   遵循 supervisor.EMPLOYEE_NODES 的命名规则(去 _agent 后缀的
        #   <id>_employee 形式)。曾写成"取第一个有节点的意图" —— 那会把员工
        #   指向 knowledge_agent, 于是转交回 hr 时路由到图里根本没有的节点。
        node=f"{name}_employee",
        # 派生路径的 intent 跟着 profile 的**主意图**走 —— 员工本来就承接
        # 这个域的主意图。显式声明优先(见 _spec_from_declared)。
        intent=(primary.id if primary else ""),
    )


def _validate_spec_fields(spec: EmployeeSpec) -> None:
    """保留给加载器做**更早**的报错(在 build_registry 之前就能指出是哪个
    profile 出的问题)。build_registry 自身也独立校验一遍 —— 不变量不该
    只在一条调用路径上成立。"""
    if not spec.employee_id:
        raise EmployeeRegistryError(f"profile {spec.display_name!r} 缺 employee_id")
    if not spec.node:
        raise EmployeeRegistryError(
            f"员工 {spec.employee_id!r} 没有声明 node —— "
            "它不知道该落到哪个已注册的图节点"
        )
    if not spec.intent:
        raise EmployeeRegistryError(
            f"员工 {spec.employee_id!r} 没有声明 intent —— "
            "员工路径不跑 intent 的 LLM, 它的意图只能从这里来"
        )


#: 员工来源包。domain profile 优先(现有资产零改动), 其次员工专用 profile。
_EMPLOYEE_SOURCE_PKGS = ("app.domain.profiles", "app.domain.employees_profiles")


@lru_cache(maxsize=1)
def load_employees() -> dict[str, EmployeeSpec]:
    """扫描员工来源包并构建注册表（启动期单例, fail fast）。

    两个来源包都扫, 同一个模块名**只认第一个** —— 否则 it_support 会同时
    出现在两个包下, 于是注册表里出现重复 id, 错误信息还会指向错的那个来源。
    """
    specs: list[EmployeeSpec] = []
    seen: set[str] = set()
    for pkg_path in _EMPLOYEE_SOURCE_PKGS:
        try:
            pkg = importlib.import_module(pkg_path)
        except ImportError:
            continue
        for mod in pkgutil.iter_modules(pkg.__path__):
            if mod.name in seen:
                continue
            seen.add(mod.name)
            spec = _spec_from_module(mod.name)
            if spec is not None:
                _validate_spec_fields(spec)
                specs.append(spec)

    return build_registry(specs)


if __name__ == "__main__":  # pragma: no cover - 手工自检
    reg = load_employees()
    print(f"已注册员工 {len(reg)} 个: {', '.join(sorted(reg))}")
    for eid, spec in sorted(reg.items()):
        targets = ", ".join(spec.handoff_targets) or "(无)"
        print(f"  {eid}: node={spec.node} 展示名={spec.display_name} 可转交={targets}")
