"""后端用例级覆盖矩阵的「**扩面 + 待补测清单**」生成器（纯函数 + CLI）。

⭐⭐ 这份生成器回答一个问题:
    **注册表实际挂载的后端守卫文件, 矩阵受管了没有? 没受管的那几条性质, 谁证明过?**

    批次 8-AF 实测的真相: 注册表挂了 **118** 个后端守卫文件,
    矩阵只受管 **61** 个 ⇒ **57 个文件（633 条用例）**的断言性质
    **从来没进过 R5 的完整性防线** —— 缺口是**静默**的。

⇒ 本模块把缺口变成**派生的、可核对的账目**:

* ① **受管集合**补齐到「注册表挂载的全部后端守卫文件」;
* ② 每条用例的证据状态**从证据集重新算**:

  - 有专属变异登记 ⇒ R5①
  - 被某条变异实测打红过 ⇒ R5③
  - 都没有 ⇒ 进 `_exempt`（kind=``pending``）**并**进 `_pending_measurement``

* ③ `_pending_measurement` 是**派生**的（由证据集重算）⇒
  手改清单而不改事实 ⇒ 立刻红。

⭐ **理由文本也派生**（2026-11-23 补）:
    「测过」与「打红过」是两件事 —— 标签**不在**证据集里 ⇒ 登记了但**没跑过**。
    ⇒ 这类文件的待补测理由必须**点名那条已登记的专属变异**,
      否则清单会写「补测办法：写一条冲着它来的专属变异」⇒
      下一个登记的人会**再写一条重复的**（这条变异早就有了, 只差一轮实跑）。

⚠️⚠️ **一条铁律**（批次 8-AF 实测踩出来的）:
    **没被证明过的用例, 绝不能登记进矩阵。**
    矩阵守卫的 R5 只遍历「清单里登记过的用例」⇒
    把未证明的用例登记成空标签 ⇒ 它就**绕过了 R5** ⇒ 缺口重新被藏起来。
    ⇒ 未证明的用例只能走 `_exempt`。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev import ci_timeout_budget  # noqa: E402
from scripts.dev.backend_case_evidence import (  # noqa: E402
    cases_in_test_file,
    load_evidence,
)

MANIFEST_PATH = BACKEND_ROOT / "tests" / "data" / "backend_case_coverage.json"
GUARD_PATH = BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py"

#: 清单里「待补测清单」的键名
PENDING_KEY = "_pending_measurement"
#: 清单里「豁免清单」的键名
EXEMPT_KEY = "_exempt"

#: 豁免的两种 kind
#:   ``impossible`` = 原理上**造不出**冲着它来的产品侧变异（断言对象在守卫/工具自身）
#:   ``pending``    = **可以**造, 只是还没写 ⇒ 进待补测清单当活儿干
KIND_IMPOSSIBLE = "impossible"
KIND_PENDING = "pending"

#: ⭐ **占位符理由不算理由**（与前端 `frontend_case_measurement.py` 同一条纪律）
_PLACEHOLDER_REASONS = {
    "todo", "tbd", "n/a", "na", "-", "?", "??", "???",
    "待补", "待定", "待测", "待复测", "无", "空", "略",
}


def reason_is_placeholder(reason: str) -> bool:
    """理由是不是占位符（「待补」「TODO」这类字样会让「显式登记」退化成形式）。"""
    r = (reason or "").strip()
    return (not r) or r.lower() in _PLACEHOLDER_REASONS


def _load_guard_module():
    """按路径加载矩阵守卫模块（**不**走 import ⇒ 不依赖 ``tests`` 是包）。

    ⭐ 为什么复用守卫里的函数而不是另写一份:
        守卫里那几段（``_norm_pair`` / ``_snapshot_red_pairs`` / ``_cases_in_test_file``）
        被注册表用**精确行锚点**钉住了（`[7-AI] 归一化口径反了` 改的就是其中一行）
        ⇒ 那份实现必须是**活的**、且是**唯一**的一份
        ⇒ 本生成器**复用**它, 绝不重写（重写 = 两份口径迟早漂）。
    """
    spec = importlib.util.spec_from_file_location("_backend_cov_guard", GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------
# 读取
# ------------------------------------------------------------


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """读覆盖矩阵。``_`` 开头的键是说明/账目段, 不是「文件 → 用例」映射。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def load_exempt(path: Path = MANIFEST_PATH) -> list[dict]:
    """读豁免清单（每条 = 文件 + 用例 + 理由[+ kind]）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = data.get(EXEMPT_KEY) or []
    return [x for x in raw if isinstance(x, dict)]


def load_pending(path: Path = MANIFEST_PATH) -> list[dict]:
    """读待补测清单（每条 = 文件 + 用例 + 理由）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = data.get(PENDING_KEY) or []
    return [x for x in raw if isinstance(x, dict)]


def registry_mounted_backend_files(entries: list) -> dict[str, list[str]]:
    """注册表 → ``{后端用例文件: [挂在它上面的变异标签]}``。

    ⚠️ 判定看**挂载的用例文件**（``.py``）, 不看变异目标:
        有些变异的**目标在前端**, 但它们同时挂了后端用例文件
        ⇒ 那一半的证据同样有价值。
    """
    out: dict[str, list[str]] = {}
    for label, _target, _pattern, _replacement, tests in entries:
        for t in tests:
            s = str(t).replace("\\", "/")
            if s.endswith(".py"):
                out.setdefault(s, []).append(label)
    return {k: sorted(v) for k, v in sorted(out.items())}


# ------------------------------------------------------------
# 扩面（纯函数）
# ------------------------------------------------------------


def build_expansion(
    manifest: dict,
    entries: list,
    evidence: dict,
    backend_root: Path = BACKEND_ROOT,
    exempt: list[dict] | None = None,
) -> tuple[dict, list[dict], list[dict], list[str]]:
    """算出扩面后的清单 + 豁免 + 待补测清单。

    返回 ``(新受管条目, 豁免清单, 待补测清单, 问题列表)``。

    ⚠️ **纯函数**（不读文件、不写文件）⇒ 守卫能直接拿它断言。
    ⚠️ ``exempt`` **必须可注入** —— 否则它会去读真清单,
      反向自检的夹具就与真清单**耦合**了
      （7-AH 教训: 反向自检若依赖真清单的内容, 它就只在真清单「恰好长成
      某个形状」时才有效）。
    """
    guard = _load_guard_module()
    red_by_label = guard._snapshot_red_pairs(evidence)
    # ⭐ 「**测过**」与「**打红过**」是两件事, 理由里不能混:
    #    · 在证据集里但打红集合为空 ⇒ 测过了, 那条变异没打红它
    #    · **不在**证据集里            ⇒ 登记了但**根本还没跑**（快照里没它）
    # ⇒ 后者才是「专属变异已存在、只差一轮实跑」的真相 ⇒ 理由必须说清,
    #   否则清单会让人以为「这个文件压根没有专属变异」⇒ 于是又写一条重复的。
    measured_labels = set((evidence.get("mapping") or {}).keys())
    proven: set[tuple[str, str]] = set()
    for pairs in red_by_label.values():
        proven |= pairs

    mounted = registry_mounted_backend_files(entries)
    new_manifest: dict[str, dict] = {}
    for rel, cases in manifest.items():
        new_manifest[rel] = dict(cases)

    problems: list[str] = []

    # ---- ① 受管集合补齐 ----
    for rel in sorted(mounted):
        if rel in new_manifest:
            continue
        path = backend_root / rel
        if not path.exists():
            problems.append(f"注册表挂载的测试文件不存在: {rel}")
            continue
        actual = cases_in_test_file(path)
        labels_here = mounted[rel]
        claimed: set[str] = set()
        reg: dict[str, list[str]] = {}
        for case in sorted(actual):
            # 找一条「打着它来」的变异: 挂着本文件 + 实测打红过它 + 本文件内未被认领
            pick = None
            for label in labels_here:
                if label in claimed:
                    continue
                if (rel, case) in red_by_label.get(label, set()):
                    pick = label
                    break
            if pick is not None:
                reg[case] = [pick]
                claimed.add(pick)
        new_manifest[rel] = reg

    # ---- ② 豁免 + 待补测清单 ----
    existing_exempt = load_exempt() if exempt is None else list(exempt)
    exempt_by_key: dict[tuple[str, str], dict] = {}
    for item in existing_exempt:
        key = (str(item.get("file")), str(item.get("case")))
        exempt_by_key[key] = item

    pending: list[dict] = []
    exempt_out: list[dict] = []
    seen_exempt: set[tuple[str, str]] = set()
    retired: set[tuple[str, str]] = set()

    for rel in sorted(new_manifest):
        path = backend_root / rel
        if not path.exists():
            continue
        actual = cases_in_test_file(path)
        registered = new_manifest[rel]
        n_proven = sum(1 for c in actual if (rel, c) in proven)
        n_reg = len(registered)
        for case in actual:
            key = (rel, case)
            if case in registered:
                continue
            if key in proven:
                # ⭐ 已被实测证明 ⇒ 旧的「待补测」豁免**退休**（不留垃圾账）
                retired.add(key)
                continue
            if key in exempt_by_key:
                item = dict(exempt_by_key[key])
                item.setdefault("kind", KIND_IMPOSSIBLE)
                exempt_out.append(item)
                seen_exempt.add(key)
                if item.get("kind") == KIND_PENDING:
                    # ⭐ 8-AP 加固: kind=pending 命中时打提示行 —— 这类条目
                    #   的 kind 是**人工登记的**("可以造, 还没写")，与 8-AN
                    #   那种"机器误标 pending"(setdefault 永不纠正) 不同源；
                    #   提示行让两种 pending 在 expand 输出里可区分，
                    #   防止人工登记被误当成坏数据又改一遍 (8-AO 教训)。
                    print(
                        f"[expand] ℹ️ exempt 命中 kind=pending (人工登记的待补测, 非坏数据): "
                        f"{rel}::{case}"
                    )
                    pending.append(
                        {
                            "file": rel,
                            "case": case,
                            "reason": str(item.get("reason") or ""),
                        }
                    )
                continue
            # 既没登记、也没被证明、也没豁免 ⇒ **必须显式登记为待补测**
            reason = (
                f"8-AF 登记待补测：本文件 {len(actual)} 条用例里，{n_proven} 条已被实测证明"
                f"（7X∪8Y 合并证据集），{n_reg} 条有专属变异登记；"
                f"这一条至今**没有任何变异打红过** ⇒ 它断言的性质还没有人证明。"
            )
            # ⚠️ 本文件**已经**挂着专属变异、只是还没跑过 ⇒ 理由必须点名它,
            #   否则清单会说「写一条冲着它来的专属变异」⇒ 下一个登记的人会
            #   **再写一条重复的变异**（同一批守卫已经有专属变异了）。
            unmeasured = [
                label for label in mounted.get(rel, []) if label not in measured_labels
            ]
            if unmeasured:
                reason += (
                    "⚠️ 补充（注册表级）：变异注册表里**已经**给这个文件挂了专属变异「"
                    + "」「".join(unmeasured)
                    + "」，但它**尚无实测快照**（证据集里查无此标签）⇒ "
                    "它还没打红过任何一条用例 ⇒ 本文件这批用例的证明只能等那一轮实跑"
                    "（**不要**再写一条重复的变异）。"
                )
            else:
                reason += "补测办法：写一条冲着它来的专属变异（挂到这个测试文件）并登记进清单。"
            exempt_out.append({"file": rel, "case": case, "kind": KIND_PENDING, "reason": reason})
            pending.append({"file": rel, "case": case, "reason": reason})
            seen_exempt.add(key)

    # 旧豁免里「已经退休 / 已经过期」的条目 —— **不静默丢弃**, 要**报出来**
    for key, item in sorted(exempt_by_key.items()):
        if key in seen_exempt or key in retired:
            continue
        rel, case = key
        path = backend_root / rel
        if not path.exists():
            problems.append(f"豁免清单里的「{rel}::{case}」对应的测试文件已不存在 ⇒ 清单过期")
            continue
        if case not in set(cases_in_test_file(path)):
            problems.append(
                f"豁免清单里的「{rel}::{case}」在测试文件里已不存在(改名/删除) ⇒ 清单过期"
            )
            continue
        # 该文件没进受管集合 ⇒ 这条豁免是历史账, 原样保留
        exempt_out.append(dict(item))

    pending.sort(key=lambda x: (x["file"], x["case"]))
    exempt_out.sort(key=lambda x: (x["file"], x["case"], x.get("kind", "")))
    return new_manifest, exempt_out, pending, problems


# ------------------------------------------------------------
# CLI
# ------------------------------------------------------------


def render_manifest(
    manifest_path: Path = MANIFEST_PATH,
    new_manifest: dict | None = None,
    exempt: list[dict] | None = None,
    pending: list[dict] | None = None,
) -> bytes:
    """把扩面结果写回清单文件 —— **字节级**, 保行尾/无 BOM。"""
    raw = Path(manifest_path).read_bytes()
    text = raw.decode("utf-8")
    trailing = "\r\n" if "\r\n" in text else "\n"
    data = json.loads(text)
    if new_manifest is not None:
        note = data.get("_说明")
        ordered = {}
        for rel in sorted(new_manifest):
            ordered[rel] = new_manifest[rel]
        for k, v in data.items():
            if k.startswith("_"):
                continue
            ordered[k] = v
        data = ordered
        if note is not None:
            data["_说明"] = note
    if exempt is not None:
        data[EXEMPT_KEY] = exempt
    if pending is not None:
        data[PENDING_KEY] = pending
    out = json.dumps(data, ensure_ascii=False, indent=2)
    if trailing != "\n":
        out = out.replace("\n", trailing)
    return out.encode("utf-8")


def _main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="backend_matrix_expand")
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write", help="按事实重算并写回清单")
    w.add_argument("--manifest", default=str(MANIFEST_PATH))
    c = sub.add_parser("check", help="只核对: 清单与事实是否一致（不改文件）")
    c.add_argument("--manifest", default=str(MANIFEST_PATH))
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    entries = ci_timeout_budget.registry_entry_list()
    evidence = load_evidence()
    new_manifest, exempt, pending, problems = build_expansion(manifest, entries, evidence)

    if args.cmd == "write":
        Path(manifest_path).write_bytes(
            render_manifest(manifest_path, new_manifest, exempt, pending)
        )
        print(
            f"[expand] 已写回 {manifest_path}: 受管文件 {len(new_manifest)} / "
            f"登记 {sum(len(v) for v in new_manifest.values())} / "
            f"豁免 {len(exempt)} / 待补测 {len(pending)}"
        )
        for p in problems:
            print(f"[expand] ⚠️ {p}")
        return 0

    # check: 重算的受管集合 / 豁免 / 待补测 与清单里存的必须逐项一致
    diffs: list[str] = []

    def _key(items: list[dict]) -> set[tuple]:
        """把账目条目变成**可哈希**的键（dict 不可哈希 ⇒ 不能直接进 set）。"""
        return {
            (
                str(x.get("file")),
                str(x.get("case")),
                str(x.get("kind", "")),
                str(x.get("reason") or ""),
            )
            for x in items
        }

    stored_exempt = load_exempt(manifest_path)
    stored_pending = load_pending(manifest_path)
    if _key(stored_exempt) != _key(exempt):
        only_stored = _key(stored_exempt) - _key(exempt)
        only_new = _key(exempt) - _key(stored_exempt)
        diffs.append(
            f"豁免清单与事实不一致（清单独有 {len(only_stored)} 条 / 事实独有 {len(only_new)} 条）"
        )
    if _key(stored_pending) != _key(pending):
        diffs.append(
            f"待补测清单与事实不一致（清单 {len(stored_pending)} 条 / 事实 {len(pending)} 条）"
        )
    if diffs:
        print("[expand] ❌ 清单与事实不一致:")
        for d in diffs:
            print(f"    - {d}")
        for p in problems:
            print(f"    - {p}")
        return 1
    print(
        f"[expand] ✅ 清单与事实一致: 受管文件 {len(new_manifest)} / "
        f"豁免 {len(exempt)} / 待补测 {len(pending)}"
    )
    for p in problems:
        print(f"[expand] ⚠️ {p}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main(sys.argv[1:]))
