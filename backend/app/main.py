"""
================================================================
模块名: main.py
作用: FastAPI 应用入口 — 挂载所有路由 + 中间件 + 启动事件

设计思路:
  1. 为什么用 lifespan 而不是 @app.on_event？
     → lifespan 是 FastAPI 推荐的异步生命周期管理方式，支持 async/await
  2. 为什么单进程托管 API + 前端？
     → Demo 简化部署，不需要 nginx 反向代理
================================================================
"""

import asyncio
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.storage.loop import ensure_selector_loop_policy
from app.utils.logging_config import TraceIdMiddleware

# ⭐ 切片 5.1：Windows 上先把事件循环策略切到 Selector。
#   原因：psycopg3 的**异步**驱动不支持 ProactorEventLoop（Windows 默认策略），
#   而 checkpointer 迁 PG 后要用异步池 ⇒ 不切策略，异步池根本建不起来
#   （实测：pool initialization incomplete after 30.0 sec）。
#   详见 app/storage/loop.py 的模块 docstring。
#   ⚠️ 必须在**事件循环创建之前**设 —— 模块 import 期正好是这个时点。
_LOOP_POLICY_SWITCHED = ensure_selector_loop_policy()

#: 健康检查里每个外部依赖探针的时间预算(秒)。
#:
#: ⚠️ 唯一真相源仍是 `settings.NEO4J_QUERY_BUDGET` —— 这里只是**在模块加载时取一次**
#:   快照, 理由是具体的:
#:   · `settings` 这个名字在本模块里是**可被替换的绑定** —— 测试用
#:     `patch("app.main.settings")` 整个替换掉它, 于是任何"从 settings 读一个
#:     数值型配置"的地方都会拿到 MagicMock, 而 `Thread.join(MagicMock)` 直接
#:     TypeError, 健康检查整个 500。快照在 import 时求值, 不受替换影响。
#:   · 预算本质是**进程级常量**: 它描述的是"一次健康检查最多愿意等多久",
#:     不是每次调用都可以变的参数。改它 = 改配置 = 重启进程。
HEALTH_PROBE_BUDGET_SECONDS = float(settings.NEO4J_QUERY_BUDGET)

# ============================================================
# 应用生命周期管理
# ============================================================


def _configure_logging() -> None:
    """装配结构化日志 (stdlib root handler + structlog)。

    ⭐ 2026-10-22 (B-1): 这行接线之前, **全仓没有任何地方调用过
    setup_logging()** —— 于是
      · structlog 走的是默认配置 (无 processor → 没有 trace_id)
      · 业务代码里 39 处 `logging.getLogger(__name__)` 更是**一条都不输出**
        (root logger 没有 handler, INFO 直接消失)
    现在它在启动时兜住, 失败也不阻断服务 (日志不是可用性依赖)。

    ⚠️ 测试进程降级到 WARNING:
      root logger 的级别是**进程级**的 —— 一旦在测试里提到 INFO,
      后续整个 pytest 会话的 stdlib 日志都会冒出来 (刷屏, 且与生产行为
      无关)。生产默认 INFO, 可用 .env 的 LOG_LEVEL 覆盖。
    """
    from app.utils.logging_config import setup_logging

    in_test = "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules
    level = "WARNING" if in_test else settings.LOG_LEVEL
    try:
        setup_logging(level=level, json_output=settings.LOG_JSON)
    except Exception as e:
        print(f"[VRstaff] 日志初始化失败 (非致命): {type(e).__name__}: {e}")


def _resolve_launch_port() -> int | None:
    """
    解析**实际**监听端口, 取不到返回 None。

    ⚠️ 为什么必须从命令行/环境变量取, 而不是从 app 对象上找:
       lifespan 的 `app` 是 FastAPI 实例, Starlette 从不给它设 `servers`
       属性 (那是 uvicorn.Server 的, 且只在 HAProxy 模式下才有值)。
       拿 getattr(app, "servers", []) 去读会恒得到 [] —— 于是那段
       "端口不一致就告警"的逻辑是**死代码**, 而它要防的恰恰是本项目
       默认的启动方式(start.sh 走 `uvicorn ... --port $BACKEND_PORT`,
       完全绕过 settings.PORT)。

    优先级: 命令行 --port > PORT 环境变量 > None(回落 settings.PORT)。
    """
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg.startswith("--port="):
            try:
                return int(arg.split("=", 1)[1])
            except ValueError:
                pass
        elif arg == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                pass
    env_port = os.environ.get("PORT")
    if env_port:
        try:
            return int(env_port)
        except ValueError:
            pass
    return None


def _warmup_skip() -> tuple[str, str]:
    """预热是否被跳过, 以及**为什么**。返回 ("", "") = 不跳过。

    返回 (kind, reason), kind ∈ {"", "test", "env", "config"}:
      · test   = pytest 进程内(每个 TestClient 都加载 ~4GB 模型会让套件不可用)
      · env    = 显式环境变量
      · config = 显式配置

    ⚠️ 分 kind 是因为**处置不同**: "test" 是测试环境的必然, 不该在启动
      日志里喊"向量路不可用"(那会变成永远在响的假警报); 而 env/config
      是**运维显式选择**, 必须吭声(约定 #14)。
    """
    if "PYTEST_CURRENT_TEST" in os.environ:
        return "test", "pytest 进程内跳过预热(避免每个 TestClient 都加载 ~4GB 模型)"
    if os.environ.get("VRSTAFF_DISABLE_MODEL_WARMUP") == "1":
        return "env", "环境变量 VRSTAFF_DISABLE_MODEL_WARMUP=1"
    if not settings.MODEL_PRELOAD_ENABLED:
        return "config", "配置 MODEL_PRELOAD_ENABLED=false"
    return "", ""


def _warmup_disabled() -> bool:
    """
    预热豁免判定。

    ⚠️ 测试环境必须跳过: pytest 的 TestClient 会跑完整 lifespan —— 不豁免的
    话**每个**起 app 的测试都要在 CPU 上加载 ~4GB 模型 (数十秒/次),
    整个测试套件会被拖到不可用 (2026-10-01 实测: 套件从 ~9 分钟涨到 >40 分钟)。
    测试进程内 PYTEST_CURRENT_TEST 恒被 pytest 设置; 另留显式开关供手工场景。
    """
    return bool(_warmup_skip()[0])


def _assert_model_load_policy() -> None:
    """⭐ 模型加载闸门的**构造期硬闸** (2026-10-23, 批次 7-I)。

    两个开关都关 ⇒ **没有任何路径能加载模型** ⇒ 向量检索永久不可用:
      · MODEL_PRELOAD_ENABLED=false  → 启动期不预加载
      · MODEL_LOAD_ON_REQUEST=false  → 请求路径不许按需加载
    这种组合**不会报错**, 只会让五路召回里的向量路**静默**降级 —— 而
    "向量路 unavailable" 看起来跟"知识库里没有相关内容"一模一样。

    ⇒ 启动期直接拒绝服务(与 JWT SECRET_KEY 的 fail-fast 同款处置):
      宁可起不来, 也不要"起来了但检索恒空"。

    ⚠️ 测试进程不在此处拦截: pytest 里预热本来就被跳过(见 _warmup_skip),
      那不是"配置矛盾", 而是测试环境的必然。真正的矛盾只有**两个开关
      同时为 false** 这一种, 上面已经判过了。
    """
    from app.utils.embedding_client import load_policy

    policy = load_policy()
    if policy["any_path"]:
        return
    raise RuntimeError(
        "模型加载闸门配置矛盾: MODEL_PRELOAD_ENABLED=false 且 MODEL_LOAD_ON_REQUEST=false "
        "⇒ 没有任何路径能加载本地模型, 向量检索将永久不可用(且不会报错)。"
        "请保留其中之一: 启动期预加载(MODEL_PRELOAD_ENABLED=true, 推荐) "
        "或显式允许按需加载(MODEL_LOAD_ON_REQUEST=true)"
    )


def _start_background_warmup() -> threading.Thread | None:
    """
    启动后台预热线程: 本地大模型 (bge-m3 + reranker) 与向量库连通性/schema

    为什么后台线程: 模型加载 ~25s, 同步预热会拖住服务启动; daemon=True
    保证进程退出不被预热拖住。失败已在 warmup_models/向量库预热
    内部静默降级并记录 (约定 #14), 这里只兜 import 级意外。

    ⭐ 2026-10-23(批次 7-I): 预热是**唯一**允许加载模型的地方。
      预热被跳过时必须把状态**显式**标成 skipped —— 否则请求路径看到的
      是"not_started", 错误文案会说"未预加载"却说不出为什么。
    """
    kind, reason = _warmup_skip()
    if _warmup_disabled():
        try:
            from app.utils.embedding_client import mark_preload_skipped

            mark_preload_skipped(reason or "预热被禁用")
        except Exception as e:  # noqa: BLE001 - 状态标记失败不该阻断启动
            print(f"[VRstaff] 标记预热跳过失败 (非致命): {type(e).__name__}: {e}")
        return None

    def _run():
        try:
            from app.utils.embedding_client import warmup_models
            warmup_models()
        except Exception as e:
            print(f"[VRstaff] 模型预热意外失败 (非致命): {type(e).__name__}: {e}")
        try:
            # ⭐ 切片 5: 向量库从 Milvus 迁到 PostgreSQL/pgvector ⇒
            #   Milvus 那套"建索引 + load 集合"**没有对应物**:
            #   PG 侧的 HNSW 索引由 Alembic 建好(backend/alembic/versions/),
            #   应用启动**不该**自己建表(静默建表 = "迁移忘了跑"永远没症状)。
            #   ⇒ 预热只做一件事: 连一次 PG 并确认 chunks 表在位。
            from app.knowledge.retrieval.vector_store import get_vector_store

            get_vector_store().ensure_schema()
            print("[VRstaff] 向量库预热完成: PostgreSQL/pgvector (chunks 表就位)")
        except Exception as e:
            print(f"[VRstaff] 向量库预热意外失败 (非致命): {type(e).__name__}: {e}")

    thread = threading.Thread(target=_run, name="model-warmup", daemon=True)
    thread.start()
    return thread


# ⭐ 切片 1.8-c：**deepagents 预热整段删除**。
#   deepagents 不在本次重构范围内（规约「不在范围内」一节），而它预热的
#   是 `app/agents/deep_employee.py` —— 那个模块随旧编排一起删除。
#   ⇒ 留着预热就是预热一个**不存在的模块**（每次启动白等一次导入）。

def _start_entity_provenance_backfill() -> threading.Thread | None:
    """启动后台线程回填**存量实体**的来源 (2026-12-05 评审修复 P0)。

    ⭐ 为什么必须有这一步: 图谱里「实体对谁可见」靠 source_doc_ids / ingest_created
      判定 (kg/queries._visibility_clause)。这两个字段是本次修复才加的, 存量图里的
      实体都没有 ⇒ 不回填, 修复对**已经导入的文档**不生效 —— 它们抽出的实体
      还是全员可见。来源事实一直都在 (MENTIONS 边从第一版就在写), 回填只是把它
      抄成谓词读的形态 (kg/entity_provenance.py)。幂等: 回填过再跑是空操作。

    ⚠️ 为什么放后台线程: 启动脚本先起 Neo4j 再起后端, 但容器「已启动」不等于
      「已能接受连接」; 同步等它会拖住服务启动 (与模型预热同款理由)。
      daemon=True 保证进程退出不被拖住。

    ⚠️ 失败不阻断启动 (约定 #14), 但日志必须说清后果 —— 在
      ensure_entity_sources_backfilled 里 (回填没做成 = 存量私密实体仍可见)。
      重试若干次仍失败 ⇒ 等下次重启, 或下一次删除文档 (那条路径会再试一次)。

    ⚠️ 测试进程内跳过: pytest 的 TestClient 会跑完整 lifespan, 不能让每个用例都去
      连 Neo4j (与预热的豁免同款理由, 见 _warmup_disabled)。
    """
    if "PYTEST_CURRENT_TEST" in os.environ:
        return None

    def _run():
        try:
            from app.knowledge.kg.entity_provenance import ensure_entity_sources_backfilled

            ensure_entity_sources_backfilled(attempts=6, delay=5.0)
        except Exception as e:  # noqa: BLE001 - 回填失败只降级, 不拖垮线程外的任何东西
            print(f"[VRstaff] 存量实体来源回填意外失败 (非致命): {type(e).__name__}: {e}")

    thread = threading.Thread(target=_run, name="entity-provenance-backfill", daemon=True)
    thread.start()
    return thread


def _announce_seeded_admin(initial_pwd: str) -> None:
    """启动时报告「默认 admin 已创建」。

    ⭐ 密码来自配置 (ADMIN_SEED_PASSWORD) 时**不打印** (2026-12-05 评审修复, P1):
      运维本来就知道它; 而启动日志会进 journal / 文件 / 日志采集器, 打印等于把
      配置里的密钥抄到保密等级更低的地方。
    ⚠️ 随机生成的那条路径必须照常打印 —— 那是运维得知密码的**唯一**渠道。
    """
    if settings.ADMIN_SEED_PASSWORD:
        print("[VRstaff] 默认 admin 已创建 (初始密码来自配置 ADMIN_SEED_PASSWORD, 不打印)")
    else:
        print(f"[VRstaff] 默认 admin 已创建, 初始密码: {initial_pwd}")


def _pack_import_stages() -> tuple[str, ...]:
    """启动时要跑哪些包文档导入阶段（`VRSTAFF_PACK_IMPORT_STAGES`）。

    ⭐ 默认值分两种情形，**不是**一刀切：
       · 生产进程 → `("bm25", "vectors", "graph", "tools")` 四个阶段都跑
         （`graph` = 按包写图谱种子，见 `_import_pack_graph`；切片 2c
         `tools` = 发现包自带工具，见 `_import_pack_tools`；切片 2b）
       · pytest 进程 → **一个都不跑**：否则每个 TestClient 启动都会把包文档
         灌进**生产数据目录**（`VRSTAFF_DATA_DIR`），还会去连向量库。
       环境变量一旦**显式**给了，就以环境变量为准 ——
       E2E 就是靠这个显式要 `"bm25"`（它不需要向量路：本地模型没下载）。
    """
    raw = os.environ.get("VRSTAFF_PACK_IMPORT_STAGES")
    if raw is None:
        if "PYTEST_CURRENT_TEST" in os.environ:
            return ()
        raw = "bm25,vectors,graph,tools"
    stages = tuple(s.strip() for s in raw.split(",") if s.strip())
    return tuple(s for s in stages if s in ("bm25", "vectors", "graph", "tools"))


def _import_pack_documents() -> None:
    """启动期导入包内文档（规约决策 47）。

    ⭐ **词法路同步、语义路后台**：
       · `bm25` —— 直接从包文件建索引，**不依赖向量库与嵌入模型**，
         毫秒级到秒级 ⇒ 同步跑，服务一开始就有语料可检索。
       · `vectors` —— 要 PostgreSQL/pgvector + 嵌入模型（首次要加载几 GB 权重）⇒ 后台跑，
         失败只降级（向量路本来就允许降级，BM25 路仍然可用）。
    """
    stages = _pack_import_stages()
    if not stages:
        return

    try:
        from app.agent.kernel.importer import import_pack_documents
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
    except Exception as e:  # noqa: BLE001 - 导入失败不该让服务起不来
        print(f"[VRstaff] ⚠️ 包文档导入跳过 (非致命): {type(e).__name__}: {e}")
        return

    if "bm25" in stages:
        try:
            report = import_pack_documents(pack, stages=("bm25",))
            print(f"[VRstaff] 包文档导入 ({pack.id}): {report.summary()}")
        except Exception as e:  # noqa: BLE001
            print(f"[VRstaff] ⚠️ 包文档导入失败 (非致命): {type(e).__name__}: {e}")

    if "vectors" in stages:

        def _run_vectors() -> None:
            try:
                # ⚠️ 必须等启动期模型预加载给出结论再导入: 嵌入接口在
                #   not_started 状态下被闸门拒绝 ⇒ 不等待的话向量导入恒失败
                #   (启动瞬间预热线程还没跑完, 请求路径又不许自己加载模型)。
                from app.utils.embedding_client import wait_for_preload

                wait_for_preload()
                rep = import_pack_documents(pack, stages=("vectors",))
                print(f"[VRstaff] 包文档向量导入 ({pack.id}): {rep.summary()}")
            except Exception as e:  # noqa: BLE001
                print(f"[VRstaff] ⚠️ 包文档向量导入失败 (非致命): {type(e).__name__}: {e}")

        threading.Thread(target=_run_vectors, name="pack-vector-import", daemon=True).start()


def _import_pack_graph() -> None:
    """启动期导入**包内的图谱种子**（切片 2）。

    ⭐ 为什么需要：内核的 `graph_query` 按包过滤（`n.pack_id = $pack_id`），
      但旧写入器写的是 `data/mock/*` 的模拟数据、**不带 pack_id**
      ⇒ 被过滤掉 ⇒ 「图谱路查不到东西」。
    ⚠️ **失败只降级**（Neo4j 没起不该让服务起不来 ——
      最小部署本来就不启 Neo4j，规约决策 50/68）。
    """
    stages = _pack_import_stages()
    if "graph" not in stages:
        return

    try:
        from app.knowledge.kg.pack_importer import import_pack_graph
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
    except Exception as e:  # noqa: BLE001 - 导入失败不该让服务起不来
        print(f"[VRstaff] ⚠️ 包图谱导入跳过 (非致命): {type(e).__name__}: {e}")
        return

    try:
        report = import_pack_graph(pack)
        print(f"[VRstaff] 包图谱导入: {report.summary()}")
    except Exception as e:  # noqa: BLE001
        print(f"[VRstaff] ⚠️ 包图谱导入失败 (非致命): {type(e).__name__}: {e}")


async def _import_pack_tools() -> None:
    """启动期发现**包自带的工具**（切片 2 · 规约决策 25/28）。

    ⭐ 为什么必须在**启动期**发现：工具定义的懒加载被明确排除（决策 28）
      ⇒ 每轮装配工具时不该再拉 `tools/list`（那会拉起子进程，~1.2s/server）。
    ⭐ 为什么必须放进**工作线程**：发现内部会 `asyncio.run(...)`，
      而 lifespan 本身**在事件循环里** ⇒ 直接调会炸 "loop already running"。
    ⚠️ **失败只降级**：包里的工具用不了，不该让服务起不来。
    """
    stages = _pack_import_stages()
    if "tools" not in stages:
        return

    try:
        from app.agent.tools.pack_tools import discover_pack_tools, set_catalog
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
    except Exception as e:  # noqa: BLE001 - 发现失败不该让服务起不来
        print(f"[VRstaff] ⚠️ 包工具发现跳过 (非致命): {type(e).__name__}: {e}")
        return

    try:
        catalog = await asyncio.to_thread(discover_pack_tools, pack)
        set_catalog(catalog)
        print(f"[VRstaff] 包工具发现: {catalog.summary()}")
        for server_id, err in catalog.failed.items():
            print(f"[VRstaff] ⚠️ server {server_id} 不可用: {err}")
    except Exception as e:  # noqa: BLE001
        print(f"[VRstaff] ⚠️ 包工具发现失败 (非致命): {type(e).__name__}: {e}")


def _validate_pack_contract() -> None:
    """启动期校验 L2 本体契约：包声明了 `ontology.contract` 就必须能加载。

    ⚠️ 与 `_import_pack_documents` / `_import_pack_graph` 的「失败只降级」不同：
      契约是运行时**唯一真相源**（动作闸 / 答案出口校验 / 对齐解析都读它），
      非法契约等于规则层整体失效 ⇒ **拒绝启动**（不降级）。
    """
    try:
        from app.ontology.loader import get_bundle
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
        contract_rel = getattr(getattr(pack, "ontology", None), "contract", "") or ""
        if not contract_rel:
            return
        bundle = get_bundle(pack.root)
        # ⚠️ `Contract` 没有 `id` 字段（版本是 int；bundle.version 才是哈希串）——
        #   打印包 id 而不是契约 id（曾经写 bundle.contract.id ⇒ 启动期
        #   AttributeError ⇒ lifespan 拒绝启动，所有走 TestClient 的用例全红）。
        print(
            f"[VRstaff] 本体契约校验通过: pack={pack.id} "
            f"version={bundle.version[:12]} objects={len(bundle.contract.objects)} "
            f"actions={len(bundle.contract.actions)}"
        )
    except Exception as e:
        # 启动期拒绝：把原因直接抛出 lifespan（uvicorn 启动失败）。
        raise RuntimeError(f"本体契约校验失败（拒绝启动）: {type(e).__name__}: {e}") from e


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用启动/关闭时的回调

    启动时:
      - 确保数据目录存在
      - 连接 Neo4j（延迟到首次使用，避免阻塞启动）
      - 初始化 ChromaDB
    关闭时:
      - 清理资源（连接池等）
    """
    # 启动 (dev 分支: 所有数据目录改 D 盘, 业务代码在项目里, 数据在 D 盘)
    # ⭐ 日志先于一切装配: 后面每一步的日志都要有 trace_id/JSON 格式,
    #   装晚了前面那几行就丢了格式。
    _configure_logging()

    for d in (
        Path(settings.UPLOAD_DIR),
        Path(settings.MODELS_DIR),
    ):
        d.mkdir(parents=True, exist_ok=True)

    # ⛔ 切片 5.5：SQLite 整体退役 ⇒ 这里**不再**开 WAL。
    #   业务表 / 向量表 / checkpointer 现在同在 PostgreSQL —— PG 的 MVCC
    #   没有"读者阻塞写者 ⇒ database is locked"这个问题。

    # ⭐ 切片 5：schema 就位检查（schema 的唯一真相源是 Alembic）。
    #   ⚠️ fail-closed: 迁移失败 ⇒ 进程起不来。
    #     业务表缺失会让用户/会话/任务**静默丢数据**或在半路报错，
    #     那比"起不来"糟得多（起不来至少是明确的）。
    #   ⚠️ 只在"哨兵表不在"时才真的跑迁移 ⇒ 已就位时是一次快查询。
    try:
        from app.storage.migrations import ensure_schema

        if ensure_schema():
            print("[VRstaff] 数据库 schema 已迁移到最新 (alembic upgrade head)")
    except Exception as e:  # noqa: BLE001 —— 迁移失败必须**炸**, 不能降级
        print(f"[VRstaff] ❌ 数据库 schema 迁移失败: {type(e).__name__}: {e}")
        raise

    # ⚠️ 模型加载闸门 (2026-10-23, 批次 7-I): 配置矛盾 ⇒ **启动失败**。
    #   与 JWT SECRET_KEY 同款处置: 宁可起不来, 也不要"起来了但向量检索恒空"。
    _assert_model_load_policy()

    # ⚠️ 预热被**运维显式**跳过 (env/config), 而按需加载也没开 ⇒
    #   向量路必然不可用。这不是测试环境的必然(test kind 不在这里喊),
    #   必须吭声 —— 否则症状是"检索结果少了一路", 排查者根本想不到配置。
    _skip_kind, _skip_reason = _warmup_skip()
    if _skip_kind in ("env", "config") and not settings.MODEL_LOAD_ON_REQUEST:
        print(
            f"[VRstaff] ⚠️ 预热被跳过({_skip_reason}) 且未允许按需加载"
            "(MODEL_LOAD_ON_REQUEST=false) ⇒ 向量检索路不可用, 检索将退化为"
            "BM25/图谱/扩展源"
        )

    # ⚠️ 安全 (P0-03): JWT Secret Key 启动时强制校验 (fail-fast)
    #   - 防止生产环境用默认 dev 密钥 → 攻击者可伪造任意 admin token
    try:
        from app.auth.jwt_handler import _get_secret_key
        secret = _get_secret_key()
        print(f"[VRstaff] JWT SECRET_KEY 校验通过 (长度={len(secret)})")
    except RuntimeError as e:
        print(f"[VRstaff] [FAIL] JWT_SECRET_KEY 校验失败: {e}")
        raise  # 启动失败, 拒绝服务

    # ⚠️ 印实际监听的端口, 而不是无条件印 settings.PORT:
    #   `uvicorn app.main:app --port 18000` 这类显式传参会绕过 settings,
    #   届时横幅会印 8000 而服务跑在 18000 —— 排查时会被直接带偏
    #   (本项目踩过: 连错端口, 以为"修好了"其实用户根本没连上)。
    #
    # ⚠️⚠️ 取端口的来源必须是**真实存在的**东西。
    #   原来写 `getattr(app, "servers", [])` —— 但这里的 `app` 是 lifespan 的
    #   **FastAPI 实例**, 而 Starlette.__init__ 从不设 `servers` 属性,
    #   getattr 恒返回 [], 于是这段整体是死代码: 不一致告警永远不触发,
    #   而它本来就是为"start.sh 走 --port 绕过 settings"这个默认场景写的。
    #   (uvicorn.Server.servers 也只在 HAProxy 模式下才有值。)
    #
    #   现在从真正决定监听端口的两处取值: 命令行 --port, 再退到环境变量。
    _uv_port = _resolve_launch_port()
    _shown_port = _uv_port or settings.PORT
    print(f"[VRstaff] 服务启动 -> http://{settings.HOST}:{_shown_port}")
    if _uv_port and _uv_port != settings.PORT:
        print(f"[VRstaff] ⚠️ 实际端口 {_uv_port} 与 settings.PORT "
              f"({settings.PORT}) 不一致 —— 前端代理连的是 settings.PORT, 会连不上")
    print(f"[VRstaff] Neo4j -> {settings.NEO4J_URI}")
    # ⭐ 切片 5.5：Milvus 退役 ⇒ 向量库并进 PostgreSQL（pgvector）。
    #   ⚠️ 不打印 DSN —— 里面带凭据（打印即抄进日志，见 _announce_seeded_admin 同款理由）。
    print("[VRstaff] PostgreSQL -> 业务库 + pgvector 向量库 + checkpointer（同库）")
    print(f"[VRstaff] 模型目录 -> {settings.MODELS_DIR}")
    print(f"[VRstaff] 上传目录 -> {settings.UPLOAD_DIR}")

    # ⭐ 启动时自动初始化角色/权限/管理员账号
    try:
        from app.api.admin import seed_initial_admin
        initial_pwd = seed_initial_admin()
        if initial_pwd:
            _announce_seeded_admin(initial_pwd)
        else:
            print("[VRstaff] admin 已存在, 跳过 seed")
    except Exception as e:
        print(f"[VRstaff] seed_initial_admin 失败 (非致命): {e}")

    # 启动时确保 documents 表存在，避免 dashboard/stats 在空库时 500
    try:
        from app.knowledge.ingestion.ingest import _ensure_documents_table
        _ensure_documents_table()
        print("[VRstaff] documents 表已就绪")
    except Exception as e:
        print(f"[VRstaff] documents 表初始化失败 (非致命): {e}")

    # 孤儿导入清扫: 导入跑在 daemon 线程, 进程重启即死, 残留的 processing
    # 记录会永远卡在"排队中/导入中"且界面删不掉 (409) — 启动时统一标记失败
    try:
        from app.knowledge.ingestion.ingest import sweep_stale_processing
        swept = sweep_stale_processing()
        if swept:
            print(f"[VRstaff] 已清扫 {swept} 条中断的导入记录 (标记为失败, 可在界面删除)")
    except Exception as e:
        print(f"[VRstaff] 孤儿导入清扫失败 (非致命): {e}")

    # ⭐ 内置 demo MCP server 的**数据库种子已下线**（切片 2 · 规约决策 49/65/80）：
    #    server 的归属搬进了**领域包**（`tools.mcp_servers[]` + 岗位 `tools` 绑定），
    #    拓展管理改只读 ⇒ 页面上没有"新建/改绑定"的入口 ⇒ 数据库里也不该有
    #    一份 server 定义副本（两份会漂）。
    #    ⇒ 这里不再注册任何 server；启动期只做**包工具发现**（见 `_import_pack_tools`）。

    # ⭐ 孤儿会话巡检 (2026-09-29): 让"故障可见", 而不是静默累积。
    #
    # 背景: 曾有 455 条孤儿会话(user_id 在 users 表中不存在)在生产库里
    # 静静躺着, 无人知晓 —— 它们让侧栏看起来"混进了别人的对话"。
    # 根因是测试写生产库, 已由 conftest 的**换库**守卫根治
    # (切片 5.5: PG_DSN → <生产库名>_test, 见 tests/_pg_isolation.py);
    # 这里只负责**发现**: 一旦再出现, 启动日志必须喊出来。
    #
    # ⚠️ 只报警不自动删: 启动时删数据过于激进, 且可能误删"用户刚注销、
    #   用户行已删但会话该留"的合法场景。清理是显式动作(purge_orphan_conversations)。
    try:
        from app.api.conversation import count_orphan_conversations
        orphans = count_orphan_conversations()
        if orphans:
            print(
                f"[VRstaff] ⚠️ 发现 {orphans} 条孤儿会话 (user_id 不在 users 表)。"
                " 这会让会话列表混入无归属记录。可执行 "
                " python -c \"from app.api.conversation import purge_orphan_conversations as p; "
                "print(p(dry_run=True))\" 先预览, 确认后再清理。"
            )
    except Exception as e:
        print(f"[VRstaff] 孤儿会话巡检失败 (非致命): {e}")

    # ⭐ 启动期预热 (2026-10-01): 把 ~25s 的本地大模型加载与 Milvus 首查的
    #    index 等待移出用户的首个请求 —— 首请求 TTFT 从 ~25s 回到正常基线。
    #    后台 daemon 线程, 不阻塞启动; 失败已在预热函数内部降级并记录。
    # ⚠️ 必须在包文档导入**之前**启动: 向量导入线程要等预加载给出结论
    #    (见 _import_pack_documents 的 _run_vectors), 否则会撞上闸门失败。
    _start_background_warmup()

    # ⭐ 包文档导入 (规约决策 47): 启动时幂等把包内文档灌进检索。
    #    没有它, 新部署的检索**恒空** —— 而"检索恒空"在界面上与
    #    "知识库里没有相关资料"长得一样, 排查者根本想不到是导入没接上。
    _import_pack_documents()

    # ⭐ 包图谱导入 (切片 2): 把包里的图谱种子按 pack_id 写进 Neo4j
    #    ⇒ 内核的包过滤谓词 (`n.pack_id = $pack_id`) 才查得到东西。
    _import_pack_graph()

    # ⭐ 包工具发现 (切片 2): 拉起包里自带的 MCP server, 发现它们的工具
    #    ⇒ 领域工具能在对话里被岗位调用（决策 25 / 用户故事 9）。
    await _import_pack_tools()

    # ⭐ L2 本体契约校验（启动期）：非法契约拒绝启动（不降级）。
    _validate_pack_contract()

    # ⭐ 存量实体来源回填 (2026-12-05 评审修复 P0): 没有它, 图谱实体可见性的修复
    #    对已导入的文档不生效。后台 daemon 线程, 幂等, 失败留日志不阻断启动。
    _start_entity_provenance_backfill()

    # ⭐ 常驻任务调度器 (P2 收尾): 每 N 秒一轮 "到期入队 + 排空执行 + 过期审批清扫"。
    #    默认**关**(TASK_SCHEDULER_ENABLED=False) —— 测试与演示要确定性;
    #    关闭时的等价能力是外部 cron 定期打 POST /api/tasks/hooks/scan。
    _scheduler_task = None
    if settings.TASK_SCHEDULER_ENABLED:
        _scheduler_task = asyncio.create_task(_task_scheduler_loop())
        print(
            f"[VRstaff] 任务调度器已启动: 每 {settings.TASK_SCHEDULER_INTERVAL_SECONDS}s "
            "巡检一轮 (到期任务 / 队列执行 / 过期审批)"
        )

    # ⭐ trace 保留期 (2026-10-22, B-4): **独立于任务调度器**的清理循环。
    #    理由见 config.py 的注释 —— 挂在默认关的调度器下面 = 保留期形同虚设。
    _retention_task = None
    if settings.TRACE_RETENTION_ENABLED:
        _retention_task = asyncio.create_task(_trace_retention_loop())
        print(
            f"[VRstaff] trace 保留期已启动: 每 {settings.TRACE_RETENTION_INTERVAL_SECONDS}s "
            f"清理 {settings.TRACE_RETENTION_DAYS} 天前的 trace"
        )

    yield

    # 关闭
    if _scheduler_task is not None:
        _scheduler_task.cancel()
    if _retention_task is not None:
        _retention_task.cancel()
    # ⭐ 关连接池: PG 池是**进程级单例**, 不关的话 uvicorn 重载时旧连接
    #   会一直挂着（PG 侧表现为 idle in transaction 堆积, 且文件句柄不释放）。
    # ⭐ 顺序: **先放 saver, 再关池** —— saver 持有池, 池先关 ⇒ saver 变成
    #   "攥着已关的池"的僵尸（真踩过: PoolClosed: pool is already closed）。
    try:
        from app.agent.kernel.router import close_checkpointer
        from app.storage.pool import close_async_pool, close_pools

        await close_checkpointer()
        close_pools()
        await close_async_pool()
    except Exception as e:  # noqa: BLE001 - 退出路径不该盖掉真正的退出原因
        print(f"[VRstaff] [WARN] 连接池关闭异常(非致命): {type(e).__name__}: {e}")
    print("[VRstaff] 服务关闭")


async def _task_scheduler_loop() -> None:
    """常驻巡检循环。单轮失败只记日志不退出 —— 调度器死了比一轮巡检
    失败严重得多, 而 asyncio 任务静默退出正是那种"看起来一切正常"的故障。"""
    from app.agent.tasks import patrol

    # ⭐ 切片 3：旧的 `app/agent/tasks/runner.py`（单步执行路径）已随删除清单退场
    #   ⇒ 巡检改由 `harness_patrol` 承担（语义不变，执行换成 harness 多步）。
    from app.agent.tasks.harness_patrol import run_due_tasks

    # ⭐ B0-1: 标记"巡检协程活着" —— 观测端点的「巡检是否在跑」读它。
    #   协程退出/被取消时必须**清掉**, 否则面板会一直说"在跑"（谎报）。
    patrol.mark_loop_alive()
    interval = max(5, settings.TASK_SCHEDULER_INTERVAL_SECONDS)
    try:
        while True:
            try:
                await asyncio.sleep(interval)
                result = await run_due_tasks()
                if result["executed"] or result["enqueued"] or result["expired_approvals"]:
                    print(f"[VRstaff][调度器] {result}")
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - 单轮崩溃不退循环
                print(f"[VRstaff][调度器] 巡检一轮失败 (下轮重试): {type(e).__name__}: {e}")
    finally:
        patrol.mark_loop_stopped()


async def _trace_retention_loop() -> None:
    """trace 保留期清理循环 (2026-10-22, B-4)。

    ⭐ 与任务调度器**分开**: 保留期是运维需求(别让可观测数据把磁盘撑爆),
      默认开; 任务调度器是业务功能, 默认关。把两者绑一起的结果是
      "开关关着 → 保留期也没了", 而配置看上去只说了一个开关。

    ⚠️ 单轮失败只记日志不退出: 清理循环静默死掉 = 保留期悄悄失效,
      而症状要几个月后以"数据库太大"的形式出现, 届时早已没人记得它。
    """
    from app.observability.tracer import purge_traces_older_than

    interval = max(60, settings.TRACE_RETENTION_INTERVAL_SECONDS)
    while True:
        try:
            await asyncio.sleep(interval)
            # ⚠️ 同步 SQLite 写挪出事件循环 (与 chat.py 同一处置):
            #   清理是 DELETE, 慢库上可能阻塞几百毫秒, 不该压住别的请求。
            removed = await asyncio.to_thread(
                purge_traces_older_than, settings.TRACE_RETENTION_DAYS
            )
            if removed:
                print(f"[VRstaff][trace保留期] 已清理 {removed} 条超期 trace")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - 单轮崩溃不退循环
            print(f"[VRstaff][trace保留期] 清理一轮失败 (下轮重试): {type(e).__name__}: {e}")


# ============================================================
# FastAPI 应用实例
# ============================================================

app = FastAPI(
    title="VRstaff — 企业智能客服 Agent 系统",
    description="基于 LangGraph 的 9 Agent 智能客服系统",
    version="1.0.0",
    lifespan=lifespan,
)

from app.modules.common.errors import ApiError, api_error_handler

app.add_exception_handler(ApiError, api_error_handler)

# ============================================================
# CORS 中间件 — 允许前端跨域访问
# ============================================================

app.add_middleware(
    CORSMiddleware,
    # SPEC 4.7: 从 ["*"] 收紧为白名单, 避免任何来源都能调 API
    # 生产环境按前端部署域名配置 (环境变量 CORS_ALLOWED_ORIGINS, 逗号分隔)
    allow_origins=[
        "http://localhost:5173",   # Vite dev 默认端口
        "http://localhost:3000",   # 兼容旧开发端口（3000 在 Windows 排除区间内，默认已改 3100）
        "http://localhost:3100",   # 当前开发端口（与 frontend/vite.config.ts 默认一致）
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3100",
    ],
    allow_credentials=False,        # JWT 走 Authorization header, 无需 cookie
    allow_methods=["*"],
    allow_headers=["*"],
    # ⭐ 让浏览器 JS 能读到 X-Trace-ID (否则排障时前端拿不到这次请求的 id)
    expose_headers=["X-Trace-ID"],
)

# ⭐ 请求级 trace (B-1): 每个 HTTP 请求一个 trace_id, 贯穿该请求的全部日志。
#   放在 CORS **外面** (add_middleware 是"后加的更外层") → 于是
#   · trace_id 在 CORS 处理之前就设好了 (CORS 的 preflight 也算一次请求)
#   · 响应头 X-Trace-ID 由最外层补上, 不受 CORS 改写影响
app.add_middleware(TraceIdMiddleware)


# ============================================================
# 路由注册
# ============================================================

# 健康检查
@app.get("/api/health")
async def health_check(response: Response):
    """
    健康检查端点

    真实探测各组件连通性（而不是返回写死的 "connected"）：
      - Neo4j: verify_connectivity() 做一次轻量握手
      - 向量库: health_check() 确认 PG/pgvector 可达
      - LLM: 检查 API Key 是否已配置
    任一存储组件异常 → 整体状态 degraded

    ⭐⭐ 2026-10-22（批次 7-G, E-9）: **依赖降级时回 HTTP 503**，不再一律 200。

      为什么改: 这条端点存在的意义是"告诉别人我还能不能用"。
      降级时回 200，等于把"图谱查询不可用"说成"服务正常" ——
      而这正是 D 盘故障那晚的形状: 容器在重启风暴里反复退出又拉起,
      而 healthcheck 只认进程退出 ⇒ 永远不报 unhealthy ⇒
      用户只看到"健康检查超时", 看不到"依赖其实早就没了"。

      ⚠️ 约定 #14 的原话是"降级不崩, 但必须吭声" —— 降级**不崩**这条仍然成立
        (body 结构不变, 组件字段照常给出); 改的是**状态码**:
        200 = 能用, 503 = 活着但依赖不全。
        仍要"进程活着"这个信号的话用 /api/health/live（见下）。

      ⚠️ 谁在依赖这个状态码:
        · start.sh 的就绪判定（改成"200 且 body.status == healthy"，
          降级时打警告但继续启动）
        · docker compose 的 backend healthcheck（用 /api/health/live，
          因为 liveness 不该因为依赖降级就判死）
        · E2E 的服务就绪等待（改成"有 HTTP 响应"即视为进程已起）
    """
    # ⚠️ 两处探针都加了时间预算 (2026-10-19 浏览器级回归实测):
    #   故障形态是"连得上、但不返回" —— Bolt 连接 Established、线程 0 CPU。
    #   那种情况**不抛异常**, 于是下面两个 except 分支都成了死代码:
    #     · /api/health 一直挂着 → E2E 后端起不来, 编排/探针系统跟着卡
    #     · 概览页停在骨架屏
    #   健康检查尤其不能被下游拖死: 它存在的意义就是告诉别人"我还能用"。
    neo4j_status = "connected"
    try:
        from app.knowledge.kg.queries import get_neo4j_driver
        from app.utils.watchdog import call_with_budget

        def _neo4j_handshake() -> bool:
            # verify_connectivity 成功返回 None、失败抛异常 —— 曾经写
            # `... or True` 是恒真的死表达式 (mypy func-returns-value 抓出)
            get_neo4j_driver().verify_connectivity()
            return True

        ok = call_with_budget(
            _neo4j_handshake,
            HEALTH_PROBE_BUDGET_SECONDS,
            "健康检查·Neo4j 握手",
            default=None,
        )
        if ok is None:
            neo4j_status = "error: timeout"
    except Exception as e:
        neo4j_status = f"error: {type(e).__name__}"

    # ⭐ 切片 5.5：body 的 key 随实现一起改名 —— 探的是 pgvector，就叫 "postgres"。
    #   （切片 5.2 迁移时**刻意**保留 "milvus" 这个名字，为了不破坏契约；
    #    Milvus 退役后那个名字只剩误导性 ⇒ 这一轮把它正名。）
    vector_status = "connected"
    try:
        from app.knowledge.retrieval.vector_store import get_vector_store
        from app.utils.watchdog import call_with_budget

        reachable = call_with_budget(
            lambda: bool(get_vector_store().health_check()),
            HEALTH_PROBE_BUDGET_SECONDS,
            "健康检查·向量库心跳",
            default=None,
        )
        if reachable is None:
            vector_status = "error: timeout"
        elif not reachable:
            vector_status = "error: unreachable"
    except Exception as e:
        vector_status = f"error: {type(e).__name__}"

    # ⭐ 2026-12-16 评审修复: 判据必须与 utils/llm.py 的 key 解析**同源** ——
    #   生效 key = LLM_API_KEY (通用) 或 (provider=deepseek 时的 DEEPSEEK_API_KEY)。
    #   此前只看 DEEPSEEK_API_KEY ⇒ 默认 minimax + LLM_API_KEY 的部署健康检查
    #   恒报 not_configured (反向: 只留一个失效的 DEEPSEEK key 也会谎报 available)。
    _llm_provider = str(getattr(settings, "LLM_PROVIDER", "") or "").strip().lower()
    _llm_key = settings.LLM_API_KEY or (
        settings.DEEPSEEK_API_KEY if _llm_provider == "deepseek" else ""
    )
    llm_status = "available" if _llm_key else "not_configured"

    # ⭐ 模型状态 (2026-10-23, 批次 7-I): 把"向量路到底有没有模型"**暴露出来**。
    #   之前"向量路降级"是完全不可见的 —— 症状与"知识库里没有相关内容"同形。
    #   ⚠️ 只报告状态, **不触发加载**(健康检查不该把模型加载起来: 冷加载 ~25s,
    #     坏介质上还会挂住)。overall 也不因此变 degraded ——
    #     模型是**增强**(向量路降级后 BM25/图谱仍能作答), 让它判死服务是错的。
    try:
        from app.utils.embedding_client import preload_state

        _model_state = preload_state()
        models_status = (
            f"embedder:{_model_state['embedder']}, reranker:{_model_state['reranker']}"
        )
    except Exception as e:  # noqa: BLE001 - 状态读取失败不该让健康检查 500
        models_status = f"error: {type(e).__name__}"

    overall = (
        "healthy"
        if neo4j_status == "connected" and vector_status == "connected"
        else "degraded"
    )

    body = {
        "status": overall,
        "neo4j": neo4j_status,
        # ⭐ key 名跟着实现走：探的是 PostgreSQL/pgvector ⇒ "postgres"。
        #   （"milvus" 这个名字随 Milvus 退役一起退休。）
        "postgres": vector_status,
        "llm": llm_status,
        "models": models_status,
    }
    # ⭐ 降级 ⇒ 503（见上面 docstring 的理由）。
    #   用 Response 的 status_code 而不是抛 HTTPException:
    #   抛异常会走 FastAPI 的错误处理, body 结构会变（detail 包裹）,
    #   而"降级必须吭声"要求 body 仍然是那份结构化报告。
    if overall != "healthy":
        response.status_code = 503
    return body


@app.get("/api/health/live")
async def health_live():
    """存活探针 (liveness): 进程还在服务就回 200, **不碰任何依赖**。

    ⭐ 为什么要单独一个端点（2026-10-22, 批次 7-G, E-9）:

      "活着"和"能用"是两件事。
      · /api/health        = 能用吗?（探测 Neo4j/PostgreSQL, 降级回 503）
      · /api/health/live   = 还在服务吗?（恒 200, 毫秒级返回）

      容器编排里, **存活探针**若用"能用"来判, 那么依赖一降级
      容器就被标 unhealthy —— 而依赖降级通常不是容器自己的错,
      把它判死会引发无谓的重建/重启风暴（这正是 D 盘那晚的教训）。
      所以 compose 的 backend healthcheck 用 live,
      而 start.sh 的**就绪**判定用 /api/health（判"能不能用"）。
    """
    return {"status": "alive"}


# 对话 API（延迟导入，避免循环依赖）
from app.api import admin as admin_api
from app.api import auth as auth_api
from app.api import chat, conversation, documents, feedback, graph
from app.api import dashboard as dashboard_api
from app.api import extensions as extensions_api
from app.api import ontology_contract as ontology_contract_api
from app.api import operations as operations_api
from app.api import profile as profile_api
from app.api import settings as settings_api
from app.api import tasks as tasks_api
from app.api import traces as traces_api

app.include_router(chat.router)
app.include_router(conversation.router)
app.include_router(feedback.router)
app.include_router(documents.router)
app.include_router(graph.router)
# ⚠️ `weknora` 路由已随切片 1.8-c 删除（规约切片 1 删除表：
#    "WeKnora 与 API 扩展源、MCP 的检索源身份"）—— 留在这里会 import 失败。
app.include_router(auth_api.router)
app.include_router(admin_api.router)
app.include_router(extensions_api.router)
app.include_router(dashboard_api.router)
app.include_router(traces_api.router)
# 数字员工任务域 (Slice 6): 任务 CRUD + 动作审计 + 审批中心
app.include_router(tasks_api.router)
# ⭐ L2 本体契约（运行时真相源）：读取 / 修订 / 对齐复核 / AO 离线初稿导入
app.include_router(ontology_contract_api.router)
# ⭐ 运维工作台只读数据面：设备台账/详情 / 机理规则 / 审计账本与复核事件
app.include_router(operations_api.router)
# 空态展示文案（欢迎语 + 快捷推荐词）—— 领域文案由 DomainProfile 下发,
# 前端不再持有 IT 专用措辞。放在最后注册, 与业务 router 无耦合。
app.include_router(profile_api.router)
# Super-agent 运行时开关 (specs/super-agent-alignment-spec.md §2)
app.include_router(settings_api.router)

# DocCRM 对齐后的业务模块（M03 起由注册表统一挂载）
from app.module_registry import module_routers

for _module_router in module_routers():
    app.include_router(_module_router)


# ============================================================
# 直接运行入口
# ============================================================

if __name__ == "__main__":
    import uvicorn
    # reload 走独立开关 settings.RELOAD, 不再挂在 DEBUG 上 ——
    # 两个 ~2GB 模型是进程内加载的, 每次 reload 都重载一遍内存会翻倍,
    # 曾把 Docker 里的 Neo4j 一起拖死 (见 config.RELOAD 注释)。
    #
    # ⭐ 切片 5.1: Windows 上显式给 uvicorn 一个 **Selector** loop factory。
    #   uvicorn 0.53 在 Windows 默认选 Proactor（uvicorn/loops/asyncio.py）,
    #   而 psycopg3 异步驱动不支持 Proactor ⇒ 不给 factory, 异步 PG 池建不起来。
    #   非 Windows 平台不动（默认就是 Selector/uvloop）。
    _loop_kwargs = {}
    if sys.platform == "win32":
        _loop_kwargs["loop"] = "app.storage.loop:selector_loop_factory"
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.RELOAD,
        **_loop_kwargs,
    )
