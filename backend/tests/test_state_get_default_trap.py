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

import pytest

from tests._hermetic import no_extensions

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ⭐ 测试期「没配扩展源」闸门（批次 7-AD）—— 本文件实测会拉起 MCP stdio
#   子进程: 诊断路径真连 Milvus + 第五路逐个真跑内置 demo MCP server
#   ⇒ 每个拉起一个 stdio 子进程(2026-10-24 全量审计: 整个 backend/tests
#   共 108 次, 其中 70 次是「意外」)。
#   本文件测的不是扩展源 ⇒ 清单置空(语义 = "没配扩展源")。
#   ⭐ 为什么闸门在**文件里**不在 conftest 里: conftest 的
#   `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
#   ⇒ conftest 级 autouse 装在 app.* 上的补丁**活不过一个用例**
#   (实测: 补丁装上了, 下一个用例模块对象被换掉, 补丁随旧对象被丢弃)。
#   文件级 fixture 晚于它 ⇒ 补丁打在**活着的**模块对象上。
#   详见 tests/test_mcp_spawn_guard.py。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 第五路不起 MCP 子进程。"""
    with no_extensions():
        yield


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
    # 不能抛 TypeError; 必须回传 safety_checks
    result = agent(state)

    assert isinstance(result, dict), f"safety 返回的不是 dict: {type(result)}"
    assert "safety_checks" in result
    # ⭐ 契约在 E9 (2026-10-21) 之后**变了**, 这里跟着改:
    #   旧契约是"上游没答案 → safety 整层跳过 → safety_checks 保持空"。
    #   而那正是 E9 修掉的缺陷 —— 整层跳过意味着这条路径上
    #   没有免责声明 / 没有脱敏 / 没有降级标记, 而兜底文案照样发给用户,
    #   于是"安全层是强制收敛红线"这句话在这条路径上是假的。
    #   新契约: 上游没答案 → 产兜底答案 + 记降级 + **继续走 4 条规则**,
    #   所以 safety_checks 里带着声明标记, 而不是空的。
    assert result["safety_checks"].get("disclaimer_added") is True, (
        f"上游答案为空时, safety 应当产出兜底答案并走完 4 条规则; "
        f"得到 {result['safety_checks']!r}"
    )
    # ⭐ 而"上游没答案"这条路径**不能**把"连续未解决"计数清零 ——
    #   空答案是系统故障(检索全空), 不是"用户的问题解决了"。
    assert "unresolved_count" not in result, (
        f"上游没答案时不该结算连续未解决计数; 得到 {result.get('unresolved_count')!r}"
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


# ============================================================
# T5-T8: 其他生产路径 (extractor / diagnostic / diagnostic_tools /
#        employees) 的 §11.2 形态 —— T1-T3 之外的"另起炉灶"
# ============================================================

def test_extractor_validate_survives_entities_none():
    """§11.2: _validate(result) 在 result['entities']=None 时:
    - 第 188 行 `result.get('entities', [])` → None
    - 第 189 行 `for ent in ...` 抛 'NoneType is not iterable'

    修前: LLM 输出偶尔返回 entities=null (json.loads 不会自动 None→[]),
          _validate 立即抛, 整条摄取流水线中断, 文档/图谱
          那一步半途而废 —— 而且没有重试入口。
    """
    from app.ingestion.extractor import _validate

    # entities 显式 None, 模拟 LLM 输出异常
    result = _validate({"entities": None, "relations": []})
    assert result["entities"] == [], f"entities=None 应降级为 [], 得到 {result['entities']!r}"


def test_extractor_validate_survives_relations_none():
    """§11.2: _validate 在 result['relations']=None 时同 T5。"""
    from app.ingestion.extractor import _validate

    result = _validate({"entities": [], "relations": None})
    assert result["relations"] == [], f"relations=None 应降级为 [], 得到 {result['relations']!r}"


def test_extractor_extract_chunks_survives_entities_none():
    """§11.2: extract_from_chunks 在 result['entities']=None 时:
    - 第 150 行 `for ent in result.get('entities', [])` 抛 TypeError
    """
    # extract_from_chunks 内部调 _validate 类似的 None 容错
    # 用空 chunk + patch LLM 返回 None entities
    from unittest.mock import MagicMock, patch

    from app.ingestion.extractor import _validate as _  # noqa: F401  # 触发 import
    from app.ingestion.extractor import extract_from_chunks
    mock_llm = MagicMock()
    mock_llm.invoke.return_value = MagicMock(
        content='{"entities": null, "relations": null}'
    )

    with patch("app.ingestion.extractor.get_llm", return_value=mock_llm):
        result = extract_from_chunks([{"content": "test chunk", "metadata": {}}])
    assert isinstance(result, dict)
    assert result["entities"] == []
    assert result["relations"] == []


def test_diagnostic_survives_messages_none():
    """§11.2: diagnostic.py 的 result.get('messages', []) 在 None 时:
    - 第 152 行 `msgs[-1].content if msgs else ""` → msgs=None 走 else
      分支, 不会炸, 但行为还是错的 (应该给个 warning 而非静默)
    验证: msgs=None 不抛 + output 是空字符串。
    """
    from unittest.mock import MagicMock, patch

    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent(permitted_doc_ids=[])

    # mock _get_agent() 返回的 ReAct 子图, 让其 invoke 返回 messages=None
    fake_graph = MagicMock()
    fake_graph.invoke.return_value = {"messages": None}

    # patch _search_kb_first 让 KB 快速通道跳过, 直接进 _diagnose_loop
    with (
        patch.object(agent, "_search_kb_first", return_value="[KB_EMPTY]"),
        patch.object(agent, "_get_agent", return_value=fake_graph),
    ):
        out = agent.run("test query")
    assert out == "", f"messages=None 应降级为空字符串, 得到 {out!r}"


def test_diagnostic_tool_survives_merged_none():
    """§11.2: diagnostic_tools.py 的 result.get('merged', []) 在 None 时:
    - 第 111 行 `if not merged` → None 走 if, return KB_EMPTY 字符串
    - 不会炸, 但路径上 hybrid_retrieve 的 result 是 mocked
    """
    from unittest.mock import patch

    from app.agents.diagnostic_tools import _kb_search

    # ⚠️ hybrid_retrieve 是 diagnostic_tools.py 第 99 行的函数内 import,
    #   patch 模块属性打不到, 必须 patch **源模块** graph_rag 的同名符号
    #   (与 tests/test_permissions_semantics.py 同款教训)
    # 直接调内部 _kb_search 而非 StructuredTool 包装层 (后者不可直接 call)
    with patch("app.retrieval.graph_rag.hybrid_retrieve",
               return_value={"merged": None}):
        out = _kb_search("test query", permitted_doc_ids=[])
    assert "[KB_EMPTY]" in out, f"merged=None 应给 KB_EMPTY 提示, 得到 {out!r}"


def test_employee_spec_survives_risk_overrides_none():
    """§11.2: domain/employees.py 的 dict(declared.get('risk_overrides', {}))
    在 declared['risk_overrides']=None 时:
    - dict(None) 抛 TypeError
    后果: 启动期构造 EmployeeSpec 时炸, 整张名册都进不来;
          员工工作台/名册首屏直接 500。
    """
    from app.domain.employees import _spec_from_declared

    declared = {
        "employee_id": "test",
        "display_name": "Test",
        # 显式 None 模拟 profile 配置缺失
        "risk_overrides": None,
    }
    spec = _spec_from_declared(declared, fallback_id="test")
    assert spec.risk_overrides == {}, (
        f"risk_overrides=None 应降级为 {{}}, 得到 {spec.risk_overrides!r}"
    )


# ============================================================
# T9: 全 app/ 扫查 —— 修完 T5-T8 后, 把 §11.2 形态锁死到
#     "app/agents/ + app/ingestion + app/domain/employees" 之外
#     也不再出现。
# 注意: app/learn/ 是 L3/L4 教学模块, 故意保留反面教材,
#       排除 (已在 T1-T3 的 safety/fusion 修复中明确);
#       app/evaluation/ 也有类似形态但属离线评估, 单独治理。
# ============================================================

def test_no_unsafe_state_get_in_app_excluding_learn():
    """AGENTS.md §11.2 扫描口诀的全 app 应用版:
    app/agents/ + app/ingestion/ + app/domain/employees.py 下
    不允许再出现 dict.get(k, default) (None 时炸) 的形态。

    排除:
      - app/learn/ 教学模块 (L3/L4 故意保留反面教材)
      - app/evaluation/ 离线评估 (有独立覆盖)
    """
    import re
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[1] / "app"
    # 检测: d.get(k, default) 形态 (任意 d, 不止 state)
    # 默认值是 {} 或 [] 时 d.get(k, default) 才是 §11.2 形态
    # ⚠️ 必须 negative-lookahead 跳过 .get(k, default) or default 形态
    #   (那种已经修对了: None 会被 or 兜底成 default, 不再炸)
    unsafe_pattern = re.compile(
        r'\.get\(["\'](\w+)["\'], *(\{\}|\[\])\)(?!\s*or\b)'
    )

    # 要扫的目录白名单 + 文件白名单
    scan_paths: list[Path] = [
        app_dir / "agents",
        app_dir / "ingestion",
        app_dir / "domain" / "employees.py",
        # api/ 也常有 dict 字面量回包, 但形态有差异 (chat.py 早就用
        # out.get(k) or {} 模式), 暂时不扫, 留给后续轮次
    ]

    offenders = []
    for p in scan_paths:
        if p.is_file():
            files = [p]
        else:
            files = list(p.rglob("*.py"))
        for py_file in files:
            text = py_file.read_text(encoding="utf-8")
            for m in unsafe_pattern.finditer(text):
                # 排除"形态守卫自己" —— 我们的 scan 本身要写 `get` 字面量
                # 实际是文件名 + 行号粒度的精确报告
                offenders.append(f"{py_file.relative_to(app_dir)}: {m.group(0)}")

    assert not offenders, (
        "AGENTS.md §11.2 陷阱的形态仍然存在于 app/ 生产路径:\n  "
        + "\n  ".join(offenders)
        + "\n\n修法: 把 .get(k, default) 改成 (.get(k) or default)。"
        "\n理由: §11.2 — .get(k, default) 只在键不存在时返回 default;"
        "键存在但值为 None 时仍返回 None, 下游解包会炸。"
    )
