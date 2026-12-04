"""
================================================================
模块名: fusion.py
作用: 答案融合 Agent — 整合多个 Agent 的输出，生成最终回答
级别: L0 工业基线（已生产可用）
对应 SPEC: US-05 转人工 / 答案融合策略
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q4 Agentic RAG 与传统 RAG 差异
对比课程: L4.01 Agentic RAG 多 Agent 协同 / L4.06 可观测

设计思路:
  1. 优先链: business > knowledge > troubleshoot > claim > supervisor > general
     → business 优先是因为业务专家的回答通常最完整，知识管家次之
     ⭐ 优先链来自 DomainProfile.fusion_priority, 换领域时可重排
  2. transfer 意图特化：直接生成"转人工"模板（无需 LLM）
     ⭐ 模板文案来自 DomainProfile.transfer.handoff_text —— 热线此前在这里、
     safety.py、chat.py、frontend 各一份（共 4 份），现已统一
  3. 不调用 LLM，纯字符串拼接 + 优先级选取（零 LLM 成本、零延迟）
     ⭐⭐ 2026-10-21 (方案 D5): 只有**≥2 个 agent 产出**时才走一次
        "小 LLM 合并"（temperature=0.1）把其余产出作为"补充要点"并进去。
        **单 agent 产出时逐字保持今天的行为** —— 绝大多数请求走的是
        这一条, 所以成本与延迟不受影响。
  4. 添加 AIMessage 到 messages：完成 LangGraph 对话消息链
  5. 兜底回答：所有 agent_outputs 都为空时返回"无法处理"

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类
  - AIMessage: langchain_core.messages 标准消息类型
  - AgentState.messages: 使用 add_messages reducer，自动追加
  - 注: L4.01 Agentic RAG 会演示"动态多 Agent 协同"，fusion 策略会更复杂
================================================================
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.base import BaseAgent
from app.domain.loader import get_profile
from app.graph.dispatch_log import current_hop, latest_produce_hop
from app.graph.dispatch_log import entries as dispatch_entries
from app.graph.state import AgentState

_PROFILE = get_profile()


def select_primary(agent_outputs: dict | None) -> tuple[str, str]:
    """按 profile.fusion_priority 选出**主答案**, 返回 (输出键, 答案文本)。

    ⭐ 为什么抽成函数 (2026-10-21, 方案 E1):
      此前有两份**各自硬编码**的答案优先级:
        · fusion.py:  `_PROFILE.fusion_priority`      ← 跟 profile 走
        · safety.py:  硬编码 business→knowledge→troubleshoot→claim (4 个键)
      两份的前 4 项恰好一致, 所以平时看不出问题 —— 但 safety 那份**漏了**
      supervisor 与 general。于是 supervisor 直接作答时(supervisor_decision
      = "direct"), safety 读到空答案 → **直接 return, 一条免责声明都没加**,
      而那条答案照样发给用户。
      症状: 用户偶尔看到一条没有"信息声明"的答案, 而界面上的转人工/免责声明
      规则全都正常 —— 因为规则本身没坏, 只是**没被应用到那条答案上**。
      这类"规则漏了一条路径"的缺陷最难发现: 常规路径全绿。

    ⚠️ 返回 (key, value) 而不是只返回 value ——
      safety 要把改写后的答案**写回同一个键**, 否则会出现
      "改的是 A 键、融合读的是 B 键"的错位 (改写白做)。
    """
    outputs = agent_outputs or {}
    for key in _PROFILE.fusion_priority:
        value = outputs.get(key)
        if value:
            return key, value
    return "", ""


# ============================================================
# 转人工提示文案 (2026-10-21 从 safety.py 搬到这里)
# ============================================================
#
# ⭐ 为什么搬家:
#   分层融合要在合并**之前**把"提示段"从正文里摘出来、合并**之后**
#   原样贴回 —— 否则 LLM 改写正文时会顺手把合规声明改掉或丢掉。
#   而转人工提示也是一段"提示段", 它此前住在 safety.py 里, fusion 拿不到:
#   **safety 反过来 import fusion**(select_primary), 反向 import 就是循环导入。
#   于是把文案的**构造**放到下游模块(fusion), 上游(safety)照常 import ——
#   依赖方向永远是"下游被上游依赖"。

TRANSFER_HANDOFF = dict(_PROFILE.transfer.groups)
TRANSFER_NEXT_STEPS = _PROFILE.transfer.next_steps


def build_transfer_hint(intent: str = "general") -> str:
    """按意图给出对应的转交说明 + 可执行的下一步"""
    target = TRANSFER_HANDOFF.get(intent or "general", TRANSFER_HANDOFF["general"])
    return (
        f"\n\n> **已为您转交【{target}】**，请稍候。"
        f"{TRANSFER_NEXT_STEPS}"
    )


# ============================================================
# 分层融合: 补充要点 (方案 D5)
# ============================================================

#: 合并 LLM 的温度 —— 合并是"整理", 不是"创作" → 低温度
MERGE_TEMPERATURE = 0.1

#: 合并失败时的降级标记 (进 degradations 侧车)
DEGRADATION_MERGE_FAILED = "merge_llm_failed"

#: 合并用的提示词
#:
#: ⚠️ 第 3 条(原样保留 [n] 引用编号)是**引用契约**的要求:
#:   引用编号是"答案里哪句话来自哪段资料"的唯一凭据
#:   (app/agents/citation.py)。合并时重编号或删掉, 幻觉校验器
#:   就会把本来有据可依的话判成"引用了不存在的编号"。
_MERGE_PROMPT = (
    "你在整理同一个问题的多份回答, 请输出一份合并后的最终回答。\n"
    "硬性要求:\n"
    "1. 以【主答案】为主体, 主答案里的任何事实、数字、步骤都不要丢。\n"
    "2. 【补充要点】里与主答案不冲突的信息要并入正文; "
    "若与主答案冲突, 以主答案为准, 冲突的补充要点不要写进去。\n"
    "3. **原样保留所有 [n] 形式的引用编号**, 不要重新编号, 不要删除。\n"
    "4. 不要新增任何原文里没有的事实。\n"
    "5. 只输出合并后的正文, 不要写前言、结语或自我说明。"
)


def output_key_label(key: str) -> str:
    """输出键 → 展示名 (角色名)。

    ⭐ 从 profile 的 intents 派生 (intent id 与输出键同名),
    不写一份手写映射 —— 手写的那份迟早与 profile 漂移,
    而漂移的表现是"补充要点的标签写错", 没有任何报错。
    """
    for spec in _PROFILE.intents:
        if spec.id == key:
            return spec.role.agent_label or spec.role.name
    return key


def select_primary_for_state(state: AgentState) -> tuple[str, str]:
    """选主答案: **本跳产出优先**, 否则退回静态 fusion_priority。

    ⭐⭐ 为什么要有这个函数 (2026-10-21, 人工决策:「第二跳产出优先于静态优先级」):

      回环第二跳的意义是"另一个 agent 带来了新信息"。若主答案仍按**静态**
      fusion_priority 选, 就会出现:

        hop1 = business_agent  → 写 "business"
        hop2 = knowledge_agent → 写 "knowledge"
        静态优先级 business > knowledge → 主答案仍是 hop1 那条

      两个后果:
        ① **新信息让位**: 第二跳的产出只能作为"补充要点"并进去, 而合并提示词
           写的是"若与主答案冲突, 以主答案为准" → **冲突时新信息被丢弃**,
           于是第二跳白跑(它本该带着不同的检索结果来补第一跳的不足)。
        ② ⭐ **升级信号不随跳推进**: 安全层的回环判据读的是**主答案**,
           也就是 hop1 那条 → 重算一遍"还是没引用" → 下一跳拿到的是同一个
           信号 → 判据永远指向同一个问题, 再跳也是白跳。

      处置: **本跳的产出**作为主答案, 上一跳的答案降级为"补充要点"
      (D5 分层融合会把它们并进去) → 用户既拿到新信息, 也不丢旧信息。

    ⚠️ 同一 output_key 被覆盖时(员工复用 knowledge/business 键)行为**不变** ——
      agent_outputs 里只剩新的那份, 选谁都一样。
    ⚠️ 本跳没产出记录时(例如直接调 fusion 的测试)退回静态优先级 ——
      静态优先级仍然管"多个 agent 在同一轮里都产出了"的那种情形。
    """
    outputs = state.get("agent_outputs") or {}
    # ⭐⭐ 判据必须是"最近一批产出的 hop"(latest_produce_hop), 不能用 current_hop:
    #   fusion 在 safety 之后执行, 而 safety 返回前已把本跳的 escalation 记录
    #   追加进 dispatch_log → 此刻 current_hop 已 +1, 与产出记录的 hop 永远
    #   错开一位 → "本跳产出优先"恒失效, 悄悄退回静态优先级。
    #   详见 dispatch_log.latest_produce_hop 的 docstring。
    hop = latest_produce_hop(state)
    # 本跳的产出记录(可能多个, 取**最后一个** —— 后写赢)
    hop_keys = [
        e.get("output_key")
        for e in dispatch_entries(state)
        if e.get("type") == "produce" and e.get("hop") == hop and e.get("output_key")
    ]
    for key in reversed(hop_keys):
        value = outputs.get(key)
        if value:
            return key, value
    return select_primary(outputs)


def supplementary_items(agent_outputs: dict | None, primary_key: str) -> list[tuple[str, str]]:
    """除主答案外的**其他 agent 产出** (补充要点候选)。

    ⚠️ 按 fusion_priority 的顺序取, 不按 dict 的插入顺序 ——
       顺序决定补充要点的呈现次序, 必须是确定的。
    """
    outputs = agent_outputs or {}
    out: list[tuple[str, str]] = []
    for key in _PROFILE.fusion_priority:
        if key == primary_key:
            continue
        text = (outputs.get(key) or "").strip()
        if text:
            out.append((key, text))
    return out


def _notice_texts(intent: str = "general") -> tuple[str, ...]:
    """本轮可能出现的 4+1 段"提示文本" (安全层追加的那些)。

    ⚠️ 全部取自 profile —— 唯一真相源, 不在这里硬编码一份
       (此前 safety/chat/frontend 各有一份, 已经漂过)。
    """
    s = _PROFILE.safety
    return (
        s.disclaimer,
        s.ticket_timeline_notice,
        s.confidential_notice,
        s.privacy_notice,
        build_transfer_hint(intent),
    )


def split_notices(text: str, intent: str = "general") -> tuple[str, list[str]]:
    """把答案拆成 (正文, 提示段列表)。

    ⭐ 为什么合并**之前**必须拆:
      合并是 LLM 改写 —— 它不知道哪几段是"合规声明 / 工单时效 / 转人工提示",
      只会当成普通正文重写, 于是"安全层加了声明"这件事在最终答案上消失。
      症状极具误导性: safety_checks 里 disclaimer_added 仍然是 True,
      但最终答案里一个合规关键词都没有 —— 标志说加了, 文本上没了。
      处置: 提示段**原样摘出**、合并只发生在正文上、合并后**逐字贴回**。
    """
    body = text or ""
    found: list[str] = []
    for n in _notice_texts(intent):
        if n and n in body:
            body = body.replace(n, "")
            found.append(n)
    return body, found


def structured_merge(primary_body: str, supplements: list[tuple[str, str]]) -> str:
    """结构化拼接 —— LLM 不可用/失败时的降级路径。

    ⚠️ 降级**不丢内容**: 主答案与补充要点都原样保留,
       只是不做自然语言合并 —— 这是"少一点可读性"而不是"少一点信息"。
    """
    parts = [primary_body]
    for key, text in supplements:
        parts.append(f"\n\n**补充要点（{output_key_label(key)}）**\n{text}")
    return "".join(parts)


def merge_answers(
    primary_body: str,
    supplements: list[tuple[str, str]],
) -> tuple[str, bool]:
    """把主答案正文与补充要点合并。返回 (合并后正文, 是否降级)。

    ⚠️ 失败语义: LLM 不可用/超时/返回空 → **结构化拼接 + 标注降级**,
       绝不把原文丢掉。降级标记由调用方写进 degradations 侧车。
    """
    supplement_text = "\n\n".join(
        f"【{output_key_label(key)}】\n{text}" for key, text in supplements
    )
    try:
        # ⚠️ 延迟导入: --dry-run / 单元测试不该因为导入而拉起 LLM 工厂
        from app.utils.llm import chat_invoke, get_llm

        resp = chat_invoke(
            get_llm(temperature=MERGE_TEMPERATURE),
            [
                SystemMessage(content=_MERGE_PROMPT),
                HumanMessage(
                    content=f"【主答案】\n{primary_body}\n\n【补充要点】\n{supplement_text}"
                ),
            ],
            node="answer_fusion",
        )
        merged = str(getattr(resp, "content", "") or "").strip()
        if not merged:
            raise RuntimeError("合并 LLM 返回空内容")
        return merged, False
    except Exception as exc:  # noqa: BLE001 - 合并失败必须降级, 不能让整轮失败
        from app.utils.logging_config import get_logger

        get_logger(__name__).warning(
            "[fusion] 补充要点合并失败, 降级为结构化拼接: %s: %s",
            type(exc).__name__,
            exc,
        )
        return structured_merge(primary_body, supplements), True


class AnswerFusionAgent(BaseAgent):
    """答案融合 Agent"""

    name = "answer_fusion"
    description = "融合多个 Agent 的中间结果，生成最终回答"

    def __call__(self, state: AgentState) -> dict:
        # ⚠️ AGENTS.md §11.2: state.get(k, default) 在键值是 None 时
        #   仍返回 None, 下面 `{**agent_outputs, ...}` 会抛
        #   "TypeError: 'NoneType' object is not a mapping"。
        #   必须 (state.get(k) or default)。守卫: tests/test_state_get_default_trap.py
        agent_outputs = state.get("agent_outputs") or {}
        intent = state.get("intent") or ""

        # 转人工特殊处理
        if intent == "transfer":
            # ⚠️ 文案来自 profile（此前这里硬编码热线，与 safety/chat/frontend 共 4 份）
            final_answer = _PROFILE.transfer.handoff_text
            # ⭐⭐ 2026-10-21: 转人工是**短路路径** ——
            #   profile 里 transfer 的 short_circuit="answer_fusion",
            #   route_after_intent 直接进融合节点, **整层绕过了 safety_compliance**。
            #   于是这份对外文案**一条免责声明都没有**(实测 handoff_text 不含
            #   4 个合规关键词中的任何一个), 黄金集的合规声明覆盖率因此是
            #   95.8%(48 条里 2 条缺), CI 门禁一票否决。
            #
            #   ⭐ 为什么放在这里而不是"让 transfer 也过 safety":
            #     过 safety 需要 transfer 路径有一个业务 agent 产出答案,
            #     而转人工恰恰**没有** —— 硬造一个只会让链路更绕。
            #     而合规声明是"**每一条对外答案**都要带"的东西,
            #     所以在"产出对外答案"的那一层补上, 才是它的正确位置。
            #
            #   ⚠️ 声明文本取自 profile (唯一真相源), 不在这里硬编码一份 ——
            #     此前 safety/chat/frontend 各有一份, 已经漂过。
            #   ⚠️ 已经在 safety 层加过就不重复加 (safety_checks.disclaimer_added)。
            if not (state.get("safety_checks") or {}).get("disclaimer_added"):
                final_answer += _PROFILE.safety.disclaimer
            self.log("转人工处理")
            return {
                "messages": [AIMessage(content=final_answer)],
                "agent_outputs": {**agent_outputs, "final": final_answer},
            }

        # 按优先级获取回答（优先级链由 profile 声明）
        # supervisor: Phase 3 主控的直接作答 (闲聊/无需查资料的边界请求)
        # ⚠️ 与 safety 共用 select_primary —— 两份优先级曾经各写一份,
        #   safety 那份漏了 supervisor/general, 于是"直答路径不加免责声明"。
        #   详见 select_primary 的说明 (方案 E1)。
        # ⭐ 2026-10-21: 用 select_primary_for_state —— **本跳产出优先**。
        #   回环第二跳的产出不能因为静态优先级靠后就让位给上一跳
        #   (否则新信息被"以主答案为准"吃掉, 而回环判据也永远指向同一条答案)。
        primary_key, final_answer = select_primary_for_state(state)

        # ============================================================
        # 分层融合: 补充要点 (方案 D5)
        # ============================================================
        # ⚠️ **单 agent 产出时逐字保持今天的行为** ——
        #   绝大多数请求只会有一个 agent 产出, 那一跳既不花 LLM 也不改文本。
        supplements = supplementary_items(agent_outputs, primary_key)
        degradations = list(state.get("degradations") or [])
        if supplements and final_answer:
            body, notices = split_notices(final_answer, intent)
            # ⚠️ 补充要点里可能带着**上一跳**已追加的提示段 ——
            #   上一跳的答案过了安全层, 它的声明/时效/保密提示都写进了
            #   agent_outputs。现在它降级成补充要点, 直接并进去 → 声明出现两次。
            #   处置: 补充要点也摘一次提示段; 主答案没有的才补回去 ——
            #   保证"每条对外答案**恰好**带一次声明"(多一次是噪音, 少一次是红线)。
            cleaned: list[tuple[str, str]] = []
            extra: list[str] = []
            for key, text in supplements:
                s_body, s_notices = split_notices(text, intent)
                if s_body.strip():
                    cleaned.append((key, s_body))
                extra.extend(s_notices)
            supplements = cleaned
            notices = notices + [n for n in extra if n not in notices]
            if supplements:
                merged, degraded = merge_answers(body, supplements)
                # ⚠️ 提示段**逐字贴回** —— 合并只发生在正文上 (见 split_notices)
                final_answer = merged + "".join(notices)
                if degraded:
                    degradations = [
                        *degradations,
                        {
                            "stage": "fusion",
                            "reason": DEGRADATION_MERGE_FAILED,
                            "round": current_hop(state),
                        },
                    ]
                self.log(
                    f"分层融合: 主答案 {primary_key}, "
                    f"补充要点 {[k for k, _ in supplements]}"
                    + (" (降级: 结构化拼接)" if degraded else "")
                )

        if not final_answer:
            # 兜底也要带可执行的下一步，否则用户拿到一句死胡同
            final_answer = (
                f"抱歉，我暂时无法处理这个问题。请稍后重试或联系"
                f"{_PROFILE.transfer.groups.get('general', 'IT 服务台')}"
                f"（内部热线 {_PROFILE.transfer.hotline}）。"
            )

        self.log(f"融合完成，回答长度: {len(final_answer)} 字符")

        return {
            "messages": [AIMessage(content=final_answer)],
            "agent_outputs": {**agent_outputs, "final": final_answer},
            # ⚠️ 必须回传**完整列表**: LangGraph 的 state 更新是覆盖式的,
            #   只回传增量会把上游写的降级记录清空。
            "degradations": degradations,
        }
