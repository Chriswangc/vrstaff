"""
================================================================
测试: 内核工具指引必须**只有一份出处**（切片 1 改写）
================================================================
批次 7-J · P5 的内核版：旧员工提示（`app/agents/employee_prompt.py`）里
工具调用契约被写了两遍 ⇒ 同一规则有两个出处 ⇒ 改一处漏一处。
切片 1 之后旧模块删除, 契约的**新家**是 `app/kernel/prompt.py::TOOL_GUIDE`
（领域无关的工具使用指引，规约决策 6 的第 3 段）。

⚠️ 为什么要**单独**一份守卫，而不是只在身份守卫里加两行:
  那份守的是"提示里有什么内容"; 这份守的是"提示**没有重复**"——
  后者是**结构**不变量, 靠内容断言抓不到(两份都在时, 内容断言照样全绿)。

本文件守的不变量:
  G1 工具指引的**字面量**在 kernel/prompt.py 里只出现一次 ⇒ 只有一处可改
     （用 AST 取**代码字符串常量**, 剔除 docstring 与注释 ——
       注释里引用原文是为了讲清"为什么改", 文本计数会假红）
  G2 装配后的系统提示里, 工具指引**恰好出现一次**
     （拼两遍 ⇒ 模型收到重复指令; 拼零遍 ⇒ 指令缺失）
  G3 主管与岗位两条路径**都**带工具指引
     （岗位身份段不该把工具指引挤掉）
  G4 工具指引必须点出**可用的工具名与两条承重约定**:
     先检索后作答（knowledge_search）/ 引用来源编号（[n]）/
     转人工要说明受理组（transfer_to_human）

⚠️ 被删掉的部分（随功能删除, 见 docs/baseline/slice1-triage-C.md）:
  · 旧契约措辞"不许只口头说已经办好了"是否消失 —— 那条判据属于
    **已删除的旧员工提示模块**（`TOOL_CALL_CONTRACT` 随它一起没了）,
    新内核没有第二份契约可比 ⇒ 由 G1（只有一份出处）承担同类职责。
  · "没有工具时不得出现契约" —— 内核工具集是**恒定**的（切片 1 绑定五个）,
    不存在"这个员工没有工具"的分支 ⇒ 该判据无处可守。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

#: kernel/prompt.py 的路径（源码级断言要按"引用了什么"判定 ⇒ 取结构）。
PROMPT_MODULE_PATH = (
    Path(__file__).resolve().parents[2] / "app" / "kernel" / "prompt.py"
)

#: 工具指引必须点名的工具（模型唯一的使用说明就是这段文字）。
REQUIRED_TOOL_NAMES = ("knowledge_search", "transfer_to_human")

#: 引用来源编号的写法（答案里的 [n] 必须对应检索结果的编号）。
CITATION_MARK = "[n]"

#: 转人工必须说明受理组（承重墙：转人工路径也必带受理组与热线）。
TRANSFER_BOUNDARY_WORD = "受理组"


def _api():
    """取**当前**的 kernel.prompt 符号（conftest 每个用例前后会重载 app.*）。"""
    from app.kernel import prompt

    return prompt


def _pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _code_string_constants(path: Path) -> list[str]:
    """模块里**代码中**的字符串常量(不含 docstring 与注释)。

    ⚠️ 为什么用 AST 而不是"数文本出现次数":
      本模块的注释里**故意**引用了旧措辞与契约原文(讲清楚为什么改) ⇒
      文本计数会把**注释**当成副本 ⇒ 假红。
      而"副本"要数的是**会被拼进 prompt 的代码字符串** ⇒ 取 AST 的
      ast.Constant, 并剔除 docstring(它们也是 Constant, 但不是可执行内容)。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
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


# ============================================================
# G1 —— 单一出处
# ============================================================


class TestToolGuideHasOneSource:
    def test_literal_appears_exactly_once_in_module(self):
        """G1: 工具指引的字面量在**代码**里**只能有一份**。

        ⚠️ 这条是 P5 的核心: 副本一旦回来, "改一处漏一处"的老毛病就回来了,
        而**内容**断言(G2/G3/G4)未必抓得到(两份措辞不同时, 内容断言照样绿)。
        """
        prompt = _api()
        constants = _code_string_constants(PROMPT_MODULE_PATH)
        count = sum(1 for c in constants if c == prompt.TOOL_GUIDE)
        assert count == 1, (
            f"工具指引的副本有 {count} 份(应为 1 份)⇒ 同一规则又有多个出处了"
        )


# ============================================================
# G2 / G3 —— 装配后恰好一次, 两条路径都有
# ============================================================


class TestAssembledPromptHasOneToolGuide:
    def _build(self, employee=None):
        prompt = _api()
        return prompt.build_system_prompt(_pack(), employee=employee)

    def test_guide_appears_exactly_once(self):
        """G2: 拼出来的提示里, 工具指引**只说一遍**。"""
        prompt = _api()
        count = self._build().count(prompt.TOOL_GUIDE)
        assert count == 1, f"工具指引在提示里出现了 {count} 次(应为 1 次)"

    def test_chief_prompt_has_the_guide(self):
        """G3: 主管路径也有工具指引。"""
        prompt = _api()
        assert prompt.TOOL_GUIDE in self._build(None)

    def test_employee_prompt_has_the_guide(self):
        """G3: 岗位路径也有工具指引（身份段不许把它挤掉）。"""
        prompt = _api()
        emp = prompt.find_employee(_pack(), _pack().employee_ids[0])
        assert emp is not None
        assert prompt.TOOL_GUIDE in self._build(emp)


# ============================================================
# G4 —— 指引必须说清关键事
# ============================================================


class TestToolGuideStatesTheEssentials:
    def test_guide_names_the_tools_it_refers_to(self):
        """G4: 指引里提到的工具必须**点名**（模型照着名字调）。"""
        prompt = _api()
        for name in REQUIRED_TOOL_NAMES:
            assert name in prompt.TOOL_GUIDE, f"工具指引没有点名 {name}"

    def test_guide_explains_the_citation_number(self):
        """G4: 引用编号要解释清楚（否则答案里的 [n] 是噪声）。"""
        prompt = _api()
        assert CITATION_MARK in prompt.TOOL_GUIDE, (
            "工具指引没有解释引用来源编号"
        )

    def test_guide_requires_the_transfer_group(self):
        """G4: 转人工必须说明受理组（承重墙：转人工路径也必带受理组与热线）。"""
        prompt = _api()
        assert TRANSFER_BOUNDARY_WORD in prompt.TOOL_GUIDE, (
            "工具指引没有要求转人工时说明受理组"
        )
