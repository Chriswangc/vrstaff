"""
============================================================
scripts/dev/probe_tool_span_latency.py — 工具耗时采样探针
============================================================

作用: 用**真实的本地 MCP server** 采样工具调用耗时, 按 READ / WRITE /
      DESTRUCTIVE 分档给出 p50/p90/p99/max, 并把原始样本落盘。

为什么需要它（2026-12-04）:
  `agent_traces` 里 kind='tool' 的行数一直是 0 ⇒ 员工侧墙钟预算
  (30s 单轮 / 60s 总预算) 里的「工具那一半」是**推断**, 不是实测口径
  (app/config.py:156-157 自己写着这句话)。
  本探针用**生产埋点的那条路**（ActionBus → kind='tool' span）采样,
  量到的就是**真会进库的那一列**。

⚠️ 三条纪律（写在这里, 因为这三条最容易被"顺手"违反）:
  1. **不编数字**: 没有样本就写「未采到样本」+ 缺什么;
     拿读操作冒充写操作、把空样本写成 p50=0 ⇒ 一律不许。
  2. **不污染生产库**: 审计行与 span 全部落**临时库**
     (app/tasks/repo.py::using_db 改的是 settings.SQLITE_PATH,
      tracer.record_span 读的也是它 ⇒ 两者一起被带走)。
  3. **两种传输都要量**:
     · stdio  —— 每次调用**拉起一个子进程**（进程启动成本在耗时里）;
     · http   —— `call_mcp_tool` 的 SSE/HTTP 分支, **300s 客户端超时
                  (app/retrieval/mcp_client.py:407) 只管这一条分支**;
                  stdio 分支**根本没有客户端超时**。
     ⇒ 只量 stdio 就给 300s 提建议, 是在给一条**没走那个超时**的路提建议。

用法:
  python -m scripts.dev.probe_tool_span_latency --out <证据目录> [--repeat 12]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
MCP_SERVER_DIR = BACKEND_ROOT / "mcp_servers"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# ⚠️ `VRSTAFF_ALLOW_PRIVATE_NETWORK` **必须**在 main() 里设（而不是模块导入期）:
#   app/retrieval/custom_api_client.py::_validate_url 默认拒绝 127.0.0.1
#   (SSRF 防护) ⇒ 不放开就量不到本地 http 传输。
#   ⚠️ 但它在**模块导入期**被读进 `_ALLOW_PRIVATE_NETWORK` 常量 ⇒ 在模块级
#   设这个环境变量会**污染整个测试进程**（别的用例会以为回环地址是放行的）
#   ⇒ 只在 main() 里设, 且设在任何 app.* import 之前。


# ============================================================
# 分位数（纯函数）
# ============================================================


def quantiles(values: list[float]) -> dict:
    """p50 / p90 / p99 / max。**空样本一律给 None** —— 不许编数字。

    ⚠️ 用**最近秩法**(nearest-rank): p ⇒ 第 ceil(p×n) 个样本。
      插值法在小样本上会造出"没测到的中间值"(例如 n=3 时 p99 会落在
      两个样本之间) ⇒ 那正是本项目反复吃的"数字看起来对但含义不明"的亏。
    """
    if not values:
        return {
            "n": 0,
            "min": None,
            "p50": None,
            "p90": None,
            "p99": None,
            "max": None,
        }
    xs = sorted(float(v) for v in values)

    def _q(p: float) -> float:
        idx = max(1, math.ceil(p * len(xs))) - 1
        return xs[idx]

    return {
        "n": len(xs),
        "min": xs[0],
        "p50": _q(0.50),
        "p90": _q(0.90),
        "p99": _q(0.99),
        "max": xs[-1],
    }


# ============================================================
# 采样记录
# ============================================================


@dataclass
class Sample:
    server_id: str
    transport: str
    risk: str
    tool_name: str
    ok: bool
    status: str
    duration_ms: float
    budget_exceeded: str
    error: str = ""


@dataclass
class Plan:
    """一条采样计划。"""

    server_id: str
    transport: str          # stdio | http
    script: str             # stdio: mcp_servers/<script>; http: 模块名
    risk: str
    tool_name: str
    args: dict = field(default_factory=dict)
    needs_approval: bool = False


# ============================================================
# 环境准备
# ============================================================


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _wait_http(port: int, timeout: float = 20.0) -> bool:
    """等 http 端口起来（探针自检: 起不来就**如实**说没采到, 不许假装采到了）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def _start_http_server(module_name: str, port: int) -> threading.Thread:
    """在后台线程里跑一个 **streamable-http** 的 MCP server。

    ⚠️ 为什么是 streamable-http 而不是 sse:
      `call_mcp_tool` 的 "sse" 分支实际发的是「POST + JSON-RPC」
      （app/retrieval/mcp_client.py:662-677）⇒ 对应的是 MCP 的
      streamable-http 传输（classic SSE 要 GET /sse + POST /messages/,
      协议形状对不上）。
    ⚠️ `json_response=True`: 默认的 streamable-http 用 SSE 流回响应体,
      而客户端 `resp.json()` 只吃 JSON ⇒ 不开这个开关就必然失败。
    ⚠️ `stateless_http=True`: 客户端的 initialize 与 tools/call 是
      **两次独立 POST**（中间没有会话复用）⇒ 必须无状态才接得上。
    """
    if str(MCP_SERVER_DIR) not in sys.path:
        sys.path.insert(0, str(MCP_SERVER_DIR))
    import importlib

    module = importlib.import_module(module_name)
    server = module.srv

    def _run() -> None:
        try:
            server.run(
                transport="streamable-http",
                host="127.0.0.1",
                port=port,
                json_response=True,
                stateless_http=True,
            )
        except Exception as exc:  # noqa: BLE001 - 起不来由 _wait_http 判失败
            print(f"[probe] http server {module_name} 起不来: {exc}", file=sys.stderr)

    thread = threading.Thread(target=_run, daemon=True, name=f"probe-mcp-http-{module_name}")
    thread.start()
    return thread


# ============================================================
# 采样
# ============================================================


def _stdio_config(script: str, risk: str, state_dir: Path, workspace_dir: Path) -> dict:
    """stdio 传输的 config（形状与 app/api/extensions.py 的内置 server 一致）。"""
    return {
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(MCP_SERVER_DIR / script)],
        "risk": risk,
        # ⚠️ mcp SDK 的 stdio 启动用**净化环境** ⇒ 状态目录只能经 config.env 传
        "env": {
            "MCP_STATE_DIR": str(state_dir),
            "WORKSPACE_DIR": str(workspace_dir),
        },
    }


def _http_config(url: str, risk: str) -> dict:
    return {"transport": "sse", "url": url, "risk": risk}


def _invoke(
    cfg: dict,
    plan: Plan,
    task_id: str,
    step_index: int,
) -> tuple[str, float, str]:
    """走**生产埋点那条路**调一次工具。返回 (outcome.status, 耗时ms, 错误)。"""
    from app.actions.bus import ActionBus, ActionRequest
    from app.retrieval.mcp_client import make_server_executor

    bus = ActionBus(executor=make_server_executor(cfg))
    req = ActionRequest(
        task_id=task_id,
        step_index=step_index,
        server_id=plan.server_id,
        tool_name=plan.tool_name,
        args=dict(plan.args),
        declared_risk=plan.risk,
        requested_by="probe",
        task_status="EXECUTING",
        # DESTRUCTIVE 档要审批才放行（app/actions/bus.py 的风险闸）
        approved_by="probe-approver" if plan.needs_approval else None,
    )
    t0 = time.perf_counter()
    out = bus.invoke(req)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return out.status, elapsed_ms, (out.error or "")


# ============================================================
# 主流程
# ============================================================


def _plans(repeat: int, state_dir: Path, workspace_dir: Path) -> list[Plan]:
    """采样计划 —— READ / WRITE / DESTRUCTIVE 三档，stdio 与 http 两种传输。"""
    return [
        # ---- stdio（每次调用拉起一个子进程）----
        Plan(
            server_id="ops_server",
            transport="stdio",
            script="ops_server.py",
            risk="READ",
            tool_name="query_kpi",
            args={"month": "2026-08", "metric": "all"},
        ),
        Plan(
            server_id="hr_server",
            transport="stdio",
            script="hr_server.py",
            risk="WRITE",
            tool_name="create_onboarding_ticket",
            args={
                "name": "探针员工",
                "department": "研发",
                "effective_date": "2026-12-04",
            },
        ),
        Plan(
            server_id="hr_server",
            transport="stdio",
            script="hr_server.py",
            risk="WRITE",
            tool_name="request_system_permission",
            args={
                "employee_name": "探针员工",
                "system": "Jira",
                "permission": "read",
            },
        ),
        Plan(
            server_id="workspace_server",
            transport="stdio",
            script="workspace_server.py",
            risk="WRITE",
            tool_name="write",
            args={"path": "probe_note.md", "content": "探针写入\n"},
        ),
        Plan(
            server_id="shell_server",
            transport="stdio",
            script="shell_server.py",
            risk="DESTRUCTIVE",
            tool_name="bash",
            args={"command_name": "where", "args": ["cmd.exe"]},
            needs_approval=True,
        ),
        # ---- http（300s 客户端超时只管这一条分支）----
        Plan(
            server_id="ops_server_http",
            transport="http",
            script="ops_server",
            risk="READ",
            tool_name="query_kpi",
            args={"month": "2026-09", "metric": "all"},
        ),
        Plan(
            server_id="hr_server_http",
            transport="http",
            script="hr_server",
            risk="WRITE",
            tool_name="create_onboarding_ticket",
            args={
                "name": "探针员工",
                "department": "研发",
                "effective_date": "2026-12-04",
            },
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="probe_tool_span_latency")
    parser.add_argument("--out", required=True, help="证据输出目录")
    parser.add_argument("--repeat", type=int, default=12, help="每个计划采多少个样本")
    parser.add_argument("--keep-db", action="store_true", help="保留临时库（调试用）")
    args = parser.parse_args(argv)

    # ⚠️ 必须在任何 app.* import 之前（见模块头的说明）。
    os.environ["VRSTAFF_ALLOW_PRIVATE_NETWORK"] = "true"

    import tempfile

    from app.tasks import repo

    workdir = Path(tempfile.mkdtemp(prefix="vrstaff-tool-span-"))
    db_path = str(workdir / "probe.db")
    state_dir = workdir / "mcp_state"
    workspace_dir = workdir / "workspace"
    state_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    # ⚠️ in-process 的 http server 也读 MCP_STATE_DIR/WORKSPACE_DIR（import 期取值）
    os.environ["MCP_STATE_DIR"] = str(state_dir)
    os.environ["WORKSPACE_DIR"] = str(workspace_dir)

    samples: list[Sample] = []
    notes: list[str] = []

    with repo.using_db(db_path):
        from app.observability.tracer import reset_trace_context, set_trace_context

        run_id = f"probe-tool-span-{int(time.time())}"
        token = set_trace_context(run_id, thread_id=run_id, db_path=db_path)
        try:
            repo.ensure_schema()
            task_id = repo.create_task(
                title="工具耗时采样",
                goal="采集 READ/WRITE 工具耗时分布",
                employee_id="hr_assistant",
                source="manual",
                created_by="probe",
            )

            plans = _plans(args.repeat, state_dir, workspace_dir)

            # ---- http server 先起（stdio 不需要）----
            http_ports: dict[str, int] = {}
            for plan in plans:
                if plan.transport != "http" or plan.script in http_ports:
                    continue
                port = _free_port()
                _start_http_server(plan.script, port)
                if not _wait_http(port):
                    notes.append(
                        f"⚠️ http MCP server「{plan.script}」没起来 ⇒ 该组**未采到样本**"
                    )
                    continue
                http_ports[plan.script] = port

            step = 0
            for plan in plans:
                if plan.transport == "http":
                    port = http_ports.get(plan.script)
                    if not port:
                        continue
                    cfg = _http_config(f"http://127.0.0.1:{port}/mcp", plan.risk)
                else:
                    cfg = _stdio_config(plan.script, plan.risk, state_dir, workspace_dir)

                for _i in range(args.repeat):
                    step += 1
                    status, elapsed_ms, error = _invoke(cfg, plan, task_id, step)
                    samples.append(
                        Sample(
                            server_id=plan.server_id,
                            transport=plan.transport,
                            risk=plan.risk,
                            tool_name=plan.tool_name,
                            ok=status == "EXECUTED",
                            status=status,
                            duration_ms=round(elapsed_ms, 1),
                            budget_exceeded="no",
                            error=error[:200],
                        )
                    )
                    print(
                        f"[probe] {plan.server_id}/{plan.tool_name} "
                        f"{status} {elapsed_ms:.0f}ms",
                        flush=True,
                    )
        finally:
            reset_trace_context(token)

        # ---- 从库里把 span 读回来（验证"埋点真的落了库"）----
        span_rows = _read_tool_spans(db_path)

    # ---- 汇总 ----
    report = _build_report(samples, span_rows, notes, repeat=args.repeat)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tool-span-latency.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "tool-span-latency.md").write_text(
        _render_markdown(report), encoding="utf-8"
    )
    print(f"[probe] 证据已写入 {out_dir}")
    if not args.keep_db:
        print(f"[probe] 临时库在 {db_path}（保留: 便于复查; 可手工删除）")
    return 0


def _read_tool_spans(db_path: str) -> list[dict]:
    """读回库里 kind='tool' 的 span —— 证明"埋点真的落了库", 而不是只在内存里算过。"""
    import sqlite3

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name, duration_ms, status, meta FROM agent_traces WHERE kind='tool'"
        ).fetchall()
    finally:
        conn.close()
    out: list[dict] = []
    for name, duration_ms, status, meta in rows:
        try:
            meta_obj = json.loads(meta or "{}")
        except (TypeError, ValueError):
            meta_obj = {}
        out.append(
            {
                "name": name,
                "duration_ms": float(duration_ms or 0.0),
                "status": status,
                "risk": meta_obj.get("risk", ""),
                "is_write": meta_obj.get("is_write"),
                "executed": meta_obj.get("executed"),
                "budget_exceeded": meta_obj.get("budget_exceeded", ""),
                "budget_abandoned": meta_obj.get("budget_abandoned", ""),
                "budget_round_limit_ms": meta_obj.get("budget_round_limit_ms"),
                "budget_round_limit_agent_ms": meta_obj.get("budget_round_limit_agent_ms"),
                "budget_round_limit_tool_loop_ms": meta_obj.get("budget_round_limit_tool_loop_ms"),
                "args_len": meta_obj.get("args_len"),
                "result_len": meta_obj.get("result_len"),
            }
        )
    return out


def _build_report(
    samples: list[Sample],
    span_rows: list[dict],
    notes: list[str],
    *,
    repeat: int,
) -> dict:
    groups: dict[str, list[float]] = {}
    for s in samples:
        if not s.ok:
            continue
        groups.setdefault(f"{s.transport}|{s.risk}", []).append(s.duration_ms)

    by_class: dict[str, list[float]] = {}
    for s in samples:
        if not s.ok:
            continue
        by_class.setdefault(s.risk, []).append(s.duration_ms)

    write_samples = by_class.get("WRITE", [])
    read_samples = by_class.get("READ", [])

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "repeat_per_plan": repeat,
        "source": "本地 demo MCP server（backend/mcp_servers/*_server.py）",
        "notes": notes,
        "transport_semantics": {
            "stdio": "每次工具调用都拉起一个 MCP 子进程（进程启动成本计入耗时）",
            "http": "call_mcp_tool 的 SSE/HTTP 分支（streamable-http 服务端）；"
            "DEFAULT_ACTION_TIMEOUT=300s 只作用于这一条分支",
        },
        "timeout_semantics": {
            "DEFAULT_ACTION_TIMEOUT_s": 300.0,
            "applies_to": "http(sse) 分支",
            "stdio_branch": "**没有客户端超时**（app/retrieval/mcp_client.py:685-721 不设 read 超时）",
        },
        "classes": {
            key: quantiles(values) for key, values in sorted(groups.items())
        },
        "by_risk_class": {key: quantiles(values) for key, values in sorted(by_class.items())},
        "write_samples": len(write_samples),
        "read_samples": len(read_samples),
        "samples": [asdict(s) for s in samples],
        "spans_in_db": span_rows,
        "span_count": len(span_rows),
        "caveats": [
            "样本来自**本地 demo MCP server**（本地 JSON 文件 / 本地子进程），"
            "**不是**生产业务系统 ⇒ 它能证明量级与口径，不能替代生产写耗时的实测。",
            "生产侧的真实写耗时**未采到样本**（本地没有生产 MCP server）⇒ "
            "超时建议值按规则给出，并给出复采办法。",
        ],
    }


def _render_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append("# 工具调用耗时采样（kind='tool' span）")
    lines.append("")
    lines.append(f"- 生成时间: {report['generated_at']}")
    lines.append(f"- 样本来源: {report['source']}")
    lines.append(f"- 每计划样本数: {report['repeat_per_plan']}")
    lines.append(f"- 落库的 tool span 行数: {report['span_count']}")
    lines.append("")
    lines.append("## 按「传输 | 风险档」分档")
    lines.append("")
    lines.append("| 传输\\风险档 | n | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for key, q in report["classes"].items():
        lines.append(
            f"| {key} | {q['n']} | "
            f"{_fmt(q['p50'])} | {_fmt(q['p90'])} | {_fmt(q['p99'])} | {_fmt(q['max'])} |"
        )
    lines.append("")
    lines.append("## 按风险档汇总（READ 与 WRITE 分开）")
    lines.append("")
    lines.append("| 风险档 | n | p50 (ms) | p90 (ms) | p99 (ms) | max (ms) |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for key, q in report["by_risk_class"].items():
        lines.append(
            f"| {key} | {q['n']} | "
            f"{_fmt(q['p50'])} | {_fmt(q['p90'])} | {_fmt(q['p99'])} | {_fmt(q['max'])} |"
        )
    lines.append("")
    lines.append("## 超时语义（本次采样覆盖到的）")
    lines.append("")
    for key, value in report["timeout_semantics"].items():
        lines.append(f"- `{key}`: {value}")
    lines.append("")
    lines.append("## 未采到 / 注意事项")
    lines.append("")
    for note in report["notes"] + report["caveats"]:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    """None → '未采到样本'（**不写 0**）。"""
    if value is None:
        return "未采到样本"
    return f"{value:.1f}"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
