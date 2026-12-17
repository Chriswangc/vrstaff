#!/usr/bin/env python
"""「checkpointer 包前缀隔离」守卫的**自证红**探针（切片 5.4）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰**。

切片 5.4 把会话记忆从「每包一个 SQLite 文件」搬到「单库 + thread_id 前缀」。
这次迁移里最危险的不是连不上库（会立刻报错），而是**前缀漏加/加错/重复加**：

  · 漏加 ⇒ 两个包共用一条会话谱系 ⇒ 切包后能看到上一个包的对话内容
    （**没有任何报错**，只是数据串了）；
  · 重复加 ⇒ `it_support:it_support:conv_1` ⇒ 按前缀过滤/清理时失配
    ⇒ "删会话没删干净 checkpoint"。

⇒ 本探针用三条**语法合法**的变异分别把对应守卫打红 ⇒ 证明它们不是摆设。

⚠️ 变异后的代码必须是**语法合法的 Python**：
  语法错 ⇒ pytest 报 collection error ⇒ 退出码 **4 = no tests ran**
  ⇒ 那不是「红」，那是「没跑到」（假红）⇒ 本项目判失败。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_checkpointer_scope_red.py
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
GUARD_FILE = "tests/test_checkpointer_pack_scope.py"

#: 被变异的产品代码（相对副本根）
CP_REL = "backend/app/agent/kernel/checkpointer.py"

#: ── 变异 1: 前缀根本不加（切包后互相看得见）──
_M1 = '''def scope_thread_id(thread_id: str, pack_id: str | None = None) -> str:
    if not thread_id:
        return thread_id
    return thread_id
'''

#: ── 变异 2: 前缀不幂等（重复加）──
_M2 = '''def scope_thread_id(thread_id: str, pack_id: str | None = None) -> str:
    if not thread_id:
        return thread_id
    scope = pack_id if pack_id is not None else current_pack_scope()
    return f"{scope}{PACK_SCOPE_SEP}" + thread_id
'''

#: ── 变异 3: saver 层不改写 config（调用点也得自己加前缀）──
_M3_OLD = '''    def _scoped_config(self, config: Any) -> Any:
        """把 config 里的 thread_id 加上包前缀。"""
        if not config:
            return config
        configurable = dict(config.get("configurable") or {})
        thread_id = configurable.get("thread_id")
        if thread_id is not None:
            configurable["thread_id"] = scope_thread_id(str(thread_id), self._scope_fn())
        return {**config, "configurable": configurable}
'''
_M3_NEW = '''    def _scoped_config(self, config: Any) -> Any:
        """把 config 里的 thread_id 加上包前缀。"""
        return config
'''

#: 变异条目：(名称, 变异方式, 变异载荷, 期望变红的用例)
MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "R1: 前缀根本不加（包之间互相看得见）",
        "func",
        _M1,
        "test_scope_thread_id_adds_pack_prefix",
    ),
    (
        "R2: 前缀不幂等（重复加）",
        "func",
        _M2,
        "test_scope_thread_id_is_idempotent",
    ),
    (
        "R3: saver 层不改写 config",
        "raw",
        _M3_OLD + "###MUT###" + _M3_NEW,
        "test_scoped_saver_rewrites_thread_id_in_config",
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
    """复制一份可运行的仓库到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="checkpointer_scope_red_"))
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
    """把**模块级**的 `def <func_name>(...)` 整个函数换成 new_body。"""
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
    if mode == "raw":
        old, new = payload.split("###MUT###")
        if old not in text:
            raise RuntimeError("raw 锚点没命中（目标文件变了？）")
        return text.replace(old, new, 1)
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
    print("「checkpointer 包前缀隔离」守卫 自证红探针")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, mode, payload, case in mutations:
            path = tmp_root / CP_REL
            original = path.read_bytes() if path.exists() else None
            try:
                text = path.read_text(encoding="utf-8")
                mutated = _apply(text, mode, payload)
                if mutated == text:
                    raise RuntimeError("锚点命中了但内容没变（no-op 变异）")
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
    print(f"✅ {len(mutations)} 条「checkpointer 包前缀隔离」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
