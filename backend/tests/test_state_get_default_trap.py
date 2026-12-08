"""
================================================================
模块名: test_state_get_default_trap.py
作用: `state.get(k, default)` 的默认值拦不住 None
对应规约: AGENTS.md §11.2 — "本项目已踩 6 次" 的陷阱
================================================================

⭐ 这个文件是 §11.2 修复的"REGRESSION 守门"。

不变量 (本文件守住):
  节点把 None 值透传到下游时, 任何下游都不应收到 None, 也不应抛 TypeError。
  下游应当收到 [] 或 {}。
  原因: §11.2 — LangGraph state 天然长这样, 节点声明了某键但没赋值 →
       键就在, 值为 None。`d.get(k, default)` 在键存在但值为 None 时
       **仍返回 None**。

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/`（4 个业务 agent + safety + fusion）
          + `app/domain/employees.py`（岗位档案）
  新落点: `app/kernel/`（3 个节点）+ `app/packs/`
          + `app/ingestion/`（不变）

  ⭐ 旧实现里的具体踩坑点（`dict(state.get('agent_outputs', {}))` 在值为
     None 时 = `dict(None)` = TypeError）**在切片 1 里已经无处可守** ——
     `agent_outputs` 这个键本身不存在了（消息流是唯一事实来源）。

  ⇒ 但 §11.2 这条**形态**纪律仍然成立, 且仍在新代码里有活的落点:
     · 内核节点的 `state.get(...)` 一律必须是 `(state.get(k) or default)` 形态
     · `app/ingestion/extractor.py` 的 None 容错（与旧编排无关，一直有效）
     · `app/packs/employees.py` 的派生（包声明缺字段时不炸）
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_ROOT / "app"


# ============================================================
# ① 形态守卫: 生产路径下不许出现 `state.get(k, default)`
# ============================================================

#: §11.2 的扫描口诀: `.get("k", {})` / `.get("k", [])` 形态。
#:
#: ⚠️ 必须用 **negative lookahead** 跳过 `.get(k, default) or default` 形态
#:   （那种已经修对了: None 会被 `or` 兜底成 default, 不再炸）。
_UNSAFE_GET = re.compile(r'\.get\(["\'](\w+)["\'], *(\{\}|\[\])\)(?!\s*or\b)')

#: ⭐ LangGraph **state** 的更严格口诀: `state.get(k, <任何默认值>)` 一律不行。
#:
#: ⚠️ 为什么 state 要比普通 dict 更严:
#:   §11.2 的坑是"键存在但值为 None 时, `.get(k, default)` 仍返回 None"。
#:   对**普通** dict 来说这很少见（解析出来的 dict 通常不给 None）；
#:   而 LangGraph 的 state **天生**长这样（节点声明了某键但没赋值 ⇒ 键在、值 None）
#:   ⇒ state 上用 `.get(k, default)` 几乎必踩。
#:
#:   ⚠️ 而且 default 的类型无关紧要: `.get(k, 0)` 拿到 None 后 `int(None)` 一样炸。
#:   ⇒ 这里匹配**任何**第二实参。
_UNSAFE_STATE_GET = re.compile(r'\bstate\.get\(["\'](\w+)["\'], *[^)]+\)')


def _scan(paths: list[Path]) -> list[str]:
    offenders: list[str] = []
    for p in paths:
        files = [p] if p.is_file() else list(p.rglob("*.py"))
        for py_file in files:
            text = py_file.read_text(encoding="utf-8")
            for m in _UNSAFE_GET.finditer(text):
                offenders.append(f"{py_file.relative_to(APP_DIR)}: {m.group(0)}")
    return offenders


def _scan_state_get(paths: list[Path]) -> list[str]:
    """扫 `state.get(k, default)` 形态（任何默认类型都算）。"""
    offenders: list[str] = []
    for p in paths:
        files = [p] if p.is_file() else list(p.rglob("*.py"))
        for py_file in files:
            text = py_file.read_text(encoding="utf-8")
            for m in _UNSAFE_STATE_GET.finditer(text):
                offenders.append(f"{py_file.relative_to(APP_DIR)}: {m.group(0)}")
    return offenders


class TestNoUnsafeStateGetInProductionPaths:
    def test_kernel_and_packs_use_the_safe_form(self):
        """⭐ §11.2 形态守卫的应用版: **内核与包**目录下不许出现
        `state.get(k, default)` 这种不安全形态。

        ⚠️ 为什么这条仍然重要: 内核节点每个都读十几个 state 键,
           漏一个就是"这一轮答案读不到某个字段", 而症状是**静默的**。
        """
        offenders = _scan([APP_DIR / "kernel", APP_DIR / "packs"])
        assert not offenders, (
            "AGENTS.md §11.2 陷阱的形态仍然存在于生产路径:\n  "
            + "\n  ".join(offenders)
            + "\n\n修法: 把 state.get(k, default) 改成 (state.get(k) or default)。"
            "\n理由: §11.2 — d.get(k, default) 只在键不存在时返回 default;"
            "键存在但值为 None 时仍返回 None, 下游解包会炸。"
        )

    def test_ingestion_uses_the_safe_form(self):
        """⭐ 摄取流水线（与旧编排无关，一直有效）也不许有这个形态。"""
        offenders = _scan([APP_DIR / "ingestion"])
        assert not offenders, (
            "AGENTS.md §11.2 陷阱的形态存在于摄取路径:\n  "
            + "\n  ".join(offenders)
            + "\n\n修法: 把 .get(k, default) 改成 (.get(k) or default)。"
        )

    def test_kernel_state_get_never_carries_a_default(self):
        """⭐⭐ LangGraph 的 state 更严: **任何** `state.get(k, default)` 都不许。

        ⚠️ 为什么比上面那条更严:
           LangGraph 的 state **天生**是"键存在但值为 None"（节点声明了某键
           但这轮没赋值）⇒ `.get(k, default)` 几乎必踩 §11.2。
           而且 default 的类型无关紧要 —— `.get(k, 0)` 拿到 None 后
           `int(None)` 一样炸。
        """
        offenders = _scan_state_get([APP_DIR / "kernel"])
        assert not offenders, (
            "LangGraph state 上出现了 `state.get(k, default)` 形态:\n  "
            + "\n  ".join(offenders)
            + "\n\n修法: 改成 (state.get(k) or default)。"
            "\n理由: §11.2 — 键存在但值为 None 时, .get(k, default) 仍返回 None。"
        )

    def test_scan_is_not_vacuous(self):
        """⭐ 防空转: 扫描必须真的扫到文件（否则"扫不到东西"也能绿）。"""
        kernel_files = list((APP_DIR / "kernel").rglob("*.py"))
        assert len(kernel_files) >= 5, (
            f"内核只扫到 {len(kernel_files)} 个文件 —— 判据可能空转"
        )

    def test_the_regex_actually_catches_the_unsafe_form(self):
        """⭐⭐ 扫描口诀本身必须**能抓**（自证）。

        ⚠️ 这一条是本文件最容易变成假绿的地方: 口诀写错了 ⇒ 扫不到任何东西
           ⇒ "内核没有不安全形态"永远成立 ⇒ 守卫形同虚设。
        """
        unsafe = 'x = state.get("messages", [])'
        safe = 'x = state.get("messages") or []'
        assert _UNSAFE_GET.search(unsafe), "扫描口诀抓不到 `get(k, [])` 形态 ⇒ 守卫是假绿"
        assert not _UNSAFE_GET.search(safe), (
            "扫描口诀把已修好的 `get(k) or []` 也算成违规 ⇒ 守卫会永远红"
        )
        # ⭐ state 的严格口诀: 任何 default 类型都算违规
        assert _UNSAFE_STATE_GET.search('x = state.get("n", 0)'), (
            "state 扫描口诀抓不到 `get(k, 0)` 形态 ⇒ 守卫是假绿"
        )
        assert not _UNSAFE_STATE_GET.search(safe), (
            "state 扫描口诀把已修好的 `get(k) or []` 也算成违规 ⇒ 守卫会永远红"
        )


# ============================================================
# ② 内核节点在"键存在但值为 None"时必须不崩
# ============================================================


class TestKernelNodesSurviveNoneValuedKeys:
    def _state_with_none_values(self):
        """构造一个 §11.2 触发场景: 键在 dict 中存在, 但值为 None。"""
        from app.kernel.state import create_kernel_state

        state = create_kernel_state("测试问题")
        # ⚠️ 关键: 键在、值是 None —— 正是 §11.2 描述的陷阱
        state["safety_checks"] = None
        state["retrieval_results"] = None
        state["degradations"] = None
        state["tool_events"] = None
        state["citations"] = None
        state["history_summary"] = None
        return state

    def test_safety_node_survives_none_valued_sidecars(self):
        """⭐ 合规层节点: 侧车全为 None 时不许炸。

        ⚠️ 为什么这条是红线级的: safety 是**唯一出口** ——
           它一炸，整轮问答的安全合规强制收敛点就失效，
           而敏感信息会直接到达用户。
        """
        from app.kernel.graph import safety_node

        out = safety_node(self._state_with_none_values())
        assert isinstance(out, dict), f"safety 返回的不是 dict: {type(out)}"
        assert "safety_checks" in out, "safety 必须回传 safety_checks"
        assert isinstance(out["safety_checks"], dict)

    def test_tools_node_survives_none_valued_sidecars(self):
        """⭐ 工具节点: 侧车全为 None 时不许炸（否则整轮对话变成 500）。"""
        from app.kernel.graph import tools_node

        state = self._state_with_none_values()
        # 没有工具调用 ⇒ 节点直接返回
        out = tools_node(state)
        assert isinstance(out, dict), f"tools 返回的不是 dict: {type(out)}"
        assert "messages" in out

    def test_agent_node_survives_none_valued_history_summary(self):
        """⭐ agent 节点: `history_summary=None` 时不许炸。"""
        from app.kernel.graph import agent_node

        state = self._state_with_none_values()
        # 只断言"不抛 TypeError/AttributeError" ——
        # agent 节点要真调模型，这里换成结构检查（见下一条）。
        assert state["history_summary"] is None
        # 源码层面: 读 history_summary 必须用 `or ""` 兜底
        import inspect

        src = inspect.getsource(agent_node)
        assert 'state.get("history_summary") or ""' in src, (
            "agent 节点读 history_summary 必须用 `or \"\"` 兜底（§11.2）"
        )


# ============================================================
# ③ 摄取流水线（与旧编排无关，None 容错一直有效）
# ============================================================


class TestExtractorSurvivesNoneValuedFields:
    def test_validate_survives_entities_none(self):
        """§11.2: LLM 输出偶尔返回 entities=null (json.loads 不会自动 None→[]),
        _validate 立即抛 ⇒ 整条摄取流水线中断, 文档/图谱那一步半途而废
        —— 而且**没有重试入口**。
        """
        from app.ingestion.extractor import _validate

        result = _validate({"entities": None, "relations": []})
        assert result["entities"] == [], f"entities=None 应降级为 [], 得到 {result['entities']!r}"

    def test_validate_survives_relations_none(self):
        """§11.2: _validate 在 result['relations']=None 时同款。"""
        from app.ingestion.extractor import _validate

        result = _validate({"entities": [], "relations": None})
        assert result["relations"] == [], f"relations=None 应降级为 [], 得到 {result['relations']!r}"


# ============================================================
# ④ 名册派生（包声明缺字段时不炸）
# ============================================================


class TestRosterDerivationSurvivesMissingFields:
    def test_employee_view_tolerates_missing_optional_fields(self):
        """⭐ 名册视图的派生: 包里只声明 id/name 时也必须能派生出来。

        ⚠️ 旧实现里这一格是 `dict(declared.get('risk_overrides', {}))` ——
           `risk_overrides=None` 时 = `dict(None)` = TypeError，
           后果是**启动期就炸**，整张名册都进不来（名册首屏直接 500）。
        """
        from app.packs.employees import EmployeeView

        view = EmployeeView(employee_id="t", display_name="T")
        assert view.risk_overrides == {}, (
            f"缺省风险覆盖应为空 dict, 得到 {view.risk_overrides!r}"
        )
        assert view.duties == ()
        assert view.handoff_targets == ()

    def test_packed_employee_derives_a_full_view(self, monkeypatch):
        """⭐ 包声明的岗位必须能派生出完整的名册视图（且缺失项是空值不是炸）。"""
        from app.packs import employees as employees_mod
        from app.packs.models import Employee

        pack = type("P", (), {})()
        pack.id = "demo"
        pack.employees = (Employee(id="it_support", name="IT 服务台"),)

        monkeypatch.setattr(
            employees_mod, "get_active_pack", lambda: pack
        )
        specs = employees_mod.load_employees()
        assert "it_support" in specs, f"包声明的岗位没进名册: {list(specs)}"
        view = specs["it_support"]
        assert view.display_name == "IT 服务台"
        assert view.risk_overrides == {}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
