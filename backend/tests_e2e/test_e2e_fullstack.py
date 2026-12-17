"""
================================================================
test_e2e_fullstack.py — 全真链路端到端（PostgreSQL/pgvector + Neo4j 在环）
================================================================

级别: E2E (marker=e2e + fullstack: **需要 Docker 里的 PostgreSQL/pgvector 与 Neo4j**)
对应 SPEC: docs/e2e-testing.md §7 第 4 项「PostgreSQL/Neo4j 在环全真链路」

⭐ 为什么这条链路单独一档, 而不是并进 tests_e2e:
   tests_e2e 那一套的全部前提是**没有外部依赖** —— conftest 关掉 WeKnora、
   跳过模型预热, /api/health 报 degraded 而非 5xx, 于是它能在 CI 上稳定跑。
   而本文件要验的恰恰是"依赖**在**的时候链路通不通":
     上传 → 摄取 → 分块 → 向量化(真 bge-m3) → **PG 的 chunks 表** → 混合检索 →
     对话 SSE 下发 sources → 引用溯源非空
   这些在 tests_e2e 里全都表现为"降级但 200", 一个断言都抓不到。

⚠️ 隔离纪律与 tests_e2e 相同, 但有一条**故意不同**:
   上传目录 / BM25 索引仍然指向临时目录(**绝不碰生产数据**),
   而数据库隔离靠**换库**(切片 5: `PG_DSN` 指向 `<生产库名>_e2e`,
   每轮 E2E **先删再建**) —— 所以:
     · chunk 会被**真写入** E2E 库的 `chunks` 表(用 run_id 前缀隔离断言对象)
     · 用例只查**本轮那个 E2E 库**(DSN 现算 + 与被测进程对账, 见 _e2e_dsn)
     · 文档用带随机 run_id 的**罕见关键词**, 断言只认自己那条
   这样既能验真链路, 又不会踩到别人正在用的数据。
   ⛔ Milvus 已退役（切片 5.2）: 向量块不再落在 Milvus, 而在 PG 的 `chunks` 表。

运行方式:
    docker compose -f docker/docker-compose.yml up -d postgres neo4j
    cd backend && pytest tests_e2e/test_e2e_fullstack.py -v
    # 或者按成本分档(见 Makefile): test-e2e-full / test-e2e-full-slow

    无 Docker 时: 整个文件 skip(见 require_fullstack fixture), 不算失败。

⚠️ 跑慢子集(`make test-e2e-full-slow`)前确认**机器是闲的**: 这几条要做
   真实摄取, 冷加载 bge-m3 实测 20.3s + 首次推理 10.7s ≈ 31s, 只占 ~1.2GB
   内存 —— 但机器忙时(如上一轮测试的残留进程还在抢 CPU)摄取会成倍变慢。
   摄取卡住时先看 status/progress, 见 _wait_for_ingest 的说明。
================================================================
"""

import os
import time
import uuid

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.fullstack]


# ============================================================
# 前置: 依赖是否在环
# ============================================================

def _e2e_dsn(e2e_server) -> str:
    """E2E 专用库的 DSN —— **现算 + 与被测进程对账**, 绝不连生产库。

    ⛔ 为什么不能直接抄 `os.environ["PG_DSN"]`:
       E2E 是**两个进程** —— 被测的 uvicorn 子进程(env 由 conftest 注入, 指向
       `<生产库名>_e2e`) 与 pytest 本体(env 来自 backend/.env, 仍指向**生产库**)。
       ⇒ 抄 .env 的 DSN = 把"查 chunk 行数"打到生产库上。
       ⇒ 这里用**子进程用的同一个函数**(`tests_e2e._isolated_server.e2e_pg_dsn`)
       现算, 并与 `e2e_server.pg_db` 对账 —— 对不上就拒连(宁可红, 不碰别的库)。
    """
    from tests_e2e._isolated_server import e2e_pg_dsn

    dsn = e2e_pg_dsn()
    db_name = dsn.split("/")[-1].split("?")[0]
    assert db_name == e2e_server.pg_db, (
        f"算出的 E2E 库名 {db_name!r} 与被测进程用的 {e2e_server.pg_db!r} 不一致 —— "
        f"拒绝连接(防的是把这次查询打到别的库上)"
    )
    return dsn


def _pg_reachable(dsn: str) -> bool:
    """PG（pgvector 所在库）是否真的在环。

    ⭐ 为什么探的是**具体库 + 具体表**而不是"端口通不通":
       端口通 ≠ 能查 `chunks` 表（E2E 库没建 / Alembic 迁移没跑 ⇒ 表不存在）。
       ⇒ 这里真的执行一次 SELECT —— 端口通但表不存在同样算"不在环"。
    """
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM chunks LIMIT 1")
                cur.fetchall()
        return True
    except Exception:  # noqa: BLE001 —— 探测失败一律当作"不在环"(不猜)
        return False


def _neo4j_port() -> int:
    """从**真实配置**里取 Bolt 端口, 不写死 7687。

    ⚠️ 本项目 Neo4j 映射到 **27687**(Windows 动态端口范围 1024-14999 会锁住
    7687, 故 compose 里统一 +20000, 见 docker-compose.yml 的注释)。
    写死 7687 的后果是"容器明明 healthy 却报缺依赖" —— 看起来像环境坏了,
    实际是探针查错了端口。同族于 AGENTS.md 记的"验证打在错误的地址上"。
    """
    uri = os.getenv("NEO4J_URI") or ""
    if uri:
        # bolt://localhost:27687 → 27687
        port_part = uri.rsplit(":", 1)[-1].split("/", 1)[0]
        try:
            return int(port_part)
        except ValueError:
            pass
    return 27687


def _neo4j_reachable() -> bool:
    try:
        import socket

        host = os.getenv("NEO4J_HOST") or (
            os.getenv("NEO4J_URI", "").rsplit("://", 1)[-1].split(":", 1)[0] or "localhost"
        )
        with socket.create_connection((host, _neo4j_port()), timeout=3):
            return True
    except (OSError, ValueError):
        return False


@pytest.fixture(scope="module", autouse=True)
def require_fullstack(e2e_server):
    """依赖不在环就整档 skip —— 而不是让用例红。

    ⚠️ skip 要说清"缺什么": 否则 CI 上看到一堆 skip 会以为"这些用例
    没人写", 实际是没起容器。让人一眼知道该怎么让它跑起来。
    """
    missing = []
    dsn = _e2e_dsn(e2e_server)
    db_name = dsn.split("/")[-1].split("?")[0]
    if not _pg_reachable(dsn):
        missing.append(f"PostgreSQL/pgvector(库 {db_name})")
    if not _neo4j_reachable():
        missing.append(f"Neo4j(:{_neo4j_port()})")
    if missing:
        pytest.skip(
            f"全真链路需要 Docker 依赖, 缺: {', '.join(missing)}。"
            f"启动: docker compose -f docker/docker-compose.yml up -d postgres neo4j"
        )


# ============================================================
# 摄取轮询: 全档共用一份
# ============================================================

#: 摄取终态取值来自 ingest.py。partial = 图谱抽取失败但向量已写入,
#: 是**合法降级**, 所以只把 error 当失败。
_INGEST_TERMINAL = {"ok", "partial", "error"}

#: 轮询总上限。兜底, 不是预期耗时。
_INGEST_TIMEOUT_S = 900.0

#: ⭐ 停滞判定: stage 文本连续这么久没变, 就判定摄取**卡住**并立刻失败,
#: 而不是继续死等到总上限。
#:
#: 为什么需要: 2026-10-11 实测一次"卡住"的摄取整整等了 15 分钟才报错,
#: 而报错只有一句"未到终态" —— 拿到手还要再查一轮才知道卡在哪。
#: 实测一次正常摄取里最慢的单个 stage 也就几十秒(冷加载 bge-m3 31s),
#: 给 300s 有三倍余量, 不会误伤。
#:
#: ⚠️ 必须按 **stage 文本**判, 不能按 progress: ingest.py 在
#:   `向量化 0/N` 之后直到 add_documents 返回才写下一条, 而
#:   add_documents 里串着 嵌向量 → **PG 写 chunks 表并提交事务** 两步,
#:   progress 全程都是 20。stage 才是真正会动的那个字段
#:   (LLM 抽取阶段是 `LLM 抽取 i/N 块`, 会逐块变)。
_INGEST_STALL_S = 300.0


def _wait_for_ingest(
    client,
    doc_id: str,
    *,
    timeout: float = _INGEST_TIMEOUT_S,
    stall_timeout: float = _INGEST_STALL_S,
) -> dict:
    """轮询摄取到终态并返回文档记录; 停滞或超时则 fail。

    ⚠️ 失败信息必须带 **stage**: 它比 progress 有用得多 ——
    `progress=20` 只说明进度条走到 20, 而 `stage='向量化 0/1 块'` 直接
    指出了停在哪一步(向量化 / LLM 抽取 i/N / 写入知识图谱 / 重建检索索引)。
    只说"未到终态"等于把四种完全不同的故障压成同一句话。
    """
    deadline = time.monotonic() + timeout
    item: dict = {}
    last_stage: object = object()
    last_change_at = time.monotonic()
    while time.monotonic() < deadline:
        item = client.get(f"/api/documents/{doc_id}").json()
        if item.get("status") in _INGEST_TERMINAL:
            return item

        stage = item.get("stage")
        if stage != last_stage:
            last_stage, last_change_at = stage, time.monotonic()
        else:
            idle = time.monotonic() - last_change_at
            if idle > stall_timeout:
                pytest.fail(
                    f"摄取 {doc_id} 停滞: stage={stage!r} 连续 {idle:.0f}s 未变化 —— "
                    f"不是慢, 是卡住了。请带这条信息去查该 stage 对应的依赖。"
                    f"(status={item.get('status')!r} progress={item.get('progress')!r} "
                    f"chunk_count={item.get('chunk_count')!r} "
                    f"err={item.get('error_msg')!r})"
                )
        time.sleep(3.0)

    pytest.fail(
        f"摄取 {doc_id} {timeout:.0f}s 未到终态 —— "
        f"status={item.get('status')!r} stage={item.get('stage')!r} "
        f"progress={item.get('progress')!r} "
        f"chunk_count={item.get('chunk_count')!r} "
        f"err={item.get('error_msg')!r}"
    )
    raise AssertionError("unreachable")  # pragma: no cover


# ============================================================
# 查 PG 的 chunks 表（切片 5: 向量块从 Milvus 迁到 PG/pgvector）
# ============================================================

def _active_pack_id() -> str:
    """被测进程的**激活包 id**（向量命名空间的那一半）。

    ⭐ 为什么向产品要而不是自己拼:
      · 切片 5 之后向量块的定位键是 **(pack_id, collection)** 复合键
        （`app/storage/ports.py` 的 `COLLECTIONS` 与 `app/knowledge/retrieval/vector_store.py`
        的读写口径都是这么写的）⇒ pack_id 拼错就是查错命名空间;
      · 包 id 由 loader 强制"清单 id == 目录名" ⇒ 用产品的解析入口
        (`app.packs.runtime.active_pack_id`) 拿到的就是被测进程那一份
        （两个进程读**同一份 env** ⇒ 解析结果必然一致）。
    """
    from app.packs.runtime import active_pack_id

    return active_pack_id()


def _count_user_chunks(dsn: str, doc_id: str) -> int:
    """PG `chunks` 表里属于这份文档的块数。

    定位口径 = 摄取侧的写入口径（`app/knowledge/ingestion/ingest.py`）:
      · collection = `user_documents` —— **摄取管线独占**的那一类语料
        （包自带知识在 `documents`, FAQ 在 `faqs` ⇒ 不该被这条断言算进去）
      · pack_id = 激活包（见 _active_pack_id）
      · doc_id = 上传接口返回的那份文档
    ⚠️ 参数化查询（不拼字符串）: doc_id 虽是接口给的, 但仍不进 SQL 字面量。
    """
    import psycopg
    from app.storage.ports import COLLECTION_USER_DOCUMENTS

    with psycopg.connect(dsn, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM chunks "
                "WHERE pack_id = %s AND collection = %s AND doc_id = %s",
                (_active_pack_id(), COLLECTION_USER_DOCUMENTS, doc_id),
            )
            row = cur.fetchone()
    return int(row[0]) if row else 0


# ============================================================
# 用例
# ============================================================

#: 这份文档的内容用罕见词, 保证断言只可能命中自己刚上传的那条,
#: 不受库里已有数据干扰(run_id 每次不同)。
_DOC_TEMPLATE = """# 检索探针文档 {run_id}

故障代号: ZQ{run_id}-7731

处理步骤:
1. 确认工单 ZQ{run_id}-7731 的状态
2. 查阅值班手册第 4 节
3. 若仍失败, 升级至二线支持

关键词: 独特定位串 XK{run_id}
"""


def test_health_reports_connected_when_dependencies_up(admin_client):
    """依赖在环时 /api/health 必须说 connected —— 降级必须可观测(约定 #14)。

    这条同时是"我确实连上了真 PG/pgvector"的证据: tests_e2e 里它恒为 degraded,
    两者对照就知道在环档位真的生效了。

    ⚠️ 字段名跟着实现走: 切片 5.5 起健康报告里的向量库项叫 **"postgres"**
       （"milvus" 这个名字随 Milvus 退役一起退休）⇒ 断言必须用现名,
       否则这条会永远红, 而且红得**看不出**是"字段改名"还是"依赖没在环"。
    """
    body = admin_client.get("/api/health").json()
    assert body["postgres"] == "connected", f"PostgreSQL/pgvector 未在环: {body}"
    assert body["neo4j"] == "connected", f"Neo4j 未在环: {body}"
    assert body["status"] == "healthy", body


def test_upload_ingests_and_becomes_retrievable(admin_client, e2e_server):
    """⭐ 主链路: 上传 → 摄取 → 真向量入库 → 检索能命中。

    断言纪律: 不断言模型给的答案**内容**, 只断言
      1. 摄取完成 (status 落到 published/ready 一类的终态)
      2. **关键词确实能召回** —— 通过 /api/documents 列表或检索接口
      3. 召回结果里出现我们独有的 run_id 标记

    这里刻意**不断言** "答案里出现了 run_id": 那是 LLM 的自由发挥, 换模型
    就漂。真正的链路证据是"检索这一路能召回", 那才是被测系统该保证的。
    """
    run_id = uuid.uuid4().hex[:8]
    content = _DOC_TEMPLATE.format(run_id=run_id)
    filename = f"probe-{run_id}.md"

    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (filename, content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, f"上传失败: {resp.status_code} {resp.text}"
    body = resp.json()
    doc_id = body.get("doc_id") or body.get("id")
    assert doc_id, f"上传未返回 doc_id: {body}"

    # 摄取是**异步线程**, 轮询到终态(终态定义/超时口径见 _wait_for_ingest)。
    item = _wait_for_ingest(admin_client, doc_id)

    assert item["status"] != "error", f"摄取失败: {item.get('error_msg') or item}"
    assert item.get("chunk_count", 0) > 0, f"未产出任何分块: {item}"

    # ⭐ 真检索: 问一个只有这份文档能回答的问题, 看 sources 里有没有它。
    #   这一步同时穿过: 向量嵌入 → **PG 的 chunks 表** → 混合检索 → RRF → rerank → sources。
    #
    #   ⚠️⚠️ 提问必须**明确指向知识库**, 否则会被判成闲聊而短路:
    #     2026-10-10 实测: "故障代号 ZQ-xxx 应该怎么处理?" 被路由到
    #     general_conversation(闲聊节点), 整条链是
    #     [intent_recognition, general_conversation, safety_compliance,
    #      answer_fusion] —— **压根没有检索节点**, 于是永远没有 sources。
    #     而那种失败看起来像"检索链路没跑通", 会把人引向错误的方向
    #     (去查向量库 / PG 的 chunks 表), 真因只是问题没问对。
    #   断言里因此带上 steps 列表: 有没有检索节点一眼可见。
    conv_id = f"probe_conv_{run_id}"
    events = admin_client.sse(
        "/api/chat",
        {
            "message": f"请查阅知识库: 故障代号 ZQ{run_id}-7731 在公司文档里的处理办法是什么?",
            "conversation_id": conv_id,
        },
    )
    types = [e.get("type") for e in events]
    assert "error" not in types, f"LLM 报错: {events}"

    sources_events = [e for e in events if e.get("type") == "sources"]
    # ⭐ 失败时把**完整事件流**打出来: "无 sources" 有好几种病因
    #   (检索真的空 / 没派到检索节点 / 权限过滤掉 / 摄取没写进 PG 的 chunks 表),
    #   而它们在断言处看起来一模一样。事件序列能一眼区分:
    #   有 retrieval step = 检索跑过了但没结果; 没有 = 压根没进检索节点。
    assert sources_events, (
        f"无 sources 事件 —— 检索链路没跑通。"
        f"摄取结果: status={item.get('status')} chunks={item.get('chunk_count')} "
        f"err={item.get('error_msg')}。\n事件序列: {types}\n"
        f"steps: {[e.get('step') for e in events if e.get('type') == 'step']}"
    )

    all_sources = [s for ev in sources_events for s in (ev.get("sources") or [])]
    assert all_sources, "sources 事件存在但内容为空"
    # 字段契约来自 chat.py:962-968 (title/source/score/doc_id) —— **没有 snippet**。
    # 照抄一个不存在的字段名会让断言恒假, 而报错只会说"没命中"。
    for s in all_sources:
        assert s.get("title"), f"来源缺 title(引用溯源断裂): {s}"
        assert "source" in s or "doc_id" in s, f"来源缺定位字段: {s}"

    # ⭐ 命中判据: 我们上传的文档名里带 run_id, 而 sources 的 title 取自
    #   文档名(chat.py:958-963 的回查顺序)。所以"title 里有 run_id"就是
    #   "检索这一路确实召回了我们刚上传的那条"。
    #   不断言"答案是对的" —— 那是 LLM 的活, 换模型就漂。
    matched = [s for s in all_sources if run_id in (s.get("title") or "")]
    assert matched, (
        f"检索结果里没有本次上传的文档(run_id={run_id}) —— "
        f"可能没写进 PG 的 chunks 表, 或检索没召回。"
        f"实际来源: {[s.get('title') for s in all_sources]}"
    )


def test_upload_rejects_unsupported_type(admin_client):
    """边界: 不支持的文件类型必须被**明确拒绝**, 不能静默入库。

    这是 in-loop 档位容易漏掉的一条: 降级路径多, 容易顺手把校验也降级掉。
    """
    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": ("bad.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert resp.status_code == 400, f"不支持的类型应 400, 实得 {resp.status_code}"
    assert "不支持的文件类型" in resp.text, resp.text


def test_document_delete_actually_removes_its_chunks(admin_client, e2e_server):
    """⭐ 删除必须**真的删掉**向量块, 而不是只删文档记录。

    2026-10-10 修掉的两个缺陷都会让这条红:
      · `delete_by_where` 的 where 条件恒 0 行(metadata 存 JSON 串) → 孤儿块
      · delete 之后没 flush → 删除不推进可见性
    症状都是"文档明明删了却还能搜到, 且没有任何报错"
    (ingest.py 的注释其实早就预警过这句)。

    断言方式: 直接查 **PG 的 `chunks` 表** —— 该 doc_id 的 chunk 还剩几行。
    ⭐ 切片 5 之后判据从 Milvus 迁到 PG: Milvus 时代"删完 row_count 不降"
       (统计滞后)⇒ 当时只能改查"目标数据还在不在"; PG 里**事务提交即见**
       ⇒ 行数直接降 ⇒ 这里直接数行数, 判据更硬。
       ⚠️ 数的仍是"**这一个 doc_id 的行**", 不是全集 —— 全集里还有别的文档的块
       (FAQ / 包自带知识 / 别的用例上传的探针)。
    """
    import uuid as _uuid

    run_id = _uuid.uuid4().hex[:8]
    content = _DOC_TEMPLATE.format(run_id=run_id)
    filename = f"del-probe-{run_id}.md"

    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (filename, content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json().get("doc_id")
    assert doc_id

    # 等摄取到终态
    item = _wait_for_ingest(admin_client, doc_id)
    assert item.get("status") != "error", item
    assert item.get("chunk_count", 0) > 0, f"未产出分块, 无从验证删除: {item}"

    # 直接查 PG 的 chunks 表: 删除前该 doc 有几行
    dsn = _e2e_dsn(e2e_server)

    before = _count_user_chunks(dsn, doc_id)
    assert before > 0, (
        f"摄取完成后 PG 的 chunks 表里查不到 {doc_id} 的任何 chunk —— "
        f"说明写入侧的定位键(pack_id/collection/doc_id)没对上(上传时也该红)"
    )

    # 走真实删除 API
    resp = admin_client.delete(f"/api/documents/{doc_id}")
    assert resp.status_code == 200, f"删除失败: {resp.status_code} {resp.text}"

    after = _count_user_chunks(dsn, doc_id)
    assert after == 0, (
        f"删除后 PG 的 chunks 表里还剩 {after} 个 chunk —— 孤儿块(文档删了却仍能搜到)。"
        f"删除前 {before} 行。doc_id={doc_id}"
    )

    # 文档记录侧也不该再有这条(切片 5: 业务表也在 PG 里)
    assert admin_client.get(f"/api/documents/{doc_id}").status_code == 404, (
        "删除后仍能查到文档记录(documents 表侧没删干净)"
    )


def test_confidential_doc_not_retrievable_by_viewer(admin_client, make_user, e2e_server):
    """⭐⭐ 权限隔离: viewer 检索不到 internal 文档 —— 端到端真实用户路径。

    这是 2026-10-10 那两个 metadata 过滤缺陷**最该守**的地方。
    缺陷存在时, `doc_id in [白名单]` 这条 where 恒 0 行 —— 后果是
    "什么都搜不到"(fail closed, 看着像功能坏了)。修好后这里要验的是
    **反向**: 有权限的人能搜到, 没权限的人**真的搜不到**。

    为什么这条比"过滤能不能命中"更重要:
      · 过滤命中失败 → fail closed → 用户看到"搜不到"(可见的故障)
      · 过滤放行      → fail open  → **别人能看到机密内容**(静默的泄漏)
    后者才是必须用真实用户路径守住的那一端。

    角色矩阵(rbac.py): viewer 只有 doc:read:public; editor 多一档 internal;
    admin 全有。所以造一份 internal 文档, 断言:
      admin 搜得到 / editor 搜得到 / **viewer 搜不到**
    """
    import uuid as _uuid

    run_id = _uuid.uuid4().hex[:8]
    content = _DOC_TEMPLATE.format(run_id=run_id)
    filename = f"secret-{run_id}.md"

    # admin 上传(上传时密级固定 public, 下面直接改库升到 internal)
    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (filename, content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json().get("doc_id")
    assert doc_id

    item = _wait_for_ingest(admin_client, doc_id)
    assert item.get("status") != "error", item
    assert item.get("chunk_count", 0) > 0, item

    # ⚠️ 用**真实 API** 改密级(PUT /api/documents/{id}/permissions),
    #   不直接改库(切片 5 起业务表也在 PG 里, 但**仍然**只走 API —— 见下)。
    #
    #   第一版这里是 `sqlite3.connect(app.config.settings.SQLITE_PATH)`,
    #   结果改的是**生产库**(D:/vrstaff-data/...) —— pytest 进程读 .env,
    #   而 E2E 子进程读的是 conftest 注入的临时库。两个进程两个库, 于是
    #   UPDATE 落在生产库(且那里没有这条文档), 后端根本没被改到, 密级仍是
    #   public → viewer "有权看到"完全正确 → 测试红了。
    #
    #   ⭐ 那次红是**测试自己的问题**, 不是权限泄漏。上面那句"改完立刻回读
    #   断言"的前置守卫把它挡下来了 —— 否则就会去"修"一个不存在的安全缺陷,
    #   而本项目已经因为"测试写生产库"吃过好几次亏(AGENTS.md §21/§23)。
    resp = admin_client.put(
        f"/api/documents/{doc_id}/permissions",
        json={"security_level": "internal"},
    )
    assert resp.status_code == 200, f"改密级失败: {resp.status_code} {resp.text}"
    # 回读确认真的生效(不是"以为改成功了" —— 前两次红都是这个环节)
    after_perm = admin_client.get(f"/api/documents/{doc_id}").json()
    assert after_perm.get("security_level") == "internal", (
        f"密级未生效: {after_perm.get('security_level')!r} —— "
        f"测试前置条件没造出来, 此时 viewer 能看到是**正确**行为"
    )

    def can_see(client) -> bool:
        """该用户检索时, sources 里是否出现这份文档。"""
        conv = f"perm_{run_id}_{_uuid.uuid4().hex[:6]}"
        events = client.sse(
            "/api/chat",
            {
                "message": f"请查阅知识库: 故障代号 ZQ{run_id}-7731 的处理办法?",
                "conversation_id": conv,
            },
        )
        titles = [
            s.get("title") or ""
            for ev in events
            if ev.get("type") == "sources"
            for s in (ev.get("sources") or [])
        ]
        return any(run_id in t for t in titles)

    assert can_see(admin_client), (
        f"admin(admin 有全部密级权限) 都搜不到 internal 文档 {doc_id} —— "
        f"过滤条件本身失效(白名单推给了向量库但没匹配上)"
    )

    editor, _info = make_user("role_editor")
    assert can_see(editor), (
        "editor 有 doc:read:internal 却搜不到 —— 过滤比该有的更严(fail closed), "
        "属功能故障但不是泄漏"
    )

    viewer, _vinfo = make_user("role_viewer")
    leaked = can_see(viewer)
    assert not leaked, (
        f"⚠️⚠️ viewer 搜到了 internal 文档 {doc_id} —— **权限泄漏**。"
        f"sources 里出现了本次上传的文档。viewer 角色只有 doc:read:public。"
    )


# ============================================================
# T6 —— BM25 关键词路（本轮修过的路径）
# ============================================================

def _pick_index_term(idx) -> str:
    """从索引**自身内容**里挑一个"确实存在"的检索词（语料无关）。

    ⭐ 为什么要这个函数（评审裁定: 断言必须**语料无关**）:
      原来这条用例硬编码关键词「报销」⇒ 红在**用例的假设**上, 不在产品上:
        · e2e **不 seed FAQ 语料**（真实种子语料是 `data/mock/faqs.json` 116 条）
        · 索引里只有各用例上传的**探针文档** ⇒ 「报销」df=0 ⇒ 命中必为空
      ⇒ 改成"从索引自己的内容里取词"⇒ 索引里是 FAQ 还是探针文档, 都成立。

    ⚠️ 必须用**产品自己的分词器**（唯一真相源）: 另写一套 ⇒ 取出来的词可能
      压根不在索引词表里 ⇒ 检索必然空 ⇒ **假红**。

    ⚠️ 优先挑「**自切词**」的候选（纯字母/数字串）:
      中文词被**单独**送进 jieba 时可能被重新切分（"处置记录" → "处置"+"记录"）
      ⇒ 查询词的切片与语料里的词**不再一致** ⇒ 切片的 df 可能接近 N
      ⇒ IDF ≤ 0 ⇒ **明明在语料里也检不出**（BM25 的性质, 不是缺陷）。
      纯字母/数字串在 jieba 里不会被拆开 ⇒ 查询词与语料词逐字一致 ⇒ df 不漂。

    ⚠️ 其次挑 **df 最小**的词: 罕见词 ⇒ IDF 最大 ⇒ 分数最正。
    """
    from app.knowledge.retrieval.bm25 import _tokenize

    df: dict[str, int] = {}
    for text in getattr(idx, "texts", []) or []:
        for tok in set(_tokenize(text or "")):
            df[tok] = df.get(tok, 0) + 1
    if not df:
        return ""
    latin = [
        (tok, count)
        for tok, count in df.items()
        if tok.isascii() and tok.isalnum() and len(tok) >= 4
    ]
    pool = latin or list(df.items())
    # 罕见优先（df 最小）; 同 df 时按词序取一个 ⇒ 结果确定（可复现）
    return sorted(pool, key=lambda kv: (kv[1], kv[0]))[0][0]


def test_bm25_keyword_path_is_reachable_after_ingest(admin_client, e2e_server):
    """⭐ BM25 关键词路必须能命中, 且**索引非空**。

    为什么单列一条: 向量路和 BM25 路是**两套独立机制**, 前者走 PG 的 chunks 表,
    后者走本地索引文件(BM25_INDEX_PATH)。它们会**各自静默失效** ——
    而症状都是"搜不到", 很容易被当成同一个问题。

    2026-10-10 修过两处正好打在这条路上:
      · delete 后没 flush → 删掉的块还能被 BM25 读到(已由删除用例守住)
        —— ⚠️ 这是 **Milvus 时代**的症状(insert 是异步的, 必须 flush 才可见);
        PG 里事务提交即见, 但"删了却还能读到"这一族**故障形态**没变, 仍要守
      · 重建时读回 0 条会用空索引**覆盖**已有索引 → 关键词路彻底失效且
        不报错(由 test_ingest_bm25_rebuild_guard 守住)

    所以这里守"正常路径下它是通的" —— 前两条守"异常路径下它不该被破坏"。

    ⭐⭐ B0-4（评审裁定: 断言必须**语料无关**, 且**不许**把它从 `-k` 里去掉）:
      这条用例原来有两个**互相矛盾**的毛病:
        ① 硬编码关键词「报销」—— e2e 不 seed FAQ 语料, 索引里只有探针文档
           ⇒ 「报销」df=0 ⇒ 命中必为空 ⇒ 红的是**用例的假设**;
        ② 它**依赖别的用例先跑过**（摄取在 T2 里）⇒ 单独跑（快子集）时
           索引文件压根不存在 ⇒ `FileNotFoundError: .../bm25_index.pkl`。
      ⇒ 修法三件套:
        ① 本用例**自带**一次摄取 ⇒ 自包含, 单独跑也成立;
        ② 检索词**从索引自身内容里取**（语料无关）;
        ③ 额外断言**自己那份探针**的罕见串能被召回 ⇒ 证明
           "摄取 → 重建索引 → 能检索"这条路真的走了。
      ⚠️ 探针文档必须**够长**（≥3 块）: BM25 在**单文档语料**里任何词都
        检不出（IDF≈0 ⇒ 分数被过滤）⇒ 那是 BM25 的性质, 不是产品缺陷。
    """
    import uuid as _uuid

    from app.knowledge.retrieval.bm25 import BM25Index

    # ⭐⭐ 读**被测进程写的那份**索引, 不是测试进程自己 settings 里的路径。
    #
    #   E2E 是两个进程: uvicorn 子进程(env 由 conftest 注入) 与 pytest 本体
    #   (env 来自 .env / 调用方环境变量)。两者对"索引在哪"的认知可以不同:
    #     · 测试进程读自己的 settings.BM25_INDEX_PATH → 可能是**生产索引**
    #       (断言照样过, 但验的根本不是被测进程写的那份 = 假绿, 且碰生产数据)
    #     · 两条路径不一致时直接 FileNotFoundError 红(2026-10-22 实测)
    #   权威路径由 e2e_server fixture 产出, 与子进程 env **同源**, 所以不会错位。
    index_path = e2e_server.bm25_index_path

    # ---------- ① 自带一次摄取（自包含 ⇒ 快子集也能单独跑） ----------
    run_id = _uuid.uuid4().hex[:8]
    # ⚠️ 文档要**够长**（CHUNK_SIZE=500 字 ⇒ 这段能切出 ≥4 块）:
    #   BM25 在**单文档语料**里任何词都检不出（IDF≈0 ⇒ 分数被过滤）⇒
    #   那是 BM25 的性质, 不是产品缺陷 ⇒ 语料必须有多块。
    filler = "\n".join(
        f"第 {i} 条处置记录: 值班人轮换, 现场核对, 逐项签字确认。" for i in range(1, 61)
    )
    content = (
        f"# 关键词探针 {run_id}\n\n"
        f"故障代号 ZQ{run_id}-4417, 值班电话分机 {run_id}。\n\n"
        f"{filler}\n"
    )
    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (f"bm25-{run_id}.md", content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["doc_id"]

    item = _wait_for_ingest(admin_client, doc_id)
    assert item.get("status") != "error", f"摄取失败: {item.get('error_msg') or item}"

    # ---------- ② 索引必须存在且非空（保留原断言） ----------
    # 空索引表现为"正常未命中", 极易被误读成"没数据"
    idx = BM25Index.load(index_path)
    assert idx.ids, (
        f"BM25 索引为空({index_path}) —— 关键词路已完全失效, "
        f"错误码/工单号这类查询将永远无结果。请运行 ./start.sh seed 重建。"
    )

    # ---------- ③ 语料无关的检索词（从索引自身内容里取） ----------
    # ⚠️ 必须用**磁盘上的真实索引**验证, 不能自己 build 一个单文档索引。
    #   实测踩过: `BM25Index().build([{一条}])` 后搜同一个罕见词恒 0 命中 ——
    #   单文档时 IDF 让所有词权重相同、无法区分, 这是 rank_bm25 的固有行为,
    #   **不是缺陷**。我据此一度判"关键词路坏了", 差点去改正常工作的代码。
    needle = _pick_index_term(idx)
    assert needle, f"索引({len(idx.ids)} 条)里挑不出任何词 —— 索引内容异常"
    hits = idx.search(needle, top_k=5)
    assert hits, (
        f"真实索引({len(idx.ids)} 条)用索引自身内容里的词 {needle!r} 检索不到 —— "
        f"关键词路坏了(不是索引空, 是检索本身失效)"
    )
    assert all("text" in h for h in hits), "BM25 结果形状变了"

    # ---------- ④ 自己那份探针的罕见串必须能被召回 ----------
    # 这一条证明"摄取 → 重建索引"这条路真的走了（③④只证明检索本身是通的）。
    probe = f"ZQ{run_id}-4417"
    assert idx.search(probe, top_k=5), (
        f"刚摄取的探针关键词 {probe} 在重建后的索引里检索不到 —— "
        f"重建可能没跑, 或写了但读回的不是同一份"
    )


# ============================================================
# T7 —— 摄取失败不得污染已有索引（防线 1 的真实链路验证）
# ============================================================

def test_failed_ingest_does_not_overwrite_existing_bm25(admin_client, e2e_server):
    """⭐ 摄取重建 BM25 时若读回 0 条, 必须**中止并保留原索引**。

    ⚠️ 这条与 `tests/test_ingest_bm25_rebuild_guard.py`(进程内) 的分工:
      · 那是**单元**层: mock 掉向量存储, 验 `_rebuild_bm25` 的分支
      · 这是**真实链路**: 真上传一份文档 → 摄取会重建索引 → 再确认
        重建后的索引仍然非空, 且仍能检索到文档

    两层都必要: 单元层能定位到具体分支, 真实链路能发现"重建其实根本没被
    调用"或"调用了但参数不对"这类集成层问题。
    """
    import uuid as _uuid

    from app.knowledge.retrieval.bm25 import BM25Index

    # ⭐ 权威路径来自 e2e_server(与子进程 env 同源), 不用自己进程的 settings。
    #   理由见 T6 的注释: 两个进程两个环境, 读错文件 = 假绿或误碰生产数据。
    index_path = e2e_server.bm25_index_path

    before = BM25Index.load(index_path)
    before_count = len(before.ids)
    assert before_count > 0, "前置条件不满足: 起始索引就是空的"

    # 上传一份真实文档, 摄取过程会触发 _rebuild_bm25
    run_id = _uuid.uuid4().hex[:8]
    content = (
        f"# 摄取探针 {run_id}\n\n"
        f"故障代号 ZQ{run_id}-9001, 值班电话分机 {run_id}。\n\n"
        "处理步骤: 一确认 二升级 三记录。\n"
    )
    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (f"bm25-{run_id}.md", content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["doc_id"]

    item = _wait_for_ingest(admin_client, doc_id)
    assert item.get("status") != "error", f"摄取失败: {item.get('error_msg')}"

    # 摄取完成后再查: 索引必须仍然非空, 且**包含新文档**(重建真的跑了)
    after = BM25Index.load(index_path)
    assert after.ids, (
        f"摄取后 BM25 索引变空 —— 防线 1(读回 0 条就中止)失效, "
        f"用空索引覆盖了 {before_count} 条的旧索引"
    )
    assert len(after.ids) >= before_count, (
        f"摄取后索引条数反而减少: {before_count} → {len(after.ids)}"
    )

    # 新文档的内容必须能被关键词检索到(证明重建真的写进去了)
    needle = f"ZQ{run_id}-9001"
    hits = after.search(needle, top_k=5)
    assert hits, (
        f"新上传文档的关键词 {needle} 在重建后的索引里检索不到 —— "
        f"重建可能没跑, 或写了但读回的不是同一份"
    )

# ============================================================
# T8 —— 知识图谱路（Neo4j 在环）
# ============================================================

def test_ingest_populates_graph_metadata(admin_client, e2e_server):
    """⭐ 摄取必须产出图谱抽取结果（entity/relation 计数）。

    ⚠️ 为什么守**计数**而不是"直接查 Neo4j 有没有节点":
      直接查图谱需要 driver + 一堆断言, 且失败时难区分是"没写进去"
      还是"权限/label 对不上"。而 documents 表里的 entity_count /
      relation_count 是摄取自己写的**结果摘要** —— 它为 0 就说明
      抽取链路没跑或跑了没产出, 这正是最该先发现的形态。

    抽取失败时 `_write_to_graph` 抛错会被捕获 → status=partial,
    向量仍然写入(合法降级)。所以本用例只在 status=ok 时要求计数 > 0,
    partial 时只要求"计数字段存在"—— 否则会把**合法的降级**判成缺陷。
    """
    import uuid as _uuid

    # 内容写成"带明确主谓宾"的形态, 提高 LLM 抽出实体/关系的概率
    run_id = _uuid.uuid4().hex[:8]
    content = (
        f"# 图谱探针 {run_id}\n\n"
        f"运维平台 ZK{run_id} 由 运维中心 负责维护。\n\n"
        f"运维中心 位于 上海机房, 使用 监控服务器 MS{run_id} 采集指标。\n\n"
        f"监控服务器 MS{run_id} 向 Prometheus 上报数据。\n"
    )
    resp = admin_client.post(
        "/api/documents/upload",
        files={"file": (f"graph-{run_id}.md", content.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["doc_id"]

    item = _wait_for_ingest(admin_client, doc_id)

    assert item.get("status") != "error", f"摄取失败: {item.get('error_msg')}"
    assert item.get("chunk_count", 0) > 0, f"未产出分块: {item}"

    # 计数字段必须存在(即使为 0)—— 字段缺失说明 schema 没迁移到位
    assert "entity_count" in item, f"文档记录缺 entity_count 字段: {item}"
    assert "relation_count" in item, f"文档记录缺 relation_count 字段: {item}"

    if item.get("status") == "ok":
        # 完整成功时, 抽取应有产出(否则 status 本该是 partial)
        assert item["entity_count"] > 0 or item["relation_count"] > 0, (
            f"status=ok 但图谱抽取零产出(entity={item['entity_count']}, "
            f"relation={item['relation_count']}) —— 状态判定与实际不符"
        )
