# VRstaff — 企业知识库智能助手

基于 SDD（Specification-Driven Development）方法论构建的**企业内部知识库**智能助手 Agent 系统。面向公司内部技术团队，聚焦三大高频需求：**系统故障排查**（错误码 / 排查步骤 / 应急预案）、**业务流程了解**（订单支付 / 权限申请 / 灰度发布）、**工单服务**（提交 / 进度 / 时效）。

> 本项目是一个**学习型 Agent 应用全栈参考实现**：多 Agent 编排、GraphRAG 三路混合检索、LLM 流式输出、安全合规规则引擎、评估门禁，所有模块均带中文设计注释。骨架（~80% 代码）可复用至任意垂直领域，只需替换领域数据与 Prompt。

---

## 一、技术栈架构

### 1.1 四层架构总览

```
┌───────────────────────────────────────────────────────────┐
│  Frontend     React 18 + Ant Design 5 + Zustand + Vite    │
│               SSE 流式对话 · 思考过程时间线 · 多角色徽章     │
├───────────────────────────────────────────────────────────┤
│  API Layer    FastAPI + Uvicorn                            │
│               POST /api/chat (SSE) · 对话历史 · 反馈        │
├───────────────────────────────────────────────────────────┤
│  Agent Layer  LangGraph StateGraph（9 Agent）              │
│               意图识别 → 6 路条件路由 → 安全强制收敛 → 融合  │
├───────────────────────────────────────────────────────────┤
│  Data Layer                                                │
│  ├─ Infinity (Docker)   bge-m3 嵌入 + bge-reranker 重排    │
│  ├─ ChromaDB (嵌入式)   faqs 集合 + documents 集合（导入）   │
│  ├─ BM25 (进程内)       rank_bm25 + jieba 关键词检索        │
│  ├─ Neo4j (Docker)      知识图谱 8 节点 / 12 关系           │
│  └─ SQLite (本地文件)    对话历史                           │
└───────────────────────────────────────────────────────────┘
```

### 1.2 三路混合检索流水线（GraphRAG 升级版）

```
用户问题
   ├─ 向量召回: Infinity(bge-m3) → ChromaDB 语义检索 top-10
   ├─ BM25 召回: jieba 分词 → rank_bm25 关键词匹配 top-10
   │        ↓
   │   RRF 融合 (Reciprocal Rank Fusion, k=60) → top-10
   │        ↓
   │   重排: Infinity(bge-reranker cross-encoder) → top-5
   │        ↓
   └─ 图谱补充: Neo4j 邻居关系扩展（去重追加）
             ↓
        LLM 上下文 → DeepSeek 生成回答
```

**为什么三路？** 向量管"意思像"（网关≈gateway）、BM25 管"字面命中"（错误码 ERR-SYS5001）、图谱管"关系推理"（支付网关→HAS_FEATURE→支付回调）。三者互补，覆盖各类 query 类型。

**优雅降级**：任一路故障不中断——Infinity 挂了走纯 BM25、重排挂了保持 RRF 顺序、图谱挂了跳过补充。

### 1.3 Agent 编排（9 Agent / 6 意图）

```
意图识别 (IntentRecognition)
   ├─ knowledge  → 知识管家 → ┐
   ├─ business   → 业务专家 → │
   ├─ troubleshoot → IT工程师 → ├─ 全部强制收敛 → 安全审核 → 答案融合
   ├─ claim      → 工单专员 → ┘       (纯规则引擎)    (统一输出)
   ├─ transfer   → 直接融合（转人工确认）
   └─ general    → 小助手 → 融合（跳过安全检查）
```

### 1.4 安全合规规则引擎（4 条，纯规则非 LLM）

| 规则 | 触发条件 | 动作 |
|------|---------|------|
| 信息声明 | 所有业务回答 | 追加"以最新技术文档为准" |
| 工单时效 | claim 意图 | 追加 P1 4h / P2 8h / 普通 2 工作日 |
| 敏感信息脱敏 | 手机号/身份证/银行卡 | 正则打码（如 138\*\*\*\*5678） |
| 保密提示 | 内部系统/架构/密钥等关键词 | 追加"内部资料不得外传" |

### 1.5 技术栈清单

| 层级 | 技术 | 选型理由 |
|------|------|---------|
| 前端 | React 18 + TypeScript + Vite | 组件生态成熟，类型安全 |
| UI 组件库 | Ant Design 5 | 国内企业最主流 |
| 状态管理 | Zustand | 轻量无样板代码，hook 风格 |
| 后端 | Python 3.11 + FastAPI | 异步高性能，原生 SSE |
| Agent 编排 | LangGraph StateGraph | 条件路由 + 强制收敛点 |
| LLM | DeepSeek API | 便宜、中文好、OpenAI 兼容 |
| 嵌入模型 | BGE-M3（1024 维） | 中文 SOTA，开源免费 |
| 重排模型 | BGE-reranker-v2-m3 | cross-encoder 精排 |
| 模型服务 | Infinity（Docker） | 一容器托管嵌入+重排，OpenAI 兼容 API |
| 向量库 | ChromaDB（嵌入式） | 零配置，pip 即用 |
| 关键词检索 | rank_bm25 + jieba | 纯 CPU 词法算法，<1ms 查询 |
| 文档解析 | pypdf + python-docx | 文档导入的 PDF/DOCX 文本提取，零系统依赖 |
| 图可视化 | AntV G6 v5（d3-force）| 力导向图渲染，节点交互开箱即用 |
| 图数据库 | Neo4j 5.x（Docker） | 知识图谱标准选型 |
| 持久化 | SQLite | 对话历史零配置 |
| 评估 | RAGAS + 48 条金标集 | 4 层自动化评估 + CI 门禁 |

---

## 二、主要功能

### 2.1 六大对话场景（多角色客服）

| 场景 | 意图 | 客服角色 | 典型问法 |
|------|------|---------|---------|
| 知识查询 | knowledge | 知识管家（知）| "支付网关有哪些核心功能？" |
| 业务流程 | business | 业务专家（业）| "订单支付流程是怎样的？" |
| 故障排查 | troubleshoot | IT工程师（技）| "支付网关报 ERR-SYS5001 怎么处理？" |
| 工单服务 | claim | 工单专员（单）| "工单 TKT-2024001 处理得怎么样了？" |
| 转人工 | transfer | 接线员（线）| "转人工" |
| 闲聊 | general | 小助手（助）| "你好" |

**角色动态切换**：意图识别后自动路由到对应角色，顶部栏和消息气泡实时显示当前服务角色（徽章 + 角色名 + 品牌色）。

### 2.2 思考过程可视化

回答生成前，实时展示 Agent 管线各步骤执行进度：

```
✓ 意图识别    → IT工程师
✓ 信息提取    → 支付网关、ERR-SYS5001
✓ 故障匹配    → 3 条结果
✓ 安全审核    → 已添加声明
⟳ 组织回复...
```

每步附带结果数据（意图→角色、抽取实体、检索条数），思考中自动展开、完成后自动折叠（可手动展开回顾）。

### 2.3 流式对话体验

- SSE（Server-Sent Events）逐 token 推送，打字机效果
- Markdown 渲染（表格/代码块/列表，remark-gfm）
- 对话历史侧边栏，刷新不丢（SQLite 持久化 + 按需加载）

### 2.4 企业级知识库数据

| 数据 | 数量 | 内容 |
|------|------|------|
| 内部系统 | 20 | 订单中心/支付网关/用户中心/消息队列/CI-CD 等 |
| FAQ | 38 | 故障排查 16 / 业务流程 14 / 工单 8 |
| 错误码 | 15 | ERR-AUTH/API/DB/NET/SYS 五族 |
| 运维制度 | 10 | 发布管理/值班/应急预案/权限流程等 |
| 图谱关系 | 53+ | 产品↔功能↔错误码↔FAQ↔制度↔团队 |

### 2.5 评估门禁（SDD 质量保障）

48 条黄金评估集 × 4 层自动化评估：

| 层级 | 方法 | 门禁指标 |
|------|------|---------|
| L1 规则 | 硬编码检查 | 信息声明覆盖率 = 100%（一票否决）|
| L2 参考 | 精确匹配 | 意图准确率 ≥ 95% |
| L3 RAGAS | RAG 框架 | 忠实度 / 相关性 / 召回率 |
| L4 LLM Judge | LLM 评分 | 综合得分 ≥ 0.85 |

```bash
cd backend
python -m app.evaluation.runner --dry-run   # 只验结构
python -m app.evaluation.runner --limit 5   # 快速冒烟
python -m app.evaluation.runner             # 全量评估（CI 门禁）
```

### 2.6 文档导入

上传 PDF / DOCX / MD / TXT 文档（≤20MB），一条流水线自动沉淀为可检索知识：

```
上传 → 解析 → 分块 → 向量化入 ChromaDB（全部块）
                         ↓
              LLM 实体抽取（前 8 块）→ Neo4j 图谱写入
                         ↓
                    BM25 索引重建
```

- 导入后即可在对话中被向量 / BM25 检索，来源标记"导入文档"
- 图谱新增 Document 节点 + MENTIONS 关系，实体按 name+label 融合
- 同名文档重复导入自动幂等（先删旧再导新）
- LLM 抽取失败自动降级为"仅向量化"（status=partial），导入不中断

### 2.7 知识图谱可视化

- AntV G6 v5 力导向图展示全图谱（节点上限 300），9 类节点彩色图例（Document 为粉色）
- 点击节点弹出抽屉：节点属性 + 出边/入边邻居列表
- 一键适应画布 / 刷新；随文档导入图谱实时"长"出新节点

---

## 三、启动方式

### 前置要求

| 依赖 | 版本 | 用途 |
|------|------|------|
| Docker Desktop | 任意近期版本 | Neo4j + Infinity 容器 |
| Git for Windows | 任意（Windows 必需）| 运行 start.sh |
| Python | 3.11+ | 后端 |
| Node.js | 18+ | 前端 |
| 磁盘空间 | ~10GB | 模型 4.5GB + 镜像 14GB |

**首次启动耗时预估**：模型下载 ~10 分钟 + 镜像拉取 ~10 分钟 + 依赖安装 ~5 分钟 ≈ **25-30 分钟**（仅首次，之后 <2 分钟）。

### 方式一：一键启动（推荐）

```bash
# Git Bash 中运行（Windows 可直接双击 start.bat）
./start.sh
```

自动完成：环境检查 → Neo4j 容器 → 模型下载（首次，ModelScope，自动跳过已下载）→ Infinity 容器（跳过预热，90 秒就绪）→ Python venv + 依赖（清华源）→ 数据导入（已导过自动跳过）→ 后端 → 前端。

```bash
./start.sh stop           # 停止全部
./start.sh status         # 查看运行状态
./start.sh logs backend   # 跟踪后端日志（frontend/infinity 同理）
./start.sh seed           # 重新导入图谱+向量+BM25 索引
```

### 方式二：手动分步启动

```bash
# 1. 配置
cp backend/.env.example backend/.env
# 编辑 .env 填入 DEEPSEEK_API_KEY（必填）

# 2. 下载模型（首次，~4.5GB，ModelScope）
cd backend && python scripts/download_models.py

# 3. 启动容器（Neo4j + Infinity）
cd ../docker && docker-compose up -d

# 4. 安装后端依赖 + 导入数据
cd ../backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.venv/Scripts/python -m data.seed_data

# 5. 启动后端
.venv/Scripts/python -m app.main

# 6. 启动前端（新终端）
cd ../frontend && npm install && npm run dev
```

### 访问入口

| 服务 | 地址 |
|------|------|
| 前端对话界面 | http://localhost:3000 |
| 后端 API | http://localhost:8000/api/health |
| Neo4j 浏览器 | http://localhost:7474（neo4j/password）|
| Infinity 嵌入/重排 | http://localhost:7997/health |

### 常见问题（Windows）

| 问题 | 原因与解决 |
|------|-----------|
| start.bat 双击闪退 | 已修复（纯 ASCII + 显式定位 Git Bash）。若仍无反应，检查是否安装 Git for Windows |
| docker pull 报 credentials 错误 | start.sh 已内置绕过（临时 DOCKER_CONFIG 剥离 credsStore）|
| Infinity 健康检查等很久 | 已加 `--no-model-warmup`，90 秒就绪；CPU 首次加载权重仍需 ~1 分钟 |
| pip 安装慢/失败 | 默认已用清华源；可设 `PIP_INDEX_URL` 环境变量覆盖 |
| requirements.txt 编码报错 | 已改纯 ASCII（Windows pip 按 GBK 读 requirements）|

---

## 四、项目结构

```
VRstaff/
├── start.sh / start.bat    # 一键启动（Windows 双击 start.bat）
├── specs/                  # SDD 规约（需求 / Agent / 安全 / 登录与文档权限 / 48 条金标集）
├── design/                 # SDD 设计（架构 / 知识图谱 Schema / API）
├── models/                 # bge-m3 + bge-reranker（首次下载生成）
├── backend/
│   ├── app/
│   │   ├── agents/         # 9 个 Agent（单文件单职责）
│   │   ├── graph/          # LangGraph State + 6 路条件路由
│   │   ├── kg/             # Neo4j Schema / 建图 / 查询模板
│   │   ├── retrieval/      # 三路混合检索（graph_rag/bm25/reranker/chroma_store）
│   │   ├── ingestion/      # 文档导入流水线（解析/分块/向量化/LLM 实体抽取）
│   │   ├── api/            # FastAPI SSE 对话 + 对话历史 + 文档/图谱 API
│   │   ├── evaluation/     # 4 层评估 + Runner
│   │   └── utils/          # LLM 封装 / Infinity 客户端 / 脱敏
│   ├── data/mock/          # 领域数据（20 系统 / 38 FAQ / 15 错误码 / 10 制度）
│   ├── data/seed_data.py   # 一键导入 Neo4j + ChromaDB + BM25
│   ├── scripts/download_models.py
│   └── tests/              # RRF/BM25/安全规则单测
├── frontend/
│   └── src/
│       ├── components/     # 8 个 React 组件（含 DocumentManager / GraphView）
│       ├── stores/         # Zustand（chat / conversation / documents）
│       └── api/            # fetch 封装（chat / documents / graph）
└── docker/docker-compose.yml  # Neo4j + Infinity + backend + frontend
```

---

## 五、开发建议

### 5.1 换领域（骨架复用）

管线机制（LangGraph 编排 / 检索 / 安全层 / 评估框架）领域无关，换领域只需 8 步（详见 `AGENTS.md` 的 Checklist）：

1. 替换 `data/mock/*.json` 四个数据文件
2. 重写 `data/seed_data.py` 的实体与关系
3. 改 `agents/*.py` 的 Prompt 文案（角色名 + few-shot 示例）
4. 改 `api/chat.py` 的 `ROLE_MAP` + `STEP_INFO`
5. 同步前端 `ThinkingProcess.tsx` + `stores/chat.ts` 角色映射（**三处必须一致**）
6. 改 `agents/safety.py` 安全规则文案与关键词
7. 如增减意图：改 `graph/router.py` 的 `agent_map`
8. 重跑 `./start.sh seed` 重建图谱 + 向量 + BM25 索引

### 5.2 关键约定（改代码前必读）

| 约定 | 说明 |
|------|------|
| 角色名三处同步 | `chat.py ROLE_MAP` ↔ `ThinkingProcess.tsx` ↔ `stores/chat.ts` |
| seed 关系字符串精确匹配 | relations 引用的 FAQ question / 系统名必须与 mock JSON 完全一致 |
| Neo4j 驱动是进程单例 | `get_neo4j_driver()` 全局复用，检索路径**不可** close() |
| Infinity 客户端无状态 | 纯 HTTP 调用，天然线程安全 |
| Zustand 闭包陷阱 | `create()` 后必须 `getState()` 重读，旧快照是脏的 |
| 中文注释规范 | 每个模块顶部 docstring 说明"为什么这样设计" |

### 5.3 本地开发工作流

```bash
# 后端热重载开发（改 Python 代码自动重启）
cd backend && .venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

# 前端 vite 热更新（改 tsx 代码浏览器自动刷新）
cd frontend && npm run dev

# 跑单测（纯逻辑，不需要 Docker/模型）
cd backend && .venv/Scripts/python -m pytest tests/ -v

# 看知识图谱（Neo4j 浏览器执行）
MATCH (n:Product)-[r:HAS_FEATURE]->(f:Feature) RETURN n, r, f LIMIT 50
```

### 5.4 性能调优方向

| 瓶颈 | 现状（CPU）| 优化方向 |
|------|-----------|---------|
| 嵌入吞吐 | ~19 条/秒 | Infinity 加 `--device cuda`（有 GPU 时自动启用）|
| 重排延迟 | 数百 ms/批 | 同上；或降低召回候选数 |
| LLM 延迟 | DeepSeek API 网络 | 流式已缓解体感；可换本地 vLLM |
| 首次启动 | 模型加载 ~1 分钟 | 保持容器常驻（`restart: unless-stopped` 已配）|

### 5.5 深入阅读顺序（学习路径）

1. `specs/agents-spec.md` — 9 Agent 职责与路由设计
2. `specs/auth-permissions-spec.md` — 登录与文档权限规约（细粒度 RBAC + 检索侧推过滤 + 审计）
3. `backend/app/graph/router.py` — LangGraph 编排核心（120 行看懂全流程）
4. `backend/app/retrieval/graph_rag.py` — 三路混合检索 + RRF + 降级
5. `backend/app/agents/safety.py` — 纯规则安全引擎（为什么不用 LLM 做安全）
6. `backend/app/api/chat.py` — SSE 流式 + 思考步骤推送
7. `frontend/src/stores/chat.ts` — Zustand SSE 消费
8. `design/architecture.md` — 端到端数据流走读

---

## License

MIT（仅供学习参考）