# E2E 测试体系（backend/tests_e2e/）

> 回答一个老问题：**"全绿的测试 ≠ 链路是通的"**（`deliverables/digital-workforce/implementation-verification-2026-10-01.md` 的核心结论）。
> `backend/tests/` 的 1900+ 用例全部是进程内 TestClient + stub 置换；本目录的用例起**真实 uvicorn 子进程**、打**真实 HTTP**，把 lifespan、路由注册顺序、SSE 真流式、状态机、ActionBus、MCP stdio 全部放进同一条链。

## 1. 运行方式

```bash
make test-e2e          # 全量（llm 用例需要 backend/.env 里有真实 LLM key）
make test-e2e-offline  # 全量，但 llm 用例走**假 LLM**：无需 key、结果确定（CI 同款）
make test-e2e-fast     # 跳过 llm 用例（≈1.5 分钟）
cd backend && pytest tests_e2e -m e2e -v                    # 等价 make test-e2e
cd backend && pytest tests_e2e -m e2e --offline-llm -v      # 等价 make test-e2e-offline
cd backend && pytest tests_e2e/test_e2e_approval_loop.py -v # 单文件
```

- bare `pytest`（testpaths=`backend/tests`）**不会**收集本目录 —— 两套件互不干扰，也不要混在同一个 pytest 进程里跑。
- 每个测试文件名必须以 `test_e2e_` 开头（防止与 `tests/` 下同名文件在 pytest prepend 导入模式下冲突）。

## 2. 架构

```
pytest 进程                          被测进程（session 级，全部用例共用）
┌─────────────────────┐   HTTP    ┌────────────────────────────────┐
│ conftest.py          │ ────────▶ │ uvicorn app.main:app           │
│  e2e_server fixture  │           │   随机空闲端口（不碰 18000）      │
│   spawn + 健康轮询    │◀──────── │   lifespan 完整在环：           │
│   teardown 杀进程树   │   JSON/   │    seed admin / 内置 MCP 注册 / │
│  E2eClient (httpx)   │   SSE     │    孤儿清扫 / 端口横幅           │
│  parse_sse 等助手     │           │   Neo4j/PG 不在环 → degraded│
└─────────────────────┘           └────────────────────────────────┘
```

**子进程 env 注入（conftest.py）**：

| 变量 | 值 | 为什么 |
|---|---|---|
| `SQLITE_PATH` / `UPLOAD_DIR` / `CHECKPOINT_DB_PATH` / `BM25_INDEX_PATH` | pytest 临时目录 | 数据绝对隔离（本项目发生过测试写生产库的事故，AGENTS.md §21/§23）。⚠️ 切片 5 起**数据库连接串走 `PG_DSN`**（不在这个注入清单里）⇒ E2E 的库隔离口径以 `PG_DSN` 为准 |
| `PG_DSN` | 环境变量（默认 = `backend/.env` 的生产库） | ⚠️ E2E 子进程**当前不派生独立测试库**；单元测试侧才有独立库 `vrstaff_test`（`backend/tests/_pg_isolation.py`） |
| `WEKNORA_ENABLED=false` | 关 | 不碰外部知识库 |
| `TASK_SCHEDULER_ENABLED=false` | 关 | 巡检由用例手动驱动（`POST /api/tasks/hooks/scan`），时序确定 |
| `VRSTAFF_DISABLE_MODEL_WARMUP=1` | 跳过 | 不加载 4.5GB 本地模型，启动秒级 |
| `JWT_SECRET_KEY` / `ADMIN_SEED_PASSWORD` | 会话期随机生成 | 可复现登录；凭据不落源码 |
| `PORT` | 随机端口 | 与 18000 开发实例共存 |
| `PYTHONUTF8=1` | — | Windows 子进程默认 GBK，中文 print 会 UnicodeEncodeError |

## 3. marker 约定

| marker | 含义 | CI |
|---|---|---|
| `e2e` | 本目录所有用例（conftest 钩子自动加） | 跑 |
| `llm` | 需要 LLM 的用例（审批闭环 / 任务 DONE / SSE token） | **跑**，但用 `--offline-llm`（见下） |

LLM 用例的断言纪律：**只断言结构与状态，不断言答案内容**——任务到 DONE、SSE 事件序列、审计行回写；答案文本换了模型就会漂。

### 3.1 `--offline-llm`：假 LLM 档（2026-10-10 新增）

加 `--offline-llm` 后，llm 用例改打 `backend/scripts/dev/fake_llm_server.py` —— 一个 OpenAI 兼容的假端点，由 pytest 进程起线程、被测子进程通过 `LLM_BASE_URL` 跨进程连过来（拓扑与真实 LLM 一致，只是换了服务端）。

它支持三种形态，缺一个对应用例就假红：普通 `/v1/chat/completions`、`stream=true` 的 SSE 分片、以及 `tool_calls`（后者同时覆盖 supervisor 的 `bind_tools` 与 `with_structured_output(method="function_calling")`——`config.py` 的 `LLM_STRUCTURED_METHOD` 默认就是它，因为 MiniMax 不支持 `response_format`）。

**为什么值得做**：此前 CI 因为没有 key 而整档 skip，最要命的三条链路（approve 之后到底有没有东西恢复执行）长期无人看守。现在同一批用例、**同一套断言**可以离线确定性跑完。

⚠️ **三个踩过的坑**（都表现为"用例报了一个指错方向的结论"）：
- **工具名拼错 / 漏前缀 = 静默失败**。脚本里写 `finance_submit_expense` 或裸名 `submit_reimbursement` 时，假 LLM 不报错，而是回落成纯文本 → 员工没调任何动作 → 没有 EXTERNAL 动作 → 任务直接 `DONE` → 用例报"**风险闸失效**"。真名是 `mcp_{ext.id}_{tool}`（`mcp_client.py:550` + `employees.py:107`）。守卫 `backend/tests/test_fake_llm_scripts.py` 按**与生产同一套前缀规则**展开可见名。
- **无状态假 LLM 会让工具循环打满上限**。每步都回同一个 `tool_call` → `MAX_TOOL_STEPS=8` 用尽 → 任务 `FAILED`。真实 LLM 是"看到工具结果就总结收尾"，假 LLM 必须照抄：**基于本次请求带回来的历史**判断该工具是否已被调用过（不能用服务端全局计数，否则上一个用例的调用会被算到这一个头上，第一步就收尾、动作压根不发生）。
- **判定要看 `tool_call_id`，不能看 `ToolMessage.name`**。生产构造的是 `ToolMessage(content=..., tool_call_id=...)`，**没有 name 字段**，序列化后为 null；按 name 判会永远判成"没调过"。守卫测试刻意用生产真实形状的消息做输入，避免绿在假形状上。
- **`LLM_BASE_URL` 覆盖必须排在 `.env` 之后**，否则 `--offline-llm` 会静默打真端点。
- ⚠️ **被依赖的 fixture 绝不能 `skip`**：`fake_llm` 只在 `--offline-llm` 下才起服务，但不开时必须 `yield None` 而不是 `pytest.skip` —— skip 会沿依赖链把 `e2e_server` 一起废掉，于是**真实 LLM 档的全部用例静默变成 skipped**（实测 5/5 skipped，而 `.env` 里明明有真 key）。这类失败没有任何报错，只有一份"全绿"的空报告。

诊断脚本（都按退出码判成败，不看打印）：
- `scripts/dev/probe_fake_llm.py` —— 用项目自己的 `get_llm` 打三种形态
- `scripts/dev/probe_employee_tool_loop.py` —— 把"任务直接 DONE"拆成 5 段打印，一次定位断点
  ⚠️ **2026-12-07 切片 2 · 2e-3 已删除**：它探的是「extensions 表里的 server 绑定 + finance 岗位」，
  而 extensions 表已在 2d 下线、四个演示 MCP server 已随删除清单退场 ⇒ 没有对象了。
  ⇒ 员工工具循环的诊断探针随**切片 3**（任务/审批恢复 + 包自带写工具）重写。
- `scripts/dev/probe_sse_order.py` —— 真实进程打真实 HTTP，定案 `role`/`step` 顺序（§8）
- `scripts/dev/probe_model_reload.py` —— 模拟 conftest 的模块重置，观测模型单例是否被反复加载（§9）

## 4. 用例地图（48 条：40 常规 + 8 全真链路档）

| 文件 | 链路 | 条数 | 亮点断言 |
|---|---|---|---|
| `test_e2e_health_auth.py` | 健康降级 / 认证 / RBAC | 12 | 组件异常 ⟹ 整体 degraded（降级可观测）；⭐ 状态码与 body 必须一致（降级回 503，健康回 200）；⭐ 存活探针 `/api/health/live` 恒 200（2026-10-22 批次 7-G / E-9）；editor 能发起不能批；审批 id 是 int |
| `test_e2e_employees.py` | 员工名册 | 8 | ⭐ finance 的 `duties` 说财务的话（2026-10-03 身份漂移回归）；capabilities ≠ duties；**基线子集 + 全员形态守卫**（id 唯一、`node` 符合内核命名 —— 新增员工自动纳入，不用改测试）；忙闲随任务推导翻转 |
| `test_e2e_task_lifecycle.py` | 任务生命周期 | 6 | 事件审计逐条对照状态机转移表（表外转移 = 有人绕开 CAS）；终态 run 幂等 skipped |
| `test_e2e_approval_loop.py` | 审批闭环（llm） | 4 | EXTERNAL 动作→审批单自动创建；自审批 403 且不消耗；批准→重放→DONE→`approved_by` 回写；拒绝→CANCELLED |
| `test_e2e_chat_sse.py` | SSE 真流式（llm） | 5 | done 回显 conversation_id；员工闲聊下发 employee 事件（2026-10-03 回归）；缺 id 兜底生成（2026-10-05 修复回归）；⭐ role/step 顺序语义断言（§8） |
| `test_e2e_queue_scan.py` | 队列 / 巡检（llm） | 5 | webhook 同 event_id 去重且是同一任务；载荷冲突显式报 `dedup_conflict`；scan 排空→终态→队列 release |
| `test_e2e_fullstack.py` | **全真链路**（fullstack） | 8 | 依赖在环时 health 报 connected；上传→摄取→真 pgvector→sources 召回；⭐ 删除真的清空 chunk；⭐ **权限隔离三角色**（admin/editor 搜得到、viewer 搜不到）；⭐ BM25 关键词路可达（⚠️ 必须用**磁盘上的真实索引**验，见该用例 docstring 里「单文档合成索引」的坑）；⭐ 重建不得用空索引覆盖旧索引；⭐ 图谱抽取产出 entity/relation 计数 |

## 5. 如何新增用例（迭代手册）

1. 新建 `tests_e2e/test_e2e_<chain>.py`，文件级 `pytestmark = [pytest.mark.e2e]`（需要 LLM 再加 `llm`）。
2. 用现成 fixture 拼：`admin_client`（登录态）/ `make_user(role)`（建号+登录）/ `make_task(employee, goal)` / `run_to_completion` / `wait_approval` / `E2eClient.sse(path, payload)`。
3. 断言优先级：**状态与审计**（状态机/账本/事件流）> **协议形状**（SSE 事件序列、字段存在）> 结构性内容（duties 含财务词这类锚点）> 不断言 LLM 文本。
4. 用例间零共享状态：每个用例自己建任务/用户；同 session 里"新库必 X"的假设会踩中其他用例留下的数据（审批用例故意留一个 WAITING_APPROVAL）。
5. 跑法：先 `pytest tests_e2e/test_e2e_<新文件> -v` 单独过，再 `make test-e2e` 全量（确认没有顺序耦合）。

## 6. 各轮迭代已发现并修复的缺陷（E2E 的价值证明）

**第一轮（真 LLM）**

1. **`POST /api/chat` 缺 conversation_id 时 done 事件回显 `None`**（`api/chat.py`）：ChatRequest 注释承诺"后端自动生成"但实现透传 None，message_id 变 `msg_None_...`。已修：兜底生成 `conv_<hex>`；回归用例 `test_missing_conversation_id_is_generated_not_none`。
2. **测试认知偏差 ×3**（不是产品 bug，但每个都值得记）：审批单主键是 `id` 不是 `approval_id`；状态机有 `VERIFYING` 态（EXECUTING 不直达 DONE）；建号响应直接返回 `initial_password`。
3. **多待批单是合法形态**：LLM 工具循环每步独立 step_index=独立幂等键，同一目标可产生多个 PENDING_APPROVAL；`finalize_task` 如实等待全部定案。审批测试必须模拟"批完所有待批单"。

**第二轮（2026-10-10）**

4. **名册断言写死 5 员工，第 6 个 `researcher` 上线即红**——产品是对的、测试过期。这类"名单等值断言"会逼着下一个人去改断言而不是理解它。已改成**基线子集 + 全员形态守卫**：基线员工一个不能少，名册里每个员工都校验 id 唯一、`node` 符合内核命名规则。精确集合由进程内 `tests/domain/test_employee_roster.py` 对注册表承担。新增员工不再需要改测试。
5. **`step`/`role` 顺序线索是反的**（见 §8），已用真实进程实测定案并把结论固化成**语义断言**（role 必须先于 token、先于首个 step），而不是钉死序号。
6. **`--offline-llm` 首跑红出的 4 条审批闭环**：全部同一症状"任务直接 DONE、风险闸失效"，而真实病因是假 LLM 脚本写错工具名（见 §3.1）。**风险闸本身没问题** —— 这是本轮最值得记的一条：一个错误的测试基础设施能把健康的产品报成有致命缺陷。定位靠的是 `probe_employee_tool_loop.py` 的分段打印，不是靠读产品代码。

## 7. 后续迭代路线（按价值排序）

1. ~~**`step`/`role` 顺序矛盾核实**~~ ✅ 2026-10-10 定案，见 §8。
2. ~~**fake LLM stub server**~~ ✅ 2026-10-10 落地，见 §3.1。
3. ~~**Playwright 浏览器级**~~ ✅ 2026-10-10 落地，见 §10。
4. **PostgreSQL(pgvector)/Neo4j 在环全真链路** → ✅ 2026-10-10 落地，见 §11（切片 5 起向量路是 pgvector）。
5. ~~**embed_client 进程级单例释放**~~ → **2026-10-10 已用探针定位，见 §9**：机制成立但**不是崩溃主因**（测试全程 mock，模型从未真加载）。Windows 全量崩溃真因仍未定位，`make test-safe` 继续作变通。

### 三档 E2E 的分工（选档位前先看这张表）

| 档位 | 命令 | 需要什么 | 覆盖 | CI |
|---|---|---|---|---|
| **进程内** | `cd backend && pytest tests/` | 无 | 单元/集成/守卫（1900+） | ✅ |
| **真实进程** | `make test-e2e` / `make test-e2e-offline` | 无（假 LLM） | API · SSE · 状态机 · 审批闭环 · 队列 | ✅ 跑 offline 档 |
| **浏览器级** | `make test-browser-e2e` | Node | 上面那层**之外**的组件树与渲染 | ✅ |
| **全真链路** | `make test-e2e-full` | Docker + 真模型 | PostgreSQL(pgvector)/Neo4j 在环的摄取→召回 | ❌ 只跑本机 |

四档**互补而非替代**：本项目反复出现的正是"某一层全绿、另一层断裂"
（§6 的每一个缺陷都是某一档单独发现不了的）。

## 8. 已定案：`step` / `role` 事件顺序（2026-10-10）

**结论：当前实现 `role` 先于 `step`。**

实测（`backend/scripts/dev/probe_sse_order.py`，真实 uvicorn 子进程 + 真实 HTTP）事件序列：

```
thinking_start → reasoning → role → step → reasoning → token → … → step → … → thinking_end → done
                                 ^^^^^^   ^^^^
                                 role(idx=2) step(idx=3)
```

与代码一致：`api/chat.py` 的 intent 节点**先** yield `role`，`step` 在节点块尾统一 yield。

**AGENTS.md 里那条反向线索已删除。** 原写法是"SSE 里 `role` 排在 `step` 之前 = 旧代码"——方向正好相反，而它恰恰是用来判断"用户连的是不是新进程"的。判据改用**权威且不会失效**的：`Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime。

> 为什么坚持要实测：读代码只能证明"某处 yield 在某处之前"，证明不了运行时真实顺序（`astream_events` 与 `astream` 两条路径的 yield 点不同）。顺序类启发式会随代码演进失效——**错了的线索比没有线索更糟**。

回归断言落在 `test_e2e_chat_sse.py::test_general_chat_stream_contract`，钉的是**语义下界**（role 必须先于 token、必须先于首个 step）而非绝对下标，因此不会随合理重构而假红。

## 9. 已定位：Windows 全量 pytest 崩溃的机制（2026-10-10）

**结论：机制确实存在，但它不是崩溃主因——因为测试里模型全程被 mock。**

探针 `backend/scripts/dev/probe_model_reload.py` 忠实模拟 conftest 的 `_reset_app_modules`（每测试删 `sys.modules` 里的 `app.*`），连续 5 轮调 `embed_texts`：

```
第 1 轮: 哨兵累计加载 1 次, RSS = 42.3 MB
第 2 轮: 哨兵累计加载 2 次, RSS = 42.5 MB
…
第 5 轮: 哨兵累计加载 5 次, RSS = 42.6 MB
```

机制：`embedding_client._get_embedder` 是 `@lru_cache(maxsize=1)` 的**模块级**单例，而 conftest 删掉 `app.utils.embedding_client` 后，下一轮 import 出来的是**全新模块对象**，它的 `lru_cache` 是空的 —— 于是"首次加载"在每一轮都成立。真实场景下每次要加载 bge-m3（~2GB，十几秒）。

⚠️ **但这不是当前崩溃的原因**。第二个探针（对 `tests/test_embedding_client.py` + `tests/actions/` 共 131 条用例装 import 探针）实测：

```
131 passed in 89.70s
real transformer import hits = 0     ← 全程没有任何真模型被加载
```

即：现有用例都 mock 掉 `embed_texts`，4GB 模型从未在测试进程里加载过。所以**不要为它改产品代码**——那会是一次基于错误前提的"优化"。

**仍然成立的判断**：这个机制对**将来**任何一条真调 `embed_texts` 的用例都是地雷（单次 4GB 加载 × 每测试失效）。真要修就把单例移到与 `app.config` 同寿命的位置；但在那之前，`make test-safe`（分 4 进程）继续是有效变通。**Windows 全量崩溃的真因仍未定位**，不要归因到这一条上。

> 顺带记一条探针自身的坑：`ctypes.windll.psapi.GetProcessMemoryInfo` 不设 `argtypes` 时**静默返回 0**，RSS 恒为 0.0MB —— 一个哑掉的指标会让人得出"没泄漏"的结论。定案靠的是"哨兵加载计数 1→5 线性增长"这个**独立于 RSS** 的证据。

## 10. 浏览器级回归（`frontend/e2e/`，Playwright）

**它补的是哪一层**：`backend/tests_e2e/` 用真实 uvicorn 进程 + 真实 HTTP 验 API 与 SSE，但**从不经过浏览器** —— vite → antd → @ant-design/x 这一整段组件树不在环。而 AGENTS.md §D 的身份漂移事故恰恰发生在"打开员工工作台，空态欢迎语说别家领域的话"这条**只有渲染后才可见**的路径上：后端 API 验绿（duties 对）、纯函数测绿（`resolveEmptyState` 对），用户照样看到错的东西。

```bash
make test-browser-e2e          # 等价 cd frontend && npx playwright test
make test-browser-e2e-headed   # 可见浏览器(排障用)
cd frontend && npx playwright show-trace test-results/<dir>/trace.zip   # 看失败现场
```

### 架构

```
Playwright globalSetup                    vite (webServer)
┌────────────────────────────┐            ┌──────────────┐
│ 1. fake_llm_bridge.py      │            │  13100       │
│    (Python 子进程)          │            │  代理 /api ──┼──▶ 18999
│ 2. uvicorn 子进程 ◀─────────┼── HTTP ────┤              │   uvicorn
│    随机空闲端口 + 临时库    │            └──────────────┘
│ 3. 一次性登录 → storageState│
└────────────────────────────┘
```

隔离纪律与 `backend/tests_e2e` 完全相同（临时库 / 假 LLM / 会话期凭据 / **绝不连 18000**）。三处为此专门改造：
- `vite.config.ts` 的代理目标改为可被 `VITE_E2E_BACKEND` 覆盖（默认仍是 `18000`，本地开发行为不变）
- `e2e/fake_llm_bridge.py` 让 Node 拉起 Python 假 LLM（Node **不能** `import` .py），复用 backend 那份 `FakeLLMServer` —— 不重复实现

### 首轮结果：6/6（35.7s）

### 踩过的三个坑（报错全都指错方向）

1. **`getByRole('button', {name:'登录'})` 永远等不到**：antd 给**双汉字**按钮插入空格，可访问名实际是 `"登 录"`。报错是 `locator.click: timeout 60000ms`，完全看不出只差一个空格 → 用 `/登\s*录/`
2. **`data-testid='employee-activity-bar'` 不存在**：真名是 `employee-activity`。**凭印象写 testid** 的代价是超时而不是明确报错 → 写之前先 grep 源码
3. **断言了条件渲染的东西**：`EmployeeActivityBar.tsx:32` 写明"没有员工/动作/审批时返回 null"，且 `activeEmployee` 要 SSE 事件才设置 → 改成**发一条消息之后**再断言

> 这三条共同的教训：**报错不指向真因时，先去拿证据**（`error-context.md` 快照 / trace），别在假设上再改一轮。

### ⭐ 2026-12-08（切片 4 · 4-11）：这一档曾被误记成「本机跑不了」

台账上那句「浏览器级 e2e（Playwright）本机跑不了完整栈 ⇒ 4 份审批相关 spec 仍 skip」
**是错的**：本机（Chromium 已装 + Docker 可用）**整轮跑得起来**（33 分钟），
真相比「跑不了」难看得多：**15 failed / 13 skipped / 204 passed** ⇒
**15 条失败逐条定位后，全部是「切片 1 之后没同步的陈旧断言」，没有一条是产品缺陷**：

| 根因 | 处理 |
|---|---|
| ⭐ **假 LLM 在喊一个不存在的工具**：`e2e/fake_llm_bridge.py` 的浏览器级专属剧本调的是**旧编排的工具名**（`search_kb_tool` / `ask_user_tool`，随切片 1 退役）⇒ 内核不绑定它们 ⇒ tool_call 没人接 ⇒ **追问永不出现** | 改调**内核的真名**（`knowledge_search` / `ask_user`）；口令与匹配逻辑不动 ⇒ 用例侧一行不改就能重新走到 interrupt |
| ⭐ **断言一个已经不存在的员工**：旧画像（`app/domain/profiles`）里的 `finance` / `sales` / `ops`，而名册现在**由包派生** | 改指现役岗位；⭐ 名册那条**不再写死岗位 id** ⇒ 直接问 `/api/employees` ⇒ 换垂类不用改用例 |
| ⭐ **守一个已经退役的契约**：`hitl.spec.ts` 的「弱证据态 / 健康态反证」守的是旧诊断链的检索证据态注入点（后端已搜不到 `KB_UNRELIABLE` / `retrieval_truth` / 那个请求头） | 摘掉那两条 + 它们的夹具 + `e2e/retrievalEvidence.ts`；⭐ 该性质现在由**后端守卫**守着（`tests/agents/test_diagnostic_tool_error_distinguishable.py` 等）⇒ **守卫随功能同生共死** |

⚠️ 两个**本轮自己踩的坑**（写给别人省时间）：
① 注释里写 `packs/*/pack.yaml` ⇒ **`*/` 把块注释提前闭合** ⇒ 后面全被当代码解析
   （「Missing semicolon」）；② 手术式删代码切成半截函数 ⇒ 「'return' outside of function」。
⚠️ **`frontend/e2e/**` 不在 `tsconfig` 的编译面里** ⇒ `npm run build`（只编译 `src/`）
**发现不了**这两类错 ⇒ 改完要补一次
`npx tsc --noEmit --target es2022 --module esnext --moduleResolution bundler --types node e2e/*.ts`。

### ⭐ 同轮补上的两条：**「多步审批」不是 bug，是契约**（2026-12-08 实测）

第一轮那 15 条修完后，`taskflow.spec.ts`（数字员工主闭环）仍红。取证链条：
`error-context.md` 的页面快照显示审批中心那一行的单号是 **#2**，而后端日志里
被点掉的请求是 **`POST /api/approvals/1`** ⇒ **批掉的是第一条，挂着的是第二条**。

⇒ 真相：**harness 的计划有多步，每一步都可能停在审批闸上** ⇒ 批准第 1 条之后，
第 2 步会**再**停一次 ⇒ **同一个任务标题**下先后出现 `#1`、`#2`。
后端 E2E 早就写明了这件事（`tests_e2e/test_e2e_approval_loop.py::_decide_all_pending`
是**循环**批所有待批单，注释原文就在那儿）—— 浏览器级用例只是**从来没覆盖过这条路**
（它此前一直 skip）⇒ 第一次走就撞上。

⇒ **处理**（改用例，不改产品）：
- `taskflow.spec.ts` 改成**循环批完所有待批单**，判据落在**审批单号** `#N` 上
  （下一条的**任务标题与上一条一模一样** ⇒ 拿标题当判据 ⇒ 永远批不完）；
- 批完 ⇒ 任务收敛「已完成」；动作账本里**每步各一条**「已执行」⇒
  `getByText('已执行')` 会撞 **strict mode violation**（实测 2 条）⇒ 加 `.first()`。
- ⭐ 顺带拆掉**第二真相源**：`approvalFixtures.ts` 原先**手抄**了一遍
  `HARNESS_TICKET_TOKEN` ⇒ 改成由**假 LLM 侧**交出
  （Python 常量 → 端口文件 → `globalSetup.ts` → `E2E_TICKET_TRIGGER` → 用例），
  与排障口令同款；`globalSetup.ts` 另加「假 LLM 没交出工单口令 ⇒ 直接报错」的兜底。

⚠️ **教训**：拿到「界面没变」的报错时，先把**请求打到了哪个 id** 拿出来
（后端 access log + 页面快照的单号），比盯着界面文案快得多。

### ⭐ 2026-12-08（切片 4 · 4-14）：`approvals.spec.ts` 转正（13 条 skip → 8 条）

`frontend/e2e/approvals.spec.ts` 此前是**整份 `describe.skip`**，跳过理由原文是
「本机没跑过完整栈 ⇒ 启用一条没验过的浏览器级回归，风险是**假绿**」。
⇒ 4-11 把完整栈跑通了 ⇒ **那条理由失效** ⇒ 转正，并**实跑**过（5 passed）。

转正时抓到并修掉两个**真问题**（都不是产品缺陷，但都会让这条回归失真）：

| # | 根因 | 症状 | 处置 |
|---|---|---|---|
| ① | **夹具用错 token** | `GET /api/approvals → 403 {"detail":"Missing permission: action:approve"}` | 建任务/跑任务用**发起人** token；**读待批列表**改用**审批人** token（admin）—— 这两件事本来就不该是同一个角色 |
| ② | ⭐⭐ **「多步 ⇒ 多条审批」** | 点「批准」后**同名**待办还在 | 判据落到**审批单号 `#N`**；**逐条批**到「这个标题下没有待批单」为止（同上那条 `taskflow.spec.ts` 的判据） |

⚠️ 顺带修掉一个**隐患**：收尾清理原先只记**第一条**待批单的 id ⇒ 多步下会留下残留
⇒ 一直挂在审批中心 ⇒ 污染后面所有「审批中心是空的」类断言 ⇒ 改成**按任务标题扫**。

⚠️ **`frontend/e2e/**` 不在 `tsconfig` 的编译面** ⇒ `npm run build`（只编译 `src/`）
**发现不了**这里的错 ⇒ 改完必须单独跑一次：
`npx tsc --noEmit --target es2022 --module esnext --moduleResolution bundler --skipLibCheck --types node e2e/*.ts`

### ⭐ 2026-12-08（切片 4 · 4-15）：剩余 4 条「理由已失效」的 skip 转正（8 条 → 4 条）+ **停用纪律守卫**

还有 4 条用例挂着 `test.skip(true, '…本机未跑完整栈 ⇒ 仍未验证')`
（`displayNames` 2 条 + `permissionVisibility` 1 条 + `taskActionScope` 1 条）。
那句理由里有**两个前提**，在 4-11/4-14 之后**双双失效**：
「夹具造不出来」（切片 3 给了包自带写工具）与「本机未跑完整栈」（4-11 跑通了完整栈）
⇒ 这 4 条用例**一直零覆盖**，报告里只显示 "skipped" ⇒ 看上去像"环境不支持"，
实际上**环境早就能跑了** ⇒ 转正并实跑。

转正时抓到三个**真问题**：

| # | 根因 | 症状 | 处置 |
|---|---|---|---|
| ① | 同标题下 **2 条**待批单 ⇒ 按标题找行**匹配多行** | Playwright strict mode violation | 行定位落到**审批单号 `#N`**（`filter({hasText:title}).filter({has: getByText('#'+id,{exact:true})})`） |
| ② | 收尾只清**第一条** ⇒ 残留待批单污染别的文件 | 「审批中心是空的」在**另一个**文件里变红（真因隔了三层） | 新 helper `approvalFixtures.ts::rejectPendingByTitle(request, title)`（**按标题**扫出全部待批单并逐条拒） |
| ③ | ⭐ **两份 `makeEditor`，参数顺序相反** | 类型上都是对象 ⇒ **TS 不报错** ⇒ 运行时才炸（症状极像"夹具造不出来"） | 删掉本地副本，**统一用 `roles.ts` 那一份** |

⭐ 顺手把断言**收紧**了一档：原来只查「**裸 id 全串**不得出现」，但界面完全可能
**截断显示**（`NotificationDrawer.tsx` 的回落就是 `task_id.slice(0, 12)`）
⇒ 那是**既不是人话、又躲得过全串比对**的写法 ⇒ 追加「**前缀也不许出现**」的断言。

⭐⭐ 新守卫 `frontend/tests/e2eSkipDiscipline.test.ts`（**3 条**）：

- **R0** 扫描器**自证**（扫得到用例文件 + 看得见**真的** `test.skip(` 调用 ⇒ 防「扫错文件 = 永远绿」）。
- **R1** 浏览器级 e2e 里**不许**出现「**恒真停用**」（`test.skip(true, …)`）与「**整组停用**」
  （`describe.skip` / `test.describe.skip`）⇒ 停用必须**由运行期事实驱动**。
  ⭐ 恒真有**三种写法**都要挡住：字面 `true` / `!!x` / **被赋 `true` 的常量**
  （`const ALWAYS = true` ⇒ `test.skip(ALWAYS, …)`）—— 第三种是探针当场抓出来的绕过写法。
- **R2** 每条 skip 都必须**写清它为什么现在不适用**（无理由 ⇒ 读者分不清「环境事实」与「懒得跑」）。
- **R3** ⭐⭐⭐ **反向自检**（判据本体被摘 ⇒ 必须仍报错；且**好样本必须通过**
  ⇒ 否则这条守卫就是「见谁杀谁」的空壳）。

⭐⭐ **判据为什么落在「实参形态」上而不是「理由文本」上**：「按事实 skip」与「永久停用」
在**理由文本**上长得几乎一样（都会写"因为…所以跳过"）⇒ **文本扫描分不开**；
唯一能区分的是**条件是不是运行期事实**（恒真 ⇒ 永久停用；变量/比较/调用 ⇒ 事实驱动）
⇒ 判据读**调用形态**（`test.skip(<实参>)` 的第一个实参）。

探针 `backend/scripts/dev/probe_e2e_skip_discipline_red.py` ⇒ **5/5 自证红**
（塞恒真 skip / 塞 `describe.skip` / 删掉一条 skip 的理由 /
⭐ **用 `const ALWAYS = true` 藏住恒真条件** / ⭐ **判据本体被摘**）。
⭐ 第 ④ 条是**探针当场抓到自己守卫的松判据**：第一版判据只认字面 `true`
⇒ `test.skip(ALWAYS, …)` 能整个绕过去 ⇒ 收紧到「被赋 `true` 的标识符也算恒真」。
为此把 `graph.spec.ts` 里那处 `test.skip(true, '当前图谱为空…')` 改成**条件式**
`test.skip(data.nodes.length === 0, …)` —— **语义不变**，但源码层面能一眼看出它是
「事实驱动的跳过」而不是「被停用的用例」。

### ⭐⭐ 2026-12-08（切片 4 · 4-15）：**清场壳自己的真缺陷**（差点让整轮变红）

上面这轮转正的第一次实跑，**9 条全红**在 `page.goto`（`ERR_CONNECTION_REFUSED`）
—— 包括**我没碰过**的那几条 ⇒ 指向系统性原因。

- 真因：`scripts/dev/e2e-frontend-server.mjs`（4-14 刚加的清场壳）用
  `^\\s*TCP\\s+\\S+:PORT\\s+\\S+\\s+\\S+\\s+(\\d+)\\s*$` 匹配 netstat，
  其中第 4 列是**状态**，`\S+` 把 **TIME_WAIT / ESTABLISHED** 全放行
  ⇒ 刚跑完一轮的机器上 13100 上全是 TIME_WAIT（pid 那一列是 **0**）
  ⇒ 壳认为「端口被占用」⇒ 去 `taskkill /PID 0 /F`（**pid 0 不是进程**）
  ⇒ 3 次尝试都失败 ⇒ 壳**响亮地放弃启动** ⇒ **本轮没有前端**。
- ⚠️ 症状极具欺骗性：看起来像"整轮环境坏了"，而真因是**清场逻辑自己**把
  「连接已关闭的残骸」误判成「有人在服务」。
- 处置：端口占用判据改成**只认 `LISTENING`**（那才是"有人在这个端口上服务"），
  且**永不对 pid 0 下手**。
- 守卫 `frontend/tests/e2eIsolationGuard.test.ts` 补 **R6**（端口占用判据只认 `LISTENING`
  + **逐行钉住「把 pid 加进集合」那一行**上的 pid-0 保护）；
  探针扩到 **7 条变异**（新增「LISTENING 过滤被摘」「pid-0 保护被摘」）。
  ⭐ 探针当场抓到 R6 的第一版是**松判据**（原判「文件里有没有 `!== '0'`」
  ⇒ **POSIX 分支**里也有一处 ⇒ 摘掉 Windows 分支仍绿）⇒ 改成**逐行钉**后 7/7 全红。

### ⭐⭐ 2026-12-08（切片 4 · 4-15）：整轮三轮的**失败取证纪律**（我自己踩的坑）

浏览器级整轮**跑了三轮**，结果 **1 绿 2 红**：

| 轮次 | 结果 | 失败点 | 失败性质 |
|---|---|---|---|
| 第 1 轮 | 225 passed / 4 skipped / 1 failed | `conversationSearch.spec.ts:218` | ⛔ **失败详情丢了**（见下） |
| 第 2 轮 | 225 passed / 4 skipped / 1 failed | `conversations.spec.ts:276` | ⭐ `worker process exited unexpectedly (code=3221226505)` = `0xC0000409`（Windows 原生崩溃，**不是断言失败**） |
| ⭐ 第 3 轮 | ⭐ **226 passed / 4 skipped / 0 failed**（16.4 min） | — | ✅ 整轮全绿 |

⇒ **不作产品缺陷结论**（失败点逐轮漂移 + 第 2 轮是进程级崩溃 + 单跑/按序跑/`--repeat-each` 全绿 + 第 3 轮整轮全绿）
⇒ 按「环境/资源类不稳定」记入台账 §2.48(6)。
⭐ 另：**前序 5 个文件 + 本轮 4 条新转正的 3 个 spec 一起跑**（8 个文件 / 29 条）
= **27 passed / 2 skipped / 0 failed（2.9 min）** ⇒ **「新转正的用例污染会话域」这个假设被排除**。

⚠️⚠️ **取证纪律（本轮最值钱的教训）**：**整轮跑完先读 `test-results/<用例目录>/error-context.md`，
再起任何下一轮**。Playwright 每轮启动会**清空** `test-results/` ⇒
第 1 轮结束后我先起了复跑 ⇒ 失败现场被自己的复跑冲掉 ⇒ 只剩「哪条用例红了」，
拿不到断言原文。第 2、3 轮因为**把 reporter 输出落盘**（`Out-File`）才拿到原文。

⚠️ 另一个坑：`--reporter=line` 的输出经 PowerShell 管道会**块缓冲**
⇒ 整轮结束前看不到进度；而 `Select-Object -First N` 会**提前关闭管道并杀掉 node 进程**
⇒ 整轮要用 `Out-File` 落盘 + 事后读文件。

## 11. 全真链路档（`test_e2e_fullstack.py`，marker=`fullstack`）

**它补的是哪一层**：`tests_e2e` 的全部前提是**没有外部依赖** —— conftest 关掉 WeKnora、跳过模型预热，`/api/health` 报 **503 + degraded**（2026-10-22 起：依赖降级不再回 200，见批次 7-G / E-9）。正因如此，它在 CI 上稳定，但也因此**看不见依赖真在环时的行为**。

> ⚠️ 因为降级是 503，`tests_e2e/conftest.py` 与 `frontend/e2e/globalSetup.ts`
> 的**就绪等待**都改成「收到 HTTP 响应（200 或 503）」即视为进程已起 ——
> 仍用「== 200」会让整套 E2E 假死在启动等待，且**没有任何失败断言**
> （CI 上只留下 job 超时，看的人会误判成"某条用例不稳定"）。

```bash
docker compose -f docker/docker-compose.yml up -d postgres neo4j
make test-e2e-full    # 等价 pytest tests_e2e -m "e2e and fullstack" --offline-llm
```

覆盖：健康检查断言 `postgres`/`neo4j` 真为 `connected`（与 tests_e2e 的 degraded 档对照，就知道在环生效了）、上传→摄取→分块→**真 pgvector 召回**→SSE `sources` 非空、不支持类型的拒绝。

缺 Docker 时整档 skip，且 skip 理由会写清缺哪个依赖与启动命令 —— 否则 CI 上看到一堆 skip 会以为"这些用例没人写"。

### ⭐ 这一档抓到的产品缺陷：摄取"成功"但检索永远召不回（**Milvus 时代的历史缺陷，已随向量库退役不复存在**）

> ⚠️ 本小节是**历史复盘**：故障发生在 Milvus 的 `insert()` 异步持久化语义上。
> 切片 5 起向量路换成 **pgvector**（表 `chunks`，写入即事务可见），**这条缺陷不会复现**。
> 保留它的理由是那个**教训**（"每一层自检都绿，断的只有跨组件可见性"）依然适用于今天的摄取链路。

现象：摄取一路 `status=ok`、`chunk_count=3`、日志一切正常，但对话问什么都召回不到。

定位（四步，每步都有独立证据）：

| 步骤 | 动作 | 得到 |
|---|---|---|
| 1 | E2E 报"无 sources" | 断点在"摄取之后"，但说不出在哪一环 |
| 2 | **直接问 Milvus**：`get_collection_stats('documents')` | **`row_count = 0`** ← 决定性证据 |
| 3 | 探针单跑写入路径（`probe_milvus_write.py`） | `add_documents` 返回 `None`、**不抛错**、数据仍 0 |
| 4 | **对照实验**（`probe_milvus_flush.py`）：同一个 insert，只差一次 `flush()` | 补的 `row_count=1`，不补的恒为 **0** |

**根因**：Milvus 的 `insert()` 是**异步持久化**，数据先进 WAL/sealgment，推进可见性要 `flush()`。而 insert **本身不抛错**。

> 这是最贵的一类静默失败：**每一层自检都绿，断的只有跨组件可见性**。
> 与 §9 那个教训同族 —— 症状所在的层往往不是原因所在的层。

修复：`chroma_store.py::add_documents` 在 insert 后补 `flush()`，且 flush 失败**抛出去**（静默吞掉就等于回到原症状）。

守卫 `tests/test_milvus_flush_guard.py`（3 条）放在**进程内**：能抓它的 E2E 需要 Docker，而这条缺陷的本质是"调用序列漏了一步"，mock 就能断 —— 每次 PR 都会跑。已做**变异验证**：移除 flush 块后 3/3 变红。

### 两个"测试自己错了"的坑

- **探针端口写死 7687**：本项目 Neo4j 映射在 **27687**（Windows 动态端口范围 1024-14999 会锁住 7687，见 docker-compose 注释）。症状是"容器明明 healthy 却报缺依赖" —— 看起来像环境坏了，实为查错端口
- **超时拍脑袋**：摄取轮询上限统一为 `_INGEST_TIMEOUT_S = 900s`（全档一份，别再各处复制）。它是"放弃并报清楚"的兜底，**不是预期耗时**。⚠️ 别为"优化测试时长"调小它 —— 那是把环境限制当成产品性能问题

### 模型预热：在环档**刻意不开**

conftest 硬编码 `VRSTAFF_DISABLE_MODEL_WARMUP=1`，这一条是**用实测换来的结论，不是还没做完**：

| 做法 | 结果 | 原因 |
|---|---|---|
| 关预热（默认） | 能跑完 | 首次 `embed` 懒加载 bge-m3，代价是首个请求慢 |
| 开预热 | **后端进程崩溃**（`Server disconnected without sending a response`） | `warmup_models()` **依次**加载 embed + reranker（~4.5GB），实测崩在加载 reranker（393 权重）时 |

日志证据（`uvicorn_e2e.log`）：

```
INFO:  GET /api/documents/doc_xxx HTTP/1.1" 200 OK
chroma_store.py:281: collection.insert([ids, documents, embeddings, meta_strs])   ← insert 成功
chroma_store.py:294: collection.flush()                                          ← flush 成功（修复生效）
Loading weights: 0%|          | 0/393 [00:00<?, ?it/s]                            ← 开始加载 reranker
                                                                            ← 进程在此崩掉
```

注意崩溃点在 **insert+flush 之后** —— 摄取链路其实已经跑完，Milvus 里也确实写进去了（`documents row_count = 4`）。所以这不是摄取的问题，是**预热把已经可用的服务打死了**。

> ⚠️ 曾有一版文档写着"在环档必须开预热，开法 `E2E_ENABLE_MODEL_WARMUP=1`（`make test-e2e-full` 已带上）"。
> **这个变量在整个代码库里不存在**，Makefile 与 conftest 都没有它 —— 照着做只会得到"配了没反应"。
> 与本节下面的结论正好相反，属于必须清掉的反向线索（同 AGENTS.md §「方向相反的排查线索」那类坑）。

如果你一定要在别的机器上开预热：`main.py::_warmup_disabled` 的判断顺序是

```python
if "PYTEST_CURRENT_TEST" in os.environ:   # ← 排在这行之前就 return 了
    return True
if os.environ.get("VRSTAFF_DISABLE_MODEL_WARMUP") == "1":
    return True
```

`PYTEST_CURRENT_TEST` 是**父 pytest 进程设的、被 `{**os.environ}` 继承进子进程**的。所以 conftest 里必须两个一起清（`env.pop(...)`），否则症状是"预热明明开了却没预热"。

### ⚠️ 「摄取卡在向量化」曾被误诊为内存不足 —— 那次诊断已被探针推翻

**症状**（看起来像产品缺陷）：慢子集曾反复卡在

```
status=processing   progress=20（向量化 0/1 块）   error_msg 为空
```

即「摄取卡死」，这个报错形态会把人引去查 `ingest.py`。实测最长一次 15m09s 未到终态。

**曾经的误诊**：当时看到本机可用内存只有 2.1 GB、bge-m3 落盘 4.4 GB，
于是判「内存不够、子进程在换页颠簸」，并据此加了一道 `require_ingest_capacity`
内存前置门（可用内存 < 3GB 就整组 skip）。

**这条诊断是错的，已撤销。** 探针实测（另起一个全新进程，机器空闲）：

| 项 | 实测值 |
|---|---|
| `_get_embedder()` 冷加载 bge-m3 | **20.28s** |
| 首次 `encode` 推理 | **10.69s** |
| 合计 | **30.96s** |
| 实际占用内存 | 2927 MB → 1693 MB，即 **~1.2 GB** |

bge-m3 只要 **1.2 GB** 就装得下，冷加载到能推理也就 31 秒。
而且停掉那个常驻 6.7 GB 的开发后端后，可用内存只从 2.1 GB 涨到 2.17 GB ——
它的 6.7 GB 是**已提交但基本没驻留**（工作集只有 6 MB，早被换出），
所以停它只释放提交量、不释放物理内存。

**教训（比结论更重要）**：那道门建在一个**没被证伪就动手**的假设上。
「机制在代码里成立」和「这条路径在当时那次运行里真被走过」是两回事 ——
动手前先跑一个能**独立证伪**的探针（这里就是：另起进程量一次真实加载），
别让「内存看起来不够」这个印象直接变成代码。

代码侧现在只保留 `_wait_for_ingest()` 的一处改进：**失败信息必须带 `progress`**。
`progress=20`（卡在向量化）与 `progress=90`（卡在图谱抽取 / BM25 重建）
是两种完全不同的病，而「摄取未到终态」这句话把两者抹平了 —— 这才是当时
看不出卡在哪的直接原因。

> 15 分钟那次的**真因至今未定案**。已排除：内存不足（已证伪）、预热未开
> （冷加载只要 31 秒）、依赖不在环（容器在跑）。
> **跑慢档前先确认机器是闲的** —— 本项目上一轮测试的残留进程仍在抢 CPU
> 这类事故已发生过多次，是目前最可能的解释，也是唯一有效的预防。

### ⚠️ 假 LLM 必须覆盖**三个**调用点，不只是工具名

同一条对话链上有三类 LLM 调用点，剧本漏掉任一都会**静默走岔**：

| 调用点 | 漏掉的症状 |
|---|---|
| **工具名**（MCP / 内置 / 派单） | 回落纯文本 → 没调任何动作 |
| **派单工具**（`ask_knowledge` 等） | 回落正文兜底 → 图能跑，但路由语义错 |
| **结构化输出**（`with_structured_output` 的 pydantic 模型） | 分类拿不到结果 → **一律落 `general_conversation` 短路** |

第三类最容易踩：剧本里没写 `IntentResult` 时，intent 节点拿不到分类结果，整条链变成

```
[intent_recognition, general_conversation, safety_compliance, answer_fusion]
```

—— **压根没有检索节点**，于是对话永远不发 `sources` 事件。症状极像"检索链路坏了"，真因只是分类这一步没喂。

守卫 `tests/test_fake_llm_scripts.py::test_intent_script_matches_pydantic_schema` 对着**真 pydantic 模型**校验字段齐全 + intent 值在 profile 闭集内 —— 因为少字段会被 pydantic 拒掉、`with_structured_output` 返回 `None`，**同样是静默回落**。

> 断言失败信息里带上 `steps` 列表是同一个思路：有检索节点 = 检索跑过但没结果；没有 = 压根没进检索。两者在"没有 sources"这个断言处看起来一模一样。

### ⚠️ 待决策：metadata 以 JSON 字符串存储，导致 Milvus 过滤**完全失效**（2026-10-10 在环档发现，**历史缺陷**）

> ⚠️ 本小节是**历史复盘**（Milvus 时代）。切片 5 起向量表是 pgvector 的 `chunks`：
> **权限字段落真列、其余进 `meta jsonb`** ⇒ "JSON 字符串里的字段过滤不到"这个形态不复存在。
> 保留它的理由是那个**教训**（"`like` 子串'能用'不等于'该用'"）依然适用于任何过滤实现。

由删除可见性探针（`probe_milvus_delete_visibility.py`）顺藤摸瓜发现的**第二个**产品缺陷，性质比 flush 更严重。

#### 现象

`meta_str` 字段里存的是**序列化后的 JSON 字符串**：

```json
{"doc_id": "doc_0926...", "doc_name": "probe.md", "team_id": "team_default", ...}
```

而 `_to_milvus_filter` 生成的是 `doc_id == "doc_0926..."` —— **Milvus 里根本不存在名为 `doc_id` 的列**（它在 JSON 字符串内部）。实测：

```
[probe] ⭐ 用该 expr 查询 -> 0 行        ← 过滤不命中
[probe] 对照 id like 'doc_%' -> 3 行      ← 数据确实在
```

#### 候选语法逐个真跑（`probe_json_filter_syntax.py`）

| 语法 | 结果 |
|---|---|
| `with_json(meta_str, "$.doc_id") == "..."` | ❌ cannot parse expression |
| `json_extract(meta_str, "$.doc_id")` | ❌ cannot parse expression |
| `meta_str["doc_id"] == "..."` | ❌ 0 行 |
| `json_contains(meta_str, "...")` | ❌ 0 行 |
| `meta_str like "%doc_id%"` | ⚠️ 唯一能命中，**但会误命中**（`parent_doc_id`、甚至正文里的同名字符串） |

原因：Milvus 的 JSON 路径函数只对 **JSON 类型**字段有效，而这里是 VARCHAR。

#### 受影响的两处（都不是小事）

1. **`delete_by_where`**（`ingestion/ingest.py:732`）—— 删文档时向量块删不掉，留孤儿块。日志注释里其实已经预警过："文档明明删了却还能搜到，且没有任何报错"
2. **`search(where=...)`**（`retrieval/graph_rag.py` 权限下推、`entity_linker.py:89`）—— **`permitted_doc_ids` 检索层纵深防御失效**

#### 已验证的修法方向（`probe_dynamic_fields.py`，4/4 通过）

把权限字段存成**独立动态列**而不是 JSON 字符串（`enable_dynamic_field=True` 允许写入未声明的键）：

```
✅ 等值过滤 doc_id == "..."  : 1 行
✅ 动态字段可读回            : [('id', 'doc_id', 'team_id')]
✅ 不存在的值不误命中        : 0 行
✅ $in 列表过滤              : 1 行
```

**代价**：存储形态变了 → 需要**重建集合 + 重新 seed**，且是跨模块改动（写入侧 `add_documents` + 过滤侧 `_to_milvus_filter`）。这不是一行两行的小修，**需要人工决策后再动**。

> 教训复用：`like` 子串"能用"不等于"该用" —— 一个会误命中的过滤器比没有过滤器更危险，因为它看起来在工作。

#### 已修复：metadata 改为独立动态列（2026-10-10）

**修法**：`add_documents` 同时写两份 ——
1. **独立动态列**（`doc_id` / `team_id` / `author_id` / `security_level` / `doc_status` / `is_public`）→ 借 `enable_dynamic_field` 成为**可过滤的真实列**
2. `meta_str`（整个 dict 的 JSON 串）→ **保留**，向后兼容既有读取方

**两个踩坑点**

- **ORM 与 MilvusClient 的 API 不能混用**：写成列式 `insert([ids, docs, embs, strs, {col: [...]}])` 会被拒 —— `DataNotMatchException: expect 4 list, got 5`。那个 `{列名: [值]}` 的 dict 形态是 **`MilvusClient.insert`** 的 API，而本模块用的是 ORM 的 `Collection.insert`，它要 **`list[dict]` 行式**。
- **`bool` 两侧必须一致**：Milvus 动态字段对 Python `bool` 支持不稳，写入侧转 `0/1`；`_to_milvus_filter` 生成表达式时也必须输出 `0/1`（写 `field == True` 表达式能解析但**永不匹配** —— 又一个"看起来在过滤、实际全放行"的静默失效）。

**验证（真 Milvus，4/4 通过）**

```
✅ 等值过滤 doc_id == "..."        -> 2 行（此前恒 0 行）
✅ bool 过滤  is_public == 0       -> 1 行
✅ $in 列表过滤                     -> 1 行
✅ delete_by_where 删 2 块, 目标可见 0 行
```

**顺带修的同族缺陷**：`delete_by_where` 之后没 `flush()`。后果比写入不可见更敏感 —— 删文档是权限撤销的一部分，删除不可见 = **已撤销的权限还能继续检索到数据**。

> ⚠️ **判据陷阱**：`get_collection_stats().row_count` 在删除后**不降**（Milvus 统计滞后），但目标数据其实立刻查不到了。用 `row_count` 当判据会去"修"一个不存在的问题 —— 正确判据是**目标 doc 还查不查得到**（见 `probe_delete_effect.py`）。

### 修好过滤之后：确认它是 **fail closed** 而不是 fail open

"过滤恒 0 行"修好之后，有一个**必须回答**的问题：条件匹配不到任何行时，
检索层是返回空（安全），还是**静默忽略条件、返回全部**（危险）？

实测（`probe_search_filter_bypass.py`，真 Milvus）：

    匹配到的 where                        -> 3 命中
    匹配不到任何行的 where(不存在的 doc_id) -> 0 命中    ← fail closed ✅
    不带 where                            -> 3 命中（对照）

**为什么值得单独验**：`fail open` 是「看起来在工作、实际全放行」的静默失效里
**最危险的一种** —— 检索照常返回内容、界面照常显示、没有任何报错，用户完全
无感。而 `fail closed` 至少表现为"搜不到东西"，看得见。

判据要用**必然匹配 0 行**的条件（拿一个不存在的 doc_id），而不是"条件为空"
—— 后者常被下游当成"不过滤"走另一条分支，测不到 fail open。

> 上层接线也确认过：`permitted_doc_ids` 是**关键字必填**（漏传即 TypeError，
> "忘记收紧"与"故意全量"在 diff 里一眼可辨），且向量路有**业务层二次校验**
> （`graph_rag.py:264`），属于纵深防御。

### 权限隔离的真实用户 E2E（比"过滤能命中"更重要）

`test_confidential_doc_not_retrievable_by_viewer` 用**三个真实用户**验同
一份 internal 文档：admin 搜得到 / editor 搜得到 / **viewer 搜不到**。

为什么这条比"过滤能不能命中"更重要 —— 两个方向的故障后果完全不对称：

| 方向 | 症状 | 用户感知 |
|---|---|---|
| 过滤命中失败（fail closed） | 谁都搜不到 | **可见的故障**，会有人报 |
| 过滤放行（fail open） | 别人看到机密内容 | **完全无感**，没有人会报 |

只有第二端值得用真实用户路径守住。而它恰好是纯函数测试最容易漏的——
`check_document_permission` 返回 `False` 是绿的，能不能**真的**不落到
向量结果里，只有走完「算白名单 → 下推向量库(pgvector) → 业务层二次校验」才有答案。

**角色矩阵前提**（`app/rbac.py`）：viewer 只有 `doc:read:public`，
editor 多一档 `internal`，admin 全有。

> 实现说明：现在**用真实 API 改密级**（`PUT /api/documents/{id}/permissions`），不直接改库。
> ⚠️ 第一版是 `sqlite3.connect(app.config.settings.SQLITE_PATH)` —— 切片 5 起业务表在 PG，
> 这条路已不存在；现在改的是后端**自己**的库 ⇒ 天然同一个库。
> 不这么做的后果是：只能写"viewer 能搜到"这种**证不了隔离**的正向断言——
> 那是最容易假绿的形态。

### ⚠️ 假阳性告警：跨进程测试里 `settings.XXX_PATH` 指向**另一个库**（**历史事故，SQLite 时代**）

> ⚠️ 本小节是**历史复盘**（2026-10 的 SQLite 时代）。切片 5 起业务表在 PostgreSQL，
> 这条"两个进程两个库"的形态已不复存在；但**教训仍然有效**：
> 测试改库/改数据时，必须确认**改的和被测的是同一个库**。

这条权限测试第一次跑红时报的是：
`⚠️ viewer 搜到了 internal 文档 —— **权限泄漏**`。

看起来是重大安全缺陷。真因是**测试自己改错了库**：

```
pytest 进程   : 读 backend/.env           → D:/vrstaff-data/sqlite/conversations.db  ← 生产库
E2E 子进程    : conftest 注入 SQLITE_PATH → pytest 临时目录下的库
```

测试里 `sqlite3.connect(app.config.settings.SQLITE_PATH)` 改的是**生产库**，
那里根本没有刚上传的文档 → UPDATE 没生效 → 后端看到的密级仍是 `public`
→ viewer「有权看到」**完全正确** → 测试红了。

**是前置条件守卫救的**：改完密级立刻回读断言
`assert security_level == "internal"`，当场暴露"改的不是同一个库"。

**修法**：改用真实 API `PUT /api/documents/{id}/permissions`，不碰数据库。

**教训（两条，都可复用）**
1. **跨进程测试绝不能用 `settings.XXX_PATH` 直连** —— 那读的是**本进程**的配置，
   与被测子进程注入的值可能完全不同。要改数据就走**真实 API**。
2. **前置条件断言不是"多余的严谨"** —— 它是区分「产品坏了」与「测试没造出场景」
   的唯一手段。没有它，一个假阳性的安全告警会让人去改生产代码。
   本项目已因"测试写生产库"吃过好几次亏（§21/§23），这是同一族问题的又一次。

### 真 LLM 档当前跑不了（2026-10-10 观察）

`pytest tests_e2e/test_e2e_chat_sse.py`（不带 `--offline-llm`）5 条全部
skip，原因是**服务端 429 / 配额耗尽**：

```
SKIPPED [5] LLM 配额耗尽/限流 (服务端日志 429), 环境问题跳过
```

这是**环境容量问题，不是回归** —— skip 机制按设计工作（`docs/e2e-testing.md`
§3 的 marker 约定）。它也说明了为什么**离线档是默认的验证路径**：真 LLM
依赖付费配额，而 CI 与日常回归都应当跑在确定性档上。

要跑真 LLM 档时确保 `.env` 里有可用配额，然后：

```bash
make test-e2e   # 不带 --offline-llm
```

### ⭐ 在环档必须按成本分层（2026-10-11 实测）

在环档每条「上传→摄取」用例都要跑一次**完整摄取**：分块 + bge-m3 向量化
+ LLM 实体抽取 + BM25 全量重建。实测单条 **~10 分钟**（601.84s）。

8 条整档 ≈ 50 分钟，日常根本没法用 —— 一档「跑不完」的测试等于没有。
所以拆成两个 target：

| target | 条数 | 单条耗时 | 用途 |
|---|---|---|---|
| `make test-e2e-full` | 3 | <10s | **日常**（健康 / 类型拒绝 / BM25 可达性） |
| `make test-e2e-full-slow` | 5 | ~10min | 改动摄取链路后跑 |

慢的 5 条都是**必须真摄取**才有意义的：召回 / 删除清块 / 权限隔离 /
索引不被空覆盖 / 图谱抽取计数。它们的慢来自真实工作量，不是测试写得笨 —— 别为了
「跑得快」去 mock 掉摄取，那样就把这一档的存在意义抹掉了。

⚠️ **跑慢档前先确认机器是闲的** —— 冷加载 bge-m3 只要 ~31s，但这几条要跑
5 次完整摄取；机器上一轮测试的残留进程没退干净时，整档会成倍变慢
（曾出现单条 15 分钟仍未到终态，见上节）。

> 与 `make test-e2e-fast`（跳过 llm 用例）的区别：那条按 **marker** 切，
> 这条按**成本**切。前者回答「要不要 LLM」，后者回答「今天有没有时间」。