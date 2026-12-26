"""
================================================================
模块名: app/data/control.py
作用: 设备控制层 / 安全联锁执行器（刹车不在 agent 手里）
级别: L1 · 四层地基
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3 / §2.6.2
设计思路:
  1. ⭐ **联锁独立于 agent、审批与契约校验**：即使审批通过、即使领域校验
     被误改，只要联锁条件成立，控制层仍拒绝命令并返回 `INTERLOCKED`。
  2. ⭐ 本模块只吃**纯数据**（联锁声明列表 + 当前观测值 + 动作名），
     不 import 上层 ontology/agent；契约由上层加载后传入。
  3. ⚠️ 条件求值只支持**受控比较表达式**
     `变量 比较符 数字`（如 `temperature_c > 180`），不支持任意代码求值；
     缺值 / 表达式无法求值 ⇒ **fail-closed**（无法确认安全, 按联锁激活拒绝），
     与 `app/ontology/rules.py` 的缺值语义一致（不再静默放行）。
  4. S1 提供联锁判定与命令提交壳；S4 由 ActionBus 执行路径正式接线。
运行方式:
  from app.data import control
  control.check_interlocks("EQ-0001", "set_load", values={"temperature_c": 190})
================================================================
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_INTERLOCK_EXPR = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*(>=|<=|==|>|<)\s*(-?\d+(?:\.\d+)?)\s*$"
)


@dataclass(frozen=True)
class InterlockHit:
    id: str
    message: str = ""
    evidence: str = ""


@dataclass(frozen=True)
class InterlockResult:
    allowed: bool
    status: str  # "OK" | "INTERLOCKED" | "UNDETERMINED"
    violated: tuple[InterlockHit, ...] = ()
    #: 条件无法求值（缺值/不支持表达式）而按 fail-closed 拒绝的联锁 id
    undetermined: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    @property
    def interlocked(self) -> bool:
        return self.status == "INTERLOCKED"


@dataclass(frozen=True)
class ControlResult:
    status: str  # "ALLOWED" | "INTERLOCKED" | "UNDETERMINED"
    asset_no: str
    action_id: str
    interlock: InterlockResult
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def _lookup(values: dict[str, Any], path: str) -> Any:
    """解析 `a.b` 形式的取值路径（没有点则直接取值）。"""
    if path in values:
        return values[path]
    cur: Any = values
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def load_interlocks(pack_root: str | Path | None = None) -> list[dict[str, Any]]:
    """读取随包 `data/interlocks.yaml` 的独立联锁声明（不依赖 L2 契约）。

    文件缺失 / 解析失败 ⇒ 返回空列表并记 warning（控制层仍可通过契约
    interlocks 生效；但独立性丢失必须可见）。显式传 `strict=True` 时抛错
    的场景由调用方决定 —— 这里只做容错读取。
    """
    # ⚠️ 本模块是 L1：**不得** import 上层的 `app.packs.runtime`（层依赖守卫）。
    #   包根必须由调用方显式传入（`action_gate` 从激活包取 root 再传进来）。
    #   调用方不传 ⇒ 没有独立联锁文件可读 ⇒ 返回空列表（仅按契约联锁判定）。
    if pack_root is None:
        return []
    path = Path(pack_root) / "data" / "interlocks.yaml"
    if not path.is_file():
        logger.warning("[control] 独立联锁文件不存在: %s（仅按契约联锁判定）", path)
        return []
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[control] 独立联锁文件解析失败: %s: %s", type(exc).__name__, exc)
        return []
    items = data.get("interlocks") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [dict(item) for item in items if isinstance(item, dict)]


def eval_condition(expr: str, values: dict[str, Any]) -> bool | None:
    """求值受控比较表达式。

    返回:
      True/False = 判定结果；None = 表达式格式不支持或变量缺失
      （调用方 `check_interlocks` 按 **fail-closed** 拒绝，不再当作不满足）。
    """
    if not isinstance(expr, str):
        return None
    m = _INTERLOCK_EXPR.match(expr)
    if not m:
        return None
    var, op, raw = m.groups()
    actual = _lookup(values or {}, var)
    if actual is None:
        return None
    try:
        left = float(actual)
        right = float(raw)
    except (TypeError, ValueError):
        return None
    if op == ">":
        return left > right
    if op == ">=":
        return left >= right
    if op == "<":
        return left < right
    if op == "<=":
        return left <= right
    return left == right


def check_interlocks(
    action_id: str,
    *,
    values: dict[str, Any] | None = None,
    interlocks: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
) -> InterlockResult:
    """按联锁声明判定一个动作是否被联锁拒绝。

    `interlocks` 条目形状（来自 ontology.yaml）：
      {id, scope?, when: "temperature_c > 180", forbid_actions: [set_load, ...],
       message?, evidence?}
    """
    hits: list[InterlockHit] = []
    undetermined: list[str] = []
    reasons: list[str] = []
    for rule in interlocks or ():
        if not isinstance(rule, dict):
            continue
        forbid = rule.get("forbid_actions") or rule.get("forbid") or ()
        if isinstance(forbid, str):
            forbid = [forbid]
        if action_id not in set(forbid):
            continue
        rid = str(rule.get("id") or "interlock")
        when = rule.get("when") or rule.get("rule") or ""
        verdict = eval_condition(str(when), values or {})
        if verdict is True:
            msg = str(rule.get("message") or f"联锁 {rid} 激活，拒绝动作 {action_id}")
            hits.append(
                InterlockHit(
                    id=rid,
                    message=msg,
                    evidence=str(rule.get("evidence") or ""),
                )
            )
            reasons.append(f"interlock:{rid}")
        elif verdict is None:
            # ⚠️ fail-closed: 缺值或表达式不支持 ⇒ 无法确认联锁未激活
            #   ⇒ 拒绝（与 rules.py 的 MissingValueError 语义一致）。
            undetermined.append(rid)
            reasons.append(f"interlock_undetermined:{rid}")
    if hits:
        return InterlockResult(
            allowed=False,
            status="INTERLOCKED",
            violated=tuple(hits),
            undetermined=tuple(undetermined),
            reasons=tuple(reasons),
        )
    if undetermined:
        return InterlockResult(
            allowed=False,
            status="UNDETERMINED",
            undetermined=tuple(undetermined),
            reasons=tuple(reasons),
        )
    return InterlockResult(allowed=True, status="OK")


def submit_command(
    asset_no: str,
    action_id: str,
    *,
    values: dict[str, Any] | None = None,
    interlocks: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
) -> ControlResult:
    """向设备控制层提交命令：先过联锁，联锁激活直接 `INTERLOCKED`。

    ⚠️ 真正的副作用执行（写设备状态/工单）由调用方在所有闸门通过后进行；
       本函数只回答"控制层放不放行" —— 放行返回 `ALLOWED`（不是 `EXECUTED`，
       本函数不执行任何副作用）。
    """
    result = check_interlocks(action_id, values=values, interlocks=interlocks)
    if result.interlocked:
        return ControlResult(
            status="INTERLOCKED",
            asset_no=asset_no,
            action_id=action_id,
            interlock=result,
            message="; ".join(r.message for r in result.violated),
        )
    if not result.allowed:
        return ControlResult(
            status="UNDETERMINED",
            asset_no=asset_no,
            action_id=action_id,
            interlock=result,
            message=(
                "联锁条件无法求值（缺值或不支持的表达式），按 fail-closed 拒绝: "
                + ", ".join(result.undetermined)
            ),
        )
    return ControlResult(
        status="ALLOWED",
        asset_no=asset_no,
        action_id=action_id,
        interlock=result,
        message="控制层放行",
    )
