"""自证红探针：把生成器改回 `write_text` ⇒ 新守卫必须变红。

一次性脚本（用完即删）。按字节读写，避免 Windows 行尾转换。

⚠️ 路径**必须按脚本自身位置解析**（2026-12-06 实测修）：
   早先写死 `pathlib.Path("backend/scripts/dev/readme_test_counts.py")`
   ⇒ 只能从**仓库根**跑；用安全包装器（cwd = `backend/`）跑时
   `FileNotFoundError` ⇒ 探针自己先崩了，看起来像"守卫没牙齿"。
   ⇒ 目标按 `__file__` 解析，pytest 的 cwd 固定成 backend 根。
"""

import pathlib
import subprocess
import sys

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "scripts" / "dev" / "readme_test_counts.py"
ORIG = TARGET.read_bytes()

#: 把 `write_bytes(...)` 改回 `write_text(...)` —— 模拟「有人新写了生成器，
#: 又用了 write_text」这个真实场景。
MUTATIONS = [
    (
        b'ARTIFACT.write_bytes(\n        (json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True) + "\\n").encode("utf-8")\n    )',
        b'ARTIFACT.write_text(\n        json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True) + "\\n",\n        encoding="utf-8",\n    )',
    ),
]


def main() -> int:
    out = ORIG
    for old, new in MUTATIONS:
        if old in out:
            out = out.replace(old, new)
            break
        # 退一步：更宽松的匹配（缩进可能不同）
        if b"ARTIFACT.write_bytes(" in out:
            out = out.replace(b"ARTIFACT.write_bytes(", b"ARTIFACT.write_text(", 1)
            break
    else:
        print("❌ 变异锚点没找到 ⇒ 探针自身失效")
        return 2
    try:
        TARGET.write_bytes(out)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/test_generator_line_ending_guard.py",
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
    tail = [line for line in (proc.stdout or "").splitlines() if "failed" in line or "passed" in line]
    print("MUTATED-RESULT:", tail[-1] if tail else (proc.stdout or "")[-400:])
    if proc.returncode == 0:
        print("❌ 守卫在变异后仍然绿 ⇒ 它没有牙齿")
        return 1
    print("✅ 守卫在变异后变红 ⇒ 它有牙齿")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
