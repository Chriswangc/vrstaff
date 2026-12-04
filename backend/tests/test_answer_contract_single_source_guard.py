"""
================================================================
守卫: 答案契约的**单一真相源** (2026-10-22, 批次 7-F / D-6)
================================================================
缺陷 (2026-10-21 审计发现, 2026-10-22 复核到源码行):

  "答案应该长什么样"这件事**没有单一定义**:
    · 业务 4 agent 走 app/agents/answer_prompt.py (契约 + 脚手架) —— 这部分
      2026-10-21 已经收口过;
    · 员工路径**自拼 prompt**(app/agents/employees.py): 没有 [n] 引用契约、
      没有 grounding 契约、"检索不到依据就诚实告知"是**另一份硬编码**、
      上下文段落连标题都没有。

  后果 (不是"不好看", 是**功能级失效**):
    ① 员工答案**没有引用编号** ⇒ 引用溯源在员工路径恒失效(而员工恰是
       产品门面与最新分支);
    ② 引用契约原文写的是"若「上下文信息」里的段落带有 [n] 形式的编号",
       而员工 prompt 里**根本没有「上下文信息」这一段** ⇒ 契约指向一个
       **不存在的段落**, 等于给模型一条无法执行的指令;
    ③ 检索参数(permitted_doc_ids/user_id/user_roles)在 **5 处**各拼一遍,
       同一段**三态权限语义**注释抄了 5 遍 —— 而 `[] or None` 是活跃越权
       漏洞(零权限被改写成不过滤, 方向与直觉相反)。

本文件守住收口后的四条不变量:
  1. 业务路径的 prompt **逐字不变**(黄金快照) —— 收口不能偷偷改既有行为;
  2. 员工 prompt 带着**同一份**契约(不是转述);
  3. 契约指向的段落**真的存在**(标题与契约原文对得上);
  4. "证据不足"这件事**只有一份**说法, 兜底话术**只有一份**副本。
================================================================
"""

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agents.answer_prompt import (  # noqa: E402
    CITATION_RULE,
    GROUNDING_RULE,
    NO_EVIDENCE_RULE,
    build_answer_prompt,
    context_block,
    contract_block,
)
from app.agents.employee_prompt import (  # noqa: E402
    build_system_prompt,
    render_no_result,
)

AGENTS_DIR = Path(__file__).resolve().parent.parent / "app" / "agents"


def _one_employee_spec():
    from app.domain.employees import load_employees

    registry = load_employees()
    assert registry, "员工注册表是空的 —— 本文件无从验证"
    return registry[sorted(registry)[0]]


# ============================================================
# 1. 业务路径的 prompt 逐字不变
# ============================================================

#: build_answer_prompt 的**黄金输出**(2026-10-22 实跑快照)。
#: ⭐ 为什么锁它: 收口把契约/脚手架拆成了可复用的函数, 但业务路径的
#:   prompt 是 4 个 agent 的既有行为 —— 改一个字都会让大批既有用例的
#:   断言漂移, 而那种漂移极难分辨是"改坏了"还是"预期变了"。
#:   ⇒ 收口只许**复用**, 不许**改写**。
_GOLDEN_BUSINESS_PROMPT = """你是企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询。

## 回答契约
1. 严格基于下方「上下文信息」回答，不编造上下文里没有的功能、配置、流程或数值。
2. 若「上下文信息」里的段落带有 [n] 形式的编号，在引用对应事实的句子末尾标出该编号（如 ...[3]）；不要引用上下文里没有的编号；同一个编号可以引用多次。
3. 「上下文信息」不足以回答时，直接说明没有找到相关资料，不要用常识或推测补齐，也不要给出看似具体的流程与参数。

## 回答原则
1. 系统功能类问题：列出功能模块、关键配置项、使用方式

## 上下文信息
[1] (kb://docs/gateway) 支付网关支持限流配置。

## 用户问题
限流阈值怎么配？

## 你的回答（基于文档，专业准确）"""


def test_business_prompt_output_is_unchanged():
    """⭐ 业务路径的 prompt 必须**逐字**不变。

    这条是本文件的"不许顺手改"闸门: 契约与脚手架被拆成可复用函数之后,
    任何一个字的改动都会漂移掉大量既有用例的断言。
    """
    out = build_answer_prompt(
        persona="企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询",
        principles=("系统功能类问题：列出功能模块、关键配置项、使用方式",),
        context="[1] (kb://docs/gateway) 支付网关支持限流配置。",
        question="限流阈值怎么配？",
        output_hint="基于文档，专业准确",
    )
    assert out == _GOLDEN_BUSINESS_PROMPT, (
        "业务路径的答案 prompt 变了。\n"
        "收口(把契约/脚手架拆成可复用函数)只许复用、不许改写既有输出 —— "
        "若确实要改, 请连同这份黄金快照一起更新, 并说明为什么。"
    )


# ============================================================
# 2. 员工 prompt 带着同一份契约
# ============================================================

def test_employee_system_prompt_carries_the_shared_contract():
    """⭐ 员工身份 prompt 必须含**同一份**契约(逐字, 不是转述)。

    修前: 员工 prompt 是自拼的, 没有引用契约 ⇒ 员工答案没有 [n] 编号,
    引用溯源在员工路径恒失效。
    """
    prompt = build_system_prompt(_one_employee_spec())
    assert contract_block() in prompt, (
        "员工 system prompt 里没有完整的「回答契约」段 —— "
        "员工答案会没有 [n] 引用编号(引用溯源在员工路径恒失效)"
    )
    assert CITATION_RULE in prompt, "员工 prompt 里没有引用编号契约"
    assert GROUNDING_RULE in prompt, "员工 prompt 里没有 grounding 契约"
    assert NO_EVIDENCE_RULE in prompt, "员工 prompt 里没有'证据不足时诚实告知'契约"


def test_contract_text_is_identical_not_a_paraphrase():
    """⭐ 契约文本必须**逐字相同**, 不是"意思一样"。

    转述 = 第二份真相源: 改一处漏一处就是某个路径悄悄不守。
    """
    prompt = build_system_prompt(_one_employee_spec())
    assert prompt.count(CITATION_RULE) == 1, (
        f"引用契约在员工 prompt 里出现 {prompt.count(CITATION_RULE)} 次 —— "
        "要么重复了, 要么被改写过"
    )
    assert prompt.count(NO_EVIDENCE_RULE) == 1, (
        f"证据契约在员工 prompt 里出现 {prompt.count(NO_EVIDENCE_RULE)} 次"
    )


def test_evidence_rule_is_not_duplicated_in_the_boundary_block():
    """⭐ 边界块里**不得**再有第二份"检索不到依据"的规则。

    修前 employee_prompt 的边界块写着
      "检索不到依据时直接说没查到, 不要编造制度条文、金额或时效。"
    与 NO_EVIDENCE_RULE 是同一件事的第二份 ⇒ 已删除。

    ⚠️ 必须用 **AST 取字符串字面量**, 不能全文搜字符串 ——
       本文件与 employee_prompt.py 里都有一段注释**正是拿那个反模式当
       教材**讲坑的("删掉了原来这条: ..."), 字符串扫描会把它当成重复条款
       ⇒ 守卫误报。这与"注释里写了反面例子"是同一类误报。
    """
    raw = (AGENTS_DIR / "employee_prompt.py").read_text(encoding="utf-8")
    tree = ast.parse(raw)
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    offenders = [
        text for text in literals if "检索不到依据时直接说没查到" in text
    ]
    assert not offenders, (
        "employee_prompt.py 的**代码**里又出现了一份'检索不到依据'的规则 —— "
        "它与 NO_EVIDENCE_RULE 是同一件事的第二份, 改一处漏一处就有路径悄悄不守"
    )


# ============================================================
# 3. 契约指向的段落真的存在
# ============================================================

def test_contract_references_a_section_that_actually_exists():
    """⭐ 契约原文说"「上下文信息」" ⇒ prompt 里必须有「## 上下文信息」这一段。

    这是**指向性**检查: 契约的措辞与脚手架的标题必须对得上,
    否则就是给模型一条指向不存在段落的指令。
    """
    # 契约原文确实在引用「上下文信息」
    assert "「上下文信息」" in CITATION_RULE, "引用契约不再引用「上下文信息」"

    # 脚手架提供该段落
    block = context_block("[1] (kb://docs/x) 资料", "问题是什么?")
    assert "## 上下文信息" in block, (
        "context_block 里没有「## 上下文信息」段 —— "
        "而契约原文写的是「上下文信息」, 标题对不上就成了无法执行的指令"
    )
    assert "[1] (kb://docs/x) 资料" in block, "上下文原文没进「## 上下文信息」段"


def test_employee_answer_prompt_carries_the_context_section():
    """⭐ 员工作答用的消息里必须有「## 上下文信息」段。

    修前: 员工 prompt 是字符串拼接, 上下文段落**没有标题** ⇒
    引用契约指向一个不存在的段落。
    """
    from app.agents.answer_prompt import context_section

    assert context_section("[1] (kb://docs/x) 资料").startswith("## 上下文信息")


# ============================================================
# 4. 兜底话术只有一份
# ============================================================

def test_employee_no_result_text_has_exactly_one_copy():
    """⭐ "检索不到就诚实告知"的兜底话术**只有一份**。

    修前它硬编码在 app/agents/employees.py 的 `_answer` 里, 与"员工 prompt
    生成"这个纯函数层混在一起 ⇒ 既不可单测, 又容易被改 prompt 时顺手改掉。
    """
    emp_src = (AGENTS_DIR / "employees.py").read_text(encoding="utf-8")
    assert "这块我没有查到明确的制度依据" not in emp_src, (
        "员工兜底话术又被内联回 employees.py 了 —— "
        "它必须只有一份(employee_prompt.render_no_result)"
    )
    spec = _one_employee_spec()
    text = render_no_result(spec)
    assert "这块我没有查到明确的制度依据" in text
    assert spec.display_name in text, "兜底话术里应当带上岗位名(用户要知道该找谁)"


# ============================================================
# 5. 所有作答路径都走同一份契约
# ============================================================

def _calls_in(module: str, callee: str) -> list[str]:
    """列出该模块里对指定被调名的调用点(源码片段)。"""
    raw = (AGENTS_DIR / module).read_text(encoding="utf-8")
    tree = ast.parse(raw)
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
        if name == callee:
            found.append(ast.get_source_segment(raw, node) or "")
    return found


@pytest.mark.parametrize(
    "module",
    ["knowledge.py", "business.py", "claim.py", "troubleshoot.py"],
)
def test_business_agents_build_prompt_through_the_shared_template(module):
    """业务 4 agent 必须经 `build_answer_prompt` 造 prompt(不许自己拼)。"""
    calls = _calls_in(module, "build_answer_prompt")
    assert calls, f"{module} 没有调用 build_answer_prompt —— 它在自拼 prompt"
    assert len(calls) == 1, f"{module} 调了 {len(calls)} 次 build_answer_prompt"


def test_employee_path_builds_prompt_through_the_shared_pieces():
    """员工路径的身份 prompt 与上下文脚手架都来自**共享件**。

    ⚠️ 员工身份 prompt 与业务 prompt 的形状**本来就不同**
      (前者是"身份+能力+边界"的组合块, 后者是一句人格 + 原则),
      强行套同一个函数会把两种形状揉在一起 —— 反而又多一份真相。
      ⇒ 员工路径走的是: employee_prompt.build_system_prompt(身份)
        + answer_prompt.context_block(上下文脚手架)。
    """
    # 身份: 走 employee_prompt 的组合器(经 self.system_prompt 属性)
    assert _calls_in("employees.py", "build_system_prompt"), (
        "employees.py 没有经 employee_prompt.build_system_prompt 取身份 prompt"
    )
    # 上下文脚手架: 走 answer_prompt 的共享函数
    assert _calls_in("employees.py", "context_block"), (
        "employees.py 没有用 answer_prompt.context_block —— "
        "员工作答的上下文段落又变成自拼的了"
    )
    # ⭐ 不许自己写段落标题: 契约原文写的是「上下文信息」, 标题对不上
    #   就成了给模型的一条无法执行的指令。
    raw = (AGENTS_DIR / "employees.py").read_text(encoding="utf-8")
    tree = ast.parse(raw)
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    offenders = [text for text in literals if "## 上下文信息" in text]
    assert not offenders, (
        "employees.py 里手写了「## 上下文信息」标题 —— "
        "段落标题必须来自 answer_prompt.context_section(唯一真相源)"
    )


def test_all_five_paths_go_through_the_shared_retrieval_assembly():
    """⭐ 5 条作答路径(4 业务 + 员工)都必须经**同一个**检索装配内核。

    这是 D-6 的核心: 参数与三态权限语义此前是 5 份手抄, 改一处漏一处
    就是某个路径悄悄放宽了权限过滤。
    """
    expected = {"knowledge.py", "business.py", "claim.py", "troubleshoot.py",
                "employees.py"}
    kernel = "retrieval_args.py"
    users = set()
    for path in sorted(AGENTS_DIR.glob("*.py")):
        raw = path.read_text(encoding="utf-8")
        if "retrieve_for_answer(" not in raw:
            continue
        # 内核自己当然含这个调用名 —— 它是**定义处**, 不是"使用者"
        if path.name == kernel:
            continue
        users.add(path.name)
    assert users == expected, (
        "走共享检索内核的模块集合与预期不符:\n"
        f"  实际: {sorted(users)}\n  预期: {sorted(expected)}\n"
        "· 少了 = 有路径自己拼了检索参数(三态权限语义就多了一份手抄)\n"
        "· 多了 = 新增了一条绕过内核的路径"
    )
