#!/usr/bin/env python
"""任务路径**降级侧车产出方**守卫的自证红探针（切片 4 · 4-16 新）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

这条守卫（`backend/tests/tasks/test_task_degradation_producer_guard.py`）
守的是台账里记了很久的那笔欠账
「**任务路径上的降级侧车没有产出方**」：
任务执行链 = harness，**不经**内核那张 3 节点图 ⇒ 图侧的 `degradations`
侧车不在任务路径上 ⇒ 以前**没人往任务结果写降级** ⇒ 前端的「有降级」
标记在真实任务上**从不出现**。

六条变异对应六条「产出侧被破坏」的路：
  ① ⭐⭐ **口径被复制**：任务路径自己读 `failed_paths` 自己判断
     ⇒ 判据落在 AST 的「属性/下标读取」上（不是文本匹配 ——
     注释里也会出现那个词 ⇒ 文本扫描会永远绿）
  ② ⭐⭐ **共享口径的调用被摘**（任务路径不再调 `search_degradations`）
     ⇒ 「什么算降级」在任务路径上就没了出处
  ③ ⭐⭐ **共享口径的调用被摘**（内核图路不再调）⇒ 对话路径与任务路径漂了
  ④ ⭐⭐ **共享口径的定义被摘** ⇒ 口径的**唯一出处**没了
     ⇒ 「口径唯一」这件事本身塌了
  ⑤ ⭐ **产出被摘**：工作者不再收集降级 ⇒ 这一步的结论里没有降级
  ⑥ ⭐ **落库被摘**：`_record_degradations` 不再写任务结果
     ⇒ 前端「有降级」标记没有数据可读

运行模式：
  * **就地变异**（默认）：改一个字节都还原，并按**字节**校验还原结果。
  * ⚠️ 为什么不用隔离副本：这条守卫读的是**仓库里的产品代码**
    ⇒ 副本必须把 `app/` 与 `tests/` 一起搬 ⇒ 不现实。
    ⇒ 改成「就地改 + 按字节还原 + 还原后校验」，并**逐条打印还原结论**。

用法：
    python backend/scripts/dev/probe_task_degradation_producer_red.py [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "backend"

GUARD_REL = "tests/tasks/test_task_degradation_producer_guard.py"

#: 每条变异：(名称, 目标文件(相对 backend), [(原文, 替换), ...])
MUTATIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "① 口径被复制：任务路径自己读 failed_paths 自己判断",
        "app/tasks/harness_llm.py",
        [(
            "        for entry in search_degradations(getattr(tool_ctx, \"last_search\", None)):",
            "        for entry in search_degradations(getattr(tool_ctx, \"last_search\", None)):\n"
            "            _ = getattr(tool_ctx.last_search, \"failed_paths\", None)  # 变异: 自己读 failed_paths",
        )],
    ),
    (
        "①b 口径被复制（下标读法）：任务路径自己读 failed_paths",
        "app/tasks/harness_llm.py",
        [(
            "        for entry in search_degradations(getattr(tool_ctx, \"last_search\", None)):",
            "        for entry in search_degradations(getattr(tool_ctx, \"last_search\", None)):\n"
            "            _ = tool_ctx.last_search[\"failed_paths\"]  # 变异: 自己读 failed_paths",
        )],
    ),
    (
        "② 任务路径不再调用共享口径",
        "app/tasks/harness_llm.py",
        [(
            "        from app.kernel.knowledge import search_degradations\n\n"
            "        for entry in search_degradations(getattr(tool_ctx, \"last_search\", None)):",
            "        for entry in []:  # 变异: 不再调用共享口径",
        )],
    ),
    (
        "③ 内核图路不再调用共享口径",
        "app/kernel/graph.py",
        [(
            "        degradations = search_degradations(ctx_last)",
            "        degradations = []  # 变异: 不再调用共享口径",
        )],
    ),
    (
        "④ 共享口径的定义被摘",
        "app/kernel/knowledge.py",
        [(
            "def search_degradations(search_result: object | None) -> list[dict]:",
            "def search_degradations_OLD(search_result: object | None) -> list[dict]:  # 变异: 定义被摘",
        )],
    ),
    (
        "⑤ 产出被摘：工作者不再收集降级",
        "app/tasks/harness_llm.py",
        [(
            "            _collect_degradations()\n"
            "            # ⭐ **每一次工具调用都计入预算**（含收尾这一次）——",
            "            # 变异: 不再收集降级\n"
            "            # ⭐ **每一次工具调用都计入预算**（含收尾这一次）——",
        )],
    ),
    (
        "⑥ 落库被摘：降级不再写进任务结果",
        "app/tasks/harness_run.py",
        [(
            "    repo.merge_result(task_id, {\"degradations\": merged})",
            "    return  # 变异: 不再落库",
        )],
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


def _restore(path: Path, original: bytes, mutated: bytes) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


def _run_guard() -> tuple[int, str]:
    """跑这条 pytest 守卫, 返回 (退出码, 完整输出)。"""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            GUARD_REL,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _ran_tests(out: str) -> bool:
    """输出里必须**真的执行了**用例（退出码 4 = no tests ran ⇒ 假红）。"""
    return "passed" in out or "failed" in out or "error" in out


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
    concurrent: list[str] = []
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「任务路径降级侧车产出方」守卫 自证红探针")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    try:
        for name, rel, edits in mutations:
            path = BACKEND_ROOT / rel
            original = path.read_bytes()
            touched.setdefault(rel, original)
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run_guard()
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif not _ran_tests(out):
                failures.append(f"{name}: 没跑到测试（退出码 {code}）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试")
                print(out[-1500:])
            else:
                print(f"[RED ] {name}")
                for ln in [x for x in out.splitlines() if x.strip()][-3:]:
                    print(f"       {ln}")
    finally:
        for rel_path, original_bytes in touched.items():
            p = BACKEND_ROOT / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")

    print()
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红:")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「任务路径降级侧车产出方」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
