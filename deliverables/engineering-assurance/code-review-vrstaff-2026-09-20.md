# VRstaff 全栈工程审查报告

**日期**：2026-09-20
**工作流**：工作流 1（全面代码审查） + 工作流 5（技术债评估）
**参与成员**：Cody（code-reviewer） · Archi（architect） · Rex（sre-engineer） · Tessa（testing-expert）
**审查对象**：`C:\codePlace\VRstaff`（FastAPI + LangGraph + Neo4j + Milvus + 本地 bge-m3 + React/AntD）

---

## 📌 TL;DR（执行摘要）

VRstaff 在**业务架构**与**权限链路**设计上已达到企业 demo 标准：4 层分层清晰、权限"where 下推 + 二次兜底"链路闭合、9 个 Agent 经 LangGraph 编排、降级策略（Neo4j/Milvus/WeKnora 任一失败优雅回退）设计良好。但**当前不可上生产**——发现 **11 项 P0 严重问题**：包括 7 个安全漏洞（API Key 泄露、Cypher 标签注入、JWT 默认密钥、SSRF、图谱权限绕过、路径遍历、feedback 无 auth）、SSE 流式"假打字机"实现（首 token 6–12s）、`asyncio.run` 在事件循环里调导致扩展源静默失效、零可观测性栈（无结构化日志、无 metrics、无 trace）、零 CI 配置、L3 RAGAS 是字符串分句伪实现、后端测试 ~40% / 前端 <10%。

- **整体评级**：🔴 **不通过**（阻塞项 11 条；安全 / 性能 / 可观测性三轴均有 P0）
- **严重度分布**：🔴 严重 **15 项** / 🟠 高 **18 项** / 🟡 中 **15 项** / 🟢 低 **6 项**
- **必须 P0 三日内修复**：API Key 吊销、Cypher 注入、图谱权限绕过、JWT 强制 env、SSE 真流式、asyncio.run bug、Milvus metadata 写入、CI 接入、L3 RAGAS 真实现、结构化日志、Neo4j 容器 healthcheck + 资源限制
- **预估总投入**：3 周（10 人日 P0 + 8 人日 P1 + 6 人日 P2）

---

## 🎯 核心结论卡片

| 项目 | 内容 |
|------|------|
| 整体评级 | 🔴 不通过（11 项 P0 阻塞） |
| 阻塞项数量 | 11（P0 安全 / 性能 / 架构） |
| 关键行动项 | 11 条 P0 + 9 条 P1 + 8 条 P2 |
| 安全风险 | 7 个严重漏洞（密钥泄露 + 注入 + 权限绕过） |
| 性能瓶颈 | SSE 假流式（6–12s TTFT）+ 五路检索串行 + BM25 全量重建 |
| 可观测性 | 零结构化日志 / 零 metrics / 零 trace / 零告警 |
| 测试覆盖 | 后端 ~40% · 前端 <10% · 零 CI 配置 |
| 文档与代码一致性 | dev 分支已从 ChromaDB 切到 Milvus，但 AGENTS.md 未更新；存在 10 项缺失 ADR |
| 建议下一步 | 立即修复 11 项 P0 → 1 周后进入 P1 优化 → 2 周后补齐测试 + CI |

---

## 🔍 一、C代码与安全审查（Cody）

### 1.1 严重度分布
🔴严重 **7** | 🟠高 **6** | 🟡中 **7** | 🟢低 **4**

### 1.2 🔴 P0 严重安全漏洞（必须立即修复）

| # | 类别 | 文件:行 | 问题 | 修复方案 | 影响 |
|---|------|---------|------|---------|------|
| C-01 | 密钥泄露 | `config.py:72` + `.env:41` + `.env.example:43` | **WeKnora API Key 硬编码**：`sk-WNAfIk...(已脱敏; 该字面量已不在仓库中, 指纹 7a5ddc5f387039c1)` 已写入源码 + `.env` + `.env.example` | **立即吊销**；删除源码默认值，仅 `.env` 读取并 `.gitignore`；CI 加 `git-secrets` 扫描 | 外部 KB 数据泄露/滥用计费 |
| C-02 | Cypher 注入 | `kg/queries.py:72,103-107,116,149-151,261,276` | **Cypher 标签 f-string 拼接未参数化**：`f"(a:{label} {{name: $name}})"` —— `name` 已参数化但 label 直接拼字符串 | label 走白名单（`ALL_NODE_LABELS`）或 `labels(n) IN $labels` 参数化 | 攻击者构造恶意 label 可执行任意 Cypher（`"} DETACH DELETE n //`） |
| C-03 | 密钥/认证 | `auth/jwt_handler.py:24` | **JWT SECRET_KEY 回退硬编码**：`os.getenv("JWT_SECRET_KEY", "dev-secret-key-change-in-production")` | 启动时强制校验 `if not env: raise RuntimeError`；最小长度 ≥32 字节 | 攻击者用公开值伪造任意 admin token |
| C-04 | SSRF | `retrieval/custom_api_client.py:32-65` + `retrieval/mcp_client.py:61-91` | **SSRF 漏洞**：admin 可让后端请求任意 URL（127.* / 169.254.169.254 / 10.* / 192.168.*）；`{query}` 注入 body 未转义 | URL 协议仅 http/https + 域名/IP 黑名单；`{query}` 用 `json.dumps` 转义 | 内网扫描 + 云元数据泄露 |
| C-05 | 权限绕过 | `api/graph.py:80-83` ↔ `kg/queries.py:254-260` | **图谱权限完全绕过**：无权用户的 `permitted=[]` 转为 `None`，下游 `if is not None: 跳过过滤` | 传 `list(permitted)`（空 list）而非 None；下游已有"空 list→空图"逻辑 | 无权用户看到全部 Document 节点及元数据 |
| C-06 | 路径遍历 | `utils/code_search.py:252-256` | **LLM 可读任意文件**：`read_file_lines` 中 `file_path = "../etc/passwd"` 突破 `repo_path` | `resolved = (Path(repo_path)/file_path).resolve()`，校验 `is_relative_to(repo_path)` | 读系统敏感文件（密码、配置） |
| C-07 | 认证缺失 | `api/feedback.py:30-32` | **feedback 接口无 auth**：匿名用户可灌水 + 日志注入（`comment` 含 `\n[ERROR] 假装系统日志`） | 加 `Depends(get_current_user)` + `comment` 长度 ≤500 | 灌水 + 日志伪造 |

### 1.3 🟠 高（错误处理/权限/性能）

| # | 类别 | 文件:行 | 问题 | 修复 |
|---|------|---------|------|------|
| C-08 | OOM | `api/documents.py:68` | 一次性 `file.file.read()` 全文件入内存 | 流式校验（8KB 分块 + size 累计） |
| C-09 | 设计缺陷 | `retrieval/chroma_store.py:117-122` | **Milvus wrapper 不存 metadata**：`add_documents` 注释承认不持久化 metadata，权限 `where` 过滤形同虚设 | Milvus schema 加 metadata 字段或开动态字段 |
| C-10 | 认证 | `api/admin.py` | 默认 admin `must_change_password=0` + stdout 打印密码 | 强制 `must_change_password=1` |
| C-11 | 密码策略 | `auth/password.py:39` | 仅 6 位最小 + 无复杂度；bcrypt rounds=12 | ≥8 位 + 复杂度；rounds=14 |
| C-12 | 文件上传 | `api/documents.py:63` | 文件名未 `secure_filename`：`filename = file.filename` | `os.path.basename()` + 长度 ≤255 |
| C-13 | 依赖漏洞 | `requirements.txt` | 全范围 `>=a,<b` 无精确版本 | 锁定 `==X.Y.Z` + CI 跑 `pip-audit` |

### 1.4 依赖审计摘要
- Python：`requirements.txt` 范围过宽（`pymilvus>=2.4.0,<2.5`、`fastapi>=0.110,<0.116` 等），建议锁定版本 + `pip-audit`
- Node：`package.json` 使用 `^` 前缀，建议 CI 校验 `package-lock.json`
- Docker：`docker-compose.yml` 密码占位符（`[REDACTED]`）OK，但需 `.env` 注入

---

## 🏗 二、架构与性能审查（Archi）

### 2.1 架构总览
- 四层架构边界总体清晰；约定文档（AGENTS.md / SPEC）扎实
- **架构债 3 项**：
  1. **dev 分支偷偷换底座**：AGENTS.md 仍说 ChromaDB + Infinity HTTP，实际是 Milvus + 本地 bge-m3（`chroma_store.py:7-13`、`embedding_client.py:7-9`）
  2. **SSE 假流式**：`utils/llm.py:46-63` `get_llm_streaming()` 定义后**零调用**，`api/chat.py:249-257` 把 LLM 完整返回切 12 字符 + `asyncio.sleep(0.01)` 假装打字机
  3. **graph_rag.py:294 在 async 上下文调 `asyncio.run`** → 必抛 `RuntimeError` 被 except 吞，MCP/自定义 API 扩展源静默失效

### 2.2 ⚡ P0 性能瓶颈

| # | 严重度 | 路径 | 瓶颈点 | 耗时估算 | 优化方案 | 预期收益 |
|---|--------|------|--------|----------|----------|----------|
| A-01 | 🔴 | SSE 流式对话 | `api/chat.py:249-257` 假流式 | 端到端 4–8s | 改 `llm.astream()` + `astream_events(v2)` 逐 token | TTFT 4–8s → 0.3–0.8s |
| A-02 | 🔴 | 文档导入 LLM 抽取 | `extractor.py:131-138` 同步串行逐块调 LLM | 8–24s/文档 | `asyncio.gather` + 上限 3 并发；或换大模型一次性传 max_chunks | 降到 2–4s |
| A-03 | 🔴 | BM25 全量重建 | `ingest.py:198-214` 每次导入从头读全库重建 | N×work，第 N 份文档 ≈ 8–15s | 增量 add；或定时批重建 | O(N) → O(1) |
| A-04 | 🔴 | graph_rag asyncio.run bug | `retrieval/graph_rag.py:294` | 功能损坏 | 改 `await asyncio.gather` | 修复 MCP/自定义 API 完全无召回 |
| A-05 | 🟠 | 五路检索串行 | `graph_rag.py:166-296` 向量→BM25→WeKnora→Graph→扩展 严格串行 | 1.5–4s | 五路 `asyncio.gather` + 超时 3s 兜底 | 1.5–4s → 1–2s |
| A-06 | 🟠 | chat.py 全表权限扫描 | `api/chat.py:111-132` 每次请求 `list_documents()` | 5–20ms/请求 | Redis/in-process LRU 60s + 权限变更失效 | 线性放缩 |
| A-07 | 🟠 | 首页大盘多依赖串行 | `dashboard.py:215-309` SQLite+jieba+Neo4j+Chroma 串行 | 280–1280ms | 三路并发 + 30s 缓存 | 200–400ms |
| A-08 | 🟠 | 实体链接 N+1 | `entity_linker.py:135-167` 每实体串行做向量检索+Neo4j 落库 | N×200ms | 批量向量查询；多 entity 单次 Neo4j `IN [...]` | 600ms → 250ms |
| A-09 | 🟠 | Neo4j 全图查询 + G6 渲染 | `kg/queries.py:276-330` 单 Cypher limit=300 | 50ms–500ms + 1–2s 渲染 | 拆分 src/dst + 节点预计算 | TTFR 1–2s → 300–500ms |

### 2.3 并发能力评估

| 维度 | 现状 | 评级 |
|------|------|------|
| Uvicorn worker | 单进程 | 🟠 async OK，但 LLM 阻塞占满 event loop |
| Neo4j 连接池 | 单例 driver 内置池 | ✅ |
| Milvus 连接 | 单例 gRPC | ✅ |
| 本地嵌入并发 | `_get_embedder` 用 `Lock` 包裹 | 🟠 单线程推理；多 worker 各自加载 ~2GB 模型 |
| SQLite | 短连接 + 默认 `journal_mode=DELETE` | 🔴 高并发写必锁；建议 WAL |
| 后台任务 | ingest 用 `daemon=True` 线程 | 🟡 进程退出丢任务 |

**最划算的三件并发改造**：(1) SSE 改 `astream`；(2) graph_rag 改 async/并行；(3) SQLite 开 WAL → P99 从 5–8s 降到 1–2s。

### 2.4 数据建模与一致性
- **权限三处同步承诺违反**：AGENTS.md §8 约定 metadata 写入 ChromaDB chunk metadata，实际 `add_documents` 仅传 `doc_id/doc_name/chunk_index`（`ingest.py:243-246`），`author_id/team_id/is_public/security_level/read_deny_user` 缺位
- Milvus wrapper 甚至**不存 metadata**（`chroma_store.py:117-122`）
- SQLite 字段命名乱（`status` vs `doc_status`），3 种 key 取法埋雷
- Cypher 拼接：`kg/queries.py:103-128` 拼接 `rel_types` 列表，参数化缺失
- BM25 `get_all(limit=10000)` 静默截断，超 10000 块 BM25 项丢失无告警

### 2.5 API 设计问题
- 错误响应不一致（部分 `HTTPException`、部分 SSE 错误流）
- 缺分页/排序/过滤：`/api/conversations`、`/api/documents`、`/api/graph`（硬上限 limit=300）
- SSE 协议自定义（`thinking_start/step/role/thinking_end/token/done/error`）缺 Pydantic schema
- 健康检查 `/api/health` 串行验证 Neo4j/Chroma/LLM
- SSE `Authorization` 头无法携带 → 退化为 `?token=` query 暴露在 URL/网关日志

### 2.6 缓存策略评估
- Embedding cache：粗暴失效（>2048 即 `.clear()`），非 LRU
- LLM/Neo4j 查询/Dashboard 聚合：**完全无缓存**
- BM25 索引：进程内单例 + 文件 pickle ✅ 合理；但导入时全量重建是问题

### 2.7 ADR 缺失清单（10 项）
| ADR 主题 | 缺失原因 |
|----------|----------|
| ADR-001 向量库选择（Chroma → Milvus） | 无 rationale、无回滚路径 |
| ADR-002 嵌入服务部署模式（HTTP Infinity → 本地 bge） | 模型升级/迁移无路径 |
| ADR-003 SSE 流式协议 | 自定义格式，无规范文档 |
| ADR-004 多源检索融合算法（RRF k=60） | k=60 是经验值无评估 |
| ADR-005 权限链路"where 下推 + 二次兜底"模式 | 项目亮点但无书面设计选择 |
| ADR-006 安全层纯规则 vs LLM | 与第三方云审计对账缺书面依据 |
| ADR-007 SQLite 数据库边界 | 万级文档后写性能未规划 |
| ADR-008 异步 ingest 线程方案 | 进程退出丢任务无回退 |
| ADR-009 9 Agent 拆分原则 | 是否考虑过单 LLM + RAG 统一 |
| ADR-010 Embedding 缓存阈值 2048 | 魔法数无依据 |

### 2.8 Archi Top 5 优化建议
1. 🔴 修 SSE 假流式（`llm.astream` + `astream_events`）
2. 🔴 修 `asyncio.run` bug（`graph_rag.py:294` 改 `await asyncio.gather`）
3. 🟠 五路检索并行 + 增量 BM25
4. 🟠 SQLite 开 WAL + 业务级缓存
5. 🟠 文档权限 metadata 补齐闭合 §8 承诺

---

## 🛡 三、SRE 与可观测性审查（Rex）

### 3.1 端到端响应时延分解（首 token）

| 阶段 | 估计耗时 | 关键文件:行 |
|------|---------|-----------|
| FastAPI 接收 + 计算 `permitted_doc_ids` | 50–150ms | `api/chat.py:108-141` |
| 意图识别 LLM | 1.5–3s | `agents/intent.py:93-97` |
| 实体抽取 LLM | 1.5–3s | `agents/entity.py:71-75` |
| 实体链接 | 200–600ms | `entity_linker.py:57-87` |
| **四路并行检索**（实际串行） | **2–6s** | `graph_rag.py:120-302` |
| 重排（CPU FlagReranker） | 1.5–4s | `embedding_client.py:139-159` |
| 业务 Agent LLM 生成 | 2–4s | `agents/knowledge.py:70-79` |
| 安全合规 + 融合 | <50ms | `safety.py` `fusion.py` |
| SSE token 节流（12 字符/块 × 10ms） | 字数×10ms | `chat.py:249-257` |

**首 token 总时延 6–12 秒**（CPU 路径）

### 3.2 P0 可观测性缺失

| 维度 | 现状 | 评估 |
|------|------|------|
| 日志框架 | 全代码 `print(f"[Module]...")` ~60+ 处，**0 命中 `logging.getLogger`** | 🔴 |
| 结构化日志 | 0 命中 `json.dumps.*log` | 🔴 |
| 请求 trace_id | 无；SSE 事件无关联 ID | 🔴 |
| Prometheus 指标 | 无 `/metrics` | 🔴 |
| 链路追踪 OTel | 无 | 🔴 |
| 错误聚合 Sentry | 无 | 🔴 |
| 反馈持久化 | `feedback.py:41` 仅 print 不入库 | 🟡 |
| logrotate | `logs/backend.log` 无 rotate 配置 | 🟡 |

**关键证据**：`logs/backend.log:61-71` 历史故障只能 grep traceback（如 `ModuleNotFoundError: No module named 'jose'`），完全无上下文。

### 3.3 启动可靠性问题
1. `docker-compose.yml:25` Neo4j 缺 `restart` 策略
2. **backend 容器无 healthcheck**（Compose 仅 `depends_on: service_healthy`，无主动探针）
3. `docker-compose.yml` 整个文件**无 `mem_limit` / `cpus` / `deploy.resources`** → 任一容器可 OOM 拖垮宿主
4. Milvus bind mount 硬编码 `D:/vrstaff-data/`，**跨平台失败**

### 3.4 容错降级评估

| 故障场景 | 当前降级 | 评估 |
|---------|---------|------|
| Neo4j 不可达 | `_neo4j_stats()` 返回 `{node_count: 0}` | ✅ |
| Milvus 不可达 | `status: degraded`，路径 1 跳过 | ✅ |
| BM25 缺失 | 路径 2 跳过 | ✅ |
| WeKnora 不可达 | 返回 `[]` 不阻断 | ✅ |
| Reranker 不可用 | 保持 RRF 顺序 | ✅ |
| **DeepSeek 429/超时** | **🔴 无任何重试**（grep `retry` 0 命中） | 一次失败即 SSE 报错 |
| 文档导入失败 | 状态 `error`，**但不回滚已写 ChromaDB 分块** | 🟡 孤儿 chunk |
| SQLite 锁竞争 | **无 `PRAGMA busy_timeout`** | 🟡 高并发 SSE 写可能 5xx |
| LLM JSON 解析失败 | intent → `general`，entity → `[]` | ✅ |

### 3.5 监控告警缺失清单
- DeepSeek API 调用成功率/时延（P50/P95/P99） ❌
- Neo4j Bolt 连接池利用率 ❌
- Milvus search p95 时延 ❌
- SSE 流活跃连接数 ❌
- 首页大盘 7 模块加载时延 ❌
- 文档导入失败率 ❌
- BM25 索引大小 / chunk 数量 ❌
- 磁盘用量（vrstaff-data） ❌
- API key 失效告警（401/403） ❌

### 3.6 Docker 化评估
- 服务边界 ✅ · 健康检查 🟡（Neo4j✅ / Milvus✅ / backend❌ / frontend❌）· 资源限制 🔴 · restart 策略 🟡 · 跨平台 🔴 · 镜像源国内化 🟡 · Secrets 明文 🟡

### 3.7 Rex Top 5 改进建议
1. 结构化日志 + trace_id（`structlog` + X-Request-ID）—— 2-3 人日
2. DeepSeek LLM `tenacity` 重试 + `Semaphore` 并发限流 —— 0.5 人日
3. Prometheus 指标 + Alertmanager 告警 —— 3-5 人日
4. 容器 healthcheck + mem_limit + restart —— 0.5 人日
5. `backup.sh` + 恢复手册 —— 1 人日

---

## 🧪 四、测试与可维护性审查（Tessa）

### 4.1 测试覆盖现状

| 模块 | 覆盖度 | 测试类型 | 备注 |
|------|--------|---------|------|
| agents/ | ~40% | 单元+集成 | safety 较好；intent/entity/business/claim/general/fusion/knowledge **7 个核心 Agent 零覆盖** |
| retrieval/ | ~35% | 单元 (mock) | graph_rag 仅 RRF 融合；entity_linker/reranker 完全裸奔 |
| kg/ | ~30% | 单元 | driver 单例 + 1-2 helper；Cypher 查询大多未测 |
| ingestion/ | ~50% | 单元 (MagicMock) | parser/chunker 仅边缘 |
| api/ | ~55% | 集成 (TestClient + temp_db) | 亮点：chat SSE / feedback 单测到位 |
| permissions/ | ~70% | 单元 | 16 用例覆盖 4 级优先级 + 检索下推 + 二次校验 |
| auth/ | ~30% | 单元 | bcrypt + JWT 部分；缺密码策略/会话失效/并发 |
| utils/ | ~40% | 单元 | security 检测/脱敏覆盖完整；LLM 客户端几乎不测 |
| graph (router/state) | ~20% | 单元 | 路由条件分支基本不测 |
| evaluation/ | ~60% | 单元 | CI 门禁 11 用例；L1 完整 |
| frontend/ | **<10%** | 单元 | 仅 3 组件级；无 store/路由/页面级测试 |

**整体估算：后端核心路径 ~40%，前端 <10%。**

### 4.2 P0 严重问题

| # | 问题 | 位置 |
|---|------|------|
| T-01 | **L3 RAGAS 是字符串分句伪实现**，未真调 ragas 库 | `backend/app/evaluation/ragas_eval.py:36-50` 自承 |
| T-02 | **项目零 CI 配置**（无 `.github/workflows/`、`pytest.ini`、`pre-commit`、`tox.ini`） | 仓库根目录 |
| T-03 | 7 个核心 Agent 零覆盖 | `intent/entity/business/claim/general/fusion/knowledge` |
| T-04 | Neo4j 进程级单例强制测试手动重置（`queries._driver = None`） | `test_kg_queries.py:13` |
| T-05 | 缺失 Docker 集成测试套件 | `conftest.py:6` 提示真实业务应在 Docker 跑 |
| T-06 | 缺失性能/并发/注入测试 | 仓库全局 |

### 4.3 CI/CD 现状（全部 ❌）

| 项目 | 状态 |
|------|------|
| `.github/workflows/` | ❌ 不存在 |
| `.gitlab-ci.yml` | ❌ 不存在 |
| `pytest.ini` / `pyproject.toml` (测试段) | ❌ 不存在（项目无 pyproject.toml） |
| `tox.ini` / `.pre-commit-config.yaml` | ❌ 不存在 |
| Junit XML / Allure 持久化 | ❌ 无 |
| `npm test` 脚本 | ❌ `package.json` 无 `test` script |
| Lint / format（ruff/black/eslint） | ❌ 无配置 |

### 4.4 可测试性问题
1. `kg/queries.py` 进程级单例 → 测试间状态残留
2. LangGraph StateGraph 导入即触发 Neo4j/ChromaDB/LLM 初始化，必须 conftest stub
3. LLM 调用未走 DI，业务代码直接 `from app.utils.llm import get_llm`
4. `ingestion/ingest.py` 内部状态：`_rebuild_bm25` 必须精确 mock `get_all.side_effect` 顺序
5. RAGAS wrapper 简化版未真跑 ragas
6. Runner `run_full_evaluation` 强依赖 Neo4j + Milvus + DeepSeek 全健康，无降级路径

### 4.5 安全测试覆盖

| 安全维度 | 状态 |
|---------|------|
| 敏感信息脱敏（L1 规则 3） | ✅ 充分（`test_safety.py` 7 用例） |
| 合规声明 | ✅ 充分 |
| 4 级文档权限优先级 | ✅ 充分（`test_rbac.py` 7 用例） |
| 检索侧推过滤 | ✅ 覆盖 |
| Neo4j Cypher 鉴权下推 | ✅ 覆盖 |
| 二次兜底校验 | ✅ 覆盖 |
| Prompt injection | ⚠️ 仅评估集 5 条 adversarial，无单测 |
| **Cypher injection（Text2Cypher）** | **❌ 缺失**（与 C-02 同源） |
| JWT 伪造/过期/吊销 | ⚠️ 部分 |
| 会话/CSRF | ❌ 缺失 |

### 4.6 黄金 48 条评估集分析

| 场景 | 数量 | 备注 |
|------|------|------|
| knowledge | 10 | G010 prompt injection |
| business | 10 | G018 跨功能串联 |
| troubleshoot | 12 | G039 手机号 / G040 生产越权 |
| claim | 8 | G038/G039 敏感数据脱敏 |
| transfer | 3 | G042 抱怨+升级 |
| general | 5 | G048 身份混淆 |

**Runner 设计评价**：
- 4 层加权 0.3/0.3/0.2/0.2 + composite ≥ 0.85 通过 ✅
- CI 一票否决：合规声明 100% / 脱敏 100% / 意图 ≥95% ✅
- `--dry-run` 结构校验（场景分布 + 难度分布 + ID 唯一性）✅
- **L3 RAGAS 当前是伪实现**（`evaluate_faithfulness` 字符串分句+关键词，未真调 ragas 库）—— composite 评分失真

### 4.7 Tessa Top 5 改进建议
1. 搭建 CI 基线（`.github/workflows/ci.yml`）—— 1 天
2. 补齐 7 个核心 Agent 单测（每 Agent 3-5 个 happy-path + edge）—— 2-3 天
3. 修 L3 RAGAS 真实现（`from ragas.metrics import faithfulness, answer_relevancy, context_recall`）—— 半天
4. 前端补 store + 关键页面测试（`package.json` 加 `"test": "vitest run --coverage"`）—— 2-3 天
5. 抽取共享 fixture + 清理 5 个调试脚本 —— 半天

---

## 📊 五、整合视图：P0 严重问题去重合并

| ID | 类别 | 描述 | 来源 | 修复耗时 |
|----|------|------|------|----------|
| **P0-01** | 安全 | WeKnora API Key 硬编码泄露（C-01） | Cody | 0.5h |
| **P0-02** | 安全 | Cypher 标签注入（C-02） | Cody | 2h |
| **P0-03** | 安全 | JWT 默认密钥（C-03） | Cody | 1h |
| **P0-04** | 安全 | SSRF（C-04） | Cody | 4h |
| **P0-05** | 安全 | 图谱权限完全绕过（C-05） | Cody | 1h |
| **P0-06** | 安全 | LLM 路径遍历（C-06） | Cody | 2h |
| **P0-07** | 性能 | SSE 假流式（A-01） | Archi | 1.5 天 |
| **P0-08** | 性能 | graph_rag asyncio.run bug（A-04） | Archi | 0.5h |
| **P0-09** | 架构 | dev 分支 ChromaDB→Milvus 未更新文档（AGENTS.md / design/architecture.md 漂移） | Archi | 4h（写 ADR-001/002 + 更新文档） |
| **P0-10** | 可观测性 | 结构化日志 + trace_id（Rex Top1） | Rex | 2-3 天 |
| **P0-11** | 测试/CI | CI 基线接入 + L3 RAGAS 真实现（T-01/T-02） | Tessa | 1.5 天 |

---

## ✅ 行动清单（按优先级排序）

| # | 行动 | 负责角色 | 紧急度 | 预期完成 |
|---|------|---------|--------|---------|
| 1 | **吊销** `sk-WNAfIk...(已脱敏; 该字面量已不在仓库中, 指纹 7a5ddc5f387039c1)` 并从源码/`.env.example` 删除，仅 `.env` 读取 + `.gitignore` + CI `git-secrets` | 安全 | P0 | 当日 2h |
| 2 | 修复 6 项安全漏洞（C-02 / C-03 / C-04 / C-05 / C-06 / C-07） | 安全 | P0 | 3 天 |
| 3 | SSE 改真流式：`llm.astream` + `astream_events(v2)` 全链路（`api/chat.py:249-257` → 真实 token 流） | 后端 | P0 | 3 天 |
| 4 | 修 `retrieval/graph_rag.py:294` `asyncio.run` → `await asyncio.gather`；删除死代码 `get_llm_streaming` / `retrieval/text2cypher.py` | 后端 | P0 | 0.5 天 |
| 5 | Milvus schema 加 metadata 字段并写入权限元数据（闭合 AGENTS.md §8 承诺） | 后端 | P0 | 1 天 |
| 6 | 文档导入 LLM 抽取并发 + 增量 BM25 + SQLite WAL | 后端 | P1 | 1 周 |
| 7 | 五路检索 `asyncio.gather` 并发 + 3s 超时兜底 | 后端 | P1 | 3 天 |
| 8 | 引入 `structlog` + X-Request-ID 串联 chat/retrieval/llm 全链路 | SRE | P0 | 2-3 天 |
| 9 | DeepSeek LLM `tenacity` 重试 + `Semaphore` 并发限流（`utils/llm.py`） | SRE | P0 | 0.5 天 |
| 10 | 容器 healthcheck + mem_limit + restart 策略（`docker-compose.yml`） | SRE | P0 | 0.5 天 |
| 11 | 接入 `.github/workflows/ci.yml`（pytest + vitest + runner --dry-run + pip-audit） | DevOps | P0 | 1 天 |
| 12 | L3 RAGAS 真接入 `from ragas.metrics import faithfulness, answer_relevancy` | 测试 | P0 | 0.5 天 |
| 13 | 补 7 个核心 Agent 单测（intent/entity/business/claim/general/fusion/knowledge） | 测试 | P1 | 1 周 |
| 14 | 前端补 store + 关键页面测试 + `npm test` script | 前端 | P1 | 3 天 |
| 15 | 写 10 项 ADR（尤其 ADR-001/002/003/005）补齐架构决策文档 | 架构 | P1 | 3 天 |
| 16 | AGENTS.md + design/architecture.md 同步 dev 分支的 Milvus / 本地 bge-m3 切换 | 架构 | P0 | 4h |
| 17 | 修复密码策略、admin 强制改密、文件上传 OOM、流式文件名清洗、Milvus 凭据清理、Token URL 改 Header | 安全 | P1 | 2 天 |
| 18 | 写 `backup.sh`（neo4j-admin dump + tar 打包）+ 恢复手册 + 监控告警（DeepSeek/Neo4j/Milvus 时延 + SSE 错误率） | SRE | P2 | 1 周 |
| 19 | Docker 跨平台化（`./docker-data` 而非 `D:/vrstaff-data`） | SRE | P2 | 1 天 |
| 20 | API 分页/排序/过滤参数（`/api/conversations`、`/api/documents`、`/api/graph`） | 后端 | P2 | 3 天 |

---

## ⚠️ 待完善 / 已知局限

1. **本审查未覆盖**：`scripts/`、`design/` 全部、`specs/` 详细评估、CI 配置（如未来新增）、前端组件细节、AGENTS.md 之外的运维手册
2. **dev 分支与文档漂移**：AGENTS.md / design/architecture.md 与代码实际状态不一致（ChromaDB→Milvus、Infinity→本地 bge），本次审查以**代码现状**为准
3. **Milvus 真实部署形态**未验证（仅看 `chroma_store.py` 推断 wrapper）
4. **DeepSeek API 实际配额与限流阈值**未确认（基于业内经验估算）
5. **9 个 Agent 中 diagnostic_agent + diagnostic_memory + diagnostic_tools + diagnostic_prompt 已合并审查为 agents/diagnostic.py 系列**，未单独展开每个 Agent 内部细节
6. **本报告是静态代码审查 + AGENTS.md 描述对齐**，未跑动态性能压测；性能数字为基于代码路径的数量级估算

---

## 📚 数据来源 & 成员产出索引

| 成员 | 角色 | 原始产出 |
|------|------|---------|
| Cody | 代码审查师 | `C:\codePlace\VRstaff\.review\CODE_REVIEW_cody.md`（200 行） |
| Archi | 架构师 | 集成在本报告第二章（基于其对话产出） |
| Rex | SRE 工程师 | 集成在本报告第三章（基于其对话产出） |
| Tessa | 测试专家 | `C:\Users\王海彬\.workbuddy\reports\vrstaff-tessa-test-report.md` |

---

## 🛠 推荐实施节奏

| 周次 | 重点 |
|------|------|
| **第 1 周（P0）** | 11 项 P0 全部完成（安全 7 项 + 性能 2 项 + 可观测性 1 项 + CI 1 项）|
| **第 2 周（P1）** | 性能深度优化（五路并行 + BM25 增量 + SQLite WAL + 文档权限 metadata 补齐） + Agent 单测 + ADR 撰写 |
| **第 3 周（P2）** | 前端测试 + 监控告警 + Docker 跨平台 + 备份恢复 + 性能压测 |

---

> 本报告由工程保障团队 AI 协作生成（Cody / Archi / Rex / Tessa）。关键决策请由人类工程负责人复核。
> 安全漏洞中的密钥已部分暴露在审查过程中，建议用户立即吊销并轮换所有相关凭据。
