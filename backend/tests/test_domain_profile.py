"""
================================================================
test_domain_profile.py — DomainProfile 契约与「IT 域逐字节保兼容」
================================================================
两类用例, 分工明确（计划 Q8 决策 C）:
  A. **常量 fixture**（tests/fixtures/it_support_baseline.py）
     → 逐字段断言 profile == 重构前的字面量。这是"逐字节保兼容"的真实证据。
  B. **结构性质**
     → §4.2 全部启动期校验项各有一条负例, 以及 profile 派生出的下游表
        与 fixture 一致。

⚠️ 这里的断言**不读新 profile 再和自己比**（那是自证, 恒成立）:
   期望值全部来自 fixtures/it_support_baseline.py, 那里冻结的是
   **重构前源码里的字面量**。
================================================================
"""

import dataclasses

import pytest
from app.domain import get_profile
from app.domain.loader import (
    DomainProfileError,
    _validate,
)
from app.domain.loader import (
    get_profile as loader_get_profile,
)
from app.domain.spec import DomainProfile

from tests.fixtures import it_support_baseline as BASE


@pytest.fixture
def profile():
    return get_profile()


# ============================================================
# A. 逐字节保兼容: profile == 重构前字面量
# ============================================================

def test_profile_identity(profile):
    assert profile.name == "it_support"
    assert profile.schema_version == 1
    assert profile.intent_ids == BASE.INTENT_IDS


def test_role_map_matches_baseline(profile):
    actual = {
        spec.id: {
            "name": spec.role.name,
            "badge": spec.role.badge,
            "color": spec.role.color,
        }
        for spec in profile.intents
    }
    assert actual == BASE.ROLE_MAP


def test_step_info_matches_baseline(profile):
    actual = {
        node: {"label": label, "desc": desc}
        for node, (label, desc) in profile.steps.items()
    }
    for spec in profile.intents:
        if spec.node and spec.role.step_label:
            actual.setdefault(
                spec.node,
                {"label": spec.role.step_label, "desc": spec.role.step_desc},
            )
    assert actual == BASE.STEP_INFO


def test_agent_labels_match_baseline(profile):
    actual = {
        spec.node: spec.role.agent_label
        for spec in profile.intents
        if spec.node and spec.role.agent_label
    }
    actual.update({
        "direct": "主管直答",  # 2026-10-26: supervisor 是「主管」
        "safety_compliance": "安全合规",
        "answer_fusion": "组织回复",
    })
    assert actual == BASE.AGENT_LABELS


def test_answer_stream_nodes_match_baseline(profile):
    assert set(profile.answer_stream_nodes) == BASE.ANSWER_STREAM_NODES


def test_tool_and_intent_routing_match_baseline(profile):
    tool_to_node = {
        spec.tool_name: spec.node
        for spec in profile.intents
        if spec.tool_name and spec.node
    }
    intent_to_node = {
        spec.id: spec.node for spec in profile.intents if spec.node
    }
    assert tool_to_node == BASE.TOOL_TO_NODE
    assert intent_to_node == BASE.INTENT_TO_NODE


def test_intent_criteria_match_baseline(profile):
    actual = {spec.id: spec.criteria for spec in profile.intents}
    assert actual == BASE.INTENT_CRITERIA


def test_safety_text_matches_baseline(profile):
    s = profile.safety
    assert s.disclaimer == BASE.DISCLAIMER
    assert s.ticket_timeline_notice == BASE.TICKET_TIMELINE_NOTICE
    assert s.privacy_notice == BASE.PRIVACY_NOTICE
    assert s.confidential_notice == BASE.CONFIDENTIAL_NOTICE
    assert list(s.transfer_keywords) == BASE.TRANSFER_KEYWORDS
    assert list(s.confidential_keywords) == BASE.CONFIDENTIAL_KEYWORDS


def test_transfer_spec_matches_baseline(profile):
    t = profile.transfer
    assert dict(t.groups) == BASE.TRANSFER_HANDOFF
    assert t.hotline == BASE.HOTLINE
    assert t.hours == BASE.HOURS
    # 下一步必须含热线 —— 转交后不给可执行下一步等于把对话断在半路
    assert BASE.HOTLINE in t.next_steps


def test_fusion_priority_matches_baseline(profile):
    assert tuple(profile.fusion_priority) == BASE.FUSION_PRIORITY


def test_kg_spec_matches_baseline(profile):
    assert dict(profile.kg.node_labels) == BASE.NODE_LABELS
    assert tuple(profile.kg.relations) == BASE.RELATIONS


def test_entity_types_match_baseline(profile):
    types = tuple(et.type for et in profile.entity_types)
    assert types == BASE.ENTITY_TYPES
    # 实体类型 → 图谱标签的映射（entity_linker 的 type_to_label 来源）
    actual = {et.type: et.kg_label for et in profile.entity_types}
    for et_type, label in actual.items():
        assert BASE.ENTITY_TYPE_TO_LABEL[et_type] == label


def test_diagnostic_capability_declared(profile):
    assert profile.diagnostic is not None
    assert profile.diagnostic.enabled is True
    assert len(profile.diagnostic.tools) == 8, "诊断取证 8 件套"


def test_diagnostic_tools_are_really_registered(profile):
    """⚠️ 回归: profile 曾写着 8 个**全部不存在**的工具名

    写的是 log_analyzer / code_search / metric_query 之类"看起来像"的名字,
    真实注册名是 search_log_tool / search_code_tool / query_db_tool。
    没有任何东西报错 —— 直到运行期真调用工具才炸。
    这条断言把"僵尸配置"变成启动期失败。
    """
    from app.agents.tools.registry import builtin_tools

    actual = {t.name for t in builtin_tools()}
    declared = set(profile.diagnostic.tools)
    assert declared <= actual, (
        f"profile 声明了未注册的工具: {sorted(declared - actual)}；"
        f"实际注册: {sorted(actual)}"
    )
    # 诊断工具集 ∪ KB 工具 = builtin 全集（IT 域声明 8 + 1）
    assert len(declared | {"search_knowledge_tool"}) == len(actual) == 9


def test_diagnostic_read_only_is_subset_and_matches_judgment(profile):
    """只读白名单必须与判定层一致且是子集（判定调度的安全边界）"""
    from app.agents.judgment.tool_dispatch import READ_ONLY_TOOLS

    declared = set(profile.diagnostic.read_only_tools)
    assert declared <= set(profile.diagnostic.tools)
    assert declared == set(READ_ONLY_TOOLS), (
        f"profile 的只读工具集与 judgment/tool_dispatch.READ_ONLY_TOOLS 漂移: "
        f"{sorted(declared)} vs {sorted(READ_ONLY_TOOLS)}"
    )


# ============================================================
# B. 下游消费方确实读到了 profile（不是各自还留着一份）
# ============================================================

def test_chat_derives_its_tables_from_profile():
    """api/chat.py 的 4 张表必须与 profile 一致（证明它们是派生而非副本）"""
    from app.api import chat
    from app.domain import get_profile

    p = get_profile()
    assert chat.ROLE_MAP == {
        s.id: {"name": s.role.name, "badge": s.role.badge, "color": s.role.color}
        for s in p.intents
    }
    assert chat.ANSWER_STREAM_NODES == set(p.answer_stream_nodes)
    assert chat._AGENT_LABELS["troubleshooting"] == "IT 工程师"
    assert chat.ROLE_MAP["troubleshoot"]["name"] == "IT工程师"


def test_safety_constants_come_from_profile():
    from app.agents import safety
    from app.domain import get_profile

    p = get_profile()
    assert safety.DISCLAIMER == p.safety.disclaimer
    assert safety.TRANSFER_HANDOFF == dict(p.transfer.groups)
    assert safety.TRANSFER_KEYWORDS == list(p.safety.transfer_keywords)


def test_supervisor_tools_come_from_profile():
    from app.domain import get_profile
    from app.graph import supervisor

    p = get_profile()
    assert [t.name for t in supervisor.SUPERVISOR_AGENT_TOOLS] == list(
        BASE.TOOL_TO_NODE
    )
    assert supervisor.TOOL_TO_NODE == {
        s.tool_name: s.node for s in p.intents if s.tool_name
    }


def test_fusion_uses_profile_priority():
    from app.agents import fusion
    from app.domain import get_profile

    assert fusion._PROFILE.fusion_priority == get_profile().fusion_priority
    assert "6000" in fusion._PROFILE.transfer.handoff_text


def test_no_second_source_of_truth_in_intent_modules():
    """intent / judgment / entity 三处必须同源

    这是 PR-3 要消灭的那个问题的**直接证据**: 6 个意图此前被独立写死 8 份。
    """
    from app.agents import entity, intent
    from app.agents.judgment import intent as j_intent
    from app.domain import get_profile

    p = get_profile()
    assert intent.VALID_INTENTS == j_intent.VALID_INTENTS == set(p.intent_ids)
    assert set(j_intent.INTENT_CRITERIA) == set(p.intent_ids)
    assert set(entity.VALID_ENTITY_TYPES) == {e.type for e in p.entity_types}


def test_prompts_are_built_from_profile():
    """两个 prompt 必须含 profile 注入的锚点（证明不是照抄的静态字符串）"""
    from app.agents.entity import ENTITY_SYSTEM_PROMPT
    from app.agents.intent import INTENT_SYSTEM_PROMPT
    from app.domain import get_profile

    p = get_profile()
    for spec in p.intents:
        assert spec.id in INTENT_SYSTEM_PROMPT, f"prompt 缺意图 {spec.id}"
    assert "→ knowledge" in INTENT_SYSTEM_PROMPT
    assert "→ business" in INTENT_SYSTEM_PROMPT
    for et in p.entity_types:
        assert et.type in ENTITY_SYSTEM_PROMPT, f"prompt 缺实体类型 {et.type}"


# ============================================================
# B2. ⭐ prompt 逐字节锚点
# ============================================================
#
# 常量逐字节保兼容不够: prompt 是整条链路里最大的一块行为面, 而意图准确率
# 对它的措辞敏感。PR-3 曾把"## 意图类别"换成判定模型那套冒号写法、
# 并把 knowledge/business 边界小节压成散文 —— 两者"语义没变", 但恰好改在
# 已知的脆弱区(边界用例 G004 长期被判成 business, 见 data/eval_reports/)。
# 冻结全文让任何措辞改动都必须显式更新基线并说明理由。

def test_intent_prompt_is_byte_identical_to_baseline():
    from app.agents.intent import INTENT_SYSTEM_PROMPT

    assert INTENT_SYSTEM_PROMPT == BASE.INTENT_SYSTEM_PROMPT, (
        "意图 prompt 与重构前不一致。改动前请先确认：这会改变意图分类行为, "
        "而 IT 域的承诺是逐字节保兼容(Q4)。若确有必要, 同步更新 "
        "tests/fixtures/it_support_baseline.py 并写清理由。"
    )


def test_entity_prompt_key_sections_unchanged():
    from app.agents.entity import ENTITY_SYSTEM_PROMPT

    assert ENTITY_SYSTEM_PROMPT.startswith(BASE.ENTITY_SYSTEM_PROMPT_PREFIX)
    assert ENTITY_SYSTEM_PROMPT.endswith(BASE.ENTITY_SYSTEM_PROMPT_SUFFIX)


def test_prompt_description_lines_differ_from_judgment_criteria(profile):
    """prompt 措辞与判定 criteria 是**两套**字面量, 不许被合并成一套

    它们语义相同但分别面向 DeepSeek 与判定模型。合并会改动 prompt 措辞,
    而这个措辞是已知的脆弱点。分开存才能各自按原文冻结。
    """
    for spec in profile.intents:
        assert spec.prompt_description_line, f"{spec.id} 缺 prompt 描述行"
        assert spec.prompt_description_line != spec.criteria, (
            f"{spec.id} 的 prompt 描述行与 criteria 相同 —— "
            "说明有人把它们统一了, 那会改变 prompt 措辞"
        )


# ============================================================
# B3. 空态展示文案（推荐词 + 欢迎语）
# ============================================================

def test_every_subagent_backed_intent_has_a_sample_question(profile):
    """有 node 的意图必须给出可答的引导问题

    node 非空 = 有 subagent 承接 = 这个问题问得出来。
    loader 保证"漏填就启动失败", 这条测试把同一个不变式在 profile 层再钉一次,
    使得"哪天有人注释掉 loader 里的校验"也会立刻暴露。
    """
    for spec in profile.intents:
        if spec.node:
            assert spec.sample_question.strip(), (
                f"意图 {spec.id!r} 有节点 {spec.node!r} 却没有 sample_question —— "
                "空态会少一条引导"
            )


def test_short_circuit_intents_need_no_sample_question(profile):
    """短路意图不要求 sample_question（它们是"不该被推荐"的意图）"""
    for spec in profile.intents:
        if not spec.node:
            assert spec.short_circuit, (
                f"意图 {spec.id!r} 既无 node 也无 short_circuit —— "
                "它既不会被推荐, 也不会被路由到"
            )


def test_welcome_fields_present(profile):
    assert profile.welcome_title.strip()
    assert profile.welcome_description.strip()


def test_sample_questions_are_domain_covered_not_single_flavoured(profile):
    """⚠️ 回归守卫: 曾经的空态 4 条推荐里 3 条是"故障排查"

    现在必须每个 subagent 意图各一条, 且**互不重复**。这条锁住的是
    "空态看起来又变成单一场景助手"这件事 —— 它不会报错, 只会被当成口味问题。
    """
    questions = [s.sample_question for s in profile.intents if s.node]
    assert len(questions) == len(set(questions)), "推荐词重复"

    per_intent = {s.id: s.sample_question for s in profile.intents if s.node}
    assert set(per_intent) == {"knowledge", "business", "troubleshoot", "claim"}
    # 故障类最多占一条（IT 域共 4 条）
    fault_like = [q for q in questions if "故障" in q or "报错" in q]
    assert len(fault_like) <= 1, (
        f"故障类推荐词占了 {len(fault_like)}/4 条 —— "
        f"空态又变成了'故障排查助手'：{questions}"
    )


# ============================================================
# C. 启动期校验: §4.2 每一项一条负例
# ============================================================

def _mutate(**changes) -> DomainProfile:
    """基于真实 profile 造一个"只坏了一处"的副本"""
    p = get_profile()
    fields = {
        f.name: getattr(p, f.name) for f in dataclasses.fields(p)
    }
    fields.update(changes)
    return DomainProfile(**fields)


def test_valid_profile_passes():
    _validate(get_profile())   # 不抛即通过


def test_rejects_duplicate_intent_id(profile):
    dup = (*profile.intents, profile.intents[0])
    with pytest.raises(DomainProfileError, match="意图 id 重复"):
        _validate(_mutate(intents=dup))


def test_rejects_node_outside_graph_whitelist(profile):
    import dataclasses as dc

    bad = dc.replace(profile.intents[0], node="no_such_node")
    with pytest.raises(DomainProfileError, match="不在图节点白名单"):
        _validate(_mutate(intents=(bad, *profile.intents[1:])))


def test_rejects_entity_label_not_in_kg(profile):
    import dataclasses as dc

    et = dc.replace(profile.entity_types[0], kg_label="Ghost")
    with pytest.raises(DomainProfileError, match="连不上图谱"):
        _validate(_mutate(entity_types=(et, *profile.entity_types[1:])))


def test_rejects_disclaimer_missing_eval_keyword(profile):
    import dataclasses as dc

    safety = dc.replace(profile.safety, disclaimer="随便写点什么")
    with pytest.raises(DomainProfileError, match="评估门禁"):
        _validate(_mutate(safety=safety))


def test_rejects_focus_entity_types_without_diagnostic(profile):
    with pytest.raises(DomainProfileError, match="focus_entity_types"):
        _validate(_mutate(diagnostic=None))


def test_rejects_transfer_group_for_unknown_intent(profile):
    import dataclasses as dc

    groups = {**profile.transfer.groups, "ghost_intent": "某组"}
    transfer = dc.replace(profile.transfer, groups=groups)
    with pytest.raises(DomainProfileError, match="未声明的意图"):
        _validate(_mutate(transfer=transfer))


def test_rejects_empty_fusion_priority(profile):
    with pytest.raises(DomainProfileError, match="fusion_priority"):
        _validate(_mutate(fusion_priority=()))


def test_rejects_node_without_tool_name(profile):
    """有节点却没有派单工具 → LLM 只能靠静态降级, 与设计意图不符"""
    import dataclasses as dc

    bad = dc.replace(profile.intents[0], tool_name=None)
    with pytest.raises(DomainProfileError, match="同时有或同时无"):
        _validate(_mutate(intents=(bad, *profile.intents[1:])))


def test_rejects_missing_no_result_text(profile):
    """业务节点缺无结果兜底话术 → 检索无结果时给用户一个空回答"""
    import dataclasses as dc

    role = dc.replace(profile.intents[0].role, no_result_text="")
    bad = dc.replace(profile.intents[0], role=role)
    with pytest.raises(DomainProfileError, match="no_result_text"):
        _validate(_mutate(intents=(bad, *profile.intents[1:])))


def test_rejects_missing_sample_question(profile):
    """⚠️ 负例: 有节点却没填引导问题 → 必须在**启动期**失败

    漏掉这条校验的话, 换域时少写一个 sample_question 不会有任何提示,
    只会在界面上表现为"推荐少了一条" —— 而推荐少一条几乎没人会报 bug。
    这正是 AGENTS.md §8.2 说的"不能验证的配置字段等于没写"。
    """
    import dataclasses as dc

    bad = dc.replace(profile.intents[0], sample_question="")
    with pytest.raises(DomainProfileError, match="sample_question") as exc:
        _validate(_mutate(intents=(bad, *profile.intents[1:])))
    # 报错必须点名是哪个意图, 否则换域的人不知道去改哪
    assert profile.intents[0].id in str(exc.value)


def test_rejects_blank_sample_question(profile):
    """纯空白也要拒绝 —— strip 后为空即视为未填"""
    import dataclasses as dc

    bad = dc.replace(profile.intents[0], sample_question="   ")
    with pytest.raises(DomainProfileError, match="sample_question"):
        _validate(_mutate(intents=(bad, *profile.intents[1:])))


def test_rejects_blank_welcome_fields(profile):
    """欢迎语是空态唯一的"这套系统能干什么"说明, 不允许为空"""
    with pytest.raises(DomainProfileError, match="welcome_title"):
        _validate(_mutate(welcome_title="  "))
    with pytest.raises(DomainProfileError, match="welcome_description"):
        _validate(_mutate(welcome_description=""))


# ============================================================
# D. fail fast：配置错误 = 启动失败，不回落默认值
# ============================================================

def test_unknown_profile_name_raises(monkeypatch):
    # ⚠️ 必须在测试体内 import: conftest._reset_app_modules 每个测试前后清空
    #    sys.modules 里的 app.*, 于是收集期导入的 DomainProfileError 与
    #    运行期 loader 抛出的**不是同一个类对象**, pytest.raises 匹配不上
    #    （报错会长得一模一样，却"接不住"）。
    from app.config import settings
    from app.domain import loader

    error_type = loader.DomainProfileError

    loader.reset_cache()
    monkeypatch.setattr(settings, "DOMAIN_PROFILE", "no_such_domain")
    try:
        with pytest.raises(error_type, match="无法导入 domain profile"):
            loader.get_profile()
    finally:
        loader.reset_cache()


def test_profile_is_singleton(profile):
    """单例: 请求期不得各自造一份（否则改一个字段只影响部分会话）"""
    assert loader_get_profile() is get_profile()
