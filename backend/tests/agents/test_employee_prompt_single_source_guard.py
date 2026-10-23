"""
================================================================
测试: 员工 prompt 的工具调用契约必须**只有一份出处**（审计 P5）
================================================================
批次 7-J · P5。守的不变量:

  S1  工具调用契约的**字面量**在整个模块里只出现一次 ⇒ 只有一处可改
  S2  拼出来的 prompt 里, 契约**恰好出现一次**（业务系统 + 工具同时存在时
      也不能说两遍 —— 两份副本迟早漂移, 且模型会收到重复指令）
  S3  **没有工具**时 prompt 里不得出现契约 ⇒ "必须调用工具"在没工具时是
      一条**无法执行**的指令（与 7-F 修掉的"契约指向不存在的段落"同族）
  S4  旧的那份重复措辞必须**消失**（否则等于没改）
  S5  每个员工（有工具时）都恰好一份

⚠️ 为什么这条要**单独**一份守卫, 而不是只在 test_employee_prompt.py 里加两行:
  那份文件守的是"prompt 有什么内容"; 这份守的是"prompt **没有重复**"——
  后者是**结构**不变量, 靠内容断言抓不到(两份都在时, 内容断言照样全绿)。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agents.employee_prompt import (  # noqa: E402
    TOOL_CALL_CONTRACT,
    build_system_prompt,
)
from app.domain.employees import load_employees  # noqa: E402

#: 旧的那份重复措辞(P5 的病灶)。它必须从模块里消失。
_OLD_DUPLICATE = "不许只口头说已经办好了"

_MODULE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "app", "agents", "employee_prompt.py"
)


def _module_source() -> str:
    with open(_MODULE_PATH, encoding="utf-8") as fh:
        return fh.read()


def _code_string_constants(path: str) -> list[str]:
    """模块里**代码中**的字符串常量(不含 docstring 与注释)。

    ⚠️ 为什么用 AST 而不是"数文本出现次数":
      本模块的注释里**故意**引用了旧措辞与契约原文(讲清楚为什么改) ⇒
      文本计数会把**注释**当成副本 ⇒ 假红。
      而"副本"要数的是**会被拼进 prompt 的代码字符串** ⇒ 取 AST 的
      ast.Constant, 并剔除 docstring(它们也是 Constant, 但不是可执行内容)。
      ⇒ 同款通则: 要按"引用了什么"判定 ⇒ 就取结构, 不要绕道文本。
    """
    import ast

    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    docstring_ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        if not isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            docstring_ids.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstring_ids
    ]


def _spec():
    return load_employees()["finance"]


class TestContractHasOneSource:
    def test_literal_appears_exactly_once_in_module(self):
        """S1: 契约的字面量在**代码**里**只能有一份**。

        ⚠️ 这条是 P5 的核心: 副本一旦回来, "改一处漏一处"的老毛病就回来了,
        而**内容**断言(S2/S3)未必抓得到(两份措辞不同时, 计数会变成 2,
        但如果有人把第二份写成完全不同的措辞, 就抓不到了 ⇒ 需要这条源码级断言)。
        """
        constants = _code_string_constants(_MODULE_PATH)
        count = sum(1 for c in constants if c == TOOL_CALL_CONTRACT)
        assert count == 1, (
            f"工具调用契约的副本有 {count} 份(应为 1 份)⇒ 同一规则又有多个出处了"
        )

    def test_old_duplicate_wording_is_gone(self):
        """S4: 旧措辞不得再出现在**会被拼进 prompt 的代码字符串**里。

        ⚠️ 注释里引用旧措辞是**允许的**(那是在讲为什么改), 所以这里数的是
        代码字符串常量, 不是全文。
        """
        constants = _code_string_constants(_MODULE_PATH)
        offenders = [c for c in constants if _OLD_DUPLICATE in c]
        assert not offenders, (
            f"旧的那份重复措辞还在代码字符串里 ⇒ 契约仍然有两份副本: {offenders}"
        )

    def test_old_duplicate_wording_not_in_rendered_prompt(self):
        """S4 的行为侧: 拼出来的 prompt 里不许再出现旧措辞。"""
        prompt = build_system_prompt(
            _spec(),
            tool_names=["mcp_finance_submit_reimbursement"],
            bound_systems=["hr_server"],
        )
        assert _OLD_DUPLICATE not in prompt


class TestAssembledPromptHasOneContract:
    def test_contract_appears_once_with_tools_and_systems(self):
        """S2: 业务系统 + 工具同时存在时, 契约**只说一遍**。

        这正是 P5 的原始病灶: 员工同时有绑定系统与工具时, 拼出来的 prompt
        把同一条规则说了两遍(而且措辞不同)。
        """
        prompt = build_system_prompt(
            _spec(),
            tool_names=["mcp_finance_submit_reimbursement"],
            bound_systems=["hr_server"],
        )
        count = prompt.count(TOOL_CALL_CONTRACT)
        assert count == 1, f"契约在 prompt 里出现了 {count} 次(应为 1 次)"

    def test_contract_appears_once_with_tools_only(self):
        prompt = build_system_prompt(
            _spec(), tool_names=["mcp_finance_submit_reimbursement"]
        )
        assert prompt.count(TOOL_CALL_CONTRACT) == 1

    def test_no_contract_without_tools(self):
        """S3: 没工具时不得出现契约。

        反向风险: 让模型收到一条它**无法执行**的指令(没有工具可调),
        要么它假装调了(撒谎), 要么它困惑 —— 两者都比不给指令更糟。
        """
        prompt = build_system_prompt(_spec(), bound_systems=["hr_server"])
        assert TOOL_CALL_CONTRACT not in prompt, (
            "没有工具却要求'必须调用工具' ⇒ 给模型一条无法执行的指令"
        )

    @pytest.mark.parametrize("eid", sorted(load_employees().keys()))
    def test_every_employee_has_at_most_one_contract(self, eid):
        """S5: 每个员工(有工具时)都恰好一份。"""
        spec = load_employees()[eid]
        prompt = build_system_prompt(spec, tool_names=["probe_tool"], bound_systems=["x_server"])
        assert prompt.count(TOOL_CALL_CONTRACT) == 1, f"{eid} 的 prompt 契约不是一份"

    def test_bound_systems_statement_survives(self):
        """删掉重复句**不能**把"接入了什么"一起删掉。

        ⚠️ 修 P5 最容易犯的错: 顺手把整块 `_system_block` 删了 ⇒ 员工不再
        说自己接入了哪些系统 ⇒ 边界信息丢失(比重复更糟)。
        """
        prompt = build_system_prompt(_spec(), bound_systems=["hr_server"])
        assert "我已接入业务系统: hr_server" in prompt
        unbound = build_system_prompt(_spec())
        assert "没有接入" in unbound, "没绑定系统时必须如实说没有接入"
