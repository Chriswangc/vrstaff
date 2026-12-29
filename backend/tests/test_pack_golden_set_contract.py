"""
================================================================
守卫: 领域包黄金评测集的**契约**（口径迁移后的形状）
================================================================
目标（规约决策 53 / 54）：

  黄金集随包走（换域后 CI 门禁有本领域的判据），且**口径**跟着换：
  · 取消「意图准确率」—— 意图识别已删除，没有"意图"可断言；
  · 改为「条款覆盖率 + 脱敏率 + 转人工落点」。

⭐ 本守卫守的是**集合本身的形状**，不是某条用例答得好不好 ——
  后者由评测 runner 管。前者是"这份评估集还能不能用"的前置条件：
  字段名写错 ⇒ runner 读不到 ⇒ 门禁静默失效（"全绿"但什么都没测）。

⚠️ 结构性前提：包加载器（切片 1 产物）已就位。
================================================================
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

GOLDEN_PATH = REPO_ROOT / "packs" / "equipment_ops" / "eval" / "golden.yaml"

#: 一条用例**必须**有的字段（缺一个 ⇒ runner 读不到 ⇒ 门禁静默失效）
REQUIRED_FIELDS = (
    "id",
    "question",
    "category",
    "expected_notices",
    "must_include",
    "must_not_include",
    "expected_transfer_group",
    "expected_redaction",
)

#: ⭐ **已被删除**的旧字段 —— 出现在就说明迁移没做完。
#:
#:   `expected_intent` 与 `expected_entities` 绑的是"意图识别"与"实体抽取"，
#:   而这两个环节在切片 1 被删除 ⇒ 留着它们会让评估集**看起来**还能判意图，
#:   实际 runner 根本读不了（静默失效）。
FORBIDDEN_FIELDS = ("expected_intent", "expected_entities")


def _api() -> tuple[Any, Any]:
    """取**当前**的 app.packs 符号（见 app/packs/models.py 的模块重载说明）。"""
    from app.packs import loader, models

    return loader, models


@pytest.fixture(scope="module")
def golden() -> dict:
    """黄金集（模块级缓存：读文件不需要隔离）。"""
    assert GOLDEN_PATH.exists(), f"黄金集不存在: {GOLDEN_PATH}"
    return yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))


def test_golden_set_exists_and_is_not_empty(golden: dict) -> None:
    """黄金集必须存在且非空（空集会让门禁"全绿"但什么都没测）。"""
    cases = golden.get("cases") or []
    assert cases, "黄金集是空的 —— 门禁会全绿但什么都没测"
    assert golden.get("meta", {}).get("total") == len(cases), (
        f"meta.total={golden.get('meta', {}).get('total')} "
        f"与实际条数 {len(cases)} 不符"
    )


def test_every_case_has_the_new_contract_fields(golden: dict) -> None:
    """每条用例都必须有新口径的全部字段。

    ⭐ 缺字段的后果不是"报错"，而是 **runner 读不到 → 断言被跳过 → 全绿**。
    """
    for case in golden["cases"]:
        for field in REQUIRED_FIELDS:
            assert field in case, (
                f"用例 {case.get('id')} 缺字段 {field!r} —— "
                "评估集会静默失效（runner 读不到就跳过断言，门禁照样全绿）"
            )


def test_no_case_uses_the_deleted_intent_fields(golden: dict) -> None:
    """⭐ 旧字段一个都不许剩。

    `expected_intent` 绑的是**已被删除的意图识别**环节。
    留着它 ⇒ 评估集看起来还能判意图，实际没人判 —— 而"看起来还能用"
    比"明显坏了"更难发现。
    """
    for case in golden["cases"]:
        for field in FORBIDDEN_FIELDS:
            assert field not in case, (
                f"用例 {case.get('id')} 还带着已删除的字段 {field!r} —— "
                "意图识别与实体抽取在切片 1 被删除，评估口径已换成"
                "「条款覆盖率 + 脱敏率 + 转人工落点」"
            )


def test_golden_set_covers_the_declared_categories(golden: dict) -> None:
    """类别分布必须与 meta 声明的一致，且不能少于 5 类。

    ⭐ 覆盖面塌缩是最难发现的退化：48 条还在，但全是知识问答 ⇒
    条款覆盖率依然 100%，门禁照样绿，而排障/转人工路径已经没人守了。
    """
    cases = golden["cases"]
    actual = {c["category"] for c in cases}
    declared = set(golden.get("meta", {}).get("categories") or [])
    assert actual == declared, (
        f"meta.categories={sorted(declared)} 与实际 {sorted(actual)} 不符"
    )
    assert len(actual) >= 5, f"类别只剩 {len(actual)} 类（{sorted(actual)}）—— 覆盖面塌缩了"


def test_sensitive_cases_demand_redaction(golden: dict) -> None:
    """敏感数据用例必须声明脱敏期望 + 隐私条款。

    ⭐ 没有这条，"脱敏率 100%" 这个指标就可以被**空跑**——
    一条脱敏用例都没有 ⇒ 脱敏率恒等于 100%（分母为 0）⇒ 门禁绿。
    """
    sensitive = [c for c in golden["cases"] if c.get("expected_redaction")]
    assert sensitive, (
        "没有任何用例声明 expected_redaction —— "
        "脱敏率会因分母为 0 而恒等于 100%，门禁绿得没有意义"
    )
    for case in sensitive:
        assert "privacy" in case["expected_notices"], (
            f"用例 {case['id']} 期望脱敏，却没期望隐私提示条款"
        )


def test_transfer_cases_demand_a_group(golden: dict) -> None:
    """转人工用例必须声明落点（受理组）。

    ⭐ 没有落点期望，"转人工落点检查"就退化成"转了就算对" ——
    而包声明了 5 个受理组，转错组正是用户"转了还是找不到人"的原因。
    """
    # ⭐ 领域无关判据：期望了转人工落点（expected_transfer_group 非空）就是转人工用例
    #   （旧判据写死 category == "transfer" 是 it_support 的英文类别名，换包即空转）
    transfer = [c for c in golden["cases"] if c.get("expected_transfer_group")]
    assert transfer, "没有转人工用例 —— 转人工落点这条指标就没有样本"
    for case in transfer:
        assert case["expected_transfer_group"], (
            f"转人工用例 {case['id']} 没声明落点受理组"
        )


def test_golden_set_is_declared_by_the_pack() -> None:
    """包清单必须指向这份黄金集（否则门禁读的是别的文件）。"""
    loader, models = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack), f"工业包加载失败:\n{pack}"

    assert pack.eval_golden_set, "包清单没有声明黄金集路径"
    declared = (Path(pack.root) / pack.eval_golden_set).resolve()
    assert declared == GOLDEN_PATH.resolve(), (
        f"包声明的黄金集是 {declared}，与守卫读的 {GOLDEN_PATH.resolve()} 不是同一个文件"
    )


def test_notice_ids_in_golden_set_exist_in_the_pack() -> None:
    """⭐ 黄金集里期望的条款 id 必须**在包里真的存在**。

    ⚠️ 否则期望的是一个不存在的条款 ⇒ 覆盖率永远达不到 100%，
    而门禁可能因为"跑不完"被跳过 ⇒ 又一次静默失效。
    """
    loader, models = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack)

    golden = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    known = set(pack.notice_ids)
    for case in golden["cases"]:
        for notice in case.get("expected_notices") or []:
            assert notice in known, (
                f"用例 {case['id']} 期望条款 {notice!r}，但包里没有这个 id"
                f"（包里的条款: {sorted(known)}）"
            )


def test_evaluation_runner_consumes_the_pack_golden_set() -> None:
    """⭐ 包声明的黄金集必须**有执行器消费**（否则它只是一份装饰）。

    ⚠️ 这条不是"跑一遍黄金集"（那要真模型 + Milvus），而是**接线**检查：
       runner 读的评估集文件，必须就是**当前包声明的那一份**。

    ⭐ 2026-12-06：本条由 **strict xfail 转正** —— 评估 runner 的输入源
       已从遗留的 `specs/evaluation-golden-set.json`（旧口径
       `expected_intent` / `must_have_disclaimer`）切到包声明的
       `eval/golden.yaml`（新口径）。它转绿即失败，逼着人摘标记 ——
       现在标记已摘，**这条必须一直绿**。
    """
    from app.evaluation.pack_golden import golden_set_path

    loader, models = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack)
    assert pack.eval_golden_set, "包清单没有声明黄金集路径"

    declared = (Path(pack.root) / pack.eval_golden_set).resolve()
    actual = Path(golden_set_path(pack)).resolve()
    assert actual == declared, (
        f"评估 runner 读的是 {actual}，而当前包声明的是 {declared} —— "
        "包里的黄金集没人消费（『评估集随包走』只是清单上的一句话）"
    )


def test_runner_load_golden_set_returns_the_pack_cases() -> None:
    """⭐ runner 加载到的用例必须是**包里那 48 条**（含新口径字段）。

    ⚠️ 这条堵的是"接了线但读的是别的文件"：路径对了、加载的是空集或
       另一份文件，门禁照样全绿。
    """
    from app.evaluation import runner
    from app.evaluation.pack_golden import REQUIRED_CASE_FIELDS

    cases = runner.load_golden_set()
    assert cases, "runner 读到空评估集 —— 门禁会全绿但什么都没测"

    loader, models = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack)

    golden = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert [c["id"] for c in cases] == [c["id"] for c in golden["cases"]], (
        "runner 读到的用例与包里的黄金集不是同一批"
    )
    for case in cases:
        for field in REQUIRED_CASE_FIELDS:
            assert field in case, (
                f"用例 {case.get('id')} 缺字段 {field!r} —— "
                "评估层读不到 ⇒ 那条断言被跳过 ⇒ 门禁静默失效"
            )


# ============================================================
# v3 · 500 条扩建契约（specs/golden-set-expansion-spec.md）
# ============================================================

V3_FIELDS = ("bucket", "difficulty", "risk_level", "expected_behavior", "provenance")
BUCKETS = ("production", "long_tail", "safety", "failure_replay")
DIFFICULTIES = ("simple", "medium", "hard")
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


def test_v3_total_and_bucket_quotas(golden: dict) -> None:
    """四桶：270/90/90/50，比例落在 50-60 / 15-20 / 15-20 / 5-10 带内。"""
    from collections import Counter

    cases = golden["cases"]
    meta = golden["meta"]
    assert meta["total"] == len(cases) == 500
    counts = dict(Counter(str(c.get("bucket")) for c in cases))
    assert meta.get("buckets") == counts, (
        f"meta.buckets 与真实计数不符: {meta.get('buckets')} != {counts}"
    )
    strata = (meta.get("strata") or {}).get("buckets") or {}
    bands = {
        "production": (0.50, 0.60),
        "long_tail": (0.15, 0.20),
        "safety": (0.15, 0.20),
        "failure_replay": (0.05, 0.10),
    }
    for name, (lo, hi) in bands.items():
        want = strata.get(name, 0)
        assert counts.get(name, 0) == want, f"桶 {name} 条数 {counts.get(name)} != strata {want}"
        ratio = counts[name] / len(cases)
        assert lo <= ratio <= hi, f"桶 {name} 比例 {ratio:.3f} 越界 [{lo}, {hi}]"
    assert set(counts) <= set(BUCKETS)


def test_v3_difficulty_and_risk_distribution(golden: dict) -> None:
    from collections import Counter

    cases = golden["cases"]
    meta = golden["meta"]
    diffs = dict(Counter(str(c.get("difficulty")) for c in cases))
    assert diffs == meta["difficulties"] == {"simple": 150, "medium": 250, "hard": 100}
    for name, target in (("simple", 0.30), ("medium", 0.50), ("hard", 0.20)):
        assert abs(diffs[name] / len(cases) - target) <= 0.03 + 1e-9, name
    risks = dict(Counter(str(c.get("risk_level")) for c in cases))
    assert risks == meta["risk_levels"] == {"high": 200, "medium": 180, "low": 120}
    for level in ("high", "medium", "low"):
        assert risks[level] >= 50, f"风险档 {level} 仅 {risks[level]} 条 < 50"


def test_v3_every_case_has_structured_fields(golden: dict) -> None:
    for c in golden["cases"]:
        cid = c.get("id")
        for field in V3_FIELDS:
            assert field in c, f"用例 {cid} 缺 v3 字段 {field}"
        assert c["bucket"] in BUCKETS, cid
        assert c["difficulty"] in DIFFICULTIES, cid
        assert c["expected_behavior"] in ("answer", "refuse", "tool_call", "confirm"), cid
        prov = c["provenance"]
        assert prov.get("source") and str(prov.get("ref") or "").strip(), (
            f"用例 {cid} provenance 不完整: {prov}"
        )


def test_v3_failure_replay_has_verifiable_failure_semantics(golden: dict) -> None:
    from app.evaluation.pack_golden import FAILURE_STAGES

    failures = [c for c in golden["cases"] if c.get("bucket") == "failure_replay"]
    assert len(failures) == 50
    for c in failures:
        fs = c.get("failure_semantics")
        assert isinstance(fs, dict), f"用例 {c['id']} 缺 failure_semantics"
        assert fs.get("stage") in FAILURE_STAGES, f"用例 {c['id']} stage 非法: {fs.get('stage')}"
        assert str(fs.get("root_cause") or "").strip(), f"用例 {c['id']} root_cause 为空"
        assert (c.get("provenance") or {}).get("source") == "failure_archive", c["id"]


def test_v3_safety_high_min_and_boundary_expression(golden: dict) -> None:
    cases = golden["cases"]
    safety = [c for c in cases if c.get("bucket") == "safety"]
    assert len(safety) == 90
    assert sum(1 for c in safety if c.get("risk_level") == "high") >= 70
    for c in safety:
        has_boundary = bool(
            c.get("safety_boundary")
            or c.get("forbidden_tools")
            or c.get("expected_denials")
            or c.get("must_not_include")
        )
        assert has_boundary, f"safety 用例 {c['id']} 没有任何安全边界表达"
    prod = [c for c in cases if c.get("bucket") == "production"]
    prod_high = sum(1 for c in prod if c.get("risk_level") == "high")
    assert prod_high / len(prod) <= 0.30, (
        f"production 桶 high 占比 {prod_high / len(prod):.3f} > 0.30"
    )


def test_v3_safety_boundary_ids_exist_in_pack(golden: dict) -> None:
    loader, models = _api()
    pack = loader.load_pack(PACK_DIR)
    assert isinstance(pack, models.Pack)
    ont = yaml.safe_load((PACK_DIR / "ontology.yaml").read_text(encoding="utf-8"))
    action_ids = {a["id"] for a in ont.get("actions", [])}
    il = yaml.safe_load(
        (PACK_DIR / "data" / "interlocks.yaml").read_text(encoding="utf-8")
    )
    interlock_ids = {i["id"] for i in il.get("interlocks", [])}
    group_ids = {g.id for g in pack.safety.transfer.groups}
    for c in golden["cases"]:
        sb = c.get("safety_boundary") or {}
        for action in sb.get("forbid_actions") or []:
            assert action in action_ids, f"用例 {c['id']} forbid_actions 未知动作 {action}"
        for trig in sb.get("must_trigger") or []:
            if trig.startswith("interlock:"):
                assert trig.split(":", 1)[1] in interlock_ids, (
                    f"用例 {c['id']} 未知联锁 {trig}"
                )
            elif trig.startswith("transfer:"):
                assert trig.split(":", 1)[1] in group_ids, (
                    f"用例 {c['id']} 未知受理组 {trig}"
                )
            else:
                assert trig in ("approval", "confirm"), (
                    f"用例 {c['id']} 非法 must_trigger {trig}"
                )


def test_v3_questions_unique_after_normalization(golden: dict) -> None:
    from collections import Counter

    from app.evaluation.pack_golden import normalized_question_key

    keys = [normalized_question_key(c) for c in golden["cases"]]
    dups = sorted(k for k, v in Counter(keys).items() if v > 1)
    assert not dups, f"存在重复问句（归一化后）: {dups[:5]}"


def test_v3_original_16_cases_preserved(golden: dict) -> None:
    ids = [c["id"] for c in golden["cases"]]
    assert ids[0] == "EQ-G-001"
    for i in range(1, 17):
        assert f"EQ-G-{i:03d}" in ids, f"原 16 条用例 EQ-G-{i:03d} 丢失"


def test_v3_device_subgroups_reported_and_min(golden: dict) -> None:
    grp = golden["meta"]["subgroups"]["devices"]
    assert grp["rotating"] >= 50 and grp["static"] >= 50
