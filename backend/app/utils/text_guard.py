"""
============================================================
模块名: text_guard.py
作用: 文本**出口**卫生 —— 日志/回显里不许带未校验的控制字符
级别: L0 工业基线

Public API:
  strip_control_chars(text) -> str   控制字符与 ANSI 转义序列清零
  clip(text, limit) -> str           安全摘录(截断 + 单行化)
============================================================

设计思路:
  1. 为什么需要它:
     用户原文会进日志(``self.log(f"调度问题: {user_message[:50]}...")``)。
     而日志是**按行**读的 —— 用户在消息里塞一个 ``\\n`` 就能伪造出一行
     "[Agent:supervisor] 派单成功", 于是"日志显示发生过"与"日志显示没发生过"
     变成同一种东西, 排障时读到的可能是用户写的。
     ⇒ 出口必须单行化。
  2. 为什么连 ANSI 转义序列一起清:
     ``\\x1b[2J`` 能擦掉终端上的历史行 —— 比伪造日志行更阴。
     日志采集器多数按纯文本存, 留着它等于把控制权交给输入方。

  ⭐ 本模块**不改正文语义**: 只把不可见/可伪造的字符换成空格。
    业务文本里的换行也会被换成空格 —— 日志本来就该一行一条。
"""

import re

#: ASCII 控制字符 (含 \r \n \t) 与 DEL。
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

#: ANSI 转义序列 (颜色/清屏/光标移动)。
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def strip_control_chars(text: str) -> str:
    """把控制字符与 ANSI 转义序列替换成空格。

    ⚠️ 返回的是**新字符串**, 原串不变 —— 调用方可能还要用原文做别的事。
    ⚠️ 非字符串输入按 str() 兜底 —— 这是**日志出口**, 任何形态都不能让它抛
       (日志函数抛异常会把真正的故障盖掉)。
    """
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return text
    cleaned = _ANSI_ESCAPE_RE.sub(" ", text)
    return _CONTROL_CHARS_RE.sub(" ", cleaned)


def clip(text: str, limit: int) -> str:
    """日志用的安全摘录: 先单行化, 再截断。

    ⭐ 顺序不能反: 先截断的话, 截断点正好落在 ANSI 序列中间,
    反而会留下一截"能擦屏"的尾巴。
    """
    if limit <= 0:
        return ""
    return strip_control_chars(text)[:limit]
