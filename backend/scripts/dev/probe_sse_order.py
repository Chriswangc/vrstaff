"""
================================================================
脚本名: scripts/dev/probe_sse_order.py
作用: 实测 /api/chat 的 SSE 事件顺序 (role vs step), 结掉 AGENTS.md
      排查线索与代码的矛盾 (docs/e2e-testing.md §7 第 1 项)

设计思路:
  AGENTS.md §排查线索 写过 "SSE 里 role 排在 step 之前 = 旧代码
  (当前实现先 step 后 role)"。E2E 在 2026-10-05 实测到当前代码是
  role 在前, 于是那条线索与代码互相矛盾 —— 而它恰恰是用来判断
  "用户连的是不是新进程"的最快特征, 反过来会把人带偏。

  读代码只能证明"某处 yield 在某处之前", 证明不了运行时真实顺序
  (astream_events 与 astream 两条路径的 yield 点并不相同)。所以这里
  起一个**真实进程**, 打**真实 HTTP**, 只打印前若干个事件的类型序
  列。退出码 0 = 有结论, 不做通过/失败判断 —— 这是诊断脚本,
  不是守卫测试 (守卫在 tests_e2e/test_e2e_chat_sse.py)。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_sse_order.py
================================================================
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(
    os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
)
sys.path.insert(0, str(BACKEND_ROOT))
from tests_e2e._isolated_server import (  # noqa: E402
    e2e_pg_dsn,
    ensure_e2e_database,
)
from tests_e2e._test_credentials import fake_admin_pwd, fake_jwt_secret  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        proc.terminate()


def main() -> int:
    import httpx

    tmp_dir = BACKEND_ROOT / "data" / "probe_sse_order"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()

    # ⭐ 切片 5.5：SQLite 已退役 ⇒ 数据库隔离靠**换库**。
    #   探针起的是完整 app（会种子 admin、会写会话与 trace）⇒ 必须指向
    #   专用库，否则探针把数据写进生产库。库名沿用 E2E 的口径
    #   （<生产库名>_e2e），schema 由 Alembic 建好再起进程。
    pg_dsn = e2e_pg_dsn()
    ensure_e2e_database(pg_dsn)

    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PG_DSN": pg_dsn,
        "UPLOAD_DIR": str(tmp_dir / "uploads"),
        "BM25_INDEX_PATH": str(tmp_dir / "bm25.pkl"),
        "TASK_SCHEDULER_ENABLED": "false",
        "VRSTAFF_DISABLE_MODEL_WARMUP": "1",
        "JWT_SECRET_KEY": fake_jwt_secret(),
        "ADMIN_SEED_PASSWORD": fake_admin_pwd(),
        "PORT": str(port),
    }

    log = tmp_dir / "uvicorn.log"
    print(f"[probe] 启动 uvicorn @127.0.0.1:{port} ...", flush=True)
    with open(log, "ab") as log_file:
        proc = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "app.main:app",
                "--host", "127.0.0.1", "--port", str(port),
            ],
            cwd=str(BACKEND_ROOT),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 180
        ready = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                print(f"[probe] 进程启动即退出 (exit={proc.returncode})")
                print(log.read_text(encoding="utf-8", errors="replace")[-2000:])
                return 2
            try:
                # timeout 要 > health 探测 Milvus 降级时的响应时间 (实测 ~3.4s)
                # ⚠️ 2026-10-22 (批次 7-G, E-9): 依赖降级时 /api/health 回 **503**
                #   ⇒ 判据从"==200"改成"收到 HTTP 响应"(进程起来了就算就绪)。
                if httpx.get(f"{base}/api/health", timeout=10.0).status_code in (200, 503):
                    ready = True
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        if not ready:
            print("[probe] 服务未就绪")
            print(log.read_text(encoding="utf-8", errors="replace")[-2000:])
            return 2

        # 登录
        token = httpx.post(
            f"{base}/api/auth/login",
            json={"username": "admin", "password": fake_admin_pwd()},
            timeout=30.0,
        ).json()["access_token"]

        # 打一次真实 SSE
        print("[probe] 打 /api/chat ...", flush=True)
        types: list[str] = []
        with httpx.stream(
            "POST",
            f"{base}/api/chat?token={token}",
            json={"message": "你好，请简单介绍一下你自己", "conversation_id": "probe_conv"},
            headers={"Accept": "text/event-stream"},
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=30.0),
        ) as resp:
            for line in resp.iter_lines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if not body:
                    continue
                try:
                    types.append(json.loads(body).get("type", "?"))
                except json.JSONDecodeError:
                    types.append("_unparsed")

        print("[probe] 事件类型序列:")
        print("[probe]   " + " → ".join(types[:24]))
        first_role = types.index("role") if "role" in types else None
        first_step = types.index("step") if "step" in types else None
        print(f"[probe] first role idx = {first_role}, first step idx = {first_step}")
        if first_role is None or first_step is None:
            print("[probe] 结论: 缺 role 或 step 事件, 无法判定 (可能 LLM 不可用)")
            return 1
        verdict = "role 先于 step" if first_role < first_step else "step 先于 role"
        print(f"[probe] 结论: {verdict}  (真实运行时实测)")
        return 0
    finally:
        _stop(proc)


if __name__ == "__main__":
    raise SystemExit(main())
