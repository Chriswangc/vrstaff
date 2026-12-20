"""
================================================================
_hermetic.py — 测试期「不得真连外部依赖」的探针
================================================================

背景 (2026-10-24 实测, 批次 7-AB):

  `tests/test_permissions_semantics.py` 整跑 **61.65s**, 其中 ~55s 花在
  **拉起 4 个 MCP stdio 子进程**上 —— 每次检索都会走第五路(扩展源),
  而第五路会把「已启用的扩展源」逐个真跑一遍(内置 4 个 demo MCP server
  都被 enabled=1 播种进 extensions 表) ⇒ 每个 server 一次 stdio 子进程。
  同一个文件还顺手连了开发者**正在跑的** Milvus / Neo4j 容器。

  ⚠️ 这段是**历史**: 第五路(扩展源检索)随切片 1 下线, extensions 表与它的
  种子随切片 2 · 2d 下线 ⇒ 「扩展源清单」的真身换成了**领域包**
  （`app.agent.tools.toolbinding.server_configs(pack)`）⇒ 闸门换目标继续有效
  （`SEAM_PACK_SERVER_LIST` / `no_domain_servers`）。
  **症状不变**: 只写"改快它"没用, 缺的是**闸门**。

本模块提供三样东西:
  1. `hermetic(label, seams=...)` —— 上下文管理器: 在指定接缝上装探针。
     探针**先记账再抛异常**。
  2. `SEAM_*` 常量 —— 接缝登记表(改接缝只改这一处)。
  3. `HermeticReport` —— 记账单(调用方断言"一次外部访问都没发生")。

⭐ 为什么"记账"比"抛异常"更重要:
  产品里的降级路径大量 `except Exception: return None`
  —— 探针抛的异常会被它们安静地吃掉, 于是"探针装上了"却"什么都没发现"。
  记账 + 调用方断言 ⇒ 吞掉也不掉。

⭐ 为什么探针住在**独立模块**而不是被守护的测试文件里:
  变异注册表里会有直接改那个测试文件的变异 ⇒ 探针与被测对象同生共死,
  变异一旦顺手把它删掉, 变异就变成 no-op(打偏了), 而那条变异反而
  "证明"了这条性质 —— 正是 7-X 实测踩过的坑。
  ⇒ 探针住在独立模块, 变异改不到它;
    「探针本身有效」由 tests/test_no_external_calls_in_tests_guard.py
    的自检用例负责(它必须能变红)。

⚠️ 装探针的位置必须活得过 conftest 的模块清理:
  backend/tests/conftest.py::_reset_app_modules 每个用例前后把 sys.modules
  里的 app.* **整个清掉** ⇒ 打在 app.* 上的 patch 会在下一个用例失效。
  ⇒ 探针在**用例内**装(不是 conftest 级 autouse), 且装的是
    "用例执行期间才会 import 的模块" ⇒ 活到用例结束。

⚠️ 接缝名与目标路径必须**一一对应**: 探针装错目标 = 探针装了个寂寞。
  ⇒ 守卫 tests/test_no_external_calls_in_tests_guard.py 会核对
    「登记表里的每个接缝在探针装上后确实被拦住」(自检)。
================================================================
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from unittest.mock import patch

# ============================================================
# 接缝登记表 —— 唯一的真相源
# ============================================================

#: 诊断工具的 KB 检索: app/agents/diagnostic_tools.py::_kb_search 在**函数体内**
#: `from app.knowledge.retrieval.graph_rag import hybrid_retrieve` ⇒ 打模块属性才拦得住。
SEAM_DIAGNOSTIC_RETRIEVAL = "diagnostic_retrieval"

#: 诊断 Agent 的 LLM 出口: app/agents/diagnostic.py 模块级 `from app.utils.llm import get_llm`
SEAM_DIAGNOSTIC_LLM = "diagnostic_llm"

#: ⭐ 切片 2 (2d): 「扩展源清单」的真身从 **extensions 表**搬到了**领域包**:
#:   清单 = `app.agent.tools.toolbinding.server_configs(pack)` 返回的那些 server。
#:   清单非空 ⇒ 建工具 / 启动期发现时逐个拉起 MCP stdio 子进程(实测每个 ~2.5s)。
#:
#: ⚠️ 旧目标 `app.modules.extensions.router.list_enabled` 随**第五路扩展源检索**(切片 1)
#:   与**数据库种子**(切片 2 · 2d)一起下线 ⇒ 接缝必须换目标,
#:   否则 `patch()` 直接 AttributeError —— 测试期"不许起子进程"的闸门失效。
SEAM_PACK_SERVER_LIST = "pack_server_list"

#: MCP stdio 子进程(第三方包, 不在 app.* 清理范围内 ⇒ 补丁活得过用例)
SEAM_MCP_STDIO = "mcp_stdio"

#: 任何出站 HTTP(LLM / WeKnora / MCP SSE)
SEAM_HTTP_SEND = "http_send"

#: 接缝名 → 要 patch 的目标路径(mock.patch 的字符串形式)
_SEAM_TARGETS: dict[str, tuple[str, ...]] = {
    SEAM_DIAGNOSTIC_RETRIEVAL: ("app.knowledge.retrieval.graph_rag.hybrid_retrieve",),
    SEAM_DIAGNOSTIC_LLM: ("app.agents.diagnostic.get_llm",),
    SEAM_PACK_SERVER_LIST: ("app.agent.tools.toolbinding.server_configs",),
    SEAM_MCP_STDIO: ("mcp.client.stdio.stdio_client",),
    SEAM_HTTP_SEND: ("httpx.Client.send", "httpx.AsyncClient.send"),
}


class ExternalCallBlocked(RuntimeError):
    """探针拦下的外部访问。"""


@dataclass
class HermeticReport:
    """记账单。调用方断言 `report.attempts` 为空 ⇒ 本用例一次外部访问都没发生。"""

    label: str
    attempts: list[str] = field(default_factory=list)
    installed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def record(self, seam: str) -> None:
        self.attempts.append(seam)

    @property
    def clean(self) -> bool:
        return not self.attempts

    def summary(self) -> str:
        return (
            f"[hermetic:{self.label}] 本用例发生了 {len(self.attempts)} 次外部访问: "
            f"{self.attempts}\n"
            f"  已装接缝: {self.installed}"
            + (f"  跳过(依赖缺失): {self.skipped}" if self.skipped else "")
        )


def _tripwire(report: HermeticReport, seam: str):
    """造一个"记账 + 抛异常"的替身。

    ⚠️ 记账发生在抛异常**之前** —— 上层那些 `except Exception: return None`
    会把异常吃掉, 但账已经记下了 ⇒ 吞掉也不掉。
    """

    def _blocked(*args, **kwargs):  # noqa: ANN002, ANN003
        report.record(seam)
        raise ExternalCallBlocked(f"[hermetic:{report.label}] 外部接缝 {seam} 被触发")

    return _blocked


@contextlib.contextmanager
def hermetic(label: str, seams: Sequence[str] = ()):
    """在指定接缝上装探针, 退出时**不**自动断言。

    ⚠️ 为什么由调用方断言(而不是这里断言):
      探针装在**被守护的测试文件**里时, 断言也必须落在**同一个用例**里
      ⇒ 一条变异只会打红一条用例 ⇒ 覆盖矩阵的「一对一」判据成立。
      (7-AA 实测: 守恒律用例与静态断言必须分在不同文件, 否则一条变异
       会被同一文件里两条用例认领。)
    """
    report = HermeticReport(label=label)
    stack = contextlib.ExitStack()
    try:
        for seam in seams:
            targets = _SEAM_TARGETS.get(seam)
            if targets is None:
                raise KeyError(f"未知接缝 {seam!r}; 登记表里有: {sorted(_SEAM_TARGETS)}")
            _ok = True
            for target in targets:
                try:
                    stack.enter_context(patch(target, new=_tripwire(report, seam)))
                except (ImportError, ModuleNotFoundError):
                    # 依赖没装(如 mcp 包) ⇒ 这条接缝装不上, 如实记账而不是假装装了
                    report.skipped.append(f"{seam}→{target}")
                    _ok = False
            if _ok:
                report.installed.append(seam)
        yield report
    finally:
        stack.close()


def no_domain_servers():
    """把「领域 server 清单」替身成**空的** ⇒ 测试期不起 MCP stdio 子进程。

    ⭐ 切片 2 (2d) 之后清单的真身是**领域包**:
      `app.agent.tools.toolbinding.server_configs(pack)` 返回包里声明的 server;
      清单非空 ⇒ 建工具 / 启动期发现会逐个真跑一遍 ⇒ 每个拉起一个
      **stdio 子进程**(实测每个 ~1.7s; 2026-10-24 全量实测:
      整个 backend/tests 套件共拉起 **125 次**)。

    ⭐ 为什么单独抽出来(而不是每个文件各写一行 patch):
      ① 一处定义 ⇒ 改接缝只改这一处;
      ② 变异注册表能**精确**把某一处调用摘掉(改这一行 ⇒ 文件仍能编译);
      ③ 后续收口别的文件时是一行 import + 一行 with。

    ⚠️ 语义: "这个包没声明任何 server" —— 不是"server 坏了"。
    ⚠️ 旧名 `no_extensions` 随 extensions 表与数据库种子一起下线:
      那条接缝守的是**第五路扩展源检索**(切片 1 已下线) ⇒ 留名会让人
      以为还有第五路。名字改成它现在真正守的东西。
    """
    return patch("app.agent.tools.toolbinding.server_configs", return_value=[])
