#!/usr/bin/env python
"""「SQLite 连接不许开了不关」守卫的**自证红**探针（切片 4 · 4-7）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰**。

2026-12-08 实测挖到的缺陷（`app/api/conversation.py::_ConnMgr.ensure_db`）：
**提前 return 那条路不关连接** ⇒ 第一次调用看不出来，
**第二次之后每次都漏一个连接** ⇒ Windows 上临时库删不掉
⇒ `app/actions/resume.py` 的自检在报结论之前就崩（死剧本）。

⇒ 守卫的三条判据分别覆盖「首次」「再次调用」「结构性 finally」，
   本探针用四条变异分别把它们打红 ⇒ 证明它们**不是摆设**。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⚠️⚠️ 变异后的代码必须是**语法合法的 Python**：
  语法错 ⇒ pytest 报 collection error ⇒ 退出码 **4 = no tests ran**
  ⇒ 那不是「红」，那是「没跑到」（假红）⇒ 本项目判失败。
  ⇒ 所以本探针按**整函数替换**来施加变异（而不是插几行），
     四条变体都是能跑起来的合法实现。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_sqlite_connection_hygiene_red.py
退出码：0 = 每条守卫都成功变红过一次（副本已删除）。
⚠️ 退出码 4（pytest no tests ran）= **假红**，判失败。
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

#: 被测守卫文件（**相对副本根** —— 副本布局是 `<tmp>/backend/tests/...`）
GUARD_REL = "backend/tests/test_sqlite_connection_hygiene_guard.py"

#: 被测守卫文件（**相对 pytest 的 cwd** = 副本的 backend/）
GUARD_FILE = "tests/test_sqlite_connection_hygiene_guard.py"

#: 被变异的产品代码（相对副本根）
TARGET_REL = "backend/app/api/conversation.py"

#: 被替换的函数（`_ConnMgr` 的方法）
FUNC_NAME = "ensure_db"

#: 四条**语法合法**的变体（都实现「开连接 → 干活 → 关连接」的同一形状，
#: 差别只在**关在哪条路上** —— 正是本守卫要盯的那件事）。
VARIANTS: dict[str, str] = {
    # ① 修复前的原形状：只有正常路径关连接 ⇒ 提前 return 那条路漏
    "pre_fix_shape": """    def ensure_db(self):
        conn = self.connect()
        if self._initialized:
            return
        init_db(conn)
        self._migrate_user_id_column(conn)
        conn.commit()
        self._initialized = True
        global _db_initialized
        _db_initialized = True
        conn.close()
""",
    # ② finally 里根本不关 ⇒ 首次调用也漏
    "no_close_in_finally": """    def ensure_db(self):
        conn = self.connect()
        try:
            if self._initialized:
                return
            init_db(conn)
            self._migrate_user_id_column(conn)
            conn.commit()
            self._initialized = True
            global _db_initialized
            _db_initialized = True
        finally:
            pass
""",
    # ③ close 挪出 finally（放到函数末尾）⇒ early return 绕过它
    "close_outside_finally": """    def ensure_db(self):
        conn = self.connect()
        if self._initialized:
            return
        try:
            init_db(conn)
            self._migrate_user_id_column(conn)
            conn.commit()
            self._initialized = True
            global _db_initialized
            _db_initialized = True
        finally:
            pass
        conn.close()
""",
    # ④ close 放在 try 体末尾（不在 finally）⇒ 首次路径看起来正常，
    #    但**结构性**约束被破坏 ⇒ 任何新加的 early return 都会漏
    "close_inside_try": """    def ensure_db(self):
        conn = self.connect()
        try:
            if self._initialized:
                return
            init_db(conn)
            self._migrate_user_id_column(conn)
            conn.commit()
            self._initialized = True
            global _db_initialized
            _db_initialized = True
            conn.close()
        finally:
            pass
""",
}

#: 变异条目：(名称, 变体 key, 期望变红的用例)
MUTATIONS: list[tuple] = [
    (
        "R1(再次调用): 提前 return 那条路不关连接（= 2026-12-08 修掉前的原缺陷）",
        "pre_fix_shape",
        "test_ensure_db_closes_connection_on_the_already_initialized_path",
    ),
    (
        "R1(首次): finally 里根本不关连接",
        "no_close_in_finally",
        "test_ensure_db_closes_the_connection_it_opens",
    ),
    (
        "R1(再次调用): 把 close 从 finally 挪到函数末尾（early return 绕过它）",
        "close_outside_finally",
        "test_ensure_db_closes_connection_on_the_already_initialized_path",
    ),
    (
        "R2: 把 close 放进 try 体（不在 finally）⇒ 结构性约束失效",
        "close_inside_try",
        "test_ensure_db_closes_in_a_finally_block",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError 22）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _run(test_nodeid: str, cwd: Path, guard_file: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{guard_file}::{test_nodeid}",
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
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ 副本布局必须与**真实布局同构** —— 否则守卫里的路径解析会落到别处
      ⇒ 变异就打在「守卫根本没看的地方」（探针自证绿 = 假证）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="sqlite_conn_hygiene_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    for rel_dir in ("packs",):
        src = REPO_ROOT / rel_dir
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel_dir,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    return tmp


def _replace_function(text: str, func_name: str, new_body: str) -> str:
    """把 `    def <func_name>(self):` 开头的**整个方法**换成 new_body。

    ⭐ 为什么不按「行片段」替换：插几行很容易把代码改成**语法错**的
      ⇒ pytest collection error ⇒ 退出码 4 ⇒ 假红。
      ⇒ 按整方法替换 ⇒ 每条变体都是**能跑起来的合法实现**。
    """
    header = f"    def {func_name}(self):"
    start = text.find(header)
    if start < 0:
        raise RuntimeError(f"没找到方法 {func_name}（目标文件变了？）")
    # 方法体结束 = 下一个同缩进的 `    def ` / 顶层 `class ` / 文件末尾
    rest = text[start + len(header):]
    candidates = [rest.find("\n    def "), rest.find("\nclass "), rest.find("\n\n\n")]
    ends = [c for c in candidates if c >= 0]
    if not ends:
        raise RuntimeError(f"没找到方法 {func_name} 的结束位置")
    end = start + len(header) + min(ends)
    return text[:start] + new_body + text[end:]


def _apply(root: Path, rel: str, variant_key: str) -> None:
    path = root / rel
    original = path.read_text(encoding="utf-8")
    variant = VARIANTS[variant_key]
    mutated = _replace_function(original, FUNC_NAME, variant)
    if mutated == original:
        raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
    # ⭐ 变体必须语法合法 —— 否则 pytest 退出码 4 = 假红
    compile(mutated, str(path), "exec")
    _write_bytes_retry(path, mutated.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("「SQLite 连接不许开了不关」守卫 自证红探针")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, variant_key, case in mutations:
            path = tmp_root / TARGET_REL
            original = path.read_bytes() if path.exists() else None
            try:
                _apply(tmp_root, TARGET_REL, variant_key)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            if original is not None:
                _write_bytes_retry(path, original)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1200:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「SQLite 连接不许开了不关」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
