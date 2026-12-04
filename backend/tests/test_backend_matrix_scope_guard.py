"""
=============================================================
守卫: 后端覆盖矩阵的**覆盖范围**与**待补测账目**（批次 8-AF）
=============================================================

⭐⭐ 为什么要有这条守卫（8-AF 实测揪出来的缺口）:

    后端那条用例级覆盖守卫（`test_backend_case_mutation_coverage_guard.py`）
    管的是「**受管文件**里的每条用例, 有没有人证明过」——
    它的 R5 完整性**只遍历清单里受管的文件**。

    ⇒ 于是有一个**静默**的缺口（8-AF 实测）:

        注册表实际挂了 **118** 个后端守卫文件,
        矩阵只受管 **61** 个 ⇒ **57 个文件 / 633 条用例**的断言性质
        **从来没进过 R5 的防线** —— 而缺口**不出现在任何报表里**。

    ⭐ 「清单 ≠ 覆盖」的老毛病, 换了个马甲: 不是清单少写了文件,
       而是**矩阵压根没管那些文件**。

判据（六条 + 一组反向自检）

  R8  **受管范围不许有缺口**: 注册表挂载的**每一个**后端守卫文件
      都必须在矩阵的受管集合里 ⇒ 新增守卫文件却不入册 ⇒ 红。
  R8' **口径不许被架空**: 「注册表挂了哪些后端文件」这个口径
      必须与**直接从注册表独立数出来**的一致（两个独立来源）
      ⇒ 筛选器被改成返回空集时，红。
  R9  **待补测清单是派生的**: 存储的待补测清单必须与
      「由证据集重算出来的」**逐项一致** ⇒ 手改清单而不改事实 ⇒ 红。
  R10 **理由不许是占位符**: 「待补」「TODO」这类字样不算理由。
  R11 **已证明的不许还挂在待补测清单里**: 否则清单会变成垃圾桶,
      缺口重新被藏起来。
  R12 **豁免与待补测必须对得上**: `_exempt` 里 kind=pending 的条目
      必须**恰好**是待补测清单里的那些 ⇒ 两边不许各说各话。

⚠️⚠️ 这些用例必须能**变红**才算有效守卫
  · 矩阵里少一个受管文件 ⇒ R8 红
  · 「挂了哪些后端文件」的口径被架空 ⇒ R8' 红
  · 待补测清单被手改 ⇒ R9 红
  · 占位符理由混进清单 ⇒ R10 红
  · 已证明的用例还留在清单里 ⇒ R11 红
  · 豁免与清单对不上 ⇒ R12 红

⭐ 判据抽成**纯函数** `scope_problems(...)` ⇒ 反向自检直接调用它,
  不用真清单的内容（7-AH 教训: 反向自检若依赖真清单「恰好长成某个形状」,
  它就只在那个形状下有效）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev import ci_timeout_budget  # noqa: E402
from scripts.dev.backend_case_evidence import cases_in_test_file, load_evidence  # noqa: E402
from scripts.dev.backend_matrix_expand import (  # noqa: E402
    EXEMPT_KEY,
    KIND_PENDING,
    PENDING_KEY,
    build_expansion,
    load_exempt,
    load_manifest,
    load_pending,
    reason_is_placeholder,
    registry_mounted_backend_files,
)

MANIFEST_PATH = BACKEND_ROOT / "tests" / "data" / "backend_case_coverage.json"


# ------------------------------------------------------------
# 纯函数: 全部判据
# ------------------------------------------------------------


def scope_problems(
    manifest: dict,
    exempt: list[dict],
    pending: list[dict],
    entries: list,
    evidence: dict,
    backend_root: Path = BACKEND_ROOT,
) -> list[str]:
    """覆盖范围 + 待补测账目的健康检查 —— **纯函数**（反向自检直接调用它）。"""
    problems: list[str] = []

    # ---- R8: 受管范围不许有缺口 ----
    mounted = registry_mounted_backend_files(entries)
    for rel in sorted(mounted):
        if rel not in manifest:
            problems.append(
                f"注册表挂载的后端守卫文件「{rel}」不在矩阵的受管集合里"
                f" ⇒ 它的用例性质**没有进过 R5 完整性防线** ⇒ 必须入册"
            )

    # ---- R9: 待补测清单是派生的 ----
    new_manifest, new_exempt, new_pending, _expansion_problems = build_expansion(
        manifest, entries, evidence, backend_root=backend_root, exempt=exempt
    )
    stored_keys = {(str(p.get("file")), str(p.get("case"))) for p in pending}
    derived_keys = {(str(p.get("file")), str(p.get("case"))) for p in new_pending}
    for key in sorted(stored_keys - derived_keys):
        problems.append(
            f"待补测清单里的「{key[0]}::{key[1]}」已不再需要补测（已被证明/已登记）"
            f" ⇒ 清单必须由事实重新生成"
        )
    for key in sorted(derived_keys - stored_keys):
        problems.append(
            f"「{key[0]}::{key[1]}」既没被实测证明、也没被登记进待补测清单"
            f" ⇒ 它断言的性质没人证明"
        )
    stored_reasons = {(str(p.get("file")), str(p.get("case"))): str(p.get("reason") or "") for p in pending}
    derived_reasons = {(str(p.get("file")), str(p.get("case"))): str(p.get("reason") or "") for p in new_pending}
    for key in sorted(stored_keys & derived_keys):
        if stored_reasons[key] != derived_reasons[key]:
            problems.append(
                f"待补测清单里「{key[0]}::{key[1]}」的理由与事实重算出来的对不上"
                f" ⇒ 清单必须由事实重新生成"
            )

    # ---- R10: 理由不许是占位符 ----
    for key in sorted(stored_keys):
        if reason_is_placeholder(stored_reasons.get(key, "")):
            problems.append(
                f"待补测清单里「{key[0]}::{key[1]}」的理由是占位符"
                f"（{stored_reasons.get(key)!r}）⇒ 显式登记必须有真理由"
            )

    # ---- R11: 已证明的不许还挂在待补测清单里 ----
    proven: set[tuple[str, str]] = set()
    for pairs in _red_pairs(evidence).values():
        proven |= pairs
    for key in sorted(stored_keys):
        if key in proven:
            problems.append(
                f"「{key[0]}::{key[1]}」已被实测证明，却还留在待补测清单里"
                f" ⇒ 清单会变成垃圾桶，缺口重新被藏起来"
            )

    # ---- R12: 豁免与待补测必须对得上 ----
    exempt_pending = {
        (str(e.get("file")), str(e.get("case"))) for e in exempt if e.get("kind") == KIND_PENDING
    }
    for key in sorted(exempt_pending - stored_keys):
        problems.append(
            f"豁免清单里 kind=pending 的「{key[0]}::{key[1]}」不在待补测清单里"
            f" ⇒ 两份账目对不上 ⇒ 缺口会被藏起来"
        )
    for key in sorted(stored_keys - exempt_pending):
        problems.append(
            f"待补测清单里的「{key[0]}::{key[1]}」没有对应的 kind=pending 豁免条目"
            f" ⇒ 两份账目对不上 ⇒ 缺口会被藏起来"
        )

    # ---- 孤儿登记: 清单里的用例必须真实存在 ----
    for rel, cases in sorted(manifest.items()):
        path = backend_root / rel
        if not path.exists():
            problems.append(f"矩阵里的测试文件不存在: {rel}")
            continue
        actual = set(cases_in_test_file(path))
        for case in sorted(cases):
            if case not in actual:
                problems.append(
                    f"{rel}: 矩阵里的用例「{case}」在测试文件里已不存在(改名/删除) ⇒ 清单过期"
                )

    return problems


def _red_pairs(evidence: dict) -> dict:
    """证据集 → {标签: 它实测打红的 (文件, 用例键)}。

    ⭐ 归一化口径复用**矩阵守卫**里那份实现（注册表用精确行锚点钉住了它
      ⇒ 那份必须是活的、唯一的一份）⇒ 这里只借, 不重写。
    """
    import importlib.util

    guard_path = BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py"
    spec = importlib.util.spec_from_file_location("_backend_cov_guard_scope", guard_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._snapshot_red_pairs(evidence)


# ------------------------------------------------------------
# 真矩阵必须健康
# ------------------------------------------------------------


def test_real_backend_matrix_scope_is_healthy():
    """真清单 + 真注册表 + 真证据集 ⇒ 必须 0 问题。"""
    manifest = load_manifest(MANIFEST_PATH)
    exempt = load_exempt(MANIFEST_PATH)
    pending = load_pending(MANIFEST_PATH)
    entries = ci_timeout_budget.registry_entry_list()
    evidence = load_evidence()
    problems = scope_problems(manifest, exempt, pending, entries, evidence)
    assert problems == [], "后端覆盖矩阵的范围/账目有问题:\n  - " + "\n  - ".join(problems)


def test_mounted_backend_scope_matches_raw_registry():
    """R8' 「挂了哪些后端文件」的口径必须与**直接从注册表数出来**的一致。"""
    entries = ci_timeout_budget.registry_entry_list()
    mounted = registry_mounted_backend_files(entries)
    raw = {
        str(t).replace("\\", "/")
        for _label, _target, _pattern, _replacement, tests in entries
        for t in tests
        if str(t).replace("\\", "/").endswith(".py")
    }
    assert set(mounted) == raw, (
        f"口径对不上: helper 认出 {len(mounted)} 个文件, 直接数是 {len(raw)} 个"
        f" ⇒ 筛选器被架空了"
    )
    assert mounted, "注册表里一条后端用例文件都没认出来 ⇒ 口径失明（不是「没有缺口」）"


# ------------------------------------------------------------
# 反向自检: 判据本身必须能报出问题（自带夹具）
# ------------------------------------------------------------


#: 夹具用的测试文件（真仓库里存在, 且有足够多的用例）
_FIXTURE_FILE = "tests/test_mutation_shard_guard.py"


def _fixture(proven_count: int | None = None):
    """造一套**自洽**的夹具: 清单 / 豁免 / 待补测 / 注册表 / 证据。

    ⭐ ``proven_count=None`` ⇒ 文件里**全部**用例都被证明 ⇒ 派生的待补测清单为空。
    ⭐ ``proven_count=k``      ⇒ 只有前 k 条被证明 ⇒ 其余进**派生**待补测清单
      （调用方拿到的 ``pending``/``exempt`` 就是「事实」本身 ⇒ 夹具自洽）。

    ⚠️ 夹具**自带夹具**: 不读真清单、不读真快照
      ⇒ 反向自检不依赖真清单「恰好长成某个形状」（7-AH 教训）。
    """
    cases = cases_in_test_file(BACKEND_ROOT / _FIXTURE_FILE)
    proven = cases if proven_count is None else cases[:proven_count]
    entries = [
        (
            "夹具变异::A",
            BACKEND_ROOT / "app" / "x.py",
            r"^a$",
            "b",
            [_FIXTURE_FILE],
        )
    ]
    evidence = {
        "mapping": {
            "夹具变异::A": {
                "tests": [_FIXTURE_FILE],
                "cases": [f"backend/{_FIXTURE_FILE}::{c}" for c in proven],
            }
        }
    }
    manifest = {_FIXTURE_FILE: {}}
    _nm, new_exempt, derived, _problems = build_expansion(
        manifest, entries, evidence, exempt=[]
    )
    pending = [
        {"file": p["file"], "case": p["case"], "reason": p["reason"]} for p in derived
    ]
    # ⭐ 豁免**直接用生成器的产出**, 不在夹具里写死 kind ——
    #   写死的话, 生成器那一侧的行为改动就传不到夹具 ⇒ 变异会变成**空操作**
    #   （8-AF 实测踩过: 变异注册了, 但守卫根本不会红 ⇒ 「能红」是假的）。
    exempt = [dict(x) for x in new_exempt]
    return manifest, exempt, pending, entries, evidence


def test_fixture_itself_is_healthy():
    """⭐ 夹具本身必须是健康的 —— 否则上面的「能报出问题」没有说服力。"""
    manifest, exempt, pending, entries, evidence = _fixture()
    problems = scope_problems(manifest, exempt, pending, entries, evidence)
    assert problems == [], f"夹具本身有问题, 反向自检就不可信: {problems}"


def test_detects_managed_file_missing_from_matrix():
    """注册表挂了、矩阵没收 ⇒ 必须报出来（R8 的核心）。"""
    manifest, exempt, pending, entries, evidence = _fixture()
    manifest.pop(_FIXTURE_FILE, None)  # ← 人为制造一个「受管范围缺口」
    problems = scope_problems(manifest, exempt, pending, entries, evidence)
    assert problems, "受管范围有缺口时必须报出来"
    assert any("不在矩阵的受管集合里" in p for p in problems), problems


def test_detects_hand_edited_pending_list():
    """待补测清单被手改（少一条 / 多一条 / 理由对不上）⇒ 必须报出来（R9）。"""
    manifest, exempt, pending, entries, evidence = _fixture(proven_count=1)
    assert pending, "夹具必须造出待补测条目, 否则这条自检测不到东西"
    problems = scope_problems(manifest, exempt, pending[:-1], entries, evidence)
    assert problems, "手改待补测清单必须被报出来"
    assert any("待补测清单" in p for p in problems), problems


def test_detects_placeholder_reason():
    """占位符理由（「待补」）必须被报出来（R10）。"""
    manifest, exempt, pending, entries, evidence = _fixture(proven_count=1)
    assert pending, "夹具必须造出待补测条目, 否则这条自检测不到东西"
    tampered = [dict(p) for p in pending]
    tampered[0]["reason"] = "待补"
    problems = scope_problems(manifest, exempt, tampered, entries, evidence)
    assert problems, "占位符理由必须被报出来"
    assert any("占位符" in p for p in problems), problems


def test_detects_exempt_pending_mismatch():
    """豁免里的 kind=pending 条目与待补测清单对不上 ⇒ 必须报出来（R12）。"""
    manifest, exempt, pending, entries, evidence = _fixture(proven_count=1)
    assert pending, "夹具必须造出待补测条目, 否则这条自检测不到东西"
    problems = scope_problems(manifest, exempt, [], entries, evidence)
    assert problems, "两份账目对不上必须被报出来"
    assert any("豁免清单里 kind=pending" in p for p in problems), problems


def test_detects_case_in_matrix_that_no_longer_exists():
    """矩阵里留着已不存在的用例 ⇒ 必须报出来（清单过期 = 把「没人证明」伪装成「已覆盖」）。"""
    manifest, exempt, pending, entries, evidence = _fixture()
    manifest[_FIXTURE_FILE] = {"早已删除的用例": []}
    problems = scope_problems(manifest, exempt, pending, entries, evidence)
    assert problems, "过期清单必须被报出来"
    assert any("已不存在" in p for p in problems), problems


# ------------------------------------------------------------
# 派生清单本身必须自洽
# ------------------------------------------------------------


def test_manifest_pending_section_matches_derived_facts():
    """⭐ 清单里存的待补测段，必须与**由事实重算**的逐项一致。

    ⚠️ 这一条是「清单不许手改」的**常驻**防线:
      手改清单（加一条、删一条、改理由）而不改证据 ⇒ 立刻红。
    """
    manifest = load_manifest(MANIFEST_PATH)
    stored = load_pending(MANIFEST_PATH)
    entries = ci_timeout_budget.registry_entry_list()
    evidence = load_evidence()
    _new_manifest, _new_exempt, derived, _problems = build_expansion(
        manifest, entries, evidence
    )
    stored_keys = {(str(p.get("file")), str(p.get("case"))) for p in stored}
    derived_keys = {(str(p.get("file")), str(p.get("case"))) for p in derived}
    assert stored_keys == derived_keys, (
        f"待补测清单与事实不一致: 清单 {len(stored_keys)} 条 / 事实 {len(derived_keys)} 条"
        f" ⇒ 必须用 `python -m scripts.dev.backend_matrix_expand write` 重新生成"
    )


def test_manifest_has_pending_section():
    """清单里必须有 `_pending_measurement` 段（哪怕是空的）—— 缺段 = 账目不存在。"""
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert PENDING_KEY in data, f"清单里没有 {PENDING_KEY} 段 ⇒ 待补测账目不存在"
    assert EXEMPT_KEY in data, f"清单里没有 {EXEMPT_KEY} 段 ⇒ 豁免账目不存在"


# ------------------------------------------------------------
# 证据集本身的两条性质
# ------------------------------------------------------------


def test_missing_snapshot_fails_closed():
    """缺任何一份实测快照 ⇒ 必须**抛错**（fail-closed）。

    ⚠️ 不抛错 = 安静地按「没证据」放行 ⇒ 「声明是否为真」就无从核对
      ⇒ 那时守卫给的是**假绿**。
    """
    import tempfile

    from scripts.dev.backend_case_evidence import load_evidence as _load

    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "不存在的快照.json"
        try:
            _load(paths=(missing,))
        except FileNotFoundError:
            return
        raise AssertionError("缺快照时必须抛错(fail-closed) ⇒ 否则「声明是否为真」无从核对")


def test_merged_view_takes_latest_round_not_union():
    """同一标签被多轮测过时 ⇒ 合并视图取**最后一轮**的集合（**不是并集**）。

    ⭐ 理由（批次 8-AE 实测踩过）: 并集会把「旧名」与「新名」混在一起
      ⇒ 刚测过的声明会被误判成「过期」。
    """
    from scripts.dev.backend_case_evidence import merge_mappings

    old = {"L": {"tests": ["t"], "cases": ["backend/tests/a.py::旧用例"]}}
    new = {"L": {"tests": ["t"], "cases": ["backend/tests/a.py::新用例"]}}
    merged = merge_mappings([old, new])
    assert merged["L"]["cases"] == ["backend/tests/a.py::新用例"], (
        f"同一标签必须取**最后一轮**的集合（实际拿到 {merged['L']['cases']}）"
        f" ⇒ 并集会把旧名与新名混在一起"
    )
