# E2E 测试体系（backend/tests_e2e/）

> 回答一个老问题：**"全绿的测试 ≠ 链路是通的"**（`deliverables/digital-workforce/implementation-verification-2026-10-01.md` 的核心结论）。
> `backend/tests/` 的 1900+ 用例全部是进程内 TestClient + stub 置换；本目录的用例起**真实 uvicorn 子进程**、打**真实 HTTP**，把 lifespan、路由注册顺序、SSE 真流式、状态机、ActionBus、MCP stdio 全部放进同一条链。

## 1. 运行方式

```bash
make test-e2e          # 全量（llm 用例需要 backend/.env 里有真实 LLM key）
make test-e2e-fast     # 跳过 llm 用例（≈1.5 分钟，CI 同款）
cd backend && pytest tests_e2e -m e2e -v                    # 等价 make test-e2e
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
│  parse_sse 等助手     │           │   Neo4j/Milvus 不在环 → degraded│
└─────────────────────┘           └────────────────────────────────┘
```

**子进程 env 注入（conftest.py）**：

| 变量 | 值 | 为什么 |
|---|---|---|
| `SQLITE_PATH` / `UPLOAD_DIR` / `CHECKPOINT_DB_PATH` / `BM25_INDEX_PATH` | pytest 临时目录 | 数据绝对隔离（本项目发生过测试写生产库的事故，AGENTS.md §21/§23） |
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
| `llm` | 必须过真实 LLM 的用例（审批闭环 / 任务 DONE / SSE token） | **skip**（无 key 自动跳；`sk-test-dummy` 等占位 key 识别为无 key） |

LLM 用例的断言纪律：**只断言结构与状态，不断言答案内容**——任务到 DONE、SSE 事件序列、审计行回写；答案文本换了模型就会漂。

## 4. v1 用例地图（37 条）

| 文件 | 链路 | 亮点断言 |
|---|---|---|
| `test_e2e_health_auth.py` | 健康降级 / 认证 / RBAC | 组件异常 ⟹ 整体 degraded（降级可观测）；editor 能发起不能批；审批 id 是 int |
| `test_e2e_employees.py` | 员工名册 | ⭐ finance 的 `duties` 说财务的话（2026-10-03 身份漂移回归）；capabilities ≠ duties；忙闲随任务推导翻转 |
| `test_e2e_task_lifecycle.py` | 任务生命周期 | 事件审计逐条对照状态机转移表（表外转移 = 有人绕开 CAS）；终态 run 幂等 skipped |
| `test_e2e_approval_loop.py` | 审批闭环（llm） | EXTERNAL 动作→审批单自动创建；自审批 403 且不消耗；批准→重放→DONE→`approved_by` 回写；拒绝→CANCELLED |
| `test_e2e_chat_sse.py` | SSE 真流式（llm） | done 回显 conversation_id；员工闲聊下发 employee 事件（2026-10-03 回归）；缺 id 兜底生成（2026-10-05 修复回归） |
| `test_e2e_queue_scan.py` | 队列 / 巡检（llm） | webhook 同 event_id 去重且是同一任务；载荷冲突显式报 `dedup_conflict`；scan 排空→终态→队列 release |

## 5. 如何新增用例（迭代手册）

1. 新建 `tests_e2e/test_e2e_<chain>.py`，文件级 `pytestmark = [pytest.mark.e2e]`（需要 LLM 再加 `llm`）。
2. 用现成 fixture 拼：`admin_client`（登录态）/ `make_user(role)`（建号+登录）/ `make_task(employee, goal)` / `run_to_completion` / `wait_approval` / `E2eClient.sse(path, payload)`。
3. 断言优先级：**状态与审计**（状态机/账本/事件流）> **协议形状**（SSE 事件序列、字段存在）> 结构性内容（duties 含财务词这类锚点）> 不断言 LLM 文本。
4. 用例间零共享状态：每个用例自己建任务/用户；同 session 里"新库必 X"的假设会踩中其他用例留下的数据（审批用例故意留一个 WAITING_APPROVAL）。
5. 跑法：先 `pytest tests_e2e/test_e2e_<新文件> -v` 单独过，再 `make test-e2e` 全量（确认没有顺序耦合）。

## 6. 第一轮迭代已发现并修复的缺陷（E2E 的价值证明）

1. **`POST /api/chat` 缺 conversation_id 时 done 事件回显 `None`**（`api/chat.py`）：ChatRequest 注释承诺"后端自动生成"但实现透传 None，message_id 变 `msg_None_...`。已修：兜底生成 `conv_<hex>`；回归用例 `test_missing_conversation_id_is_generated_not_none`。
2. **测试认知偏差 ×3**（不是产品 bug，但每个都值得记）：审批单主键是 `id` 不是 `approval_id`；状态机有 `VERIFYING` 态（EXECUTING 不直达 DONE）；建号响应直接返回 `initial_password`。
3. **多待批单是合法形态**：LLM 工具循环每步独立 step_index=独立幂等键，同一目标可产生多个 PENDING_APPROVAL；`finalize_task` 如实等待全部定案。审批测试必须模拟"批完所有待批单"。

## 7. 后续迭代路线（按价值排序）

1. **`step`/`role` 顺序矛盾核实**：AGENTS.md 排查线索称"当前实现先 step 后 role"，E2E 实测当前代码 role 在前（intent 节点 role 先 yield、step 块尾 yield）。该线索现在会误导"连的是不是新进程"的判断，需人工定夺改代码还是改文档。
2. **fake LLM stub server**：OpenAI 兼容假 LLM（脚本化 tool_calls），让审批闭环/DONE 断言离线确定性跑、进 CI。与多调用点（intent/supervisor/员工工具循环）强耦合，做之前先固化现有真 LLM 用例当基准。
3. **Playwright 浏览器级**：登录页 → 名册 5 卡 → 财务专员工作台空态欢迎语（§D 事故的前端视角回归）→ 任务台建任务。复用本目录的 server fixture 思路（playwright webServer + reuseExistingServer）。
4. **Milvus/Neo4j 在环全真链路**：文档上传 → 摄取 → 混合检索 → 对话引用 sources 非空。需要 Docker，只做本机 `make test-e2e-full` 档位，不进 CI。
5. **embed_client 进程级单例释放**：根治 pytest 全量跑 Windows 原生崩溃（README 分批方案只是变通，`make test-safe` 已固化）。
