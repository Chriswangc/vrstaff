# VRstaff — 企业知识库智能助手

> 本文件只讲**当前为真的架构、不变量、常用命令与接手指南**。
> 为什么是这个架构 → `docs/architecture.md`；沉淀的判据与工艺 → `docs/lessons/`；
> 已删除的 v1 架构 → `docs/archive/`；**实施台账（每个切片做了什么、什么还没验）→ `docs/baseline/slice1-implementation-status.md`**。
> ⛔ 本文件**只留现状**，历史叙述一律在台账里 —— 交接时别在这里读历史。

## 当前状态

- ✅ **切片 1–4 已收尾**：旧编排（`app/graph/` 20 节点 supervisor、`app/agents/`、`app/domain/`）**整体删除**，
  换成 **3 节点单 agent 内核**（`app/kernel/`）+ **声明式领域包**（`packs/<id>/pack.yaml`）。
- ✅ **切片 2**：身份档 + 转接工具 + 名册/办公室/员工对话；名册由包派生；拓展页**只读 + 包驱动**。
- ✅ **切片 3**：任务 **harness**（初始化器 / 工作者 / 验收三角色，状态落库可续跑）；旧单步执行路径与 Trigger 管线删除。
- ✅ **切片 4**：文档瘦身 / 死代码清零 / 评测迁移 / 守卫自证红 / 真 Neo4j 上图谱路 / 浏览器级 e2e 复跑。
- ✅ **⭐ 自定义工作流模式**（2026-12-09）：用户自己编**线性步骤清单**（标题 + 验收标准 + 执行说明），
  存运行时库表 `workflows`；建任务时选中它 ⇒ 任务**跳过初始化器**（一次 LLM 都不发）按清单执行。
- ⛔ **未验证的**（**skip ≠ 通过**）：评测档的「向量路同构」复跑（评测脚本**主动关闭**了向量路 ⇒ 数字仍是词法路口径）；
  浏览器级仍有 4 条 skip（`chat` 2 条需向量检索 / `entryOutcome` 1 条需可预览文档 / `uxv6Evidence` 1 条需 `EVIDENCE_DIR`）
  —— 三类都是**环境事实**；CI 上的 `--suite wall` 未在真实 CI 跑过。
- ✅ **已实测成立的**：真模型档 48 条（门禁通过）；包图谱种子已进真 Neo4j 5.25（节点 207 / 关系 48）；
  向量路在开发环境实测是通的（pgvector 活 + 模型预加载后 `failed_paths` 为空）。
- ⚠️ **测试数字是生成产物**：`docs/test-counts.json` + `docs/baseline/slice4-final-baseline.{md,json}`
  ⇒ 精确条数**别手写**（刷新命令见「常用命令」）。

## 项目概述

**单 agent 内核 + 声明式领域包**：一次问答 = `agent`（模型步，`bind_tools` 调 6 个内置工具）
→ `tools`（工具执行）→ `safety`（**唯一出口**，随包的合规层强制收敛）；多轮记忆由
AsyncPostgresSaver checkpointer 承载（thread_id = `{pack_id}:{conversation_id}`）；`ask_user` 工具触发
`interrupt()` 真 human-in-the-loop。检索是**向量 + BM25 + 知识图谱**（RRF 融合 → 重排），
领域包按 id 隔离存储（向量集合 / BM25 索引 / checkpointer 命名空间）。自建轻量 trace 可观测
（节点/LLM/工具 span 入 PostgreSQL）+ sources 引用溯源。
⚠️ 典型问答的 LLM 调用预算 = **2 次**，**前提：语料已进索引** —— 检索恒空时真模型会反复换词再检索，
打满工具步上限（实测到 10 次）⇒ 「2 次」不成立。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）+ anthropic-alignment-refactor-spec.md
├── design/           # SDD 设计（架构/图谱Schema/API）
├── docs/
│   ├── architecture.md   # ⭐ 五条原则 → 代码落点（为什么是这个架构）
│   ├── lessons/          # ⭐ 沉淀的判据与工艺（guard-and-mutation-craft / engineering-discipline）
│   ├── archive/          # ⭐ v1 历史（legacy-orchestration / browser-walkthrough-batches / super-agent-alignment）
│   ├── baseline/         # ⭐ 实施台账（slice1-implementation-status.md 是当前进度真相源）
│   ├── learning/         # 术语表 + 面试采分点速查
│   └── e2e-testing.md    # E2E 测试口径
├── deliverables/     # 已提交的工程保障产物（code-review 报告等，改敏感区域前可先查历史评审结论）
├── packs/            # ⭐ 声明式领域包：it_support/（全功能参考包）+ hr/（最小包）
├── backend/
│   ├── app/
│   │   ├── kernel/     # ⭐ 单 agent 内核: state.py / graph.py（3 节点）+ tools.py（6 个内置工具）
│   │   │              # + knowledge.py（检索 + [n] 引用校验）+ safety.py（随包合规层）
│   │   │              # + prompt.py / history.py / tool_guard.py / graph_tool.py
│   │   │              # + importer.py（包文档指纹幂等导入）+ router.py（checkpointer 单例，按包隔离）
│   │   ├── packs/      # ⭐ 领域包运行时: models.py / loader.py / runtime.py / employees.py / redaction.py / storage.py
│   │   ├── actions/    # ⭐ 动作总线: risk.py（四档风险分级 + 缺省 DESTRUCTIVE）
│   │   │              # + bus.py（副作用唯一收口点: 幂等+双闸+审计）+ resume.py（审批定案后恢复驱动）
│   │   ├── tasks/      # ⭐ 任务域: repo.py（六表+乐观并发）/ state_machine.py（纯函数）
│   │   │              # + approval.py / queue.py / harness.py + harness_llm.py + harness_run.py
│   │   │              # + ⭐ workflow.py（自定义工作流纯函数层）/ office.py（办公室状态推导）
│   │   ├── memory/     # ⭐ 组织级事实记忆 org_facts.py（只从 DONE 任务沉淀）
│   │   ├── kg/         # Neo4j Schema/建图/查询 + pack_importer.py（按包写图谱种子）
│   │   ├── storage/    # ⭐ PG 存储层: pool/tx/ports/dbx/errors/loop（切片 5）
│   │   ├── retrieval/  # pgvector/BM25/Reranker/Text2Cypher/GraphRAG + mcp_client
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 真流式对话 + traces/文档/图谱/大盘 + tasks.py + workflows.py
│   │   ├── observability/ # ⭐ 自建 trace: TraceCallbackHandler + agent_traces 表（FinOps）
│   │   ├── auth/       # JWT 认证
│   │   ├── permissions/ # 权限执行（checker.py 检查 + retrieval_filter.py 检索层过滤）
│   │   ├── evaluation/ # 评估层（改走内核）+ action_guards.py + pack_golden.py（包黄金集检查层）
│   │   ├── learn/      # L1-L5 教学模块（l5_typed_judgment/_impl/ 是判定层的自足副本）
│   │   └── utils/      # LLM 封装 + 嵌入/重排客户端 + 脱敏 + logging_config + resilience.py
│   ├── data/mock/      # 企业知识库数据
│   ├── scripts/dev/    # 诊断探针 + fake_llm_server.py（E2E 离线档的假 LLM）
│   ├── tests/          # 单元/集成/守卫测试
│   │   │               #   ⭐ 守卫纪律: 新写的守卫必须证明自己能红, 用
│   │   │               #   scripts/dev/probe_*_red.py（探针，退出码 4 = 没跑到 = 失败）
│   └── tests_e2e/      # ⭐ E2E 真实进程测试（独立 uvicorn 子进程 + 真实 HTTP）
├── frontend/
│   ├── src/     # React 18 + Ant Design 5 + @ant-design/x + Zustand + TypeScript
│   │            #   ⭐ 视图注册表 src/views.ts 是唯一真相源（加视图只改这一个文件）
│   ├── e2e/     # ⭐ 浏览器级回归（Playwright: 真实浏览器 + 隔离后端 + 假 LLM）
│   └── tests/   # vitest 单测 + 守卫（shellClassGuard / workforceStore 等）
├── docker/           # docker-compose.yml
├── start.sh          # 一键启动脚本（真实逻辑在此，需 Git Bash）
├── start.bat         # Windows 入口（包装 start.sh；必须保持纯 ASCII，勿加中文注释）
│                    #   ⚠️ 这条规则有守卫兜着：tests/test_script_encoding_guard.py
├── Makefile          # 常用命令封装（make help 查看全部）
└── pyproject.toml    # ruff（line-length 100, py311）+ pytest 共享配置
```

## 常用命令

```bash
./start.sh                    # 启动全部（Neo4j → PostgreSQL → 模型下载(首次) → 迁移 → seed → 后端 + 前端）
./start.sh stop               # 停止全部
./start.sh status             # 查看运行状态
./start.sh logs backend       # 跟踪后端日志（frontend 同理）
./start.sh seed               # 强制重新导入知识图谱 + 向量数据 + BM25 索引
./start.sh ontology           # ⭐ 旁路部署的本体（Auto Ontology）—— 不在默认启动里

# Makefile 封装（等价于上述 + 以下）
make test                     # 全部测试（pytest tests/ 全量 = L0 + L1-L5）
make lint / make format       # ruff 检查 / 自动格式化
make audit-docs               # 审计 L1-L5 模块注释规范

# 手动后端 / 前端
cd backend && python -m app.main
cd frontend && npm run dev

# 前端测试（等价于 npx vitest run）
cd frontend && npm test

# 评估（套件名只保留两个：黄金集(默认) 与 动作守门）
cd backend && python -m app.evaluation.runner --dry-run   # 只验结构
cd backend && python -m app.evaluation.runner --suite task  # 动作守门套件（秒级）
cd backend && python -m app.evaluation.runner --deterministic-only   # 无真模型也能证明接线通

# ⭐ 包黄金集（答案文本套件）：离线档 48 条 / 真模型档（需 key，很慢 ⇒ 分片跑后按 id 合并）
cd backend && python scripts/dev/run_pack_golden.py --mode offline
cd backend && python scripts/dev/run_pack_golden.py --mode real --offset 0 --limit 16 --out <s1.json>
cd backend && python scripts/dev/merge_pack_golden_slices.py --slices <s1.json> <s2.json> --out <总账.json>
#   ⚠️ 合并脚本**不另算指标** ⇒ 总账的门禁结论由 runner.run_ci_gate（唯一口径）算出

# ⭐ 生成产物（**不许手改**，手写必红；顺序要紧：先 test-counts/README，再基线标尺）
cd backend && python -m scripts.dev.readme_test_counts --write
cd backend && python -m scripts.dev.measure_slice4_final --write   # --check 查过期

# ⭐ 守卫自证红探针（每条新守卫都必须能红；退出码 4 = 没跑到 ⇒ 算失败）
cd backend && python scripts/dev/probe_<name>_red.py

# 测试
cd backend && pytest tests/
make test-e2e                  # 全量，llm 用例走真实 LLM（需 .env 有 key）
make test-e2e-offline          # 全量，llm 用例走假 LLM（无需 key、结果确定，CI 同款）
make test-e2e-fast             # 跳过 llm 用例
make test-browser-e2e          # 浏览器级回归（Playwright: 真实浏览器 + 隔离后端 + 假 LLM）
make test-safe                 # 分 4 进程跑全量 tests/（规避 Windows 内存崩溃）

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，从 ModelScope；start.sh 自动处理）
cd backend && python scripts/download_models.py
```

## 架构边界

- **四层架构**: Frontend (React SSE 真流式) → API (FastAPI) → Kernel (LangGraph 1.x **3 节点单 agent 内核**) → Data (PostgreSQL/pgvector + BM25 + Neo4j)
- **⭐ 单 agent 内核** (`kernel/graph.py`): **3 个节点** —— `agent`（模型步，`bind_tools` 绑 6 个内置工具）→ `tools`（工具执行）→ `safety`（**唯一出口**）。
  ⚠️ 内核**不问「这是什么问题」**，只问「下一个工具要不要调」（无意图识别 / 无实体抽取 / 无派单 / 无答案融合）。
  - **内置工具** (`kernel/tools.py`): `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` + **`transfer_to_employee`**（转接岗位 = 身份切换；包里声明了岗位才绑）。
  - ⭐ **身份档**：`current_employee`（空 = 主管）；提示**每一步**按身份重建；转接目标受岗位声明的 `handoff_to` 约束；每轮最多 2 次转接。
  - ⚠️ **`safety` 是唯一出口**：任何答案（含转人工文案、空答案兜底）都必须过合规层，由**领域包**声明常驻条款 / 条件条款 / 脱敏 / 保密 / 转人工 ⇒ **换一个垂类不改产品代码**。
- **HITL**: `ask_user` **工具**触发 `interrupt()` 挂图（状态持久化）→ SSE `interrupt` 事件下发追问 → 用户回复后走 `Command(resume)` 恢复。
- **多轮记忆**: `AsyncPostgresSaver` + **包前缀**（`app/kernel/checkpointer.py`，thread_id = `{pack_id}:{conversation_id}`）；⚠️ 同步 saver 在 astream_events/ainvoke 下直接 NotImplementedError ⇒ 生产入口一律 `await get_kernel_graph_async()`。
- **真流式** (`api/chat.py: _iter_graph_events`): `astream_events(v2)` 监听 `on_chat_model_stream`；⚠️ **token 来自 `utils/llm.py` 的 `streaming=True`**（不是 Agent 的 `astream()`，那段已于 2026-09-30 删除）。
- ⭐ **迁移期闸门已彻底摘除**：`api/migration.py` **不存在**，前端不再有迁移态契约 ⇒ 守「不许复活」：`tests/test_migration_gate_retired_guard.py` + `frontend/tests/migrationGateRetired.test.ts`。
- **领域包** (`packs/`): `packs/<id>/pack.yaml` 声明 id / 人设 / 欢迎语 / 推荐问题 / 知识（文档 + 图谱 schema 与种子）/ 安规 / 岗位 / 工具 / 评测；`app/packs/loader.py` 做字段级校验（不一致 = 拒绝加载，**不降级**）。
  - ⭐ **包文档启动期导入**：`app/main.py::_import_pack_documents` 在 lifespan 里跑，阶段由 `VRSTAFF_PACK_IMPORT_STAGES` 控制（`bm25` / `vectors` / `graph`，**pytest 进程默认全关**）。词法路（BM25）**不依赖 pgvector 与嵌入模型** ⇒ 最小部署也有语料。
  - ⭐ **按包写图谱** (`app/kg/pack_importer.py`): 节点**必带 `pack_id`**（否则被包过滤全挡掉 ⇒ 图谱路恒空）、关系两端同包、**幂等**、清理只删本包；节点身份键 `name → code → id`。
  - ⭐ **包自带工具**: `tools.mcp_servers[]` 声明随包携带的 MCP server（脚本在包内 `tools/`）、岗位用 `employees[].tools` 绑定 ⇒ 换垂类只改包。口径：**主管 ⇒ 全部 server 的工具；员工 ⇒ 只有自己声明过的**（没绑定 ⇒ 明说"接不了"）。⚠️ **全部经 ActionBus** ⇒ 对话里的写操作会被会话作用域的风险闸拦下。
  - ⭐ **拓展页只读 + 包驱动**: 只有 `GET /api/extensions`、`GET /api/extensions/status`、`POST /api/extensions/{id}/test`；**新建/修改/删除三个写接口已下线** ⇒ 要改绑定，改包的清单一行再重启。
- ⚠️ **三个「唯一出口」不许混淆**：**答案**只从 `safety` 出；**副作用**只从 ActionBus 出；**任务状态**只从纯函数状态机出。
  ⭐ **审批拒绝分叉只有一个真相源** = `app/tasks/harness.py::approval_transition`。
- **可观测/溯源**: `observability/tracer.py` + `api/traces.py` 自动采节点/LLM/工具 span 入 PostgreSQL；SSE `sources` 事件下发检索来源。
- **⭐ 评估集随包走**: 答案文本套件输入源 = **包**声明的 `packs/<id>/eval/golden.yaml`；检查层在 `app/evaluation/pack_golden.py`，三条判据全是**确定性**的 ⇒ 不需要真模型就能证明"接线通"。
  ⚠️ **两个入口两个常量**：答案文本套件读**包**；动作守门套件读**仓库级** `specs/task-action-golden-set.json`。⚠️ **判据的性质决定能不能否决**：脱敏率（确定性）一票否决；条款覆盖率 / 转人工落点（模型相关）只报不否决；分母为 0 的指标返回 `None`（不是 0/100）。
- **无路由多视图前端**，`frontend/src/views.ts` 是唯一真相源（加视图只改这一个文件）：
  - ⭐ **双模块布局**（2026-12-15）：知识库与虚拟员工是**并列的两个大模块**，左栏顶部 `shell/ModuleSwitch.tsx` 切换（各模块记住自己最后的画布）。「知识库」模块：左栏 = 顶部「会话」分组（**对话管理**：`ConversationRailGroup` 内嵌 `Sidebar`，新建会话 / 搜索历史会话 / 历史列表 / 重命名 / 删除 / 挂起追问横幅）+ 底部全局「设置」(`settings`)；默认主画布 `chat`（知识问答）保持不变，左栏**不再有**「标准 RAG 知识库」静态导航项，回对话靠会话列表 / 新建会话。文档管理 / 知识图谱 / 本体 / 检索配置 / 拓展 / 管理收进设置页（`components/SettingsPage.tsx`，按 `views.ts::SETTINGS_GROUPS` 3 组可折叠：文档与知识图谱 / 知识与检索 / 系统；会话不在这里重复出现）。「虚拟员工」模块：保留自己的左栏分组（工位 / 编排 / 审批 / 观测），不塞进设置页。知识库侧 + 主画布（**无页头标题条**）+ **右抽屉**（详情走抽屉）+ MessageDock 降级为纯通知 FAB（**不跳页**）。
  - ⭐ `CANVAS_TAB_VIEWS = { orchestration:'tasks', observability:'dashboard' }` 是深链的**单一真相源**；⭐ 导航规则全局单主：`shell/navigation.ts::resolveNavigation()`，`App.tsx` 的 `navigate()` **只调它**。
  - ⭐ **抽屉外壳归 `AppDrawer.tsx`、内容归各组件**；抽屉**非模态**（`mask={false}`）。
  - ⭐ **演示档纪律**: 演示数据必须带 `DemoBadge` 角标（守卫 `tests/demoBadgeGuard.test.tsx`）。
  - **虚拟办公室** `office` → `VirtualOffice.tsx`：四态 + **`unknown`**（"算出来空闲"与"算不出来"可区分；降级时**绝不**显示成"全员空闲"）。⚠️ 工位 = 固定座位（顺序 = `employee_id` 字典序，前端**故意不重排**）。
  - **员工工作台** `workspace` → `EmployeeWorkspace.tsx`：对话 / 任务 / 动作账本三 tab。
  - **主管（两级入口）**: `chief` = 主管·首页（`ChiefHome.tsx`）；`chat` = 主管对话。主管**不是** EmployeeSpec。
  - ~~**DAG 编排画布**~~ —— 2026-12-05 切片 1 已整体删除（画布是运行期真图的静态快照 ⇒ 与事实脱节）。
- ⭐ **前端样式体系**（中性灰单主题 + 视图样式层）:
  - **单主题**（推翻浅/深双主题）⇒ 少一整套「两档必须对齐」的维护面。
  - **单主题三条纪律**: ① canvas 读不到 CSS var()（会被 canvas 消费的 token 保持字面量）② 代码/审计/Shell 块恒暗 ③ 演示数据必须带角标。
  - **token 单一真相源管线**: `styles/tokens.css` → `scripts/gen-tokens.mjs` → `theme/tokens.gen.ts` → `theme/antdTheme.ts`；改色只改 tokens.css 然后 `npm run gen:tokens`（忘了会被 `tests/tokensGenSync.test.ts` 拦下）。
  - ⚠️ **表面层级**: 浅色下 `--bg-app` 比 `--bg-subtle` **深** ⇒ 层级靠描边与投影，不靠背景深浅差。

## 存储层与运行时数据根（短版）

- ⭐ 本机现状：运行时数据在 `C:/vrstaff-data`（`backend/.env` 的 `VRSTAFF_DATA_DIR`）；仓库里保留 `D:/vrstaff-data` 作默认值。⚠️ **D: 是 USB 外接盘**，读它会挂住 ⇒ 别在 D: 上做批量 IO。
- ⭐ **切片 5 起：存储层收敛成「一个 PostgreSQL」** —— 业务表 + 向量表(pgvector) + LangGraph checkpointer **同库同实例**（Milvus 与 SQLite 已退役）。
  - 业务读写走 `app/storage/dbx.py` 的适配层（`dbx.connect()` ⇒ 行式 `Row`，`row[0]` 与 `row["col"]` 都支持）；**schema 的唯一真相源是 Alembic**（`backend/alembic/`），业务模块里不许再有 DDL。
  - 向量表 = `chunks`（`vector(1024)` + HNSW），定位键 `(pack_id, collection)`，权限字段落真列、其余进 `meta jsonb`；端口是 `app/retrieval/vector_store.py`。
  - checkpointer = `AsyncPostgresSaver` + `app/kernel/checkpointer.py` 的**包前缀**（`{pack_id}:{conversation_id}`）⇒ 切包读不到旧包会话。
  - ⚠️ **测试连的是独立测试库**（`vrstaff_test`，由 `backend/tests/_pg_isolation.py` 派生并自动建库 + 跑迁移）⇒ 测试**不会**写脏生产库。
  - ⚠️ **`dbx` 是业务侧唯一的异常入口**：`dbx.IntegrityError` / `dbx.DBError` / `dbx.OperationalError` 必须在门面上**真的存在** —— `except` 子句是**懒求值**的，缺一个名字时平时全绿、真出事时抛 `AttributeError`（把真因盖掉）。
- **存储层不变量**（全文见 `docs/architecture.md`）：模型只加载一次（启动期预热）｜Neo4j 驱动进程级单例｜BM25 索引路径**必须**写 `settings.BM25_INDEX_PATH`（写 A 读 B ⇒ 检索恒空）｜向量路不可用时**只降级不报错**｜**连接池必须跨 `app.*` 模块重置存活**（否则批量跑会打满 PG 的 max_connections）。
- ⚠️ **降级必须"看得见"**：重排降级的判别特征是检索日志出现 `重排服务不可用, 保持 RRF 顺序` —— 少了精排就是拿 RRF 原始顺序直接生成。

## 数字员工子系统（短版）

- **动作总线**（`app/actions/`）：所有副作用的**唯一收口点** —— 四档风险分级（READ / WRITE / EXTERNAL / DESTRUCTIVE，**缺省最严**）+ 幂等键 + 双闸（风险闸 / 审批闸）+ 审计流水。
- **任务域**（`app/tasks/`）：任务是一等公民 —— 六表 + 乐观并发（`repo.py`）、**纯函数状态机**（`state_machine.py`）、自审批拦截（`approval.py`）、队列与巡检（`queue.py`）。
- **harness**（切片 3）：**初始化器**出计划 → **工作者**每步全新上下文 → **验收**按标准判定；三种预算在纯函数内核 `harness.py` 里；审批重入与 webhook 验签齐备。
- ⭐ **自定义工作流模式**（2026-12-09）：用户**自己编**一条线性步骤清单（标题 + 验收标准 + 执行说明），存运行时库表 `workflows`（**按 `pack_id` 隔离**），在**编排页的「工作流」页签**里维护（⚠️ 页签数量会变 ⇒ 不写「第 N 个页签」）；建任务时选中它 ⇒ 任务**跳过初始化器**（**一次 LLM 都不发**）、按清单执行（`_plan()` 分叉 ⇒ **状态机零改动**）。
  ⭐ 计划在**建任务那一刻冻结成快照**（任务行 `workflow_snapshot_json`，**不写 `plan_json`** ⇒「计划只在 PLANNING 落库」不变）⇒ 之后编辑/停用工作流都不影响已建任务；**被任务引用的工作流只能停用不能硬删**（409）。
  权限：读 = `task:read`，写 = **新权限码 `workflow:manage`**（admin + editor）。
  ⭐ **「计划步骤」卡是共享组件**（`frontend/src/components/PlanStepsCard.tsx`）⇒ **任务台**与**员工工作台**两处都画同一张卡 ⇒ 界面级纪律（「详情区里每张卡的标题不重复任务标题」「每张表的列名不与同屏别处重名」）**只写一处**。
  守卫 `tests/tasks/test_workflow_guard.py` + 探针 `probe_workflow_red.py`（**9/9 自证红**）。
- **办公室状态**（`office.py`）：纯函数推导，四态 + `unknown`。
- **组织级事实记忆**（`app/memory/org_facts.py`）：只从 **DONE** 任务沉淀，带 `source_task_id`。

## L 层架构边界（L0-L5 学习路线）

项目新增 **5 层渐进课程结构**（详见 `LEARN.md`），既有 20 节点图 工业系统作为 **L0 工业基线**：

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
```

- **L0**：v1 教学对照（代码已删，只作历史讲法；当前真架构见 `docs/architecture.md`）。
- **L1-L5**：`backend/app/learn/l{1,2,3,4,5}_*/`，按 **seams 签字 → RED → GREEN → REFACTOR** 实施；每个 demo 一个 vertical slice，测试只测 public seam。
- **L5**：`l5_typed_judgment/` 是 System One 判定模型的 5 个 demo；⭐ 传输层在**教学包自己的副本** `_impl/decision_client.py`（**必须自足**，不许反向 import 生产层）。
- **依赖关系**：L4→L3、L3→L2/L1、L2→L1；⚠️ **L0 不得** import `app/learn/*`（限流熔断因此放在 L0 中立的 `utils/resilience.py`）。
- **每个 L 层独立可运行**：`python -m app.learn.lN_xx_xxx`；独立有测试：`tests/learn_lN/test_*.py`。
- ⚠️ `tests/conftest.py` 的 `_reset_app_modules` 每次测试前后清空 `sys.modules` 里的 `app.*` ⇒ 要 monkeypatch 模块级常量时**必须在测试体内从同一模块导入**。
- **注释规范**：新增模块顶部 docstring 必须含 模块名+作用+级别 / 对应 SPEC 章节 / 设计思路 / 抽象映射 / 运行方式。

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：按所用 provider 配 key（当前默认 **MiniMax-M3**，OpenAI 兼容端点，key 走 `LLM_API_KEY`）。
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474），neo4j/password。
- 向量库 + 业务库: **PostgreSQL 17 + pgvector**（容器 `vrstaff-postgres`，宿主端口 15432）；向量端口是 `app/retrieval/vector_store.py`（`PgVectorStore`），业务存储适配层是 `app/storage/dbx.py`。
- ⚠️ **schema 真相源 = Alembic**：`backend/` 下 `python -m alembic upgrade head` 才能建表；连接串走 `backend/.env` 的 `PG_DSN`。
- Embedding/Rerank: **进程内本地推理**（bge-m3 + bge-reranker-v2-m3，模型从 `settings.MODELS_DIR` 加载）。⚠️ **只在启动期预加载**；预热被 `VRSTAFF_DISABLE_MODEL_WARMUP=1` 关掉时向量路不可用。
- BM25 索引: 配置 `BM25_INDEX_PATH`（**派生形态 = `<数据根>/packs/<包 id>/bm25_index.pkl`**），进程内 rank_bm25 + jieba。⚠️ **持久化格式为 JSON**（旧 pickle 索引不可读 ⇒ 需重跑 `./start.sh seed`）。
- LLM: **provider 无关**（`app/utils/llm.py` 的 `LLM_PROVIDERS` 预设表）。⚠️ thinking token 计入 `max_tokens`（别把 `LLM_MAX_TOKENS` 调小于 8192）；temperature 范围 [0,2]。
- ⭐ **Windows 上必须切 Selector 事件循环策略**（`app/loop_policy.py::ensure_selector_loop_policy`）：psycopg3 的**异步**驱动不支持 ProactorEventLoop ⇒ checkpointer 的异步池建不起来（症状：`pool initialization incomplete after 30.0 sec`）。**每个**会跑内核/评估的入口都要在**建事件循环之前**调它（app / 评估 runner / 黄金集脚本 / 探针）。⚠️ 该模块**必须**独立于 `app.storage` 包 —— 否则 import 它会顺带 import `app.config` ⇒ `settings` 在 import 期被快照 ⇒ 离线档的假 LLM base url 失效（静默打真端点）。

## 技术栈

| 层级 | 技术 |
|------|------|
| LLM | **provider 无关**（minimax / deepseek / openai / anthropic）；默认 **MiniMax-M3** |
| Embedding | BGE-M3，进程内本地推理（懒加载 + LRU 缓存） |
| Reranker | BGE-reranker-v2-m3 cross-encoder，进程内 |
| 关键词检索 | BM25 (rank_bm25 + jieba, 进程内) |
| Agent 编排 | LangGraph + LangChain（**3 节点单 agent 内核**） |
| 数据库 | PostgreSQL 17 + pgvector ｜ 图数据库 | Neo4j 5.x (Docker) |
| 后端 | Python 3.11 + FastAPI ｜ 前端 | React 18 + Ant Design 5 + Zustand + TS + Vite |
| 持久化 | PostgreSQL（业务表 + 向量表 + checkpointer 同库）｜ 评估 | 包黄金集 + 确定性检查层 + 动作守门套件 ｜ 容器 | Docker Compose |

## 换领域时的 Checklist（⭐ 按包换域，零产品代码改动）

**管线机制不动。一个垂类的全部声明都在 `packs/<new_id>/` 里：**

1. **建包目录** `packs/<new_id>/`：`pack.yaml` + `knowledge/`（文档）+ 可选 `kg/` + `eval/` + `tools/`
2. **写 `pack.yaml`**（字段级校验，不一致 = **拒绝加载**，不降级）：`id` / `name` / `description` / `persona` / `welcome` / `knowledge` / `safety` / `employees`（显示名 / 职责 / `handoff_to` / `tools` 绑定）/ `tools`（`mcp_servers[]` / `builtin[]`）
3. **放文档**：`packs/<new_id>/knowledge/**` —— BM25 路**不依赖 pgvector 与嵌入模型** ⇒ 最小部署也有语料
4. **安规**：条款文案与关键词**逐字写清**（评估门禁按字面量检查条款覆盖率）⇒ 改措辞要同步改评估口径
5. **岗位**：名册由包派生（`app/packs/employees.py`）；接工具就用 `employees[].tools` 绑定
6. **图谱（可选）**：`kg/schema.yaml`（白名单）+ `kg/seed.json`（种子）⇒ 启动期 `graph` 阶段按包幂等导入
7. **评测**：`eval/golden.yaml`（`expected_notices` / `must_not_include` / `expected_transfer_group` / `expected_redaction`）
8. **切包**：激活包 id（`app/packs/runtime.py`）⇒ 存储按包 id 隔离
9. **零产品代码改动** ⇒ 由 `tests/test_domain_literal_scan.py`（清单从 `packs/*/pack.yaml` 现算 + 零容忍）与 `tests_e2e/test_e2e_hr_pack_acceptance.py` 守着

## ⭐ 后端端口是 18000，不是 8000

`config.PORT` / `.env PORT` / `vite.config.ts` 代理 / `start.sh` 的 `BACKEND_PORT` **已全部统一为 18000**，由 `tests/test_backend_port_alignment.py` 守住。
⚠️ **改 vite 代理时必须同步那条守卫**（它用正则匹配配置行 ⇒ 改了写法而不改守卫 = **守卫失效**，比没有守卫更糟）。
⚠️ **后果**: 按 8000 起后端 ⇒ **前端永远连不上**，而手工 `curl :8000` 一切正常 ⇒ 会得出"修好了"的错误结论（本项目真实踩过：验证全打在旧进程上）。

**规矩**:
- 端到端验证走**浏览器真实路径** `localhost:3100/api/*`（经 vite 代理），别直连后端端口
- 改完先确认端口归谁：`Get-NetTCPConnection -LocalPort 18000` 看 **PID + StartTime**（判"是不是新进程"用 PID + StartTime，**不要靠 SSE 事件顺序**）

## 排查线索（本机实测踩过的坑）

- 检索恒空 ⇒ 先查**语料有没有进索引**（`VRSTAFF_PACK_IMPORT_STAGES`），再查 BM25 索引路径是不是写 A 读 B；向量路查集合行数。
- 「重排服务不可用, 保持 RRF 顺序」⇒ 精排缺失，属**静默质量降级**。
- 答案里少条款 ⇒ 查包的 `safety.notices`（常驻条款由合规层确定性保证）。
- 动作没落库 ⇒ 对话里的写操作被**会话作用域**的风险闸拦下了（`app/actions/conversation.py`）。
- ⚠️ **PG 布尔列不收 1/0**（`is_public` 写成 smallint ⇒ PG 直接拒）｜**`substr(timestamptz,…)` 在 PG 不存在**（按日期切窗用 `created_at::date` / `to_char(…, 'YYYY-MM-DD')`）｜**`PoolClosed: pool is already closed`** ⇒ 关池前先放 saver（`close_checkpointer()`），且池与**事件循环**绑定 ⇒ 换 loop 必须重建池。
- 前端连不上 ⇒ 端口 18000 + vite 代理 + 老进程（见上一节）。
- ⚠️⭐ **改完后端代码 ⇒ 必须重启 dev 后端进程**（`uvicorn app.main:app --port 18000`）：旧进程里**没有新注册的路由** ⇒ 前端看到的仍是旧行为。**一眼可辨的判据**：新接口返回 **404**（路由不存在）而**老接口返回 401**（路由在、只是要鉴权）⇒ 是**旧进程**，不是「没数据」。本轮症状：`/api/workflows` 404「取不到」+ 看不到「新建工作流」⇒ 真因是 12/5 起的旧后端（台账 §2.51(11.8)）。
- ⚠️ **浏览器级「单会话整跑」在本机不可复现**（Vite 会中途静默消失 ⇒ 后续全红在 `ECONNREFUSED` / 超时，**无一条是断言不匹配**）⇒ **分片跑是默认姿势**，每片换一组新隔离端口，条数与 `playwright test --list` 逐片对得上。
- ⚠️⭐ **存储层换实现 ⇒ 每条变异的成本会变 ⇒ CI 分片数会变**：切片 5 迁 PG 后**每条变异实测成本从 9.38s 涨到 32.32s**（每条用例要连真库建表/迁移）⇒ 承重墙 CI 从 **2 片加到 3 片**（`matrix.shard` 3 项 / `@budget shards: 3` / `timeout-minutes` **225**）。⚠️「变异条数没变」≠「CI 预算没变」⇒ 改完存储层**必须**跑 `cd backend && python scripts/dev/ci_timeout_budget.py check`（红在跑变异之前 ⇒ 秒级反馈）。
- ⛔ **后端全量可能挂在一条单测上**：`tests/actions/test_shell_server.py` 会**真向 LLM 供应商发请求**（审批恢复链 → `run_task` → `worker_step`）⇒ 供应商流不返回就**永久阻塞**。⇒ 复跑时把 `LLM_BASE_URL` 指向**不可达回环端口** + `LLM_MAX_RETRIES=0` + `LLM_TIMEOUT=10`（结论与额度无关）；⚠️ 顺带：**`tests/_llm_http_guard.py` 在本机是瞎的**（openai 3.3.0 走 `httpx2`，而接缝只登记了 `httpx`）⇒ 台账 §2.51(11.6)。

## 本体（旁路部署的 NVIDIA Auto Ontology）

- ⭐ **旁路, 不是内建**: 本体真相源在 AO 自己的 PostgreSQL 里 ⇒ VRstaff **不落本体的库**
  （无新表 / 无 Alembic 迁移 / 不碰 `dbx`）。AO 已带完整模型与自己的迁移, 再抄一份必然漂,
  而「两个真相源不一致」**不会报错**。落点：`app/ontology/{client,service,snapshots}.py`
  + `app/api/ontology.py`（**唯一**出网点与状态码映射口径）。
- ⭐ **agent 侧走包自带的 stdio MCP server**（`packs/it_support/tools/ontology_server.py`,
  READ 档, 全经 ActionBus）—— **不加第 7 个内置工具**（本体是领域私有的）。
  ⚠️ server id 刻意叫 **`ao_semantic`** 而不是 `ontology`: 领域字面量守卫会把包里声明的
  server id 算成产品代码里禁用的字面量 ⇒ 叫 `ontology` 会让 `tags=["ontology"]` 红。
- ⭐ **权限两档**: 读 `ontology:read`（admin/editor）/ 写 `ontology:manage`（admin/editor）。
  ⚠️ **viewer 刻意不给本体**（既有守卫把它的权限集精确钉死为 `{doc:read:public, task:read}`，
  且本体术语是从业务库 schema 推出来的语义层）。
- ⭐ **状态码映射**: 未配置 ⇒ 503；连不上 / ≥500 ⇒ 502；⚠️ **AO 的 401/403 也翻成 502**
  （拒的是我们的服务账号, 不是用户 ⇒ 透传成 403 会让前端把「凭据配错」演成「你没权限」）；
  其余 4xx **原样透传**。zones 组缺 `AO_USER_ID` ⇒ 503 `ontology_user_id_not_configured`。
- ⭐ **生成前必先快照**（落 `$VRSTAFF_DATA_DIR/ontology/snapshots`, **文件不是表**）:
  增量生成前自动落（失败即中止 ⇒ 502, **一次 ingest 都不发**）; 全量重建要二次确认
  + 必须有**新鲜的**人工快照。⛔ 理由是「重新编译是否覆盖人工编辑」**至今未核实**
  ⇒ 首次人工验收必须专门验。
- ⚠️ **已知的上游限制（不在代码里假装解决）**: AO 的 `/ingest` · `/ingest/delete` ·
  `/semantic/reset` 全部**非阻塞** ⇒ VRstaff 只保证按顺序**发出**;
  `trigger_ingest` 只用 body 的 `database` 去**已加载的 connector** 里找, 找不到时 AO
  只打一条 error 日志并**静默跳过** ⇒ 那时 `accepted: true` 是**假成功**。
- ⭐ **AO 源码以快照收编在仓库内** `vendor/auto-ontology`（上游 `NVIDIA/auto-ontology`
  `main` · Apache-2.0 · **无上游 git 历史**）⇒ 「旁路」= **服务旁路**, 不是代码在仓库外。
  升级 = 重新下 tarball 覆盖（先 `rm -rf auto-ontology-main` 再解压，否则 tar 会合并旧残留）;
  ⚠️ 覆盖后**必须**复核忽略规则（根 `.gitignore` 的 `evidence/`
  与 `ENV/` 会**静默**吃掉 AO 真实源码, `vendor/.gitignore` 有反忽略兜底）。
- 部署: `./start.sh ontology`（**不进默认启动**; 默认读 `vendor/auto-ontology`,
  可用 `AO_DIR=` 指向外部副本）· 详见 `docker/ontology/README.md`。
  ⚠️ 缺 `.env` 会从模板复制，但**带着上游公开默认值/占位凭证就拒绝启动**（`exit 1`，
  一次 docker 都不调；只报键名不回显值）。
- 守卫: `tests/test_ontology_guard.py` + `tests/test_permission_catalog_parity.py` +
  `tests/test_ontology_startup_gate_guard.py`；探针
  `scripts/dev/probe_ontology_red.py`（**24 条自证红** = 本体 22 + 权限目录 2）+
  `scripts/dev/probe_ontology_startup_gate_red.py`（4 条自证红）。
  ⚠️ **系统角色矩阵与文档同口径**（读/写都归 admin/editor，viewer 不给）——
  实施时这里**只给了 admin**，是守卫把它钉住的。

## 文档地图

| 想找什么 | 去哪 |
|---|---|
| 当前架构的**取舍理由**（五条原则 → 代码落点） | `docs/architecture.md` |
| 本体（旁路 AO）的部署与已知限制 | `docker/ontology/README.md` |
| 领域词汇（一个概念一个名字） | `CONTEXT.md` + `docs/learning/glossary.md` |
| **实施台账**（每个切片做了什么、什么还没验） | `docs/baseline/slice1-implementation-status.md` |
| 守卫清单（守什么、锚在哪） | `docs/baseline/guard-ledger.md` |
| 工程判据与工艺（踩过的坑） | `docs/lessons/` |
| v1 架构（已删除，只作历史） | `docs/archive/` |
| 规约（需求 / Agent / 安全 / 权限） | `specs/` |
| 设计（架构 / API / 图谱 Schema） | `design/` |
| E2E 测试口径 | `docs/e2e-testing.md` |

## 标尺数字（口径与真相源）

- **48 条黄金集**（答案文本套件）—— 真相源 = **包**声明的 `packs/<id>/eval/golden.yaml`；
  动作守门套件读**仓库级** `specs/task-action-golden-set.json`（跨岗位的动作账本语义）。
- 内核图(3 节点) —— 真相源 = 编译后的内核图（`app/kernel/router.py`）。
- **3400+ 条后端测试** / **1100+ 条前端测试** —— **下界写法**；精确数字是**生成产物**
  （`python -m scripts.dev.readme_test_counts --write` → `docs/test-counts.json` + README），**手写必红**。
- ⭐ **切片 4 的终点标尺表** = `docs/baseline/slice4-final-baseline.md`（+ `.json`）——
  也是**生成产物**（`measure_slice4_final --write` 刷新，`--check` 查过期）；起点（切片 0 的冻结快照）在
  `docs/baseline/slice0-baseline.md` ⇒ 两者合起来回答「重构改成了什么样」。
- ⛔ **不许拿绝对值冒充比例**：「token ≤ 基线 60%」的**基线数**仍缺（切片 0 决定不采）。
- ⛔ **skip ≠ 通过**：浏览器级 e2e（Playwright）**整轮跑不稳**（Vite 中途消失 ⇒ 整轮作废）⇒ **分片跑**，
  每片独立隔离端口，逐片条数与 `--list` 交叉核对；仍有 **4 条 skip 是环境事实** ⇒ 环境满足前它们**不算通过**；
  真模型档已重跑通过（48 条，门禁通过）。
