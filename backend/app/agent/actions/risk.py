"""
================================================================
模块名: app/agent/actions/risk.py
作用: 动作风险分级与放行判定 —— ActionBus 的纯逻辑内核（零 I/O）
级别: 数字员工重构 Slice 1（承重墙第一块砖）
对应 SPEC: 重构计划 §2.3 动作总线 / §5.1 I1-I4
对应测试: tests/actions/test_risk_gate.py

设计思路:
  1. 为什么先写这个, 而不是先写"能建工单的工具"?
     → 闸门必须在第一个写工具落地之前就位。顺序反了, 新工具会带着
       "先跑起来再说" 的假设进仓, 之后补分级时**永远漏掉那批** ——
       漏掉的没人会回来查。这与 permitted_doc_ids 漏传是同一种病:
       失败方向站在宽松那一侧, 且不报错。
  2. 为什么缺省是 DESTRUCTIVE 而不是 READ?
     → 缺省宽松 = 静默越权。新加 MCP server 忘了写 risk 字段时,
       正确表现是"全部动作被拦"——那会立刻被发现并修掉;
       若是"全部放行", 系统照常跑, 没人知道闸门形同虚设。
       代价是漏配一次就得到一个不能用的员工, 那个代价小得多。
  3. 为什么判定放在纯函数层而不是 API 层?
     → 自审批检查若写在 approve 接口里, 定时任务/worker/测试等
       其他调用路径就绕过去了。放进 evaluate(), 任何入口都逃不掉,
       且这个模块不碰 I/O, 可以在没有数据库的环境里被单测覆盖。

LangChain/LangGraph 抽象映射:
  - RiskLevel(str, Enum): 让档位能直接序列化成 extensions.config 里的字符串
  - GateDecision(frozen dataclass): 不可变判定结果, 便于写进审计记录后不被改
  - 本模块是 ActionBus 的纯函数底座, LangGraph 节点只负责调用, 不含判定逻辑

运行方式:
  python -c "from app.agent.actions.risk import normalize_risk; print(normalize_risk('read'))"
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RiskLevel(StrEnum):
    """动作风险四档。值即 extensions.config 里 risk 字段的合法取值。"""

    READ = "READ"
    WRITE = "WRITE"
    EXTERNAL = "EXTERNAL"
    DESTRUCTIVE = "DESTRUCTIVE"


#: 需要人工审批才能执行的档位。READ/WRITE 是"可逆或无副作用"，不设闸。
APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.EXTERNAL, RiskLevel.DESTRUCTIVE})


def normalize_risk(declared: object) -> RiskLevel:
    """把任意声明归一化成 RiskLevel；**认不出来一律按 DESTRUCTIVE 处理**。

    为什么不用 `declared in frozenset(...)` 判成员:
      那样传 list/dict 会抛 TypeError(unhashable) —— 一个类型错误的配置项
      就能让整个工具加载失败。"拖垮整个系统"和"静默放行"都是错的,
      中间那档(降级为最严)才是对的。所以这里先做 isinstance 收窄。

    Args:
        declared: extensions.config 里的原始值, 可以是 RiskLevel / 字符串 /
                  任意脏数据(缺字段、大小写不一致、类型不对)。

    Returns:
        RiskLevel。永远返回一个合法值, **永不抛异常**。
    """
    if isinstance(declared, RiskLevel):
        return declared
    if not isinstance(declared, str):
        return RiskLevel.DESTRUCTIVE
    try:
        return RiskLevel(declared.strip().upper())
    except ValueError:
        return RiskLevel.DESTRUCTIVE


def requires_approval(level: object) -> bool:
    """该档位是否需要人工审批。接受任意声明, 内部先归一化。"""
    return normalize_risk(level) in APPROVAL_REQUIRED


#: 风险档严格程度（越大越严）
_RISK_ORDER: dict[str, int] = {
    "READ": 0,
    "WRITE": 1,
    "EXTERNAL": 2,
    "DESTRUCTIVE": 3,
}


def risk_order(level: object) -> int:
    """风险档严格程度（未知/脏数据按最严 DESTRUCTIVE）。"""
    return _RISK_ORDER[normalize_risk(level).value]


def stricter_risk(a: object, b: object) -> RiskLevel:
    """取两个风险档里**更严**的那个（纯函数）。

    口径：工具声明的 server 级 risk 与 ontology 动作声明的 risk 不一致时，
    取更严者 —— 任何一处标注更严格都不能被另一处的宽松覆盖。
    """
    ra, rb = normalize_risk(a), normalize_risk(b)
    return ra if _RISK_ORDER[ra.value] >= _RISK_ORDER[rb.value] else rb


def requires_human_approval(level: object, action_approval: object = "") -> bool:
    """是否需要人工审批：风险档 EXTERNAL/DESTRUCTIVE，或动作声明 approval=required。"""
    if normalize_risk(level) in APPROVAL_REQUIRED:
        return True
    return str(action_approval or "").strip().lower() == "required"


@dataclass(frozen=True)
class GateDecision:
    """一次放行判定的结果。

    必须带回 level: 审计表要落**实际生效的**档位。若判定与落库分家,
    就会出现"库里记 DESTRUCTIVE、闸门按 READ 放行"—— 事后审计完全
    看不出发生过什么。
    """

    allowed: bool
    reason: str
    level: RiskLevel


def evaluate(
    level: object,
    *,
    has_approval: bool,
    approved_by: str | None = None,
    requested_by: str | None = None,
) -> GateDecision:
    """判定一个动作现在能不能执行。**纯函数**, 无 I/O, 无隐式状态。

    Args:
        level: 声明的风险档(任意类型, 见 normalize_risk)。
        has_approval: 是否存在通过的审批记录。
        approved_by: 审批人 user_id。
        requested_by: 动作发起人 user_id。

    Returns:
        GateDecision。拒绝时 reason 非空 —— 审批中心要显示给人看,
        空白理由等于让审批人自己猜为什么被拦。
    """
    effective = normalize_risk(level)

    if effective not in APPROVAL_REQUIRED:
        return GateDecision(
            allowed=True,
            reason=f"{effective.value} 档无需审批, 自动放行",
            level=effective,
        )

    if not has_approval:
        return GateDecision(
            allowed=False,
            reason=f"{effective.value} 档需要人工审批, 当前无审批记录",
            level=effective,
        )

    if not approved_by:
        return GateDecision(
            allowed=False,
            reason=f"{effective.value} 档标记为已审批, 但没有记录审批人 —— 无法追溯",
            level=effective,
        )

    if approved_by == requested_by:
        return GateDecision(
            allowed=False,
            reason=(
                f"{effective.value} 档自审批被拒: 发起人与审批人同为 {approved_by}, "
                "没有第二个人真正批准过"
            ),
            level=effective,
        )

    return GateDecision(
        allowed=True,
        reason=f"{effective.value} 档已由 {approved_by} 审批通过",
        level=effective,
    )
