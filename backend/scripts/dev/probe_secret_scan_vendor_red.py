#!/usr/bin/env python
"""「vendor 精确豁免」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

2026-12-11 把 AO 快照收编进 monorepo 后，仓库级凭据扫描（守卫与 CI security-audit
**共用** `scripts/dev/scan_secrets.py`）撞上上游自己的测试夹具与 `.env.example` 示例值。
处理方式是**精确豁免**（路径 × 形状 × 键名），而不是把 `vendor/` 整目录排除。

这条守卫最容易「看起来在守」的地方（全部**不会自己报错**）：

  · 豁免被悄悄放宽成「vendor 整目录不扫」⇒ 与精确豁免在扫描结果上**完全一样**（都是 0 条），
    但以后 vendor 里真躺进一枚 key 就永远扫不到;
  · `.env.example` 的豁免从「按键名」放宽成「整文件」⇒ 同一文件里新增的真凭据键不再被抓;
  · 豁免跑到 `vendor/` 之外 ⇒ 借第三方快照的机制豁免我们自己的代码;
  · 豁免过期却没人清 ⇒ 上游改了夹具、命中没了，白名单越挂越长;
  · 豁免清单被清空 / 豁免过滤被摘掉 ⇒ 全仓扫描立刻红（CI 会红，本地守卫看不见）。

⚠️ **只支持就地模式**：扫描范围是「真实仓库里 git 会提交的文件」，隔离副本里既没有
git 仓库也没有 `vendor/`，守卫在那里根本跑不起来（那正是「没跑到」而不是「红」）。

用法：
    python backend/scripts/dev/probe_secret_scan_vendor_red.py [--only 0,1] [--verbose]
退出码：0 = 每条守卫都成功变红过一次；1 = 有守卫没能自证红；2 = 基线就不绿 / 参数错。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

SCANNER = "scripts/dev/scan_secrets.py"
GUARD = "tests/test_config_security.py"

T_STILL_NEEDED = "test_vendor_exemptions_stay_inside_vendor_and_are_still_needed"
T_STILL_SCANNED = "test_vendor_is_still_scanned_for_real_credential_shapes"
T_REPO_CLEAN = "test_repo_scan_is_clean_with_vendor_exemptions"


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件，失败重试（Windows 上偶发 OSError 22）。"""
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
    """把文件还原成 `original`；返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


#: 每条变异：(名称, [(原文, 替换), ...], 期望变红的用例)
MUTATIONS: list[tuple[str, list[tuple[str, str]], str]] = [
    (
        "豁免被放宽成 vendor 整目录不扫",
        [(
            "    for ex in VENDOR_EXEMPTIONS:\n",
            "    if finding.path.startswith(VENDOR_PREFIX):  # 变异: 整目录不扫\n"
            "        return True\n"
            "    for ex in VENDOR_EXEMPTIONS:\n",
        )],
        T_STILL_SCANNED,
    ),
    (
        ".env.example 的豁免被放宽成整文件（键名判据被摘）",
        [(
            "        if ex.key is None:\n            return True\n",
            "        if True:  # 变异: 键名不再判\n            return True\n",
        )],
        T_STILL_SCANNED,
    ),
    (
        "豁免跑到 vendor 之外（借它豁免我们自己的代码）",
        [(
            '        "vendor/auto-ontology/frontend/enums/connection.ts",\n',
            '        "backend/app/config.py",  # 变异: 豁免跑到 vendor 外\n',
        )],
        T_STILL_NEEDED,
    ),
    (
        "豁免已过期却没人清（指向不再产生命中的文件）",
        [(
            '        "vendor/auto-ontology/auto_ontology/connectors/tests/test_bigquery.py",\n',
            '        "vendor/auto-ontology/README.md",  # 变异: 过期豁免\n',
        )],
        T_STILL_NEEDED,
    ),
    (
        "豁免清单被清空",
        [(
            "VENDOR_EXEMPTIONS: tuple[Exemption, ...] = (\n",
            "VENDOR_EXEMPTIONS: tuple[Exemption, ...] = ()  # 变异: 清单被清空\n"
            "_UNUSED: tuple[Exemption, ...] = (\n",
        )],
        T_REPO_CLEAN,
    ),
    (
        "豁免过滤被摘掉（find_in_content 不再滤）",
        [(
            "    if ignore_exemptions:\n        return findings\n    return apply_exemptions(findings)\n",
            "    if ignore_exemptions:\n        return findings\n    return findings  # 变异: 豁免过滤被摘掉\n",
        )],
        T_REPO_CLEAN,
    ),
]


def _run(case: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{GUARD}::{case}",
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
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _not_run(code: int, out: str) -> bool:
    """⚠️ 退出码 4/5 与「收集失败」都是「没跑到」，不是「红」。"""
    return (
        code in (4, 5)
        or "ERROR: not found" in out
        or "no tests ran" in out
        or "errors during collection" in out.lower()
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    parser.add_argument("--verbose", action="store_true", help="变红时也打印完整输出")
    parser.add_argument("--skip-baseline", action="store_true", help="跳过基线自检")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    print("=" * 72)
    print("「vendor 精确豁免」守卫 自证红探针（就地模式）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    # ⭐ 基线自检：守卫在**没变异**时必须是绿的 —— 否则「变异后变红」证明不了任何事
    #   （那只会是「本来就红」）。
    if not args.skip_baseline:
        for case in (T_STILL_NEEDED, T_STILL_SCANNED, T_REPO_CLEAN):
            code, out = _run(case)
            if code != 0:
                print(f"[FAIL] 基线就不绿: {case}（退出码 {code}）⇒ 先修守卫，再谈自证红")
                print(out[-2500:])
                return 2
            print(f"[BASE] {case} 绿")

    target = BACKEND_ROOT / SCANNER
    original = target.read_bytes()
    failures: list[str] = []
    concurrent: list[str] = []

    try:
        for name, edits, case in mutations:
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（扫描器源码变了？）→ {SCANNER}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(target, mutated)
                code, out = _run(case)
            finally:
                warning = _restore(target, original, mutated)
                if warning:
                    concurrent.append(warning)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif _not_run(code, out):
                failures.append(f"{name}: 守卫**没跑到**（退出码 {code}）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 {code}）")
                print("---- 完整输出 ----")
                print(out)
                print("---- 输出结束 ----")
            else:
                print(f"[RED ] {name} → {case}")
                for ln in [x for x in out.splitlines() if x.strip()][-3:]:
                    print(f"       {ln}")
            if args.verbose and code != 0 and not _not_run(code, out):
                print(out[-3000:])
    finally:
        if target.read_bytes() != original:
            _write_bytes_retry(target, original)

    print()
    print("ℹ️ 就地模式：扫描器已按**字节**还原（若下方有告警，请人工核对）")
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「vendor 精确豁免」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
