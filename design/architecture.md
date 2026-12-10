# 四层架构设计（企业内部知识库）

## 整体架构

```
┌──────────────────────────────────────────────────────┐
│                   Frontend Layer                      │
│  React 18 + Ant Design 5 + Zustand + TypeScript      │
│  ├─ ChatWindow: 对话窗口 + 流式渲染                   │
│  ├─ Sidebar: 对话历史侧边栏                           │
│  ├─ ChatInput: 输入框 + 快捷键                        │
│  ├─ ThinkingProcess: 思考链路（角色徽标 知/业/技/单/线/助）│
│  └─ ComplianceNotice: 合规提示 + 转人工入口            │
│                                                       │
│  SSE 连接 ──→ /api/chat                                │
└──────────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────┐
│                    API Layer                          │
│  FastAPI + Uvicorn                                    │
│  ├─ /api/chat          SSE 流式对话                    │
│  ├─ /api/conversations 对话 CRUD                      │
│  ├─ /api/feedback      用户反馈                       │
│  └─ /api/health        健康检查                       │
│                                                       │
│  中间件：CORS + 异常处理 + 日志 + 敏感信息脱敏          │
└──────────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────┐
│                   Agent Layer                         │
│  LangGraph StateGraph（3 个节点图）                    │
│                                                       │
│  ┌─────────────────────────────────────────────────┐ │
│  │              Intent Recognition                  │ │
│  │            (6 意图: knowledge/business/          │ │
│  │             troubleshoot/claim/transfer/general) │ │
│  │                    │                             │ │
│  │     ┌──────────────┼──────────────┐              │ │
│  │     ▼              ▼              ▼              │ │
│  │ [业务分支]    [闲聊分支]    [转人工]               │ │
│  │     │              │              │              │ │
│  │     ▼              ▼              ▼              │ │
│  │ Entity Extract   General       Transfer          │ │
│  │     │             (小助手)      (接线员)          │ │
│  │     ▼                                             │ │
│  │ GraphRAG 检索                                     │ │
│  │     │                                             │ │
│  │     ├── Knowledge Q&A     （知识管家）            │ │
│  │     ├── Business Process  （业务专家）← 新增     │ │
│  │     ├── Troubleshooting   （IT工程师）            │ │
│  │     └── Claim Service     （工单专员）           │ │
│  │              │                                    │ │
│  │              ▼                                    │ │
│  │     Safety & Compliance ←── 强制收敛（4 条规则）   │ │
│  │              │                                    │ │
│  └──────────────┼────────────────────────────────────┘ │
│                 ▼                                      │
│          Answer Fusion                                 │
└──────────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────┐
│                    Data Layer                         │
│  ├─ Neo4j (Docker)    知识图谱  8 节点/12 关系/83 条数据│
│  │                    （20 系统/38 FAQ/15 错误码/10 制度）│
│  ├─ Infinity (Docker) 嵌入+重排  bge-m3 / bge-reranker  │
│  │                    OpenAI 兼容 HTTP  端口 7997      │
│  ├─ pgvector (PG 17)   向量索引  BGE-M3 1024 维 + HNSW      │
│  ├─ BM25 (进程内)     关键词检索  rank_bm25 + jieba    │
│  └─ PostgreSQL 17      业务表 + 向量表 + checkpointer 同库  │
└──────────────────────────────────────────────────────┘
```

---

## 各层职责

### Frontend Layer

**职责**：用户交互界面，负责消息展示、输入、流式渲染、思考链路可视化

**技术选型理由**：
- React 18 + Hooks：响应式数据流，适合聊天场景，生态成熟
- Ant Design 5 + @ant-design/x：企业级组件库 + AI 会话组件（Bubble.List / ThoughtChain / Conversations / Sender / Welcome / Prompts / XMarkdown / XStream）——AI 界面构成单元一律 X 组件优先（X-First），自建仅限白名单（TraceRail 拓扑轨道 / 员工头像等）
- Zustand：轻量状态管理，API 简洁，无样板代码，比 Redux 更适合中等复杂度应用
- TypeScript：类型安全，减少运行时错误
- Vite：极速 HMR，开发体验好

**主题与样式体系**（2026-10-06 样式重构 → 2026-10-21 浅色迁移 → 2026-10-26 品牌双主题，详见 `specs/brand-restyle-spec.md`）：
- **浅/深双主题**：品牌主色深青蓝 `#163A4A`（浅档）/`#2E5E78`（深档）；`styles/tokens.css` 双块（`:root` + `[data-theme="dark"]`，唯一真相源）→ `scripts/gen-tokens.mjs`（块级双解析）→ `theme/tokens.gen.ts`（`tokens`/`darkTokens` 双表）→ `main.tsx` 的 `buildThemeConfig(mode)` 工厂（defaultAlgorithm ⇄ darkAlgorithm）；`stores/theme.ts` 持久化 `vrstaff_theme` + `index.html` 首帧防闪烁。办公室卡通场景锁浅色（`--office-*` 无深色档）；代码/审计块双模式恒暗
- **canvas 主题跟随**：G6/G2 读不到 CSS var() —— 色板经 `useChartTheme()`/getter 订阅 theme store（模块级一次读取 = 切主题不跟随且不报错）
- **语义色**：`theme/semantic.ts` 是意图/任务状态/风险档（READ/WRITE/EXTERNAL/DESTRUCTIVE 四档专属色相 + 文字档）/动作结局等语义色的唯一映射点；状态徽标走 `SemanticTag.tsx`（基于 antd Tag 的受控封装，修复 var() 被反色的问题）
- **信息架构**（2026-10-26 三栏新架构）：TopNav 顶部全局导航（六页：总览/对话检索/任务编排/知识库/观测验收/审批中心 + 次级下拉 + 主题切换）+ StationRail 左侧工位栏（主管位 + 7 员工）+ 主画布 + MessageDock 右下浮动消息面板；`views.ts` 四槽位 `NavSlot = primary | secondary | station | programmatic`；六大页面实现在 `components/pages/`；演示数据一律带 `DemoBadge` 角标
- **样式层**：`styles/shell.css` 收全局外壳（TopNav/StationRail/MessageDock）的排版规则；内联样式正按视图逐个收进样式层
- **守卫测试**：`themeTokens.test.ts`（双主题形态 + 深色全覆盖 + 五纪律）、`tokenContrast.test.ts`（浅/深双档 WCAG AA）、`tokensGenSync.test.ts`（双表同步）、`themeToggle.test.tsx`（切换真翻转）、`viewsRegistry.test.ts`（NavSlot 模型）、`dagCanvas.test.tsx`（拓扑契约）、`demoBadgeGuard.test.tsx`、`x-first.test.ts`（X-First 防回退）

**核心组件**（`frontend/src/components/*.tsx`）：

| 组件 | 职责 |
|------|------|
| ChatWindow.tsx | 对话主区：`Bubble.List` 外壳（placement/variant/avatar/header/footer 槽位）+ 自建滚动钉底与 rAF 打字机缓冲；⚠️ Bubble `typing` 禁用（与自建缓冲双重打字机） |
| Sidebar.tsx | 会话历史：`Conversations` 组件（分组/activeKey/menu），menu 回调带 key null 守卫 |
| ThinkingProcess.tsx | 思考链路：static 模式用 `ThoughtChain` 外壳（StepDetail 富内容原样嵌入 content 节点）+ 5 个 deprecated 演示 mode 保留 |
| TraceRail.tsx | Agent 链路带（签名元素，自建）：拓扑轨道 + 展开态状态机（流式展开/完成收起/手动优先） |
| SemanticTag.tsx | 语义色徽标（基于 antd Tag 的受控封装） |
| CodeBlock.tsx | markdown 代码块容器 + 复制按钮（XMarkdown 自定义 pre 渲染） |

**状态管理**（`frontend/src/stores/*.ts`，Zustand）：

| Store | 职责 |
|-------|------|
| chat.ts | 当前对话、流式 token（rAF 缓冲）、角色徽标、安全合规标记、停止/错误横幅态 |
| conversation.ts | 对话历史列表、新建/切换/删除 |

---

### API Layer

**职责**：HTTP 接口层，连接前端与 Agent 管线

**技术选型理由**：
- FastAPI：Python 异步 Web 框架，原生支持 SSE（Server-Sent Events），性能好
- Uvicorn：ASGI 服务器，支持异步并发
- 单进程托管：FastAPI 同时服务 API 和前端静态文件，简化部署

**核心端点**：

| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/chat` | POST | 接收消息，通过 SSE 流式返回 Agent 回答 |
| `/api/conversations` | GET | 获取对话列表 |
| `/api/conversations` | POST | 新建对话 |
| `/api/conversations/{id}` | GET | 获取对话详情（含历史消息） |
| `/api/conversations/{id}` | DELETE | 删除对话 |
| `/api/feedback` | POST | 提交赞/踩反馈 |
| `/api/health` | GET | 健康检查（Neo4j + PostgreSQL 连通性） |

**SSE 数据格式**：
```
data: {"type": "token", "content": "支付"}
data: {"type": "token", "content": "网关"}
data: {"type": "token", "content": "报"}
...
data: {"type": "done", "conversation_id": "xxx"}
data: {"type": "safety", "disclaimer": true, "ticket_timeline": false, "sensitive_masked": false, "confidential_notice": true}
```

---

### Agent Layer

**职责**：智能问答核心，3 个节点图 通过 LangGraph 编排

**技术选型理由**：
- LangGraph：LangChain 生态的 Agent 编排框架，StateGraph 可以定义复杂的状态流转
- 为什么不是 LangChain 的 AgentExecutor？ — StateGraph 更灵活，可以定义任意节点间的条件路由，且支持强制收敛

**State 定义**（LangGraph 共享状态）：

```python
class AgentState(TypedDict):
    # 消息历史
    messages: List[BaseMessage]

    # 意图识别结果（6 类）
    intent: str  # knowledge | business | troubleshoot | claim | transfer | general

    # 实体抽取结果
    entities: List[dict]

    # GraphRAG 检索结果（三路混合检索: 向量+BM25+图谱 召回 → RRF 融合 → 重排 → 图谱补充）
    retrieval_results: dict  # {"vector_results": [...], "bm25_results": [...], "weknora_results": [...],
                               #  "graph_results": [...], "merged": [...], "context_text": "...",
                               #  "reranked": bool, "failed_paths": [...]}

    # 各 Agent 输出
    agent_outputs: dict  # {"knowledge": "...", "business": "...", "safety": "..."}

    # 安全标记（4 条规则）
    safety_checks: dict  # {"disclaimer_added", "ticket_timeline_added",
                          #  "sensitive_masked", "confidential_notice_added"}

    # 对话元信息
    conversation_id: str
    turn_count: int
    unresolved_count: int  # 连续未解决计数
```

**条件路由逻辑**：

```python
def route_after_intent(state: AgentState) -> str:
    intent = state["intent"]
    if intent == "general":
        return "general_conversation"
    elif intent == "transfer":
        return "transfer_handler"
    else:
        # knowledge/business/troubleshoot/claim 走业务分支
        return "entity_extraction"
```

---

### Data Layer

**职责**：持久化存储与检索

**三层存储**：

| 存储 | 技术 | 用途 |
|------|------|------|
| 知识图谱 | Neo4j (Docker) | 结构化知识：内部系统、系统功能、FAQ、错误码、运维制度、技术团队、系统限制、SLA 等级 |
| 嵌入+重排服务 | Infinity (Docker, 端口 7997) | bge-m3 向量化（OpenAI 兼容 `/embeddings`）+ bge-reranker-v2-m3 精排（`/rerank`），后端经 HTTP 调用 |
| 向量索引 | pgvector（PostgreSQL 17 扩展，**与业务表同库同实例**） | 语义检索：FAQ 和知识条目的向量化匹配（BGE-M3 1024 维）。表 `chunks` = `vector(1024)` + HNSW 索引；定位键 = `(pack_id, collection)` 两列。端口 = `app/retrieval/vector_store.py::PgVectorStore` |
| 关键词索引 | BM25 (进程内, rank_bm25 + jieba) | 关键词召回，中文分词，持久化 `data/bm25_index.pkl` |
| 业务数据 | PostgreSQL 17（容器 `vrstaff-postgres`，宿主端口 15432） | 对话记录 / traces / 任务域六表 / org_facts / LangGraph checkpointer；schema 唯一真相源 = **Alembic**（`backend/alembic/`），业务模块里没有 DDL |

**企业知识库领域数据规模（共 83 条）**：

| 数据类型 | 数量 | 示例 |
|---------|------|------|
| 内部系统（Product） | 20 | 订单中心、支付网关、用户中心、消息队列、配置中心、CI-CD 流水线 |
| 常见问题（FAQ） | 38 | 订单支付流程是怎样的、ERR-SYS5001 怎么处理、如何申请权限 |
| 错误码（ErrorCode） | 15 | ERR-SYS5001 支付网关超时、ERR-DB3002 连接池耗尽、ERR-AUTH1001 鉴权失败 |
| 运维制度（Policy） | 10 | 发布管理制度、值班制度、应急预案、权限申请流程 |

**为什么向量索引用 pgvector（而不是独立向量库）？**
- ⭐ **切片 5 起向量库与业务库合并成**一个** PostgreSQL 17 实例**：业务表 + 向量表（`chunks`）+ LangGraph checkpointer 同库同实例 ⇒ 少一套容器、少一套备份、少一套跨库一致性
- 向量表带 **HNSW 索引**（`vector(1024)`）+ 权限元数据下推；定位键是 `(pack_id, collection)` **两列**（不是"集合名拼接"）⇒ 按包隔离是**行级过滤**，不是"换一个库"
- ⚠️ 换存储层时**上层调用方零改动**：端口是 `app/retrieval/vector_store.py::PgVectorStore`（旧的 `app/retrieval/chroma_store.py` 已随 ChromaDB 兼容层删除）
- ⭐ 代价是**多一个依赖**：pgvector 扩展必须可用（镜像 `pgvector/pgvector:pg17`）⇒ 最小部署也要起这个容器
- ⚠️ 向量路不可用时**只降级不报错**（BM25 / 图谱继续走）；判别特征是检索日志出现「重排服务不可用, 保持 RRF 顺序」——少了精排就是拿 RRF 原始顺序直接生成

**为什么用 Infinity 托管嵌入/重排模型？**
- Infinity 是 Docker 部署的推理服务，同时托管 bge-m3（嵌入）和 bge-reranker-v2-m3（重排）
- 通过 OpenAI 兼容 HTTP 接口（`/embeddings`、`/rerank`）调用，后端无需将模型加载进进程
- 原先用 sentence-transformers 进程内加载，改为 Infinity 后模型内存与主进程解耦，重启更快、资源隔离更清晰
- 任一检索路径失败时优雅降级（向量/BM25/重排/图谱互不影响）

**为什么用 PostgreSQL 而不是"业务库一个 + 向量库一个"？**
- ⭐ **一个 PostgreSQL 17 实例**：业务表 + 向量表（pgvector）+ LangGraph checkpointer 同库同实例 ⇒ 少一套容器、少一套备份、少一套跨库一致性
- **schema 的唯一真相源是 Alembic**（`backend/alembic/`）⇒ 业务模块里没有 DDL；新库/旧库升级都要先跑 `python -m alembic upgrade head`（`./start.sh` 自动跑）
- **按包隔离靠"键"不靠"库"**：向量表定位键 `(pack_id, collection)`；checkpointer 靠 **thread_id 包前缀**（`{pack_id}:{conversation_id}`）⇒ 切包读不到旧包会话
- ⚠️ **不再是零配置**：需要 `PG_DSN`（写在 `backend/.env`）+ 起容器 + 跑迁移 ⇒ 相比旧 SQLite 方案多了运维步骤，这是"少一套容器"换来的
- ⚠️ **测试连独立测试库** `vrstaff_test`（`backend/tests/_pg_isolation.py` 从生产 DSN 派生库名，自动建库 + 跑迁移）⇒ 测试不会写脏生产库

---

## 端到端数据流（以支付网关故障排查为例）

```
用户输入 "支付网关报 ERR-SYS5001 怎么处理？"
    │
    ▼
[Frontend] POST /api/chat
    │
    ▼
[API Layer] 接收消息，先经敏感信息脱敏（规则 3 前置），注入 AgentState
    │
    ▼
[Agent Layer] LangGraph 管线:
    1. Intent Recognition → intent="troubleshoot"
       （识别为故障排查，而非知识查询 / 业务流程）
    2. Entity Extraction → entities=[{"type":"product","value":"支付网关",
       "canonical":"支付网关"},{"type":"error_code","value":"ERR-SYS5001",
       "canonical":"ERR-SYS5001"}]
    3. GraphRAG 三路混合检索:
       - 向量召回: "支付网关 ERR-SYS5001" → Infinity(bge-m3) 向量化
         → pgvector(chunks 表) → top-10 语义相似，命中 "ERR-SYS5001 怎么处理？"
       - BM25 召回: jieba 分词 → rank_bm25 → top-10 关键词命中
       - WeKnora 召回: 外部知识库 REST hybrid_search（未配置/不可达 → 正常无命中）
       - 扩展源召回: MCP 工具发现 + 自定义 API（未配置 → 正常无命中）
       - RRF 融合(k=60): 三路结果合并去重 → top-20
       - 重排: Infinity(bge-reranker-v2-m3) /rerank → 精排
       - 图谱补充: 实体"支付网关" → Neo4j →
         HAS_FAQ → "ERR-SYS5001 怎么处理？"
         HAS_FEATURE → "支付回调"（可能产生该错误码的功能）
         ErrorCode"ERR-SYS5001" → RESOLVES → "ERR-SYS5001 怎么处理？"
       （任一路径失败时优雅降级，不影响其余路径；
        ⭐ 降级必须区分"抛异常"(故障)与"没命中"(正常)，且故障路径写进
        retrieval_results.failed_paths —— 大盘/侧车据此显示"这次检索是半残的"）
    4. Troubleshooting（IT工程师 Agent）→ 基于检索结果生成排查步骤：
       检查支付网关实例健康、确认下游银行通道状态、查看限流计数、
       必要时切流或重启实例，按 P1 紧急升级……
    5. Safety & Compliance → 依次执行 4 条规则：
       - 规则 1 信息声明：追加"以最新技术文档和系统实际配置为准"
       - 规则 2 工单时效提示：本例非工单意图，跳过
       - 规则 3 敏感信息脱敏：本例无敏感信息，跳过
       - 规则 4 保密提示：命中"生产环境"/"内部系统"等关键词，追加"内部资料不得外传"
    6. Answer Fusion → 输出最终回答
    │
    ▼
[API Layer] SSE 流式输出:
    data: {"type": "token", "content": "ERR-SYS5001 为支付网关超时..."}
    ...
    data: {"type": "safety", "disclaimer": true, "ticket_timeline": false,
           "sensitive_masked": false, "confidential_notice": true}
    data: {"type": "done", "conversation_id": "conv_xxx"}
    │
    ▼
[Frontend] 流式渲染消息气泡（IT工程师徽标"技"），
           底部展示思考链路与合规提示
    │
    ▼
[Data Layer] 保存对话历史到 PostgreSQL
```

**为什么这个例子能体现企业知识库特性？**

1. **意图分流**：同是"支付网关"，"支付网关有哪些功能"走 knowledge 分支，"支付网关报 ERR-SYS5001 怎么处理"走 troubleshoot 分支——意图识别决定了后续整个流程
2. **图谱补充**：在向量 + BM25 召回并经 RRF 融合、bge-reranker 重排后，图谱路径从系统节点出发，沿 HAS_FAQ 关系找到对应的排查 FAQ，沿 ErrorCode → RESOLVES 关系找到解决方案——这是向量 + 关键词检索做不到的结构化推理
3. **安全收敛**：故障类回答强制触发规则 1 信息声明和规则 4 保密提示，企业内部资料不得外传，由规则引擎 100% 保证
4. **角色可视化**：前端思考链路显示 IT工程师（技）徽标，让用户感知到"专业分工"
