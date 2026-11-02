"""
================================================================
脚本名: fake_llm_bridge.py — 给 Playwright globalSetup 用的假 LLM 桥接
================================================================

为什么需要这个桥:
  frontend/e2e/globalSetup.ts 是 Node 进程, 而假 LLM 是 Python 写的
  (backend/scripts/dev/fake_llm_server.py)。Node **不能 import .py** ——
  之前 `await import(pathToFileUrl('...fake_llm_server.py').href)` 实测
  报 "Cannot find package 'undefined'"。

  与其让 Node 去加载 Python, 不如**反过来**: 起一个 Python 子进程跑假 LLM,
  把它监听的端口写进一个临时文件, Node 读回来即可。拓扑因此和
  backend/tests_e2e 完全一致(跨进程 HTTP), 不是同进程共享内存。

启动方式:
    python fake_llm_bridge.py            # 端口写进 FAKE_LLM_PORT_FILE 指定的文件
    python fake_llm_bridge.py --port 18099

设计沿用 fake_llm_server.py 本身, 不重复实现一套 ——
"同一件事有两份真相源" 是本项目反复踩的坑(见 AGENTS.md §D: 身份第二真相源)。
================================================================
"""

import argparse
import json
import os
import signal
import sys
from pathlib import Path

# ⭐ 必须把 backend 根放进 sys.path, 否则 `from scripts.dev.fake_llm_server import`
#    找不到 —— 桥接脚本在 frontend/e2e/ 下。
#    ⚠️ 路径算错过一次: `parents[0]` 是 frontend/e2e, `parents[1]` 是 **frontend**,
#    backend 其实是 `parents[2]`。当时父目录被插进 sys.path, 于是
#    `scripts.dev` 找不到(报错 ModuleNotFoundError: No module named 'scripts.dev')。
#    现在从 __file__ 出发显式定位 backend: <repo>/backend。
BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description="假 LLM 桥接(PPlaywright 用)")
    ap.add_argument("--port", type=int, default=0, help="0 = 随机空闲端口")
    args = ap.parse_args()

    from scripts.dev.fake_llm_server import DIAG_TRIGGER_TOKEN, FakeLLMServer

    server = FakeLLMServer(port=args.port).start()

    # 把 base_url 写给 Node —— 这是两个进程之间唯一的契约
    # ⭐⭐ 同时把**排障触发口令**一起交出去: 它是假 LLM 侧的条件剧本键,
    #   而用例侧(TS)要往提问里塞同一个口令 —— 两边各写一份就是**第二真相源**,
    #   改了一边就会静默失配(症状: 追问永远不出现, 看起来像产品缺陷)。
    #   ⇒ 单一真相源 = Python 常量 → 端口文件 → globalSetup → 环境变量 → 用例。
    port_file = os.environ.get("FAKE_LLM_PORT_FILE")
    if port_file:
        Path(port_file).write_text(
            json.dumps(
                {
                    "base_url": server.base_url,
                    "port": server.port,
                    "diag_trigger": DIAG_TRIGGER_TOKEN,
                }
            ),
            encoding="utf-8",
        )

    print(f"[fake-llm-bridge] 监听 {server.base_url}", flush=True)

    def _shutdown(*_a):
        server.stop()
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    # 阻塞主线程(serve_forever 在 daemon 线程里跑)
    try:
        import time

        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())