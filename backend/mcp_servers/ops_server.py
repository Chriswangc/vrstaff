"""
运营数据系统 (demo MCP server, stdio) —— ops 员工的能力来源。

绑定: extensions.id = "ops_server" (风险档 READ —— 全部只读 + 草稿不外发,
自动执行 + 审计)。工具: 查经营指标 / 生成报表草稿 / 列草稿。
口径变更与对外发布不在本 server —— 那是 EXTERNAL 档的事, 刻意不放这里,
否则"运营什么都能干"会让多员工转交退化成甩锅通道(计划 §7 同款顾虑)。
"""

from mcp.server.mcpserver import MCPServer

from _common import load_state, save_state

srv = MCPServer("ops-server")

#: 演示用指标数据(真实系统里来自数仓, 这里内联最小集)
KPI = {
    "2026-08": {"工单量": 1240, "首次解决率": "78%", "平均响应": "42分钟"},
    "2026-09": {"工单量": 1103, "首次解决率": "81%", "平均响应": "38分钟"},
}


@srv.tool()
def query_kpi(month: str, metric: str = "all") -> str:
    """查询某月经营指标(metric=all 返回全部)"""
    data = KPI.get(month)
    if data is None:
        return f"暂无 {month} 的指标数据"
    if metric == "all":
        return f"{month}: " + ", ".join(f"{k}={v}" for k, v in data.items())
    return f"{month} {metric} = {data.get(metric, '(无该指标)')}"


@srv.tool()
def generate_report_draft(title: str, metrics: str) -> str:
    """生成例行报表草稿(仅草稿, 存本地, 不对外发送)"""
    st = load_state("ops")
    seq = st.get("seq", 0) + 1
    st["seq"] = seq
    draft_id = f"DRAFT-{seq:04d}"
    st.setdefault("reports", {})[draft_id] = {"title": title, "metrics": metrics}
    save_state("ops", st)
    body = (
        f"[{draft_id}] {title}\n口径说明: 数据取自运营数览, 对外发布需走审批。\n"
        f"指标: {metrics}"
    )
    return body


@srv.tool()
def list_report_drafts() -> str:
    """列出现有报表草稿"""
    st = load_state("ops")
    reports = st.get("reports", {})
    if not reports:
        return "(无草稿)"
    return "\n".join(f"{k}: {v['title']}" for k, v in reports.items())


if __name__ == "__main__":
    srv.run()
