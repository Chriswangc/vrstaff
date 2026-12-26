#!/usr/bin/env python
"""「四层依赖方向」守卫的**自证红**探针（L1 `data` / L2 `ontology` / L3 `knowledge` /
L4 `agent` / 共享设施 `storage`·`utils`·`config`）。

纪律：每条新守卫必须证明自己能红（退出码 4 = 没跑到 = 失败）。
本探针在**隔离副本**里变异 `backend/app/*` 与守卫文件，跑对应用例必须失败：

  1. 往 `app/data` 塞一个 import 上层的文件 ⇒ 核心依赖用例必须红；
  2. 把扫描器改成永远返回空 ⇒ 合成样本自检用例必须红；
  3. 往 `app/ontology` 塞一个 import 上层的文件（S2）⇒ L2 核心依赖用例必须红。
  4. 往 `app/knowledge` 塞一个 import 上层的文件（S3）⇒ L3 核心依赖用例必须红；
  5. 往 `app/knowledge` 某个模块塞 `from app.packs.loader import …`（S3）⇒ 同一条红。
  6. 往 `app/agent` 塞一个 import `app.modules` 的文件（A3）⇒ L4 核心依赖用例必须红；
  7. 往 `app/storage` 塞一个 import `app.data` 的文件（A3）⇒ 共享设施用例必须红。

用法：
    python backend/scripts/dev/probe_layer_dependency_red.py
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

GUARD_REL = "backend/tests/test_layer_dependency_guard.py"
GUARD_FILE = "tests/test_layer_dependency_guard.py"

MUTATIONS = [
    (
        "L1 塞入向上 import（app.agent）",
        "backend/app/data/_probe_upward_import.py",
        ("NEW", "from app.agent.kernel import graph  # probe mutation\n"),
        "test_data_layer_has_no_upward_imports",
    ),
    (
        "扫描器被改成永远扫不到（防恒绿自检）",
        GUARD_REL,
        [(
            "def _violations_for_prefixes(source: str, allowed: tuple[str, ...], base_package: str = \"app.data\") -> list[str]:\n"
            "    bad: set[str] = set()",
            "def _violations_for_prefixes(source: str, allowed: tuple[str, ...], base_package: str = \"app.data\") -> list[str]:\n"
            "    return []  # probe mutation: scanner blind\n"
            "    bad: set[str] = set()",
        )],
        "test_scanner_detects_planted_violation",
    ),
    (
        "L2 ontology 塞入向上 import（app.knowledge）",
        "backend/app/ontology/_probe_upward_import.py",
        ("NEW", "from app.knowledge import retrieval  # probe mutation\n"),
        "test_ontology_layer_has_no_upward_imports",
    ),
    (
        "L3 knowledge 塞入向上 import（app.api）",
        "backend/app/knowledge/_probe_upward_import.py",
        ("NEW", "import app.modules.chat.router  # probe mutation\n"),
        "test_knowledge_layer_has_no_upward_imports",
    ),
    (
        "L3 knowledge 塞入 packs.loader import",
        "backend/app/knowledge/kg/schema.py",
        [(
            "class NodeLabel:",
            "from app.packs.loader import load_pack  # probe mutation\n\n\nclass NodeLabel:",
        )],
        "test_knowledge_layer_has_no_upward_imports",
    ),
    (
        "L4 agent 塞入向上 import（app.modules）",
        "backend/app/agent/_probe_upward_import.py",
        ("NEW", "from app.modules.chat import router  # probe mutation\n"),
        "test_agent_layer_has_no_upward_imports",
    ),
    (
        "共享设施 storage 塞入层级 import（app.data）",
        "backend/app/storage/_probe_upward_import.py",
        ("NEW", "from app.data import db  # probe mutation\n"),
        "test_shared_facilities_have_no_layer_imports",
    ),
]


def _make_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="layer_dep_red_"))
    (tmp / "backend").mkdir()
    shutil.copytree(
        BACKEND_ROOT / "app",
        tmp / "backend" / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (tmp / "backend" / "tests").mkdir()
    shutil.copy2(REPO_ROOT / GUARD_REL, tmp / GUARD_REL)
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
    for name, target, payload, node in MUTATIONS:
        tmp = _make_copy()
        try:
            path = tmp / target
            if isinstance(payload, tuple) and payload and payload[0] == "NEW":
                path.write_bytes(payload[1].encode("utf-8"))
            else:
                text = path.read_text(encoding="utf-8")
                for old, new in payload:
                    if old not in text:
                        failures.append(f"{name}: 锚点未命中: {old[:60]!r}")
                        break
                    text = text.replace(old, new, 1)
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
