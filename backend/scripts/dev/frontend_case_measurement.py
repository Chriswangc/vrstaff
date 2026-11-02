"""
=============================================================
前端覆盖矩阵的**实测背书**层（2026-11-02, 批次 8-AE）
=============================================================

⭐ 为什么要有这一层:
  前端那份用例级覆盖矩阵（`frontend_case_coverage.json`）管的是
  「**声明**是否自洽」—— 用例登记的变异存不存在、挂没挂这个文件、
  是不是一对一。它**查不了**「声明是否**为真**」:
  清单上写着「这条变异冲着这条用例来」, 但**没有任何证据**表明它真的能打红。

  ⇒ 批次 8-AD 查出来的缺口: 37 个受管文件 / 360 条用例里,
    **156 条(43%)** 的声明**从未被任何一次实测碰过** ⇒ 它们的性质
    在「清单」上是有人认领的, 在**现实**里是没人证明的。

  ⇒ 本模块给前端矩阵补上**实测背书**, 与后端那条守卫的 R5/R6 同源:
    · 前端那份只能查「声明是否自洽」, 查不了「声明是否为真」
    · 后端这边有**实测制品** ⇒ 声明可以被**核对**, 不只是被检查格式

=============================================================
两档判定（8-AE 的核心口径）
=============================================================
  对每条声明 (文件 rel, 用例 case, 变异 label):

  Tier 1  **已背书**（backed）
      该变异的实测记录**对本文件仍然有效**, 且确实打红了这条用例。
      ⇒ 声明为真, 无需登记。

  Tier 2  **未背书**（unmeasured / uncovered / stale）
      声明目前**无法用实测核对**。必须被**显式登记**进清单的
      `_pending_measurement` 段（带理由）⇒ 否则本守卫立刻红。
      ⇒ 三个子类, 理由各不相同, 不可混为一谈:
        · unmeasured —— 这条变异**根本没有任何实测记录**
        · uncovered —— 有实测记录, 但**没覆盖本文件**（例如它只挂在别的文件上）
        · stale     —— 实测记录**对本文件已过期**（用例被改名/迁移 ⇒ 旧证据失效）

  ⭐⭐ **「过期」必须与「谎报」分开**（8-AE 实测踩出来的关键区分）:
      8-AD 的 25 条新变异里, 有 3 条声明在实测快照里「查不到对应的打红记录」。
      逐条查下去才发现: **没有一条是谎报** —— 全部是
      「用例**改名**了」/「用例**搬到别的文件**了」⇒ 实测记录没错, 是**声明指向的用例变了**。
      ⇒ 若把 stale 当成 contradicted, 守卫会对**三条诚实的声明**报红
        ⇒ 守卫一旦「对诚实的东西报错」, 就会被调低权重, 最后谁都不看它。
      ⇒ 因此 stale **不判红**, 而是进 Tier 2 等复测。

=============================================================
⚠️ 规则只写这一处
=============================================================
  守卫（`backend/tests/test_frontend_case_mutation_coverage_guard.py`）
  与清单生成器（`python -m scripts.dev.frontend_case_measurement write-pending`）
  **共用本模块的函数** ⇒ 判据与生成器**不可能各说各话**。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = REPO_ROOT / "frontend"
MANIFEST_PATH = BACKEND_ROOT / "tests" / "data" / "frontend_case_coverage.json"
ARTIFACT_DIR = REPO_ROOT / "deliverables" / "engineering-assurance"

#: 实测来源（**按新旧排列**; 同一标签出现在多处 ⇒ 打红集合取**并集**）。
#: ⭐ 取并集而不是「后者覆盖前者」: 同一批变异被不同轮次实测过时,
#:   每一轮都是「它确实打红过这些用例」的证据 ⇒ 并集才是诚实的读法。
SOURCES: tuple[tuple[str, str], ...] = (
    ("7X", "7X-mutation-case-map.snapshot.json"),
    ("8X", "8X-frontend-mutation-case-map.snapshot.json"),
    ("8E", "8E-frontend-mutation-measurements.json"),
)

#: `it('xxx', ...)` / `test("xxx", ...)` 的第一个参数 —— **用例名**。
#: ⚠️ 只认**字面量**第一个参数: 用例名必须能从源码里**机械地**读出来。
_CASE_RE = re.compile(r"""\b(?:it|test)\(\s*(['"])(.+?)\1""")

# ---- 声明状态 ----
BACKED = "backed"
CONTRADICTED = "contradicted"
UNMEASURED = "unmeasured"
UNCOVERED = "uncovered"
STALE = "stale"

#: 清单里 `_pending_measurement` 段的键名
PENDING_KEY = "_pending_measurement"

#: ⭐ **占位符理由不算理由** —— 「待补」「TODO」这类字样会让「显式登记」退化成形式。
#:   （与批次 8-AD「占位符清零」同一条纪律: 账目里不许出现没填的格子。）
_PLACEHOLDER_REASONS = {
    "todo", "tbd", "n/a", "na", "-", "?", "??", "???",
    "待补", "待定", "待测", "待复测", "无", "空", "略",
}


# ------------------------------------------------------------
# 基础读取
# ------------------------------------------------------------


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """读覆盖矩阵。`_` 开头的键是说明/账目段, 不是「文件 → 用例」映射。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def load_pending(path: Path = MANIFEST_PATH) -> list[dict]:
    """读「待补测清单」（每条 = 文件 + 用例 + 变异 + 理由）。"""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get(PENDING_KEY) or []
    return [x for x in raw if isinstance(x, dict)]


def cases_in_test_file(path: Path) -> list[str]:
    """从测试文件里读出全部用例名（保持源码顺序, 去重）。"""
    text = path.read_text(encoding="utf-8")
    seen: list[str] = []
    for m in _CASE_RE.finditer(text):
        if m.group(2) not in seen:
            seen.append(m.group(2))
    return seen


def live_cases(frontend_root: Path, rel: str) -> set[str]:
    """某个受管测试文件**当前真实存在**的用例名集合。"""
    p = frontend_root / rel
    if not p.exists():
        return set()
    return set(cases_in_test_file(p))


def _file_of(full_name: str) -> str:
    """vitest 全名 `tests/x.test.tsx > suite > case` ⇒ 文件段。"""
    return full_name.split(" > ", 1)[0].replace("\\", "/")


def resolve_case(full_name: str, live: set[str]) -> str | None:
    """vitest 全名 ⇒ 它名；在 `live` 里找**最长后缀**匹配。

    ⭐ 为什么必须「最长后缀」而不是「按 ` > ` 切最后一段」:
        **用例名本身可能含 ` > `** ⇒ 切最后一段会切出碎片
        ⇒ 碎片在 `live` 里找不到 ⇒ 被误判成「用例已消失」
        ⇒ 证据被误判成过期 ⇒ 守卫对一条**真实存在**的用例报「需复测」。
        ⇒ 用「最长后缀」匹配, 碎片自然落选。

    ⚠️ 匹配不到 ⇒ 返回 None ⇒ 含义是「这条实测记录指向的用例**已不在**当前文件里」
      （改名 / 迁移 / 删除）⇒ 实测证据对**这个文件**已过期。
    """
    best: str | None = None
    for c in live:
        if full_name == c or full_name.endswith(" > " + c):
            if best is None or len(c) > len(best):
                best = c
    return best


# ------------------------------------------------------------
# 实测记录合并
# ------------------------------------------------------------


def _merge_into(store: dict, label: str, cases: list[str], verdict: str, source: str) -> None:
    if not label:
        return
    rec = store.setdefault(label, {"cases": set(), "verdicts": set(), "sources": set()})
    rec["cases"].update(c for c in cases if c)
    rec["verdicts"].add(verdict)
    rec["sources"].add(source)


def load_measurements(artifact_dir: Path = ARTIFACT_DIR) -> dict:
    """合并三份实测来源 → `{label: {cases, verdicts, sources}}`。

    ⭐ `cases` 存的是 vitest **全名**（`tests/x.test.tsx > suite > case`），
      不是末段 —— 理由见 `resolve_case` 的注释。

    ⭐⭐⭐ **同一标签在多个来源里都被测过时，按（标签, 文件）取**最新**那个来源**
      —— **不是取并集**（8-AE 实测踩出来的坑）:
        「办公室页面守卫（点击工位不再打开抽屉）」在 7X（7-AI 期）与 8E（本批）都被测过。
        7X 那轮打红的是**旧用例名**（「打开该员工的抽屉」）⇒ 本批用例**改名**成了
        「请求打开该员工的抽屉」⇒ 两个名字都在并集里 ⇒ 旧名字在当前文件里**不存在**
        ⇒ 「这条实测记录里有指向已消失用例的名字」⇒ 被判成**过期**
        ⇒ **一条明明刚测过的声明被误判成需复测**。
      ⇒ 取并集会把「不同轮次的快照」混成一份 ⇒ 而快照必须是「**某一轮**对当前状态的描述」
        ⇒ 所以按（标签, 文件）取**最新一轮**的集合, 而不是把所有轮次堆在一起。
    """
    # 先按来源分层收集: {来源序号: {标签: {文件: set(全名)}}}
    layered: list[dict] = []
    verdicts: dict[str, set[str]] = {}
    sources_seen: dict[str, set[str]] = {}
    for source, filename in SOURCES:
        path = artifact_dir / filename
        if not path.exists():
            continue
        layer: dict[str, dict[str, set]] = {}
        data = json.loads(path.read_text(encoding="utf-8"))

        def put(label: str, cases: list, verdict: str, _src: str = source, _layer=layer) -> None:
            if not label:
                return
            verdicts.setdefault(label, set()).add(verdict)
            sources_seen.setdefault(label, set()).add(_src)
            by_file = _layer.setdefault(label, {})
            for full in cases:
                by_file.setdefault(_file_of(full), set()).add(full)

        if source == "7X":
            for label, v in (data.get("mapping") or {}).items():
                tests = [str(t) for t in (v.get("tests") or [])]
                if not any(t.endswith((".test.ts", ".test.tsx")) for t in tests):
                    continue  # 后端条目, 与前端矩阵无关
                cases = [c for c in (v.get("cases") or []) if " > " in str(c)]
                put(label, cases, "red" if cases else "green")
        elif source == "8X":
            for key in ("_existing_measurements", "_new_measurements"):
                for rec in data.get(key) or []:
                    if key == "_new_measurements" and not rec.get("cases"):
                        # ⭐ 8-AD 沉淀的 `_new_measurements` 是**摘要形态**（只有判定 + 轮次,
                        #   没有「打红了哪几条用例」）⇒ 它**不是**实测背书 ⇒ 不参与合并。
                        #   （逐条集合以 8E 制品为准; 8-AD 的制品缺这一段, 是 8-AE 修的缺口。）
                        continue
                    cases = [c for c in (rec.get("cases") or []) if " > " in str(c)]
                    verdict = str(rec.get("verdict") or rec.get("final_verdict") or "?")
                    put(rec.get("label"), cases, verdict)
        else:  # 8E
            for rec in data.get("measurements") or []:
                for _tf, pf in (rec.get("per_file") or {}).items():
                    cases = [c for c in (pf.get("cases") or []) if " > " in str(c)]
                    put(rec.get("label"), cases, str(pf.get("verdict") or "?"))
        layered.append(layer)

    # ⭐ 按（标签, 文件）取**最新**来源（SOURCES 越靠后越新）
    store: dict = {}
    for layer in reversed(layered):  # 新的先占位
        for label, by_file in layer.items():
            rec = store.setdefault(label, {"cases": set(), "verdicts": set(), "sources": set()})
            for file, names in by_file.items():
                if any(_file_of(n) == file for n in rec["cases"]):
                    continue  # 已有更新来源的版本 ⇒ 不覆盖
                rec["cases"].update(n for n in names if _file_of(n) == file)
    for label, vs in verdicts.items():
        rec = store.setdefault(label, {"cases": set(), "verdicts": set(), "sources": set()})
        rec["verdicts"] |= vs
    for label, ss in sources_seen.items():
        rec = store.setdefault(label, {"cases": set(), "verdicts": set(), "sources": set()})
        rec["sources"] |= ss
    return store


# ------------------------------------------------------------
# 声明判定
# ------------------------------------------------------------


def classify_claim(
    label: str,
    case: str,
    rel: str,
    measurements: dict,
    live: set[str],
) -> str:
    """一条声明 (rel, case, label) 的状态。

    返回 `BACKED` / `CONTRADICTED` / `UNMEASURED` / `UNCOVERED` / `STALE`。
    """
    rec = measurements.get(label)
    if not rec:
        return UNMEASURED
    mine = [n for n in rec["cases"] if _file_of(n) == rel]
    if not mine:
        return UNCOVERED
    resolved = [resolve_case(n, live) for n in mine]
    if any(r is None for r in resolved):
        # ⭐ 实测指向的用例**已不在**当前文件里 ⇒ 证据对本文件**过期**
        return STALE
    return BACKED if case in resolved else CONTRADICTED


def build_pending(
    manifest: dict,
    frontend_root: Path,
    measurements: dict,
) -> list[dict]:
    """由事实生成「待补测清单」（**纯函数**）。

    ⭐ 清单是**派生**的, 不是手写的:
      手工维护的清单会漂 ⇒ 漂了以后「没人证明」又被藏起来。
      ⇒ 由脚本从「实测记录 + 当前测试文件」重新算出来, 守卫再核对两者一致。
    """
    out: list[dict] = []
    for rel, cases in sorted(manifest.items()):
        live = live_cases(frontend_root, rel)
        for case, label in sorted(cases.items()):
            state = classify_claim(label, case, rel, measurements, live)
            if state == BACKED:
                continue
            if state == CONTRADICTED:
                # 声明与实测**直接冲突** ⇒ 这不是「待补测」, 是「声明错了」
                # ⇒ 不进清单（进了就是拿账目掩盖谎报）⇒ 由守卫硬红。
                continue
            out.append(
                {
                    "file": rel,
                    "case": case,
                    "label": label,
                    "state": state,
                    "reason": _reason_for(state, label),
                }
            )
    return out


def _reason_for(state: str, label: str) -> str:
    """状态 ⇒ 人能读懂的理由（**按状态分派**, 不写成一句套话）。"""
    if state == UNMEASURED:
        return (
            f"声明的变异「{label}」不在任何实测快照里"
            " ⇒ 该用例断言的性质目前**无人证明** ⇒ 需补测"
        )
    if state == UNCOVERED:
        return (
            "该变异的实测记录**未覆盖本文件**（只测过别的测试文件）"
            " ⇒ 本文件的声明未经实测核对 ⇒ 需复测"
        )
    if state == STALE:
        return (
            "实测快照里该变异的打红集合在本文件**已失效**（用例改名/迁移）"
            " ⇒ 旧证据不能用来判定本声明 ⇒ 需复测"
        )
    return f"未归类状态: {state}"


# ------------------------------------------------------------
# 守卫判据
# ------------------------------------------------------------


def _reason_is_placeholder(reason: str) -> bool:
    r = (reason or "").strip()
    return (not r) or r.lower() in _PLACEHOLDER_REASONS


def measurement_problems(
    manifest: dict,
    frontend_root: Path,
    measurements: dict,
    pending: list[dict],
) -> list[str]:
    """实测背书层的健康检查 —— **纯函数**（反向自检直接调用它）。

    判据:
      R6'-a  **已背书必须为真**: 状态为 `contradicted` ⇒ 声明与实测直接冲突 ⇒ 红。
      R6'-b  **未背书必须显式登记**: 状态为 unmeasured/uncovered/stale 的声明,
             必须出现在 `_pending_measurement` 里 ⇒ 否则红。
      R6'-c  **登记必须诚实**:
             · 理由不能是占位符（「待补」「TODO」不算理由）
             · 登记的 (文件, 用例) 必须真的在矩阵里（不许有孤儿登记）
             · 登记的变异名必须与矩阵里的声明一致
             · 已经**被实测证明**（backed）的用例不许还留在待补测清单里
               （否则清单会变成垃圾桶, 缺口重新被藏起来）
    """
    problems: list[str] = []
    pending_by_key: dict[tuple[str, str], list[dict]] = {}
    for item in pending:
        pending_by_key.setdefault((item.get("file"), item.get("case")), []).append(item)

    claimed_keys: set[tuple[str, str]] = set()
    for rel, cases in sorted(manifest.items()):
        live = live_cases(frontend_root, rel)
        for case, label in sorted(cases.items()):
            claimed_keys.add((rel, case))
            state = classify_claim(label, case, rel, measurements, live)
            if state == BACKED:
                # 已经证明过 ⇒ 不许留在待补测清单里
                for _item in pending_by_key.get((rel, case), []):
                    problems.append(
                        f"{rel}: 用例「{case}」已被实测证明, 却仍登记在待补测清单里"
                        " ⇒ 清单过期 ⇒ 缺口被重新藏起来"
                    )
                continue
            if state == CONTRADICTED:
                problems.append(
                    f"{rel}: 用例「{case}」登记的变异「{label}」"
                    " 实测打红的是**别的**用例 ⇒ 登记与实测不符"
                )
                continue
            # 未背书 ⇒ 必须被显式登记
            items = pending_by_key.get((rel, case))
            if not items:
                problems.append(
                    f"{rel}: 用例「{case}」既没有被实测证明过, 也没登记进待补测清单"
                    f" ⇒ 它断言的性质没人证明（状态 {state}）"
                )
                continue
            for item in items:
                if item.get("label") != label:
                    problems.append(
                        f"{rel}: 用例「{case}」在待补测清单里登记的变异是"
                        f"「{item.get('label')}」, 矩阵里声明的是「{label}」⇒ 对不上"
                    )

    # 孤儿登记: 清单里的 (文件, 用例) 不在矩阵里
    for (rel, case), _items in sorted(pending_by_key.items()):
        if (rel, case) not in claimed_keys:
            problems.append(
                f"{rel}: 待补测清单里登记了矩阵中不存在的用例「{case}」⇒ 孤儿登记"
            )

    # ⭐ 占位符理由 —— **每条登记只查一次**（同一规则不许有两个消费点）
    for (rel, case), items in sorted(pending_by_key.items()):
        for item in items:
            if _reason_is_placeholder(str(item.get("reason") or "")):
                problems.append(
                    f"{rel}: 待补测清单里用例「{case}」的理由是占位符"
                    f"（{item.get('reason')!r}）⇒ 显式登记必须有真理由"
                )
    return problems


# ------------------------------------------------------------
# CLI: 由事实重新生成「待补测清单」
# ------------------------------------------------------------


def render_manifest(manifest_path: Path = MANIFEST_PATH) -> bytes:
    """把重新算出来的待补测清单写回清单文件 —— **字节级**, 保行尾/无 BOM。"""
    raw = manifest_path.read_bytes()
    text = raw.decode("utf-8")
    trailing = "\r\n" if "\r\n" in text else "\n"
    data = json.loads(text)
    manifest = {k: v for k, v in data.items() if not k.startswith("_")}
    measurements = load_measurements()
    pending = build_pending(manifest, FRONTEND_ROOT, measurements)
    data[PENDING_KEY] = pending
    out = json.dumps(data, ensure_ascii=False, indent=2) + trailing
    return out.encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "write-pending"
    if cmd == "write-pending":
        blob = render_manifest()
        MANIFEST_PATH.write_bytes(blob)
        data = json.loads(blob.decode("utf-8"))
        print(f"已写入 {MANIFEST_PATH}: 待补测登记 {len(data.get(PENDING_KEY) or [])} 条")
        return 0
    if cmd == "check":
        current = MANIFEST_PATH.read_bytes()
        if current == render_manifest():
            print("✅ 待补测清单与事实一致")
            return 0
        print("❌ 待补测清单与事实不一致 ⇒ 跑 write-pending 重新生成")
        return 1
    print(f"未知命令: {cmd}（可用: write-pending / check）")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
