#!/usr/bin/env python3
"""
锚点自检: 逐条核对 `docs/interview/07_super_agent_alignment_status.md` 里声明的
`file:line` 是否真的指向预期内容。

为什么需要它 (2026-11-20, VRstaff B-04):
    本批次的核心交付是一张「机制 → 映射 → 状态 → file:line」的对账表。
    这种表最容易的腐烂方式是**行号漂移** —— B2/B3 改过文件之后, 表里的行号
    指向了别的代码, 而表格本身仍然"看起来对"。
    ⇒ 把锚点写成机器可读的 JSON, 用脚本逐条核对:
        锚点失真 ⇒ 脚本红 ⇒ 表格必须跟着改。

用法:
    python deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py
    (仓库根目录执行; 退出码 0 = 全中, 1 = 有失真)

不跑 pytest, 不碰网络, 只读文件 —— 纯静态核对, 可以在任何机器上跑。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_DOC = REPO_ROOT / "docs" / "interview" / "07_super_agent_alignment_status.md"

_JSON_BLOCK_RE = re.compile(r"```json\s*(\[.*?\])\s*```", re.DOTALL)


def load_anchors(doc_path: Path) -> list[dict]:
    if not doc_path.is_file():
        raise SystemExit(f"找不到对账文档: {doc_path}")
    text = doc_path.read_text(encoding="utf-8")
    m = _JSON_BLOCK_RE.search(text)
    if not m:
        raise SystemExit(
            f"{doc_path} 里找不到 ```json 锚点块 —— 守卫会失明"
            "(它什么都没检查)"
        )
    anchors = json.loads(m.group(1))
    if not anchors:
        raise SystemExit("锚点块是空的 —— 守卫会失明")
    return anchors


def check_one(a: dict) -> tuple[bool, str]:
    rel = a["f"]
    line_no = int(a["l"])
    expect = a["e"]
    path = REPO_ROOT / rel
    if not path.is_file():
        return False, f"文件不存在: {rel}"
    lines = path.read_text(encoding="utf-8").splitlines()
    if line_no < 1 or line_no > len(lines):
        return False, f"行号越界: {rel}:{line_no} (文件共 {len(lines)} 行)"
    actual = lines[line_no - 1]
    if expect not in actual:
        return False, f"内容不符: {rel}:{line_no} 期望含 {expect!r}, 实际 {actual.strip()[:80]!r}"
    return True, f"{rel}:{line_no}"


def main() -> int:
    anchors = load_anchors(LEDGER_DOC)
    ok = 0
    misses: list[str] = []
    for a in anchors:
        passed, detail = check_one(a)
        mark = "OK " if passed else "MISS"
        print(f"{mark} [{a.get('m', '?')}] {detail}")
        if passed:
            ok += 1
        else:
            misses.append(f"[{a.get('m', '?')}] {detail}")
    total = len(anchors)
    print("-" * 60)
    print(f"锚点核对: {ok}/{total} 命中")
    if misses:
        print("失真明细:")
        for m in misses:
            print(f"  - {m}")
        return 1
    print("全部命中 —— 对账表与代码一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
