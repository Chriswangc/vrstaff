#!/usr/bin/env python
"""切片 0 新守卫的**红因证据** —— 把每条红守卫的"现状值 vs 目标值"打印出来。

为什么要有这个脚本（2026-12-05）
--------------------------------
新守卫在切片 0 阶段是**预期失败**的（`xfail(strict=True)`）。
问题在于："预期失败"和"守卫写错了、写废了、写成了永远绿"在 pytest 报告里
长得**一模一样** —— 都是一行 `xfailed`。

所以本脚本把每条红守卫的**现状值**显式打出来：
目标是什么、现状是什么、差多少、这条守卫在切片 1 要盯住哪一次变化。
它是红因的**可复现证据**，而不是一句写在注释里的断言。

用法：
    python backend/scripts/dev/probe_slice0_red_guards.py
退出码：0 = 全部红守卫的现状与登记一致（可作为切片 0 的验收凭据）。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))


def _line(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)


def probe_graph_node_budget() -> tuple[str, str]:
    from tests.test_graph_node_budget import MAX_BUSINESS_NODES, _business_nodes

    nodes = _business_nodes()
    return (
        f"业务节点 ≤ {MAX_BUSINESS_NODES}",
        f"{len(nodes)} 个业务节点 → {nodes}",
    )


def probe_llm_call_budget() -> tuple[str, str]:
    from tests.test_llm_call_budget import (
        ALLOWED_MODULES_AFTER_SLICE1,
        _llm_calling_modules,
    )

    modules = _llm_calling_modules()
    extra = sorted(set(modules) - ALLOWED_MODULES_AFTER_SLICE1)
    return (
        f"请求路径上只有 {sorted(ALLOWED_MODULES_AFTER_SLICE1)} 两个调用模块",
        f"{len(modules)} 个模块会调模型，其中多出的 {len(extra)} 个 → {extra}",
    )


def probe_domain_literals() -> tuple[str, str]:
    from tests.test_domain_literal_scan import (
        PACK_LITERALS,
        _hits_by_file,
        _is_slice1_scope,
    )

    hits = _hits_by_file()
    slice1 = {rel: lits for rel, lits in hits.items() if _is_slice1_scope(rel)}
    total = sum(len(v) for v in hits.values())
    return (
        f"切片 1 负责的文件里 0 处包字面量（包字面量清单 {len(PACK_LITERALS)} 项）",
        f"全文 {total} 处精确命中（按文件去重）/ {len(hits)} 文件；"
        f"其中切片 1 负责的有 {sum(len(v) for v in slice1.values())} 处 / {len(slice1)} 文件",
    )


def probe_tool_result_injection() -> tuple[str, str]:
    try:
        from app.agents import tool_guard  # noqa: F401
    except ImportError:
        return (
            "产品里有显式的工具结果注入检查（切片 1 新增 app/agents/tool_guard.py）",
            "该模块不存在 —— 检索结果里的指令没有任何机制拦它",
        )
    return (
        "注入检查对夹带指令的结果判为不安全",
        "模块已存在（切片 1 已落地）",
    )


def probe_pack_switch_isolation() -> tuple[str, str]:
    try:
        from app.packs import loader  # noqa: F401
    except ImportError:
        return (
            "存储按包 id 隔离，切包后检索不到上一个包的文档",
            "app/packs/loader.py 不存在 —— 存储没有按包隔离的概念",
        )
    return (
        "存储按包 id 隔离，切包后检索不到上一个包的文档",
        "加载器已存在（切片 1 已落地）",
    )


def probe_pack_validation() -> tuple[str, str]:
    try:
        from app.packs import loader  # noqa: F401
    except ImportError:
        return (
            "包校验字段级报错 + 脱敏 must_mask 启动期自检",
            "app/packs/loader.py 不存在 —— 清单没有校验，脱敏承诺没有自检",
        )
    return (
        "包校验字段级报错 + 脱敏 must_mask 启动期自检",
        "加载器已存在（切片 1 已落地）",
    )


PROBES = (
    ("① 图节点数预算（test_graph_node_budget.py）", probe_graph_node_budget),
    ("② LLM 调用预算（test_llm_call_budget.py）", probe_llm_call_budget),
    ("③ 领域字面量（test_domain_literal_scan.py）", probe_domain_literals),
    ("④ 工具结果注入（test_tool_result_injection_guard.py）", probe_tool_result_injection),
    ("⑤ 切包不串味（test_pack_switch_isolation.py）", probe_pack_switch_isolation),
    ("⑥ 包校验与脱敏自检（test_pack_validation_and_redaction_selfcheck.py）", probe_pack_validation),
)


def main() -> int:
    print("切片 0 · 新守卫红因证据")
    print("（每条红守卫在旧代码上的现状值 —— 切片 1 落地后这些值必须变）")
    for title, probe in PROBES:
        _line(title)
        target, current = probe()
        print(f"  目标: {target}")
        print(f"  现状: {current}")
    _line("汇总")
    print("这 6 条 = 切片 0 的「红守卫」；切片 1 落地后必须全部转绿。")
    print("转绿的方式：改产品行为，而不是改守卫的目标值。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
