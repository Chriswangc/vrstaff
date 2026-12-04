"""
================================================================
模块名: answer_prompt.py
作用: 统一答案 prompt 模板 + 答案契约（引用规则/无结果话术）
级别: L0 工业基线（与 app/agents/{knowledge,business,troubleshoot,claim}.py 同级）
对应 SPEC: specs/agents-spec.md（答案契约）
对应面试题: Q2 提示词工程 / 契约优先于自由发挥

设计思路:
  1. ⭐ 为什么要有统一模板 (2026-10-21, 方案 D3):
     此前 4 个答题 agent 各写一份 SYSTEM_PROMPT, 形状一样、内容微调:
       - "严格基于上下文信息回答" 这一条在 4 份里各出现一次 (措辞还不一样)
       - "上下文不足时诚实告知" 这一条也在 4 份里各出现一次 (措辞还不一样)
       - 脚手架(## 上下文信息 / ## 用户问题 / ## 你的回答) 完全重复
     于是"答案应该长什么样"这件事**没有单一定义** ——
     加一条硬规则要改 4 个文件, 漏一个就有某个 agent 不守,
     而漏掉的那一个**不会报错**, 只是答案悄悄变差。
     统一模板把"契约"收到一处, 各 agent 只声明自己的**领域人格**。

  2. 契约有三条, 都是可执行的:
     ① 只依据上下文 (不编造)
     ② 引用编号: 上下文里每段带 [n], 答案引用事实时标出编号
     ③ 上下文不足时用**指定话术**诚实告知 (话术来自 profile, 不硬编码)

  3. ⚠️ 领域内容(人格、回答风格、输出形态)仍归各 agent ——
     模板不吞掉领域差异, 只统一"契约 + 脚手架"。

运行方式:
  python -m app.agents.answer_prompt
================================================================
"""

from collections.abc import Sequence

# ============================================================
# 契约条款
# ============================================================

#: 契约 ① 只依据上下文
GROUNDING_RULE = (
    "严格基于下方「上下文信息」回答，不编造上下文里没有的功能、配置、流程或数值。"
)

#: 契约 ② 引用编号
#:
#: ⭐ 为什么要有它: 检索上下文里每段都带一个编号 (形如 `[3] (kb://docs/x) ...`),
#:   那是**唯一**能把"答案里的哪句话来自哪段资料"对上的凭据。
#:   没有编号, 引用溯源就只能靠字符串匹配 —— 而用户真正需要的是
#:   "这句话的依据是哪一条"。
#:
#: ⚠️ 措辞是**条件式**的 ("若上下文里带编号"): 上下文为空时(检索无结果)
#:   模型不会去引用不存在的编号, 不会凭空造出 [1]。
CITATION_RULE = (
    "若「上下文信息」里的段落带有 [n] 形式的编号，"
    "在引用对应事实的句子末尾标出该编号（如 ...[3]）；"
    "不要引用上下文里没有的编号；同一个编号可以引用多次。"
)

#: 契约 ③ 上下文不足时诚实告知
NO_EVIDENCE_RULE = (
    "「上下文信息」不足以回答时，直接说明没有找到相关资料，"
    "不要用常识或推测补齐，也不要给出看似具体的流程与参数。"
)


# ============================================================
# 契约段 / 脚手架段 —— 两条路径共用 (2026-10-22, 批次 7-F)
# ============================================================
#
# ⭐ 为什么把它们从 build_answer_prompt 里**拆出来**:
#   此前"契约"与"脚手架"是 build_answer_prompt 的**内部实现**, 于是只有
#   业务 4 个 agent 能拿到它们 —— 员工路径自拼 prompt, 于是:
#     · 员工答案**没有 [n] 引用契约** ⇒ 引用溯源在员工路径恒失效
#     · 员工 prompt 里连"## 上下文信息"这一段都不存在, 而引用契约
#       原文写的是"若「上下文信息」里的段落带有 [n] 形式的编号" ——
#       **契约指向一个不存在的段落**, 等于给模型一条无法执行的指令
#   拆出来之后, 员工 prompt 与业务 prompt 用**同一份**契约与**同一段**
#   脚手架 ⇒ "答案应该长什么样"重新有了单一定义。
#
# ⚠️ build_answer_prompt 的**输出必须逐字不变**(守卫:
#   tests/test_answer_contract_single_source_guard.py 用黄金快照锁住) ——
#   它是 4 个业务 agent 的既有 prompt, 改一个字都会让全部既有用例的
#   断言漂移, 而那种漂移极难分辨是"改坏了"还是"预期变了"。

def contract_block() -> str:
    """「回答契约」段 —— 三条硬规则, 业务与员工共用。

    ⚠️ 条款**只有这一份**: 此前员工路径在 employee_prompt 的边界块里
    另写了一句"检索不到依据时直接说没查到…", 与 NO_EVIDENCE_RULE 语义
    重叠 —— 同一份真相手抄两遍, 改一处漏一处就是某个路径悄悄不守。
    """
    return "\n".join(
        [
            "## 回答契约",
            f"1. {GROUNDING_RULE}",
            f"2. {CITATION_RULE}",
            f"3. {NO_EVIDENCE_RULE}",
        ]
    )


def context_section(context: str) -> str:
    """「上下文信息」段 —— 检索结果原文 (含 [n] 编号)。

    ⚠️ 段落标题**必须**叫"上下文信息": 引用契约的原文是
    "若「上下文信息」里的段落带有 [n] 形式的编号" —— 标题对不上,
    契约就成了一条指向不存在段落的指令。
    """
    return "## 上下文信息\n" + (context or "(无)")


def context_block(context: str, question: str, output_hint: str = "") -> str:
    """「上下文信息 + 用户问题 + 你的回答」三段脚手架。"""
    tail = f"## 你的回答（{output_hint}）" if output_hint else "## 你的回答"
    return f"{context_section(context)}\n\n## 用户问题\n{question}\n\n{tail}"


def build_answer_prompt(
    *,
    persona: str,
    principles: Sequence[str] = (),
    context: str,
    question: str,
    output_hint: str = "",
) -> str:
    """拼装统一形状的答案 prompt。

    参数:
        persona: 一句话人格, 如 "企业内部知识管家, 负责解答内部系统的功能、配置、文档相关查询"
        principles: 该 agent 的**领域**回答原则 (只讲"怎么答", 不讲"必须答")
        context: 检索上下文原文 (含 [n] 编号)
        question: 用户问题原文
        output_hint: 输出一句话提示, 如 "基于文档，专业准确"

    ⚠️ context/question **不做任何转义** ——
       上下文与用户输入都是**不可信文本**, 但它们本来就该原样进 prompt。
       提示注入的防线在"如何检索"与"如何判定", 不在"把原文洗一遍"
       (洗一遍反而会破坏引用编号的对应关系)。
    """
    lines: list[str] = [f"你是{persona}。", "", contract_block()]
    if principles:
        lines += ["", "## 回答原则"]
        lines += [f"{i}. {p}" for i, p in enumerate(principles, start=1)]
    lines += ["", context_block(context, question, output_hint)]
    return "\n".join(lines)


# ============================================================
# 无结果话术: RoleSpec.no_result_text 是唯一真相源
# ============================================================
#
# ⭐ 2026-10-21 之前, 4 个 agent 各硬编码一份"检索无结果"话术, 而
#   profile 里的 RoleSpec.no_result_text 是个**僵尸字段** —— 没人读它,
#   改它不生效, 而 loader 还在强制要求它非空 (于是它成了"必须填但没人用"
#   的假配置)。
#   症状: 想统一话术只能改 4 个文件, 漏一个就有某个 agent 的话术还是旧的;
#   而 profile 上看到的那份**不是真正生效的那份**。
#
# 现在: profile 是唯一真相源, agent 从这里取。
# ⚠️ 取不到时**必须抛**, 不能静默给个空串 ——
#   空串 = 检索无结果时给用户一个空回答, 比难看的兜底文案更糟。

def no_result_text(intent_id: str) -> str:
    """取某意图的"检索无结果"话术 (来自 profile)。"""
    from app.domain.loader import get_profile

    spec = get_profile().intent(intent_id)
    if spec is None:
        raise KeyError(
            f"profile 里没有意图 {intent_id!r} —— 取不到它的无结果话术"
        )
    text = (spec.role.no_result_text or "").strip()
    if not text:
        raise ValueError(
            f"意图 {intent_id!r} 的 role.no_result_text 为空 —— "
            "检索无结果时会给用户一个空回答"
        )
    return text


# ============================================================
# 检索降级说明: 区分「没找到」与「算不出来」
# ============================================================
#
# ⭐⭐ 2026-10-29(批次 8-E)浏览器级走查抓到的真缺陷:
#   降级档下五路召回全灭 ⇒ `failed_paths` 非空 ⇒ 检索返回 0 条
#   ⇒ agent 走 no_result_text ⇒ 用户看到的是
#     「抱歉, 我目前的知识库中没有找到相关系统文档。」
#   —— 而真相是"**检索能力当前不可用**"。
#
#   ⇒ 把"算不出来"说成"没有", 正是本项目反复禁止的那一类:
#     · 办公室: "降级" ≠ "全员空闲"(unknown 状态必须存在)
#     · 大盘:   "节点数" 不是被静默降级掉的 0
#     · 观测页: "查不到" ≠ "没有"
#   ⇒ 降级必须**说出口**: 让用户知道"这不是没有, 是暂时查不了"。
#
#   ⭐ 而信号**早就有了**: `hybrid_retrieve` 返回 `failed_paths`
#     (graph_rag.py 里甚至写着"降级必须可观测, 否则用户拿到降级答案却
#     以为那是正常答案") —— 只是**对话层没人消费**它。
#
# ⭐⭐ 2026-11-23 补: 本函数讲的是「**没找到**」（检索全灭 ⇒ 0 命中）。
#   兄弟情形「**找到的是弱证据**」（检索半残：语义路故障，只剩 BM25 词面命中）
#   的判据与文案在 **app/agents/retrieval_truth.py**
#   （`classify_retrieval_evidence` / `retrieval_unreliable_notice`）。
#   ⚠️ 两份文案必须**分清**：一份说"查不到"，一份说"查到的不可全信" ——
#     混成一份就是把两件事说成一件事。

def retrieval_degraded_notice(failed_paths: list[str] | None) -> str:
    """检索**降级**时给用户的说明 (没有降级 ⇒ 空串)。

    ⚠️ 没有降级时必须返回**空串** —— 调用方据此不追加任何东西。
    绝不能给正常路径也加一句"可能不完整": 那是在所有答案上撒怀疑,
    等于把真降级也淹没了。
    """
    if not failed_paths:
        return ""
    return (
        "（提示：本次检索能力部分降级，知识库未被完整检索，"
        "因此“未找到”并不代表知识库里没有相关内容；"
        "如需准确结果，请稍后重试或联系运维确认服务状态。）"
    )


def no_result_answer(intent_id: str, failed_paths: list[str] | None = None) -> str:
    """检索无结果时给用户的正文 = profile 话术 + (可选)降级说明。

    ⭐ 唯一出口: 三个检索型 agent(知识/业务/工单)都走这里,
    免得谁漏了降级说明 ⇒ 又变成"算不出来"被说成"没有"。
    """
    text = no_result_text(intent_id)
    notice = retrieval_degraded_notice(failed_paths)
    return f"{text}\n\n{notice}" if notice else text


if __name__ == "__main__":  # pragma: no cover - 手工自检
    print("=" * 68)
    print("答案 prompt 模板自检")
    print("=" * 68)
    print(build_answer_prompt(
        persona="企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询",
        principles=(
            "系统功能类问题：列出功能模块、关键配置项、使用方式",
            "配置类问题：给出配置路径/参数名/默认值，标注来源文档",
        ),
        context="[1] (kb://docs/gateway) 支付网关支持限流配置。\n[2] (bm25) 退款规则见手册。",
        question="限流阈值怎么配？",
        output_hint="基于文档，专业准确",
    ))
    print()
    for intent_id in ("knowledge", "business", "troubleshoot", "claim"):
        print(f"[{intent_id}] {no_result_text(intent_id)}")
