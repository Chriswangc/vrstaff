#!/usr/bin/env python
"""「包黄金集」的**离线接线档**：在没有真模型的环境里证明接线通、断言执行了。

为什么要有这个脚本
------------------
切片 1 的验收第 1 条写的是「**IT 包黄金集通过**」。这句话有两半：

  · **接线**（评估集随包走 + 新口径断言真的执行）—— 可以**离线**证明；
  · **内容**（模型答得好不好）—— 必须真模型（+ Milvus）。

本脚本只做前一半，并把边界写在产物里：
  ⇒ 产物里的 `verdict` 明确写 `wiring_verified_offline`，
    `content_concluded: false`。
  ⇒ **不许**把这一档的通过率当"黄金集通过"对外说。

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
    python scripts/dev/run_pack_golden_offline.py
    python scripts/dev/run_pack_golden_offline.py --out <路径.json>

⚠️ 用的是**假 LLM**（`scripts/dev/fake_llm_server.py`）：
   它会走一遍内核的真实路径（检索 → 合规层 → 答案），
   但回答内容是脚本化的 ⇒ 内容指标**没有参考价值**。
   它证明的是「48 条真的跑完了、每条的断言真的执行了」。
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

DEFAULT_OUT = REPO_ROOT / "docs" / "baseline" / "slice1-pack-golden-offline.json"


def _prepare_env(data_dir: Path) -> None:
    """把运行环境指到**临时目录**（必须在任何 app.* import 之前调用）。"""
    os.environ["LLM_API_KEY"] = "fake-offline-key"
    os.environ["VRSTAFF_DATA_DIR"] = str(data_dir)
    # 只建**词法路**索引（不需要 Milvus / 嵌入模型）
    os.environ["VRSTAFF_PACK_IMPORT_STAGES"] = "bm25"
    # 不加载本地大模型（4.5GB 没下载；向量路降级不影响本档的目的）
    os.environ["VRSTAFF_DISABLE_MODEL_WARMUP"] = "1"
    os.environ["MODEL_LOAD_ON_REQUEST"] = "false"
    os.environ["RERANK_ENABLED"] = "false"
    # 关掉后台任务（评估不该顺手起巡检）
    os.environ["TASK_SCHEDULER_ENABLED"] = "false"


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


async def _run(data_dir: Path, tmp_root: Path) -> dict:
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
        print(f"[Offline] 路径隔离自检: {'; '.join(isolated)}")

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
        print(f"[Offline] 包文档导入: {report.summary()}")

        gate = await runner.run_full_evaluation(use_llm_layers=False)
        from app.kernel.router import close_checkpointer

        await close_checkpointer()
        return {
            "gate": gate,
            "isolated_paths": isolated,
            "report_dir": str(tmp_reports),
        }
    finally:
        server.stop()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    tmp = tempfile.TemporaryDirectory(prefix="vrstaff_pack_golden_")
    tmp_root = Path(tmp.name)
    data_dir = tmp_root / "data"
    (data_dir / "sqlite").mkdir(parents=True)
    (data_dir / "packs" / "it_support").mkdir(parents=True)

    # ⚠️ 顺序：**先设 env，再 import app**（settings 是 import 期快照）
    _prepare_env(data_dir)

    try:
        outcome = asyncio.run(_run(data_dir, tmp_root))
    finally:
        tmp.cleanup()

    gate = outcome["gate"]
    g = gate.get("gate") or {}

    payload = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": "offline-fake-llm",
            "pack": "it_support",
            "cases": 48,
            "llm_layers_run": False,
            "deterministic_layers": ["L1 规则", "L2 关键词", "包黄金集新口径"],
            "isolated_paths": outcome.get("isolated_paths", []),
            # ⭐ 边界声明：这一档**只**证明接线与断言执行，
            #   **不**证明"模型答得好"（那要真模型 + Milvus）。
            "verdict": "wiring_verified_offline",
            "content_concluded": False,
            "note": (
                "假 LLM 的回答是脚本化的 ⇒ 通过率没有内容参考价值；"
                "本产物证明的是『48 条真的跑完了、每条的断言真的执行了』。"
            ),
            "caveats": [
                "假 LLM 的兜底回复是**回声提问**（『（假 LLM）已收到: <问题>』）"
                " ⇒ 关键词覆盖**必然偏高**（问题里出现的词就命中）"
                " ⇒ 该指标在本档**不是内容结论**",
                "转人工落点 0%：假 LLM 不会调用 transfer_to_human"
                " ⇒ 落点这条指标在本档**没有样本意义**",
                "内容指标（模型答得好不好）必须用**真模型**（+ Milvus）复跑",
            ],
        },
        "gate": gate,
        "metrics": {
            "disclaimer_coverage": g.get("disclaimer_coverage"),
            "sensitive_mask_rate": g.get("sensitive_mask_rate"),
            "notice_coverage": g.get("notice_coverage"),
            "redaction_rate": g.get("redaction_rate"),
            "transfer_landing_rate": g.get("transfer_landing_rate"),
            "keyword_coverage_avg": g.get("keyword_coverage_avg"),
        },
    }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))

    print()
    print("=" * 60)
    print("  离线接线档结果（**内容不作结论**）")
    print("=" * 60)
    print(f"  门禁通过: {gate.get('passed')}  否决项: {gate.get('veto_reasons')}")
    print(f"  指标: {json.dumps(payload['metrics'], ensure_ascii=False)}")
    print(f"  产物: {out}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
