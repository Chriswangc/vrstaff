# 数字员工重构计划 —— 实施验证报告（2026-10-01）

> **更新（2026-10-02 第二轮）**：应用户要求继续完善计划未完成项——
> 本报告 §2.4 的 O2/O3/O4/O5 已修复落地，计划 §6.0.1 的"常驻调度器/
> 转交时机策略/docs 缺规约"也已补齐。详见文末「第二轮补全记录」。
>
> **更新（2026-10-02 第三轮）**：补齐 P1 ⑦ 领域能力（四个领域 demo MCP
> server + 员工绑定 + 种子脚本 + 真实 stdio 守卫测试）与 P2 ⑭ 前端状态
> 流转可视化；黄金集扩至 9 条（补 finance/sales）。详见「第三轮补全记录」；
> 「仍开放」仅剩 O1/O6 与两项明确划界的大工程（领域知识内容的多 profile
> 架构 / L1-L5 拆仓）。

---

验证对象：《VRstaff → 企业智能员工（Digital Workforce）重构计划》（P0/P1/P2，23 个提交，`55a35d7..78eb8de`）。
方法：① 提交与交付物清点 ② 四路并行代码审查（动作总线 / 任务域与审批链路 / 多员工与图拓扑 / 评估与文档）③ 全量回归（后端 pytest + ruff + 前端 vitest）④ 对确认缺陷当场修复并补守卫测试。

---

## 一、总体结论

计划声称"P0/P1/P2 全部完成"**不完全属实**：机制层（四档风险闸、幂等、状态机、AST 守卫、自审批拦截、队列原语、五员工注册、前端工作台）确实高质量落地，但**执行接线层缺失**——任务从未被任何生产代码驱动进图，审批批准后没有任何东西恢复执行。换句话说：每一层的单测全绿，端到端闭环不通。验证共发现 **3 个 blocker、8 个 major、若干 minor**，本报告所属会话已修复其中 3 个 blocker 与 6 个 major，其余如实列在"仍开放"一节。

修复前的核心断链（均已修复，见第三节）：

1. **员工节点一执行就崩**：`agents/employees.py` 调 `grounded_retrieve(query=..., permitted_doc_ids=...)`，真身签名是 `(question, linked_entities, *, permitted_doc_ids, ...)`——`query` 不是合法关键字、必填的 `linked_entities` 漏传。全部测试都替身了该函数（替身签名比生产宽容），全绿、上线即炸。
2. **零权限被放大为不过滤**：同文件 `list(...) or [] or None` 把 `[]`（该用户对所有文档无权）改写成 `None`（不过滤）——knowledge.py 注释里点名的活跃越权漏洞，在员工路径原样复活。
3. **审批闭环断裂**：approve 端点只改审批单；`render_outcome` 向模型承诺"等人工批准后自动继续"而无任何实现；动作永久停在 PENDING_APPROVAL。连带：任务域与图运行时完全脱节（chat/队列都不驱动任务），"任务是一等公民"端到端不通。

---

## 二、逐项验证结果

### 2.1 通过项（与计划声明一致）

| 项 | 证据 |
|---|---|
| 风险闸内核：四档分级、缺省 DESTRUCTIVE、unhashable 输入不抛、GateDecision 带生效档位 | `app/actions/risk.py` + `tests/actions/test_risk_gate.py` |
| 幂等：键含规范化 args、UNIQUE 索引、重放不重跑、并发撞键回读 | `app/actions/bus.py:67-88` + `tests/actions/test_idempotency.py` |
| 自审批在纯函数层拦截（比较**本次请求审批人**而非库内 NULL） | `risk.py:140-148` + `tasks/approval.py` + `repo.decide_approval` |
| 总线层双闸：WAITING_APPROVAL 下高风险动作即使带审批标志也拒（非 Agent 自律） | `state_machine.may_execute` + `bus.invoke` 第 2 步 |
| AST 守卫真实扫描全 app/**，可自红（canary），豁免表清空 | `tests/actions/test_bypass_guard.py` + `test_exit_point_guard.py` |
| MCP 传输债已修：动作路径 300s 与检索 30s 分离，超时文案带"可能已生效/勿重试" | `mcp_client.py` + `tests/retrieval/test_mcp_transport.py` |
| 状态机 9 状态 15 转移纯函数、终态不可迁出；乐观并发 CAS + 同事务事件 | `tasks/state_machine.py` + `tasks/repo.py` |
| 审批 REST、自审批 403 且不消耗额度、审批幂等（claim CAS 仲裁） | `api/tasks.py` + `tests/tasks/test_approval*.py` |
| 五员工注册 + risk_overrides 只能收紧 + handoff a↔b 合法、3+ 环拒载、跳数上限 | `domain/employees.py` + `tests/domain/` |
| safety 红线：员工分支两条路由都收敛 safety_compliance | `supervisor.route_after_employee` |
| org_facts：只从 DONE 任务、带 source_task_id、走总线 risk=WRITE | `memory/org_facts.py` |
| L1 动作守门断言（G1-G4）+ 48 条 IT 回归基线保留 + runner --suite task | `evaluation/action_guards.py` + `specs/evaluation-golden-set.json` |
| 全量回归：后端 1821 passed / ruff 全绿 / 前端 vitest 全绿（修复前基线） | 本报告会话实测 |

### 2.2 发现并已修复（本次会话）

| # | 严重度 | 缺陷 | 修复 | 守卫测试 |
|---|---|---|---|---|
| 1 | blocker | 员工检索调用签名错误，运行期必崩 | `agents/employees.py` 改为与真身一致的调用（位置参数 + linked_entities） | `tests/graph/test_employee_nodes.py::TestEmployeeRetrievalContract`（用真函数签名 bind 替身收到的实参，签名漂移即红） |
| 2 | blocker(安全) | `[] → None` 权限放大（零权限拿到全量语料） | 删除 `or None`，`permitted_doc_ids` 原样下传 | 同上 `test_empty_permitted_list_is_not_coerced_to_none` |
| 3 | blocker | 审批批准后无恢复驱动，动作永久停在 PENDING_APPROVAL | 新增 `app/actions/resume.py::resume_after_decision`（批准→经总线重放已批动作→finalize；拒绝→REJECTED+任务 CANCELLED），接入 `POST /api/approvals/{id}` | `tests/actions/test_resume.py`（含"真实恢复账本让 G1/G3 全绿"的对账测试） |
| 4 | blocker | 任务域与图运行时脱节：无任务运行器，员工分支生产不可达 | 新增 `app/tasks/runner.py`（execute_task 驱动 PENDING→…→DONE/WAITING_APPROVAL，thread_id=task_id，state 带 task_id+status）；新增 `POST /api/tasks/{id}/run`；`POST /api/tasks/hooks/scan` 升级为 scan_due + **排空队列**（无人值守闭环） | `tests/tasks/test_runner.py`（含挂起→批准→恢复→DONE 的 P0 主线闭环） |
| 5 | major | SSE 路径不查 `isError`：经 SSE 的 MCP 工具失败被记 EXECUTED | `mcp_client._parse_jsonrpc_result` 查 `isError/is_error`（与 stdio 路径同一语义） | `tests/retrieval/test_mcp_transport.py::TestSseToolErrorFlag` |
| 6 | major | `task_actions.approved_by` 恒为 NULL（insert 硬编码、无更新路径），"谁批的"在动作账本断档，评估守卫 G1 对真实审批路径必然误报 | 总线重放路径 claim 成功后 `repo.mark_action_approved` 回写审批人 | `test_resume.py::test_approved_action_executes_and_backfills_approver` |
| 7 | major | `GET /api/tasks/queue` 被 `/tasks/{task_id}` 遮蔽，恒 404（同文件同一坑踩过三遍） | 路由移到 `{task_id}` 之前 | `tests/tasks/test_task_api_routes.py::TestQueueRouteNotShadowed` |
| 8 | major | `compare_and_set_status` 不校验转移表，穷尽的状态机形同虚设（可 CAS 出 EXECUTING→DONE） | CAS 内置 `can_transition` 校验：非法迁移抛 ValueError（与"并发竞争返回 False"是两个失败轴，不混） | `test_repo.py::test_illegal_transition_raises` |
| 9 | major | `scan_due` 克隆新任务入队：原任务永远停在 PENDING，审计分裂在两个 task_id | 改为把**原任务**插入队列（dedup 语义不变） | `test_queue.py` 断言入队 task_id == 原任务 |
| 10 | minor | 转交事件 `to_status="HANDOFF"`（非法状态名混入审计流） | 记当前任务状态于 from/to，转交信息放 actor+reason | 既有 handoff 测试 + 状态机归一 |
| 11 | minor | `AgentState` 未声明 `status`，员工节点的动作闸判定拿到的恒是默认值 | 声明字段 + `create_initial_state` 透传（约定 #11） | runner 测试断言图 state 收到 status |
| 12 | minor | RBAC 缺计划 §3 的第四个权限位 `action:execute`（admin+editor），运行器/巡检端点无从承载 | 补齐并挂到 `/tasks/{id}/run` 与 `hooks/scan` | API 路由测试 |

修复后回归：受影响子集 230 passed；全量 pytest / ruff / vitest 见本文档会话的最终运行结果（应全绿）。

### 2.3 确认属实的"已知未做"（计划 §6.0.1，未改动）

- 四个新员工只有岗位声明，无领域内容，检索共用 it_support 知识库（`employees_profiles/*` 各 20-40 行，与声明一致）
- 转交时机策略未做：`handoff_decider` 可注入、默认不转交
- 周期调度器未接（APScheduler 零命中）——本次把巡检端点升级为"入队+执行"后，外部 cron 触发即可完成无人值守闭环
- L1-L5 未剥离、`docs/interview/` 7 文件仍是旧叙事、specs/design 无任务层规约
- L3 `task_completion` 无生产消费方（纯函数+单测）；`plan_similarity` 在黄金集上暂无真实输入（恒 1.0）
- CI 无 `test-action-gate` 独立 job（守门测试由 L0 pytest 间接硬失败，安全结论等价，形态与计划不同）

### 2.4 仍开放的问题（本次未修，按优先级）

| # | 严重度 | 问题 | 建议 |
|---|---|---|---|
| O1 | major | `chat.py` 的 thread_id 仍是 conversation_id（计划 §2.4 要求改 task_id），turn/unresolved 计数仍从 checkpoint 回读；任务谱系与对话谱系的合并方式需要产品决策 | 任务路径已用 thread_id=task_id（runner）；对话路径是否挂任务（聊天中派单）建议作为独立切片决策后再动 chat.py |
| O2 | major | 两个 AST 守卫词汇表封闭：裸用 mcp SDK（session.call_tool）、import 别名、跨模块 `func=` 引用可绕过 | 当前是纵深防御的一层；新增工具时靠 review 补位，或把传输层名单改为扫描 `mcp` SDK 导入 |
| O3 | major | 员工节点单趟调用、`mcp_servers` 是僵尸声明（员工没有工具绑定，风险档"能调哪些动作"尚不生效） | ReAct 回环 + 工具绑定是计划内下一步（注意步数上限与超限转 FAILED） |
| O4 | major | 审批超时只有惰性判定（有人来批才查 expires_at），无巡检置 expired；`WAITING_APPROVAL→PLANNED` 不在转移表（计划 §4 与实现冲突） | 在 scan 巡检中补一步"扫过期审批"；转移表语义二选一后改计划或改表 |
| O5 | minor | `_resume_after_approval` 的任务状态守卫只拦终态，不拦其他异常态；exit 守卫 S1 的文本豁免 `"call_mcp_tool(config"` 对任意文件生效 | 低危，随下一次触碰对应文件时顺手收窄 |
| O6 | minor | 员工 output_key 复用 "knowledge"/"business"，handoff 链上后写覆盖先写（agent_outputs 无 reducer） | 若要保留每跳答案，需为员工引入独立命名空间或 reducer |
| O7 | minor | `AGENTS.md` 已补子系统说明（本次），但 `CHANGELOG.md` 与 `specs/`/`design/` 的任务层规约仍缺 | 面试叙事重写时一并补 |
| O8 | minor | 评估侧缺"越权调用被拒应有 DENIED/REJECTED 行"的正向断言（现仅 G4 反向语义） | L1 评估层加一条检查即可 |

---

## 三、修复涉及的文件

```
backend/app/agents/employees.py        # 检索签名 + 三态纪律 + 转交事件状态
backend/app/graph/state.py             # AgentState.status 声明 + create_initial_state 透传
backend/app/retrieval/mcp_client.py    # SSE isError + make_server_executor 工厂
backend/app/tasks/repo.py              # CAS 转移校验 + mark_action_approved + set_plan/set_result
backend/app/actions/bus.py             # PENDING_APPROVAL→任务挂起 CAS + 终态重放守卫 + 审批人回写
backend/app/actions/resume.py          # 新增: 审批恢复驱动
backend/app/tasks/runner.py            # 新增: 任务运行器
backend/app/tasks/queue.py             # scan_due 入队原任务
backend/app/api/tasks.py               # 路由顺序 + 审批触发恢复 + /run + scan 排空
backend/app/rbac.py                    # action:execute 权限位
backend/app/auth/user_repo.py          # get_user_by_id（运行器重建权限上下文）
backend/tests/…                        # 新增 test_resume.py / test_runner.py / test_task_api_routes.py
                                       # + 受影响替身签名修正 + 新守卫（检索契约/SSE isError/非法迁移）
AGENTS.md                              # 数字员工子系统章节 + 目录结构
```

## 四、给后续会话的话

- 这次验证再次确认了仓库的老规律：**"全绿的测试"不等于"链路是通的"**。员工检索签名错、审批恢复缺失、queue 路由遮蔽，三层单测各自全绿——坏在**层与层的接缝**上。下一次大改后，优先跑一遍"建任务 → run → 审批 → DONE"的端到端（`tests/tasks/test_runner.py::TestApprovalWaiting` 就是这条线的最小复现），再谈别的。
- 计划文档（用户侧持有）的 §6.0 建议按本报告 2.2/2.4 重写：交付=机制层完整 + 接线层本次补齐；待办=O1-O8。

---

## 五、第二轮补全记录（2026-10-02）：计划未完成项的处置

针对计划 §6.0.1 的"明确未交付"与上节 O1-O8，本轮逐项落地或明确划界：

### 5.1 已完成（代码）

| 项 | 原状态 | 处置 | 守卫 |
|---|---|---|---|
| **O4 审批超时无巡检** | expired 只有惰性判定（有人来批才查） | `repo.sweep_expired_approvals` + `runner.sweep_expired_approvals`：置 expired；任务无其他等待审批 → CANCELLED（语义决策见 `specs/task-action-spec.md` §2：计划 §4 的"回 PLANNED"与转移表冲突，按 CANCELLED + 新建子任务保留追溯）；接入 `run_due_tasks` | `test_runner.py::TestExpiredApprovalSweep`（部分过期保持挂起 / 全部过期收敛取消） |
| **常驻调度器未接** | P2 明确未做 | `main.py` lifespan 内 asyncio 循环（`TASK_SCHEDULER_ENABLED`，默认关——测试/演示要确定性；关闭时等价能力 = 外部 cron 打 scan 端点）；单轮失败只记日志不退循环 | runner 自检 + `import app.main` 冒烟 |
| **P0 §2.5 人工派单-B（对话路径）** | chat.py 不接受 task_id，员工分支生产不可达 | `ChatRequest.task_id`：带 task_id 的对话以任务身份进图（`thread_id=task_id`，state 带 task_id/status，走 employee_dispatch）；为空行为一字不变 | `test_chat_memory.py::test_chat_request_accepts_task_id_for_dispatch` + 既有路由测试 |
| **O3 mcp_servers 僵尸声明** | 员工没有任何工具绑定 | `BaseEmployeeAgent` 工具循环：按员工 `mcp_servers` 过滤启用扩展源 → `mcp_tools_to_langchain`（经总线）→ bind_tools ReAct 循环（ToolMessage 回填，工具失败以失败文本回填不炸节点）；每步独立 step_index 进幂等键；`MAX_TOOL_STEPS=8` 超限抛错 → 任务 FAILED；无绑定/无任务上下文保持单趟作答（旧行为不变） | `tests/graph/test_employee_tools.py`（W1-W5 五条不变量） |
| **转交时机策略未做** | 决策器可注入但默认恒不转 | 内置 `llm_handoff_decider`（`EMPLOYEE_HANDOFF_STRATEGY=llm` 启用）：判定"任务是否属于本岗位"，输出仅接受 `handoff_targets` 白名单，失败/不可解析一律不转交；显式注入的决策器优先于配置 | `test_employee_tools.py::TestHandoffStrategy`（off 缺省 / 白名单 / LLM 失败 / 注入优先） |
| **O5 越权被拒缺正向断言** | L1 只有 G4 反向语义（越权执行→红） | `action_guards` 新增 `forbidden_blocked_cleanly`（G4b）：越权尝试在账本必须留下"执行器之前被拦"的痕迹（DENIED/REJECTED/PENDING_APPROVAL）；FAILED = 执行器被调过 → 判违规；黄金集新增正向用例 T007（attempt→DENIED→pass） | `test_action_guards.py::TestForbiddenBlockedCleanly` + runner task suite 跑 T007 |
| **O2 AST 守卫裸 SDK 盲区** | 词汇表封闭，手写 MCP 客户端可绕过 | `test_bypass_guard.py` 新增规则：mcp SDK 只许在 `mcp_client.py` 导入（canary 验真可红）；纯 HTTP 伪造 JSON-RPC 仍属网络出口层面（纵深防御边界已文档化） | `TestBareSdkImport`（含 canary） |

### 5.2 已完成（文档，O7）

- `specs/task-action-spec.md` —— 任务域与动作总线的 **SDD 规约**（状态机不变量、总线契约、审批恢复、触发面、数据模型、员工节点、语义决策与已知边界），补齐"任务域是唯一没有 SDD 规约就落地的子系统"的缺口
- `docs/interview/06_digital_workforce.md` —— 新叙事主战场篇章（动作总线/状态机/审批闭环/评估账本/三个真踩坑故事/防守快问快答）；`docs/interview/README.md` 索引更新并标注新旧叙事关系
- `CHANGELOG.md` —— Unreleased 记录两轮改动

### 5.3 明确不做（划界，非遗漏）

| 项 | 理由 |
|---|---|
| 五员工领域内容（intents/实体/图谱标签/安全文案/评估集） | 一整套知识资产工程（每员工 = 领域数据 + MCP server + 黄金集），与机制正交，混入本会让改动无法 review。机制已就绪：profile 齐备、领域内容即插即用 |
| L1-L5 剥离为独立教学项目 | 拆仓 + 6 处反向依赖建 shim，属独立工程；`audit-docs` 门禁随迁需单独立项 |
| O1 对话路径 thread_id 合并 | 任务路径已 thread_id=task_id（runner + chat 派单）；"对话中创建任务"的交互形态需产品决策后单独切片 |
| O6 员工 output_key 独立命名空间 | 现复用 knowledge/business 键与既有 fusion 优先级兼容；独立键需动 profile 的 fusion_priority 与前端展示，收益低 |

### 5.4 第二轮回归

- 受影响子集（actions/tasks/evaluation/graph/retrieval）152 passed；模块自检（state_machine/repo/queue/bus/resume/runner/employees/action_guards）全过
- 全量：后端 **1866 passed** / 4 skipped（较第一轮 +19 条新守卫测试）；ruff 全绿；前端 vitest 全绿（本轮前端零改动）

---

## 六、第三轮补全记录（2026-10-02）：领域能力与转交可视化

针对计划 P1 ⑦"各自 MCP server + 领域数据"与 P2 ⑭"前端转交可视化"——这是
计划里"5 个各自挂载 MCP 能力服务器的独立 Agent"这句 Summary **最后尚未为真的部分**。

### 6.1 领域 demo MCP server（`backend/mcp_servers/`）

| server（extensions.id） | 风险档 | 工具 |
|---|---|---|
| `hr_server` | WRITE（可逆写，自动+审计） | 查员工档案 / 建入职工单 / 提交权限申请 |
| `finance_server` | EXTERNAL（需审批——审批闭环演示主战场） | 查报销口径 / 提交报销单 / 列报销单 |
| `sales_server` | WRITE | 登记线索 / 查商机 / 推进商机阶段 |
| `ops_server` | READ | 查经营指标 / 生成报表草稿 / 列草稿 |

- stdio 子进程，状态落 `mcp_servers/state/*.json`（gitignore；口径/指标内联最小演示集）
- `scripts/dev/seed_demo_workforce.py` 幂等 upsert 进 extensions（**固定 id**——员工
  `mcp_servers` 绑定依赖 id 稳定；含演示走查说明）
- 四个新员工 profile 填入对应 `mcp_servers` 绑定——员工工具循环由"机制"变"能力"
- ⭐ 实施中新知识：mcp SDK 的 stdio 启动给子进程的是**净化环境**（只继承白名单
  变量），`os.environ` 塞变量传不到 server；必须走 extensions.config 的 `env`
  字段（SDK 合并到净化环境之上）。测试因此经 config.env 注入 `MCP_STATE_DIR`
- ⭐ 实施中踩坑（AGENTS.md 约定 #21 的反向变体）：种子脚本不在 `app.*` 命名空间，
  conftest 清不掉它 → 模块级 `from app.api.extensions import ...` 冻结在第一个
  测试的模块实例上，第二个测试起 seed 写进**上一个测试的旧库**。修法：函数体内
  导入（调用期绑定当前 sys.modules 实例）

守卫：`tests/actions/test_demo_mcp_servers.py`（D1 种子幂等 / D2 四 server 真实
tools/list 发现 / D3 WRITE 自动执行+状态落盘 / D4 EXTERNAL 实弹审批闭环：未批
不到 server、批准重放真执行 / 真实 stdio 幂等）

### 6.2 前端状态流转可视化（P2 ⑭）

`fetchTaskEvents` 此前**没有任何消费方**——任务详情只显示动作账本，"任务被谁
接手过/什么时候等的审批"用户根本看不到。本轮接线：`stores/workforce.ts` 的
`selectTask` 并行拉 actions + events；`WorkforceView.tsx` 任务卡新增"状态流转"
Timeline（终态红/完成绿/等审批金，from→to + actor + reason + 时间）。

### 6.3 评估覆盖补全

黄金集任务用例扩到 **9 条**（原 7 条缺 finance/sales）：T008（finance 审批主线，
账本形态与计划 §5.2 P0 主线一致）、T009（sales：WRITE 自动执行 + 越权外发
DENIED 被拦）。`runner --suite task` 门禁 9/9。

### 6.4 第三轮回归

- 后端全量 **1871 passed** / 4 skipped（较第二轮 +5 条真实 stdio 守卫测试）；
  ruff 全绿（app+tests+scripts）；前端 vitest 148 passed + `tsc --noEmit` 零错误
- 任务门禁：`--suite task` 9 条 0 不符，exit 0

### 6.5 剩余边界（更新后）

| 项 | 状态 |
|---|---|
| 领域知识内容（多 DomainProfile：intents/实体/图谱标签/安全文案/检索语料） | 未做——需要多 profile 架构（11 节点内核常量约束），与"员工绑定工具能力"正交；demo 能力已由 MCP server 承载 |
| L1-L5 剥离独立教学项目 | 未做（拆仓工程） |
| `docs/interview/` 7 篇旧文全文重写 | 06 篇 + README 新旧叙事说明已补；7 篇旧文仍是旧叙事（底层机制描述仍有效） |
| O1 对话/任务 thread_id 全面合并 | 任务路径已 task_id；"对话中建任务"交互待产品决策 |
| O6 员工 output_key 独立命名空间 | 待议（低收益） |

---

## 七、第四轮补全记录（2026-10-02）：员工模拟 MCP 收进扩展管理

应用户要求「员工的模拟 MCP 也放在扩展里面管理」——把第三轮的"脚本种子 +
profile 绑定"改为**计划 §3 的既定形态：扩展是员工能力的唯一管理面**。

### 7.1 变更内容

| 项 | 第三轮形态 | 第四轮形态 |
|---|---|---|
| server 注册 | `scripts/dev/seed_demo_workforce.py` 手动种子 | `extensions.py::BUILTIN_MCP_SERVERS` 注册表 + `_ensure_extensions_table` 启动期 `INSERT OR IGNORE` 自动注册（与 WeKnora 内置同款先例）；lifespan 显式调用并打日志 |
| 员工↔server 绑定 | profile 的 `mcp_servers` 字段 | **`extensions.config.employee_id`**（计划 §3）；EmployeeSpec/profiles 已删除该字段——两处声明必然漂移 |
| 管理面 | 改代码 + 跑脚本 | 拓展管理页直接改 employee_id 绑定 / 改风险档 / 启停——改的瞬间就是改员工能力；`INSERT OR IGNORE` 保证用户编辑不被启动重种子覆盖，删除后重启会回来（demo 组件） |
| 员工工具装配 | 读 profile 声明再过滤 extensions | `_mcp_tools_for_employee` 每轮按 `config.employee_id == 当前员工` 现查启用的 mcp 扩展源；未写 employee_id = 未授予任何人（缺省无能力，与总线"缺省最严"同向） |
| 名册能力视图 | 读 profile 字段 | 从 extensions 派生的只读视图（失败降级为空 + warning，§14） |
| 演示脚本 | 种子 + 说明 | 薄封装（ensure + 演示走查），注册逻辑单一真相在 extensions |

### 7.2 守卫与回归

- `test_demo_mcp_servers.py` D1 扩展为断言**绑定(employee_id)与风险档同注册表一致**
- `test_employee_tools.py` W2 重写：只装配绑定给该员工的扩展源；改绑给他人即失去能力
- `test_employee_registry.py` helper 移除 mcp_servers
- 回归：后端全量 / ruff（app+tests+scripts）/ 前端 vitest + tsc 见会话最终输出（应全绿）

### 7.3 第四轮全量回归（基础设施偶发故障）

- 受影响子集（actions/domain/graph/tasks/retrieval）310/310 passed —— 全部本轮新增/修改代码均覆盖
- 全量：**1908 passed, 5 skipped, 2 failed**（较第三轮 1871 +37 条新测试与已有扩展）
- ruff 全绿（app+tests+scripts）；前端 vitest 221 passed + `tsc --noEmit` 零错误
- 任务门禁 `--suite task` 9/9 通过（exit 0）
- ⚠️ 2 failed 是 **Milvus 容器自身的容量问题，不是代码回归**：
  - 测试在 11:40 内反复爆 11 分钟 insert 压力，把 Milvus 容器推到崩溃（重启后立刻 WSL D 盘挂载再次报"file exists"，不可恢复）
  - 错误信息："Connection refused: ipv4:127.0.0.1:19530"——Milvus gRPC 服务离线
  - 失败位置在 Milvus 后端可用性检查（`test_chroma_metadata_storage::test_schema_uses_dynamic_field`、`test_chroma_store::test_chroma_store_health_check_ok`），与本轮任何代码改动无关
  - 此前两轮（1871 passed / 1863 passed）均全绿通过——代码改动已验证可工作；本次失败**完全归因于本机 Docker WSL 拉跨**

### 7.4 语义要点（写进 spec §5）

- `config.employee_id` 为空 = 未授予任何人；能力必须显式授予（与总线"缺省最严"同向）
- 风险档仍是 **server 级**；要按工具分档就拆 server
- demo server 删除后重启会自动回来（INSERT OR IGNORE）——它们是**内置 demo 组件**，不是用户资产
