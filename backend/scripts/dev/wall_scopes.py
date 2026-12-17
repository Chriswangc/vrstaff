"""承重墙归域 —— **单一真相源**。

规约决策 1（四条安全承重墙）+ 决策 70（切片 4 重建小矩阵）+ 测试决策节
「收尾时只为承重墙重建一份小矩阵」⇒ 本模块定义「**哪些变异属于承重墙**」。

⭐ 为什么必须独立成模块
-----------------------
「承重墙」这个名单会被**四处**用到：
  ① `verify_e2e_catches_regressions.py` 的 `--suite wall` 运行档（CI 必跑子集）；
  ② `ci_timeout_budget.py` 的分片预算（分片数按**必跑子集**规模算）；
  ③ `map_mutation_matrix_to_slices.py` 的冻结台账（承重墙/非承重墙分列）；
  ④ 守卫（守「承重墙名单不许悄悄变窄/变宽」）。

⇒ 名单写在**四个地方**就是**四个真相源** ⇒ 必然漂移。
⇒ 规则只写这一处，其余四处 import。

⭐ 归域口径：**按锚点目标文件**判，不按被测守卫文件判
------------------------------------------------
理由：变异的作用是「破坏**产品行为**」⇒ 它锚在产品代码上。
一条变异锚在 `app/agent/actions/bus.py` ⇒ 它守的是 ActionBus 这面墙；
一条变异锚在 `app/observability/tracer.py` ⇒ 它守的是可观测，不是承重墙。
（按被测文件判会把「用承重墙守卫去测无关产品代码」的条目也算进来 ⇒ 稀释。）

⚠️ 但**锚点在前端**的条目怎么办？
   前端锚点条目有 411 条，占了全量的四成以上，可前端**没有**合规层/ActionBus
   这类承重墙的对应物 —— 前端守的是「界面不许骗人」（降级语义、计数语义、
   权限可见性）。⇒ 它们**不属于**本轮要接回 CI 的承重墙矩阵。
   ⇒ 但这不意味着它们是废物：它们留在注册表里，仍可被 `--suite` 之外的
   手动全量跑覆盖，只是不占 CI 的必跑机时。

承重墙的五面（与规约原文一一对应）
--------------------------------
1. **合规层**（每条对外答案必过合规层）→ `app/agent/kernel/safety.py`
2. **ActionBus**（副作用唯一出口）→ `app/agent/actions/`
3. **状态机与审批**（任务状态机 / 审批恢复）→ `app/agent/tasks/`
4. **检索权限**（检索范围显式传、每条召回路径都读）→ `app/knowledge/retrieval/` + `app/permissions/`
5. **内核工具循环**（单 agent 内核的 3 节点 + 工具契约）→ `app/agent/kernel/`

⚠️ **边界要写清楚**：第 5 面只含 `app/agent/kernel/`。
   `app/packs/`（领域包加载器）**不在**这五面里 —— 规约的「保留的守卫」里
   没有单列「包加载」，而包加载的守卫（`test_pack_import_wiring_guard.py` 等）
   已有**探针**证明能红 ⇒ 由探针覆盖，不必进 CI 必跑矩阵。
"""

from __future__ import annotations

from pathlib import Path

#: 仓库根
REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "backend"

#: ⭐ 承重墙的五面 —— **锚点目标文件的路径片段**（相对仓库根，正斜杠）
#:
#: ⚠️ 顺序有意义：先匹配到的先算 ⇒ 更具体的写前面。
#: ⚠️ 用**路径片段**而不是完整路径 ⇒ 包目录下的新文件自动归入（不漏）。
WALL_SCOPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("合规层", ("app/agent/kernel/safety",)),
    ("ActionBus", ("app/agent/actions/",)),
    ("状态机与审批", ("app/agent/tasks/",)),
    ("检索权限", ("app/knowledge/retrieval/", "app/permissions/")),
    ("内核工具循环", ("app/agent/kernel/",)),
)

#: 承重墙面的**显示顺序**（台账与报告按此序）
WALL_NAMES: tuple[str, ...] = tuple(name for name, _ in WALL_SCOPES)


def _rel_posix(target) -> str:
    """把锚点目标（Path 或 str）摊成**相对仓库根**的正斜杠路径。

    ⚠️ 必须相对**仓库根**而不是 backend/ —— 前端锚点与 `start.sh`
    都在仓库根下面，用 backend/ 当基准会把它们判成「不在任何一面里」
    （看起来对，其实是**基准选错**导致的静默漏判）。
    """
    p = Path(target)
    if not p.is_absolute():
        p = BACKEND_ROOT / p
    try:
        return p.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def wall_of(target) -> str | None:
    """这条变异的锚点属于哪一面承重墙？不属于则返回 ``None``。

    ⚠️ 判据是**锚点目标文件**（见模块 docstring 的理由）。
    """
    rel = _rel_posix(target)
    for name, fragments in WALL_SCOPES:
        for frag in fragments:
            if frag in rel:
                return name
    return None


def is_wall_entry(entry) -> bool:
    """注册表条目是否属于承重墙。

    ⚠️ 条目的形状是 ``(名称, 目标, 锚点正则, 替换, [用例文件...])``
    ⇒ 目标在**下标 1**。
    """
    if not isinstance(entry, (tuple, list)) or len(entry) < 2:
        return False
    return wall_of(entry[1]) is not None


def wall_entries(entries) -> list:
    """筛出承重墙条目（保持原顺序）。"""
    return [e for e in entries if is_wall_entry(e)]


def wall_breakdown(entries) -> dict[str, int]:
    """按面统计条目数（只统计承重墙条目）。"""
    out: dict[str, int] = dict.fromkeys(WALL_NAMES, 0)
    for e in entries:
        w = wall_of(e[1]) if len(e) >= 2 else None
        if w:
            out[w] += 1
    return out
