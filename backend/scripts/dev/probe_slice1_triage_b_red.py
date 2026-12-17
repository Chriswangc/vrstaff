#!/usr/bin/env python
"""切片 1 桶 B（测试分诊）迁移守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 B 把 12 个旧测试文件分诊处置：8 个整文件随功能同生共死地删掉，
4 个的不变量改写移植成新守卫（`backend/tests/kernel/` 下 4 个文件）。
本脚本对**移植出来的守卫**做真实变异：改产品代码 → 跑那条守卫 →
必须变红 → 还原 → 记录红因。

两种运行模式
------------
* **默认（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。
* **`--isolated`（隔离副本）**：把 `app/` + `tests/` + 根 `pyproject.toml`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  适合"主会话正在并行跑测试"的时候用。

用法：
    python backend/scripts/dev/probe_slice1_triage_b_red.py [--isolated]
退出码：0 = 每条守卫都成功变红过一次（变异已还原 / 副本已删除）。

⚠️ 运行前请确认**没有别的 pytest 在跑**（就地模式；隔离模式无此限制）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 每条变异：(名称, 目标文件(相对 backend), 原文片段, 替换片段, 期望变红的守卫)
MUTATIONS = [
    (
        "节点入口用下标赋值写了一个未声明的 state 键",
        "app/agent/kernel/graph.py",
        '        "added_notice_ids": added_notice_ids,\n    }\n',
        '        "added_notice_ids": added_notice_ids,\n    }\n'
        '    result["probe_undeclared_key"] = 1\n',
        "tests/kernel/test_state_declared_keys_guard.py::test_node_entry_returns_only_declared_keys",
    ),
    (
        "schema 里声明了一个谁都不写的键（永远读到空值）",
        "app/agent/kernel/state.py",
        "    added_notice_ids: list[str]\n",
        "    added_notice_ids: list[str]\n    probe_orphan_key: str\n",
        "tests/kernel/test_state_declared_keys_guard.py::test_every_declared_key_is_initialized_or_produced",
    ),
    (
        "同步/异步共用同一张图（异步路径拿到裸图）",
        "app/agent/kernel/router.py",
        "        cp = await get_checkpointer()\n        _graph_async = build_kernel_graph(checkpointer=cp)\n",
        "        cp = await get_checkpointer()\n        _graph_async = get_kernel_graph()\n",
        "tests/kernel/test_kernel_router_cache_separation.py::test_sync_first_async_still_gets_checkpointer",
    ),
    (
        "生产图不挂 checkpointer（多轮记忆静默失效）",
        "app/agent/kernel/router.py",
        "        _graph_async = build_kernel_graph(checkpointer=cp)\n",
        "        _graph_async = build_kernel_graph()\n",
        "tests/kernel/test_kernel_thread_memory.py::test_same_thread_remembers_the_previous_turn",
    ),
    (
        "节点名在 add_node 里被写死（长出第二份清单）",
        "app/agent/kernel/graph.py",
        "    g.add_node(NODE_AGENT, agent_node)\n",
        '    g.add_node("agent", agent_node)\n',
        "tests/kernel/test_kernel_node_registry_guard.py::test_add_node_references_the_constants_not_literals",
    ),
]


def _run(test_path: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            test_path,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_triage_b_"))
    (tmp / "backend").mkdir()
    shutil.copytree(
        BACKEND_ROOT / "app",
        tmp / "backend" / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        BACKEND_ROOT / "tests",
        tmp / "backend" / "tests",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）——
    #   不复制它，副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 6) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ 为什么必须重试（2026-12-06 全量跑探针实测踩到）:
       Windows 上偶发 `OSError: [Errno 22] Invalid argument` —— 写产品的
       `.py` 文件时正好被并行进程/杀软扫到, 文件句柄短暂不可用。
       ⇒ **一次失败就把产品文件留在"被变异"的状态**（实测: 探针直接崩在
         写文件那一步 ⇒ 变异态留在工作树里 ⇒ 后续所有测试都在测一个
         被改坏的产品 ⇒ 症状是"莫名其妙的一堆红"）。
       ⇒ 写文件必须**重试到成功**; 重试到头还失败才是**致命**错误。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="在临时副本里变异与运行（工作树一个字节都不动）",
    )
    args = parser.parse_args()

    failures: list[str] = []
    print("=" * 72)
    print("桶 B 迁移守卫自证红探针（每条守卫都必须真的变红一次）")
    print(f"模式: {'隔离副本' if args.isolated else '就地变异'}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.isolated:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root
    else:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT

    try:
        for name, rel_path, old, new, test_path in MUTATIONS:
            path = root / rel_path
            # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成 '\r\n'，
            #   于是"还原"之后文件内容一样、行尾却变了 —— 工作区凭空多出一堆 diff。
            original = path.read_bytes()
            if old.encode("utf-8") not in original:
                failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                print(f"[SKIP] {name} —— 锚点没找到")
                continue
            try:
                _write_bytes_retry(path, original.replace(old.encode("utf-8"), new.encode("utf-8"), 1))
                code, out = _run(test_path, cwd)
            finally:
                _write_bytes_retry(path, original)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {test_path}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(MUTATIONS)} 条桶 B 迁移守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
