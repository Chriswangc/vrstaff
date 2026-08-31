# 四层架构设计（保险垂类）

## 整体架构

```
┌──────────────────────────────────────────────────────┐
│                   Frontend Layer                      │
│  Vue3 + Element Plus + TypeScript + Pinia             │
│  ├─ ChatWindow: 对话窗口 + 流式渲染                   │
│  ├─ Sidebar: 对话历史侧边栏（DeepSeek 风格）           │
│  ├─ ChatInput: 输入框 + 快捷键                        │
│  ├─ ThinkingProcess: 思考链路（角色徽标 销/技/单/法/赔/线/机）│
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
│  LangGraph StateGraph（10 个 Agent）                  │
│                                                       │
│  ┌─────────────────────────────────────────────────┐ │
│  │              Intent Recognition                  │ │
│  │            (7 意图: product/troubleshoot/        │ │
│  │             order/policy/claim/transfer/general) │ │
│  │                    │                             │ │
│  │     ┌──────────────┼──────────────┐              │ │
│  │     ▼              ▼              ▼              │ │
│  │ [业务分支]    [闲聊分支]    [转人工]               │ │
│  │     │              │              │              │ │
│  │     ▼              ▼              ▼              │ │
│  │ Entity Extract   General       Transfer          │ │
│  │     │                                             │ │
│  │     ▼                                             │ │
│  │ GraphRAG 检索                                     │ │
│  │     │                                             │ │
│  │     ├── Product Q&A      （保险销售）             │ │
│  │     ├── Troubleshooting  （IT支持）               │ │
│  │     ├── Order & Account  （保单员）               │ │
│  │     ├── Policy & Compliance（法务）               │ │
│  │     └── Claim Service   （理赔员）← 保险新增      │ │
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
│  ├─ Neo4j (Docker)    知识图谱  8 节点/12 关系/85 条数据│
│  │                    （20 产品/38 FAQ/15 错误码/10 条款）│
│  ├─ ChromaDB (嵌入式) 向量索引  BGE-M3 1024 维         │
│  └─ SQLite (本地文件) 对话历史  零配置                 │
└──────────────────────────────────────────────────────┘
```

---

## 各层职责

### Frontend Layer

**职责**：用户交互界面，负责消息展示、输入、流式渲染、思考链路可视化

**技术选型理由**：
- Vue3 + Composition API：响应式数据流，适合聊天场景
- Element Plus：成熟的 Vue3 组件库，有 MessageBox、Drawer 等组件可直接用
- Pinia：Vue3 官方推荐的状态管理，轻量
- TypeScript：类型安全，减少运行时错误

**核心组件**：

| 组件 | 职责 |
|------|------|
| ChatWindow | 消息列表容器，管理滚动、自动滚动到底部 |
| MessageBubble | 单条消息渲染，支持 Markdown + 流式打字机效果 + 角色徽标 |
| ChatInput | 输入框 + 发送按钮，支持 Ctrl+Enter 快捷键 |
| Sidebar | 对话历史列表，新建/切换/删除对话 |
| ThinkingProcess | 思考链路展示：意图识别 → 实体抽取 → 检索 → 业务 Agent（带角色徽标）→ 安全检查 |
| ComplianceNotice | 悬浮合规声明（保险合同声明 / 理赔时效 / 投资风险）+ 转人工入口 |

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
| `/api/health` | GET | 健康检查（Neo4j + ChromaDB 连通性） |

**SSE 数据格式**：
```
data: {"type": "token", "content": "重疾"}
data: {"type": "token", "content": "理赔"}
data: {"type": "token", "content": "需要"}
...
data: {"type": "done", "conversation_id": "xxx"}
data: {"type": "safety", "disclaimer": true, "claim_timeline": true, "sensitive_masked": false}
```

---

### Agent Layer

**职责**：智能问答核心，10 个 Agent 通过 LangGraph 编排

**技术选型理由**：
- LangGraph：LangChain 生态的 Agent 编排框架，StateGraph 可以定义复杂的状态流转
- 为什么不是 LangChain 的 AgentExecutor？ — StateGraph 更灵活，可以定义任意节点间的条件路由，且支持强制收敛

**State 定义**（LangGraph 共享状态）：

```python
class AgentState(TypedDict):
    # 消息历史
    messages: List[BaseMessage]

    # 意图识别结果（7 类）
    intent: str  # product | troubleshoot | order | policy | claim | transfer | general

    # 实体抽取结果
    entities: List[dict]

    # GraphRAG 检索结果
    retrieval_results: dict  # {"vector": [...], "graph": [...], "merged": [...]}

    # 各 Agent 输出
    agent_outputs: dict  # {"product": "...", "claim": "...", "safety": "..."}

    # 安全标记（4 条规则）
    safety_checks: dict  # {"disclaimer_added", "claim_timeline_added",
                          #  "sensitive_masked", "investment_risk_added"}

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
        # product/troubleshoot/order/policy/claim 走业务分支
        return "entity_extraction"
```

---

### Data Layer

**职责**：持久化存储与检索

**三层存储**：

| 存储 | 技术 | 用途 |
|------|------|------|
| 知识图谱 | Neo4j (Docker) | 结构化知识：保险产品、保障责任、FAQ、错误码、保险条款、投保限制、保费方案、部门 |
| 向量索引 | ChromaDB (嵌入式) | 语义检索：FAQ 和知识条目的向量化匹配（BGE-M3 1024 维） |
| 对话历史 | SQLite (本地文件) | 对话记录持久化，支持历史查看 |

**保险领域数据规模（共 85 条）**：

| 数据类型 | 数量 | 示例 |
|---------|------|------|
| 保险产品（Product） | 20 | 康宁终身重大疾病保险、安心百万医疗险、安行天下综合意外险、福禄年金保险、万福万能型终身寿险 |
| 常见问题（FAQ） | 38 | 如何在线投保、重疾理赔需要什么材料、犹豫期内退保能退多少钱、两年不可抗辩条款是什么 |
| 错误码（ErrorCode） | 15 | ERR-I1001 实名认证失败、ERR-P2002 支付失败、ERR-Q3001 保单号不存在、ERR-C4001 案件号不存在 |
| 保险条款（Policy） | 10 | 犹豫期规定、健康告知要求、理赔时效规定、免责条款、投资风险提示 |

**为什么用 ChromaDB 而不是 Milvus？**
- ChromaDB 是嵌入式数据库，无需独立部署，`pip install chromadb` 即可使用
- 对于 demo 级别的数据量（~85 条），ChromaDB 性能完全足够
- 学习成本低，API 简洁

**为什么用 SQLite 而不是 MySQL？**
- 零配置，不需要 Docker 容器
- 单文件数据库，方便备份和迁移
- 对话历史的并发量不高，SQLite 足够

---

## 端到端数据流（以理赔材料咨询为例）

```
用户输入 "重疾理赔需要什么材料？"
    │
    ▼
[Frontend] POST /api/chat
    │
    ▼
[API Layer] 接收消息，先经敏感信息脱敏（规则 3 前置），注入 AgentState
    │
    ▼
[Agent Layer] LangGraph 管线:
    1. Intent Recognition → intent="claim"
       （识别为理赔服务，而非产品咨询 / 条款咨询）
    2. Entity Extraction → entities=[{"type":"product","value":"重疾",
       "canonical":"康宁终身重大疾病保险"}]
    3. GraphRAG 检索:
       - 向量路径: "重疾理赔材料" → ChromaDB → 语义相似 FAQ
         命中 "重疾理赔需要什么材料？"
       - 图谱路径: 实体"康宁终身重大疾病保险" → Neo4j →
         HAS_FAQ → "重疾理赔需要什么材料？"
         HAS_FEATURE → "重大疾病保障"
    4. Claim Service（理赔员 Agent）→ 基于检索结果生成材料清单：
       重大疾病确诊书、病历、身份证、银行卡、理赔申请书……
    5. Safety & Compliance → 依次执行 4 条规则：
       - 规则 1 保险合同声明：追加"具体以保险合同条款为准"
       - 规则 2 理赔时效提示：追加"简单案件 3-5 天，30 日内核定，10 日内到账"
       - 规则 3 敏感信息脱敏：本例无敏感信息，跳过
       - 规则 4 投资风险提示：本例不涉及投资型产品，跳过
    6. Answer Fusion → 输出最终回答
    │
    ▼
[API Layer] SSE 流式输出:
    data: {"type": "token", "content": "重疾理赔需要准备以下材料..."}
    ...
    data: {"type": "safety", "disclaimer": true, "claim_timeline": true,
           "sensitive_masked": false, "investment_risk": false}
    data: {"type": "done", "conversation_id": "conv_xxx"}
    │
    ▼
[Frontend] 流式渲染消息气泡（理赔员徽标"赔"），
           底部展示思考链路与合规提示
    │
    ▼
[Data Layer] 保存对话历史到 SQLite
```

**为什么这个例子能体现保险垂类特性？**

1. **意图分流**：同是"重疾"，"重疾保哪些病"走 product 分支，"重疾理赔需要什么材料"走 claim 分支——claim 是保险垂类新增的第 5 个业务意图
2. **图谱扩展**：从产品节点出发，沿 HAS_FAQ 关系找到对应的理赔材料 FAQ，沿 HAS_FEATURE 找到保障责任——这是纯向量检索做不到的结构化推理
3. **安全收敛**：理赔类回答强制触发规则 2 理赔时效提示，这是保险监管要求的提示义务，由规则引擎 100% 保证
4. **角色可视化**：前端思考链路显示理赔员（赔）徽标，让用户感知到"专业分工"
