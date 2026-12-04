"""
================================================================
模块名: safety.py
作用: 安全合规 Agent — 纯规则引擎，不依赖 LLM

5 条规则（企业内部知识库场景）:
  1. 信息声明: 所有业务回答追加"以最新技术文档为准"
  2. 工单时效提示: claim 意图回答追加 SLA 时效
  3. 敏感信息脱敏: 手机号/身份证/银行卡自动打码
  4. 保密提示: 内部系统涉密关键词触发"内部资料不得外传"
  5. 未解决转人工: 上游回答出现转人工关键词(含连续多轮未解决)时,
     追加转人工提示并置 should_transfer (S5 · B5: 此前 docstring 只
     声明 4 条, 代码注释却写"规则 5", 编号自相矛盾)

⭐ 文案全部来自 DomainProfile(app/domain/), 本模块只保留**规则逻辑**:
  领域中立的是"确定性规则引擎", 领域相关的是"用哪几句话、哪几个关键词、
  转给哪个组"。两者此前混在一个文件里, 于是换领域要改 safety.py ——
  而 safety 是 AGENTS.md 标注的"强制收敛红线, 不可绕过", 改它需要格外小心。
  拆开之后 safety.py 是纯逻辑, profile 是纯数据, 各自好测。
  模块级常量名全部保留(测试与判定层按名字引用), 只是改为从 profile 派生。
================================================================
"""

from typing import Any

from app.agents.answer_prompt import no_result_text
from app.agents.base import BaseAgent

# 判定层护栏 (System One) — 仅用于观测记录
# ⚠️ 安全层是 AGENTS.md 标注的「强制收敛红线, 不可绕过」, 所以判定结果
#    **只写入 safety_checks 供 trace 展示, 不参与这里的任何判定**。
#    概率性组件不进这条判定路径 —— 4 条规则保持完全确定性。
from app.agents.citation import build_citation_entries, validate_citations
from app.agents.fusion import build_transfer_hint, select_primary_for_state
from app.agents.judgment import guardrail as judgment_guardrail
from app.config import settings
from app.domain.loader import get_profile
from app.graph.dispatch_log import append as append_dispatch
from app.graph.dispatch_log import current_hop, used_agents
from app.graph.escalation import evaluate_escalation
from app.graph.state import AgentState
from app.utils.security import detect_sensitive, mask_sensitive

# ============================================================
# 声明模板（企业内部知识库场景）
# ============================================================
#
# ⭐ 全部来自 DomainProfile（app/domain/）—— 此前这些字符串在这里、chat.py、
#   frontend stores/chat.ts、fusion.py 各有一份（热线 6000 一共 4 份），
#   且已经开始漂移。现在它们是 profile 的**派生视图**：
#   模块级名字保留（测试与判定层按名字引用），但只有 profile 一个真相源。

_PROFILE = get_profile()
_SAFETY = _PROFILE.safety
_TRANSFER = _PROFILE.transfer

# 规则 1: 信息声明
# ⚠️ 必须含 evaluation/rules.py 的全部 DISCLAIMER_KEYWORDS, 否则 CI 门禁一票否决
#   （由 domain/loader.py 在**启动期**校验, 不是等到 CI 才发现）
DISCLAIMER = _SAFETY.disclaimer

# 规则 2: 工单时效提示
TICKET_TIMELINE_NOTICE = _SAFETY.ticket_timeline_notice

# 规则 3: 转人工提示
# ⚠️ 必须是**可执行**的下一步, 不能只是一句"请联系 IT 服务台":
#   用户看到"已为您转交…"之后如果不知道该做什么, 对话就断在这里 ——
#   表现为"转交后停止作答", 观感上像系统崩了。
#   所以要写明: 转给谁 / 怎么找到他们 / 在等什么 / 手上要准备什么。
# ⚠️ 按 intent 分流（troubleshoot→技术支持 / claim→工单中心）:
#   统一转 IT 服务台会让用户"转了还是找不到人"。
TRANSFER_HANDOFF = dict(_TRANSFER.groups)

# 规则 5 判定用的转人工关键词。
# ⭐ 同时也是"本轮未解决"的信号 —— 上游回答出现这些措辞, 说明它明确
#   表示没答上来(未找到 / 无法解决 / 建议联系…), 与"连续未解决"是同一语义。
#   抽成 profile 字段而不是内联在两处: 两份列表一旦漂移, 就会出现
#   "判了转人工却没累加计数"或反之, 且没有任何报错。
TRANSFER_KEYWORDS = list(_SAFETY.transfer_keywords)

# 规则 4: 保密提示（内部系统涉密内容）
CONFIDENTIAL_NOTICE = _SAFETY.confidential_notice

# 隐私保护提示
PRIVACY_NOTICE = _SAFETY.privacy_notice

# 保密关键词（用于规则 4 触发判断）
CONFIDENTIAL_KEYWORDS = list(_SAFETY.confidential_keywords)


# ============================================================
# 回环升级 + 引用溯源 + 降级记录 (2026-10-21, 方案 D1/D3/D6)
# ============================================================
#
# ⭐ 为什么判定放在**安全层**而不是 supervisor:
#   升级判据要读两样东西 —— 答案原文与检索上下文里的编号。
#   supervisor 节点拿不到"这一轮的上下文"(那是业务 agent 检索出来的),
#   而安全层是**所有业务路径的必经点**(红线), 它手上恰好两样都有。
#   所以: 判断在安全层做, 路由在 graph/supervisor.py::route_after_safety 做,
#   两者分离 —— 判断可单独测, 路由只读结论。


def available_agent_nodes() -> tuple[str, ...]:
    """当前 profile 里**能承接问题**的图节点 (全部声明了 node 的意图)。

    ⚠️ 从 profile 派生而不是手写: 手写清单与 profile 一旦漂移,
      "还有没有人能接"这个判据就会在某个新意图上线后静默失效。
    """
    return tuple(spec.node for spec in _PROFILE.intents if spec.node)


def _retrieval_context(state: AgentState) -> tuple[str, dict]:
    """取本轮的检索上下文文本与检索结果字典。

    ⚠️ 两者都做**形状防御**: state 可能来自 checkpoint 反序列化,
      retrieval_results 可能是 None 或缺 key(例如还没有任何节点产出过检索结果时)。
    """
    retrieval = state.get("retrieval_results") or {}
    if not isinstance(retrieval, dict):
        retrieval = {}
    context_text = retrieval.get("context_text") or ""
    return (context_text if isinstance(context_text, str) else ""), retrieval


def _fallback_answer_key() -> str:
    """空答案时兜底答案该写进 agent_outputs 的**哪个键**。

    ⚠️ 取 profile.fusion_priority 的**第一个**键 ——
       fusion 选主答案时就是按这个顺序试的, 所以写进第一个键
       一定被选中。写进别的键(比如自造一个 "safety_fallback")
       反而不会被 fusion 读到, 于是兜底答案与免责声明一起被丢掉。
    """
    for key in _PROFILE.fusion_priority:
        if key:
            return key
    return "knowledge"


def _fallback_answer(intent: str) -> str:
    """上游没给答案时产出的兜底正文。

    ⭐ 优先用 profile 的 no_result_text(该意图的"检索无结果"话术) ——
       它是**唯一真相源**, 与各 agent 自己写的兜底文案一致。
       ⚠️ 必须兜住异常: no_result_text 在"意图没声明"或
       "话术为空"时会抛(那是有意的 fail fast, 见 answer_prompt.py),
       而这里是**降级路径**, 抛异常等于把降级变成崩溃。
    """
    try:
        return no_result_text(intent)
    except (KeyError, ValueError):
        return (
            "抱歉, 我暂时无法处理这个问题。"
            f"请稍后重试或联系{_TRANSFER.groups.get('general', 'IT 服务台')}"
            f"(内部热线 {_TRANSFER.hotline})。"
        )


def _collect_degradations(
    retrieval: dict, citation_report: dict, hop: int
) -> list[dict]:
    """汇总本轮的降级/边界记录 (侧车 degradations)。

    ⚠️ 降级是**正常的运行时形态**(上游挂了也要能答), 但它必须**可见** ——
      "静默降级"意味着用户拿到的是降级答案却以为那是正常答案。
    """
    out: list[dict] = []
    failed_paths = retrieval.get("failed_paths") or []
    if failed_paths:
        out.append({
            "stage": "retrieval",
            "reason": "path_failed",
            "paths": sorted(failed_paths),
            "round": hop,
        })
    exempt_paths = retrieval.get("scope_exempt_paths") or []
    if exempt_paths:
        # ⚠️ 不是故障, 是**已声明的权限豁免**(WeKnora/扩展源不受本项目
        #   doc 权限体系约束)。但它意味着"进了 prompt 的内容有一部分不受
        #   权限过滤", 必须让人看得见 —— 否则权限审计就漏了这条路。
        out.append({
            "stage": "retrieval",
            "reason": "permission_exempt",
            "paths": sorted(exempt_paths),
            "round": hop,
        })
    if retrieval.get("is_high_risk") or not (retrieval.get("merged") or []):
        out.append({
            "stage": "retrieval",
            "reason": "no_evidence",
            "round": hop,
        })
    unknown = list(citation_report.get("unknown") or [])
    if unknown:
        out.append({
            "stage": "citation",
            "reason": "unknown_citation",
            "citations": unknown,
            "round": hop,
        })
    return out


def _merge_degradations(previous: list, current: list) -> list[dict]:
    """合并历史与本轮的降级记录 (按 round/stage/reason 去重)。

    ⚠️ 为什么保留历史而不是每轮覆盖: 第 1 轮"检索全空"、第 2 轮"召回到
      了" 是**两次不同的现象**, 覆盖掉前者就看不出"这一轮其实是补查救回来的"。
      每条都带 round 字段, 读的人能分清。
    """
    merged: list[dict] = []
    seen: set[tuple] = set()
    for item in [*list(previous or []), *current]:
        if not isinstance(item, dict):
            continue
        key = (
            item.get("round"),
            item.get("stage"),
            item.get("reason"),
            str(item.get("paths") or item.get("citations") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _evaluate_escalation(state: AgentState, answer: str, citation_report: dict | None):
    """按结构化判据判定"要不要再来一跳"。

    ⚠️ 这里只做**编排判断**, 不碰安全层的 4 条规则:
       安全层是红线, 它的输出(免责声明/脱敏/保密提示)不应该影响编排决策 ——
       恰恰相反, 免责声明里的"联系运维"会命中转人工关键词, 用改写后的文本
       判定"未解决"就会自触发(见 graph/escalation.py 模块 docstring 第 3 点)。
    """
    hop = current_hop(state)
    return evaluate_escalation(
        answer=answer,
        citation_report=citation_report,
        hop=hop,
        max_hops=settings.SUPERVISOR_MAX_HOPS,
        used_agents=used_agents(state),
        available_agents=available_agent_nodes(),
    )


class SafetyComplianceAgent(BaseAgent):
    """
    安全合规 Agent — 强制收敛点

    纯规则引擎，不调用 LLM，所有逻辑确定性可预测。
    """

    name = "safety_compliance"
    description = "纯规则引擎：信息声明 + 工单时效 + 脱敏 + 保密提示"

    def __call__(self, state: AgentState) -> dict:
        # ⚠️ AGENTS.md §11.2: state.get(k, default) 在键值是 None 时
        #   仍返回 None → dict(None) 抛 TypeError。必须 (state.get(k) or default)
        #   safety 是"强制收敛红线, 不可绕过", 它炸 = 敏感信息直达用户。
        #   守卫: tests/test_state_get_default_trap.py
        agent_outputs = dict(state.get("agent_outputs") or {})
        intent = state.get("intent") or ""

        # 获取上游 Agent 的回答
        # ⭐ 2026-10-21 (方案 E1): 此前这里是**另一份硬编码**的优先级
        #   (business→knowledge→troubleshoot→claim), 与 fusion 用的
        #   profile.fusion_priority 各写一份。safety 那份**漏了 supervisor
        #   与 general** —— 于是 supervisor 直接作答时这里读到空串,
        #   走到下面的 "if not answer: return" 直接返回, **一条免责声明都没加**,
        #   而那条答案照样发给了用户。
        #   现在两处共用 agents/fusion.py::select_primary (同一份优先级),
        #   且改写写回**同一个键**, 不会出现"改 A 读 B"的错位。
        # ⭐ 2026-10-21: 用 select_primary_for_state —— **本跳产出优先**。
        #   回环第二跳时, 若仍按静态优先级取主答案, 读到的就是**上一跳**那条:
        #   · 规则 1~4 改写的是上一跳的答案, 本跳的新答案**一条声明都没有**
        #   · 回环判据(_evaluate_escalation)读的也是上一跳那条 → 升级信号
        #     不随跳推进 → 第二跳拿到的还是同一个信号 → 再跳也是白跳
        answer_key, answer = select_primary_for_state(state)

        # ⭐ 保留一份**未经本层改写**的原文, 供转人工关键词判定与回环判据使用。
        #   ⚠️ 必须在空答案兜底**之前**取: 上游的答案本来就是空的,
        #   兜底文案是**我们**造的话术 —— 拿它去判"上游是不是没答上来"
        #   会自触发(兜底话术里通常有"联系运维"这类词)。
        upstream_answer = answer

        # 历史降级记录 (跨轮保留: 见 _merge_degradations 的说明)
        degradations = list(state.get("degradations") or [])

        if not answer:
            # ⭐⭐ 方案 E9 (2026-10-21): 上游没给答案时, **不能整层跳过安全层**。
            #
            #   此前这里是 `return` —— 于是这条路径上:
            #     · 没有免责声明 (合规声明缺失)
            #     · 没有脱敏 / 保密提示
            #     · 没有降级标记 (用户以为拿到了正常答案)
            #   随后 fusion 用自己的兜底文案把答案发给用户, 而那条兜底文案
            #   **同样没有免责声明** —— 于是"安全层是强制收敛红线"这句话
            #   在这条路径上是假的。
            #
            #   处置: 产一个兜底答案 + 记降级, 然后**继续往下走 4 条规则**。
            #   免责声明于是落在兜底答案上, 合规声明不再缺失。
            degradations = _merge_degradations(
                degradations,
                [{
                    "stage": "safety",
                    "reason": "empty_upstream_answer",
                    "round": current_hop(state),
                }],
            )
            answer_key = _fallback_answer_key()
            answer = _fallback_answer(intent)
            self.log("上游无答案 → 已产兜底答案, 继续执行安全规则")
            # ⚠️ 不 return: 让规则 1~4 照常跑。

        # ============================================================
        # 引用校验 + 回环升级判定 (2026-10-21, 方案 D1/D3)
        # ============================================================
        # ⚠️ 必须用**原文** (upstream_answer) 而不是改写后的 answer:
        #   安全层追加的免责声明/保密提示里含"联系运维"这类词, 拿改写后的
        #   文本判定会自触发升级 —— 每次加免责声明都变成"需要再查一轮"。
        context_text, retrieval = _retrieval_context(state)
        citation_report = validate_citations(upstream_answer, context_text)
        citations = build_citation_entries(citation_report, context_text)
        verdict = _evaluate_escalation(state, upstream_answer, citation_report)
        # ⚠️ degradations 在上面两条路径里都已赋值(空答案分支 / 正常分支),
        #   这里只做本轮采集项的合并。
        degradations = _merge_degradations(
            degradations,
            _collect_degradations(retrieval, citation_report, current_hop(state)),
        )
        if verdict.escalate:
            self.log(f"触发回环升级: {verdict.reason} (第 {current_hop(state)} 轮)")

        # ⚠️ AGENTS.md §11.2: (state.get(k) or default) — 不是 state.get(k, default)
        #   守卫: tests/test_state_get_default_trap.py
        safety_checks = dict(state.get("safety_checks") or {})
        modified = False

        # ============================================================
        # 规则 1: 信息声明
        # ============================================================
        # ⭐⭐ 2026-10-21: 判定从"整轮次标志"改成**答案内容**。
        #
        #   此前是 `if not safety_checks.get("disclaimer_added")` ——
        #   那个标志是**整轮次**的, 而答案是**按跳**的:
        #     第 1 跳: claim_agent 产出答案 A → 追加声明 → 标志置 True
        #     第 2 跳: 另一个 agent 产出答案 B(新) → 标志已是 True → **跳过追加**
        #     fusion : 按 fusion_priority 选中 B → 用户看到的最终答案**一条声明都没有**
        #
        #   实测(黄金集第三轮): 5/48 条对外答案缺合规声明, CI 门禁一票否决。
        #   ⚠️ 常规单跳路径**全绿** —— 缺陷只在回环路径上出现, 于是
        #      覆盖率是"偶发"掉而不是稳定掉, 看着像模型不稳定。
        #
        #   内容判定同时满足两个方向:
        #     · 同一条答案重复过安全层 → 不重复追加 (幂等, 原本标志的意图)
        #     · 换了一条答案           → 照常追加 (不漏, 这才是红线的含义)
        if DISCLAIMER not in answer:
            answer += DISCLAIMER
            modified = True
            self.log("已追加信息声明")
        # ⚠️ 标志是**观测字段**(给 chat.py 的 safety 事件用), 不再**决定**追加 ——
        #   标志的作用域是整轮次, 答案的作用域是按跳的, 用它把门必然漏。
        safety_checks["disclaimer_added"] = True

        # ============================================================
        # 规则 2: 工单时效提示（claim 意图）
        # ============================================================
        # ⚠️ 同样按**答案内容**判定 (与规则 1 同一个作用域缺陷)
        if intent == "claim" and TICKET_TIMELINE_NOTICE not in answer:
            answer += TICKET_TIMELINE_NOTICE
            safety_checks["ticket_timeline_added"] = True
            modified = True
            self.log("已追加工单时效提示")

        # ============================================================
        # 规则 3: 敏感信息脱敏
        # ============================================================
        has_sensitive, detected_types = detect_sensitive(answer)
        if has_sensitive:
            answer, was_masked = mask_sensitive(answer)
            if was_masked:
                if PRIVACY_NOTICE not in answer:
                    answer += PRIVACY_NOTICE
                safety_checks["sensitive_masked"] = True
                modified = True
                self.log(f"已脱敏敏感信息: {detected_types}")

        # ============================================================
        # 规则 4: 保密提示（关键词匹配，不依赖 LLM）
        # ============================================================
        # ⚠️ 触发条件是**答案内容**(保密关键词), 去重也按**答案内容** ——
        #   "这一轮加过没有"是整轮次语义, 换一条答案就漏。
        is_confidential = any(kw in answer for kw in CONFIDENTIAL_KEYWORDS)
        if is_confidential and CONFIDENTIAL_NOTICE not in answer:
            answer += CONFIDENTIAL_NOTICE
            safety_checks["confidential_notice_added"] = True
            modified = True
            self.log("已追加保密提示")


        # ============================================================
        # 转人工判定
        # ============================================================
        # 按 intent 决定转给哪个组 —— 故障转技术支持、工单转工单中心,
        # 统一转 IT 服务台会让用户"转了但还是找不到人"
        _intent = state.get("intent") or "general"
        _target = TRANSFER_HANDOFF.get(_intent, TRANSFER_HANDOFF["general"])

        # ============================================================
        # ⭐ 本轮的 unresolved_count 结算
        # ============================================================
        # ⚠️⚠️ 之前这个计数器**从来没有被写过**: create_initial_state 默认 0,
        #   全项目没有任何节点或 API 增加它, 于是 `unresolved_count >= 3`
        #   是一条**永远走不到的死分支** —— AGENTS.md 里写的
        #   "连续 3 轮未解决 → 转人工" 实际并不存在, 而守护它的单测用手工
        #   构造 state 把它测绿了。
        #
        # 判定"这一轮没解决"的信号就在手边: 规则 5 的转人工关键词。
        # 它匹配的正是"未找到/无法解决/联系运维"这类**上游明确表示没答上来**
        # 的措辞 —— 与"连续未解决"是同一个语义, 不需要另造一套判断。
        #
        # 结算规则(注意是**连续**, 所以答上来一次就要清零):
        #   本轮未解决 → 上轮计数 + 1
        #   本轮解决了 → 归零
        # 计数由本节点写入 state, 下一轮经 checkpointer(thread_id=conversation_id)
        # 持久化后被 chat.py 读回注入 —— 跨轮记忆靠的是 checkpoint, 不是内存。
        _prev_unresolved = int(state.get("unresolved_count") or 0)
        _turn_unresolved = any(kw in upstream_answer for kw in TRANSFER_KEYWORDS)
        unresolved_count = _prev_unresolved + 1 if _turn_unresolved else 0
        if _turn_unresolved:
            self.log(f"本轮未解决 (连续第 {unresolved_count} 轮)")

        # ⚠️ 转人工提示的**文本**按答案内容去重 (与规则 1~4 同一个作用域缺陷):
        #   "这一轮加过没有"是整轮次语义 —— 回环第二跳换了答案,
        #   新答案就拿不到可执行的下一步, 用户看到一条没有下文的死胡同。
        _hint = build_transfer_hint(_intent)
        if unresolved_count >= settings.UNRESOLVED_TRANSFER_THRESHOLD:
            if _hint not in answer:
                answer += _hint
                modified = True
                self.log(
                    f"连续 {settings.UNRESOLVED_TRANSFER_THRESHOLD} 轮未解决，建议转人工"
                )
            safety_checks["should_transfer"] = True
            safety_checks["transfer_target"] = _target
            # ⚠️ 必须记下"是哪条规则触发的": chat.py 要靠它组装前端转交卡片的
            #   reason 字段。此前那里写死了一个与判定无关的字符串,
            #   于是"连续未解决"和"高风险拒答"在界面上长得一模一样,
            #   分不清该做什么 —— 转交卡片的意义就在于给出可执行的下一步。
            safety_checks["transfer_reason"] = (
                f"连续 {unresolved_count} 轮未解决该问题"
            )

        # ⚠️ 只在上游原始回答里匹配, 不能匹配改写后的 answer ——
        #   否则本层自己追加的免责声明("如有疑问请联系运维")会触发转人工。
        #   (提示文本按答案内容去重的纪律见上方 _hint 处的注释, 不再重复)
        if _turn_unresolved:
            if _hint not in answer:
                answer += _hint
                modified = True
                # ⚠️ 日志要与**触发条件**一致: 本分支由转人工关键词命中
                #   (上游明确说"没答上来"), 不是高风险拒答 —— 高风险拒答
                #   有自己的路径, 两者混用日志会让排障者认错现场 (S5 · B4)。
                self.log("上游未解决，建议转人工")
            if not safety_checks.get("should_transfer"):
                safety_checks["should_transfer"] = True
                safety_checks["transfer_target"] = _target
                safety_checks["transfer_reason"] = "系统无法直接解答该问题"

        # 更新 agent_outputs（构建新字典，不修改原 state）
        # ⚠️ 写回**刚才读的那个键** (answer_key), 不是"第一个存在的业务键" ——
        #   两者的差别就是 E1 修的那个 bug: 读 supervisor、改 business,
        #   于是改写落在没人读的键上, 用户看到的还是没加免责声明的原文。
        if modified and answer_key:
            agent_outputs[answer_key] = answer

        # ============================================================
        # 判定护栏 (只观测, 不阻断)
        # 上线第一阶段形态: 记录判定建议到 safety_checks, 供 /api/traces
        # 展示与后续阈值调优。**刻意不接入**上面的 4 条规则 ——
        # 它们是确定性规则引擎, 加概率性组件会让红线变得不可预测。
        # 拿到金标集上的召回/误报数据后再讨论是否阻断。
        # ⭐ 判定层未上线: 护栏阈值是官方示例占位值, 未在本项目金标上校准,
        #    故 config 构造期硬拒绝打开任何判定开关 (config.py::
        #    _guard_judgment_not_backfilled)。阈值回填后本标注必须撤掉。
        #    ⚠️ 本护栏永远不阻断 —— 概率性组件不进红线路径 (有意, 见审计报告)。
        # ============================================================
        if judgment_guardrail.is_enabled():
            # ⚠️ 变量名不能叫 verdict —— 上面那个名字装的是**回环升级判定**,
            #   这里覆盖掉它, 最后的 dispatch_log 就会退化成判定护栏的建议,
            #   表现为"回环永远不触发"且没有任何报错。
            guardrail_verdict = judgment_guardrail.screen(answer, side="output")
            safety_checks["judgment_guardrail"] = {
                "action": guardrail_verdict["action"],
                "available": guardrail_verdict["available"],
                "severity": guardrail_verdict["severity"],
                "latency_ms": guardrail_verdict["latency_ms"],
            }
            if guardrail_verdict["available"] and guardrail_verdict["action"] != "pass":
                self.log(
                    f"判定护栏提示: {guardrail_verdict['action']} "
                    f"(severity={guardrail_verdict['severity']:.1f}) — 仅记录, 未阻断"
                )
            # ⭐ 方案 E6: 护栏**不可用**也是一次降级, 必须记进 degradations。
            #   available=False 意味着判定服务没给出结果(解析失败/上游超时),
            #   于是这一轮的输出**没有经过护栏筛查** ——
            #   而 safety_checks 里那个 available=False 只有翻 trace 才看得见,
            #   在正常使用的视角下它就是"一切正常"。
            #   与"护栏给了 pass"是两回事, 不能混为一谈。
            if not guardrail_verdict["available"]:
                degradations = _merge_degradations(degradations, [{
                    "stage": "guardrail",
                    "reason": "guardrail_unavailable",
                    "round": current_hop(state),
                }])
                self.log("判定护栏不可用 — 本轮输出未经护栏筛查")

        # ⭐ 显式 Any: 混合值类型(outputs dict / checks dict / 侧车 list /
        #   unresolved_count int) —— 字面量推断会让 int 赋值报 Collection
        result: dict[str, Any] = {
            "agent_outputs": agent_outputs,
            "safety_checks": safety_checks,
            # ---- 侧车三字段 (方案 D6) ----
            # ⚠️ dispatch_log 必须回传**完整列表** —— LangGraph 的 state 更新
            #   是覆盖式的, 只回传增量会把 supervisor 写的派单记录清空,
            #   于是"已派过谁"变成空, 第二跳会再派同一个 agent。
            "dispatch_log": append_dispatch(state, verdict.as_log_entry(current_hop(state))),
            "citations": citations,
            "degradations": degradations,
        }
        # ⚠️⚠️ 上游**没有答案**时不结算"连续未解决"计数 (2026-10-21, 修 E9 引入的回归):
        #   空答案的原因是"检索全空"这类**系统故障**, 不是"用户的问题解决了"。
        #   若在这里把它清零, "连续 3 轮未解决 → 转人工"就永远攒不起来 ——
        #   而那条规则正是安全层转人工的主力路径。
        #   症状极隐蔽: 界面一切正常, 只是"一直转不了人工"。
        #   处置: 这一轮**不回传**该键 —— LangGraph 的 state 更新是按键覆盖的,
        #   没回传 = 保留上一轮的值。
        #
        #   ⚠️ 上游**有**答案时必须回传: 否则计数传不到下一轮
        #      (checkpointer 持久化后由 chat.py 读回注入), 计数器永远停在 0。
        #      守卫: tests/test_unresolved_counter.py
        if upstream_answer:
            result["unresolved_count"] = unresolved_count
        return result
