"""
销售系统 (demo MCP server, stdio) —— sales 员工的能力来源。

绑定: extensions.id = "sales_server" (风险档 WRITE —— 可逆写, 自动执行 + 审计)。
工具: 登记线索 / 查商机 / 推进商机阶段。状态落 state/sales.json。
"""

from mcp.server.mcpserver import MCPServer

from _common import load_state, save_state

srv = MCPServer("sales-server")


@srv.tool()
def register_lead(company: str, contact: str, intent: str) -> str:
    """登记销售线索, 返回线索号(LEAD-开头)"""
    st = load_state("sales")
    seq = st.get("seq", 0) + 1
    st["seq"] = seq
    lead_id = f"LEAD-{seq:04d}"
    st.setdefault("leads", {})[lead_id] = {
        "company": company,
        "contact": contact,
        "intent": intent,
        "status": "new",
    }
    save_state("sales", st)
    return f"线索 {lead_id} 已登记: {company} ({contact}), 意向={intent}"


@srv.tool()
def query_opportunity(company: str) -> str:
    """查询某客户的商机阶段"""
    st = load_state("sales")
    opp = st.get("opportunities", {}).get(company)
    if opp is None:
        return f"{company} 暂无商机记录"
    return f"{company}: 阶段={opp.get('stage')} 金额={opp.get('amount')}万"


@srv.tool()
def update_opportunity_stage(company: str, stage: str) -> str:
    """推进商机阶段(new/qualified/proposal/won/lost)"""
    st = load_state("sales")
    st.setdefault("opportunities", {}).setdefault(company, {})
    st["opportunities"][company]["stage"] = stage
    save_state("sales", st)
    return f"{company} 商机阶段已更新为 {stage}"


if __name__ == "__main__":
    srv.run()
