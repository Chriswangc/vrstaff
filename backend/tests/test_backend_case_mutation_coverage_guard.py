"""
=============================================================
守卫: 后端守卫的**用例级**覆盖矩阵（2026-10-25, 批次 7-AI）
=============================================================

⭐ 为什么要有这条守卫（与前端那份同源, 但语义**不同**）:
  前端那份（`test_frontend_case_mutation_coverage_guard.py`）管的是
  「每条 `it()` 有一条**冲着它来**的变异」—— 一条用例 ↔ 一条专属变异, **一对一**。

  后端这边不一样: 后端守卫的用例**天然共享**产品分支
  （一条变异常常顺带打红同文件的好几条用例）⇒ 强行「一对一」会把
  **诚实的连带**判成冲突。

  ⇒ 本守卫管的是**更有价值、也更难糊弄**的那件事:
    「这条用例断言的性质, 到底**有没有人证明过**」

=============================================================
判据（六条 + 一组反向自检）
=============================================================
  R1 矩阵里的用例必须**真实存在**于对应测试文件
     （用例被删/改名 ⇒ 清单过期 ⇒ 红; 过期清单会把「没人证明」伪装成「已覆盖」）
  R2 矩阵里登记的每个**标签**必须真实存在于变异注册表
     （注册表改名 ⇒ 红 —— 否则清单指向一个不存在的东西）
  R3 那条变异必须**挂着**这个测试文件
     （否则它不是「冲着这条用例来」的）
  R4 同一个文件内, 一条变异不能被两条用例认领
     （「冲着它来」= 一对一; 跨文件共享允许 —— 同一条变异在两个文件里
       各自证明了一件事, 那是诚实的）
  R5 **完整性**: 每个受管文件里的**每一条**用例, 必须满足三选一:
       ① 矩阵里有专属变异
       ② 在 `_exempt` 里带理由（明确承认「没人证明过」+ 为什么造不出来）
       ③ 被**实测**证明过（快照里某条变异的打红集合含它）
     ⇒ ⇒ **新增一条没人证明过的用例 ⇒ 本守卫立刻红**
  R6 **实测背书**: 矩阵里的每一条 (用例, 变异) 必须在**实测快照**里成立
     （该变异的实测打红集合确实含那条用例）⇒ 谎报/过期一律红
     ⚠️ 这一条是本守卫与前端那份**最大的不同**:
       前端那份只能查「声明是否自洽」, 查不了「声明是否**为真**」;
       后端这边有**实测制品**（`7X-mutation-case-map.snapshot.json`）⇒
       声明可以被**核对**, 不只是被检查格式。
     ⭐⭐ 批次 8-AF: 证据变成**两份**（7X = 7-AI 期, 8Y = 8 期）⇒
       本守卫读**合并视图**（`load_evidence()`）, 合并口径写在
       `scripts/dev/backend_case_evidence.py` —— **规则只写一处**,
       7X 那份快照**原封不动**（历史证据不被改写）。

  R2' 反向自检: 判据本身必须**能报出问题** ——
       造坏清单(用例不存在 / 标签不存在 / 挂错文件 / 一条变异被两条用例认领 /
       删掉一条登记 / 声明与实测不符 / 快照缺失) ⇒ 必须报出问题; 造好清单 ⇒ 不报。
       ⭐⭐ 反向自检用**自带夹具**, 不用真清单（批次 7-AH 教训:
         「夹具的绿灯可能只是**恰好**没踩到跨文件耦合」⇒ 反向自检若依赖真清单的
         内容, 它就只在真清单「恰好长成某个形状」时才有效）。

=============================================================
⚠️ 这些用例必须能**变红**才算有效守卫
=============================================================
  · 注册表里那条变异的**名字**被改 ⇒ 清单里的名字取不到 ⇒ R2 红
  · 判据被改成「永远返回空列表」 ⇒ R2' 全红
  · 快照被换成一份**不含**那些打红记录的 ⇒ R6 红
=============================================================
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.dev import ci_timeout_budget  # noqa: E402
from scripts.dev.backend_case_evidence import (
    SNAPSHOT_PATHS as EVIDENCE_SNAPSHOT_PATHS,  # noqa: E402
)
from scripts.dev.backend_case_evidence import load_evidence  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
MANIFEST_PATH = Path(__file__).resolve().parent / "data" / "backend_case_coverage.json"
SNAPSHOT_PATH = (
    REPO_ROOT / "deliverables" / "engineering-assurance" / "7X-mutation-case-map.snapshot.json"
)

#: ⭐⭐ 批次 8-AF: 证据是**分期**产生的 ⇒ 本守卫读**合并视图**（7X + 8Y），
#:    合并口径写在 `scripts/dev/backend_case_evidence.py`（**规则只写一处**）。
#:
#: ⚠️⚠️ **7X 那份文件原封不动** —— 历史证据不被改写;
#:    新证据进新文件, 合并发生在**装载层**（`load_evidence`）。
#:    ⇒ `SNAPSHOT_PATH` 仍然保留（它被 R6 的 fail-closed 文案引用着），
#:      但**不再单独**作为证据来源。
SNAPSHOT_PATHS = EVIDENCE_SNAPSHOT_PATHS

_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)")
_CLASS_RE = re.compile(r"^class\s+(\w+)")


def _cases_in_test_file(path: Path) -> list[str]:
    """读出测试文件里的全部用例键（`Class::func` / `func`）—— **机械抽取**。

    ⭐ 归属规则（2026-10-25 复核 7-AF 的量测脚本时修正过）:
        **模块级 `def` / 任何顶格语句都清空类上下文**; 只有**缩进**的
        方法才继承它。
        ⚠️ 漏掉「模块级 def 也要清空」这一条 ⇒ 辅助类（如 `_ExplodingLLM`）
          的类名会**漏到**它后面那些模块级用例上 ⇒ 键错了 ⇒ 匹配不上快照
          ⇒ 缺口被高估（实测 379 → 375）。
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    out: list[str] = []
    cls = ""
    for line in text.splitlines():
        m_cls = _CLASS_RE.match(line)
        if m_cls:
            cls = m_cls.group(1)
            continue
        if re.match(r"^(?:async\s+)?def\s+", line):
            cls = ""
        elif re.match(r"^\S", line):
            cls = ""
        m_def = _DEF_RE.match(line)
        if m_def:
            func = m_def.group(1)
            out.append(f"{cls}::{func}" if cls else func)
    return out


def _load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """读覆盖矩阵。`_` 开头的键是说明/豁免, 不是「文件 → 用例」映射。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _load_exempt(path: Path = MANIFEST_PATH) -> list[dict]:
    """读豁免清单（每条 = 文件 + 用例 + 理由）。"""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get("_exempt") or []
    return [x for x in raw if isinstance(x, dict)]


def _registry_by_label(entries: list) -> dict:
    """变异名 → [(目标文件, 挂的用例文件列表), ...]（注册表**允许同名** ⇒ 用 list）。"""
    out: dict[str, list] = {}
    for label, target, _pattern, _replacement, tests in entries:
        out.setdefault(label, []).append((target, list(tests)))
    return out


def _norm_pair(nodeid: str) -> tuple[str, str]:
    """实测 nodeid → `(文件相对路径, 用例键)`。

    nodeid 形态: `backend/tests/x.py::TestC::test_a[param]`
    ⇒ 去掉 `backend/` 前缀、去掉参数化 id 的 `[...]`。
    ⚠️ **必须带文件**: 只留用例键会让「A 文件的用例」被「B 文件的变异」证明
      ⇒ 覆盖度虚高（7-AF 那次「点名覆盖」的教训）。
    ⭐⭐ **必须先砍参数段再切 `::`**（2026-10-25 被 worker w3 实测揪出）:
        参数化 id **本身可能含 `::`**（实测 `f"{path}::{owner}.{attr}"`）
        ⇒ 先按 `::` 切会把参数段切两截 ⇒ 归一化出对不上的键
        ⇒ 明明红了却对不上 ⇒ R6 会误报「登记与实测不符」。
        ⇒ 正确顺序: **先** `split("[", 1)` 砍掉整个参数段, **再**按 `::` 切。
    """
    nodeid = nodeid.replace("\\", "/")
    if nodeid.startswith("backend/"):
        nodeid = nodeid[len("backend/") :]
    head = nodeid.split("[", 1)[0]  # ⭐ 先砍参数段
    parts = head.split("::")
    file_rel = parts[0]
    rest = parts[1:]
    out = []
    for p in rest:
        if "[" in p:
            p = p[: p.index("[")]
        out.append(p)
    return file_rel, "::".join(out)


def _snapshot_red_pairs(snapshot: dict) -> dict[str, set[tuple[str, str]]]:
    """实测快照 → {标签: {它实测打红的 (文件, 用例键)}}。"""
    out: dict[str, set[tuple[str, str]]] = {}
    for label, v in (snapshot.get("mapping") or {}).items():
        out[label] = {_norm_pair(c) for c in (v.get("cases") or [])}
    return out


def _as_labels(value) -> list[str]:
    """矩阵里的值 ⇒ 标签**列表**。

    ⭐ 为什么要有这个归一化（2026-10-25 worker w3 实测揪出）:
      worker 按任务书交了**字符串**（前端那份矩阵的形态）⇒ 而守卫按**列表**遍历
      ⇒ 直接遍历字符串会**按字符拆开** ⇒ R2/R6 误报。
      ⇒ 两边都归一化成列表 ⇒ 形态差异不该变成「红」。
    """
    if isinstance(value, str):
        return [value]
    return list(value or [])


def _coverage_problems(
    manifest: dict,
    entries: list,
    snapshot: dict | None,
    exempt: list[dict] | None = None,
) -> list[str]:
    """覆盖矩阵健康检查 —— **纯函数**（反向自检直接调用它）。"""
    problems: list[str] = []
    by_label = _registry_by_label(entries)
    exempt = exempt or []
    exempt_keys = {(e.get("file"), e.get("case")) for e in exempt}

    # ---- R1: 矩阵里的用例必须真实存在 ----
    for rel, cases in sorted(manifest.items()):
        fpath = BACKEND_ROOT / rel
        if not fpath.exists():
            problems.append(f"矩阵里的测试文件不存在: {rel}")
            continue
        actual = _cases_in_test_file(fpath)
        for case in cases:
            if case not in actual:
                problems.append(
                    f"{rel}: 矩阵里的用例「{case}」在测试文件里已不存在(清单过期)"
                )

    # ---- R2/R3: 标签必须存在, 且挂着这个测试文件 ----
    for rel, cases in sorted(manifest.items()):
        for case, labels in sorted(cases.items()):
            labels = _as_labels(labels)
            for label in labels:
                hits = by_label.get(label)
                if not hits:
                    problems.append(
                        f"{rel}: 用例「{case}」登记的变异「{label}」在注册表里不存在"
                    )
                    continue
                if not any(rel in [str(x) for x in tests] for _t, tests in hits):
                    problems.append(
                        f"{rel}: 用例「{case}」登记的变异「{label}」没有挂到这个测试文件"
                        " ⇒ 它不是「冲着这条用例来」的"
                    )

    # ---- R4: 同一个文件内, 一条变异不能被两条用例认领 ----
    owners: dict[tuple[str, str], list[str]] = {}
    for rel, cases in manifest.items():
        for case, labels in cases.items():
            labels = _as_labels(labels)
            for label in labels:
                owners.setdefault((rel, label), []).append(f"{rel}::{case}")
    for (rel, label), who in sorted(owners.items()):
        if len(who) > 1:
            problems.append(
                f"{rel}: 变异「{label}」被 {len(who)} 条用例认领"
                " ⇒「冲着它来」必须一对一(同一个文件内)"
            )

    # ---- R5: 完整性 —— 每条用例要么有专属变异, 要么被豁免, 要么已被实测证明 ----
    red_by_label = _snapshot_red_pairs(snapshot) if snapshot else {}
    proven: set[tuple[str, str]] = set()
    for pairs in red_by_label.values():
        proven |= pairs
    for rel, cases in sorted(manifest.items()):
        fpath = BACKEND_ROOT / rel
        if not fpath.exists():
            continue
        actual = _cases_in_test_file(fpath)
        claimed = set(cases)
        for case in actual:
            if case in claimed:
                continue
            if (rel, case) in exempt_keys:
                continue
            if (rel, case) in proven:
                continue
            problems.append(
                f"{rel}: 用例「{case}」既没有专属变异, 也没被实测证明过"
                " ⇒ 它断言的性质没人证明"
            )

    # ---- R6: 实测背书 —— 矩阵里的每条声明必须在快照里成立 ----
    if snapshot is None:
        problems.append(f"找不到实测快照: {SNAPSHOT_PATH} ⇒ 无法核对声明是否为真")
    else:
        for rel, cases in sorted(manifest.items()):
            for case, labels in sorted(cases.items()):
                labels = _as_labels(labels)
                for label in labels:
                    red = red_by_label.get(label)
                    if red is None:
                        problems.append(
                            f"{rel}: 用例「{case}」登记的变异「{label}」在实测快照里没有记录"
                            " ⇒ 它的「能打红这条用例」没有实测背书"
                        )
                        continue
                    if (rel, case) not in red:
                        problems.append(
                            f"{rel}: 用例「{case}」登记的变异「{label}」"
                            " 实测并没有打红它 ⇒ 登记与实测不符"
                        )
    return problems


# ------------------------------------------------------------
# R1~R6: 真矩阵必须健康
# ------------------------------------------------------------


def test_real_backend_coverage_matrix_is_healthy():
    """真清单 + 真注册表 + 真快照 ⇒ 必须 0 问题。

    ⭐ 这一条是「后端用例级缺口」唯一的**常驻**防线:
    新加一条守卫用例而忘了登记 ⇒ 只有这条守卫会红。
    """
    manifest = _load_manifest()
    entries = ci_timeout_budget.registry_entry_list()
    # ⭐ 批次 8-AF: 读**合并视图**（7X + 8Y）⇒ 新证据不必改写历史快照。
    snapshot = load_evidence()
    problems = _coverage_problems(manifest, entries, snapshot, _load_exempt())
    assert problems == [], "后端用例级覆盖矩阵有问题:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# R2': 判据本身必须能报出问题（反向自检）—— **自带夹具**, 与真清单解耦
# ------------------------------------------------------------

#: 夹具用的测试文件（真仓库里存在）
_FIXTURE_FILE = "tests/test_mutation_shard_guard.py"


def _fixture_triple() -> tuple[dict, list, dict]:
    """造一套**自洽**的夹具: 矩阵 / 注册表 / 快照 —— 三者由同一批用例生成。

    ⭐ 为什么动态生成: R5 会遍历受管文件的**每一条**用例 ⇒ 夹具必须把
      该文件的**全部**用例都安排上 ⇒ 否则「夹具自己就不健康」⇒ 反向自检不可信。
    """
    cases = _cases_in_test_file(BACKEND_ROOT / _FIXTURE_FILE)
    assert cases, "夹具文件里一条用例都没有 ⇒ 夹具失效"
    manifest = {_FIXTURE_FILE: {c: [f"夹具变异::{c}"] for c in cases}}
    entries = [
        (
            f"夹具变异::{c}",
            BACKEND_ROOT / "app" / "x.py",
            r"^a$",
            "b",
            [_FIXTURE_FILE],
        )
        for c in cases
    ]
    snapshot = {
        "mapping": {
            f"夹具变异::{c}": {
                "tests": [_FIXTURE_FILE],
                "cases": [f"backend/{_FIXTURE_FILE}::{c}"],
            }
            for c in cases
        }
    }
    return manifest, entries, snapshot


def test_fixture_itself_is_healthy():
    """⭐ 夹具**自己**必须是健康的 —— 否则上面的「能报出问题」可能只是因为**到处都在报**。"""
    manifest, entries, snapshot = _fixture_triple()
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems == [], f"夹具本身有问题, 反向自检就不可信: {problems}"


def test_detects_case_that_no_longer_exists():
    """矩阵里留着已不存在的用例 ⇒ 必须报出来（清单过期 = 把「没人证明」伪装成「已覆盖」）。"""
    manifest, entries, snapshot = _fixture_triple()
    first = sorted(manifest[_FIXTURE_FILE])[0]
    manifest[_FIXTURE_FILE]["早已删除的用例"] = manifest[_FIXTURE_FILE][first]
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "过期清单必须被报出来"
    assert any("已不存在" in p for p in problems), problems


def test_detects_unknown_mutation_label():
    """登记了注册表里没有的标签 ⇒ 必须报出来。"""
    manifest, entries, snapshot = _fixture_triple()
    first = sorted(manifest[_FIXTURE_FILE])[0]
    manifest[_FIXTURE_FILE][first] = ["这条变异在注册表里根本不存在"]
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "指向不存在变异的用例必须被报出来"
    assert any("在注册表里不存在" in p for p in problems), problems


def test_detects_mutation_attached_to_another_file():
    """登记的变异挂在**别的**测试文件上 ⇒ 必须报出来。"""
    manifest, entries, snapshot = _fixture_triple()
    entries = [
        (label, target, pattern, repl, ["tests/别的文件.py"] if label.startswith("夹具变异::") else tests)
        for label, target, pattern, repl, tests in entries
    ]
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "挂错文件的变异必须被报出来"
    assert any("没有挂到这个测试文件" in p for p in problems), problems


def test_detects_one_mutation_claimed_by_two_cases():
    """同一个文件内一条变异被两条用例认领 ⇒ 必须报出来（一对一）。"""
    manifest, entries, snapshot = _fixture_triple()
    cases = sorted(manifest[_FIXTURE_FILE])
    manifest[_FIXTURE_FILE][cases[1]] = manifest[_FIXTURE_FILE][cases[0]]
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "一条变异被两条用例认领必须被报出来"
    assert any("一对一" in p for p in problems), problems


def test_detects_unregistered_case():
    """一条**没人证明过**的用例没登记 ⇒ 必须报出来（R5 的完整性）。

    ⚠️ 造法: 把某条用例**同时**从「声明」与「实测打红集合」里拿掉
      ⇒ 它就真的「没人证明」⇒ 只删声明是不够的（删了声明它仍被别的变异证明过
      ⇒ R5 不会报 ⇒ 那就测不到 R5）。
    """
    manifest, entries, snapshot = _fixture_triple()
    victim = sorted(manifest[_FIXTURE_FILE])[0]
    label = manifest[_FIXTURE_FILE][victim][0]
    manifest[_FIXTURE_FILE] = {
        k: v for k, v in manifest[_FIXTURE_FILE].items() if k != victim
    }
    snapshot["mapping"][label]["cases"] = []
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "漏登记的用例必须被报出来"
    assert any("没人证明" in p for p in problems), problems


def test_detects_claim_without_measurement_backing():
    """声明与实测不符（那条变异其实没打红这条用例）⇒ 必须报出来（R6）。"""
    manifest, entries, snapshot = _fixture_triple()
    snapshot["mapping"][sorted(snapshot["mapping"])[0]]["cases"] = []
    problems = _coverage_problems(manifest, entries, snapshot)
    assert problems, "没有实测背书的声明必须被报出来"
    assert any("实测背书" in p or "没有打红" in p for p in problems), problems


def test_detects_missing_snapshot():
    """实测快照读不到 ⇒ 必须报出来（fail-closed: 没快照就没法核对声明真假）。"""
    manifest, entries, _snapshot = _fixture_triple()
    problems = _coverage_problems(manifest, entries, None)
    assert problems, "没有快照时必须报出问题"
    assert any("快照" in p for p in problems), problems


def test_healthy_manifest_reports_nothing():
    """真清单 + 真注册表 + 真快照 ⇒ 判据**不许**报问题（证明不是「永远报」）。"""
    problems = _coverage_problems(
        _load_manifest(),
        ci_timeout_budget.registry_entry_list(),
        load_evidence(),
        _load_exempt(),
    )
    assert problems == [], f"健康矩阵不该有问题, 却报了: {problems}"


# ------------------------------------------------------------
# R7: 归一化口径本身必须**扛得住**真实 nodeid 的形态
# ------------------------------------------------------------


def test_nodeid_normalization_strips_param_segment_before_split():
    """⭐⭐ `_norm_pair` 必须**先砍参数段再切 `::`** —— 顺序反了会算出**错键**。

    背景（2026-10-25 实测）:
      参数化 id **本身可能含 `::`**（仓库里实测形如 `f"{path}::{owner}.{attr}"`）
      ⇒ nodeid = `tests/x.py::test_f[a::b]`
      ⇒ 先按 `::` 切 ⇒ 得到 `['tests/x.py', 'test_f[a', 'b]']`
      ⇒ 再逐段砍参数段 ⇒ 第一个段砍成 `test_f`, 第二个段 `b]` **留了下来**
      ⇒ 键变成 `test_f::b]` ⇒ **和任何真实用例键都对不上**
      ⇒ 后果: 明明打红了, 却被判成「登记与实测不符」(R6 误报) / 「没人证明」(R5 误报)。

    ⭐ 为什么这条要单独钉住: R2' 的反向自检用**自带夹具**⇒ 夹具里的 nodeid 形态
      是我们自己造的 ⇒ 它**测不出**「真实 nodeid 长这样」的漂移。
      ⇒ 只有一条**直接钉住归一化行为**的用例才能抓住它。
    """
    # ① 普通模块级用例
    assert _norm_pair("backend/tests/x.py::test_f") == ("tests/x.py", "test_f")
    # ② 类方法
    assert _norm_pair("backend/tests/x.py::TestC::test_f") == ("tests/x.py", "TestC::test_f")
    # ③ ⭐ 普通参数化: 参数段里**没有** `::`
    assert _norm_pair("backend/tests/x.py::test_f[p1]") == ("tests/x.py", "test_f")
    # ④ ⭐⭐ 参数化 id **本身含 `::`** ⇒ 顺序反了这里就会错
    assert _norm_pair("backend/tests/x.py::test_f[a::b]") == ("tests/x.py", "test_f")
    # ⑤ ⭐ 类方法 + 参数化 id 含 `::`
    assert _norm_pair("backend/tests/x.py::TestC::test_f[a::b]") == ("tests/x.py", "TestC::test_f")
    # ⑥ 文件路径里的反斜杠要归一
    assert _norm_pair(r"backend\tests\x.py::test_f") == ("tests/x.py", "test_f")
