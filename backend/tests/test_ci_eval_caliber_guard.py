"""
=============================================================
守卫: CI 的**评测口径**不许腐化（切片 4 · 4-4b）
=============================================================
批次: 切片 4 · 2026-12-07（4-4b CI 口径收口）

⭐ 为什么要有这条守卫
-------------------
CI 是**唯一**会替我们盯着门禁的地方 ⇒ 它写什么、跑什么，
就是「这个项目以为自己守住了什么」的**唯一声明**。

而评估集在 4-4a 归位之后，CI 里那两条评估步骤的**口径**变了：

  · 答案文本套件的真相源 = **包**（`packs/<id>/eval/golden.yaml`）
    —— `--dry-run` 只验**结构** ⇒ 它**不证明**「包里那份被消费了」；
  · 动作守门套件的真相源 = **仓库级** `specs/task-action-golden-set.json`；
  · 套件名只剩两个（规约决策 83）—— 多跳 / 派单注入入口与文件都已退役。

⚠️ **CI 口径腐化是最难发现的一类腐烂**：
   CI 里的一行注释或一个参数写错了，**没有任何东西会红**
   （CI 不跑 ⇒ 没人看；CI 跑 ⇒ 跑的是错的东西，照样绿）。
   ⇒ 本守卫把「CI 声称自己跑什么」钉住。

⇒ 守 **R1 ~ R4**：

  **R1** CI 必须跑**两个套件**（答案文本 + 动作守门）；
  **R2** CI 必须跑**包黄金集的离线档跑批**（补上 `--dry-run` 不证明的那半截）；
  **R3** CI 里不许再出现**已退役**的套件名 / 评估集文件名；
  **R4** `test-guard-effectiveness` job 必须还在（它是 4-4c 重建小矩阵的接回点）。
  （另有**扫描面自检**附在 R1 里 —— 防「扫错文件 = 永远绿」。）

⚠️ 判据是**结构检查**（读 ci.yml 的 YAML 源 + 文本），不依赖任何运行时状态。
⚠️ 每条新守卫都必须能自证红 ⇒ 探针
  `scripts/dev/probe_ci_eval_caliber_red.py`。
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _ci_text() -> str:
    return CI_YML.read_text(encoding="utf-8")


def _run_blocks() -> list[str]:
    """ci.yml 里所有 `run:` 块的内容（多行）。

    ⚠️ 只取 `run:` 之后、下一个 `- name:` / `if:` / `uses:` 之前的行
    ⇒ 注释行会混进来，但**判据只认命令**（注释里提到某个套件名不算「CI 跑了它」）。
    """
    blocks: list[str] = []
    lines = _ci_text().splitlines()
    i = 0
    while i < len(lines):
        if re.match(r"^\s*run:\s*(\||>|-)?\s*$", lines[i]) or re.match(
            r"^\s*run:\s*\S", lines[i]
        ):
            body: list[str] = []
            # 单行 run: xxx
            inline = lines[i].split("run:", 1)[1].strip()
            if inline and inline not in ("|", ">", "-", "|-", ">-"):
                blocks.append(inline)
                i += 1
                continue
            i += 1
            while i < len(lines):
                line = lines[i]
                if re.match(r"^\s{0,8}- (name|uses|if|with|env|working-directory):", line):
                    break
                body.append(line)
                i += 1
            blocks.append("\n".join(body))
            continue
        i += 1
    return blocks


def _commands() -> str:
    """ci.yml 里所有会被执行的命令（去掉注释行）。"""
    out: list[str] = []
    for block in _run_blocks():
        for line in block.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            out.append(stripped)
    return "\n".join(out)


# ============================================================
# R1: 两个套件都在 CI 里
# ============================================================


class TestBothEvaluationSuitesRunInCI:
    """⭐ R1：答案文本套件与动作守门套件都在 CI 里跑。"""

    def test_ci_file_exists_and_is_not_empty(self):
        """扫描面自检：ci.yml 存在且不是空壳（防「扫错文件 = 永远绿」）。"""
        assert CI_YML.exists(), f"CI 工作流不存在: {CI_YML}"
        text = _ci_text()
        assert len(text.splitlines()) > 100, (
            f"ci.yml 只有 {len(text.splitlines())} 行 ⇒ 扫描面失明"
        )

    def test_answer_text_suite_dry_run_is_in_ci(self):
        commands = _commands()
        assert "app.evaluation.runner --dry-run" in commands, (
            "CI 里没有跑答案文本套件的结构检查（`--dry-run`）"
        )

    def test_action_guard_suite_is_in_ci(self):
        commands = _commands()
        assert "app.evaluation.runner --suite task" in commands, (
            "CI 里没有跑动作守门套件（`--suite task`）"
            "⇒ 最该做硬门禁的套件在门外"
        )


# ============================================================
# R2: 包黄金集的离线档跑批在 CI 里
# ============================================================


class TestPackGoldenOfflineRunIsInCI:
    """⭐ R2：`--dry-run` 只验结构 ⇒ 「真的被消费」要另有一档来证。"""

    def test_offline_pack_golden_run_is_in_ci(self):
        commands = _commands()
        assert "run_pack_golden.py --mode offline" in commands, (
            "CI 里没有跑**包黄金集的离线档跑批** ⇒ "
            "「包里那份黄金集真的被执行器消费、断言真的执行了」在 CI 里**没有证据**"
            "（`--dry-run` 只验结构）"
        )

    def test_offline_run_writes_to_a_temp_path(self):
        """离线档的产物不许写进**工作树**（CI 里没人看 docs/baseline/，只会脏）。"""
        blocks = [b for b in _run_blocks() if "run_pack_golden.py --mode offline" in b]
        assert blocks, "CI 里没有离线档跑批这一步（判据失明）"
        body = "\n".join(blocks)
        assert "--out" in body and "runner.temp" in body, (
            "离线档跑批没有把产物写到 runner.temp ⇒ 会污染工作树里的生成产物"
        )


# ============================================================
# R3: 已退役的套件 / 评估集不许再出现在 CI 的命令里
# ============================================================


class TestRetiredEvalArtifactsAreNotInCI:
    """⭐ R3：退役的东西不许回到 CI 的命令里。"""

    def test_retired_suite_names_are_not_executed(self):
        commands = _commands()
        offenders = [
            name
            for name in ("--suite multihop", "--suite injection", "--suite dispatch")
            if name in commands
        ]
        assert not offenders, (
            "CI 里还在执行已退役的套件入口:\n  " + "\n  ".join(offenders)
        )

    def test_retired_eval_set_files_are_not_referenced(self):
        commands = _commands()
        retired = (
            "evaluation-golden-set.json",
            "evaluation-multihop-set.json",
            "dispatch-injection-golden-set.json",
        )
        offenders = [name for name in retired if name in commands]
        assert not offenders, (
            "CI 里还在引用已删除的评估集文件:\n  " + "\n  ".join(offenders)
        )

    def test_retired_dev_scripts_are_not_referenced(self):
        commands = _commands()
        retired = ("measure_slice0_baseline.py", "migrate_golden_set_to_pack.py")
        offenders = [name for name in retired if name in commands]
        assert not offenders, (
            "CI 里还在引用已退役的脚本:\n  " + "\n  ".join(offenders)
        )


# ============================================================
# R4: 变异有效性 job 仍在（它是 4-4c 重建小矩阵的接回点）
# ============================================================


class TestGuardEffectivenessJobStillExists:
    """⭐ R4：`test-guard-effectiveness` job 必须还在。

    ⚠️ 它现在跑的是**切片 0 冻结的旧矩阵** ⇒
    切片 4 · 4-4c 会按承重墙**重建一份小矩阵**并接回这个 job。
    ⇒ 本守卫只钉住「job 还在」，**不**钉住它跑多少条
    （条数会随 4-4c 变；钉死条数会让合法改动必红）。
    """

    def test_job_exists(self):
        text = _ci_text()
        assert "test-guard-effectiveness:" in text, (
            "CI 里没有 `test-guard-effectiveness` job ⇒ 变异有效性流水线没了"
        )
