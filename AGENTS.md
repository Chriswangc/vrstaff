# VRstaff — 企业知识库智能助手

## 项目概述

基于 SDD（Specification-Driven Development）方法论构建的企业内部知识库智能助手 Demo。9 个 Agent 通过 LangGraph StateGraph 编排，三路混合检索（向量 + BM25 召回 → RRF 融合 → 重排 → 图谱补充，Neo4j + ChromaDB + Infinity），4 条安全合规规则，48 条黄金评估集。支持文档导入（PDF/DOCX/MD/TXT → 分块向量化 + LLM 实体抽取入图谱）与 G6 知识图谱可视化。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）
├── design/           # SDD 设计（架构/图谱Schema/API）
├── backend/
│   ├── app/
│   │   ├── agents/     # 9 个 Agent（意图/实体/知识/业务/故障/工单/安全/融合/闲聊）
│   │   ├── graph/      # LangGraph State + 条件路由
│   │   ├── kg/         # Neo4j Schema/建图/查询
│   │   ├── retrieval/  # ChromaDB/BM25/Reranker/EntityLink/Text2Cypher/GraphRAG
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 对话 + 对话历史 + 反馈 + 文档(documents)/图谱(graph)/首页大盘(dashboard)
│   │   ├── evaluation/ # 4 层评估 + Runner
│   │   └── utils/      # LLM 封装 + Infinity 嵌入/重排客户端 + 敏感信息脱敏
│   ├── data/mock/      # 企业知识库数据（系统20/FAQ38/错误码15/制度10）
│   ├── data/seed_data.py  # 一键导入 Neo4j + ChromaDB
│   └── tests/
├── frontend/src/     # React 18 + Ant Design 5 + @ant-design/charts + Zustand + TypeScript
├── docker/           # docker-compose.yml（Neo4j + Infinity）
└── start.sh          # 一键启动脚本
```

> 注：React 组件在 `frontend/src/components/*.tsx`，store 在 `frontend/src/stores/*.ts` (Zustand)。

## 常用命令

```bash
./start.sh                    # 启动全部（Neo4j → 模型下载(首次) → Infinity → seed → 后端 + 前端）
./start.sh stop               # 停止全部
./start.sh status             # 查看运行状态
./start.sh logs backend       # 跟踪后端日志（frontend 同理）
./start.sh seed               # 强制重新导入知识图谱 + 向量数据 + BM25 索引

# 手动后端
cd backend && python -m app.main

# 手动前端
cd frontend && npm run dev

# 评估
cd backend && python -m app.evaluation.runner --dry-run   # 只验结构
cd backend && python -m app.evaluation.runner --limit 5    # 快速冒烟

# 测试
cd backend && pytest tests/

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，从 ModelScope；start.sh 自动处理）
cd backend && python scripts/download_models.py
```

## 架构边界

- **四层架构**: Frontend (React SSE) → API (FastAPI) → Agent (LangGraph) → Data (Neo4j + ChromaDB + Infinity + SQLite)
- **多视图前端**（无路由，App.tsx 内 Sider 顶部图标切换，默认进首页大盘）: 首页大盘（DashboardView，7 模块数据可视化）/ 对话（SSE 流式）/ 知识库（DocumentManager 文档导入管理）/ 图谱（GraphView，G6 v5 力导向图）/ 拓展（ExtensionManager）/ 管理（admin only，Tabs 复用用户/团队/角色）
- **首页大盘 7 模块**（`backend/app/api/dashboard.py` 单端点聚合）: KPI 卡行 / 近 30 天提问趋势折线 / 提问热点 Top10 关键词条形 / 高频问题 Top5 列表 / 图谱 label 分布环图 / 文档概览（格式条形+最近导入表）/ FAQ 分类环图。热点关键词用 jieba 离线聚合 `messages.role='user'`（零 LLM 成本），Neo4j/ChromaDB 失败优雅降级 0/[]。
- **6 意图分类**: knowledge / business / troubleshoot / claim / transfer / general
- **6 客服角色**: 知识管家（知）/ 业务专家（业）/ IT工程师（技）/ 工单专员（单）/ 接线员（线）/ 小助手（助）
- **意图→Agent 路由** (`graph/router.py`): 4 个业务 Agent → 强制收敛到 Safety → Fusion；闲聊跳过 Safety
- **领域无关的管线**: LangGraph 编排、GraphRAG 检索、安全层规则引擎、评估框架不随领域变化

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

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：必须配置 `DEEPSEEK_API_KEY`
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:7687，neo4j/password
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
