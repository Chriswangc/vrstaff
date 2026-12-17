#!/usr/bin/env python
"""浏览器级**停用纪律**守卫的自证红探针（切片 4 · 4-15 新）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

这条守卫（`frontend/tests/e2eSkipDiscipline.test.ts`）守的是本项目反复
踩过的那一族事故 ——「**跳过被当成了通过**」：

  2026-12-08 清点发现：浏览器级 e2e 里有 **4 条**用例挂着
  `test.skip(true, '…本机未跑完整栈 ⇒ 仍未验证')`。
  跳过理由写下时**为真**，但环境修好之后它**悄悄变成假**：
    · 「夹具造不出来」 ⇒ 切片 3 给了包自带写工具 ⇒ 已不成立
    · 「本机未跑完整栈」 ⇒ 切片 4 · 4-11 跑通了完整栈 ⇒ 已不成立
  ⇒ 这 4 条用例**一直零覆盖**，而报告只显示 "4 skipped"，
    看上去像"环境不支持"，实际上**环境早就能跑了**。

五条变异对应五条「停用纪律被破坏」的路：
  ① 在某个用例里塞一条 `test.skip(true, …)` ⇒ 恒真停用（永久零覆盖）
  ② 在某个文件里塞 `describe.skip(…)` ⇒ 整组停用（整份零覆盖）
  ③ 把某条 skip 的**理由删掉** ⇒ 无理由的停用（读者分不清事实与懒）
  ④ ⭐ **用常量藏住恒真条件**（`const ALWAYS = true` + `test.skip(ALWAYS, …)`）
     —— 打的是「绕过写法」：判据只认字面 `true` 就会被这一手绕过去。
  ⑤ ⭐ **判据本体被摘**（`skipDisciplineViolations` 恒返回空）
     —— 这条打的是「守卫自己是不是装饰」：判据瞎了 ⇒ R1/R2 恒绿。

运行模式：
  * **就地变异**（默认）：改一个字节都还原，并按**字节**校验还原结果。
    ⚠️ 为什么不用隔离副本：这条守卫读的是 `frontend/**` 里的**相对路径**
    ⇒ 副本必须连 `node_modules` 一起搬（前端依赖体积大）⇒ 不现实。
    ⇒ 改成「就地改 + 按字节还原 + 还原后校验」，并**逐条打印还原结论**。

用法：
    python backend/scripts/dev/probe_e2e_skip_discipline_red.py [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND_ROOT = REPO_ROOT / "frontend"

GUARD_REL = "tests/e2eSkipDiscipline.test.ts"
#: S5 重构后旧 44 个 spec 全删 ⇒ 受害者换成新关键路径 spec（含同一锚点行）。
VICTIM_REL = "e2e/chat.spec.ts"

#: 每条变异：(名称, 目标文件, [(原文, 替换), ...])
MUTATIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "① 恒真停用：塞一条 test.skip(true, …)（⇒ 这条用例被永久停用）",
        VICTIM_REL,
        [(
            "test.use({ storageState: AUTH_STATE_PATH })",
            "test.use({ storageState: AUTH_STATE_PATH })\n\n"
            "// 变异: 恒真停用\n"
            "test('变异用例', async () => {\n"
            "  test.skip(true, '变异: 恒真停用')\n"
            "})",
        )],
    ),
    (
        "② 整组停用：塞 describe.skip(…)（⇒ 整组零覆盖却只报成 skipped）",
        VICTIM_REL,
        [(
            "test.use({ storageState: AUTH_STATE_PATH })",
            "test.use({ storageState: AUTH_STATE_PATH })\n\n"
            "// 变异: 整组停用\n"
            "test.describe.skip('变异整组', () => {\n"
            "  test('变异用例', async () => {})\n"
            "})",
        )],
    ),
    (
        "③ 无理由的停用：把一条 skip 的理由删掉",
        VICTIM_REL,
        [(
            "test.use({ storageState: AUTH_STATE_PATH })",
            "test.use({ storageState: AUTH_STATE_PATH })\n\n"
            "// 变异: 无理由的停用\n"
            "test('变异用例', async () => {\n"
            "  test.skip(!SOME_CONDITION)\n"
            "})",
        )],
    ),
    (
        "⭐⭐ ④ 绕过写法：用 const ALWAYS = true 藏住恒真条件",
        VICTIM_REL,
        [(
            "test.use({ storageState: AUTH_STATE_PATH })",
            "test.use({ storageState: AUTH_STATE_PATH })\n\n"
            "// 变异: 用常量藏住恒真条件\n"
            "const ALWAYS = true\n"
            "test('变异用例', async () => {\n"
            "  test.skip(ALWAYS, '变异: 恒真停用')\n"
            "})",
        )],
    ),
    (
        "⭐ ⑤ 判据本体被摘（skipDisciplineViolations 恒返回空 ⇒ R1/R2 恒绿 = 装饰）",
        GUARD_REL,
        [(
            "export function skipDisciplineViolations(src: string): string[] {\n"
            "  const out: string[] = []\n",
            "export function skipDisciplineViolations(src: string): string[] {\n"
            "  const out: string[] = []\n"
            "  if (src) return out // 变异: 判据本体被摘\n",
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
    """跑这条 vitest 守卫, 返回 (退出码, 完整输出)。"""
    proc = subprocess.run(
        ["node", "node_modules/vitest/vitest.mjs", "run", "tests/e2eSkipDiscipline.test.ts"],
        cwd=str(FRONTEND_ROOT),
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
    return "Test Files" in out and "no tests ran" not in out.lower()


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
    print("「浏览器级停用纪律」守卫 自证红探针")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    try:
        for name, rel, edits in mutations:
            path = FRONTEND_ROOT / rel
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
                print(out[-1200:])
            elif not _ran_tests(out):
                failures.append(f"{name}: 没跑到测试（退出码 {code}）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试")
                print(out[-1200:])
            else:
                print(f"[RED ] {name}")
                for ln in [x for x in out.splitlines() if x.strip()][-3:]:
                    print(f"       {ln}")
    finally:
        for rel_path, original_bytes in touched.items():
            p = FRONTEND_ROOT / rel_path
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
    print(f"✅ {len(mutations)} 条「浏览器级停用纪律」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
