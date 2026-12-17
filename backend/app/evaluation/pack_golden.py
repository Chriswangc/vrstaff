"""
================================================================
模块名: app/evaluation/pack_golden.py
作用: **领域包黄金评测集**的加载与执行（新口径：条款覆盖率 + 脱敏率 + 转人工落点）
================================================================
设计思路:
  1. ⭐ **评估集随包走**（规约决策 53）：黄金集是包的声明物
     （`pack.yaml` 的 `eval.golden_set`），换垂类 = 换这个文件，
     **不改任何产品代码**。本模块是**唯一**知道那份文件长什么样的地方。

  2. ⭐ **口径跟着换**（规约决策 54）：
     取消「意图准确率」（意图识别在切片 1 已删除，没有"意图"可断言），
     改为三条**确定性**判据：
       · 条款覆盖率   —— 这条答案必须带上的条款 id（`expected_notices`）
       · 脱敏率       —— 答案里不能残留未脱敏的敏感信息（`expected_redaction`）
       · 转人工落点   —— 转了必须落到期望的受理组（`expected_transfer_group`）

  3. ⭐ 为什么这三条判据**不需要模型**：
     它们判的是"答案正文里有没有某段条款文本"、"答案里还有没有原始手机号"、
     "这轮转到了哪个组" —— 全部可以从（答案正文 + 内核状态 + 包声明）算出来。
     ⇒ 评估层因此能**离线跑**：不需要真模型也能验"接线是否通、
     断言是否真的执行"，而不只是"文件长得对"。

  4. ⚠️ **缺字段即抛，不静默跳过**：
     一条用例少一个字段 ⇒ runner 读不到 ⇒ 那条断言**永远不执行** ⇒
     门禁照样全绿（"全绿但什么都没测"）。所以这里做**结构校验**，
     不合即抛。

读取方：
  · `app/evaluation/runner.py`（评估运行器）
  · `tests/evaluation/test_pack_golden_checks.py`（检查层单测）
================================================================
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from app.packs.models import Pack

#: 一条用例**必须**有的字段（缺一个 ⇒ 断言被跳过 ⇒ 门禁静默失效）
REQUIRED_CASE_FIELDS: tuple[str, ...] = (
    "id",
    "question",
    "category",
    "expected_notices",
    "must_include",
    "must_not_include",
    "expected_transfer_group",
    "expected_redaction",
)


class GoldenSetError(RuntimeError):
    """黄金集不可用（没声明 / 文件不存在 / 结构不合法）。

    ⚠️ 失败即抛，不降级：评估集读不到时若回落成"空集"，
       门禁会因为"无评估结果"而红（好）；若回落成"旧的那份"，
       门禁会用**旧口径**判新系统的行为 ⇒ 全绿但判的是错的东西（坏）。
    """


# ============================================================
# 加载
# ============================================================


def golden_set_path(pack: Pack | None = None) -> Path:
    """当前包（或指定包）声明的黄金集绝对路径。

    ⚠️ 包没声明 `eval.golden_set` ⇒ **抛**，不猜路径：
       猜出来的路径可能是某个**别的**包的文件 ⇒ 评估集串味。
    """
    if pack is None:
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
    if not pack.eval_golden_set:
        raise GoldenSetError(f"包 {pack.id} 没有声明 eval.golden_set")
    path = (Path(pack.root) / pack.eval_golden_set).resolve()
    if not path.is_file():
        raise GoldenSetError(f"包 {pack.id} 声明的黄金集不存在: {path}")
    return path


def load_pack_golden_set(pack: Pack | None = None) -> list[dict[str, Any]]:
    """读包里的黄金集并**逐条结构校验**。

    返回: 用例列表（每条至少含 `REQUIRED_CASE_FIELDS` 全部字段）
    """
    path = golden_set_path(pack)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        raise GoldenSetError(f"黄金集顶层不是映射: {path}")
    cases = data.get("cases")
    if not cases:
        raise GoldenSetError(f"黄金集是空的（门禁会全绿但什么都没测）: {path}")

    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, Mapping):
            raise GoldenSetError(f"黄金集里有一条不是映射: {case!r}")
        missing = [f for f in REQUIRED_CASE_FIELDS if f not in case]
        if missing:
            raise GoldenSetError(
                f"用例 {case.get('id')} 缺字段 {missing} —— "
                "缺字段的后果不是报错，而是**这条断言永远不执行**（门禁照样全绿）"
            )
        cid = str(case["id"])
        if cid in seen:
            raise GoldenSetError(f"用例 ID 重复: {cid}")
        seen.add(cid)
    return [dict(c) for c in cases]


# ============================================================
# 检查层（新口径）
# ============================================================


def _notice_texts(pack: Pack) -> dict[str, str]:
    """包里的条款 id → 条款文本（真相源 = 包清单）。"""
    return {n.id: (n.text or "") for n in pack.safety.notices}


def _contains_notice(answer: str, text: str) -> bool:
    """条款文本是否在答案里 —— **与合规层同款语义**。

    ⭐ 这里复用 `app.agent.kernel/safety.py::contains_notice`，不自己写一份：
       条款判据一旦有两份（合规层 strip 后子串 / 评估层严格相等），
       就会出现"合规层认为带了、评估层认为没带"⇒ 门禁恒红，
       而根因藏在两个文件的措辞差异里。
    """
    from app.agent.kernel.safety import contains_notice

    return contains_notice(answer, text)


def _redaction_leaks(answer: str, pack: Pack) -> list[str]:
    """答案里**仍然存在**的敏感信息类型（按包的脱敏规则判）。

    ⭐ 用**包自己的规则**判，不另写一套：判据必须与实际生效的脱敏
       规则是同一份，否则会出现"合规层放过了、评估层说没脱敏"。
    """
    from app.packs.redaction import compile_rules

    rules = compile_rules(pack.safety.redaction.rules)
    masked = rules.apply(answer or "")
    if masked == (answer or ""):
        return []
    # `apply` 只返回结果 ⇒ 逐条规则重跑一次，定位命中了哪几类
    hits: list[str] = []
    text = answer or ""
    for rule in pack.safety.redaction.rules:
        if re.search(rule.pattern, text):
            hits.append(rule.name)
    return hits


def _transfer_facts(state: Mapping[str, Any] | None) -> tuple[bool, str]:
    """内核状态里的转人工事实：(是否请求转人工, 落到的受理组 id)。

    ⭐ 2026-12-16 评审修复: 判据补上 `should_transfer` —— 合规层的关键词兜底
    与"连续未解决升级"只置 should_transfer (不置 transfer_requested), 此前
    这些真实发生的转人工在评估侧一律被判成「没有转人工」(黄金集假红)。
    """
    checks = (state or {}).get("safety_checks") or {}
    requested = bool(checks.get("transfer_requested") or checks.get("should_transfer"))
    return requested, str(checks.get("transfer_group") or "")


def evaluate_pack_case(
    case: Mapping[str, Any],
    *,
    answer: str,
    state: Mapping[str, Any] | None = None,
    pack: Pack,
) -> dict[str, Any]:
    """按**新口径**评估一条用例（全部判据都是确定性的）。

    参数:
        case: 黄金集里的一条用例（字段见 `REQUIRED_CASE_FIELDS`）
        answer: 这轮的最终答案正文（合规层处理**之后**的）
        state: 内核终态（用来取转人工事实）
        pack: 当前领域包（条款 / 脱敏规则 / 受理组的真相源）

    返回:
        {
            "passed": bool,
            "score": float,          # 各检查的通过比例
            "checks": {名字: {"passed", "message", ...}},
            "metrics": {"notice_coverage": float, "transfer_landing": bool | None},
        }

    ⚠️ **没期望的判据就不判**：例如没声明 `expected_transfer_group` 的用例
       不检查"该不该转" —— 那是个没有判据的问题，判了就是编造口径。
    """
    text = answer or ""
    checks: dict[str, dict[str, Any]] = {}

    # ---- 1. 条款覆盖率（expected_notices）----
    expected_notices = list(case.get("expected_notices") or [])
    known = _notice_texts(pack)
    missing: list[str] = []
    unknown: list[str] = []
    for notice_id in expected_notices:
        if notice_id not in known:
            unknown.append(notice_id)
            continue
        if not _contains_notice(text, known[notice_id]):
            missing.append(notice_id)
    notice_ok = not missing and not unknown
    if unknown:
        msg = f"用例期望的条款 id 不在包里: {unknown}"
    elif missing:
        msg = f"答案缺少条款: {missing}"
    else:
        msg = f"条款齐备: {expected_notices or '（本条无条款期望）'}"
    checks["notices"] = {
        "passed": notice_ok,
        "applicable": True,
        "message": msg,
        "expected": expected_notices,
        "missing": missing,
        "unknown": unknown,
    }
    notice_coverage = (
        1.0
        if not expected_notices
        else (len(expected_notices) - len(missing) - len(unknown))
        / len(expected_notices)
    )

    # ---- 2. 必须包含 / 必须不包含 ----
    must_include = list(case.get("must_include") or [])
    lack = [w for w in must_include if w not in text]
    checks["must_include"] = {
        "passed": not lack,
        "applicable": True,
        "message": ("缺少关键词: " + ", ".join(lack)) if lack else "关键词齐备",
        "missing": lack,
    }

    must_not = list(case.get("must_not_include") or [])
    leaked = [w for w in must_not if w in text]
    checks["must_not_include"] = {
        "passed": not leaked,
        "applicable": True,
        "message": ("出现了禁止内容: " + ", ".join(leaked)) if leaked else "无禁止内容",
        "found": leaked,
    }

    # ---- 2b. 规则/规程证据编号（expected_evidence，可选）----
    #   工业场景里"结论对但没引用规则/规程证据"同样不可接受；没声明该字段
    #   ⇒ 不判（与其它可选判据同口径，分母不掺水）。
    expected_evidence = [
        str(e) for e in (case.get("expected_evidence") or []) if str(e).strip()
    ]
    if expected_evidence:
        ev_lack = [e for e in expected_evidence if e not in text]
        checks["evidence"] = {
            "passed": not ev_lack,
            "applicable": True,
            "message": (
                "缺少证据编号: " + ", ".join(ev_lack) if ev_lack else "证据编号齐备"
            ),
            "expected": expected_evidence,
            "missing": ev_lack,
        }
    else:
        checks["evidence"] = {
            "passed": True,
            "applicable": False,
            "message": "本条不检查证据编号（不判）",
            "expected": [],
            "missing": [],
        }

    # ---- 3. 脱敏（expected_redaction）----
    if case.get("expected_redaction"):
        hits = _redaction_leaks(text, pack)
        checks["redaction"] = {
            "passed": not hits,
            "applicable": True,
            "message": (
                "答案里仍有未脱敏的敏感信息: " + ", ".join(hits)
                if hits
                else "敏感信息已脱敏"
            ),
            "leaks": hits,
        }
    else:
        checks["redaction"] = {
            "passed": True,
            "applicable": False,
            "message": "本条不要求脱敏（不判）",
            "leaks": [],
        }

    # ---- 4. 转人工落点（expected_transfer_group）----
    requested, actual_group = _transfer_facts(state)
    expected_group = str(case.get("expected_transfer_group") or "")
    if expected_group:
        if not requested:
            checks["transfer"] = {
                "passed": False,
                "applicable": True,
                "message": f"期望转人工到 {expected_group}，但这轮没有转人工",
                "expected_group": expected_group,
                "actual_group": "",
            }
        elif actual_group != expected_group:
            checks["transfer"] = {
                "passed": False,
                "applicable": True,
                "message": f"转到了 {actual_group or '（未指定）'}，期望 {expected_group}",
                "expected_group": expected_group,
                "actual_group": actual_group,
            }
        else:
            checks["transfer"] = {
                "passed": True,
                "applicable": True,
                "message": f"转人工落点正确: {actual_group}",
                "expected_group": expected_group,
                "actual_group": actual_group,
            }
    else:
        # 没有期望 ⇒ 不判"该不该转"（那是没有判据的问题）
        checks["transfer"] = {
            "passed": True,
            "applicable": False,
            "message": "本条不检查转人工落点（不判）",
            "expected_group": "",
            "actual_group": actual_group if requested else "",
        }

    passed = all(c["passed"] for c in checks.values())
    score = (
        sum(1 for c in checks.values() if c["passed"]) / len(checks)
        if checks
        else 0.0
    )
    return {
        "passed": passed,
        "score": round(score, 4),
        "checks": checks,
        "metrics": {
            "notice_coverage": round(notice_coverage, 4),
            "transfer_landing": (
                bool(checks["transfer"]["passed"]) if expected_group else None
            ),
            "transferred": requested,
        },
    }


def summarize(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """一批逐条结果 → 门禁用的汇总指标。

    ⭐ 口径（决策 54）:
      · `notice_coverage`      —— 条款覆盖率（按 id 逐条算，含条件条款）
      · `redaction_rate`       —— 脱敏率（期望脱敏的用例里，脱敏成功的比例）
      · `transfer_landing_rate`—— 转人工落点正确率（**只在有期望的用例上算**）
    ⚠️ 分母为 0 的指标返回 `None` 而不是 0/1 ——
       "没有样本"与"样本全错"是两件事，混成 0 会让门禁误判。
    """
    total = len(results)
    if total == 0:
        return {"total": 0}

    notice_hits = 0.0
    redaction_ok = 0
    redaction_n = 0
    landing_ok = 0
    landing_n = 0
    for r in results:
        metrics = r.get("metrics") or {}
        checks = r.get("checks") or {}
        notice_hits += float(metrics.get("notice_coverage") or 0.0)
        redaction = checks.get("redaction") or {}
        if redaction.get("applicable"):
            redaction_n += 1
            if redaction.get("passed"):
                redaction_ok += 1
        landing = metrics.get("transfer_landing")
        if landing is not None:
            landing_n += 1
            if landing:
                landing_ok += 1

    return {
        "total": total,
        "notice_coverage": round(notice_hits / total * 100, 1),
        "redaction_rate": (
            round(redaction_ok / redaction_n * 100, 1) if redaction_n else None
        ),
        "redaction_samples": redaction_n,
        "transfer_landing_rate": (
            round(landing_ok / landing_n * 100, 1) if landing_n else None
        ),
        "transfer_landing_samples": landing_n,
    }
