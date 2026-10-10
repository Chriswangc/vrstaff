"""
HR 事务系统 (demo MCP server, stdio) —— hr_assistant 员工的能力来源。

绑定: extensions.id = "hr_server" (风险档 WRITE —— 可逆写, 自动执行 + 审计)。
工具: 建入职单 / 查员工档案 / 提交系统权限申请。状态落 state/hr.json。

由 scripts/dev/seed_demo_workforce.py 写入 extensions 表后,
员工工具循环(mcp_servers 绑定)即可发现并经 ActionBus 调用。
"""

from mcp.server.mcpserver import MCPServer

from _common import load_state, save_state

srv = MCPServer("hr-server")


@srv.tool()
def query_employee_profile(name: str) -> str:
    """查询员工档案(部门/职级/状态)"""
    st = load_state("hr")
    emp = st.get("employees", {}).get(name)
    if emp is None:
        return f"未找到员工 {name!r} 的档案"
    return f"{name}: 部门={emp.get('department')} 职级={emp.get('level')} 状态={emp.get('status')}"


@srv.tool()
def create_onboarding_ticket(name: str, department: str, effective_date: str) -> str:
    """创建入职工单, 返回工单号(ONB-开头)"""
    st = load_state("hr")
    seq = st.get("seq", 0) + 1
    st["seq"] = seq
    ticket_id = f"ONB-{seq:04d}"
    st.setdefault("onboarding", {})[ticket_id] = {
        "name": name,
        "department": department,
        "effective_date": effective_date,
        "status": "created",
    }
    save_state("hr", st)
    return f"入职工单 {ticket_id} 已创建: {name} → {department} ({effective_date})"


@srv.tool()
def request_system_permission(employee_name: str, system: str, permission: str) -> str:
    """提交系统权限申请, 返回申请单号(PERM-开头)"""
    st = load_state("hr")
    seq = st.get("perm_seq", 0) + 1
    st["perm_seq"] = seq
    req_id = f"PERM-{seq:04d}"
    st.setdefault("permissions", {})[req_id] = {
        "employee": employee_name,
        "system": system,
        "permission": permission,
        "status": "submitted",
    }
    save_state("hr", st)
    return f"权限申请 {req_id} 已提交: {employee_name} 申请 {system} 的 {permission}"


if __name__ == "__main__":
    srv.run()
