"""
================================================================
模块名: app/agents/employee_prompt.py
作用: 虚拟员工的**身份** —— system_prompt 组合生成 + 自述类问题判定
级别: 数字员工重构 (员工角色身份修复)
对应 SPEC: 重构计划 §十一 员工身份; 病灶见下方"设计思路 1"
对应测试: tests/tasks/test_employee_prompt.py

设计思路:
  1. ⭐ 为什么 prompt 必须**从注册表组合生成**, 而不是每个员工类各写一段?
     → 事故原委: 5 个员工类各有一个 `system_prompt = "..."` 硬编码, 写完
       就与 domain/employees.py 的注册表**彻底脱节**。名册卡上写着
       「财务专员 · 报销/发票/结算/预算口径」, 用户点进对话框问"你能干什么",
       拿回的是"我是企业内部知识库助手"—— 一个不认识任何岗位的通用人设。
       改法不是"把那段文案写对"(明天加第六个员工又会漂), 而是**消灭这份
       副本**: 身份只有一个出处 = EmployeeSpec(display_name/title/description/duties/handoff_targets), 本模块负责把它渲染成模型看得懂的文本。
       从此"名册上是什么"与"它自称是什么"在结构上不可能不一致。

  2. ⭐ 为什么"你能干什么"要**不走 LLM**?
     → 这个问题的事实答案就是 EmployeeSpec 本身。让模型对着检索结果
       "组织语言", 等于把一份确定的事实交给概率组件重新生成 —— 它可能
       少说一条、可能把别家员工的能力算进来, 且**测不出来**。
       纯函数渲染 = 逐字可断言, 且省一次 LLM 调用。

  3. ⚠️ 为什么自述判定要同时要"标记"和"自指"两个条件?
     → 只匹配 "能干什么" 会把「这个系统能干什么」「VPN 能干什么」也
       判成自述, 于是技术问题被答成岗位介绍 —— 错得比不答更难查。
       加"你/您"自指 + 长度上限后, 真自述("你能干什么"/"你是谁")全中,
       技术问句("报销系统能干什么")全不中。宁可漏判(退化成正常检索作答),
       不可误判(把技术问题变成自我介绍)。

  4. 为什么边界与转交要写进 prompt, 而不是只在文档里?
     → 五个员工共享 it_support 知识库, 财务员工检索"发票"会捞回 IT 语料。
       只说"你是财务专员"不足以压住检索结果 —— 必须在 prompt 里明确
       "与本岗位无关的资料, 宁可说没有也不要拿来答", 否则用户会拿到一段
       很像样但答非所问的内容。这是**降级方向**问题: 查不到就说查不到,
       比拿错领域的资料糊弄用户诚实。

LangChain/LangGraph 抽象映射:
  - 本模块是**纯函数层**: 不碰 state、不调 LLM、不读库
  - employees.BaseEmployeeAgent 只负责取 spec / 调本模块 / 送进 LLM

运行方式:
  python -m app.agents.employee_prompt
================================================================
"""

from __future__ import annotations

from app.agents.answer_prompt import contract_block
from app.domain.employees import EmployeeSpec

# ============================================================
# 身份文本
# ============================================================

#: 兜底职责文案。**只**在 duties 为空时用(理论上不该发生, 有守卫测试),
#: 取一个中性描述而不是空串 —— 员工自称"我没有具体职责"比自称"我是知识助手"
#: 更不误导。
_NO_DUTIES = "解答本岗位相关的制度与流程问题"

#: ⭐ 工具调用契约的**唯一出处**（2026-10-23, 批次 7-J · 审计 P5）。
#:
#: ⚠️ 此前同一约束写了两遍, 而且**措辞还不一样**:
#:   · `_system_block`: "需要我**实际执行**时, 必须调用工具, 不许只口头说已经办好了。"
#:   · `build_system_prompt`: "需要执行操作时**必须调用工具**, 不要只口头描述已经做了。"
#: ⇒ 同一份规则两份副本: 改一处漏一处, 就是某个路径悄悄不守;
#:   而且员工同时有业务系统与工具时, 拼出来的 prompt 会把同一条规则说两遍。
#:
#: ⇒ 现在规则只有这一个常量, 两处都引用它, 且**拼出来的 prompt 里只出现一次**。
#:   守卫: tests/agents/test_employee_prompt_single_source_guard.py
#:
#: ⭐ 为什么它**只在有工具时**出现:
#:   没有工具时说"必须调用工具"= 给模型一条**无法执行**的指令
#:   (与 7-F 修掉的"契约指向不存在的段落"同族错误) ⇒ 没工具就不该出现。
TOOL_CALL_CONTRACT = "需要执行操作时**必须调用工具**, 不要只口头描述已经做了。"


def _identity_line(spec: EmployeeSpec) -> str:
    """第一句自述。姓名与岗位都来自注册表, 不由模型生成。"""
    if spec.title and spec.display_name and spec.title != spec.display_name:
        name = f"{spec.display_name}({spec.title})"
    else:
        name = spec.title or spec.display_name
    # ⚠️ 判断的是**名字本身**的首字符, 不是整句。上一版在整句上扫, 结果被
    #   开头的「我是」直接 break 掉, 空格永远补不上 —— 而这条断言是
    #   自己写测试时才发现的, 说明"看着合理的排版辅助"比业务逻辑更容易
    #   写错且更难被肉眼发现。拉丁字母开头的名字与中文之间要留空隙。
    sep = " " if (name[:1].isascii() and name[:1].isalpha()) else ""
    tail = f", 负责{spec.description}。" if spec.description else "。"
    return f"我是{sep}{name}{tail}"


def _capability_block(spec: EmployeeSpec) -> str:
    caps = spec.duties or (_NO_DUTIES,)
    lines = "\n".join(f"{i}. {c}" for i, c in enumerate(caps, 1))
    return f"我可以直接办理:\n{lines}"


def _system_block(bound_systems: tuple[str, ...] | list[str]) -> str:
    """这个员工**接入了哪些可写入的业务系统**(没接入就如实说没接入)。

    ⭐ 2026-10-23(批次 7-J · P5): 此前这里**还带了一句**"需要我**实际执行**时,
    必须调用工具, 不许只口头说已经办好了" —— 它与 `build_system_prompt` 的
    tool_names 段是**同一条规则的两份副本**(措辞还不同) ⇒ 改一处漏一处,
    就是某个路径悄悄不守; 员工同时有业务系统与工具时, prompt 里还会把
    同一条规则说两遍。
    ⇒ 现在这里只说"接入了什么", 规则本身由 `TOOL_CALL_CONTRACT` **唯一承载**,
    且只在**真的有工具时**才出现(没工具时说"必须调用工具"是给模型一条
    无法执行的指令)。
    """
    if bound_systems:
        names = "、".join(bound_systems)
        return f"我已接入业务系统: {names}。"
    return (
        "我目前只使用企业共享知识库, **没有接入可写入的业务系统**; "
        "涉及实际办理的动作, 我只能给出流程指引, 不能声称已经执行。"
    )


def _boundary_block(spec: EmployeeSpec, peers: dict[str, str]) -> str:
    lines = [
        "边界:",
        f"- 只回答与「{spec.display_name}」岗位相关的问题。检索到的资料若与本岗位无关, "
        "宁可回答「这块不在我的职责范围」, 也不要用它凑答案。",
        # ⚠️ 2026-10-22(批次 7-F) 删掉了原来这条:
        #   "检索不到依据时直接说没查到, 不要编造制度条文、金额或时效。"
        #   它与 answer_prompt.NO_EVIDENCE_RULE 是**同一件事的第二份** ——
        #   同一份真相手抄两遍, 改一处漏一处就是某个路径悄悄不守。
        #   现在证据规则由「回答契约」统一承载(见 build_system_prompt)。
        #   ⚠️ 本块剩下的是**范围**边界(哪些问题不归我)与**权限**边界
        #     (哪些动作要走审批) —— 与"证据不足时怎么办"是三件事, 不要混。
        "- 涉及金额变动、对外承诺、不可逆操作, 一律说明需要走审批流程, "
        "不能代替人做决定。",
    ]
    targets = [
        f"{peers.get(t, t)}" for t in spec.handoff_targets if t
    ]
    if targets:
        lines.append(f"- 超出职责范围且属于以下岗位的, 建议转交: {'、'.join(targets)}。")
    return "\n".join(lines)


def build_system_prompt(
    spec: EmployeeSpec,
    tool_names: tuple[str, ...] | list[str] = (),
    bound_systems: tuple[str, ...] | list[str] = (),
    peers: dict[str, str] | None = None,
) -> str:
    """把 EmployeeSpec 渲染成模型可用的 system_prompt。

    :param spec: 员工注册表里的薄声明(身份真相源)
    :param tool_names: 该员工已装配的工具名; 非空时追加"必须真调工具"的强指令
    :param bound_systems: 该员工绑定的 MCP server 名(展示用, 给人看的)
    :param peers: employee_id → display_name, 用于把 handoff_targets 说成人话

    ⭐ 2026-10-22(批次 7-F): 这里**并入了「回答契约」** ——
      此前员工 prompt 是自拼的, 不含 [n] 引用契约与 grounding 契约,
      于是员工答案**没有引用编号**(引用溯源在员工路径恒失效),
      而引用契约原文写的是"若「上下文信息」里的段落带有 [n] 形式的编号" ——
      员工 prompt 里连"## 上下文信息"这一段都不存在, 契约指向一个
      **不存在的段落** = 给模型一条无法执行的指令。
      ⇒ 现在契约与脚手架都来自 answer_prompt(唯一真相源),
        业务路径与员工路径用**同一份**规则。
    """
    peers = peers if peers is not None else _peer_names()

    parts = [
        # 身份: 模型**第一句**就知道自己是谁, 优先于任何检索到的材料
        _identity_line(spec),
        _capability_block(spec),
        _system_block(bound_systems),
        # ⭐ 契约: 只依据上下文 / [n] 引用编号 / 证据不足时诚实告知
        contract_block(),
        _boundary_block(spec, peers),
    ]
    if tool_names:
        parts.append(
            f"你可以调用的工具: {', '.join(tool_names)}。\n"
            f"{TOOL_CALL_CONTRACT}"
            "全部动作完成后, 用一段话向用户总结执行结果。"
        )
    parts.append(
        "说话用第一人称「我」, 不要说「作为 AI」「本系统」「知识助手」—— "
        "你是有具体岗位和职责的员工。"
    )
    return "\n\n".join(parts)


def render_no_result(spec: EmployeeSpec) -> str:
    """检索无结果时给用户的话 —— **唯一副本**(2026-10-22, 批次 7-F)。

    ⚠️ 为什么它**不**用 profile 的 `no_result_text`:
      两者回答的是**不同的问题** ——
        · profile.no_result_text: 按**意图**给的通用话术
          ("根据您目前的问题, 暂时没有找到足够的信息…")
        · 本函数: 按**岗位**给的下一步建议
          ("把场景再说细一点, 或者直接问 X 之外的对应岗位")
      合并会丢掉岗位化建议(用户不知道下一步该找谁), 而只留通用话术
      等于让员工"查不到就闭嘴", 那正是产品最不想要的形态。

    ⚠️ 但它**必须只有一份**: 此前这段文案硬编码在 app/agents/employees.py
      的 `_answer` 里, 与"员工 prompt 生成"这个纯函数层混在一起 ——
      既不可单测(要造一个员工实例才能调), 又容易在改 prompt 时被顺手改掉。
      ⇒ 归到本模块(纯函数层), 逐字可断言。
    """
    return (
        f"这块我没有查到明确的制度依据, 就不给你一个可能不准的答案了。\n\n"
        f"建议: 把你的具体场景再说细一点(比如金额、时间、所属部门), "
        f"或者直接问 {spec.display_name} 之外的对应岗位。"
    )


def render_budget_degraded_notice(
    spec: EmployeeSpec,
    *,
    kind: str,
    rounds_started: int,
    max_rounds: int,
    round_limit: float,
    total_limit: float,
) -> str:
    """预算超限时**前置**给用户看的提示 —— **唯一副本**(2026-12-03, C1)。

    ⭐⭐ 为什么必须有这段提示（QA 评审 C1 的核心）:
      超预算之后交出去的是**单趟作答**（没有工具调用的证据），而员工
      prompt 里写着"需要执行操作时**必须调用工具**" ⇒ 用户拿到的答案
      **看起来**与正常作答一模一样，却没有任何工具结果支撑。
      ⇒ 提示必须**出现在答案正文里**（前置一段"说明"），
        而不是只写进降级记录/日志 —— 用户看不见 trace 抽屉里的结构化记录。

    ⚠️ 三条硬纪律（与诊断侧的 budget_terminal_notice 同款）:
      1. **不许说成"已完成/成功"** —— 降级就是降级；
      2. **必须说清"下面是单趟作答"** —— 否则提示本身也在骗人；
      3. **必须给出下一步** —— 用户看到"没调成工具"要知道该怎么做。

    ⚠️ kind 的取值来自 app/agents/diagnostic_budget.py 的 KIND_* 常量
      （惰性 import：诊断侧是"排障取证"、员工侧是"业务作答"，
      共用同一套预算内核 ⇒ kind 只有一份定义）。
    """
    from app.agents.diagnostic_budget import KIND_ROUND, KIND_ROUNDS, KIND_TOTAL

    reason = {
        KIND_ROUNDS: f"工具调用轮数用满（上限 {max_rounds} 轮）",
        KIND_ROUND: f"单轮耗时超过 {round_limit:g} 秒",
        KIND_TOTAL: f"整轮耗时超过 {total_limit:g} 秒",
    }.get(kind, "调用预算用尽")
    return (
        "## 说明：工具调用未完成\n\n"
        f"本轮工具调用因「{reason}」提前停止。"
        "**下面的回答是单趟作答**，只用了已经检索到的资料，"
        "没有用上多步工具的补充结果。\n\n"
        f"- 已用轮次: {rounds_started} / {max_rounds}\n"
        f"- 单轮时间上限: {round_limit:g} 秒\n"
        f"- 整轮时间上限: {total_limit:g} 秒\n\n"
        "建议: 把问题拆小一点再问（一次问一件事），"
        f"或者直接问 {spec.display_name} 之外的对应岗位。"
    )


def render_self_intro(spec: EmployeeSpec, bound_systems: tuple[str, ...] | list[str] = ()) -> str:
    """「你能干什么」的确定性答案 —— 逐条来自 duties, 不经 LLM。"""
    lines = [
        _identity_line(spec),
        "",
        _capability_block(spec),
        "",
        _system_block(bound_systems),
    ]
    targets = [t for t in spec.handoff_targets if t]
    if targets:
        peers = _peer_names()
        lines.append(f"不归我管的事, 比如属于{'、'.join(peers.get(t, t) for t in targets)}的, 我会帮你转过去。")
    lines.append("你可以直接问我上面任何一项。")
    return "\n".join(lines)


# ============================================================
# 自述类问题判定
# ============================================================

#: 能力型标记(需要搭配"你/您"自指才成立)
#:
#: ⚠️ 这张表是**实测补齐**的: 首版只收了"干什么/做什么/会什么/能帮",
#:   探针立刻打出两个漏判 —— "你能做哪些事""你会处理报销吗" 都是用户
#:   问"你能干什么"的自然说法, 却双双落到检索作答, 于是员工拿着检索结果
#:   临时组织语言, 又回到"说得像但不可测"的老路。问法比想象的多。
_CAPABILITY_MARKERS = (
    "干什么", "做什么", "做哪些", "会什么", "能帮", "负责什么", "管什么", "管哪些",
    "能处理", "能办", "会处理", "会办", "能接", "接什么", "接哪些",
    "有什么功能", "有什么能力", "什么功能", "什么事", "哪些事", "哪些功能",
    "会做", "做的事", "支持什么", "支持哪些",
    "what can you do",
)
#: 身份型标记(自带"你", 无需再要求自指)
_IDENTITY_MARKERS = (
    "你是谁", "你叫什么", "你是什么", "介绍一下你", "自我介绍", "你的名字", "你的职责",
)
#: 自指代词。英文 "you" 也在内 —— 只收中文会让 "what can you do" 这类
#: 英文自述判不出来(探针实测的第二个漏判), 而漏判的代价正是事故的翻版。
_SELF_REF = ("你", "您", "you")
#: 长度上限。真自述都是短句; 长句几乎必然是在问业务问题。
_MAX_LEN = 40


def is_self_intro(question: str) -> bool:
    """这句话是在问"你是谁/你能干什么", 还是在问业务?

    ⚠️ 宁可漏判不可误判(设计思路 3): 漏判退化成正常检索作答, 误判会把
      一个技术问题变成岗位介绍 —— 后者用户完全看不出发生了什么。
    """
    q = (question or "").strip()
    if not q or len(q) > _MAX_LEN:
        return False
    if any(m in q for m in _IDENTITY_MARKERS):
        return True
    has_cap = any(m in q for m in _CAPABILITY_MARKERS)
    has_self_ref = any(s in q for s in _SELF_REF)
    return has_cap and has_self_ref


# ============================================================
# 绑定系统
# ============================================================


def _peer_names() -> dict[str, str]:
    from app.domain.employees import load_employees

    return {eid: spec.display_name for eid, spec in load_employees().items()}


def bound_systems_for(employee_id: str) -> list[str]:
    """该员工名下启用的 MCP server 名(extensions 派生的只读视图)。

    ⚠️ 绑定的唯一真相是 extensions.config.employee_id(计划 §3), 本函数
      **只读不判**: 读不到就返回空列表, 由 _system_block 说"仅使用共享知识库"
      —— 那是对用户诚实, 不是降级成"什么都能干"。
    """
    try:
        from app.api.extensions import list_enabled

        names = []
        for ext in list_enabled():
            if getattr(ext, "type", "") != "mcp":
                continue
            cfg = ext.config if isinstance(ext.config, dict) else {}
            if (cfg.get("employee_id") or "").strip() != employee_id:
                continue
            name = getattr(ext, "name", "") or getattr(ext, "id", "")
            if name:
                names.append(str(name))
        return names
    except Exception:  # noqa: BLE001
        return []


if __name__ == "__main__":  # pragma: no cover - 手工自检
    from app.domain.employees import load_employees

    problems = []
    for eid, spec in sorted(load_employees().items()):
        if not spec.duties:
            problems.append(f"{eid} 没有 duties —— 它答不出自己能干什么")
        prompt = build_system_prompt(spec, bound_systems=bound_systems_for(eid))
        print(f"\n{'=' * 60}\n{eid}\n{'=' * 60}")
        print(prompt)

    if problems:
        import sys

        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("\nOK: 所有员工都有岗位职责清单")
