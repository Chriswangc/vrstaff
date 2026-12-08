"""自证红探针：把冻结台账渲染的 int 键改回 str 键 ⇒ 守卫必须变红。

一次性脚本（用完即删）。按字节读写，避免 Windows 行尾转换。

⚠️ 路径**必须按脚本自身位置解析**（2026-12-06 实测修）：
   早先写死仓库根相对路径 `backend/scripts/dev/...`
   ⇒ 只能从**仓库根**跑；用安全包装器（cwd = `backend/`）跑时
   `FileNotFoundError` ⇒ 探针自己先崩了，看着像"守卫没牙齿"。
"""

import pathlib
import subprocess
import sys

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "scripts" / "dev" / "map_mutation_matrix_to_slices.py"
ORIG = TARGET.read_bytes()

MUTATIONS = [
    (b"if c.get(1)", b'if c.get("1")'),
    (b"counts_by_slice.get(1, 0)", b"counts_by_slice.get('1', 0)"),
]


def apply() -> bytes:
    out = ORIG
    for old, new in MUTATIONS:
        assert old in out, f"anchor not found: {old!r}"
        out = out.replace(old, new)
    return out


def main() -> int:
    try:
        TARGET.write_bytes(apply())
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/test_mutation_matrix_slice_ledger_guard.py",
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
        )
    finally:
        TARGET.write_bytes(ORIG)
    out = proc.stdout or ""
    tail = [line for line in out.splitlines() if "failed" in line or "passed" in line]
    print("MUTATED-RESULT:", tail[-1] if tail else out[-400:])
    if proc.returncode == 0:
        print("❌ 守卫在变异后仍然绿 ⇒ 它没有牙齿")
        return 1
    print("✅ 守卫在变异后变红 ⇒ 它有牙齿")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
