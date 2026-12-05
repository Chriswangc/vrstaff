"""
================================================================
脚本名: scripts/dev/build_pack_faqs.py
作用: 把 `data/mock/faqs.json` 转成 IT 包的**知识文档**（Markdown）
================================================================
设计思路:
  1. 为什么 FAQ 要变成文档？
     规约决定：包内**只有文档一种知识** —— FAQ 作为独立集合会多出一条
     豁免路径（`FAQ_SCOPE_POLICY`），而那条路径本身就是"检索范围没受控"
     的入口。FAQ 变文档后，检索范围统一由 `permitted_doc_ids` 管。

  2. ⭐ **一次性脚本，不进产品路径**：
     转换是一次性的数据搬迁，跑完产物就落盘在包里了。
     产品运行时**不**读 faqs.json —— 所以这个脚本放在 scripts/dev/ 下，
     不进 app/。

  3. ⚠️ 产物是**生成物**：改了 faqs.json 想更新包里的文档，要重跑本脚本。
     这一点写进 packs/it_support/knowledge/README.md 里。

用法:
  cd backend && python scripts/dev/build_pack_faqs.py
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

SRC = BACKEND_ROOT / "data" / "mock" / "faqs.json"
DST_DIR = REPO_ROOT / "packs" / "it_support" / "knowledge" / "faq"


def render(item: dict) -> str:
    """一条 FAQ → Markdown。"""
    tags = item.get("tags") or []
    meta = [f"分类：{item.get('category', '')}"]
    if tags:
        meta.append(f"标签：{'、'.join(tags)}")
    if item.get("priority"):
        meta.append(f"优先级：{item['priority']}")
    return "\n".join(
        [
            f"# {item['question']}",
            "",
            "> " + " ｜ ".join(meta),
            "",
            item.get("answer", ""),
            "",
        ]
    )


def main() -> int:
    if not SRC.exists():
        print(f"源文件不存在: {SRC}")
        return 1
    items = json.loads(SRC.read_text(encoding="utf-8"))
    DST_DIR.mkdir(parents=True, exist_ok=True)

    # 先清掉上一轮的产物（避免删掉的 FAQ 残留在包里）
    for old in DST_DIR.glob("*.md"):
        old.unlink()

    by_cat: dict[str, int] = {}
    for i, item in enumerate(items, start=1):
        cat = item.get("category", "未分类")
        by_cat[cat] = by_cat.get(cat, 0) + 1
        name = f"{i:03d}_{cat}.md"
        # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
        #   ⇒ 产物行尾与 `.gitattributes` 的 `eol=lf` 冲突。
        (DST_DIR / name).write_bytes(render(item).encode("utf-8"))

    print(f"已生成 {len(items)} 条 FAQ 文档 → {DST_DIR}")
    print("分类分布:", ", ".join(f"{k}={v}" for k, v in sorted(by_cat.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
