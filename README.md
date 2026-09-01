# VRstaff — 企业知识库智能助手

基于 SDD（Specification-Driven Development）方法论构建的**企业内部知识库**智能助手 Agent 系统 Demo。面向公司内部技术团队，聚焦三大高频需求：**系统故障排查**（错误码 / 排查步骤 / 应急预案）、**业务流程了解**（订单支付 / 权限申请 / 灰度发布）、**工单服务**（提交 / 进度 / 时效）。

## 核心架构

```
用户 → React 前端 (SSE) → FastAPI → LangGraph (9 Agent) → GraphRAG (向量+BM25→RRF融合→重排→图谱, Neo4j+ChromaDB+Infinity) → DeepSeek LLM
```

- **6 大意图**：知识查询 / 业务流程 / 故障排查 / 工单服务 / 转人工 / 闲聊
- **8 类知识节点 × 12 种关系**：内部系统、系统功能、系统限制、SLA 等级、运维制度、错误码、FAQ、技术团队（共 83 条领域数据：20 系统 / 38 FAQ / 15 错误码 / 10 制度）
- **4 条安全规则**：信息声明 + 工单时效提示 + 敏感信息脱敏 + 保密提示（纯规则引擎，100% 覆盖）

## 6 大核心场景

| 场景 | 意图 | 客服角色 | 典型问法 |
|------|------|---------|---------|
| 知识查询 | knowledge | 知识管家（知） | "支付网关有哪些核心功能？" |
| 业务流程 | business | 业务专家（业） | "订单支付流程是怎样的？" |
| 故障排查 | troubleshoot | IT工程师（技） | "支付网关报 ERR-SYS5001 怎么处理？" |
| 工单服务 | claim | 工单专员（单） | "工单 TKT-2024001 处理得怎么样了？" |
| 转人工 | transfer | 接线员（线） | "转人工" |
| 闲聊 | general | 小助手（助） | "你好" |

## 快速开始

### 方式一：一键启动（推荐）

```bash
# Git Bash 中运行（Windows 也可双击 start.bat）
./start.sh
```

脚本会自动完成：环境检查 → Neo4j 容器启动 → 模型下载（首次，bge-m3 + bge-reranker 约 4.5GB，从 ModelScope 拉取）→ Infinity 容器启动（嵌入/重排服务）→ 依赖安装 → 数据导入（已导过自动跳过）→ 后端 → 前端。

> **注意**：首次运行需下载模型（bge-m3 + bge-reranker，约 4.5GB，从 ModelScope），`start.sh` 自动处理，仅需等待一次。

其他子命令：

```bash
./start.sh stop           # 停止全部服务
./start.sh status         # 查看运行状态
./start.sh logs backend   # 跟踪后端日志（frontend 同理）
./start.sh seed           # 强制重新导入知识图谱 + 向量数据 + BM25 索引
```

### 方式二：手动分步启动

#### 1. 配置环境

```bash
cp backend/.env.example backend/.env
# 编辑 .env 填入你的 DEEPSEEK_API_KEY
```

#### 2. 启动服务

```bash
cd docker
docker-compose up -d
```

启动 Neo4j（图谱数据库）与 Infinity（嵌入/重排服务，端口 7997，托管 bge-m3 + bge-reranker-v2-m3，模型需先下载到 `models/` 目录，可用 `python backend/scripts/download_models.py`）。

### 3. 访问

- 前端: http://localhost:3000
- 后端 API: http://localhost:8000
- Neo4j 浏览器: http://localhost:7474 (neo4j/password)
- Infinity (嵌入/重排): http://localhost:7997

## 本地开发

### 后端

```bash
cd backend
pip install -r requirements.txt
python -m app.main
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

## 项目结构

```
VRstaff/
├── specs/              # 规约文档（需求 / Agent / 安全 / 评估金标集）
├── design/             # 设计文档（架构 / 知识图谱 / API）
├── backend/            # Python 后端 (FastAPI + LangGraph，9 Agent)
│   ├── app/agents/     #   意图/实体/知识/业务/故障/工单/安全/融合/闲聊
│   └── data/mock/      #   企业知识库数据（系统/FAQ/错误码/制度）
├── frontend/           # React 前端（思考链路 + 角色徽标）
└── docker/             # Docker Compose 配置
```

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | React 18 + Ant Design 5 + Zustand + TypeScript + Vite |
| 后端 | Python + FastAPI |
| Agent 编排 | LangGraph（StateGraph，9 Agent） |
| 向量数据库 | ChromaDB |
| 图数据库 | Neo4j |
| 嵌入模型 | BGE-M3 via **Infinity**（Docker，OpenAI 兼容 HTTP `/embeddings`） |
| 重排模型 | BGE-reranker-v2-m3 via Infinity（`/rerank`） |
| 关键词检索 | BM25: rank_bm25 + jieba（进程内） |
| LLM | DeepSeek API |
| 评估 | RAGAS + 金标集（48 用例 / 6 场景） |
