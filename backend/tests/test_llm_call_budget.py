"""
================================================================
守卫: LLM 调用预算 —— 请求路径上不得有多余的模型调用点
================================================================
目标（规约决策 5 / ADR-0005）：典型问答 2 次 LLM 调用
（一次工具循环的模型步 + 一次作答），**不多不少**。

⭐ 为什么先钉"调用点"而不是"调用次数"
------------------------------------
"典型问答调用几次"是**动态**性质，要驱动整条请求链、喂对每一种响应形状
（意图结构化输出 / 实体结构化输出 / 派单工具调用 / 业务作答 / 融合合并）——
替身一旦喂错形状，测到的就是"替身对不对"，不是"架构调用数"。

而**"请求路径上有几个模块会调模型"**是**结构**性质：它不依赖任何替身，
也不依赖模型行为。调用点多 ⇒ 调用次数必然多；调用点收到 2 个 ⇒
典型问答就不可能超过 2 次（一次工具循环一步 + 一次作答）。

所以本守卫钉**结构**，切片 1 再补**动态**计数（那时内核只有一种响应形状，
替身可以很简单，测出来的就是真数字）。

两条守卫（互补）：
  A. 请求路径上的 LLM 调用模块只允许是内核那两个 —— 红，切片 1 转绿；
  B. 每个还在调模型的模块都登记了归属切片 —— 绿（现在就生效）。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REQUEST_PATH_DIRS = ("app/agents", "app/graph")

#: 会发起模型调用的函数名（工厂 + 封装器）
LLM_CALL_NAMES = frozenset({"get_llm", "chat_invoke", "chat_stream", "chat_astream"})

#: 切片 1 之后，请求路径上允许调模型的模块**只有**这两个：
#:   app/graph/kernel.py  —— agent 内核的模型步（工具循环）
#:   app/agents/history.py —— 历史压缩的一次性摘要调用
ALLOWED_MODULES_AFTER_SLICE1 = frozenset(
    {"app/graph/kernel.py", "app/agents/history.py"}
)

#: 仍在调模型的模块 → 归属切片（台账）
#:
#: ⭐ 切片 1 删掉的是"编排层"的调用点（意图/实体/派单/融合/诊断）；
#:    员工节点那套（employees / deep_employee）随身份档改造走，切片 2 收口。
LLM_MODULE_OWNERS: dict[str, int] = {
    "app/agents/business.py": 1,
    "app/agents/claim.py": 1,
    "app/agents/diagnostic.py": 1,
    "app/agents/employees.py": 2,
    "app/agents/deep_employee.py": 2,
    "app/agents/entity.py": 1,
    "app/agents/fusion.py": 1,
    "app/agents/general.py": 1,
    "app/agents/intent.py": 1,
    "app/agents/knowledge.py": 1,
    "app/agents/troubleshoot.py": 1,
    "app/graph/supervisor.py": 1,
}


def _llm_calling_modules() -> list[str]:
    """请求路径上会发起模型调用的模块（相对 backend 的 posix 路径）。"""
    modules: list[str] = []
    for rel_dir in REQUEST_PATH_DIRS:
        for path in sorted((BACKEND_ROOT / rel_dir).rglob("*.py")):
            rel_parts = path.relative_to(BACKEND_ROOT).parts
            if "learn" in rel_parts or "__pycache__" in rel_parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = None
                if isinstance(func, ast.Name):
                    name = func.id
                elif isinstance(func, ast.Attribute):
                    name = func.attr
                if name in LLM_CALL_NAMES:
                    modules.append(path.relative_to(BACKEND_ROOT).as_posix())
                    break
    return sorted(set(modules))


# ============================================================
# A. 请求路径上只剩内核那两个调用点（红 → 切片 1 转绿）
# ============================================================

@pytest.mark.xfail(
    strict=True,
    reason="切片 1：旧编排删除后转绿（现状 12 个 LLM 调用模块）",
)
def test_request_path_only_has_kernel_llm_call_sites() -> None:
    """请求路径上会调模型的模块，只允许是内核那两个。"""
    modules = _llm_calling_modules()
    extra = sorted(set(modules) - ALLOWED_MODULES_AFTER_SLICE1)
    assert not extra, (
        f"请求路径上还有 {len(extra)} 个模块会调模型: {extra} —— "
        "意图识别 / 实体抽取 / 派单 / 答案融合 都是编排层的多余调用，"
        "它们是本轮要消灭的东西"
    )


# ============================================================
# B. 台账：每个还在调模型的模块都登记了归属切片（现在就绿）
# ============================================================

def test_llm_calling_modules_have_an_owner() -> None:
    """⭐ 还在调模型的模块，必须在台账里登记归属切片。

    这条现在就生效：它不要求调用点消失（切片 1/2 的事），
    它要求"没人偷偷加了一个调模型的模块"。
    """
    modules = _llm_calling_modules()
    unregistered = [m for m in modules if m not in LLM_MODULE_OWNERS]
    assert not unregistered, (
        f"这些模块会调模型但没登记归属切片: {unregistered} —— "
        "新加一个会调模型的模块 = 多一次模型调用，"
        "请先在规约里说清楚它替掉了哪一次调用，再补进台账"
    )

    stale = [m for m in LLM_MODULE_OWNERS if m not in modules]
    assert not stale, (
        f"台账里这些模块已经不再调模型了（可能已删）: {stale} —— "
        "请从 LLM_MODULE_OWNERS 里摘掉，别让台账自己腐烂"
    )


def test_scanner_actually_finds_call_sites() -> None:
    """⭐ 自证：扫描口径没坏。"""
    modules = _llm_calling_modules()
    assert modules, (
        "一个 LLM 调用点都扫不到 —— 扫描口径坏了，这条守卫会永远绿"
    )
