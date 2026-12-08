# VRstaff — 企业知识库智能助手

> 本文件只讲**当前为真的架构、不变量、常用命令与接手指南**。
> 为什么是这个架构 → `docs/architecture.md`；沉淀的判据与工艺 → `docs/lessons/`；
> 已删除的 v1 架构 → `docs/archive/`；实施台账 → `docs/baseline/slice1-implementation-status.md`。

## 当前状态（切片 1–4）

- ⭐ **切片 1（2026-12-06）**：旧编排**整体删除** —— `app/graph/`（20 节点 supervisor）、`app/agents/`、
  `app/domain/`（599 行 Python 画像）全部退场，换成 **3 节点单 agent 内核**（`app/kernel/`）
  + **声明式领域包**（`packs/<id>/pack.yaml`）。
- ⭐ **切片 2（2026-12-07）**：**身份档 + 转接工具 + 名册/办公室/员工对话** —— 内核第 6 个工具
  `transfer_to_employee`（转接岗位 = 身份切换）；名册由包派生；拓展页改**只读 + 包驱动**；
  4 个演示 MCP server 与写死的员工美术资产删除。
- ⭐ **切片 3（2026-12-07）**：**任务 harness** —— 初始化器 / 工作者 / 验收三角色，状态落库可续跑；
  旧单步执行路径与 Trigger 管线删除；**迁移期结束**（被停用的端点全部恢复）。
- ⭐ **切片 4（2026-12-06 ~ 12-09）· ✅ 收尾**（无切片 5）：4-1 闸门机制连根拔除 → 4-2 删尽死代码 →
  **4-3 文档瘦身 ✅（本文件 7227 → 403 行；判据沉淀进 `docs/lessons/`，v1 归档进 `docs/archive/`，取舍理由进 `docs/architecture.md`）**
  → 4-4 评测迁移收尾 → 4-5 终测标尺 → **4-6 领域字面量残留清零 ✅（产品代码 0 处 ⇒「换一个垂类不改产品代码」成立）**
  → **4-7 加固 ✅（SQLite 连接泄漏修复 + 连接卫生守卫 + 五个 `__main__` 自检实跑全 OK）**
  → **4-8 前端 SSE 死分支清零 ✅（`role`/`safety` 后端从不下发 ⇒ 删分支 + 跨语言契约守卫）**
  → **4-9 「谁在答」的信息流补回来 ✅（内核换身份 ⇒ 后端下发 `employee` 事件 ⇒ 前端恢复受理人条）**
  → **4-10 真 Neo4j 上图谱路修复 ✅（真容器实测挖出三个真缺陷：关系白名单整串 / `SHOW CONSTRAINTS` 方言 / `DROP CONSTRAINT IF EXISTS` 无效语法 ⇒ 真机导入 节点 207 / 关系 48）**
  → **4-11 浏览器级 e2e 复跑 ✅（假 LLM 桥接喊的是已退役工具名 ⇒ 追问永不出现；旧画像岗位 id ⇒ 断言一个不存在的员工；「多步 ⇒ 多条审批」被当成只有一条 ⇒ 逐条处理后**整轮 217 passed / 13 skipped / 0 failed**）**
  → **4-12 收尾复跑 ✅（后端全量 3531 条重新坐实：拆批清单漏了 `tests/kernel`（146 条）⇒ 补跑；退役模块的 `__pycache__` 残留让守卫误报「旧编排复活」⇒ 清理后整段重跑 1949 passed / 0 failed ⇒ 合计 3526 passed / 5 skipped / 0 failed）**
  → **4-13 旧编排守卫判据改写 ✅（判「退役位置上还有没有**可导入的源码**」而不是判「目录还在不在」⇒ `__pycache__` 残留不再误报；⭐ 补上**模块形态**漏网（`app/graph.py`）；双向探针 **8/8 成立**：红向 6 条全红 + ⭐ 绿向 2 条全绿 —— 台账 §2.46）**
  → **4-14 浏览器级 `approvals.spec.ts` 转正 ✅（跳过理由「本机没跑过完整栈」已失效 ⇒ 摘掉 `describe.skip`；⭐ 转正时抓到两个真问题：夹具用**发起人 token**列审批单（403 `action:approve`）+ **「多步 ⇒ 多条审批」**（同一任务标题下 2 条待批单 ⇒ 判据落到**单号 `#N`** 并逐条批）—— 台账 §2.47）**。
  → **4-15 剩余 4 条「理由已失效」的 skip 转正 ✅（`displayNames` 2 条 + `permissionVisibility` 1 条 + `taskActionScope` 1 条：跳过理由「夹具造不出来 / 本机未跑完整栈」双双失效 ⇒ 8 条 skip → 4 条；⭐ 转正时抓到三个真问题：同标题 2 条待批单 ⇒ 行定位落到**单号 `#N`** / 收尾只清第一条 ⇒ 改为**按标题扫**（新 helper `rejectPendingByTitle`）/ **两份 `makeEditor` 参数顺序相反** ⇒ 统一用 `roles.ts` 那份；⭐⭐ 新守卫 **`e2eSkipDiscipline`**（禁「恒真停用」+ 禁「整组停用」+ 禁「无理由停用」）+ 探针 5/5；⭐⭐ 顺手修掉**清场壳自己的真缺陷**（把 `TIME_WAIT` 残骸当端口占用者 ⇒ `taskkill /PID 0` ⇒ 壳放弃启动 ⇒ **整轮没有前端** ⇒ 全红在 `page.goto`）⇒ 守卫补 R6 + 探针扩到 7/7 —— 台账 §2.48）**。
  → **4-15 浏览器级整轮复跑 ✅（三轮：1 绿 2 红 ⇒ 前两轮那 1 条失败是**资源/时序抖动**，不是稳定缺陷：⭐ **第 3 轮整轮 226 passed / 4 skipped / 0 failed（16.4 min）**；前两轮各红 1 条且**失败点不同**（第 2 轮明确是 worker 原生崩溃 `0xC0000409`，**不是断言失败**）⇒ 单跑该 spec 3 次 / 按真实字母序跑前序 5 个文件 / `--repeat-each=3` / **前缀 + 4 条新转正用例合跑（29 条）** **全绿** ⇒ **不作产品缺陷结论**，按环境/资源类不稳定记入台账 §2.48(6)）**。
  → **4-16 降级侧车产出方补齐 ✅（「什么算降级」收成**唯一口径** `kernel/knowledge.py::search_degradations` ⇒ 内核图路与任务路径共用 ⇒ 不会出现「同一个降级，对话里标了、任务里没标」的两份真相源；任务路径**每步产出 + 每步落库**（`merge_result` 读-改-写 + 去重 + 失败路径保全）；守卫 **15** 条 + 自证红探针 **7/7**；⭐⭐ **实测更正一条过期陈述**：「Milvus 未起 / 模型没下载」是**错的** —— Milvus **3.0.2 容器是活的**、模型权重**读得动**、预加载后 `failed_paths` 为**空** ⇒ **向量路本身是通的**；真正关掉它的是评测档脚本**自己的三个开关**）—— 台账 §2.49）**。
  → **4-17 「有降级」标记的**浏览器级证据 ✅（切片 4 · 4-16 补上了产出方，但**界面会不会亮**没人验过 ⇒ 新增 `frontend/e2e/taskDegraded.spec.ts`：真实任务 → 工作者检索降级 → `result_json.degradations` 非空且 `stage=retrieval` → 任务卡**真的**亮出「有降级」标记；⭐ 顺带挖出一个**没人发现**的事实：假 LLM 默认剧本里 `finish_step` 排在 `knowledge_search` **前面** ⇒ **工作者从不检索** ⇒ 那条链路从来没被走到过 ⇒ 浏览器级专属剧本（后端默认剧本一字不动）+ 口令经端口文件单一交出；⭐ **自证红成立**（摘掉降级落库 ⇒ 该用例红在正确断言上）+ 浏览器级整轮复跑 **227 passed / 4 skipped / 0 failed（231 条，14.4 min）**）—— 台账 §2.50）**。
- ⛔ **未验证的**（skip ≠ 通过）：
  **评测档的「向量路同构」复跑**（评测档脚本**主动关闭**了向量路 ⇒ 数字仍是**词法路口径**；⚠️ **不是「模型没下载」** —— 向量路在开发环境**实测是通的**，2026-12-08）；CI 上的 `--suite wall` 未在真实 CI 跑过；
  **浏览器级仍有 4 条 skip**（`chat` 2 条（需向量检索）、`entryOutcome` 1 条（导入流水线到不了 ok/partial ⇒ 没有一份可预览的文档）、`uxv6Evidence` 1 条（需 `EVIDENCE_DIR`）—— 三类都是**环境事实**；`displayNames` / `permissionVisibility` / `taskActionScope` 那 4 条**已于 4-15 转正**）。
- ✅ **已实测成立的**：真模型档 48 条（MiniMax 配额恢复 ⇒ 重跑 + 合并，**门禁通过**）；包图谱种子**已进真 Neo4j 5.25**（节点 207 / 关系 48，内核图谱工具真查得到东西）；⭐ **向量路在开发环境实测是通的**（Milvus 3.0.2 活 + 模型预加载后 `failed_paths` 为空，2026-12-08）；**后端全量 3546 条 = 3541 passed / 5 skipped / 0 failed**（4-16 复跑；4-17 再复跑一次，**数字一致**）；**浏览器级整轮 227 passed / 4 skipped / 0 failed**（4-17 复跑，231 条用例，14.4 min）。

## 项目概述

**单 agent 内核 + 声明式领域包**：一次问答 = `agent`（模型步，`bind_tools` 调 6 个内置工具）
→ `tools`（工具执行）→ `safety`（**唯一出口**，随包的合规层强制收敛）；多轮记忆由
AsyncSqliteSaver checkpointer 承载（thread_id=conversation_id）；`ask_user` 工具触发
`interrupt()` 真 human-in-the-loop。检索是**向量 + BM25 + 知识图谱**（RRF 融合 → 重排），
领域包按 id 隔离存储（向量集合 / BM25 索引 / checkpointer 库文件）。自建轻量 trace 可观测
（节点/LLM/工具 span 入 SQLite）+ sources 引用溯源。典型问答的 LLM 调用预算 = **2 次**
（⚠️ **前提：语料已进索引** —— 启动期按规约决策 47 幂等导入包内文档；
检索恒空时真模型会反复换词再检索，打满工具步上限，**实测到 10 次** ⇒ 「2 次」不成立）。

## 目录结构

```
VRstaff/
├── specs/            # SDD 规约（需求/Agent/安全/黄金评估集）+ anthropic-alignment-refactor-spec.md
├── design/           # SDD 设计（架构/图谱Schema/API）
├── docs/
│   ├── architecture.md   # ⭐ 五条原则 → 代码落点（为什么是这个架构）
│   ├── lessons/          # ⭐ 沉淀的判据与工艺（guard-and-mutation-craft / engineering-discipline）
│   ├── archive/          # ⭐ v1 历史（legacy-orchestration / browser-walkthrough-batches /
│   │                     #   super-agent-alignment）+ interview/（旧面试作战手册）
│   ├── baseline/         # ⭐ 切片实施台账（slice1-implementation-status.md 是当前进度真相源）
│   ├── learning/         # 术语表 + 面试采分点速查
│   └── e2e-testing.md    # E2E 测试口径
├── deliverables/     # 已提交的工程保障产物（code-review 报告等，改敏感区域前可先查历史评审结论）
├── packs/            # ⭐ 声明式领域包：it_support/（全功能参考包：文档+图谱+工具）
│                    #   + hr/（最小包：清单+文档+岗位+安规，无图谱无 MCP —— 规约决策 51）
├── backend/
│   ├── app/
│   │   ├── kernel/     # ⭐ 单 agent 内核: state.py（状态键声明）/ graph.py（3 节点）
│   │   │              # + tools.py（6 个内置工具）/ knowledge.py（检索 + [n] 引用校验）
│   │   │              # + safety.py（随包合规层: 常驻条款/脱敏/保密/转人工）
│   │   │              # + prompt.py / history.py（历史压缩）/ tool_guard.py（工具结果注入守卫）
│   │   │              # + graph_tool.py（图谱工具）/ importer.py（包文档指纹幂等导入）
│   │   │              # + router.py（checkpointer 单例，按包隔离）
│   │   ├── packs/      # ⭐ 领域包运行时: models.py / loader.py / runtime.py（激活包单例）
│   │   │              # + employees.py（名册由包派生）/ redaction.py / storage.py + schema.json
│   │   ├── actions/    # ⭐ 动作总线: risk.py（四档风险分级 + 缺省 DESTRUCTIVE）
│   │   │              #   + bus.py（ActionBus 副作用唯一收口点: 幂等+双闸+审计）
│   │   │              #   + resume.py（审批定案后的恢复驱动）
│   │   ├── tasks/      # ⭐ 任务域: repo.py（六表+乐观并发）/ state_machine.py（纯函数状态机）
│   │   │              #   / approval.py（自审批拦截）/ queue.py（队列+巡检）
│   │   │              #   / ⭐ harness.py（harness 纯函数内核）+ harness_llm.py（初始化器/工作者/验收）
│   │   │              #   / ⭐ harness_run.py（编排器）+ harness_patrol.py（巡检）+ webhook.py（验签）
│   │   │              #   / task_context.py（任务身份上下文）/ office.py（办公室状态推导, 纯函数）
│   │   ├── memory/     # ⭐ 组织级事实记忆 org_facts.py（只从 DONE 任务沉淀, 带 source_task_id）
│   │   ├── kg/         # Neo4j Schema/建图/查询 + entity_provenance.py（实体来源: 导入写入/启动回填/删除摘除）
│   │   ├── retrieval/  # Milvus/BM25/Reranker/Text2Cypher/GraphRAG + mcp_client（工具发现/适配）
│   │   ├── ingestion/  # 文档导入流水线: parser/chunker/extractor/ingest
│   │   ├── api/        # FastAPI SSE 真流式对话 + traces/文档/图谱/大盘
│   │   │              # + tasks.py（任务/审批 REST + webhook + 巡检）
│   │   ├── observability/ # ⭐ 自建 trace: TraceCallbackHandler + agent_traces 表（FinOps）
│   │   ├── auth/       # JWT 认证（jwt_handler/password/providers/user_repo）
│   │   ├── permissions/ # 权限执行（checker.py 检查 + retrieval_filter.py 检索层过滤）
│   │   ├── evaluation/ # 评估层（**改走内核**）+ action_guards.py（L1 动作守门断言）
│   │   │              # + judgment_bench.py（判定层基准，只对教学包有效）
│   │   │              # ⭐ pack_golden.py（**包黄金集**的加载 + 新口径检查层）
│   │   ├── learn/      # L1-L5 教学模块（l1_langchain_basics ... l5_typed_judgment）
│   │   │              # ⭐ 判定层的**自足副本**在 l5_typed_judgment/_impl/（生产路径已无判定层）
│   │   └── utils/      # LLM 封装(streaming=True) + 嵌入/重排客户端 + 脱敏 + logging_config(structlog)
│   │                    # + resilience.py（限流熔断）
│   ├── data/mock/      # 企业知识库数据
│   ├── data/seed_data.py
│   ├── mcp_servers/    # ⭐ 内置 stdio server（workspace / shell，决策 26；默认不启用）
│   ├── tests/          # 单元/集成/守卫测试（进程内 TestClient + conftest stub 置换）
│   │                   #   ⭐ 守卫纪律: 新写的守卫必须证明自己能红, 用
│   │                   #   scripts/dev/probe_*_red.py（探针）与
│   │                   #   scripts/dev/verify_e2e_catches_regressions.py（变异矩阵）
│   ├── scripts/dev/    # 诊断探针 + fake_llm_server.py（E2E 离线档的假 LLM）
│   │                   # probe_* = 定位问题的脚本; verify_* = 验证工具自身有效
│   └── tests_e2e/      # ⭐ E2E 真实进程测试（独立 uvicorn 子进程 + 真实 HTTP;
│                       #   marker=e2e/llm/fullstack, 见 docs/e2e-testing.md）
├── frontend/
│   ├── src/     # React 18 + Ant Design 5 + @ant-design/x + Zustand + TypeScript
│   ├── e2e/     # ⭐ 浏览器级回归（Playwright: 真实浏览器 + 隔离后端 + 假 LLM;
│   │             #   补"渲染后才可见"的那层，make test-browser-e2e）
│   │             #   ⚠️ 旧诊断链（HITL diagnostic）的浏览器场景随旧编排退役，
│   │             #   新的 HITL 是内核的 `ask_user` 工具（切片 1）
│   └── tests/   # vitest 单测 + 守卫（shellClassGuard / workforceStore 等）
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

# ⭐ 评估命令行（规约决策 83）：套件名只保留两个 ——
#   「黄金集」(默认) 与「动作守门」；多跳套件与派单注入套件随旧编排删除。
cd backend && python -m app.evaluation.runner --suite task      # 动作守门套件（秒级）

# ⭐ 确定性档（2026-12-06）：跳过 L3 RAGAS / L4 LLM 判定，只跑确定性层 ——
#   用于在**没有真模型**的环境里证明「接线通、断言真的执行」。
cd backend && python -m app.evaluation.runner --deterministic-only
cd backend && python scripts/dev/run_pack_golden.py --mode offline   # 离线接线档（假 LLM，48 条跑完）
cd backend && python scripts/dev/run_pack_golden.py --mode real     # 真模型档（内容指标，需真 key）
# ⭐ 真模型档 48 条要跑很久 ⇒ 分片跑（--offset/--limit），再按**逐条 id** 合并
cd backend && python scripts/dev/run_pack_golden.py --mode real --offset 0 --limit 16 --out <s1.json>
cd backend && python scripts/dev/merge_pack_golden_slices.py --slices <s1.json> <s2.json> <s3.json> --out <总账.json>
#   ⚠️ 合并脚本**不另算指标** ⇒ 总账的门禁结论由 runner.run_ci_gate（唯一口径）算出

# ⭐ 守卫自证红探针（每条新守卫都必须能红；退出码 4 = 没跑到 ⇒ 算失败）
cd backend && python scripts/dev/probe_eval_interrupted_caliber_red.py
cd backend && python scripts/dev/probe_graph_tool_pack_filter_red.py
cd backend && python scripts/dev/probe_pack_golden_checks_red.py
cd backend && python scripts/dev/probe_domain_literal_scan_red.py   # 领域字面量守卫（5/5）
cd backend && python scripts/dev/probe_sqlite_connection_hygiene_red.py   # 连接卫生守卫（4/4）
cd backend && python scripts/dev/probe_sse_event_contract_red.py   # 前端 SSE 契约守卫（6/6）
cd backend && python scripts/dev/probe_chat_employee_event_red.py   # 换身份⇒employee 事件守卫（5/5）

# 测试
cd backend && pytest tests/

# E2E 端到端（真实 uvicorn 子进程 + 真实 HTTP）
make test-e2e                  # 全量，llm 用例走真实 LLM（≈5 分钟，需 .env 有 key）
make test-e2e-offline          # 全量，llm 用例走**假 LLM**（无需 key、结果确定，CI 同款）
make test-e2e-fast             # 跳过 llm 用例（≈1.5 分钟）
make test-e2e-full             # 全真链路档·快子集（需 docker；单条 <10s；慢档 -slow 每条约 10 分钟）
make test-browser-e2e         # 浏览器级回归(Playwright: 真实浏览器 + 隔离后端 + 假 LLM)
make test-safe                 # 分 4 进程跑全量 tests/（规避 Windows 内存崩溃）

# 手动下载模型（bge-m3 + bge-reranker-v2-m3，约 4.5GB，从 ModelScope；start.sh 自动处理）
cd backend && python scripts/download_models.py
```

## 架构边界

- **四层架构**: Frontend (React SSE 真流式) → API (FastAPI) → Kernel (LangGraph 1.x **3 节点单 agent 内核**) → Data (Milvus + BM25 + Neo4j + SQLite)
- **⭐ 单 agent 内核** (`kernel/graph.py`): **3 个节点** —— `agent`（模型步，`bind_tools` 绑 6 个内置工具）→ `tools`（工具执行）→ `safety`（**唯一出口**，合规层强制收敛）。⚠️ 没有意图识别、没有实体抽取、没有派单、没有答案融合：内核**不问「这是什么问题」**，只问「下一个工具要不要调」
  - **内置工具** (`kernel/tools.py`): `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` + **`transfer_to_employee`**（切片 2：转接岗位 = 身份切换；**包里声明了岗位才绑**）
  - ⭐ **身份档**（规约决策 6/7）：`current_employee`（空 = 主管）；提示**每一步**按身份重建；转接目标受岗位声明的 `handoff_to` 约束（`chief` = 转回主管）；每轮最多 2 次转接。守卫 `tests/kernel/test_transfer_to_employee.py` + 探针 `probe_transfer_to_employee_red.py`（6/6 自证红）
  - ⚠️ **`safety` 是唯一出口**：任何答案都必须过合规层（`kernel/safety.py`），由**领域包**声明常驻条款 / 条件条款 / 脱敏 / 保密 / 转人工 ⇒ 换一个垂类**不改产品代码**（守卫 `tests/kernel/`，`tests/test_domain_literal_scan.py`）
  - ⭐ **合规声明属于"每一条对外答案"**（2026-10-21 实测教训的延续）：转人工文案、空答案兜底都必须带声明 —— 判据落在**产出答案的那一层**，不是"某条路径忘了绕过"。
- **HITL**: 内核的 `ask_user` **工具**触发 `interrupt()` 挂图（状态持久化）→ SSE `interrupt` 事件下发追问 → 用户回复 → 后端检测挂起态走 `Command(resume)` 恢复。⚠️ 旧口径的"诊断 ReAct 门 + 诊断预算壳 + 诊断记忆"已随旧编排删除（切片 1）
- **多轮记忆**: `AsyncSqliteSaver`（thread_id=conversation_id）承载会话状态，**checkpointer 库文件按包 id 隔离**；⚠️ 同步 SqliteSaver 在 astream_events/ainvoke 下直接 NotImplementedError。生产入口一律 `await get_kernel_graph_async()`（`get_kernel_graph()` 同步版无 checkpointer，仅测试）
- **真流式** (`api/chat.py: _iter_graph_events`): `astream_events(v2)` 监听 `on_chat_model_stream`。⚠️ **token 来自 `utils/llm.py` 的 `streaming=True`**，不是来自 Agent 的 `astream()` —— 后者已于 2026-09-30 删除：LangGraph 对普通对象节点**只调 `__call__`**（探针实测），它那段"切块 + sleep"只是模拟流式，留着会让人以为可以删 `streaming=True`
- ⭐ **迁移期闸门已彻底摘除**（切片 3 清单清空 → 切片 4 · 4-1 连根拔掉）：`api/migration.py` **不存在**，
  路由不再挂 `route_class=`，后端不再吐 `{"error":"migrating",...}` 载荷，前端不再有迁移态契约 /
  状态位 / 提示组件 / 样式段。⇒ 守「**不许复活**」：`tests/test_migration_gate_retired_guard.py`（9 条）
  + `frontend/tests/migrationGateRetired.test.ts`（5 条），探针 **7/7 + 4/4 自证红**。
- **领域包** (`packs/`): `packs/<id>/pack.yaml` 声明 id / 人设 / 欢迎语 / 推荐问题 / 知识（文档 + 图谱 schema 与种子）/ 安规（条款 / 保密 / 脱敏 / 转人工受理组）/ 岗位 / 工具 / 评测；`app/packs/loader.py` 做字段级校验（不一致 = 拒绝加载，**不降级**）；存储按包 id 隔离（向量集合 / BM25 索引 / checkpointer 库文件）
- **⭐ 包文档启动期导入**（规约决策 47）: `app/main.py::_import_pack_documents` 在 lifespan 里跑；阶段由 `VRSTAFF_PACK_IMPORT_STAGES` 控制（`bm25` / `vectors` / **`graph`**（切片 2c：按包写图谱种子），**pytest 进程默认全关** ⇒ 否则每个 TestClient 启动都写生产数据目录）。词法路（BM25）**不依赖 Milvus 与嵌入模型** —— 包内文档是磁盘上的文件（`app/packs/docindex.py`），所以最小部署（无 Milvus、无模型）也有语料。守卫 `tests/test_pack_import_wiring_guard.py`（AST 查接线）+ `tests/test_pack_switch_isolation.py`（切包不串味）
- **⭐ 按包写图谱**（切片 2c，规约决策 25/68）: `app/kg/pack_importer.py` 把包的 `kg/seed.json` 写进 Neo4j —— 节点**必带 `pack_id`**（否则被内核的包过滤全部挡掉 ⇒ 图谱路恒空）、关系**两端同包**、白名单来自包的 `kg/schema.yaml`、**幂等**（已导过就跳过）、清理**只删本包**、复合唯一约束 `(name, pack_id)`；启动期阶段 `graph`，失败只降级。⚠️ 节点身份键是 `name → code → id`（IT 包 30 条错误码用 `code`）。守卫 `tests/kg/test_pack_graph_importer.py`（18 条）+ 探针 `probe_pack_graph_importer_red.py`（**10/10 自证红**）
- **⭐ 包自带工具**（切片 2b，规约决策 25/27 + 用户故事 9/28）: 包用 `tools.mcp_servers[]` 声明**随包携带**的 MCP server（脚本在包内 `tools/`，路径相对包根）、岗位用 `employees[].tools` 绑定 ⇒ **换垂类只改包，不改内核**。IT 包自带只读取证工具 `packs/it_support/tools/it_forensics.py`（READ 档）+ ⭐**切片 3 新增的工单工具** `packs/it_support/tools/it_ticketing.py`（**EXTERNAL 档**，绑给 `it_support`）—— 后者是**审批链的载体**（2e 删掉四个演示 server 后，全仓库再没有 EXTERNAL 档工具 ⇒ 「动作停在风险闸上」没有对象）。⭐ 口径：**主管 ⇒ 全部 server 的工具；员工 ⇒ 只有自己声明过的**（没绑定 ⇒ 明说"接不了"）。⚠️ **全部经 ActionBus**（承重守卫 `test_bypass_guard.py` 不许有绕过）⇒ 对话里靠**会话作用域**的动作上下文（`app/actions/conversation.py`，归属 id = `conversation:<会话 id>`）⇒ 动作有归属、READ 不需审批、**写操作在对话里会被拦下**；⚠️ 该作用域**只包领域工具**，内核的 5 个只读工具照旧（保留守卫 `test_exit_point_guard.py` 要求内核里不许有 action_scope）。**启动期**发现（决策 28 不做懒加载）。守卫 `tests/kernel/test_pack_tool_binding.py`（24 条）+ 探针 `probe_pack_tool_binding_red.py`（**12/12 自证红**）+ ⭐ `tests/tasks/test_pack_write_tool_guard.py`（15 条）+ 探针 `probe_pack_write_tool_red.py`（**12/12 自证红**）
- **⭐ 拓展页只读 + 包驱动**（切片 2d，规约决策 49/65/80）: 拓展管理**只保留列表与探活** —— 路由只有 `GET /api/extensions`、`GET /api/extensions/status`、`POST /api/extensions/{id}/test`；**新建 / 修改 / 删除三个写接口已下线**，启动期的 **数据库种子也下线** ⇒ 库里不再有第二份 server 定义（只留探活结论表 `extension_probes`）。列表 = **包里声明的 server**（`tools.mcp_servers[]` + `tools.builtin[]`），每行显示决策 49 的四件事：**server / 绑定岗位 / 风险档 / 探活结果**；状态词汇只有**四档**（active / unavailable / error / unknown）—— **没有 `inactive`**（没有启停开关能产生它），**没探过活一律显示「未检测」**（绝不显示「运行中」）。⚠️ **风险档只有一份**（`config["risk"]` = ActionBus 真正读的那份）；⚠️ **内置 server 的风险档逐个声明**（`workspace`=WRITE / `shell`=DESTRUCTIVE —— 写成 WRITE 会让「每条必审批」失效）。⇒ **要改绑定，改包的清单一行再重启**（页面不再是配置入口）。守卫 `tests/test_extension_readonly_pack_guard.py`（10 条）+ 探针 `probe_extension_readonly_red.py`（**8/8 自证红**）
- **动作总线 / 任务域 / harness 的完整口径** → `docs/architecture.md` 与 `docs/lessons/engineering-discipline.md`。
  ⚠️ 三个「唯一出口」不许混淆：**答案**只从 `safety` 出；**副作用**只从 ActionBus 出；**任务状态**只从纯函数状态机出。
  ⭐ **审批拒绝分叉只有一个真相源** = `app/tasks/harness.py::approval_transition`；活路径 `actions/resume.py` 必须问它。
- **可观测/溯源** (`observability/tracer.py` + `api/traces.py`): TraceCallbackHandler 自动采节点/LLM/工具 span（耗时/token）入 SQLite；SSE `sources` 事件下发检索来源（引用溯源）
- **⭐ 接入验收**（规约 :437-443）: `tests_e2e/test_e2e_hr_pack_acceptance.py` —— 在**临时目录**生成最小 HR 包 + 起**第二个**后端进程（Neo4j 故意不可达）⇒ 「最小包能启动」+「名册/引用/条款/脱敏/转人工全走 HTTP」+「产品代码零包字面量」四条判据。⭐ **自带假 LLM** ⇒ 真模型档与离线档都确定性成立。⚠️ **E2E 隔离实现的权威位置是 `tests_e2e/_isolated_server.py`**（默认包那个进程与 HR 包那个进程共用同一份）⇒ 扫 env 的守卫一律从 `backend/tests/_e2e_isolation.py` 取路径，变异锚点也跟着它
- **⭐ 评估集随包走 + 新口径**（规约决策 53/54，2026-12-06 接线）: 答案文本套件的输入源 = **包声明的** `packs/<id>/eval/golden.yaml`（新口径 `expected_notices` / `must_not_include` / `expected_transfer_group` / `expected_redaction`；**没有** `expected_intent` —— 意图识别已删）。检查层在 `app/evaluation/pack_golden.py`，三条判据全是**确定性**的 ⇒ **不需要真模型**就能证明"接线通、断言执行了"。⚠️ **两个入口两个常量**：答案文本套件读**包**（`packs/<id>/eval/golden.yaml`），动作守门（task）套件读**仓库级** `specs/task-action-golden-set.json`（断言对象是动作账本、跨岗位 ⇒ 塞进某个包是分类错误）；**遗留的 `specs/evaluation-golden-set.json` / `evaluation-multihop-set.json` / `dispatch-injection-golden-set.json` 已于切片 4 · 4-4a 删除**（不许复活，守卫 `tests/test_slice4_eval_truth_guard.py`）。判定层金标（带 `expected_intent`）= 教学包自足副本 `app/learn/l5_typed_judgment/_impl/golden_set.json`（产品侧已无判定层）。⚠️ **判据的性质决定能不能否决**：脱敏率（确定性）**一票否决**；条款覆盖率 / 转人工落点（模型相关）**只报不否决**；分母为 0 的指标返回 `None`（不是 0/100）。守卫 `tests/evaluation/test_pack_golden_checks.py` + `tests/test_pack_golden_set_contract.py`；跑批 `python scripts/dev/run_pack_golden.py --mode {offline,real}`（产物 `docs/baseline/slice1-pack-golden-{offline,real}.json`；离线档 `verdict=wiring_verified_offline` ⇒ **内容不作结论**）
- **无路由多视图前端**，**视图注册表 `frontend/src/views.ts` 是唯一真相源**（加视图只改这一个文件）:
  - ⭐ **2026-10-29 双模块 IA 重塑**（SPEC `specs/ia-restyle-spec.md`，**推翻** `specs/brand-restyle-spec.md` 的三栏架构与双主题决策）：**左栏顶部两个模块入口**（知识库 / 虚拟员工，**水平按钮排布**：一条 `--bg-hover` 轨道 + 两个分段，激活段白底浮起 `var(--shadow-xs)`；等宽，因两模块字数不同 3 vs 4）+ **单左栏**（按模块渲染分组，底部设置区）+ 主画布（**无页头标题条**）+ **右抽屉**（详情走抽屉）+ **MessageDock 降级为纯通知 FAB**（点开通知抽屉，**不跳页**）。顶栏只剩品牌位 + 用户菜单；旧 `TopBar.tsx` / `StationRail.tsx` / `pages/OverviewPage.tsx` / `pages/KnowledgeBasePage.tsx` 已删
    - ⚠️ **激活分段自带模块名 ⇒ 旁边那个"当前模块名"标题是纯重复，已连组件带 `.module-rail-title` 样式一起删**（死规则是误判温床）
    - ⚠️ **折叠态（64px）头部转竖排**：横排的「两个分段 + 折叠钮」在 64px 里塞不下 ⇒ 头部 column（分段行在上、折叠钮在下），但**分段本身仍保持横排**；展开态用的 `margin-left:auto` 在竖排下会把折叠钮顶到右边 ⇒ 折叠态必须 `margin-left:0`
  - **视图注册表 `views.ts` 的新形状**：`Module = 'knowledge' | 'workforce'`；`NavSlot = rail | canvas | drawer | settings`；`MODULES`（默认画布：知识库→`chat`、虚拟员工→`office`）/ `RAIL_GROUPS`（知识库=会话+文档；虚拟员工=工位+编排+审批+观测，**平铺不折叠**）/ `LIST_VIEWS` / `SETTINGS_VIEWS` / `SIDER_WIDTH=260`；`moduleOf` / `railGroupsOf` / `defaultViewOf` / `viewTitle` / `canSee`。**14 个 view id 全保留**；`docs`/`graph` 是**抽屉**（永不成为画布），`tasks`/`dashboard` 是**页签深链**
  - ⭐ **`CANVAS_TAB_VIEWS = { orchestration:'tasks', observability:'dashboard' }` 是深链的单一真相源**：页签 `Segmented` 的 `value` 与 `VIEWS` 的 key 必须是**同一个常量** —— 两处各写一遍，迟早漂（页签改名 → 深链静默失效，表现是"跳过去但页签没激活"）
  - ⭐ **导航规则全局单主**：`shell/navigation.ts::resolveNavigation(view, currentModule, pendingDocId)` → `{module, canvas, drawer, drawerPayload}`，`App.tsx` 的 `navigate()` **只调它**。守卫 `tests/moduleDeepLink.test.ts` 用**源码扫描**钉住「画布 vs 抽屉的判断只能有一处」，否则这个纯函数会变成没人用的摆设
  - **可达性契约 = 四路并集**：左栏静态项 + 动态列表项 + 设置区 + **画布内页签**（守卫 `tests/viewsRegistry.test.ts`）
  - ⭐ **抽屉外壳归 `AppDrawer.tsx`、内容归各组件**（`OfficeEmployeeDetailBody` 模式）—— 嵌套抽屉会把内容甩进 portal，外层看起来是空的；抽屉**非模态**（`mask={false}`）—— 遮罩会把"模块切换变便宜"这件事堵回去；跳转到 `workspace` 时抽屉主动让位（`close()`）
  - ⭐ **演示档纪律**：真实 API 优先，无后端的配置项（模型切换/检索权重/评测快照/守卫报表）用演示数据 + **`DemoBadge` 角标**（`data-testid="demo-badge"`）——把演示数据当真实数据展示比不展示更糟（守卫 `tests/demoBadgeGuard.test.tsx`）
  - **员工名册**`employees` → `components/pages/EmployeesPage.tsx`：卡片阵（头像 / 状态灯 / 能力标签 / 任务统计）+ 图谱背景；它是**虚拟员工模块的画布之一**
  - **虚拟办公室**`office` → `VirtualOffice.tsx`：卡通拟真场景（房间 + 人物坐在工位上）+ 右侧抽屉；入口在左栏「工位」组的**组首**（SPEC R6）
  - **员工工作台**`workspace` + `activeEmployeeId` → `EmployeeWorkspace.tsx`：对话 / 任务 / 动作账本三 tab（SPEC R3：**保留为独立页**，换整块画布而不是抽屉）
  - 任务台 `tasks`（编排页第三页签深链）/ 审批中心 `approvals`（虚拟员工模块画布）→ `WorkforceView.tsx`（`initialTab` 区分）
  - **主管（两级入口）**：`chief` 视图 = **主管·首页**（`ChiefHome.tsx`，左栏「工位」组第二位 —— 组首是办公室场景）；`chat` 视图 = **主管对话**（XStream+XMarkdown 流式、**员工动态条 `EmployeeActivityBar`**、引用来源面板、停止/截断重发/编辑、可控钉底）。主管**不是** EmployeeSpec（进注册表会生成 `consult_chief` 这类错误工具），前端存在感：左栏工位入口 / 名册主管卡 / 办公室主管位（`.office-chief`，不带 `.office-desk` ⇒ 不污染工位编制断言），守卫 `frontend/tests/chiefPresence.test.tsx` + `chiefHome.test.tsx`。
  - ~~**DAG 编排画布**~~ —— ⭐ **2026-12-05 切片 1 已整体删除**（SPEC 决策 60/70）。画布是运行期真图的**静态快照**：真图一变就得重导，而重导漏掉时没有任何测试会红。切片 1 的内核只有 3 个节点，这份 20 节点投影从一开始就与事实脱节 ⇒ 整体下线而不是修修补补。随之删除的还有它的守卫与变异锚点（守卫随功能同生共死）。编排页现在只剩「ActionBus 审计流水」+「任务台」两页签。
- **⭐ 虚拟办公室** —— 全局态势页, 与名册**互补**（名册回答"有谁", 办公室回答"此刻"）:
  - 后端 `app/tasks/office.py` 是**纯函数推导层**（不碰 DB / 不调 LLM）: 四态 `running` / `awaiting_approval` / `queued` / `idle` + **`unknown`**。⭐ 四态分组是状态机之外的**第二份状态名单** → 必须有锚点一致性守卫（分组 ∪ 终态 == 全部 TaskStatus）
  - ⭐ **`unknown` 必须存在**: 让"算出来是空闲"与"算不出来"**可区分**。降级（DB 查不到）时全员 `unknown` + 顶层 `degraded=true`, **绝不**显示成"全员空闲"（守卫: `test_office_endpoint.py`）
  - ⭐ **`waiting_approval_count` 独立于主状态**: 一个员工可能同时"在执行"且"有活卡在审批闸上", 合成一个必然丢一件信息。主状态回答"在不在动", 独立计数回答"有没有卡住"
  - 端点 `GET /api/office` / `GET /api/office/{employee_id}`（权限 `task:read`; **零 schema 变更** —— 全靠 repo 视图函数 JOIN / 聚合派生, 不建表不加列不加索引）
  - 前端 `api/office.ts` + `stores/office.ts`（10s 轮询: 单一计时器 + 丢弃过期响应 + 概览/详情**各自独立序号**）+ `styles/office.css`
  - ⭐ **四态 → 场景载体**（画面的语义契约，守卫 `frontend/tests/officeScene.test.tsx`）：执行中 = 屏幕里的代码条在滚 / 等审批 = 桌上待批文件 + 琥珀徽标 / 排队 = 号码牌 `×N`（**静止**）/ 空闲 = 杯口热气（**无徽标**）/ **未知 = 桌面留空** + 灰问号徽标。⚠️ 把"算不出来"画成"一杯热茶"就是在把一次数据库故障演成日常；⚠️ 排队是唯一**零循环动画**的状态（有活但没动）
  - ⚠️ **工位 = 固定座位**: 工位顺序 = `employee_id` 字典序, **前端故意不重排** —— 工位是固定座位, 人不该因为忙就换位置（位置跳变会让"盯着某个人看"失效）。座位从**靠墙的一排**开始按 API 顺序落座（far→mid→near，逐排 scale .88/.94/1 表达纵深）⇒ **DOM 顺序 = 视觉顺序 = 名单顺序**；共 9 个位置（6 占 3 空），空位落在最靠近观众的一排。⚠️ 空工位的 testid 用 `office-empty-desk-N`（避开 `office-desk-` 前缀）且 class 不带 `office-desk` ⇒ 不污染"有几个有人的工位"的断言
  - ⚠️ 办公室**不请求** `/api/employees`: 避免同一端点被两处轮询
  - ⚠️ 办公室**不假装实时**: in-flight 的工具调用根本不落库（`actions/bus.py` 只在执行完成后 `_record()`）—— 能给的只有"已持久化的事实"
- **⭐ 前端样式体系（2026-10-06 重构 → 2026-10-21 浅色迁移 → 2026-10-26 品牌双主题 → 2026-10-29 中性灰单主题 + 视图样式层，SPEC `specs/ia-restyle-spec.md`）**:
  - ⭐ **中性灰单主题**（2026-10-29，推翻 2026-10-26「浅/深双主题」）：品牌主色转冷灰 `--brand:#31363B`（hover `#3C4249` / active `#24292E` / soft `rgba(49,54,59,…)`），**语义色全部保留**（风险四级 / Agent 紫 / 检索青不动 —— 只换品牌主色与表面/描边）。`tokens.css` 只剩 `:root` 一块（`[data-theme="dark"]` 块整体删除）；`gen-tokens.mjs` 只解析 `:root`，只产 `tokens` 一张表；`theme/antdTheme.ts::buildThemeConfig()` **无 mode 参数**、恒 `defaultAlgorithm`；`stores/theme.ts` **整个删除**（不是留一个永远不变的 store）；`index.html` 删 `data-theme` 属性与首帧防闪烁脚本。
    - ⭐ **单主题 = 少一整套「两档必须对齐」的维护面**：双主题的真正成本不是多写一份色值，而是**每个字面量颜色 token 都得在两档各有一个、且两档的对比度各自重算** —— 少一档就少一整类必然漂移的 bug。
    - ⭐ **单主题三条纪律**（`tokens.css` 文件头 + `tests/themeTokens.test.ts` 同时声明）：
      1. **canvas 读不到 CSS var()** —— G6/G2 色板必须经 `useChartTheme()`/getter 取值（模块级一次 `getComputedStyle`）；会被 canvas 消费的 token 保持字面量
      2. **代码/审计/Shell 块恒暗** —— `--code-bg` 深底浅字，**不随主题反转**（`CodePane` 唯一封装）
      3. **演示数据必须带角标** —— `DemoBadge`；真实与演示在 UI 上必须可区分（守卫 `demoBadgeGuard.test.tsx`）
    - 继承浅色迁移三纪律的**机制**（对比度必须按底色重算）：发丝边实色 / 凹陷面更深 / 状态色重算 —— `tests/tokenContrast.test.ts` 全 token AA（文字 4.5:1 / 图形 3:1；`#379392` 钉死图形档专用；brief 次要文字 `#62727B` 仅 4.39:1 ⇒ 落 `#56636D`，**brief 值与 AA 冲突时 AA 赢**）
  - **⚠️ 表面层级**：浅色下 `--bg-app`（画布 `#F7F9FA`）比 `--bg-subtle`（卡片白）**深**，白卡靠"描边 + 极淡冷黑投影"浮起 —— 层级靠描边与投影，不靠背景深浅差
  - **token 单一真相源管线**：`styles/tokens.css`（`:root` 单块）→ `scripts/gen-tokens.mjs`（只解析 `:root`）→ `theme/tokens.gen.ts`（只产 `tokens`）→ `theme/antdTheme.ts` 的 `buildThemeConfig()` 常量。改色只改 tokens.css 然后跑 `npm run gen:tokens`（predev/prebuild 自动挂）；忘了重新生成会被 `tests/tokensGenSync.test.ts` 拦下。⚠️ 会被 canvas 消费的 token（G6 节点色 / G2 图表色经 `cssToken()`）必须保持**字面量**，不能写 var() 引用——`getPropertyValue` 返回未解析的 var() 字符串

## 存储层与运行时数据根（短版）

- ⭐ **本机现状（2026-10-20）**：运行时数据在 `C:/vrstaff-data`（`backend/.env` 的 `VRSTAFF_DATA_DIR`）；
  仓库里保留 `D:/vrstaff-data` 作为**默认值**（换机器可移植）。⚠️ **D: 是 USB 外接盘**，读它会挂住 ⇒ 别在 D: 上做批量 IO。
- **存储层不变量**（全文见 `docs/architecture.md`）：模型只加载一次（启动期预热）｜Neo4j 驱动进程级单例｜
  BM25 索引路径**必须**写 `settings.BM25_INDEX_PATH`（写 A 读 B ⇒ 检索恒空）｜
  ⚠️ 向量路不可用时**只降级不报错**（缺嵌入模型 ⇒ 只有 BM25；检索质量类失败先查集合行数）｜
  checkpointer / BM25 / 向量集合**按包 id 隔离**。
- ⚠️ **降级必须"看得见"**：重排降级的判别特征是检索日志出现 `重排服务不可用, 保持 RRF 顺序` ——
  **少了精排就是拿 RRF 原始顺序直接生成**，属静默质量降级，不是"正常路径"。

## 数字员工子系统（短版）

- **动作总线**（`app/actions/`）：所有副作用的**唯一收口点** —— 四档风险分级（READ / WRITE / EXTERNAL /
  DESTRUCTIVE，**缺省最严**）+ 幂等键 + 双闸（风险闸 / 审批闸）+ 审计流水。
  领域工具全部经它；内核的 5 个只读工具例外（守卫 `tests/actions/test_bypass_guard.py`）。
- **任务域**（`app/tasks/`）：任务是一等公民 —— 六表 + 乐观并发（`repo.py`）、**纯函数状态机**
  （`state_machine.py`）、自审批拦截（`approval.py`）、队列与巡检（`queue.py`）。
- **harness**（切片 3）：**初始化器**出计划 → **工作者**每步全新上下文 → **验收**按标准判定；
  三种预算（步数 / 工具调用 / 墙钟）在纯函数内核 `harness.py` 里；审批重入与 webhook 验签齐备。
- **办公室状态**（`office.py`）：纯函数推导，四态 + `unknown`（见上面前端一节）。
- **组织级事实记忆**（`app/memory/org_facts.py`）：只从 **DONE** 任务沉淀，带 `source_task_id`。

## L 层架构边界（L0-L5 学习路线）

项目新增 **5 层渐进课程结构**（详见 `LEARN.md`），既有 20 节点图 工业系统作为 **L0 工业基线**，新增 L1-L5 教学模块：

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
   20 节点图          LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent     判定模型 + 置信门控
   (参考对照)            Pydantic + Loader        Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测          (概率判定接入生产)
```

- **L0**：20 节点图 LangGraph + 混合检索 + 安全规则 + 文档导入 + 图谱 + 评测 + 前端（**v1 教学对照**，
  代码已删，只作历史讲法；当前真架构见 `docs/architecture.md`）
- **L1-L5**：`backend/app/learn/l{1,2,3,4,5}_*/` 目录下，按 **seams 签字 → RED → GREEN → REFACTOR** TDD 流程实施
- **L5**：`backend/app/learn/l5_typed_judgment/`，System One 判定模型（百炼 `decision-model-preview`）的 5 个 demo。**离线可跑**（零 key 零网络，用替身客户端）；⭐ 切片 1 起传输层搬进**教学包自己的副本** `l5_typed_judgment/_impl/decision_client.py`（生产侧的 `app/utils/decision_client.py` 已随旧编排删除 ⇒ 副本必须**自足**，不许反向 import 生产层）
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

## 环境配置

- `backend/.env`（从 `.env.example` 复制）：必须配置 `DEEPSEEK_API_KEY`
- Neo4j: Docker 容器 `vrstaff-neo4j`，bolt://localhost:27687（HTTP 27474），neo4j/password
- 向量库: **Milvus**（`app/retrieval/chroma_store.py` 是端口适配器——文件名与 Chroma 风格 API 是为了调用方 `graph_rag`/`ingest` 零改动；元数据序列化成 JSON 存动态字段，别按 Chroma 的列式 schema 理解）
- SQLite: `backend/data/conversations.db`（零配置）
- Embedding/Rerank: **进程内本地推理**（`app/utils/embedding_client.py`）：bge-m3 嵌入 + bge-reranker-v2-m3 cross-encoder 重排，模型从 `settings.MODELS_DIR` 加载。⚠️ **加载只在启动期预加载发生**（请求路径不再加载模型）—— 预热被 `VRSTAFF_DISABLE_MODEL_WARMUP=1` 关掉时，向量路不可用，除非显式设 `MODEL_LOAD_ON_REQUEST=true`。⚠️ **Infinity 容器已废弃**，`docker-compose.yml` 里没有它；重排走 `sentence_transformers.CrossEncoder`（零新增依赖）
- ⚠️ **`RERANK_API_URL` 已无调用方**：曾经 `retrieval/reranker.py` 打 7997 端口的 Infinity 服务，该服务早已从 compose 移除 ⇒ 每次重排抛 `AttributeError` → 被 `graph_rag` 降级吞掉 → 整层精排静默缺失。现在 `retrieval/reranker.py` 只是薄壳，转调本地 `embedding_client.rerank` 并做 `score` → `relevance_score` 键名归一
- BM25 索引: 配置 `BM25_INDEX_PATH`（默认 `D:/vrstaff-data/sqlite/bm25_index.pkl`），进程内 rank_bm25 + jieba。⚠️ `seed_data.py` 必须写 `settings.BM25_INDEX_PATH`（写 A 读 B ⇒ 读到的永远是空索引）。⚠️ 2026-10-05 起**持久化格式为 JSON**（存 `{format:2, ids, texts}`）—— 旧 pickle 索引不可读，需重跑 `./start.sh seed` 重建
- LLM: **provider 无关**（`app/utils/llm.py` 的 `LLM_PROVIDERS` 预设表 + `LLM_PROVIDER`/`LLM_PROTOCOL`/`LLM_API_KEY`/`LLM_BASE_URL`/`LLM_MODEL`）。当前默认 **MiniMax-M3**，走 OpenAI 兼容端点 `https://api.minimax.cn/v1`（国际站 `api.minimax.io/v1`），Key 走 `LLM_API_KEY` 注入。⚠️ 把 thinking token 计入 `max_tokens`，别把 `LLM_MAX_TOKENS` 调小于 8192；⚠️ temperature 范围 [0,2]。旧配置 `DEEPSEEK_*` 保留为 provider 预设之一

## 技术栈

| 层级 | 技术 |
|------|------|
| LLM | **provider 无关**（`utils/llm.py` 预设表：minimax / deepseek / openai / anthropic）；当前默认 **MiniMax-M3**（OpenAI 兼容协议） |
| Embedding | BGE-M3，**进程内本地推理**（`utils/embedding_client.py`，懒加载 + 文本级 LRU 缓存） |
| Reranker | BGE-reranker-v2-m3 cross-encoder，进程内（无 FlagEmbedding 时回退 `CrossEncoder`） |
| 关键词检索 | BM25 (rank_bm25 + jieba, 进程内) |
| Agent 编排 | LangGraph + LangChain（**3 节点单 agent 内核**） |
| 向量数据库 | Milvus 3.x（`retrieval/chroma_store.py` 是端口适配器）|
| 图数据库 | Neo4j 5.x (Docker) |
| 后端 | Python 3.11 + FastAPI |
| 前端 | React 18 + Ant Design 5 + Zustand + TypeScript + Vite |
| 持久化 | SQLite |
| 评估 | 包黄金集（`packs/<id>/eval/golden.yaml`）+ 确定性检查层 + 动作守门套件 |
| 容器 | Docker Compose |

## 换领域时的 Checklist（⭐ 按包换域，零产品代码改动）

**管线机制不动。一个垂类的全部声明都在 `packs/<new_id>/` 里**（ADR-0006）：

1. **建包目录** `packs/<new_id>/`：`pack.yaml` + `knowledge/`（文档）+ 可选 `kg/` + `eval/` + `tools/`
2. **写 `pack.yaml`**（字段级校验，不一致 = **拒绝加载**，不降级）：
   `id` / `name` / `description` / `persona`（人设）/ `welcome`（欢迎语 + 推荐问题）/
   `knowledge`（`docs` 目录 + 可选 `graph.schema` / `graph.seed`）/
   `safety`（`notices` 常驻+条件条款 / `confidential` / `redaction.rules`）/
   `employees`（岗位：显示名 / 职责 / `handoff_to` / `tools` 绑定）/ `tools`（`mcp_servers[]` / `builtin[]`）
3. **放文档**：`packs/<new_id>/knowledge/**` —— BM25 路**不依赖 Milvus 与嵌入模型**（包内文档是磁盘文件）⇒ 最小部署也有语料
4. **安规**：条款文案与关键词**逐字写清**（评估门禁按字面量检查条款覆盖率）⇒ 改措辞要同步改评估口径
5. **岗位**：名册由包派生（`app/packs/employees.py`）；岗位要接工具就用 `employees[].tools` 绑定
   （主管 ⇒ 全部 server 的工具；员工 ⇒ 只有自己声明过的）
6. **图谱（可选）**：`kg/schema.yaml`（白名单）+ `kg/seed.json`（种子）⇒ 启动期 `graph` 阶段按包幂等导入
7. **评测**：`eval/golden.yaml`（新口径 `expected_notices` / `must_not_include` / `expected_transfer_group` / `expected_redaction`）
8. **切包**：激活包 id（`app/packs/runtime.py` 激活包单例）⇒ 存储按包 id 隔离（向量集合 / BM25 索引 / checkpointer 库文件）
9. **零产品代码改动** ⇒ 由 `tests/test_domain_literal_scan.py`（**清单从 `packs/*/pack.yaml` 现算**
   + **零容忍** ⇒ 实测产品代码 **0 处**包字面量；探针 `probe_domain_literal_scan_red.py` 5/5 自证红）
   与 `tests_e2e/test_e2e_hr_pack_acceptance.py`（最小包接入验收）守着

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
- 端到端验证必须走**浏览器真实路径** `localhost:3100/api/*`（经 vite 代理），
  不要直连后端端口——直连会绕过"前端到底连了谁"这个致命问题
- 改完先确认端口归谁：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime
- **判"是不是新进程"用 PID + StartTime，不要靠 SSE 事件顺序**（2026-10-10 修正）：
  `Get-NetTCPConnection -LocalPort 18000` 看 PID 与 StartTime 是**权威**判据
- 重启后端：`python -m uvicorn app.main:app --host 0.0.0.0 --port 18000`

## 排查线索（本机实测踩过的坑）

- 检索恒空 ⇒ 先查**语料有没有进索引**（启动期导入阶段 `VRSTAFF_PACK_IMPORT_STAGES`），
  再查 BM25 索引路径是不是写 A 读 B；向量路还要查嵌入模型有没有预加载（查集合行数）。
- 「重排服务不可用, 保持 RRF 顺序」出现在日志里 ⇒ 精排缺失，属**静默质量降级**。
- 答案里少条款 ⇒ 查包的 `safety.notices`（常驻 `always: true` 由合规层确定性保证）。
- 动作没落库 ⇒ 对话里的写操作被**会话作用域**的风险闸拦下了（`app/actions/conversation.py`）。
- 前端连不上 ⇒ 端口 18000 + vite 代理 + 老进程（见上一节）。

## 文档地图

| 想找什么 | 去哪 |
|---|---|
| 当前架构的**取舍理由**（五条原则 → 代码落点） | `docs/architecture.md` |
| 领域词汇（一个概念一个名字） | `CONTEXT.md` + `docs/learning/glossary.md` |
| 实施台账（每个切片做了什么、什么还没验） | `docs/baseline/slice1-implementation-status.md` |
| 守卫清单（守什么、锚在哪） | `docs/baseline/guard-ledger.md` |
| 工程判据与工艺（踩过的坑） | `docs/lessons/` |
| v1 架构（已删除，只作历史） | `docs/archive/` |
| 规约（需求 / Agent / 安全 / 权限） | `specs/` |
| 设计（架构 / API / 图谱 Schema） | `design/` |
| E2E 测试口径 | `docs/e2e-testing.md` |

## 标尺数字（口径与真相源）

- **48 条黄金集**（答案文本套件）—— 真相源 = **包**声明的 `packs/<id>/eval/golden.yaml`；
  动作守门套件读**仓库级** `specs/task-action-golden-set.json`（9 条，跨岗位的动作账本语义）。
- 内核图(3 节点) —— 真相源 = 编译后的内核图（`app/kernel/router.py`）。
- **3400+ 条后端测试** / **1100+ 条前端测试** —— **下界写法**；精确数字是**生成产物**
  （`python -m scripts.dev.readme_test_counts --write` → `docs/test-counts.json` + README），
  **手写必红**。
- ⭐ **切片 4 的终点标尺表** = `docs/baseline/slice4-final-baseline.md`（+ `.json`）——
  也是**生成产物**（`python -m scripts.dev.measure_slice4_final --write` 刷新，
  `--check` 查过期）⇒ **手写必红**；起点（切片 0 的冻结快照）在
  `docs/baseline/slice0-baseline.md` ⇒ 两者合起来回答「重构改成了什么样」。
- ⛔ **不许拿绝对值冒充比例**：「token ≤ 基线 60%」的**基线数**仍缺（切片 0 决定不采）。
- ⛔ **skip ≠ 通过**：浏览器级 e2e（Playwright）**已跑通完整栈**（4-17 复跑整轮
  **227 passed / 4 skipped / 0 failed**，231 条用例），但**仍有 4 条 skip 是环境事实**
  （`chat` 2 条需向量检索 / `entryOutcome` 1 条需可预览文档 / `uxv6Evidence` 1 条需
  `EVIDENCE_DIR`）⇒ **环境满足后它们会自动恢复运行**，在那之前它们**不算通过**；
  真模型档已于 4-x 重跑通过（48 条，门禁通过）。
