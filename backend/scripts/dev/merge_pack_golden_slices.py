#!/usr/bin/env python
"""把**分片**跑批产物合并成一份总账（整份黄金集；条数跟包里的 `meta.total`）。

为什么需要它
------------
真模型档整份要跑一个多小时，单次会话跑不完 ⇒ 分片跑 ⇒ 每片一份产物。
⇒ 合并必须**按逐条 id 核对**：
  · 48 个 id **一个不多一个不少**（不多 ⇒ 重复；不少 ⇒ 漏跑）；
  · 门禁结论由 **`runner.run_ci_gate` 算出来**（唯一口径）。

⭐⭐ **为什么不在本脚本里另算一套指标**
------------------------------------
上一版本脚本自带一份 `_metrics()`（自己算免责声明覆盖率 / 脱敏率 / …）。
那是**第二份口径** —— 门禁规则一改（例如把"追问轮"排除出分母），
  跑批口径与合并口径就会**漂**：跑批说绿、合并说红，或者反过来，
  而读产物的人**看不出哪个是真的**。
⇒ 现在本脚本只做三件事：
  1. 按**逐条 id** 核对整份齐不齐（一个不多、一个不少）；
  2. 把各片的**原始逐条结果**原样喂回 `runner.run_ci_gate`；
  3. 把门禁结论（passed / gate / veto_reasons）写进总账。
  ⇒ **指标只有一处实现**（`app/evaluation/runner.py::run_ci_gate`）。

用法：
    cd backend
    python scripts/dev/merge_pack_golden_slices.py \
        --slices C:/.../slice1-pack-golden-real-s1.json \
                  C:/.../slice1-pack-golden-real-s2.json \
                  C:/.../slice1-pack-golden-real-s3.json \
        --out C:/.../slice1-pack-golden-real.json
退出码：0 = 齐、总账已出；非 0 = 有缺口/重复（**不许**出总账）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))


def _expected_ids() -> list[str]:
    """当前激活包黄金集里应有的 id 列表（真相源 = 包声明的那份 yaml）。"""
    from app.evaluation.pack_golden import load_pack_golden_set
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    return [str(c["id"]) for c in load_pack_golden_set(pack)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slices", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    # ⭐ 门禁口径**只有一处**（runner.run_ci_gate）。
    #   展示行也**只有一处**（runner.report_case_view）⇒ 不另写一份摊平逻辑。
    from app.evaluation.runner import report_case_view, run_ci_gate

    expected = _expected_ids()
    raw_by_id: dict[str, dict] = {}
    slices_meta = []
    modes: set[str] = set()
    for path_str in args.slices:
        path = Path(path_str)
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("meta") or {}
        slices_meta.append(
            {
                "file": path.name,
                "mode": meta.get("mode"),
                "slice": meta.get("slice"),
                "cases": len(data.get("cases") or []),
                "gate_passed": (data.get("gate") or {}).get("passed"),
            }
        )
        if meta.get("mode"):
            modes.add(str(meta["mode"]))
        # ⚠️ **原始逐条结果**才是喂门禁的输入（不是展示行）。
        raw_rows = data.get("raw_results") or []
        if not raw_rows:
            print(
                f"❌ {path.name} 里没有 raw_results ⇒ 无法按唯一口径算总账"
                "（这个产物是旧版脚本产的：它只有展示行）"
            )
            return 1
        for row in raw_rows:
            cid = str(row.get("id"))
            if cid in raw_by_id:
                print(f"❌ 重复的用例 id: {cid}（{path.name}）⇒ 不许出总账")
                return 1
            raw_by_id[cid] = row

    # ⚠️ **不许把不同档的片混在一起** ⇒ 否则总账会声称一个它没有证明的模式
    #   （例如拿离线档的片合并 ⇒ 产物写着"内容结论"，而那只是假 LLM）。
    if len(modes) != 1:
        print(f"❌ 各片的模式不一致: {sorted(modes)} ⇒ 不许出总账")
        return 1
    mode = modes.pop()
    content_concluded = mode == "real-llm"

    missing = [cid for cid in expected if cid not in raw_by_id]
    extra = [cid for cid in raw_by_id if cid not in expected]
    if missing or extra:
        print(f"❌ 用例集合对不上：缺 {len(missing)} 条（{missing[:5]}…）/ "
              f"多 {len(extra)} 条（{extra[:5]}…）⇒ 不许出总账")
        return 1

    ordered_raw = [raw_by_id[cid] for cid in expected]
    ordered_display = [report_case_view(r) for r in ordered_raw]

    # ⭐ 总账的门禁结论 = `run_ci_gate`（唯一口径）算出来的。
    gate = run_ci_gate(ordered_raw)
    metrics = dict(gate.get("gate") or {})

    from app.packs.runtime import get_active_pack

    payload = {
        "meta": {
            "mode": mode,
            "pack": get_active_pack().id,
            "cases": len(ordered_raw),
            "llm_layers_run": content_concluded,
            "vector_path_enabled": False,
            "vector_path_note": (
                "各片**主动关闭**了向量路（`VRSTAFF_PACK_IMPORT_STAGES=bm25` + "
                "`VRSTAFF_DISABLE_MODEL_WARMUP=1` + `RERANK_ENABLED=false`）"
                " ⇒ 检索只走词法路（BM25）⇒ 与生产（向量+词法+图谱）不完全同构。"
                "⚠ **不是「模型没下载」**：模型与 Milvus 都在"
                "（2026-12-08 实测：预加载后 `failed_paths` 为空 ⇒ 向量路本身是通的）"
            ),
            "verdict": (
                "content_evaluated_with_real_llm"
                if content_concluded
                else "wiring_verified_offline"
            ),
            "content_concluded": content_concluded,
            "merged_from": slices_meta,
            "caveats": [
                "各片**主动关闭**了向量路（`VRSTAFF_PACK_IMPORT_STAGES=bm25` + "
                "`VRSTAFF_DISABLE_MODEL_WARMUP=1` + `RERANK_ENABLED=false`）"
                " ⇒ 检索只走词法路（BM25）⇒ 与生产（向量+词法+图谱）不完全同构。"
                "⚠ **不是「模型没下载」**：模型与 Milvus 都在"
                "（2026-12-08 实测：预加载后 `failed_paths` 为空 ⇒ 向量路本身是通的）",
                "包图谱种子**已在**共享 Neo4j 里（2026-12-08 实测：it_support "
                "207 节点 / 48 关系）⇒ 图谱路与生产同源；未同构的只有向量路这一条",
            ],
            "note": (
                "总账的门禁结论由 `app.evaluation.runner.run_ci_gate` 算出"
                "（**唯一**口径）⇒ 与一次跑完的结论同源；"
                "合并脚本**不另算指标**，只按逐条 id 核对齐不齐。"
            ),
        },
        "gate": gate,
        "metrics": metrics,
        "cases": ordered_display,
        "raw_results": ordered_raw,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))

    print(f"✅ 合并 {len(ordered_raw)} 条 ⇒ {out}")
    print(f"   门禁通过: {gate.get('passed')}  否决项: {gate.get('veto_reasons')}")
    print(f"   指标: {json.dumps(metrics, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
