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

    from scripts.dev.fake_llm_server import (
        DIAG_TRIGGER_TOKEN,
        HARNESS_KB_TOKEN,
        HARNESS_TICKET_TOKEN,
        KERNEL_DISPATCH_TOKEN,
        DEFAULT_SCRIPTS,
        FakeLLMServer,
        ScriptedToolCall,
    )

    # ⭐⭐ 浏览器级的**诊断剧本** (2026-11-23 加)
    #
    # 为什么放在**桥接**里, 而不是后端的 DEFAULT_SCRIPTS:
    #   DEFAULT_SCRIPTS 是 backend/tests_e2e 也在用的默认剧本 ⇒ 在那儿加东西会
    #   连带改变**后端 E2E** 的行为(那边不需要"强制走 kb_search")。
    #   ⇒ 浏览器级专属剧本只在这里加, 后端默认剧本一字不动。
    #
    # 这两条剧本各治一个病:
    #   ① knowledge_search —— 内核的 ReAct 循环**必须真的调一次知识库检索**
    #      (此前 e2e 的假 LLM 从不发 tool_call ⇒ 检索失败那条分支在浏览器层
    #      **一次都没被走到**(实测计数=0), 只有后端守卫测试撑着)。
    #   ② ask_user —— 让"要向用户取证"这件事由**剧本**(一次工具调用)决定,
    #      而不是由"模型恰好回了段带 [WAITING_FOR_USER_INPUT] 的自由文本"决定。
    #      ⇒ 追问的出现不再依赖模型措辞。
    #
    # ⚠️⚠️ **2026-12-08（切片 4 · 4-11）**: 这两条剧本原来调的是**旧编排的工具名**
    #   (`search_kb_tool` / `ask_user_tool`) —— 那两个工具**随切片 1 一起退役**,
    #   内核根本不绑定它们 ⇒ 假 LLM 发出的 tool_call **没人接** ⇒
    #   ⭐ **追问永远不会出现** (浏览器级 hitl 五条用例全红的真因;
    #     症状极像产品缺陷, 实际是**假 LLM 在喊一个不存在的工具**)。
    #   ⇒ 工具名改成**内核的真名** (`knowledge_search` / `ask_user`),
    #     入参名也跟着内核的 schema 走 (`query` / `question`)。
    #
    # ⚠️ advance_when_called=True: 两条工具要**连着调**(先检索、再取证),
    #   而假 LLM 的默认语义是"同一个工具被调过就收尾"(那条对员工工具循环是对的,
    #   所以默认值不能改) ⇒ 这里显式声明"往后找下一个剧本"。
    diagnostic_scripts = [
        ScriptedToolCall(
            tool_name="knowledge_search",
            args={"query": "服务启动报错 500 排查"},
            when_user_text_contains=DIAG_TRIGGER_TOKEN,
            advance_when_called=True,
        ),
        ScriptedToolCall(
            tool_name="ask_user",
            args={
                "question": (
                    "请补充故障发生时间段的**服务日志**片段, "
                    "以及最近一次**发布或配置变更**记录。"
                )
            },
            when_user_text_contains=DIAG_TRIGGER_TOKEN,
            advance_when_called=True,
        ),
    ]

    # ⭐⭐ 浏览器级专属：**工作者先检索再收尾**（切片 4 · 4-17 加）
    #
    # 为什么需要它:
    #   DEFAULT_SCRIPTS 里 `finish_step` 排在 `knowledge_search` **前面**
    #   ⇒ 工作者的请求**一定**先命中 `finish_step` ⇒ 工作者**从不检索**
    #   ⇒ 任务路径上**永远观察不到检索降级** ⇒ 任务卡上的「有降级」标记
    #     在**真实任务**上既没有数据、也没有人验过。
    # ⇒ 这里给「目标里带 KB 口令」的任务加一条**排最前**的检索剧本:
    #   调过一次之后 `advance_when_called` ⇒ 下一轮命中 `finish_step`
    #   ⇒ 这一步正常收尾（不会卡在工具循环里）。
    #
    # ⚠️ **条件化**: 没有口令的任务**行为一字不变** ⇒ 其它 e2e 不受影响。
    # ⚠️ **只在这一层加**: DEFAULT_SCRIPTS 是后端 E2E 也在用的 ⇒ 在那儿加会
    #   连带改变后端 E2E 的行为（那边不需要"强制走检索"）。
    worker_kb_scripts = [
        ScriptedToolCall(
            tool_name="knowledge_search",
            # ⭐ 查询用**固定串**：工作者的"用户文本"是整段目标 + 计划 + 笔记，
            #   塞进 query 会让检索参数变得又长又不确定 ⇒ 断言没法复现。
            args={"query": "报销流程"},
            when_user_text_contains=HARNESS_KB_TOKEN,
            advance_when_called=True,
        ),
    ]

    stats_path = os.environ.get("FAKE_LLM_STATS_FILE") or None
    server = FakeLLMServer(
        scripts=[*worker_kb_scripts, *diagnostic_scripts, *DEFAULT_SCRIPTS],
        stats_path=stats_path,
    ).start()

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
                    # ⭐⭐ 工单口令（2026-12-08 切片 4 · 4-11 补）
                    #   为什么浏览器级也要它: 唯一能产生 **EXTERNAL** 动作的是
                    #   IT 包自带的工单工具（EXTERNAL 档）⇒ 假 LLM 只有在**目标里
                    #   带这个口令**时才会调它 ⇒ 任务才会真的停在风险闸上
                    #   （`taskflow.spec.ts` 的「停在审批 → 批准 → 任务完成」）。
                    #   ⇒ 同样**只交一份**（Python 常量 → 端口文件 → globalSetup
                    #     → 环境变量 → 用例）⇒ 用例侧不复制口令。
                    "ticket_trigger": HARNESS_TICKET_TOKEN,
                    # ⭐⭐ 检索口令（切片 4 · 4-17 加）
                    #   浏览器级专属剧本「工作者先检索再收尾」的条件键 ——
                    #   没有它，任务路径上永远观察不到检索降级
                    #   ⇒ 任务卡的「有降级」标记没有数据可亮。
                    #   ⇒ 同样**只交一份**（Python 常量 → 端口文件 → globalSetup
                    #     → 环境变量 → 用例）⇒ 用例侧不复制口令。
                    "kb_trigger": HARNESS_KB_TOKEN,
                    # ⭐ S5：委派专家口令（`dispatch_to_agent` 的条件键）——
                    #   对话里「主管 → 专家」那条多智能体轨迹用例要往提问里塞它。
                    #   同样是**单一真相源**：Python 常量 → 端口文件 → globalSetup
                    #   → `E2E_DISPATCH_TRIGGER` → 用例（用例侧不手抄口令）。
                    "dispatch_trigger": KERNEL_DISPATCH_TOKEN,
                    # ⭐ 统计文件路径 —— 用例靠它读「KB_UNRELIABLE 计数」等证据。
                    "stats_path": stats_path,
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