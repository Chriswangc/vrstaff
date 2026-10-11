"""
================================================================
test_e2e_fullstack.py — 全真链路端到端（Milvus + Neo4j 在环）
================================================================

级别: E2E (marker=e2e + fullstack: **需要 Docker 里的 Milvus/Neo4j**)
对应 SPEC: docs/e2e-testing.md §7 第 4 项「Milvus/Neo4j 在环全真链路」

⭐ 为什么这条链路单独一档, 而不是并进 tests_e2e:
   tests_e2e 那一套的全部前提是**没有外部依赖** —— conftest 关掉 WeKnora、
   跳过模型预热, /api/health 报 degraded 而非 5xx, 于是它能在 CI 上稳定跑。
   而本文件要验的恰恰是"依赖**在**的时候链路通不通":
     上传 → 摄取 → 分块 → 向量化(真 bge-m3) → Milvus → 混合检索 →
     对话 SSE 下发 sources → 引用溯源非空
   这些在 tests_e2e 里全都表现为"降级但 200", 一个断言都抓不到。

⚠️ 隔离纪律与 tests_e2e 相同, 但有一条**故意不同**:
   SQLite/上传/BM25 仍然指向临时目录(**绝不碰生产数据**),
   而 Milvus / Neo4j **连的是开发那套容器** —— 所以:
     · 只**读**检索侧(Milvus collection 会被真写入, 用 run_id 前缀隔离)
     · 绝不删 collection / 绝不写 Neo4j
     · 文档用带随机 run_id 的**罕见关键词**, 断言只认自己那条
   这样既能验真链路, 又不会踩到别人正在用的数据。

运行方式:
    docker compose -f docker/docker-compose.yml up -d milvus neo4j
    cd backend && pytest tests_e2e/test_e2e_fullstack.py -v
    # 或者按成本分档(见 Makefile): test-e2e-full / test-e2e-full-slow

    无 Docker 时: 整个文件 skip(见 conftest 的 marker 处理), 不算失败。

⚠️ 内存前置(require_ingest_capacity): 真实摄取要把 bge-m3(fp32 ~2.2GB)
   装进内存, 可用内存不足 3GB 时那一组用例会**直接 skip 并说清缺多少**。
   这是刻意设计: 内存不足时摄取不是"慢"而是**推进不了**, 表现为
   status=processing / progress=20 / error_msg 为空 —— 那种红的报错长得
   像产品缺陷(摄取卡死), 实测会把人引去查 ingest 逻辑。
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

def _milvus_reachable() -> bool:
    try:
        import socket

        with socket.create_connection((os.getenv("MILVUS_HOST", "localhost"), 19530), timeout=3):
            return True
    except OSError:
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
def require_fullstack():
    """依赖不在环就整档 skip —— 而不是让用例红。

    ⚠️ skip 要说清"缺什么": 否则 CI 上看到一堆 skip 会以为"这些用例
    没人写", 实际是没起容器。让人一眼知道该怎么让它跑起来。
    """
    missing = []
    if not _milvus_reachable():
        missing.append("Milvus(:19530)")
    if not _neo4j_reachable():
        missing.append(f"Neo4j(:{_neo4j_port()})")
    if missing:
        pytest.skip(
            f"全真链路需要 Docker 依赖, 缺: {', '.join(missing)}。"
            f"启动: docker compose -f docker/docker-compose.yml up -d milvus neo4j"
        )


# ============================================================
# 容量前置: 真实摄取要把 bge-m3 装进内存
# ============================================================

#: bge-m3 权重 fp32 约 2.2GB, 加上 torch 运行时与分块缓冲, 一次真实摄取
#: 实测需要 ~3GB **可用**内存。低于此数时 E2E 子进程不是在"慢",
#: 而是**根本推进不了**。
#:
#: ⚠️ 症状极具误导性(2026-10-11 实测): 状态是 status=processing /
#:   progress=20 / error_msg 为空, 也就是"向量化 0/1 块" —— 看起来像
#:   产品缺陷(摄取卡死), 真因是内存不够、在换页里颠簸。
#:   不设这道门的话每条用例会红满 15 分钟, 而报错长得像 bug,
#:   会把人引去查 ingest 逻辑。测不出结果的测试比没有测试更费时间。
#:
#: 可用环境变量 VRSTAFF_E2E_MIN_FREE_RAM_MB 覆盖(内存充足的机器可以调低)。
_REQUIRED_FREE_RAM_MB = int(os.getenv("VRSTAFF_E2E_MIN_FREE_RAM_MB", "3072"))


def _free_ram_mb() -> int | None:
    """当前可用物理内存(MB); 取不到返回 None → 不据此 skip。

    只用标准库: psutil 在部分 Windows 环境下不可用, 而"探测内存失败"
    绝不能被当成"内存不足" —— 那会把整档用例在正常机器上误跳过。
    """
    try:
        if os.name == "nt":
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = _MemStatus()
            st.dwLength = ctypes.sizeof(_MemStatus)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return None
            return int(st.ullAvailPhys / (1024 * 1024))
        return int(
            os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        )
    except Exception:  # noqa: BLE001
        return None


@pytest.fixture(scope="module")
def require_ingest_capacity():
    """真实摄取的内存前置 —— 不够就**说清缺多少**, 而不是红 15 分钟。"""
    free = _free_ram_mb()
    if free is None or free >= _REQUIRED_FREE_RAM_MB:
        return
    pytest.skip(
        f"可用内存 {free} MB < 摄取所需 {_REQUIRED_FREE_RAM_MB} MB"
        f"(bge-m3 权重 ~2.2GB)。内存不足时摄取会卡在'向量化 0/1 块'且不报错, "
        f"不是产品缺陷。请先释放内存重跑 —— 常年的元凶是同时挂着的开发后端"
        f"(加载完模型常驻 ~6.7GB), 可用 ./start.sh stop 后端 关掉它。"
    )


# ============================================================
# 摄取轮询: 全档共用一份
# ============================================================

#: 摄取终态取值来自 ingest.py。partial = 图谱抽取失败但向量已写入,
#: 是**合法降级**, 所以只把 error 当失败。
_INGEST_TERMINAL = {"ok", "partial", "error"}

#: 轮询上限。这是"放弃并报清楚"的兜底, **不是**预期耗时 ——
#: 内存充足时一次摄取只要几分钟。⚠️ 别把它调小去"优化"测试时长,
#: 那是把环境限制当成产品性能问题, 会掩盖真实的摄取耗时。
_INGEST_TIMEOUT_S = 900.0


def _wait_for_ingest(client, doc_id: str, *, timeout: float = _INGEST_TIMEOUT_S) -> dict:
    """轮询摄取到终态并返回文档记录; 超时则 fail。

    ⚠️ 失败信息必须带 progress: 只说"未到终态"时, `status=processing /
    progress=20` 与 `progress=90` 是完全不同的两种病(前者卡在向量化,
    后者卡在图谱抽取/BM25 重建), 而"未到终态"这句话把两者抹平了。
    """
    deadline = time.monotonic() + timeout
    item: dict = {}
    while time.monotonic() < deadline:
        item = client.get(f"/api/documents/{doc_id}").json()
        if item.get("status") in _INGEST_TERMINAL:
            return item
        time.sleep(3.0)

    pytest.fail(
        f"摄取 {doc_id} {timeout:.0f}s 未到终态 —— "
        f"status={item.get('status')!r} progress={item.get('progress')!r} "
        f"chunk_count={item.get('chunk_count')!r} "
        f"err={item.get('error_msg')!r}"
    )
    raise AssertionError("unreachable")  # pragma: no cover


# ============================================================
# 用例
# ============================================================

#: 这份文档的内容用罕见词, 保证断言只可能命中自己刚上传的那条,
#: 不受 Milvus 里已有数据干扰(run_id 每次不同)。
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

    这条同时是"我确实连上了真 Milvus"的证据: tests_e2e 里它恒为 degraded,
    两者对照就知道在环档位真的生效了。
    """
    body = admin_client.get("/api/health").json()
    assert body["milvus"] == "connected", f"Milvus 未在环: {body}"
    assert body["neo4j"] == "connected", f"Neo4j 未在环: {body}"
    assert body["status"] == "healthy", body


def test_upload_ingests_and_becomes_retrievable(
    admin_client, e2e_server, require_ingest_capacity
):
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
    #   这一步同时穿过: 向量嵌入 → Milvus → 混合检索 → RRF → rerank → sources。
    #
    #   ⚠️⚠️ 提问必须**明确指向知识库**, 否则会被判成闲聊而短路:
    #     2026-10-10 实测: "故障代号 ZQ-xxx 应该怎么处理?" 被路由到
    #     general_conversation(闲聊节点), 整条链是
    #     [intent_recognition, general_conversation, safety_compliance,
    #      answer_fusion] —— **压根没有检索节点**, 于是永远没有 sources。
    #     而那种失败看起来像"检索链路没跑通", 会把人引向错误的方向
    #     (去查 Milvus / 向量库), 真因只是问题没问对。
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
    #   (检索真的空 / 没派到检索节点 / 权限过滤掉 / 摄取没写进 Milvus),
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
        f"可能没写进 Milvus, 或检索没召回。"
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


def test_document_delete_actually_removes_its_chunks(
    admin_client, e2e_server, require_ingest_capacity
):
    """⭐ 删除必须**真的删掉**向量块, 而不是只删 SQLite 记录。

    2026-10-10 修掉的两个缺陷都会让这条红:
      · `delete_by_where` 的 where 条件恒 0 行(metadata 存 JSON 串) → 孤儿块
      · delete 之后没 flush → 删除不推进可见性
    症状都是"文档明明删了却还能搜到, 且没有任何报错"
    (ingest.py 的注释其实早就预警过这句)。

    断言方式**不看 row_count**: 实测删除后 row_count 不降(Milvus 统计滞后),
    但目标数据立刻查不到 —— 用错指标会去"修"一个不存在的问题。
    这里直接查 Milvus: 该 doc_id 的 chunk 还剩几行。
    """
    import uuid as _uuid

    from pymilvus import MilvusClient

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

    # 直接查 Milvus: 删除前该 doc 有几行
    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")
    expr = f'doc_id == "{doc_id}"'

    def chunks_left() -> int:
        try:
            return len(client.query("documents", filter=expr, output_fields=["id"], limit=50))
        except Exception:  # noqa: BLE001
            return -1

    before = chunks_left()
    assert before > 0, (
        f"摄取完成后 Milvus 里查不到 {doc_id} 的任何 chunk —— "
        f"说明写入侧的动态列没生效(上传时也该红)"
    )

    # 走真实删除 API
    resp = admin_client.delete(f"/api/documents/{doc_id}")
    assert resp.status_code == 200, f"删除失败: {resp.status_code} {resp.text}"

    after = chunks_left()
    assert after == 0, (
        f"删除后 Milvus 里还剩 {after} 个 chunk —— 孤儿块(文档删了却仍能搜到)。"
        f"删除前 {before} 行。doc_id={doc_id}"
    )

    # SQLite 侧也不该再有这条记录
    assert admin_client.get(f"/api/documents/{doc_id}").status_code == 404, (
        "删除后仍能查到文档记录(SQLite 侧没删干净)"
    )


def test_confidential_doc_not_retrievable_by_viewer(
    admin_client, make_user, e2e_server, require_ingest_capacity
):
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
    #   不直接改 SQLite。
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
        f"过滤条件本身失效(白名单推给了 Milvus 但没匹配上)"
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

def test_bm25_keyword_path_is_reachable_after_ingest(admin_client, e2e_server):
    """⭐ BM25 关键词路必须能命中, 且**索引非空**。

    为什么单列一条: 向量路和 BM25 路是**两套独立机制**, 前者走 Milvus,
    后者走本地索引文件(BM25_INDEX_PATH)。它们会**各自静默失效** ——
    而症状都是"搜不到", 很容易被当成同一个问题。

    2026-10-10 修过两处正好打在这条路上:
      · delete 后没 flush → 删掉的块还能被 BM25 读到(已由删除用例守住)
      · 重建时读回 0 条会用空索引**覆盖**已有索引 → 关键词路彻底失效且
        不报错(由 test_ingest_bm25_rebuild_guard 守住)

    所以这里守"正常路径下它是通的" —— 前两条守"异常路径下它不该被破坏"。
    """
    from app.config import settings
    from app.retrieval.bm25 import BM25Index

    # 索引必须存在且非空: 空索引表现为"正常未命中", 极易被误读成"没数据"
    idx = BM25Index.load(settings.BM25_INDEX_PATH)
    assert idx.ids, (
        f"BM25 索引为空({settings.BM25_INDEX_PATH}) —— 关键词路已完全失效, "
        f"错误码/工单号这类查询将永远无结果。请运行 ./start.sh seed 重建。"
    )

    # ⚠️ 必须用**磁盘上的真实索引**验证, 不能自己 build 一个单文档索引。
    #   实测踩过: `BM25Index().build([{一条}])` 后搜同一个罕见词恒 0 命中 ——
    #   单文档时 IDF 让所有词权重相同、无法区分, 这是 rank_bm25 的固有行为,
    #   **不是缺陷**。我据此一度判"关键词路坏了", 差点去改正常工作的代码。
    #   换回真实索引(116 条)立刻命中。
    #
    # 这里因此只断言"索引非空 + 真实关键词能命中":
    hits = idx.search("报销", top_k=5)
    assert hits, (
        f"真实索引({len(idx.ids)} 条)用常见关键词'报销'检索不到 —— "
        f"关键词路坏了(不是索引空, 是检索本身失效)"
    )
    assert all("text" in h for h in hits), "BM25 结果形状变了"


# ============================================================
# T7 —— 摄取失败不得污染已有索引（防线 1 的真实链路验证）
# ============================================================

def test_failed_ingest_does_not_overwrite_existing_bm25(
    admin_client, e2e_server, require_ingest_capacity
):
    """⭐ 摄取重建 BM25 时若读回 0 条, 必须**中止并保留原索引**。

    ⚠️ 这条与 `tests/test_ingest_bm25_rebuild_guard.py`(进程内) 的分工:
      · 那是**单元**层: mock 掉 Milvus, 验 `_rebuild_bm25` 的分支
      · 这是**真实链路**: 真上传一份文档 → 摄取会重建索引 → 再确认
        重建后的索引仍然非空, 且仍能检索到文档

    两层都必要: 单元层能定位到具体分支, 真实链路能发现"重建其实根本没被
    调用"或"调用了但参数不对"这类集成层问题。
    """
    import uuid as _uuid

    from app.config import settings
    from app.retrieval.bm25 import BM25Index

    before = BM25Index.load(settings.BM25_INDEX_PATH)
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
    after = BM25Index.load(settings.BM25_INDEX_PATH)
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

def test_ingest_populates_graph_metadata(
    admin_client, e2e_server, require_ingest_capacity
):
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
