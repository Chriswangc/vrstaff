"""
守卫: 意图边界口径必须在**三处**一致, 且与 specs/agents-spec.md 对齐。

================================================================
守的是什么
================================================================
    2026-10-21 实测: 黄金集意图准确率长期停在 79.2%, 而 95% 门禁
    **自 v0.1 起从未通过过**。逐条查因的结论不是"模型不行", 而是
    **profile 的意图措辞偏离了本仓库的 SDD 规约**:

      specs/agents-spec.md 写的是:
        · 知识管家 —— "能对比不同系统的职责边界(订单中心 vs 支付网关的分工)"
        · 业务专家 —— "讲解订单支付、权限申请、灰度发布等业务流程及对应的运维制度"
        · 工单专员 —— "工单提交渠道、进度查询、时效说明、升级引导"

      而 profile 当时写的是:
        · knowledge 描述行含 "权限申请"  → G012「权限申请流程」被判 knowledge
        · knowledge few_shot "限流阈值怎么配置？→knowledge" → G016 的模板
        · INTENT_NOTES "系统功能/配置/文档 → knowledge" → 同上
        · knowledge 侧**没有**"职责分工"锚点 → G004 被判 business
        · BOUNDARY_SECTION "主语是操作(申请权限/配置/发布)→knowledge"
          与 INTENT_NOTES **自相矛盾**, 且与规约相反

    ⭐ 更要命的是: **同一口径散在三处**, 少改一处就还是打架 ——
      1. 图内 intent prompt: prompt_description_line / few_shots /
         intent_boundary_section / intent_notes
      2. supervisor 派单口径: routing_desc (bind_tools 的 docstring +
         派单规则行) —— 它决定**哪个 agent 真的去干活**
      3. 判定层: criteria + intent_instructions (System One, 当前关闭)

    实测多轮 A/B (3 轮 x 48 条, 同 prompt 连跑噪声约 ±1 条):
        旧措辞 38/38/37 → 多数票 38/48 = 79.2%
        只改 BOUNDARY_SECTION → **5 条一条没修好**, 反而 break 2 条
        三处按规约一起改 → 44/43/43 → 多数票 44/48 = 91.7%(非对抗 44/44)

================================================================
所以本守卫断言
================================================================
    · 三套口径(routing_desc / prompt_description_line / criteria)
      必须都带上该意图的**规约锚点**
    · 已知的**旧锚点**不得回归(它们就是把用例钉死在 knowledge 的元凶)
    · few_shots 必须**按意图归位**(历史上 business 的示例错挂在 knowledge 下)
    · few_shots 不得逐字使用金标原题(那是对着评测面调参)
"""

from __future__ import annotations

import json
import pathlib

import pytest
from app.domain import get_profile

REPO = pathlib.Path(__file__).resolve().parents[3]
GOLDEN = REPO / "specs" / "evaluation-golden-set.json"


# ============================================================
# ① 三套口径一致: 每个意图的规约锚点必须三处都在
# ============================================================

#: 每个意图在**三套口径**里都必须出现的锚点(取自 specs/agents-spec.md)
REQUIRED_ANCHORS: dict[str, tuple[str, ...]] = {
    "knowledge": ("职责分工",),
    "business": ("权限申请流程", "灰度发布流程", "发布管理制度", "告警规则"),
    "claim": ("工单处理时效", "工单提交渠道"),
}

#: 已知的旧锚点 —— 它们就是把用例钉死在 knowledge 的元凶, 不得回归
FORBIDDEN_ANCHORS: dict[str, tuple[str, ...]] = {
    # knowledge 侧的旧描述把"权限申请"和"配置方式"抢过来了
    "knowledge": ("权限申请", "配置方式"),
    # business 侧旧描述不含任何制度/流程锚点
    "business": (),
}


@pytest.fixture(scope="module")
def profile():
    return get_profile()


def _specs(profile):
    return {spec.id: spec for spec in profile.intents}


class TestThreeChannelsAgree:
    """同一口径散在三处, 少改一处就还是打架。"""

    @pytest.mark.parametrize("channel", ["routing_desc", "prompt_description_line", "criteria"])
    def test_required_anchor_present(self, profile, channel):
        specs = _specs(profile)
        for intent_id, anchors in REQUIRED_ANCHORS.items():
            text = getattr(specs[intent_id], channel)
            for anchor in anchors:
                assert anchor in text, (
                    f"{intent_id}.{channel} 缺少规约锚点 {anchor!r}\n"
                    f"  实际: {text}\n"
                    f"  依据: specs/agents-spec.md 的 Agent 职责定义"
                )

    @pytest.mark.parametrize("channel", ["routing_desc", "prompt_description_line", "criteria"])
    def test_forbidden_anchor_absent(self, profile, channel):
        specs = _specs(profile)
        for intent_id, anchors in FORBIDDEN_ANCHORS.items():
            text = getattr(specs[intent_id], channel)
            for anchor in anchors:
                assert anchor not in text, (
                    f"{intent_id}.{channel} 又出现了旧锚点 {anchor!r}\n"
                    f"  实际: {text}\n"
                    f"  后果: 「权限申请流程」「告警规则怎么配置」会被判成 knowledge"
                )

    def test_boundary_section_follows_spec(self, profile):
        section = profile.intent_boundary_section
        assert "系统的事实" in section, "边界小节必须以'系统的事实'定义 knowledge"
        assert "流程与制度" in section, "边界小节必须以'流程与制度'定义 business"
        # 旧措辞: "涉及'流程'且主语是操作(申请权限/配置/发布)→ knowledge"
        assert "主语是操作" not in section, (
            "旧的主语判据不得回归 —— 它把规约点名的三个流程用例全部判给了 knowledge"
        )

    def test_notes_agree_with_boundary_section(self, profile):
        notes = "\n".join(profile.intent_notes)
        assert "流程怎么走/制度怎么规定/规则怎么配置" in notes, (
            "## 注意 小节必须与边界小节同口径 —— 2026-10-21 之前这两处自相矛盾"
        )
        assert "系统功能/配置/文档 → knowledge" not in notes, (
            "旧措辞不得回归: 无条件把'配置'判给 knowledge, 与规约相反"
        )


# ============================================================
# ② few_shots 必须按意图归位
# ============================================================


class TestFewShotsAttribution:
    def test_shot_target_matches_owning_intent(self, profile):
        for spec in profile.intents:
            for shot in spec.few_shots:
                assert "→" in shot, f"分类示例必须写明判定依据: {shot!r}"
                target = shot.rsplit("→", 1)[-1].strip()
                assert target == spec.id, (
                    f"分类示例错位: {shot!r} 挂在 {spec.id} 下, 但标的是 {target!r}\n"
                    f"  后果: prompt 里同一条示例教了错误的归类"
                )

    def test_no_golden_question_leaks_into_few_shots(self, profile):
        """few_shots 用金标原题 = 对着评测面调参, 测出的准确率是过拟合。"""
        data = json.loads(GOLDEN.read_text(encoding="utf-8"))
        gs = data["golden_set"]
        cases = gs["cases"] if isinstance(gs, dict) else gs
        golden_qs = {c["question"].strip() for c in cases}
        # 通用问候语天然会撞车, 且不携带任何判别信息 —— 豁免
        generic = {"你好"}
        for spec in profile.intents:
            for shot in spec.few_shots:
                q = shot.split("→")[0].strip().strip('"')
                if q in generic:
                    continue
                assert q not in golden_qs, (
                    f"few_shots 用了金标原题: {q!r} —— 这是泄漏评测面, "
                    f"之后的意图准确率都不可信"
                )


# ============================================================
# ③ 三套口径的锚点集合必须**彼此一致**(不是各写各的)
# ============================================================


class TestAnchorSetsAgreeAcrossChannels:
    @pytest.mark.parametrize("intent_id", sorted(REQUIRED_ANCHORS))
    def test_same_anchors_in_all_three(self, profile, intent_id):
        specs = _specs(profile)
        spec = specs[intent_id]
        anchors = REQUIRED_ANCHORS[intent_id]
        for channel in ("routing_desc", "prompt_description_line", "criteria"):
            text = getattr(spec, channel)
            missing = [a for a in anchors if a not in text]
            assert not missing, (
                f"{intent_id}.{channel} 少了锚点 {missing}\n"
                f"  三套口径必须讲同一件事: 图内 prompt 判对了, "
                f"supervisor 派单口径没跟上 → 派错 agent"
            )
