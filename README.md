# VRstaff — 保险智能客服 Agent 系统

基于 SDD（Specification-Driven Development）方法论构建的**保险垂类**智能客服 Agent 系统 Demo。覆盖重疾 / 医疗 / 意外 / 寿险 / 年金 / 万能六大险种及理赔全流程。

## 核心架构

```
用户 → Vue3 前端 (SSE) → FastAPI → LangGraph (10 Agent) → GraphRAG (Neo4j + ChromaDB) → DeepSeek LLM
```

- **7 大意图**：产品咨询 / 系统故障 / 保单服务 / 条款咨询 / 理赔服务（新增）/ 转人工 / 闲聊
- **8 类知识节点 × 12 种关系**：保险产品、保障责任、投保限制、保费、保险条款、错误码、FAQ、部门（共 85 条领域数据：20 产品 / 38 FAQ / 15 错误码 / 10 条款）
- **4 条安全规则**：保险合同声明 + 理赔时效提示 + 敏感信息脱敏 + 投资风险提示（纯规则引擎，100% 覆盖）

## 7 大核心场景

| 场景 | 意图 | 客服角色 | 典型问法 |
|------|------|---------|---------|
| 产品咨询 | product | 保险销售（销） | "康宁终身重疾险保哪些病？" |
| 系统故障 | troubleshoot | IT支持（技） | "投保提示 ERR-I1001 怎么办？" |
| 保单服务 | order | 保单员（单） | "如何变更受益人？" |
| 条款咨询 | policy | 法务（法） | "犹豫期内退保能退多少钱？" |
| 理赔服务 | claim | 理赔员（赔） | "重疾理赔需要什么材料？" |
| 转人工 | transfer | 接线员（线） | "转人工" |
| 闲聊 | general | 机器人（机） | "你好" |

## 快速开始

### 方式一：一键启动（推荐）

```bash
# Git Bash 中运行（Windows 也可双击 start.bat）
./start.sh
```

脚本会自动完成：环境检查 → Neo4j 容器启动 → 依赖安装 → 数据导入（已导过自动跳过）→ 后端 → 前端。

其他子命令：

```bash
./start.sh stop           # 停止全部服务
./start.sh status         # 查看运行状态
./start.sh logs backend   # 跟踪后端日志（frontend 同理）
./start.sh seed           # 强制重新导入知识图谱 + 向量数据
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

### 3. 访问

- 前端: http://localhost:3000
- 后端 API: http://localhost:8000
- Neo4j 浏览器: http://localhost:7474 (neo4j/password)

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
├── backend/            # Python 后端 (FastAPI + LangGraph，10 Agent)
│   ├── app/agents/     #   意图/实体/产品/故障/保单/条款/理赔/安全/融合/闲聊
│   └── data/mock/      #   保险领域数据（产品/FAQ/错误码/条款）
├── frontend/           # Vue3 前端（思考链路 + 角色徽标）
└── docker/             # Docker Compose 配置
```

## 技术栈

| 层级 | 技术 |
|------|------|
| LLM | DeepSeek API |
| Agent 编排 | LangGraph（StateGraph，10 Agent） |
| 向量数据库 | ChromaDB |
| 图数据库 | Neo4j |
| 嵌入模型 | BGE-M3 |
| 后端 | FastAPI + Python |
| 前端 | Vue3 + Element Plus |
| 评估 | RAGAS + 金标集（57 用例 / 7 场景） |
