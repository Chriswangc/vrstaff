"""
================================================================
模块名: app/loop_policy.py
作用: Windows 事件循环策略引导 —— 让 psycopg3 的**异步**驱动能跑起来
级别: 切片 5 · 存储层迁移（PG 接入的前置条件）
对应 SPEC: 切片 5 计划 §切片 5.4（checkpointer 用 psycopg 异步池）
设计思路:
  1. ⭐ 为什么需要这个模块?
     → psycopg3 的**异步**驱动在 Windows 上**不支持 ProactorEventLoop**
       （原话: "Psycopg cannot use the 'ProactorEventLoop' to run in async mode"）,
       而 uvicorn 0.53 在 Windows 上**主动选 Proactor**
       （uvicorn/loops/asyncio.py: win32 且不需要 subprocess → Proactor）。
       ⇒ 两者相撞 ⇒ 异步池建不起来 ⇒ "checkpointer 迁 PG"这条路在
         Windows 上直接不通（实测: 连的是 Proactor ⇒
         pool initialization incomplete after 30.0 sec, 一条连接都没建起来）。
     ⇒ 显式给 uvicorn 一个 **Selector** loop factory, 并在进程入口把
       事件循环策略也切到 Selector（覆盖 TestClient / asyncio.run / 脚本）。
  2. 为什么"策略"和"factory"两条路都得管?
     → 策略只影响"没有显式指定 loop"的路径（asyncio.run / TestClient）;
       uvicorn 走的是 **loop factory**, 它不看策略 ⇒ 两条路都得设。
  3. ⭐⭐ 为什么这个模块**不在** app/storage/ 底下?
     → `app/storage/__init__.py` 会 import `app.storage.pool` ⇒ 它会 import
       `app.config` ⇒ **settings 会在 import 期被快照**。
     ⇒ 而 `scripts/dev/run_pack_golden.py` 这类脚本的纪律是
       「**先设 env，再 import app**」（settings 是 import 期快照）:
       它要在**假 LLM 的 base url 写进 env 之后**才让 app 被 import。
       ⇒ 若脚本为了切策略去 import `app.storage.loop` ⇒ 提前把 config 拉进来
       ⇒ settings 快照里仍是**真供应商的 base url** ⇒ 离线档打真端点
       （实测: 401 "login fail: Please carry the API secret key"）⇒
       **静默地从"离线档"变成"真模型档"**（还烧 token）。
     ⇒ 所以这个模块必须**不依赖任何 app.* 子包**（app/__init__.py 是空的 ⇒
       `from app.loop_policy import ...` 不会拉进 config）。
  4. 为什么非 Windows 平台不干预?
     → Linux 的默认就是 Selector（或 uvloop）⇒ 什么都不用做。
抽象映射:
  selector_loop_factory  ≈  uvicorn 的 loop="asyncio" 在 Windows 上的替代品
运行方式:
  # app/main.py
  uvicorn.run(app, loop="app.storage.loop:selector_loop_factory")
================================================================
"""

from __future__ import annotations

import asyncio
import sys


def ensure_selector_loop_policy() -> bool:
    """在 Windows 上把事件循环策略切成 Selector（幂等）。

    返回 True = 本次真的切了（便于调用方打日志）。

    ⚠️ 必须**在事件循环创建之前**调用 —— 策略对已建好的 loop 无效。
    """
    if sys.platform != "win32":
        return False
    current = asyncio.get_event_loop_policy()
    if isinstance(current, asyncio.WindowsSelectorEventLoopPolicy):
        return False
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return True
