"""E3 守卫: DiagnosticSpec 只能是**能力声明**, 不得再长出内容字段。

为什么需要这条守卫 (2026-10-21, 方案 E3):
    DiagnosticSpec 曾有 6 个"内容字段" —— system_prompt / repo_inventory /
    sample_cases / report_templates / report_markers / confidence_markers。
    它们**全部是僵尸字段**: 全项目没有任何一处读它们(真实内容硬编码在
    app/agents/diagnostic_prompt.py 的 IT 文案里)。

    "僵尸字段"是最阴的一类配置腐烂 —— 它看起来是配置, 于是人以为
    "改这里就能改行为", 改了却毫无反应; 而真正生效的那份文案在另一个文件里,
    两份慢慢漂移。加载期没有任何东西会报错, 因为"字段有值"这件事本身没毛病。

    处置是**删字段**, 不是"要求它非空" —— 删掉之后这类僵尸在结构上
    就不可能再出现(没有字段可填)。但删字段不会阻止**下一个人**再加回来,
    所以需要这条守卫: 把"字段集合必须恰为这三个"钉住。

⭐ 为什么要额外守"没有默认值":
    加一个带默认值的字段 = 重新打开僵尸的口子 —— 新字段可以"不填就默认",
    于是又出现"只有 IT 域填了、其他域留空"的情况, 而校验期完全无感。
    一律无默认值 ⇒ 新字段必须被**每一个** profile 显式声明, 加进来的那一刻
    就必须回答"谁读它"。
"""

from __future__ import annotations

import dataclasses

import pytest
from app.domain import get_profile
from app.domain.loader import DomainProfileError, _validate
from app.domain.spec import DiagnosticSpec, DomainProfile

# 期望的字段集合 —— 精确相等, 不是"至少包含"
EXPECTED_FIELDS: frozenset[str] = frozenset({"enabled", "tools", "read_only_tools"})

# E3 之前存在过的 6 个僵尸内容字段 —— 任何一个回来都要红
ZOMBIE_FIELDS: frozenset[str] = frozenset({
    "system_prompt",
    "repo_inventory",
    "sample_cases",
    "report_templates",
    "report_markers",
    "confidence_markers",
})


# ---------------------------------------------------------------- 字段集合

def test_diagnostic_spec_fields_are_exactly_three():
    """字段集合恰为 {enabled, tools, read_only_tools} —— 精确相等"""
    actual = frozenset(f.name for f in dataclasses.fields(DiagnosticSpec))
    assert actual == EXPECTED_FIELDS, (
        f"DiagnosticSpec 字段集合漂移: 期望 {sorted(EXPECTED_FIELDS)}, 实际 {sorted(actual)}。"
        "新增字段必须先回答「谁读它」—— 没人读就是僵尸字段, 会重开 E3 之前的口子"
    )


def test_diagnostic_spec_has_no_zombie_content_field():
    """E3 清掉的 6 个僵尸字段不得复现"""
    actual = frozenset(f.name for f in dataclasses.fields(DiagnosticSpec))
    back = actual & ZOMBIE_FIELDS
    assert not back, (
        f"僵尸内容字段复活: {sorted(back)}。"
        "这些字段全项目无人读取, 真身在 app/agents/diagnostic_prompt.py"
    )


def test_diagnostic_spec_fields_have_no_defaults():
    """一律无默认值 —— 加默认值 = 重新打开僵尸的口子"""
    defaulted = [
        f.name for f in dataclasses.fields(DiagnosticSpec)
        if f.default is not dataclasses.MISSING
        or f.default_factory is not dataclasses.MISSING  # type: ignore[misc]
    ]
    assert not defaulted, (
        f"DiagnosticSpec 的字段 {defaulted} 带默认值 —— "
        "带默认值意味着「可以不填就默认」, 于是又出现「只有 IT 域填了、其他域留空」"
    )


def test_diagnostic_spec_requires_all_three_arguments():
    """无默认值 ⇒ 三个字段都必须显式传"""
    with pytest.raises(TypeError):
        DiagnosticSpec()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        DiagnosticSpec(enabled=True, tools=())  # type: ignore[call-arg]


# ---------------------------------------------------------------- 加载期契约

def test_it_support_diagnostic_declares_real_tools():
    """当前 profile 的诊断能力是真的（工具非空）"""
    profile = get_profile()
    assert profile.diagnostic is not None
    assert profile.diagnostic.enabled is True
    assert profile.diagnostic.tools, "开启诊断却一个工具都不给 = 诊断 Agent 空转"


def test_diagnostic_enabled_with_empty_tools_is_rejected_at_load():
    """开启诊断但 tools 为空 → 加载期就报错, 不允许静默到请求期

    ⭐ 断言必须指向**这一条**校验, 不能只断言"报错里出现过 diagnostic.tools":
      同一份 profile 的**子集校验**报错里也含这串字
      ("diagnostic.read_only_tools 必须是 diagnostic.tools 的子集"),
      而子集校验与 tools 是否为空无关 —— 于是无论怎么变异,
      这条断言都命中, 守卫等于没写。
      实测: 变异脚本里"诊断开启但工具为空的校验被摘掉"这条**没让本守卫变红**。
    """
    profile = get_profile()
    assert profile.diagnostic is not None

    broken = dataclasses.replace(
        profile,
        diagnostic=dataclasses.replace(profile.diagnostic, tools=()),
    )
    with pytest.raises(DomainProfileError) as exc:
        _validate(broken)
    assert "diagnostic.tools 为空" in str(exc.value), (
        f"报错没有指向「诊断开着却没工具」这一条: {exc.value}"
    )


def test_diagnostic_disabled_with_empty_tools_is_allowed():
    """诊断关闭时 tools 为空是合法的（字段无默认值, 但值可以合法为空）

    ⚠️ 要同时清掉各意图的 focus_entity_types —— loader 校验 6 规定
      "声明了追问实体类型就必须开诊断"。留着 focus_entity_types 又关诊断
      本身就不合法, 那条路径由校验 6 守着, 不该由本守卫复述。
    """
    profile = get_profile()
    assert profile.diagnostic is not None

    intents = tuple(
        dataclasses.replace(
            spec,
            role=dataclasses.replace(spec.role, focus_entity_types=()),
        )
        for spec in profile.intents
    )
    ok = dataclasses.replace(
        profile,
        intents=intents,
        diagnostic=dataclasses.replace(profile.diagnostic, enabled=False, tools=()),
    )
    _validate(ok)  # 不抛


# ---------------------------------------------------------------- 关系断言

def test_domain_profile_diagnostic_is_optional():
    """没声明 diagnostic 的域是合法的（该域不走诊断门）"""
    profile = get_profile()
    minimal = DomainProfile(
        name="minimal",
        schema_version=profile.schema_version,
        intents=profile.intents,
        entity_types=profile.entity_types,
        kg=profile.kg,
        transfer=profile.transfer,
        safety=profile.safety,
    )
    assert minimal.diagnostic is None
