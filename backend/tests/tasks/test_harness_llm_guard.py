"""
=============================================================
守卫: harness 的 LLM 侧 —— 初始化器 / 工作者 / 验收（决策 32/33/34）
=============================================================

⭐ 这条守卫守的不是「函数返回了什么」，而是**三条规则会不会被悄悄架空**：

  1. **初始化器**：一次 LLM 调用出结构化计划；不合法**重试一次**；
     再不合法 ⇒ 任务 FAILED（不无限重试，也不静默接受坏计划）。
  2. **工作者**：必须以 `finish_step` **工具**收尾（不靠自由文本）；
     步内预算触顶 ⇒ 该步失败并写明是哪一维爆了；
     动作停进待审批 ⇒ **暂停**（不是失败）。
  3. **验收**：一次调用判「通过 / 不通过 + 理由」；输出解析不出来 ⇒
     **判不通过**（判不出真伪时放行 = 「看起来在验收、其实没验」）。

⚠️ 判据必须能**变红**才算有效守卫：
  探针 `scripts/dev/probe_harness_llm_red.py` 对产品代码做真实变异 ⇒ 必须红。

⚠️ 提示词的**特征串**（`[harness:initializer]` 等）是**对外契约**：
  假 LLM（`scripts/dev/fake_llm_server.py`）按它匹配剧本
  ⇒ 改了特征串而不同步改剧本 ⇒ 离线 e2e 会静默失配（症状：假 LLM 回落纯文本）。
  ⇒ 这里把它钉住。
"""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agent.tasks.harness import Budget, Plan, Step, StepContext  # noqa: E402
from app.agent.tasks.harness_llm import (  # noqa: E402
    ACCEPTANCE_SYSTEM_PROMPT,
    FINISH_STEP_TOOL,
    INITIALIZER_SYSTEM_PROMPT,
    WORKER_SYSTEM_PROMPT,
    acceptance,
    build_finish_step_tool,
    extract_json_object,
    initializer,
    worker_step,
)

# ============================================================
# 假模型（走 chat_invoke 真实出口 ⇒ 熔断/计量口径与生产一致）
# ============================================================


class _ScriptedModel(BaseChatModel):
    """按脚本依次回消息的假聊天模型。"""

    script: list[Any] = []
    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):  # type: ignore[override]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.seen.append(list(messages))
        msg = self.script.pop(0) if self.script else AIMessage(content="")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def _model(*messages: Any) -> _ScriptedModel:
    return _ScriptedModel(script=list(messages), seen=[])


def _plan_json(steps: int = 2) -> str:
    import json

    return json.dumps(
        {
            "steps": [
                {"index": i + 1, "title": f"第 {i + 1} 步", "acceptance": f"第 {i + 1} 步做完了"}
                for i in range(steps)
            ]
        },
        ensure_ascii=False,
    )


def _finish_call(summary: str = "做完了", notes: list[str] | None = None) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": FINISH_STEP_TOOL,
                "args": {"summary": summary, "notes": notes or [], "artifacts": ["A-1"]},
                "id": "call_1",
            }
        ],
    )


# ============================================================
# JSON 解析
# ============================================================


class TestJsonExtraction:
    def test_plain_json(self):
        assert extract_json_object('{"a": 1}') == {"a": 1}

    def test_code_fence_is_stripped(self):
        assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}

    def test_leading_prose_is_ignored(self):
        assert extract_json_object('好的，这是计划：\n{"a": 1}') == {"a": 1}

    def test_trailing_text_is_ignored(self):
        assert extract_json_object('{"a": 1}\n以上。') == {"a": 1}

    def test_garbage_returns_none(self):
        """抠不出 JSON ⇒ None（**不是**异常）⇒ 决策 32 的重试才有意义。"""
        assert extract_json_object("完全不是 JSON") is None

    def test_broken_json_returns_none(self):
        assert extract_json_object('{"a": ') is None


# ============================================================
# 提示词契约（假 LLM 靠特征串匹配）
# ============================================================


class TestPromptContract:
    def test_markers_are_stable(self):
        """⭐ 特征串是**对外契约**（假 LLM 按它匹配剧本）。"""
        assert INITIALIZER_SYSTEM_PROMPT.startswith("[harness:initializer]")
        assert WORKER_SYSTEM_PROMPT.startswith("[harness:worker]")
        assert ACCEPTANCE_SYSTEM_PROMPT.startswith("[harness:acceptance]")

    def test_worker_prompt_forbids_free_text_finish(self):
        assert "finish_step" in WORKER_SYSTEM_PROMPT


# ============================================================
# 初始化器（决策 32）
# ============================================================


class TestInitializer:
    def test_valid_json_gives_a_plan(self):
        plan, problems = initializer(
            goal="提交报销", employee="小 IT", tools=[], max_steps=10, llm=_model(
                AIMessage(content=_plan_json(2))
            )
        )
        assert plan is not None, problems
        assert problems == []
        assert len(plan.steps) == 2

    def test_invalid_plan_is_retried_once(self):
        """第一次不合法 ⇒ **重试一次**（第二次合法 ⇒ 拿到计划）。"""
        model = _model(
            AIMessage(content='{"steps": [{"index": 1, "title": "x"}]}'),  # 缺验收标准
            AIMessage(content=_plan_json(1)),
        )
        plan, problems = initializer(
            goal="g", employee="e", tools=[], max_steps=10, llm=model
        )
        assert plan is not None, problems
        assert len(model.seen) == 2, "没有重试"

    def test_two_invalid_plans_give_up_with_problems(self):
        """重试一次后仍不合法 ⇒ (None, problems) ⇒ 调用方把任务置 FAILED。"""
        model = _model(
            AIMessage(content="完全不是 JSON"),
            AIMessage(content="还是没有 JSON"),
        )
        plan, problems = initializer(
            goal="g", employee="e", tools=[], max_steps=10, llm=model
        )
        assert plan is None
        assert problems, "不合法却没有问题清单"
        assert len(model.seen) == 2, "重试次数不对（决策 32：重试一次）"

    def test_too_many_steps_is_rejected(self):
        model = _model(AIMessage(content=_plan_json(11)), AIMessage(content=_plan_json(11)))
        plan, problems = initializer(
            goal="g", employee="e", tools=[], max_steps=10, llm=model
        )
        assert plan is None
        assert any("超过上限" in p for p in problems), problems


# ============================================================
# 收尾工具（决策 33）
# ============================================================


class TestFinishStepTool:
    def test_records_into_sink(self):
        sink: dict = {}
        tool = build_finish_step_tool(sink)
        assert tool.name == FINISH_STEP_TOOL
        out = tool.invoke(
            {"summary": "做完了", "notes": ["注意 X"], "artifacts": ["工单 1"]}
        )
        assert "[STEP_FINISHED]" in out
        assert sink["summary"] == "做完了"
        assert sink["notes"] == ["注意 X"]
        assert sink["artifacts"] == ["工单 1"]


# ============================================================
# 验收（决策 34）
# ============================================================


class TestAcceptance:
    def test_passed_is_parsed(self):
        model = _model(AIMessage(content='{"passed": true, "reason": "都齐了"}'))
        passed, reason = acceptance(criteria="c", summary="s", llm=model)
        assert passed is True
        assert reason == "都齐了"

    def test_failed_is_parsed(self):
        model = _model(AIMessage(content='{"passed": false, "reason": "少了第 3 条"}'))
        passed, reason = acceptance(criteria="c", summary="s", llm=model)
        assert passed is False
        assert "少了第 3 条" in reason

    def test_unparseable_output_fails_closed(self):
        """⚠️ 解析不出来 ⇒ **判不通过**（判不出真伪时放行 = 没验）。"""
        model = _model(AIMessage(content="看起来没问题"))
        passed, reason = acceptance(criteria="c", summary="s", llm=model)
        assert passed is False
        assert "无法解析" in reason


# ============================================================
# 工作者（决策 33）
# ============================================================


def _ctx() -> StepContext:
    return StepContext(
        goal="提交报销",
        plan=Plan(steps=(Step(1, "第 1 步", "做完"),)),
        current_index=1,
        employee_id="",
        employee_name="小 IT",
    )


def _pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


class TestWorker:
    def test_finish_step_ends_the_step(self):
        model = _model(_finish_call("查完了", ["发现缺发票"]))
        result = worker_step(ctx=_ctx(), pack=_pack(), llm=model)
        assert result.ok, result.reason
        assert result.summary == "查完了"
        assert result.notes == ("发现缺发票",)
        assert result.artifacts == ("A-1",)

    def test_free_text_finish_fails_the_step(self):
        """⚠️ 自由文本收尾 ⇒ 失败（决策 33：必须以 finish_step 结束）。"""
        model = _model(AIMessage(content="我大概做完了"))
        result = worker_step(ctx=_ctx(), pack=_pack(), llm=model)
        assert not result.ok
        assert result.kind == "no_finish_step"

    def test_budget_ceiling_fails_the_step_with_reason(self):
        """步内预算触顶 ⇒ 该步失败，且**写明哪一维爆了**。"""
        spam = AIMessage(
            content="",
            tool_calls=[
                {"name": "不存在的工具", "args": {}, "id": "c"} for _ in range(1)
            ],
        )
        model = _model(*[spam] * 30)
        result = worker_step(
            ctx=_ctx(), pack=_pack(), llm=model, budget=Budget(max_tool_calls=3, max_seconds=999)
        )
        assert not result.ok
        assert result.kind == "tool_calls"
        assert "工具调用触顶" in result.reason

    def test_finish_step_cannot_bypass_the_budget(self):
        """⭐ 收尾那次调用**也计入预算**（决策 33）。

        ⚠️ 曾经的漏洞：`finish_step` 的返回发生在预算判定**之前**
          ⇒ 「第 16 次才收尾」的步超了上限却判成功 ⇒ 预算成了一句空话。
        """
        spam = AIMessage(
            content="", tool_calls=[{"name": "不存在的工具", "args": {}, "id": "c"}]
        )
        model = _model(*([spam] * 15), _finish_call("终于收尾了"))
        result = worker_step(
            ctx=_ctx(),
            pack=_pack(),
            llm=model,
            budget=Budget(max_tool_calls=15, max_seconds=999),
        )
        assert not result.ok, "超预算的收尾竟然判成功"
        assert result.kind == "tool_calls", result.kind
        assert "工具调用触顶" in result.reason

    def test_pause_is_not_failure(self):
        """动作停进待审批 ⇒ **暂停**（不是失败）。"""
        spam = AIMessage(
            content="", tool_calls=[{"name": "不存在的工具", "args": {}, "id": "c"}]
        )
        model = _model(*[spam] * 5)
        result = worker_step(
            ctx=_ctx(),
            pack=_pack(),
            llm=model,
            budget=Budget(max_tool_calls=99, max_seconds=999),
            should_pause=lambda: True,
        )
        assert result.paused is True
        assert result.kind == "waiting_approval"

    def test_ask_user_is_not_bound(self):
        """⛔ 决策 37：无人值守第一版**不绑定** `ask_user`。"""
        model = _model(_finish_call())
        worker_step(ctx=_ctx(), pack=_pack(), llm=model)
        # 模型没绑工具时看不到清单 ⇒ 直接看提示词里的工具列表
        prompt = "\n".join(str(m.content) for m in model.seen[0])
        assert "ask_user" not in prompt


@pytest.mark.parametrize("marker", ["[harness:initializer]", "[harness:worker]", "[harness:acceptance]"])
def test_every_prompt_carries_its_marker(marker: str):
    """（反向自检）三个角色各带各的特征串，不会互相串味。"""
    prompts = [INITIALIZER_SYSTEM_PROMPT, WORKER_SYSTEM_PROMPT, ACCEPTANCE_SYSTEM_PROMPT]
    hits = [p for p in prompts if p.startswith(marker)]
    assert len(hits) == 1, f"{marker} 不唯一"
