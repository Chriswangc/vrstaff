"""
================================================================
测试: 再导出的名字必须仍然可从原模块 import
================================================================
背景 (2026-09-30 清理死代码时踩到):

批量跑 `ruff --select F401 --fix` 清未用导入时, 它把
`app/graph/router.py` 里的两个**再导出**删了:

    from app.graph.supervisor import build_supervisor_graph, route_after_intent,
                                         route_after_supervisor

这两个名字在 router.py **本体内没有调用** —— 本模块不路由, 它只构建图,
把函数原样转出去让调用方 import。但 F401 只看"本模块用没用", 不看
"有没有人从这里 import"。于是 6 条测试同时 ImportError。

**为什么这类破坏特别难发现**: 静态检查全绿(F401 修完更"干净"了),
ruff 也没意见; 只有真正 import 它的调用方才炸 —— 而那往往是另一个包
的测试, 与被改文件八竿子打不着。

通则: F401 报告"未使用导入"时, 先问一句
**"有没有人从**本模块**import 它"**。有 → 是再导出, 加 `# noqa: F401`
并写清理由; 没有 → 才可删。
================================================================
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROUTER_MODULE = "app.graph.router"


class TestReExportsSurvive:
    """这些名字必须在 router 模块上仍然可 import"""

    @pytest.mark.parametrize("name", ["route_after_intent", "route_after_supervisor"])
    def test_router_still_reexports_these(self, name):
        import importlib

        mod = importlib.import_module(ROUTER_MODULE)
        assert hasattr(mod, name), (
            f"{ROUTER_MODULE} 不再导出 {name} —— 调用方(含 test_graph_router.py)"
            "会 ImportError。若该函数确实废弃了, 请连同调用方一起改, 而不是"
            "让 ruff F401 静默删掉再导出"
        )

    def test_re_exports_are_marked_noqa(self):
        """再导出必须带 noqa, 否则下一次 `ruff --fix` 会再删一遍"""
        src = (Path(__file__).resolve().parent.parent / "app" / "graph" / "router.py").read_text(
            encoding="utf-8"
        )
        for name in ("route_after_intent", "route_after_supervisor"):
            for line in src.splitlines():
                if line.strip().startswith(name) and "noqa" not in line:
                    pytest.fail(
                        f"{name} 这一行没有 # noqa: F401 —— 下次 `ruff --fix` 会把它删掉, "
                        "重现 2026-09-30 的 ImportError"
                    )

    def test_the_functions_come_from_supervisor_not_router(self):
        """确认这是再导出(同源), 而不是 router 自己实现了一份"""
        from app.graph import router, supervisor

        assert router.route_after_intent is supervisor.route_after_intent
        assert router.route_after_supervisor is supervisor.route_after_supervisor
