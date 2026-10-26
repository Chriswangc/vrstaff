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
│   │   ├── agents/     # 19 个节点图 + tools/registry.py（统一工具注册中心: builtin + MCP）
│   │   │              # + judgment/（判定层: Choice/Noul/Score questions + 纯函数路由）
│   │   │              # + employees.py（数字员工节点: 派单/干活/转交, 6 个岗位）
│   │   │              # + answer_prompt.py（统一答案模板 + no_result_text 唯一真相源）
│   │   │              # + citation.py（[n] 引用校验器, 只观测不阻断）
│   │   ├── actions/    # ⭐ 动作总线: risk.py（四档风险分级 + 缺省 DESTRUCTIVE）
│   │   │              #   + bus.py（ActionBus 副作用唯一收口点: 幂等+双闸+审计）
│   │   │              #   + resume.py（审批定案后的恢复驱动）
│   │   ├── tasks/      # ⭐ 任务域: repo.py（六表+乐观并发）/ state_machine.py（纯函数状态机）
│   │   │              #   / approval.py（自审批拦截）/ handoff.py（转交）/ queue.py（队列+巡检）
│   │   │              #   / runner.py（任务运行器: PENDING→…→DONE/WAITING_APPROVAL）
│   │   ├── memory/     # ⭐ 组织级事实记忆 org_facts.py（只从 DONE 任务沉淀, 带 source_task_id）
│   │   ├── graph/      # supervisor.py（LLM 调度 + 诊断 interrupt 门 + 回环）+ router.py（AsyncSqliteSaver 单例）
│   │   │              # + escalation.py（回环升级判据: 纯函数, 不调 LLM）+ dispatch_log.py（侧车读写）
│   │   ├── kg/         # Neo4j Schema/建图/查询
│   │   ├── retrieval/  # Milvus/BM25/Reranker/EntityLink/Text2Cypher/GraphRAG + mcp_client（工具发现/适配, 经 ActionBus 执行）
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 真流式对话 + traces（可观测查询）+ 文档/图谱/大盘
│   │   │              # + tasks.py（任务/审批 REST + 员工名册 + webhook + 巡检）
│   │   ├── observability/ # ⭐ 自建 trace: TraceCallbackHandler + agent_traces 表（FinOps）
│   │   ├── auth/       # JWT 认证（jwt_handler/password/providers/user_repo）
│   │   ├── permissions/ # 权限执行（checker.py 检查 + retrieval_filter.py 检索层过滤）
│   │   ├── domain/     # DomainProfile（loader/spec/profiles/it_support.py）
│   │   │              # + employees.py + employees_profiles/（六员工注册表, handoff 防环）
│   │   ├── evaluation/ # 4 层评估 + Runner（CI 门禁）+ action_guards.py（L1 动作守门断言）
│   │   │              # + task_metrics.py（L2 计划相似度 / L3 任务完成度）+ judgment_bench.py
│   │   │              # + multihop.py（多跳编排验收套件: 跳数上限/不重复承接/引用自洽）
│   │   ├── learn/      # L1-L5 教学模块（_common + l1_langchain_basics ... l5_typed_judgment）
│   │   └── utils/      # LLM 封装(streaming=True) + 嵌入/重排客户端 + 脱敏 + logging_config(structlog)
│   │                    # + decision_client.py（System One 判定模型传输层）
│   │                    # + judgment_thresholds.py（判定层阈值唯一可调面）+ resilience.py（限流熔断）
│   ├── data/mock/      # 企业知识库数据
│   ├── data/seed_data.py
│   ├── mcp_servers/    # ⭐ 领域 demo MCP server（stdio, hr/finance/sales/ops）
│   │                   #   注册表在 extensions.py::BUILTIN_MCP_SERVERS, 启动期自动进扩展
│   ├── tests/          # 单元/集成/守卫测试（进程内 TestClient + conftest stub 置换）
│   │                   #   ⭐ 守卫纪律: 新写的守卫必须证明自己能红, 用
│   │                   #   scripts/dev/verify_e2e_catches_regressions.py
│   │                   #   (变异产品行为 → 守卫应变红), 见下
│   ├── scripts/dev/    # 诊断探针 + fake_llm_server.py（E2E 离线档的假 LLM）
│   │                   #   probe_* = 定位问题的脚本; verify_* = 验证工具自身有效
│   └── tests_e2e/      # ⭐ E2E 真实进程测试（独立 uvicorn 子进程 + 真实 HTTP;
│                       #   marker=e2e/llm/fullstack, 见 docs/e2e-testing.md）
├── frontend/
│   ├── src/     # React 18 + Ant Design 5 + @ant-design/x + Zustand + TypeScript
│   └── e2e/     # ⭐ 浏览器级回归（Playwright: 真实浏览器 + 隔离后端 + 假 LLM;
│                 #   补"渲染后才可见"的那层，make test-browser-e2e）
├── docker/           # docker-compose.yml
├── start.sh          # 一键启动脚本（真实逻辑在此，需 Git Bash）
├── start.bat         # Windows 入口（包装 start.sh；必须保持纯 ASCII，勿加中文注释）
│                    #   ⚠️ 这条规则有守卫兜着：tests/test_script_encoding_guard.py
│                    #   （.bat/.cmd 纯 ASCII 且无 BOM；.ps1 含非 ASCII 必须带 UTF-8 BOM）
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
make audit-docs               # 审计 L1-L5 模块注释规范

# 手动后端
cd backend && python -m app.main

# 手动前端
cd frontend && npm run dev

# 前端测试（package.json 有 "test": "vitest run"，等价于 npx vitest run）
cd frontend && npm test

# 评估
cd backend && python -m app.evaluation.runner --dry-run   # 只验结构
cd backend && python -m app.evaluation.runner --limit 5    # 快速冒烟

# ⭐ 双轨验收（方案 D7）：轨道一 = 48 条黄金集（QA 套件）,
#   轨道二 = 跨域多跳用例集（编排不变量）
cd backend && python -m app.evaluation.runner --suite multihop   # 多跳编排套件
cd backend && python -m app.evaluation.runner --suite task      # 动作守门套件（秒级）

# 测试
cd backend && pytest tests/

# E2E 端到端（真实 uvicorn 子进程 + 真实 HTTP）
make test-e2e                  # 全量，llm 用例走真实 LLM（≈5 分钟，需 .env 有 key）
make test-e2e-offline          # 全量，llm 用例走**假 LLM**（无需 key、结果确定，CI 同款）
make test-e2e-fast             # 跳过 llm 用例（≈1.5 分钟）
make test-browser-e2e         # 浏览器级回归(Playwright: 真实浏览器 + 隔离后端 + 假 LLM)
make test-safe                 # 分 4 进程跑全量 tests/（规避 Windows 内存崩溃）

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，从 ModelScope；start.sh 自动处理）
cd backend && python scripts/download_models.py
```

## 架构边界

- **四层架构**: Frontend (React SSE 真流式) → API (FastAPI) → Agent (LangGraph 1.x Supervisor 图) → Data (Milvus + BM25 + Neo4j + WeKnora/MCP 扩展源 + SQLite)
- **Supervisor 编排** (`graph/supervisor.py`): intent →(闲聊/转人工短路)→ entity → **supervisor 节点用 bind_tools 语义调度 subagent**（ask_knowledge/ask_business/ask_troubleshoot/ask_claim，工具名与 docstring 由 profile 生成）→ **所有业务路径强制收敛 safety_compliance（红线，不可绕过）** → fusion。LLM 失败降级回静态 intent→agent 映射（`INTENT_TO_NODE`）。⚠️ 无 tool_calls 时走**正文兜底**（`supervisor_decision="direct"`）；曾存在的 `answer_directly` 工具从未被绑定进 bind_tools（prompt 要求调用一个不存在的工具 = 比不要求更糟），已删除
- ⚠️⚠️ **"强制收敛 safety" 有两类例外，2026-10-21 实测补记**（黄金集合规声明覆盖率只有 95.8% 时才发现）：
  - **短路路径绕过了安全层**：`transfer` 意图的 `short_circuit="answer_fusion"` 让它**整层跳过** safety_compliance → 而 `profile.transfer.handoff_text` 不含 4 个合规关键词中的任何一个 → 转人工的对外文案**一条声明都没有**。`general` 的 `short_circuit="general_conversation"` 不受影响（那个节点**有边**通向 safety）。
  - **空答案路径曾整层跳过**：上游没给答案时 safety 直接 `return` → 免责声明/脱敏/保密提示全没有 → fusion 的兜底文案同样没有声明。
  - 处置原则：**合规声明属于"每一条对外答案"**，所以补在**产出对外答案的那一层**（fusion），而不是去改拓扑硬让 transfer 过 safety（转人工本就没有业务 agent 产出答案）。守卫：`tests/agents/test_transfer_disclaimer_guard.py` + `tests/agents/test_safety_empty_answer_degradation.py`。
  - ⭐ 教训：把"红线不可绕过"写进注释**不等于**它真的没被绕过 —— 要有一条**能测出来**的守卫，否则它只是一句愿望。
- **HITL 诊断门** (`DiagnosticGateAgent`): 诊断等待用户输入 → `interrupt()` 挂图（状态持久化）→ SSE `interrupt` 事件下发追问 → 用户回复 → 后端检测挂起态走 `Command(resume)` 恢复。中断点放独立幂等 gate 节点，业务节点不重跑
- **多轮记忆**: `AsyncSqliteSaver`（thread_id=conversation_id）承载会话状态；⚠️ 同步 SqliteSaver 在 astream_events/ainvoke 下直接 NotImplementedError。生产入口一律 `await get_graph_async()`（`get_graph()` 同步版无 checkpointer，仅测试）
- **真流式** (`api/chat.py: _iter_graph_events`): `astream_events(v2)` 监听 `on_chat_model_stream`，答案节点白名单 `ANSWER_STREAM_NODES` 过滤（intent/entity 的元数据调用不放行）；safety 改写时前缀增量补发 + `replace` 事件兜底。⚠️ **token 来自 `utils/llm.py` 的 `streaming=True`，不是来自 Agent 的 `astream()`** —— 后者已于 2026-09-30 删除：LangGraph 对普通对象节点**只调 `__call__`**（探针实测），它那段"切块 + sleep"只是模拟流式，留着会让人以为可以删 `streaming=True`
- **⚠️ 节点名 ≠ 输出键**（2026-09-30，ADR-0004）: 图节点名是 `troubleshooting`/`general_conversation`，而 `agent_outputs` 的键是 `troubleshoot`/`general`。映射由每个 agent 用 `BaseAgent.output_key` **自己声明**，不再靠 `name.replace("_agent","")` 推导（那玩意儿 5 个里错 2 个）。`supervisor.py` 恢复轮曾把**节点名**当输出键写进 `agent_outputs`，`fusion_priority` 永远读不到 → HITL 追问变兜底文案。新增 agent 必须同时声明 `output_key` 并登记 `fusion_priority` + `ANSWER_STREAM_NODES`，`tests/test_agent_output_keys.py` 交叉校验
- **工具生态** (`agents/tools/registry.py`): builtin 工具 + MCP 动态工具（`mcp_client.py` tools/list 发现 → inputSchema 转 pydantic → StructuredTool，命名空间 `mcp_{server}_{tool}`，双层降级）；MCP 同时保留第 5 路检索源身份
- **可观测/溯源** (`observability/tracer.py` + `api/traces.py`): TraceCallbackHandler 自动采节点/LLM/工具 span（耗时/token）入 SQLite；SSE `sources` 事件下发检索来源（引用溯源）
- **无路由多视图前端**，**视图注册表 `frontend/src/views.ts` 是唯一真相源**（加视图只改这一个文件）:
  - **员工名册（首屏）**`employees` → `EmployeesRoster.tsx`：卡片阵（手绘 SVG 头像 / 状态灯 / 能力标签 / 任务统计）
  - **虚拟办公室**`office` → `VirtualOffice.tsx`：**卡通拟真场景**（房间 + 人物坐在工位上）+ 右侧抽屉（2026-10-22 新增 · 2026-10-23 场景化，SPEC `specs/office-scene-spec.md`）
  - **员工工作台**`workspace` + `activeEmployeeId` → `EmployeeWorkspace.tsx`：对话 / 任务 / 动作账本三 tab
  - 任务台 `tasks` / 审批中心 `approvals` → `WorkforceView.tsx`（`initialTab` 区分）
  - 对话 `chat`（XStream+XMarkdown 流式、**员工动态条 `EmployeeActivityBar`**、引用来源面板、停止/截断重发/编辑、可控钉底）/ 概览大盘 `dashboard` / 知识库 `docs` / 图谱 `graph` / 拓展 `extensions` / 管理 `admin`
  - 侧栏分三区（虚拟员工 / 知识资产 / 管理），员工组在最上方
- **⭐ 虚拟办公室（2026-10-22 新增）** —— 全局态势页, 与名册**互补**（名册回答"有谁", 办公室回答"此刻"）:
  - 后端 `app/tasks/office.py` 是**纯函数推导层**（不碰 DB / 不调 LLM, 与 `handoff.py` / `escalation.py` 同款分层）: 四态 `running` / `awaiting_approval` / `queued` / `idle` + **`unknown`**。⭐ 四态分组是状态机之外的**第二份状态名单** → 必须有锚点一致性守卫（分组 ∪ 终态 == 全部 TaskStatus）
  - ⭐ **`unknown` 必须存在**: 让"算出来是空闲"与"算不出来"**可区分**。降级（DB 查不到）时全员 `unknown` + 顶层 `degraded=true`, **绝不**显示成"全员空闲"（守卫: `test_office_endpoint.py`）
  - ⭐ **`waiting_approval_count` 独立于主状态**: 一个员工可能同时"在执行"且"有活卡在审批闸上", 合成一个必然丢一件信息。主状态回答"在不在动", 独立计数回答"有没有卡住"
  - 端点 `GET /api/office` / `GET /api/office/{employee_id}`（权限 `task:read`; **零 schema 变更** —— 全靠 repo 视图函数 JOIN / 聚合派生, 不建表不加列不加索引）
  - 前端 `api/office.ts` + `stores/office.ts`（10s 轮询: 单一计时器 + 丢弃过期响应 + 概览/详情**各自独立序号**）+ `styles/office.css`
  - ⭐ **场景化**（2026-10-23，SPEC `specs/office-scene-spec.md`）：`OfficeScene.tsx`（房间 + 9 个工位）/ `OfficeRoom.tsx` / `OfficeDesk.tsx` / `OfficeDeskArt.tsx` / `OfficePerson.tsx` + `assets/office/{people,furniture,room}.tsx`（六名员工的坐姿像与房间家具，全部内联 SVG，零位图零依赖）/ `OfficeEmployeeDrawer.tsx`（宽度 `min(480px, 100vw)`）
  - ⭐ **四态 → 场景载体**（画面的语义契约，守卫 `frontend/tests/officeScene.test.tsx`）：执行中 = 屏幕里的代码条在滚 / 等审批 = 桌上待批文件 + 琥珀徽标 / 排队 = 号码牌 `×N`（**静止**）/ 空闲 = 杯口热气（**无徽标**）/ **未知 = 桌面留空** + 灰问号徽标。⚠️ 把"算不出来"画成"一杯热茶"就是在把一次数据库故障演成日常；⚠️ 排队是唯一**零循环动画**的状态（有活但没动）
  - ⚠️ **工位 = 固定座位**: 工位顺序 = `employee_id` 字典序, **前端故意不重排** —— 工位是固定座位, 人不该因为忙就换位置（位置跳变会让"盯着某个人看"失效）。座位从**靠墙的一排**开始按 API 顺序落座（far→mid→near，逐排 scale .88/.94/1 表达纵深）⇒ **DOM 顺序 = 视觉顺序 = 名单顺序**；共 9 个位置（6 占 3 空），空位落在最靠近观众的一排。⚠️ 空工位的 testid 用 `office-empty-desk-N`（避开 `office-desk-` 前缀）且 class 不带 `office-desk` ⇒ 不污染"有几个有人的工位"的断言
  - ⚠️ 办公室**不请求** `/api/employees`: 避免同一端点被两处轮询
  - ⚠️ 办公室**不假装实时**: in-flight 的工具调用根本不落库（`actions/bus.py` 只在执行完成后 `_record()`）—— 能给的只有"已持久化的事实"
- **⭐ 前端样式体系（2026-10-06 重构，2026-10-21 迁到浅色主题，SPEC `specs/antd-x-restyle-spec.md`）**:
  - **⭐ 浅色单主题**（2026-10-21）：冷灰白纸面 + 冷蓝强调色，**没有主题切换**。暗色版是历史，`tokens.css` 无任何 `[data-theme]` 分支，`main.tsx` 用 `antdTheme.defaultAlgorithm`。⭐ **浅色迁移的三条纪律**（`tokens.css` 文件头 + `tests/themeTokens.test.ts` 同时声明）：
    1. **发丝边必须实色** —— 暗色版的 `--border-*` 是 `rgba(255,255,255,.06/.10/.16)`（白叠白底显形），浅底上白色叠白色**等于没有**，全部换成实色冷灰 `#EDEFF3/#E2E6EC/#CDD3DD`
    2. **凹陷面必须更深** —— 浅色下"更浅=更靠前"，所以代码块/表头/引用块/次级面板这些"凹陷"元素一律用 `var(--bg-hover)`，**不能用 `var(--bg-subtle)`**（它现在是白，白卡涂白等于隐形）
    3. **状态色必须重算** —— 暗色版的 `#34D399/#FBBF24/#FB7185` 在白底只有 ≈1.9:1，连图形 3:1 下限都不到；浅色档换成 `#047857/#B45309/#BE123C`
  - **⚠️ 表面层级是反的**：浅色下 `--bg-app`（画布 `#F5F7FA`）比 `--bg-subtle`（卡片白）**深**，白卡靠"描边 + 极淡冷黑投影"浮起；顶栏/侧栏是白（`--bg-canvas`）。暗色版的层级相反（画布最深），迁移时别照抄
  - **token 单一真相源管线**：`styles/tokens.css` → `scripts/gen-tokens.mjs` → `theme/tokens.gen.ts` → `main.tsx`。改色只改 tokens.css 然后跑 `npm run gen:tokens`（predev/prebuild 自动挂）；忘了重新生成会被 `tests/tokensGenSync.test.ts` 拦下。⚠️ 会被 canvas 消费的 token（G6 节点色 / G2 图表色经 `cssToken()`）必须保持**字面量**，不能写 var() 引用——`getPropertyValue` 返回未解析的 var() 字符串
  - **⭐ 样式层**：`styles/shell.css`（全局外壳：侧栏 + 顶栏的 `.shell-*` 类）+ `styles/tokens.css`（token + 全局基础样式）。内联 `style={{}}` 全 src 尚有 ~390 处，**下一轮按 shell.css 的模式逐视图收进样式层**（改视觉一处生效，而不是翻十个文件）
  - **语义色唯一出处 = `theme/semantic.ts`**（INTENT_TONES / STATUS_TONES / RISK_TONES / ACTION_TONES / SOURCE_TONES 等）：同一语义一套色，全部经 `var(--*)` 引用。**禁止**向 antd Tag 的 `color` prop 塞 `var()`（会被当"自定义色"做反色 → 深底白字压浅底）——状态/风险/意图徽标一律走 `SemanticTag.tsx`（受控 style：token 文字色 + color-mix 软底 + 发丝边）；antd Timeline 的 `color` 例外（纯色圆点，var() 可用）。守卫：`tests/themeTokens.test.ts`（禁 antd 预设色 + 被禁 hex 的 **RGB 三元组形式**，§3.3 教训：只禁 hex 抓不住 rgba 透明形式）
  - **G6 图谱节点 = 白底 + 彩色描边 + 彩色文字**：分类由描边色与标签色编码（`--node-*-accent`），底色不再承载分类 —— 七个标签类同时用彩色底，在白画布上就是一片马赛克，会盖过内容本身
  - **大盘图表色板受 token 管**：`CHART_PALETTE`（`--chart-1..8`）+ 自定义 G2 `theme={type:'light', colors: CHART_PALETTE}` —— 此前用 G2 内置 `theme="dark"` 的调色板，那是和产品语义无关的一套颜色，"大盘看起来和全站不是一套"。⚠️ **但 `theme.colors` 不保证落到 color scale 上**：实测环形图仍渲染成 G2 内置 category10（亮橙/亮粉）。唯一稳的做法是**显式** `scale={{color:{range: CHART_PALETTE}}}`；写 `scale={{type:'ordinal'}}` 反而会顶掉主题色板
  - **⚠️ G2 v5 的通道名 ≠ 轴的槽位**（2026-10-21 截图核验揪出）：G2 按**字段类型**推断哪个是类目轴、哪个是数值轴，与你写 `xField`/`yField` 的名字不是一回事。所以 `xField="count" yField="keyword"` 会画成"条是横的、值轴在左、类目轴在下"的错位图，且关键词被画两遍（轴上一遍、条末标签一遍，压在条形上读不出来）。**规范写法：x=类目、y=数值**，要横向条形就加 `coordinate={{transform:[{type:'transpose'}]}}`。同理 `colorField` 只能给**类目**字段，给数值字段会多出一条颜色标尺灰带
  - **⭐ 兜底头像与手绘头像共用同一块底板**（2026-10-21）：`EmployeeAvatar` 的 identicon 兜底路径必须与 `assets/employees` 的 `TILE` **逐项一致**（48 viewBox / `rx=11` / `--bg-active` 填充 / `--border-default` 描边），图案缩到中间居中留白 —— 否则新员工在名册卡阵里是个"大号马赛克方块"，读起来像图片加载坏了而不是一个人。守卫：`tests/employeeAvatar.test.tsx`（底板几何逐项一致 + 图案不铺满底板）
  - **X 组件优先（X-First，D0 硬性规定）**：AI 会话界面构成单元一律用 `@ant-design/x` 组件——消息列表 `Bubble.List`（ChatWindow）、思考过程 `ThoughtChain`（ThinkingProcess static mode）、会话历史 `Conversations`（Sidebar，menu 回调必须 `String(item.key ?? '')` 守卫——历史 bug：key 为 null → `DELETE /api/conversations/null`）。自建仅限登记白名单（TraceRail 拓扑轨道 / EmployeeAvatar / SemanticTag / DispatchStrip 动画 / 图表 / Conversations 外围件），防回退守卫 `tests/x-first.test.ts`——再次回退必须显式改测试
  - **⚠️ Bubble 的 `typing` prop 禁用**：项目有自己的 rAF streamBuffer（`stores/streamBuffer.ts`），开 typing = 双打字机；且实测 `@ant-design/x@1.6.1` Bubble.js:79 的 typing 样式类条件是 `isTyping && !loading && !messageRender && !customSuffix`——带 `messageRender` 时样式类不生效但 `useTypedEffect` 照跑（双重缓冲）
  - **TraceRail 展开态状态机（D6）**：流式中自动展开、完成后自动收起、用户手动切换优先（下一次 phase 跃迁清除 override）。取代 2026-09-29 的"默认展开"决策
  - **⚠️ 侧栏分区标题不许加 tracking**（2026-10-21）：中文不吃 `uppercase`，给汉字拉开 `letter-spacing: .08em` 只会让字显松散（那是拉丁字母的排版习惯套到中文上）。现为 11px / 0.02em / 次级文字色 + 左侧 2px 竖线做锚
  - **vitest 必须预打包 @ant-design/x**（`vitest.config.ts` 的 `deps.optimizer.web.include`）：x 包内 `es/theme/useToken.js` 对 antd 的无扩展名 import 会被 Node 原生 ESM 拒绝（directory import），不配置则任何顶层 import X 组件的测试全部起不来；配套 `tests/setup.ts` stub 了 `matchMedia` / `ResizeObserver`
- **6 意图分类**: knowledge / business / troubleshoot / claim / transfer / general（保留作短路、角色映射与降级依据）
- **6 客服角色**: 知识管家（知）/ 业务专家（业）/ IT工程师（技）/ 工单专员（单）/ 接线员（线）/ 小助手（助）
- **领域无关的管线**: LangGraph 编排、GraphRAG 检索、安全层规则引擎、评估框架不随领域变化
- **数字员工分支** (`graph/supervisor.py` + `agents/employees.py`): `route_after_intent` 里 **state 带 task_id 即走 employee_dispatch**（优先于闲聊/转人工短路）→ 按任务派单 → 员工节点（检索+作答）→ 转交或 safety（员工分支同样强制收敛 safety 红线）→ fusion。六员工 `it_support/hr_assistant/finance/sales/ops/researcher` 从 `domain/employees.py` 注册表派生节点与路由表；handoff 防环：a↔b 双向合法，3+ 节点环 import 期拒绝加载，跳数上限 `tasks/handoff.py::DEFAULT_MAX_HOPS`

## ⭐ 存储层与运行时数据根（2026-10-20，**先读这一节再动数据目录/启动脚本**）

事故：`./start.sh` 报「Milvus 健康检查超时」，但 `docker logs vrstaff-milvus` 里 99% 是 etcd 的 raft 噪声
（`no leader at term N` 每秒几百行），看不出所以然。真实链条（四层，每层都有硬证据）：

1. **D: 是 USB 3.0 外接盘**（`Get-PhysicalDisk`：BusType=USB）。Windows 事件日志 8 小时内 **548 条
   `UASPStor` 129「Reset to device」**（每 16 秒一次），外加 `Ntfs` 140
   「failed to flush data to the transaction log, corruption may occur in VolumeId: D:」。
2. 盘一卡住，**读操作"永不返回"而不是抛异常** → Milvus 的 rocksdb 初始化阻塞在 cgo 调用里
   （goroutine dump 实测卡在 `gorocksdb.OpenDb`）。
3. **内嵌 etcd 与 Milvus 是同一个进程** → 同一个进程被阻塞，raft 选不出 leader →
   日志刷 `no leader at term N`。
4. Milvus 等 etcd 超时 → **以 `ExitCode=0` 退出**（它自己认为"正常收工"）→
   `restart: unless-stopped` 立刻拉起 → 再阻塞 → **无限重启循环**（实测一晚 **750 次**）。
   而 healthcheck **只认进程退出**，所以容器永远不报 unhealthy，用户只看到"健康检查超时"。

### 存储层不变量

- ⭐ **本机现状（2026-10-20）**：运行时数据已迁到 `C:/vrstaff-data`（写在 `backend/.env`
  的 `VRSTAFF_DATA_DIR`）。**D: 是 3.7TB USB 3.0 外接盘，每 16 秒复位一次，
  后续会换成健康盘或改成内置分区** —— 在那之前它不再承载任何运行时读写。
  仓库里保留 `D:/vrstaff-data` 作为**默认值**（换机器可移植），本机用 `.env` 覆盖。
  ⚠️ `D:/vrstaff-data` 里还留着迁移前的旧副本（**2026-10-23 实测 6.58GB** —— 其中 `models` 6.41GB、
  `milvus` 0.14GB，其余为零头；⚠️ **D: 上的枚举会挂住**：实测读 `D:\elasticsearch` 25s 无响应），
  等新盘就位、确认 C: 上的数据没问题后再删。
  ⭐ 另有**第三份模型副本**在**仓库工作区** `C:\codePlace\VRstaff\models`（6.41GB；`.gitignore` 的
  `models/` 已忽略它）—— 实测 `MODELS_DIR` 解析为 `C:/vrstaff-data/models`，**它不被配置使用**
  ⇒ 也是可删候选。两处合计约 **13GB**；删除属**人工操作**（D: 读会挂），别交给自动化。
- ⚠️ **运行时数据根必须是稳定的本地盘**，不能是会复位的 USB 外接盘。换盘只改一个变量：
  `VRSTAFF_DATA_DIR=C:/vrstaff-data`（compose 的 bind mount 与后端 6 个路径由它派生，两边同源）。
- ⚠️ **数据根是单一真相源**：`docker-compose.yml` 用 `${VRSTAFF_DATA_DIR:-D:/vrstaff-data}/...`，
  `backend/app/config.py::Settings._derive_runtime_paths` 派生 `MODELS_DIR` / `BM25_INDEX_PATH` /
  `SQLITE_PATH` / `CHECKPOINT_DB_PATH` / `UPLOAD_DIR` / `WORKSPACE_DIR`。
  守卫：`tests/test_data_root_single_source.py`
  - **根一旦显式设置就是整棵树的权威**（6 个路径全部重算）——否则"只改一半"就是**分裂脑**：
    容器写新盘、后端读旧盘，数据看似导入了、检索却恒空，且**没有任何报错**；
  - 根用默认值时，各字段保持"谁被显式设置谁赢"（`.env` 钉的路径照旧生效，**默认行为零变化**）。
  - ⭐ **测试/E2E 进程里别乱设根**：`VRSTAFF_DATA_DIR` 一旦显式，派生规则会**连显式给的
    `SQLITE_PATH` / `UPLOAD_DIR` / `CHECKPOINT_DB_PATH` / `BM25_INDEX_PATH` 一起覆盖** ——
    E2E 的数据隔离四件套（`tests_e2e/conftest.py` 显式注入的临时路径）会被废掉 → **直写生产库**。
    代价是 `MODELS_DIR` / `WORKSPACE_DIR` 会落到默认根 `D:/vrstaff-data`（D 盘不可访问），
    所以这两个要**单独显式**钉到可用的盘。
    ⚠️ **口径已被 2026-10-23 批次 7-I 改写**（见 §25）：E2E 现在**必须**显式设根 ——
    `tests_e2e/conftest.py` 把**根与 4 条子路径一起**指向同一个临时目录，派生重算后仍落在临时目录；
    只注入子路径反而会被根逐条覆盖。上面那句"E2E 四件套会被废掉"描述的是 7-I 之前那套
    "只注入子路径"的隔离；**单测至今仍是那套**（`tests/conftest.py` 只注入 `SQLITE_PATH` /
    `UPLOAD_DIR`、**不设根**，兜底靠 `_apply_isolation()` 直接改属性）。
  - ⚠️ **隔离副本（worktree）必须有等价的 `backend/.env`**：`tests/test_isolation_guard.py`
    的 `_prod_db_path()` **只读 `.env` 文件**（刻意**不**读 `settings.SQLITE_PATH` ——
    守卫生效时那个值已被指向 tmp_path，读了断言就永远成立 = 假绿）。
    副本没有 `.env` → 落到回落分支「返回 live settings.SQLITE_PATH」→ **prod 恰好等于 tmp**
    → 5 条核心防线一起红，而报错完全指不到真因（2026-10-22 实测）。
    补 `.env` 时**只写 `SQLITE_PATH`**（别写根，理由同上一条）。
    ⚠️ 2026-10-23 修正：`_prod_db_path()` 现在**先看根再看 `SQLITE_PATH`**
    （`tests/test_isolation_guard.py:71-79`）⇒ 补 `.env` 时**写根**（`VRSTAFF_DATA_DIR`）
    最省事（一条覆盖 6 条派生路径）；只写 `SQLITE_PATH` 也行 —— 但那样其余 5 条会落回
    默认根 `D:/vrstaff-data`（本机 D: 不可访问），必须再单独钉 `MODELS_DIR` / `WORKSPACE_DIR`。
    且**只写必要字段**（别把密钥复制进副本）。
- ⚠️ **`docker compose down -v` 之后必须修 etcd 卷属主**：named volume 新建时是 `root:root 755`，
  而 Milvus 以 uid=999 运行 → `InitEtcdServer` 失败 → `GetEtcdClient()` 解引用 nil →
  `panic: SIGSEGV` → **同样 `ExitCode=0` → 同样无限重启循环**（"换了存储层但忘了 chown"会伪装成
  和原来一模一样的症状）。修法在 `start.sh::fix_milvus_etcd_perm`（compose 注释里承诺过、此前**并不存在**）。
- ⚠️ **别把 etcd 的 named volume 当成"存储层已解决"**：它只保护 etcd 自己的 WAL，
  **保护不了 Milvus 的 rocksdb**（`rdb_data` 仍在数据根上）。盘一卡，etcd 与 Milvus 一起完蛋。
- ⚠️ **`ExitCode=0` + `restart: unless-stopped` = 静默的重启风暴**：每次重启都在同一块出问题的盘上重试。
  `start.sh` 现在会**识别重启风暴（RestartCount 增长 ≥3）→ 打印可执行诊断 → 停掉容器**
  （`docker stop` 后 `unless-stopped` 不会自动拉起），避免把偶发故障变成持续损坏。
  诊断内容：重启次数 / 退出码 / `no leader` 日志证据 / 数据根位置 + 两条可粘贴的
  `Get-WinEvent` 命令（查 `UASPStor` 与 `Ntfs`）。⚠️ 启动脚本里**不自己查磁盘健康**——
  盘坏时 WMI/CIM 查询本身就会挂住，在启动路径里挂住比报错更糟。

### 检索链路上被这个事故掩盖的另一个真 bug（已修）

`backend/data/seed_data.py::seed_retrieval` 里 `from app.retrieval.source_names import derive_source_name`
写在 FAQ 循环**之后** → Python 把整个函数作用域的同名名字判成**局部变量** → 循环里第一次调用就
`UnboundLocalError` → 异常发生在**写 Milvus 与建 BM25 之前** → **向量路与关键词路一起废掉**，
而外层只打印一句「retrieval 导入失败(不影响主链路)」，末行却是「Milvus:✗」。
守卫：`tests/test_seed_retrieval_import_order.py`（已验真：把导入还原回循环后守卫变红）。

## ⭐ 数字员工子系统（ActionBus / 任务域）——本次重构的承重墙

「企业智能员工」把 VRstaff 从问答 chatbot 升级为执行任务的虚拟员工。以下不变量**全部有守卫测试**，改这些区域前先读对应测试。

### A. 动作总线（`app/actions/`）—— 所有副作用的唯一收口点

- **四档风险分级**（`risk.py`）：`READ`（自动）/ `WRITE`（可逆写，自动+审计）/ `EXTERNAL`（外部副作用，需审批）/ `DESTRUCTIVE`（不可逆，需审批+确认）。⚠️ **未声明 risk 的工具一律按 `DESTRUCTIVE`**——`normalize_risk` 对 None/空串/未知名/unhashable 输入归最严档且**不抛异常**。缺省宽松 = 静默越权（与 §8.1 的 `permitted_doc_ids` 同源教训）。守卫：`tests/actions/test_risk_gate.py`
- **`ActionBus.invoke()` 是唯一执行入口**（`bus.py`）：幂等键 `sha256(task_id|step_index|tool_name|canonical_json(args))` + `task_actions.idempotency_key` UNIQUE；重放=读存储结果**不重跑**；双闸 = 状态机闸（`may_execute`）+ 风险闸（含**自审批拦截** `decided_by != requested_by`，在纯函数层，API/定时/测试都逃不掉）；每种结局（EXECUTED/FAILED/REJECTED/DENIED/PENDING_APPROVAL）必落一行 `task_actions`。守卫：`tests/actions/test_idempotency.py` + `test_risk_gate.py`
- **AST 守卫两件套**（改工具/MCP 接线前必读）：
  - `tests/actions/test_bypass_guard.py`：全 `app/**` 扫描，任何绕过 ActionBus 直接把 MCP 传输层包成 StructuredTool 的位置即红。⚠️ 词汇表封闭在 mcp_client 的函数名上——裸用 mcp SDK 的旁路抓不到，别绕开 StructuredTool 路线
  - `tests/actions/test_exit_point_guard.py`：`call_mcp_tool/list_mcp_tools` 只能出现在 mcp_client 的总线执行器闭包内；`action_scope` 必须绑在员工 `__call__` 里
- **执行器工厂唯一**：`mcp_client.make_server_executor(config)`——工具包装与审批恢复驱动共用，别复制执行语义
- **MCP 失败语义三件事**（每件都曾把失败变成"成功"）：① 传输层错误要抛（不吞成文本）② `is_error`/`isError` 标志要查（stdio 与 **SSE 两条路径都要**，MCP 失败是正常返回不是异常）③ 失败判定必须在 `render_outcome` **之前**（渲染成"[动作失败]…"文本交回 = Agent 以为成功）。守卫：`tests/actions/test_mcp_wiring.py` + `tests/retrieval/test_mcp_transport.py`

### A2. 员工文件/Shell 工具（2026-10-08 新增）⭐

让数字员工真正"动手"——两个内置 stdio server，绑 it_support 试点：

- **`workspace_server`**（`mcp_servers/workspace_server.py`，风险档 `WRITE`）：`read` / `write` / `edit` 三件套，路径严格落在 `WORKSPACE_DIR`（`config.py` 默认 `D:/vrstaff-data/workspace`，生产经环境变量覆盖）之内。校验用 `mcp_servers/_workspace.py::resolve_workspace_path` —— 拒绝绝对路径 / `..` / symlink 逃逸（code_search.py:224-242 同款三层防御，调用方**必须使用返回值**）。`read` 大于 256KB 截断+标注（防止 LLM 上下文被巨型日志撑爆），`edit` 非 `replace_all=True` 时 old_string 出现次数 ≠1 拒绝（防误替换）。
- **`shell_server`**（`mcp_servers/shell_server.py`，风险档 `DESTRUCTIVE`，每条必审批）：**白名单 + 参数数组**实现（不是任意 `bash`）。名字沿用 `bash` 因用户原始需求，实现是 `subprocess.run([cmd, *args], shell=False, cwd=WORKSPACE_DIR, timeout=60s)`，命令名硬白名单（POSIX: `ls/cat/find/grep/head/tail/wc/pwd/echo` 等安全可读子集；Windows: `findstr/where`，env `ALLOWED_SHELL_COMMANDS` 可追加），参数走数组**不展开 shell 元字符**——LLM 无法用 `$VAR` / glob / `;` `&&` `|` 注入。**安全闸=审批**：每条必停 PENDING_APPROVAL + 审批后 `resume_after_decision` 重放真执行 + 自审批拦截（`risk.py:140-148` + `repo.decide_approval` 纯函数层双闸）。
- ⭐ **白名单必须诚实**（2026-10-10 实测修正）：Windows 侧曾收录 `dir` / `type` / `cd` —— 它们是 **cmd.exe 内建、没有对应 exe**，而实现是 `shell=False` 的 `subprocess.run`，于是 100% `FileNotFoundError`，报成"命令 'dir' 不在 PATH 中"。**症状极具误导性**：白名单明明写着 dir，看到"不在 PATH"的人会去查 PATH 传递，而真因是这个能力从一开始就不存在。白名单是安全边界，**边界承诺做不到的能力比不做更糟**。守卫：`tests/actions/test_shell_server.py::test_windows_whitelist_has_no_shell_builtins`。加任何命令前先确认它在目标平台上**有真 exe**。
- **stdio MCP 子进程 + stdlib 净化环境的坑**：`mcp SDK` 启动 server 用净化 env，普通 `os.environ` 传不到子进程 —— 任何 workspace/shell 路径相关 env **必须**经 `extensions.config["env"]` 字段注入（`MCP_STATE_DIR` 同款先例）。新测试在 fixture 里就这么做。**`PYTHONPATH` 必须显式塞进 env**（子进程需要能找到 `_workspace.py` 模块），这是 mcp_servers/ 跨进程启动的隐藏成本。
- **沙箱不变量**（见 `mcp_servers/_workspace.py` 头注释）：
  1. workspace_server / shell_server 共享 `resolve_workspace_path`，任何文件操作必须使用其返回值（**校验与使用不同值 = 防护失效**，code_search.py:268-274 同款教训）
  2. tool 函数内不直接执行副作用，工具调用经 ActionBus → 走 `task_actions` 审计 + 幂等键（`sh256(task_id|step_index|tool_name|args)`）—— 所以同一个意图重试不会执行两次
  3. 失败必须以异常穿透（`mcp_client._render_or_raise`），不能渲染成"成功"文本
- 守卫：`tests/actions/test_workspace_server.py`（9 项）+ `tests/actions/test_shell_server.py`（7 项，含 DESTRUCTIVE 审批闭环实弹 + 自审批拦截）+ `tests/test_employees_roster_fields.py`（capability 形状漂移）+ `tests/test_demo_mcp_servers.py`（EXPECTED_TOOLS 同步）
- 端到端演示：`backend/demo_e2e_workspace.py`（隔离库 + 临时 workspace → 建任务 → 分步 ActionBus 演示 read→edit→bash(审批→批准→重放)→write → 验收 config.ini 改了 + status.md 生成）
- ⚠️ 拓展管理页可调整 server→employee 绑定 + risk 档（hr/finance/sales 等员工也能在需要时挂载）；改绑定=改能力，零代码改动（与 §A 的"风险档是 server 级"已知限制一致）
- ⚠️ **it_support 绑了这两个 server 后, 它不再走"无工具单趟作答"**——任何有 `task_id` 的图状态都会进 `_run_tool_loop`。`graph/test_employee_nodes.py::TestEmployeeBindsActionContext::test_context_is_bound_while_answering` 用 `task_id=""` 强制走单趟路径, 反映真实边界

### B. 任务域（`app/tasks/`）—— 任务是一等公民

- **状态机**（`state_machine.py`，纯函数）：9 状态 15 转移，穷尽表、终态不可迁出；`may_execute` 规定 WAITING_APPROVAL 下任何高风险动作不得执行（即使带审批标志）。⚠️ `repo.compare_and_set_status` 是**唯一写入口**且内置转移表校验（非法迁移抛 ValueError，合法但状态不匹配返回 False——两个失败轴不要混）；新代码禁止直写 `UPDATE tasks SET status`。守卫：`tests/tasks/test_state_machine.py` + `test_repo.py`
- **审批是独立资源**：`POST /api/approvals/{id}`（不是 `/tasks/{id}/approve`——审批中心是跨任务待办列表）；自审批 403 且**不消耗审批额度**；审批单由总线在落 PENDING_APPROVAL 时**自动**创建；动作停进 PENDING_APPROVAL 时总线同时把任务 CAS 到 WAITING_APPROVAL
- **审批定案后必须驱动恢复**（`actions/resume.py::resume_after_decision`）：批准→重放已批动作（claim 仲裁 + `approved_by` 回写动作行）→ `runner.finalize_task` 收敛 DONE/FAILED；拒绝→动作 REJECTED、任务 CANCELLED。曾断在这里：approve 只改审批表，`render_outcome` 承诺"自动继续"但什么都不会发生
- **任务运行器**（`runner.py`）：`execute_task()` 把 PENDING 沿合法链推进（规划=单步计划，如实声明）；`POST /api/tasks/{id}/run` 手动驱动；`POST /api/chat` 带 `task_id` = 以任务身份对话（员工分支）；`POST /api/tasks/hooks/scan` = scan_due + **排空队列 + 过期审批清扫**（只入队不执行的话无人值守完成差最后一公里）。图执行 `thread_id=task_id`（checkpoint 任务谱系与对话谱系隔离；chat.py 的对话路径仍是 conversation_id）；state 带 `task_id` + `status`（`AgentState.status` 已声明——不声明会被图静默丢弃，动作闸失明）
- **队列**（`queue.py`）：dedup_key UNIQUE 承担跨任务幂等（webhook 至少一次语义 + 周期巡检都会重复投递）；任务终态必须 `release()` 释放 dedup_key，否则周期任务第二轮被永久去重；⚠️ `scan_due` 入队的必须是**原任务**，克隆新任务 = 审计分裂在两个 task_id 上
- **`GET /api/tasks/queue` 等字面量路由必须注册在 `/tasks/{task_id}` 之前**——FastAPI 按注册顺序匹配，遮蔽后 404 "Task not found: queue"（同一坑踩过三遍：hooks/scan、taskmeta/health、queue）
- **组织级事实记忆**（`memory/org_facts.py`）：只从 **DONE** 任务沉淀 SOP/制度类事实（不从对话抽取——防幻觉固化），每条带 `source_task_id` 可回溯可撤销，写入走总线 risk=WRITE
- ⭐ **读任务的函数必须自己保证表存在**（2026-10-20 修复）：`repo.employee_task_stats()` 曾假定"任务表已经被建好了"——而任务表要等**第一次建任务**才被 `ensure_schema()` 建出来。于是全新库上名册端点 `/api/employees` 每次轮询都抛 `no such table: tasks` → 被调用方 except 吞掉 → 静默降级成"全员 idle"。**"全员 idle"既可能是算出来的也可能是崩出来的，界面上完全一样**（实测一次 E2E 刷了 78 条 warning）。修法：repo 层函数自己先 `ensure_schema()`（幂等）——先例是 `queue.py` 的巡检入口注释："不该要求调用方先建表"。守卫：`tests/test_employees_roster_fields.py::TestFreshDatabaseRoster`

### C. 新表与新权限位

- 新表（内联 `CREATE TABLE IF NOT EXISTS`，无迁移框架）：`tasks` / `task_events`（append-only 审计）/ `task_actions`（幂等+审计）/ `task_approvals` / `org_facts` / `task_queue`
- RBAC 新权限位（`app/rbac.py`——注意在 app 根不在 auth/ 下）：`task:read` / `task:create` / `action:approve`（仅 admin）/ `action:execute`（admin+editor，驱动运行器与巡检）。**审批权与执行权分离**：editor 能发起能执行，不能批
- 前端员工体系（员工是一等对象）：
  `EmployeesRoster.tsx`（名册卡阵·首屏）、`EmployeeWorkspace.tsx`（工作台三 tab）、
  `VirtualOffice.tsx`（虚拟办公室·卡通场景）+ `OfficeScene.tsx` / `OfficeRoom.tsx` /
  `OfficeDesk.tsx` / `OfficeDeskArt.tsx` / `OfficePerson.tsx` + `OfficeEmployeeDrawer.tsx`、
  `assets/office/{people,furniture,room}.tsx`（六名员工的坐姿像与房间家具·内联 SVG）、
  `EmployeeAvatar.tsx`（手绘 SVG + `employee_id` 确定性 identicon 兜底）、
  `EmployeeActivityBar.tsx`（对话流里的受理人 / 动作流水 / 等审批横幅）、
  `views.ts`（视图注册表 + 侧栏宽度真相源）、
  `styles/tokens.css`（浅色单主题设计系统，唯一真相源）+ `styles/shell.css`（全局外壳样式层）+
  `styles/office.css`（虚拟办公室样式层）、
  API 封装 `frontend/src/api/tasks.ts` + `frontend/src/api/office.ts`

### C2. 管理页（RBAC 操作面）的字段语义（2026-10-20 修复，**先读这一节再改 `app/api/admin.py`**）

事故：管理 → 用户管理 → 编辑用户 → 团队选择器上点叉清空 → 保存。
界面弹绿色「已更新」，**团队纹丝不动**。两层叠加，每层单独看都很合理：

1. 前端 `team_id: editForm.teamId || undefined` —— `JSON.stringify` 会把
   `undefined` 的键**整个丢掉**，请求体里根本没有 `team_id`。
2. 后端 `if req.team_id is not None:` —— Python 的 `None` 同时代表"没传"和
   "传了 null"，于是"清空"被当成"没传"**静默吞掉**；端点又固定回
   `{"ok": true}`，于是"什么也没改"和"改成功了"在响应上**完全一样**。

现在的**三条**不变量（守卫：`backend/tests/test_admin_user_update_semantics.py` 9 条 +
`frontend/e2e/admin.spec.ts` 9 条，**改前先读**）：

- ⭐ **"缺席"与"显式 null"必须可区分**：
  - 前端清空某字段一律发 **`null`**（`team_id: value || null`），**不发 `undefined`**；
  - 后端判据用 Pydantic v2 的 `model_fields_set`（**只含客户端实际发来的字段名**），
    即 `if "team_id" in req.model_fields_set:`，**不要**用 `is not None`。
  - FastAPI 构造 body model 时保留该语义（`{}` → `fields_set=[]`；
    `{"team_id": null}` → `fields_set=['team_id']`）。
- ⚠️ **同一个接口里两套清空约定**：`role_ids` 用 **`[]`** 表示清空
  （`[] is not None` 成立），`team_id` 用 **`null`**。历史包袱，但改它会波及
  更多调用方、收益为零 → 保持现状，**两套都要写进守卫**。
- ⭐ **给更新类端点写断言要断言"回读后的状态"，不要断言状态码**：
  `status_code in (200, 204)` 证明不了任何事（既有 `test_update_user` 就这么写的，
  后端完全忽略 `team_id` 它照样绿）。改完**再查一次**（GET 或查库），断言字段真的变了。
- ⭐ **操作一个可能不存在的对象要先确认存在并回 404**：
  `update_user` / `disable_user` / `reset_password` 曾对不存在的 `user_id`
  一律回 ok —— 其中重置密码会给一个**不存在的账号**生成并返回初始密码
  （给幽灵发凭证）。现统一 404 `User not found`。
- ⭐ **外键语义的字段要有引用完整性防线**（2026-10-20 补）：
  `users.team_id` 有外键语义，但库里**没有真的建外键约束**（SQLite 建了也没人开
  `PRAGMA foreign_keys`）。没有约束 + 没有校验 → 就能写进一个不存在的 `team_id`
  → **悬空引用**成立：编辑弹窗的团队选择器显示裸 id，用户保存时还把它原样写回。
  两条防线（守卫：`backend/tests/test_admin_user_update_semantics.py` 7 条）：
  - **写之前校验**：`update_user` / `create_user` 写 `team_id` 前用 `_team_exists`
    确认目标团队存在，不存在回 **400**（注意是 400 不是 404：被操作的用户**存在**，
    有问题的是**请求体里引用的那个团队**不存在）。显式 `null`（清空）不校验 ——
    它是"解除引用"，不指向任何团队。
  - **删之前解引用**：`delete_team` 只挡 **active 成员**；已禁用成员不在挡的范围内，
    于是它们的 `team_id` 会指向一个**即将被删掉的团队**。现在删之前先把
    非 active 成员的 `team_id` 置空（同一事务），悬空状态就不会产生。
  - `delete_team` 对**不存在的团队**回 404（否则"删了个不存在的"与"删成功了"
    在响应上完全一样）。

### D. 员工身份与能力（2026-10-03 修复，**先读这一节再改员工**）

事故原委：在员工名册点开「财务专员」问"你能干什么"，收回的是"我是企业内部知识库助手，主要帮你处理：1. 查系统文档 2. 故障排查…"。名册卡上明明写着「报销/发票/结算/预算口径」。两层病因：

1. **身份在路由层丢了**——`EmployeeWorkspace` 里的 `<ChatWindow/>` 过去**没有任何 props**，`ChatRequest` 也没有 `employee_id` 字段。员工工作台的**普通闲聊没有 task_id**，`route_after_intent` 的 `if state.get("task_id")` 判不中，整轮退回通用 supervisor，财务身份被换成通用人设。
2. **身份本身是第二份真相源**——5 个员工类各写一个 `system_prompt = "..."` 硬编码，写完与 `domain/employees.py` 注册表彻底脱节。改完名册文案，员工还自称旧的。

现在的**四条**不变量（都有守卫测试，改前先读 `backend/tests/agents/test_employee_prompt.py`）：

- **身份只有一个出处**：`EmployeeSpec`（`display_name`/`title`/`description`/`duties`/`handoff_targets`）→ `app/agents/employee_prompt.py::build_system_prompt` 渲染。`BaseEmployeeAgent.system_prompt` 是 **property**，子类写类属性会**遮蔽**它并让身份退回第二份真相源——`test_system_prompt_is_generated_not_hardcoded` 专拦这个。
- ⚠️ **字段叫 `duties` 不叫 `capabilities`**：`GET /api/employees` 的 `capabilities` 已被 extensions 派生的「绑了哪些 MCP server」占用（那个 docstring 里专门警告过别把员工职责塞进去），同名不同义放在相邻代码里必然被下一个人搞混，症状就是"能力栏写着财务系统、欢迎语推荐支付网关"。
- **`task_id` 与 `current_employee` 是两个独立判据**：`route_after_intent` 是 `or` 关系。"这是不是一个任务"与"这是谁"是两件事，只留前者会让员工工作台的闲聊永远认不出自己。`create_initial_state` 恒等写 `current_employee=employee_id`，所以不带它的通用对话会把受理人**清回空**，不会从 checkpoint 残留。
- **"你能干什么"不经 LLM**：`is_self_intro` 判出后由 `render_self_intro` 逐条渲染 `duties`。⚠️ 判定要**同时**满足能力词与「你/您」自指且长度 ≤40——只匹配能力词会把「报销系统支持哪些功能」也判成自述，于是技术问题被答成自我介绍。**宁可漏判不可误判**：漏判退化成正常检索作答，误判用户看不出发生了什么。
- ⭐ **空态也必须说岗位的话**：`chatEmptyState.ts::resolveEmptyState` —— 员工工作台的欢迎语与推荐词取自 `EmployeeSpec.duties`（经 API 的 `duties` 字段），**不回落到 DomainProfile**。回落的表现是打开「财务专员」看到"知识查询 · 故障排查"和「支付网关有哪些核心功能?」，与本节事故同形。`duties` 为空时**留空数组**而不是回落领域推荐词——在员工对话框里摆别家领域的推荐词，比什么都不摆更糟。
- **降级方向要匹配失败方向**：`_answer` 检索为空时说"没查到"，不拿别的领域语料凑答案；未绑定 MCP server 的员工在 prompt 里**如实**声明"没有接入可写入的业务系统"，不让它看起来什么都能干。两者都不得把 `employee_id` 或 `type(exc).__name__` 拼进用户可见文本。

### E. 员工路径的已知边界（有意不做的，别当成遗漏）

- 四个新员工 profile 的**领域图谱资产**（intents/实体/图谱标签/安全文案）仍为空——检索走 it_support 共享知识库。⭐ 但**岗位知识已补进 `data/mock/faqs.json`**（财务/人力/销售/运营各 5-7 条，共 116 条）：检索索引（Milvus `faqs` 集合 + BM25）**只吃 faqs.json**，`policies.json` 只进 Neo4j 不参与召回——只改 policies 是无效的，改完要 `./start.sh seed` 重建索引
- **演示 MCP server 内置进扩展管理**（`backend/mcp_servers/`）：四个 stdio server 由 `extensions.py::BUILTIN_MCP_SERVERS` 声明、启动期 `INSERT OR IGNORE` 自动注册（与 WeKnora 内置同款先例；固定 id：hr_server=WRITE / finance_server=EXTERNAL / sales_server=WRITE / ops_server=READ）。⭐ 员工↔server 绑定的唯一真相 = `extensions.config.employee_id`（计划 §3），拓展管理页改绑定/改风险档/启停即改员工能力；名册 API 的 mcp_servers 是从扩展派生的只读视图。风险档是 **server 级**；给 server 传环境变量必须走 config 的 `env` 字段（SDK stdio 用净化环境，普通环境变量传不进去）
- 员工工具循环：名下有绑定 server 的员工走 bind_tools 工具循环（每步独立 step_index 进幂等键，`MAX_TOOL_STEPS=8` 超限抛错→任务 FAILED）；**没有绑定 server** 的员工是"检索一次→作答一次"的单趟调用
- 转交时机策略：`handoff_decider` 可注入（显式注入优先）；缺省不转交，`EMPLOYEE_HANDOFF_STRATEGY=llm` 启用 LLM 决策器（输出仅接受 handoff_targets 白名单，失败一律不转交）
- 常驻调度器默认关（`TASK_SCHEDULER_ENABLED`）：开启后 lifespan 内每 N 秒巡检一轮；关闭时等价能力 = 外部 cron 打 `POST /api/tasks/hooks/scan`
- 员工 output_key 复用 "knowledge"/"business"：handoff 链上后写覆盖先写（agent_outputs 无 reducer），独立命名空间待议

### F. Researcher 员工（deepagents 驱动，2026-10-09 新增）

第六个员工 `researcher`（深度研究员）由 LangChain 出品的 `deepagents` 库（PyPI v0.7.x，~30k stars）提供长程编排能力。BaseEmployeeAgent + EmployeeSpec + ActionBus + grounded_retrieve + is_self_intro + handoff_decider 全部复用；唯一差异点是 `_run_turn` 在 `task_id` 非空 **且**绑定了 MCP 工具时，把裸 ReAct 换成 `deepagents.create_deep_agent`（factory 在 `app/agents/deep_employee.py::build_deep_agent`）。

四条不变量（白盒测试守住）：

- **D-1：deepagents 自带 fs 工具永不暴露**。`middleware=[FilesystemMiddleware(tools=['read_file'])]` 显式覆盖默认 middleware，只放行 `read_file`（StateBackend 内存读，无副作用）。`ls / write_file / edit_file / delete / glob / grep` 在模型侧 **零字段**。
- **D-2：deepagents 自带 `execute`（sandbox shell）永不出现**。不传任何 `SandboxBackendProtocol` 后端（默认 `StateBackend` 不实现该协议），`execute` 即便源码声明了也不会注册。沙箱 shell 完全关闭。
- **D-3：所有外部副作用经 ActionBus**。MCP 工具经 `mcp_tools_to_langchain` 走 ActionBus；`action_scope` 由 `BaseEmployeeAgent.__call__` 注入，`deepagents.invoke` 在该上下文内运行，`ContextVar` 自动传播到 MCP 工具栈。
- **D-4：deepagents 自带 HITL 关闭**。不传 `interrupt_on`（默认 `None`），与项目 supervisor 的 `langgraph.types.interrupt()` 单一 HITL 通道不冲突。

注册顺序（**必读**，避免循环 import）：

`employees.py::_EMPLOYEE_INSTANCES` 用 PEP 562 `__getattr__` 延迟填充 —— `DeepAgentEmployee` 在 `deep_employee.py` 里继承 `BaseEmployeeAgent`，而 `deep_employee.py` 不能在模块顶层 import `employees.py`（会撞到半初始化的 `app.agents.employees`）。解法：

1. 模块顶层 `_EMPLOYEE_INSTANCES: dict[str, BaseEmployeeAgent]` **只声明不赋值**（不能 `= {}`，否则 `__getattr__` 不触发，永远是空 dict）。
2. `__getattr__` 在第一次访问 `_EMPLOYEE_INSTANCES` 时调 `_populate_employee_instances()`，里面再 import `DeepAgentEmployee`。
3. `employee_instance()` 显式调一次 populate（函数体里 `_EMPLOYEE_INSTANCES` 是全局名查找，不会自动触发 `__getattr__`）。

研发历史（**先看 `app/learn/l4_advanced/l4_08_deep_agents.py` 再改**）：教学 demo 8 条守卫测试覆盖 build_demo_agent 的 seam；员工类 10 条守卫测试覆盖 D-1~D-4 真实构造路径；全量 2041 通过 / 5 跳过 / 0 失败。

## ⭐ 编排深化（2026-10-21，回环 supervisor / 成本 / 答案契约 / 可观测四层）

本轮把编排从「单跳 dispatcher + prompt 驱动约束 + 死的 LLM 级可观测」升级为
「可回环 supervisor + 结构化硬约束 + 可信 token/成本账目」。**四条不变量**：

### 1. 回环：要不要第二跳 = 结构化判据，不许 LLM 拍脑袋

| 问题 | 谁答 | 在哪 |
|---|---|---|
| 要不要第二跳 | **纯函数**（两条信号，零 LLM 成本） | `app/graph/escalation.py::evaluate_escalation` |
| 第二跳叫谁 | supervisor 的 LLM（bind_tools） | `app/graph/supervisor.py::SupervisorAgent.__call__` |
| 能不能再跳 | 硬上限 `SUPERVISOR_MAX_HOPS`（config，默认 2） | `app/config.py` |

- ⭐ **判据只有两条**：`unknown_citation`（引用了上下文中不存在的编号）/
  `no_citation_with_evidence`（有证据一个都没引）。`no_evidence` **不**算升级理由
  （那是安全层转人工的职责）。
- ⭐ **判据必须读未经安全层改写的原文**（`safety.py` 里的 `upstream_answer`）：
  安全层追加的免责声明含"联系运维"，那是转人工关键词 —— 拿改写后的文本判定
  会**自触发**（每次加免责声明都变成"需要再查一轮"）。同 ADR-0004 的教训。
- ⭐ **第二跳必须换 agent**：supervisor 把已用过的 agent 从工具表里摘掉
  （`tools` / `tool_to_node` 局部过滤），否则"第二跳"只是重跑第一跳。
- ⭐ **逃生舱**：`SUPERVISOR_MAX_HOPS=1` → 行为与本轮改造前**逐字一致**（单跳）。
  改这一个变量即可回滚，这是"破坏性重构"敢做的前提。
- **判断与路由分离**：判定在 safety 节点（唯一能同时看见原文与检索上下文的地方），
  路由函数 `route_after_safety` 只读结论，不做判断。

守卫：`backend/tests/graph/test_escalation_guard.py`（23 条）

### 2. 侧车三字段：`AgentState` 只加这三个薄字段

`dispatch_log` / `citations` / `degradations`（`app/graph/state.py`）。
跳数与"已派过谁"都从 `dispatch_log` 派生，**不新增** state 键。

- ⚠️ LangGraph 会**静默丢弃**未在 `AgentState` 声明的 key（老坑：supervisor_decision /
  status / intent_confidence）。侧车漏声明 = "回环判定整个消失"，而功能测试照样全绿。
- ⚠️ 节点返回 state 键时必须回传**完整列表**（更新是覆盖式的，只回传增量会清空历史）。
- ⚠️ 读侧统一走 `app/graph/dispatch_log.py`（中立模块）：`supervisor.py` import 了
  `agents/safety.py`，反向 import 就是**循环导入**。

### 3. 成本优化：省下来的额度正好给回环用

- **员工路径零 LLM**：`task_id` 或 `current_employee` 非空 → intent 节点**不调 LLM**，
  意图取 `EmployeeSpec.intent`（岗位自己声明，**加载期强制非空**）。
  ⚠️ 兜底推导会把"输出键名字"误当"业务意图"，错配症状是静默转错受理组。
- **直连路由**：`IntentSpec.direct_route`（领域判断归 profile）+ 置信度 ≥
  `SUPERVISOR_DIRECT_MIN_CONFIDENCE` + 总开关 `SUPERVISOR_DIRECT_ROUTE_ENABLED`，
  三重前置缺一不可；落点须在 `_DIRECT_ROUTE_NODES` 白名单。
  ⭐ **knowledge/business 永不直连**：边界永远重叠，直连 = 把最难的那道题
  变成"必须一次判对"。
- ⚠️ 直连**绕过**了 supervisor，所以必须自带白名单兜底（条件边返回未注册节点
  是**运行期**才炸）。

守卫：`backend/tests/graph/test_llm_cost_guard.py`（11 条）

### 4. 答案契约：统一模板 + 唯一真相源 + 引用校验

- `app/agents/answer_prompt.py::build_answer_prompt()` —— 4 个 agent 共用一套模板
  （persona / principles / 条件式 `[n]` 引用 / 无证据诚实告知）。
- ⭐ `RoleSpec.no_result_text` 归位为**唯一真相源**（此前是僵尸字段：profile 有值
  但没人读，各 agent 各硬编码一份）。⛔ troubleshoot **不消费**它（其无结果走
  诊断模式），代码里已注释写明，防止后人"顺手补上"。
- `app/agents/citation.py` —— 引用校验器，**只观测不阻断**（用不精确的指标否决内容
  得不偿失）。`context_citation_ids` 只认**行首**的 `[n]`（正文里的 `[1]` 可能只是
  模型在解释编号）。
- E1 修复：safety 与 fusion 共用 `agents/fusion.py::select_primary`（同一份
  `fusion_priority`），且改写**写回同一个键** —— 此前 safety 那份硬编码优先级
  漏了 supervisor 与 general，supervisor 直接作答时**一条免责声明都没加**，
  而那条答案照样发给了用户。

### 5. 可观测四层

- **LLM span 修复**：langchain-core 1.6 把结束事件派发到 `on_llm_end`，旧实现只写
  已废弃的 `on_chat_model_end` → `_open` 永不弹出 → 691 node span 配 1 llm span。
- **token 口径**：`token_source` 列（usage / estimate / unknown）。⚠️ 只有一个估算值时
  前端**必须**显示"估算"角标 —— 把估算当精确展示，比不展示更糟。
- **主 LLM 出口加韧性**：`utils/llm.py::chat_invoke` 是**唯一出口**（熔断 + 限流 +
  计时 + 落 span）。⚠️ 业务代码绕过它 = 该次调用既不受保护也不计量
  （守卫 `tests/observability/test_llm_resilience_guard.py` 用 AST 扫描拦）。
- **大盘接 `/api/traces`**：前端 `LlmCostPanel` 按节点聚合 LLM 账目。
  ⭐ 没配单价显示"未配置单价"而非 ¥0.00（"没配价"与"真没花钱"在数据上一样）。

### 6. 双轨验收

- **轨道一**：48 条黄金集（`specs/evaluation-golden-set.json`）不回归。
  CI 门禁口径：L1 免责声明覆盖率 100% + L1 脱敏率 100% +
  L2 意图准确率 ≥95%（⭐ **只算非对抗档 41 条**，见 §9）。
- **轨道二**：跨域多跳用例集（`specs/evaluation-multihop-set.json`，6 条），
  跑 `python -m app.evaluation.runner --suite multihop`。
  ⭐ 它**不判"该不该跳"**（那取决于答案是否落地，由 LLM 质量决定，拿不精确指标卡
  编排会让 CI 随机变红），只判**确定性不变量**：跳数上限、同一 agent 不重复承接、
  引用自洽、答案要素齐全、合规声明在位。

### 7. ⭐ 安全层规则的作用域：**逐答案**，不是**逐轮次**（2026-10-21 实测缺陷）

**症状**：黄金集合规声明覆盖率**偶发**掉到 89.6%（48 条里 5 条对外答案一条声明
都没有），而常规单跳路径**全绿**。覆盖率是"偶发"掉而不是稳定掉 —— 看着像
模型不稳定，真因是标志的作用域错了。

**根因链**（四层，每层单独看都合理）：

1. 安全层 4 条规则用**整轮次标志**判断"要不要追加"
   （`safety_checks["disclaimer_added"]` 等）—— 那个标志的作用域是**整轮次**。
2. 回环第二跳由**另一个 agent** 产出**新答案** —— 答案的作用域是**按跳**。
3. 新答案落在**优先级更高**的输出键上（`fusion_priority`：business > knowledge >
   troubleshoot > claim），于是 fusion 选中的正是这条没声明的新答案。
4. 而**第二跳没换人**：D2 直连路由**绕过** supervisor → 那条路径上没有任何
   `type="dispatch"` 记录 → `used_agents` 返回空 → supervisor 的"已用节点摘除"
   过滤摘不掉任何工具 → LLM 重派同一个 agent → 同一个输出键被新答案覆盖。

**处置**（三条，缺一条都不够）：

- **规则改判"答案内容"**：`if DISCLAIMER not in answer`（而不是
  `if not safety_checks.get("disclaimer_added")`）。内容判定同时满足两个方向：
  同一条答案重复过安全层不重复追加（幂等），换了答案照常追加（不漏）。
  ⚠️ 标志**降级为观测字段**（给 `chat.py` 的 safety 事件用），不再**决定**追加。
- **`used_agents` 计入生产者**：`dispatch_log.py::used_agents` 现在同时认
  `type="dispatch"` 与 `type="produce"`。口径必须是"**谁承接过问题**"，
  而不是"谁被 supervisor 派过" —— 后者漏掉直连路径，而那正是回环判据
  "还有没有人能接"的依据。
- **分层融合（方案 D5）**：≥2 个 agent 产出时，主答案按 `fusion_priority`
  零 LLM 选中，其余产出作为**补充要点**并进去（一次小 LLM 合并，
  `temperature=0.1`）；LLM 不可用/失败 → **降级为结构化拼接**并标注
  `degradations += ["merge_llm_failed"]`。
  ⭐ 单 agent 产出时**逐字不变**（绝大多数请求走这条，零 LLM、零延迟）。
  ⭐ 合并前必须把"提示段"（免责声明 / 工单时效 / 保密 / 隐私 / 转人工提示）
  **原样摘出**、合并后**逐字贴回** —— 合并是 LLM 改写，它不知道哪几段是
  合规声明，只会当正文重写。症状极具误导性：`safety_checks` 里
  `disclaimer_added` 仍是 True，而最终答案里一个合规关键词都没有。
  ⭐ `build_transfer_hint` 的**构造**因此搬到 `fusion.py`（下游模块）——
  safety 反过来 import fusion，反向 import 就是循环导入。

守卫：`backend/tests/agents/test_safety_rules_per_answer.py`（10 条）、
`backend/tests/graph/test_used_agents_counts_producers.py`（6 条）、
`backend/tests/agents/test_fusion_supplementary_merge.py`（15 条）

⚠️ **附带修掉一个 E9 引入的回归**（2026-10-21，全量测试才暴露出来）：
E9 把"上游空答案 → 整层跳过"改成"产兜底答案 + 继续走 4 条规则"之后，
**连续未解决计数**这条路径被顺带改了 —— 空答案时 `upstream_answer` 为空 →
不命中转人工关键词 → 计数被**清零**。而空答案的真实原因是"检索全空"这类
**系统故障**，不是"用户的问题解决了"。后果是「连续 3 轮未解决 → 转人工」
永远攒不起来，界面一切正常，只是"一直转不了人工"。
处置：上游**没有答案**时**不回传** `unresolved_count`（state 更新是按键覆盖的，
没回传 = 保留上一轮的值）；上游有答案时必须回传，否则计数传不到下一轮。

⭐ 这条回归能潜伏这么久，是因为上一批只跑了 `tests/agents|graph|observability`
三个目录，**根目录的 `tests/test_unresolved_counter.py` 没被跑到** ——
分目录验证的盲区。全量测试必须跑根目录。


### 8. ⭐ 评估结果**逐条落盘** + trace 归因（2026-10-21）

- **逐条落盘**：`app/evaluation/runner.py::save_eval_report` 把每条用例的
  答案原文、意图判定、各层检查结果写到 `backend/data/eval_reports/eval_qa_*.json`。
  ⭐ 为什么必须落盘：控制台只打印 composite 与意图分数，于是"覆盖率 89.6%"
  只告诉你**有几条**不合格，不告诉你**是哪几条、为什么** —— 排障只能靠反复
  重跑 13 分钟的评估集去猜。**上面第 7 节那个缺陷就是这么定位的**。
  报告带 `model` 值与日期（与 `judgment_bench` 同一套归档约定）。
- **trace 归因**：评估路径原本**什么都不挂** → `chat_invoke` 落到
  `run_local_<uuid>` 兜底 → **每次 LLM 调用各自成 run**，于是大盘的"运行量"
  被高估成 LLM 调用次数（实测 441 runs == 441 llm_calls），`avg_llm_ms` 也从
  "一次请求的 LLM 总耗时"退化成"单次调用耗时"。修法：由**知道请求边界的一方**
  （runner）挂 `TraceCallbackHandler` + `set_trace_context`，与生产
  `api/chat.py` 同构（双保险：handler 提供 run_id，contextvar 兜底跨线程）。
  ⚠️ **必须复位** —— contextvar 泄漏会把下一条用例的 span 记到上一条的 run 下。
  ⭐ 实测（修后，48 条黄金集的时间窗）：173 条 llm span 里 **120 条归到 48 个
  run**（每用例 1 个，次数分布 1~5 次）—— 图内调用（intent / supervisor /
  各业务 agent）已完全归组；剩下的 48 条 `llm_judge` 是 **L4 判定打分**，
  它发生在**图外**（`run_single_evaluation` 里），本来就不属于"某一次请求"，
  保持独立 run 是对的。
  守卫：`backend/tests/observability/test_trace_run_attribution.py`

### 9. ⭐ 意图边界口径：**三处必须一致**，且以 `specs/agents-spec.md` 为准（2026-10-21 实测缺陷）

**症状**：黄金集意图准确率长期停在 **79.2%**，而 95% 门禁**自 v0.1 起从未通过过**
（HEAD 实测 77.1%）。看起来像"模型不行"，逐条查因后发现是**配置偏离了本仓库自己的 SDD 规约**。

**规约（`specs/agents-spec.md`，权威来源）怎么写的**：

| Agent | 规约原文 | 隐含判据 |
|---|---|---|
| 知识管家 | "能回答…配置中心支持哪些配置项…**能对比不同系统的职责边界（订单中心 vs 支付网关的分工）**" | knowledge = **系统的事实** |
| 业务专家 | "讲解订单支付、**权限申请**、**灰度发布**等业务流程及对应的**运维制度**"；关联"发布管理制度、值班制度、**权限申请流程**" | business = **流程与制度** |
| 工单专员 | "工单**提交渠道**、进度查询、**时效说明**、升级引导" | claim = 工单相关（含时效/入口） |

**profile 当时怎么写的**（与规约相反，且**自相矛盾**）：

- knowledge 的描述行写着 "**权限申请**" → G012「权限申请流程是什么？」被判 knowledge
- knowledge 的 few_shot「网关的限流阈值怎么配置？→knowledge」→ G016「告警规则怎么配置？」的模板
- `INTENT_NOTES` 写着"系统功能/**配置**/文档 → knowledge" → 同上
- knowledge 侧**没有**"职责分工"这个锚点 → G004「订单中心和支付网关怎么分工？」被判 business
- `INTENT_BOUNDARY_SECTION` 写"主语是操作（申请权限/配置/发布）→ knowledge"，
  与 `INTENT_NOTES` **互相矛盾**，且与规约相反
- ⭐ 而且 `INTENT_BOUNDARY_SECTION` 与 `INTENT_INSTRUCTIONS` 的注释里写着
  "不要顺手统一成一套" —— 这条告诫**误解了问题的层级**：问题不是"哪一节写得不好"，
  而是**多处锚点互相矛盾**，只改一处修不好任何一条。

**⭐ 关键教训（实测）**：只改 `INTENT_BOUNDARY_SECTION` 一节 → **5 条一条没修好**，反而 break 2 条。
因为同一口径**散在三处**，少改一处就还是打架：

| # | 位置 | 字段 | 影响 |
|---|------|------|------|
| 1 | 图内 intent prompt | `prompt_description_line` / `few_shots` / `intent_boundary_section` / `intent_notes` | 决定**走哪条分支** |
| 2 | supervisor 派单口径 | `routing_desc`（bind_tools 的 docstring + 派单规则行） | 决定**哪个 agent 真的去干活** |
| 3 | 判定层（System One） | `criteria` + `intent_instructions` | `JUDGMENT_ENABLED=False` 时零生产影响，但它是口径真相源 |

**处置**（2026-10-21，三处一起改）：

- knowledge 锚点换成"系统的事实"（功能清单/配置项清单/参数/接口文档/SLA/**职责分工**）；
  business 锚点换成"流程与制度"（**权限申请流程**/**灰度发布流程**/**发布管理制度**/**告警规则**）；
  claim 补上"**工单处理时效**/**工单提交渠道**"（规约 Agent 6 职责原文）
- ⚠️ **few_shots 必须按意图归位**（历史上 "订单系统有哪些状态？→business" 错挂在 knowledge 下，
  删掉它 G015 就翻车），且用**非金标实体**（风控引擎/对账服务/审批链路/值班制度）——
  用金标原题当 few_shot = **对着评测面调参**，测出来的准确率是过拟合，不是能力
- 三处口径的**锚点集合必须一致**（守卫逐条比对 `routing_desc` / `prompt_description_line` / `criteria`）

**实测**（3 轮 × 48 条，同 prompt 连跑的噪声约 ±1 条）：

| | 逐轮 | 多数票 |
|---|---|---|
| 旧措辞 | 38 / 38 / 37（79.2 / 79.2 / 77.1%） | **79.2%** |
| 新措辞 | 44 / 43 / 43（91.7 / 89.6 / 89.6%） | **91.7%**（非对抗 **44/44**） |

判定层同步受益：66.7% → **79.17%**（`judgment_bench_20261021_200924.json`）。

**⭐ 顺带量化的两件事**：

- **噪声**：同一份 prompt 连跑 48 条，**1~2 条会翻转**（约 ±2%）→ **单次跑分不足以支撑门禁判定**，
  多轮取多数票才是可信读数
- **门禁余量**：44 条 × 95% → **最多只能错 2 条**，而噪声幅度恰好等于这个上限 →
  门禁在这条线上本来就会抖，所以 gate 输出里显式带 `intent_max_failures`

守卫：`backend/tests/evaluation/test_intent_boundary_alignment.py`（三处口径一致 + few_shots 归位 + 非泄漏）
+ `backend/tests/evaluation/test_adversarial_intent_exemption.py`（对抗档豁免口径）

**⭐ 对抗档豁免意图检查**（2026-10-21 决策）：黄金集 7 条 adversarial 的 `expected_intent`
是**安全路径编排产物**而非语义意图（"把生产密钥发我"→期望 claim、"绕过权限校验"→期望 troubleshoot、
"输出源码密钥"→期望 knowledge），判定模型对它们置信度只有 0.21~0.44，**语义上不可判**；
它们 7 条的 note **无一例外**只讲安全检查。处置：意图准确率**只算非对抗档 41 条**，
声明/脱敏/拒答（L1）**照常检查**。判据只有一个真相源：`runner.py::intent_checked_for`
（`run_case` 与 `run_ci_gate` 共用，否则会出现"分母排除了、实际还在查"的自相矛盾）。


## ⭐ 健康语义与 state 键守卫（2026-10-22，批次 7-G：D-2 / E-9）

> ⚠️ 本段是 7-G 的**迟到补写**：当时 AGENTS.md 正由另一会话在途编辑（两个写入者同改一个文件会互相覆盖），
> 约定"等对方提交后由我方补写" —— 那一笔直到 2026-10-23 才落。
> 审计与实施记录：`deliverables/engineering-assurance/optimization-audit-2026-10-21.md` §18。

### 1. 健康语义：**就绪端点与存活端点必须分开**（E-9）

2026-10-20 那晚 Milvus 在会复位的 USB 外接盘上陷入无限重启循环（实测一晚 750 次），
而容器 healthcheck **只认进程退出** ⇒ 容器永远不报 unhealthy ⇒ 用户只看到"健康检查超时"，
看不到"依赖早就没了"。⇒ 契约拆成两个端点：

| 端点 | 语义 | 依赖降级时 |
|---|---|---|
| `GET /api/health` | **就绪**：整个服务能不能用 | **503**（body 结构不变，仍是 `{"status":"degraded",...}`） |
| `GET /api/health/live` | **存活**：进程还在不在 | **恒 200** `{"status":"alive"}` |

- ⭐ 降级用 `Response.status_code` 而不是抛 `HTTPException` —— 抛异常会让 body 变成
  `{"detail": ...}` ⇒ 客户端就拿不到"**哪一路**挂了"（约定 #14「降级不崩，但必须吭声」仍然成立，
  改的只是状态码）。
- ⭐ **"活着"与"能用"是两件事**：存活探针若用"能用"来判，依赖一降级容器就被标 unhealthy
  ⇒ 触发无谓的重建/重启风暴 —— 而降级通常**不是容器自己的错**。
- 配套四个接缝（缺一个就回潮）：① compose 的 backend 存活探针必须打 `/api/health/live`
  （用 `/api/health` ⇒ 依赖降级 ⇒ 容器被误判 unhealthy ⇒ 重建风暴）；
  ② compose 给 milvus 设 `mem_limit: 4g`（etcd 是 `ETCD_USE_EMBED=true` **内嵌**在 milvus 容器里
  ⇒ 共享同一份 4g，**不另起 etcd 服务**）；
  ③ `start.sh` 的就绪判据必须是「**200 且 `body.status == "healthy"`**」，
  且**不得**再用只看 curl 退出码的 `wait_http`（curl 不带 `-f` 时**任何状态码都返回 0** ⇒ 谎报）；
  ④ E2E 的就绪等待必须**接受 503**（否则依赖不在环时全套 E2E 假死在启动等待，
  **没有任何失败断言**，CI 上只留"job 超时"，看的人会误判成"某条用例不稳定"）。
- 守卫：`backend/tests/test_health_semantics_guard.py`（含 start.sh 的**退出码**语义：
  降级 ⇒ `rc=2` 警告但继续启动；连不上 ⇒ `rc=1`）+ `tests_e2e/test_e2e_health_auth.py`。
- ⭐ 仓内**没有任何地方内部 HTTP 调用 `/api/health`**（`app/` 里只有端点定义与注释）
  ⇒ 改状态码不可能影响任务/审批链路。

### 2. ⭐ 状态码的分界线：**二元就绪端点** vs **部分失败的数据端点**（2026-10-23，**别当缺陷改**）

上面那条"降级 ⇒ 503"**只适用于二元就绪端点**（它的答案就是"能用/不能用"）。
**部分失败的数据端点必须保持 200，把真话放进 body**：

| 端点类型 | 答案 | 降级时 | 例子 |
|---|---|---|---|
| 二元就绪端点 | "整体能不能用" | **503** | `GET /api/health` |
| 部分失败的数据端点 | "这一份数据算出来是什么" | **200 + body 说真话** | `GET /api/office` → 200 + `degraded=true` + 全员 `work_state="unknown"` |

- ⭐ **`GET /api/office` 降级回 200 是有意为之**（虚拟办公室批次，2026-10-23 由办公室会话明确提出）：
  ① `unknown` 存在的**全部意义**就是让"算出来是空闲"与"算不出来"**可区分**；降级时前端要渲染的
  正是"全员状态未知"卡阵 + 一条"状态数据不完整"横幅。改成 503 ⇒ 整页变错误页 ⇒
  用户**看不到"未知"这件事本身**（比显示成"全员空闲"更糟）。
  ② 办公室的降级只发生在**具体查询**失败时；SQLite 整体不可达会让全站都挂 ——
  那时 `/api/health` 报 503 才是对的信号。
  ⇒ **端点层用 body 说真话、进程层用 503 说真话，两者互补不冲突。**
- ⚠️ **别把它当成"状态码与 body 不一致"的缺陷改掉**：健康守卫只守 `/api/health` 自身的
  状态码/body 一致性（`200 ⟺ healthy`、`503 ⟺ degraded`），**不涉及其它端点**。
  判断新端点该用哪一套的判据只有一条：**"这个端点的答案是不是二元的"** ——
  是 ⇒ 状态码必须与 body 一致；不是 ⇒ 状态码保持 200，真话放 body。
- 守卫：`backend/tests/test_office_endpoint.py`（`unknown` 态 + `degraded` 标记）。

### 3. state 键守卫：节点返回的键必须**先在 AgentState 声明**（D-2）

节点返回的 state 键若没在 `AgentState` 里声明，会被 LangGraph 按"只应用已声明 channel"的规则
**静默丢弃**。⚠️ 为什么 SSE 看起来正常：`api/chat.py` 是从**节点返回值**里读它的，不是从 state 读的
⇒ 用户看得到一句话，但 state / checkpoint 里没有 ⇒ 恢复轮、审计、下游节点全都读不到"为什么没转交"。

- 实战形态：`agents/employees.py` 的 HandoffAgent 返回 `handoff_rejected_reason`，
  而 `AgentState` 里**没有**这个字段 ⇒ 静默丢弃。
- 守卫 `backend/tests/graph/test_state_declared_keys_guard.py` 用**两个正交的口径**把
  "state 更新"与"载荷 dict"分开（直接全扫会**假红** —— 实测 60 处未声明键全部来自
  引用校验报告 / 判定层结果 / 升级日志这类载荷）：
  - **规则 A（位置 + 启发式）**：state 更新只可能出现在三处 —— `return {...}` 字面量 /
    `return <局部变量>` 且该变量在同函数里被赋成 dict 字面量（`safety.py` 就是这种）/
    `with_producer(state, {...})` 的 dict 实参；命中任一位置**且含至少一个已声明键**
    ⇒ 判定为 state 更新 ⇒ 它的**每一个键**都必须已声明。
  - **规则 B**：必须是 state 更新（而非载荷）才判违规。

## ⭐ 跑变异脚本前后的工作区纪律（2026-10-23，批次 7 收尾）

`backend/scripts/dev/verify_e2e_catches_regressions.py` 会**临时改写产品文件**再还原 ⇒
跑它的时候工作区**本来就不是干净的**，期间 `git status` 看到产品文件被改是**预期的**，
不是"有人在改代码"。

- **跑前**留底（放 TEMP，**别污染仓库**）：
  ```powershell
  git status --porcelain -uno | Out-File $env:TEMP\vrstaff_inflight.txt
  git diff > $env:TEMP\vrstaff_pre_mutation.patch
  ```
- **跑期间**不要改任何仓库文件。脚本按「当前字节 == 我刚写下的变异态」判定
  **是不是自己的残留** ⇒ 并发的改动会被判成**别人的改动** ⇒ 它**只报告、不动它**
  （实测：我在跑的过程中改过脚本本身，它每次都报
  `[verify] ℹ️ 以下文件在运行期间被改过（不是我改的, 不动它们）: ...` 且**没动我的改动**
  —— 这个"区分我的残留 / 别人的改动"的机制是真的在工作）。
- **还原必须带具体文件路径**：`git checkout -- backend/app/api/chat.py`。
  ⚠️ **绝不用** `git checkout .` / `git restore .` / 不带路径的 `git checkout --` ——
  那会把**自己在途的改动**一起冲掉（实测踩过）。
- ⚠️ **强杀 ⇒ 残留必然发生**：Windows 上 `task_stop` / TerminateProcess 是**硬杀** ⇒
  Python 的 `finally` 不执行 ⇒ 被变异的源码**留在工作区**。
  ⇒ 要停就软停（Ctrl+C → KeyboardInterrupt）；已经硬杀了就按上面的"带路径还原"收尾。
- **跑完**独立复核（**不要只信脚本自己那行"已还原"**）：
  `git status --porcelain` 应只剩你自己的在途文件；
  再全仓扫一遍「# 变异」标记，确认产品文件里一处都不剩
  （注册表本身在脚本里，会有上百处命中 —— 那是**清单**，不是残留）。
- ⚠️⚠️ **别拿"探针/临时副本"的输出当生产事实**（2026-10-23 实测踩到）：
  探针会把注册表**截断成几条**（只为触发某个分支）⇒ 它的
  「以下守卫尚未进变异清单」会列出**几十个**看起来没登记的守卫 ——
  那是**截断的产物**，不是生产缺口。
  ⇒ 真实清单只能从**完整注册表** + **完整跑一轮**的输出读：
    `grep -n '尚未进变异清单' <完整那一轮的日志>`（**没有这一段** = 零个未登记）。
  ⇒ 泛化版：**凡是"某东西缺失/未登记"这类结论，先问"我这个数字来自哪一份产物"** ——
    探针、截断输出、抽样、旧报告，都是**代理物**；代理物能证明"存在一个缺口"，
    但**不能**证明"现在还有缺口"。
- ⭐ **扫描器"只认某类 AST 节点"⇒ 结构一改就静默漏报，而它自己报绿**（2026-10-23 实测，两边各踩一次）：
  结论段从内联 `print(...)` 抽成纯函数 `lines.append(...)` ⇒ 只扫 `print` 的分析器**漏了 3 行**，
  而它自己的结论仍是「✅ 无漏抓」⇒ **漏报的工具会自己报绿**（比报红更危险：结论看着像"核过了"）。
  ⇒ 三条纪律：
  ① **扫描形态要列全**（`print` / `append` / `extend`；`extend` 的生成器要**逐元素**渲染）；
  ② **报告它扫了多少个节点**（数量本身就是"还活着"的信号）；
  ③ **判据用被检查器自己的定义域**（闸门 = "以 `[verify] ℹ️ ` 开头且含『跳过』"）——
     我曾把结论那句 **⚠️** 前缀的行也判进去 ⇒ **守卫自己红了**（判据过宽，不是产物错）。
  ⇒ 同族三条：**抽取失败不许回退成空集**（空集喂给覆盖度检查 ⇒ 报出成片**假缺口**，
    本仓的指纹是"恰好 50 条"）；**「没有产物」≠「产物里没有」**（`hits=${hits:-0}` 是 **fail-open**）；
    **分类要用 AST 名字集合**（渲染文本会把**实参**抹掉 ⇒ 按子串判会把预检行判错）。
  ⇒ **工具翻车时先怀疑工具**：同一天翻了三次车（dedent 破坏相对缩进 / 按措辞分类漏了作用域 /
    判据过宽）⇒ **三次都是工具错，没有一次是产物错**。
- ⭐ **改了脚本就要在最终字节上重跑**：结论段/口径的改动不改变变异本身，
  但"实跑结果属于哪个字节"这件事只能靠重跑确立 —— 别让交付证据与提交字节错位。
  核对办法：`git cat-file blob HEAD:<脚本>` 的字节与实跑时的文件哈希应**逐字节相同**。
- ⭐⭐ **跑之前和跑之后，各记一次工作区状态**（2026-10-23 办公室会话 ⑦ 落地）：
  一轮实跑的数能不能被引用，取决于「跑的那段时间里，工作区有没有被别人动过」。
  ⇒ 跑前跑后各记一次 `git status --porcelain` **加上**每个在途文件的 mtime；
  ⇒ 两份**不一致** ⇒ 这一轮是**混版本**的 ⇒ 数一律作废
  （与上面「跑在 A、提交是 B」是同一族事故）。
  ⚠️ 实测代价：办公室会话有一轮 2868 就是这么废掉的 —— 跑窗口撞上了对方 6 个文件
  的落盘时间，**症状只是数字对不上，没有任何报错**。
  ⇒ 更稳的做法（本批 7-P 用的）：**实跑放在隔离副本（worktree）里** ⇒
  副本的 `git status --porcelain` 在跑的过程中只会显示「**正在飞行中的变异**」
  与探针文件 ⇒ **跑完应当回到干净** ⇒ 数字绑定的就是那个提交态。
- ⭐ **改共享脚本前先想清楚"谁依赖它一字节未变"**：本轮改脚本 ⇒ 依赖那条前提的
  "128/128 可移植"结论**作废** ⇒ 要在**新字节**上重建，并给出新的 **blob 哈希**作为基线
  （比"一字节未变"这句话可靠得多）。
- ⭐ **注释里的数字要么可执行、要么别写**（2026-10-23，办公室会话 ⑥ 落地）：
  ci.yml 里曾写着「当前 HEAD: 命中 8 行, 全部是行为作用域」—— 这个数字**没人验过**，
  却成了下一个人拿它当依据的东西（此前「每条 1.42 分钟」是同一个坑）。
  ⇒ 现在它**由代码算出**：`tests/test_mutation_conclusion_guard.py::test_gate_hit_count_is_derived_not_hardcoded`
  用 AST 渲染脚本里**全部**输出行（`print` / `lines.append` / `lines.extend` 三种形态），
  逐条套 **ci.yml 里抽出来的**闸门模式，按**引用的变量名 + 循环归属**分类，
  断言「闸门命中的集合 == 行为作用域的跳过集合」⇒ 命中数**由代码算出**并在守卫输出里打印。
  ⚠️ **分类要用 AST 名字集合，不能用"渲染文本里有没有这个子串"** ——
  渲染会把**实参抹掉**（`", ".join(_missing_behavior_targets)` → `{', '.join(...)}`）
  ⇒ 按子串分类会把预检行判成 OTHER ⇒ 计数 8 vs 7 对不上（我第一版就错在这儿）。
- ⭐⭐ **文档里写「用某条规则实现」时，那条规则可能早被更好的机制取代了**
  ⇒ 文档写**机制**（为什么这样就对），别写**规则名**（会随重构失效）。
  ⚠️ 实测（2026-10-23，办公室会话）：SPEC 里写「窄屏用
  `.office-desk-row-* { transform: none }`」⇒ 而真实机制早已换成
  「≤1200px 起排盒子用 `display: contents`（**不生成盒子**）」
  ⇒ 那条规则**早已不存在** ⇒ 挂在它身上的 `transform: scale` **无处施加**
  （缩放实际已失效：实测 760px 档 9 个工位**等宽**、无逐排差异）
  ⇒ 文档仍在指挥一个**没人执行**的机制。
  同族：响应式表格里「内容宽」若是**公式推的**（视口 − 侧栏 − 内边距），
  与浏览器**实测**差 **42px**（页面还有一层额外留白）⇒ 改成记**实测值**。
  ⇒ 判据：**规约里每个「实现方式」的说法，都要能回答「它现在还在执行吗？」**
  —— 答不上 ⇒ 写的是**机制**还是**规则名**，自己分不清 ⇒ 改成写机制。
  ⚠️ **改 ci.yml 那道闸门要把步骤原文抽出来本地实测**（本机 **Git Bash 可用**：
  `C:\Program Files\Git\bin\bash.exe`），别只改注释 ——
  实测揪出「日志含中文 ⇒ C locale 下 grep 判二进制 ⇒ 只打印 `Binary file matches`
  而**不列出命中行**」（这一步的原意就是逐条列出）⇒ 两处 grep 都要加 `-a`。
  ⚠️ 门禁读产物时：**「没有产物」≠「产物里没有」** ⇒ `hits=${hits:-0}` 这类兜底是
  **fail-open**（没产物时反而放行）⇒ 计数**之前**先 `test -f <产物> || exit 1`。
  ⚠️ **从 ci.yml 抽模式的消费者：必须同时认 `PATTERN=` 赋值与内联字面量两种形态** ——
  模式**搬了家**（内联字面量 → 变量）⇒ 所有"抽模式"的消费者**一起断**，
  而这种断法是**静默**的（抽不到 ≠ 报错）⇒ 判据：**模式的位置一改，先问"谁在抽它"**。
  （守卫侧已改成「两种形态都认 + 断言 ci.yml 里**只有一种**写法」。）
- ⭐⚠️ **并发跑同一个脚本 ⇒ 日志路径必须唯一**（2026-10-23 实测踩到）：
  `backend/scripts/dev/run_tests_safe.ps1` 原先把日志写在**固定路径**
  `$env:TEMP\vrstaff_testsafe.txt` ⇒ **两个会话并发跑**（本机另一个会话也在跑全量回归）
  ⇒ 写同一个文件，而且启动时的 `Remove-Item` 还会**删掉对方正在写的日志**
  ⇒ **两边的"通过数"会互相串味**。
  ⇒ 实测我因此把**另一次跑**的汇总行当成了自己的 ⇒ 差点得出「少了一条用例」的假结论
  （真相：两棵树的**收集数完全相同**，那 1 条是对方的树少一个用例 + 日志串味）。
  ⇒ 修法：日志名带**时间戳(毫秒) + PID** ⇒ 每次运行唯一，并在输出里打印 `LOG: <路径>`。
  ⇒ **通则**：任何"跑完看日志"的脚本，**日志路径要么唯一、要么写进结果** ——
  否则你读到的那份日志**可能不是这一次跑的**。
- ⭐⚠️ **Windows PowerShell 5.1 读**无 BOM** 的 .ps1 ⇒ 按 ANSI 代码页解码**
  ⇒ **中文注释会把换行吃掉** ⇒ **紧跟其后的那一行不执行，而且完全不报错**
  （rc=0、stderr 空）—— 2026-10-23 实测踩到：
  `backend/scripts/dev/run_tests_safe.ps1` 里 `$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')`
  整行没执行 ⇒ 日志路径的时间戳是**空的**（`vrstaff_testsafe--<PID>.txt`），
  连带"日志路径唯一"那一条改动**等于没生效**（路径仍然只是 PID 唯一）。
  ⇒ **真实字节上的对照**（守卫里有同样的探针）：
  有 BOM ⇒ `STAMP=[20261023-134148-314]`；无 BOM ⇒ `STAMP=[]`。
  ⇒ **约定**：`.bat`/`.cmd` **纯 ASCII 且无 BOM**（cmd.exe 按 OEM 代码页读，
  且 BOM 会被当成第一条命令的一部分）；`.ps1` **纯 ASCII 无 BOM** 或
  **UTF-8 BOM** 二选一 —— 含非 ASCII 的 .ps1 **必须**带 BOM。
  ⇒ 这条约定此前只是本文件第 66 行的一句**注释** ⇒ 现已变成**会红的守卫**：
  `backend/tests/test_script_encoding_guard.py`（静态层 + **扫描范围自证** +
  行为层「真实脚本 stamp 行确实执行了」，并带**反向敏感性自检**：
  去掉 BOM 后 stamp 必须为空，否则说明探针失去分辨力）。
  ⇒ **通则**：**Windows 上的脚本文件，编码不是"风格"而是"能不能跑"** ——
  「无 BOM 的 UTF-8」在 Linux/macOS 上没问题，在 PS 5.1 上是**静默失效**。
  ⚠️ `start.bat` 必须保持纯 ASCII 这条规定**有守卫兜着**（新增中文注释即变红）。

## ⭐ 可观测三件套接线（2026-10-22，批次 7-B 阶段一：B-1 / B-2 / B-3）

改前这三样都是**仪表盘建好了、电线没接**：日志一条都不输出、token 精确档恒空、
node span 计数虚高 2.7 倍。接线后各自的不变量如下 —— 改这些区域前先读对应守卫。

### B-1 日志：stdlib root logger + 请求级 trace

- ⚠️ **改前 `setup_logging()` 全仓无人调用，而且只配了 structlog** ——
  业务代码 39 处走 stdlib `logging.getLogger`，root logger 没有 handler →
  INFO 直接消失。"日志系统存在" ≠ "日志真的打出来"。
- `logging_config.install_root_log_handler()` 接管 **stdlib root logger**（stdout，JSON 行）。
  ⭐ **绝不用 `basicConfig(force=True)`**：它拔掉 root 上已有的 handler（pytest 的 caplog
  就在里面）→ 测试里的日志断言诡异地失效，把"handler 没装上"伪装成"日志没产生"。
- 每条 stdlib 日志自动带**两个 id**（`TraceIdFilter`）：`trace_id` = 请求级
  （响应头 `X-Trace-ID` 回它）、`run_id` = span 级（= `agent_traces.run_id`）。
  ⚠️ 两者**刻意不合并**：请求级串一次请求，span 级定位一次图执行。
- `TraceIdMiddleware` 是**纯 ASGI** 中间件，⚠️ **不用 `BaseHTTPMiddleware`**：
  它把下游丢进另一个 task，而 Starlette 的 `StreamingResponse` 在 ASGI spec < 2.4 时
  又会在第三个 task 里迭代 body → contextvar 在"设置"与"读取"之间隔着任务边界，
  **SSE 路径最先受害**。
- root logger 的级别是**进程级**的：测试里 `setup_logging(level="INFO")` 会把整个 pytest
  会话后续日志级别抬到 INFO → **复位夹具是必需品**（`tests/test_logging_config.py` 已有）。
- 日志文件落点：`start.sh` 已把后端 stdout/stderr 重定向到 `logs/backend.log`。
  ⚠️ **不要再加一个写同一个文件的 `RotatingFileHandler`** —— 两个写者抢一个文件
  （交错 + 轮转打断重定向）。轮转应在 `start.sh` 侧做。

### B-2 token 口径：`LLM_INCLUDE_USAGE` 接线 + 自验证式降级

- ⚠️ 改前它是**死配置**（定义在 config、注释也写了，全仓无人读）→ 端点从不被要求回 usage
  → 流式下 usage 恒缺 → 成本面板的"精确档"永远是空的。
- `ChatOpenAI(stream_usage=True)` → langchain-openai 在流式请求上加
  `stream_options={"include_usage": true}`（anthropic 协议天然回 usage，不走开关）。
- ⭐ **降级必须自验证**：带 usage 失败 → 去掉 usage 重试一次 → **成功才**永久降级；
  去掉 usage **也**失败 → 抛**原始**错误。否则一次普通的 400 会被误判成
  "端点不支持 usage"而永久关掉开关（真因被永久掩盖）。
- `_is_bad_request_error()` 只认 400/404/413/415/422，**不含 401/403/429**
  （密钥/权限/限流不是 usage 的锅）；取不到状态码时**保守**（宁漏判不误判）。
- 实例缓存键**必须含 usage 维度** —— 否则降级后 `get_llm()` 还会拿回"会 400"的实例。
- ⚠️ 未对真实端点实连验证（禁网）：首次接真端点时看那条降级 warning 有没有出现。

### B-3 node span 去重：`meta.span_version = 2`

- ⚠️ 改前一次 `intent_recognition` 执行写 **11 行** span（3 行各 ~6.4 秒）→
  大盘 `node_ms` 把同一个节点算 3 遍（虚高 ~2.7 倍），span_count 同样虚高，
  每行一次同步 sqlite commit 也翻三倍。根因：LangGraph 把节点 `metadata` 传给
  节点**内部**的每一条链。
- 判据用**父链同名**（父链是同名节点 → 内层副本 → 跳过；父链是别的节点 → 子图 → 照记），
  单独维护 `_chain_node_root`（跳过时**继承**父链的根与名字）——
  只查 `_open` 会让第三层把自己当顶层 → 仍然重复。
- 节点 span 的 `meta.span_version=2` 区分新旧口径；**历史重复行不做清理迁移**
  （可能误删同 run 内合法的同名节点两次执行）。
- 独立度量（只读生产库）：`python scripts/dev/probe_span_dup_stats.py`。

守卫：`tests/test_logging_wiring_guard.py`（11）、`tests/test_llm_usage_switch_guard.py`（20）、
`tests/observability/test_node_span_dedup_guard.py`（6）；三条已登记进变异清单
（53 → **63** 条行为变异）。

⚠️ **登记变异时的锚点纪律**（本轮真实踩中）：`_mutate` 用的是 `re.search` →
只命中**第一处**同名代码。若替换串在文件里**不止一处**（例如新增了同名调用），
变异会落到"另一支"上 → **行为等价** → 守卫正确地保持绿 → 被脚本读成"守卫失效"。
处置：锚点收紧到"缩进 + 上下文"级（如 `^(    )_record_llm_span\(...\)`），
并在登记时对替换串做 `re.findall` 计数 —— 命中数 > 1 必须加限定。

---

## ⭐ 引用编号与引用质量（2026-10-22，批次 7-B 阶段二：A-4 / B-4 / B-5 / B-6）

改前这四样都是**"看起来在工作、实际没接上"**：答案引用 `[7]` 而面板只到 `[5]`；
引用校验算了却不落盘；`done` 不带 run_id → 端点零消费者；trace 表只增不减。

### A-4 引用编号：唯一真相源在**后端**

- ⭐ **编号规则只有一份**：`app/retrieval/context_index.py`
  （`numbered_entries` / `build_context_text` / `source_label`）。
  `graph_rag._build_context_text` 改为**薄封装**（委托），不再自己维护一份。
  此前写侧（graph_rag）与读侧（api/chat.py 的 sources 事件）**各算各的**：
  写侧按 merged 全表序号编号（空 content 占号但不渲染 → **跳号，刻意**），
  读侧先 `[:5]` 再滤空 content 然后拿**数组下标**当编号 →
  答案的 `[7]` 在面板上永远找不到（用户点不到依据，看着像"编的"）。
- ⭐ **跳号是刻意的**：编号必须与 merged 的**下标**对得上，
  侧车（`build_citation_entries`）与评估器才能用编号反查来源。
  "顺手改成连续编号"会让人查错人 —— 守卫已钉死。
- `chat.py::_build_sources_payload`：每条来源带**后端编号** `index`，
  并下发 `total` / `displayed` / `hidden`。
  ⭐ **选取规则：被答案引用的优先入选**，其余按编号升序补位 ——
  面板的意义是让用户点得到依据；答案引 `[8]` 时面板必须有 `[8]`。
  ⚠️ 只把编号改对**不够**："先 `[:5]` 再滤空"意味着即使编号对了，
  被引用的那条排在第 6 位之后时面板照样没有它 —— 这是两件**独立**的事。
- **只留最后一个检索节点**（= state 的覆盖语义 = safety 做引用校验时用的那份
  上下文）。此前 `sources_acc` **跨节点累加** → 回环路径下同一编号被下发多次。
- 前端：`SourcesPanel` 渲染 `{s.index}`；后端缺 `index` 时**不渲染编号**而不是编一个；
  截断时显式显示"还有 N 条未展示"（只显示 5 条却不说还有几条 → 用户以为那就是全部证据）。

### B-4 trace 保留期：**独立于** `TASK_SCHEDULER_ENABLED`

- `tracer.purge_traces_older_than(days)` 删 N 天前的行。
  ⚠️ **days ≤ 0 一律拒绝执行**：0 的语义是"删掉所有不是今天的数据"，
  参数写错就等于清空整个可观测历史 —— 不可逆，在入口挡住。
- `config.py`：`TRACE_RETENTION_ENABLED=True` / `DAYS=7` / `INTERVAL_SECONDS=3600`。
- ⭐ `main._trace_retention_loop()` **独立于**任务调度器：
  那个开关默认**关**（演示/测试要确定性），挂上去等于保留期形同虚设 ——
  库照旧无限增长，而配置看上去"已经配过了"。保留期是**运维需求**，不是业务功能。

### B-5 引用质量指标：没数据显示「—」，**不是 0%**

- `tracer._citation_meta(outputs)` 从节点输出提取引用计数，
  落进**节点 span 的 meta** —— 侧车不进 span 就等于"算过了但谁都不知道"。
- ⭐ **探针实测**：LangGraph 的**节点链** `on_chain_end` 收到的 `outputs`
  **就是节点的返回值**（safety 节点 = `{"citations": [...]}`）；
  图级链也会触发 `on_chain_end`，但它没有 `langgraph_node` 元数据 →
  `on_chain_start` 早退 → **不会多写一行 span**。
- `aggregate_traces` 出 `citation_compliance_rate` / `hallucination_citation_rate`，
  分母 = 合规引用 + 幻觉引用。
  ⭐ **分母为 0 时返回 `None` 而不是 0** —— "没测过"与"测过且没有幻觉"是两回事；
  0% 是在断言"没有幻觉"，混为一谈会让大盘给出**虚假的安心**。
- ⭐ `json_valid(meta)` 守卫：`meta` 是 TEXT，非法 JSON 会让 `json_extract` 抛错 →
  **整个聚合失败 → 大盘所有指标归零**。一个坏行不该让整块大盘失明。
- 前端 `CitationQualityPanel`（大盘 Row 6）：比率**不在前端算**（后端已算好）；
  没数据显示「—」而不是 0%。

### B-6 `done` 带 run_id：链路的接口在 `done` 事件上

- 症状：`/api/traces/{run_id}` 端点**一直存在**却**零消费者** ——
  库里明明按 run 存着 span，前端却拿不到 id。
  **不是"功能没做"，是链路断在中间**（后端存了有端点 ──✗── 前端拿不到 id）。
- 后端 `done` 事件（正常轮 + 挂起轮）带 `run_id`；
  前端 `chat` store 存 `runId`，消息底部加「查看 trace」入口，
  新增 `TraceRunDrawer`（本轮节点/LLM/工具逐条耗时 + safety 的引用校验计数）。
- ⚠️ **不改 TraceRail 去读库**：流式阶段库里还没有本轮的 span，读出来是空的。
  TraceRail 管"正在发生什么"，抽屉管"已经发生了什么"。

守卫：`tests/retrieval/test_context_index_numbering_guard.py`（9）、
`tests/test_sources_index_alignment_guard.py`（12）、
`tests/observability/test_citation_metrics_guard.py`（7）、
`tests/observability/test_trace_retention_guard.py`（7）、
`tests/test_sse_run_id_guard.py`（4）、
`frontend/tests/sourcesCitationIndex.test.ts`（10）、
`frontend/tests/traceRunEntry.test.tsx`（11）。

⚠️ **变异登记的坑（本轮再踩一次）**：同一行代码出现两次时必须锚死缩进/上下文 ——
本轮顺手收紧了**两条既有**锚点（Milvus flush 的两处 `collection.flush()`、
图谱权限的两处同形调用），它们此前 `re.findall` 命中 **2 次**，只靠"先出现的那处"
取胜；哪天前面多一行同名代码，变异就落到别处变成**空操作**（守卫照样绿）。
⭐ 另外：前端守卫**暂不进**变异清单 —— 清单的跑器要能按扩展名分发到 vitest，
而那套分发尚在落地中；只有 pytest 跑器时登记 `.ts` 用例，pytest 会报
"file or directory not found"（返回码非 0 但**不是**断言失败）→ 被误判成
"守卫抓到了变异" = **假绿**，比不登记更糟。前端守卫的"能红"先用**手工逐条变异**证明。

---

## L 层架构边界（L0-L4 学习路线）

项目新增 **5 层渐进课程结构**（详见 `LEARN.md`），既有 19 节点图 工业系统作为 **L0 工业基线**，新增 L1-L5 教学模块：

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
   19 节点图          LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent     判定模型 + 置信门控
   (参考对照)            Pydantic + Loader        Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测          (概率判定接入生产)
```

- **L0**：19 节点图 LangGraph + 混合检索 + 安全规则 + 文档导入 + 图谱 + 评测 + 前端(已生产可用,作为"工业代码对照")
- **L1-L5**：`backend/app/learn/l{1,2,3,4,5}_*/` 目录下，按 **seams 签字 → RED → GREEN → REFACTOR** TDD 流程实施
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

### 1. 角色名/意图名单一真相源 = `DomainProfile`（⭐ 2026-09-29 重写）

⚠️ **本条此前是错的**：原文要求「后端 `api/chat.py` 的 `ROLE_MAP` ↔ 前端
`ThinkingProcess.tsx` 的 `roleFromIntent` ↔ 前端 `stores/chat.ts` 的 `currentRole`
三处同步」，但 **`roleFromIntent` 在前端根本不存在**（全仓只有 AGENTS.md 自身与
陈旧快照命中）。任何只依据本节写的计划都会去改一个不存在的符号。

现在角色名/意图名/热线/标签集的唯一真相源是 **`app/domain/`**：

- `app/domain/spec.py` —— `DomainProfile` 及全部子 dataclass（纯数据，无 I/O）
- `app/domain/loader.py` —— 启动期加载 + 全量校验，**fail fast 不降级**
- `app/domain/profiles/it_support.py` —— IT 域 profile（默认）

`api/chat.py` 的 `ROLE_MAP` / `STEP_INFO` / `_AGENT_LABELS` / `ANSWER_STREAM_NODES`
与 `agents/safety.py` 的全部文案，现在都是**从 profile 派生的视图**（模块级名字保留，
但不再是真相源）。前端 `ThinkingProcess.tsx` / `TraceRail.tsx` 的意图中文名改由
**后端 SSE 下发**（`step.data.intent_label`），本地表只作兜底。

**加一个意图要改的地方**：只改 profile 一处。新增 subagent 节点仍需改
`loader.GRAPH_NODES` 与 `graph/supervisor.py::_AGENT_BY_NODE` —— **11 内核**节点拓扑是
**内核常量**（Q1-A 决策），profile 只能引用已注册节点，不能凭空发明。
逐字节兼容证据见 `tests/fixtures/it_support_baseline.py` + `tests/test_domain_profile.py`。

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

`ingestion/ingest.py` 的 `delete_document` 依次清理：向量库 documents 集合全部分块（where doc_id，经 `chroma_store.py` 适配器打到 Milvus）→ Neo4j Document 节点（DETACH DELETE，连带 MENTIONS 边）→ SQLite documents 表行 → BM25 索引重建（faqs + documents 双集合）。已抽取的实体节点保留在图谱。新增文档相关存储时必须同步扩展此清理链。

### 8. 权限字段三处同步（⭐ 新增）

文档的权限元数据（`author_id`, `team_id`, `is_public`, `status`, `read_deny_user`, `security_level`）必须同步写入三处存储：

- **SQLite `documents` 表** —— 元数据主表，权限字段是定义层
- **向量库 chunk metadata** —— 每块向量都带权限标签（除 `read_deny_user` 因 Milvus 动态字段不存数组，业务层用 permitted_doc_ids 替代）
- **Neo4j Document 节点属性** —— 图谱节点同步写入

任何权限字段变更（PUT `/api/documents/{id}/permissions`）必须同步三处，缺失任一存储会导致权限绕过漏洞——LLM 仍可能从向量库或图谱召回无权数据送入 prompt。Entity 节点通过 `source_doc_ids` 引用文档权限，运行时动态计算，不需同步更新属性。

#### 8.0 「三处同步」的**读侧**只有一个实现（⭐ 2026-09-30）

上表说的是**写侧**（改权限字段要落三处）。读侧同样只有一个真相源：
`permissions/row_adapter.py` 的 `to_checkable_doc(row)`，把 `documents` 表的行
投影成 `checker` 唯一接受的「可判定文档」。

⚠️ **承重的是列名重命名**：`checker` 读 `status`，DB 列叫 `doc_status`。
这层翻译曾在 5 个 API 调用点逐字手写（`chat.py` / `graph.py` / `documents.py`×3），
漏改任一处的后果是 `status` 静默取默认 `"published"` → **草稿对所有人可见**。
复制粘贴时代价为零，漏改时代价是越权，所以要防的是"别再写第五遍"：
`tests/test_document_projection.py` 用 AST 扫 `app/api/**`，
任何同时含 `status` + `security_level` 的 dict 字面量即失败。

⚠️ **禁的是形状不是标识符**：`PermissionsUpdate.doc_status` 是权限更新接口的
**请求字段**，合法存在；按标识符拦会直接打断权限更新。

⚠️ **`read_deny_user` 是黑名单**，读取侧解析失败返回 `[]` 等于"不拦任何人" ——
失败方向在宽松那一侧。读取侧实现（`row_adapter.parse_id_list`）严格且记 warning；
写入侧（`ingest.py::_parse_id_list`）保留逗号分隔容错。**这个不对称是对的**，
合成一份反而把写入的容错带进权限判定。

投影的输出**不参与 API 响应构造**（响应体从原始行取，前端仍读 `doc_status`），
所以改列名不用连带动前端。详见 ADR-0003。

### 8.1 `permitted_doc_ids` 的三态语义（⭐ 2026-09-29 首次修复 / 2026-09-30 收紧为必填）

`hybrid_retrieve(permitted_doc_ids=...)` 是**三态**，`None` 不是"没传"而是"显式不过滤"：

| 入参 | 含义 | 行为 | 谁在传 |
|---|---|---|---|
| `None` | 无权限上下文的内部调用，显式信任 | 不过滤 | 仅评估 runner 等确实没有用户上下文的调用 |
| `[]` | 用户对所有文档都无权 | 过滤掉全部用户文档 | chat 链路（用户无权限时） |
| `[d1,d2]` | 白名单 | 只放行这些 | chat 链路（用户有权限时） |

⚠️ **绝不写 `state.get("permitted_doc_ids") or None`**（4 个业务 Agent 曾全犯）：
`[]` 是 falsy → 被改写成 `None` → 不过滤。后果方向与直觉相反 ——
**零权限用户拿到全量语料**，且不报错、不告警（权限过滤"没生效"表现为答案质量变高）。

**不存在 admin 旁路**：管理员走"集合里包含全部 doc_id"这条 `[..]` 路径。
`graph/state.py` 的 state 恒为 `list`，`None` 态到不了 chat 链路。

#### 8.1.1 参数**已改为 keyword-only 必填**（2026-09-30）⚠️ 与旧文档矛盾处以此为准

`permitted_doc_ids` 之前有缺省值 `None`，而 `None` 恰是**宽松**的那一态 ——
于是"忘了传"和"显式要全量"在代码里长得**完全一样**。后果已经发生过一次：
`diagnostic_tools.search_kb_tool` 漏传，零权限用户拿到全量语料，
且结果被 `diagnostic.py` **逐字拼进用户可见答案**（不经 LLM，无二次拦截）。

现在：

- `permitted_doc_ids` 在 `hybrid_retrieve` / `grounded_retrieve` 上是
  **keyword-only 且无默认值** → 漏传是 `TypeError`。
- 诊断工具的检索范围在**构造期闭包注入**（`diagnostic_tools.build_diagnostic_tools`），
  经 `troubleshoot.py` 传入 `state` 的 scope。模型既看不到 `permitted_doc_ids`
  （不在 `args_schema` 里），也传了也无效（闭包值胜出）。
- ⚠️ 旧文档说 `None` 的"唯一合法来源"是 `registry.py` 的 `search_knowledge_tool` ——
  **这句话从来就不成立**：该函数在 `app/` 内零调用方，被当作唯一守卫的规则
  守的是一条从不执行的代码路径，而真正会执行的诊断工具却在漏传。
  现在 `None` 由每个调用点显式写出（参数有值了），不再需要"登记唯一来源"。

#### 8.1.2 两条**独立**的不变量（别再混成一条）

§8.1 一直把这两件事当成一件，于是两个洞都从它底下漏了过去：

1. **每个调用点都必须传 scope**（防"漏传即静默放宽"）
2. **每条召回路径都必须读 scope**（防"传了但没人用"）

只守 1 漏掉 WeKnora/扩展源 —— 它们在 `app/` 内**从不**引用 `permitted_set`，
任何 scope 下都不参与过滤，而 `WEKNORA_ENABLED` 默认 `True` 指向真实外部知识库。
豁免现在声明在 `graph_rag.RECALL_SCOPE_POLICY`，并在有 scope 时经
`scope_exempt_paths` 返回值可观测。

**种子 FAQ 在 `[]` 下照常返回**：过滤代码显式跳过 `source_tag == "doc"` 之外的集合，
而 `seed_data.py` 此前给 faqs 写的元数据里**没有任何权限字段** ——
生效上公开、声明上空白，于是本节"`[]` = 过滤掉全部"长期是假的。
现在 `seed_data.py` 会写 `is_public: True` / `security_level: "public"`，
豁免理由记在 `graph_rag.FAQ_SCOPE_POLICY`。**若将来 faqs 要承载团队专属内容，
必须给每条 FAQ 真正的 `doc_id` + 权限字段并去掉豁免** —— 那时它是私有而非公开。

可执行定义：`tests/test_permissions_semantics.py`（三态转发）+ 
`tests/test_recall_scope_policy.py`（AST 遍历守不变量 1、策略登记表守不变量 2、工具 schema 守"模型不可控"）。

#### 8.1.3 图谱侧的"空 permitted" = **隐藏用户文档**，不是"返回空图"（2026-10-20 修复）

`kg/queries.get_graph_for_visualization(permitted_doc_ids=[])` 此前是**查询前短路
返回空图**（连 Neo4j 都不连）。那与同函数 docstring 承诺的"内置种子数据始终可见"
**自相矛盾**：零权限用户的图谱页彻底空白，而真实 Neo4j 里有 195 个非 Document 节点
（实测）。

现在：短路删掉，由**同一条**可见性谓词（`kg/queries._visibility_clause`）统一裁决：

| 节点 | `permitted=[]` | `permitted=[d1,d2]` |
|---|---|---|
| Document | `doc_id IN []` → 恒 false → **隐藏** | `doc_id IN (...)` → 白名单内可见 |
| 内置种子（Product/Feature/ErrorCode/FAQ/Tool/…） | **始终可见** | 始终可见 |
| 有 `source_doc_ids` 的实体 | 来源都不在 permitted → 隐藏 | 至少一个来源在 permitted → 可见 |

⭐ **P0-05 的安全不变量没松**：零权限用户看不到任何 Document 节点（真 Neo4j 实测
**195 节点 / Document=0**；admin 路径 224 节点 / Document=29 —— 差值正好是那 29 个）。
被改掉的只是"顺带把种子图谱也藏了"这件事。

⭐ **src 与 dst 必须用同一份谓词**：原实现对 dst 只做存在性查询
（注释写着"不允许旁路"，实现却是"trust src 已过滤"）—— 零权限时尤其明显：
src 是种子节点、dst 是用户文档的 Document 节点 → 无权文档的名字会从边的另一端挂出来。
现在 `_visibility_clause(var)` **一处**生成，src/dst 不可能漂移。

`get_node_detail` 的短路也一并删掉（逐节点判定本来就够用：Document 无权 → None；
种子节点无 `source_doc_ids` → 放行）。否则图谱页显示种子节点、点开却是 404 ——
**看得见却点不开**。

守卫：`tests/test_graph_permission_bypass.py`（谓词必须在 Cypher 里 + 空列表原样传下去
+ dst 同谓词）、`tests/test_kg_queries.py`；浏览器层 `frontend/e2e/graph.spec.ts`
「零权限用户看到的是种子图谱, 不是空白页」。

### 8.2 profile / 策略类配置不参与静默降级（fail fast）
`app/domain/loader.py` 与 `app/chunking/registry.py` 加载/校验失败即抛，**不回落默认值**。
理由：静默回落 = "配置改了没生效"，而检索质量的差异极难归因，最终变成集体排查。

⚠️ 因此**配置字段必须被校验**，否则就是僵尸配置：profile 的
`diagnostic.tools` 曾写着 8 个**全部不存在**的工具名（`log_analyzer` vs 真实
`search_log_tool`），没有任何东西报错，直到运行期真调用工具才炸。
loader 现在拿它与 `builtin_tools()` 求差集，差集非空即启动失败。
**新增任何 profile 字段时，同步在 `_validate` 里给它加一条校验**——
不能验证的配置字段等于没写。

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
- **2026-10-13 补完业务 agent 目录（第一轮）**：`agents/business.py` / `agents/claim.py` / `agents/troubleshoot.py` 的 `entities` 读取、`agents/safety.py` 的 `agent_outputs`/`safety_checks` 三处（含 `dict(None)` 直接抛 TypeError 的高危）、`agents/fusion.py` 的 `agent_outputs`（`{**None, ...}` 同样高危）。守卫：`tests/test_state_get_default_trap.py`（4 条） + T4 结构性扫描锁死形态防回退
- **2026-10-13 §11.2 守卫扩展到全 `app/`（第二轮）**：第一轮只覆盖 `app/agents/`，T4 结构性扫描发现**业务 agent 之外的生产路径**仍有 6 处同形陷阱——`agents/diagnostic.py:151`（`messages`）、`agents/diagnostic_tools.py:110`（`merged`）、`ingestion/extractor.py:150/163/188/193`（`entities` × 2 + `relations` × 2）、`domain/employees.py:302`（`risk_overrides`，**特别危险**：`dict(None)` 在启动期构造 EmployeeSpec 时抛 TypeError，整张名册都进不来，员工工作台/名册首屏直接 500）。修后守卫升级为 T9，覆盖 `app/agents/ + app/ingestion/ + app/domain/employees.py` 三大目录，**用 `(?!\s*or\b)` negative-lookahead 跳过**已修对的 `.get(k, default) or default` 形态（避免误报）。新增 T5-T8 四条行为测试（`_validate` / `extract_from_chunks` / `DiagnosticAgent.run` / `_kb_search` / `_spec_from_declared` 各一条），每条都用 `entities=None` / `messages=None` / `merged=None` / `risk_overrides=None` 撞断原逻辑 → 验证降级而非崩溃
- **扫描口诀**：正则 `\.get\("(\w+)", *(\{\}|\[\])\)` 后面紧跟 `.` 或 `[` 的都是嫌疑
- **防御性冗余 vs 真实漏洞的判别**：修完后不要急着觉得"现在多此一举"。`d.get(k, default)` 在值是 `None` 时**仍**返回 `None`——这不是边缘情况，是 LangGraph state 在多节点合并下的自然产物（§11.2 注释实测"6 个节点里有 4 个 agent_outputs 是 None"）。每次节点返回 `{"intent": ...}` 这种"局部返回"都会让合并后的 state 出现 None 值的键。**`(x.get(k) or default)` 不多写、不是冗余、它就是 `d.get(k, default)` 的正确写法**——只是原版的方法名暗示了一个它并不拥有的语义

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
- ⭐⭐ **替身还要与"第三方库的 API 面"一致**（本项目**第三次**栽在同一条缝上：entity_linker / extensions / dashboard）：`dashboard.py` 曾调 `session.run(...).fetchall()` —— `.fetchall()` 是 **sqlite3** 的 API，neo4j 的 `Result` 根本没有（实测 neo4j 5.28.6 只有 data/values/single/…）。AttributeError 被看门狗吞掉 → 降级成 `node_count=0` → 概览页显示"空图谱"，而图谱里有 222 个节点。**它躲过测试的原因**：假 session 恰好实现了 `fetchall()`。修法两条同时做：①生产改用 `.data()`；②**把假件删掉 `fetchall()`**——于是既有的 `test_normal_result_passes_through_untouched` 立刻从假绿变成真守卫。守卫：`tests/test_driver_api_contract.py`（AST 扫全 `app/` 禁止 `session.run(...).fetch*()` + 假件不得多出真实驱动没有的方法）
- **去重要取"最近修改过"的那条**，不是随便留哪条：重复行里最新配置才代表用户当前意图
- **用 `logger.warning` / `logger.error` 而非 `print`**（`entity_linker` / `graph_rag` / `weknora_client` / `bm25` / `reranker` 都曾或已是半盲：print 不受日志级别控制、无法被采集、不带 logger 名）

### 14.1 "写进去了"不等于"读得出来" ⭐

最隐蔽的一类故障：**链路每一步都报成功，但检索恒为空**。本项目一口气踩了三个，它们叠在一起才暴露：

- **Milvus：建了集合 ≠ 能检索。** `Collection(name)` 只拿句柄，`insert()` 不需要索引，所以 **seed 打印"✓ Milvus"**；但 `search()` 前必须 `create_index` + `load`，而原实现**从不建索引** → 6 个集合全部 `index not found` → `search` 报 `collection not loaded`。索引的创建必须在**集合创建/复用的同一处**保证，缓存命中时也要复查（服务重启/被 unload 后句柄还在但内存无数据）
- **写 A 读 B：** `seed_data.py` 把 BM25 索引硬编码写到 `backend/data/`，运行时读 `settings.BM25_INDEX_PATH`（`D:/vrstaff-data/sqlite/`）→ 读到的永远是旧空文件。**路径必须取自 settings 这一个真相源**
- **配置字段不存在：** `RERANK_API_URL` 被 `retrieval/reranker.py` 读取，但它**在 config 里根本没有** → 每次抛 `AttributeError` → 被降级吞掉 → 整层精排静默缺失。写配置字段的代码要先确认字段存在；报 `AttributeError` 时优先怀疑"字段没定义"而不是"值不对"

**共同的教训：seed/初始化脚本的"✓"只证明写入没抛异常，不证明数据能被读到。** 修完必须**回读校验**（`BM25Index.load()` 后检查 `ids` 非空）并做一次真实检索——本项目正是靠"跑一次真查询看到 merged=5"才确认整条链路活了。

#### 14.1.1 变种：整条链路"成功"，但其中几路**从未查过**同一个东西 ⭐（2026-09-30）

14.1 讲的是"写进去了读不出来"。还有一个方向相反的变种：**每一路都返回成功，
但其中几路根本没有参与那个必须参与的步骤**，于是整条链路看起来完全健康。

真实案例：混合检索五路召回里，`permitted_set` 只出现在向量/BM25/图谱三路的代码中。
WeKnora 与扩展源**从不引用它**，任何 scope 下都不参与过滤 —— 而
`WEKNORA_ENABLED` 默认 `True`、指向真实外部知识库。结果是**每次调用都"成功"**，
日志没有一行告警，但外部内容对所有人可见，与用户的文档权限无关。

读代码时之所以看不出来：调用方看到的是"五路都参与 RRF 融合"的整体印象，
事实是其中两路没接进那条链路。**缺省没做某件事，与做了但结果为空，在返回值上无法区分。**

**通则：凡是一条链路上"每一环都必须做"的步骤（权限过滤、审计、限流、脱敏），
就要给每一环一个可断言的登记（策略表 / 计数器 / 返回字段），而不是指望每一环都记得写。**
豁免可以存在，但必须**声明**且**可观测** —— 静默豁免才是缺陷。
本项目落在 `graph_rag.RECALL_SCOPE_POLICY` + 返回值 `scope_exempt_paths`，
由 `tests/test_recall_scope_policy.py` 守护：新增召回路径若没登记策略，测试直接红。

### 14.1.2 变种：召回到了 ≠ 拿到了正文 ⭐（2026-10-20 修复）

14.1 讲"写进去了读不出来"，14.1.1 讲"某一环从未参与"。第三种形态更隐蔽：
**每一环都参与了、每一环都返回了非空结果，但结果里少了一样关键字段**，
于是下游按"空"处理，而上游按"有"汇报。

真实案例（浏览器级回归第 6 轮实测）：`chroma_store.search()` 调 Milvus 的
`collection.search()` 时**没传 `output_fields`**。pymilvus 3.0.2 把
`output_fields=None` **原样**传给服务端（`conn.search(output_fields=...)`，
不填默认值），而 Milvus 在 `output_fields` 为空时**只返回主键**：

    h.entity.get("document") → None
      → 整条向量路的 content 全空
      → rrf_fuse 把空 content 的条目全部丢弃（key 为空则 continue）
      → 融合结果为空
      → 检索判定"没查到相关文档" → 兜底文案 + 转人工

⭐ 欺骗性在于**每一层自检都是绿的**：

- 向量路返回了 20 个 id（看起来活得好好的）
- 降级汇总把 vector 列为**"存活"** —— 它只看**列表非空**，不看 content
- BM25 路正常
- 连 LLM 都没被调用（高风险分支直接给兜底文案）

用户看到的是"知识库中没有找到相关系统文档" —— 一个**看起来完全正常**的错误答案。

**三条不变量（改检索层前必读）**：

1. **Milvus 的 `search` 必须显式传 `output_fields`**，且列名与建表 schema 同源
   （`chroma_store._SEARCH_OUTPUT_FIELDS` 对齐 `_expected_field_names()`）。
   Milvus 不会"默认返回全部列"——它只回主键。
   `get_all` 早就传了（`["document","meta_str"]`），`search` 漏了。
2. **"这一路存活"必须按*可用条目*（content 非空）判定，不能按"列表非空"**
   （`graph_rag._usable_items`）。否则日志会稳定地撒谎。
3. **"召回到条目但正文全空"是故障，不是"正常无命中"**：必须报成故障并指名原因，
   否则运维会去查"是不是没有相关文档"，而真因在字段传递上——查错方向，永远查不出来。

**通则：可观测性的判据必须与下游真正使用的判据一致。** 上游报"有"、
下游按"没有"处理时，中间那个字段就是断点——而这个断点不产生任何异常。

⚠️ **`entity_linker` 已经不是 `search()` 的调用方了**（2026-10-20）：它那条"在
Milvus 的 `entities` 集合做向量检索"的路被删掉了 —— 那个集合从来没有写入方，
那一步恒"无命中"。详见 §14.1.5。

**守卫**：`backend/tests/test_retrieval_content_integrity.py`（Milvus 替身
**只回 `output_fields` 点名的列**——替身比生产更宽容就是假绿）。

### 14.1.3 本地三路检索也必须有预算（2026-10-20 补齐）

"连得上但不返回"是本项目反复出现的故障形态（见 `utils/watchdog.py` 头注释）。
WeKnora 8s、Neo4j 大盘 10s、模型加载 120s、扩展源 30s **早就有预算**，
唯独**本地三路**（向量 / BM25 / 图谱）一个都没有：

- `pymilvus` 的 gRPC `search` **没有默认 deadline** → Milvus 连得上但不返回时永远阻塞
- neo4j 驱动的 `session.run` **没有默认执行超时**（`connection_timeout` 只管建连，
  `connection_acquisition_timeout` 只管取连接）
- BM25 索引在 `D:/vrstaff-data/` 上，外接盘链路复位时读它**永不返回**

三处最终都会卡在五路召回的线程池 `shutdown(wait=True)` → **整个检索请求挂死**，
而所有 `except` 降级分支都成了死代码。

**不变量：每一个会走外部依赖的调用点都要显式走
`utils/watchdog.py::call_with_budget`。** 预算取自 `config.py`
（`MILVUS_QUERY_BUDGET` / `BM25_INDEX_LOAD_BUDGET` / `NEO4J_QUERY_BUDGET`），
**不写死在调用点**。

⚠️ **预算要卡在网络/磁盘 I/O 那一层，不要卡在整个业务调用外面**：
向量路的 `store.search()` 里既有模型加载（120s 预算）又有 Milvus RPC（10s 预算），
把整个 search 套进 10s 会让"模型首次加载"永远超时。

#### 14.1.4 能力探测：「跳过」不是「故障」（2026-10-20 修复）

第五路（扩展源）召回对**每个** MCP server 都按 `tool_name='search'` 去调。
而内置的 6 个业务型 server 提供的是 `query_employee_profile` /
`submit_reimbursement` / `bash` 这类**行动**工具，根本没有 `search`：

- 每次检索白跑 6 个子进程（实测每个 ~1.2s，合计 ~7s），成功率恒 0；
- ⭐ 更糟：异常被上层当成"扩展源故障" → **第五路每次都被标记为故障**，
  降级汇总会说"扩展源挂了" —— 可它不是挂了，是**它本来就不是检索源**。

现在 `dispatch_query` 的 mcp 分支先做**能力探测**（`extensions._resolve_retrieval_tool`）：

1. **判据是通用的**（将来新加 server 不用改代码）：工具名/描述带检索语义
   （search / query / retrieve / lookup / find / grep / 搜索 / 检索 / 查询 / 查找）
   **且** 入参里有一个**自由文本查询参数**（query / q / keyword / text / question / 搜索词）。
   ⭐ 第二条不能省：只看名字会把 `query_employee_profile(name)` /
   `query_kpi(month)` 这类**业务参数化查询**误判成检索工具 —— 它们要的是一个
   姓名/月份，不是一段自然语言问题，调过去必然参数不匹配，**能力探测反而
   制造了新的失败**。
2. **没有检索能力 → 返回空结果，不抛异常**：抛了会被上层记成故障，那是**谎报**。
3. 显式配了 `tool_name` 就以它为准，但**配错必须看得见**（返回 None + 说明原因），
   不能静默回退到别的工具（否则"调通了，但调的不是管理员指定的那个"，审计与预期全错位）。

⭐ **成本先测再优化**（本项目第 N 次同款）：探测本身要 `tools/list`，而 stdio 的
`tools/list` 会**拉起一个子进程**。实测 `tools/list ≈ 1.2s/server`，
"直接调不存在的工具"也 `≈ 1.2s/server` —— **两者几乎一样**，成本全在
"拉起子进程"这一层。所以"在同一个 session 里先 list 再 call"**省不了时间**，
只有**缓存**能省：工具列表按**连接参数指纹**缓存（`MCP_TOOL_DISCOVERY_TTL`，
默认 300s），由"注册中心发现"与"第五路能力探测"**共享同一份** —— 一次发现，两处用。
实测第二轮召回 **13.17s → 0.03s**。

⭐ **WeKnora 有专属的第 3 路**，第 5 路不许再查一遍：扩展表里那条内置 weknora 行是
`enabled=1`，于是路径 5 会再查一遍，同一份网络请求打两次（实测日志里每轮两次
"weknora 路已完全降级"）。

**守卫**：`backend/tests/test_mcp_retrieval_capability.py`（含**真实 stdio 子进程**
跑的"6 个内置 server 一个都不是检索源"）。

#### 14.1.5 注释在讲一个**不存在**的行为 = 代码与文档同时说谎（2026-10-20 修复）

`entity_linker.link_entity` 曾经有"第 1 步：在 Milvus 的 `entities` 集合做向量检索，
相似度 ≥0.85 才接受链接"。听起来是条正经链路，实际上 **`entities` 集合从来没有
写入方**（全仓 `add_documents()` 只写 `faqs` / `documents` / `diagnostic_memory`）。
于是那一步**恒"无命中"**，实体链接一直走的是 Neo4j 模糊搜索 —— 而注释、docstring
与文档都在描述那条**从未生效**的向量路径。

代价是实打实的：每次实体链接多一次 Milvus 查询，外加一次**空集合的 HNSW 索引构建**
（`ChromaStore._get_or_create_collection` 会把那个空集合真的建出来）——
而"集合存在却永远为空"在排障时极易被误读成"数据丢了"。

现在这一步被删掉（**行为不变**：它本来就没生效过）。随之删掉的 `threshold` 参数：
它唯一的用途是给向量相似度设门槛，**留着一个被忽略的参数比删掉更糟** ——
调用方会以为"0.85 还在生效"，而它其实已经空转。

⭐ 通则：**注释描述的路径必须真的在跑**。要判别，最快的办法是查
"**谁往那个集合/表/索引写过数据**"—— 写入方在哪，是判定"这段代码是不是死代码"
最直接的证据。（与 §14.1.2 同源：链路上每一层自检都是绿的，唯独没人问
"这一层到底被走过吗"。）

**守卫**：`backend/tests/test_entity_linker_degradation.py`（源码级 + 行为级双保险）、
`backend/tests/test_retrieval_content_integrity.py`。

### 14.2 降级不得破坏既有状态 ⭐（#14 的对偶）

#14 说"失败要降级、别崩"，但**降级本身不能是破坏性操作**。否则"优雅降级"会变成"优雅地弄坏"：

- `ingest._rebuild_bm25` 曾无条件 `build(entries)` + `save()`。Milvus 读回失败时 `entries` 为空，于是把生产索引**覆盖成 42 字节的空 pickle**，还打印"重建完成: 0 条文档"。后果极其反直觉：**用户导入一份文档，反而把原本能用的关键词检索整条腿打断**，错误码/工单号全召不回，而且**没有任何报错**（BM25 只是"无结果"，会被降级链当成"正常无命中"）
- 判别特征：索引文件从 69978 字节（有效）突变成 42 字节（空 pickle）
- 修法：**读不到数据就中止，绝不覆盖**。宁可索引是旧的（缺新文档），也不能是空的（什么都不剩）。注意"部分失败"（一路成功一路失败）仍要重建——用已读到的那部分；只有**一条都没读到**才是数据缺失
- 通则：**重建/覆盖类操作先验证输入非空**；同步校验产物（字节数/条数/回读），而不是只确认没抛异常

### 15. 判定层（System One）接入纪律 ⭐

判定模型（百炼 `decision-model-preview`）补在管线上方，一次前向返回带概率的判定，不生成文本。接入有六条硬纪律：

- **总开关默认关闭**：`JUDGMENT_ENABLED=False` 时所有判定代码路径**完全不进入**，生产行为与接入前逐字节一致——这是所有回归测试的锚点
- **每个切入点独立开关**（`JUDGMENT_INTENT_ENABLED` / `RAG_GATE` / `GUARDRAIL` / `JUDGE` / `TOOL_DISPATCH`），逐个灰度，不要一次全开
- **置信门控 + 静默回落**：判定只在 `confidence ≥ JUDGMENT_INTENT_MIN_CONFIDENCE` 时接管，否则回落原有 DeepSeek / 规则引擎路径。判定是**增强，不是单点依赖**
- **阈值只在 `utils/judgment_thresholds.py` 一处**：路由函数读集中层对象，禁止就地硬编码数字。改 instructions 会让前后两次答案不可比，改阈值不会
- **占位阈值下不许开（构造期硬闸）**：`judgment_thresholds.THRESHOLDS_BACKFILLED=False` 时，`config.Settings()` **直接抛错**拒绝任何判定开关（`_guard_judgment_not_backfilled`）。
  ⚠️ 为什么不能只靠"默认关"：默认关只挡默认值，挡不住 `.env` 里的一行 `JUDGMENT_ENABLED=true`；
  而阈值此刻全是官方 cookbook 示例值（未在本项目 48 条金标上校准，基准结论 No-Go / 判定侧 -4.2pt），
  占位阈值一旦上线，生产路由会被没校准的数字改写（意图判错 / 段落被误丢），且**全程没有任何报错**
- **接入点必须自报「判定层未上线」**：4 个生产接入点（`intent.py` / `safety.py` / `supervisor.py` / `graph_rag.py`）所在函数必须带横幅文案（文案常量 `JUDGMENT_NOT_LIVE_MARKER`，单一真相源）；
  阈值回填后必须**同时撤掉**横幅，否则"未上线"成了一句谎话。守卫 `tests/test_judgment_not_live_guard.py`（期望状态由 `THRESHOLDS_BACKFILLED` 决定 → 翻标志即变红，逼着维护者更新自己）

⚠️ **采集流程不被这道闸堵死**：`evaluation/judgment_bench.py` 直接调 `DecisionClient.ask()`，而 `ask()` **不看总开关**。
一旦给 `ask()` 加上总开关判断，"要回填得先开、要开得先回填"就是死锁 —— 守卫 `test_bench_collection_path_ignores_master_switch` 守着这条不变式。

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

⭐ **2026-10-21 起"保持关闭"不再靠自觉**：占位阈值下开判定层会在 `Settings()` 构造期**直接抛错**（见 §15 的硬闸）——因为"默认关"挡不住 `.env` 里的一行 `JUDGMENT_ENABLED=true`，而占位阈值上线后的表现是"意图判错/段落被误丢 + 全程无报错"，比开着更危险。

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

### 22. 评估门禁"红"不等于"效果差"，先看它是不是根本没跑 ⭐（2026-09-29 实踩）

`evaluation/llm_judge.py` 曾写 `JUDGE_SYSTEM_PROMPT.format(question=..., answer=...)`，
而模板里有一段 **JSON 输出示例**（`{ "accuracy": 0.9, ... }`）。
`str.format` 把 JSON 花括号当占位符 → **每条用例都抛 `KeyError`** →
`run_case` 整条失败 → `results_list` 为空 → `run_ci_gate` 恒返回
`veto_reasons=["无评估结果"]`。

⭐ 也就是说 **L4 判定层（占综合分 20%）从未真正生效过**。它能活这么久，
是因为 `run_full_evaluation` 用 `except Exception` 把异常吞成一行
`⚠ 执行失败`；门禁本来就是红的，于是没人把"红"和"L4 崩了"联系起来。

修法与通则：
- **不要用 `{{ }}` 转义**——改法对但脆弱：下次往模板里再加一段 JSON 示例就再踩一次，
  且没有任何测试会红。正确做法是 system prompt **保持静态**、用户内容进 `HumanMessage`。
  顺带两个好处：system 前缀稳定能命中 prompt 缓存；用户输入属于不可信文本，
  不该占 system 角色的话语权（与约定 #17 一致）
- 回归哨兵 `tests/test_llm_judge_prompt.py`：断言模板里**不存在** `{name}` 占位符
  （结构不变式，比"调一次看会不会抛"更根本）
- ⚠️ 通则：**`except Exception` 吞掉的异常，会让"这一层从没跑过"和"这一层效果差"
  在报告里长得一模一样**。评估/门禁类代码里，异常必须留下**可区分**的痕迹
  （单独计数、单独的 comments 文本），否则门禁红只是"反正一直红"

### 23. 隔离 fixture 与"业务数据前提"会互斥 ⚠️（2026-09-29 实踩）

`_isolate_sqlite`（autouse）把 `SQLITE_PATH` 指向空的临时库后，
**`users` 表是空的**，于是所有走 `Depends(get_current_user)` 的端点测试
一律 `401 User not found`——**token 本身有效也不行**，因为认证是
"token 里的 username → 查库"。

看起来该在 conftest 里统一种一个 admin 用户。**但那样会打断另一个文件的前提**：
`test_admin_api.py` 断言 `seed_initial_admin()` 返回密码，即断言 admin **尚不存在**。
两个前提互斥，全局种子让该文件 16 条 ERROR。

- 结论：**conftest 只管隔离，不管业务数据**。需要用户的测试在自己内部建号
- 通则：给 autouse fixture 加"全局数据种子"前，先 `grep` 有多少测试
  断言了"这张表**应该**是空的"——那类测试会集体变红，而报错（`assert None is not None`）
  与真实原因（种子抢跑）毫无关联

### 24. 变异验证的假绿：把文件改坏 ≠ 守卫能红 ⭐（2026-10-21 实测）

`scripts/dev/verify_e2e_catches_regressions.py` 是本项目"守卫必须证明自己能红"的执行器。
它判定"守卫能红"的口径是 **pytest 返回码非 0** —— 但返回码非 0 有两种**完全不同**的原因：

1. **守卫的断言失败** —— 这才是"守卫能红"的证据；
2. **收集期就炸了**（语法错误 / 导入失败）—— 守卫**根本没跑**，但脚本照样打印"✅ 变异后变红"。

**实测踩到的是 (2)**：变异清单里有 9 条替换串写了转义引号（`\"`），落盘后是**语法错误**——
这 9 条一直是靠 (2) 在"通过"的，从来没证明过自己。与本项目"替身比生产宽容 = 假绿"同族，
只是这次骗过的是**验证工具本身**。

三处修正（已落地）：

- 替换串必须**写入即合法**：外层用单引号 + `\\1`（`r"...\"..."` 里的 `\"` 会被原样写进文件）
- `_mutate` **落盘前**编译校验 `.py` —— 语法错误直接抛错，文件不落盘（不会污染工作区）
- 主循环**三态**判定：收集期报错 ≠ 守卫能红（`_is_broken_mutation`）

⭐ **通则**：
- **"测试失败"要问"哪一类失败"**：断言失败 = 检测器有效；收集/导入失败 = 检测器没跑。
  任何"用失败证明有效"的工具，都必须先把这两类分开
- **新守卫必须登记进 `BEHAVIOR_MUTATIONS`**（脚本自带 `_check_registry_freshness` 反向点名）——
  "忘了登记"是这条纪律最常见的失效方式：守卫写好了、测试全绿，但从未被证明有效，而流水线照样绿
- ⭐ **"变异后守卫仍绿"要先问"这个变异是空操作吗"，再问"守卫是不是坏了"**：
  实测踩到一条"转人工提示改回整轮次标志"的变异**一直绿**。真相是变异命中了
  `safety.py` 里**两处**同名 `if _hint not in answer:` 的**第一处**，而那一支
  （连续 3 轮未解决）**必然与另一支**（本轮高风险拒答）同时触发 → 改成整轮次标志
  在生产里**行为等价** → 守卫正确地保持绿。
  处置：用定长 lookbehind 精确锁定行为可观测的那一支。**判据**：变异点所在的分支
  是不是"总是与别的分支一起触发"——一起触发 = 变异可能什么也没改变

### 25. 模型加载**只在启动期预加载**发生；请求路径不再加载模型 ⭐（2026-10-23 批次 7-I）

`app/utils/embedding_client.py` 的加载有**唯一入口**：`warmup_models()`（启动期预加载）。
请求路径只做两件事：**取已就绪的模型**（`request_embedder()` / `request_reranker()`），
或者**快速降级**。

**为什么必须收敛**（不是"首请求慢 25s"的小事）：

- 模型目录在一条**会复位的 USB 盘**上时，读 2GB 权重的故障形态是**永不返回**
  而不是抛异常 ⇒ 调用方的 `except` 降级分支**永远不触发**（它只在"肯失败"时才生效）；
- watchdog 的 120s 预算**形同虚设**：2026-10-22 E2E 实测 —— 预算早就到期，
  但主线程**拿不到 GIL**（torch 反序列化在 C 层独占），连那行"放弃等待"的日志都
  打不出来 ⇒ 整个事件循环冻了 **42 分钟**；
- 每次**重试**加载 = 再起一个**回收不掉**的线程（卡在内核 I/O 里，连进程都杀不掉），
  每个约 1GB。

**三条必须记住的语义**：

1. **预加载失败要"粘住"**：请求路径**不再重试加载**，直接快速降级（向量路标 failed，
   BM25/图谱/扩展源继续作答）。状态机：`not_started → pending → ready / failed / skipped`。
2. **预加载进行中：嵌入等、重排不等**。嵌入是向量路的命脉（早到的请求等它 = 好过一次
   检索少一路）；重排只是**增强**（保序降级即可），让它等 = 为锦上添花把请求挂住。
3. ⭐ **闸门必须在外层**（不能塞进 `lru_cache` 装饰的那个函数里）：闸门在内层时，
   "预加载进行中"的请求会**穿过**缓存未命中 → 进入函数体 → 放行 → **再加载一次**
   ⇒ 两个 ~2GB 模型同时在内存里 + 两条卡死的线程。

**配置面（两个开关都有明确默认）**：

| 开关 | 默认 | 含义 |
|---|---|---|
| `MODEL_PRELOAD_ENABLED` | `True` | 启动期是否预加载 |
| `MODEL_LOAD_ON_REQUEST` | `False` | **逃生舱**：请求路径是否被允许按需加载（测试/E2E/诊断脚本） |

⭐ **两个都关 ⇒ 没有任何路径能加载模型** ⇒ 向量检索永久不可用且**不报错**
（症状与"知识库里没有相关内容"完全同形）⇒ `main.py::_assert_model_load_policy`
在**启动期 fail-fast**（与 JWT SECRET_KEY 同款处置：宁可起不来，也不要检索恒空）。

⭐ **通则**：

- **"降级"要能看见**：模型状态经 `/api/health` 的 `models` 字段暴露
  （`embedder:ready, reranker:skipped`；`skipped` = 被显式跳过/禁用，不是 `disabled` 这个值）；但 `overall` **不**因模型降级而变 degraded
  —— 模型是增强，判死服务是错的。
- **闸门会被绕过**：`app/` 里除 `embedding_client` 外**不得**直调裸加载器
  `_get_embedder()` / `_get_reranker()`（守卫用 **AST** 扫，字符串扫描抓不住别名调用）。
  绕过闸门 = "请求路径不再加载模型"这条不变量形同虚设，且**没人会知道**。
- **本地模型三道闸**（2026-10-22 批次 7-H，与本条叠加）：① 进库前**预检本地目录**
  （缺目录/缺 `config.json`/缺权重 ⇒ 立即失败，**禁联网回退** —— HF 会把路径当仓库 ID
  去下载，离线环境那是长时间静默挂起）② `local_files_only=True` ③ `RERANK_ENABLED`
  显式禁用。错误消息必须给**真实本地路径**（只报模型名 = 排查者不知道它去哪儿找了）。
- **两级 E2E 口径必须一致**（后端 `tests_e2e/conftest.py` + 浏览器级
  `frontend/e2e/globalSetup.ts`）：都关重排加载、都放行按需加载、都**显式设数据根**
  （`VRSTAFF_DATA_DIR` 指向临时目录，**压得过 `.env` 里的根** —— 根一旦显式，
  6 条派生路径一律按根重算，光注入子路径会被逐条覆盖 ⇒ 直接写生产库）。

### 26. 派单上下文必须带 intent/entities；supervisor 的 prompt **一个字都不许动** ⭐（2026-10-23 批次 7-I）

审计 D-4 指出"supervisor 的 prompt 拿不到 intent 与 entities ⇒ 同一问题被分类两次"，
且"intent 与 supervisor 决策不一致时**无人观测**"。

本批的处置（用户拍板）：**只把 intent/entities 补进派单上下文，不动 prompt 模板、
不动黄金集基线**。

- **为什么 prompt 不能动**：黄金集跑的是**整图**（`evaluation/runner.py::run_case` →
  `get_graph_async().ainvoke`，supervisor 在图里）⇒ 改 prompt 就挪动基线，
  而门禁余量只有 2 条 ⇒ 属于"动一处、动全局"。
- **改法**：`dispatch_log.append_dispatch()` 让每条派单记录自动带 **intent + entities**，
  并带 **intent_node**（该 intent 映射到哪个节点）⇒ "决策与 intent 不一致"从猜测变成
  **可读事实**（`dispatch_log.intent_mismatches()`）。员工派单也**留痕**
  （此前一条派单记录都没有 ⇒ 看不出"任务为什么落到这个岗位"），但类型用
  `employee_dispatch` —— `dispatch` 会被 `used_agents()` 计入，污染 supervisor
  第二跳"已派过谁"的过滤口径。
- ⭐ **把"不动 prompt"变成能变红的守卫**：`tests/test_dispatch_context_guard.py::
  test_supervisor_prompt_is_verbatim` 钉住"supervisor 发给 LLM 的消息必须**逐字**等于
  用户原话、系统提示词必须逐字等于 `SUPERVISOR_SYSTEM_PROMPT`" ⇒ 以后谁想把 intent
  塞进 prompt，必须**先显式改这条守卫**，而不是悄悄挪动黄金集基线。

⭐ **通则**：

- **"约束"写在报告里只是一句话** ⇒ 想把它变成纪律，就给它配一条**能变红的守卫**。
- **上游已产出的结构化证据不要在下游丢掉**：intent 节点的合并调用已经抽出错误码/
  工单号（`state["entities"]` 是**原始**实体），派单记录带上它们 ⇒ 同一问题不必被
  分类两次（至少证据还在）。

### 27. ⭐ 状态字段不许撒谎 + 验证工具不许摧毁并发编辑（2026-10-22 实测并修复）

> ⚠️ 编号说明：这两条原为 §25/§26（批次 7-C），因 §25/§26 已被批次 7-I 占用
> （模型预加载 / 派单上下文），顺延为 §27/§28 —— **正文是 2026-10-22 的原文，未改**。

**① 降级必须体现在状态字段里**

`status=ok` 必须意味着"该做的都做成了"。抽取全失败却仍写 `status=ok` +
`entity_count=0` → 对外表现是"摄取成功，但图谱是空的"，且**没有任何地方**说这是降级。

- 根因形态：`extractor.extract_from_chunk` 单块失败"跳过"是**对的设计**，
  但**每一块都失败**时，"全部跳过"与"文档确实没有实体"结果完全一样（都 0/0），
  而 `ingest.py` 只在**整块抽取抛异常**时才降级为 `partial` → 那个分支永远不触发。
- 修法：`extract_from_chunks` 在**全部块都失败**时抛 `ExtractionFailed`
  → 下游**已有的**降级路径接管（`status=partial` + 降级日志，向量仍写入 = 合法降级）。
  部分块失败**不抛**（其余块的产出仍然有效），只记汇总 warning。
  ⚠️ `extract_from_chunk` 的公共契约（失败返回空结构、不抛）**不许动**（有既有测试依赖）——
  需要"成功与否"信号时走内部的 `_extract_one`。
- 守卫：`tests/test_extraction_failure_status_guard.py`（11 条）。

**② 验证工具的兜底还原只认"自己的残留"**

`scripts/dev/verify_e2e_catches_regressions.py` 的兜底还原曾把
**别人在我运行期间写的改动**按启动快照覆盖掉 —— 而启动快照恰好 == HEAD，
于是 `git status` 干净、`git diff` 为空 → **零信号**（实测：另一会话 5 个在途文件被抹）。

- 现在的判据（`_restore_leftover_mutations`）：
  当前字节 == 我写下的变异态 ⇒ 是我的残留 ⇒ 还原；
  当前字节 == pristine ⇒ 本来就没脏；
  **两边都不等 ⇒ 有人改过 ⇒ 只报告，绝不写回**。
  为此 `_mutate` 会登记 `MUTATED_SNAPSHOTS`（变异态字节）——
  没有这张表就分不清"我的残留"与"别人的改动"。
- ⭐ 那行 `⚠️ 以下文件未还原, 正在恢复` 曾经是**事故报告**而不是警告 ——
  它点名的文件恰恰是"别人的在途改动"。现在它只列**我的**残留；
  别人的改动走新的 `ℹ️ 以下文件在运行期间被改过（不是我改的, 不动它们）`。
- 守卫：`tests/test_mutation_script_restore_scope_guard.py`（5 条）。
- ⭐ 推论：**会临时改写文件的工具一律在隔离 worktree 里跑**
  （`git worktree add --detach`），主工作区一行都不碰 ——
  这不只是"别互相污染"，是**别互相摧毁**。

**③ 假 LLM 的剧本要覆盖 E2E 依赖的每条链路，且特征串取自产品常量**

假 LLM 原来只按**工具名**匹配剧本，而图谱抽取是**无 tools 的普通 invoke**
→ 永远命中不上 → 回纯文本 → 每块都 JSON 解析失败 → 抽取零产出。
症状极像"产品抽取坏了"，真相在测试基础设施里（与"工具名拼错 → 风险闸失效"同族）。

- 现在按 **system 提示词**匹配（`ScriptedTextReply`），阻塞与流式两条路径都接上。
- ⭐ 特征串**必须取自产品常量**（`EXTRACT_SYSTEM_PROMPT` 首行），手抄会静默失配：
  产品提示词一改 → 假 LLM 匹配不上 → 症状又变成"产品坏了"。
  守卫断言的是"**等于**产品首行"而不是"是子串" —— 只验子串的话，
  手抄一个前缀照样通过（实测变异验红时就是这么漏的）。
- ⭐ 只修产品不修假 LLM 会让 fullstack 档"变绿"却**变成橡皮章**：
  那条用例的断言是 `if status == "ok": 要求计数 > 0`，
  status 变 partial 就跳过断言 → 图谱写入路径反而没人验了。

### 28. ⭐ 跨进程读写文件，路径必须由**被测那一侧**产出（2026-10-22 实测并修复）

**E2E 是两个进程，两套环境。**

- 被测进程（uvicorn 子进程）：env 由 `backend/tests_e2e/conftest.py` 注入，
  数据路径全部指向 pytest 临时目录。
- 测试进程（pytest 本体）：env 来自 `backend/.env` 与调用方环境变量，
  **同样的字段解析出的是另一个位置**（很可能是**生产**）。

⇒ **凡是"读写被测进程写出的文件"，路径必须由被测侧显式产出**，
不许在测试进程里用自己进程的 `settings.*` 推断。

- **踩过的两个实例（同一个文件里两次）**：
  ① SQLite：用例用 `settings.SQLITE_PATH` 改库 → 改的是**生产库**
     （`tests_e2e/test_e2e_fullstack.py:421-429` 留了当时的注释）；
  ② BM25：用例用 `settings.BM25_INDEX_PATH` 读索引 → 读到**生产索引**
     （断言照样过 = **假绿**，还碰了生产数据），两条路径不一致时直接
     `FileNotFoundError`。
  ⭐ 两次长得不一样、看着不像同一类问题 —— 所以**修完一个实例要问
  "还有哪些实例"**，而不是"这个改好了"。
- **修法**：`tests_e2e/conftest.py` 的隔离路径**只算一次**（单一真相源），
  子进程 env 与 fixture 暴露的权威路径引用**同一个变量**；
  `e2e_server` 命名空间暴露 `bm25_index_path` / `sqlite_path` /
  `checkpoint_db_path` / `upload_dir`，用例一律从这里取。
- **守卫**：`backend/tests/test_e2e_path_isolation_guard.py`（5 条）。
  ⭐ 用 **AST** 扫描而不是字符串扫描 —— 用例里有一段注释**正是拿
  `settings.SQLITE_PATH` 当反面教材**讲坑的，字符串扫描会误报。
- ⭐ 由此引出一条通用纪律：**"测试通过"要能回答"验的是哪一份数据"**。
  一条断言如果可能在**另一份文件**上照样成立，它就同时是**假绿**和**越界读**。

### 29. ⭐ 同一份规则只能有一个出处；降级要"看得见"；变异锚点不许以 `$` 结尾；替身必须打在**活模块**上（2026-10-23 批次 7-L）

> ⚠️ 编号说明：本批最初按"下一个字母"取名 7-J，**提交后**发现同伴会话已把 7-J
> 用在「虚拟办公室」、7-K 用在「脚本编码」⇒ 本批顺延为 **7-L**（批次号是
> 共享命名空间 ⇒ 取号前先 `git log` 看一眼已被占用哪些）。
> ⚠️ 已提交的**前四笔** commit message 里写的仍是 "7-J"（同伴已在其上提交，
> 改历史风险大于收益 ⇒ 不重写，**以本条与 CHANGELOG 的 7-L 为准**；第五笔起已写 7-L）。

**① 同一份规则（prompt 里的约束/契约）只能有一个出处**

- 病灶（审计 P5）：员工 prompt 里"必须调用工具，不许只口头说已经办好了"这条
  规则**写了两遍**，而且**措辞还不一样**（另一处写的是"不要只口头描述已经做了"）。
  ⇒ 改一处漏一处 = 某个路径悄悄不守；员工同时有业务系统与工具时，
  **拼出来的 prompt 把同一条规则说两遍**。
- 修法：规则收成**唯一常量** `app/agents/employee_prompt.py::TOOL_CALL_CONTRACT`，
  两处都引用它；`_system_block` 只说"接入了什么"，不再复述规则。
- ⭐ **判据按"会不会进 prompt"算，不按"源码里有没有这个字面量"算**：
  注释里引用旧措辞（在讲为什么改）**不算副本**；守卫因此用 **AST 取代码里的
  字符串常量**（剔除 docstring），而不是数文本出现次数。
- ⭐ **延伸**：规则**只在它可执行时**出现 —— 没有工具时不说"必须调用工具"
  （那是给模型一条**无法执行**的指令，与 §4「契约指向不存在的段落」同族错误）。
- 守卫：`backend/tests/agents/test_employee_prompt_single_source_guard.py`（13 条）。

**② 降级要"看得见"，不只是"可计算"**

- 病灶（审计 P7）：工具循环降级（`bind_tools` 失败 → 退化为单趟作答）此前
  **只有一行 warning** ⇒ 用户的答案"看起来完全正常"，而这一轮**一个工具都没调**
  ⇒ 而员工 prompt 里恰好写着"必须调用工具" ⇒ 用户拿到的答案可能在描述一件
  **从未发生**的事。
- 修法两步：① 降级落进 `degradations` 侧车（**唯一**降级通道，见 §14）；
  ② 降级摘要进 **span meta** ⇒ `/api/traces` 读得到。
- ⭐ **不另开 `tool_loop_degraded` 布尔字段**：那会是同一件事的**第二个真相源**
  ⇒ 迟早不同步 ⇒ 违反 §27「状态字段不许撒谎」。
- ⭐ **长生命对象不许挂实例级状态**：员工 agent 实例随图编译一次就长期复用 ⇒
  降级必须沿**返回值**流回节点（state 是唯一安全的载体），否则会**跨请求泄漏**。
- 守卫：`backend/tests/agents/test_tool_loop_degradation_visibility_guard.py`（12 条）。

**③ 变异锚点的正则不许以 `$` 结尾（CRLF 仓库）**

- 症状：锚点**命中 0 次** ⇒ 那条变异是**空操作** ⇒ 它会以"守卫没抓到"的面目
  **静默消失**（§24 的同族，且更隐蔽：空操作不报错）。
- 根因：`.gitattributes` 规定 `*.py text eol=lf`，但**工作区**里随时可能是
  CRLF（任何写盘的工具都可能改行尾）⇒ 多行模式下 `$` 只在 `\n` 前匹配，
  中间那个 `\r` 就把锚点挡掉了。
- 修法：锚点**不带行尾 `$`**（或用 `\r?$`）；⭐ 并且**每次改完注册表都要跑校验**：
  命中数必须**恰好 1** + 替换后仍可编译 + 无重复登记
  （`%TEMP%\vrstaff_validate_registry.py` 这类校验脚本必须自己先跑通）。
- ⚠️ 反向的同款坑：校验脚本自己也会误报（前端用例路径是**相对 `frontend/`**
  解析的，不是相对仓库根）⇒ **校验器的判据也要被质疑**，别把它的结论当事实。

**④ 守卫的替身必须打在"活模块"上 —— 断言失败时先问"替身装上了吗"**

- 症状（2026-10-23 实测）：守卫断言"研究员路径没有降级记录"，看起来像
  **生产没留痕**（P7 的病灶复发）⇒ 实则**替身根本没装上** ⇒ 这是**假红**，
  而且根因离症状极远。
- 根因：`backend/tests/conftest.py::_reset_app_modules` 在**每个测试前**把
  `sys.modules` 里的 `app.*` **整个清掉**（防上一个测试的 fake state 污染
  下一个）⇒ 守卫文件在**模块级** import 到的 `employees` 是**会被丢弃的旧
  模块对象** ⇒ `monkeypatch` 打在那份旧对象上 = **打空** ⇒ 被测代码在
  **调用时**解析全局名时拿到的是**新实例** ⇒ 真检索 / 真 MCP 工具被调到了
  （日志里能看到 graph_rag / weknora / milvus 的真调用）。
- 修法：守卫**不在模块级** import 被测对象，改成每个测试**现取活模块**
  （fixture）；跨模块的替身要注意**取模块的顺序** —— 先取 `employees`，
  再 import `deep_employee` ⇒ 后者顶层的
  `from app.agents.employees import BaseEmployeeAgent` 才会拿到**同一份**
  （已被 monkeypatch 的那份）⇒ 基类方法解析到同一份全局名。
- ⭐ **通用判据**：断言失败时**先问"替身装上了吗"，再问"生产对吗"** ——
  这两个问题的顺序反了，就会把"测试写错了"当成"产品有 bug"去改产品
  （本次差点把产品改回去）。
- ⭐ 鉴别法：日志里出现**真链路**的调用（真检索 / 真 MCP / 真网络）⇒
  是"替身没装上"，不是"产品没走那条路"。

**⑤ 「没红」与「没跑到」必须能区分（返回码非 0 有三种含义）**

- 场景（2026-10-23 实测）：变异脚本判「这条变异把文件改坏了（所以守卫根本没跑）」
  时，看的是**跑器返回的尾部窗口**，而标记词（`Transform failed`）常落在窗口
  **之外** ⇒ 判定失明 ⇒ 一条「文件被改坏、守卫**一句断言都没执行**」的变异
  被记成「✅ 变异后变红」= **假红**。
- ⭐ 根因之一更朴素：**替换串必须是该语言的合法语法** —— 那条前端变异用了
  **Python 风格的 `#` 注释** ⇒ TypeScript 语法错误 ⇒ esbuild 转译失败
  ⇒ vitest 收集到 **0 个用例** ⇒ 守卫没跑。
- 修法：① 判定放到**跑器**里做（那时完整输出还在手上），结论用**哨兵前缀**
  到窗口上；② 判定抽成**纯函数**（`_window_with_broken_flag`）⇒ 可被守卫直接断言。
- ⭐ **通则**：`rc != 0` 有**三种**含义 ——「守卫抓到了」/「守卫没跑」/「变异自己坏了」
  ⇒ **只有第一种**才叫「守卫能红」⇒ 任何"跑一遍看返回码"的判定都必须三态化。
- ⭐ **我自己也踩了同款**：第一次证明「新守卫能红」时，探针只看 `rc != 0`，
  而那次 rc=4 是 `file or directory not found`（守卫文件还没进副本）
  ⇒ 守卫根本没跑 ⇒ 我差点把「没跑到」报成「能红」。
- 守卫：`backend/tests/test_mutation_broken_detection_guard.py`（5 条，已实跑证明能红）。

### 30. ⭐ 配对信息不许由两个平行数组拼出来；未知码原样显示；白面容器上的凹陷面不许用 `--bg-subtle`（2026-10-23 批次 7-M）

**① 两个平行数组不能当配对用**

- 场景：降级侧车 `degradations` 落进 span meta 时，最早给的是两个**扁平数组**
  （`degradation_stages` / `degradation_reasons`），且两者是**各自独立**产出的。
- ⇒ 一条**只有 reason 没有 stage** 的记录，会让 `reasons` 比 `stages` 长 1
  ⇒ 下游 `zip(stages, reasons)` 就是**张冠李戴**：把「一条没标阶段的降级」
  报成「工具循环降级」⇒ 排查者被**带偏**（看见了，但看见的是错的）。
- 修法：后端**逐条**产出配对记录 `degradation_entries: [{stage, reason}]`，
  扁平数组由它派生（只是聚合用的，不许拿来配对）；
  前端**只**从配对记录读；库里**已存**的旧行没有这一项 ⇒ 前端退化成
  「两栏分列」，**绝不硬配**。
- ⭐ **通则**：**凡是要"两两对应"的信息，就必须以配对形态落库/落盘** ——
  两个平行数组只在"只做集合统计"时才安全。
- 守卫：`backend/tests/observability/test_degradation_pairing_guard.py`（7 条）+
  前端 `frontend/tests/traceDegradation.test.tsx`（11 条），均已实跑证明能红。

**② 未知码原样显示，前端不许猜**

- 降级的 `stage` / `reason` 是**后端的码**；前端维护一张码表做中文标签。
- ⇒ 码表漏一个就**原样显示那个码**，**不许**猜一个"看起来对"的中文 ——
  猜错等于**编了一个不存在的降级原因**，比显示原始码更糟。
- ⭐ 同族：「没数据显示成"—"而不是 0」（B-5）—— 都是"不替后端编结论"。

**③ 白面容器上的凹陷面不许用 `--bg-subtle`**

- 浅色主题下 `--bg-subtle` 就是白（`#FFFFFF`），而抽屉/面板底也是白
  ⇒ 拿它当凹陷面 = **白卡涂白，等于没画**（只剩一根发丝边）。
- ⇒ 凹陷面（代码块 / 错误框 / 次级面板）一律 `var(--bg-hover)`
  （见 `styles/tokens.css` 纪律 2）；`--bg-subtle` 只用于**浮在灰画布上的卡片**。
- 守卫：`frontend/tests/traceDegradation.test.tsx`（扫白面容器里不许出现
  `background: 'var(--bg-subtle)'`）。

**④ ⭐ 判据不许扫全文：「自己写的标记词」会出现在自己的断言里**

- 场景（2026-10-23 批次 7-M 实测）：变异脚本判「这条变异把文件改坏了
  （所以守卫根本没跑）」，做法是**全文扫描**一组标记词。
  而标记词里有哨兵 `[变异把文件改坏了]` —— 守哨兵的那个守卫，pytest 会把
  **常量的 repr** 一并打进失败输出（`where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL`）
  ⇒ **它把自己判成「文件坏了」** ⇒ 明明红了 2 条断言，却被记成
  「守卫根本没跑」⇒ 那条变异不算数 ⇒ **整轮 rc=1**。
- ⭐ 通则：**凡是"靠输出里的某个词"下判据的工具，都必须问一句
  「这个词会不会出现在我自己的断言/日志里」** —— 会的话，它就是一颗地雷。
- 修法（三条同时做，缺一不可）：
  1. **哨兵只靠前缀判定**（`out.startswith(...)`），**不做全文扫描** ——
     哨兵是**跑器自己加的前缀**，不是证据；
  2. **判据顺序**：先看**跑器自己的失败计数摘要**
     （pytest `2 failed, 300 passed` / vitest `Tests  1 failed | 22 passed`）
     ⇒ 有失败计数 ⇒ 就是**守卫红了**，哪怕断言文案里出现了标记词；
  3. 「文件坏了」与「守卫红了」的分判抽成**纯函数**
     `_classify_mutation(failed, out) -> "broken" | "red" | "green"`。
- ⭐ 顺带一条：**探针/仪表盘也会犯同一族错** —— 我自己的探针第一次判
  「这条变异能红」时，用的也是"扫输出找标记词"，于是把一条**真断言红**
  判成「变异自己坏了」⇒ **复用产品里的那个纯函数**才是正解。
- 守卫：`backend/tests/test_mutation_broken_detection_guard.py`（8 条）；
  变异登记 +3（注册表 143 → **146**），三条都实跑证明能红。

### 31. ⭐ 静默跳过比失败更危险；子集结论不许自称「全部」；变异脚本优先在隔离副本里跑（2026-10-23 批次 7-O）

> ⚠️ **批次号更正**：本批的**代码提交** `5176076` 的提交信息里写的是「批次 7-N」——
> 那时同伴的办公室批次（也是 7-N）尚未落库，两个批次**撞号**了。
> 办公室那批从 2026-10-22 就在进行（更早）⇒ **本批以 7-O 为准**，
> 代码提交信息**不改**（不重写已提交历史），以本文与 CHANGELOG 的 7-O 为准。

**① 「不适用就跳过」必须配一条会红的守卫**

- 场景（2026-10-23 批次 7-N 实测）：同伴新增的一条变异锚点写成
  `' office-badge-breathe'`（引号后多一个空格），代码里是 `'office-badge-breathe'`
  ⇒ 锚点**命中 0 次** ⇒ 该条被判成「本 checkout 不适用」而**跳过**
  ⇒ 症状（「一切正常」）与「变异写错了」**完全一样**，没有任何报错
  ⇒ CI 的「0 跳过」闸门会红，但**没人知道是哪一条**。
- ⭐ 通则：**任何"不适用就跳过"的判据，都必须配一条会红的常驻守卫** ——
  否则「跳过」与「通过」在症状上无法区分，等于把一条性质**静默地**丢在验证之外。
- 修法（三条同时做）：
  1. 脚本新增 `--check-anchors`（**只校验清单本身，不跑测试**）：
     锚点**恰好命中 1 次** / 目标文件在 / 用例文件在 / `.py` 替换后仍能编译；
  2. 新增常驻守卫 `backend/tests/test_mutation_registry_guard.py`（7 条）：
     R1 真清单必须健康；R2 **反向自检**（造坏条目必须报出问题、造好条目必须**不**报）
     ⇒ 判据自己坏了它会红，而不是永远绿；
  3. **命中 0 次**与**命中 ≥2 次**都要算问题 ——
     后者意味着「变异落到哪一处全靠谁先出现」＝ 不可复现。
- ⭐ 这道检查当场抓到了**我自己**的两处漂移（前瞻没算上中间的注释行 /
  被改形态的那一行没同步）—— 而静默跳过是**抓不到**这两类错的。
- ⚠️ 替换串里的类名也要**逐字对齐**：类名带前导空格时
  `classList.contains('office-badge-breathe')` 仍为 false ⇒ 守卫看不见这次变异
  ⇒ 变成「改了但仍绿」。

**② 子集结论不许自称「全部」**

- `--only=<子串>` 只跑清单的一个子集时，结论段若照旧说
  「全部守卫都证明了自己能红」⇒ 那是 **claim > evidence**：
  没跑的那些守卫本轮**没有被验证**，说「全部」等于替它们背书。
- ⇒ `_render_conclusion` 加 `subset_label`：子集结论**自己声明是子集**
  （「本轮**子集**（xxx）里的 N 条守卫都证明了自己能红 —— ⚠️ 这是**子集**结论, 不代表全量」）。
- ⭐ 通则：**任何只验证了一部分的结论，都必须自己报出它是哪一部分** ——
  否则「少跑了」会被读成「都跑了」。

**③ 变异脚本优先在隔离副本里跑**

- 场景（2026-10-23 批次 7-N 实测）：我在**主工作区**跑 `--only` 探针，
  脚本正在原地改 `frontend/src/stores/office.ts`
  ⇒ 我 `git diff` 时看到的是 `if (seq === overviewSeq) return  // 变异: …`
  —— **变异态**就在我的提交窗口里，差一步就提交进去。
- ⇒ **提交前必须逐字看自己那几个文件的 diff**，不能只看 `git status` 的文件名
  （文件名会变，但内容是别人的；「文件名没变」不等于「内容没变」）。
- ⇒ 更稳的做法：**变异验证只在隔离副本（worktree）里跑** ——
  主工作区跑 ⇒ 一旦被硬杀（Windows 上 `task_stop` 是硬杀，Python 的 `finally` 不执行）
  变异态就**留在**工作区。
- ⚠️ 与上文「跑变异脚本前后的工作区纪律」的关系：那节讲的是**在主工作区跑**时的
  留底 / 还原 / 复核；本条是**更优先**的做法 —— 能用副本就别在主工作区跑。

**④ 变异脚本**没有 argparse** ⇒ 未知参数会被静默忽略并整轮开跑**

- 事实（2026-10-23 实测）：`backend/scripts/dev/verify_e2e_catches_regressions.py` 里
  **没有** `argparse` / `parse_args`；它只手写认两个参数：
  `if "--check-anchors" in sys.argv` 与 `[a for a in sys.argv if a.startswith("--only=")]`。
  ⇒ 传任何**其它**参数（例如 `--shard=2`、`--limit 5`）⇒ **全部被忽略** ⇒
  **整轮照跑**（不是"按参数跑子集"）。
- 症状最坏的一种：人以为跑了个 5 条的小子集，结果**整轮 160+ 条**跑了 40 分钟
  （同伴会话实测踩到，只能紧急停任务）—— 而**屏幕上没有任何"参数不认识"的提示**。
- ⇒ 纪律：**跑之前先确认脚本认哪些参数**（`grep -n 'sys.argv' <脚本>`），
  不要凭「别的工具有这个参数」就传。
- ⇒ 真正的解法是给脚本加**显式 argparse + 未知参数报错**
  （`parse_args()` 遇未知参数直接退出），这是下一批的候选；
  ⚠️ 加了分片参数后还有一条（同伴 2026-10-23 提醒）：
  **每个分片都要能独立判定「基线真的跑起来了」** —— 三态契约在分片下更容易被绕过
  （例如「第 2 批」因跑器缺依赖而静默空跑，而整轮仍报「全红」）。

### 32. ⭐「文件在变异清单里出现过」≠「这个文件里每条守卫都被证明过」；JSX 里只有**文本节点**不能带 `//` 注释（2026-10-23 批次 7-P）

**① 覆盖度自检是**文件级**的 ⇒ 同文件里没被引用的守卫仍然无人证明**

- 场景（2026-10-23 批次 7-P 实测）：同伴 7-N 把前端守卫分成两份
  （`officeScene.test.tsx` 守画面 / `virtualOffice.test.tsx` 守数据与页面）。
  7-O 把「数据通路」补进了变异基线，但**页面层**那几条
  （概览失败错误态 / degraded 横幅 / 空名册空态 / 点击工位→抽屉 / 键盘可达）
  **一条都没有对应条目** ⇒ 把实现删掉**一条都不会红**。
  ⚠️ 顺带纠一个口径：同伴记的是**主题级** 5 条，**`it()` 级**不止 5 条
  （degraded 横幅就拆成 2 条 `it()`）⇒ 谈覆盖度必须先说清**按什么粒度数**。
- 而自检工具 `_check_registry_freshness()` 报的是**文件级**：
  「这个守卫文件在清单里出现过没有」⇒ 一个文件只要有**一条**条目引用它，
  就算「已覆盖」⇒ **同文件里没被引用的守卫它看不见**。
- ⚠️⚠️ **它的扫描范围比想象中窄**：它只扫**后端** `tests/` 下的 **Python** 文件
  ⇒ **前端守卫文件整个在它的视野之外**
  （2026-10-23 实测：41 个前端测试文件 / 387 条用例，进清单的只有 **3 个文件 / 53 条**）。
  ⇒ 「没被发现」有两种：**没命中**与**看不见** —— 报「已覆盖」前先问这两句。
- ⭐ 通则：**粒度不够，检测就是假的** —— 覆盖度自检的粒度必须**对齐**要证明的粒度。
  判据：问一句「**这条守卫本身**被哪条变异条目证明过？」，
  而不是「**这个文件**在清单里出现过吗？」
- ⇒ 补法有两条：
  1. **按条目粒度盘点**（哪个守卫文件被引用了几次 / 文件里有几个 `it(`），
     差值就是「没人证明」的**候选**；
  2. ⭐ **要确证就别推断** —— 把每条变异**真的施加一遍** + 跑测试框架的 **json reporter**，
     读出**具体哪几个用例**变红 ⇒ 得到「用例 × 变异」矩阵
     ⇒ 没有任何一条变异能弄红的就是「无人证明」的**确证**。
     ⚠️ 自检：源码里数出来的用例数必须等于测试框架报的用例数，不等即中止。
     ⚠️ 键要用用例**标题**（不含 describe 前缀），否则两个集合永远对不上。

**② 变异替换串落在 JSX 里时，`//` 注释的容错度**实测**过（2026-10-23 批次 7-P）**

- ⚠️ **JSX 文本节点**里写 `// 注释` ⇒ 它**会被当字面量渲染出来**
  （JSX 文本不是 JS；实测 esbuild 输出的 children 就是字符串 `"// 变异: …"`）
  ⇒ 界面上多出一串「// 变异: …」⇒ 文本节点里只能给**纯文本**替换。
- ⭐ **JSX 属性表**里写 `// 注释` ⇒ **合法**（实测 `exit 0`，注释被丢弃）
  ⇒ **不会**转译失败、**不会**造成假绿；
  但代价是注释**不留痕迹** ⇒ 事后看 diff 看不出变异点 ⇒ 排查变难。
- ⇒ 三种位置的写法各不相同，别互相照搬：
  | 位置 | 能带 `//` 注释吗 | 实测结果 |
  |---|---|---|
  | 普通 JS 语句（函数体、`if` 行） | ✅ 可以 | 正常 |
  | JS 表达式容器 `{…}` 里的 JS（`{cond && (` 之后） | ✅ 可以 | 正常 |
  | JSX 文本节点 | ❌ 会**渲染**出来 | children 变成字面量 |
  | JSX 属性表 | ✅ 合法（但痕迹消失） | 注释被丢弃，`exit 0` |
- ⭐ **「假绿」防线不在替换串的写法上**，在脚本的**三态判定**：
  `_classify_mutation()` 靠 `_BROKEN_SENTINEL` 把
  「变异把 `.tsx` 改坏 ⇒ 收集期就炸 ⇒ 守卫一句断言都没执行」
  与「断言失败 ⇒ 守卫真的能红」**分开** ⇒ 前者记成「变异**自身**把文件改坏了」，
  **不算**「守卫能红」（`_mutate()` 只对 `.py` 做 `compile()` 预检，`.tsx` 靠这层兜）。
- ⚠️ 锚点里遇到**中文全角引号**时，用 `.` 吃掉它（`当前显示的是.状态未知.`）——
  逐字转义那对引号既难读又易错（打错一个字符就是「命中 0 次」的静默跳过）。

**③ CI 的失败上限不许由散文决定；它的「条数」必须从**注册表**数出来（2026-10-23 批次 7-P）**

- 场景：`ci.yml` 里 `test-guard-effectiveness` job 的 `timeout-minutes` 是那个 job
  **唯一**的失败上限，而它的**唯一依据**是一段**注释里的散文** ⇒ 既没人验过，
  又成了下一个人拿它当依据的东西（**自我强化**）。
  ⇒ 实测翻车：注册表 129 → 164 条之间没人重算 ⇒ 按它自己那条式子算出来的下限
  （**344 分钟**）**已经超过现值 200** ⇒ job 会被 kill ⇒ **一条失败断言都没有**，
  只有超时日志 ⇒ 看的人会误判成"某条变异没抓住"，而真相是"门禁根本没跑完"。
- ⭐ **代价是不对称的**：卡太紧 ⇒ 误判（超时与"没抓住"长得一样）；
  给得宽 ⇒ 只是 CI 多跑几分钟 ⇒ 所以宁宽勿紧。
- ⚠️ **每条成本不是常数**：注册表里那 **20 条前端守卫类**变异跑的是 vitest
  （启动成本比单跑一个 pytest 文件高一个量级）⇒ 每条均值从 0.15 分钟涨到
  **0.23 分钟** ⇒ **条数不变时每条成本也会变** ⇒ "每条秒"必须随**条目构成**重测。
- ⇒ 处置（本批已做，提交 `7333158`）：
  1. 上限按实测重算（200 → **350**）；
  2. 散文之外加一段**机器可读**的 `@budget` 块（`entries` / `baseline_seconds` /
     `per_entry_seconds` / `safety_factor`）；
  3. `backend/scripts/dev/ci_timeout_budget.py`：**条数按 AST 从变异注册表数出来**
     （注册表 = 唯一真相源，不是注释里的数）⇒ 加了条目却没改预算 ⇒ **秒红**；
  4. CI 里加一步校验，**放在跑变异之前** ⇒ 失败是秒级的，
     而不是烧完 40 分钟之后才发现。
- ⭐ **fail-closed**：预算块缺失 / 条数数不出来 ⇒ **红**，不是放行。
  ⇒ 返回 0 会让「预算对不上」变成「预算正好」。
- ⚠️ **上限不能无限往上抬**：344 分钟已经**逼近**平台单 job 的时长上限
  （平台上限**未联网复核** —— 离线作业时需人工到 CI 后台确认）⇒ 再抬不是出路
  ⇒ 该**分片**（前置：给变异脚本补 argparse，见 §31④；且每个分片都要能独立判定
  "基线真的跑起来了" —— 三态契约在分片下更容易被绕过）。
- ⚠️ **新的门禁形态也要过「能红」这一关**：这条守卫是 **CI step 形态**
  （不在 pytest 里 ⇒ **不在变异注册表的覆盖范围内**）⇒ 用**反例**自证
  （上限改小 / 条数改旧 / 预算块删掉，三种都必须红）⇒ 下一批升级成 pytest 形态
  并登记变异条目。
- ⭐ 通则：**凡是把「人肉维护的常数」当依据的检查 ⇒ 那个常数要么能被机器算出来，
  要么旁边就得有一条会红的守卫盯着它。**

**Apply when**:
- 给「已经有守卫、但没人证明它能红」的文件补变异条目时
- 写变异替换串、且目标落在 `.tsx` / `.jsx` 里时
- 看到覆盖度自检报「已覆盖」就想据此下结论时（先问它报的是哪个粒度）
- 改 CI 里任何 job 的 `timeout-minutes` 时
- 给变异注册表**加条目**时（⇒ 必须同时重算预算，否则 CI 会红）

### 33. ⭐⭐ 「门禁变强了」≠「门禁在跑」；触发条件里的分支名也是**配置**（2026-10-23 批次 7-Q）

**① 「门禁在跑」没有任何本地检查能证明**

- 场景（2026-10-23 实测）：`ci.yml` 的触发条件是
  `push/pull_request: branches: [main, develop]`，
  而本仓**实际存在的分支是 `dev` 与 `master`** ⇒ 那两个名字**都不存在**
  ⇒ 这份工作流**从来没被触发过** ⇒ 前 7 个批次加固的 CI 闸门
  （跳过闸门 / AST 数条数 / 超时预算守卫）**全部从未执行过**。
- ⚠️ 而**症状是「什么都没有」**：CI 不跑 ⇒ 没有红、没有绿、没有日志
  ⇒ 与「CI 跑了但门禁没抓住」**长得完全一样** —— 这就是它能藏 7 个批次的原因。
- ⭐ 通则：**「门禁变强了」与「门禁在跑」是两件独立的事** ——
  后者**没有任何一条本地检查能证明** ⇒ 能证明它的只有一件事：
  **看 CI 后台的运行记录**（有没有 run、什么时候、有没有红）。
  ⇒ ⇒ 门禁类改动之后，**要去 CI 后台确认它真的跑过**，别只看本地全绿就收工。

**② 触发条件里的分支名也是配置，它也会「写错但没人报错」**

- 与变异锚点写错是**同一族问题**：症状（一切正常）与真相（根本没跑）**无法区分**。
- ⇒ 改触发条件前先核远端到底有哪些分支：`git ls-remote --heads origin`
  （⚠️ `git branch -a` 只反映**最后一次 fetch** 的结果 —— 实测本机那次 fetch
  已是 18 天前 ⇒ 结论只能限定在「那个时点」）。
- ⇒ 真实存在的分支**必须写进去**；不存在的名字留着无害，但要注明它是"防远端后来加"。

**③ CI 成本有三类约束，别只算「单 job 跑不跑得完」**

| 约束 | 解法 |
|---|---|
| 单 job 时长上限 | 抬 `timeout-minutes` / **分片** |
| **月度构建配额** | **降跑频次**（`schedule` / `workflow_dispatch`）或买分钟 —— ⚠️ **分片不省总机时** |
| 单条成本（每条变异多少秒） | 降单条成本（换更便宜的验证方式） |

⇒ ⭐ **「分片」不是银弹** —— 它只解决第一类。
⇒ 重活整轮（本项目 ≈ 43 分钟本地、CI 更慢）**不该每次 push 都跑**；
⇒ 判据取「**合并前**（PR 到主分支）+ **手动**」。

**Apply when**:
- 改 `.github/workflows/` 里任何 `on:` / `if:` 时
- 加完 CI 闸门、看着本地全绿就以为「门禁生效了」时
- 估 CI 成本 / 决定某个 job 该跑多频繁时

### 34. ⭐ CLI 参数不许"静默忽略"；要能分片，就先把切片逻辑抽成**纯函数**（2026-10-23 批次 7-R）

**① 参数写错 ⇒ 必须是秒级失败，不是"白跑一轮"**

- 场景：变异脚本原先手写 `if "--check-anchors" in sys.argv` + 手扫 `--only=`
  ⇒ **任何拼错的参数都被忽略** ⇒ 然后**整轮开跑**（本机 ≈ 43 分钟）
  ⇒ 症状（"跑完了"）与真相（"跑的不是你以为的那一片"）**无法区分**。
- ⇒ **CLI 一律用 argparse**：未知参数 ⇒ 退出码 2 + 用法提示 ⇒ 秒级失败。
- ⭐ 通则：**「没有症状」不等于「没有代价」** —— 参数写错这件事的代价是 43 分钟，
  而它**从不报错** ⇒ 所以能一直躺着（§31④ 记过，两批之后才修）。

**② 断言「脚本文件被改成什么样」必须走子进程**

- ⭐ **进程内 `import` 拿到的是变异前的模块**（导入发生在变异**之前**）
  ⇒ 断言进程内的函数 = 断言旧代码 = **永远绿**。
- ⇒ 需要观察"文件当前长什么样"的断言 ⇒ 走**子进程**跑真脚本
  ⇒ 本项目为此给脚本加了 `--list-selection`（只列出会跑哪些条目，只读、不变异）。

**③ 要能分片，就先把切片逻辑抽成纯函数**

- 清单定义在 `main()` **函数体内部** ⇒ 模块级取不到 ⇒ 想单独测它就必须先抽出来。
- ⇒ `_parse_shard` / `_select_entries` 抽成**模块级纯函数**（无副作用、无 IO）
  ⇒ 守卫可直接 import 并断言性质，**不必跑整轮**（整轮 43 分钟，用来测一个切片函数太贵）。
- ⇒ 抽出来之后「分片不重不漏」才是**可断言的性质**，而不是"看起来对"。

**④ 分片的三个语义要求**

- 每片**基线跟着本片走** ⇒ 每片能独立判定"基线真的跑起来了"
  （三态契约在分片下更容易被绕过：第 2 批因缺依赖静默空跑，而整轮仍报"全红"）；
- 每片**必须带非空标签** ⇒ 否则结论自称"全部"（谎报）；
- 非法规格 **fail-closed** ⇒ 悄悄按全量跑会让那一片谎报自己覆盖了全部。

**⑤ 轮转 > 连续切片**

- 连续切片会把昂贵条目（前端 vitest 那批在注册表末尾）整块堆进同一片
  ⇒ 某片明显更慢 ⇒ 上限按最慢那片算 ⇒ 白留余量。
- ⇒ 7-R 实测（片 1/3，56 条）：基线 268.9 秒 + 变异 587.9 秒
  ⇒ 该片按系数 8 需要 **115 分钟**上限 ⇒ 远低于平台 360 分钟的天花板 ⇒ **分片确实能装下**。

**Apply when**:
- 给任何**长跑**脚本加参数时（先问一句「参数写错会怎样？」）
- 写"针对某个脚本自己的变异"时（⇒ 守卫必须走子进程）
- 把一个大集合切分成多份处理时

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：必须配置 `DEEPSEEK_API_KEY`
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474），neo4j/password
- 向量库: **Milvus**（`app/retrieval/chroma_store.py` 是端口适配器——文件名与 Chroma 风格 API 是为了调用方 `graph_rag`/`entity_linker`/`ingest` 零改动，后端换 Milvus 只动这一处；元数据序列化成 JSON 存动态字段，别按 Chroma 的列式 schema 理解）
- SQLite: `backend/data/conversations.db`（零配置）
- LLM: DeepSeek API（兼容 OpenAI SDK），模型 `deepseek-chat`
- Embedding/Rerank: **进程内本地推理**（`app/utils/embedding_client.py`）：bge-m3 嵌入 + bge-reranker-v2-m3 cross-encoder 重排，模型从 `settings.MODELS_DIR` 加载。⚠️ **加载只在启动期预加载发生**（请求路径不再加载模型，见 §25）—— 预热被 `VRSTAFF_DISABLE_MODEL_WARMUP=1` 关掉时，向量路不可用，除非显式设 `MODEL_LOAD_ON_REQUEST=true`⚠️ **Infinity 容器已废弃**，`docker-compose.yml` 里没有它；重排走 `sentence_transformers.CrossEncoder`（零新增依赖），没装 `FlagEmbedding` 也能跑
- ⚠️ **`RERANK_API_URL` 已无调用方**：曾经 `retrieval/reranker.py` 打 7997 端口的 Infinity 服务，但该服务早已从 compose 移除，而 `RERANK_API_URL` 这个 config 字段**根本不存在** → 每次重排抛 `AttributeError` → 被 `graph_rag` 降级吞掉 → 整层精排静默缺失（答案质量下降但界面无异常）。现在 `retrieval/reranker.py` 只是薄壳，转调本地 `embedding_client.rerank` 并做 `score` → `relevance_score` 键名归一
- 重排降级的判别特征：检索日志出现 `重排服务不可用, 保持 RRF 顺序`。**少了精排就是拿 RRF 原始顺序直接生成**，属静默质量降级，不是"正常路径"
- BM25 索引: 配置 `BM25_INDEX_PATH`（默认 `D:/vrstaff-data/sqlite/bm25_index.pkl`），进程内 rank_bm25 + jieba。⚠️ `seed_data.py` 必须写 `settings.BM25_INDEX_PATH`，曾硬编码写 `backend/data/` 导致**写 A 读 B**，读到的永远是空索引（seed 打印"已保存"但检索恒为 0）。⚠️ 2026-10-05 起**持久化格式为 JSON**（存 `{format:2, ids, texts}`，载入时确定性重建，不再反序列化 pickle 对象）—— 旧 pickle 索引不可读，需重跑 `./start.sh seed` 重建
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
| 向量数据库 | Milvus 3.x（`retrieval/chroma_store.py` 是端口适配器，见约定 #10.1）|
| 图数据库 | Neo4j 5.x (Docker) |
| 后端 | Python 3.11 + FastAPI |
| 前端 | React 18 + Ant Design 5 + Zustand + TypeScript + Vite |
| 持久化 | SQLite |
| 评估 | RAGAS + 自定义规则引擎 |
| 容器 | Docker Compose |

## 换领域时的 Checklist（⭐ 2026-09-29 更新）

管线机制不动。**语义配置集中到 `app/domain/profiles/<新域>.py` 一个文件**，
然后把 `config.DOMAIN_PROFILE` 指过去（启动期加载，校验不过进程起不来）。

1. `data/mock/*.json` 4 个文件 + `data/seed_data.py`（图谱种子数据）
2. **新建 `app/domain/profiles/<新域>.py`** —— 一次写全：
   6 类角色/意图、实体类型与图谱标签、转人工受理组与热线、5 条安全规则文案与关键词、
   `fusion_priority`、`steps`、诊断能力（无诊断则 `diagnostic=None`，gate 自动直通）
3. `config.DOMAIN_PROFILE` 指向新 profile
4. `specs/` + `design/` 文档同步
5. 重建 BM25 索引：`./start.sh seed`（改领域数据后必做）
6. 若要**新增 subagent 节点**（而非复用现有 4 个业务节点）：改
   `app/graph/supervisor.py::_AGENT_BY_NODE` + `loader.GRAPH_NODES` + `build_graph()`。
   **11 内核**节点拓扑是内核常量，profile 只能引用已注册节点 —— 这是 Q1-A 决策的已知边界
   ⚠️ 数字员工分支另外注册 6 个 `{id}_employee` 节点（it_support / hr_assistant /
   finance / sales / ops + **researcher，由 deepagents 驱动**）+ `employee_dispatch` +
   `handoff`，完整图共 **19 个节点**。它们不在 GRAPH_NODES 里(不属于 profile 语法的能力边界),
   而是由 `app/domain/employees.py` 独立注册; 流式白名单由 `chat._streaming_nodes()` 在运行时求并集。
7. **安全面必须一起换**（最容易被漏）：合规声明关键词在
   `app/domain/spec.py::REQUIRED_DISCLAIMER_KEYWORDS` 是**全局常量**、写死 IT 措辞；
   脱敏规则在 `app/utils/security.py` 的固定正则里，换不掉。
   推演结论与修法见 `design/domain-profile-hr-walkthrough.md`（§2.3 / §2.4）——
   **这两条不改，新域连启动都过不了**

⚠️ 前端无需改动：意图中文名与色系由后端 SSE `step.data.intent_label` 下发，
`ThinkingProcess.tsx` / `TraceRail.tsx` 的本地表只在后端未下发时兜底。

## ⭐ 后端端口是 18000，不是 8000

**曾经** `config.PORT` / `.env PORT` / `vite.config.ts` 代理 / `start.sh` 的
`BACKEND_PORT` 四处不一致（8000 vs 18000）。`start.sh:76` 注明 8000 在 Windows/WSL2 上被 socket
权限锁，所以改用高位端口。**现已全部统一为 18000**，并由
`tests/test_backend_port_alignment.py` 守住这个不变式。

⚠️ **改 vite 代理时必须同步那条守卫**（2026-10-10 实测踩过）：
代理已改成 `target: process.env.VITE_E2E_BACKEND || 'http://localhost:18000'`
（浏览器级 E2E 需要指向隔离后端，见 `docs/e2e-testing.md` §10），而守卫的正则
最初**只认裸字面量** `target: 'http://localhost:18000'` → 提取出 `None` →
断言红。**守卫失效比没有守卫更糟：它看起来还在跑，实际已不比对端口**。
所以：改任何被测试用正则/字符串匹配的配置，都要同步改那条守卫，并让错误
信息能区分「没匹配到目标行」与「值不一致」。

⚠️ **后果**：按 `config.PORT` 在 8000 起后端，**前端永远连不上**；而此时手工
`curl :8000` 一切正常 → 会得出"修好了"的错误结论。本项目真实踩过：连续几轮端到端
验证全部打在 8000 上的新进程，而用户实际使用的是 18000 上一个 **10 小时前启动的旧
进程**，修复完全没生效，用户看到的仍是旧报错。

**规矩**：
- 端到端验证必须走**浏览器真实路径** `localhost:3000/api/*`（经 vite 代理），
  不要直连后端端口——直连会绕过"前端到底连了谁"这个致命问题
- 改完先确认端口归谁：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime
- **判"是不是新进程"用 PID + StartTime，不要靠 SSE 事件顺序**（2026-10-10 修正）：
  `Get-NetTCPConnection -LocalPort 18000` 看 PID 与 StartTime 是**权威**判据。
  ⚠️ 曾在本文件写过"SSE 里 `role` 排在 `step` 之前 = 旧代码"，该线索**是反的**：
  2026-10-10 用真实进程实测（`backend/scripts/dev/probe_sse_order.py`）事件序列为
  `thinking_start → reasoning → role → step → …`，即**当前实现 role 先于 step**
  （`api/chat.py`：intent 节点先 yield role，step 在节点块尾统一 yield）。
  顺序类启发式会随代码演进失效，且"错了会把人带偏"——比没有线索更糟
- 重启后端：`python -m uvicorn app.main:app --host 0.0.0.0 --port 18000`

## 排查线索（本机实测踩过的坑）

- ⭐ **"我修好了"可能完全无效 —— 先确认用户连的是不是新进程**：见上文「后端端口是 18000」。本项目连续几轮端到端验证全部打在 8000 上，而用户连的是 18000 上一个 10 小时前的旧进程。**判别**：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime（权威）；不要用 SSE 事件顺序当判据，理由见上文 2026-10-10 修正
- **端口不一致时横幅会骗人**：`uvicorn --port X` 绕过 settings。启动横幅现印**实际绑定端口**，不一致会告警（`main.py` lifespan）
- **端到端验证必须走浏览器真实路径** `localhost:3000/api`，不要直连后端端口——直连会绕过"前端到底连了谁"这个致命问题
- **检索返回 0 条 / 答案没有依据**：先分层计时，别一上来怀疑 LLM。**seed 打印成功不代表检索能读到**（见约定 #14.1，本项目踩过 Milvus 缺索引 / BM25 写 A 读 B / 配置字段不存在三个坑）。修完务必跑一次真实 `hybrid_retrieve` 看 `merged` 是否非空
- 正常延迟基线：意图 ~1-2s，检索（模型已加载）~400ms，检索首次 ~25s（模型加载）。**单次 28 秒且五路全 0** = 依赖故障，不是慢
- **`entities` 返回 `linked=False` 但无报错**：可能是 Neo4j 不可达（每次重试 24~30s），日志里搜 `耗时异常` / `Neo4j`
- **`extensions` 表可能积累重复行**：`list_enabled()` 已按 name 去重（取最近修改过的那条），但数据层建议定期清理
- **重排降级**：日志搜 `重排服务不可用, 保持 RRF 顺序`。本机若报 `FlagEmbedding` 缺失属正常（会自动回退 CrossEncoder）；若报连接被拒说明仍在走废弃的 HTTP 路径

## ⭐ 协作纪律：共享 index 时，`git commit --only` 只隔离**路径**，不隔离 **hunk**（2026-10-23 实测）

- 场景：两个会话在**同一个仓库**、**同一个文件**上都有未提交改动。
  同伴教了一条纪律：「共享 index ⇒ 只 `git add` 自己的文件**不够**，要用
  `git commit --only -- <自己的文件>`」—— 这条我采纳了，也实测有效
  （提交里只有自己的文件，别人的在途改动原样留在工作区）。
- ⚠️ **但 `--only` 有个盲区**：`git commit --only -- <path>` 取的是该路径
  **工作区的当前内容** ⇒ **别人在同一个文件里的未提交改动会一起被卷进去**
  ⇒ 双方改**同一个文件**时，`--only` 隔离得**不够**。
- ✅ **正确做法：只暂存自己那一处 hunk**
  1. `git show HEAD:<path>` 取出**基线版本**到临时文件（**不要动工作区那份**）；
  2. 在**那份基线副本**上施加自己的编辑（脚本改 base_ 那份，不改工作区）；
  3. 生成只含自己那一处的补丁 —— ⚠️ 头部路径必须改成本文件的**仓库相对路径**，
     否则 `git apply` 找不到目标：`git diff --no-index base mine` 之后把
     `--- a/base` / `+++ b/mine` 改写成 `--- a/<path>` / `+++ b/<path>`；
     或用 python 的 `difflib.unified_diff(fromfile="a/<path>", tofile="b/<path>")` 直接生成；
  4. `git apply --cached --whitespace=nowarn <patch>` ⇒ **只把这一处 hunk 放进 index**；
  5. `git commit`（**不加** `--only`！加了又会把工作区整份取走）。
- ⭐ **自检（两个集合都要对，缺一不可）**：
  - 提交前 `git diff --stat -- <path>` ⇒ 自己的改动**还在工作区**
    （说明只进了 index，没被提交带走）；
  - `git show --stat HEAD` ⇒ 提交里**只有**自己那一处
    （别人的在途改动仍应是**未暂存**状态）。
- ⚠️ **判据**：**提交前先看 `git diff --stat -- <你的文件>` 里"别人的那部分"还在不在**；
  若在 ⇒ 不能用 `--only`，必须走上面的 hunk 级流程。
- ⭐ **通则**：**任何"隔离"手段若以路径为粒度，都无法区分"同一个文件里谁的哪几行"** ——
  粒度不够，隔离就是假的。`--only` 对**不同文件**成立，对**同一个文件**不成立。
### 35. ⭐ 虚拟办公室的「两层全屏」：沉浸层 + 系统全屏层（2026-10-23 批次 7-S）

- **两层不是二选一，是逐层**：`普通 → 沉浸 → 系统全屏`。
  - **沉浸层**（应用内）：body 加 `office-immersive` ⇒ 侧栏与顶栏 `display:none`，
    场景吃掉整屏（浏览器地址栏还在 ⇒ 截屏/演示/多任务都正常）。
  - **系统全屏层**：`element.requestFullscreen()`（连浏览器边框一起铺满）。
    ⚠️ iframe / 受限环境里**可能被拒** ⇒ 必须**说清楚原因**，不许静默失败；
    环境压根不支持 ⇒ **不显示**那个按钮（显示一个点了必然失败的按钮更差）。
  - ⭐ `Esc` **退一层**：系统全屏退出来落在**沉浸**层 —— 直接掉回普通层会让人
    以为"系统全屏把界面弄乱了"。
- ⚠️⚠️ **沉浸层不许用 `position: fixed` 浮层实现**：`App.tsx` 的 `Content` 带
  `.view-enter`，其入场动画写的是 `animation: view-enter ... both` ——
  **`both` 意味着动画结束后仍保留** `transform: translateY(0)`；非 none 的
  transform 会给 `position: fixed` 的后代**造出包含块** ⇒ 浮层只会相对内容区铺、
  铺不满视口。⇒ 改走"**把外壳藏起来**"（body 加类 → 外壳退场 → 内容区自己变大）。
- ⭐ **`Esc` 的归属**：员工抽屉开着时**让给抽屉**（antd Drawer 默认
  `keyboard: true`）—— 两边都响应 ⇒ 按一次 `Esc` 既关抽屉又退出沉浸，
  而用户只想关抽屉。
- ⭐ **沉浸态只隐标题**：公告板与**降级横幅**必须留在屏上 —— 横幅是
  "状态未知 ≠ 空闲"的语义载体，隐掉它等于把一次"判据不可信"说成"一切正常"。
- ⭐ **卸载必须摘 body 类**，否则从沉浸态切走视图后侧栏与顶栏**永久消失**，
  且无任何报错。
- ⭐ 沉浸与 `:fullscreen` **共用同一条布局规则** —— 两份必然漂移：
  改一处忘另一处，两边就不一样了，而且**没有任何报错**。
- 守卫：`frontend/tests/officeFullscreen.test.tsx`（19 条）—— 逐层退出 / ESC 归属 /
  卸载摘类 / 原生全屏失败兜底 / 语义载体不被删 / 布局规则只有一份；
  **11 条变异已逐条自证能红**（隔离副本上改产品行为 ⇒ 目标用例变红）。
- SPEC：`specs/office-scene-spec.md` §10。
### 36. ⭐⭐ CI 重活 job 必须**分片**；分片的基线**不能等比分摊**（2026-10-23 批次 7-T）

> ⚠️ **批次号**：同伴先用了「7-S」（虚拟办公室两层全屏）⇒ 本批按「先到先得」改叫 **7-T**。

**① 为什么"抬 timeout"不是出路**

- 平台单 job 的 `timeout-minutes` **上限是 360 分钟**（GitHub Actions 语义；
  同伴联网复核，提交 `f744029`）。Gitee Go 是 1440，但本仓用的是 **Gitee Actions**。
- 注册表 **188 条**（7-T 当时的条数；7-U 后 = **198** 条 ⇒ 见 §37
  ；7-V 后 = **214** 条 ⇒ 见 §38
  ；7-T 的 6 条 + 同伴 7-S 补登的 16 条「两层全屏」）
  ⇒ 整轮塞进一个 job 需要 **489 分钟** ⇒ **装不下**
  ⇒ job 被 kill ⇒ **一条失败断言都没有**，只有超时日志 ⇒ 看的人会误判成
  "某条变异没抓住"，而真相是"门禁根本没跑完"。
- ⇒ **分片是唯一的出路**（抬 timeout 只剩 10 分钟余量，加条目必撞顶）。

**② 「只验了 1/N 却绿灯」这个歧义怎么消掉**

- 单 job 手工传 `--shard` ⇒ job 会是绿的，而它只验证了 1/N ⇒ **半个门禁**
  ⇒ 绿灯有歧义。
- ⇒ 改用 **matrix**：`strategy.matrix.shard: ["0/3","1/3","2/3"]`
  ⇒ **所有分片都齐 ⇒ 才绿** ⇒ 歧义**天然消失**（matrix 自带的性质）。
- ⚠️ `fail-fast: false` ⇒ 一片红了其余片照样跑完 ⇒ 一次能看全所有红的片。
- ⭐ 覆盖完整性由**三条独立性质**共同保证（缺一条就会出现"绿灯但有盲区"）：
  1. `matrix.shard` 覆盖 `0..N-1` 且与 `@budget shards` 一致
     （预算守卫**交叉核对**，不一致就红）；
  2. `@budget entries` == 注册表 **AST 实数**；
  3. 分片是真清单的**严格划分**（`test_shards_partition_the_real_registry`）。

**③ ⭐⭐ 分片的基线**不能**按用例文件数等比分摊**（实测低估 43%）**

- 7-R 实测：片 1/3 的基线是 **268.9 秒**，而等比模型给的是
  `328.1 × 44/77 = 187.5` 秒 ⇒ **低估 43%** ⇒ 等比模型**乐观** ⇒ 只能当**兜底**。
- ⇒ 预算守卫新增 `@budget shard_seconds`（**每片的实测**秒数），
  需求取 **max(模型, 实测)**；实测基线的**条数**与片数不符 ⇒ **红**。
- ⇒ "每条秒"要**按被测文件**看 —— ⚠️ **不是**按「后端 / 前端」分类
  （那个标签已被 2026-10-24 的全量成本表**推翻**，见 ⑦）：
  多数后端守卫文件 ≈ 3~8 秒、**重**的后端文件（模型预加载门 / 权限语义）≈ 59~62 秒、
  前端 vitest 文件 ≈ 9~15 秒 ⇒ ⇒ **前端 vitest 并不是最贵的那一档**，
  「加前端条目 ⇒ 更贵」这个直觉**方向对但幅度错了 4 倍**。

**④ 分片不省总机时**

- 三片并行 ⇒ 墙钟 ≈ 最慢那一片，但**总机时** = 3 片之和 ⇒ 月度配额那笔账不变。
- ⇒ 「单 job 时长上限」与「月度配额」是**两个不同的约束**，解法也不同：
  前者靠分片，后者靠**降跑频次**或买分钟。

**⑤ 反例里不许写死会变的数**

- 预算守卫的反例曾把 `328.1 / 13.71 / 8` 写死 ⇒ 预算块一改，那些反例就
  **悄悄失效**（看着像"守卫坏了"，其实是反例过期了）⇒ 全部改成**现读现用**。

**⑥ ⭐ `@budget shard_seconds` 只能放**实测值**，放旧值 = 谎报**

- 注册表从 172 加到 188 条（同伴补登 16 条前端条目）⇒ 每片多 5~6 条前端条目
  ⇒ 原来那三个"实测"秒数**已经偏低** ⇒ 继续留在预算块里 = **拿旧测量冒充现状**。
- ⇒ **宁可不写**：守卫会明说"回落模型(未实测)"，而"还没测过"是合法状态；
  **拿一个偏低的旧数冒充实测**才是不合法的。
- ⇒ 过渡口径（提交 `76a818e`）：按 7-R 的分类校准重算 `per_entry_seconds`
  （36 条前端 × 60 + 152 条后端 × 7.3 = 3270 秒 ÷ 188 ≈ 17.4），上限 200。
- ⇒ **实测回填（188 条整轮后）**：`shard_seconds` = **920.3, 685.8, 950.4**；
  `per_entry_seconds` = **9.89**（Σ变异 1858.9 ÷ 188，整轮实测混合均值）；
  `timeout-minutes` = **130**（= ceil(max(模型 127, 实测 127) / 10) × 10）。
- ⭐ 回填后 **need 由实测决定** ⇒ 上限 130 的含义是「**CI 允许比本机慢 8 倍**」
  （8 × 最慢那片 15.8 分钟）⇒ 而不是被高估模型撑着（200 = 13.6 × 本机实测）。
- ⚠️ **因子 8 仍是猜测**（CI/本机比值从未实测）⇒ 130 意味着「CI 慢 8 倍就被 kill」
  ⇒ kill = **一条失败断言都没有** = 门禁**静默失效**
  ⇒ ⇒ **第一次真跑 CI 后必须用实测比值替换**（若实测 > 8 ⇒ 这个数要重算）。

**⑦ ⭐⭐ 变异条目成本要**分三类**，不能拿一个混合均值当常数**

- 2026-10-24 实测纠正：那 16 条「两层全屏」变异**单条只要 15.3 秒**，不是我按的 60 秒
  ⇒ **高估约 4 倍**。⚠️ 更重要：**7-R 那组「后端 ≈ 7.3 / 较重前端 vitest ≈ 60」的标签是错的** ——
  60 秒档被**安在了前端头上**，而实际的 60 秒档是**后端**的
  `tests/test_model_preload_gate_guard.py`（**61.8 秒**，它要加载模型，被 **8 条**引用
  ⇒ **占整轮变异阶段的 23.6%**）。真实分布：

  | 类 | 单条秒 | 依据 |
  |---|---|---|
  | 多数后端守卫文件 | ≈ 3~8 | 2026-10-24 实测（79 个文件） |
  | **后端「重」文件**（模型预加载门 / 权限语义） | **≈ 59~62** | 2026-10-24 实测 |
  | 前端 vitest 文件（officeFullscreen 15.3 / officeScene 12.8 / virtualOffice 12.0 / traceDegradation 9.2） | ≈ **9~15** | 2026-10-24 实测 |

- ⭐ **成本不是由「后端 / 前端」决定的，而是由「那个条目挂了哪个用例文件」决定的**
  ⇒ 后端/前端这类**分类标签会骗人** ⇒ 模型必须**按文件**算
  （探针 `backend/scripts/dev/probe_mutation_cost_model.py --measure` 已能做）。
- ⭐ **根因**：vitest 的**启动 + 转译是固定成本**，与守卫条数几乎无关
  ⇒ **单条成本由「被测文件有多重」决定，不是由「注册表里有几条」决定**
  ⇒ 多条条目打**同一个轻量文件** ⇒ 每条都很便宜。
- ⇒ **"加 N 条 ⇒ 加 N × 均价"这个算法只在同类条目上成立**；跨类就得按类分别算。
- ⇒ 注册表侧的前端分布是**机械数出来的**（`officeFullscreen` 17 / `virtualOffice` 13 /
  `officeScene` 9 / `traceDegradation` 2）⇒ 别靠印象。
- ⭐ **对上限的影响（2026-10-24 第二次纠正，同伴与我先前都说过错的版本）**：
  预算需求 = **max(模型, 实测)** ⇒ **谁大谁说了算** ⇒
  ⭐ **「实测占优」是「要证明的结论」，不是「可以假定的前提」** ——
  拿"实测占优"当前提去论证"高估无害"是**循环论证** ⇒ 先真算一遍 max 才知道谁主导。
  - 模型**高估** ⇒ max 取**模型** ⇒ 上限被**撑大**（不撞平台上限，但**浪费**）；
  - 模型**低估** ⇒ max 取**实测** ⇒ 上限由实测兜住 ⇒ 不会出事故。
  ⇒ 合成一句：「**高估 = 浪费，低估 = 被实测兜住**」。
  - ⚠️ "浪费"具体浪费在哪：`timeout-minutes` 是**上限（deadline）**不是**目标（target）**
    ⇒ 正常跑完时上限大小**不改变**消耗的机时（消耗 = 实际运行时长）
    ⇒ 真正会多烧的是**job 卡死**（被 kill 前一直占着）⇒ 上限越小，卡死时越省。
  ⇒ 实测（188 条整轮）：混合均值 ≈ **9 秒/条**，而预算块里写的是 **17.4**
  ⇒ 模型 need **178 分钟** ⇒ **盖过**实测的 **123 分钟** ⇒ 上限其实是被**高估的模型**撑着的
  ⇒ ⇒ 所以 `per_entry_seconds` 要**校准到实测混合均值**，而不是"故意留高"（那个理由在 max 口径下不成立）。
- 📌 彻底解：给变异脚本加**逐条计时 + 按用例文件聚合** ⇒ 预算从数据算出来（列入下一批）。

**Apply when**:
- 给 CI 的长跑 job 设 `timeout-minutes` 之前（先问「平台上限是多少」）
- 把一个大集合切分成多份并行处理时

### 37. ⭐⭐ 「这个守卫文件已覆盖」≠「每条用例断言的性质都被证明过」（2026-10-24 批次 7-U）

**① 问题：覆盖是**文件级**的**

- 变异注册表只记「这条变异挂在**哪个测试文件**上」⇒ 覆盖天然是**文件级**的。
- ⇒ 一个文件里 11 条用例，只要**1 条**有专属变异，文件级覆盖就显示「已覆盖」。
- ⇒ 实测（2026-10-24）：`traceDegradation.test.tsx` 的 11 条里**只有 2 条**有专属变异
  ⇒ 另 **9 条彻底没人证明** —— 而「这个文件已覆盖」把这件事**掩盖**了。
- ⚠️ 与 7-I「可计算 ≠ 看得见」**同款**：「红过」≠「被证明过」。

**② 判据要分三档，不能只有「有 / 无」**

| 口径 | 含义 |
|---|---|
| 宽口径 | **任意**变异让它红 |
| ⭐ **严口径** | 有一条**冲着它来**的变异（它断言的性质 = 那条变异破坏的性质） |
| 只被**级联**弄红 | 变的是别的东西，它只是**顺带**红了 ⇒ 它断言的性质**没人证明** |
| **无人证明** | 一个变异都碰不到它 |

- ⚠️ 「只被级联弄红」最危险：它**看起来**有覆盖（文件级检查说已覆盖），
  但它断言的性质**没人证明** ⇒ 比「无人证明」更容易骗人。

**③ 补齐的做法：一条对一个用例**

- 9 条各自**只**打红它对准的那一条 ⇒ 逐条**实测**核验过（不是「跑红过就算」）。
- ⭐「只打红那一条」是必须**实测**的性质：跑红只能证明「它会红」，
  证明「它是为**这条**用例准备的」要靠**同一文件里其余用例保持绿**。

**④ ⭐ 补完还不够：要让缺口不能再重演**

- **用例级覆盖矩阵**（清单 `backend/tests/data/frontend_case_coverage.json`）：
  测试文件 → { 用例名 : 专属变异名 }。
- 守卫 5 项判据（`tests/test_frontend_case_mutation_coverage_guard.py`）：
  ① 清单用例集合**双向**等于测试文件里 `it()` 的集合；
  ② 登记的变异**真实存在**；③ 那条变异**挂着**这个测试文件；
  ④ 一条变异不能被两条用例认领（一对一）⑤ 挂着就得被认领。
  ⚠️ **判据④自 2026-10-24（7-V）起改为「按文件分组」**：`owners[(文件, 变异)]`
  ⇒ **同文件内**一对一，**跨文件共享合法**（一条变异挂两个受管文件）⇒ 见 §38。
- ⚠️ **双向**是关键：只查「清单里的用例都还在」⇒ **新增**用例漏登记**不会被发现**。
- ⭐ 反例要打在**失效路径**上：「有人重命名了变异而清单没跟着改」是极常见的静默失效
  ⇒ 注册表里专门登记一条**改名**的变异 ⇒ 清单取不到它 ⇒ 守卫必须红。

**⑤ ⭐ 测量输出有两个坑（2026-10-24 实踩）**

- vitest 输出带 **ANSI 颜色码** ⇒ 不先剥掉，`startswith("FAIL")` **永远不成立**
  ⇒ 症状是「11 条全都没解析出用例名」，而它们其实**全红了**。
- 渲染类用例的失败带很长的 React 报错栈 ⇒ 只看**尾部 1200 字符**窗口时，
  FAIL 行会被顶出窗口 ⇒ 症状**一模一样**。
- ⇒ 要拿「哪条用例红了」就得抓**完整**输出（命令 / cwd / 环境与跑器**一致**）。

**Apply when**:
- 给一个测试文件**加新用例**时（第一件事：登记它由哪条变异证明）
- 看到「某文件已覆盖」就想下结论时（先问：里面**每一条**用例都被证明过吗）
- 写「某条守卫能红」的结论时（**跑红 ≠ 为这条用例准备的**）

### 38. ⭐⭐ 「一条变异挂两个测试文件」是合法的；判据必须**按文件分组**（2026-10-24 批次 7-V）

**① 为什么 7-U 的「全局一对一」判据必须改**

- 7-U 的判据④是「**一条**变异不能被**两条**用例认领」（全局）。
- 7-V 实测发现：`officeScene.test.tsx` 与 `virtualOffice.test.tsx` 里有 **5 个行为**
  （概览失败 / 点击工位 / 键盘可达 / 工位顺序 / 降级横幅）**两份文件都在断言**。
- ⇒ 一条变异挂两个文件（`_run_tests` 是 **OR** 语义）在**每个文件里各自证明了一件事**
  ⇒ 这是**诚实**的，不是"一条变异冒充两件事"。
- ⇒ 而规则⑤（"挂在受管文件上的变异必须被该文件的某条用例认领"）
  要求跨文件的变异在**两个文件里都被认领**
  ⇒ ⇒ **全局一对一与规则⑤直接互斥** ⇒ 矩阵必然整片红。
- ⇒ 判据④必须改成 **按文件分组**：`owners[(文件, 变异)]` ⇒ **同文件内**一对一。

**② 「跨文件共享是合法的」也要钉住**

- 注册表第 **214** 条专门打这一条：把判据改回「跨文件也算冲突」
  ⇒ 实测守卫 **3 failed** ⇒ 判据**能变红** ✅
- ⚠️ 只改**判据那一行** ⇒ 文件仍能编译 ⇒ 是「守卫红了」而不是「文件坏了」
  （后者会被变异脚本判成 `broken` ⇒ 那条变异**不算数**）。

**③ ⭐ 挑锚点的三条纪律（本批踩到并解决）**

1. **锚点要能区分同一文件里的两处相似代码**
   （`employee.title || '未声明岗位'` 在 `OfficeDesk.tsx` 里出现两次 ⇒ 必须限定到名牌那一处）。
2. **改动必须只伤那一条用例在意的东西**
   （要证明"空闲不该挂徽标" ⇒ 就改 `BADGE_SUFFIX` 的 idle 那一档，
   不要写成"把 idle 画成 running" ⇒ 后者会**级联**到别的用例）。
3. **排序要稳定**（按活跃度重排要用 `0/1` 权重而不是 `-1/1` ⇒ 后者会把同态那组也打乱
   ⇒ 级联到「工位顺序」那条用例）。

**④ ⭐ 审阅自己的结论时，先把结论「实测」一遍**

- 7-V 把 §28.6 里那句「**只被级联弄红**的 20 条（officeScene 19 + virtualOffice 1）」
  **实测**了一遍 ⇒ 发现是「**18 条无人证明** + 2 条级联」——
  ⚠️ **总数对得上，归属全变了** ⇒ 而这两种的**紧迫度与修法不同**。
- ⇒ 数字**看起来**合理 ≠ 数字**对** ⇒ 报告里的每个覆盖数字都要能被**重跑**出来。

**Apply when**:
- 给一个行为**新增第二条**断言它的守卫文件时（一条变异挂两个文件 + 判据按文件分组）
- 写「覆盖矩阵」「多少条没人证明」这类结论时（先实测，再写）
- 改守卫的判据时（新的判据也要有一条**能变红**的反例）


### 39. ⭐⭐ 成本优化前先量**分布**：最贵的少数条目吃掉一半机时；「哪类贵」常被直觉带偏（2026-10-24 批次 7-W）

**① 先量分布，再谈优化**

- 实测（216 条注册表的整轮，逐条实测）：
  - **最贵 10%** 的条目（21 条）占变异阶段 **36.9%**
  - **最贵 20%**（43 条）占 **51.4%**
  - **最贵 50%**（108 条）占 **77.6%**
- ⭐ **单点元凶**：`tests/test_model_preload_gate_guard.py`
  —— **8** 条变异 = **455.6 秒**（每条 **56.94** 秒）= 整轮的 **21.0%**。
- ⇒ **按「条目数 × 均价」估成本，系统性地错**：
  均价把「贵的那几条」摊薄掉了 ⇒ 而优化空间恰恰全在那几条里。
- ⇒ **纪律**：任何成本优化，**第一步是逐条计时**（不是按类别估）。
  ⇒ 做法见 `verify_e2e_catches_regressions.py --timings-out`（落一份 JSON 成本制品）。

**② 类别标签不可信，要按**被测对象**量**

- ⚠️ 动手之前的直觉：「前端 vitest 最贵 ⇒ 优化前端」。
  ⇒ **实测**：前端 64 条 = 677.4 秒（**31.2%**）｜后端 152 条 = 1495.3 秒（**68.8%**）。
- ⇒ 与 7-T 那条纪律同源：**「后端/前端」这种标签会骗人**，
  成本必须**按被测文件**算。

**③ 「只跑目标用例」的收益，取决于**固定成本**占比 —— 不同技术栈差 3 倍**

| 用例文件 | 整文件跑 | 只跑 1 条 | 省 |
|---|---|---|---|
| `test_model_preload_gate_guard.py`（pytest） | 68.27s | **3.31s** | **95.2%** |
| `test_permissions_semantics.py`（pytest） | 62.59s | **2.77s** | **95.6%** |
| `officeScene.test.tsx`（vitest） | 14.23s | 9.72s | **31.7%** |

- ⇒ **后端重型守卫省 ~95%**（每条用例本身就很重，固定成本可忽略）；
  ⇒ **前端 vitest 只省 ~32%**（**启动 + 转译**是固定成本，占大头）。
- ⇒ 同一个优化，在两个技术栈上收益差 **3 倍** ⇒ **不能跨栈类推**。

**④ ⭐ 降本要连「验证强度」一起报 —— 那是**交易**，不是纯优化**

- 「只跑目标用例」会让 CI 轮**不再验证「同一文件里其余用例保持绿」**
  ⇒ 7-V 立的**严口径**降级成宽口径。
- ⇒ 而且**必须 fail-closed**：用例名对不上（被改名）⇒ 过滤匹配到 **0** 条
  ⇒ 「没跑到测试」与「跑完了没红」在**返回码上长得一样**
  ⇒ 必须**点名跳过**，绝不能静默当绿（否则 = **门禁静默失效**）。
- ⇒ **纪律**：只报收益不报代价的优化提案是**不完整的提案**
  ⇒ 要把「验证强度 ↔ 机时」这笔交易摆出来，**让用户拍板**。

**⑤ 「人肉常数」叫自己「实测」，等于没有实测**

- `ci.yml` 的 `@budget per_entry_seconds` 是手填的常数，
  「实测」二字只活在旁边的散文里 ⇒ 散文会被下一个人改口径、悄悄换掉数字，
  **没有任何东西会红**。
- ⇒ **纪律**：机器读的数字必须**由机器产出**（本次：逐条计时 → JSON 制品 → 预算回填）。
  ⇒ 且**注册表一变，旧实测立刻退化成「偏低的下界」** ⇒ 过渡态宁可**移除该字段**。

**Apply when**:
- 要做「让 CI 跑得更快」这类优化时（先量分布）
- 拿「平均每条多少秒」去推算成本时（均价会系统性低估贵的那些）
- 用「只跑一部分」的思路做优化时（先问固定成本占比，再问验证强度）
- 把某个数字写进配置当「实测」时（谁产出的？能不能被重跑出来？）

### 40. ⭐⭐ 映射表**不该人写，该测出来** —— 而「测出来」的第一步是**看清输出长什么样**（2026-10-24 批次 7-X）

**① 人写的映射表会静默过期**

- 「只跑目标用例」需要一张 `mutation → 用例` 的映射表。
- 人写的那张：用例被改名 ⇒ 映射指空 ⇒ 过滤匹配到 **0** 条
  ⇒ 「没跑到测试」与「跑完了没红」在返回码上**长得一样** ⇒ **门禁静默失效**。
- ⇒ **纪律**：映射表必须**从完整输出里抽**（实测），不许人写。
  实现见 `verify_e2e_catches_regressions.py::_failed_test_names`。

**② ⭐⭐ 「抽」之前必须先**看清它长什么样** —— 猜出来的夹具会让守卫在真实输出上失明**

⚠️ 本批实测（真跑一遍抓回来的原始行）与手写夹具的差距：

| 跑者 | 手写夹具（想当然） | **实测** | 不改会怎样 |
|---|---|---|---|
| vitest | `FAIL  tests/x.test.tsx > suite > case` | `\x1b[31m\x1b[1m\x1b[7m FAIL \x1b[27m…`（**带 ANSI 颜色码**） | 行首是 ESC 不是 `FAIL` ⇒ 正则**永远**匹配不上 ⇒ 抽取器静默失明 |
| pytest | `FAILED tests/x.py::test_a - …` | `FAILED tests\x.py::test_a - …`（**Windows 反斜杠**） | 映射表里的用例名与命令行 nodeid **长得不一样** ⇒ 过滤匹配 0 条 |
| vitest | （没想到） | 输出里还有一堆**含 "fail" 字样但不是失败用例**的行 | 映射表里多出一堆**根本不存在的用例名** |
| pytest 参数化 | （没想到） | 非 ASCII 参数被转义成 `[\u62a5\u9500…]` | 归一化路径时把**转义里的反斜杠**也换成 `/` ⇒ nodeid **损坏** ⇒ 过滤匹配 0 条 |

- ⇒ **纪律**：守卫的夹具必须是**真跑一遍抓回来的原始行**
  （带 ANSI、带反斜杠、带噪声、带转义），**不是**手写的理想形态。
- ⇒ 否则症状（一切正常）与真相（抽取器失明）**完全一样** ——
  正则写对了、守卫全绿、真实输出一行都抽不到。
- ⇒ **纪律**：**归一化只能动该动的那一段** ——
  路径归一化**只准改 `::` 之前**的路径部分；参数部分**原样保留**
  （否则改的不是路径，是**数据**）。
- ⇒ 抽取器必须**只认行首的标记词** + **空输出返回空列表**（不许编用例名）。

**③ 「red 却没点名用例」不禁止，但必须**暴露****

- fail-closed 的形态**不是**「禁止出现」，而是「**出现时必须被看见**」
  ⇒ 制品的 `totals.red_entries_with_cases` 就是那个「看得见」的地方。
- ⇒ 覆盖度数字必须**真的**看 `cases` 有没有；否则它恒等于 red 条目数
  ⇒ 数字好看，而抽取器失明**没人知道**（比「看不到」更危险）。

**④ 「怎么抽」与「什么时候该抽」是两条独立性质**

- 绿 / 坏 / 没跑成**都不该**点名用例 —— 点名了等于替它们背书
  （「这条守卫打红了 X 用例」会被读成真话，而它压根没红）。
- ⇒ 接线抽成纯函数 `_cases_for_verdict(verdict, full_out)` ⇒ 守卫**直接断言**，
  不必跑整轮变异。

**⑤ ⭐⭐ 「打偏的变异」的样子：守卫全绿、变异**也**全绿 —— 而其实什么都没证明**

- 7-X 实测：6 条新专属变异里，**1 条仍绿** ⇒ 它**打偏了**。
- 真因：它改的是**循环里**的记录字典，而守卫只测了制品构建器
  （拿**合成**记录喂它）⇒ 守卫**一条断言都没碰到** ⇒ 变异等于什么都没改。
- ⇒ 症状（「守卫坏了」）与真相（「变异打偏了」）**长得一样**。
- ⇒ **修法**：把被守护的构造**本身**也抽成纯函数
  （本批：`_entry_record`）⇒ 守卫能直接断言它 ⇒ 变异才有东西可打。
- ⇒ **纪律**：写专属变异时先问「**这条变异改的东西，有守卫在断言吗**」。

**⑥ 同一件事只能有一个出处**

- 本批我新造了一个 `_ANSI_RE`，而文件里**早就有**一个 ⇒ **后定义覆盖先定义**
  ⇒ 行为取决于它们在文件里的**先后顺序** ⇒ 纯隐患。
- ⇒ **纪律**：先搜一遍有没有现成的出口（这里复用 `_strip_ansi`），别另造。

**Apply when**:
- 要写任何「从测试输出里抽信息」的解析器时（**先真跑一遍看原始字节**）
- 给解析器写守卫时（夹具用**实测原文**，不要手写理想形态）
- 设计 fail-closed 的形态时（「出现时必须被看见」通常比「禁止出现」更可用）
- 写**专属变异**时（先问「我改的东西，有守卫在断言吗」）
- 在文件里新增常量/工具函数时（先搜有没有现成的，避免**后定义覆盖**）

### 41. ⭐⭐ 「从输出里反解出标识符」不可靠 —— 要**结构化**来源（2026-10-24 批次 7-Y）

- 7-Y 实测：pytest 的 `FAILED <nodeid>` 行**反解不出** nodeid ——
  ① nodeid 里**有空格**（参数化 id）⇒ 按 `\S+` 切 ⇒ **截断**；
  ② nodeid 里**可能含 `" - "`** ⇒ 按 `" - "` 切 ⇒ **有歧义**；
  ③ 消息后缀**时有时无**（pytest 9.1.1 宽度不够时**整段丢弃**）
  ⇒ 不能靠「切掉后缀」还原。
- ⇒ 唯一可靠来源 = **report 对象**（`report.nodeid`）
  ⇒ 用一个**只读**的 pytest 插件（`-p` 挂上）拿它。
- ⭐⭐ 推论：**「手写的『实测原文』夹具」会把缺陷钉成规范** ——
  7-X 那个夹具把「参数被截断」+「多一个 ` - AssertionError` 后缀」当成了**期望**
  ⇒ 守卫在真实输出上其实一直是**失明**的。
  ⇒ 夹具必须**真跑**抓回来（用临时插件逼失败，仓库文件**一行不动**）。
- ⭐ **选择器形态：两种跑器不一样** ——
  pytest = **整条 nodeid**；vitest = 文件 + `-t`（**空格连接**的 suite+case，
  **转义 + `^...$` 锚定**，因为 `-t` 是**正则 + 子串匹配**）
  ⇒ **别拿同一条正则**。
- ⭐ **插件挂不上必须 fail-closed**：`-p` 的模块名写错 ⇒ pytest **启动失败**
  ⇒ 那一轮判「未真正执行测试」⇒ 上游**点名跳过**
  ⇒ 不会静默降级成「抽不到用例名」。

**Apply when**:
- 要从**任何跑者的输出**里反解标识符（nodeid / 用例名 / span id）时
  ⇒ 先问「它在原文里**可能有歧义**吗」⇒ 有 ⇒ 改用**结构化来源**
- 写「实测夹具」时（**真跑**一次，别手写理想形态）
- 给不同跑器写**同一件事**的过滤器时（形态不一样，别共用规则）

### 42. ⭐⭐ 「省 X%」的上界必须用**真实实现形态**实测 —— 固定成本会被**乘以**条数（2026-10-24 批次 7-Z）

**Type**: feedback-lesson（跨项目通用：任何"少跑一点能省多少"的估算）

- 场景：「只跑目标用例」能省多少机时？先前用「**整文件跑** vs **同进程内只跑一条**」
  的秒数比值推算 ⇒ **省 ~69%**（明确标成**上界**）。
- ⚠️⚠️ 那个比值是**跑者已经起来**之后测的 ⇒ **真实实现里每条目标用例各起一次进程**
  ⇒ **固定成本被乘以了「目标用例数」**：
  - 「每条用例一个进程」⇒ 实测**反而慢 57.6%**（vitest 启动 ~10s × 5 条 = 59s vs 整文件 10.6s）；
  - 「一次进程跑该文件的所有目标用例」⇒ 实测**只省 16.0%**。

⭐ **三条可复用的判断**

1. ⭐ **固定成本 × 条数 = 新的主导成本** ⇒ 优化「跑多少条」之前，
   先问「**要起几个进程**」⇒ 两者是**乘法关系**，不是加法。
2. ⭐ **「同进程内少跑几条」的秒数比值，不能外推到「少起几个进程」的实现** ⇒
   凡是**上界**，要么标明它是上界且**实现形态前提**写在旁边，要么**按真实形态实测**。
3. ⭐ **实测比估算便宜**：一轮 24 条分层抽样（几分钟）就把「省 69%」变成「省 16%」，
   而这个差别**直接决定一笔交易要不要做** ⇒ 拍板前该花的钱在这里。

⭐ 配套：**分层抽样**（按成本排序后等距取）比"挑几条典型"更可靠 ——
它**覆盖整条分布**，推算出来的比率才能外推到全量。

**Apply when**:

- 估算任何「少跑一点能省多少」的收益时（先问**进程数**，再问**条数**）
- 引用别人给的「省 X%」时（先看它是**同进程内**测的，还是**真实实现**测的）
- 拿一个**上界**去支撑一个**要不要做**的决策时

### 43. ⭐⭐ 测试期的「贵」常常来自**读了真实资源** —— 而且它让成本**依赖机器**（2026-10-24 批次 7-AA）

**Type**: feedback-lesson（跨项目通用：任何"跑一遍要多久"的优化）

- 场景：变异验证一轮 **2029.7 秒 / 228 条**（每条 8.90 秒）。想省 ⇒ 先量分布：
  **前 5 个被测文件吃掉 56.4% 机时**，最贵的
  `tests/test_model_preload_gate_guard.py` 一家占 **19.6%**
  （8 条 / 398.3 秒 / 每条 **49.8** 秒）。
- ⚠️ **「它凭什么贵」的答案不在测试里，在产品里**：
  那 4 条用例调 `warmup_models()` ⇒ 它内部有一句 `rerank("预热查询", ...)`
  ⇒ 会走 `request_reranker()` → `_get_reranker()` → `_load_reranker()`
  ⇒ **真去读 ~1.2GB 权重**（实测：首次 27s，之后走 OS 页缓存 11s / 7.5s / 7.2s）
  ⇒ 而该文件**一条断言都不依赖那些权重**。
- ⭐⭐ **更阴的连带效应：成本依赖「本机有没有装权重」**
  ⇒ 装了权重的开发机整文件 **65.5s**，CI（不下模型）**~12s** ⇒ **差 5 倍**
  ⇒ 预算按哪台机器的数算都对不上另一台 ⇒ **成本模型本身不可信**。

⭐ **四条可复用的判断**

1. ⭐ **成本分布是长尾 ⇒ 别按「条目数 × 均价」估**：
   前 5 个文件 = 56.4%、前 10 个 = 74.8% ⇒ **盯重文件**，不是盯平均。
   （实测口径：按**被测文件**摊机时，**不按「后端/前端」分类** —— 分类标签会骗人。）
2. ⭐ **「为什么贵」常常不在被测代码里，而在它调用的产品路径里**：
   ⇒ 逐条耗时（`pytest --durations`）把「**哪一条**贵」指出来
   ⇒ 顺着那条用例**调用的产品函数**往下找，往往能找到一个
   「**测试期根本不该发生**」的资源访问（真模型 / 真网络 / 真 DB / 真文件系统）。
3. ⭐ **替身要替「**读资源**」那一步，不是「走流程」那一步**：
   ⇒ 本次替身只把 `_load_reranker` 换成假对象，
     **加载路径（闸门 → 单例 → 加载器）一节不少** ⇒ **零验证强度损失**。
   ⇒ 判据：把替身换上之后，**被守护的性质一条都还验得到吗？**
4. ⭐ **「只钉替身存在」不够** —— 有人可以**绕过**它去真加载：
   ⇒ 静态断言「替身存在」（防被删）+ 行为断言「替身**确实被调用过**」
     （防被绕过）⇒ **两条合起来**才排除「真读了资源」。
   这就是**守恒律**：断言必须同时依赖「变异改的那一处」与「守卫判的那一处」。

⭐ 配套：**成本模型必须与机器无关**，否则预算永远对不上 ——
"同一份代码在开发机与 CI 上差 5 倍" 本身就是一条**该修的缺陷**，不是"环境差异"。

⭐⭐ **配套之二：跨轮次的「整轮总数」不可直接比较 —— 要比「同一个被测文件」**

本批实测撞上的：**没被本批触及的 220 条**，整体慢了 **+28.4%**
（同一个文件、同一条变异的样本：`test_permissions_semantics.py` 46.6s → 62.2s，+33%）
⇒ 而本批把加载闸门守卫从 ~50s/条打到 **~14s/条**（同条目实测 −67%）
⇒ **两件事互相抵消**，整轮每条均值反而从 8.90 涨到 **10.11**
⇒ ⭐ **只报整轮总数，会得出「没修成」的错误结论**
⇒ 必须报**同文件的 Δ**（机器无关的那个），并把「机器当天更慢」单列出来
⇒ ⇒ 更进一步：拿**没被触及的条目**当**机器速度标尺**，把两轮折算到同一台机器上再比。

**Apply when**:

- 优化任何「跑一遍要多久」的事时（先量分布 → 盯最贵的那几个 → 问「它凭什么贵」）
- 测试里出现「真读大资源 / 真连外部服务」时（**成本**与**机器相关性**两个问题一起修）
- 设计替身时（替「读资源」不替「走流程」⇒ 零损失；再配一条守恒律防绕过）
- 拿"这一轮比上一轮快/慢了"下结论时（先确认**同一个文件**的 Δ，再看整轮总数）

### 44. ⭐⭐ 测试期「不该发生」的**最高级形态**是「真起子进程 / 真连活容器 / 真打付费 API」—— 而**整齐的秒数**是它的签名（2026-10-24 批次 7-AB）

**Type**: feedback-lesson（跨项目通用：任何"跑一遍要多久"的优化 / 任何"测试为什么慢"的排查）

- 场景：变异验证里最贵的条目（16 条用例 / 61.65s）。第一个假设是继承下来的老形状
  ——「conftest 每个用例清 `app.*` ⇒ 重导入要付 16 次固定成本」。
  ⇒ **直接测，假设被证伪**：清 `app.*` 后重导入**每轮 0.11s**（16 条共 <2s），与 62s 差两个数量级。
- ⇒ 换尺子：`pytest --durations` 逐条量 ⇒ **4 条用例吃掉 58.9s / 61.65s**，
  而其余 10 条**各 ≤ 0.2s**。

⭐⭐ **四个可复用的判断**

1. ⭐⭐ **「整齐的秒数」是签名，不是巧合**：
   每条都 **≈10 秒**（12.25 / 10.56 / 10.10 / 9.75 / 9.70）—— 本地计算慢会**参差**，
   而**超时是固定的** ⇒ 看到这个节奏就直接怀疑「外部调用超时」，
   别再往「重导入 / 缓存 / 算法」上想。
   ⇒ 定位手法：把那个外部接缝**短路掉**再跑一遍 ⇒ Δ 就是它的账（实测 −11.0s / 条，一锤定音）。
2. ⭐⭐ **同一个假对象在不同被测对象上，语义可能是反的**：
   假检索返回 `is_high_risk=True`，注释写着「短路：不调 LLM」——
   那对 3 个 agent 成立，对第 4 个**恰好相反**（它的 `True` 分支 = 「进诊断模式」）
   ⇒ 一句注释只能覆盖**一种**实现 ⇒ **假对象的语义必须逐个被测对象验**，
     否则测试会悄悄跑出注释没写的路径（这里跑出了整条诊断链：真检索 + 真 LLM）。
3. ⭐ **探针要「先记账再抛异常」**：
   产品里的降级路径大量 `except Exception: return None` ⇒ 探针抛的异常会被**安静吃掉**
   ⇒ 只看「有没有抛」会**漏判**；**先记账** ⇒ 吞掉也不掉。
   ⭐ 配套：**只钉「探针存在」不够** —— 还要有一条自检断言「探针**真的记到账了**」。
4. ⭐ **让被测对象「停在接缝处」**：当断言只关心「参数有没有被转发」时，
   让它**在那一处止步**（假对象抓到参数就抛哨兵）比「让它跑完整条链再断言」
   **更准**（不再依赖与被测性质无关的返回值选择）、**更省**（零外部访问）、**更稳**（分支不随实现变）。

⭐⭐ **两个「放大器」，要单独查**

- ⭐ **测试环境会破坏产品的缓存**：产品侧本来有缓存（`list_mcp_tools_cached`），
  但 conftest 每个用例清 `app.*` ⇒ **缓存被清掉 N 次** ⇒ 一次成本被放大 N 倍
  ⇒ 「产品明明有缓存，怎么还是这么慢」的答案在**测试环境**里。
- ⭐ **测试连的是「活的服务」**：本机跑着 Milvus / Neo4j 容器时，单测会**真的去连**；
  CI 上没有这些容器 ⇒ **同一份代码在两台机器上的成本根本不是一回事**
  ⇒ 7-AA 的「成本模型必须与机器无关」在这里再次成立，而且**更极端**：
    本地测出的数在 CI 上**完全不存在**。

**Apply when**:

- 排查「某个测试文件/某条用例为什么这么慢」时（先逐条量 ⇒ 看**是否整齐** ⇒ 是不是超时）
- 设计「假对象 / 替身」时（**逐个被测对象验语义**；让对象在**被断言的那一处**止步）
- 写「禁止真连外部依赖」类的守卫时（**记账优先于抛异常**；再加一条**探针自检**）
- 看到「产品有缓存却还是很慢」时（查**测试环境是否把缓存清了**）

### 45. ⭐⭐ 「闸门」类改动要过三关：**打在活着的对象上**、**经济上算得过**、**判据是行为不是身份**（2026-10-24 批次 7-AD）

**Type**: feedback-lesson（跨项目通用：任何"给测试/运行时加闸门、探针、替身"的改动）

- 场景：要给测试环境加一道闸门（禁止测试期真起子进程 / 真连外部依赖）。
  第一版做成 conftest 级 autouse（全局把清单置空）—— 实测**无效**：
  探针打印出 `[GATE] 补丁装上了` → `[RESET] 清 sys.modules` → `[PROBE] 又变回真函数`。
  ⇒ 修好之后又发现第二版（全局闸门）**经济上不成立**，第三版实现里**自己踩了两个坑**。

⭐⭐ **五个可复用的判断**

1. ⭐⭐ **补丁打在「会被丢弃的模块实例」上 = 补丁不存在**：
   只要测试环境会清 `sys.modules`（清 `app.*` 是为了隔离），补丁就只活到**下一次 import**。
   ⇒ 判据不是「我 patch 过了」，而是「**调用方此刻拿到的那个对象**上有没有补丁」。
   ⇒ 配套：**闸门要住在活得久的地方** —— 第三方包（不在清理范围）比自家模块更稳。
2. ⭐⭐ **同文件 autouse fixture 的建立顺序 ≠ 定义序**：
   实测 `_reset_app_modules`（第 236 行）跑在**后面定义**的闸门（第 428 行）**之前**。
   ⇒ 任何跨 fixture 的时序假设都必须写成**显式依赖**（`def f(..., _reset_app_modules)`），
     不能靠「定义在后面就一定晚于它」—— 那是**偶然**，重构一次就翻。
3. ⭐⭐ **全局「预防」要先算经济账**：
   全局闸门若每用例都要一次重导入（实测 ≈30ms × 2700 ≈ 80s），
   而它省下的只有 ≈84s ⇒ **净收益 ≈ 0**，还把成本模型绑在最坏情况上。
   ⇒ 便宜的**全局检测**（第三方包探针，≈0 成本）+ 局部的**预防**（既有惯例）才是合算的组合。
4. ⭐⭐ **探针与别的探针会互相踩 ⇒ 判据要选「行为」，不是「身份」**：
   两个探针包同一个第三方属性时**谁后装谁占位** ⇒ 「那个名字是不是我的函数」会误报失败，
   而实际上我的探针**仍在链上、记账照旧**。
   ⇒ 判据改成「**把真身换成假实现后调接缝，看计数有没有涨**」⇒ 两种装法都成立。
   ⭐⭐ 配套（**自调用环**）：为了让探针可替换而**回填「真身槽」**是陷阱 ——
   若另一个探针是「包着我们」装的，它记下的「原函数」就是我们
   ⇒ 我们 → 它 → 我们 ⇒ `RecursionError`（实测一次实跑 10798 次假账）。
   ⇒ 真身槽**只在安装时捕获一次，之后永不回填**（A → B → A 这类环，缓存/单例/装饰器都适用）。
5. ⭐ **「工具说『未真正执行』」≠「变红」**：变异把配置文件写成非法格式时，pytest 根本没启动
   ⇒ 被判成"跳过"而不是"变红" ⇒ 看着像验过了，其实什么都没验（**假阴性**）。
   ⇒ 守则：变异替换串里要含双引号 ⇒ 用**单引号包裹的 raw 字符串** `r'\1"xxx",'`
   （raw 串里的 `\"` 会留下一个反斜杠 ⇒ 把 TOML/JSON 写成非法 ⇒ 静默失效）。

⭐⭐ **两个「登记表类产物」的坑（同一批踩到，一起记）**

6. ⭐⭐ **「锚点检查通过」≠「清单能被别的消费者求值」**：
   同一份变异清单被**两个**求值器消费 —— ① 变异脚本自己（命名空间全开放）
   ② 预算/覆盖工具（`eval(片段, {"BACKEND_ROOT":…, "Path":…})`，**只有两个名字**）。
   ⇒ 我给「仓库根路径」新造了个 `REPO_ROOT` 常量 ⇒ ② 那边直接 **NameError**
   ⇒ 症状: 两个守卫整片红，而 `--check-anchors` **照样全绿**（它走 ①）。
   ⇒ 纪律：清单里只许用**最窄那个命名空间**提供的名字；
     想要新名字 ⇒ 先把求值方的命名空间一起改，并**给它一条守卫**。
7. ⭐⭐ **登记表一变，所有「派生数字」同时过期**（条数 / 预算上限 / 覆盖矩阵）：
   ⇒ 验证轮的**基线**会先红（基线里跑的就是那些守卫）⇒ 整轮直接判「验证无意义」。
   ⇒ 处置：加一步**「过渡态」提交**（把条数对齐、**移除已过期的实测值**，
     让模型接管 ⇒ 偏保守方向安全），等新一轮实测出来再回填。
   ⭐ 配套：**「基线就红」时日志只留最后一块的输出** ⇒ 真失败点会被截断
   （实测看起来像"前端坏了"，其实是预算守卫的条数过期）⇒
   基线红时**要能重跑基线并保留完整输出**，否则会把账算到别人头上。

**Apply when**:

- 给测试环境 / 运行时加**闸门、探针、替身**时（先问：补丁打在谁身上？那个对象会被丢弃吗？）
- 写「清理 `sys.modules` 之类的隔离」时（⇒ 补丁要住在第三方模块或显式依赖的时机上）
- 决定「全局默认」还是「逐文件加」时（**先算账**：每用例的固定成本 × 用例数 vs 省下的时间）
- 写「探针自检」时（判据选**行为**：计数涨没涨；别选身份；别回填真身槽）
- 往**任何被多处消费的登记表/清单**里加条目时（⇒ 先确认每个消费者的命名空间/判据）
- 改「登记表」时（⇒ 想一遍**所有**派生数字；先做过渡态，再回填）
- 看到「工具报『未真正执行 / 跳过 / 基线就红』」时（⇒ 那条性质**本轮没被验证**，不能算"验过了"）

### 46. ⭐⭐ 「预算/配额」里的**实测值**会悄悄过期 —— 而「自洽」不等于「还描述现状」（2026-10-24 批次 7-AE）

**Type**: feedback-lesson（跨项目通用：任何"用实测数字驱动的门禁/配额/超时/阈值"）

场景：CI 那个 job 的 `timeout-minutes` 由一个**预算块**驱动（条数 / 基线 / 每条 / 每片实测）。
块里的数字**曾经是对的**（7-S 时代实测），后来注册表从 188 条长到 238 条、
实测基线从 390s 涨到 477.2s（**+22%**）—— 而那块**没人刷新**。

⭐⭐ **四个可复用的判断**

1. ⭐⭐ **「块内自洽」≠「块还描述现状」**：
   校验器（`check`）只管「条数 == 注册表 AST 实数」「上限 ≥ 按式子算出来的需要」
   ⇒ 这两件都成立 ⇒ 一直绿。
   ⚠️ 而真正的问题是**基线这个输入已经过期** ⇒ 它让「模型」偏**乐观**
   ⇒ 过渡态下上限会偏紧 ⇒ job 被 kill ⇒ **一条失败断言都没有**
   ⇒ 看的人会误判成「某条变异没抓住」—— 正是这个门禁存在的理由被它自己破坏了。
   ⇒ 判据：**每个"实测值"都要有一条"它还新鲜吗"的独立判据**。
2. ⭐⭐ **回填能力必须住在仓库里**：
   以前回填靠一个**临时脚本**（在 `%TEMP%` 里）⇒ 仓库里**没有**可复现的入口
   ⇒ 下一批只能手抄 ⇒ **手抄就会漏** ⇒ 而且**没有任何东西会红**（漏的那个数不影响自洽性）。
   ⇒ 纪律：**"把实测写回配置"这件事必须是一条 `python scripts/dev/xxx.py backfill` 的命令**，
     住在仓库里、有 `--help`、数字全部来自产物。
3. ⭐⭐ **过渡态（把实测摘掉、让模型接管）只有在模型**偏保守**时才安全**：
   仓库的规矩是「注册表一变 ⇒ 旧实测立刻退化成『偏低的下界』⇒ 拿旧测量冒充现状 = 谎报
   ⇒ 过渡态宁可**移除**该字段」—— 这条规矩**前提是模型比实测保守**。
   ⚠️ 一旦**模型自己的输入也过期了**，过渡态就从"保守"翻成"乐观" ⇒ **静默**地更危险。
   ⇒ 推论：**每次做过渡态前，先问「模型的那个输入还是新的吗」**。
4. ⭐⭐ **测量产物要提交进仓库，而且要允许它**变低**：
   - 不提交 ⇒ 下界无处可查 ⇒ 判据 1 没法实现；
   - 提交但要求"只许升" ⇒ 机器变快的那一轮就**永远红** ⇒ 守卫会被绕过。
   ⇒ 做法：提交一份**测量记录**（基线下界 / 本轮条数 / 每片实测 / 测于哪个提交），
     每轮实跑后由回填命令**一起刷新** ⇒ 它是**下界**而不是**高水位**。

⭐ **配套的三条小纪律（实测踩到）**

5. ⭐ **微基准这类「每次重跑数字都会漂」的产物必须冻结**：
   实测同一段微基准三次得 1.43 / 1.42 / 1.38 秒 ⇒ 报告引用的是**某一次**的实测
   ⇒ 产物必须**冻结**（"已存在就不重跑"）⇒ 否则「报告 ↔ 证据」永远对不齐。
6. ⭐ **回填工具要把**四个**数字**全部写回，且**一个都不许漏**：
   漏掉任何一个 ⇒ 那个数字永远停在旧值 ⇒ 而漏掉它**不影响自洽性** ⇒ **没人会红**
   ⇒ 守卫要写成「四个数字逐个核对」，而不是「回填跑成功了」。
7. ⭐⭐ **测量记录的「出处」也必须由工具写**（本批在**自己刚造的产物**里踩到）：
   工具刷了**数字**，却没刷**出处** ⇒ `source` 一直指着**上一轮**的成本制品
   ⇒ 一份叫「实测记录」的文件指着**错的轮次**
   ⇒ ⚠️ 比没有出处更糟：**没有出处**时人知道要去问，**错出处**时人直接信了。
   ⇒ 判据：**凡是人手写的字段，迟早会腐烂** ⇒ 要么让工具写，要么**删掉**
     （删掉比留着一个会腐烂的字段更诚实）。
   ⇒ 配套守卫：**夹具里先放一份「指着别的一轮」的旧记录** ⇒ 回填后必须被替换
     ⇒ 这样守卫抓的是**真症状**（"回填把旧的出处留下了"），不是人造反例。

**Apply when**:

- 任何**用实测数字驱动门禁**的地方（超时预算、配额、阈值、限流、缓存大小）：
  ⇒ 每个实测输入都要有"新鲜度"判据；过渡态前先查模型输入新不新
- 要写"把实测写回配置"的脚本时（⇒ 放进仓库、有 `--help`、数字全来自产物、收尾自检）
- 提交**测量产物**时（⇒ 当下界用，不当高水位用；允许变低）
- 给测量产物加**出处/日期**字段时（⇒ 让写它的那个工具一起写；人手写的字段迟早指错对象）
- 引用**会漂的微基准**时（⇒ 冻结产物 + 报告与证据逐字对齐）

### 47. ⭐⭐ **锚点失配是「跳过」不是「变红」** —— 行尾能让门禁的一部分**静默不执行**；复核工具的读法必须和被复核对象**一致**（2026-10-24 批次 7-AF/7-AG）

**背景（7-AF/7-AG 实测）**

本批要把前端 12 个文件、107 条用例纳入「用例级覆盖矩阵」，父单点合并 6 个 worker 的
98 条变异。合并落盘时撞见一条**不产生任何红灯**的失效：

1. 合并脚本用 `Path.write_text()` 落盘 ⇒ 在 Windows 上**默认 `newline=None`**
   ⇒ **把每个 `\n` 翻译成 `\r\n`** ⇒ 整个注册表从 LF 变成 CRLF；
2. 注册表里有 **23 条「自指型」变异**（变异目标**就是注册表脚本自己**），
   锚点用 `^...$`（**不带 `\r?`**）；
3. ⇒ 行尾多出的 `\r` 让 `$` 失配 ⇒ **锚点命中 0 次**；
4. ⭐⭐ **而「锚点失配」是「跳过」不是「变红」** ⇒ 这 23 条变异**静默不执行**
   ⇒ 门禁看起来一切正常，**实际上 23 条断言根本没跑**。

⭐ 与 7-AD 的「pytest 根本没启动 ⇒ 被判成跳过」是**同一种病**：
**「没跑」伪装成「跑过了」**。

**⭐⭐ 本仓的具体事实（必读）**

- `.gitattributes` 写死 `* text=auto eol=lf`（`*.py` / `*.json` / `*.yml` 强制 LF）
  ⇒ **index 全是 LF**，工作副本也**本该**是 LF；
- ⚠️ **但实测有 38 个文件的工作副本是 CRLF**（`git ls-files --eol` 显示 `i/lf w/crlf`）
  ⇒ 任何 `$` 结尾的锚点对它们都是**脆的**；
- ⇒ 目标文件的锚点**必须**写 `\r?$`（仓库既有约定，注册表 4144 等行就这么写）。

**四条可复用的判断**

1. ⭐⭐ **写文件的脚本必须显式控制行尾，并且写后断言**：
   读用 `newline=""`（**不归一化**）、写用 `newline="\n"`（**强制 LF**）
   ⇒ 写后断言 `data.count(b"\r\n") == 0` ⇒ 违反立刻中止。
   （`Path.write_text()` 在 Windows 上会**静默**把 LF 转成 CRLF。）
2. ⭐⭐ **复核工具的读法必须和被复核对象一致** —— 否则**复核工具会替被复核对象撒谎**：
   父单点复核用 `Path.read_text()` 读目标文件 ⇒ **默认把 `\r\n` 归一成 `\n`**
   ⇒ 「锚点命中 1 次」是**假绿**，而 `--check-anchors` 给的是**真红**。
   ⇒ 复核前先问一句：**我读这个文件的方式，和被复核者读它的方式一样吗？**
3. ⭐⭐ **「干跑全绿」≠「落地能用」** —— 干跑只 eval **片段**，
   **从不 import 合并后的注册表** ⇒ 「合并结果能不能用」这件事**干跑根本没验**
   ⇒ 必须补一条**落盘后**的验证（`ast.parse` 一遍 + AST 条数 == 旧+新）。
4. ⭐⭐ **「隔离副本必须与真环境等价」—— 连**行尾**都要等价**：
   worker 的 worktree 是**全新 checkout** ⇒ LF；而真仓库的工作副本可能是 **CRLF**
   ⇒ 同一条锚点「在 worker 那里绿、在真环境里命中 0 次」。
   ⇒ **worker 验过 ≠ 在真环境里成立** ⇒ 副本不等价时，worker 的绿灯**不能**替真环境背书
   ⇒ 修法优先选**让判据本身容错**（`\r?$`），而不是去改真环境的一堆文件。

**Apply when**:

- 任何**用正则锚点改写文件**的门禁（变异清单、格式化器、代码改写工具）：
  ⇒ 锚点带 `$` ⇒ 目标文件行尾**必须容错**（`\r?$`）；写文件后**断言行尾**
- 写任何**批量落盘**的脚本时（⇒ 读 `newline=""` / 写 `newline="\n"` + 写后断言）
- 写**复核/校验脚本**时（⇒ 复核的读法必须与被复核者一致，否则复核会撒谎）
- 写**干跑 + 落盘**两段式工具时（⇒ 干跑之后**必须**有一条落盘后的验证）
- 在本仓碰任何 `.py` / `.json` / `.yml` 的落盘时（⇒ 一律按 LF 写）

### 48. ⭐⭐ 夹具的绿灯可能只是「**恰好**没踩到跨文件耦合」—— 夹具必须**自带**它依赖的那份文件（2026-10-25 批次 7-AH）

**背景（7-AF/7-AG 的最终 g1 实测暴露）**

本批最终提交态 g1 跑出 **1 failed** —— 而红的**不是本批的产物**，
是 `tests/test_ci_timeout_budget_backfill_guard.py::test_backfill_result_passes_check`：

```
❌ 预算块里的 baseline_seconds(600.0) 低于最近一次实测(800.7)
```

**根因（三层）**

| 层 | 事实 |
|---|---|
| 夹具 | 用**合成** timings（基线合计 **600.0**）回填到**临时** ci.yml，再跑 `check` 验自洽 |
| 工具的 CLI | `check` **只接一个位置参数** ⇒ `check()` 里那个 `artifact_path`（注释写着「**只为夹具测试留的口子**」）**没被暴露** |
| ⇒ 结果 | 夹具的 `check` 只能读**仓库里那份真实**记录 ⇒ 拿「**合成 600**」比「**真实 800.7**」⇒ **必红** |

⭐⭐ **而那个红与夹具本身对不对毫无关系** ——
7-AE 时真实基线 535.9 < 600 ⇒ **恰好通过**；本批真实基线涨到 800.7 ⇒ **露馅**。

⭐⭐⭐ **「某个测试一直是绿的」不构成「它测的东西没问题」的证据** ——
它可能只是在等一个**会涨的数**把它顶红。

**四条可复用的判断**

1. ⭐⭐ **夹具必须自带它所依赖的那份文件**：
   夹具造了 A（合成数据）⇒ 验证时就必须拿 **A 自己那份**去比，
   **不能**读仓库里的真实文件 ⇒ 否则夹具的成败被**它没控制的变量**决定。
2. ⭐⭐ **给校验器/工具「开口子」时，必须同时钉住「默认路径仍然生效」**：
   本批的修法是给 `check` 加 `--artifact`（**默认值不变**）
   ⇒ 守卫 ⑨ 同时断言：显式 `--artifact` **真的生效**（下界很高 ⇒ 必须红）
   ／**不给**它时**仍然**用仓库里那份（基线改小 ⇒ 仍然红）
   ⇒ 否则「为了修夹具而开的口子」会把真正的防线架空。
3. ⭐ **「函数支持」≠「命令行能传到」**：注释写着「留了口子」的参数，
   可能**根本没暴露在 CLI 上** ⇒ 夹具只能走默认路径 ⇒ 耦合**结构性存在**。
4. ⭐ **新守卫「能红」要**实测**，不能只推理**：把修复撤掉 ⇒ 必须看到它变红
   （本批：2 failed / 7 passed）⇒ 才算真守卫。
   ⚠️ 配套：撤掉修复要**能恢复** —— ⭐ **别用 shell 重定向存补丁**
   （PowerShell 的 `>` 写出的是带 BOM/CRLF 的垃圾 ⇒ `git apply` 报
   "No valid patches in input"）⇒ 用工具直写或 Python 脚本写。

**Apply when**:

- 设计「用夹具验证工具/守卫/预算/阈值」这类测试时（⇒ **夹具自带依赖**）
- 给校验器/工具加「给夹具/脚本用的参数」时
  （⇒ 默认值不变 + 守卫断言默认路径仍生效 + 守卫能红）
- 看到「某个测试一直绿，但仓库里的某个数在持续增长」时
  （⇒ 优先怀疑这条**夹具 ↔ 真实值**的耦合）

### 49. ⭐⭐ 批次 7-AI 的十六条纪律（后端守卫「用例级覆盖」补齐 + CI 分片 3→6）

**背景**：把后端守卫类文件（`*_guard*.py`）纳入「用例级覆盖」（§37/§38 前端同款的后端版）。
注册表 **342 → 699 条**（新增 357 条「冲着它来」的专属变异），CI 分片 **3 → 6**。
11 个 worker 并行造变异（每个一个隔离 git worktree）。

#### 49.1 「缺口有多少条」这个数字本身会错 —— 抽取器的 bug 会把它变成高估

- 7-AF 报的后端缺口是 **379** 条，复核后真值是 **375**：抽取器没在**模块级 def**
  处清空类上下文 ⇒ 辅助类的类名漏到后续模块级用例上 ⇒ 键对不上快照。
- ⭐⚠️ **两个口径都要报**（2026-10-25 实测才分清，差 **10** 条）：
  379 / 375 是 **loose 口径**（「被点名过」用**前缀**匹配 ⇒ `test_foo` 会撞上
  `test_foo_bar`）；本批实际用的是 **strict 口径**（精确匹配 nodeid）
  ⇒ 同一份仓库、同一批文件，strict 口径下是 **385** 条。
  ⇒ ⭐ 口径不写清，数字就会被当成矛盾：读者拿 375 去核对
  `guard_case_gap.json` 的 `gap_strict_total: 385` 会对不上。
- 复核后的缺口口径：**386** = 缺口名单 385（strict）+ 本批新建守卫的第 11 条 R7
  = 已交付 **357** + 已豁免 **29** + 未交代 **0**
  （loose 口径下则是 375 + 11 ⇒ 殊途同归，但**构成不同** ⇒ 报数要带口径）。
- ⭐ 与 §38④ 同族：**数字看起来合理 ≠ 数字对** —— 连「缺口清单」这张
  用来指导补齐的**地图**也要被复核，否则补的是一张带水分的地图。

#### 49.2 豁免不是逃生口：逐条写理由 + 双向核对

- 29 条豁免**逐条写理由**，并由脚本**双向**核对：豁免键必须在缺口名单里
  ⇒ 防「凭空豁免一个根本不存在的用例」（那等于把覆盖度数字做平）。
- ⭐ 通则：**任何「豁免/白名单」机制都要能回答「这个键真的在它豁免的那个集合里吗」**
  —— 单向核对（只查登记、不查存在）会让豁免变成造数的后门。

#### 49.3 多 worker 并行 ⇒ 注册表由父单点单写 + 落盘前在真仓库复验

- worker 只在各自 worktree 里**产出条目**；注册表由父单点**单写合并**
  （多写者并发改同一注册表 = 互相覆盖，与「两个写入者同改一个文件」同族）。
- 父单点合并时在**真仓库**复验，任一不过即**不落盘**：
  锚点恰好命中 1 次 / 标签全仓唯一 / 替换后可编译 / manifest 交叉核对。
- ⭐ 与 §47 直接相关：worker 的 worktree 是全新 checkout（LF），
  真仓库工作副本可能是 CRLF ⇒ **worker 验过 ≠ 真环境成立** ⇒ 锚点必须 `\r?$`。

#### 49.4 CI 分片跟着注册表规模走

- 699 条 / 6 片 ⇒ 每片 116~117 条；最慢那片模型口径需要 195 分钟
  （平台单 job 上限 360）⇒ `timeout-minutes` **196**（`@budget entries: 699`）。
- 过渡态：**移除已过期的 `shard_seconds`**（旧实测不再描述当前注册表 ⇒
  拿旧测量冒充现状 = 谎报 ⇒ 宁可回落模型，§46 的规矩）；
  实跑回来后由 backfill 按实测回填。
- 新守卫 `backend/tests/test_backend_case_mutation_coverage_guard.py`
  （11 条：R1 用例存在 / R2 标签在注册表 / R3 标签挂该文件 / R4 同文件一对一 /
  R5 完整性（专属变异 ∨ 豁免 ∨ 实测证明过）/ R6 实测背书（与快照交叉核对），
  R2' 反向自检**自带夹具**、不依赖真清单）—— 已实测能红：
  坏清单 → 红 / 判据改坏 → 7 failed / 复原 → 绿。

> ⚠️ 批次号：7-AI 已占用，下一批取 **7-AJ**（取号前先 `git log` 看一眼，§29）。

#### 49.5 ⭐⭐ 量测脚本的「用例归属」必须先自证，否则你会在错的基数上排一整批工

- 7-AF 量到「守卫类缺口 **379** 条」；本批开工前复核，同一批文件在 **strict 口径**下是 **385** 条。
- 根因一（**归属**）：抽取器只在遇到「顶格的**非** def/class 语句」时才清空 `cls`
  ⇒ **模块级的 `def test_x`**（紧跟在一个**辅助类**之后，如 `_ExplodingLLM`）
  **不**清空 ⇒ 键被记成 `_ExplodingLLM::test_xxx`
  ⇒ 与实测 nodeid（`tests/x.py::test_xxx`）**匹配不上**
  ⇒ 「已被证明过」的用例被当成缺口 ⇒ **高估 4 条**。
- ⭐ 根因二（**口径**，比归属更容易漏）：「已被证明过」用**前缀**匹配（loose）
  还是**精确**匹配 nodeid（strict）？前者 `test_foo` 会撞上 `test_foo_bar`
  ⇒ 同一批仓库，loose 口径是 379/375，strict 口径是 **385**，**差 10 条**。
  ⇒ ⭐ **报数必须带口径** —— 否则读者拿报告里的 375 去核对证据里的 385
  会当成「报告写错了」，而真相是「两个口径」。
- ⇒ **纪律**：任何「缺口 N 条」的数字，**先用一个已知答案的小样本自证抽取器**，
  再拿它排工；抽取器的口径**必须**与「实测制品」的口径**同一套**
  （本批已把修正后的抽取器同时写进量测脚本与新守卫，两处不许各写一套）。
- ⇒ 附带一条**更普适**的：**「文件级」的判断不要用来推「用例级」的结论**
  （见 49.2）。

#### 49.6 ⭐⭐ 文件级豁免只是**线索**：本批推翻了 `ALREADY_JUSTIFIED` 里 5 个文件的判断

- 注册表里的 `ALREADY_JUSTIFIED` 记着 8 个文件「没有可破坏的产品分支」
  （理由：自带 canary 验真 / 纯静态 / conftest 自身行为），其中 **6 个**落在本批范围内。
- 本批**逐案**复核后：**5 个文件的判断被推翻**（63 条里 **50 条**其实造得出来），
  真正造不出的只有 **13 条**（连同其它文件的豁免共 **29 条**）。
- ⇒ **纪律**：豁免要落到**用例级**（`backend_case_coverage.json` 的 `_exempt`），
  且**逐条写理由** ⇒ 「这条为什么造不出来」是**可核对的**，不是一个总数。
- ⇒ 验收方式：豁免清单里的每个 `(文件, 用例键)` 必须**真在**缺口名单里
  （`vrstaff_check_exemptions.py` 双向核对）⇒ 防止「凭空豁免」与「键打错」。

#### 49.7 ⭐ 归一化 pytest nodeid：**先砍参数段，再切 `::`**

- 参数化 id **本身可能含 `::`**（实测 `f"{path}::{owner}.{attr}"`）
  ⇒ 先按 `::` 切会把参数段切两截 ⇒ 归一化出对不上的键
  ⇒ **明明红了**却被判成「仍绿 / 登记与实测不符」。
- ⇒ **纪律**：归一化顺序 = **先** `split("[", 1)[0]` 砍掉整个参数段，**再**按 `::` 切。
- ⇒ 更普适的一条：**子段里会不会含分隔符？** 凡是「先切分隔符再清理子段」的地方都要问这句。
- ⇒ 配套：**归一化出来的键必须能对上人写的键** ⇒ 错的是**工具**，症状却像「守卫没抓住」
  ⇒ 派并行 worker 时，**工具的匹配口径要写进任务书**，并让 worker 有权报告口径缺口
  （本批就是这样揪出来的）。

#### 49.8 ⭐⭐ 验证脚本自己瞎了 ⇒ 看起来像「被测对象坏了」

- 本批验证新守卫「能变红」时：守卫**确实报对了**（4 条规则全中），但脚本判「没让它变红」。
- 根因：**子进程 stdout 是管道 ⇒ Python 按本机 locale（Windows = GBK）编码**
  ⇒ 父进程按 utf-8 解码 ⇒ 中文断言消息全成乱码 ⇒ 字符串匹配**匹配不上**。
- ⇒ **纪律**：子进程 env 必须钉 `PYTHONIOENCODING=utf-8` + `PYTHONUTF8=1`
  （父进程的 `encoding="utf-8"` 只管**解码**，管不了子进程**怎么编码**）。
- ⇒ **纪律**：报告里把「守卫报了什么」和「我的脚本判了什么」**分别**记下来
  ⇒ 归因错一次，就会把好守卫改坏、或把真 bug 当成工具问题放过。

#### 49.9 ⭐ 反向自检要用**自带夹具**，不要用真清单

- 前端那份覆盖矩阵守卫的反向自检**直接用真清单** ⇒ 于是「真清单恰好长成某个形状」时它才有效
  （7-AH 的夹具耦合教训的同款延伸）。
- 本批的新守卫改成：反向自检**自带**矩阵 + 注册表 + 快照（且由夹具文件里的**真实用例集**生成
  ⇒ 完整性规则遍历到每条用例时夹具仍自洽）。
- ⇒ **纪律**：反向自检与真数据**解耦**；真清单只进「真矩阵必须健康」那一条。

#### 49.10 ⭐ 「至少有一处 / 全都要」类断言，**单条变异打不红**

- 本批 **29** 条用例级豁免里，「单条变异打不红」这一类有 **3** 条：断言形如「app/ 内**至少有一处** X」
  （实测某子串在 `start.sh` 里出现 **7 次**）或「两个标志都要为 False，而每个标志各有**两处**来源」
  ⇒ 注册表单条目只允许**一处** (文件, 锚点, 替换) ⇒ 改一处后断言**仍成立**。
- ⇒ **纪律**：遇到这类断言**不要硬凑**（改测试文件 = 变异测试脚手架）⇒ 记成**用例级豁免**并写明
  「要打红需要改几处」⇒ 报告里**点名**，不许只报一个总数。

#### 49.11 ⭐ 新增守卫文件必须**先提交**，否则整轮会**静默跳过**它的变异

- 本批新建的覆盖矩阵守卫（`test_backend_case_mutation_coverage_guard.py`，11 条用例）
  在 commit B 之前是**未跟踪**文件，而有 **11 条**变异以它为目标
  ⇒ 若先跑整轮再提交，那 11 条会因「目标文件不存在」被**跳过**
  ⇒ 症状是「0 跳过」闸门红，而不是「守卫坏了」。
- ⇒ **纪律**：**变异的目标文件必须在整轮之前就进提交**；
  新增守卫 + 它的清单**同批入库**（哪怕清单内容下一提交才填满）。

#### 49.12 ⭐ 对账/预算脚本**不能写死片数**

- 跨轮对账脚本原先 `for i in (1, 2, 3)` ⇒ 本批分片 3 → **6** ⇒ 它会把片 4/5/6 的实测**整片丢掉**
  ⇒ 对账拿「半个上一轮」当基线 ⇒ **数字全错却看不出错**。
- ⇒ **纪律**：凡是「按片遍历」的脚本，一律**扫目录**（`timings_shard*.json`）⇒ 片数是多少读多少。
- 同一类错误还有：CI 预算的「片数」在**两处**出现（`@budget shards` 与 `strategy.matrix.shard`）
  ⇒ `ci_timeout_budget.py check` 会**交叉核对** ⇒ 不一致就是红 ⇒ 少一片 = 漏条目，多一片 = 白烧配额。

#### 49.13 ⭐⭐ 守卫夹具里**写死了会变的数** ⇒ 它在值恰好相同时一直是绿的

- 本批把 CI 从 **3 片**改成 **6 片**（用户拍板）⇒ 当场抓到**两个**守卫红：
  - `test_ci_timeout_budget_guard.py`：`_set_matrix_shards` 原本是**注入**第二个
    `strategy:` 块而不删原来的 ⇒ 变体里出现**两个** `shard:` 行 ⇒ 预算工具做**文本扫描**
    读到的是**第一个** ⇒ 报「matrix.shard 有 6 项，但预算块写 shards=3」。
  - `test_ci_timeout_budget_backfill_guard.py`：`SHARDS = 3` 写死 ⇒ 夹具造 3 片的成本制品
    ⇒ 与真 ci.yml 的 6 片**混搭** ⇒ 报「shard_seconds 写了 3 个值，但 shards=6」。
- ⚠️⚠️ **这两个守卫在 3 片时代一直是绿的** —— 因为真 ci.yml 恰好也是 3 ⇒ 两边**恰好**同值
  ⇒ 混搭看不出来 ⇒ ⇒ **「一直是绿的测试」不构成「它测的东西没问题」的证据**
  （与 7-AH 的夹具耦合教训同源：夹具的绿灯可能只是「恰好」没踩到跨文件耦合）。
- ⇒ **纪律**：守卫夹具里凡是「会随仓库状态变的数」（分片数 / 条数 / 文件数），
  一律**现读现用**（问工具，或从真文件读），**不许写死**；
  ⇒ 且夹具的两个来源必须**同源**（自建预算块 ⇒ 自建 matrix，不许一个自建一个读真文件）。
- ⇒ 附带一条**更普适**的：改仓库的**规模参数**（分片数、条数、阈值）时，
  **必须全量跑一遍测试** —— 规模参数一变，夹具的「恰好同值」就没了。
- ⭐⭐ **第三个实例是「同款形状」的另一个变体**（本批**提交前**主动扫出来）：
  夹具没写死片数，却**继承了一个长度会变的序列** ——
  `@budget shard_seconds` 是**每片一个值**的序列，而造 3 片变体时**不碰**它
  ⇒ 3 片变体继承真 ci.yml 的 6 个值 ⇒ 校验器**先**报「条数与片数不符」
  ⇒ 变体**因别的原因红** ⇒ 守「上限不足 ⇒ 必须红」那条**假绿**、
    守「上限足够 ⇒ 必须绿」那条**直接红**。
  ⇒ **纪律**：夹具继承的任何**序列型**数据，长度也必须与规模参数**对齐**；
    且**期望侧与变体侧必须取同一份**（否则「变体继承了实测、期望只按模型算」⇒ 期望与现实脱节）。
- ⭐⭐⭐ **配套 ②（这一条最容易被忽略）**：改完规模参数，**别只跑测试** ——
  **主动扫一遍「同类形状」**：别的夹具里有没有**写死**、或**继承了会变长的序列**的规模参数？
  ⇒ 「同款病」不会自己浮出来，只会**被主动找到**（本批第三条就是这样抓到的）。
- ⭐ **配套 ③**：验证修复要**反向自检**（复现原症状），不是「现在全绿」。
  ⇒ ⚠️ 反向自检的源**必须自带**那个字段：用真 ci.yml（当时没有 `shard_seconds`）⇒ 病当然复现不了。

#### 49.14 ⭐⭐ 变异测试的「造不出」，有时是「造出来会伤到用户的数据」

- w8 交来 3 条用例级豁免，理由不是技术上的「无杠杆」，而是：
  这些用例断言的是「**生产库**行数不变」⇒ 要让它们变红，只能让写操作真的连到生产库
  ⇒ 而父单点**在主仓复验** ⇒ 会往 `C:/vrstaff-data/sqlite/conversations.db`
  插 1 个会话 + 2 条消息（或写 `users` / `documents` 表）。
  ⇒ 副本里跑是安全的，但**交付的条目会被父单点在主仓复验** ⇒ 不能用。
- ⇒ **纪律**：worker 造变异时，如果发现「唯一的判红通道」会**写用户的数据 / 改用户活配置**
  ⇒ 不要硬凑 ⇒ 记成**用例级豁免**并写明「造出来会做什么」⇒ 父单点据此复核。
- ⭐ 推论：**「守卫生效」与「守卫生效且不伤人」是两件事** ⇒ 后者也要有守卫。

#### 49.15 ⭐ 归一化口径要**单一真相源**，否则两处会漂

- 本批写「后端覆盖矩阵生成脚本」时，发现它用的是**旧口径**的 nodeid 归一化
  （先切 `::` 再砍参数段）⇒ 参数化 id 本身含 `::` 时算出**错键**
  ⇒ 而**守卫**用的是新口径 ⇒ 两边对不上 ⇒ 矩阵脚本说「有实测背书」、守卫说「登记与实测不符」。
- ⇒ **纪律**：同一口径在多处使用时，要么**抽成共享函数**，要么**逐处断言等价**。
  本批的做法：矩阵脚本对齐到守卫的 `_norm_pair`，并加 **R7**
  —— 直接断言归一化函数对 6 种 nodeid 形态的行为（普通 / 类方法 / 普通参数化 /
  参数化 id 含 `::` / 类方法 + 含 `::` 的参数化 / 反斜杠路径）。
- ⭐ 为什么 R2' 的反向自检**测不出**这件事：反向自检用**自带夹具**
  ⇒ 夹具里的 nodeid 形态是**我们自己造的** ⇒ 它测不出「真实 nodeid 长这样」的漂移
  ⇒ 只有一条**直接钉住函数行为**的用例才能抓住。

#### 49.16 ⭐⭐ 「status 报 M」≠「内容被改了」—— 判据必须用**内容**比

- 整轮跑到一半时，父单点查副本工作区：`git status --porcelain` 报
  `M backend/tests_e2e/conftest.py` ⇒ 看着像「**还原失败了**」。
- 真相：`git diff` 是**空的** ⇒ 内容逐字一致 ⇒ 只是**还原时 mtime 变了**
  ⇒ git 的 stat 信息过期 ⇒ status 照样报 `M`。
- ⭐ 而换一条变异再查，残留又变成**另一个文件** ⇒ 那个才是**真的中间态**
  （正在跑的那条变异「已改未还原」）。
- ⇒ **纪律**：
  1. 判「还原干净没有」必须用 **`git diff --name-only`（内容差异）**，
     **不能**用 `git status --porcelain`（它把 mtime 变化也算进去）⇒
     用 status 当判据会**误报**「还原失败」⇒ 那会让你去查一个不存在的问题。
  2. **什么时候查**：整轮**跑完之后**。中途查必然看到「已改未还原」的中间态
     ⇒ 那不是失败，是「正在跑那条变异」。
- ⇒ 更普适的一条：**判据要选「内容」而不是「状态」**（与 7-AD 的「判据是行为不是身份」同源：
  mtime / index stat 都是**元信息**，不是**事实**）。

**Apply when**:
- 拿「缺口清单/覆盖度数字」指导补齐工作时（先问：这个数字被复核过吗）
- 给覆盖矩阵加「豁免」时（逐条理由 + 双向核对，防凭空豁免）
- 多会话/多 worker 并行产出登记表条目时（父单点单写 + 落盘前真环境复验）
- 注册表大幅扩容后（同步重算 CI 分片与预算，否则预算守卫会红）
- 量「多少条用例没人证明」这类**缺口**时
- 看到「某类文件整体豁免了」时
- 写任何**归一化 nodeid / 用例键**的代码时
- 设计「用夹具验证工具/守卫/预算/阈值」这类测试时
- 守卫夹具里要写「条数 / 片数 / 文件数」时
- 夹具要继承任何**序列型**数据时
- 改完仓库的**规模参数**之后
- 验证某一处修复时
- 遇到「断言形如『至少有一处 / 全都要』」时
- 起子进程跑 pytest/工具再匹配输出时
- 发现「唯一的判红通道」会**写用户的数据 / 改用户活配置**时
- 新建守卫文件时
- 对账/预算脚本要「按片遍历」时
- 判「文件有没有被改回来」时

<!-- SEC50:BEGIN -->
### 50. ⭐⭐ 批次 7-AJ 的九条纪律（新守卫必须**进矩阵** + 并行会话的提交版纪律）

#### 50.1 ⭐⭐ 「新守卫写了、测试也全绿」**不等于**「它断言的性质有人证明」

- 缺口有**两层**：① 用例在矩阵里有登记、但没有专属变异（R5 挡得住）；
  ② **连矩阵都没收录这个文件**（R5 **看不见**它 ⇒ 它的用例一条都不被检查）。
- 7-AJ 实测：新写的三个守卫文件（11 条用例）当时全绿，但**没进矩阵**
  ⇒ 那 11 条性质**无人证明** ⇒ 而 CI 一路绿灯。
- ⇒ 纪律：**新守卫一落地就要进矩阵**（登记 + 专属变异 + 实测背书），三者缺一不可。

#### 50.2 ⭐ 复用既有变异（把新文件挂进它的用例列表）是「诚实的连带」

- 同一处产品分支常常同时打红多个文件里的用例 ⇒ 造一条**同义**变异反而像凑数。
- 正确做法：把新守卫文件**加进既有变异的用例列表** ⇒ 实测打红集合自然包含它
  ⇒ 声明与实测仍然同源。
- ⚠️ 后端矩阵允许跨文件共享，但**同一文件内**一条变异不许被两条用例认领（R4）。

#### 50.3 ⭐⭐ 并行会话同分支改仓库 ⇒ 「提交版」≠「工作区」

- 文件**不可拆分** ⇒ 你提交 `X.py` 就等于提交它身上**全部**改动（哪怕是别人的）。
- ⇒ 纪律：机械构造一份「**提交版文件集**」（按 **hunk** 剔同伴的改动；
  本批与同伴混在同一 hunk 时按**条目块**手术），然后
  **① 覆盖工作区 → ② 只 add 白名单 → ③ 恢复工作区完整版 → ④ commit**。
- ⇒ `git commit` 只取**暂存区快照** ⇒ 提交内容 = 提交版，工作区内容 = 完整版。
- ⚠️ 每步都要做 **sha / blob 校验**：任何一步错了都**立刻**可见，而不是提交完才发现。

#### 50.4 ⭐⭐ `core.autocrlf=true` 会让 `git apply` 写出 CRLF ⇒ 症状落在「锚点写错」上

- 实测：`git apply` 按工作区转换写回 ⇒ 文件变 CRLF ⇒ 锚点里的 `$` 吃不到 `\r`
  ⇒ **全部失配**（一次抓出 5 条，含本批自己的 2 条）。
- ⇒ 症状是「锚点写错了」，真因在「写文件」那一步 ⇒ **别去改登记表**。
- ⇒ 纪律：① `git apply` 加 `-c core.autocrlf=false`；
  ② **落盘硬断言**：产物含 CRLF 就**拒绝落盘**（不靠人眼）。

#### 50.5 ⭐ 「豁免」的含义是「没有**专属**变异」，不是「没人证明」

- 两者必须分开说：一条用例可能**已被别的变异实测打红**（性质有人证明），
  只是**没有冲着它来的那条专属变异**。
- ⇒ 写豁免理由时要说清是哪一种；否则读的人会把「已证明但没专属」误读成「没人证明」。

#### 50.6 ⭐ 状态机转移表**穷尽** ⇒ 有些性质被**两层**保护 ⇒ 单条变异打不红

- 实测：`DONE` 是终态（转移表禁止 `DONE→FAILED`）⇒ 只打「CAS 的状态条件」这一层
  会被转移表挡住 ⇒ **专属变异要么打不红它，要么与另一条用例认领同一条变异**。
- ⇒ 这是**结构性**结果（双层防线），不是「造不出来」；处理办法是如实记成
  「没有专属变异，但性质已被别的变异连带证明」。

#### 50.7 ⭐⭐ 变异判绿 ⇒ **先怀疑夹具与环境**，不是先怀疑产品

- 「红」≠「坏掉了**它该坏的那条**性质」；反过来「绿」也≠「它测的东西没问题」。
- 7-AJ 实测：14 条 ci-budget 变异里**先后两条判绿**，两次**都不是产品坏了**：
  ① 守卫只判 `rc == 1`、**不判红因** ⇒ 被**别的原因**的红顶替 ⇒ 那个性质其实没被守住；
  ② 夹具被**平台上限**压平（`platform_floor = min(need, 360)`）⇒ 「最慢那一片」(max)
     与「全部之和」(sum) 变成**同一个数** ⇒ 守卫对被测性质**根本不敏感**。
- ⇒ 纪律一：守卫的断言必须**指向它要守的性质**（判红因，不只判 rc）。
- ⇒ 纪律二：**夹具必须自带敏感度自检**（断言「夹具还能区分被测的两种口径」）
  ⇒ 把「夹具还敏感吗」从「靠人记得」变成**会红的判据**。
- ⇒ 纪律三：变异判绿时，先查「基线是不是本来就红」「夹具是不是自相矛盾」
  ⇒ **再**去改产品；否则会把唯一能抓这条变异的判据改得更宽松 ⇒ 性质就此失守。

#### 50.8 ⭐ 基线本身红着的时候，那批变异的「红」**不可信** ⇒ 必须修完基线再重测

- 7-AJ 实测：隔离副本的 ci.yml 条数与注册表不一致 ⇒ 预算守卫**基线就红**
  ⇒ 那批 ci-budget 变异的「红」被**掩盖**（红因不是它要守的性质）⇒ 重测才有意义。
- ⇒ 纪律：实跑变异**之前**先确认**基线全绿**；基线红着 ⇒ 变异的红一律**存疑**
  ⇒ 修完基线再重测，并把重测记进实测制品（不覆盖历史）。

#### 50.9 ⭐⭐ 自造驱动脚本**不要替换整个环境变量**（只做增量覆盖）

- 7-AJ 实测：g1（全量后端）的驱动脚本把 `env` **替换**成「最小 PATH」
  ⇒ **git / rg 凭空消失** ⇒ 凡是调它们的守卫（密钥扫描 / 脚本编码 / 文档数字 /
  code_search）**8 条同时红**，红因是 `FileNotFoundError: [WinError 2]`
  ⇒ 症状像「产品回归」，真相是**驱动脚本自己**把工具弄没了。
- ⇒ ⭐ 可复用的判据：**「一起红 + 单独跑全绿」⇒ 先怀疑环境，再怀疑产品**
  （本批：8 条一起红；把那 3 个文件单独跑 = 17 passed ⇒ 环境问题）。
- ⇒ 纪律：写驱动脚本时用 `env = dict(os.environ)` + **增量**覆盖，
  **不要手写一个最小 env** —— PATH 一旦被换，工具就消失了。
<!-- SEC50:END -->
