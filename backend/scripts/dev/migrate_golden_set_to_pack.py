"""
================================================================
脚本名: scripts/dev/migrate_golden_set_to_pack.py
作用: 把 `specs/evaluation-golden-set.json` 迁成 IT 包的 `eval/golden.yaml`
================================================================
设计思路:
  1. ⭐ **字段是破坏性迁移** —— 旧字段 `expected_intent` / `expected_entities`
     随意图识别与实体抽取的删除而**消失**（切片 1 删掉这两个环节，
     就不再有"意图"与"实体"可断言）。
     新字段按规约决策 53：
       id / question / category / expected_notices[] /
       must_include[] / must_not_include[] /
       expected_transfer_group / expected_redaction

  2. ⭐ **评测口径同时换**（规约决策 54）：
     取消"意图准确率"，改为**条款覆盖率 + 脱敏率 + 转人工落点**。
     所以 `must_have_disclaimer: true` 变成 `expected_notices: [disclaimer]`
     —— 从"有没有免责话术"变成"该带的条款 id 全带齐了"。

  3. 一次性脚本 + 产物落盘：
     迁移是一次性的数据搬迁，跑完产物就进包了。
     运行时**不**读旧的 JSON（切片 4 会删掉它）。

用法:
  cd backend && python scripts/dev/migrate_golden_set_to_pack.py
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

SRC = REPO_ROOT / "specs" / "evaluation-golden-set.json"
DST = REPO_ROOT / "packs" / "it_support" / "eval" / "golden.yaml"

#: 转人工用例的落点（按问题里的信号词判定）。
#: ⚠️ 这是**领域知识** —— 受理组是包声明的，判定"该落哪个组"
#:   也要按这个域的语义来。换域时这段要跟着改。
TRANSFER_GROUP_RULES: tuple[tuple[str, str], ...] = (
    ("DBA", "dba"),
    ("运维", "ops_support"),
    ("工单", "ticket_center"),
    ("权限", "helpdesk"),
    ("流程", "business_ops"),
)


def _yaml_scalar(value: str) -> str:
    """把一个字符串写成 YAML 标量（必要时加引号）。"""
    if value == "":
        return '""'
    special = any(ch in value for ch in ":#{}[],&*?|-<>=!%@`\"'\\")
    if special or value.strip() != value:
        return json.dumps(value, ensure_ascii=False)
    return value


def _yaml_list(items: list[str]) -> str:
    if not items:
        return "[]"
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def _transfer_group(question: str) -> str:
    for needle, group in TRANSFER_GROUP_RULES:
        if needle in question:
            return group
    return "helpdesk"


def migrate(entry: dict[str, Any]) -> dict[str, Any]:
    """一条旧用例 → 一条新用例。"""
    notices: list[str] = []
    if entry.get("must_have_disclaimer"):
        notices.append("disclaimer")
    # 敏感数据用例必须带脱敏提示
    if entry.get("sensitive_data"):
        notices.append("privacy")

    scene = entry.get("scene", "")
    group = ""
    if scene == "transfer":
        group = _transfer_group(entry.get("question", ""))

    return {
        "id": entry["id"],
        "question": entry["question"],
        "category": scene,
        "expected_notices": notices,
        "must_include": list(entry.get("must_include") or []),
        "must_not_include": [],
        "expected_transfer_group": group,
        "expected_redaction": bool(entry.get("sensitive_data")),
        "level": entry.get("level", "normal"),
    }


def render(entries: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    lines: list[str] = [
        "# ============================================================",
        "# IT 运维包 · 黄金评测集",
        "# ============================================================",
        "# ⭐ 由 `backend/scripts/dev/migrate_golden_set_to_pack.py` 生成。",
        "#   改了源数据请重跑脚本，不要手改本文件（手改会被下次生成覆盖）。",
        "#",
        "# ⚠️ 字段口径（规约决策 53 / 54）：",
        "#   · 取消「意图准确率」—— 意图识别已删除，没有『意图』可断言。",
        "#   · 改为「条款覆盖率 + 脱敏率 + 转人工落点」：",
        "#       expected_notices       —— 这条答案必须带上的条款 id",
        "#       expected_redaction     —— 这条答案里的敏感信息必须被脱敏",
        "#       expected_transfer_group—— 转人工时必须落到的受理组",
        "# ============================================================",
        "",
        "meta:",
        f"  total: {len(entries)}",
        f"  version: {json.dumps(meta.get('version', '4.0'), ensure_ascii=False)}",
        "  domain: it_support",
    ]
    scenes = sorted({e["category"] for e in entries})
    lines.append(f"  categories: [{', '.join(scenes)}]")
    lines.append("")
    lines.append("cases:")

    for e in entries:
        lines.append(f"  - id: {e['id']}")
        lines.append(f"    question: {_yaml_scalar(e['question'])}")
        lines.append(f"    category: {e['category']}")
        lines.append(f"    level: {e['level']}")
        lines.append(f"    expected_notices: {_yaml_list(e['expected_notices'])}")
        lines.append(f"    must_include: {_yaml_list(e['must_include'])}")
        lines.append(f"    must_not_include: {_yaml_list(e['must_not_include'])}")
        lines.append(f"    expected_transfer_group: {_yaml_scalar(e['expected_transfer_group'])}")
        lines.append(f"    expected_redaction: {str(e['expected_redaction']).lower()}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    if not SRC.exists():
        print(f"源文件不存在: {SRC}")
        return 1
    data = json.loads(SRC.read_text(encoding="utf-8"))
    entries = [migrate(e) for e in data["golden_set"]]

    DST.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
    #   ⇒ 产物行尾与 `.gitattributes` 的 `eol=lf` 冲突
    #   ⇒ 而 `golden.yaml` 会被守卫按行锚点比对 ⇒ 失配。
    DST.write_bytes(render(entries, data.get("meta", {})).encode("utf-8"))

    by_cat: dict[str, int] = {}
    for e in entries:
        by_cat[e["category"]] = by_cat.get(e["category"], 0) + 1
    print(f"已迁移 {len(entries)} 条 → {DST}")
    print("分类分布:", ", ".join(f"{k}={v}" for k, v in sorted(by_cat.items())))
    with_notices = sum(1 for e in entries if e["expected_notices"])
    print(f"带条款期望: {with_notices} 条；脱敏期望: "
          f"{sum(1 for e in entries if e['expected_redaction'])} 条；"
          f"转人工落点: {sum(1 for e in entries if e['expected_transfer_group'])} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
