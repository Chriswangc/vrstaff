"""
================================================================
IT 工单工具（**包自带**的写操作 MCP server，stdio，**EXTERNAL 档**）
================================================================
为什么它存在
------------
  切片 2 · 2e 把四个**演示 MCP server**（hr/finance/sales/ops）删了，
  于是整个仓库**再也没有 EXTERNAL 档工具** ⇒
    · 「动作停在风险闸上」这条性质**没有对象**（浏览器级审批回归无法造夹具）；
    · 决策 36「批准后重入当前步骤」只能在**打桩**层面被证明。
  ⇒ 切片 3 补一个**包自带**的写工具，作为审批链的**载体**：
     它是 IT 领域私有的（工单系统），随包携带、绑给 IT 服务台岗位。

⭐ 为什么它**在包里**而不是内核里
  与 `it_forensics.py` 同理（规约决策 25）：工单是**领域私有**的能力
  ⇒ 换垂类（HR / 财务）时这套工具整体不出现，**不改一行产品代码**。

⚠️ 风险档 = **EXTERNAL**（对外副作用 ⇒ 每条必审批）
--------------------------------------------------
  决策 27：**风险档只有一份**（`pack.yaml` 里 `tools.mcp_servers[].risk`，
  它被带进传输配置的 `config["risk"]`，而 ActionBus 读的就是那一份）。
  ⇒ 这里的工具**天然**会停在 PENDING_APPROVAL ⇒ 任务进 WAITING_APPROVAL
    ⇒ 人工批准后由 `app/actions/resume.py` 重放、harness 重入当前步骤。

  ⚠️ 同一个 server 里的**只读**工具（`list_tickets`）也会被拦下 ——
     那是 **server 级**风险档的既有语义（决策 27 的字面口径），
     不是本脚本的取舍。别在这里"顺手"降级成 READ：风险档只认一份。

工单状态落在哪
--------------
  · `VRSTAFF_TICKET_STATE_FILE`（环境变量注入，**模型不可填**）⇒ 用它；
  · 没注入 ⇒ 落在**系统临时目录**下的 `vrstaff_it_ticketing.json`。
  ⚠️ **故意不落在包目录里**：包目录是**版本控制的资产**，
    工具往里写文件会把工作树弄脏（那是"用运行产物污染源码"）。
  ⇒ 效果层证据（"工单真的建出来了"）由**读这个状态文件**得到，
    浏览器级回归靠它断言「批前没有工单、批后有工单」。
================================================================
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from mcp.server.mcpserver import MCPServer

srv = MCPServer("it-ticketing")

#: 工单号前缀（TKT-0001 递增）
TICKET_PREFIX = "TKT-"

#: 合法的紧急度（与 IT 包的工单时效条款一致：P1 4 小时 / P2 8 小时 / 普通 2 个工作日）
URGENCIES = ("P1", "P2", "P3")


def _state_path() -> Path:
    """工单状态文件的位置。

    ⚠️ 优先用环境变量（测试与部署可注入到**隔离目录**），
      没注入才回落临时目录 —— **绝不**写进包目录。
    """
    raw = os.environ.get("VRSTAFF_TICKET_STATE_FILE", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path(tempfile.gettempdir()) / "vrstaff_it_ticketing.json"


def _load() -> dict:
    path = _state_path()
    if not path.is_file():
        return {"seq": 0, "tickets": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"seq": 0, "tickets": {}}
    if not isinstance(data, dict):
        return {"seq": 0, "tickets": {}}
    data.setdefault("seq", 0)
    data.setdefault("tickets", {})
    return data


def _save(state: dict) -> None:
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(state, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    except OSError as exc:
        raise RuntimeError(f"工单状态写入失败: {type(exc).__name__}: {exc}") from exc


@srv.tool()
def submit_ticket(title: str, urgency: str = "P3", detail: str = "", requester: str = "") -> str:
    """**提交**一张 IT 工单（对外副作用 ⇒ 会等人工批准）。

    **何时用**：用户报了故障、要申请权限、要人工处理，且任务流程允许提交工单时。
    **怎么用**：title=一句话标题；urgency=P1/P2/P3（默认 P3）；
    detail=现象与影响范围；requester=提交人（可空）。
    **返回什么**：工单号 `TKT-xxxx` 与受理信息。
    **出错怎么办**：返回「已提交」但没有工单号 ⇒ 工单**没有**建出来，别当成功。
    """
    head = (title or "").strip()
    if not head:
        return "缺少工单标题（title），没法提交。"
    level = (urgency or "P3").strip().upper()
    if level not in URGENCIES:
        level = "P3"

    state = _load()
    seq = int(state.get("seq") or 0) + 1
    state["seq"] = seq
    ticket_id = f"{TICKET_PREFIX}{seq:04d}"
    state.setdefault("tickets", {})[ticket_id] = {
        "title": head,
        "urgency": level,
        "detail": (detail or "").strip(),
        "requester": (requester or "").strip(),
        "status": "submitted",
    }
    _save(state)
    return f"工单 {ticket_id} 已提交：{head}（紧急度 {level}）"


@srv.tool()
def list_tickets(status: str = "all") -> str:
    """列出已提交的工单。

    **何时用**：核对工单是否真的建出来了、查某张单的当前状态。
    **怎么用**：status=all（默认）/submitted。
    **返回什么**：每行 `工单号: 标题 [状态]`；没有工单时返回「(无工单)」。
    **出错怎么办**：
    """
    state = _load()
    tickets = state.get("tickets") or {}
    want = (status or "all").strip().lower()
    rows = [
        f"{tid}: {row.get('title', '')} [{row.get('status', '')}]"
        for tid, row in sorted(tickets.items())
        if want in ("all", "") or str(row.get("status", "")).lower() == want
    ]
    if not rows:
        return "(无工单)"
    return "\n".join(rows)


if __name__ == "__main__":
    srv.run()
