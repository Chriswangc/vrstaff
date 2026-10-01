"""canary 已被置空（无 BOM 纯 UTF-8）。

原先这里放着一个刻意绕开 ActionBus 直调 ``call_mcp_tool`` 的假模块, 用来
证明 ``tests/actions/test_exit_point_guard.py`` 真的会红(它确实红了)。
验证完成后本该删除, 但本机 ``mavis-trash`` 不可用且安全策略禁止任何替代
删除手段, 因此改为置空 —— 对守卫而言等价(空模块里没有旁路), 留下说明等
手动删除。

顺带记一笔: 置空时若用 PowerShell ``Set-Content -Encoding UTF8`` 写入, 会
带上 BOM, 而 ``ast.parse`` 对 BOM 直接 SyntaxError —— 于是守卫报的错是
"某个文件解析不了", 而不是它真正该报的东西。守卫自身对解析失败必须给出
明确诊断, 见 test_exit_point_guard 里对应的处理。

删除方式: 直接删掉本文件即可, 不影响任何功能。
"""
