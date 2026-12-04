"""
================================================================
模块名: test_hop_primary_priority_guard.py
作用: 回环第二跳的产出必须成为主答案 —— 且不得让合规声明出现两次
级别: L0 单元测试
对应 SPEC: AGENTS.md「编排深化」回环不变量 + D5 分层融合
================================================================

人工决策（2026-10-21）:「第二跳产出优先于静态优先级」。

缺陷背景:
    fusion 的主答案按**静态** fusion_priority 选 (business > knowledge > …),
    于是回环第二跳会出现:

        hop1 = business_agent  → 写 "business"
        hop2 = knowledge_agent → 写 "knowledge"
        → 主答案仍是 hop1 那条

    两个后果:
      ① 新信息让位: 第二跳只能作为"补充要点"并进去, 而合并提示词写的是
         "若与主答案冲突, 以主答案为准" → 冲突时**新信息被丢弃**;
      ② ⭐ 升级信号不随跳推进: 安全层的回环判据读的是主答案(=hop1 那条),
         重算一遍"还是没引用" → 下一跳拿到的还是同一个信号 → 再跳也是白跳。

⭐ 本文件还守住一个**连带坑**（D-3 引入的风险）:
    上一跳的答案过了安全层, 它的免责声明已经写进 agent_outputs;
    现在它降级成"补充要点", 若不摘掉提示段就直接并进去 →
    最终答案里声明出现**两次**。多一次是噪音, 少一次是红线 —— 两者都不能有。
"""

import pytest


def _state(agent_outputs: dict, dispatch_log: list, **extra) -> dict:
    state = {
        "messages": [],
        "intent": "business",
        "agent_outputs": dict(agent_outputs),
        "dispatch_log": list(dispatch_log),
        "safety_checks": {},
        "degradations": [],
        "citations": [],
        "retrieval_results": {},
        "task_id": "",
        "current_employee": "",
        "requested_employee": "",
        "handoff_hops": 0,
        "status": "EXECUTING",
        "permitted_doc_ids": [],
        "user_id": "u1",
        "user_roles": [],
    }
    state.update(extra)
    return state


def _produce(node: str, key: str, hop: int) -> dict:
    return {"type": "produce", "node": node, "output_key": key, "hop": hop}


def _escalation(hop: int) -> dict:
    return {"type": "escalation", "decision": "escalate", "reason": "no_citation_with_evidence",
            "hop": hop}


def _two_hop_state():
    return _state(
        {"business": "第一跳的业务答案", "knowledge": "第二跳的知识答案"},
        [
            _produce("business_agent", "business", 1),
            _escalation(1),
            _produce("knowledge_agent", "knowledge", 2),
        ],
    )


# ============================================================
# ① 纯函数层: 本跳产出优先
# ============================================================

class TestSelectPrimaryForState:
    def test_current_hop_output_wins_over_static_priority(self):
        """第二跳的产出必须成为主答案, 不看静态优先级。"""
        from app.agents.fusion import select_primary_for_state

        key, text = select_primary_for_state(_two_hop_state())
        assert key == "knowledge", f"主答案应是本跳产出, 实际: {key}"
        assert text == "第二跳的知识答案"

    def test_falls_back_to_static_priority_without_produce_records(self):
        """本跳没有产出记录时退回静态优先级(直接调 fusion 的场景)。"""
        from app.agents.fusion import select_primary_for_state

        state = _state({"business": "B", "knowledge": "K"}, [])
        key, _ = select_primary_for_state(state)
        assert key == "business", f"无产出记录时应走静态优先级, 实际: {key}"

    def test_same_key_overwritten_keeps_that_key(self):
        """同一 output_key 被覆盖时(员工复用键)行为不变。"""
        from app.agents.fusion import select_primary_for_state

        state = _state(
            {"knowledge": "接手员工的答案"},
            [
                _produce("it_support_employee", "knowledge", 1),
                _escalation(1),
                _produce("finance_employee", "knowledge", 2),
            ],
        )
        key, text = select_primary_for_state(state)
        assert key == "knowledge"
        assert text == "接手员工的答案"

    def test_first_hop_only_uses_its_own_output(self):
        """单跳时主答案就是那一跳的产出。"""
        from app.agents.fusion import select_primary_for_state

        state = _state(
            {"business": "B"},
            [_produce("business_agent", "business", 1)],
        )
        key, _ = select_primary_for_state(state)
        assert key == "business"


# ============================================================
# ② 安全层: 规则作用在**本跳**的答案上
# ============================================================

class TestSafetyAppliesToCurrentHop:
    def test_disclaimer_goes_to_current_hop_answer(self):
        """⭐ 核心: 规则 1~4 必须作用在本跳答案上, 不是上一跳那条。

        否则: 上一跳的答案被加上声明(它早就加过一次), 本跳的新答案
        **一条声明都没有** —— 而 fusion 选中的正是本跳这条 →
        对外答案没有合规声明(这正是 2026-10-21 那次覆盖率掉到 89.6% 的形态)。
        """
        from app.agents.safety import DISCLAIMER, SafetyComplianceAgent

        out = SafetyComplianceAgent()(_two_hop_state())
        outputs = out.get("agent_outputs") or {}

        assert DISCLAIMER in (outputs.get("knowledge") or ""), (
            "本跳答案没有被加上合规声明 —— 规则作用在了错误的键上"
        )
        assert DISCLAIMER not in (outputs.get("business") or ""), (
            "上一跳的答案被重复加了声明"
        )


# ============================================================
# ③ 融合层: 主答案是本跳产出 + 声明不重复
# ============================================================

class TestFusionUsesCurrentHopAsPrimary:
    @pytest.fixture
    def merge_stub(self, monkeypatch):
        """打桩合并 LLM: 原样回显主答案, 并记录提示词。"""
        import app.utils.llm as llm_mod

        class _Resp:
            def __init__(self, content):
                self.content = content

        calls: list[str] = []

        def _fake_chat_invoke(model, messages, *, node="", **kwargs):
            # ⚠️ 只取 **HumanMessage**: system 提示词里也含"【主答案】""【补充要点】"
            #   这两个词(硬性要求那几条), 按整段文本切分会切在 system 里 ——
            #   症状是"断言说主答案不对, 其实是我的桩切错了位置"。
            human = str(getattr(messages[-1], "content", "") or "")
            calls.append(human)
            # 桩要**忠实还原合并行为**: 主答案与补充要点都保留(只是不做自然语言润色)。
            # 只回显主答案的话, "补充要点里带着上一跳的声明"这个缺陷根本不会显形。
            body = human.split("【主答案】", 1)[-1].split("【补充要点】")[0].strip()
            supp = human.split("【补充要点】", 1)[-1].strip()
            return _Resp(body + ("\n" + supp if supp else ""))

        monkeypatch.setattr(llm_mod, "chat_invoke", _fake_chat_invoke)
        monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: object())
        return calls

    def test_merge_prompt_uses_current_hop_as_primary(self, merge_stub):
        """合并提示词里的【主答案】必须是本跳产出。"""
        from app.agents.fusion import AnswerFusionAgent

        AnswerFusionAgent()(_two_hop_state())

        assert merge_stub, "合并 LLM 没被调用"
        prompt = merge_stub[-1]
        assert "第二跳的知识答案" in prompt.split("【补充要点】")[0], (
            f"主答案不是本跳产出: {prompt[:200]}"
        )

    def test_disclaimer_appears_exactly_once(self, merge_stub):
        """⭐ 声明必须**恰好一次**。

        真实形态: 两跳的答案**都**过了安全层, 各自都带着声明 ——
        上一跳那条现在是补充要点。若不摘掉它的提示段就直接并进去 →
        最终答案里声明出现**两次**(多一次是噪音, 少一次是红线)。
        """
        from app.agents.fusion import AnswerFusionAgent
        from app.agents.safety import DISCLAIMER

        state = _two_hop_state()
        # 模拟"两跳的答案都过了安全层": 声明各自写进了 agent_outputs
        state["agent_outputs"]["business"] = "第一跳的业务答案" + DISCLAIMER
        state["agent_outputs"]["knowledge"] = "第二跳的知识答案" + DISCLAIMER

        out = AnswerFusionAgent()(state)
        final = (out.get("agent_outputs") or {}).get("final") or ""

        assert final.count(DISCLAIMER) == 1, (
            f"合规声明出现了 {final.count(DISCLAIMER)} 次(应为 1 次): {final[:200]}"
        )

    def test_previous_hop_answer_is_still_kept_as_supplement(self, merge_stub):
        """上一跳的答案不能丢 —— 它降级为补充要点, 不是被删除。"""
        from app.agents.fusion import AnswerFusionAgent

        out = AnswerFusionAgent()(_two_hop_state())
        final = (out.get("agent_outputs") or {}).get("final") or ""

        assert "第二跳的知识答案" in final, "本跳答案没进最终答案"
        # 上一跳的答案在补充要点里(合并 LLM 的提示词里能看到)
        assert "第一跳的业务答案" in merge_stub[-1], (
            "上一跳的答案没进补充要点 —— 新信息优先不等于丢旧信息"
        )
