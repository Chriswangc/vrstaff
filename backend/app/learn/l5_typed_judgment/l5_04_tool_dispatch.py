"""
================================================================
模块名: l5_04_tool_dispatch.py
作用: L5.04 工具调用调度 — Choice 选工具 + Choice 填闭集参数 + stated Noul 省略
级别: L5 结构化判定
对应 SPEC: 判定层切入点 5 (工具调度)
对应面试题: Function Calling vs 判定式调度;为什么参数必须能"省略"
对比课程: L3.05 工具工程
归属: 判定层自足副本 —— 本 demo 用的是教学包内的 _impl/, 不依赖产品层

设计思路:
  1. ⭐ 前提: 判定模型**不支持 Function Calling** (官方能力表明确列为不支持)。
     所以这里不是"让模型输出 tool_calls", 而是把工具调用**拆成判定问题**:
       第 1 问: 该用哪个工具?      Choice, options = registry 的工具描述
       第 2 组: 该工具的闭集参数取哪个值? Choice + 用户是否提到了它? Noul
     工具描述本身就是"选项说明", 这正是 Choice 擅长的事。
  2. 为什么必须是**两次**请求而不是一次?
     → System One 的问题之间互相独立, 你没法"先选工具再问它的参数" ——
        参数的选项集合取决于第一次的答案。
     → 这是官方明确认可的"真实依赖"场景(不满足"同批问完"的条件)。
     → 拆开还有额外好处: 每次请求的问题数远低于 16 的建议上限。
  3. ⭐⭐ stated Noul 是闭集参数调度最容易漏掉的一环:
     假设 repo_scope 是 Choice(all, current), 用户只说"帮我看看代码",
     没提范围。**没有 stated 问的话, Choice 无论如何都必须挑一个值**,
     而且会挑得很自信 —— 这是模型的义务, 不是它的错。
     配一个 Noul「用户是否说明了检索范围?」, 答 no 就**省略该参数**,
     让函数默认值生效, 答案里保留"用户没说"这个真实状态。
     本 demo 的第 1 条命令会现场演示这个省略。
  4. call confidence 取**所有参与判定的最小值**, 不相乘:
     任何一个参数错了整个调用就废, 所以看最弱的一环。相乘会随参数个数
     机械下降, 与实际质量脱钩 —— 工具一多就永远低分, 阈值再也调不上去。
  5. 闭集从哪来? 两个来源合并:
     a) 签名自动检测 —— 工具作者把 repo_scope: str 改成 Literal["all","current"]
        就自动纳管, 不必再写 spec
     b) 手写 ArgSpec —— 签名表达不出来的那部分知识。"用户说'本季度'到底
        对应哪个窗口"这种事, 类型系统说不清, 只能人写。
     本项目现有工具都是裸 str, 所以 (b) 是主力; (a) 是为将来准备的。

LangChain/LangGraph 抽象映射:
  - 对应 supervisor.py 的 bind_tools(SUPERVISOR_AGENT_TOOLS): 两者都是
    "决定调谁", 但一个产出 tool_calls (需解析), 一个产出 typed 判定 (无需解析)
  - 工具清单从教学包内的 _impl/tool_catalog.py 取 (约定 #13), 本模块不硬编码

运行方式:
  python -m app.learn.l5_typed_judgment.l5_04_tool_dispatch
================================================================
"""

from __future__ import annotations

from app.learn.l5_typed_judgment._demo_client import (
    DEMO_TAG,
    DemoDecisionClient,
    _tool_args_answers,
    _tool_pick_answers,
)
from app.learn.l5_typed_judgment._impl import tool_dispatch as j_dispatch
from app.learn.l5_typed_judgment._impl.thresholds import (
    TOOL_DISPATCH_MIN_CONFIDENCE,
    TOOL_DISPATCH_STATED_MIN,
)

demo_client = DemoDecisionClient({
    "tool_dispatch": (lambda s: s, _tool_args_answers),
})
# 选工具与填参数是两次请求, 替身按 qid 形状分发
demo_client_pick = DemoDecisionClient({
    "tool_dispatch": (lambda s: s, _tool_pick_answers),
})


class _TwoPhaseClient:
    """把 demo_client / demo_client_pick 按 questions 是否含 __tool__ 分发"""

    def __init__(self):
        self.calls = 0

    def ask(self, state, questions, *, purpose):
        self.calls += 1
        if j_dispatch.QID_TOOL in questions:
            return demo_client_pick.ask(state, questions, purpose=purpose)
        return demo_client.ask(state, questions, purpose=purpose)


def run() -> None:
    print("=" * 74)
    print("L5.04 工具调用调度 — Choice 选工具 + stated Noul 省略")
    print(f"{DEMO_TAG}")
    print("=" * 74)

    dispatcher = j_dispatch.build_dispatcher()

    print("\n【1】可调度工具 (从工具目录取, 不硬编码)")
    print("  ⛔ 排除有状态/终止语义的工具:")
    print("     conclude_tool (终止诊断并给结论) / ask_user_tool (挂起图) /")
    print("     give_up_tool (终止流程) / query_db_tool (写查询意图, 误判代价高)")
    for name, desc in dispatcher.tools.items():
        print(f"  ✅ {name:<18} {desc.splitlines()[0][:40]}")

    print("\n【2】第 1 问: 选工具 (Choice, options = 工具描述)")
    tool_q = dispatcher.tool_question()
    print(f"  type       : {tool_q['type']}")
    print(f"  instructions: {tool_q['instructions']}")
    print(f"  options    : {len(tool_q['criteria'])} 个")
    print("  理由: 工具描述本身就是'选项说明', 这正是 Choice 擅长的事。")

    print("\n【3】第 2 组: 填闭集参数 (依赖第 1 问的结果, 所以必须分两次请求)")
    print("  闭集来源  a) 签名 Literal 自动检测  b) 手写 ArgSpec")
    print("  本项目现有工具都是裸 str, 所以 (b) 是主力; (a) 为将来准备。\n")
    for tool in ("search_code_tool", "search_log_tool"):
        qs = dispatcher.arg_questions(tool)
        print(f"  {tool}:")
        for qid, q in qs.items():
            kind = "Choice" if q["type"] == "choice" else "Noul"
            extra = ""
            if q["type"] == "choice":
                extra = "  options=" + ", ".join(q["criteria"])
            print(f"    [{kind:6s}] {qid:16s} {q['instructions']}{extra}")

    print("\n【4】调度结果")
    client = _TwoPhaseClient()
    print(f"  {'命令':<32} {'调用':<38} {'置信':>5}")
    print("  " + "-" * 78)
    for command in ("帮我搜一下代码里哪里用了限流配置",
                    "在当前这个项目里找一下支付回调的实现",
                    "查一下最近一天的 ERROR 日志",
                    "知识库里怎么写工单"):
        call = dispatcher(command, client=client)
        flag = "✓" if call.trusted else "↩"
        print(f"  {flag} {command:<30} {str(call):<38} {call.confidence:>5.2f}")

    print("\n【5】⭐ stated Noul 做了什么 (最容易漏的一环)")
    cmd = "帮我搜一下代码里哪里用了限流配置"
    call = dispatcher(cmd, client=_TwoPhaseClient())
    print(f"  命令     : {cmd!r}")
    print(f"  选到工具 : {call.tool}")
    print(f"  实际参数 : {call.arguments or '{} (全部省略)'}")
    print(f"  被省略   : {call.omitted or '无'}")
    print()
    print("  这条命令**没有说**要在哪个范围搜。repo_scope 是 Choice(all, current),")
    print(f"  若没有 stated 问, 模型只能挑一个值, 而且会挑得很自信 (conf={call.confidence:.2f})。")
    print(f"  stated Noul 答 no (低于 {TOOL_DISPATCH_STATED_MIN}) → 省略该参数,")
    print("  让函数默认值生效, 答案里保留'用户没说'这个真实状态。")

    cmd2 = "在当前这个项目里找一下支付回调的实现"
    call2 = dispatcher(cmd2, client=_TwoPhaseClient())
    print(f"\n  对照命令 : {cmd2!r}")
    print(f"  实际参数 : {call2.arguments}  ← 用户说了'当前项目', 于是填 current")

    print("\n【6】call confidence 取最小值, 不相乘")
    print(f"  {cmd2!r}")
    print(f"    工具选择置信 = {call2.tool_probability:.2f}")
    for name, p in call2.detail.items():
        print(f"    参数 {name} 置信 = {p:.2f}")
    print(f"    → call.confidence = {call2.confidence:.2f} (最弱的一环)")
    print("  理由: 任何一个参数错了整个调用就废, 所以看最弱环节。")
    print("        相乘会随参数个数机械下降 —— 工具一多就永远低分, 阈值再也调不上去。")

    print(f"\n【7】采信门控 (置信 < {TOOL_DISPATCH_MIN_CONFIDENCE} 不采信)")
    print("  不采信时回落到 supervisor 现有的 bind_tools 路径 ——")
    print("  判定调度是**并行的可选路径**, 不是替换 LangGraph 原生 ReAct。")

    print(f"\n【8】本次演示共发起 {2 * 4} 次请求 (4 条命令 × 2 阶段)")
    print("  系统一模型不支持 Function Calling, 所以工具调用必须拆成判定问题。")


if __name__ == "__main__":
    run()
