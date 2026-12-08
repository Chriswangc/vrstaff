"""
================================================================
脚本名: scripts/dev/build_pack_kg_seed.py
作用: 把 `data/mock/*.json` 的图谱部分转成 IT 包的 `kg/seed.json`
================================================================
设计思路:
  1. 图谱种子的**内容**是领域数据（系统、错误码、制度、团队），
     与 FAQ 一样属于"这个垂类有什么"。它不该继续躺在 `data/mock/`
     （那是**产品代码的**数据目录，切片 1 要删掉）。

  2. ⭐ 一次性脚本，不进产品路径：
     产物落盘在包里，产品运行时**不**读 mock/*.json。
     想更新包里的种子 ⇒ 重跑本脚本。

  3. ⚠️ 关系（relations）的推导逻辑从 `data/seed_data.py` 搬过来 ——
     那段逻辑本身是**领域知识**（"哪个功能由哪个系统提供"），
     但它的**推导规则**（按 name 前缀匹配系统、按 category 归组）也是领域知识。

用法:
  cd backend && python scripts/dev/build_pack_kg_seed.py
================================================================
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

MOCK_DIR = BACKEND_ROOT / "data" / "mock"
DST = REPO_ROOT / "packs" / "it_support" / "kg" / "seed.json"

#: 系统名 → 所属的"系统前缀"（用于关系推导）。
#: ⚠️ 领域知识：系统名以哪个词开头，就归属到那个系统。
SYSTEM_PREFIXES = ("支付", "订单", "用户", "数据", "权限", "工单", "日志", "监控")


def _load(name: str) -> list[dict]:
    path = MOCK_DIR / f"{name}.json"
    if not path.exists():
        print(f"[WARN] 源文件缺失: {path}")
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _system_of(name: str) -> str:
    """从实体名反推它属于哪个系统（领域规则）。

    ⚠️ 规则本身是**领域知识**（这套 mock 数据里的系统命名规律），
    不是通用算法 —— 换域时这段要跟着改。
    """
    for prefix in SYSTEM_PREFIXES:
        if name.startswith(prefix) or prefix in name:
            return prefix
    return ""


def _build_relations(
    systems: list[dict],
    features: list[dict],
    faqs: list[dict],
    error_codes: list[dict],
    policies: list[dict],
) -> list[dict]:
    """按领域规则推导关系。

    ⚠️ 与 `data/seed_data.py::_build_relations_from_data` 同源，
       但**不**依赖那个模块（它会 import 产品代码）。
    """
    rels: list[dict] = []

    # ---- Feature → 所属系统（按 features 里的 module 字段）----
    system_names = {s["name"] for s in systems}
    for f in features:
        module = f.get("module", "")
        target = next((s for s in system_names if module and module in s), "")
        if target:
            rels.append(
                {"from": ["Product", target], "to": ["Feature", f["name"]], "type": "HAS_FEATURE"}
            )

    # ---- ErrorCode → 所属系统的功能 ----
    for ec in error_codes:
        code = ec.get("code", "")
        owner = _system_of(code)
        if not owner:
            continue
        target = next(
            (s for s in system_names if owner in s),
            "",
        )
        if target:
            rels.append(
                {
                    "from": ["Product", target],
                    "to": ["ErrorCode", code],
                    "type": "HAS_FAQ",
                }
            )

    # ---- Policy → 系统（按 policy 的 name 里的系统词）----
    for p in policies:
        owner = _system_of(p.get("name", ""))
        target = next((s for s in system_names if owner and owner in s), "")
        if target:
            rels.append(
                {"from": ["Policy", p["name"]], "to": ["Product", target], "type": "GOVERNS"}
            )

    # ---- FAQ → 系统（按 category 归组到最接近的系统）----
    for faq in faqs:
        cat = faq.get("category", "")
        target = next((s for s in system_names if cat and cat in s), "")
        if target:
            rels.append(
                {"from": ["Product", target], "to": ["FAQ", faq["question"]], "type": "HAS_FAQ"}
            )

    return rels


def main() -> int:
    systems = _load("systems")
    faqs = _load("faqs")
    error_codes = _load("error_codes")
    policies = _load("policies")

    # features 不在单独的 mock 文件里 —— 它由 systems 的功能清单派生。
    # 现有的 seed 逻辑从 fallback 拿 4 条 feature；这里同样从 fallback 取，
    # 保证与重构前的图谱内容**一致**（逐字保兼容优先）。
    sys.path.insert(0, str(BACKEND_ROOT))
    from data.seed_data import _FALLBACK_DATA  # noqa: PLC0415

    features = _FALLBACK_DATA.get("features", [])
    departments = _FALLBACK_DATA.get("departments", [])
    restrictions = _FALLBACK_DATA.get("restrictions", [])
    price_plans = _FALLBACK_DATA.get("price_plans", [])

    seed = {
        "nodes": {
            "Product": systems,
            "Feature": features,
            "FAQ": [
                {
                    "name": f["question"],
                    "answer": f.get("answer", ""),
                    "category": f.get("category", ""),
                    "tags": f.get("tags", []),
                    "priority": f.get("priority", 3),
                }
                for f in faqs
            ],
            "ErrorCode": error_codes,
            "Policy": policies,
            "Department": departments,
            "Restriction": restrictions,
            "PricePlan": price_plans,
        },
        "relations": _build_relations(systems, features, faqs, error_codes, policies),
    }

    DST.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
    #   ⇒ 产物行尾与 `.gitattributes` 的 `eol=lf` 冲突
    #   ⇒ 而 `seed.json` 会被守卫按行锚点比对 ⇒ 失配。
    DST.write_bytes(json.dumps(seed, ensure_ascii=False, indent=2).encode("utf-8"))

    counts = {k: len(v) for k, v in seed["nodes"].items()}
    print(f"已生成图谱种子 → {DST}")
    print("节点:", ", ".join(f"{k}={v}" for k, v in counts.items()))
    print("关系:", len(seed["relations"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
