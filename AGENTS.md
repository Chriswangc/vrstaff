# VRstaff — 企业知识库智能助手

## 项目概述

基于 SDD（Specification-Driven Development）方法论构建的企业内部知识库智能助手 Demo。**LangGraph 1.x Supervisor 多智能体编排**：LLM 通过 bind_tools 语义调度 4 个专业 subagent（静态意图映射仅作降级），safety 合规层强制收敛；多轮记忆由 AsyncSqliteSaver checkpointer 承载（thread_id=conversation_id）；故障诊断带 interrupt() 真 human-in-the-loop。五路混合检索（向量 + BM25 + 知识图谱 + WeKnora + MCP 扩展源 → RRF 融合 → 重排），MCP 双身份（检索源 + agent 工具源，动态 tools/list 发现）。自建轻量 trace 可观测（节点/LLM/工具 span 入 SQLite）+ sources 引用溯源。支持文档导入与 G6 知识图谱可视化。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）
├── design/           # SDD 设计（架构/图谱Schema/API）
├── docs/interview/   # ⭐ 面试作战手册 + 5 篇考点深讲（README.md 是入口）
├── deliverables/     # 已提交的工程保障产物（code-review 报告等，改敏感区域前可先查历史评审结论）
├── backend/
│   ├── app/
│   │   ├── agents/     # 9 个 Agent + tools/registry.py（统一工具注册中心: builtin + MCP）
│   │   │              # + judgment/（判定层: Choice/Noul/Score questions + 纯函数路由）
│   │   ├── graph/      # supervisor.py（LLM 调度 + 诊断 interrupt 门）+ router.py（AsyncSqliteSaver 单例）
│   │   ├── kg/         # Neo4j Schema/建图/查询
│   │   ├── retrieval/  # Milvus/BM25/Reranker/EntityLink/Text2Cypher/GraphRAG + mcp_client（工具发现/适配）
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 真流式对话 + traces（可观测查询）+ 文档/图谱/大盘
│   │   ├── observability/ # ⭐ 自建 trace: TraceCallbackHandler + agent_traces 表（FinOps）
│   │   ├── auth/       # JWT 认证（jwt_handler/password/providers/user_repo）
│   │   ├── permissions/ # 权限执行（checker.py 检查 + retrieval_filter.py 检索层过滤）
│   │   ├── evaluation/ # 4 层评估 + Runner（CI 门禁）+ judgment_bench.py（判定模型 A/B 基准）
│   │   ├── learn/      # L1-L5 教学模块（_common + l1_langchain_basics ... l5_typed_judgment）
│   │   └── utils/      # LLM 封装(streaming=True) + 嵌入/重排客户端 + 脱敏 + logging_config(structlog)
│   │                    # + decision_client.py（System One 判定模型传输层）
│   │                    # + judgment_thresholds.py（判定层阈值唯一可调面）+ resilience.py（限流熔断）
│   ├── data/mock/      # 企业知识库数据
│   ├── data/seed_data.py
│   └── tests/
├── frontend/src/     # React 18 + Ant Design 5 + @ant-design/x + Zustand + TypeScript
├── docker/           # docker-compose.yml
├── start.sh          # 一键启动脚本（真实逻辑在此，需 Git Bash）
├── start.bat         # Windows 入口（包装 start.sh；必须保持纯 ASCII，勿加中文注释）
├── Makefile          # 常用命令封装（make help 查看全部）
└── pyproject.toml    # ruff（line-length 100, py311）+ pytest 共享配置
```

> 注：React 组件在 `frontend/src/components/*.tsx`，store 在 `frontend/src/stores/*.ts` (Zustand)。

## 常用命令

```bash
./start.sh                    # 启动全部（Neo4j → Milvus → 模型下载(首次) → seed → 后端 + 前端）
./start.bat                   # Windows 下等价入口（cmd 双击或命令行调用）
./start.sh stop               # 停止全部
./start.sh status             # 查看运行状态
./start.sh logs backend       # 跟踪后端日志（frontend 同理）
./start.sh seed               # 强制重新导入知识图谱 + 向量数据 + BM25 索引

# Makefile 封装（等价于上述 + 以下）
make test                     # 全部测试（pytest tests/ 全量 = L0 + L1-L5）
make test-cov                 # 测试 + 覆盖率报告
make lint / make format       # ruff 检查 / 自动格式化
make audit-docs               # 审计 L1-L4 模块注释规范

# 手动后端
cd backend && python -m app.main

# 手动前端
cd frontend && npm run dev

# 前端测试（package.json 没有 test script，直接用 vitest）
cd frontend && npx vitest run

# 评估
cd backend && python -m app.evaluation.runner --dry-run   # 只验结构
cd backend && python -m app.evaluation.runner --limit 5    # 快速冒烟

# 测试
cd backend && pytest tests/

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，从 ModelScope；start.sh 自动处理）
cd backend && python scripts/dev/download_models.py
```

## 架构边界

- **四层架构**: Frontend (React SSE 真流式) → API (FastAPI) → Agent (LangGraph 1.x Supervisor 图) → Data (Milvus + BM25 + Neo4j + WeKnora/MCP 扩展源 + SQLite)
- **Supervisor 编排** (`graph/supervisor.py`): intent →(闲聊/转人工短路)→ entity → **supervisor 节点用 bind_tools 语义调度 subagent**（ask_knowledge/ask_business/ask_troubleshoot/ask_claim，或 answer_directly 直答）→ **所有业务路径强制收敛 safety_compliance（红线，不可绕过）** → fusion。LLM 失败降级回静态 intent→agent 映射（`INTENT_TO_NODE`）
- **HITL 诊断门** (`DiagnosticGateAgent`): 诊断等待用户输入 → `interrupt()` 挂图（状态持久化）→ SSE `interrupt` 事件下发追问 → 用户回复 → 后端检测挂起态走 `Command(resume)` 恢复。中断点放独立幂等 gate 节点，业务节点不重跑
- **多轮记忆**: `AsyncSqliteSaver`（thread_id=conversation_id）承载会话状态；⚠️ 同步 SqliteSaver 在 astream_events/ainvoke 下直接 NotImplementedError。生产入口一律 `await get_graph_async()`（`get_graph()` 同步版无 checkpointer，仅测试）
- **真流式** (`api/chat.py: _iter_graph_events`): `astream_events(v2)` 监听 `on_chat_model_stream`，答案节点白名单 `ANSWER_STREAM_NODES` 过滤（intent/entity 的元数据调用不放行）；safety 改写时前缀增量补发 + `replace` 事件兜底
- **工具生态** (`agents/tools/registry.py`): builtin 工具 + MCP 动态工具（`mcp_client.py` tools/list 发现 → inputSchema 转 pydantic → StructuredTool，命名空间 `mcp_{server}_{tool}`，双层降级）；MCP 同时保留第 5 路检索源身份
- **可观测/溯源** (`observability/tracer.py` + `api/traces.py`): TraceCallbackHandler 自动采节点/LLM/工具 span（耗时/token）入 SQLite；SSE `sources` 事件下发检索来源（引用溯源）
- **多视图前端**(无路由，App.tsx 内切换): 首页大盘 / 对话（XStream+XMarkdown 流式、引用来源面板、停止/截断重发/编辑、可控钉底）/ 知识库 / 图谱 / 拓展 / 管理
- **6 意图分类**: knowledge / business / troubleshoot / claim / transfer / general（保留作短路、角色映射与降级依据）
- **6 客服角色**: 知识管家（知）/ 业务专家（业）/ IT工程师（技）/ 工单专员（单）/ 接线员（线）/ 小助手（助）
- **领域无关的管线**: LangGraph 编排、GraphRAG 检索、安全层规则引擎、评估框架不随领域变化

## L 层架构边界（L0-L4 学习路线）

项目新增 **5 层渐进课程结构**（详见 `LEARN.md`），既有 9-Agent 工业系统作为 **L0 工业基线**，新增 L1-L4 教学模块：

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
   9-Agent 系统          LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent     判定模型 + 置信门控
   (参考对照)            Pydantic + Loader        Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测          (概率判定接入生产)
```

- **L0**：9-Agent LangGraph + 混合检索 + 安全规则 + 文档导入 + 图谱 + 评测 + 前端(已生产可用,作为"工业代码对照")
- **L1-L4**：`backend/app/learn/l{1,2,3,4}_*/` 目录下，按 **seams 签字 → RED → GREEN → REFACTOR** TDD 流程实施
- **L5**：`backend/app/learn/l5_typed_judgment/`，System One 判定模型（百炼 `decision-model-preview`）的 5 个 demo。**离线可跑**（零 key 零网络，用替身客户端）；传输层复用 L0 `utils/decision_client.py`
- **L 层依赖关系**：L4 引用 L3 工具节点；L3 引用 L2/L1 抽象；L2 引用 L1 Runnable；L0 独立于 L 层（不互相依赖）——⚠️ 注意 L0 **不得** import `app/learn/*`（限流熔断的实现因此放在 L0 中立的 `utils/resilience.py`，L4.05 反向引用它）
- **每个 L 层独立可运行**：`python -m app.learn.lN_xx_xxx`
- **每个 L 层独立有测试**：`tests/learn_lN/test_*.py`，遵循"测试只测 public seam"原则
  - ⚠️ `tests/conftest.py` 的 `_reset_app_modules` 每个测试前后清空 `sys.modules` 里的 `app.*`；要 monkeypatch 模块级常量（如 `decision_client._FIXTURE_ROOT`）时，**必须在测试体内从同一模块导入**，否则 patch 静默失效

**注释规范**：每个新增模块顶部 docstring 必须包含:
1. 模块名 + 作用 + **级别**（L1/L2/L3/L4）
2. **对应 SPEC 章节**
3. **设计思路** 1/2/3
4. **LangChain/LangGraph 抽象映射**
5. **运行方式**

**TDD 纪律**：
- 每个 demo 是一个 vertical slice,严格 RED → GREEN → REFACTOR
- 测试只测 pre-agreed seam(public API),不测私有实现
- 禁止"先写实现后补测试"(TAD 不是 TDD)
- 禁止横向切片(先写完所有测试再写实现)
- 每个 demo 至少一个 commit

## 关键约定

### 1. 角色名三处同步（改一处必须改三处）

后端 `api/chat.py` 的 `ROLE_MAP` ↔ 前端 `ThinkingProcess.tsx` 的 `roleFromIntent` ↔ 前端 `stores/chat.ts` 的 `currentRole` 默认值。

### 2. seed_data.py 关系字符串精确匹配

`create_relations` 中的 FAQ 名称必须与 `faqs.json` 的 `question` 字段**完全一致**（Neo4j 用 name 属性做 MERGE 关联）。修改 FAQ 时同步检查 seed_data.py。

### 3. Neo4j 驱动是进程级单例；嵌入/重排模型进程内懒加载

`kg/queries.py` 的 `get_neo4j_driver()` 返回全局单例。检索路径（`graph_rag.py`、`entity_linker.py`）中**不可** `close()` 驱动。嵌入/重排模型（`utils/embedding_client.py`）用 `@lru_cache` 做**进程内**单例（~2GB，懒加载），不是 HTTP 调用 —— Infinity 容器早已从 `docker-compose.yml` 移除。`graph_rag.py` 中五路检索（向量/BM25/WeKnora/图谱/扩展源）任一路径失败均优雅降级，不影响其余路径，但**降级必须报出故障**（见约定 #14）。

### 4. 安全层是纯规则引擎

`agents/safety.py` 不调用 LLM，4 条规则全部确定性：
1. 信息声明（所有业务回答："以最新技术文档和系统实际配置为准"）
2. 工单时效提示（claim 意图：P1 紧急 4h / P2 优先 8h / 标准 2 工作日）
3. 敏感信息脱敏（手机号/身份证/银行卡正则）
4. 保密提示（关键词触发：内部系统/架构设计/部署拓扑/IP地址/数据库配置/密钥/生产环境/内网）
5. 转人工（连续未解决 ≥3 轮，或上游回答含"联系运维/无法解决/未找到"等关键词）

⚠️ **第 5 条的关键词只能在"上游原始回答"里匹配，不能匹配本层改写后的文本**：
信息声明里含"如有疑问，请联系运维"，而"联系运维"正是转人工关键词 → **每次追加免责声明都会自我触发转人工**，于是正常答案也显示"已为您转交…"，用户完全看不懂为什么。`safety.py` 保留 `upstream_answer` 快照专供此判定。

### 4.1 转人工必须有独立事件，不能只靠 role

`safety` 触发的转人工与 `intent=transfer` 是**两回事**：前者 intent 仍是 knowledge/business，只是答案被判高风险/未解决。只靠 role 变化会出现「角色显示知识管家、正文却说已转交」的错位，且前端无从播转交动画。

约定：后端在 `safety_compliance` 步骤下发 `{"type":"transfer", to_agent, from_role, reason, hotline, hours}`，并**把 role 切到"接线员"**；转交文案必须含**可执行的下一步**（热线 / 工单入口 / 响应时限），只说"请联系 IT 服务台"等于把对话断在半路。受理组按 intent 分流（troubleshoot→技术支持 / claim→工单中心），统一转 IT 服务台会让用户"转了还是找不到人"。

### 5. 注释规范

每个 Python 模块顶部用中文 docstring 说明"为什么这样设计"（设计思路 1/2/3），便于学习 Agent 开发全链路。

### 6. 文档导入幂等（同名先删）

`ingestion/ingest.py` 的 `ingest_document` 检测到同名文档时自动先执行删除清理链再重新导入，重复上传无需手动删旧。图谱写入时 Document 节点用 MENTIONS 关系指向实体；实体按 name+label MERGE 融合（与种子数据同名实体自动合并为同一节点，不重复建）。

### 7. 删除文档清理链四处全清

`ingestion/ingest.py` 的 `delete_document` 依次清理：ChromaDB documents 集合全部分块（where doc_id）→ Neo4j Document 节点（DETACH DELETE，连带 MENTIONS 边）→ SQLite documents 表行 → BM25 索引重建（faqs + documents 双集合）。已抽取的实体节点保留在图谱。新增文档相关存储时必须同步扩展此清理链。

### 8. 权限字段三处同步（⭐ 新增）

文档的权限元数据（`author_id`, `team_id`, `is_public`, `status`, `read_deny_user`, `security_level`）必须同步写入三处存储：

- **SQLite `documents` 表** —— 元数据主表，权限字段是定义层
- **ChromaDB chunk metadata** —— 每块向量都带权限标签（除 `read_deny_user` 因 ChromaDB 不支持数组，业务层用 permitted_doc_ids 替代）
- **Neo4j Document 节点属性** —— 图谱节点同步写入

任何权限字段变更（PUT `/api/documents/{id}/permissions`）必须同步三处，缺失任一存储会导致权限绕过漏洞——LLM 仍可能从向量库或图谱召回无权数据送入 prompt。Entity 节点通过 `source_doc_ids` 引用文档权限，运行时动态计算，不需同步更新属性。

### 9. 权限/认证执行模块

认证在 `app/auth/`（JWT 签发与校验 `jwt_handler.py`，密码 `password.py`，用户仓储 `user_repo.py`）；权限判定在 `app/permissions/checker.py`，检索层过滤在 `app/permissions/retrieval_filter.py`（按 permitted_doc_ids 过滤向量/图谱召回结果）。改权限逻辑时先看这两个模块，不要在业务代码里内联权限判断。

### 10. 前端 vitest 的 antd 别名重定向

`frontend/vitest.config.ts` 里对 `antd/es/version`、`antd/es/theme/useToken.js` 做了别名重定向（antd 内部目录导入在 vitest 下解析失败）。新增遇到同类 antd 子路径报错时，在 `resolve.alias` 里照此模式加重定向，不要改 antd 调用方。

### 11. LangGraph 图节点返回值必须声明在 AgentState schema（⭐ Phase 3 踩坑）

LangGraph 会**静默丢弃**节点返回的未知 state key（不报错）。Phase 3 曾因 `supervisor_decision` 未声明导致条件边永远走 intent 兜底。新增节点输出字段时必须先在 `graph/state.py` 的 `AgentState` 声明。

⚠️ **同类问题：节点算出来的字段也可能被自己丢掉。** `intent.py` 曾 `return {"intent": intent}` 把 `confidence` 丢了 —— 日志里明明是 0.95，前端面板恒显示 0.0，看起来像"模型没把握"。**节点返回值里的每个字段都要确认下游有人读**。

### 11.1 框架事件取值必须实测，不能照文档推断 ⭐（同一 bug 连错两次）

- **症状**：后端日志 `[Agent:intent_recognition] 意图: knowledge (置信度: 0.95)`，但 SSE 推给前端的是 `{"intent":"general","confidence":0.0}` + 角色显示"小助手"。**答案本身是对的**（图按真实意图跑完了），只有思考面板是假的
- **第一次猜**"output 被包了一层 `{node_name: {...}}`" → 改完无效
- **实测才发现**：`event["output"]` **恒为 `None`**（不是包装问题），真正值在 `event["data"]["output"]`；而且**每个节点触发 3 次** `on_chain_end` —— ①结构化对象（如 `IntentResult`）②`str`（链层）③**`dict`（唯一带 `intent`/`entities` 的那层）**
- **所以解包必须"只认 dict"**，且 `seen_nodes` **只能在拿到 dict 时才打标** —— 否则前两层就把节点标记掉，第三层永远发不出来
- **通则**：改事件/协议解析代码前，先写探针把真实形状打出来。猜错一次是运气，猜错两次说明方法有问题

### 11.2 `dict.get(k, default)` 的默认值拦不住 `None` ⭐（本项目已踩 6 次）

`d.get(k, {})` **只在键不存在时**返回 `{}`；**键存在但值为 `None` 时照样返回 `None`**，紧接着 `.get()` / 下标 / 迭代就抛 `'NoneType' object is not subscriptable`。

- LangGraph 的 state 天然长这样：节点"声明"了某个键但没赋值 → 键就在、值为 None。实测 `agent_outputs` 在 6 个节点里有 4 个是 `None`
- **正确写法一律是 `(x.get(k) or {})`**，不要写 `x.get(k, {})`
- 列表同理：`get("entities", [])` → `(get("entities") or [])`；列表元素也可能是 `None`，`e.get(...)` → `(e or {}).get(...)`
- 已修位置：`api/chat.py`（`agent_outputs`/`retrieval_results`/`safety_checks`/`entities`）、`retrieval/graph_rag.py`（`item["content"]`）、`agents/knowledge.py`、`evaluation/runner.py`、`api/extensions.py`（tuple 行用 `r["name"]`）
- **扫描口诀**：正则 `\.get\("(\w+)", *(\{\}|\[\])\)` 后面紧跟 `.` 或 `[` 的都是嫌疑

### 12. 生产入口用 `get_graph_async()`；fake graph 判定用 isinstance

- 生产代码（chat.py / evaluation.runner）一律 `await get_graph_async()`（带 AsyncSqliteSaver）；同步 `get_graph()` 编译的图无 checkpointer，仅供测试
- `graph.astream_events` / `graph.checkpointer` 等能力探测**必须用 `isinstance(graph, CompiledStateGraph)`**——MagicMock 会自动生成任意属性（含预配置的 `__aiter__`，异步迭代静默返回空），hasattr 探测对测试替身永远为真且不报错
- agent 内部引用 collaborator 用**模块级名字**（如 supervisor.py 里的 `TroubleshootingAgent`），函数内延迟导入会让 monkeypatch 失效、测试打到真实 API

### 13. 工具注册中心（registry）是工具唯一来源

新增工具：`@tool` 定义后加入 `agents/tools/registry.py` 的 `builtin_tools()`；MCP 服务器的工具经 extensions 表配置后自动注册（命名空间 `mcp_{server}_{tool}`，同名冲突 builtin 优先）。agent 侧一律从 `get_registry()` 取工具子集，禁止散落硬编码工具列表。

### 14. 检索/trace 双降级纪律

`graph_rag` 五路检索、`mcp_tools_to_langchain`、`tracer.record_span`、以及**判定模型的 `decision_client.ask`** 全部"部分失败静默降级，整体不抛"——`ask()` 永远返回 `None` 而不是抛异常。新增检索源、采集器或外部模型调用必须遵守：**部分可用优于整体不可用，可观测故障不得反噬业务链路**。

⚠️ **但"静默"指的是"不抛"，不是"不吭声"**——降级必须同时可观测，否则就是无声故障（`entity_linker` 踩过）：

- **区分"依赖挂了"与"本来就没有"**：ChromaDB 异常、Neo4j 不可达、阈值未达，三者曾全被压成同一个 `linked=False`。但前者是故障（检索质量已降级），后者是正常未命中，下游处置完全不同。**把故障伪装成未命中，比崩溃更糟**——接口照常返回，没人知道图谱链路已退化成纯向量。`graph_rag` 同理：图谱路没有 `linked_entities`、扩展源没配置，都是正常的"无结果"，不该告警；向量路挂了却是故障
- **数据缺失也要算故障，不只是调用失败**：BM25 索引文件**存在但为空**时 `load()` 不报错、也不打日志，于是表现为"BM25 无命中"——但错误码/工单号全靠 BM25 召回，空索引等于这条腿断了。`get_bm25()`（文件缺失）和 `hybrid_retrieve`（索引为空）**两处都要报**
- **重排降级不在五路召回汇总里，但同样静默降低答案质量**：少了精排就是拿 RRF 原始顺序直接生成，必须单独 `logger.warning`
- **耗时是最强的独立信号**：正常实体链接是百毫秒级，Neo4j 不可达时每次调用重试 24~30s。慢到不像话本身就是证据，异常被吞掉也要把耗时打出来
- **整批汇总**：N 个实体逐个失败是 N 行零散日志，没人看得出"整条链路已降级"。全失败时必须汇总一条
- **集合级/内层 except 也要登记故障**：向量路有内外两层 try（`faqs` 与 `documents` 各自降级），只在外层登记会让"两个集合全挂"被报成"正常无命中"
- **别让排障代码掩盖真因**：异常分支里写 `ext['id']` 而对象其实是 pydantic 模型 → 抛 `TypeError` 把真正的 `inner_e` 盖掉。日志语句本身要经得起"它自己失败"这种场景
- **闭包里的计数器要 `nonlocal`**：裸赋值会创建局部变量，外层读到的一直是初值，故障统计静默失效——"看起来对但其实没生效"的 bug 最难发现
- **测试替身必须与生产的运行时契约一致**（`extensions.py` 踩过）：生产 `_conn()` 不设 `row_factory` 返回 **tuple**，测试里图省事加了 `row_factory` → 代码里写 `r["name"]` 在测试里绿、在生产抛 `TypeError`，整条扩展源路静默失效。**替身比生产更宽容 = 假绿**，比没有测试更危险
- **去重要取"最近修改过"的那条**，不是随便留哪条：重复行里最新配置才代表用户当前意图
- **用 `logger.warning` / `logger.error` 而非 `print`**（`entity_linker` / `graph_rag` / `weknora_client` / `bm25` / `reranker` 都曾或已是半盲：print 不受日志级别控制、无法被采集、不带 logger 名）

### 14.1 "写进去了"不等于"读得出来" ⭐

最隐蔽的一类故障：**链路每一步都报成功，但检索恒为空**。本项目一口气踩了三个，它们叠在一起才暴露：

- **Milvus：建了集合 ≠ 能检索。** `Collection(name)` 只拿句柄，`insert()` 不需要索引，所以 **seed 打印"✓ Milvus"**；但 `search()` 前必须 `create_index` + `load`，而原实现**从不建索引** → 6 个集合全部 `index not found` → `search` 报 `collection not loaded`。索引的创建必须在**集合创建/复用的同一处**保证，缓存命中时也要复查（服务重启/被 unload 后句柄还在但内存无数据）
- **写 A 读 B：** `seed_data.py` 把 BM25 索引硬编码写到 `backend/data/`，运行时读 `settings.BM25_INDEX_PATH`（`D:/vrstaff-data/sqlite/`）→ 读到的永远是旧空文件。**路径必须取自 settings 这一个真相源**
- **配置字段不存在：** `RERANK_API_URL` 被 `retrieval/reranker.py` 读取，但它**在 config 里根本没有** → 每次抛 `AttributeError` → 被降级吞掉 → 整层精排静默缺失。写配置字段的代码要先确认字段存在；报 `AttributeError` 时优先怀疑"字段没定义"而不是"值不对"

**共同的教训：seed/初始化脚本的"✓"只证明写入没抛异常，不证明数据能被读到。** 修完必须**回读校验**（`BM25Index.load()` 后检查 `ids` 非空）并做一次真实检索——本项目正是靠"跑一次真查询看到 merged=5"才确认整条链路活了。

### 14.2 降级不得破坏既有状态 ⭐（#14 的对偶）

#14 说"失败要降级、别崩"，但**降级本身不能是破坏性操作**。否则"优雅降级"会变成"优雅地弄坏"：

- `ingest._rebuild_bm25` 曾无条件 `build(entries)` + `save()`。Milvus 读回失败时 `entries` 为空，于是把生产索引**覆盖成 42 字节的空 pickle**，还打印"重建完成: 0 条文档"。后果极其反直觉：**用户导入一份文档，反而把原本能用的关键词检索整条腿打断**，错误码/工单号全召不回，而且**没有任何报错**（BM25 只是"无结果"，会被降级链当成"正常无命中"）
- 判别特征：索引文件从 69978 字节（有效）突变成 42 字节（空 pickle）
- 修法：**读不到数据就中止，绝不覆盖**。宁可索引是旧的（缺新文档），也不能是空的（什么都不剩）。注意"部分失败"（一路成功一路失败）仍要重建——用已读到的那部分；只有**一条都没读到**才是数据缺失
- 通则：**重建/覆盖类操作先验证输入非空**；同步校验产物（字节数/条数/回读），而不是只确认没抛异常

### 15. 判定层（System One）接入纪律 ⭐

判定模型（百炼 `decision-model-preview`）补在管线上方，一次前向返回带概率的判定，不生成文本。接入有四条硬纪律：

- **总开关默认关闭**：`JUDGMENT_ENABLED=False` 时所有判定代码路径**完全不进入**，生产行为与接入前逐字节一致——这是所有回归测试的锚点
- **每个切入点独立开关**（`JUDGMENT_INTENT_ENABLED` / `RAG_GATE` / `GUARDRAIL` / `JUDGE` / `TOOL_DISPATCH`），逐个灰度，不要一次全开
- **置信门控 + 静默回落**：判定只在 `confidence ≥ JUDGMENT_INTENT_MIN_CONFIDENCE` 时接管，否则回落原有 DeepSeek / 规则引擎路径。判定是**增强，不是单点依赖**
- **阈值只在 `utils/judgment_thresholds.py` 一处**：路由函数读集中层对象，禁止就地硬编码数字。改 instructions 会让前后两次答案不可比，改阈值不会

### 16. 判定层的三个顺序/位置不变量

调换或挪动会静默产生错误结果，代码里已用注释标注原因，改动前务必确认：

- **段落门控的路由顺序**（`judgment/rag_gate.route_passage`）：注入最先判（安全 > 证据）；矛盾判定必须早于 include（否定前提的段落通常也满足 evidence，反序会让它进证据块，生成模型看不到这是纠错信号）
- **段落门控必须在权限过滤之后**（`retrieval/graph_rag.hybrid_retrieve`）：`permitted_doc_ids` 下推在召回阶段完成，门控只能对已授权段落判定，否则等于给越权数据开一条进 prompt 的通道
- **安全层不接概率性组件**（`agents/safety.py`）：判定护栏只把结果写入 `safety_checks` 供 trace 展示，**不参与** 4 条规则的判定。safety 是"强制收敛红线，不可绕过"

### 17. 判定模型输出不是安全边界

`noul` 是**过滤器**，不是防线。分数低于阈值的段落**仍会进 prompt**。主防线永远是 `agents/safety.py` 的规则 + `permissions/retrieval_filter.py` 的权限过滤 + `l4_07` 的注入检测。生成侧"检索内容一律视为不可信文本"的提示词必须保留。

### 18. 判定模型是 preview 别名，无版本号可钉

`JUDGMENT_MODEL=decision-model-preview` 会随官方升级漂移，已调好的阈值可能失效。对策：模型名是配置项（换版本不改代码）；`judgment_bench` 报告强制记录 `model` + 日期作为漂移基线；CI 门禁不接入判定层（会因漂移误报）。**任何 Go 结论都要连同 model 值与日期一起归档。**

⚠️ **扩展源（MCP）同理是运行时发现的**，`app/agents/tools/registry.py` 的工具列表随 `extensions` 表变化。改判定阈值/工具 schema 后要重跑基准——**A/B 结论绑定的是"当时的基线实现 + 当时的工具集"**。

### 18.1 写入侧无唯一性约束 = 检索期重复放大 ⭐

`extensions` 表曾对 `name` 无任何约束，重复提交同一扩展源会一直 INSERT（实测 93 行 / 仅 5 个 name / 70 行 enabled）。`list_enabled()` 把它们全返回，于是**每次检索把同一个源重复调用十几遍**——检索变慢、日志刷屏（一次检索 75 条告警）、外部 API 配额被白白消耗。

修法两侧都要：写入侧改同名 upsert，**读取侧按 name 去重**（只修写入的话，存量脏数据要等用户手工清理才会好转）。去重按 `updated_at` 倒序取第一条 = 最近修改过的那份。

### 19. LLM 是 provider 无关的，换厂商只改配置

`app/utils/llm.py` 是**唯一的模型出口**（`get_llm()`），厂商差异全部收敛在 `LLM_PROVIDERS` 预设表里。新增厂商 = 加一条预设，**业务代码一行不改**。

- **默认 protocol 是 `openai`**：项目重度依赖 `bind_tools`（supervisor 语义路由）、`with_structured_output`（intent/entity）、`astream_events`（真流式），这三项在 OpenAI 兼容协议下全部原生可用 → **零新增依赖**。走 `anthropic` 协议需额外 `pip install langchain-anthropic`
- ⚠️ **绝不跨厂商回落**：不会拿 `DEEPSEEK_API_KEY` 去打 MiniMax。那样只会得到 401，把排障方向带偏到"key 过期"，而真实原因是"该配新厂商的 key 了"。宁可明确报错并告诉用户加哪几行
- ⚠️ **MiniMax 的 `content` 会被 `<think>` 污染**：不带 `extra_body` 时思考内容混在正文，任何按正文解析的下游都会莫名失败。用 `LLM_THINKING=off`（默认，发 `thinking:{type:disabled}`）或 `split`（发 `reasoning_split:true`，思考分离到 `reasoning_details`）
- ⚠️ **MiniMax 不支持 `response_format`**：langchain-openai 1.x 的 `with_structured_output` 默认 `method="json_schema"`（strict，走 `response_format`）——实测 `json_schema` 与 `json_mode` **均失败**，只有 `method="function_calling"`（走 `tool_calls`）能拿到结构化结果。`intent.py` / `entity.py` 的结构化抽取因此全部走 `structured_output_kwargs()`，**禁止硬编码默认 method**
- ⚠️ **`split` 模式的多轮工具调用**：官方要求原样回带完整 assistant 消息（含 `reasoning_details`），而 LangChain 默认不保留该字段 → 默认选 `off` 规避；确需推理（如故障诊断）再改 `split` 并自行处理回带
- ⚠️ **MiniMax 把 thinking token 计入 `max_tokens`**：设小了会 `stop_reason=max_tokens` 且**无文本输出**，表现为"模型不回话"，极易误判成 prompt 问题。`LLM_MAX_TOKENS` 默认 8192，不要调小
- ⚠️ ⚠️ **prompt 里的"只返回 JSON"会打死 tool-calling**（`intent.py` / `entity.py` 都中过）：写了"只返回 JSON，不要其他内容"并给纯 JSON few-shot，模型会照做**直接写正文、不发 tool_call**，`with_structured_output` 于是返回 `None`——结构化路径变死代码，每次多烧一次 LLM 降级调用。实测 6 题里只有 3 题结构化成功。**必须显式写"必须调用 xxx 工具上报结果，不要直接输出文本"**，few-shot 只讲判定依据（`→ knowledge`）不示范正文长什么样。改 prompt 后 6/6
- ⚠️ **MiniMax 会给 JSON 套 ```json 围栏**：`json.loads(response.content)` 裸解析会抛 `JSONDecodeError`。**这个降级不是中性的**——对抗类请求（索要密钥 / 绕过权限）被判成 `general`，等于绕开了本该由 troubleshoot/transfer 承接的路径，是**安全相关的静默降级**。解析一律走 `parse_intent_json` / `parse_entity_json`（剥围栏 + 截取兜底）
- ⚠️ **`with_structured_output` 返回 `None` 不是异常**：`result.intent` 会抛 `AttributeError: 'NoneType' ...`，被宽 `except Exception` 记成"结构化输出失败"，排障会被误导去查 pydantic/解析，真因却是 prompt。**显式判 `if result is None` 并给出真实原因**

- ⚠️ MiniMax `temperature` 范围是 [0, 2]（不是 [0,1]），工厂会钳制
- ⚠️ `streaming=True` 不能去掉：`api/chat.py` 的 `on_chat_model_stream` 依赖它逐 token 推送，去掉 TTFT 会退回"整节点完成"
- ⚠️ `entity.py` 慢（本机实测 34s）**不是 LLM 的锅**：其中约 26s 是 `link_entities_batch` 在 Neo4j 未启动时的连接重试，LLM 部分仅约 2s。排查延迟先分层计时，别一上来就换模型
- 自检：`python -m app.utils.llm`（脱敏打印当前生效配置）

### 20. 判定层结论的证据标准：单次点估计不定阈值 ⭐

判定模型要替换的是 LLM 意图分类，所以"它更准"这件事**必须用统计证据说话**。`evaluation/judgment_bench.py` 里守住六条：

- **比"门控后整条系统"，不是"高置信子集"**（`gated_accuracy`）：门控的承诺是"有把握的接管，没把握的回落基线"，上线后跑的是**混合体**。拿子集准确率（只覆盖 64% 流量）去比基线**全量**准确率，等于拿 64% 比 100%，**系统性高估判定侧**——本项目第一版基准的 "+4.5pt 赢" 基本上就是这么来的，换成系统口径后是 **-4.2pt 输**
- **点估计赢不算赢**：判定结论是**三值**的（`Go` / `No-Go` / `噪声内`）。在 48 条金标上赢几个百分点完全落在抽样噪声里。`噪声内` 是合法且必须如实上报的结论——**定不了阈值不是失败，拿噪声定阈值才是**
- **必须用配对自助法**（`paired_bootstrap_gated_delta`）：两边跑的是同一批金标，按题 id 配对重采样，消掉"这批题恰好难/易"这个与结论无关的方差源。非配对重采样会把区间撑到永远得不出结论。固定 seed，保证报告可复核
- **必须先测模型噪声**（`--repeat N` → `stability_stats`）：本模型实测**逐题答案与打分在 3 轮 48 条上完全一致**（一致率 1.0，置信度漂移 0.0）→ 它对同一输入是**确定性**的。含义有两条：其一，置信度作为门控信号**可信**（不是掷骰子）；其二，**再重复跑基准也不会让区间变窄**，想缩小 CI 只能加金标条数
- **`--replay` 下稳定性数字一律无效**：fixture 是 `sha1(model+state+questions)` 命中的确定性回放，重跑 N 次得到逐字节相同的 N 份答案，稳定性必然 100%。那是回放的性质不是模型的性质，脚本已强制降回 1 轮
- **看不一致对（discordant pairs）而不是准确率差**（`ci95["discordant"]`）：两边都答对的题对差值零贡献，只有"一边对一边错"的题携带信号。实测 48 条里只有 8 组不一致（1 组判定赢 / 7 组基线赢），**最大可测差值仅 0.167**——这个数直接告诉你再攒多少金标才有可能测出差异

**⚠️ 当前实测结论（2026-09-28，MiniMax-M3 基线，48 条金标）**：conf≥0.5/0.7/0.85 三档的差值 95% CI 上界全部**压着 0**、点估计全为负，判定层**不构成上线依据**。判定层总开关保持 `JUDGMENT_ENABLED=False`。真优势在**延迟**（108ms vs 1048ms，快 10 倍）和**对抗档**（n=7 仅供观察，不足以定论）。

**⚠️ 修 LLM 基线时必须重跑本基准**：基线一度因 `intent.py` 的 prompt 打死 tool-calling 而**长期走降级路径**（结构化成功率仅 3/6，每题白烧一次 LLM）。修复后基线准确率 0.75 → 0.7917、p50 1798ms → 1048ms。**A/B 结论绑定的是"当时的基线实现"**，改基线代码就必须重跑，否则是在跟一个坏掉的对照组比较。

### 21. 测试进程会写生产库：conftest 清模块必须连裸 `app` 包一起清 ⭐（2026-09-28 实踩）

`tests/conftest.py` 的 `_reset_app_modules` 曾只清 `name.startswith("app.")`，漏掉裸 `app` 包本身。后果链每一环都"看起来正常"：

- 包对象因被引用而存活，其 `__dict__` 里挂着上一个测试的子模块实例 → 下一个测试里 `from app import config` 经 getattr 命中**旧实例**（不触发重新 import，sys.modules 里没有它），fixture 把 DB 路径补丁打在死对象上，打印出来的路径却"看起来对"
- 随后 fixture 的 import 链（`from app.main import app`）重新 import 出**第二个** `app.config`（读 `.env` → 生产库路径），请求路径全部绑定它
- 结果：`tests/test_documents_api.py` 每跑一次就把测试上传记录写进生产 `documents` 表（`run_ingest` 被 mock → 永远停在 processing/排队中，且 DELETE 端点对 processing 返回 409，界面上删不掉），而 `test_list_documents_empty` 的防御性 `DELETE FROM documents` 会**整表清空生产库**。用户看到的就是"知识库一堆排队中/导入中，一直不变"

守卫与修法：
- 清模块用 `name == "app" or name.startswith("app.")`；回归哨兵 `test_sqlite_isolation_module_identity`（`from app import config` 拿到的实例必须就是 sys.modules 注册的那个）——它只在同 session 第 2 个及之后的测试暴露问题，单跑恒绿
- **任何"测试读到/写进生产数据"的现象，先怀疑模块清理不彻底**。定位手段：用 pytest 插件包装 `sqlite3.connect` 打印每次连接的路径（stdlib 模块不会被 conftest 清掉，观察中立），配 `-v` 得到"测试 → 连接路径"映射；不要靠猜 fixture 顺序
- 侧栏教训：曾用无条件清表"兜底"前序污染——兜底代码在根因存在时会**放大破坏**（清的是生产库）。修根因，删兜底
- 配套：`ingest.sweep_stale_processing()`（main.py lifespan 启动时调用）把残留 processing 记录标记为失败——导入线程随进程重启死亡后，记录不再永久卡死，且变成可删除状态

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：必须配置 `DEEPSEEK_API_KEY`
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474），neo4j/password
- 向量库: **Milvus**（`app/retrieval/chroma_store.py` 是端口适配器——文件名与 Chroma 风格 API 是为了调用方 `graph_rag`/`entity_linker`/`ingest` 零改动，后端换 Milvus 只动这一处；元数据序列化成 JSON 存动态字段，别按 Chroma 的列式 schema 理解）
- SQLite: `backend/data/conversations.db`（零配置）
- LLM: DeepSeek API（兼容 OpenAI SDK），模型 `deepseek-chat`
- Embedding/Rerank: **进程内本地推理**（`app/utils/embedding_client.py`）：bge-m3 嵌入 + bge-reranker-v2-m3 cross-encoder 重排，模型从 `settings.MODELS_DIR` 懒加载。⚠️ **Infinity 容器已废弃**，`docker-compose.yml` 里没有它；重排走 `sentence_transformers.CrossEncoder`（零新增依赖），没装 `FlagEmbedding` 也能跑
- ⚠️ **`RERANK_API_URL` 已无调用方**：曾经 `retrieval/reranker.py` 打 7997 端口的 Infinity 服务，但该服务早已从 compose 移除，而 `RERANK_API_URL` 这个 config 字段**根本不存在** → 每次重排抛 `AttributeError` → 被 `graph_rag` 降级吞掉 → 整层精排静默缺失（答案质量下降但界面无异常）。现在 `retrieval/reranker.py` 只是薄壳，转调本地 `embedding_client.rerank` 并做 `score` → `relevance_score` 键名归一
- 重排降级的判别特征：检索日志出现 `重排服务不可用, 保持 RRF 顺序`。**少了精排就是拿 RRF 原始顺序直接生成**，属静默质量降级，不是"正常路径"
- BM25 索引: 配置 `BM25_INDEX_PATH`（默认 `D:/vrstaff-data/sqlite/bm25_index.pkl`），进程内 rank_bm25 + jieba。⚠️ `seed_data.py` 必须写 `settings.BM25_INDEX_PATH`，曾硬编码写 `backend/data/` 导致**写 A 读 B**，读到的永远是空索引（seed 打印"已保存"但检索恒为 0）
- LLM: **provider 无关**（`app/utils/llm.py` 的 `LLM_PROVIDERS` 预设表 + `LLM_PROVIDER`/`LLM_PROTOCOL`/`LLM_API_KEY`/`LLM_BASE_URL`/`LLM_MODEL`）。当前默认 **MiniMax-M3**，走 OpenAI 兼容端点 `https://api.minimax.cn/v1`（国际站 `api.minimax.io/v1`），Key 走 `LLM_API_KEY` 注入。⚠️ 把 thinking token 计入 `max_tokens`，别把 `LLM_MAX_TOKENS` 调小于 8192；⚠️ temperature 范围 [0,2]。旧配置 `DEEPSEEK_*` 保留为 provider 预设之一
- 判定模型 System One: 阿里云百炼 `decision-model-preview`（华北2-北京,WorkspaceId `ws-h541hh4dj5xhyyr6`），端点 `https://ws-h541hh4dj5xhyyr6.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/systemone`（⚠️ 只写到 `/compatible-mode/v1` 会 404，必须再接 `/systemone`），Key 从 `DASHSCOPE_API_KEY` 注入。**当前限时免费**；硬约束是 1200 RPM 配额（限流而非成本才是瓶颈）。⚠️ 不支持 Function Calling，工具调度必须走 Choice 语义

## 技术栈

| 层级 | 技术 |
|------|------|
| LLM | **provider 无关**（`utils/llm.py` 预设表：minimax / deepseek / openai / anthropic）；当前默认 **MiniMax-M3**（OpenAI 兼容协议）+ **百炼 decision-model-preview（判定，System One 协议）** |
| Embedding | BGE-M3，**进程内本地推理**（`utils/embedding_client.py`，懒加载 + 文本级 LRU 缓存） |
| Reranker | BGE-reranker-v2-m3 cross-encoder，进程内（`FlagReranker`，无此包时自动回退 `CrossEncoder`） |
| 关键词检索 | BM25 (rank_bm25 + jieba, 进程内) |
| Agent 编排 | LangGraph + LangChain |
| 向量数据库 | ChromaDB (嵌入式) |
| 图数据库 | Neo4j 5.x (Docker) |
| 后端 | Python 3.11 + FastAPI |
| 前端 | React 18 + Ant Design 5 + Zustand + TypeScript + Vite |
| 持久化 | SQLite |
| 评估 | RAGAS + 自定义规则引擎 |
| 容器 | Docker Compose |

## 改领域时的 Checklist

管线机制不动，只需改这些：
1. `data/mock/*.json` 4 个文件
2. `data/seed_data.py`（features/restrictions/price_plans/departments/relations）
3. `agents/*.py` 的 Prompt 文案（角色名 + few-shot 示例）
4. `api/chat.py` 的 `ROLE_MAP` + `STEP_INFO`
5. 前端 `ThinkingProcess.tsx` 的 `roleFromIntent` + `stores/chat.ts` 的 `currentRole`
6. `specs/` + `design/` 全部文档同步
7. `agents/safety.py` 的安全规则文案 + 关键词
8. `graph/router.py` 的 `route_after_entity` 的 `agent_map`（如果增减 Agent）
9. 重建 BM25 索引：改领域数据后需 `./start.sh seed` 重新生成 `data/bm25_index.pkl`

## ⭐ 后端端口是 18000，不是 8000

**曾经** `config.PORT` / `.env PORT` / `vite.config.ts` 代理 / `start.sh` 的
`BACKEND_PORT` 四处不一致（8000 vs 18000），而 `frontend/vite.config.ts` 的代理写死
`target: 'http://localhost:18000'`。`start.sh:76` 注明 8000 在 Windows/WSL2 上被 socket
权限锁，所以改用高位端口。**现已全部统一为 18000**，并由
`tests/test_backend_port_alignment.py` 守住这个不变式。

⚠️ **后果**：按 `config.PORT` 在 8000 起后端，**前端永远连不上**；而此时手工
`curl :8000` 一切正常 → 会得出"修好了"的错误结论。本项目真实踩过：连续几轮端到端
验证全部打在 8000 上的新进程，而用户实际使用的是 18000 上一个 **10 小时前启动的旧
进程**，修复完全没生效，用户看到的仍是旧报错。

**规矩**：
- 端到端验证必须走**浏览器真实路径** `localhost:3000/api/*`（经 vite 代理），
  不要直连后端端口——直连会绕过"前端到底连了谁"这个致命问题
- 改完先确认端口归谁：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime
- **SSE 里 `role` 排在 `step` 之前 = 旧代码**（当前实现先 step 后 role），
  这是判断"用户连的是不是新进程"最快的特征
- 重启后端：`python -m uvicorn app.main:app --host 0.0.0.0 --port 18000`

## 排查线索（本机实测踩过的坑）

- ⭐ **"我修好了"可能完全无效 —— 先确认用户连的是不是新进程**：见上文「后端端口是 18000」。本项目连续几轮端到端验证全部打在 8000 上，而用户连的是 18000 上一个 10 小时前的旧进程。**判别**：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime；SSE 里 `role` 排在 `step` 之前 = 旧代码
- **端口不一致时横幅会骗人**：`uvicorn --port X` 绕过 settings。启动横幅现印**实际绑定端口**，不一致会告警（`main.py` lifespan）
- **端到端验证必须走浏览器真实路径** `localhost:3000/api`，不要直连后端端口——直连会绕过"前端到底连了谁"这个致命问题
- **检索返回 0 条 / 答案没有依据**：先分层计时，别一上来怀疑 LLM。**seed 打印成功不代表检索能读到**（见约定 #14.1，本项目踩过 Milvus 缺索引 / BM25 写 A 读 B / 配置字段不存在三个坑）。修完务必跑一次真实 `hybrid_retrieve` 看 `merged` 是否非空
- 正常延迟基线：意图 ~1-2s，检索（模型已加载）~400ms，检索首次 ~25s（模型加载）。**单次 28 秒且五路全 0** = 依赖故障，不是慢
- **`entities` 返回 `linked=False` 但无报错**：可能是 Neo4j 不可达（每次重试 24~30s），日志里搜 `耗时异常` / `Neo4j`
- **`extensions` 表可能积累重复行**：`list_enabled()` 已按 name 去重（取最近修改过的那条），但数据层建议定期清理
- **重排降级**：日志搜 `重排服务不可用, 保持 RRF 顺序`。本机若报 `FlagEmbedding` 缺失属正常（会自动回退 CrossEncoder）；若报连接被拒说明仍在走废弃的 HTTP 路径
