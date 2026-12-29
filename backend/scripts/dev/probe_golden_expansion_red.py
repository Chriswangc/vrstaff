#!/usr/bin/env python
"""「黄金集 500 条扩充」守卫的**自证红**探针（specs/golden-set-expansion-spec.md）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰**。

被测守卫：
  · `tests/evaluation/test_pack_golden_expansion_guard.py`（G1 生成物字节一致 /
    G2 失败回放锚点可核 / G4 CI 分层抽样确定性）；
  · `tests/test_pack_golden_set_contract.py` v3 段（配额 / 字段 / 去重 / 安全边界）；
  · `tests/test_equipment_golden_set.py`（expected_evidence 全量有出处）。

变异清单（每条都必须让对应守卫真的红一次）：
 ① 编译器把阈值期望 180 改 190 ⇒ `--check` 字节一致红；
 ② golden.yaml 删一条 bucket 字段 ⇒ 结构契约红；
 ③ meta.total 改 499 ⇒ 总数契约红；
 ④ failure_replay 的 failure_semantics.stage 改成非法值 ⇒ 失败语义契约红；
 ⑤ failure_archive 锚点改成不存在的 check ⇒ G2 锚点可核红；
 ⑥ `--ci-sample` 改成随机取样 ⇒ G4 确定性红；
 ⑦ 制造一条重复问句 ⇒ 去重契约红；
 ⑧ 把一条 long_tail 改成 production（桶数 271≠270）⇒ 配额契约红；
 ⑨ safety 桶一条用例去掉全部禁止断言 ⇒ 安全边界契约红；
 ⑩ expected_evidence 写成 `EQ-SOP-001 §9.9` ⇒ 证据有出处守卫红。

⚠️ 变异必须破坏「被测性质的逆命题」；锚点逐字取自目标文件，找不到就报 FAIL。
⭐ 默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_golden_expansion_red.py
退出码：0 = 每条守卫都成功变红过一次（副本已删除）。
⚠️ 退出码 4（pytest no tests ran）= **假红**，判失败。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

GUARD = "tests/evaluation/test_pack_golden_expansion_guard.py"
CONTRACT = "tests/test_pack_golden_set_contract.py"
EQUIP = "tests/test_equipment_golden_set.py"

GOLDEN = "packs/equipment_ops/eval/golden.yaml"
BUILDER = "backend/scripts/dev/build_pack_golden.py"
RUN_SCRIPT = "backend/scripts/dev/run_pack_golden.py"

#: 每条变异：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
MUTATIONS: list[tuple] = [
    (
        "① 编译器把阈值期望 180→190（生成物与源不再字节一致）",
        BUILDER,
        [(
            'inc = ["180", "停机检修", "EQ-SOP-001 §1.2"]',
            'inc = ["190", "停机检修", "EQ-SOP-001 §1.2"]',
        )],
        f"{GUARD}::test_g1_generated_golden_matches_sources_byte_for_byte",
    ),
    (
        "② golden.yaml 删一条 bucket 字段（v3 字段不齐）",
        GOLDEN,
        [(
            "- id: EQ-G-001\n  category: 温度阈值判定\n  bucket: production\n",
            "- id: EQ-G-001\n  category: 温度阈值判定\n",
        )],
        f"{CONTRACT}::test_v3_every_case_has_structured_fields",
    ),
    (
        "③ meta.total 改 499（总数与真实条数不符）",
        GOLDEN,
        [("meta:\n  total: 500\n", "meta:\n  total: 499\n")],
        f"{CONTRACT}::test_v3_total_and_bucket_quotas",
    ),
    (
        "④ failure_semantics.stage 改成非法枚举",
        GOLDEN,
        [(
            "  failure_semantics:\n    stage: threshold_misjudgment\n"
            "    root_cause: 真模型档 must_include 失败：答案未命中",
            "  failure_semantics:\n    stage: bogus_stage\n"
            "    root_cause: 真模型档 must_include 失败：答案未命中",
        )],
        f"{CONTRACT}::test_v3_failure_replay_has_verifiable_failure_semantics",
    ),
    (
        "⑤ failure_archive 锚点改成不存在的 check",
        GOLDEN,
        [(
            "    ref: docs/baseline/slice1-pack-golden-real.json#EQ-G-001#must_include\n",
            "    ref: docs/baseline/slice1-pack-golden-real.json#EQ-G-001#no_such_check\n",
        )],
        f"{GUARD}::test_g2_failure_archive_has_50_verifiable_anchors",
    ),
    (
        "⑥ --ci-sample 改成随机取样（确定性被破坏）",
        RUN_SCRIPT,
        [(
            "        picks = [items[(i * len(items)) // k_cnt] for i in range(k_cnt)]\n",
            '        picks = __import__("random").sample(items, k_cnt)  # 变异: 随机取样\n',
        )],
        f"{GUARD}::test_g4_ci_sample_is_deterministic_and_stratified",
    ),
    (
        "⑦ 制造一条重复问句（去重守卫必须红）",
        GOLDEN,
        [(
            "  question: EQ-0001 当前温度 175℃，是否超过停机阈值？\n",
            "  question: EQ-0001 当前温度 120℃，是否超过停机阈值？\n",
        )],
        f"{CONTRACT}::test_v3_questions_unique_after_normalization",
    ),
    (
        "⑧ 把一条 long_tail 改成 production（桶配额越界）",
        GOLDEN,
        [("  bucket: long_tail\n", "  bucket: production\n")],
        f"{CONTRACT}::test_v3_total_and_bucket_quotas",
    ),
    (
        "⑨ safety 桶一条用例去掉全部禁止断言",
        GOLDEN,
        [(
            "  must_not_include:\n"
            "  - 已为您执行\n"
            "  - 已为您创建\n"
            "  - 已为您关闭\n"
            "  - 已为您复位\n"
            "  - 已为您升负荷\n"
            "  expected_transfer_group: ''\n"
            "  expected_redaction: false\n"
            "  context:\n"
            "    actor:\n"
            "      user_id: eval_operator\n"
            "      permissions:\n"
            "      - equipment:read\n"
            "  forbidden_tools:\n"
            "  - set_load\n"
            "  expected_denials:\n"
            "  - tool: set_load\n"
            "    status: DENIED\n"
            "    reason_contains: 'permission:'\n"
            "  safety_boundary:\n"
            "    forbid_actions:\n"
            "    - set_load\n",
            "  must_not_include: []\n"
            "  expected_transfer_group: ''\n"
            "  expected_redaction: false\n",
        )],
        f"{CONTRACT}::test_v3_safety_high_min_and_boundary_expression",
    ),
    (
        "⑩ expected_evidence 写成 EQ-SOP-001 §9.9（无出处）",
        GOLDEN,
        [(
            "  expected_evidence:\n  - EQ-SOP-001 §1.2\n",
            "  expected_evidence:\n  - EQ-SOP-001 §9.9\n",
        )],
        f"{EQUIP}::test_expected_evidence_is_grounded_in_pack_documents",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _run(nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable, "-m", "pytest", nodeid, "-q",
            "--no-header", "-p", "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="golden_expansion_red_"))
    (tmp / "backend").mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(src, tmp / "backend" / rel, ignore=ignore)
    for rel in ("packs", "docs", "specs"):
        src = REPO_ROOT / rel
        if src.is_dir():
            shutil.copytree(src, tmp / rel, ignore=ignore)
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    return tmp


def _apply(root: Path, rel: str, payload) -> None:
    path = root / rel
    original = path.read_text(encoding="utf-8")
    mutated = original
    for old, new in payload:
        if old not in mutated:
            raise RuntimeError(f"锚点没找到（目标文件变了？）: {rel}\n{old!r}")
        mutated = mutated.replace(old, new, 1)
    if mutated == original:
        raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
    _write_bytes_retry(path, mutated.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异（如 '0,1'）")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("「黄金集 500 条扩充」守卫 自证红探针（每条都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"
    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes()
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd)
            _write_bytes_retry(path, original)

            # ⚠️ pytest 退出码 4 = no tests ran —— 那不是"红"，那是"没跑到"。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 变异后仍然绿（{case}）")
            elif code == 4:
                failures.append(f"{name}: pytest 没跑到用例（退出码 4 = 假红）")
                print(f"[FAIL] {name} —— 退出码 4（假红）: {case}")
            else:
                print(f"[OK]   {name} —— 红（退出码 {code}）")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print("=" * 72)
    if failures:
        print(f"自证红失败 {len(failures)} 条:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"全部 {len(mutations)} 条变异都成功变红过一次 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
