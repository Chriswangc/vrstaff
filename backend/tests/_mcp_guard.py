"""
================================================================
_mcp_guard.py — 测试期「MCP stdio 子进程记账闸门」（批次 7-AD）
================================================================

事故形态（2026-10-24 全量实测）:

  第五路(扩展源召回) 与 agent 工具注册中心 都靠「扩展源清单」决定
  "要不要真跑扩展源"。
  ⚠️ 这段是**历史**: 第五路随切片 1 下线, extensions 表与它的种子随
  切片 2 · 2d 下线 ⇒ 清单的真身换成了**领域包**
  （`app.agent.tools.toolbinding.server_configs(pack)`）。
  但**症状不变**: 清单非空 ⇒ 建工具 / 启动期发现逐个真跑 ⇒ 每个拉起一个
  **stdio 子进程**（内置 4 个 demo MCP server 当时被 enabled=1 播种进
  extensions 表）。

  全量实测: 整个 `backend/tests` 共拉起 **108 次**子进程 ——
  其中 **70 次是「意外」**（6 个文件 / 17 条测试）,
  38 次是合法的（6 个"就是测 MCP"的文件）。

  症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
  ⇒ 光"改快它"没用: 缺的是**闸门**。任何一条新分支只要碰到检索层,
  就会静默地去真连外部依赖。

本模块提供三样东西:
  1. `install()` —— 会话级装一个「**记账 + 放行**」的探针, 打在第三方包
     `mcp.client.stdio.stdio_client` 上。
  2. `begin()` —— 逐用例的记账基线。
  3. `enforce()` —— 逐用例的裁决: 有子进程且没豁免 ⇒ 该用例**失败**。

⭐ 为什么探针打在**第三方包**上（而不是 `app.*`）:

  conftest 的 `_reset_app_modules` 每个用例前后把 sys.modules 里的
  `app` / `app.*` **整个清掉** ⇒ 打在 app.* 上的补丁活不过一个用例。
  2026-10-24 实测（7-AD 决定性实验）:
    [GATE] 补丁装上了 (<MagicMock>)
    [RESET] _reset_app_modules 把 app.* 清掉 ⇒ 模块对象被换掉
    [PROBE] 清单读取函数又变回真函数 ⇒ 补丁随**旧模块对象**一起被丢弃
  ⇒ 这就是"全局 autouse 闸门"失效的**精确机制**。
  而 `mcp.*` 不在清理范围 ⇒ 补丁**活得过整个会话**。

⭐ 为什么探针是「记账 + 放行」而不是「记账 + 抛异常」:

  6 个"就是测 MCP"的文件**必须**真起子进程 ⇒ 抛异常会把它们打坏
  ⇒ 探针只记账, 由 `enforce()` 在**用例报告阶段**裁决。
  （同 7-AB 的教训: 探针造成的红 ≠ 被测代码坏了 ⇒ 探针必须旁路。）

⭐ 为什么裁决落在**用例阶段**而不是全局统计:

  全局统计只能告诉你"这个套件起过 N 次子进程", 不能告诉你**是谁**。
  逐用例裁决 ⇒ 违规的那条用例**自己红**, 报错点直接指到元凶。

⭐ 为什么住在**独立模块**:

  变异注册表里会有直接改测试文件的变异 ⇒ 探针与被测对象同生共死,
  变异一旦顺手把它删掉, 变异就变成 no-op（打偏了）, 而那条变异反而
  "证明"了这条性质 —— 正是 7-X 实测踩过的坑。
  ⇒ 探针住在独立模块, 变异改不到它;
    「探针本身有效」由 tests/test_mcp_spawn_guard.py 的自检用例负责
    (它必须能变红)。
================================================================
"""

from __future__ import annotations

#: 豁免 marker 名 —— 「这个文件就是要真起 MCP 子进程」。
#: ⭐ 名字里必须有 "mcp": 豁免口的语义就是"允许真起子进程"。
EXEMPT_MARKER = "real_mcp"

#: 被探针包裹的目标。第三方包 ⇒ 不在 conftest 的 app.* 清理范围内。
SEAM_TARGET = "mcp.client.stdio.stdio_client"

#: 探针在包裹函数上打的标记（守卫据此断言"探针真的在位"）。
PROBE_MARKER = "__vrstaff_mcp_probe__"

#: 全部记账。
_CALLS: list[dict] = []

#: 会话级状态。
_STATE: dict = {
    "installed": False,
    "wrapper": None,  # 装上去的包裹函数
    "real": None,  # 真正的 stdio_client
    "skipped": None,  # 装不上时的原因（mcp 包没装等）
    "baseline": 0,  # 当前用例的记账基线
    "current": None,  # 当前用例的 nodeid
}


# ============================================================
# 记账
# ============================================================


def account(params=None, where: str = "") -> None:
    """记一笔"起过 MCP stdio 子进程"。

    ⭐ 探针与守卫的**自检**走同一个入口 ⇒ 自检查的就是生产上真的那条路。
    """
    _CALLS.append({"params": repr(params)[:200], "where": where})


def calls() -> list[dict]:
    """全部记账（副本）。"""
    return list(_CALLS)


def count() -> int:
    """记账总条数。"""
    return len(_CALLS)


# ============================================================
# 安装
# ============================================================


def install() -> bool:
    """会话级装探针。返回是否装上了。

    ⚠️ 幂等: 重复调用只装一次。
    ⚠️ `mcp` 包没装时**如实返回 False**（不假装装上了）——
      守卫会据此区分"探针坏了"与"环境里根本没有 mcp"。
    """
    if _STATE["installed"]:
        return True
    if _STATE["skipped"]:
        return False
    try:
        import mcp.client.stdio as mod
    except Exception as exc:  # noqa: BLE001 —— 环境问题，不是测试问题
        _STATE["skipped"] = f"mcp 包不可用: {exc}"
        return False
    real = getattr(mod, "stdio_client", None)
    if real is None:
        _STATE["skipped"] = "mcp.client.stdio 上没有 stdio_client"
        return False

    def _probing_stdio_client(params=None, *args, **kwargs):
        account(params, where=SEAM_TARGET)
        # ⚠️ 真身**调用时**才取（不是闭包捕获）⇒ 守卫的自检可以临时把它换成
        #   假实现, 从而在**不真起子进程**的前提下验证"记账 + 放行"整条链。
        # ⭐⭐ 真身槽**只在安装时捕获一次, 之后永不回填** ——
        #   回填会制造**自调用环**: 若另一个探针是"包着我们"装的
        #   (例: 离线审计探针在我们之后装 ⇒ 它记下的"原函数"就是我们),
        #   把真身槽指向它 ⇒ 我们 → 它 → 我们 ⇒ RecursionError。
        #   实测踩过: 一次实跑 10798 次假账 + 一片 RecursionError。
        return _STATE["real"](params, *args, **kwargs)

    setattr(_probing_stdio_client, PROBE_MARKER, True)
    mod.stdio_client = _probing_stdio_client
    _STATE["installed"] = True
    _STATE["wrapper"] = _probing_stdio_client
    _STATE["real"] = real
    return True


def installed() -> bool:
    """探针是否装上了。"""
    return bool(_STATE["installed"])


def skip_reason() -> str | None:
    """装不上的原因（装上了就是 None）。"""
    return _STATE["skipped"]


def begin(nodeid: str) -> None:
    """开一个新用例的账（记基线）。

    ⚠️ 必须在**用例开始前**调用 ⇒ 由 conftest 的 `pytest_runtest_setup`
    钩子调用（conftest 钩子先于 runner 建 fixture ⇒ 基线早于一切）。
    """
    _STATE["current"] = nodeid
    _STATE["baseline"] = len(_CALLS)


def delta() -> int:
    """当前用例起了几次子进程。"""
    return len(_CALLS) - _STATE["baseline"]


def forgive() -> None:
    """把**本用例**内的记账作废（基线推到当前计数）。

    ⭐ 只给「探针自检」用: 自检必须真的调一次包裹函数, 否则验不了
      "包裹函数确实会记账" ⇒ 但那一笔记账不该把自检自己判成违规。
    ⇒ 作废的是**基线**, 历史记录一条不少（`calls()` 仍能看到）。
    """
    _STATE["baseline"] = len(_CALLS)


def check(nodeid: str, exempt: bool) -> str | None:
    """裁决: 有子进程且没豁免 ⇒ 返回一条违规说明（None = 没问题）。

    ⚠️ 豁免判据由调用方给（pytest marker 的判定在 conftest 侧 ——
      本模块不认识 pytest 的 item 对象, 免得这个"独立模块"
      反过来依赖 pytest 的内部结构)。
    """
    n = delta()
    if n <= 0:
        return None
    if exempt:
        return None
    return violation_message(nodeid, n)


def violation_message(nodeid: str, n: int) -> str:
    """违规时给测试作者看的话。"""
    return (
        f"[mcp_guard] 本用例起了 {n} 次 MCP stdio 子进程, 但没有豁免。\n"
        f"  被测用例: {nodeid}\n"
        f"  症状: 只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。\n"
        f"  实测(2026-10-24): 整个 backend/tests 共拉起 108 次子进程, 其中 70 次是「意外」。\n"
        f"  最近几笔(起的是谁):\n{describe_params()}\n"
        f"  两条修法(选一条):\n"
        f"    ① 这个用例不需要真扩展源 ⇒ 在文件里加模块级闸门:\n"
        f"         from tests._hermetic import no_domain_servers\n"
        f"         @pytest.fixture(autouse=True)\n"
        f"         def _no_extension_sources():\n"
        f"             with no_domain_servers():\n"
        f"                 yield\n"
        f"    ② 这个用例就是要测 MCP ⇒ 整文件显式豁免:\n"
        f"         pytestmark = pytest.mark.real_mcp\n"
        f"  (豁免名必须在 pyproject.toml 的 markers 里登记; "
        f"白名单由 tests/test_extension_gate_guard.py 对账)"
    )


def describe_params() -> str:
    """把最近几笔记账的入参摘要出来（报错时给人看）。"""
    recent = _CALLS[-5:]
    out = []
    for c in recent:
        out.append(f"    - {c['params'][:120]}")
    return "\n".join(out) if out else "    (无)"
