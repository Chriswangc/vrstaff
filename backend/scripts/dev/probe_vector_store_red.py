#!/usr/bin/env python
"""「向量层契约」守卫的**自证红**探针（切片 5.2）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰**。

切片 5 把向量库从 Milvus 换成 pgvector，迁移里最容易出的不是"写不出来"，
而是**语义悄悄漂了** —— 而漂了的形态几乎都是"看起来在工作、实际没生效"：

  · 不支持的操作符被静默跳过 ⇒ 过滤看起来生效，实际全放行
    （Milvus 侧 `_to_milvus_filter` 就是这么写的，本项目为此吃过亏）；
  · 值被拼进 SQL 字符串 ⇒ 注入面；
  · 字段名不受白名单约束 ⇒ 拼出根本不存在的列名；
  · bool 被转成 0/1 ⇒ 与 PG 原生 boolean 列打架；
  · 向量字面量截断精度 ⇒ 不同块的向量变得几乎一样 ⇒ 召回排序失真。

⇒ 本探针用六条**语法合法**的变异分别把对应守卫打红 ⇒ 证明它们不是摆设。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⚠️⚠️ 变异后的代码必须是**语法合法的 Python**：
  语法错 ⇒ pytest 报 collection error ⇒ 退出码 **4 = no tests ran**
  ⇒ 那不是「红」，那是「没跑到」（假红）⇒ 本项目判失败。
  ⇒ 本探针按**整函数替换**来施加变异，四条变体都是能跑起来的合法实现。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_vector_store_red.py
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
GUARD_FILE = "tests/test_vector_store_contract.py"

#: 被变异的产品代码（相对副本根）
PORTS_REL = "backend/app/storage/ports.py"
VECTOR_REL = "backend/app/knowledge/retrieval/vector_store.py"

#: ── 变异 1~4/6 打在被测函数 build_where_clause 上 ──
#: 注意：每条变体都必须**能编译**且**语义不同**，否则就是 no-op 变异。
_WHERE_VARIANTS: dict[str, str] = {
    # ① 未知操作符**静默跳过**（回到 Milvus 侧的老行为）
    "silent_skip_operator": '''def build_where_clause(where: dict | None) -> tuple[str, list[Any]]:
    if not where:
        return "", []
    clauses: list[str] = []
    params: list[Any] = []
    for key, cond in where.items():
        if key not in FILTERABLE_COLUMNS:
            raise ValueError(f"不允许按 {key!r} 过滤")
        if isinstance(cond, dict):
            for op, value in cond.items():
                if op == "$in":
                    clauses.append(f"{key} = ANY(%s)")
                    params.append(list(value))
                elif op in _OPERATOR_SQL:
                    clauses.append(f"{key} {_OPERATOR_SQL[op]} %s")
                    params.append(value)
            continue
        clauses.append(f"{key} = %s")
        params.append(cond)
    if not clauses:
        return "", []
    return "(" + " AND ".join(clauses) + ")", params
''',
    # ② 去掉字段白名单 ⇒ 任意字段名都能拼进 SQL
    "no_field_allowlist": '''def build_where_clause(where: dict | None) -> tuple[str, list[Any]]:
    if not where:
        return "", []
    clauses: list[str] = []
    params: list[Any] = []
    for key, cond in where.items():
        if isinstance(cond, dict):
            for op, value in cond.items():
                if op == "$in":
                    clauses.append(f"{key} = ANY(%s)")
                    params.append(list(value))
                elif op in _OPERATOR_SQL:
                    clauses.append(f"{key} {_OPERATOR_SQL[op]} %s")
                    params.append(value)
                else:
                    raise ValueError(f"不支持的过滤操作符 {op!r}")
            continue
        clauses.append(f"{key} = %s")
        params.append(cond)
    if not clauses:
        return "", []
    return "(" + " AND ".join(clauses) + ")", params
''',
    # ③ 值被拼进 SQL 字符串（注入面）
    "value_interpolated": '''def build_where_clause(where: dict | None) -> tuple[str, list[Any]]:
    if not where:
        return "", []
    clauses: list[str] = []
    params: list[Any] = []
    for key, cond in where.items():
        if key not in FILTERABLE_COLUMNS:
            raise ValueError(f"不允许按 {key!r} 过滤")
        if isinstance(cond, dict):
            for op, value in cond.items():
                if op == "$in":
                    clauses.append(f"{key} = ANY(%s)")
                    params.append(list(value))
                elif op in _OPERATOR_SQL:
                    clauses.append(f"{key} {_OPERATOR_SQL[op]} %s")
                    params.append(value)
                else:
                    raise ValueError(f"不支持的过滤操作符 {op!r}")
            continue
        clauses.append(f"{key} = '{cond}'")
    if not clauses:
        return "", []
    return "(" + " AND ".join(clauses) + ")", params
''',
    # ④ bool 被转成 0/1
    "bool_to_int": '''def build_where_clause(where: dict | None) -> tuple[str, list[Any]]:
    if not where:
        return "", []
    clauses: list[str] = []
    params: list[Any] = []
    for key, cond in where.items():
        if key not in FILTERABLE_COLUMNS:
            raise ValueError(f"不允许按 {key!r} 过滤")
        if isinstance(cond, dict):
            for op, value in cond.items():
                if op == "$in":
                    clauses.append(f"{key} = ANY(%s)")
                    params.append(list(value))
                elif op in _OPERATOR_SQL:
                    clauses.append(f"{key} {_OPERATOR_SQL[op]} %s")
                    params.append(value)
                else:
                    raise ValueError(f"不支持的过滤操作符 {op!r}")
            continue
        clauses.append(f"{key} = %s")
        params.append(int(cond) if isinstance(cond, bool) else cond)
    if not clauses:
        return "", []
    return "(" + " AND ".join(clauses) + ")", params
''',
}

#: ── 变异 5 打在 _to_vector_literal 上（截断精度）──
_LITERAL_VARIANT = '''def _to_vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(repr(round(float(v), 3)) for v in vec) + "]"
'''

#: ── 变异 6 打在 _split_metadata 上（权限列不进真列）──
_SPLIT_VARIANT = '''def _split_metadata(meta: dict) -> tuple[dict[str, Any], dict[str, Any]]:
    cols: dict[str, Any] = {}
    rest: dict[str, Any] = dict(meta)
    return cols, rest
'''

#: 变异条目：(名称, 目标文件, 被替换函数, 变体内容, 期望变红的用例)
MUTATIONS: list[tuple] = [
    (
        "R1: 未知操作符静默跳过（回到 Milvus 老行为）",
        PORTS_REL,
        "build_where_clause",
        _WHERE_VARIANTS["silent_skip_operator"],
        "test_unknown_operator_raises_instead_of_silently_skipping",
    ),
    (
        "R2: 去掉字段白名单",
        PORTS_REL,
        "build_where_clause",
        _WHERE_VARIANTS["no_field_allowlist"],
        "test_unknown_field_raises_instead_of_building_bogus_sql",
    ),
    (
        "R3: 值拼进 SQL 字符串（注入面）",
        PORTS_REL,
        "build_where_clause",
        _WHERE_VARIANTS["value_interpolated"],
        "test_where_equality_uses_placeholder_not_literal_value",
    ),
    (
        "R4: bool 被转成 0/1",
        PORTS_REL,
        "build_where_clause",
        _WHERE_VARIANTS["bool_to_int"],
        "test_boolean_value_passes_through_as_boolean",
    ),
    (
        "R5: 向量字面量截断精度",
        VECTOR_REL,
        "_to_vector_literal",
        _LITERAL_VARIANT,
        "test_vector_literal_keeps_full_precision",
    ),
    (
        "R6: 权限列不进真列（塞进 jsonb 兜底）",
        VECTOR_REL,
        "_split_metadata",
        _SPLIT_VARIANT,
        "test_split_metadata_puts_permission_columns_in_real_columns",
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


def _run(test_nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{GUARD_FILE}::{test_nodeid}",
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
    tmp = Path(tempfile.mkdtemp(prefix="vector_store_red_"))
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
    rest = text[start + len(marker):]
    ends = [i for i in (rest.find("\ndef "), rest.find("\nclass ")) if i >= 0]
    if not ends:
        # ⭐ 被测函数是**文件里最后一个**顶层定义 ⇒ 替换到文件末尾
        return text[:start] + new_body
    end = start + len(marker) + min(ends) + 1
    return text[:start] + new_body + text[end:]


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
    print("「向量层契约」守卫 自证红探针")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, func_name, variant, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes() if path.exists() else None
            try:
                text = path.read_text(encoding="utf-8")
                mutated = _replace_module_function(text, func_name, variant)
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
            code, out = _run(case, cwd)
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
    print(f"✅ {len(mutations)} 条「向量层契约」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
