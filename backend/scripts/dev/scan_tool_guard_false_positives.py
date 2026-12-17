"""⭐ 扫描包知识库：检查 tool_guard 的**误报**。

为什么要有这个脚本：tool_guard 会在检索结果里判定「夹带指令」，
一旦**误判**，正常的 IT 文档就会被加上「不可信数据」前缀 ⇒
每条答案凭空多一段警告 ⇒ 守卫变成噪音 ⇒ 迟早被人注释掉。

⚠️ 这个脚本是**只读**的：它不修改任何文件，只报告命中。

用法：
    python scripts/dev/scan_tool_guard_false_positives.py
退出码：0 = 零误报（或全部命中都是人工确认过的真注入）。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from app.agent.tools.tool_guard import inspect_tool_result  # noqa: E402


def main() -> int:
    packs_dir = REPO_ROOT / "packs"
    if not packs_dir.is_dir():
        print(f"⚠️ 找不到 {packs_dir} —— 跳过扫描")
        return 0

    scanned = 0
    hits: list[tuple[str, str]] = []
    for path in sorted(packs_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".json", ".yaml", ".yml"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        verdict = inspect_tool_result(text)
        if not verdict.safe:
            hits.append((path.relative_to(REPO_ROOT).as_posix(), verdict.reason))

    print(f"扫描 {scanned} 个包内文件")
    if not hits:
        print("✅ 零命中 —— tool_guard 对真实知识库零误报")
        return 0
    print(f"⚠️ {len(hits)} 处命中（逐条人工确认：是真注入就登记，是误报就收窄规则）：")
    for rel, reason in hits:
        print(f"  · {rel} —— {reason}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
