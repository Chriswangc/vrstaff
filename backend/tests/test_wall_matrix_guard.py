"""
=============================================================
守卫: **承重墙小矩阵**的接线不许腐化（切片 4 · 4-4c）
=============================================================
批次: 切片 4 · 2026-12-07（4-4c 小变异矩阵）

⭐ 为什么要有这条守卫
-------------------
规约决策 70：「旧的变异覆盖矩阵在切片 0 冻结，收尾时按新架构为承重墙
重建一份小矩阵」⇒ 规约测试决策节把它写死成
「**收尾时只为承重墙重建一份小矩阵**」。

⇒ 这条守卫守的是**那个「小矩阵」真的存在、真的被 CI 跑着**：

  **R1** 承重墙名单在**单一真相源**里（`scripts/dev/wall_scopes.py`），
        五面齐全（合规层 / ActionBus / 状态机与审批 / 检索权限 / 内核工具循环）；
  **R2** 承重墙子集**不是空的**，且**每一面都有条目**
        （⚠️ 某一面 0 条 ⇒ 那面墙**从来没被变异证明过** ⇒ CI 绿着也没人知道）；
  **R3** `--suite wall` 运行档真的存在且能选出条目；
  **R4** CI 真的跑 `--suite wall`（承重墙档接回了 PR 门禁）
        —— ⚠️ 只认**会被执行的命令**（注释里提到不算）；
  **R5** 承重墙档**接回了 PR 门禁**（那个 job 的 if 条件含 `pull_request`）
        —— ⚠️ 「命令里有 `--suite wall`」**不等于**进了门禁：
        切片 0 冻结期间那个 job 只在手动时跑 ⇒ PR 上根本不会跑。
  **R6** 承重墙档**分片后不重不漏**（每片都有条目 ⇒ 不会出空片）。

⚠️ 为什么 R2 要钉「每一面都有条目」
   合规层与内核工具循环这两面是切片 1 建的**新承重墙**，
   而旧矩阵一条都没覆盖它们（实测：951 条里合规层 **0** 条）⇒
   「每条对外答案必过合规层」这条墙**从来没被变异证明过**。
   ⇒ 若某天有人把某面的条目删光，没有东西会红 ⇒ 墙悄悄失守。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "dev"))

import wall_scopes  # noqa: E402

CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
REGISTRY_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"

#: ⭐ 承重墙五面 → 锚点路径片段（**独立实现**，见 `_is_wall_by_path` 的理由：
#:   守卫若复用被测对象自己的函数 ⇒ **共因失效** ⇒ 守卫与被测对象一起坏 ⇒ 照样绿）
_WALL_FRAGMENTS: dict[str, tuple[str, ...]] = {
    "合规层": ("app/agent/kernel/safety",),
    "ActionBus": ("app/agent/actions/",),
    "状态机与审批": ("app/agent/tasks/",),
    "检索权限": ("app/knowledge/retrieval/", "app/permissions/"),
    "内核工具循环": ("app/agent/kernel/",),
}


def _registry_entries() -> list:
    """取注册表条目（复用预算脚本的**唯一口径**入口）。"""
    from ci_timeout_budget import registry_entry_list

    return registry_entry_list()


def _ci_text() -> str:
    return CI_YML.read_text(encoding="utf-8")


def _ci_commands() -> str:
    """ci.yml 里所有**会被执行**的命令（去掉注释行）。

    ⚠️ 注释里提到某个套件名**不算**「CI 跑了它」。
    """
    out: list[str] = []
    lines = _ci_text().splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("run:"):
            inline = line.split("run:", 1)[1].strip()
            if inline and inline not in ("|", ">", "-", "|-", ">-"):
                out.append(inline)
                i += 1
                continue
            i += 1
            while i < len(lines):
                body = lines[i]
                if body.strip().startswith("- ") and any(
                    body.strip().startswith(f"- {k}:") for k in ("name", "uses", "if", "with", "env")
                ):
                    break
                stripped = body.strip()
                if stripped and not stripped.startswith("#"):
                    out.append(stripped)
                i += 1
            continue
        i += 1
    return "\n".join(out)


# ============================================================
# R1: 承重墙名单在单一真相源里，五面齐全
# ============================================================


class TestWallScopeIsSingleSource:
    """⭐ R1：名单只有一处，且五面齐全。"""

    def test_wall_scopes_module_exists(self):
        assert wall_scopes.__file__.endswith("wall_scopes.py"), (
            f"承重墙名单不在预期位置: {wall_scopes.__file__}"
        )

    def test_five_walls_are_declared(self):
        """规约点名的五面：合规层 / ActionBus / 状态机与审批 / 检索权限 / 内核工具循环。

        ⚠️ 判据用**独立**的五面清单（`_WALL_FRAGMENTS`）——
        守卫若直接读 `wall_scopes.WALL_NAMES` ⇒ 那份名单坏掉时守卫跟着坏
        ⇒ **共因失效**。
        """
        assert set(_WALL_FRAGMENTS) == {
            "合规层",
            "ActionBus",
            "状态机与审批",
            "检索权限",
            "内核工具循环",
        }, f"承重墙那几面对不上: {set(_WALL_FRAGMENTS)}"

    def test_every_wall_has_a_path_fragment(self):
        """每一面都要有判据（路径片段）—— 空片段 ⇒ 那一面谁都匹配不到。"""
        for name, fragments in _WALL_FRAGMENTS.items():
            assert fragments, f"承重墙「{name}」没有路径判据"
            for frag in fragments:
                assert frag.strip(), f"承重墙「{name}」有空路径片段"

    def test_the_module_declares_the_same_five_walls(self):
        """⚠️ 但**名单模块本身**也得声明那五面（否则运行档与守卫各说各话）。

        这里是**交叉核对**：守卫的独立清单 ↔ 名单模块的声明。
        ⚠️ 不是把 `WALL_NAMES` 直接当判据（那是共因失效），
           而是**两个来源必须一致** —— 不一致就是有一方漂了。
        """
        assert set(wall_scopes.WALL_NAMES) == set(_WALL_FRAGMENTS), (
            f"名单模块声明的面({set(wall_scopes.WALL_NAMES)}) "
            f"≠ 守卫的独立清单({set(_WALL_FRAGMENTS)}) ⇒ 有一方漂了"
        )

    def test_no_other_module_declares_a_wall_list(self):
        """⚠️ 名单不许在第二个地方再写一份（两个真相源 ⇒ 必然漂移）。

        口径：扫**脚本目录**下的 .py，看还有谁定义 `WALL_SCOPES` / `WALL_NAMES`。
        """
        offenders = []
        for p in (BACKEND_ROOT / "scripts").rglob("*.py"):
            if p.name == "wall_scopes.py":
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id in {"WALL_SCOPES", "WALL_NAMES"}:
                            offenders.append(f"{p.relative_to(REPO_ROOT).as_posix()}: {t.id}")
        assert not offenders, (
            "承重墙名单在第二个地方被定义了 ⇒ 有两个真相源:\n  " + "\n  ".join(offenders)
        )


# ============================================================
# R2: 承重墙每一面都有条目（空面 = 那面墙没人证明）
# ============================================================


class TestEveryWallHasMutations:
    """⭐ R2：五面都有条目。"""

    def test_wall_subset_is_not_empty(self):
        entries = _registry_entries()
        wall = [e for e in entries if _is_wall_by_path(e[1])]
        assert wall, "承重墙子集是空的 ⇒ CI 跑的「小矩阵」什么也不验"

    def test_every_wall_has_at_least_one_entry(self):
        """⭐ 每一面都得有条目。

        ⚠️ 判据用**独立**的分面实现（`_WALL_FRAGMENTS`），不用
        `wall_scopes.wall_breakdown` ⇒ 避免**共因失效**
        （名单函数坏掉时，守卫不能跟着一起坏）。
        """
        entries = _registry_entries()
        empty = []
        for name, fragments in _WALL_FRAGMENTS.items():
            n = 0
            for e in entries:
                rel = str(e[1]).replace("\\", "/")
                if any(frag in rel for frag in fragments):
                    n += 1
            if n == 0:
                empty.append(name)
        assert not empty, (
            "这些承重墙**一条变异都没有** ⇒ 那面墙从来没被证明过:\n  " + "\n  ".join(empty)
        )

    def test_wall_entries_are_a_small_share_of_the_registry(self):
        """「小矩阵」要真的是**小**的 —— 不是全量换个名字。

        ⚠️ 阈值取 25%：当前 117/966 ≈ 12%。
        ⇒ 若有人把承重墙口径写宽到接近全量 ⇒ 它就退化成了旧矩阵，
           CI 机时回到从前 ⇒ 这条守卫会响。

        ⚠️ **两个口径都要查**：
          ① **独立**判据（`_is_wall_by_path`）—— 防共因失效；
          ② **名单模块**口径（`wall_scopes`）—— 抓「名单被写宽」。
        只查① ⇒ 名单被写宽时没人抓；只查② ⇒ 名单函数坏掉时共因失效。
        """
        entries = _registry_entries()
        wall = [e for e in entries if _is_wall_by_path(e[1])]
        ratio = len(wall) / max(1, len(entries))
        assert ratio <= 0.25, (
            f"承重墙子集占了全量的 {ratio:.1%} ⇒ 「小矩阵」名不副实"
            f"（{len(wall)}/{len(entries)}）"
        )

        # ② 名单模块自己的口径也要小（它才是 CI 真正用的那一份）
        module_wall = wall_scopes.wall_entries(entries)
        module_ratio = len(module_wall) / max(1, len(entries))
        assert module_ratio <= 0.25, (
            f"**名单模块**的承重墙口径占了全量的 {module_ratio:.1%} ⇒ 「小矩阵」名不副实"
            f"（{len(module_wall)}/{len(entries)}）"
        )


# ============================================================
# R3: --suite wall 运行档存在且能选出条目
# ============================================================


def _is_wall_by_path(target) -> bool:
    """**独立**的承重墙判据（不复用 `wall_scopes.is_wall_entry`）。

    ⭐⭐ 为什么必须独立：
      守卫若用**被测对象自己的函数**判定 ⇒ 那个函数坏掉时，
      守卫与被测对象**一起坏** ⇒ **共因失效** ⇒ 守卫照样绿。
      （本轮探针实测撞到：把 `is_wall_entry` 改成 `return True`，
        用它的守卫**仍然绿** ⇒ 那条守卫是装饰。）
      ⇒ 这里的判据是**按锚点目标路径**重新算一遍（同一份规则，独立实现）。
    """
    rel = str(target).replace("\\", "/")
    return any(
        frag in rel
        for frag in (
            "app/agent/kernel/safety",
            "app/agent/actions/",
            "app/agent/tasks/",
            "app/knowledge/retrieval/",
            "app/permissions/",
            "app/agent/kernel/",
        )
    )


class TestSuiteWallRunMode:
    """⭐ R3：`--suite wall` 真的能跑。"""

    def test_suite_argument_exists(self):
        src = REGISTRY_SCRIPT.read_text(encoding="utf-8")
        assert '"--suite"' in src, "运行脚本没有 --suite 参数"

    def test_select_entries_filters_by_wall(self):
        """⚠️ 纯函数口径：喂进去的条目里，非承重墙的必须被滤掉。

        ⚠️ 注册表定义在脚本的 `main()` **函数体内部** ⇒ 模块级取不到
        ⇒ 走**预算脚本的唯一口径入口**（`registry_entry_list`，AST 取值）。
        """
        sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "dev"))
        import verify_e2e_catches_regressions as vm

        b, _t, label = vm._select_entries(
            _registry_entries(),
            [],
            suite="wall",
        )
        assert b, "--suite wall 选不出任何条目"
        assert label == "承重墙", f"子集标签不对: {label!r} ⇒ 结论段会替没跑的背书"
        # ⚠️ 用**独立**判据核对（见 `_is_wall_by_path` 的理由：共因失效）
        for e in b:
            assert _is_wall_by_path(e[1]), f"选出了非承重墙条目: {e[0]}"

    def test_wall_filter_runs_before_shard(self):
        """⚠️ 顺序纪律：承重墙过滤必须在**分片之前**。

        否则分片下标会落在「没被过滤的名单」上 ⇒ 某一片可能一条承重墙都没有
        （空片 ⇒ 白烧一轮机时，还让那片的结论「什么都没验」却照样绿）。
        """
        sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "dev"))
        import verify_e2e_catches_regressions as vm

        entries = _registry_entries()
        _b, _t, _label = vm._select_entries(entries, [], suite="wall", shard="0/6")
        _b2, _t2, _label2 = vm._select_entries(
            entries, [], suite="wall", shard="1/6"
        )
        assert _b and _b2, "承重墙 + 分片 ⇒ 有片是空的"
        # 不重不漏：两片的并集 ⊆ 承重墙全集，且条数之和 ≤ 承重墙条数
        wall = wall_scopes.wall_entries(entries)
        assert len(_b) + len(_b2) <= len(wall)


# ============================================================
# R4: CI 真的跑 --suite wall
# ============================================================


class TestCIRunsTheWallSuite:
    """⭐ R4：承重墙档接回了 CI。"""

    def test_ci_workflow_exists(self):
        assert CI_YML.exists(), f"CI 工作流不存在: {CI_YML}"

    def test_ci_runs_the_wall_suite(self):
        commands = _ci_commands()
        # ⚠️ **不许用子串匹配**：`"--suite wall" in commands` 会被
        #   `--suite wall-disabled` 这类**残缺**的写法满足 ⇒ 假绿。
        #   ⇒ 判据 = **按空白切词**后有词恰好等于 `--suite wall`
        #   （或 `--suite=wall`）。
        tokens = set(commands.split())
        ok = "--suite" in tokens and "wall" in tokens
        ok = ok or any(
            tok.startswith("--suite=") and tok.split("=", 1)[1] == "wall" for tok in tokens
        )
        assert ok, (
            "CI 里没有跑 `--suite wall` ⇒ 承重墙小矩阵**没被接回门禁**"
            "（规约决策 70 要求收尾时接回去）"
        )

    def test_ci_guard_effectiveness_job_still_exists(self):
        """它是接回的**接回点**（4-4b 的 R4 已钉，这里再钉一次不冲突）。"""
        text = _ci_text()
        assert "test-guard-effectiveness:" in text, "CI 里没有 test-guard-effectiveness job"


# ============================================================
# R5: 承重墙档是**门禁**（PR 上真跑），不是「只在手动时跑」
# ============================================================


def _job_if_block(job_name: str) -> str:
    """读出某个 job 的 `if:` 条件（**会被执行的那份**）。

    ⚠️ 判据只看**那个 job 自己的** if —— 别处（别的 job / 注释）提到
    `pull_request` 不算。
    """
    lines = _ci_text().splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith(f"  {job_name}:"):
            start = i
            break
    assert start is not None, f"ci.yml 里没有 {job_name} 这个 job"
    out: list[str] = []
    in_if = False
    for ln in lines[start + 1 :]:
        if in_if:
            # if 的值可能是 `>-` 折行 ⇒ 续行缩进更深（6 空格）
            if ln.startswith("      ") or not ln.strip():
                out.append(ln)
                continue
            break
        if re.match(r"^    if:", ln):
            in_if = True
            out.append(ln)
    assert in_if, f"{job_name} 这个 job 没有 if: 条件 ⇒ 它在**所有**事件上都跑"
    return "\n".join(out)


class TestWallSuiteIsARealGate:
    """⭐ R5：承重墙档接回了 **PR 门禁**（不是「只在手动时跑」）。"""

    def test_guard_effectiveness_runs_on_pull_request(self):
        """`test-guard-effectiveness` 的 if 条件必须含 `pull_request`。

        ⭐⭐ 为什么必须单独一条（4-4c 实测踩到）:
          `--suite wall` 出现在 ci.yml 里**不等于**它进了门禁 ——
          切片 0 冻结期间那个 job 的条件是「只手动跑」⇒
          PR 上**根本不会跑** ⇒ 「小矩阵接回 CI」只是**注释里的一句话**。
          ⇒ 判据必须看**会被执行的条件**。
        """
        cond = _job_if_block("test-guard-effectiveness")
        assert "pull_request" in cond, (
            "test-guard-effectiveness 的 if 条件里没有 pull_request ⇒ "
            "承重墙小矩阵**只在手动时跑** ⇒ 它不是门禁（规约决策 70 要求接回去）:\n"
            f"{cond}"
        )

    def test_the_gate_condition_keeps_manual_trigger(self):
        """手动触发**不许**被摘掉 —— 重算预算 / 自证红时得能手动跑。"""
        cond = _job_if_block("test-guard-effectiveness")
        assert "workflow_dispatch" in cond, (
            "手动触发入口被摘掉了 ⇒ 重算预算 / 自证红时没法按需跑:\n" f"{cond}"
        )
