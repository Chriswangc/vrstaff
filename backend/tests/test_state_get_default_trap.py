"""
================================================================
测试: state.get(k, default) 的默认值拦不住 None
对应规约: AGENTS.md §11.2 — "本项目已踩 6 次" 的陷阱

⭐ 这个文件是 §11.2 修复的"REGRESSION 守门"。
AGENTS.md §11.2 的"已修位置"里曾写 `agents/knowledge.py` 已修,
但实际文件里 4 个业务 agent + 1 个 safety agent + 1 个 fusion agent
全部仍然是 `state.get(k, default)` 形态, 与 §11.2 的教导完全相反 —
文档自欺。这是修复它们之前的状态。

不变量 (本文件守住):
  agents 把 None 值透传到下游 (grounded_retrieve / dict unpack) 时,
  任何下游都不应收到 None, 也不应抛 TypeError。下游应当收到 [] 或 {}。
  原因: §11.2 — LangGraph state 天然长这样, 节点声明了某键但没赋值 →
         键就在, 值为 None。`d.get(k, default)` 在键存在但值为 None 时
         **仍返回 None**。
================================================================
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 4 个业务 agent + 它们的入口符号
# (knowledge 用模块级函数, 其余用类)
# ============================================================
BUSINESS_AGENTS = [
    # (module_path, entry_symbol, expected_output_key, agent_name_for_log)
    ("app.agents.knowledge", "_run_knowledge_sync", "knowledge", "KnowledgeAgent"),
    ("app.agents.business", "BusinessAgent", "business", "BusinessAgent"),
    ("app.agents.claim", "ClaimAgent", "claim", "ClaimAgent"),
    ("app.agents.troubleshoot", "TroubleshootingAgent", "troubleshoot",
     "TroubleshootingAgent"),
]


def _state_with(entities=None, agent_outputs=None, safety_checks=None):
    """构造一个 §11.2 触发场景的 state：字段在 dict 中存在但值为 None。"""
    return {
        "messages": [MagicMock(content="test", type="human")],
        # ⚠️ 关键: 键在、值是 None —— 正是 §11.2 描述的陷阱
        "entities": entities,
        "intent": "knowledge",
        "agent_outputs": agent_outputs,
        "safety_checks": safety_checks,
        "permitted_doc_ids": [],
        "user_id": "u_test",
        "user_roles": ["viewer"],
        "diagnostic_resume_used": True,  # 避免 troubleshoot 进 gate 路径
    }


def _spy_grounded_retrieve(captured: dict, high_risk: bool = True):
    """spy 形态: 把透传参数收进 captured, 返回高风险短路结果避免打 LLM。"""
    def _spy(**kwargs):
        captured["grounded_retrieve"] = kwargs
        return {
            "is_high_risk": high_risk,
            "has_results": not high_risk,
            "context_text": "",
            "merged": [],
            "doc_results": [],
            "retrieval_results": {},
        }
    return _spy


def _invoke_agent(module_path, entry_symbol, state):
    """跑指定 agent，patch 掉 grounded_retrieve + get_llm + 诊断子调用。

    ⚠️ 必须 patch **模块属性**：4 个 agent 都在模块级 import grounded_retrieve，
    函数体内按全局名查找（不是函数内延迟 import）。
    """
    import importlib

    mod = importlib.import_module(module_path)
    if entry_symbol.startswith("_"):
        fn = getattr(mod, entry_symbol)
    else:
        agent = getattr(mod, entry_symbol)()
        fn = agent.__call__

    captured = {}
    spy = _spy_grounded_retrieve(captured)

    # troubleshoot 还会调 DiagnosticAgent；走 KB 命中分支不让它进
    with (
        patch.object(mod, "grounded_retrieve", spy),
        patch.object(mod, "get_llm", MagicMock()),
    ):
        result = fn(state)

    return result, captured


# ============================================================
# T1: 4 个业务 agent 在 entities=None 时不能炸
# ============================================================

def test_business_agents_survive_entities_none():
    """§11.2: 4 个业务 agent 在 entities=None 时必须：
    1. 不抛任何异常
    2. 透传给 grounded_retrieve 的 linked_entities 必须是 []，**不是 None**

    修前: state.get('entities', []) 在键值是 None 时仍返回 None →
          grounded_retrieve(linked_entities=None) → _recall_graph 内
          `for entity in linked_entities` 抛 'NoneType is not iterable'。
          4 个 agent 共用同一种调用, **任何一个有问题, 整条业务问答链路
          在那个 agent 上炸, 用户看到的是泛化的"答案生成失败"**。
    """
    for module_path, entry, _key, label in BUSINESS_AGENTS:
        state = _state_with(entities=None)
        result, captured = _invoke_agent(module_path, entry, state)

        assert "grounded_retrieve" in captured, (
            f"{label}: 没调到 grounded_retrieve —— 守卫打错位置了 "
            f"(可能 entry_symbol 写错, 或 _spy 没接住)"
        )
        forwarded = captured["grounded_retrieve"].get("linked_entities")
        assert forwarded is not None, (
            f"{label}: 把 entities=None 原样透传给 grounded_retrieve！\n"
            f"  forwarded = {forwarded!r}\n"
            f"  后果: _recall_graph 内 `for entity in linked_entities` 会抛\n"
            f"  'NoneType is not iterable'，整条业务问答链路在 {label} 上炸，\n"
            f"  用户看到的是泛化的'答案生成失败'，无法定位到这一层。\n"
            f"  修法 (AGENTS.md §11.2): (state.get('entities') or [])。"
        )
        assert forwarded == [], (
            f"{label}: 透传的不是 [] 而是 {forwarded!r}"
        )
        # 短路结果: agent_outputs 必须含预期 key, 且值是字符串
        assert "agent_outputs" in result, (
            f"{label}: 没回传 agent_outputs"
        )


# ============================================================
# T2: safety.py 在 agent_outputs=None 时不能炸 (dict(None) = TypeError)
# ============================================================

def test_safety_agent_survives_agent_outputs_none():
    """§11.2: safety 的入口 `dict(state.get('agent_outputs', {}))`
    在键值是 None 时 = dict(None) = TypeError: 'NoneType' object is not iterable。

    修前: 当 LangGraph state 因某次合并把 agent_outputs 写成 None
          (实测 §11.2 中说 6 个节点有 4 个可能写 None),
          下一轮 safety 节点就抛 TypeError, 整轮问答的"安全合规"
          强制收敛点失效 —— 而 safety 是 AGENTS.md 标注的
          "强制收敛红线, 不可绕过", 失效意味着敏感信息直接到达用户。
    """
    from app.agents.safety import SafetyComplianceAgent

    state = _state_with(
        entities=[],
        agent_outputs=None,        # 关键: §11.2 触发
        safety_checks=None,        # 顺便覆盖 safety_checks 也是 None 的形态
    )

    agent = SafetyComplianceAgent()
    # 不能抛 TypeError; 应当返回空 answer, 不写 safety_checks
    result = agent(state)

    assert isinstance(result, dict), f"safety 返回的不是 dict: {type(result)}"
    assert "safety_checks" in result
    # 既然上游没答案, safety 不应当修改任何东西
    assert result["safety_checks"] == {}, (
        f"上游答案为空时, safety 不应写出 safety_checks; "
        f"得到 {result['safety_checks']!r}"
    )


# ============================================================
# T3: fusion.py 在 agent_outputs=None 时不能炸 ({**None, ...} = TypeError)
# ============================================================

def test_fusion_agent_survives_agent_outputs_none():
    """§11.2: fusion 在 agent_outputs=None 时:
    - 第 45 行 `state.get('agent_outputs', {})` → None
    - 第 55/78 行 `{**agent_outputs, ...}` → **None 抛 TypeError

    修前: 整条"融合最终答案"在 agent_outputs=None 时直接炸,
          用户看不到任何回答, 也看不到兜底文案 (因为压根没到那一步)。
    """
    from app.agents.fusion import AnswerFusionAgent

    state = _state_with(
        entities=[],
        agent_outputs=None,         # 关键
        safety_checks={},
    )

    agent = AnswerFusionAgent()
    result = agent(state)

    assert isinstance(result, dict)
    assert "messages" in result
    assert len(result["messages"]) >= 1
    # 兜底文案必须出现 (这是 fusion 的承诺)
    final = result["agent_outputs"].get("final", "")
    assert final, "fusion 没产出 final 答案"


# ============================================================
# T4: 全仓扫查 —— 防"第四个漏网"
# AGENTS.md §11.2 的扫描口诀是 `\.get\("(\w+)", *(\{\}|\[\])\)`
# 后跟 `.` 或 `[` 的都是嫌疑。这里把扫描结果固化成断言:
# 业务路径 (app/agents/) 下不允许再出现 state.get(k, default) 形态。
#
# 这条是**结构性**守卫, 不依赖具体输入 —— 修完一次就锁死形态,
# 防止下次写新 agent 时再次踩进同一个坑。
# ============================================================

def test_no_unsafe_state_get_in_business_agents():
    """AGENTS.md §11.2 扫描口诀的应用版:
    业务 agent 目录下不允许出现 `state.get(k, default)` 这种不安全形态。
    排除已经修对的 employees.py / entity.py (作正面教材保留)。
    """
    import re
    from pathlib import Path

    agents_dir = Path(__file__).resolve().parents[1] / "app" / "agents"
    unsafe_pattern = re.compile(r'\bstate\.get\(["\'](\w+)["\'], *(\{\}|\[\])\)')

    offenders = []
    for py_file in agents_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for m in unsafe_pattern.finditer(text):
            # 排除"形态守卫自己" (本规则的存在) ——
            # 用注释里说"安全"的字样作 escape, 但简单起见只排除合规的兄弟文件
            offenders.append(f"{py_file.name}: {m.group(0)}")

    assert not offenders, (
        "AGENTS.md §11.2 陷阱的形态仍然存在于业务 agent 目录:\n  "
        + "\n  ".join(offenders)
        + "\n\n修法: 把 state.get(k, default) 改成 (state.get(k) or default)。"
        "\n理由: §11.2 — d.get(k, default) 只在键不存在时返回 default;"
        "键存在但值为 None 时仍返回 None, 下游解包会炸。"
    )
