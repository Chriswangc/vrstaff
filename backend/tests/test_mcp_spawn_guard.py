"""
================================================================
test_mcp_spawn_guard.py — MCP 子进程闸门的**运行时**守恒律
================================================================

背景 (2026-10-24 批次 7-AB / 7-AD 实测):

  第五路(扩展源召回) 与 agent 工具注册中心 都靠
  `app.modules.extensions.router.list_enabled()` 决定"要不要真跑扩展源",
  而 extensions 表被 `_ensure_extensions_table()` **播种了 4 个 enabled=1 的
  内置 demo MCP server** ⇒ 每次检索 / 每次员工节点建工具 ⇒ 逐个真跑
  ⇒ 每个拉起一个 **stdio 子进程**。

  全量实测: 整个 `backend/tests` 共拉起 **108 次**子进程 ——
  其中 **70 次是「意外」**(6 个文件 / 17 条测试), 38 次是合法的。

  症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
  ⇒ 光"改快它"没用: 缺的是**闸门**。

⭐ 闸门怎么装的（定稿版, 踩过一次坑才定下来的）:

  局部预防 + 全局检测
  ① 局部: 6 个「意外」文件各带一个**模块级** autouse 闸门
     (文件级 fixture 晚于 conftest 的 `_reset_app_modules`
      ⇒ 补丁打在**活着的**模块对象上; 实测 `list_enabled()` 返回空)。
  ② 全局: 会话级在**第三方包** `mcp.client.stdio.stdio_client` 上装
     「记账 + 放行」探针, 逐用例裁决(没豁免却起了子进程 ⇒ 该用例红)。
     第三方包不在 `_reset_app_modules` 的清理范围 ⇒ 装一次活全程。

  ⚠️ 第一版曾用 conftest 级 autouse 全局闸门 —— 实测**无效**:
     `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
     ⇒ 补丁装在**会被丢弃的模块实例**上 ⇒ 下一个用例模块对象被换掉,
     补丁随旧对象一起消失（实测证据见 test_extension_gate_guard.py 头注）。

⭐ 本文件是**运行时层**; 静态断言(局部闸门存在 / 豁免白名单对账)在
  `tests/test_extension_gate_guard.py`。
  ⚠️ 两者**必须分在不同文件**（7-AA 实测纪律）: 同一条变异会被同一文件里
  两条用例认领 ⇒ 覆盖矩阵的「一对一」判据就不成立了。

本文件钉住的不变量:

  1. ⭐ 探针**真的在位 + 真的记账 + 真的放行**
     (守恒律: 只钉"闸门的代码存在"不够 —— 有人可以让它装上但不生效。)

  2. ⭐ 裁决**真的分得清**豁免与不豁免
     (记账对了但裁决写反了 = 闸门形同虚设。)

  3. ⭐ marker 必须在 pyproject.toml **登记**
     (本仓库开了 --strict-markers ⇒ 没登记就是运行期报错。)

================================================================
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests import _mcp_guard

#: 仓库根（backend/ 的上一级）。
BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


# ============================================================
# 1. 守恒律: 探针真的在位 + 真的记账 + 真的放行
# ============================================================


def test_probe_installed_and_accounts():
    """⭐ 探针在位 + 包裹函数既**记账**又**放行**。

    ⭐ 为什么这条必须**动态**验（而不是静态看代码）:
      静态断言只能证明"代码里写了这么一段"; 有人可以把包裹函数改成
      直接 return、或把记账那行删掉 ⇒ 代码在、效果没了 ⇒ 静态断言照样绿。

    ⭐ 为什么**不真起子进程**:
      真起一次要 ~1.2s, 而且会让本用例自己被闸门判成违规。
      ⇒ 把探针的"真身"临时换成假实现 ⇒ 整条链（记账 + 放行）都能验,
        且**零**外部副作用。
    """
    if not _mcp_guard.installed():
        reason = _mcp_guard.skip_reason()
        if reason and "mcp 包不可用" in reason:
            pytest.skip(f"环境里没有 mcp 包, 本条无从验起: {reason}")
        pytest.fail(f"MCP 子进程探针**没装上**: {reason}")

    # (a) 行为判定: 把真身临时换成假实现, 然后调**接缝上现在那个**函数 ——
    #     我们的计数必须 +1。
    #     ⭐ 为什么不能只看"第三方包上那个名字是不是我们的函数":
    #       别的探针（例：离线审计用的 mcp_spawn_audit）也会包同一个第三方属性,
    #       谁后装谁占位 ⇒ 身份相等的判据在"有别的探针在场"时会误报失败。
    #     ⭐ 为什么"换真身"不会自调用环:
    #       真身槽只在**安装时**捕获一次, 之后永不回填 ⇒
    #       链永远是「别的探针 → 我们 → 原函数」或「我们 → 别的探针 → 原函数」,
    #       两头都不回头 ⇒ 无环（实测踩过: 回填真身槽造成 RecursionError）。
    before = _mcp_guard.count()
    called: list[object] = []
    original = _mcp_guard._STATE["real"]  # noqa: SLF001 —— 自检需要动内部状态
    try:
        _mcp_guard._STATE["real"] = (  # noqa: SLF001
            lambda params=None, *a, **k: called.append(params) or "fake"
        )
        import mcp.client.stdio as _mcp_stdio

        out = _mcp_stdio.stdio_client(params="SELFCHECK")
    finally:
        _mcp_guard._STATE["real"] = original  # noqa: SLF001
    # 自检自己那次记账不该把本用例判成违规
    _mcp_guard.forgive()

    assert _mcp_guard.count() == before + 1, (
        "接缝被调用了, 但探针**没有记账** —— 闸门装了也不会发现违规"
    )
    assert called, "包裹函数**没有放行**（真身没被调用）—— MCP 通路直接断了"
    assert out == "fake", "包裹函数的返回值不是真身给的"


# ============================================================
# 2. 守恒律: 裁决分得清豁免与不豁免
# ============================================================


def test_verdict_separates_exempt_from_unexempt(monkeypatch):
    """⭐ 记账对了还得**裁决对**: 不豁免 ⇒ 判违规; 豁免 ⇒ 放行。

    ⭐ 为什么单独成一条（而不是并进第 1 条）:
      7-AA 实测踩过「守恒律与静态断言混在一条用例」⇒ 一条变异会被两条用例
      认领 ⇒ 覆盖矩阵的「一对一」判据不成立。

    ⭐ 为什么这里**打桩计数**（monkeypatch `delta`）而不是真的去记一笔:
      本条只关心**裁决逻辑**; 计数是它的**前置**（由第 1 条守）。
      ⇒ 直接把计数打桩 ⇒ "探针不记账"那条变异只打红第 1 条, 不会连坐。

    ⭐⭐ 为什么打桩必须**限定在断言范围内**（用 `monkeypatch.context()`）:
      conftest 的裁决钩子在**用例体之后**读同一个 `delta()` ——
      若桩活到那时, 裁决会读到 1 ⇒ 把本用例误判成"违规"而红
      (实测踩过: 基线就红, 变异验证直接失去意义)。
    """
    nodeid = "tests/test_mcp_spawn_guard.py::fake-nodeid"
    with monkeypatch.context() as mp:
        mp.setattr(_mcp_guard, "delta", lambda: 1)

        msg = _mcp_guard.check(nodeid, exempt=False)
        assert msg is not None, "有子进程且**没豁免**却判成没问题 —— 闸门形同虚设"
        assert "real_mcp" in msg, "违规提示里必须告诉人怎么豁免"

        assert _mcp_guard.check(nodeid, exempt=True) is None, (
            "豁免的用例被判成违规 —— 6 个「就是测 MCP」的文件会全红"
        )


# ============================================================
# 3. marker 必须登记
# ============================================================


def test_marker_is_registered_in_pyproject():
    """⭐ `real_mcp` 必须在 pyproject.toml 的 markers 里登记。

    ⚠️ 本仓库开了 `--strict-markers` ⇒ 没登记就是运行期报
      "unknown mark" ⇒ 报错点离根因（登记漏了/改名了）很远。
    """
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8-sig")
    # ⚠️ 精确匹配 `"real_mcp:` —— 前缀匹配会让 `real_mcp_OFF:` 漏检。
    assert re.search(r'^\s*"real_mcp:', text, re.M), (
        'pyproject.toml 的 markers 里没有登记 "real_mcp" —— '
        "--strict-markers 下带这个 marker 的文件会直接报错"
    )
