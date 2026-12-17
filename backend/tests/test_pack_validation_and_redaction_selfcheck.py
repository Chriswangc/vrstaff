"""
================================================================
守卫: 领域包校验与脱敏自检 —— 不合法的包必须被拒绝启动
================================================================
目标（规约决策 45 / 54；ADR-0006 决定 2、4）：

  ① **包校验**：清单不合法 ⇒ 拒绝启动，并给出**字段级**原因
     （"哪个字段、期望什么、实际是什么"）。领域画像类配置**不参与静默降级**。
  ② **脱敏自检**：包声明的每条 `must_mask` 测试向量都必须真的被脱敏；
     有一条没被脱敏 ⇒ 拒绝启动。
     ⭐ 这条把「声明会脱敏」与「实际脱敏了」在**启动期**绑定在一起 ——
     否则"隐私承诺"只是一句写在 YAML 里的话。

⚠️ 接缝纪律（规约「测试接缝」第 2 条）：
   包加载器是**纯函数**（输入目录 → 输出只读包或错误清单），
   所以这里用**临时目录里的夹具包**测它 ——
   不改任何产品文件，也不依赖 Milvus / Neo4j / LLM。

⚠️ 切片 0 时期本守卫是 `xfail(strict=True)`（组件尚不存在）。
   切片 1 落地后 strict xfail 会**转绿即失败**，逼着人摘掉标记 ——
   那正是 strict 的用处。本文件现在**没有** xfail 标记。
================================================================
"""

from __future__ import annotations

from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

# ⚠️⚠️ **不在模块顶层 import app.packs.*** ——
#   `tests/conftest.py` 的 `_reset_app_modules` fixture 会在**每个测试前**
#   清掉 `sys.modules` 里的 `app.*` 并重新导入（为了让 SQLite 隔离生效）。
#   ⇒ 顶层 import 拿到的是**旧类对象**，而产品代码在函数里 import 拿到的是
#     **新类对象** ⇒ `pytest.raises(PackLoadError)` 抓不住，症状是
#     "守卫莫名其妙红，单独跑又绿"。
#   ⇒ 全部改成**函数内 import**，与产品代码的 import 时机一致。
#   （`app.packs.models.PackLoadError` 的 docstring 记了这个坑。）


# ============================================================
# ① 包校验：字段级原因
# ============================================================


def test_invalid_pack_is_rejected_with_field_level_reason() -> None:
    """不合法的包必须被拒绝，且错误落到字段。"""
    from app.packs.loader import PackErrors, load_pack

    errors = load_pack("tests/fixtures/packs/invalid_pack")

    assert isinstance(errors, PackErrors), (
        f"不合法包没有返回错误对象，而是: {errors!r} —— "
        "领域画像类配置不参与静默降级"
    )
    assert errors.field_errors, "错误清单为空 —— 实施人员不知道该改哪个字段"

    # 每个错误都要指出字段
    for err in errors.field_errors:
        assert err.field, f"错误没指出字段: {err}"
        assert err.message, f"错误没有说明: {err}"

    # ⭐ 夹具里埋的问题必须被**逐条**指出 ——
    #   只报"包不合法"的话，实施人员得自己回去找哪一行写错了。
    # ⚠️ loader 的契约（2026-12-16 评审修复）：schema 不过时**不跑**语义校验
    #   ⇒ 本夹具只验 schema 层字段级报错；语义层报错见下一条用例的独立夹具。
    fields = {e.field for e in errors.field_errors}
    for expected in (
        "name",
        "welcome.description",
    ):
        assert expected in fields, (
            f"期望报出字段 {expected!r}，实际报了: {sorted(fields)}"
        )


def test_semantic_invalid_pack_reports_field_level_reasons() -> None:
    """schema 合法但语义不合法 ⇒ 语义层逐条报出字段（条款/委派白名单）。"""
    from app.packs.loader import PackErrors, load_pack

    errors = load_pack("tests/fixtures/packs/semantic_invalid_pack")
    assert isinstance(errors, PackErrors), f"语义不合法包竟然被接受: {errors!r}"
    fields = {e.field for e in errors.field_errors}
    for expected in (
        "safety.notices[0].keywords",
        "safety.notices[1].id",
        "agents[0].can_dispatch[0]",
    ):
        assert expected in fields, (
            f"期望报出字段 {expected!r}，实际报了: {sorted(fields)}"
        )


def test_invalid_pack_raises_when_asserted_valid() -> None:
    """`assert_valid_pack` 必须把错误变成**致命错误**。

    ⚠️ 这是"不参与静默降级"的落地形态：加载器返回错误对象（便于一次报全部），
    但启动流程必须让它**起不来** —— 而不是退回默认包继续跑。
    """
    from app.packs.loader import PackErrors, PackLoadError, assert_valid_pack, load_pack

    errors = load_pack("tests/fixtures/packs/invalid_pack")
    assert isinstance(errors, PackErrors)

    with pytest.raises(PackLoadError):
        assert_valid_pack(errors)


# ============================================================
# ② 脱敏自检
# ============================================================


def test_redaction_must_mask_vectors_are_enforced_at_startup() -> None:
    """包声明的每条脱敏测试向量都必须真的被脱敏，否则拒绝启动。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack
    from app.packs.redaction import compile_rules, verify_must_mask

    pack = load_pack("packs/equipment_ops")
    assert isinstance(pack, Pack), f"工业包加载失败:\n{pack}"

    rules = compile_rules(pack.safety.redaction.rules)
    failed = verify_must_mask(rules, pack.safety.redaction.must_mask)
    assert not failed, (
        f"脱敏向量没有被脱敏: {failed} —— "
        "「声明会脱敏」与「实际脱敏了」必须在启动期绑定"
    )


def test_startup_selfcheck_rejects_pack_with_unmaskable_vector(tmp_path: Path) -> None:
    """⭐ 加载器侧的自检必须**真的拒绝**一个脱敏不掉的包。

    背景：只验"规则本身能脱敏"不够 —— 若加载器根本不跑自检，
    "向量没脱敏 ⇒ 拒绝启动"这条承诺就是空的。
    ⇒ 这里造一个 must_mask 向量故意脱敏不掉的包，断言启动被拒。
    """
    from app.packs.models import PackLoadError, RedactionRule
    from app.packs.redaction import assert_redaction_ok, compile_rules

    # 规则只认手机号，向量里放一个身份证号 ⇒ 脱敏不掉
    rules = compile_rules(
        (RedactionRule(name="手机号", pattern=r"1[3-9]\d{9}", mask="***"),)
    )
    with pytest.raises(PackLoadError):
        assert_redaction_ok("bad_pack", rules, ("身份证号 11010119900307331X",))


def test_startup_selfcheck_accepts_the_real_it_pack() -> None:
    """工业包必须能通过启动期自检（否则整个包起不来）。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack
    from app.packs.redaction import assert_redaction_ok, compile_rules

    pack = load_pack("packs/equipment_ops")
    assert isinstance(pack, Pack), f"工业包加载失败:\n{pack}"

    rules = compile_rules(pack.safety.redaction.rules)
    assert_redaction_ok(pack.id, rules, pack.safety.redaction.must_mask)


def test_sensitive_digits_are_not_left_in_the_answer(tmp_path: Path) -> None:
    """脱敏后，长数字串不得原样残留。

    ⚠️ 判据为什么不是"结果 != 输入"：掩码 `138****5678` 变了，
    但如果掩码只盖住一部分（身份证被手机号规则切掉中间一段），
    "变了"成立而**泄露照样发生**。
    """
    from app.packs.loader import load_pack
    from app.packs.models import Pack
    from app.packs.redaction import compile_rules

    pack = load_pack("packs/equipment_ops")
    assert isinstance(pack, Pack)

    rules = compile_rules(pack.safety.redaction.rules)
    for vector in pack.safety.redaction.must_mask:
        masked = rules.apply(vector)
        digits = "".join(ch for ch in vector if ch.isdigit())
        if len(digits) >= 4:
            assert digits not in masked, (
                f"脱敏后仍能看到完整敏感串: {vector!r} -> {masked!r}"
            )
