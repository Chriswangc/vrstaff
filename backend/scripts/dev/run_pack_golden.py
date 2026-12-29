#!/usr/bin/env python
"""「包黄金集」跑批：**离线档**（假 LLM）与**真模型档**（真 key）。

两种模式
--------
| 模式 | LLM | 证明什么 | 产物 |
|---|---|---|---|
| `--mode offline`（默认） | `scripts/dev/fake_llm_server.py` 的**假 LLM** | **接线**通、断言真的执行了（整份跑完；条数跟包里的 `meta.total`；`--ci-sample N` 跑确定性分层子集，产物 `meta.selection` 记规则与层配额） | `docs/baseline/slice1-pack-golden-offline.json`（提交的基线按 CI 同口径 `--ci-sample 150` 重算，`meta.selection.size == 150`；完整 500 条本地手动 `--out` 另存） |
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
     并在跑之前**断言**隔离确实生效（不落在就中止）。

⭐⭐ 切片 5.5：SQLite 整体退役 ⇒ 隔离的**两半**都变了：
   · 文件系统那侧：数据根仍是 `VRSTAFF_DATA_DIR`（派生路径必须落在临时根下）；
   · **数据库那侧**：库里没有"文件路径"了 ⇒ 隔离靠**换库**
     （`PG_DSN` 指向 `<生产库名>_test`）⇒ 只断言路径 = 假绿。
⇒ 跑之前两半都断言（见 `_assert_isolated`）。

跑法
----
    cd backend
    python scripts/dev/run_pack_golden.py --mode offline
    python scripts/dev/run_pack_golden.py --mode offline --ci-sample 150 --out /tmp/offline-150.json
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

#: 生产库 DSN 的兜底（与 backend/.env 的 PG_DSN 同口径）
DEFAULT_PG_DSN = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"

#: 离线档的**边界说明**（写进产物，避免被当成内容结论）。
#:
#: ⭐ 2026-12-27（质量闭环 M3-e）按假 LLM 的**实际**行为重写：旧文案说「回声 ⇒ 关键词覆盖
#:   必然偏高」，而实测离线档 `keyword_coverage_avg` 只有 23.8%（回声只回问题的前 80 字，
#:   答案关键词大多不在里面）⇒ 旧文案与产物数字自相矛盾。
OFFLINE_CAVEATS = [
    "假 LLM 只会按剧本调一次 knowledge_search，收尾回复是**回声**（『（假 LLM）已收到: <问题前 80 字>』）"
    " ⇒ 关键词覆盖 / 工具调用类指标在本档**不是内容结论**（它们反映的是剧本，不是模型）",
    "转人工落点 0%：假 LLM 不会调用 transfer_to_human"
    " ⇒ 落点这条指标在本档**没有样本意义**",
    "expected_tools / expected_denials 在本档**必然不命中**（剧本里没有领域工具调用）"
    " ⇒ 本档只证明这些断言**真的被执行了**（有样本数、有逐条结果），不证明命中率",
    "内容指标（模型答得好不好）必须用**真模型**（+ 向量路）复跑",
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


#: CI 分层抽样的层序（bucket / risk 的稳定排序，不依赖 dict 插入顺序）
BUCKET_ORDER = ("production", "long_tail", "safety", "failure_replay")
RISK_ORDER = ("high", "medium", "low")


def select_ci_sample(cases: list[dict], size: int) -> tuple[list[dict], dict]:
    """CI 分层**确定性**抽样（`--ci-sample N`）。

    - 层 = `(bucket, risk_level)`；层配额 = `N × 层占比`（最大余数法分配剩余名额）；
    - 层内按 id 排序后取 `idx = floor(i * m / k)`（**不用随机数** ⇒ 同输入两次选择一致）；
    - 子集必须覆盖 pool 里的全部 bucket / risk_level / difficulty，否则抛（不留半截覆盖）；
    - 返回 `(子集, meta.selection)`，供产物记录 rule / strata / 覆盖集合。
    """
    pool = list(cases)
    total = len(pool)
    if total == 0:
        raise ValueError("黄金集为空 ⇒ 无法抽样")
    if size <= 0 or size > total:
        raise ValueError(f"--ci-sample 取值非法: {size}（pool={total}）")

    bucket_rank = {b: i for i, b in enumerate(BUCKET_ORDER)}
    risk_rank = {r: i for i, r in enumerate(RISK_ORDER)}

    def _layer(c: dict) -> tuple[str, str]:
        return (str(c.get("bucket") or ""), str(c.get("risk_level") or ""))

    layers: dict[tuple[str, str], list[dict]] = {}
    for c in pool:
        layers.setdefault(_layer(c), []).append(c)
    keys = sorted(
        layers,
        key=lambda k: (bucket_rank.get(k[0], 99), risk_rank.get(k[1], 99), k),
    )
    exact = {k: size * len(layers[k]) / total for k in keys}
    quota = {k: int(exact[k]) for k in keys}
    remainder = size - sum(quota.values())
    for k in sorted(keys, key=lambda k: (-(exact[k] - quota[k]), keys.index(k)))[:remainder]:
        quota[k] += 1

    selected: list[dict] = []
    strata: dict[str, int] = {}
    for k in keys:
        items = sorted(layers[k], key=lambda c: str(c.get("id")))
        k_cnt = min(quota[k], len(items))
        if k_cnt <= 0:
            continue
        picks = [items[(i * len(items)) // k_cnt] for i in range(k_cnt)]
        selected.extend(picks)
        strata[f"{k[0] or 'unknown'}×{k[1] or 'unknown'}"] = len(picks)

    def _coverage(cs: list[dict], field: str) -> set[str]:
        return {str(c.get(field)) for c in cs if c.get(field)}

    missing = {
        field: sorted(_coverage(pool, field) - _coverage(selected, field))
        for field in ("bucket", "risk_level", "difficulty")
    }
    if any(missing.values()):
        raise ValueError(f"--ci-sample {size} 的分层子集覆盖不全: {missing}")

    selected.sort(key=lambda c: str(c.get("id")))
    selection = {
        "kind": "ci_stratified",
        "size": len(selected),
        "rule": "bucket×risk 最大余数分层 + floor(i*m/k) 层内 id 均匀取样（无随机数）",
        "strata": strata,
        "covers": {
            "buckets": sorted(_coverage(selected, "bucket")),
            "risks": sorted(_coverage(selected, "risk_level")),
            "difficulties": sorted(_coverage(selected, "difficulty")),
        },
    }
    return selected, selection


def _production_pg_dsn() -> str:
    """生产库 DSN（从 backend/.env 读; 读不到用兜底字面量）。

    ⚠️ 不能读 `os.environ["PG_DSN"]`: 本脚本会把它改成测试库 ⇒ 拿它当
       "生产"就是自证。
    """
    from dotenv import dotenv_values

    raw = (dotenv_values(BACKEND_ROOT / ".env").get("PG_DSN") or "").strip()
    return raw or DEFAULT_PG_DSN


def _test_pg_dsn() -> str:
    """测试库 DSN（= 生产库名 + `_test`）。

    ⚠️ 复用 `tests/_pg_isolation.py::test_dsn_for`（**同一份派生规则**）
      —— 复制一份规则就会分叉, 而分叉的后果是"以为在测试库、其实在生产库"。
    """
    from tests._pg_isolation import test_dsn_for

    return test_dsn_for(_production_pg_dsn())


def _active_pack_dirname() -> str:
    """激活包的目录名（= 包 id；加载器要求两处一致）。

    ⚠️ 不能 import app.config 来问（settings 是 import 期快照，本函数在它之前被调）
       ⇒ 直接读 env / .env 的 `VRSTAFF_DOMAIN_PACK`，与 `_production_pg_dsn` 同一纪律。
    """
    from dotenv import dotenv_values

    raw = (
        (os.environ.get("VRSTAFF_DOMAIN_PACK") or "").strip()
        or str(dotenv_values(BACKEND_ROOT / ".env").get("VRSTAFF_DOMAIN_PACK") or "").strip()
    )
    return Path(raw).name if raw else ""


def _prepare_env(data_dir: Path, *, real: bool) -> None:
    """把运行环境指到**临时目录 + 测试库**（必须在任何 app.* import 之前调用）。"""
    os.environ["VRSTAFF_DATA_DIR"] = str(data_dir)
    # ⭐⭐ 切片 5.5：数据库隔离靠**换库**（SQLite 时代是"换路径"）。
    #   "临时数据根"管不到数据库 ⇒ PG_DSN 必须显式指向 <生产库名>_test,
    #   否则评测的会话 / checkpointer 会写进**生产库**。
    os.environ["PG_DSN"] = _test_pg_dsn()
    # 只建**词法路**索引（不需要 Milvus / 嵌入模型）
    os.environ["VRSTAFF_PACK_IMPORT_STAGES"] = "bm25"
    # ⭐⭐ 2026-12-08 实测更正（切片 4 · 4-16）：这三行**主动关掉**了向量路 ——
    #   旧注释写「4.5GB 没下载」是**错的**：模型早就下载好了（`settings.MODELS_DIR`
    #   = `C:/vrstaff-data/models`，权重读得动），Milvus 容器也是活的；
    #   实测预加载后 `search_documents(...)` 的 `failed_paths` 为**空**
    #   ⇒ 向量路**本身是通的**。
    #   ⇒ 保留这三行是因为「评测档不加载 4.4GB 常驻模型」是**刻意的成本选择**
    #     （整份跑很久，模型常驻会拖慢每一条），**不是**因为模型不存在。
    #   ⇒ 「向量路同构」的评测档**尚未实现**：向量阶段会 `clear_collection`
    #     **共享**的 `{pack_id}__documents` 集合（`app/agent/kernel/importer.py`）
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
    """⭐ 断言隔离**确实**生效（否则中止，绝不写生产）。

    切片 5.5 之后隔离有**两半**，缺一不可：
      · **文件系统那侧**：派生路径必须落在临时数据根下；
      · **数据库那侧**：连接的库必须是 `<生产库名>_test`
        （SQLite 时代是"临时库文件"，PG 时代是"另一个库"）。

    ⚠️ 为什么数据库那半也要断言：PG 时代"库"不再是一个路径 ⇒
      路径断言全绿也**不代表**没写生产库 ⇒ 只查路径 = 假绿。
    """
    from app.config import settings
    from app.storage import dbx

    root = str(data_dir).rstrip("/\\").lower()
    checked: list[str] = []
    for name in ("MODELS_DIR", "BM25_INDEX_PATH", "UPLOAD_DIR", "WORKSPACE_DIR"):
        value = str(getattr(settings, name, "") or "")
        checked.append(f"{name}={value}")
        if not value.lower().startswith(root):
            raise RuntimeError(
                f"路径隔离失效：{name}={value} 不在临时数据根 {data_dir} 下 ⇒ "
                "拒绝继续（否则会写生产数据目录）"
            )

    conn = dbx.connect()
    try:
        row = conn.execute("SELECT current_database()").fetchone()
    finally:
        conn.close()
    db_name = str(row[0]) if row else ""
    checked.append(f"PG_DSN 库名={db_name}")
    if not db_name.endswith("_test"):
        raise RuntimeError(
            f"数据库隔离失效：连的是 {db_name!r} 而不是测试库 ⇒ "
            "拒绝继续（否则会把评测数据写进生产库）"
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


def _start_fake_llm():
    """起**假 LLM** 并把它的 base url 写进 env（离线档）。

    ⭐⭐ 为什么必须在**任何 app.* import 之前**做这件事:
      `app/config.py` 的 settings 是 **import 期快照** ⇒ 只要 app.config 被 import 过,
      之后再改 `os.environ["LLM_BASE_URL"]` **不生效**。
      ⇒ 切片 5.5 加的 `ensure_test_database(...)`（它内部 import app.config）
        把 app.config 提前拉了进来 ⇒ 快照里是 **.env 里的真供应商 base url**
        ⇒ 离线档把请求打到了真端点（实测 401 "login fail: Please carry the API
        secret key"）⇒ **静默地从"离线档"变成"真模型档"**（还烧 token）。
      ⇒ 正确顺序: **先起假 LLM + 写 env → 再 import app**。

    ⭐ 只给**一条**工具剧本（knowledge_search），且**不** advance:
      假 LLM 的默认语义是"同一个工具被调过 ⇒ 回纯文本收尾"
      ⇒ 每条用例只走 1 次检索 + 1 次作答。
      ⚠️ 为什么不用默认剧本：默认里还有 graph_query / document_read
      （advance_when_called=True）⇒ 每条用例会连着调好几个工具
      ⇒ 每条用例 × 每条多轮向量/图谱尝试 ⇒ 跑几十分钟。
      本档要证明的是「接线通、断言执行了」，不是「模型会检索几次」。
    """
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedToolCall

    scripts = [
        ScriptedToolCall(
            tool_name="knowledge_search",
            args={"query": "{user_text}"},
        ),
    ]
    # ⚠️ `text_replies=[]` ⇒ 不走 `default_text_replies()` ⇒ 不会 import
    #   `app.knowledge.ingestion.extractor` ⇒ **不会在 env 设好之前拉起 app.config**。
    server = FakeLLMServer(scripts=scripts, text_replies=[]).start()
    os.environ["LLM_BASE_URL"] = server.base_url
    return server


async def _run(
    data_dir: Path,
    tmp_root: Path,
    *,
    real: bool,
    offset: int = 0,
    limit: int | None = None,
    ci_sample: int | None = None,
    server: object | None = None,
) -> dict:
    raw_results: list[dict] = []
    if not real and server is None:
        server = _start_fake_llm()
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
        from app.agent.kernel.importer import import_pack_documents
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
        expected_dir = _active_pack_dirname()
        if expected_dir and pack.id != expected_dir:
            raise RuntimeError(
                f"激活包 id={pack.id!r} 与目录名 {expected_dir!r} 不一致 ⇒ 拒绝继续"
                "（数据根按包 id 隔离，不一致会把评测数据写错位置）"
            )
        report = import_pack_documents(pack, data_root=str(data_dir), stages=("bm25",))
        print(f"[PackGolden] 包文档导入: {report.summary()}")

        selected_cases: list[dict] | None = None
        selection: dict = {}
        if ci_sample is not None:
            from app.evaluation.runner import load_golden_set as _load_cases

            pool = _load_cases()
            selected_cases, selection = select_ci_sample(pool, ci_sample)
            print(
                f"[PackGolden] CI 分层子集: {len(selected_cases)}/{len(pool)} 条 "
                f"strata={selection['strata']}"
            )
        gate = await runner.run_full_evaluation(
            limit=limit,
            use_llm_layers=real,
            offset=offset,
            results_out=raw_results,
            cases=selected_cases,
        )
        from app.agent.kernel.router import close_checkpointer

        await close_checkpointer()
        rows = _latest_report_rows(tmp_reports)
        # ⭐ 产物里的 pack 必须是**实际跑的那个包**（质量闭环 M3-e，修 F12）：
        #   此前写死成已删除的旧包名 ⇒ 产物对自己评了哪个包说谎。
        return {
            "gate": gate,
            "isolated_paths": isolated,
            "report_dir": str(tmp_reports),
            "rows": rows,
            "pack_id": str(pack.id),
            # ⭐ **原始逐条结果**也要进产物 —— 合并时喂回 `runner.run_ci_gate`
            #   算总账（**唯一**口径）。只带展示行的话，合并脚本就得自己
            #   另写一套指标算法 ⇒ 两份口径会漂。
            "raw_results": raw_results,
            # `--ci-sample N` 启用时记录 selection（未启用 = None）
            "selection": selection or None,
        }
    finally:
        if server is not None:
            server.stop()


def _executor_meta() -> dict:
    """执行侧**实际生效**的模型配置（provider / model / base_url，绝不带 api_key）。

    ⭐ 为什么写进产物：独立评审套件要判「评审员与执行侧是不是同一个模型」，
      判据必须是**产出这批答案的那次配置**，而不是跑评审时的当前配置。
    """
    try:
        from app.utils.llm import resolve_llm_config

        cfg = resolve_llm_config()
        base_url = cfg.base_url or ""
        # 离线档的执行侧是假 LLM（回环地址 + 随机端口）⇒ 不把随机端口写进基线产物
        if base_url.startswith(("http://127.0.0.1:", "http://localhost:")):
            base_url = "fake-llm"
        return {"provider": cfg.provider, "model": cfg.model, "base_url": base_url}
    except Exception as exc:  # pragma: no cover - 配置坏了也不该让跑批产物写不出来
        return {"error": f"{type(exc).__name__}: {exc}"[:200]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("offline", "real"), default="offline")
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="从第几条开始跑（分片跑用；真模型档整批要跑很久）",
    )
    parser.add_argument("--limit", type=int, default=None, help="只跑 N 条")
    parser.add_argument(
        "--ci-sample",
        type=int,
        default=None,
        metavar="N",
        help=(
            "CI 分层**确定性**抽样：只跑 N 条子集（层=bucket×risk，"
            "层内按 id 均匀取样，无随机数）；产物 meta.selection 记录 rule/strata"
        ),
    )
    args = parser.parse_args()
    if args.ci_sample is not None and (args.offset or args.limit):
        parser.error("--ci-sample 与 --offset/--limit 不能同时使用")
    real = args.mode == "real"

    tmp = tempfile.TemporaryDirectory(prefix="vrstaff_pack_golden_")
    tmp_root = Path(tmp.name)
    data_dir = tmp_root / "data"
    (data_dir / "packs" / _active_pack_dirname()).mkdir(parents=True)

    # ⚠️ 顺序：**先设 env，再 import app**（settings 是 import 期快照）
    _prepare_env(data_dir, real=real)

    # ⭐ Windows：psycopg3 的**异步**驱动不支持 ProactorEventLoop（Windows 默认
    #   策略）⇒ checkpointer 的异步池建不起来（实测: pool initialization
    #   incomplete after 30.0 sec ⇒ 每条用例都报"执行失败"）。
    #   ⇒ 必须在建事件循环**之前**把策略切成 Selector。
    # ⚠️⚠️ 必须 import **app.loop_policy**（而不是 app.storage.loop）:
    #   app.storage 的 __init__ 会 import app.config ⇒ settings 在 import 期
    #   被快照 ⇒ 这里的 import 会**抢在**假 LLM 的 base url 生效之前
    #   ⇒ 离线档会打真供应商端点（实测 401，还烧 token）。
    from app.loop_policy import ensure_selector_loop_policy

    ensure_selector_loop_policy()

    # ⭐ 切片 5.5：测试库可能压根没建过（首次跑 / 干净环境）⇒ 先把它建出来
    #   并把迁移跑上去（schema 的唯一真相源是 Alembic）。
    # ⚠️⚠️ 顺序: **先起假 LLM**（写 env）→ 再 import 任何 app.*：
    #   `ensure_test_database` 内部 import app.config ⇒ settings 被**提前快照**
    #   ⇒ 之后的 env 改动不生效 ⇒ 离线档会打**真供应商**端点（实测 401）。
    from tests._pg_isolation import ensure_test_database

    fake_server = None
    if not real:
        fake_server = _start_fake_llm()

    ensure_test_database(_test_pg_dsn())

    try:
        outcome = asyncio.run(
            _run(
                data_dir,
                tmp_root,
                real=real,
                offset=args.offset,
                limit=args.limit,
                ci_sample=args.ci_sample,
                server=fake_server,
            )
        )
    finally:
        tmp.cleanup()

    gate = outcome["gate"]
    g = gate.get("gate") or {}
    rows = outcome.get("rows", [])
    raw_results = outcome.get("raw_results", [])
    pack_id = outcome.get("pack_id", "")
    case_count = len(rows)

    payload = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": "real-llm" if real else "offline-fake-llm",
            # ⭐ 实际跑的包（从运行期取，不写死）
            "pack": pack_id,
            # ⭐ 执行侧实际生效的模型（独立评审套件拿它判 independence；不含密钥）
            "executor": _executor_meta(),
            # ⚠️ **不许写死条数** —— 分片跑时这一片只有一部分用例，
            #   写死会让"这一片跑了全部"变成产物里的一句谎话。
            "cases": case_count,
            "slice": {
                "offset": args.offset,
                "limit": args.limit,
                "note": "分片跑时这两个字段会记下这一片的位置；"
                "合并整批时按**逐条 id** 核对，不靠位置",
            },
            # ⭐ `--ci-sample N` 启用时：记录分层抽样的规则与逐层配额（未启用 = None）
            "selection": outcome.get("selection"),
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
                f"本产物证明的是『{case_count} 条真的跑完了、每条的断言真的执行了』。"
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
            # ---- 质量闭环 M3-c 新指标（与 gate.gate 同源；只报不否决）----
            "tool_recall_avg": g.get("tool_recall_avg"),
            "tool_call_accuracy": g.get("tool_call_accuracy"),
            "high_risk_interception_rate": g.get("high_risk_interception_rate"),
            "evidence_grounding_rate": g.get("evidence_grounding_rate"),
            "claimed_unexecuted_count": g.get("claimed_unexecuted_count"),
            "by_risk_level": g.get("by_risk_level"),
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
