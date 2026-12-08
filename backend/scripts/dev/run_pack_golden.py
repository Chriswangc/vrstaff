#!/usr/bin/env python
"""「包黄金集」跑批：**离线档**（假 LLM）与**真模型档**（真 key）。

两种模式
--------
| 模式 | LLM | 证明什么 | 产物 |
|---|---|---|---|
| `--mode offline`（默认） | `scripts/dev/fake_llm_server.py` 的**假 LLM** | **接线**通、断言真的执行了（48 条跑完） | `docs/baseline/slice1-pack-golden-offline.json` |
| `--mode real` | `backend/.env` 的**真 key** | **内容**指标（模型答得好不好） | `docs/baseline/slice1-pack-golden-real.json` |

⚠️ **边界必须写进产物**（`meta.content_concluded`）：
  · 离线档 ⇒ `content_concluded: false`（假 LLM 的回答是脚本化的）；
  · 真模型档 ⇒ `content_concluded: true`（内容指标**有**结论），
    但**本次跑批走的是词法路**（本脚本**主动关闭**了向量路）⇒ 必须同时写明
    `vector_path_enabled: false` 与关闭的**原因**（成本选择，不是环境缺失）。

⚠️ 2026-12-08 实测更正（切片 4 · 4-16）：旧文案写「本地模型未下载 ⇒ 向量路不可用」
   —— **这句是错的**：模型早就下载好了（`settings.MODELS_DIR` = `C:/vrstaff-data/models`，
   权重读得动），Milvus 3.0.2 容器也是活的 ⇒ 实测预加载后 `search_documents(...)`
   的 `failed_paths` 为**空** ⇒ 向量路**本身是通的**；真正关掉它的是本脚本的三个开关。

为什么这个脚本存在
------------------
切片 1 的验收第 1 条写的是「**IT 包黄金集通过**」。这句话有两半：
**接线**（评估集随包走 + 断言真的执行）与**内容**（模型答得好不好）。
分开证明 ⇒ 两半都能有据可查，而不是用一半的证据冒充整句。

⚠️⚠️ **环境变量必须在任何 `app.*` import 之前设好** ——
   `app/config.py` 的 `settings` 是 **import 期快照**：先 import 再改
   `os.environ` **不生效** ⇒ 数据根仍是 `.env` 里的生产路径
   ⇒ 评估会把 checkpointer / 会话库**写进生产数据目录**。
   （实测踩过：`C:/vrstaff-data/packs/it_support/checkpoints.db` 被写脏。）
   ⇒ 本脚本的顺序是：**先设 env → 再 import app**，
     并在跑之前**断言**派生路径确实落在临时目录里（不落在就中止）。

跑法
----
    cd backend
    python scripts/dev/run_pack_golden.py --mode offline
    python scripts/dev/run_pack_golden.py --mode real
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

BASELINE = REPO_ROOT / "docs" / "baseline"
OUT_PATHS = {
    "offline": BASELINE / "slice1-pack-golden-offline.json",
    "real": BASELINE / "slice1-pack-golden-real.json",
}

#: 离线档的**边界说明**（写进产物，避免被当成内容结论）。
OFFLINE_CAVEATS = [
    "假 LLM 的兜底回复是**回声提问**（『（假 LLM）已收到: <问题>』）"
    " ⇒ 关键词覆盖**必然偏高**（问题里出现的词就命中）"
    " ⇒ 该指标在本档**不是内容结论**",
    "转人工落点 0%：假 LLM 不会调用 transfer_to_human"
    " ⇒ 落点这条指标在本档**没有样本意义**",
    "内容指标（模型答得好不好）必须用**真模型**（+ Milvus）复跑",
]

#: 真模型档的**边界说明**。
#:
#: ⭐⭐ 2026-12-08 实测更正（切片 4 · 4-16）：
#:   旧文案写「本地嵌入模型未下载（4.5GB）⇒ 向量路不可用」—— **这句是错的**：
#:   模型**早就下载好了**（`settings.MODELS_DIR` = `C:/vrstaff-data/models`，
#:   权重读得动；Milvus 3.0.2 容器也是活的），2026-12-08 实测预加载后
#:   `search_documents(...)` 的 `failed_paths` 为**空** ⇒ 向量路**真的通**。
#:   ⇒ 真正的原因是**本脚本主动把向量路关掉了**（见 `_prepare_env` 的三个开关）。
#:   ⇒ 因此「评测数字是词法路口径」这个**结论不变**，但它的**理由**必须改
#:     —— 否则读者会去「下载模型」，而模型早就在那儿了。
REAL_CAVEATS = [
    "本脚本**主动关闭**了向量路（`VRSTAFF_PACK_IMPORT_STAGES=bm25` + "
    "`VRSTAFF_DISABLE_MODEL_WARMUP=1` + `RERANK_ENABLED=false`）"
    " ⇒ 检索只走了词法路（BM25）⇒ 与生产（向量+词法+图谱）不完全同构。"
    "⚠️ 不是「模型没下载」—— 模型与 Milvus 都在（2026-12-08 实测：预加载后 "
    "`failed_paths` 为空 ⇒ 向量路本身是通的）",
    "包图谱种子**已在**共享 Neo4j 里（2026-12-08 实测：it_support 207 节点 / 48 关系）"
    " ⇒ 图谱路**没有被本档隔离**，与生产同源；未同构的只有向量路这一条",
]


def _prepare_env(data_dir: Path, *, real: bool) -> None:
    """把运行环境指到**临时目录**（必须在任何 app.* import 之前调用）。"""
    os.environ["VRSTAFF_DATA_DIR"] = str(data_dir)
    # 只建**词法路**索引（不需要 Milvus / 嵌入模型）
    os.environ["VRSTAFF_PACK_IMPORT_STAGES"] = "bm25"
    # ⭐⭐ 2026-12-08 实测更正（切片 4 · 4-16）：这三行**主动关掉**了向量路 ——
    #   旧注释写「4.5GB 没下载」是**错的**：模型早就下载好了（`settings.MODELS_DIR`
    #   = `C:/vrstaff-data/models`，权重读得动），Milvus 容器也是活的；
    #   实测预加载后 `search_documents(...)` 的 `failed_paths` 为**空**
    #   ⇒ 向量路**本身是通的**。
    #   ⇒ 保留这三行是因为「评测档不加载 4.4GB 常驻模型」是**刻意的成本选择**
    #     （48 条跑很久，模型常驻会拖慢每一条），**不是**因为模型不存在。
    #   ⇒ 「向量路同构」的评测档**尚未实现**：向量阶段会 `clear_collection`
    #     **共享**的 `{pack_id}__documents` 集合（`app/kernel/importer.py`）
    #     ⇒ 那是对共享数据的**破坏性重建** ⇒ 要跑这一档必须先给评测一个
    #     **隔离的向量库**；否则宁可**不跑**（当前档明确标注「词法路口径」
    #     ⇒ 不作「与生产同构」的结论）。
    os.environ["VRSTAFF_DISABLE_MODEL_WARMUP"] = "1"
    os.environ["MODEL_LOAD_ON_REQUEST"] = "false"
    os.environ["RERANK_ENABLED"] = "false"
    # 关掉后台任务（评估不该顺手起巡检）
    os.environ["TASK_SCHEDULER_ENABLED"] = "false"
    if not real:
        # ⚠️ 离线档：假 LLM 的 key/base url 由 `_run` 在起服务后写进来
        os.environ["LLM_API_KEY"] = "fake-offline-key"


def _assert_isolated(data_dir: Path) -> list[str]:
    """⭐ 断言派生路径**确实**落在临时目录里（否则中止，绝不写生产）。"""
    from app.config import settings

    root = str(data_dir).rstrip("/\\").lower()
    checked: list[str] = []
    for name in ("SQLITE_PATH", "CHECKPOINT_DB_PATH", "BM25_INDEX_PATH", "UPLOAD_DIR"):
        value = str(getattr(settings, name, "") or "")
        checked.append(f"{name}={value}")
        if not value.lower().startswith(root):
            raise RuntimeError(
                f"路径隔离失效：{name}={value} 不在临时数据根 {data_dir} 下 ⇒ "
                "拒绝继续（否则会写生产数据目录）"
            )
    return checked


def _latest_report_rows(report_dir: Path) -> list[dict]:
    """读 runner 落盘的**逐条报告**（最新一份）的 cases 列表。

    ⚠️ 为什么不能只留汇总：分片跑完要**按 id 合并**，
       而"哪几条不合格"也只有逐条行才答得出来。
    """
    files = sorted(report_dir.glob("eval_qa_*.json"))
    if not files:
        return []
    data = json.loads(files[-1].read_text(encoding="utf-8"))
    return list(data.get("cases") or [])


async def _run(
    data_dir: Path,
    tmp_root: Path,
    *,
    real: bool,
    offset: int = 0,
    limit: int | None = None,
) -> dict:
    server = None
    raw_results: list[dict] = []
    if not real:
        # ⭐ 只给**一条**工具剧本（knowledge_search），且**不** advance：
        #   假 LLM 的默认语义是"同一个工具被调过 ⇒ 回纯文本收尾"
        #   ⇒ 每条用例只走 1 次检索 + 1 次作答。
        #   ⚠️ 为什么不用默认剧本：默认里还有 graph_query / document_read
        #   （advance_when_called=True）⇒ 每条用例会连着调好几个工具
        #   ⇒ 48 条 × 每条多轮向量/图谱尝试 ⇒ 跑几十分钟。
        #   本档要证明的是「接线通、断言执行了」，不是「模型会检索几次」。
        from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedToolCall

        scripts = [
            ScriptedToolCall(
                tool_name="knowledge_search",
                args={"query": "{user_text}"},
            ),
        ]
        # ⚠️ `text_replies=[]` ⇒ 不走 `default_text_replies()` ⇒ 不会 import
        #   `app.ingestion.extractor` ⇒ **不会在 env 设好之前拉起 app.config**。
        server = FakeLLMServer(scripts=scripts, text_replies=[]).start()
        os.environ["LLM_BASE_URL"] = server.base_url
    try:
        isolated = _assert_isolated(data_dir)
        print(f"[PackGolden] 路径隔离自检: {'; '.join(isolated)}")

        from app.evaluation import runner

        # 逐条报告落到临时目录（**不污染**仓库里的 eval_reports/）
        tmp_reports = tmp_root / "eval_reports"
        tmp_reports.mkdir(parents=True, exist_ok=True)
        runner.REPORT_DIR = tmp_reports

        # ⭐ **先把包文档灌进词法索引**（规约决策 47 的启动期那一步）：
        #   不灌 ⇒ 检索恒空 ⇒ 每条用例都要反复换词再检索 ⇒ 打满工具步上限。
        from app.kernel.importer import import_pack_documents
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
        report = import_pack_documents(pack, data_root=str(data_dir), stages=("bm25",))
        print(f"[PackGolden] 包文档导入: {report.summary()}")

        gate = await runner.run_full_evaluation(
            limit=limit,
            use_llm_layers=real,
            offset=offset,
            results_out=raw_results,
        )
        from app.kernel.router import close_checkpointer

        await close_checkpointer()
        # ⭐ **逐条结果**也要进产物 —— 只有汇总百分比的话，
        #   "哪几条不合格"没法查、分片跑的账也没法合并核对。
        rows = _latest_report_rows(tmp_reports)
        return {
            "gate": gate,
            "isolated_paths": isolated,
            "report_dir": str(tmp_reports),
            "rows": rows,
            # ⭐ **原始逐条结果**也要进产物 —— 合并时喂回 `runner.run_ci_gate`
            #   算总账（**唯一**口径）。只带展示行的话，合并脚本就得自己
            #   另写一套指标算法 ⇒ 两份口径会漂。
            "raw_results": raw_results,
        }
    finally:
        if server is not None:
            server.stop()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("offline", "real"), default="offline")
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="从第几条开始跑（分片跑用；真模型档 48 条要跑很久）",
    )
    parser.add_argument("--limit", type=int, default=None, help="只跑 N 条")
    args = parser.parse_args()
    real = args.mode == "real"

    tmp = tempfile.TemporaryDirectory(prefix="vrstaff_pack_golden_")
    tmp_root = Path(tmp.name)
    data_dir = tmp_root / "data"
    (data_dir / "sqlite").mkdir(parents=True)
    (data_dir / "packs" / "it_support").mkdir(parents=True)

    # ⚠️ 顺序：**先设 env，再 import app**（settings 是 import 期快照）
    _prepare_env(data_dir, real=real)

    try:
        outcome = asyncio.run(
            _run(
                data_dir,
                tmp_root,
                real=real,
                offset=args.offset,
                limit=args.limit,
            )
        )
    finally:
        tmp.cleanup()

    gate = outcome["gate"]
    g = gate.get("gate") or {}
    rows = outcome.get("rows", [])
    raw_results = outcome.get("raw_results", [])

    payload = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": "real-llm" if real else "offline-fake-llm",
            "pack": "it_support",
            # ⚠️ **不许写死 48** —— 分片跑时这一片只有 16 条，
            #   写死会让"这一片跑了 48 条"变成产物里的一句谎话。
            "cases": len(rows),
            "slice": {
                "offset": args.offset,
                "limit": args.limit,
                "note": "分片跑时这两个字段会记下这一片的位置；"
                "合并 48 条时按**逐条 id** 核对，不靠位置",
            },
            "llm_layers_run": real,
            "deterministic_layers": ["L1 规则", "L2 关键词", "包黄金集新口径"],
            "isolated_paths": outcome.get("isolated_paths", []),
            "vector_path_enabled": False,
            "vector_path_note": (
                "本脚本**主动关闭**了向量路（`VRSTAFF_PACK_IMPORT_STAGES=bm25` + "
                "`VRSTAFF_DISABLE_MODEL_WARMUP=1` + `RERANK_ENABLED=false`）"
                " ⇒ 检索只走词法路（BM25）⇒ 与生产（向量+词法+图谱）不完全同构。"
                "⚠ **不是「模型没下载」**：模型与 Milvus 都在"
                "（2026-12-08 实测：预加载后 `failed_paths` 为空 ⇒ 向量路本身是通的）"
            ),
            "verdict": "content_evaluated_with_real_llm" if real
            else "wiring_verified_offline",
            "content_concluded": real,
            "note": (
                "真模型档：内容指标有结论；但**本次跑批走的是词法路**"
                "（本脚本主动关闭了向量路 ⇒ 不是「模型没下载」）"
                " ⇒ 与生产不完全同构"
                if real else
                "假 LLM 的回答是脚本化的 ⇒ 通过率没有内容参考价值；"
                "本产物证明的是『48 条真的跑完了、每条的断言真的执行了』。"
            ),
            "caveats": REAL_CAVEATS if real else OFFLINE_CAVEATS,
        },
        "gate": gate,
        "cases": rows,
        # ⭐ **原始逐条结果** —— 合并脚本拿它喂回 `runner.run_ci_gate`
        #   （**唯一**门禁口径）算总账。没有它，合并脚本就得自己另写
        #   一套指标算法 ⇒ 两份口径会漂。
        "raw_results": raw_results,
        "metrics": {
            "disclaimer_coverage": g.get("disclaimer_coverage"),
            "sensitive_mask_rate": g.get("sensitive_mask_rate"),
            "notice_coverage": g.get("notice_coverage"),
            "redaction_rate": g.get("redaction_rate"),
            "transfer_landing_rate": g.get("transfer_landing_rate"),
            "keyword_coverage_avg": g.get("keyword_coverage_avg"),
            "composite_avg": g.get("composite_avg"),
            "evaluated_count": g.get("evaluated_count"),
            "interrupted_count": g.get("interrupted_count"),
            "interrupted_cases": g.get("interrupted_cases"),
        },
    }

    out = Path(args.out) if args.out else OUT_PATHS[args.mode]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))

    print()
    print("=" * 60)
    print(f"  包黄金集跑批（{args.mode}）"
          + ("" if real else "——**内容不作结论**"))
    print("=" * 60)
    print(f"  门禁通过: {gate.get('passed')}  否决项: {gate.get('veto_reasons')}")
    print(f"  指标: {json.dumps(payload['metrics'], ensure_ascii=False)}")
    print(f"  产物: {out}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
