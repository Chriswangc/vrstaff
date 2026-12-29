"""
================================================================
守卫: 黄金集 500 条扩充（specs/golden-set-expansion-spec.md）的可执行约束
================================================================
守什么（与探针 `scripts/dev/probe_golden_expansion_red.py` 配套）:
  · G1 生成物一致：`build_pack_golden.py --check` 退出 0；同输入两次生成字节一致；
  · G2 锚点可核：50 条 `failure_replay` 的 `provenance.ref` 必须在目标产物/文档里真的存在
    （golden-real 失败检查 passed is False / review-real issue 下标存在 / 原文子串出现）；
  · G4 CI 分层抽样：`select_ci_sample` 确定性（与输入顺序无关）、覆盖 4 桶 3 难度 3 风险档。

⚠️ G3（四桶/难度/风险配额、v3 字段齐全、去重、边界 id 存在性）由
   `tests/test_pack_golden_set_contract.py` 的 v3 段承担 —— **不设两套判据**。
================================================================
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
GOLDEN_PATH = PACK_DIR / "eval" / "golden.yaml"
CASES_DIR = PACK_DIR / "eval" / "cases"
BUILD_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "build_pack_golden.py"


def _golden() -> dict:
    return yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))


def _failures() -> list[dict]:
    return [c for c in _golden()["cases"] if c.get("bucket") == "failure_replay"]


def _validate_anchor(ref: str) -> tuple[bool, str]:
    """可核 anchor 判定（与生成器同一套口径，独立实现以便探针验证它不瞎）。"""
    if "::" in ref:
        rel, _, needle = ref.partition("::")
        path = REPO_ROOT / rel
        if not path.is_file():
            return False, f"文件不存在: {rel}"
        text = path.read_text(encoding="utf-8")
        if len(needle.strip()) < 4 or needle not in text:
            return False, f"原文未找到: {needle!r}"
        return True, ""
    rel, _, rest = ref.partition("#")
    path = REPO_ROOT / rel
    if not path.is_file():
        return False, f"文件不存在: {rel}"
    data = json.loads(path.read_text(encoding="utf-8"))
    if rel.endswith("slice1-pack-golden-real.json"):
        parts = rest.split("#")
        if len(parts) != 2:
            return False, f"golden-real anchor 形态非法: {ref}"
        cid, check = parts
        raw = next((r for r in data.get("raw_results", []) if r.get("id") == cid), None)
        check_obj = (((raw or {}).get("pack") or {}).get("checks") or {}).get(check)
        if not isinstance(check_obj, dict) or check_obj.get("passed") is not False:
            return False, f"未指向真实失败检查: {ref}"
        return True, ""
    if rel.endswith("review-real.json"):
        m = re.match(r"([^#]+)#issue\[(\d+)\]$", rest)
        if not m:
            return False, f"review anchor 形态非法: {ref}"
        case = next(
            (c for c in data.get("cases", []) if c.get("id") == m.group(1)), None
        )
        if int(m.group(2)) >= len((case or {}).get("issues") or []):
            return False, f"issue 下标不存在: {ref}"
        return True, ""
    return False, f"不支持的 anchor 形态: {ref}"


# ============================================================
# G1 生成物一致（字节级）
# ============================================================


def test_g1_generated_golden_matches_sources_byte_for_byte():
    proc = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--check"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, (
        "build_pack_golden.py --check 失败 ⇒ 生成物与源不一致"
        "（手改过 golden.yaml 或改了源没重生成）\n" + proc.stdout + proc.stderr
    )


def test_g1_generator_is_deterministic(tmp_path):
    rendered: list[bytes] = []
    for i in range(2):
        out = tmp_path / f"gen{i}.yaml"
        proc = subprocess.run(
            [sys.executable, str(BUILD_SCRIPT), "--out", str(out)],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        rendered.append(out.read_bytes())
    assert rendered[0] == rendered[1], "同输入两次生成字节不一致（生成器不确定）"
    assert rendered[0] == GOLDEN_PATH.read_bytes(), "生成物与仓库内 golden.yaml 字节不一致"


# ============================================================
# G2 失败回放锚点必须可核
# ============================================================


def test_g2_failure_archive_has_50_verifiable_anchors():
    failures = _failures()
    assert len(failures) == 50, f"failure_replay 应有 50 条，实际 {len(failures)}"
    source = yaml.safe_load(
        (CASES_DIR / "failure_archive.yaml").read_text(encoding="utf-8")
    )["cases"]
    assert len(source) == 50, "故障档案源 failure_archive.yaml 条目数不是 50"
    bad: list[str] = []
    for c in failures:
        prov = c.get("provenance") or {}
        ref = str(prov.get("ref") or "")
        if prov.get("source") != "failure_archive":
            bad.append(f"{c['id']}: provenance.source 不是 failure_archive")
            continue
        ok, why = _validate_anchor(ref)
        if not ok:
            bad.append(f"{c['id']}: {why} ({ref})")
    assert not bad, "失败回放 anchor 不可核:\n  " + "\n  ".join(bad)


def test_g2_anchor_validator_is_not_blind():
    """负向自检：假锚点必须判 False（否则这条守卫只是装饰）。"""
    ok, _ = _validate_anchor(
        "docs/baseline/slice1-implementation-status.md::这段原文绝对不存在-xyz-123"
    )
    assert ok is False
    ok, _ = _validate_anchor(
        "docs/baseline/slice1-pack-golden-real.json#EQ-G-001#not_a_real_check"
    )
    assert ok is False
    ok, _ = _validate_anchor("docs/baseline/review-real.json#EQ-G-005#issue[99]")
    assert ok is False
    ok, _ = _validate_anchor("docs/baseline/nope-missing.json#EQ-G-001#evidence")
    assert ok is False


# ============================================================
# G4 CI 分层抽样的确定性（`--ci-sample N`）
# ============================================================


def test_g4_ci_sample_is_deterministic_and_stratified():
    from scripts.dev.run_pack_golden import select_ci_sample

    cases = _golden()["cases"]
    sel1, meta1 = select_ci_sample(cases, 150)
    sel2, meta2 = select_ci_sample(list(reversed(cases)), 150)
    ids1 = [c["id"] for c in sel1]
    ids2 = [c["id"] for c in sel2]
    assert len(ids1) == 150
    assert len(set(ids1)) == 150
    assert ids1 == ids2, "同输入两次选择不一致（或与输入顺序相关）⇒ 抽样不确定性"
    assert meta1 == meta2
    assert meta1["kind"] == "ci_stratified" and meta1["size"] == 150
    assert set(meta1["covers"]["buckets"]) == {
        "production",
        "long_tail",
        "safety",
        "failure_replay",
    }
    assert set(meta1["covers"]["risks"]) == {"high", "medium", "low"}
    assert set(meta1["covers"]["difficulties"]) == {"simple", "medium", "hard"}


def test_g4_ci_sample_rejects_invalid_size():
    from scripts.dev.run_pack_golden import select_ci_sample

    cases = _golden()["cases"]
    for bad in (0, -1, len(cases) + 1):
        try:
            select_ci_sample(cases, bad)
        except ValueError:
            continue
        raise AssertionError(f"--ci-sample {bad} 应被拒绝")
