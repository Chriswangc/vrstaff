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

⚠️ 结构性前提：需要**包加载器**（切片 1 产物）⇒ 切片 0 阶段只能标 xfail。
   strict=True 保证切片 1 落地后它转绿即失败，逼着人摘掉标记。
================================================================
"""

from __future__ import annotations

import pytest


@pytest.mark.xfail(
    strict=True,
    reason="切片 1：需要 app/packs/loader.py（组件尚不存在）",
)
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


@pytest.mark.xfail(
    strict=True,
    reason="切片 1：需要 app/packs/loader.py 与包内脱敏声明（组件尚不存在）",
)
def test_redaction_must_mask_vectors_are_enforced_at_startup() -> None:
    """包声明的每条脱敏测试向量都必须真的被脱敏，否则拒绝启动。

    ⚠️ 本用例只钉**规则本身能脱敏**这一半。
       另一半（"加载器在启动期真的跑自检、有一条没过就拒绝启动"）需要加载器的
       自检入口，而**那个入口的签名 ADR-0006 没有定**（只说了行为）⇒
       这里**故意不提前写死接口名**：提前写死一个没人决策过的函数名，
       会把一个接口固化进产品，切片 1 想换个形状就得回来改守卫。
       ⇒ 切片 1 定下自检入口后，在这里补一条"加载器拒绝"的断言
         （配套产物：一个 must_mask 向量故意脱敏不掉的夹具包）。
    """
    from app.packs.loader import load_pack
    from app.packs.redaction import compile_rules

    pack = load_pack("packs/it_support")
    rules = compile_rules(pack.safety.redaction.rules)

    for vector in pack.safety.redaction.must_mask:
        masked = rules.apply(vector)
        assert masked != vector, (
            f"脱敏向量没有被脱敏: {vector!r} —— "
            "「声明会脱敏」与「实际脱敏了」必须在启动期绑定"
        )
        # 原始敏感子串不得出现在输出里
        assert not _sensitive_substring_present(vector, masked), (
            f"脱敏后仍能看到原始敏感内容: {vector!r} -> {masked!r}"
        )


def _sensitive_substring_present(original: str, masked: str) -> bool:
    """原始里的数字串是否仍出现在脱敏结果里（保守判定）。"""
    digits = "".join(ch for ch in original if ch.isdigit())
    if len(digits) < 4:
        return False
    return digits in masked
