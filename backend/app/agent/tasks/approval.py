"""
================================================================
模块名: app/agent/tasks/approval.py
作用: 审批领域的判定异常(目前只放自审批这一条硬红线)
级别: 数字员工重构 Slice 6
对应 SPEC: 重构计划 §2.2 / §5.1 tests/actions|test_approval.py 守的不变量
对应测试: tests/tasks/test_approval.py

设计思路:
  1. 为什么单独一个模块, 而不是把异常定义在 repo 里?
     → 审批的**领域规则**与它的**持久化**是两件事。repo 只管读写,
       规则与违规类型放这里。将来接"分级审批"(金额 > X 要 CFO)时,
       规则会长在这个模块里, 而 repo 不需要知道规则的存在。
  2. 为什么自审批是**异常**而不是一个布尔返回值?
     → 它是"你正在做一件不该做的事", 不是"这次没通过"。用返回值的话,
       调用方很容易写成 `if decide(...)` 然后忘了看 False, 于是自审批
       悄悄生效 —— 而界面上看起来一切正常。异常让"忘了处理"变成崩溃
       而不是静默放行。对安全红线, 崩溃比静默危险好。
  3. 为什么只有这一条?
     → 只放真正**跨路径通用**的红线。自审批是其中之一(API / 定时任务 /
       worker 都会碰到)。其余(如"金额上限")属于业务规则, 应进 profile
       而不是写死在核心里 —— 核心里每多一条硬编码, 多岗位就多一处要改。

LangChain/LangGraph 抽象映射:
  - 无。这是领域层, LangGraph 节点与 API 都只是它的调用方。

运行方式:
  python -m app.agent.tasks.approval
================================================================
"""

from __future__ import annotations


class ApprovalError(Exception):
    """审批相关错误的基类。"""


class SelfApprovalError(ApprovalError):
    """发起人试图审批自己发起的动作。

    ⚠️ 这条拦截的价值不在"挡住一个人", 在挡住**整个自闭环**: 单租户演示
    场景里没有天然的"第二个人"屏障, 员工用发起人的 token 就能自己批自己。
    那种情况下审批的界面、状态、事件、审计**全都正常**, 唯独没有第二双
    眼睛看过 —— 属于最难在事后发现的一类越权。
    """


def self_approval_denied(
    requester: str | None,
    decider: str | None,
    decider_aliases: tuple[str, ...] = (),
) -> SelfApprovalError | None:
    """判定是否自审批。**纯函数**, 便于在任意入口复用。

    Args:
        requester: 审批单上的发起人标识 (历史上可能落的是 username 或
            user_id —— 两种口径在库中都真实存在)。
        decider: 本次决策人的主标识 (user.id)。
        decider_aliases: 决策人的**同一身份的其它口径** (如 username)。
            ⚠️ 2026-10-27 浏览器走查实测缺陷: API 层只传 user.id, 而库里
            存量的 requested_by 落的是 username (如 'admin' vs
            'user_admin_seed') —— 字符串不等, 同一个人自己批自己一路
            畅通。所以决策方必须把**自己的全部身份口径**都摆出来比对;
            用户名全局唯一, 撞上任何一个口径都指向同一个人。
            发起人是合成角色 (demo_seed / scheduler) 时两口径都不会命中,
            合法放行。

    Returns:
        违规时返回异常实例(交给调用方 raise), 合规时返回 None。
        不直接 raise 是为了让调用方能决定错误落到哪一层(API 403 /
        worker 记日志), 而规则本身只有一份。
    """
    decider_ids = {decider, *decider_aliases} - {None, ""}
    if requester and requester in decider_ids:
        return SelfApprovalError(
            f"自审批被拒: 发起人与审批人同为 {requester}, 没有第二个人真正批准过"
        )
    return None


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    problems: list[str] = []
    if self_approval_denied("u1", "u1") is None:
        problems.append("相同 user 未被识别为自审批")
    if self_approval_denied("u1", "boss") is not None:
        problems.append("不同 user 被误判为自审批")
    for a, b in ((None, "boss"), ("u1", None), (None, None), ("", "")):
        if self_approval_denied(a, b) is not None:
            problems.append(f"({a!r}, {b!r}) 不该被判为自审批")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: 自审批判定(相同/不同/空值) 全部符合预期")
