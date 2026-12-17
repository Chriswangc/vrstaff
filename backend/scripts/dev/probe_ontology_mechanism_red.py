#!/usr/bin/env python
"""「本体契约 ⇄ 机理规则」一致性守卫的**自证红**探针（S3）。

纪律：每条新守卫必须证明自己能红（退出码 4 = 没跑到 = 失败）。
本探针在**隔离副本**里变异契约 / 机理规则 / 模块 / 工具脚本，跑对应用例必须失败：

  1. 约束的 mechanism_ref 指向不存在的机制 ⇒ 跨文件引用守卫红；
  2. 故障树 actions 塞入不存在的动作 ⇒ 跨文件引用守卫红；
  3. 机理规则 evidence 指向不存在的文档 ⇒ 证据出处守卫红；
  4. 联锁条件变量漂移成 `temp_c`（不在 scope 属性里）⇒ 条件变量守卫红；
  5. 机理规则里塞入非法表达式（`__import__`）⇒ 解析守卫红；
  6. `mechanism_server.py` import `app.*` ⇒ 自足守卫红；
  7. `app/knowledge/mechanism.py` import `app.data.db` ⇒ 纯函数守卫红。

用法：
    python backend/scripts/dev/probe_ontology_mechanism_red.py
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

GUARD_REL = "backend/tests/test_ontology_mechanism_guard.py"
GUARD_FILE = "tests/test_ontology_mechanism_guard.py"

MUTATIONS = [
    (
        "约束 mechanism_ref 指向不存在的机制",
        "packs/equipment_ops/ontology.yaml",
        [("    mechanism_ref: temp_high", "    mechanism_ref: ghost_mech")],
        "test_cross_file_references_are_intact",
    ),
    (
        "故障树 actions 引用不存在的动作",
        "packs/equipment_ops/mechanism.yaml",
        [("    actions: [create_work_order]", "    actions: [ghost_action]")],
        "test_cross_file_references_are_intact",
    ),
    (
        "机理规则 evidence 指向不存在的文档",
        "packs/equipment_ops/mechanism.yaml",
        [('    evidence: "EQ-SOP-001 §1.2"', '    evidence: "EQ-GHOST-001 §1.1"')],
        "test_mechanism_evidence_points_to_pack_documents",
    ),
    (
        "联锁条件变量漂移成 temp_c（不在 scope 属性里）",
        "packs/equipment_ops/ontology.yaml",
        [('    when: "temperature_c > 180"', '    when: "temp_c > 180"')],
        "test_when_variables_belong_to_scope_object",
    ),
    (
        "机理规则塞入非法表达式（__import__）",
        "packs/equipment_ops/mechanism.yaml",
        [
            (
                '    expr: "sqrt(mean(x^2))"',
                "    expr: \"__import__('os').system('id')\"",
            )
        ],
        "test_shipped_mechanism_parses_with_whitelisted_expressions",
    ),
    (
        "mechanism_server.py import app.*（破坏自足）",
        "packs/equipment_ops/tools/mechanism_server.py",
        [(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nimport app.knowledge.mechanism  # probe mutation\n",
        )],
        "test_mechanism_server_is_self_contained_without_dynamic_eval",
    ),
    (
        "mechanism.py 引入数据库 import（破坏纯函数）",
        "backend/app/knowledge/mechanism.py",
        [(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nimport app.data.db  # probe mutation\n",
        )],
        "test_mechanism_module_is_pure_leaf",
    ),
]


def _make_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="ontology_mechanism_red_"))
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
