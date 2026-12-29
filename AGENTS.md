# VRstaff — 工业设备运维智能体（四层地基）

> 本文件只讲**当前为真的架构、不变量、常用命令与接手指南**。
> 为什么是这个架构 → `docs/architecture.md`；沉淀的判据与工艺 → `docs/lessons/`；
> 已删除的历史架构 → `docs/archive/`；**实施台账（每个切片做了什么、什么还没验）→
> `docs/baseline/slice1-implementation-status.md`**。
> ⛔ 本文件**只留现状**，历史叙述一律在台账里 —— 交接时别在这里读历史。

## 当前状态

- ✅ **四层架构重构 S1–S6 已实施**：单进程四层（L1 `app/data` / L2 `app/ontology` /
  L3 `app/knowledge` / L4 `app/agent`）+ 单一领域包 `packs/equipment_ops`（设备运维与故障处置）。
- ✅ **S1** L1：迁移 `0004_equipment_ops.py`（`eam`/`scada`/`work_order`/`ops` 四个 schema）+
  种子 `scripts/seed_equipment_ops.py`（2 个口径冲突：K vs ℃、`M-*` vs `EQ-*`）+ 数据目录 +
  安全联锁 `app/data/control.py`。
- ✅ **S2** L2：契约 `packs/equipment_ops/ontology.yaml` + 规则引擎/对齐/服务/快照/AO 离线初稿导入；
  契约写接口 + 对齐复核；错误映射 422/409/503/502。
- ✅ **S3** L3：机理 `mechanism.yaml` + 纯函数求值器 `app/knowledge/mechanism.py` + 本体语义增强
  `ontology_link.py` + 包黄金集 500 条（`eval/golden.yaml`；schema v3 带 `bucket / difficulty / expected_behavior / safety_boundary / provenance / failure_semantics`，v2 已有 `risk_level / expected_tools / expected_denials / turns` 可选字段；由 `scripts/dev/build_pack_golden.py` 从 `eval/cases/{curated,strata,failure_archive}.yaml` 编译，`--check` 守字节一致）。
- ✅ **S4** L4：`app/agent/` 重组（kernel/tools/actions/tasks/orchestration/validation）+ 中心型多智能体
  （`agents:`：主管 `ops_lead` + 诊断/检修/验收专家）+ 三处校验 + RBAC 新权限码。
- ✅ **S5** 前端全量重构为**工业运维工作台**（单模块 IA、8 个页面 + 抽屉、design-taste 流程）；
  浏览器级 e2e 16 条全绿（`frontend/e2e/*.spec.ts`）。
- ✅ **S6**：动作守门黄金集 v2.0（14 条，`--suite task` 通过）；本体增强对照实验 24 题 × 三档离线档可复跑
  （`docs/baseline/ontology-ablation.md`，**真模型档未运行 = 未验证**）；清账 + 文档 + 台账。
- ✅ **DocCRM 对齐重构 M01–M21 已实施**：模块化后端（`app/modules/<domain>/`、`app/api/` 仅余依赖出口）、
  CRM 主干/审批/财务/客户运营/图谱出箱/经营看板、Argon2id+refresh 轮换、知识与系统管理全页模板化、
  页面模板原语与 OpenAPI→TS 生成管线。实施与逐轮证据见 `specs/doccrm-alignment-refactor-spec.md` §十三。
- ✅ **质量闭环 M1–M5 已实施**（`specs/agent-quality-loop-spec.md`，§10 是与规约的出入记录）：
  出口校验由三检扩为**六检**（证据编号核对 `evidence_check.py` + 执行声明核对，侧车 `actions/outcome_scope.py`）、
  注入端到端守卫（真实内核 + real MCP）、`llm_judge` 解析失败显式记账并否决、反馈持久化
  （`feedback_events` + `POST/GET /api/feedback`，Alembic `0007`）、黄金集 schema v2
  （`risk_level / expected_tools / expected_denials / turns`）、指标 `tool_recall / tool_call_accuracy /
  high_risk_interception / evidence_grounding / claimed_unexecuted`（只报不否决）、
  **独立评审套件**（`app/evaluation/review/`：评审员只读 `REVIEW_LLM_*` 永不回落执行侧密钥、
  结论只认证据落地的问题、`needs_test_case` 回流成候选用例）。每条新守卫都配了自证红探针。
- ✅ **黄金集 500 条扩充（schema v3）已实施**（`specs/golden-set-expansion-spec.md`）：四桶
  `production 270 / long_tail 90 / safety 90 / failure_replay 50`、难度 `150/250/100`、风险档 `200/180/120`、
  每条带 `bucket / difficulty / expected_behavior / provenance`；`failure_replay` 50 条带可核 anchor 的
  `failure_semantics`（golden-real 失败检查 25 + review-real 落地 issue 11 + 台账原文锚点 14，绝不编造）；
  `eval/golden.yaml` 是 `scripts/dev/build_pack_golden.py` 的**生成产物**（源在 `eval/cases/`，`--check` 守字节）；
  CI 跑 `run_pack_golden.py --mode offline --ci-sample 150` 分层确定性子集（产物 `meta.selection`）。
- ⛔ **未验证的**（**skip ≠ 通过**）：
  - 真模型档 500 条黄金集**未跑**（无 key/成本；`slice1-pack-golden-real.json` 仍是 16 条旧集口径 5/16 的基线）；
    CI 只跑 150 条分层子集的离线档（假 LLM，接线验证、内容不作结论），完整 500 条离线档本地手动跑。
  - 真模型档 2026-12-28 已用真实端点跑过一轮（`backend/.env` 执行侧 `qwen3.5:2b-q4_K_M`、评审侧 `qwen3.5:4b`，
    `LLM_REASONING_EFFORT=none`；详见台账「真模型档回归」）：
    真模型黄金集 **跑完**（16 条旧集口径；门禁通过，composite 0.7676，5/16 通过，新指标基线在 `slice1-pack-golden-real.json`）；
    独立评审 `--mode real` **跑完但门禁红**（4B 评审员 11/16 unparseable、4 禁止上线、1 通过 ⇒ 不构成内容结论）；
    本体对照**真模型档仍被端点上下文限制阻塞**（T2 24558 字符 > 端点 ~4k tokens 上限 ⇒ 400）；
    真模型 e2e 冒烟**失败**（先修了测试陈旧：`PACK_YAML` 指向已删除的 `packs/it_support` → 按 `VRSTAFF_DOMAIN_PACK` 解析；
    重跑仍 6 failed / 4 passed：chat 流式 400「prompt is longer than the context length」→ 熔断 ⇒ 同样被 4k 上下文阻塞）。
  - 向量检索路在本机降级（`.run/vrstaff-data/models` 为空 + `VRSTAFF_DISABLE_MODEL_WARMUP=1`）⇒ 评测数字是词法路口径；
  - design-taste `gate.mjs` 终态 `GATE: OPEN 3`：登录页的 `no-visual / empty-area / h1 与容器左线差 77px` 仍未解决；
    `frontend/.taste-skill/waivers.json` 共 4 条（vendor focus reset ×2、SPA `#root`、登录后 SPA 不装营销 moment）；检查器不覆盖工作台内页；
  - 浏览器级 e2e 已覆盖 M10 13 路由与核心业务闭环，但全量最终复跑结果以 M21 台账为准；
  - 墙矩阵变异（`ci_budget_measurements.json`）仍为旧基线，仅 `ci_timeout_budget.py check` 绿。
- ⚠️ **测试数字是生成产物**：`docs/test-counts.json` + `docs/baseline/slice4-final-baseline.{md,json}`
  ⇒ 精确条数**别手写**（刷新命令见「常用命令」）。下界写法：**3800+ 条后端测试**、**800+ 条前端测试**。

## 文档地图

| 想知道什么 | 去哪读 |
|---|---|
| 为什么是这个架构、每层落点 | `docs/architecture.md` |
| 每个切片做了什么、什么还没验 | `docs/baseline/slice1-implementation-status.md` |
| 守卫与自证红探针总账 | `docs/baseline/guard-ledger.md` |
| 本体增强对照实验（24 题 × 三档） | `docs/baseline/ontology-ablation.md` |
| 沉淀的判据与工艺 | `docs/lessons/`（`engineering-discipline.md` / `guard-and-mutation-craft.md`） |
| 已删除的历史架构 | `docs/archive/` |
| E2E 测试口径 | `docs/e2e-testing.md` |
| 架构决策记录（单 agent 内核 / 领域包契约 / 检索范围必须显式 …） | `docs/adr/` |
| 领域词汇（术语表 + 已删除的旧词，别再用） | `CONTEXT.md` |
| 代码风格 / Commit 规范 / 测试档位怎么选 | `CONTRIBUTING.md` |
| ⭐ DocCRM 对齐重构规约（后台式工作台 / CRM 客户经营 / 模块化后端；能力地图、模块章节、实施进度） | `specs/doccrm-alignment-refactor-spec.md` |
| ⭐ 质量闭环规约（出口六检 / 注入守卫 / 黄金集 v2 / 独立评审套件；§8 未验证项、§10 实施出入记录） | `specs/agent-quality-loop-spec.md` |
| ⭐ 黄金集 500 条扩充规约（四桶配额 / schema v3 / 确定性生成器 / 失败回放如实规则 / CI 分层子集） | `specs/golden-set-expansion-spec.md` |

## 项目概述

**单 agent 内核 + 中心型多智能体 + 声明式领域包 + 三处确定性校验**：
一次问答 = `agent`（模型步，`bind_tools` 绑内置工具）→ `tools`（工具执行）→ `safety`
（**唯一出口**：随包合规层 + 出口确定性校验）。主管 `ops_lead` 可经 `dispatch_to_agent` 委派专家
（诊断 / 检修 / 验收，深度上限 1，各自复用 3 节点内核）。
检索是**向量 + BM25 + 知识图谱**（RRF 融合 → 重排）+ **机理规则确定性求值**（阈值 / 受控表达式 / 故障树）
+ **本体语义增强**（确定性解析约束/对齐/证据编号）。
**所有副作用经 ActionBus**（四档风险 + 幂等 + 审批闸 + 动作前领域闸 + 联锁）；执行后复核写
`ops.verification_events`。多轮记忆由 AsyncPostgresSaver 承载（thread_id = `{pack_id}:{conversation_id}`）。
⚠️ 典型问答 LLM 调用预算 = 2 次，前提是语料已进索引；检索恒空时模型会反复换词，打满工具步上限。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）+ 动作守门黄金集 task-action-golden-set.json
├── design/           # SDD 设计（架构/图谱Schema/API）
├── docs/
│   ├── architecture.md   # ⭐ 四层地基：为什么是这个架构 + 每层代码落点
│   ├── lessons/          # ⭐ 沉淀的判据与工艺（guard-and-mutation-craft / engineering-discipline）
│   ├── archive/          # ⭐ 已删除历史（v1 编排 / 虚拟办公室 / 工作流 / AO 在线入口）
│   ├── baseline/         # ⭐ 实施台账（slice1-implementation-status.md）+ guard-ledger.md
│   │                     #   + ontology-ablation.md / ontology-ablation-offline.json
│   ├── learning/         # 术语表 + 面试采分点速查
│   └── e2e-testing.md    # E2E 测试口径
├── deliverables/     # 已提交的工程保障产物
├── packs/            # ⭐ 领域包（只保留 equipment_ops/）: pack.yaml / ontology.yaml / mechanism.yaml
│                     #   / data/{catalog,interlocks}.yaml / knowledge/ / kg/ / eval/ / tools/
├── backend/
│   ├── app/
│   │   ├── data/       # ⭐ L1 工业数据库: db / catalog(数据目录+血缘+冲突) / state(设备状态) / control(安全联锁)
│   │   ├── ontology/   # ⭐ L2 工业本体: contract / loader / rules(纯函数规则引擎) / alignment(对齐闸门)
│   │   │               #   / service(修订+快照) / snapshots / draft_import(AO 离线初稿) / client(AO HTTP 传输层)
│   │   ├── knowledge/  # ⭐ L3 工业知识库: ingestion/chunking/kg/retrieval + mechanism(机理求值)
│   │   │               #   + ontology_link(本体语义增强)
│   │   ├── agent/      # ⭐ L4 工业智能体平台:
│   │   │   ├── kernel/       # 3 节点内核: graph.py(agent/tools/safety) / state.py / safety.py / knowledge.py
│   │   │   │                 #   / prompt.py / history.py / checkpointer.py / importer.py / router.py / graph_tool.py
│   │   │   ├── tools/        # builtin(5 内置工具) / pack_tools / toolbinding / tool_guard / mcp_client / custom_api_client
│   │   │   ├── actions/      # bus(副作用唯一收口) / risk(四档+缺省最严) / conversation / resume / task
│   │   │   │                 #   / outcome_scope(执行结论侧车: 工具线程 → tools 节点)
│   │   │   ├── tasks/        # repo(四表+乐观并发) / state_machine / approval / queue / harness* / patrol / webhook
│   │   │   │                 #   / task_context / display / watchdog
│   │   │   ├── orchestration/# runtime(多智能体运行时) / budget(纯函数预算内核)
│   │   │   └── validation/   # 三处校验: action_gate(动作前) / output_check(出口六检) / post_check(执行后复核)
│   │   │                     #   / evidence_check(证据编号必须在包里有出处)
│   │   ├── packs/      # 领域包运行时: models / loader(字段级校验) / runtime / redaction / storage / docindex
│   │   ├── storage/    # PG 存储层: pool/tx/ports/dbx/errors/loop
│   │   ├── modules/    # 业务模块路由：chat(SSE) / tasks / ontology_contract / ops / documents / graph
│   │   │               #   / extensions(只读) / admin / dashboard / traces / settings / profile / auth / conversation / feedback
│   │   │               #   / crm / approvals / rbac / logging / notifications / graph_sync / workspace
│   │   ├── api/        # 仅 deps.py（统一鉴权/权限依赖出口）
│   │   ├── observability/ # 自建 trace: TraceCallbackHandler + agent_traces 表
│   │   ├── auth/ ├── permissions/ ├── rbac.py
│   │   ├── evaluation/ # 评估层: runner / action_guards(+G6 expected_denials) / pack_golden / task_metrics
│   │   │                #   / trace(工具调用↔账本) / review_runner + review/(独立评审: rubric / client / grounding / runner)
│   │   ├── learn/      # L1-L5 教学模块（l5_typed_judgment/_impl/ 是判定层的自足副本）
│   │   └── utils/      # LLM 封装 + 嵌入/重排客户端 + 脱敏 + logging_config + resilience.py
│   ├── alembic/       # ⭐ schema 唯一真相源（0004_equipment_ops.py 建四个 L1 schema）
│   ├── scripts/dev/   # 诊断探针 + run_pack_golden.py + run_ontology_ablation.py + fake_llm_server.py
│   ├── scripts/seed_equipment_ops.py  # L1 种子（幂等）
│   ├── tests/         # 单元/集成/守卫测试（⭐ 新守卫必须配 probe_*_red.py 自证红）
│   └── tests_e2e/     # E2E 真实进程测试（独立 uvicorn 子进程 + 真实 HTTP）
├── frontend/
│   ├── src/     # React 18 + Ant Design 5 + @ant-design/x + Zustand + TS + Vite
│   │            #   ⭐ 页面登记 src/views.ts + 菜单 config/navigation.ts + router/routes.tsx；layouts/AppLayout.tsx
│   ├── e2e/     # ⭐ 浏览器级回归（Playwright: 真实浏览器 + 隔离后端 + 假 LLM）
│   └── tests/   # vitest 单测 + 守卫
├── vendor/           # ⭐ vendor/auto-ontology/ = NVIDIA AO 源码快照（旁路部署用；vendored 代码，VRstaff 逻辑别写在这）
├── docker/           # docker-compose.yml（服务只有 neo4j / postgres / backend / frontend；凭据读 docker/.env）+ ontology/
├── start.sh          # 一键启动脚本（真实逻辑在此，需 Git Bash）
├── start.bat         # Windows 入口（包装 start.sh；必须保持纯 ASCII，守卫 test_script_encoding_guard.py）
├── Makefile          # 常用命令封装（make help 查看全部）
└── pyproject.toml    # ruff（line-length 100, py311）+ pytest 共享配置
```

⚠️ **已退役的遗留物**：切片 5 起 Milvus / SQLite 已退役（业务库 + 向量 + checkpointer 全在 PostgreSQL 17 + pgvector），
Infinity 也不在 compose 里。`docker/milvus/`、`ops/milvus_*`、`data/conversations.db`
等残留已于 2026-12-27 清理（历史记录仍留在 `CHANGELOG.md` 与 `deliverables/`，不要照着它们改）；
依赖定义以 `docker/docker-compose.yml` 为准（Neo4j / PostgreSQL / backend / frontend），Makefile help 已同步。

## 常用命令

```bash
./start.sh                    # 启动全部（Neo4j → PostgreSQL → 模型下载(首次) → 迁移 → seed → 后端 + 前端）
./start.sh stop / status / logs backend / seed
./start.sh ontology           # AO（Auto Ontology）旁路部署 —— 不在默认启动里，运行时只读契约不连 AO

make test                     # 全部测试（pytest tests/ 全量 = L0 + L1-L5）
make test-l0                  # 只跑 L0 回归（排除 learn_l1–l5）；make test-learn = 只跑 L1-L5 学习测试
make test-safe                # 全量拆 4 个进程顺序跑（内存吃紧时用）
make lint / make format       # ruff 检查 / 自动格式化（⚠️ make lint 只扫 app/ tests/，CI 还扫 scripts/）
make mypy                     # 后端类型检查（files=app/，排除 app/learn/；CI 多带 --no-warn-unused-ignores）
make audit-docs               # 审计 L1-L5 模块注释规范（CI 硬门禁）

cd backend && python -m app.main            # 手动后端（端口 18000）
cd frontend && npm run dev                  # 手动前端
cd frontend && npm test                     # vitest 全量
cd frontend && npm run build                # tsc + vite build（含 gen:tokens）
cd frontend && npm run typecheck            # 两套 tsconfig：src + e2e/tests（make lint-frontend 只查 src）
                                            # ⚠️ 项目未配 eslint，别改回 npm run lint

# L1 种子（幂等；开发库灌 12 设备 / 24 测点 / 读数 / 报警 / 工单 / 巡检）
cd backend && python scripts/seed_equipment_ops.py

# 评估（套件名只有两个：黄金集(默认) 与 动作守门）
cd backend && python -m app.evaluation.runner --dry-run
cd backend && python -m app.evaluation.runner --suite task      # 动作守门黄金集 14 条（秒级）
cd backend && python -m app.evaluation.runner --deterministic-only

# ⭐ 独立评审套件（质量闭环 M4）：评审**跑批产物**里的每条回答；退出码 0 通过 / 1 门禁红 / 2 拒绝运行
cd backend && python -m app.evaluation.review_runner --mode offline \
    --input ../docs/baseline/slice1-pack-golden-offline.json     # 离线档：假 LLM 剧本，只验接线
cd backend && python -m app.evaluation.review_runner --mode real --input <真模型档产物.json>
    # 真模型档需 REVIEW_LLM_PROVIDER + REVIEW_LLM_API_KEY（永不回落 LLM_API_KEY）；缺 key 退出码 2、不写假数
    # 顺带产出 docs/baseline/review-candidates.yaml（候选用例，_confirmed: false ⇒ 人工确认后才进黄金集）

# 包黄金集（500 条 schema v3）：离线档 / CI 分层子集 / 真模型档（需 key，慢 ⇒ 分片合并）
cd backend && python scripts/dev/run_pack_golden.py --mode offline
cd backend && python scripts/dev/run_pack_golden.py --mode offline --ci-sample 150 --out "$TMP/offline-150.json"
cd backend && python scripts/dev/run_pack_golden.py --mode real --offset 0 --limit 50 --out <s1.json>
cd backend && python scripts/dev/merge_pack_golden_slices.py --slices <s1.json> <s2.json> --out <总账.json>
# 黄金集重编译 / 字节一致守卫（生成产物不许手改；源在 packs/equipment_ops/eval/cases/）
cd backend && python scripts/dev/build_pack_golden.py
cd backend && python scripts/dev/build_pack_golden.py --check

# ⭐ 本体增强对照实验（24 题 × 三档；离线档可复跑，真模型档需 LLM_API_KEY，缺 key 退出码 2）
cd backend && python scripts/dev/run_ontology_ablation.py --mode offline
cd backend && python scripts/dev/run_ontology_ablation.py --mode real

# ⭐ 生成产物（**不许手改**，手写必红；顺序：先 test-counts/README，再基线标尺）
cd backend && python -m scripts.dev.readme_test_counts --write
cd backend && python -m scripts.dev.measure_slice4_final --write

# 守卫自证红探针（退出码 4 = 没跑到 ⇒ 算失败）
cd backend && python scripts/dev/probe_<name>_red.py
cd backend && python scripts/dev/ci_timeout_budget.py check

# 测试（anti-block 环境：LLM 指不可达回环 ⇒ 单测不会真打供应商）
LLM_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=0 LLM_TIMEOUT=10 pytest tests/
make test-e2e-offline          # 全量 e2e，llm 用例走假 LLM（CI 同款）
make test-e2e                  # 全量 e2e，走真实 LLM（需 key）
make test-browser-e2e          # 浏览器级回归（Playwright；本机建议分片跑，每片换端口）
make test-browser-e2e-safe     # 同上，分 3 片、每片换独立前后端端口
make test-e2e-fast             # e2e 里跳过依赖真实 LLM 的用例
cd frontend && E2E_BACKEND_PORT=19005 E2E_FRONTEND_PORT=13205 npx playwright test e2e/approvals.spec.ts --reporter=list

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，ModelScope）
cd backend && python scripts/download_models.py

# ⭐ CI 同款自检（.github/workflows/ci.yml；push / PR → master、dev 触发）—— 提交前按改动面挑着跑
cd backend && ruff check app/ tests/ scripts/ && python -m mypy --no-warn-unused-ignores
cd frontend && npx tsc --noEmit && npx tsc -p tsconfig.tests.json --noEmit && npx vitest run && npm run build
python backend/scripts/dev/scan_secrets.py     # 硬编码密钥扫描（扫的是 git 跟踪文件集合，含 deliverables/）
cd backend && python scripts/audit_learn_docs.py && python scripts/list_learn_demos.py --check
# CI 其余 job 跑的都是上面的命令：L0 与 learn 分开跑、golden --dry-run、包黄金集离线档、评审套件离线档、--suite task、e2e --offline-llm、playwright
# ⚠️ 只在「PR → master/dev」或手动触发才跑的 job：test-e2e-fullstack（Docker 起 PG+Neo4j）、test-guard-effectiveness（变异矩阵 3 片）
#    ⇒ 直接 push 到 master 会绕过这两道门禁。
```

## 架构边界

- **四层地基（依赖方向单向向下，守卫 `tests/test_layer_dependency_guard.py`）**：
  Frontend → API → **L4 `app/agent`** → **L3 `app/knowledge`** → **L2 `app/ontology`** → **L1 `app/data`** → Data（单 PG + Neo4j）。
  L1 不得向上 import；L2 只依赖 L1；L3 不 import `api/kernel/actions/tasks/agent`。
- **⭐ 单 agent 内核**（`backend/app/agent/kernel/graph.py`，内核图(3 节点)）：`agent`（模型步）→ `tools`（工具执行）→
  `safety`（**唯一出口**）。内核不问「这是什么问题」，只问「下一个工具要不要调」。
  - **内置工具**（`agent/tools/builtin.py`）：`knowledge_search` / `document_read` / `graph_query` /
    `ask_user` / `transfer_to_human`（5 个领域无关工具）。
  - ⚠️ **`safety` 是唯一出口**：任何答案都过随包合规层（常驻/条件条款/脱敏/保密/转人工）+ 出口确定性校验。
- **HITL**：`ask_user` 触发 `interrupt()` 挂图 → SSE `interrupt` → `Command(resume)` 恢复。
- **多轮记忆**：`AsyncPostgresSaver` + 包前缀（thread_id = `{pack_id}:{conversation_id}`）；
  同步 saver 在 `astream_events`/`ainvoke` 下 NotImplementedError ⇒ 生产入口一律 `await get_kernel_graph_async()`。
- **真流式**（`app/modules/chat/router.py::_iter_graph_events`）：`astream_events(v2)` 监听 `on_chat_model_stream`；
  SSE 新增 `agent` 事件（专家轨迹 start/end，含 `parent_agent`）；`interrupt` / `sources` / `token` 既有契约不变。
- **中心型多智能体**（`agent/orchestration/`）：包里 `agents:` 声明主管 `ops_lead`（can_dispatch →
  `diagnostician` / `maintenance_engineer` / `verifier`）与专家；每个 agent 复用 3 节点内核
  （独立线程 `{conv}:{agent_id}`、工具子集按声明裁剪、每实例 safety、trace 父子 span）；
  委派深度上限 1、预算触顶即收敛（`budget.py` 纯函数）；专家不绑 `dispatch_to_agent`；无人值守不绑 `ask_user`。
- **领域包**（`packs/equipment_ops`）：`pack.yaml` 声明 id / 人设 / 欢迎语 / 知识 / 安规 / `agents:` /
  `tools.mcp_servers[]` / `ontology.contract` / `mechanism` / `eval`；`app/packs/loader.py` 字段级校验（不一致 = 拒绝加载，**不降级**）。
  - 4 个随包 MCP server（`packs/equipment_ops/tools/`）：`equipment_server`（READ，7 工具）、
    `ontology_server`（READ，5 工具）、`mechanism_server`（READ，3 工具）、
    `work_order_ops_server`（写工具 8 个，逐个声明 `permission: equipment:operate` + `action: <action_id>`）。
  - 包文档启动期导入：`app/main.py::_import_pack_documents`（`VRSTAFF_PACK_IMPORT_STAGES` = `bm25`/`vectors`/`graph`/`tools`；
    生产默认四个全跑、pytest 进程默认全关、env 显式给了就以 env 为准 —— E2E 就是靠显式只要 `"bm25"`）。
  - 拓展页**只读 + 包驱动**：只有 `GET /api/extensions`、`GET /api/extensions/status`、`POST /api/extensions/{id}/test`。
- ⚠️ **四个「唯一出口」不许混淆**：**答案**只从 `safety` 出；**副作用**只从 ActionBus 出；
  **任务状态**只从纯函数状态机出；**安全联锁**只从 `app/data/control.py` 出（独立于契约与审批）。
  ⭐ **审批拒绝分叉只有一个真相源** = `app/agent/tasks/harness.py::approval_transition`。
- **三处校验**（`agent/validation/`）：`action_gate.py`（动作前领域闸：`DENIED` reason 带 `domain:` + 约束 id +
  证据编号；联锁 `INTERLOCKED`；取值读 L1 真值，缺值不填 0）+ `output_check.py`（**出口六检**：`[n]` 引用合法性 /
  常驻条款不缺 / 数值断言交叉核对 / 高风险结论带证据 / **证据编号必须在包里有出处**（`evidence_check.py`）/
  **「建议」不得说成「已执行」**（真相源 = ActionBus 结论 + 账本；命中即追加「【更正】未执行」并降级））+ `post_check.py`
  （执行后比对 `effects` 与实际状态 → `ops.verification_events`；mismatch 升级 FAILED；崩溃恢复对账幂等）。
- **L2 本体**：真相源 = 包内 `ontology.yaml`（版本 = sha256）；`rules.py` 纯函数（约束/动作/状态转移，
  缺值 fail-closed）；`alignment.py` 五类映射 + `equivalent` 闸门（未批准/低置信不得画等号；
  自动候选 0.92 × 0.8 = 0.736）；`service.py` 修订管线（校验→快照→原子写→刷新缓存）；
  `draft_import.py` 是 **AO 离线初稿导入**（运行时只读契约，不连 AO）。
- **L3 机理**：`mechanism.yaml` + `mechanism.py` 纯函数求值器（受控表达式，不是 Python eval；未知语法拒绝加载）；
  `ontology_link.py` 本体语义增强（扩展词只进 BM25，向量仍原问题；契约不可用 ⇒ 可见降级）。
- **L1 数据**：`data/catalog.py`（数据目录/血缘/冲突，来自包声明）+ `data/state.py`（`ops.device_state`
  带乐观并发 `updated_at`）+ `data/control.py`（联锁，独立读 `data/interlocks.yaml`）。
- ⚠️ **四个评测口径互不混**：① 包黄金集读包内 `eval/golden.yaml`（500 条 schema v3：四桶/难度/期望行为/安全边界/溯源/失败语义）；
  ② 动作守门读仓库级 `specs/task-action-golden-set.json`（14 条，闸门 G1–G6，G6=`expected_denials`）；
  ③ 本体增强对照实验 24 题 × T0/T1/T2（离线档=上下文门控桩，**不是模型能力结论**）；
  ④ **独立评审套件**读①的跑批产物（`python -m app.evaluation.review_runner --input …`）：
  评审员只读 `REVIEW_LLM_*`（永不回落 `LLM_API_KEY`），结论只认「证据落地」的问题，
  离线档 = 接线验证、真模型档 = 内容结论（需 `REVIEW_LLM_API_KEY`，缺 key 退出码 2 不写假数）。
  判据性质决定能否否决：脱敏率（确定性）一票否决；条款覆盖率/转人工落点（模型相关）只报不否决；分母 0 返回 `None`；
  ①的工具/拦截/证据落地指标**只报不否决**（真模型基线出来之前不设阈值）。
- ⚠️ **领域字面量守卫零容忍**（`tests/test_domain_literal_scan.py`，只扫 `backend/app` AST）：
  包术语（设备/报警码/机理 id/约束 id）不得写进产品代码。
- **可观测/溯源**：`observability/tracer.py` + `api/traces.py`（节点/LLM/工具 span 入 PG）；SSE `sources`。
- **前端**（DocCRM 对齐进行中；S1 外壳已接 URL 路由，`frontend/src/views.ts` 是页面路径与权限登记表）：
  - 分组与顺序住 `config/navigation.ts`；`router/routes.tsx` 懒加载页面、`PermissionRoute` 无权限回落地页；
    `layouts/AppLayout.tsx` 组合顶栏、232/64px 侧栏、内容与全局抽屉；窄屏侧栏走 Drawer，选页自动收起。
  - 当前落地页 `/ai`（S2 工作台交付后改 `/workspace`）；14 个存量页面各有 URL，`docs` / `graph` 已上页面，
    `AppDrawer` 保留设备详情、通知、检索配置与引用文档非模态抽屉；通知铃铛接现有待审批数据。
  - 旧 `ModuleRail` / `TopNav` / `MessageDock` / `shell.css` / pending-view 导航 store 已删除；
    演示数据 `DemoBadge` 角标（守卫 `demoBadgeGuard`）。
  - ⭐ **单主题 + token 管线**：`styles/tokens.css` → `scripts/gen-tokens.mjs` → `theme/tokens.gen.ts` →
    `theme/antdTheme.ts`；改色只改 `tokens.css` 再 `npm run gen:tokens`（守卫 `tokensGenSync`）。
    主色品牌蓝 `#1769E0`（DocCRM 对齐：页面底 `#F3F7FF` / Noto Sans SC / 圆角 5·9·16 / 字号 12·14·16·24·28；
    动作按钮 hover/active **加深**，`--brand-hover` 只作图形）；语义色 = TDesign 默认调色板（图形档 `--risk-*` /
    文字档 `--risk-*-text` = `--success/--warning/--danger`）；agent 紫 `#635B99`、检索青 `#379392` 是自有强调色。
    ⚠️ 断点只允许 `1350 / 900 / 768 / 480`；间距字面量只落刻度或 `EXCEPTIONS`；
    类名必须有规则且必须被用上（`breakpoints` / `uxv6SpacingGuard` / `orphanClassGuard` / `deadCssClassGuard`）。
  - design-taste 记录在 `frontend/.taste-skill/`（`build.done.json` / `history.json` / `layout-history.json` / `gate.json` /
    `waivers.json` 5 条上限）。

## 存储层与运行时数据根（短版）

- 本机现状：`backend/.env` 的 `VRSTAFF_DATA_DIR=/Users/wanghaibin/codePlace/vrstaff/.run/vrstaff-data`；
  `PG_DSN=postgresql://vrstaff:vrstaff@localhost:15432/vrstaff`；`VRSTAFF_DOMAIN_PACK=packs/equipment_ops`。
- ⭐ **一个 PostgreSQL 17**：业务表 + 向量表 `chunks`（`vector(1024)` + HNSW）+ LangGraph checkpointer 同库；
  **外加 L1 运维四 schema**（`eam` / `scada` / `work_order` / `ops`，由 `0004_equipment_ops.py` 建）。
  业务读写走 `app/storage/dbx.py`（`dbx.connect()` ⇒ 行式 `Row`）；**schema 唯一真相源 = Alembic**（`backend/alembic/`），
  业务模块里不许再有 DDL。
- 向量表定位键 `(pack_id, collection)`，端口 `app/knowledge/retrieval/vector_store.py`；
  checkpointer 包前缀在 `app/agent/kernel/checkpointer.py`；BM25 JSON 索引写 `settings.BM25_INDEX_PATH`（写 A 读 B ⇒ 检索恒空）。
- ⚠️ 测试连独立测试库 `vrstaff_test`（`tests/_pg_isolation.py` 派生 + 自动建库/迁移）⇒ 测试不写脏生产库。
- ⚠️ `dbx.IntegrityError` / `dbx.DBError` / `dbx.OperationalError` 必须在门面上真的存在（`except` 懒求值）。
- ⚠️ 模型只加载一次（启动期预热）；`VRSTAFF_DISABLE_MODEL_WARMUP=1` 关预热 ⇒ 向量路降级（**只降级不报错**）；
  降级必须看得见（重排降级日志「重排服务不可用, 保持 RRF 顺序」）；连接池必须跨 `app.*` 模块重置存活。
  - ⚠️ **预热必须在包文档导入之前启动**（`main.py::lifespan` 里的顺序）：嵌入接口在 `not_started` 态会被闸门拒绝、
    请求路径不许自己加载模型 ⇒ 向量导入线程先 `embedding_client.wait_for_preload()`（有界等一个加载预算）再导入。
    抢跑 = 向量导入**恒失败**、检索静默退化成只剩 BM25（`tests/test_model_warmup.py` 守着）。
  - pytest 进程内（`PYTEST_CURRENT_TEST`）预热、存量实体来源回填、包导入**都跳过** —— 否则每个 TestClient 都加载 ~4GB 模型 / 写脏生产数据根。
- ⚠️ 数据根 `VRSTAFF_DATA_DIR` 显式设置时是整棵派生路径的权威（`MODELS_DIR` / `BM25_INDEX_PATH` / `UPLOAD_DIR` /
  `WORKSPACE_DIR` 重算）。

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：LLM provider 无关（`LLM_PROVIDERS`），默认 **MiniMax-M3**
  （OpenAI 兼容端点，key 走 `LLM_API_KEY`）；本机当前 `LLM_API_KEY` 为空 ⇒ 真模型档一律标注**未验证**。
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474）；后端默认 `neo4j/password`，
  compose 的凭据读 `docker/.env` 的 `NEO4J_PASSWORD`（从 `docker/.env.example` 复制，不入 git）。
- PostgreSQL 17 + pgvector：容器 `vrstaff-postgres`，宿主端口 **15432**；迁移 `cd backend && python -m alembic upgrade head`。
- Embedding/Rerank：进程内本地推理（bge-m3 / bge-reranker-v2-m3，`settings.MODELS_DIR`）。
- ⭐ **后端端口是 18000，不是 8000**（`tests/test_backend_port_alignment.py` 守着；改 vite 代理要同步守卫）：
  按 8000 起后端 ⇒ 前端永远连不上而手工 curl 正常 ⇒ 会得出"修好了"的错误结论。
- 端到端验证走浏览器真实路径 `localhost:3100/api/*`（vite 代理），改完后端代码**必须重启 dev 后端**
  （判据：新接口 404 vs 老接口 401 = 旧进程）。
- ⚠️ Windows 上必须切 Selector 事件循环（`app/loop_policy.py::ensure_selector_loop_policy`，建循环之前调）。

## 排查线索（本机实测踩过的坑）

- 检索恒空 ⇒ 先查语料有没有进索引（`VRSTAFF_PACK_IMPORT_STAGES`），再查 BM25 索引路径是否写 A 读 B；
  **只有 BM25 命中、向量恒空** ⇒ 查启动期预热结论（`embedding_client.preload_state()`：`failed` / `skipped` / 模型目录为空）
  以及包文档向量导入有没有在预热结论前抢跑。
- 答案少条款 ⇒ 查包的 `safety.notices`；动作没落库 ⇒ 被会话作用域风险闸（`agent/actions/conversation.py`）或
  领域闸/联锁拦下（查 `task_actions.error` / 审计接口 `/api/audit/actions`）。
- 答案引用了**不存在的标准/规程编号或章节** ⇒ 查 `safety_checks.output_check.unknown_evidence`
  （`evidence_check.py` 按包文档编号 + 章节字面核对；失败在答案尾部追加「证据核对声明」并判 `verification_failed`）。
- 答案说「已执行」但账本里没有 ⇒ 查 `safety_checks.output_check.claimed_unexecuted`
  （真相源 = `tool_events` 的 EXECUTED ∪ 账本 `conversation:<id>`；侧车 `actions/outcome_scope.py` 跨执行器线程回传结论；
  命中在答案尾部追加「【更正】系统本轮未执行该操作」并判 `verification_failed`）。
- 评审产物里一堆问题但 `ungrounded_issues` 也多 ⇒ 评审员在编证据，落地过滤是对的；
  `review_error` 非空 ⇒ 评审未生效（解析/调用失败），**不是通过**，门禁会红。
- 评审 `--mode real` 退出码 2 ⇒ 没配 `REVIEW_LLM_PROVIDER` / `REVIEW_LLM_API_KEY`；
  **不要**为了跑通把 `LLM_API_KEY` 抄过去 —— `meta.independence=same_model` 会如实标成「自己给自己打分」。
- ⚠️ PG 布尔列不收 1/0；`substr(timestamptz, …)` 在 PG 不存在（用 `created_at::date` / `to_char`）；
  `PoolClosed: pool is already closed` ⇒ 关池前先 `close_checkpointer()`，换事件循环必须重建池。
- ⚠️ **后端全量测试可能挂在单测上**：`tests/actions/test_shell_server.py` 会真向 LLM 供应商发请求
  ⇒ 跑 `pytest tests/` 时用 anti-block 环境（`LLM_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=0 LLM_TIMEOUT=10`）。
- ⚠️ 同一台机器**别并发跑两个 pytest**：争抢 PG / Neo4j / stdio MCP 子进程与 CPU，症状是「CPU 几乎不动但任务不结束」（像卡死）。
- ⚠️ `tests/conftest.py` 的 `_reset_app_modules` 每用例前后清空 `sys.modules` 的 `app.*`
  ⇒ monkeypatch 模块级常量必须在测试体内从同一模块导入。
- ⚠️ 浏览器级「单会话整跑」在本机不可复现（Vite 中途静默消失 ⇒ 后续全红在 ECONNREFUSED）⇒ 分片跑，每片换隔离端口。
- ⚠️ 存储层换实现 ⇒ 变异成本变化 ⇒ CI 分片/超时也可能变：改完跑 `cd backend && python scripts/dev/ci_timeout_budget.py check`。

## 换领域时的 Checklist（按包换域，零产品代码改动）

1. 建包目录 `packs/<new_id>/`：`pack.yaml` + `knowledge/` + `ontology.yaml` + `mechanism.yaml` +
   `data/{catalog,interlocks}.yaml` + 可选 `kg/` / `eval/` / `tools/`
2. `pack.yaml`：`id` / `name` / `persona` / `welcome` / `knowledge` / `safety` / `ontology.contract` /
   `mechanism` / `eval` / `agents:`（主管 can_dispatch + 专家 handoff 白名单）/ `tools.mcp_servers[]`（每工具 risk/permission/action）
3. L2 契约 `ontology.yaml`：objects / relations / constraints（`when` + forbid/require + evidence）/ actions
   （risk/approval/preconditions/effects/tool）/ states / alignments / interlocks
4. L3 机理 `mechanism.yaml`：thresholds / formula（受控表达式） / fault_trees（含必需证据与动作 id）
5. L1 数据目录 `data/catalog.yaml`（sources/tables/fields/lineage/conflicts）+ `data/interlocks.yaml` + 种子脚本
6. 安规条款与关键词逐字写清（评估门禁按字面量检查条款覆盖率）
7. 评测：`eval/golden.yaml`（`expected_notices` / `must_not_include` / `expected_transfer_group` / `expected_redaction`）
8. 激活包：`VRSTAFF_DOMAIN_PACK=packs/<new_id>`（存储按包 id 隔离）
9. 零产品代码改动 ⇒ 守卫 `tests/test_domain_literal_scan.py` 守着

## L 层架构边界（L0-L5 学习路线）

- 项目有 **5 层渐进课程结构**（L1–L5；L0 工业基线为历史讲法），详见 `LEARN.md`。
- L1-L5：`backend/app/learn/l{1,2,3,4,5}_*/`，按 seams → RED → GREEN → REFACTOR 实施；每个 L 层可独立运行：
  `python -m app.learn.lN_xx_xxx`；测试在 `tests/learn_lN/`。
- L5：`l5_typed_judgment/_impl/` 是判定层的自足副本（不许反向 import 生产层）。
- 依赖关系：L4→L3、L3→L2/L1、L2→L1；L0 不得 import `app/learn/*`（限流熔断在中立的 `utils/resilience.py`）。
- 注释规范：新增模块顶部 docstring 含 模块名+作用+级别 / 对应 SPEC / 设计思路 / 抽象映射 / 运行方式。

## 技术栈

| 层级 | 技术 |
|---|---|
| LLM | provider 无关（minimax / deepseek / openai / anthropic）；默认 MiniMax-M3 |
| Embedding | BGE-M3，进程内本地推理 | Reranker | BGE-reranker-v2-m3，进程内 |
| 关键词检索 | BM25 (rank_bm25 + jieba) | 图谱 | Neo4j 5.x（按 pack_id 隔离） |
| Agent 编排 | LangGraph 1.x（3 节点单 agent 内核 + 中心型多智能体委派） |
| 数据库 | PostgreSQL 17 + pgvector（业务表 + 向量表 + checkpointer + L1 四 schema） |
| 后端 | Python 3.11 + FastAPI ｜ 前端 | React 18 + Ant Design 5 + Zustand + TS + Vite |
| 评测 | 包黄金集 + 动作守门黄金集 + 本体增强对照实验（24 题 × 三档） |
