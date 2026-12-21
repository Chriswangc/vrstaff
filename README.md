<div align="center">

# VRstaff

**工业设备运维智能体** · 四层地基（工业数据库 / 工业本体 / 工业知识库 / 工业智能体平台）+ 声明式领域包

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![LangGraph 1.x](https://img.shields.io/badge/langgraph-1.x-00C4B3.svg)](https://github.com/langchain-ai/langgraph)
[![Backend Tests](https://img.shields.io/badge/backend-3920%20passed-success)](./backend/tests)
[![Frontend Tests](https://img.shields.io/badge/frontend-885%20passed-success)](./frontend/tests)
[![L0~L5](https://img.shields.io/badge/levels-L0~L5-blueviolet)](./LEARN.md)
[![TDD](https://img.shields.io/badge/methodology-TDD-red)](./CONTRIBUTING.md)

[项目简介](#-项目简介) · [四层地基](#-四层地基) · [快速开始](#-快速开始) · [评测](#-评测) · [架构](#-架构) · [设计系统](#-前端设计系统)

</div>

---

## 📖 项目简介

VRstaff 是一个面向**工业设备运维与故障处置**的智能体系统。它把「查台账、看读数、判机理、走审批开检修工单」做成可运行、可验证的闭环，并把架构收敛为**四层地基**：

| 层 | 目录 | 职责 |
|---|---|---|
| **L1 工业数据库** | `backend/app/data/` | 模拟多源（`eam` / `scada` / `work_order` / `ops` 四个 PG schema）、数据目录与血缘、设备状态、安全联锁 |
| **L2 工业本体** | `backend/app/ontology/` | 契约 `ontology.yaml`（对象/关系/约束/动作/状态/对齐/联锁）、纯函数规则引擎、对齐置信与复核、快照与 AO 离线初稿导入 |
| **L3 工业知识库** | `backend/app/knowledge/` | 文档/图谱/BM25/pgvector 混合检索 + 机理规则（阈值/公式/故障树）+ 本体语义增强 |
| **L4 工业智能体平台** | `backend/app/agent/` | 3 节点单 agent 内核 + 中心型多智能体（主管 + 专家）+ 动作总线 + 任务 harness + 三处确定性校验 |

- **单一声明式领域包**：`packs/equipment_ops/`（`pack.yaml` + `ontology.yaml` + `mechanism.yaml` + `data/catalog.yaml` + `knowledge/` + `eval/` + `tools/`）。换垂类只改包，零产品代码改动（领域字面量守卫零容忍）。
- **四层之间依赖方向单向向下**（L4 → L3 → L2 → L1），由 `tests/test_layer_dependency_guard.py` 守着。
- **`backend` 后端**测试共 后端 3920 条（L0 工业基线 3701 + L1~L5 教学 219），**前端**测试 前端 885 条（数字由 `scripts/dev/readme_test_counts.py` 生成，不手写）。

### 核心能力

- ✅ **确定性判定**：动作前领域闸（契约约束 + 控制层联锁，独立于审批）、答案出口确定性校验、执行后复核（`ops.verification_events`）——「刹车不在模型手里」。
- ✅ **客户经营闭环**：CRM 七资源主干 + 数据范围/公海、报价合同回款、通用业务审批、客户运营、图谱出箱与统一经营看板；写操作统一审计。
- ✅ **后台式工作台**：模块化 FastAPI（`app/modules/<domain>/`）+ 页面模板原语 + OpenAPI→TypeScript 生成；知识、系统管理与 CRM 页面统一交互与权限门。
- ✅ **中心型多智能体**：主管 `ops_lead` 委派诊断 / 检修 / 验收专家（深度上限 1、预算触顶即收敛），每个 agent 复用 3 节点内核与自己的 safety。
- ✅ **动作总线**：四档风险（READ/WRITE/EXTERNAL/DESTRUCTIVE，缺省最严）+ 幂等键 + 双闸（风险/审批 + 自审批拦截）+ 审计流水；联锁独立于契约与审批。
- ✅ **任务 harness**：初始化器出计划 → 工作者每步全新上下文 → 验收按标准判定；状态落库可续跑；审批拒绝分叉唯一真相源 `approval_transition`。
- ✅ **口径冲突显式化**：K vs ℃（`K - 273.15`）与 `M-*` vs `EQ-*`（经 `eam.device_key_map`）两处冲突由对齐映射处理，未复核映射不得画等号（置信度 0.92 × 0.8 = 0.736）。
- ✅ **混合检索 + 机理**：pgvector + BM25 + Neo4j（RRF → 重排）+ 受控表达式机理求值 + 本体语义增强（扩展词只进 BM25）。
- ✅ **可观测**：自建 trace（节点/LLM/工具 span 入 PG）、SSE 真流式、`agent` 专家轨迹事件、sources 引用溯源。
- ✅ **教学线**：L1~L5 渐进课程（`backend/app/learn/`，33 个 vertical slice demos，TDD 实施）。

---

## 🧱 四层地基

```
前端 React（工业运维工作台 · 单模块 IA）
  └─ API（FastAPI 模块）：workspace · crm · approvals · finance · ops/notifications · chat SSE · ontology · documents · graph · admin · traces
       └─ L4 app/agent：kernel(3 节点: agent → tools → safety) · tools · actions(ActionBus) · tasks(harness) · orchestration · validation(三处)
       └─ L3 app/knowledge：retrieval(pgvector+BM25+Neo4j) · mechanism(受控表达式/故障树) · ontology_link(本体语义增强)
       └─ L2 app/ontology：contract/loader(sha256 版本) · rules(纯函数) · alignment(等价闸门) · service(修订+快照) · draft_import(AO 离线初稿)
       └─ L1 app/data：eam / scada / work_order / ops（单 PostgreSQL 17 的四个 schema）· catalog · state · control(安全联锁)
```

**三个「唯一出口」不许混淆**：答案只从 `safety` 出；副作用只从 ActionBus 出；任务状态只从纯函数状态机出；联锁只从 `app/data/control.py` 出。

---

## 🚀 快速开始

### 前置要求

- Python 3.11+、Node.js 20+、Docker（PostgreSQL 17 + pgvector、Neo4j 5.x）
- 浏览器（浏览器级 e2e 用 Playwright）

### 一键启动

```bash
# 1. 克隆仓库
git clone <repo> && cd VRstaff

# 2. 配置环境（必须）
cp backend/.env.example backend/.env
# 至少填写:
#   LLM_API_KEY=sk-xxx                       # 模型 key（provider 无关，默认 MiniMax-M3）
#   JWT_SECRET_KEY=<python -c "import secrets;print(secrets.token_urlsafe(32))">
#   PG_DSN=postgresql://vrstaff:vrstaff@localhost:15432/vrstaff
#   VRSTAFF_DOMAIN_PACK=packs/equipment_ops

# 3. 启动全部（Neo4j + PostgreSQL → 模型下载(首次，约 4.5GB) → 迁移 → seed → 后端 + 前端）
./start.sh
#    只灌设备种子（幂等）: cd backend && python scripts/seed_equipment_ops.py

# 4. 访问
#    前端: http://localhost:3100
#    后端 API: http://localhost:18000/docs
```

> ⚠️ 后端端口是 **18000**（不是 8000）；改完后端代码必须重启 dev 后端（新接口 404 vs 老接口 401 = 旧进程）。
> `./start.sh ontology` 才启动旁路部署的 AO（Auto Ontology，离线可选）；运行时**只读契约文件，不连 AO**。

### 常用命令

```bash
./start.sh stop / status / logs backend

cd backend && python -m app.main            # 手动后端
cd frontend && npm run dev                  # 手动前端
cd frontend && npm run build                # tsc + vite build

cd backend && python -m app.evaluation.runner --suite task     # 动作守门黄金集（14 条）
cd backend && python scripts/dev/run_pack_golden.py --mode offline   # 包黄金集离线档
cd backend && python scripts/dev/run_ontology_ablation.py --mode offline  # 本体增强对照（24 题 × 三档）

make test                                   # 后端全量 pytest（tests/）
make test-e2e-offline                       # E2E 假 LLM 档
make test-browser-e2e                       # 浏览器级回归（Playwright）
cd frontend && npm test                     # 前端 vitest 全量
cd backend && python -m alembic upgrade head  # 迁移（schema 唯一真相源）
```

---

## 📊 评测

| 套件 | 内容 | 入口 |
|---|---|---|
| **包黄金集** | `packs/equipment_ops/eval/golden.yaml` 14 条（含证据编号 / 脱敏 / 转人工落点） | `python scripts/dev/run_pack_golden.py --mode offline` |
| **动作守门黄金集** | `specs/task-action-golden-set.json` 14 条（G1–G6 闸门，含 `expected_denials`） | `python -m app.evaluation.runner --suite task` |
| **本体增强对照实验** | 24 题 × 三档（T0 裸表结构 / T1 +字段说明 / T2 +本体语义），确定性评分 | `python scripts/dev/run_ontology_ablation.py --mode offline` |

- 报告：`docs/baseline/ontology-ablation.md`（离线档 T0 4/24 → T1 8/24 → T2 24/24，是「上下文门控桩」口径，**不是模型能力结论**；真模型档需 `LLM_API_KEY`，本机未运行 = 未验证）。
- 守卫与自证红探针总账：`docs/baseline/guard-ledger.md`；实施台账：`docs/baseline/slice1-implementation-status.md`。

---

## 🏗️ 架构

- 详细架构与为什么 → `docs/architecture.md`
- 接手指南（不变量 / 命令 / 排查）→ `AGENTS.md`
- 历史架构 → `docs/archive/`；沉淀的判据与工艺 → `docs/lessons/`

**领域包 `packs/equipment_ops`**：`pack.yaml`（人设 / 欢迎语 / 安规 / `agents:` / `tools.mcp_servers[]` / `ontology.contract` / `mechanism` / `eval`）· `ontology.yaml`（约束 / 动作 / 状态 / 对齐 / 联锁）· `mechanism.yaml`（阈值 / 公式 / 故障树）· `data/catalog.yaml`（目录 + 血缘 + 冲突）· `data/interlocks.yaml` · `knowledge/`（6 篇带证据编号的文档）· `kg/`（图谱种子）· `tools/`（4 个随包 MCP server）。

---

### 前端设计系统

> ⚠️ 本小节的每一个色值/刻度都与 `frontend/src/styles/tokens.css` **逐字一致**（PRD F-04-a）。
> 改了 token 忘了改这里 ⇒ `backend/tests/test_readme_frontend_truth_guard.py` 会红。

- **单主题（浅色）**：`tokens.css` 是唯一真相源，`themeTokens.test.ts` 扫描禁值；改色只改 `tokens.css` 再 `npm run gen:tokens`（守卫 `tokensGenSync`）
- **淡蓝白纸面 + 品牌蓝（DocCRM 对齐）**：页面底 `#F3F7FF` / 容器与卡片 `#FFFFFF` / 凹陷·悬停面 `#EDF2FA` / 发丝边 `#E8EEF8` / 品牌主色 `#1769E0`（动作按钮 hover/active 加深为 `#1458C0` / `#104793`；字体 Noto Sans SC）
- **圆角三档** `5px / 5px / 9px / 16px`（标签 5 / 控件 9 / 卡片·弹窗 16）；页面留白 `24px 28px`
- **字号阶梯** `12px / 14px / 16px / 24px / 28px`（KPI 数字 `--text-stat` 是 28px 的角色别名）；行高 1.5（正文）/ 1.3（标题）；动效刻度 `150ms / 200ms / 250ms`
- **语义色 = TDesign 默认调色板**：图形档 `#2BA471` / `#E37318` / `#D54941`，文字档（`--success` / `--warning` / `--danger`）`#006C45` / `#954500` / `#AD352F`；Agent 紫 `#635B99` / 辅助青 `#379392` 是 VRstaff 自有强调色
- **URL 路由工作台**：`src/views.ts` 登记页面与权限，`config/navigation.ts` 声明菜单分组，`router/routes.tsx` 懒加载并守卫路由；`AppLayout` 提供 64px 顶栏与 232/64px 侧栏（窄屏 Drawer），顶栏含通知铃铛与用户菜单；`AppDrawer.tsx` 保留非模态详情；演示数据 `DemoBadge` 角标
- **断点只允许 1350 / 900 / 768 / 480**；间距字面量只落刻度（4 / 8 / 12 / 16 / 20 / 24 / 28 / 36 / 40 / 48 / 60 / 64）或登记例外；类名必须有规则且被用上（`breakpoints` / `uxv6SpacingGuard` / `orphanClassGuard` / `deadCssClassGuard` 守卫）

### 项目结构

```
VRstaff/
├── backend/
│   ├── app/
│   │   ├── data/                  # ⭐ L1: db / catalog / state / control(安全联锁)
│   │   ├── ontology/              # ⭐ L2: contract / loader / rules / alignment / service / snapshots / draft_import / client
│   │   ├── knowledge/             # ⭐ L3: chunking / ingestion / kg / retrieval + mechanism + ontology_link
│   │   ├── agent/                 # ⭐ L4: kernel(3 节点) / tools / actions / tasks / orchestration / validation
│   │   ├── packs/                 # 领域包运行时: models / loader / runtime / redaction / storage / docindex
│   │   ├── api/                   # chat(SSE) / tasks / ontology_contract / operations / documents / graph / extensions / admin / traces
│   │   ├── storage/               # PG 存储层: pool / tx / ports / dbx / errors / loop
│   │   ├── observability/         # 自建 trace（节点/LLM/工具 span → agent_traces）
│   │   ├── evaluation/            # runner / action_guards(G1–G6) / pack_golden / task_metrics
│   │   ├── learn/                 # L1-L5 教学模块（33 demos）
│   │   └── utils/                 # LLM 封装 / 嵌入 / 重排 / 限流熔断
│   ├── alembic/                   # ⭐ schema 唯一真相源（0004_equipment_ops.py）
│   ├── scripts/dev/               # 探针 / 跑批脚本（run_pack_golden / run_ontology_ablation / probes）
│   ├── scripts/seed_equipment_ops.py
│   ├── tests/                     # 3920 tests(L0 3701 + learn_l1..l5 219)
│   └── tests_e2e/                 # 真实进程 E2E
├── frontend/
│   ├── src/                       # React 18 + Ant Design 5 + Zustand + TS + Vite
│   │   ├── views.ts               # ⭐ 页面路径 / 标题 / 权限登记表
│   │   ├── config/navigation.ts   # 菜单分组与顺序
│   │   ├── router/                # 路由绑定 / 权限守卫 / 回跳规则
│   │   ├── layouts/AppLayout.tsx  # 顶栏 + 侧栏 + 内容 + 全局抽屉
│   │   ├── components/pages/      # 8 个工作台页面
│   │   └── styles/tokens.css      # ⭐ 设计系统（唯一真相源）
│   ├── e2e/                       # ⭐ 浏览器级回归（Playwright + 隔离后端 + 假 LLM）
│   └── tests/                     # vitest 单测 + 守卫
├── packs/equipment_ops/           # ⭐ 声明式领域包（pack / ontology / mechanism / data / knowledge / kg / eval / tools）
├── specs/ design/ docs/           # 规约 / 设计 / 架构与台账文档
├── docker/ · Makefile · start.sh · start.bat
```

---

## 🛠️ 技术栈

| 层级 | 技术 |
|---|---|
| LLM | provider 无关（minimax / deepseek / openai / anthropic）；默认 MiniMax-M3 |
| Embedding / Rerank | BGE-M3 + BGE-reranker-v2-m3（进程内本地推理） |
| 检索 | pgvector + BM25（rank_bm25 + jieba）+ Neo4j 5.x 图谱（RRF → 重排）+ 机理确定性求值 |
| Agent 编排 | LangGraph 1.x（3 节点单 agent 内核 + 中心型多智能体委派） |
| 数据库 | PostgreSQL 17 + pgvector（业务表 + 向量表 + checkpointer + L1 四 schema） |
| 后端 | Python 3.11 + FastAPI ｜ 前端 | React 18 + Ant Design 5 + Zustand + TS + Vite |
| 评测 | 包黄金集 + 动作守门黄金集 + 本体增强对照实验 |

## 📚 学习路线

L1–L5 渐进课程见 `LEARN.md`（`backend/app/learn/l{1..5}_*/`），每个 demo 独立可运行：`python -m app.learn.lN_xx_xxx`。

## 🤝 贡献

见 `CONTRIBUTING.md`；改动前请读 `AGENTS.md` 与 `docs/lessons/`（守卫必须配自证红探针）。

## 📜 许可证

MIT License（见 `LICENSE`）。
