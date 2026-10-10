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

from app.domain.employees import EmployeeSpec

# ============================================================
# 身份文本
# ============================================================

#: 兜底职责文案。**只**在 duties 为空时用(理论上不该发生, 有守卫测试),
#: 取一个中性描述而不是空串 —— 员工自称"我没有具体职责"比自称"我是知识助手"
#: 更不误导。
_NO_DUTIES = "解答本岗位相关的制度与流程问题"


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
    if bound_systems:
        names = "、".join(bound_systems)
        return f"我已接入业务系统: {names}。需要我**实际执行**时, 必须调用工具, 不许只口头说已经办好了。"
    return (
        "我目前只使用企业共享知识库, **没有接入可写入的业务系统**; "
        "涉及实际办理的动作, 我只能给出流程指引, 不能声称已经执行。"
    )


def _boundary_block(spec: EmployeeSpec, peers: dict[str, str]) -> str:
    lines = [
        "边界:",
        f"- 只回答与「{spec.display_name}」岗位相关的问题。检索到的资料若与本岗位无关, "
        "宁可回答「这块不在我的职责范围」, 也不要用它凑答案。",
        "- 检索不到依据时直接说没查到, 不要编造制度条文、金额或时效。",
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
    """
    peers = peers if peers is not None else _peer_names()

    parts = [
        # 身份: 模型**第一句**就知道自己是谁, 优先于任何检索到的材料
        _identity_line(spec),
        _capability_block(spec),
        _system_block(bound_systems),
        _boundary_block(spec, peers),
    ]
    if tool_names:
        parts.append(
            f"你可以调用的工具: {', '.join(tool_names)}。\n"
            "需要执行操作时**必须调用工具**, 不要只口头描述已经做了。"
            "全部动作完成后, 用一段话向用户总结执行结果。"
        )
    parts.append(
        "说话用第一人称「我」, 不要说「作为 AI」「本系统」「知识助手」—— "
        "你是有具体岗位和职责的员工。"
    )
    return "\n\n".join(parts)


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
