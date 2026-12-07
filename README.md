<div align="center">

# VRstaff

**企业级 Agent + RAG 学习项目** · LangGraph 1.x Supervisor + 数字员工执行层

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![LangGraph 1.x](https://img.shields.io/badge/langgraph-1.x-00C4B3.svg)](https://github.com/langchain-ai/langgraph)
[![Backend Tests](https://img.shields.io/badge/backend-3389%20passed-success)](./backend/tests)
[![Frontend Tests](https://img.shields.io/badge/frontend-1136%20passed-success)](./frontend/tests)
[![L0~L5](https://img.shields.io/badge/levels-L0~L5-blueviolet)](./LEARN.md)
[![TDD](https://img.shields.io/badge/methodology-TDD-red)](./CONTRIBUTING.md)

[项目简介](#-项目简介) · [快速开始](#-快速开始) · [数字员工](#-数字员工-企业智能员工) · [学习路线](#-学习路线) · [架构](#-架构) · [面试备战](#-面试备战) · [贡献](#-贡献)

</div>

---

## 📖 项目简介

VRstaff 是一个面向 **2026 企业级 Agent + RAG** 的学习与面试准备项目,由两层组成:

- **L0 问答工业基线** —— LangGraph **Supervisor 多智能体**:LLM 用 function calling 语义调度 4 个专业 subagent,带 **AsyncSqliteSaver 多轮记忆**、**interrupt 真 human-in-the-loop** 故障诊断、**五路混合检索**、**MCP 工具生态**、**真流式 SSE**、**自建 trace 可观测**、**引用溯源**与权限纵深防御。
- **数字员工执行层** —— 把系统从"会答 chatbot"升级为"**会干活**":虚拟员工具备 **四档风险闸**、**幂等动作总线**、**9 状态任务机**、**审批往返**与**动作账本**,每个岗位挂自己的能力服务器（**由领域包声明**,不是写死在产品代码里）。
- **L1-L5 课程** —— 33 个 vertical slice demos,按 **TDD(Red → Green → Refactor)** 实施,覆盖 LangChain LCEL/Runnable/Pydantic、LangGraph ReAct/Plan-and-Solve/Self-Reflect/Checkpoint、Agentic RAG、Multi-Agent Supervisor、缓存/限流/可观测/安全,以及 **L5 结构化判定层**(Choice / Noul / Score 原语 + 置信门控)。

### 适用人群

- 🎯 AI 应用开发 / RAG 工程 / 智能体开发岗求职者
- 📚 想系统学习 LangChain/LangGraph 技术栈的开发者
- 🏗️ 想搭建可落地企业 RAG 系统的工程师

### 核心亮点

**问答基线**

- ✅ **Supervisor 多智能体编排**(LLM bind_tools 语义调度 subagent,静态意图映射降级;安全合规层强制收敛不可绕过)
- ✅ **真 human-in-the-loop**(LangGraph `interrupt()` 挂图等用户补充取证,`Command(resume)` 恢复——不是字符串标记的模拟)
- ✅ **真流式 SSE**(`astream_events` 逐 token 推送,TTFT = LLM 首个 token,而非整节点跑完的假打字机)
- ✅ **Durable execution**(AsyncSqliteSaver checkpointer,thread_id=会话,多轮记忆服务端承载)
- ✅ **MCP 工具生态**(tools/list 动态发现 → JSON Schema 转 pydantic → StructuredTool;检索源/工具源双身份)
- ✅ **五路混合检索**(向量 + BM25 + 知识图谱 + 外部知识库 + MCP/API 扩展源 → RRF 融合 → cross-encoder 重排)
- ✅ **自建轻量可观测**(callback 采集节点/LLM/工具 span 入 SQLite,耗时/token/错误率聚合——FinOps for Agents)
- ✅ **引用溯源**(检索 chunk 来源随 SSE 下发,前端来源面板)

**数字员工执行层**

- ✅ **四档风险闸**(`READ` 自动 / `WRITE` 可逆写自动+审计 / `EXTERNAL` 需审批 / `DESTRUCTIVE` 不可逆+确认),**缺省最严**——未声明档位一律按 DESTRUCTIVE
- ✅ **幂等动作总线**(`sha256(task|step|tool|规范化args)`,重放=读结果,不重复执行)
- ✅ **真审批往返**(动作停 `PENDING_APPROVAL` → 任务挂起 → 人批 → 恢复驱动重放 → 收敛 `DONE`)
- ✅ **9 状态任务机**(`PENDING→PLANNING→PLANNED→EXECUTING→WAITING_APPROVAL→VERIFYING→DONE`,终态不可迁出)
- ✅ **虚拟员工 + 随包携带的 MCP 工具**(岗位↔能力绑定写在**领域包**里:包声明 server、岗位声明自己绑了哪些 ⇒ 换垂类只改包)

**工程**

- ✅ **5 层渐进课程**(L0 工业基线 → L5 结构化判定,TDD 严格实施,每个 demo 都有测试)
- ✅ **可执行的完整性门禁**(`make demos` 校验 demo ↔ 测试配对、`make audit-docs` 校验注释规范,两者均为 CI 硬门禁)
- ✅ **可执行的架构守卫**(`tests/actions/test_bypass_guard.py` AST 扫描:任何绕过动作总线直连 MCP 传输层的位置即红)
- ✅ **可直接写简历 / 上面试**(后端 3389 条 = L0 工业基线 3170 + L1~L5 教学 219；另有前端 1136 条 + E2E 四档共 51 条 + 意图黄金集 48 条 + 任务黄金集 9 条)
  （⚠️ 口径：后端 = `pytest tests/ --collect-only -q` 的**收集数**；通过/跳过数随环境变化，README 不缓存它 ⇒ 要看现值请跑一次 pytest；
  L0/L1~L5 按 `tests/learn_l1..l5/` 目录切分，其余算 L0；
  **N / A / B / M 由 `python -m scripts.dev.readme_test_counts --write` 生成**，不手写 ⇒ 两处徽章与正文永远同值）

---

## 🚀 快速开始

### 前置要求

- Python 3.11+
- Node.js 18+
- Docker(Neo4j 5.x + Milvus 3.x)
- DeepSeek API Key
- Git
- **ripgrep(`rg`)** — 诊断 Agent 的代码仓检索走 `rg`,缺失时回落到 Python
  扫描,而 Python 回落**只扫** `.java/.py/.xml/.yml/.yaml`(不含 `.js/.ts`),
  于是 `test_code_search.py` 会因"检索不到 .js 文件"而红。安装:
  `winget install BurntSushi.ripgrep.MSVC`(装完需重开 shell 才会进 PATH)。

### 一键启动(推荐)

```bash
# 1. 克隆仓库
git clone <repo-url>
cd VRstaff

# 2. 配置环境(必须)
cp backend/.env.example backend/.env
# 编辑 backend/.env,至少填写:
#   DEEPSEEK_API_KEY=sk-xxx                  # DeepSeek API Key
#   JWT_SECRET_KEY=<python -c "import secrets;print(secrets.token_urlsafe(32))">
#                                            # ≥32 字节,启动时强制校验

# 3. 启动全部(Neo4j + Milvus → 本地模型下载(首次,约 4.5GB) → seed → 后端 + 前端)
./start.sh            # Windows: 双击 start.bat 或 cmd 下运行

# 4. 浏览器访问
# - 前端:http://localhost:3100
# - 后端 API:http://localhost:18000/docs
```

> ⚠️ 端口在 `frontend/vite.config.ts`(3100,`/api` 代理到 18000)与
> `backend/.env` 的 `PORT` 各定义一次。改端口要**两边同时改**,单改一边前端
> 会 404。

### 首次登录

管理员账号由初始化脚本创建,密码来自 `backend/.env` 的 `ADMIN_SEED_PASSWORD`;
留空则生成随机密码并打印在启动日志里(`GET /api/taskmeta/health` 附近)。
修改后在【管理 → 用户管理】里改。

### 手动启动

```bash
# 后端
cd backend
pip install -r requirements.txt
python -m app.main

# 前端(另一个终端)
cd frontend
npm install
npm run dev
```

### 运行测试

#### 四档 E2E 体系（选档位前先看这张表）

| 档位 | 命令 | 需要什么 | 覆盖什么 | CI |
|---|---|---|---|---|
| **进程内** | `make test-safe` | 无 | 单元 / 集成 / 守卫（1900+） | ✅ |
| **真实进程** | `make test-e2e`<br>`make test-e2e-offline` | 无（假 LLM） | API · SSE · 状态机 · **审批闭环** · 队列巡检 | ✅ 跑 offline |
| **浏览器级** | `make test-browser-e2e` | Node | 组件树与**渲染后**才可见的东西 | ✅ |
| **全真链路** | `make test-e2e-full` | Docker + 真模型 | Milvus / Neo4j 在环的摄取→召回→权限隔离 | ❌ 只跑本机 |

四档**互补而非替代** —— 本项目最典型的形态就是"某一层全绿、另一层断裂"：
API 层返回的 `duties` 是对的、纯函数也测对了，但用户在工作台看到的仍是错的那段文字。

```bash
# 最快的一档（不需要 key / Docker / 浏览器）
make test-e2e-offline     # 39 条, 约 5 分钟

# 浏览器级（首次需 npx playwright install chromium）
make test-browser-e2e     # 6 条, 约 35 秒

# 全真链路（需先起容器）
docker compose -f docker/docker-compose.yml up -d milvus neo4j
make test-e2e-full        # 5 条, 约 1.5 分钟

# 真模型冒烟（切片 1 验收用：需 backend/.env 里有真 key；离线档整档跳过）
cd backend && pytest tests_e2e/test_real_llm_smoke.py -v   # 10 条, 约 2.5 分钟
```

> 逐档的用例地图、各档已知限制、每轮抓到的缺陷，见
> [`docs/e2e-testing.md`](docs/e2e-testing.md)。

#### 常规测试

```bash
# 全部测试(生产链路 + L1-L5 课程)
cd backend
pytest tests/ -q

# 仅 L1-L5 课程(纯 mock,无需基础设施与 API Key)
pytest tests/learn_l1 tests/learn_l2 tests/learn_l3 tests/learn_l4 tests/learn_l5 -q

# 黄金评估集(48 条意图 + 9 条任务用例,LLM 依赖有效 API Key)
python -m app.evaluation.runner --dry-run    # 只验结构
python -m app.evaluation.runner --limit 5    # 快速冒烟
python -m app.evaluation.runner --suite task # 只跑任务门禁

# ⭐ 守卫有效性验证: 破坏产品行为, 确认对应守卫**真的会红**
#   一个永远绿的守卫和一个没有守卫, 安全水位完全等价 —— 而前者更危险,
#   因为它给人虚假的安全感。已在 CI 里作为门禁。
python scripts/dev/verify_e2e_catches_regressions.py
```

> ⚠️ **跑全量时进程可能原生崩溃(退出码 `-1073741819` / `-1073740791`)**
> —— 那是 `STATUS_ACCESS_VIOLATION` / `STATUS_STACK_BUFFER_OVERRUN`,
> **不是测试失败**:输出里 0 个 FAILED/ERROR,进程在 ~40%~80% 处直接死掉。
>
> 原因是内存:bge-m3 嵌入模型约 2GB,加上 pymilvus / torch 等原生库,
> 单个 pytest 进程跑完 1900+ 用例后常驻内存持续上涨,触发原生扩展崩溃。
> **这就是 `make test-safe` 存在的原因** —— 它分 4 批跑,而不是绕过这个问题。
>
> 变通办法:分批跑,每个进程只装一次模型,峰值内存减半。
> ```bash
> # PowerShell: 按文件分 4 批, 逐批执行(任一批失败会立刻看到是哪一批)
> $files = Get-ChildItem tests -Recurse -Filter "test_*.py" | % { $_.FullName } | Sort-Object
> $n = [math]::Ceiling($files.Count / 4)
> 0..3 | % { pytest @($files | Select-Object -Skip ($_*$n) -First $n) -q }
> ```
>
> ⚠️ **切勿并发跑两个 pytest**。它们会争抢 Neo4j / Milvus / stdio MCP 子进程,
> 表现是**CPU 几乎不动但任务不结束**(阻塞而非计算),看起来像卡死。
> 一次只跑一个。
>
> 根因修复方向:给 fixture 加 `embed_client` 之类的进程级单例释放,
> 或把重模型加载移出 pytest 进程。

或者使用 Makefile:

```bash
make help              # 查看所有可用命令
make test              # 跑全部后端测试
make test-learn        # 仅跑 L1-L5
make demos             # 列出全部 33 个 demo 及其配对测试(缺测试则非 0 退出)
make audit-docs        # 审计 L1-L5 模块注释规范
make lint              # ruff 检查
make test-cov          # 测试 + 覆盖率
make install-frontend  # 安装前端依赖
make lint-frontend     # 前端 lint
make build-frontend    # 构建前端生产包

# 前端测试(package.json 没有 test script, 直接用 vitest)
cd frontend && npx vitest run
```

### 单独运行某个 demo

每个 demo 都是独立可运行的模块(下面以 L3.07 死循环防护为例):

```bash
cd backend
python -m app.learn.l3_single_agent.l3_07_loop_protection
python -m app.learn.l5_typed_judgment.l5_02_noul_rag_gate   # L5 全部离线可跑
```

---

## 🤖 数字员工(企业智能员工)

问答系统答得再好也只是"会答"。数字员工层让它**接单、干活、要审批、留痕**。

### 名册由**领域包**决定

名册不再写死在产品代码里 —— 它由**当前激活的领域包**声明（`packs/<id>/pack.yaml` 的
`employees[]`）。当前包里只有两个岗位：

| employee_id | 岗位 | 能力服务器 | 风险档 | 可转交 |
|---|---|---|---|---|
| `it_support` | IT 服务台 / 技术支持工程师 | `it_forensics` IT 取证工具（**随包携带**）<br>`it_ticketing` IT 工单工具（**随包携带**，切片 3） | READ<br>**EXTERNAL** | HR 助理、主管 |
| `hr_assistant` | HR 助理 / 人事行政专员 | **无**（没绑定业务系统 ⇒ 如实说「接不了」） | — | 主管 |

> ⚠️ 岗位**没有**领域知识内容（intents / 实体 / 图谱标签）时，检索走共享知识库。
> 这是**已知且有意的边界**，UI 不得暗示它们具备未验证的领域能力。
> 换垂类只改包，不改产品代码。

### MCP server：随包携带 + 内置两件套

- **随包携带**（决策 25）：脚本放在包内 `tools/<name>.py`，由包声明
  `tools.mcp_servers[]`、岗位用 `employees[].tools` 绑定 ⇒ 包可以整体搬走。
  例：IT 包的 `it_forensics`（只读取证工具，READ 档）与
  `it_ticketing`（IT 工单工具，**EXTERNAL 档** —— 切片 3 加的
  **审批链载体**：每条动作都要等人工批准 ⇒ 「没批就绝对没干」这件事
  才有真实的对象可测）。
- **内核内置**（决策 26）：`backend/mcp_servers/workspace_server.py`（read/write/edit，WRITE）
  与 `shell_server.py`（bash，DESTRUCTIVE）—— 脚本随产品发布，路径相对产品根解析。
  ⚠️ 内置 server **默认不启用**：包里要用得显式声明 `tools.builtin[]`。

> ⚠️ 2026-12-07 切片 2 · 2e-3：`backend/mcp_servers/` 下原有的 4 个演示 server
> （`hr_server` / `finance_server` / `sales_server` / `ops_server`）**已删除** ——
> 它们是「写死的岗位专属工具」，与被删掉的「写死的员工美术资产」是同一种病。
> 审批往返（见下）随 EXTERNAL 档工具一起在**切片 3** 回来。

### 审批往返(演示主线)

```
建任务 → run → 触发 EXTERNAL 动作
  → 落 PENDING_APPROVAL,任务 CAS 到 WAITING_APPROVAL,chat 流结束
  → 人工在审批中心定案
  → resume_after_decision 重放已批动作(命中幂等键,不重复执行)
  → 动作转 EXECUTED 并回写审批人 → 任务收敛 DONE
```

审批**请求**走 SSE 入流(实时弹提示);审批**结果**由前端轮询感知——
因为动作停 `PENDING_APPROVAL` 时那条流已经结束,"你批了"送不回已关闭的流。
这是 SSE 生命周期的固有边界,不是漏做。

### 跑一遍真实闭环

⚠️ 旧的 `python demo_e2e_mcp.py` **已随切片 2 · 2d 删除**（它依赖那四个演示
MCP server，而那些 server 已退场 ⇒ 命令不存在了）。

现在的真实闭环入口是**后端 e2e 档**（自带假 LLM，确定性成立、不需要真 key）：

```bash
cd backend
pytest tests_e2e/test_e2e_approval_loop.py -m e2e --offline-llm -v
```

它跑的就是上面那条主线：建任务 → 触发 EXTERNAL 动作 → 落 `WAITING_APPROVAL`
→ 人工定案 → 重放动作 → 任务收敛 `DONE`，并**在效果层断言**
（IT 工单状态文件里**批之前一张都没有、批完真的多一张、拒了还是零张**）。

### 执行语义(承重墙,改动前先读)

- **风险档缺省最严**:未声明 / 空串 / 未知名 / 不可哈希的声明,一律按 `DESTRUCTIVE`,**且不抛异常**。缺省宽松 = 静默越权。
- **幂等键不含 `risk_level`**:这是刻意取舍。若风险档上调就换键,"已执行过"的保护会失效,不可逆动作被执行两次。
- **自审批在纯函数层拦截**(比较本次请求审批人,而非库内 NULL)。API / 定时 / 测试都绕不掉。
- **所有副作用只经 `ActionBus`**,`tests/actions/test_bypass_guard.py` 用 AST 扫描强制。
- **`repo.compare_and_set_status` 是任务状态的唯一写入口**,内置转移表校验。

---

## 📚 学习路线

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
   Supervisor 多智能体     LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent      Choice / Noul / Score
   checkpoint + HITL       Pydantic + Loader       Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测            段落门控 + 置信门控
```

| 级别 | 主题 | Demo 数 | 状态 |
|------|------|---------|------|
| **L0** | 工业基线(Supervisor / checkpoint / HITL / 真流式 / 工具生态) | — | ✅ |
| **L0+** | 数字员工执行层(动作总线 / 任务机 / 审批 / 5 员工 / MCP 能力) | — | ✅ |
| **L1** | LangChain 核心筑基(LCEL/Runnable/Pydantic/Loader) | 6 | ✅ |
| **L2** | 生产级 RAG 全链路(切片/Retriever/Rerank/Reorder) | 7 | ✅ |
| **L3** | LangGraph 单智能体(StateGraph/ReAct/Plan/Self-Reflect/Checkpoint/Loop/Streaming) | 8 | ✅ |
| **L4** | 高阶生产(Agentic RAG/Multi-Agent/缓存/限流/可观测/安全) | 7 | ✅ |
| **L5** | 结构化判定(System One 判定模型接入 / 段落门控 / 置信门控) | 5 | ✅ |

**总计:33 个 demos,全部按 TDD vertical slicing 实施,且每个 demo 都配有测试**

完整性由两道可执行门禁保证(CI 硬门禁,失败即阻断 PR):

```bash
make demos          # 列出 33 个 demo ↔ 测试配对;有 demo 缺测试则退出码 1
make audit-docs     # 审计每个模块 docstring 的 级别/SPEC/设计思路/抽象映射/运行方式
```

📖 完整学习路线详见 **[LEARN.md](./LEARN.md)**
🎯 面试考点速查详见 **[docs/learning/interview-qa.md](./docs/learning/interview-qa.md)**
📚 术语表详见 **[docs/learning/glossary.md](./docs/learning/glossary.md)**
🤖 数字员工子系统详见 **[docs/interview/06_digital_workforce.md](./docs/interview/06_digital_workforce.md)**

---

## 🏗️ 架构

### 四层架构

```
┌────────────────────────────────────────────────────────────────┐
│  Frontend      React 18 + Ant Design 5 + @ant-design/x + Zustand│
│  浅色单主题设计系统 · 员工名册(首屏) · 员工工作台 · SSE 真流式   │
│  员工动态条(受理人/动作流水/等审批) · 引用来源面板 · 思考链路带  │
├────────────────────────────────────────────────────────────────┤
│  API Layer     FastAPI + Uvicorn  (:18000)                     │
│  /chat(SSE) · /employees · /tasks · /approvals · /extensions  │
│  /traces(可观测) · /documents · /graph · /stats               │
├────────────────────────────────────────────────────────────────┤
│  Agent Layer   LangGraph 1.x Supervisor 图 (20 真节点 + 2 入口标记) │
│                                                                │
│  问答主干:                                                     │
│  intent ──→ entity ──→ supervisor (LLM bind_tools 调度)         │
│                ├─→ knowledge_agent ──┐                          │
│                ├─→ business_agent  ──┤                          │
│                ├─→ troubleshooting ──┼→ diagnostic_gate ─┐     │
│                ├─→ claim_agent     ──┤                   │     │
│                └─→ general_conversation ──────────────────┤     │
│                                      safety_compliance ←┘(强制收敛)│
│                                                ↓                 │
│                                          answer_fusion → END     │
│                                                                │
│  ⭐ 数字员工分支 (state 带 task_id 即进入):                      │
│     employee_dispatch ──→ 5 个 *_employee 节点                  │
│        │                        │                              │
│        └─→ handoff ─────────────┘ (防环, 跳数上限)            │
│                ↓                                               │
│          每个员工节点: 工具循环 ──→ ActionBus(幂等+双闸+审计)     │
│                            │                                     │
│                            ├─ EXTERNAL/DESTRUCTIVE → 待审批挂起   │
│                            │        ↓                            │
│                            │   resume_after_decision 重放 → DONE  │
│                            ↓                                     │
│                      safety_compliance ←(员工分支同样强制收敛)   │
│                                                                │
│  ⭐ AsyncSqliteSaver checkpointer (thread_id: 任务路径=task_id,  │
│     对话路径=conversation_id; 两者谱系隔离)                     │
│  ⭐ interrupt() 真 HITL: 诊断等用户贴日志 → 挂起 → resume 恢复    │
├────────────────────────────────────────────────────────────────┤
│  Data Layer                                                     │
│  ├─ Milvus 3.x          向量检索(faqs + documents, 权限元数据下推)│
│  ├─ 本地 bge 模型        bge-m3 嵌入 + bge-reranker 重排(进程内)  │
│  ├─ BM25 (进程内)       rank_bm25 + jieba 关键词检索             │
│  ├─ Neo4j 5.x (Docker)  知识图谱(EntityLink → 多跳扩展)          │
│  ├─ WeKnora / MCP       外部知识库 + 4 个 demo MCP server        │
│  └─ SQLite              对话 / traces / checkpoint /            │
│                         tasks·task_events·task_actions·         │
│                         task_approvals·org_facts·task_queue     │
└────────────────────────────────────────────────────────────────┘
```

**编排要点**(面试高频,详见 [docs/interview](./docs/interview)):

- **Supervisor 语义调度**:每个 subagent 是一个 tool,LLM 读 description 选择;静态意图映射仅作降级;所有业务路径(含数字员工分支)强制收敛安全合规层
- **真流式**:`graph.astream_events(v2)` 监听 `on_chat_model_stream`,答案节点白名单过滤(intent/entity 元数据调用不推送)。员工节点在运行时并入白名单
- **HITL**:中断点在独立幂等 gate 节点——LangGraph 恢复时重执行整个节点,拆出来业务节点(检索/LLM)不重跑
- **工具生态**:`agents/tools/registry.py` 统一注册中心(builtin + MCP 动态发现),同名冲突 builtin 优先,MCP 服务器掉线优雅缺席
- **员工能力是运行时发现的**:`pkgutil` 扫 `app/domain/employees_profiles/`,新增一个带 `EMPLOYEE` 的模块就多一个员工,流式白名单与侧栏自动跟随

### 前端设计系统

> ⚠️ 本小节的每一个色值/刻度都与 `frontend/src/styles/tokens.css` **逐字一致**（PRD F-04-a）。
> 改了 token 忘了改这里 ⇒ `backend/tests/test_readme_design_tokens_guard.py` 会红。

- **浅色单主题**(2026-10-21 由暗色迁来;无主题切换,全站无 `data-theme`),`tokens.css` 是唯一真相源,`themeTokens.test.ts` 扫描禁值
- **冷灰白纸面**:画布 `#F1F4F7` / 面板与侧栏 `#FFFFFF` / 凹陷面 `#EEF1F4` / 卡片白浮起(描边 + 极淡冷黑投影)
- **锐利质感只花在结构层**:圆角档位 `2px / 6px / 8px / 12px / 16px`(控件 8 / 卡片 12 / 大面板 16)、实色发丝边 `#E4E9ED`、全局无噪点
- **辉光只作状态编码**:仅 4 个位置(员工在线灯 / 运行中节点 / 待审批徽标 / 风险升级徽标),且守卫测试强制
- **强调色近黑冷灰 `#31363B`**(主色),辅助色浅青 `#379392`(只作图形)与淡靛紫 `#635B99`(Agent 数字员工);禁蓝紫渐变
- **字号阶梯 `12px / 14px / 16px / 20px / 24px / 32px`**(表格另有一档 12px),行高 1.5(正文)/ 1.3(标题),动效刻度 `150ms / 200ms / 250ms`
- **文字 token 对比度 ≥4.5:1 有测试兜底**(历史上发生过 `--text-tertiary` 掉到 3.5:1 的真实回归)
- **样式层**:全局外壳(侧栏 + 顶栏)在 `styles/shell.css`,内联样式正按视图逐个收进样式层

### 项目结构

```
VRstaff/
├── backend/                       # Python 后端
│   ├── app/
│   │   ├── actions/               # ⭐ 数字员工承重墙
│   │   │   ├── risk.py            #    四档风险闸(缺省最严)
│   │   │   ├── bus.py             #    ActionBus 幂等+双闸+审计(唯一副作用收口)
│   │   │   └── resume.py          #    审批定案后的恢复驱动
│   │   ├── tasks/                 # ⭐ 任务域: repo(六表) / state_machine(9状态)
│   │   │                              approval / handoff / queue / runner
│   │   ├── memory/                # ⭐ 组织级事实记忆(只从 DONE 任务沉淀)
│   │   ├── domain/                # ⭐ DomainProfile + 员工注册表
│   │   │   ├── loader.py spec.py profiles/it_support.py
│   │   │   └── employees.py employees_profiles/{hr,finance,sales,ops}.py
│   │   ├── agents/                # L0: 工业 Agent + 数字员工 Agent
│   │   │   ├── tools/registry.py  # ⭐ 统一工具注册中心(builtin + MCP)
│   │   │   └── employees.py       #    派单 / 干活 / 转交
│   │   ├── graph/                 # supervisor.py(20 真节点) + router.py(checkpointer)
│   │   ├── retrieval/             # 检索基础设施 + mcp_client(发现/适配/执行器工厂)
│   │   ├── api/                   # FastAPI 端点(chat SSE / tasks / employees / traces)
│   │   ├── observability/         # ⭐ 自建 trace: TraceCallbackHandler + span 聚合
│   │   ├── auth/ permissions/     # 认证 + 权限(检索层过滤)
│   │   ├── evaluation/            # 黄金集(48 意图 + 9 任务)+ CI 门禁
│   │   ├── ingestion/             # 文档导入
│   │   ├── utils/                 # LLM 封装 / 嵌入重排 / structlog / 限流熔断
│   │   └── learn/                 # ⭐ L1-L5 学习课程 (33 demos)
│   ├── mcp_servers/               # ⭐ 4 个 demo MCP server (stdio) + state/
│   ├── data/                      # mock 数据 + SQLite + BM25 索引
│   ├── tests/                     # 3389 tests(L0 3170 + learn_l1..l5 219)
│   ├── demo_e2e_mcp.py            # ⭐ 端到端演示脚本(真审批往返)
│   └── scripts/                   # 运维脚本(dev/data) + audit_learn_docs
├── frontend/                      # React 前端
│   └── src/
│       ├── views.ts               # ⭐ 视图注册表(单一真相源)
│       ├── components/
│       │   ├── EmployeesRoster.tsx  # ⭐ 员工名册卡阵(首屏)
│       │   ├── EmployeeWorkspace.tsx# ⭐ 员工工作台(对话/任务/账本)
│       │   ├── EmployeeAvatar.tsx   # ⭐ 手绘 SVG + identicon 兜底
│       │   ├── EmployeeActivityBar.tsx # ⭐ 对话流里的员工动态条
│       │   ├── ChatWindow.tsx       #    SSE 真流式 + 溯源 + 员工动态条
│       │   ├── TraceRail.tsx        #    思考链路带(签名元素)
│       │   └── ...
│       ├── assets/employees/      # ⭐ 5 张手绘 SVG 头像
│       ├── stores/                # Zustand(chat / conversation / workforce / ...)
│       ├── styles/tokens.css      # ⭐ 设计系统(浅色单主题, 唯一真相源)
│       └── api/
├── docs/
│   ├── README.md                  # 文档总入口
│   ├── interview/                 # ⭐ 面试作战手册 + 6 篇考点深讲
│   └── learning/                  # interview-qa / glossary
├── deliverables/                  # 已提交的工程保障产物(code-review 报告等)
├── specs/ design/                 # 规约 + 设计文档
├── docker/                        # docker-compose(Neo4j + Milvus)
├── .github/workflows/             # CI(测试 + lint + 文档审计)
├── LEARN.md / AGENTS.md / CHANGELOG.md / LICENSE / CONTRIBUTING.md
├── Makefile / pyproject.toml
└── start.sh / start.bat           # 一键启动
```

---

## 🛠️ 技术栈

| 层级 | 技术 |
|------|------|
| LLM | DeepSeek API(OpenAI SDK 兼容, streaming + function calling) |
| Agent 编排 | LangGraph 1.x(Supervisor / checkpointer / interrupt)+ LangChain 1.x |
| 嵌入 | BGE-M3(本地 sentence-transformers 进程内加载) |
| Reranker | bge-reranker-v2-m3(本地 FlagEmbedding 进程内加载) |
| 关键词检索 | BM25 (rank_bm25 + jieba) |
| 向量数据库 | Milvus 3.x(Docker) |
| 图数据库 | Neo4j 5.x(Docker) |
| 工具协议 | MCP SDK(tools/list 动态发现, stdio + SSE/HTTP) |
| 后端 | Python 3.11 + FastAPI + structlog |
| 前端 | React 18 + Ant Design 5 + @ant-design/x + Zustand + TypeScript + Vite |
| 持久化 | SQLite(对话 / traces / checkpoint / 任务域六表)+ AsyncSqliteSaver |
| 评估 | RAGAS(占位)+ 启发式规则引擎 + LLM Judge + 48 意图 + 9 任务黄金集 |
| 容器 | Docker Compose |
| 代码质量 | ruff + pytest(2080 tests)+ vitest(281 tests)+ pre-commit |
| 前端字体 | Outfit Variable + JetBrains Mono(自托管, 离线可跑) |

---

## 🎯 面试备战

本项目的最大特色是**每个流行模式都有真实的工程落地与踩坑记录**:

| 主题 | 文档 | 亮点 |
|------|------|------|
| 作战手册(自述/追问链/防守反击) | [docs/interview/README.md](./docs/interview/README.md) | 三版本项目自述 + 追问链 |
| LangGraph 版本演进 | [docs/interview/00_langgraph_version_evolution.md](./docs/interview/00_langgraph_version_evolution.md) | 0.2→1.2 升级实录与踩坑 |
| 流式与结构化输出 | [docs/interview/01_streaming_and_structured_output.md](./docs/interview/01_streaming_and_structured_output.md) | 真流式判定标准 / replace 事件 |
| MCP 与工具工程 | [docs/interview/02_mcp_and_tool_engineering.md](./docs/interview/02_mcp_and_tool_engineering.md) | 协议三原语 / schema 转换 / 四层安全 |
| LangGraph 编排与多智能体 | [docs/interview/03_langgraph_supervisor_and_hitl.md](./docs/interview/03_langgraph_supervisor_and_hitl.md) | Supervisor 选型 / checkpoint / interrupt 全链路 |
| RAG 全链路与可观测 | [docs/interview/04_rag_pipeline_and_observability.md](./docs/interview/04_rag_pipeline_and_observability.md) | 五路检索 / RAGAS 指标 / FinOps |
| Agent 产品前端 | [docs/interview/05_agent_product_frontend.md](./docs/interview/05_agent_product_frontend.md) | 流式渲染性能 / 透明化产品化 |
| 数字员工执行层 | [docs/interview/06_digital_workforce.md](./docs/interview/06_digital_workforce.md) | 风险闸 / 幂等总线 / 审批往返 / 任务机 |
| Super-agent 对齐现状 | [docs/interview/07_super_agent_alignment_status.md](./docs/interview/07_super_agent_alignment_status.md) | 六件套逐条 file:line 对账 / 有意不做清单 / 规约↔实现偏差 |

所有文档带 `文件:行号` 级代码对照——面试时可以直接指着真实代码讲。

---

## 🤝 贡献

我们欢迎所有形式的贡献!

- 📖 阅读 **[CONTRIBUTING.md](./CONTRIBUTING.md)** 了解贡献流程与代码规范
- 🐛 用 **GitHub Issues** 报告 Bug
- 💡 用 **GitHub Discussions** 讨论架构与学习路线
- 🔧 提 **PR** 时严格遵循 **TDD(Red → Green → Refactor)** 流程
- 🏗️ 改数字员工子系统前先读 **[AGENTS.md](./AGENTS.md)** 的执行语义一节(四档风险 / 幂等键 / 双闸 / 唯一写入口),那里有全部守卫测试的索引
- 📚 新增 L 层 demo 时,提交前跑 `make demos` 与 `make audit-docs`:缺测试或缺「运行方式」注释都会被 CI 拦下

### 行为准则

本项目采用 [Contributor Covenant](https://www.contributor-covenant.org/) 行为准则。

---

## 📜 许可证

本项目采用 **MIT License** — 详见 [LICENSE](./LICENSE)。

---

## 🙏 致谢

- [LangChain](https://github.com/langchain-ai/langchain) — RAG 链路 + Agent 编排核心
- [LangGraph](https://github.com/langchain-ai/langgraph) — 状态机驱动 Agent(durable execution)
- [DeepSeek](https://www.deepseek.com/) — 大语言模型 API
- [BAAI](https://github.com/FlagOpen/FlagEmbedding) — BGE-M3 / bge-reranker 模型
- [MCP](https://modelcontextprotocol.io/) — 模型上下文协议

---

## 📞 联系

- **GitHub Issues**: https://github.com/your-org/VRstaff/issues
- **Discussions**: https://github.com/your-org/VRstaff/discussions

<div align="center">

**[⭐ Star](#) 如果这个项目对你有帮助**

Made with ❤️ for the LangChain + LangGraph learning community

</div>
