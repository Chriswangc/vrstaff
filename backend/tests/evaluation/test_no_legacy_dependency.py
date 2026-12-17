"""
守卫: 评估层**不再依赖**旧编排目录与 Python 领域画像。

================================================================
守的是什么
================================================================
    2026-12-05 切片 1.8-c 的前提：`backend/app/graph/`（旧 20 节点图）
    即将**整体删除**，`backend/app/domain/`（Python 画像）在后续批次删除。

    ⇒ 评估层（`app/evaluation/**`）必须**只剩**对内核（`app/agent/kernel/**`）
      与领域包（`app/packs/**`）的依赖 —— 否则旧目录一删，评估层直接炸，
      而"炸"意味着**门禁跑不起来 = 门禁形同虚设**（不是"红"，是"没跑"）。

    ⚠️ 例外（**明确登记**，不是漏网）:
      `app/evaluation/judgment_bench.py` 与 `app/evaluation/llm_judge.py`
      仍 import `app.agents.judgment.*` / `app.graph.state` ——
      它们由**批次 6** 处理（规约决策：判定层搬家）。本守卫把它们
      显式列进白名单，并在白名单里**断言它们确实还在** ——
      白名单条目被提前删掉时，本守卫会红（"白名单过期"比"漏依赖"更难查）。

================================================================
口径
================================================================
    扫 **AST 里的 import**（不扫注释与 docstring）——
    注释里写"app/graph/ 的老实现"是**说明**，不是依赖。
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
EVAL_DIR = BACKEND_ROOT / "app" / "evaluation"

#: 仍然允许依赖旧目录的文件（**批次 6 处理**）
BATCH6_ALLOWLIST = {
    "app/evaluation/judgment_bench.py",
    "app/evaluation/llm_judge.py",
}

#: 评估层**不许**再依赖的模块前缀
FORBIDDEN_PREFIXES = ("app.graph", "app.domain")


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module)
                # from app.graph.router import x ⇒ module="app.graph.router"
    return mods


class TestNoLegacyDependency:
    def test_evaluation_layer_has_no_graph_or_domain_dependency(self):
        offenders: dict[str, list[str]] = {}
        for path in sorted(EVAL_DIR.glob("*.py")):
            rel = path.relative_to(BACKEND_ROOT).as_posix()
            if rel in BATCH6_ALLOWLIST:
                continue
            hits = sorted(
                m for m in _imported_modules(path)
                if m.startswith(FORBIDDEN_PREFIXES)
            )
            if hits:
                offenders[rel] = hits
        assert not offenders, (
            f"以下评估层文件仍 import 旧编排/画像模块: {offenders} —— "
            "旧图与画像删除后评估层会直接 import 失败（门禁跑不起来 = 门禁失效）"
        )

    def test_allowlist_entries_still_exist(self):
        """白名单不许过期 —— 批次 6 搬完就该把它收窄。"""
        missing = [
            rel for rel in BATCH6_ALLOWLIST
            if not (BACKEND_ROOT / rel).exists()
        ]
        assert not missing, (
            f"白名单里的文件已经不存在了: {missing} —— "
            "请把它们从白名单里摘掉（批次 6 收口时顺手改）"
        )

    def test_runner_uses_the_kernel(self):
        """runner 必须从 `app.agent.kernel` 取图与状态。"""
        runner = EVAL_DIR / "runner.py"
        mods = _imported_modules(runner)
        assert "app.agent.kernel.router" in mods, "runner.py 必须 import app.agent.kernel.router"
        assert "app.agent.kernel.state" in mods, "runner.py 必须 import app.agent.kernel.state"

    def test_rules_uses_the_pack_not_the_domain(self):
        """L1 判据必须读**包**，不是 Python 画像。"""
        mods = _imported_modules(EVAL_DIR / "rules.py")
        assert "app.packs.runtime" in mods, "rules.py 必须 import app.packs.runtime"
        assert not any(m.startswith("app.domain") for m in mods)
