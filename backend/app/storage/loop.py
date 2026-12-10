"""
================================================================
模块名: app/storage/loop.py
作用: uvicorn 的 **Selector loop factory**（Windows 上让 psycopg3 异步驱动能跑）
级别: 切片 5.1 · 基建（PG 接入的前置条件）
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
     ⇒ 显式给 uvicorn 一个 **Selector** loop factory。
  2. 为什么"策略"和"factory"两条路都得管?
     → 策略只影响"没有显式指定 loop"的路径（asyncio.run / TestClient）;
       uvicorn 走的是 **loop factory**, 它不看策略 ⇒ 两条路都得设。
     ⇒ **策略**那半在 `app/loop_policy.py`（那里说明了为什么它必须**独立于
       app.storage 包** —— 否则会提前 import app.config ⇒ settings 在 import
       期被快照 ⇒ 离线评测档会打真供应商端点）。
  3. 为什么不在 pool.py 里顺手切?
     → 策略**必须在事件循环创建之前**设好; 而 pool.py 是在事件循环里
       被调用的（太晚）⇒ 只能放在进程入口（app/main.py / conftest / 脚本）。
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

#: ⭐ 策略那半在独立模块里（见 app/loop_policy.py 的 docstring 第 3 条:
#:   放在 app/storage 包下会让 import 它的人**提前** import app.config
#:   ⇒ settings 在 import 期被快照 ⇒ 离线档打真端点）。
from app.loop_policy import ensure_selector_loop_policy

__all__ = ["ensure_selector_loop_policy", "selector_loop_factory"]


def selector_loop_factory(use_subprocess: bool = False) -> asyncio.AbstractEventLoop:
    """uvicorn 的 loop factory。

    ⚠️ 签名必须带 `use_subprocess` —— uvicorn 0.53 用**关键字**调用它
       （config.py::get_loop_factory → loop_factory(use_subprocess=...)）。
       少这个参数 ⇒ TypeError ⇒ 服务起不来。
    """
    return asyncio.SelectorEventLoop()
