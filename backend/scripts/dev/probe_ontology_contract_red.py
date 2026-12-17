#!/usr/bin/env python
"""「L2 本体契约」守卫的**自证红**探针（S2）。

纪律：每条新守卫必须证明自己能红（退出码 4 = 没跑到 = 失败）。
本探针在**隔离副本**里变异契约/模块/工具脚本，跑对应用例必须失败：

  1. 把冲突对齐 `temp_unit_scada_to_ops` 标成 equivalent ⇒ 独立闸门用例必须红；
  2. 约束 forbid_actions 塞入不存在的动作 ⇒ 引用完整性用例必须红；
  3. `rules.py` 引入数据库 import ⇒ 纯函数零 I/O 用例必须红；
  4. `service.py` 引入 AO 客户端 import ⇒ 运行时只读契约用例必须红；
  5. 随包工具 import `app.*` ⇒ 自足边界用例必须红。

用法：
    python backend/scripts/dev/probe_ontology_contract_red.py
退出码：0 = 每条变异都成功变红过一次。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

GUARD_REL = "backend/tests/test_ontology_contract_guard.py"
GUARD_FILE = "tests/test_ontology_contract_guard.py"

MUTATIONS = [
    (
        "冲突对齐被标成 equivalent（独立闸门）",
        "packs/equipment_ops/ontology.yaml",
        [(
            '    type: conversion\n    condition: "K - 273.15"',
            '    type: equivalent\n    condition: "K - 273.15"',
        )],
        "test_shipped_alignments_respect_equivalent_gate",
    ),
    (
        "约束 forbid_actions 引用不存在的动作",
        "packs/equipment_ops/ontology.yaml",
        [(
            "      forbid_actions: [set_load, continue_run, restore_to_service]",
            "      forbid_actions: [set_load, ghost_action]",
        )],
        "test_shipped_contract_has_no_broken_references",
    ),
    (
        "rules.py 引入数据库 import（破坏纯函数）",
        "backend/app/ontology/rules.py",
        [(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nimport app.data.db  # probe mutation\n",
        )],
        "test_rules_and_alignment_are_pure_no_io",
    ),
    (
        "service.py 引入 AO 客户端（破坏运行时不连 AO）",
        "backend/app/ontology/service.py",
        [(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nfrom app.ontology.client import AoClient  # probe mutation\n",
        )],
        "test_runtime_contract_chain_does_not_reach_ao",
    ),
    (
        "随包工具 import app.*（破坏自足边界）",
        "packs/equipment_ops/tools/ontology_server.py",
        [(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nimport app.ontology.service  # probe mutation\n",
        )],
        "test_pack_tool_scripts_are_self_contained",
    ),
]


def _make_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="ontology_contract_red_"))
    (tmp / "backend").mkdir()
    shutil.copytree(
        BACKEND_ROOT / "app",
        tmp / "backend" / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (tmp / "backend" / "tests").mkdir()
    shutil.copy2(REPO_ROOT / GUARD_REL, tmp / GUARD_REL)
    shutil.copytree(
        REPO_ROOT / "packs" / "equipment_ops",
        tmp / "packs" / "equipment_ops",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return tmp


def _run(node: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{GUARD_FILE}::{node}",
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


def main() -> int:
    failures: list[str] = []
    for name, target, replacements, node in MUTATIONS:
        tmp = _make_copy()
        try:
            path = tmp / target
            text = path.read_text(encoding="utf-8")
            hit = True
            for old, new in replacements:
                if old not in text:
                    failures.append(f"{name}: 锚点未命中: {old[:60]!r}")
                    hit = False
                    break
                text = text.replace(old, new, 1)
            if not hit:
                continue
            path.write_bytes(text.encode("utf-8"))
            code, out = _run(node, tmp / "backend")
            if code == 0:
                failures.append(f"{name}: 守卫没有变红（exit=0）")
            elif code == 4:
                failures.append(f"{name}: 假红（exit=4 no tests ran）: {out[-300:]}")
            else:
                print(f"[OK] {name} → 守卫变红 (exit={code})")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        for f in failures:
            print(f"[FAIL] {f}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
