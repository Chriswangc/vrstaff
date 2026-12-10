#!/usr/bin/env python
"""「PG 适配层契约」守卫的**自证红**探针（切片 5.3）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰**。

切片 5.3 把 16 个业务模块的存储底座从 SQLite 换成 PostgreSQL，
迁移期最危险的不是"连不上库"（那会立刻报错），而是
**SQL 翻译层把语义悄悄改掉**：

  · 占位符没改（`?` 漏成字面量）⇒ 查不到数据，但没报错；
  · `INSERT OR IGNORE` 没翻译 ⇒ 重复 seed 时直接炸或重复写；
  · SQLite 专有函数被静默接受 ⇒ 时间比较恒不成立 ⇒ 巡检永远"没超时"；
  · 行对象不支持列名取法 ⇒ `dict(row)` 变成 dict 键全是下标 ⇒ 字段静默错位。

⇒ 本探针用五条**语法合法**的变异分别把对应守卫打红 ⇒ 证明它们不是摆设。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⚠️⚠️ 变异后的代码必须是**语法合法的 Python**：
  语法错 ⇒ pytest 报 collection error ⇒ 退出码 **4 = no tests ran**
  ⇒ 那不是「红」，那是「没跑到」（假红）⇒ 本项目判失败。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_storage_dbx_red.py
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

#: 被测守卫文件（相对 pytest 的 cwd = 副本的 backend/）
GUARD_FILE = "tests/test_storage_dbx_contract.py"

#: 真库级守卫文件（连接池复用那条住在这一层）
PG_GUARD_FILE = "tests/test_storage_dbx_pg_integration.py"

#: 被变异的产品代码（相对副本根）
DBX_REL = "backend/app/storage/dbx.py"
POOL_REL = "backend/app/storage/pool.py"

#: ── 变异 1: 占位符不改写（`?` 原样送进 psycopg）──
_M1 = '''def _rewrite_placeholders(sql: str) -> str:
    return sql
'''

#: ── 变异 2: ON CONFLICT 不补（幂等语义丢）──
_M2 = '''def _add_on_conflict_do_nothing(sql: str) -> str:
    return sql
'''

#: ── 变异 3: 不再拦截 SQLite 专有写法（静默改语义）──
_M3 = '''def _reject_unsupported(sql: str) -> None:
    return None
'''

#: ── 变异 4: 时间函数不翻译（口径漂移）──
_M4 = '''def _rewrite_datetime(sql: str) -> str:
    return sql
'''

#: ── 变异 5: 行对象不支持按列名取值 ──
_M5_OLD = '''    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._map[key]
'''
_M5_NEW = '''    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        raise KeyError(key)
'''

#: ── 变异 6: 池不再跨 `app.*` 模块重置复用（批量跑会打满 PG 连接数）──
_M6_OLD = '''    existing = _registry().sync_pool
    if existing is not None:
        return existing
    global _sync_pool
'''
_M6_NEW = '''    global _sync_pool
'''

#: ── 变异 7: 判据扫全文（注释/字面量里的函数名也被判死 ⇒ 假红）──
_M7 = '''def _mask_non_code(sql: str) -> str:
    return sql
'''

#: ── 变异 8: 不转义注释/字面量里的 `%`（psycopg 会把它数成占位符）──
_M8_OLD = '''            out.append(chunk.replace("%", "%%") if with_params else chunk)'''
_M8_NEW = '''            out.append(chunk)'''

#: ── 变异 9: dbx 门面**不导出** IntegrityError（except 子句会炸 AttributeError）──
_M9_OLD_IMPORT = '''    IntegrityError,
'''
_M9_OLD_ALL = '''    "IntegrityError",
'''

#: 变异条目：(名称, 守卫文件, 变异方式, 变异载荷, 期望变红的用例)
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    (
        "R1: 占位符不改写（? 原样送进 psycopg）",
        GUARD_FILE,
        "func",
        _M1,
        "test_placeholder_is_rewritten_to_psycopg_style",
    ),
    (
        "R2: INSERT OR IGNORE 不补 ON CONFLICT",
        GUARD_FILE,
        "func",
        _M2,
        "test_insert_or_ignore_becomes_on_conflict_do_nothing",
    ),
    (
        "R3: 不再拦截 SQLite 专有写法",
        GUARD_FILE,
        "func",
        _M3,
        "test_unsupported_sqlite_syntax_raises_loudly",
    ),
    (
        "R4: 时间函数不翻译（口径漂移）",
        GUARD_FILE,
        "func",
        _M4,
        "test_datetime_localtime_becomes_utc_now",
    ),
    (
        "R5: 行对象不支持按列名取值",
        GUARD_FILE,
        "raw",
        _M5_OLD + "###MUT###" + _M5_NEW,
        "test_row_supports_key_access",
    ),
    (
        "R6: 池不再跨 app.* 模块重置复用（打满 PG 连接数）",
        PG_GUARD_FILE,
        "raw_pool",
        _M6_OLD + "###MUT###" + _M6_NEW,
        "test_pool_survives_app_module_reset",
    ),
    (
        "R7: 判据扫全文（注释里的函数名被判死 ⇒ 假红）",
        GUARD_FILE,
        "func",
        _M7,
        "test_sqlite_function_name_in_comment_is_not_rejected",
    ),
    (
        "R8: 注释/字面量里的 % 不转义（psycopg 多算一个占位符 ⇒ 查询失败）",
        GUARD_FILE,
        "raw",
        _M8_OLD + "###MUT###" + _M8_NEW,
        "test_percent_in_comment_is_escaped_when_params_are_passed",
    ),
    (
        "R9: dbx 门面不导出 IntegrityError（业务 except 子句炸 AttributeError）",
        GUARD_FILE,
        "raw",
        (
            _M9_OLD_IMPORT
            + "###MUT###"
            + ""
            + "###MUT###"
            + _M9_OLD_ALL
            + "###MUT###"
            + ""
        ),
        "test_dbx_exports_every_attribute_used_by_app_code",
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


def _run(test_nodeid: str, cwd: Path, guard_file: str = GUARD_FILE) -> tuple[int, str]:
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
    tmp = Path(tempfile.mkdtemp(prefix="storage_dbx_red_"))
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
    return tmp


def _replace_module_function(text: str, func_name: str, new_body: str) -> str:
    """把**模块级**的 `def <func_name>(...)` 整个函数换成 new_body。

    ⭐ 为什么不按「行片段」替换：插几行很容易把代码改成**语法错**的
      ⇒ pytest collection error ⇒ 退出码 4 ⇒ 假红。
      ⇒ 按整函数替换 ⇒ 每条变体都是**能跑起来的合法实现**。
    """
    marker = f"def {func_name}("
    start = text.find(marker)
    if start < 0:
        raise RuntimeError(f"没找到函数 {func_name}（目标文件变了？）")
    rest = text[start + len(marker) :]
    ends = [i for i in (rest.find("\ndef "), rest.find("\nclass ")) if i >= 0]
    if not ends:
        return text[:start] + new_body
    end = start + len(marker) + min(ends) + 1
    return text[:start] + new_body + text[end:]


def _apply(text: str, mode: str, payload: str) -> str:
    if mode == "func":
        func_name = payload.split("(", 1)[0].replace("def ", "").strip()
        return _replace_module_function(text, func_name, payload)
    if mode in ("raw", "raw_pool"):
        # ⚠️ 载荷是若干组 (旧, 新) 交替 ⇒ 允许一次改多处（如同时删掉
        #   import 与 __all__ 里的同一个名字, 否则会留下"导出了但没绑定"的残桩）。
        parts = payload.split("###MUT###")
        if len(parts) % 2 != 0:
            raise RuntimeError("raw 载荷必须是 (旧, 新) 成对出现")
        out = text
        for old, new in zip(parts[0::2], parts[1::2], strict=False):
            if old not in out:
                raise RuntimeError(f"raw 锚点没命中（目标文件变了？）: {old!r}")
            out = out.replace(old, new, 1)
        return out
    raise RuntimeError(f"未知变异方式 {mode}")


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
    print("「PG 适配层契约」守卫 自证红探针")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, guard_file, mode, payload, case in mutations:
            rel = POOL_REL if mode == "raw_pool" else DBX_REL
            path = tmp_root / rel
            original = path.read_bytes() if path.exists() else None
            try:
                text = path.read_text(encoding="utf-8")
                mutated = _apply(text, mode, payload)
                if mutated == text:
                    raise RuntimeError("锚点命中了但内容没变（no-op 变异）")
                # ⭐ 变体必须语法合法 —— 否则 pytest 退出码 4 = 假红
                compile(mutated, str(path), "exec")
                _write_bytes_retry(path, mutated.encode("utf-8"))
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, guard_file)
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
    print(f"✅ {len(mutations)} 条「PG 适配层契约」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
