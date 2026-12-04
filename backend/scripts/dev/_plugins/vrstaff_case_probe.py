"""pytest 插件：把**失败用例的精确 nodeid** 落成 JSON（给变异验证脚本用）。

============================================================
为什么需要它（2026-10-24 实测）
============================================================

「这条变异打红了哪几条用例」必须**测出来**，而 pytest 的
``FAILED <nodeid>`` 那行**反解不出** nodeid —— 有三个独立的坑：

① **nodeid 里可能有空格**（参数化 id）
   实测：``FAILED test_probe.py::test_x[\\u62a5\\u9500\\u91d1\\u989d 5001 ...]``
   ⇒ 按 ``\\S+`` 切会**截断** ⇒ 抽出来的是残缺 nodeid ⇒ 拿它当
   命令行选择器**匹配 0 条** ⇒ 门禁静默失效。
   ⇒ 这不是"转义 unicode"的问题：``\\uXXXX`` **本来就是** nodeid 的
   真实形态（pytest 用 ``ascii_escaped`` 生成参数 id），实测
   ``--collect-only`` 打印的就是这个形态。

② **nodeid 里可能含 " - "**（参数化 id 里有短横线）
   实测：``FAILED test_probe.py::test_x[a - b dash] - AssertionError: ...``
   ⇒ 按 " - " 切 nodeid 与消息**分不开** ⇒ 有歧义。

③ **消息后缀时有时无**
   pytest 9.1.1 ``terminal.py::_get_line_with_reprcrash_message``：
   消息只有在**宽度够**时才附加（``_format_trimmed`` 宽度不够就返回
   ``None`` ⇒ 整段丢弃）⇒ 同一批失败用例的行形态**不一致**。

⇒ 唯一可靠的来源 = **report 对象**（``report.nodeid``）。
   实测：插件拿到的 nodeid 与 ``--collect-only`` 打印的**逐字一致**，
   且用它在命令行上**精确选中 1 条**（含带空格、带 " - " 的参数化 id）。

============================================================
用法
============================================================

由 ``scripts/dev/verify_e2e_catches_regressions.py`` 调用：

    PYTHONPATH=<backend>/scripts/dev/_plugins \\
    VRSTAFF_CASE_PROBE_OUT=<out.json> \\
    pytest -p vrstaff_case_probe ...

⚠️ **不设** ``VRSTAFF_CASE_PROBE_OUT`` 时本插件**完全惰性**
   （不写任何文件）⇒ 可以安全地被 ``-p`` 挂上。
"""

from __future__ import annotations

import json
import os

#: 本次运行里**失败**的用例 nodeid（按首次出现顺序，去重）
_FAILED: list[str] = []


def pytest_runtest_logreport(report) -> None:
    """pytest 每产出一个 report 就调一次 ⇒ 这里拿到的 nodeid 是**精确**的。

    ⚠️ 同一个用例可能在 ``call`` 与 ``teardown`` 两个阶段各失败一次
    ⇒ 必须**去重**，否则同一个用例被点名两次。
    """
    if not getattr(report, "failed", False):
        return
    nodeid = getattr(report, "nodeid", "") or ""
    if nodeid and nodeid not in _FAILED:
        _FAILED.append(nodeid)


def pytest_sessionfinish(session, exitstatus) -> None:
    """会话结束时把名单落盘（**惰性**：没给路径就什么都不做）。"""
    out = os.environ.get("VRSTAFF_CASE_PROBE_OUT")
    if not out:
        return
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(_FAILED, fh, ensure_ascii=False)
    except OSError:
        # ⚠️ 写不进去**不能**影响被测跑器的结论 ⇒ 静默失败。
        #   真正的兜底是"名单为空"这件事本身会被上游的覆盖度计数看见。
        pass


def failed_cases() -> list[str]:
    """当前这次运行里**失败**的用例 nodeid（只读副本）。"""
    return list(_FAILED)


def reset() -> None:
    """清空名单（**测试用** —— 名单是模块级状态, 不清会串到别的用例）。"""
    _FAILED.clear()
