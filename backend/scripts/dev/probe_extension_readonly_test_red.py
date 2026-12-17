"""自证红探针：切片 2 · 2d 的守卫改写 —— 每条守卫能否**自己变红**。

用法:
    python scripts/dev/probe_extension_readonly_test_red.py

纪律: 探针**临时改坏产品代码** ⇒ 目标用例变红 ⇒ **按字节写回还原**。
      绝不用 git checkout / git restore（工作区里有大量合法未提交改动）。

⚠️ 探针自己**不改**被测文件 ⇒ 变异改不倒它 ⇒ 它证明的是
  「产品代码坏了 ⇒ 对应用例确实红」这条性质。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TOOLBINDING = BACKEND_ROOT / "app" / "agent" / "tools" / "toolbinding.py"
EXTENSIONS = BACKEND_ROOT / "app" / "api" / "extensions.py"

sys.path.insert(0, str(BACKEND_ROOT))


def _run_pytest(nodeid: str, db: str) -> tuple[bool, str]:
    """跑一条用例 ⇒ (是否红, 输出摘要)。"""
    env = dict(os.environ)
    env["PG_DSN"] = db
    proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            nodeid,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "--tb=line",
        ],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode != 0, (proc.stdout or "")[-1500:]


class _Broken:
    """临时把产品代码改坏一段（**按字节**），退出时按字节写回。

    ⚠️ 为什么用 bytes 而不是 str: 中文源码按 str 读写会带上编码往返的坑，
      而还原必须**逐字节一致** ⇒ 备份 / 改 / 还原全程走 bytes。
    """

    def __init__(self, path: Path, old: bytes, new: bytes) -> None:
        self.path = path
        self.old = old
        self.new = new
        self.original: bytes = b""

    def __enter__(self) -> _Broken:
        self.original = self.path.read_bytes()
        assert self.old in self.original, (
            f"锚点没命中 {self.path.name}: {self.old[:80]!r}"
        )
        self.path.write_bytes(self.original.replace(self.old, self.new, 1))
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.write_bytes(self.original)


def main() -> int:
    """跑全部红点 ⇒ 逐条结论 ⇒ 退出码非 0 = 有守卫**红不了**。"""
    db = os.environ.get(
        "VRSTAFF_PROBE_PG_DSN",
        "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff_wk2_test",
    )

    cases: list[tuple[str, Path, bytes, bytes, str]] = [
        (
            "tests/actions/test_shell_server.py::test_pack_declared_binding_is_destructive_risk",
            TOOLBINDING,
            b'"risk": "DESTRUCTIVE",',
            b'"risk": "WRITE",',
            "把 shell 的风险档从 DESTRUCTIVE 改成 WRITE ⇒ 安全闸失效",
        ),
        (
            "tests/actions/test_workspace_server.py::test_pack_declared_binding_is_write_risk",
            TOOLBINDING,
            b'"script": "workspace_server.py",',
            b'"script": "no_such_script.py",',
            "把内置 server 的脚本名改坏 ⇒ 绑定不成 ⇒ 断言红",
        ),
        (
            "tests/actions/test_workspace_server.py::test_binding_to_a_role_is_declared_in_the_pack",
            TOOLBINDING,
            b'    declared = {s.id for s in pack.mcp_servers} | set(pack.builtin_tools)',
            b'    declared = {s.id for s in pack.mcp_servers} | set()',
            "让岗位绑定对内置 server 失效 ⇒ 绑定断言红",
        ),
        (
            "tests/test_mcp_tool_discovery_cache.py::test_pack_rows_carry_no_discovery_results",
            EXTENSIONS,
            b'"config": binding.config,',
            b'"config": {**binding.config, "tools": ["read", "write"]},',
            "把发现结果塞进列表行的 config ⇒ 第二份 server 定义 ⇒ 断言红",
        ),
    ]

    problems: list[str] = []
    for nodeid, path, old, new, why in cases:
        with _Broken(path, old, new):
            red, out = _run_pytest(nodeid, db)
        print(f"\n=== {nodeid}")
        print(f"    改坏: {why}")
        print(f"    结果: {'✅ 变红' if red else '❌ 没变红（这条守卫钉不住性质）'}")
        if not red:
            problems.append(f"{nodeid}: 改坏产品代码后仍绿 ⇒ 守卫失效")
            print(out)

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        return 1
    print("\nOK: 全部守卫都能自己变红")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
