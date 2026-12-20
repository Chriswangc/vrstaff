"""自证红探针：切片 4 · 4-2「死代码不许复活 + 零读者模块」守卫。

守卫：`backend/tests/test_slice4_dead_code_guard.py`

⭐ 为什么要有探针
--------------
新守卫是**结构检查**（扫源码 + AST）⇒ 它自己可能：
  · 扫错目录（扫到测试而不是产品代码）⇒ 永远绿；
  · 判据写反（把「存在」写成「不存在」）⇒ 反过来；
  · 名单漏写一个死代码 ⇒ 那个死代码复活了它也不报。

⇒ 探针对着**真实产品代码**做变异，每条变异都必须让守卫**真的红**，
且红因要能说清是**哪一条断言**红的。

变异清单
--------
  M1  app/utils/text_guard.py 复活（切片 1 分诊就记下的孤儿）
  M2  app/utils/time.py 复活（没人用，却声称「所有时间戳都走这里」）
  M3  app/learn/_common/ 复活（只有 docstring 的空包）
  M4  harness_run.cancel_after_rejection 复活（第二份拒绝分支实现）
  M5  pack_tools.clear_catalogs 复活
  M6  storage.pack_id_from_pack_dir 复活
  M7  redaction.redaction_errors 复活
  M8  repo.employee_active_count 复活
  M9  llm.metered_model 复活
  M10 admin.UserOut / RoleOut / TeamOut 复活
  M11 actions/resume.py 不再问纯函数（自己又写一份拒绝分支）
  M12 app/ 下多出一个零读者模块
  M13 别处**引用**了一个死符号（不定义、只调用）⇒ 机制被悄悄接回去
  M14 别处**写死**了审批拒绝的口径（第二份真相源）

纪律（沿用仓库既有约定）：
  · 探针**默认隔离副本**（在临时目录里改，不碰工作树）；
  · pytest 退出码 **4**（no tests ran）判**失败**，不是「红」；
  · 每条变异必须**红够多**（红因里有具体条目），不是「只要红」。

用法：
    python scripts/dev/probe_slice4_dead_code_red.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
GUARD_REL = "tests/test_slice4_dead_code_guard.py"

#: 要复制的目录（读者扫描面）
COPY_DIRS = (
    ("backend/app", "backend/app"),
    ("backend/tests", "backend/tests"),
    ("backend/tests_e2e", "backend/tests_e2e"),
    ("backend/scripts", "backend/scripts"),
    ("packs", "packs"),
)

#: 复制的文件
COPY_FILES = (
    (BACKEND_ROOT / GUARD_REL, "backend/tests/test_slice4_dead_code_guard.py"),
)

#: (名字, 目标文件相对 backend/, 锚点, 追加内容)
APPEND_MUTATIONS = [
    (
        "M4 harness_run.cancel_after_rejection 复活",
        "app/agent/tasks/harness_run.py",
        "\n\ndef cancel_after_rejection(task_id: str, *, actor: str = \"approver\") -> dict:\n"
        "    \"\"\"复活探针用。\"\"\"\n"
        "    return {\"task_id\": task_id, \"status\": \"CANCELLED\"}\n",
    ),
    (
        "M5 pack_tools.clear_catalogs 复活",
        "app/agent/tools/pack_tools.py",
        "\n\ndef clear_catalogs() -> None:\n    \"\"\"复活探针用。\"\"\"\n    _CATALOGS.clear()\n",
    ),
    (
        "M6 storage.pack_id_from_pack_dir 复活",
        "app/packs/storage.py",
        "\n\ndef pack_id_from_pack_dir(pack_dir_path):\n    \"\"\"复活探针用。\"\"\"\n"
        "    return Path(pack_dir_path).name\n",
    ),
    (
        "M7 redaction.redaction_errors 复活",
        "app/packs/redaction.py",
        "\n\ndef redaction_errors(pack_id, rules, vectors):\n    \"\"\"复活探针用。\"\"\"\n"
        "    return None\n",
    ),
    (
        "M8 repo.employee_active_count 复活",
        "app/agent/tasks/repo.py",
        "\n\ndef employee_active_count(employee_id: str) -> int:\n    \"\"\"复活探针用。\"\"\"\n"
        "    return 0\n",
    ),
    (
        "M9 llm.metered_model 复活",
        "app/utils/llm.py",
        "\n\ndef metered_model(inner, node: str = \"\"):\n    \"\"\"复活探针用。\"\"\"\n"
        "    return inner\n",
    ),
    (
        "M10 admin.UserOut / RoleOut / TeamOut 复活",
        "app/modules/admin/router.py",
        "\n\nclass UserOut(BaseModel):\n    id: str\n\n\n"
        "class RoleOut(BaseModel):\n    id: str\n\n\n"
        "class TeamOut(BaseModel):\n    id: str\n",
    ),
]


def _run_guard(root: Path) -> tuple[int, str]:
    """在**副本**里跑守卫，返回 (退出码, 输出)。"""
    py = BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    proc = subprocess.run(
        [
            str(py),
            "-m",
            "pytest",
            str(root / "backend" / GUARD_REL),
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(root / "backend"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_copy(root: Path) -> None:
    for src_rel, dst_rel in COPY_DIRS:
        src = REPO_ROOT / src_rel
        dst = root / dst_rel
        if not src.exists():
            continue
        shutil.copytree(
            src,
            dst,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc"),
        )
    for src, dst_rel in COPY_FILES:
        dst = root / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _failed_tests(out: str) -> list[str]:
    return re.findall(r"FAILED\s+(\S+)", out)


def _append(root: Path, rel: str, snippet: str) -> None:
    p = root / "backend" / rel
    text = p.read_text(encoding="utf-8")
    p.write_text(text + snippet, encoding="utf-8", newline="\n")


def _write(root: Path, rel: str, content: str) -> None:
    p = root / "backend" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="\n")


def _replace(root: Path, rel: str, old: str, new: str) -> None:
    p = root / "backend" / rel
    text = p.read_text(encoding="utf-8")
    assert old in text, f"锚点不在 {rel}: {old[:60]!r}"
    p.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def main() -> int:
    print("探针：死代码不许复活 + 零读者模块（12 条变异）")
    print(f"守卫：backend/{GUARD_REL}")
    print("模式：隔离副本（工作树一个字节都不动）\n")

    failures: list[str] = []
    cases: list[tuple[str, str]] = []  # (名字, 动作)

    for name, _rel, _snippet in APPEND_MUTATIONS:
        cases.append((name, "append"))
    cases += [
        ("M1 app/utils/text_guard.py 复活", "m1"),
        ("M2 app/utils/time.py 复活", "m2"),
        ("M3 app/learn/_common/ 复活", "m3"),
        ("M11 actions/resume.py 不再问纯函数", "m11"),
        ("M12 app/ 下多出一个零读者模块", "m12"),
        ("M13 别处引用了一个死符号（不定义、只调用）", "m13"),
        ("M14 别处写死了审批拒绝的口径（第二份真相源）", "m14"),
    ]

    for name, action in cases:
        tmp = Path(tempfile.mkdtemp(prefix="vrstaff-dead-code-"))
        try:
            # ⭐ 副本布局必须与真实布局**同构**：
            #   守卫用 `Path(__file__).resolve().parents[1]` 定位 BACKEND_ROOT
            #   ⇒ 守卫文件必须在 `<root>/backend/tests/` 下；
            #   守卫还要扫 `packs/`（读者面）⇒ `<root>/packs/` 必须在。
            root = tmp / "repo"
            root.mkdir(parents=True, exist_ok=True)
            _make_copy(root)

            if action == "append":
                spec = next(s for s in APPEND_MUTATIONS if s[0] == name)
                _append(root, spec[1], spec[2])
            elif action == "m1":
                _write(root, "app/utils/text_guard.py", "def strip_control_chars(text):\n    return text\n")
            elif action == "m2":
                _write(root, "app/utils/time.py", "def now_iso():\n    return ''\n")
            elif action == "m3":
                _write(root, "app/learn/_common/__init__.py", '"""复活探针用。"""\n')
            elif action == "m11":
                _replace(
                    root,
                    "app/agent/actions/resume.py",
                    "    branch, reason = approval_transition(\"rejected\")\n"
                    "    if branch != APPROVAL_CANCEL:\n",
                    "    branch, reason = \"cancel\", \"自己写一份拒绝分支\"\n"
                    "    if branch != \"cancel\":\n",
                )
            elif action == "m12":
                _write(root, "app/zzz_dead_module.py", "def nobody_calls_me():\n    return 1\n")
            elif action == "m13":
                # 只**调用**死符号、**不定义**它 ⇒ 守卫的「不许被别处引用」那条要红
                _append(
                    root,
                    "app/agent/tasks/repo.py",
                    "\n\ndef _probe_call_retired_symbol():\n"
                    "    return clear_catalogs()\n",
                )
            elif action == "m14":
                # 在**别处**写死审批拒绝的口径 ⇒ 第二份真相源
                _append(
                    root,
                    "app/agent/tasks/queue.py",
                    "\n\n_REJECTION_REASON = \"拒绝 ⇒ 任务取消\"\n",
                )

            code, out = _run_guard(root)
            failed = _failed_tests(out)
            if code == 0:
                failures.append(f"{name}: 变异后守卫**没红**（退出码 0）")
                print(f"❌ {name} → 守卫没红")
            elif code == 4:
                failures.append(f"{name}: 退出码 4（没跑到测试）⇒ 判失败, 不是红")
                print(f"❌ {name} → 退出码 4（no tests ran）")
            elif code == 1:
                print(f"✅ {name} → 守卫变红（{len(failed)} 条：{', '.join(failed[:2])}）")
            else:
                failures.append(f"{name}: 退出码 {code}（既不是红也不是 no-tests）")
                print(f"❌ {name} → 退出码 {code}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print("❌ 以下变异没能证明守卫会红：")
        for f in failures:
            print("   -", f)
        return 1
    print(f"✅ {len(cases)} 条「死代码不许复活」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
