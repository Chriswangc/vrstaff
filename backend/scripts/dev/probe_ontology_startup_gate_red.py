#!/usr/bin/env python
"""「`./start.sh ontology` 弱默认值闸门」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

2026-12-15 给 `start.sh::cmd_ontology` 加了弱默认值闸门（缺 .env 从上游模板复制后，
若还有公开默认密钥/口令 ⇒ 拒绝启动、一次 docker 都不调）。这条闸门最容易「看起来在守」
的地方（全部**不会自己报错**）：

  · 闸门调用被绕过（只告警不拦）⇒ 公开默认值照样监听起来;
  · 弱默认值清单里漏了键（如 AUTH_SECRET）⇒ 照抄模板也能通过;
  · 空值判据被摘掉（AUTH_SECRET= 等于没设却放行）⇒ 弱口令留成空串;
  · 拒绝信息把键值打印出来 ⇒ 把用户刚填的真密钥打进终端/日志;
  · 闸门过了之后不调 docker compose（永远红 ⇒ 也是坏的）。

⚠️ **只支持就地模式**：守卫直接跑真实仓库里的 `start.sh`，隔离副本里没有它。

用法：
    python backend/scripts/dev/probe_ontology_startup_gate_red.py [--only 0,1] [--verbose]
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

TARGET = REPO_ROOT / "start.sh"
GUARD = "tests/test_ontology_startup_gate_guard.py"

T_TEMPLATE_BLOCKED = "test_upstream_template_is_blocked_and_key_names_are_listed"
T_EMPTY_BLOCKED = "test_empty_secret_is_blocked"
T_WEAK_ENV_REFUSES = "test_existing_weak_env_refuses_without_calling_docker"

BASELINE_CASES = (
    T_TEMPLATE_BLOCKED,
    T_EMPTY_BLOCKED,
    T_WEAK_ENV_REFUSES,
)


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
        "闸门调用被绕过（只告警不拦）",
        [(
            '    local unreplaced\n'
            '    if ! unreplaced=$(ao_env_unreplaced_keys "$AO_DIR/.env"); then\n',
            '    local unreplaced\n'
            '    unreplaced=""  # 变异: 闸门被绕过\n'
            '    if false; then\n',
        )],
        T_WEAK_ENV_REFUSES,
    ),
    (
        "弱默认值清单漏掉 AUTH_SECRET",
        [(
            "AUTH_SECRET|myverylongsecret123 change-me\n",
            "AUTH_SECRET|__never_a_weak_value__\n",
        )],
        T_TEMPLATE_BLOCKED,
    ),
    (
        "空值不再算「没填」（AUTH_SECRET= 被放行）",
        [(
            '        if [ -z "$value" ]; then\n'
            '            unreplaced+=("$key")\n'
            '            continue\n'
            '        fi\n',
            '        if false; then  # 变异: 空值不算未替换\n'
            '            unreplaced+=("$key")\n'
            '            continue\n'
            '        fi\n',
        )],
        T_EMPTY_BLOCKED,
    ),
    (
        "拒绝信息把键值打印出来（泄露面）",
        [(
            '    printf \'%s\\n\' "${unreplaced[@]}" | sort -u\n',
            '    printf \'%s\\n\' "${unreplaced[@]}" "myverylongsecret123" | sort -u  # 变异: 回显值\n',
        )],
        T_TEMPLATE_BLOCKED,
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
    print("「AO 弱默认值闸门」守卫 自证红探针（就地模式）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    if not args.skip_baseline:
        for case in BASELINE_CASES:
            code, out = _run(case)
            if code != 0:
                print(f"[FAIL] 基线就不绿: {case}（退出码 {code}）⇒ 先修守卫，再谈自证红")
                print(out[-2500:])
                return 2
            print(f"[BASE] {case} 绿")

    original = TARGET.read_bytes()
    failures: list[str] = []
    concurrent: list[str] = []

    try:
        for name, edits, case in mutations:
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（start.sh 变了？）→ {TARGET.name}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(TARGET, mutated)
                code, out = _run(case)
            finally:
                warning = _restore(TARGET, original, mutated)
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
        if TARGET.read_bytes() != original:
            _write_bytes_retry(TARGET, original)

    print()
    print("ℹ️ 就地模式：start.sh 已按**字节**还原（若下方有告警，请人工核对）")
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
    print(f"✅ {len(mutations)} 条「AO 弱默认值闸门」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
