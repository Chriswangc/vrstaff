#!/usr/bin/env python
"""「拓展只读 + 状态真值」新增守卫的**自证红**探针。

对应本轮补的 5 条用例（切包不串味 / 夹具包驱动 / 管理员看得见 config /
汇总 active 口径 / unavailable 走真实夹具包）：

  ① 列表里混入**别的包**的 server（列表不再是包驱动的）
  ② 绑定岗位与包脱钩
  ③ config 脱敏**连管理员一起脱**（正向对照被破坏）
  ④ 汇总的 `active` 把「声明了几个」当成「跑着几个」
  ⑤ `unavailable` 被渲成 `error`

运行方式：
    python backend/scripts/dev/probe_extension_status_truth_red.py [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 默认**隔离副本**模式：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
   临时目录，在副本里变异与运行 ⇒ **工作树一个字节都不动**。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

API_REL = "tests/test_extensions_api.py"
TRUTH_REL = "tests/test_extension_status_truth.py"
EXT_REL = "app/api/extensions.py"
BIND_REL = "app/agent/tools/toolbinding.py"

#: ⭐ 探针跑测试时**注入**的环境变量（**不复制 `.env`** —— 里面有真凭据）。
#:
#: `JWT_SECRET_KEY` 是**必须**的：登录端点要签发 token ⇒ 没有它，用例在
#: **setup 阶段**就抛 RuntimeError ⇒ 探针会把「用例没跑起来」当成
#: 「守卫变红」⇒ **假红**（比假绿更坏：它让人以为守卫有效）。
#: ⇒ 用一个**固定长度 ≥32 字节**的探针专用值（不是真密钥，泄露也无害）。
PROBE_ENV: dict[str, str] = {
    "JWT_SECRET_KEY": "vrstaff-extension-guard-probe-key-not-a-real-secret-0001",
}

#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "列表里混入别的包的 server（列表不再是包驱动的）",
        EXT_REL,
        [(
            "    return rows\n",
            '    rows.append({"id": "ghost_server", "name": "幽灵", "description": "",\n'
            '                 "type": "mcp", "builtin": False, "risk": "READ",\n'
            '                 "bound_roles": [], "config": {}, "status": "unknown",\n'
            '                 "status_detail": "", "probed_at": None})  # 变异: 混入幽灵 server\n'
            "    return rows\n",
        )],
        "test_list_shows_only_the_active_pack_servers",
        API_REL,
    ),
    (
        "绑定岗位与包脱钩（bound_roles 恒空）",
        EXT_REL,
        [(
            '                "bound_roles": list(roles.get(binding.server_id) or []),\n',
            '                "bound_roles": [],  # 变异: 绑定岗位与包脱钩\n',
        )],
        "test_switching_pack_switches_the_list",
        API_REL,
    ),
    (
        "config 脱敏连管理员一起脱（正向对照被破坏）",
        EXT_REL,
        [(
            "    may_manage = user.has_permission(MANAGE_EXTENSIONS_PERMISSION)\n",
            "    may_manage = False  # 变异: 谁都拿不到 config\n",
        )],
        "test_manager_still_sees_the_full_config",
        API_REL,
    ),
    (
        "汇总的 active 把「声明了几个」当成「跑着几个」",
        EXT_REL,
        [(
            '        "active": sum(1 for s in statuses if s == STATUS_ACTIVE),\n',
            '        "active": len(rows),  # 变异: active = 声明数\n',
        )],
        "test_status_endpoint_active_counts_only_probed_through",
        API_REL,
    ),
    (
        "unavailable 被渲成 error（三档串了）",
        EXT_REL,
        [(
            "            status = STATUS_UNAVAILABLE\n",
            "            status = STATUS_ERROR  # 变异: unavailable 被渲成 error\n",
        )],
        "test_pack_declared_broken_server_is_unavailable",
        TRUTH_REL,
    ),
]


def _errors_seen(out: str) -> list[str]:
    """pytest 输出里出现的 ERROR 行（用例在 setup/夹具阶段就炸了 ⇒ 断言没执行）。"""
    hits: list[str] = []
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("ERROR ") or stripped.endswith(" - Ass..."):
            hits.append(stripped)
    return hits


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
        env={**os.environ, **PROBE_ENV, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ **不复制 `.env`**（里面有真凭据）⇒ 改用**环境变量**注入探针需要的
      两样东西：
        · `JWT_SECRET_KEY` —— 登录端点要签发 token，没它 ⇒ 用例在
          **setup 阶段**就抛 RuntimeError ⇒ 探针会把「跑不起来」误判成
          「守卫变红」（**假红**，比假绿更坏）。
        · `PG_DSN` —— 指向**测试库**（父进程已经指向了 ⇒ 直接继承）。
      ⇒ 探针必须能区分「断言失败（真红）」与「用例没跑起来（假红）」。
    """
    tmp = Path(tempfile.mkdtemp(prefix="ext_status_truth_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts", "alembic"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    for rel in ("alembic.ini", "requirements.txt"):
        src = BACKEND_ROOT / rel
        if src.is_file():
            shutil.copy2(src, tmp / "backend" / rel)
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    src = REPO_ROOT / "packs"
    if src.is_dir():
        shutil.copytree(
            src, tmp / "packs", ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地变异（默认隔离副本）")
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
    print("「拓展只读 + 状态真值」守卫 自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root

    try:
        for name, rel_path, edits, case, guard_file in mutations:
            path = root / rel_path
            original = path.read_bytes()
            touched.setdefault(rel_path, original)
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run(case, cwd, guard_file)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是「没跑到」，不是「红」。
            # ⚠️⚠️ **ERROR 也不是红** —— ERROR = 用例在 setup/夹具阶段就炸了
            #   （例：JWT 密钥没注入 ⇒ 登录夹具抛 RuntimeError）
            #   ⇒ 那说明**断言根本没执行** ⇒ 判它红 = 把「跑不起来」
            #     包装成「守卫有效」⇒ **假红比假绿更坏**。
            #   ⇒ 只认 FAILED（断言真的失败）算自证红成功。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1200:])
            elif "error" in _errors_seen(out):
                failures.append(
                    f"{name}: 用例是 **ERROR**（setup 阶段就炸了）⇒ 断言没执行 ⇒ 假红"
                )
                print(f"[FAIL] {name} —— ERROR（不是断言失败）")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if root == BACKEND_ROOT:
        for rel_path, original_bytes in touched.items():
            p = root / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")
    else:
        print("ℹ️ 隔离模式：工作树**一个字节都没动** ⇒ 跳过收尾自检")

    print()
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
    print(f"✅ {len(mutations)} 条守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
