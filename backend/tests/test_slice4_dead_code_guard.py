"""
=============================================================
守卫: 切片 4 · 4-2 —— **死代码不许复活** + **零读者模块不许存在**
=============================================================
批次: 切片 4 · 2026-12-07（4-2 删尽死代码）

⭐ 为什么要有这条守卫
-------------------
切片 4 的任务之一是「删尽死代码」。但**删掉就没了**不是安全：

  · 死模块是**静默**的 —— 没人会因为 `app/utils/time.py` 没人 import 就报错，
    它只是躺在那儿，让下一个读代码的人以为「时间戳统一走这里」；
  · 更糟的是**它会撒谎**：`app/utils/time.py` 的 docstring 写着
    「所有写 SQLite timestamp 的模块都用这个」—— 而实际上**没有一个模块用它**
    ⇒ 文档与事实分叉，正是本项目反复吃亏的那族问题；
  · 死代码一旦被"顺手"接回去，往往会**接到旧口径上**（例如把两套审批分叉
    又接成两套）⇒ 摘掉的机制悄悄复活，而且没人发现。

⇒ 所以本守卫守两件事：
  **R1** app/ 下（除教学层）不许出现**零读者模块** —— 没有一个 import 引用它；
  **R2** 本轮摘掉的每个文件 / 符号都**不许复活**；
  **R3** 审批分叉的口径**只有一个真相源**（`approval_transition`）。

⚠️ 判据是**结构检查**（扫源码 + AST），不依赖任何运行时状态。
⚠️ 教学层（`app/learn/`）**不在 R1 范围内**：那些 demo 是**命令行入口**
  （`python -m app.learn...` / `make demo-l5`），本来就没有 import 读者；
  教学层的纪律是另一套（`make demos` 校 demo ↔ 测试配对 + `make audit-docs`）。
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

#: 后端产品代码的扫描根
APP_DIR = BACKEND_ROOT / "app"

#: ⭐ 教学层：命令行入口 + 课程 demo（不是 import 读者）
TEACHING_PREFIX = "app/learn/"

#: ⭐ 扫「读者」时要覆盖的代码根（一个模块只要被其中任何一处 import，就算活着）
READER_ROOTS = (
    BACKEND_ROOT / "app",
    BACKEND_ROOT / "tests",
    BACKEND_ROOT / "tests_e2e",
    BACKEND_ROOT / "scripts",
    REPO_ROOT / "packs",
)

#: 本轮（4-2）摘掉的**文件** —— 不许复活
RETIRED_FILES = (
    "app/utils/text_guard.py",
    "app/utils/time.py",
    "app/learn/_common/__init__.py",
)

#: 本轮（4-2）摘掉的**符号** —— (文件相对 backend/, 符号名)
RETIRED_SYMBOLS = (
    ("app/agent/tasks/harness_run.py", "cancel_after_rejection"),
    ("app/agent/tools/pack_tools.py", "clear_catalogs"),
    ("app/packs/storage.py", "pack_id_from_pack_dir"),
    ("app/packs/redaction.py", "redaction_errors"),
    ("app/agent/tasks/repo.py", "employee_active_count"),
    ("app/utils/llm.py", "metered_model"),
    ("app/modules/admin/router.py", "UserOut"),
    ("app/modules/admin/router.py", "RoleOut"),
    ("app/modules/admin/router.py", "TeamOut"),
)


# ============================================================
# 纯函数：模块读者表（抽出来好让反向自检直接调用）
# ============================================================


def _module_name(path: Path) -> str:
    """`backend/app/modules/chat/router.py` ⇒ `app.modules.chat.router`（`__init__` ⇒ 包名）。

    ⚠️ 不在 backend/ 下的文件（例如 `packs/` 里的包脚本）⇒ 返回空串
    （它们没有「模块名」这回事，只需要它们的 import 语句被看见）。
    """
    try:
        parts = list(path.relative_to(BACKEND_ROOT).with_suffix("").parts)
    except ValueError:
        return ""
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _display(path: Path) -> str:
    """展示用路径（相对仓库根，正斜杠）—— 跨 backend/ 与 packs/ 都能用。"""
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _app_modules() -> list[tuple[Path, str]]:
    out = []
    for p in sorted(APP_DIR.rglob("*.py")):
        out.append((p, _module_name(p)))
    return out


def _py_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _imported_names(tree: ast.AST, path: Path) -> list[str]:
    """这个文件 import 了哪些模块名（含 `from pkg import mod` ⇒ `pkg.mod`）。"""
    names: list[str] = []
    pkg = _module_name(path.parent) if path.name == "__init__.py" else _module_name(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                names.append(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # 相对导入：from .x import y ⇒ 相对于当前包
                if not pkg:
                    continue
                base = pkg if path.name == "__init__.py" else pkg.rsplit(".", 1)[0]
                if node.module:
                    names.append(f"{base}.{node.module}")
                for a in node.names:
                    names.append(f"{base}.{a.name}")
            elif node.module:
                names.append(node.module)
                for a in node.names:
                    names.append(f"{node.module}.{a.name}")
    return names


def module_readers(
    modules: list[tuple[Path, str]],
    reader_files: list[Path],
) -> dict[str, set[str]]:
    """模块名 ⇒ 引用它的文件集合（相对 backend/）。"""
    readers: dict[str, set[str]] = {name: set() for _p, name in modules}
    for f in reader_files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        imported = _imported_names(tree, f)
        for _p, name in modules:
            for target in imported:
                if target == name or target.startswith(name + "."):
                    readers[name].add(_display(f))
                    break
    return readers


def zero_reader_modules(
    modules: list[tuple[Path, str]],
    reader_files: list[Path],
) -> list[str]:
    """零读者模块（自己 import 自己不算读者）。"""
    readers = module_readers(modules, reader_files)
    out = []
    for p, name in modules:
        own = _display(p)
        if readers[name] - {own}:
            continue
        out.append(name)
    return out


def defined_symbols(path: Path) -> set[str]:
    """文件里定义的顶层符号（函数 / 类）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return set()
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
    return out


def calls_symbol(path: Path, symbol: str) -> bool:
    """这个文件里**真的调用**了某个符号（不是只 import 了）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == symbol:
                return True
            if isinstance(func, ast.Attribute) and func.attr == symbol:
                return True
    return False


def referenced_identifiers(path: Path) -> set[str]:
    """这个文件里**作为代码**用到的标识符（注释与字符串里的不算）。

    ⭐ 为什么不用正则扫全文：注释 / docstring 里提到一个名字，是**历史记录**
    （守卫自己、台账、代码注释都要写），不是「代码用到了它」。
    ⇒ 只认 AST 里的 Name / Attribute 节点。
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
    return out


# ============================================================
# R1: app/ 下不许有零读者模块（教学层除外）
# ============================================================


class TestNoZeroReaderModules:
    """⭐ R1：一个没人 import 的模块 = 躺在那儿骗人的死代码。"""

    def test_no_zero_reader_modules_in_app(self):
        modules = [
            (p, name)
            for p, name in _app_modules()
            if not _module_name(p).replace(".", "/").startswith(TEACHING_PREFIX.rstrip("/"))
        ]
        assert modules, "app/ 下一个模块都没有 ⇒ 守卫失明（扫错目录了）"
        reader_files = []
        for root in READER_ROOTS:
            reader_files.extend(_py_files(root))
        assert reader_files, "读者根目录一个 .py 都没有 ⇒ 守卫失明"
        zero = zero_reader_modules(modules, reader_files)
        offenders = [
            f"{name}（{_display(BACKEND_ROOT / name.replace('.', '/'))}）"
            for name in zero
        ]
        assert not offenders, (
            "这些模块**零读者**（没人 import 它们）⇒ 是死代码，"
            "要么接上、要么删掉:\n  " + "\n  ".join(offenders)
        )

    def test_guard_scans_a_non_empty_app_tree(self):
        """守卫自己的扫描面必须真的扫到东西（防「扫错目录 = 永远绿」）。"""
        modules = _app_modules()
        assert len(modules) > 50, f"app/ 下只认出 {len(modules)} 个模块 ⇒ 扫描面失明"
        reader_files = []
        for root in READER_ROOTS:
            reader_files.extend(_py_files(root))
        readers = module_readers(modules, reader_files)
        # 至少要有几个模块**确实**有读者 —— 全是 0 说明扫描面不对
        alive = [
            n
            for p, n in modules
            if readers[n] - {_display(p)}
        ]
        assert len(alive) > 50, f"只有 {len(alive)} 个模块被认作有读者 ⇒ 扫描面失明"


# ============================================================
# R2: 本轮摘掉的死代码不许复活
# ============================================================


class TestRetiredDeadCodeDoesNotComeBack:
    """⭐ R2：摘掉的文件 / 符号不许回来。"""

    def test_retired_files_do_not_exist(self):
        offenders = []
        for rel in RETIRED_FILES:
            p = BACKEND_ROOT / rel
            if p.exists():
                offenders.append(rel)
        assert not offenders, (
            "这些死代码文件又出现了 —— 切片 4 · 4-2 已确认它们零读者:\n  "
            + "\n  ".join(offenders)
        )

    def test_retired_symbols_are_not_defined_again(self):
        offenders = []
        for rel, symbol in RETIRED_SYMBOLS:
            p = BACKEND_ROOT / rel
            if not p.exists():
                continue
            if symbol in defined_symbols(p):
                offenders.append(f"{rel}::{symbol}")
        assert not offenders, (
            "这些死符号又定义了（切片 4 · 4-2 已确认它们零引用）:\n  "
            + "\n  ".join(offenders)
        )

    def test_retired_symbols_are_not_referenced_anywhere(self):
        """⭐ 光不定义还不够 —— 也不许被**引用**（接线到旧口径上 = 机制复活）。

        ⚠️ 判据只看**代码里的标识符**（AST 的 Name / Attribute）⇒
        注释与文档字符串里提到这些名字**不算**引用（那是历史记录，
        本守卫与台账都要提它们的名字）。用正则扫全文会把
        「文档里写了『这里曾经叫 X』」误判成「X 又被用上了」。
        """
        offenders = []
        for rel, symbol in RETIRED_SYMBOLS:
            for root in READER_ROOTS:
                for f in _py_files(root):
                    rel_f = _display(f)
                    if rel_f == f"backend/{rel}":
                        continue
                    if symbol in referenced_identifiers(f):
                        offenders.append(f"{rel_f} 引用了 {symbol}")
        assert not offenders, (
            "这些死符号被别处引用了 ⇒ 机制被悄悄接回去了:\n  " + "\n  ".join(offenders)
        )


# ============================================================
# R3: 审批分叉只有一个真相源
# ============================================================


class TestApprovalBranchHasSingleSource:
    """⭐ R3：审批「拒绝 ⇒ 取消」的口径只有一个真相源。"""

    #: 唯一允许出现该分叉口径的文件（纯函数内核）
    SOURCE_OF_TRUTH = "app/agent/tasks/harness.py"

    def test_resume_actually_asks_the_pure_function(self):
        """活路径（`actions/resume.py`）必须**真的调用**那个纯函数。

        ⭐ 为什么这条要紧：切片 4 · 4-2 摘掉的 `cancel_after_rejection`
        与 `actions/resume.py::_cancel_on_rejection` **各写了一份**拒绝分支
        ⇒ 两套口径。摘掉一份之后，活的那份必须**改为问纯函数**，
        否则纯函数改了口径、活路径不会跟着变。
        """
        p = BACKEND_ROOT / "app" / "agent" / "actions" / "resume.py"
        assert p.exists(), "app/agent/actions/resume.py 不见了 ⇒ 审批恢复入口没了"
        assert calls_symbol(p, "approval_transition"), (
            "app/agent/actions/resume.py 没有调用 approval_transition "
            "⇒ 审批拒绝的分叉在这份文件里**自己又写了一遍** ⇒ 口径分裂"
        )

    def test_no_other_module_encodes_the_rejection_branch(self):
        """除真相源外，不许有第二处写死「拒绝 ⇒ 取消」的口径。"""
        import re

        offenders = []
        patterns = (
            re.compile(r"拒绝\s*⇒\s*任务取消"),
            re.compile(r"审批被拒,?\s*任务取消"),
            re.compile(r"存在被拒动作"),
        )
        for f in _py_files(APP_DIR):
            rel = _display(f)
            if rel == f"backend/{self.SOURCE_OF_TRUTH}":
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            for pat in patterns:
                if pat.search(text):
                    offenders.append(rel)
                    break
        assert not offenders, (
            "除真相源（app/agent/tasks/harness.py）外，还有文件写死了审批拒绝的口径:\n  "
            + "\n  ".join(sorted(set(offenders)))
        )
