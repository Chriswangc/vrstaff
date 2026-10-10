"""
财务系统 (demo MCP server, stdio) —— finance 员工的能力来源。

绑定: extensions.id = "finance_server" (风险档 EXTERNAL —— 对外副作用,
需人工审批; 演示审批闭环的主战场: submit_reimbursement 会停在
PENDING_APPROVAL, 批准后由恢复驱动器真正打到 server)。
状态落 state/finance.json。
"""

from mcp.server.mcpserver import MCPServer

from _common import load_state, save_state

srv = MCPServer("finance-server")

#: 演示用报销口径(真实系统里这是制度库, 这里内联最小集)
POLICY = {
    "差旅": "住宿上限 500/晚(超标走特批); 交通实报实销; 需附行程单",
    "餐补": "市内 100/天, 出差 150/天; 招待费不在餐补范围",
    "办公": "单笔超 2000 需提前采购审批",
}


@srv.tool()
def query_reimbursement_policy(category: str) -> str:
    """查询某类报销的制度口径"""
    rule = POLICY.get(category)
    return rule or f"暂无 {category!r} 的口径, 请走特批流程"


@srv.tool()
def submit_reimbursement(employee_name: str, amount: float, category: str) -> str:
    """提交报销单, 返回单号(REIMB-开头)。EXTERNAL 档: 真实提交, 会等审批。"""
    st = load_state("finance")
    seq = st.get("seq", 0) + 1
    st["seq"] = seq
    reimb_id = f"REIMB-{seq:04d}"
    st.setdefault("reimbursements", {})[reimb_id] = {
        "employee": employee_name,
        "amount": amount,
        "category": category,
        "status": "submitted",
    }
    save_state("finance", st)
    return f"报销单 {reimb_id} 已提交: {employee_name} {amount:.2f} 元 ({category})"


@srv.tool()
def list_reimbursements(status: str = "all") -> str:
    """列出报销单(可按 submitted/approved/paid 过滤)"""
    st = load_state("finance")
    items = st.get("reimbursements", {})
    if status != "all":
        items = {k: v for k, v in items.items() if v.get("status") == status}
    if not items:
        return "(无报销单)"
    return "\n".join(
        f"{k}: {v['employee']} {v['amount']:.2f}元 {v['category']} [{v['status']}]"
        for k, v in items.items()
    )


if __name__ == "__main__":
    srv.run()
