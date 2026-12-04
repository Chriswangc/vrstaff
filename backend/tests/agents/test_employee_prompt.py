"""
测试: 虚拟员工的**身份** (app/agents/employee_prompt.py)

为什么这些断言存在
------------------
事故: 用户在员工名册点开「财务专员」, 问"你能干什么", 收到
"我是企业内部知识库助手, 主要帮你处理以下工作相关的事情: 1. 查系统文档
2. 故障排查 ..."。名册卡上明明写着「报销/发票/结算/预算口径」。

两层病因, 各有守卫:

  1. **身份在路由层就丢了** —— 员工工作台的普通聊天没有 task_id,
     route_after_intent 不进员工分支, 整轮走通用 supervisor。
     守卫在 TestEmployeeIdentityReachesTheGraph。
  2. **身份本身是第二份真相源** —— 5 个员工类各写一段 system_prompt 硬编码,
     写完与注册表脱节。守卫在 TestSystemPromptIsNotASecondSource。

只测 public seam (build_system_prompt / render_self_intro / is_self_intro /
route_after_intent), 不测私有实现。
"""

from __future__ import annotations

import pytest
from app.agents.employee_prompt import (
    build_system_prompt,
    is_self_intro,
    render_self_intro,
)
from app.domain.employees import load_employees

ALL_IDS = sorted(load_employees().keys())


# ============================================================
# 自述判定 —— 宁可漏判不可误判
# ============================================================


class TestIsSelfIntro:
    @pytest.mark.parametrize(
        "q",
        [
            "你能干什么",
            "你能帮我做什么",
            "你是谁",
            "你能做哪些事",
            "你会处理报销吗",
            "介绍一下你自己",
            "你会什么",
            "你负责什么",
            "你支持哪些功能",
            "what can you do",
        ],
    )
    def test_true_positives(self, q):
        assert is_self_intro(q) is True, f"「{q}」是问你能干什么, 必须判为自述"

    @pytest.mark.parametrize(
        "q",
        [
            # 关键的反向用例: 这些**含能力词**但不是问"你"。
            # 漏掉自指约束的话, 它们会被答成岗位介绍 —— 技术问题被答成
            # 自我的问题, 用户完全看不出发生了什么, 比不答更难查。
            "这个系统能干什么",
            "VPN客户端能干什么",
            "报销系统支持哪些功能",
            "财务系统负责什么",
            # 正常业务问句
            "报销流程是什么",
            "差旅费标准是多少",
            "VPN 连不上怎么办?",
            "年假怎么请",
            # 边界
            "",
            "   ",
            "你" * 50,  # 超长 → 一定不是自述
        ],
    )
    def test_false_positives(self, q):
        assert is_self_intro(q) is False, f"「{q}」是业务问句, 不能被判成自述"

    def test_length_bound_exists(self):
        """长度上限是防误判的兜底, 删掉它长问句会被能力词命中。"""
        long_q = "你能干什么" + "啊" * 60
        assert is_self_intro(long_q) is False


# ============================================================
# prompt 生成 —— 身份只有一个出处
# ============================================================


class TestSystemPromptIsNotASecondSource:
    def test_prompt_carries_registry_identity(self):
        """prompt 必须**逐字**包含注册表里的姓名与岗位。

        这条断言是本次修复的核心不变量: 名册上是什么, 它自称就是什么。
        只要有人在员工类里重新写死 system_prompt, 这里立刻红。
        """
        for eid, spec in load_employees().items():
            prompt = build_system_prompt(spec)
            assert spec.display_name in prompt, f"{eid} 的 prompt 里没有自己的名字"
            assert spec.description in prompt, f"{eid} 的 prompt 里没有自己的职责"

    def test_prompt_lists_every_capability(self):
        """能力必须**逐条**进 prompt, 不能只写一句"我什么都能干"。"""
        for eid, spec in load_employees().items():
            prompt = build_system_prompt(spec)
            for cap in spec.duties:
                assert cap in prompt, f"{eid} 漏掉了能力项: {cap!r}"

    def test_prompt_never_claims_generic_identity(self):
        """⭐ 反向断言: 事故原句不得出现在任何员工的 prompt 里。

        这是**回归守卫**: 之前 5 段硬编码里就有一模一样的通用人设。
        只断言"包含自己的名字"不够 —— 一段话可以同时既说自己是财务专员,
        又说"我是企业内部知识助手"。
        """
        for eid, spec in load_employees().items():
            prompt = build_system_prompt(spec)
            for banned in ("企业内部知识库助手", "企业内部知识助手", "我是企业内部数字员工"):
                assert banned not in prompt, f"{eid} 的 prompt 仍带通用人设: {banned}"

    def test_prompt_states_handoff_boundary(self):
        """有转交目标的员工, prompt 里必须出现对方的**人名**而不是 id。

        只写 employee_id 对模型没有约束力(它不认识 "hr_assistant" 是谁),
        写 display_name 才是真正的边界说明。
        """
        registry = load_employees()
        for eid, spec in registry.items():
            if not spec.handoff_targets:
                continue
            prompt = build_system_prompt(spec)
            for target in spec.handoff_targets:
                assert registry[target].display_name in prompt, (
                    f"{eid} 的 prompt 没提转交对象 {target} 的人名"
                )

    def test_unbound_employee_is_told_it_cannot_execute(self):
        """没绑 MCP server 的员工必须**如实**说不能实际执行。

        反向方向的风险: 让它看起来什么都能干, 用户就会以为动作真做了。
        降级方向要与失败方向一致 (宁可少说, 不可多说)。
        """
        prompt = build_system_prompt(load_employees()["it_support"])
        assert "没有接入" in prompt

    def test_tool_names_add_execution_clause(self):
        spec = load_employees()["finance"]
        without = build_system_prompt(spec)
        with_tools = build_system_prompt(spec, tool_names=["mcp_finance_submit_reimbursement"])
        assert "必须调用工具" not in without
        assert "必须调用工具" in with_tools
        assert "mcp_finance_submit_reimbursement" in with_tools

    def test_empty_duties_does_not_produce_empty_list(self):
        """能力清单为空时要给出中性兜底, 不能渲染出一个空编号列表。

        守卫防的是: duties 一旦为空, 员工会自称"我可以直接办理:" 然后
        什么都没有 —— 比没有这个段更糟。
        """
        from dataclasses import replace

        spec = replace(load_employees()["finance"], duties=())
        prompt = build_system_prompt(spec)
        assert "我可以直接办理:" in prompt
        assert "1. " in prompt, "空能力时至少要有一条兜底项"


# ============================================================
# 自述渲染 —— 确定性, 不经 LLM
# ============================================================


class TestRenderSelfIntro:
    def test_lists_duties_verbatim(self):
        spec = load_employees()["finance"]
        text = render_self_intro(spec)
        for cap in spec.duties:
            assert cap in text
        assert "我是财务专员" in text

    def test_is_deterministic(self):
        """同一份 spec 渲染两次必须逐字相同 —— 事实不该交给概率组件再生成一次。"""
        spec = load_employees()["sales"]
        assert render_self_intro(spec) == render_self_intro(spec)

    def test_employees_are_visibly_different(self):
        """⭐ 核心回归: 五个员工的���述不得雷同。

        事故形态是"人人都是同一个知识助手"。这条把"不同岗位的自述必须
        可区分"变成可断言的不变量: 取任意两位员工, 自述文本不能相同。
        """
        rendered = {eid: render_self_intro(spec) for eid, spec in load_employees().items()}
        assert len(set(rendered.values())) == len(rendered), (
            f"有员工自述重复了: {rendered}"
        )

    def test_mentions_handoff_partner_by_name(self):
        spec = load_employees()["finance"]
        text = render_self_intro(spec)
        assert load_employees()["hr_assistant"].display_name in text

    def test_latin_initial_name_gets_space(self):
        """「我是IT 服务台」读起来是粘连的; 排版细节, 但它在用户可见首句上。"""
        text = render_self_intro(load_employees()["it_support"])
        assert "我是 IT 服务台" in text


# ============================================================
# 身份必须**进到图里** —— 路由守卫
# ============================================================


class TestEmployeeIdentityReachesTheGraph:
    def test_chat_with_employee_id_routes_to_employee_branch(self):
        """员工工作台**普通闲聊**(无 task_id)也必须走员工分支。

        这是事故的第一层病因。只判 task_id 时, 用户在员工对话框里问
        "你能干什么"整轮退回通用 supervisor, 拿回通用人设。
        """
        from app.graph.supervisor import route_after_intent

        state = {"intent": "general", "current_employee": "finance", "task_id": ""}
        assert route_after_intent(state) == "employee_dispatch"

    def test_blank_employee_id_still_goes_generic(self):
        """通用对话必须一字未变 —— 48 条 Q&A 黄金集走的仍是老路径。"""
        from app.graph.supervisor import route_after_intent

        state = {"intent": "knowledge", "current_employee": "", "task_id": ""}
        assert route_after_intent(state) == "entity_extraction"

    def test_whitespace_employee_id_does_not_trigger(self):
        """"   " 不是一位员工; 用 strip 判, 避免空白串把通用对话拐进员工分支。"""
        from app.graph.supervisor import route_after_intent

        state = {"intent": "knowledge", "current_employee": "   ", "task_id": ""}
        assert route_after_intent(state) == "entity_extraction"

    def test_task_path_still_works_without_employee_id(self):
        """任务派单路径不能因为这次改动而退化。"""
        from app.graph.supervisor import route_after_intent

        state = {"intent": "general", "current_employee": "", "task_id": "T-1"}
        assert route_after_intent(state) == "employee_dispatch"

    def test_initial_state_seeds_current_employee(self):
        from app.graph.state import create_initial_state

        state = create_initial_state(
            user_message="你能干什么", conversation_id="c1", employee_id="finance"
        )
        assert state["current_employee"] == "finance"

    def test_initial_state_clears_employee_each_turn(self):
        """不带 employee_id 的轮次必须把受理人**清空**。

        否则先在员工工作台问过一轮, 再切到通用对话, 身份会从 checkpoint
        残留下来 —— 通用对话被上一位的员工接管。
        """
        from app.graph.state import create_initial_state

        state = create_initial_state(user_message="VPN?", conversation_id="c1")
        assert state["current_employee"] == ""


# ============================================================
# 员工类的身份来自注册表
# ============================================================


class TestEmployeeAgentUsesRegistryIdentity:
    def test_system_prompt_is_generated_not_hardcoded(self):
        """system_prompt 必须是 property。

        子类若写 `system_prompt = "..."` 会**遮蔽**基类的 property, 身份
        就又变回第二份真相源了。断言它是 property, 挡的正是这个遮蔽。
        """
        from app.agents.employees import _EMPLOYEE_INSTANCES, BaseEmployeeAgent

        assert isinstance(
            BaseEmployeeAgent.__dict__.get("system_prompt"), property
        ), "BaseEmployeeAgent.system_prompt 必须是 property, 不能是普通类属性"

        for inst in _EMPLOYEE_INSTANCES.values():
            assert "system_prompt" not in type(inst).__dict__, (
                f"{type(inst).__name__} 又写死了 system_prompt, 会遮蔽基类的 identity 生成"
            )

    def test_every_employee_answers_with_its_own_name(self):
        from app.agents.employees import _EMPLOYEE_INSTANCES

        for eid, inst in _EMPLOYEE_INSTANCES.items():
            spec = inst.spec
            assert spec.display_name in inst.system_prompt, f"{eid} 的 prompt 认不出自己"

    def test_all_employees_can_describe_duties(self):
        """⭐ 每个上岗员工都必须有非空 duties。

        没有它, 员工答不出自己能干什么 —— 而这正是被报上来的症状本身。
        加载期不拦 (profile 派生路径的文案归 DomainProfile), 所以在这里拦。
        """
        for eid, spec in load_employees().items():
            assert spec.duties, f"{eid} 没有 duties —— 它答不出自己能干什么"
            for cap in spec.duties:
                assert cap.strip(), f"{eid} 有空白的能力项"
