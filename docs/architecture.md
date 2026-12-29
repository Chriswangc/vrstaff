# VRstaff 架构：工业设备运维的四层地基

> 这份文档回答一个问题：**为什么现在是这个架构**，以及每一层的边界与不变量落在哪个文件。
> 只看代码不知道为什么这么做，看这份才知道。
>
> - 接手指南（当前为真的架构 / 不变量 / 常用命令）→ `AGENTS.md`
> - 实施台账（每个切片做了什么、什么还没验）→ `docs/baseline/slice1-implementation-status.md`
> - 守卫与自证红探针总账 → `docs/baseline/guard-ledger.md`
> - 沉淀的判据与工艺 → `docs/lessons/`
> - 已删除的历史架构（v1 多节点编排 / 虚拟办公室 / 自定义工作流 / 组织级事实 / AO 在线运行时）→ `docs/archive/`

---

## 一、为什么换域：从「通用企业知识库」到「工业设备运维」

通用问答（文档检索 + 安全兜底）回答不了工业现场的三类问题：

1. **数据在多个系统里、口径彼此冲突** —— EAM 台账主键 `EQ-*`、工单/采集侧内部键 `M-*`；
   温度测点有的存 ℃、有的存 K。不做对齐就得出错误结论，而且**不会报错**。
2. **处置必须受约束** —— 「温度 > 180℃ 禁止升负荷、必须停机检修」这类规则必须是**确定性**的：
   阈值、动作前置条件、状态转移、安全联锁不能靠模型「记得住」。
3. **答案与动作都要可验证** —— 动作执行前要过领域闸，答案出口要做确定性核对，
   执行后要复核实际状态是否与契约一致。

因此把系统重组为 **四层地基**（单进程、同一仓库、依赖方向单向向下）：

```
L4 工业智能体平台   backend/app/agent/      内核 · 工具 · 动作总线 · 任务 harness · 编排 · 三处校验
L3 工业知识库       backend/app/knowledge/  文档/图谱/机理规则(mechanism) · 本体语义增强 · 检索
L2 工业本体         backend/app/ontology/   契约(ontology.yaml) · 规则/对齐/联锁 · 修订/快照 · AO 离线初稿导入
L1 工业数据库       backend/app/data/       多源 schema(eam/scada/work_order/ops) · 数据目录 · 设备状态 · 安全联锁
```

**依赖方向不变量**（守卫 `tests/test_layer_dependency_guard.py` + 探针
`scripts/dev/probe_layer_dependency_red.py`）：
L1 `app.data` 不得向上 import；L2 `app.ontology` 只依赖 L1；L3 `app.knowledge` 不 import
`api / kernel / actions / tasks / agent`；L4 的 `agent.*` 子层可向下用 L1–L3。

---

## 二、L1 · 工业数据库（`backend/app/data/`）

- **模拟多源 = 一个 PostgreSQL 的四个 schema**：`eam`（设备台账/测点/键映射）·
  `scada`（时序读数/报警）· `work_order`（工单/巡检）· `ops`（设备状态/复核证据）。
  schema 由 **Alembic** 迁移 `0004_equipment_ops.py` 建（`backend/alembic/` 是 schema 唯一真相源）。
- **种子**：`backend/scripts/seed_equipment_ops.py`（幂等，TRUNCATE 重灌参考数据；`ops.device_state`
  只补缺）。12 台设备 / 24 测点 / 读数（分钟粒度，参数 `days` 默认 30）/ 25 条报警 / 18 张工单 /
  10 条巡检记录；并刻意注入 **2 个口径冲突**（K vs ℃；`M-*` vs `EQ-*`）。
- **数据目录**：`packs/<id>/data/catalog.yaml`（sources/tables/fields/lineage/**conflicts**）由
  `app/data/catalog.py` 读取 —— 目录是**包的声明**，不是产品代码里的硬编码。
- **设备状态**：`app/data/state.py`（`ops.device_state`，`updated_at` 兼作乐观并发版本）。
- **安全联锁**：`app/data/control.py`（刹车不在 agent 手里）—— 联锁**独立于契约与审批**，
  独立读取随包 `data/interlocks.yaml`；即使审批通过、即使契约被误改，联锁仍会拦。
- **对外只读接口**：`app/modules/ops/legacy_router.py`（`GET /api/devices`、`/api/devices/{asset_no}`、
  `/api/mechanism`、`/api/audit/actions`、`/api/audit/verifications`）。

## 三、L2 · 工业本体（`backend/app/ontology/`）

**真相源是包内 `packs/<id>/ontology.yaml`**（由 `pack.yaml` 的 `ontology.contract` 指向）；
运行时**只读契约文件，不连 AO 服务**；AO（NVIDIA Auto Ontology）只作为**离线初稿来源**共存。

- `contract.py` / `loader.py`：字段级校验（不一致 = 拒绝加载，不降级）；**版本 = 文件内容 sha256**
  ⇒ 内容一变版本就变（乐观并发 409 与「已开始的轮次冻结旧版本」靠它）；不可变缓存，每次取用核对哈希。
- `rules.py`（纯函数规则引擎）：
  - 约束求值 `evaluate_constraints` —— 变量缺失/类型无法比较 ⇒ **fail-closed 按触发处理**；
  - 动作判定 `check_action` —— 参数校验 → 约束（前置/禁止动作）→ 状态守卫 → 合法状态转移；
  - 状态机 `is_legal_transition` —— 以包内 `states` 声明为唯一真相源。
- `alignment.py`：对齐映射五类（conversion/alias/conditional/aggregate/equivalent）解析；
  **`equivalent` 闸门**：只有已人工批准且置信度 ≥ 阈值才算等价，否则运行时降级为 `unverified`
  （低置信度映射不得画等号）；自动候选置信度打八折（0.92 × 0.8 = **0.736**）；`warning_text` 是警示文案唯一出处。
- `service.py`：契约读侧服务 + **修订管线**（校验 → 快照 → 原子写 → 刷新缓存）；
  写接口 `PUT /api/ontology/contract`、对齐复核 `POST /api/ontology/contract/alignments/{id}/review`
  （`app/modules/ontology_contract/router.py`；错误码 422/409/503/502 各有映射）。
- `snapshots.py`：修订前快照落数据根 `$VRSTAFF_DATA_DIR/ontology/snapshots`（**不落库**）。
- `draft_import.py`：**AO 离线初稿导入** —— 把 AO 的术语/规则 draft 转成契约草案 + diff
  （`POST /api/ontology/draft-import`）；`client.py` 是访问 AO 的唯一 HTTP 传输层（离线可选）。

本体声明里同时是**动作与联锁的契约**：`actions`（`risk` 四档 / `approval` / 前置 / effects / 绑定工具）、
`constraints`（`when` 表达式 + `forbid_actions` / `require_actions` + 证据编号）、
`interlocks`（`when` + `forbid_actions`）、`alignments`（口径冲突的对齐声明与复核状态）。

## 四、L3 · 工业知识库（`backend/app/knowledge/`）

- 文档导入流水线（`ingestion/` · `chunking/` · `kg/`）与检索（`retrieval/`：pgvector 向量 +
  BM25 + Neo4j 图谱，RRF 融合 → 重排），全部按 **`pack_id` 隔离**（存储键 / 索引路径 / 图谱谓词）。
- ⭐ **机理规则是确定性知识资产**（`mechanism.yaml` + `mechanism.py` 纯函数求值器）：
  - 阈值判定（`temp_high > 180℃`、`vibration_high > 7.1 mm/s`、`pressure_high > 1.2 MPa`）；
  - 受控表达式求值（`vibration_rms: sqrt(mean(x^2))`、`temp_rise_30min: x[-1] - x[0]`）——
    **不是 Python eval**：只允许四则/幂/括号/白名单函数/下标，未知语法拒绝加载；
  - 故障树（`bearing_overheat` / `impeller_unbalance` / `heat_exchanger_fouling` / `seal_leakage`）：
    症状关键词匹配 → 原因 + **必需证据** + 推荐动作（与 L2 动作 id 对齐）。
- ⭐ **本体语义增强**（`ontology_link.py`）：从问题确定性地解析相关本体对象 / 属性 / 约束 / 对齐，
  产出**检索扩展词**（只进 BM25，向量仍原问题）与规则证据编号；对齐警示只经 `alignment.warning_text`；
  契约不可用时返回带 `error` 的**可见降级**（不静默）。
- 包文档启动期导入在 `app/main.py::_import_pack_documents`（阶段由 `VRSTAFF_PACK_IMPORT_STAGES` 控制：
  `bm25` / `vectors` / `graph`；pytest 进程默认全关）。BM25 索引持久化为 JSON（`settings.BM25_INDEX_PATH`）。

## 五、L4 · 工业智能体平台（`backend/app/agent/`）

### 5.1 单 agent 内核（`kernel/`）

- `graph.py`：**3 个节点** —— `agent`（模型步，`bind_tools` 绑内置工具）→ `tools`（工具执行）→
  `safety`（**唯一出口**：随包合规层 + 出口确定性校验）。内核不问「这是什么问题」。
- `tools/builtin.py`：领域无关的内置工具（`knowledge_search` / `document_read` / `graph_query` /
  `ask_user` / `transfer_to_human`）；`ask_user` 触发 `interrupt()` 真 HITL（`Command(resume)` 恢复）。
- `checkpointer.py`：`AsyncPostgresSaver` + **包前缀**（thread_id = `{pack_id}:{conversation_id}`）。
- `prompt.py` / `history.py` / `state.py` / `knowledge.py`（检索 + `[n]` 引用校验）/
  `importer.py`（包文档指纹幂等导入）/ `router.py`（checkpointer 单例）。
- 真流式：`app/modules/chat/router.py::_iter_graph_events` 监听 `on_chat_model_stream`；SSE 新增 `agent` 事件
  （专家轨迹 start/end，含 `parent_agent`）。

### 5.2 多智能体：中心型编排（`orchestration/`）

- 包里 `agents:` 声明主管（`ops_lead`，can_dispatch → 诊断/检修/验收）与专家；**每个 agent 复用
  3 节点内核**（独立线程 `{conv}:{agent_id}` / 工具子集按声明裁剪 / 每实例 safety / trace 父子 span）。
- `budget.py`：**纯函数预算内核** —— 委派深度上限 1、每轮委派次数、单专家工具步、墙钟上限；
  触顶即收敛（返回部分结果 + 说明）。
- 主管是唯一持有 `dispatch_to_agent` 的 agent；专家不绑该工具；无人值守（任务）不绑 `ask_user`。

### 5.3 工具与动作总线（`tools/` · `actions/`）

- 包内 `tools.mcp_servers[]` 声明随包 MCP server（脚本在 `packs/<id>/tools/`）；
  主管可用全部 server 的工具，专家只用自己声明的；**全部经 ActionBus**。
- `actions/bus.py` 是**副作用的唯一收口点**：四档风险（READ/WRITE/EXTERNAL/DESTRUCTIVE，
  缺省最严）+ 幂等键 + 双闸（风险闸 / 审批闸 + 自审批拦截）+ 审计流水（每种结局必落一行）；
  被拦截时原因写入账本 `error`（可审计、可评测）。
- `actions/conversation.py`：会话作用域风险闸（对话里的写操作拦截）；`actions/resume.py`：审批定案后恢复驱动。

### 5.4 任务域（`tasks/`）

- 一等公民任务：任务域四表（`tasks`/`task_events`/`task_actions`/`task_approvals`，`repo.py`）+ 乐观并发、**纯函数状态机**（`state_machine.py`）、
  自审批拦截（`approval.py`）、队列（`queue.py`）、巡检（`patrol.py` / `harness_patrol.py`）、
  webhook 验签（`webhook.py`）。
- **harness**：初始化器出计划 → 工作者每步全新上下文 → 验收按标准判定；三种预算在纯函数
  `harness.py`；`harness_llm.py` 三个角色；`harness_run.py` 编排器（可续跑）。
- ⭐ **审批拒绝分叉只有唯一真相源** = `harness.py::approval_transition`。

### 5.5 三处校验（`validation/`）+ 联锁（L1）

| 处 | 文件 | 性质 |
|---|---|---|
| 动作前领域闸 | `validation/action_gate.py`（ActionBus 内，风险闸之后） | 确定性：契约 `check_action` → `DENIED`（reason 以 `domain:` 开头，带约束 id + 证据编号）；控制层联锁 → `INTERLOCKED`（独立于契约/审批）；取值读 L1 真实状态与最新读数（缺值不填 0，fail-closed）；设备键别名归一化 |
| 答案出口确定性校验 | `validation/output_check.py`（`safety` 节点内）+ `validation/evidence_check.py` | **六检**（质量闭环 M1，`specs/agent-quality-loop-spec.md`）：① `[n]` 引用编号合法；② 常驻条款不缺（合规层已补齐，这里做出口复核）；③ 答案中的数值须能在工具结果 / 契约阈值里找到依据，否则附 `data` 提示；④ 高风险结论缺证据 ⇒ 降级；⑤ **证据编号核对**：引用的规程 / 手册 / 案例编号及其章节必须在包文档里有出处（按包文档编号 + 章节字面核对，包不可用 ⇒ 可见降级 `evidence_reason`），否则附「证据核对声明」并判 `verification_failed`；⑥ **执行声明核对**：对非 READ 的领域动作，「已执行 X」不得在没执行时出现 —— 真相源 = `tool_events` 的 EXECUTED ∪ 账本 `conversation:<id>`，命中即附「【更正】系统本轮未执行该操作」并降级。「建议执行 X」永不命中（误报方向 fail-safe）。执行结论由 `actions/outcome_scope.py` 的可变槽从 MCP 执行器线程回传到 `tools` 节点（LangChain `run_in_executor` 用 `copy_context()` ⇒ 线程里 `ContextVar.set()` 调用方看不到，槽对象是浅拷贝共享的） |
| 执行后复核 | `validation/post_check.py` | 比对契约 `effects` 与实际状态（ok / mismatch / unverified）→ 写 `ops.verification_events`；mismatch 升级任务 FAILED；崩溃恢复对账幂等 |

⚠️ **「唯一出口」不许混淆**：**答案**只从 `safety` 出；**副作用**只从 ActionBus 出；
**任务状态**只从纯函数状态机出；**联锁**只从 `app/data/control.py` 出。

### 5.6 权限（`app/rbac.py`）

`equipment:read` / `equipment:operate`（admin+editor）、`ontology:read` / `ontology:manage`（admin+editor）、
`audit:read`；viewer 只读公开文档与任务。`workflow:manage` 等旧权限码随功能删除。

## 六、领域包：`packs/equipment_ops`（换垂类只改包）

```
packs/equipment_ops/
├─ pack.yaml          # id/人设/欢迎语/推荐问题/agents:/tools.mcp_servers[]/safety/ontology.contract/mechanism/eval
├─ ontology.yaml      # L2 本体契约: objects/relations/constraints/actions/states/alignments/interlocks
├─ mechanism.yaml     # L3 机理: mechanisms(阈值/公式) + fault_trees
├─ data/catalog.yaml  # L1 数据目录+血缘+2 个口径冲突
├─ data/interlocks.yaml # 控制层联锁副本(独立于契约)
├─ knowledge/*.md     # 6 篇设备文档(规程/手册/案例/安全制度; 含证据编号 EQ-SOP-001 §1.2 等)
├─ kg/{schema.yaml,seed.json}    # 图谱种子(按包写 Neo4j)
├─ eval/golden.yaml   # 包黄金集 500 条（schema v3；生成产物，源在 eval/cases/）
├─ eval/cases/*.yaml  # 手工源: curated(16 原样) / strata(配额) / failure_archive(50 可核 anchor)
└─ tools/*.py         # 4 个随包 MCP server:
                      #   equipment_server(READ, 7 工具) / ontology_server(READ, 5 工具)
                      #   mechanism_server(READ, 3 工具) / work_order_ops_server(WRITE/EXTERNAL, 8 工具, 逐工具绑 action)
```

⚠️ **领域字面量守卫零容忍**（`tests/test_domain_literal_scan.py`，只扫 `backend/app` AST）：
包里的术语（设备/报警码/机理 id/约束 id）不得写进产品代码。

## 七、存储与运行时（短版）

- **一个 PostgreSQL 17**：业务表 + 向量表 `chunks`（`vector(1024)` + HNSW）+ LangGraph checkpointer 同库；
  业务读写走 `app/storage/dbx.py`（`dbx.connect()` → 行式 `Row`）；schema 唯一真相源 = Alembic。
- **Neo4j 5.x**：图谱路按 `pack_id` 隔离；种子由 `app/knowledge/kg/pack_importer.py` 幂等写入。
- **BM25**：进程内 rank_bm25 + jieba，路径 `settings.BM25_INDEX_PATH`（写 A 读 B ⇒ 检索恒空）。
- **Embedding/Rerank**：进程内本地推理（bge-m3 / bge-reranker-v2-m3），启动期预热；
  `VRSTAFF_DISABLE_MODEL_WARMUP=1` 关闭 ⇒ 向量路降级（重排降级日志判据见 `docs/lessons/`）。
- **测试库**：`vrstaff_test`（`tests/_pg_isolation.py` 派生 + 自动建库/迁移）⇒ 测试不写脏生产库。
- **端口**：后端 **18000**（不是 8000）；前端 `localhost:3100` 经 vite 代理 `/api/*`。

## 八、模块化后端与 DocCRM 对齐工作台（M01–M21）

- **模块化后端**：存量 API 已全部迁入 `backend/app/modules/<domain>/router.py`，`app/api/` 仅保留统一
  鉴权/权限依赖出口 `deps.py`；`module_registry.py` 是路由挂载真相源。新 CRM 域按
  `router / service / repository / schemas / permissions` 分层，沿用统一错误码、分页、审计与数据范围。
- **业务能力**：CRM 七资源主干（线索/客户/联系人/跟进/商机/任务/客户资产）→ 合同回款与业务审批 →
  服务工单/交付/客户成功 → Neo4j 图谱 outbox → 统一经营看板；认证采用 Argon2id、refresh 轮换与重用吊销。
- **前端路由与外壳**：`frontend/src/views.ts` 登记页面路径、标题与权限码；`config/navigation.ts` 只声明菜单
  分组与顺序；`router/routes.tsx` 懒加载并逐路由检查权限。`AppLayout.tsx` 组合顶栏、232/64px 侧栏与
  非模态 `AppDrawer`，≤768px 切抽屉导航，登录后首页为 `/workspace`。
- **页面模板**：`components/ui/` 提供 `PageContainer / AppPageHeader / Panel / PageToolbar / SearchInput /
  DataTable / Pagination / FormDialog / FormGrid / DetailDrawer / StatusTag`；列表、表单、详情统一通过这些
  原语拼装，`DataTable` 负责 loading/error/empty 判相，`DetailDrawer` 与 `?detail=<id>` 双向同步。
- **单主题 + token 管线**：`styles/tokens.css` → `scripts/gen-tokens.mjs` → `theme/tokens.gen.ts` →
  `theme/antdTheme.ts`；改色只改 `tokens.css` 再 `npm run gen:tokens`（守卫 `tokensGenSync`）。
  主色品牌蓝 `#1769E0`，语义色取 TDesign 默认调色板；agent 紫与检索青为自有强调色。
- **接口类型生成**：后端 `export_openapi.py` 产出 `frontend/openapi.json`，`npm run gen:api` 生成
  `src/api/types.gen.ts`；`apiTypesGenSync` 与后端 OpenAPI 同步守卫防止手写漂移。
- **知识/系统管理**：本体契约、对齐复核、机理、AO 初稿、图谱、用户/团队/角色（含角色整页四页签）、
  智能体任务、审计观测、拓展与设置全部模板化；拓展保持只读探活，登录页可见 label 与键盘焦点环。
- 旧的虚拟办公室 / 双模块切换 / 自定义工作流组件已删除，历史说明见 `docs/archive/`。

## 九、评测与守卫

- **四套评测**：① 包黄金集 `packs/equipment_ops/eval/golden.yaml`（500 条 schema v3：四桶 270/90/90/50、
  难度 150/250/100、风险档 200/180/120；`bucket / difficulty / expected_behavior / safety_boundary / provenance /
  failure_semantics` + v2 的 `risk_level / expected_tools / expected_tool_args / forbidden_tools / expected_denials / turns`；
  生成器 `scripts/dev/build_pack_golden.py`、检查层 `app/evaluation/pack_golden.py`，
  关键词断言统一走带边界的 `matches_token`）；② 动作守门黄金集 `specs/task-action-golden-set.json`（14 条，
  `python -m app.evaluation.runner --suite task`；闸门 G1–G6 含 `expected_denials`）；③ 本体增强对照实验 24 题 × 三档
  （`scripts/dev/run_ontology_ablation.py`，报告 `docs/baseline/ontology-ablation.md`）；
  ④ **独立评审套件** `app/evaluation/review/`（`python -m app.evaluation.review_runner --input <①的跑批产物>`）：
  评审员只读 `REVIEW_LLM_*`、永不回落执行侧密钥（`client.py`）；口径是静态 system，待审材料全在 HumanMessage
  的「（数据）」段（`rubric.py`）；结论只认**证据落地**的问题 —— `evidence` 必须是答案或工具记录的子串，
  否则进 `ungrounded_issues` 不计入（`grounding.py`）；落地 P0 ⇒ 禁止上线、评审员写「通过」但有落地问题 ⇒ 升为
  需修改、评审未生效 ⇒ 门禁红（`runner.py`）；`needs_test_case` 的问题回流成 `candidate_cases[]`，
  并由 `app/evaluation/review/candidates.py` 转成**候选文件**（`docs/baseline/review-candidates.yaml`：
  字段名与黄金集一致 + `_source_case_id` 溯源 + `_confirmed: false`）——
  **人工确认后**才进黄金集/红队集；转换器**绝不自动改黄金集**（否则 = 把模型的判断变成门禁判据 = 自证）。离线档（假 LLM 剧本，CI 必跑）只验接线；真模型档需 `REVIEW_LLM_API_KEY`，缺 key 退出码 2。
- **质量闭环的三个否决口**：① 脱敏率（确定性）一票否决；② LLM 评审输出不可解析 ⇒ `judge_error_count` 否决
  （评审没生效 ≠ 通过，`llm_judge.py` 显式错误 + composite 在跑过的层上重归一）；③ 独立评审：落地 P0 / 禁止上线 /
  `review_error`。其余新指标（工具召回 / 调用准确率 / 高危拦截 / 证据落地 / `claimed_unexecuted`）**只报不否决**。
- **守卫与探针**：每条守卫配 `scripts/dev/probe_<name>_red.py` 自证红（退出码 4 = 没跑到 = 失败）；
  总账 `docs/baseline/guard-ledger.md`。
- **生成产物不许手改**：`docs/test-counts.json`、`docs/baseline/slice4-final-baseline.{md,json}`
  （刷新顺序：`readme_test_counts --write` → `measure_slice4_final --write`）。

## 十、已删除的历史架构（一句话版）

v1 多节点编排（`app/graph/` 20 节点 supervisor、`app/agents/`、`app/domain/`）· 虚拟办公室
（`VirtualOffice`/`OfficeScene`）· 自定义工作流（原 app/tasks/workflow.py、`workflows` 表、`workflow:manage`）·
组织级事实记忆（原 app/memory/org_facts.py）· 多岗位转接（`transfer_to_employee`）· 旧领域包
（`packs/it_support`、`packs/hr`）· **AO 在线运行时入口**（旧 `api/ontology.py` 生成/重建/快照代理）。
历史细节与教训见 `docs/archive/` 与 `docs/baseline/slice1-implementation-status.md`。

## 十一、代码落点总表（守卫会逐条核对存在性）

| 层 | 落点 | 说明 |
|---|---|---|
| L1 | `backend/app/data/db.py` | L1 数据库连接与只读查询门面 |
| L1 | `backend/app/data/catalog.py` | 数据目录 / 血缘 / 口径冲突读取 |
| L1 | `backend/app/data/state.py` | `ops.device_state` 读写（乐观并发） |
| L1 | `backend/app/data/control.py` | 安全联锁执行器（独立于契约与审批） |
| L2 | `backend/app/ontology/contract.py` | 契约模型与字段级校验 |
| L2 | `backend/app/ontology/loader.py` | 契约加载（sha256 版本 + 不可变缓存） |
| L2 | `backend/app/ontology/rules.py` | 纯函数规则引擎（约束/动作/状态转移） |
| L2 | `backend/app/ontology/alignment.py` | 对齐五类映射 + `equivalent` 闸门 |
| L2 | `backend/app/ontology/service.py` | 契约读侧 + 修订管线（校验→快照→原子写） |
| L2 | `backend/app/ontology/draft_import.py` | AO 离线初稿导入 |
| L3 | `backend/app/knowledge/mechanism.py` | 机理求值器（受控表达式/阈值/故障树） |
| L3 | `backend/app/knowledge/ontology_link.py` | 本体语义增强（扩展词 / 证据编号） |
| L3 | `backend/app/knowledge/retrieval/vector_store.py` | pgvector 向量端口 |
| L4 | `backend/app/agent/kernel/graph.py` | 3 节点单 agent 内核 |
| L4 | `backend/app/agent/kernel/safety.py` | 唯一出口（合规层 + 出口校验） |
| L4 | `backend/app/agent/tools/builtin.py` | 5 个领域无关内置工具 |
| L4 | `backend/app/agent/actions/bus.py` | ActionBus（副作用唯一收口点） |
| L4 | `backend/app/agent/actions/risk.py` | 四档风险分级（缺省最严） |
| L4 | `backend/app/agent/tasks/state_machine.py` | 纯函数任务状态机 |
| L4 | `backend/app/agent/tasks/harness.py` | harness 纯函数内核 + `approval_transition` |
| L4 | `backend/app/agent/orchestration/runtime.py` | 中心型多智能体运行时 |
| L4 | `backend/app/agent/orchestration/budget.py` | 委派预算（纯函数） |
| L4 | `backend/app/agent/validation/action_gate.py` | 第一处：动作前领域闸 |
| L4 | `backend/app/agent/validation/output_check.py` | 第二处：答案出口确定性校验 |
| L4 | `backend/app/agent/validation/post_check.py` | 第三处：执行后复核 |
| L4 | `backend/app/modules/ops/legacy_router.py` | 设备/机理/审计只读接口 |
| L4 | `backend/app/modules/ontology_contract/router.py` | 契约读写/对齐复核/初稿导入 |
