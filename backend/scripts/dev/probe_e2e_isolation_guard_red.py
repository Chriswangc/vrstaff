#!/usr/bin/env python
"""浏览器级回归**隔离纪律**守卫的自证红探针（切片 4 · 4-14 新）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

这条守卫（`frontend/tests/e2eIsolationGuard.test.ts`）守的是本项目最怕的
那一族事故 ——「**验证打在了别人的服务上**」：

  2026-12-08 实测：`webServer.reuseExistingServer`（本地默认 true）让本轮
  **复用**了上一轮遗留的孤儿 vite，那个 vite 随后被上一轮的清理杀掉 ⇒
  **本轮没有前端** ⇒ 整轮用例卡在页面加载上，**一条断言都没跑**，
  而日志里只有"慢" ⇒ 症状完全指错方向。

五条变异对应五条「隔离纪律被破坏」的路：
  ① `reuseExistingServer` 改回 `true`（⇒ 复用来源不明的旧服务）
  ② `webServer.command` 改回直接调 vite（⇒ 没有清场逻辑）
  ③ 清场壳里的「杀占用端口的进程」被摘掉
  ④ 后端端口的老纪律（`assertBackendPortFree`）被删掉
  ⑤ ⭐ **判据本体被摘**（`isolationViolations` 恒返回空）
     —— 这条打的是「守卫自己是不是装饰」：判据瞎了 ⇒ R1/R2 恒绿。

运行模式：
  * **就地变异**（默认）：改一个字节都还原，并按**字节**校验还原结果。
    ⚠️ 为什么不用隔离副本：这条守卫读的是 `frontend/**` 里的**相对路径**
    （`../playwright.config` / `scripts/dev/...`）⇒ 副本必须连
    `node_modules` 一起搬（前端依赖体积大）⇒ 不现实。
    ⇒ 改成「就地改 + 按字节还原 + 还原后校验」，并**逐条打印还原结论**。

用法：
    python backend/scripts/dev/probe_e2e_isolation_guard_red.py [--only 0,1]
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

CONFIG_REL = "playwright.config.ts"
LAUNCHER_REL = "scripts/dev/e2e-frontend-server.mjs"
GUARD_REL = "tests/e2eIsolationGuard.test.ts"
SETUP_REL = "e2e/globalSetup.ts"

#: 每条变异：(名称, 目标文件, [(原文, 替换), ...])
MUTATIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "① reuseExistingServer 改回 true（复用来源不明的旧服务 ⇒ 本轮可能没有前端）",
        CONFIG_REL,
        [(
            "    reuseExistingServer: false,",
            "    reuseExistingServer: true,",
        )],
    ),
    (
        "② webServer.command 改回直接调 vite（清场逻辑不会被触发）",
        CONFIG_REL,
        [(
            "    command: `node scripts/dev/e2e-frontend-server.mjs`,",
            "    command: `node node_modules/vite/bin/vite.js --port ${FRONTEND_PORT} --strictPort`,",
        )],
    ),
    (
        "③ 清场壳里的「杀占用端口的进程」被摘掉（Windows 与 POSIX 两条分支都摘）",
        LAUNCHER_REL,
        [(
            "      execFileSync('taskkill', ['/PID', String(pid), '/F'], { stdio: 'ignore' })",
            "      void pid // 变异: Windows 分支不再清场",
        ), (
            "      process.kill(Number(pid), 'SIGKILL')",
            "      void pid // 变异: POSIX 分支不再清场",
        )],
    ),
    (
        "④ 后端端口的老纪律 assertBackendPortFree 被删掉",
        SETUP_REL,
        [(
            "  await assertBackendPortFree(BACKEND_PORT)",
            "  void BACKEND_PORT // 变异: 不再守后端端口",
        )],
    ),
    (
        "⭐ ⑤ 判据本体被摘（isolationViolations 恒返回空 ⇒ R1/R2 恒绿 = 装饰）",
        GUARD_REL,
        [(
            "export function isolationViolations(ws: WebServerLike | undefined): string[] {\n"
            "  const out: string[] = []\n",
            "export function isolationViolations(ws: WebServerLike | undefined): string[] {\n"
            "  const out: string[] = []\n"
            "  if (ws) return out // 变异: 判据本体被摘\n",
        )],
    ),
    (
        "⭐⭐ ⑥ 端口占用判据不再只认 LISTENING（TIME_WAIT 残骸又被当成占用者）",
        LAUNCHER_REL,
        [(
            "const re = new RegExp(`^\\\\s*TCP\\\\s+\\\\S+:${port}\\\\s+\\\\S+\\\\s+LISTENING\\\\s+(\\\\d+)\\\\s*$`)",
            "const re = new RegExp(`^\\\\s*TCP\\\\s+\\\\S+:${port}\\\\s+\\\\S+\\\\s+\\\\S+\\\\s+(\\\\d+)\\\\s*$`)",
        )],
    ),
    (
        "⭐⭐ ⑦ 对 pid 0 的保护被摘（可能去 taskkill /PID 0）",
        LAUNCHER_REL,
        [(
            "if (m && m[1] !== '0') pids.add(m[1])",
            "if (m) pids.add(m[1]) // 变异: 不再挡 pid 0",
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
        ["node", "node_modules/vitest/vitest.mjs", "run", "tests/e2eIsolationGuard.test.ts"],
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
    print("「浏览器级隔离纪律」守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「浏览器级隔离纪律」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
