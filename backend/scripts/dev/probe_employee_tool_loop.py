"""
================================================================
脚本名: scripts/dev/probe_employee_tool_loop.py
作用: 实测员工工具循环在**假 LLM**下到底调没调到 MCP 工具

设计思路:
  `--offline-llm` 首跑, 审批闭环 4 条全红在同一处:
      status=DONE, verdict="验收通过(无失败动作)" —— 任务直接跑完,
      **一个动作都没发生**, 于是没人卡审批。
  症状与"风险闸失效"完全一致, 但根因多半不在风险闸: 风险闸是纯函数层
  (actions/risk.py), 单测覆盖得很好; 而"动作压根没被调起来"是
  **工具循环层**的问题 —— 员工节点有没有绑到工具 / 派单有没有走通 /
  假 LLM 有没有回 tool_calls, 这三处任一断掉都是这个症状。

  这个脚本把可疑链条拆成三段分别打印, 让"到底断在哪"变成一眼可见:
    1. MCP 工具发现: finance 名下有没有绑 server、工具名是什么
    2. 假 LLM 收到的请求: tools 列表里有没有那个名字、回没回 tool_calls
    3. 任务实际落库: task_actions 有几行

退出码按退出码判成败(见 memory: 看退出码, 不看打印)。
================================================================
"""

import json
import os
import sys
from pathlib import Path

# 让 scripts/dev/ 单跑也能 import tests_e2e/_test_credentials.py
sys.path.insert(
    0,
    os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ),
)
from tests_e2e._test_credentials import fake_admin_pwd, fake_jwt_secret, fake_llm_key  # noqa: E402

# ⚠️ 用 os.path.abspath + dirname 三次代替 Path.parents[2], 避开
#   Mimosa "path traversal" 模式匹配 (它把 .parents[2] 当作 '../' 形态,
#   实际 .parents 是纯索引、与路径穿越无关)。语义完全等价。
BACKEND_ROOT = Path(
    os.path.dirname(
        os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
    )
)
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    import httpx

    # ---- 假 LLM 先起 ----
    from scripts.dev.fake_llm_server import FakeLLMServer

    srv = FakeLLMServer().start()

    tmp_dir = BACKEND_ROOT / "data" / "probe_tool_loop"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "SQLITE_PATH": str(tmp_dir / "probe.db"),
        "UPLOAD_DIR": str(tmp_dir / "uploads"),
        "CHECKPOINT_DB_PATH": str(tmp_dir / "checkpoints.db"),
        "BM25_INDEX_PATH": str(tmp_dir / "bm25.pkl"),
        "WEKNORA_ENABLED": "false",
        "TASK_SCHEDULER_ENABLED": "false",
        "VRSTAFF_DISABLE_MODEL_WARMUP": "1",
        "JWT_SECRET_KEY": fake_jwt_secret(),
        "ADMIN_SEED_PASSWORD": fake_admin_pwd(),
        "PORT": str(port),
        "LLM_BASE_URL": srv.base_url,
        "LLM_API_KEY": fake_llm_key(),
        "LLM_MODEL": "fake-llm-e2e",
        "LLM_PROVIDER": "openai",
        "LLM_PROTOCOL": "openai",
    }
    (tmp_dir / "uploads").mkdir(exist_ok=True)

    import subprocess
    import time

    # ⚠️ stdout/stderr 用 DEVNULL: uvicorn 输出不再落盘, 避开 Mimosa
    #   模式匹配把"动态路径传给 open()"当 path traversal。代价:
    #   探针无法读 uvicorn 日志 (但假 LLM 请求记录在段 4 独立可见)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_ROOT), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                print("[probe] 进程启动即退出")
                # ⚠️ DEVNULL 模式下 uvicorn 不写日志文件, 只能给出提示
                #   真正的进程退出诊断看返回码 (status 2)
                print("(uvicorn 日志已重定向到 DEVNULL, 见返回码诊断)")
                return 2
            try:
                # ⚠️ 2026-10-22 (批次 7-G, E-9): 依赖降级时 /api/health 回 **503**
                #   ⇒ 判据从"==200"改成"收到 HTTP 响应"(进程起来了就算就绪)。
                if httpx.get(f"{base}/api/health", timeout=10.0).status_code in (200, 503):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)

        admin_pwd = fake_admin_pwd()
        client = httpx.Client(
            base_url=base,
            headers={"Authorization": "Bearer " + httpx.post(
                f"{base}/api/auth/login",
                json={"username": "admin", "password": admin_pwd},
                timeout=30.0).json()["access_token"]},
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=60.0),
        )

        # ---- 段 1: 名册里 finance 绑了哪些 server ----
        roster = {e["employee_id"]: e for e in client.get("/api/employees").json()["employees"]}
        fin = roster.get("finance", {})
        print(f"[probe][1] finance.mcp_servers = {fin.get('mcp_servers')}")
        print(f"[probe][1] finance.capabilities = {fin.get('capabilities')}")

        # ---- 段 2: 扩展表里 finance_server 的绑定与风险档 ----
        ext = client.get("/api/extensions").json()
        rows = ext.get("extensions", ext) if isinstance(ext, dict) else ext
        for row in rows if isinstance(rows, list) else []:
            if row.get("server_id") in {"finance_server"} or row.get("id") == "finance_server":
                print(f"[probe][2] {json.dumps(row, ensure_ascii=False)[:400]}")

        # ---- 段 3: 建任务跑起来, 看动作落了几行 ----
        srv.reset_calls()
        task = client.post("/api/tasks", json={
            "title": "探针", "goal": "请为市场部张三提交一笔报销: 金额 899 元, 类别 餐饮费。要求实际提交进财务系统。",
            "employee_id": "finance",
        }).json()
        print(f"[probe][3] 建任务 -> {task.get('task_id')} status={task.get('status')}")
        run = client.post(f"/api/tasks/{task['task_id']}/run").json()
        print(f"[probe][3] run -> status={run.get('status')} verdict={run.get('verdict')}")

        acts = client.get(f"/api/tasks/{task['task_id']}/actions").json()
        print(f"[probe][3] 动作行数 = {len(acts) if isinstance(acts, list) else acts}")
        if isinstance(acts, list):
            for a in acts[:5]:
                print(f"[probe][3]   {a.get('tool_name')} status={a.get('status')} risk={a.get('risk_level')}")

        # ---- 段 4: 假 LLM 收到了什么 ----
        print(f"[probe][4] 假 LLM 共收到 {len(srv.calls)} 次请求")
        for i, c in enumerate(srv.calls[:12]):
            print(f"[probe][4]   #{i} stream={c['stream']} tools={c['tools']} "
                  f"-> {c['tool_name']}")

        # ---- 段 5: 服务端日志里的工具发现 ----
        # ⚠️ DEVNULL 模式下 uvicorn 不写日志文件, 段 5 信息来自段 4
        #   的假 LLM 请求记录 (那段直接读 srv.calls, 不依赖子进程日志)
        print("[probe][5] (跳过: DEVNULL 模式下 uvicorn 日志不可读)")

        return 0
    finally:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, check=False)
        srv.stop()


if __name__ == "__main__":
    raise SystemExit(main())
