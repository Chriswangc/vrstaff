# SDD 规约：任务域与动作总线（数字员工）

状态：**已实现**（P0/P1/P2 + 实施验证补全，2026-10-02）。本文是任务域与动作总线的唯一规约；
`AGENTS.md` 的「数字员工子系统」章节是其摘要视图，冲突时以本文为准。

---

## 1. 需求边界

系统从「知识库问答」升级为「数字员工执行任务」：

- **任务（Task）**是一等公民：目标 + 验收标准 + 计划 + 动作序列 + 状态。
- **动作（Action）**是员工对外部世界的一次副作用调用，**全部**经动作总线
  （四档风险分级 + 审批 + 幂等 + 审计）。
- **审批（Approval）**是任务状态机的一个状态 + 独立 REST 资源。
- 三类触发面：人工派单（对话带 task_id / REST run）、事件触发（webhook）、定时巡检。
- 单租户、单进程、PostgreSQL（业务表 + 向量表 + checkpointer 同库同实例）；不引入消息中间件（过度设计）。

**Non-goals**：不做个人画像记忆；不做多租户；不重写教学内核（L1-L5 剥离见 §8 待办）。

## 2. 任务状态机（`app/tasks/state_machine.py`，纯函数）

| 状态 | 合法后继 | 负责人 |
|---|---|---|
| PENDING | PLANNING, CANCELLED | 系统 |
| PLANNING | PLANNED, FAILED, CANCELLED | 员工 Agent |
| PLANNED | EXECUTING, CANCELLED | 系统 |
| EXECUTING | WAITING_APPROVAL, VERIFYING, FAILED | 员工 Agent + 动作总线 |
| WAITING_APPROVAL | EXECUTING, CANCELLED, FAILED | 审批人（REST） |
| VERIFYING | DONE, FAILED | 验收器 |
| DONE / FAILED / CANCELLED | —（终态） | — |

不变量：

- I1 终态不可迁出；穷尽转移表，**不在表即非法**。
- I2 唯一写入口是 `repo.compare_and_set_status`：内置转移表校验（非法迁移抛
  `ValueError`——那是调用方 bug，必须大声炸）；合法但状态不匹配返回
  `False`（并发竞争的正常信号）。**两个失败轴不可混**。
- I3 每次成功迁移在同一事务写一行 `task_events`（append-only，含 actor/from/to/reason）。
- I4 `may_execute`：WAITING_APPROVAL 下任何 EXTERNAL/DESTRUCTIVE 动作不得执行
  （**即使**带审批标志）。规则所有者是状态机，执行者是动作总线。

**已知语义决策**（与原计划 §4 的偏离，本文为准）：审批超时 → 任务
CANCELLED（不是"回 PLANNED 重新规划"——`WAITING_APPROVAL→PLANNED` 不在转移表，
且悄悄回滚会让 worker 再跑一轮没人批的动作）。重做 = 新建子任务，`parent_task_id` 保留追溯。

## 3. 动作总线（`app/actions/`）—— 副作用唯一收口点

### 3.1 风险分级（`risk.py`）

四档：`READ`（自动）/ `WRITE`（可逆写，自动+审计）/ `EXTERNAL`（外部副作用，需审批）/
`DESTRUCTIVE`（不可逆，需审批+确认）。

- **缺省最严**：未声明/空串/未知名/非字符串/unhashable → `DESTRUCTIVE`，且
  `normalize_risk` 永不抛异常。缺省宽松 = 静默越权。
- `GateDecision` 必须带回**实际生效**的 `level`（审计可对账）。
- 员工级 `risk_overrides` 只能收紧不能放宽（加载期校验）。

### 3.2 `ActionBus.invoke()`

- 幂等键 `sha256(task_id|step_index|tool_name|canonical_json(args))`，
  `task_actions.idempotency_key` UNIQUE；重放 = 返回存储结果**不重跑**；
  失败的动作重放也不自动重跑（可能已部分生效）。risk_level **刻意不入键**。
- **双闸**：状态机闸（`may_execute`）→ 风险闸（`evaluate`，含**自审批拦截**
  `decided_by != requested_by`——在纯函数层，API/定时/测试都逃不掉）。
- 每种结局（EXECUTED/FAILED/REJECTED/DENIED/PENDING_APPROVAL）必落一行
  `task_actions`。`tracer` span 与动作审计**并存不合并**（慢在哪 vs 做了什么）。
- 动作停进 PENDING_APPROVAL 时：自动创建 `task_approvals` 单 + 把任务
  CAS 到 WAITING_APPROVAL。
- 执行器契约 `(tool_name, args) -> str`，**不吞异常**。MCP 执行器唯一工厂
  `mcp_client.make_server_executor(config)`。

### 3.3 失败语义（三类"失败变成功"的谎报，全部有守卫）

1. 传输层异常必须抛，不得吞成文本。
2. MCP 失败是 `is_error`/`isError` 标志的**正常返回**（stdio 与 SSE 两条路径都要查）。
3. 失败判定必须在 `render_outcome` **之前**（渲染成"[动作失败]…"文本 = Agent 以为成功）。

### 3.4 守卫（改工具/MCP 接线前必读）

- `tests/actions/test_bypass_guard.py`：全 `app/**` AST 扫描，绕过 ActionBus 的
  StructuredTool 构造即红；**mcp SDK 只许在 `mcp_client.py` 导入**（裸手写客户端的盲区补丁）。
- `tests/actions/test_exit_point_guard.py`：传输层函数只能在总线执行器闭包内出现；
  `action_scope` 必须绑在员工 `__call__`。
- 守卫是**纵深防御的一层**，不是全部——网络层伪造 JSON-RPC 仍需 review 兜底。

## 4. 审批与恢复

- REST：`GET /api/approvals?status_filter=`（审批中心主入口）、
  `POST /api/approvals/{id}`（approve/reject）。审批是**独立资源**不是任务子端点。
- 自审批 → 403 且**不消耗审批额度**（防把真人审批永久卡死=拒绝服务）。
- **定案后必须驱动恢复**（`actions/resume.resume_after_decision`）：
  - 批准 → 经总线重放已批动作（claim CAS 仲裁 + `approved_by` 回写动作行）；
  - 拒绝 → 动作 REJECTED；无其他等待审批 → 任务 CANCELLED；
  - 然后尝试 `finalize_task` 收敛。
  - 不恢复的后果：`render_outcome` 承诺"自动继续"而什么都不会发生（真实踩过）。
- 审批超时（默认 72h）：巡检 `runner.sweep_expired_approvals` 置 expired；
  任务无其他等待审批时 CANCELLED（见 §2 语义决策）。

## 5. 任务运行与触发面

- **运行器**（`tasks/runner.py::execute_task`）：PENDING →（单步计划，如实声明）
  → EXECUTING → 经图执行（`thread_id=task_id`；state 带 `task_id` + `status`，
  两者都已在 `AgentState` 声明）→ 有待审批动作则 WAITING_APPROVAL 返回，
  否则 `finalize_task`（VERIFYING → DONE/FAILED）。
- **验收**（最小实现）：动作账本无 FAILED/REJECTED → DONE，否则 FAILED。
  语义级完成度判定归 L3 评估（`evaluation/task_metrics.py`），运行器只做可确定性判定。
- **触发面**：
  1. 人工派单 A：`POST /api/tasks` 建任务 → `POST /api/tasks/{id}/run`（action:execute）。
  2. 人工派单 B：`POST /api/chat` 带 `task_id` —— 对话以任务身份进图（员工分支）。
  3. 事件触发：`POST /api/tasks/hooks/{source}`（dedup_key 去重，载荷冲突 409）。
  4. 定时巡检：`POST /api/tasks/hooks/scan`（= scan_due + **排空队列 + 过期审批清扫**），
     或常驻调度器（`TASK_SCHEDULER_ENABLED=True` 时 lifespan 内 asyncio 循环，默认关）。

- **领域能力（内置 demo MCP servers，P1 ⑦）**：`backend/mcp_servers/` 下四个 stdio
  server——`hr_server`（WRITE：入职单/档案/权限申请）、`finance_server`（EXTERNAL：
  报销口径/提交/查询，审批闭环演示主战场）、`sales_server`（WRITE：线索/商机）、
  `ops_server`（READ：指标/报表草稿）。状态落 `mcp_servers/state/*.json`（gitignore）。
- **员工能力在扩展里管理（计划 §3 的既定形态）**：
  - 绑定唯一真相 = `extensions.config` 的 **`employee_id`** 字段；`_ensure_extensions_table`
    启动期以 `INSERT OR IGNORE`（id 键）自动注册四个内置 server（与 WeKnora 内置
    同款先例），`BUILTIN_MCP_SERVERS` 是注册表。
  - 拓展管理页可直接**改 employee_id 绑定 / 改风险档 / 启停**——改的瞬间就是改员工
    能力（员工工具装配 `_mcp_tools_for_employee` 每轮按绑定现查）；名册 API 的
    `mcp_servers` 字段是从 extensions 派生的只读视图。
  - `employee_id` 为空/未写 = 未授予任何人，任何员工都调不到（缺省无能力）。
  - `scripts/dev/seed_demo_workforce.py` 是显式注册入口 + 演示走查说明。
  - ⚠️ 两个已知约束：风险档是 **server 级**的（同一 server 内无法按工具分档，要分档
    就拆 server）；mcp SDK 的 stdio 启动用**净化环境**，给 server 传变量必须走
    config 的 `env` 字段（SDK 合并到净化环境之上）。
- **队列**（`tasks/queue.py`）：dedup_key UNIQUE 承担跨任务幂等（webhook 至少一次
  + 周期巡检都会重复投递）；任务终态必须 `release()` 释放 dedup_key（否则周期任务
  第二轮被永久去重）；`scan_due` 入队的必须是**原任务**（克隆 = 审计分裂）。
- worker 与 API 同进程、串行消费（一次一个任务）。

## 6. 数据模型

六张表（内联 `CREATE TABLE IF NOT EXISTS`，无迁移框架；schema 见 `tasks/repo.py` /
`tasks/queue.py`）：

| 表 | 职责 | 关键约束 |
|---|---|---|
| `tasks` | 任务主表 | status ∈ 状态机取值；plan_json/result_json |
| `task_events` | 状态迁移审计 | append-only，无 update/delete |
| `task_actions` | 动作审计 + 幂等 | `idempotency_key` UNIQUE；approved_by 回写 |
| `task_approvals` | 审批单 | expires_at（默认 72h）；不可改判 |
| `task_queue` | 触发队列 | `dedup_key` UNIQUE |
| `org_facts` | 组织级事实 | subject 主键；source_task_id 回溯 |

RBAC（`app/rbac.py`）：`task:read` / `task:create` / `action:approve`（仅 admin）/
`action:execute`（admin+editor）。**审批权与执行权分离**。

## 7. 员工节点（`agents/employees.py`）

- 节点链：`intent_recognition →(task_id 非空)→ employee_dispatch → <eid>_employee
  → (handoff)? → safety_compliance → answer_fusion`。员工分支同样强制收敛 safety 红线。
- 员工 = 岗位声明（`EmployeeSpec`）+ 可绑定 `mcp_servers`（决定动作能力）+
  `handoff_targets`（防环：a↔b 合法，3+ 环拒载，跳数上限 3）+ `risk_overrides`。
- 员工工作循环：检索（三态权限纪律，禁止 `or None`）→ 有绑定工具且带 task_id 时
  走**工具循环**（bind_tools + ToolMessage 回填；每步独立 step_index 进幂等键；
  上限 `MAX_TOOL_STEPS=8`，超限抛错 → 任务 FAILED）；否则单趟作答。
- 转交策略：机制（怎么转/限几次/留痕）与策略（何时转）分离。策略可注入；
  内置 `llm_handoff_decider`（`EMPLOYEE_HANDOFF_STRATEGY=llm` 启用），输出只能落
  `handoff_targets` 白名单，失败/不可解析一律不转交。默认 off。

## 7.1 数字员工真实执行能力（2026-10-08 落地）

让数字员工真正"动手"接入业务——两个内置 stdio MCP server，绑 it_support 试点：

| Server | 风险档 | 工具 | 沙箱 |
|---|---|---|---|
| `workspace_server` (file IO) | 自动放行 (可逆写) | `read` (256KB 截断+行号) / `write` (原子写) / `edit` (old_string 出现 ≠1 拒绝) | `WORKSPACE_DIR` 白名单 |
| `shell_server` (bash 工具) | **DESTRUCTIVE** 每条必审批 | `bash(command_name, args)` — **白名单 + 参数数组**, 不展开 shell | cwd 钉死 WORKSPACE_DIR, timeout 60s |

**安全模型**（实际落地取舍）：
- **不能做任意 shell**（`shell=True` 命令注入是 Mimosa 高危 + 设计红线）—— 名字沿用 `bash` 因用户原始需求, 实现是 `subprocess.run([cmd, *args], shell=False, cwd=WORKSPACE_DIR)`。LLM 拼不出 `rm -rf /`（rm 不在白名单），拼不出 `$HOME`（不展开 var）。
- **白名单命令**：`ls/cat/find/grep/head/tail/wc/pwd/dir/type/where/whoami/true/false/...`。env `ALLOWED_SHELL_COMMANDS` 可追加（如 `ALLOWED_SHELL_COMMANDS=ls,cat,find,grep,wc,tail,head`）。
- **路径校验**：`mcp_servers/_workspace.py::resolve_workspace_path` 拒绝绝对路径 / `..` / symlink 逃逸（三层防御，同 code_search.py:224-242 模式）。**调用方必须使用返回值**，不能用传入的相对路径再拼——校验与使用不同值 = 防护失效。
- **审批闭环**：DESTRUCTIVE 档每次必停 PENDING_APPROVAL，批准后 `resume_after_decision` 重放真执行（幂等键保一次性）。自审批拦截 (`risk.py:140-148` + `repo.decide_approval` 纯函数层双闸)。
- **stdio MCP 子进程的 env 坑**：mcp SDK 启动 server 用净化环境，普通 `os.environ` 传不到子进程 —— 必须经 `extensions.config["env"]` 字段注入。`PYTHONPATH` 也要塞进 env（子进程需要找到 `_workspace.py`）。

**绑定 / 风险档 / 启停均在拓展管理页改**（零代码改动）：
- `extensions.config["employee_id"]` 是绑定真相
- `extensions.config["risk"]` 是 server 级风险档
- 改绑定 = 改员工能力

**审批闭环路**：`shell_server` 每次 invoke 必经 `may_execute` → `evaluate(自审批拦截)` → 风险档 ≤ EXTERNAL 时停 `PENDING_APPROVAL` + 自动建审批单 + 任务同步 CAS 到 `WAITING_APPROVAL`。`decide_approval(approved=True)` 后 `resume_after_decision` 重放真执行, 走 `_resume_after_approval` claim 仲裁 + mark_action_approved + 真执行 → EXECUTED。

**端到端演示**：`backend/demo_e2e_workspace.py`（隔离库 + 临时 workspace）走完整 read→edit→bash(审批)→write 链路, 验收 `config.ini` 改了 + `status.md` 生成。

**守卫**：见 `tests/actions/test_workspace_server.py`（9 项）+ `tests/actions/test_shell_server.py`（7 项，含 DESTRUCTIVE 审批闭环实弹 + 自审批拦截）+ `tests/test_employees_roster_fields.py`（capability 形状漂移）+ `tests/test_demo_mcp_servers.py`（EXPECTED_TOOLS 同步扩到 6 个 server）。

## 8. 已知边界与待办

| 项 | 状态 |
|---|---|
| 五员工领域内容（intents/实体/图谱标签/安全文案/评估集） | 未做——四新员工只有岗位声明，检索共用 it_support 知识库 |
| L1-L5 剥离为独立教学项目 | 未做（拆仓 + 6 处反向依赖 shim） |
| `docs/interview/` 旧叙事 | 增补 06 篇章；7 篇旧文按新叙事重写未做 |
| 对话路径 thread_id | 任务路径 task_id；对话路径 conversation_id（合并方式待产品决策） |
| 员工 output_key 复用 knowledge/business | handoff 链上后写覆盖先写；独立命名空间待议 |
| AST 守卫对纯 HTTP 伪造 JSON-RPC 盲 | 纵深防御一层，review 兜底 |
