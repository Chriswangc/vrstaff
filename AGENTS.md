# VRstaff — 企业知识库智能助手

## 项目概述

基于 SDD（Specification-Driven Development）方法论构建的企业内部知识库智能助手 Demo。**LangGraph 1.x Supervisor 多智能体编排**：LLM 通过 bind_tools 语义调度 4 个专业 subagent（静态意图映射仅作降级），safety 合规层强制收敛；多轮记忆由 AsyncSqliteSaver checkpointer 承载（thread_id=conversation_id）；故障诊断带 interrupt() 真 human-in-the-loop。五路混合检索（向量 + BM25 + 知识图谱 + WeKnora + MCP 扩展源 → RRF 融合 → 重排），MCP 双身份（检索源 + agent 工具源，动态 tools/list 发现）。自建轻量 trace 可观测（节点/LLM/工具 span 入 SQLite）+ sources 引用溯源。支持文档导入与 G6 知识图谱可视化。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）
├── design/           # SDD 设计（架构/图谱Schema/API）
├── docs/interview/   # ⭐ 面试作战手册 + 5 篇考点深讲（README.md 是入口）
├── backend/
│   ├── app/
│   │   ├── agents/     # 9 个 Agent + tools/registry.py（统一工具注册中心: builtin + MCP）
│   │   ├── graph/      # supervisor.py（LLM 调度 + 诊断 interrupt 门）+ router.py（AsyncSqliteSaver 单例）
│   │   ├── kg/         # Neo4j Schema/建图/查询
│   │   ├── retrieval/  # Milvus/BM25/Reranker/EntityLink/Text2Cypher/GraphRAG + mcp_client（工具发现/适配）
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 真流式对话 + traces（可观测查询）+ 文档/图谱/大盘
│   │   ├── observability/ # ⭐ 自建 trace: TraceCallbackHandler + agent_traces 表（FinOps）
│   │   ├── auth/       # JWT 认证（jwt_handler/password/providers/user_repo）
│   │   ├── permissions/ # 权限执行（checker.py 检查 + retrieval_filter.py 检索层过滤）
│   │   ├── evaluation/ # 4 层评估 + Runner（CI 门禁）
│   │   ├── learn/      # L1-L4 教学模块（_common + l1_langchain_basics ... l4_advanced）
│   │   └── utils/      # LLM 封装(streaming=True) + 嵌入/重排客户端 + 脱敏 + logging_config(structlog)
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
./start.sh                    # 启动全部（Neo4j → 模型下载(首次) → Infinity → seed → 后端 + 前端）
./start.bat                   # Windows 下等价入口（cmd 双击或命令行调用）
./start.sh stop               # 停止全部
./start.sh status             # 查看运行状态
./start.sh logs backend       # 跟踪后端日志（frontend 同理）
./start.sh seed               # 强制重新导入知识图谱 + 向量数据 + BM25 索引

# Makefile 封装（等价于上述 + 以下）
make test                     # 全部测试（L0 + L1-L4）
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
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产
   9-Agent 系统          LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent
   (参考对照)            Pydantic + Loader        Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测
```

- **L0**：9-Agent LangGraph + 混合检索 + 安全规则 + 文档导入 + 图谱 + 评测 + 前端(已生产可用,作为"工业代码对照")
- **L1-L4**：`backend/app/learn/l{1,2,3,4}_*/` 目录下，按 **seams 签字 → RED → GREEN → REFACTOR** TDD 流程实施
- **L 层依赖关系**：L4 引用 L3 工具节点；L3 引用 L2/L1 抽象；L2 引用 L1 Runnable；L0 独立于 L 层（不互相依赖）
- **每个 L 层独立可运行**：`python -m app.learn.lN_xx_xxx`
- **每个 L 层独立有测试**：`tests/learn_lN/test_*.py`，遵循"测试只测 public seam"原则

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

### 3. Neo4j 驱动是进程级单例；Infinity 客户端无状态

`kg/queries.py` 的 `get_neo4j_driver()` 返回全局单例。检索路径（`graph_rag.py`、`entity_linker.py`）中**不可** `close()` 驱动。Infinity 的嵌入/重排客户端（`utils/embedding_client.py`）是无状态 HTTP 调用，无需单例。`graph_rag.py` 中三路检索（向量/BM25/图谱）任一路径失败均优雅降级，不影响其余路径。

### 4. 安全层是纯规则引擎

`agents/safety.py` 不调用 LLM，4 条规则全部确定性：
1. 信息声明（所有业务回答："以最新技术文档和系统实际配置为准"）
2. 工单时效提示（claim 意图：P1 紧急 4h / P2 优先 8h / 标准 2 工作日）
3. 敏感信息脱敏（手机号/身份证/银行卡正则）
4. 保密提示（关键词触发：内部系统/架构设计/部署拓扑/IP地址/数据库配置/密钥/生产环境/内网）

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

### 12. 生产入口用 `get_graph_async()`；fake graph 判定用 isinstance

- 生产代码（chat.py / evaluation.runner）一律 `await get_graph_async()`（带 AsyncSqliteSaver）；同步 `get_graph()` 编译的图无 checkpointer，仅供测试
- `graph.astream_events` / `graph.checkpointer` 等能力探测**必须用 `isinstance(graph, CompiledStateGraph)`**——MagicMock 会自动生成任意属性（含预配置的 `__aiter__`，异步迭代静默返回空），hasattr 探测对测试替身永远为真且不报错
- agent 内部引用 collaborator 用**模块级名字**（如 supervisor.py 里的 `TroubleshootingAgent`），函数内延迟导入会让 monkeypatch 失效、测试打到真实 API

### 13. 工具注册中心（registry）是工具唯一来源

新增工具：`@tool` 定义后加入 `agents/tools/registry.py` 的 `builtin_tools()`；MCP 服务器的工具经 extensions 表配置后自动注册（命名空间 `mcp_{server}_{tool}`，同名冲突 builtin 优先）。agent 侧一律从 `get_registry()` 取工具子集，禁止散落硬编码工具列表。

### 14. 检索/trace 双降级纪律

`graph_rag` 五路检索、`mcp_tools_to_langchain`、`tracer.record_span` 全部"部分失败静默降级，整体不抛"——新增检索源或采集器必须遵守：**部分可用优于整体不可用，可观测故障不得反噬业务链路**。

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：必须配置 `DEEPSEEK_API_KEY`
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474），neo4j/password
- ChromaDB: 嵌入式，数据在 `backend/data/chroma_db/`
- SQLite: `backend/data/conversations.db`（零配置）
- LLM: DeepSeek API（兼容 OpenAI SDK），模型 `deepseek-chat`
- Embedding/Rerank: Infinity Docker 容器（端口 7997），托管 bge-m3 + bge-reranker-v2-m3；配置 `EMBEDDING_API_URL`/`RERANK_API_URL`（默认 localhost:7997），`EMBEDDING_MODEL_NAME`/`RERANK_MODEL_NAME`
- BM25 索引: 配置 `BM25_INDEX_PATH`（默认 `data/bm25_index.pkl`），进程内 rank_bm25 + jieba

## 技术栈

| 层级 | 技术 |
|------|------|
| LLM | DeepSeek API |
| Embedding | BGE-M3 via Infinity (Docker HTTP) |
| Reranker | BGE-reranker-v2-m3 via Infinity |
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
