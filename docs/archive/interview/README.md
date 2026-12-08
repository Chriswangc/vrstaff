# VRstaff 面试作战手册

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 配套文档: 00 版本演进 / 01 流式与结构化输出 / 02 MCP与工具工程 /
> 03 LangGraph编排与多智能体 / 04 RAG全链路与可观测 / 05 Agent产品前端设计 /
> **06 数字员工（动作总线/任务状态机/审批闭环）⭐ 新叙事主战场**
> **07 Super-agent 对齐现状**（DeepSeek 六件套 ↔ 本项目，逐条 file:line 对账）
> 本手册只放"怎么打"——项目自述、追问链、亮点讲法、防守反击。
>
> ⚠️ 2026-10-02 起系统主线是「企业智能员工」：问答 chatbot 之上新增
> 任务域 + 动作总线 + 审批。00-05 篇描述的检索/编排/可观测机制全部保留
> 且仍是底层，但开场自述建议以 06 篇的"能执行任务的数字员工"为主线,
> 把 01-05 作为底层能力引用。

---

## 一、项目自述（背熟三个版本）

### 30 秒版（项目开场）
> 这是一个企业智能员工关系，不只是会答，而是会**接单、干活、要审批、留痕**。
> 下层是 LangGraph 1.x 的 Supervisor 多智能体（LLM 用 function calling 调度 4 个 subagent）+
> 三路混合检索（向量/BM25/图谱，RRF 融合 + cross-encoder 重排）。
> 上层是一条受控的执行链：所有副作用必须经过**动作总线**，按
> READ/WRITE/EXTERNAL/DESTRUCTIVE 四档风险分级（缺默最严），带幂等键与审计；
> 9 状态任务机管跟着走，高风险动作停在待审批，人批之后由恢复驱动
> 真正重放执行。前端是 React ——**两大模块**：**知识库**（对话为主表面，文档/图谱
> 收进左栏与右抽屉）与**虚拟员工**（办公室场景 + 员工名册 + 编排/审批/观测），
> 点任何一位数字员工进他的工作台，对话流里能看到"他刚调了什么工具、卡在哪一步等审批"。

### 3 分钟版（结构：场景 → 架构 → 三个深点 → 数字）
1. **场景**: 企业内部知识库客服，6 类意图、6 个客服角色，答案必须可溯源、
   权限必须可控（internal/confidential 文档不能泄露给无权用户）
2. **架构四层**: React SSE 前端 → FastAPI → LangGraph 图（意图识别 →
   实体抽取 → Supervisor 调度 → subagent → 安全合规强制收敛 → 答案融合）
   → 数据层（Milvus 向量 + BM25 + Neo4j 图谱 + 外部知识库 + SQLite/ checkpoint）
3. **三个能深挖的点**（引面试官进你准备好的领域）:
   - "调度我做成 LLM bind_tools 语义路由，静态意图映射只做降级——为什么这么设计我可以展开"
   - "故障诊断是带 interrupt 的 human-in-the-loop，图会真正挂起等用户贴日志"
   - "可观测是自建 callback 采集器，节点/LLM/工具三级 span 入 SQLite，能回答慢在哪贵在哪"
4. **数字**: 2600+ 条后端测试 + 300+ 条前端测试全绿 / 48 条意图黄金集 + 9 条任务黄金集 CI 门禁 /
   三路检索评估 / 权限三处同步（SQLite + 向量元数据 + 图谱）
   ⭐ **数字的权威来源**（别背死数字 —— 它每批都在长，写死了就是假话）：
   后端 `cd backend && pytest tests/ --collect-only -q` /
   前端 `cd frontend && npm test` /
   黄金集 `specs/evaluation-golden-set.json`（`golden_set` 48 条 + `task_cases` 9 条）/
   图节点 `backend/app/graph/supervisor.py`（19 个业务节点，不含 `__start__`/`__end__`）
   —— 这四条由 `backend/tests/test_docs_interview_numbers_guard.py` 守着，数字与代码不一致就红。
5. **数字员工执行层**(护圈三定): 4 档风险共用一把门、连续执行可能重复副作用的幂等键、
   审批定案后的恢复驱动

### 深挖版准备（面试官说"讲细一点"）
直接翻 01-05 篇的对应章节，每篇都有"文件:行号"级对照。

---

## 二、高频追问链（按主题 memorize）

### 编排链（核心战场）
```
为什么 Supervisor 不用 Swarm?
→ subagent 职责边界清晰 + 需要审计控制流 → 中心化
→ 追问: 中心节点挂了? → LLM 失败降级静态意图映射, 不是单点
→ 追问: 多跳协作? → 单跳 dispatcher 的 trade-off (95% 场景单 agent,
   每跳一倍延迟) + checkpoint 让多轮协作由用户驱动
→ 追问: 状态隔离? → subagent 返回部分更新, agent_outputs 按 key 隔离;
   messages 走 add_messages reducer; 讲 last-value vs reducer 语义
→ 追问: supervisor_decision 丢失 bug? → 主动讲: 节点返回的未知 key
   被 LangGraph 静默丢弃, schema 必须声明 (state.py 注释即证据)
```

### 记忆链
```
短期记忆怎么做? → SqliteSaver, thread_id=conversation_id, add_messages
→ 为什么 Async 版? → astream_events/ainvoke 异步执行, sync saver 直接
   NotImplementedError (黄金集回归抓出的真实 bug)
→ 长期记忆? → 诊断报告入向量库, 相似故障复用取证链 (diagnostic_memory)
→ 和聊天历史的区别? → conversations 表是产品层展示, checkpoint 是执行层状态
```

### HITL 链（本项目最大亮点）
```
真 human-in-the-loop 怎么做? → interrupt() + Command(resume) 全链路
→ 图怎么停? → interrupt 抛 GraphInterrupt, 状态持久化, astream 事件流自然结束
→ 用户回复怎么回来? → 后端 aget_state 检测挂起 → Command(resume=回复) →
   interrupt() 重执行时返回回复值
→ 追问: 重执行不会重复副作用吗? → 中断点放独立幂等 gate 节点,
   业务节点 (检索/LLM) 不重跑 — 这是 interrupt 工程化的关键设计
→ 追问: 用户不回复呢? → 挂起零成本 (无 LLM 调用无连接占用);
   恢复后的重诊断 cap 一轮防无限循环
```

### RAG 链
```
检索管线? → 三路召回 → RRF(k=60) → cross-encoder 重排 → top-5
→ 为什么 RRF? → 多路分数量纲不同, 只用排名免归一化
→ 重排和召回的区别? → bi-encoder 召回 / cross-encoder 精排, 算力换精度分层
→ 幻觉怎么治? → grounded 拒答基线 (is_high_risk) + safety 免责声明 +
   引用溯源 (sources 事件) + faithfulness 评估
→ 分块策略? → 递归字符 + markdown 标题感知 (learn/l2_01 有三种对比)
```

### 工具链
```
MCP 是什么? → 模型↔工具的标准化协议 (M+N 问题), 三原语 tools/resources/prompts,
   JSON-RPC 2.0, stdio 与 Streamable HTTP 两种传输
→ 你的 MCP 怎么用? → 双身份: 第 5 路检索源 + agent 工具源
   (list_tools 动态发现 → inputSchema 转 pydantic args_schema → StructuredTool)
→ 服务器挂了? → 注册时降级缺席 + 执行时错误文本化, agent 换路不炸
→ 工具安全? → 四层: schema 约束 / SQL 写拦截代码层 / SSRF 校验 / 爆炸半径控制
```

### 工程链（体现资深度）
```
测试策略? → 真依赖优先 (find_spec 探测), 只测 public seam, mock 打在
   get_llm/DiagnosticAgent 等模块级工厂上; 2600+ 条后端测试 + 门禁
→ 门禁抓过什么? → sync checkpointer 在异步图上 NotImplementedError —
   立刻暴露生产路径会炸, 这就是评估回归的价值
→ 升级怎么控风险? → Phase 0 单独 commit: 先摸 import 依赖面 (全库 grep),
   langgraph 0.2→1.2 一次性升级, 全量测试兜底
→ 可观测为什么自建? → 离线可跑/数据同库进大盘/亲手实现 callback 机制;
   对齐 OTel span 语义, 迁移 Langfuse 只换写入端
```

---

## 三、防守反击（坑题 → 亮点）

| 面试官挑战 | 回答策略 |
|---|---|
| "这不就是个 RAG demo?" | 承认场景简单，强调**管线机制领域无关**（改领域只换数据+prompt，见 AGENTS.md Checklist）；HITL/权限/评估/降级是生产命题不是 demo 命题 |
| "为什么不用 Dify/Coze 低代码?" | 低代码适合原型；本项目的价值恰好在编排细节（checkpoint/reducer/权限下推/事件流）——这些低代码平台是黑盒 |
| "LangChain 一堆封装，为什么不裸写?" | 反例：裸写要自己实现 token 回调聚合、checkpoint 协议、interrupt 恢复语义；LangGraph 的价值在**执行时**（durable execution）不是提示词模板 |
| "评估就 48 条?" | 承认规模小，讲四层结构（规则/词面/LLM judge/黄金集）+ CI 门禁抓真实 bug 的案例（sync checkpointer）——机制对，规模是成长项 |
| "多智能体是不是过度设计?" | 反转：静态路由 6 个月没人改得动边界，supervisor 让新增 agent 只写 description；且保留了静态降级，比纯静态更稳 |

---

## 四、绝不能说的话（自我拆弹）

1. ❌ "我的流式是真的" ← 如果说不清 streaming=True 与 on_chat_model_stream 的关系
2. ❌ "Supervisor 会自动协作" ← 单跳 dispatcher，协作是 checkpoint + 多轮
3. ❌ "RAGAS 全跑通了" ← 真实现是占位，跑的是启发式 + LLM judge，如实说
4. ❌ "权限绝对安全" → 三处同步 + 检索下推是纵深防御，HITL 恢复时权限沿用挂起时刻（已知限制）
5. ❌ "MCP 用在生产" → 连接未复用（每调用 fork 子进程），生产要池化或换 Streamable HTTP

---

## 五、准备清单（面试前一晚）

- [ ] 手画架构图: 前端→API→图(3 节点)→数据层五件套
- [ ] 手写: route_after_supervisor + add_messages reducer 的类型签名
- [ ] 口述: interrupt 挂起→SSE→Command(resume) 全链路（对 03 篇 Q3）
- [ ] 口述: 三路检索→RRF→重排→拒答→溯源（对 04 篇追问链）
- [ ] 翻一遍 00 篇的"踩坑实录"——真实坑是简历上唯一无法伪造的部分
- [ ] `make test` 跑一遍确认 2600+ 条后端测试全绿（面试官若要求现场跑）
