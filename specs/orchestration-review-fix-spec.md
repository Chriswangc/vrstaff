# VRstaff 编排评审修复 · SPEC（分步实施）

> 来源：2026-10-30 编排四域代码评审（graph / agents / actions / tasks，静态侦察，全部结论带 file:line 实证，基线 = 当前工作区字节）。
> 本 SPEC 把评审产出的 7 条优化建议转化为**可分批执行的修复计划**。本批次只落盘 SPEC，不改任何产品代码（T0 纪律，同 `ia-restyle-spec.md` 先例）。
> ⚠️ 所有 file:line 均为 2026-10-30 工作区快照；实施前逐条复核，行号漂移以**符号定位**（函数名 / 常量名）为准。

---

## 一、需求原文与决策台账

### 1.1 需求原文

> 「帮我整理一份Agent编排的代码评审清单，并针对该项目，给出优化建议」
> 「优化建议 分步骤生成一个spec实施文档」

### 1.2 优化建议 → 批次映射（决策台账）

| 评审建议 | 处置 | 批次 |
|---|---|---|
| 1. router 同步/异步缓存分叉（P0） | ✅ 纳入 | S1 |
| 2. create_approval 原子性 + EXECUTING 巡检（P1） | ✅ 纳入 | S2 |
| 3. 高风险早退分支回传口径对齐 + resume_node 白名单（P1） | ✅ 纳入 | S3 |
| 4. 魔法数字 / 终态元组等常量收敛（P2） | ✅ 纳入 | S4 |
| 5. 文档/注释同步批处理（P3） | ✅ 纳入 | S5 |
| 6. 意图级常量收敛到"唯一可调面"（P2） | ✅ 纳入（与 4 合并） | S4 |
| 7. 超长函数拆分 / output_key 复用 / resume 事务模型 | ❌ 非目标（理由见 §3.2） | — |

### 1.3 与历史评审的衔接（不重复展开，只声明关系）

- `deliverables/engineering-assurance/ai-system-optimization-2026-10-04.md`：P6（supervisor prompt 注入防护）/ P8（每轮 4 次串行 LLM）/ P9（RRF `content[:100]` 去重键）**已知遗留**，本 SPEC 不接管、不展开；
- `orchestration-deepening-2026-10-21.md` §7：WeKnora 不可达 / LLM 单价未配 —— 环境侧问题，非代码修复范围；
- `intent-boundary-alignment-2026-10-21.md` §8：意图门禁余量仅 2 条（41×95%，噪声幅度=上限）—— 已决策保持 95%，仅记录；**S2/S3 的改动不得使该门禁水位下降**（见 §5）。
- 新增条目如需登记进 `tests/test_optimization_status_board_guard.py` 状态看板，实施批次自行登记（该报告自带守卫，漏登记会红）。

---

## 二、问题诊断（全部带 file:line 实证）

### 2.1 A 组：图拓扑与路由（`app/graph/`）

| # | 级别 | 发现 | 实证 |
|---|---|---|---|
| A1 | **P0** | `_graph` 缓存被同步 `get_graph()`（无 checkpointer）与异步 `get_graph_async()`（带 checkpointer）**共享**；同步路径先调用 → 异步路径拿到未挂 checkpointer 的图 → 多轮记忆静默失效，无报错 | `router.py:80-97` |
| A2 | P1 | 诊断门恢复轮 `resume_node` 取自 `pending.get("resume_node")`，**无白名单校验**；未注册节点直接 KeyError，此路径无兜底 | `supervisor.py:803-808` |
| A3 | P1 | 咨询预算双闸比较符不对称：supervisor 侧 `<`，route_after_safety 侧 `<=`；有注释解释（:698-702）但无守卫钉住两处同步 | `supervisor.py:401` vs `:714` |
| A4 | P2 | import 期固化 vs 调用期解析分叉：工具表（:200）/ consult 工具（:248）/ system prompt（:356）import 期固化，`_EMPLOYEE_BY_ID`（:903）调用期解析；测试 monkeypatch 后两侧可分叉 | `supervisor.py` |
| A5 | P2 | `_AGENT_CLASS_BY_NODE` import 期冻结，与 :96「调用时回查保证 monkeypatch 有效」注释矛盾 | `supervisor.py:128-130` |
| A6 | P2 | 多 tool_call 只取 `tool_calls[0]`，其余静默丢弃，无记录 | `supervisor.py:554-557` |
| A7 | P2 | LLM 调用 `except Exception` 把编程错误一并静默降级为静态映射 | `supervisor.py:530` |
| A8 | P2 | `decision="direct"` 伪节点值渗入 `used_agents`，下游过滤须处处容忍 | `supervisor.py:618-622` + `dispatch_log.py:92-125` |
| A9 | P3 | `diagnostic_gate` 在 for 循环体内注册；`_DIAGNOSTIC_GATE_NODES` 出现第 2 个节点会重复注册同名节点（当前仅靠 profile 只声明 1 个不出错） | `supervisor.py:984-985` |
| A10 | P3 | docstring 漂移：`build_supervisor_graph` 仍写 "4 subagent"（实为 5） | `supervisor.py:959-961` |

### 2.2 B 组：安全合规与答案契约（`app/agents/`）

| # | 级别 | 发现 | 实证 |
|---|---|---|---|
| B1 | P1 | business/claim 高风险早退分支**不回传 `retrieval_results`** → safety 的 context_text 为空、citations 侧车恒空；knowledge 已回传，三处不一致 | `business.py:57-68` / `claim.py:55-64` vs `knowledge.py:93-107` |
| B2 | P2 | 兜底话术双份真相源（几乎逐字重复） | `safety.py:146-150` + `fusion.py:386-392` |
| B3 | P2 | safety 内部注释整段重复 + 对应追加逻辑两处重复 | `safety.py:434-436/454-458`、`:438-442/459-462` |
| B4 | P2 | 分支由 TRANSFER_KEYWORDS 触发，日志却写「高风险拒答」，无高风险判定参与 | `safety.py:463` |
| B5 | P2 | 规则编号自相矛盾：注释称「规则 5」，docstring 只声明 4 条规则 | `safety.py:69` vs `:6-10` |
| B6 | P2 | 魔法数字未提常量：连续未解决阈值 `>=3`；引用率 `0.5`；答复截断 600；`duties[:2]` | `safety.py:438` / `citation.py:165` / `supervisor.py:266` / `supervisor.py:225` |
| B7 | P2 | prompt 内硬编码领域数据（SLA 数值 + 工单编号格式写死，不走 profile） | `claim.py:26-29` |
| B8 | P3 | 死代码 `_empty_verdict` 全仓零调用 | `safety.py:242-244` |
| B9 | P3 | 变量遮蔽靠注释纪律（`guardrail_verdict` 不得叫 `verdict`，否则回环永不触发） | `safety.py:491-497` |
| B10 | P3 | `state["messages"][-1]` 直接下标无防御，四份写法各一遍 | `knowledge.py:80` / `business.py:44` / `claim.py:42` / `troubleshoot.py:60` |
| B11 | P3 | knowledge 是 4 个业务 agent 中唯一全程不打日志的 | `knowledge.py:62-68` |
| B12 | P3 | docstring 漂移：employees.py 写 "5 个 Agent 节点"（实为 7）；「三条退化路径」列了 4 项；troubleshoot 注释 "22.9%" 无出处魔法数字 | `employees.py:14` / `:103-104` / `troubleshoot.py:82-83` |

### 2.3 C 组：ActionBus 与任务域（`app/actions/` + `app/tasks/`）

| # | 级别 | 发现 | 实证 |
|---|---|---|---|
| C1 | P1 | `create_approval` 不在 try 内，失败从 `_record` 抛出，打破 `invoke`「永不抛异常」docstring 承诺；且与 CAS WAITING_APPROVAL 是两个独立事务，无原子性 | `bus.py:389-404` vs `:290` |
| C2 | P1 | `claim_pending_action` 置 EXECUTING 后进程崩溃 → 动作行永久卡 EXECUTING；`_replay` 只回显不执行，**无任何巡检扫 EXECUTING 行** | `bus.py:541-553` / `:446-463` |
| C3 | P2 | 验收判据对重试不友好：账本存在任何 FAILED/REJECTED 行即判任务 FAILED，同一步换参数重发成功仍判失败 | `runner.py:187-193` |
| C4 | P2 | 终态清单两份真相：`resume.py` 硬编码元组，未复用 `state_machine.TERMINAL_STATES` | `resume.py:98` vs `state_machine.py:77-79` |
| C5 | P2 | EXECUTING 合法后继不含 CANCELLED —— 运行中任务只能 FAILED 不能取消 | `state_machine.py:64-66` |
| C6 | P2 | `except sqlite3.IntegrityError` 一把抓：任何完整性错误一律当 dedup 冲突并**取消刚建的任务**，未区分约束名 | `queue.py:201-240` |
| C7 | P2 | 幂等键 args 用 `default=str` 序列化，`str()` 相等的不同对象算出同一键 | `bus.py:85-89` |
| C8 | P2 | 审批过期用 ISO 字符串字典序比较；`set_approval_expiry` 接受任意字符串 | `repo.py:1282` / `:1202-1211` |
| C9 | P2 | resume 全文件逐行动作独立连接独立提交，无事务边界（靠 claim/幂等兜底） | `resume.py` 全文件 |
| C10 | P3 | `release` 无状态前置条件无 rowcount 检查，对从未入队的 task_id 也静默"成功" | `queue.py:319-323` |
| C11 | P3 | 死表达式：f-string 中 `{existing and ''}` 恒为空串拼进报错文案 | `queue.py:178` |
| C12 | P3 | 每次操作新建 sqlite3 连接，无 WAL/busy_timeout；隔离靠改 settings 属性（曾连错生产库，注释自述） | `repo.py:202-209` / `:181-199`、`queue.py:101-104` |

---

## 三、修复范围与非目标

### 3.1 纳入范围

A1、A2、B1、C1、C2（P0/P1 五条，全部修）+ 常量收敛（B6、C4，即建议 4/6）+ 文档注释批处理（A10、B5、B4、B12、C11 及同族纯文本项，即建议 5）。
A3（比较符不对称）随 S1-S3 批次顺手补守卫钉住；A4-A9、B2/B3/B7-B11、C3/C5-C12 **登记不排期**（见 §9 未决区，防"顺手修"扩散批次边界）。

### 3.2 非目标（有意不做，防止"优化"变破坏）

| 项 | 不做理由 |
|---|---|
| `SupervisorAgent.__call__` 276 行超长函数拆分 | 它是黄金集路由水位的承重墙；意图门禁余量仅 2 条（噪声=上限），拆分引入的回归风险与门禁抖动叠加，等门禁余量问题解决后再议 |
| 员工 output_key 复用（3 员工共用 "knowledge"、2 员工共用 "business"） | AGENTS.md §E 已声明为有意边界（agent_outputs 无 reducer，handoff 链与 fusion 优先级耦合），待议项不动 |
| resume 无事务边界（C9） | claim/幂等兜底已覆盖主路径；改事务模型属大手术，先登记不排期 |
| C12 连接管理 / C7 幂等键序列化 / C8 过期比较 | 收益低、波及面广（幂等键改动会让**历史动作行的键全部失配**），登记不排期 |
| 历史遗留 P6/P8/P9、WeKnora、LLM 单价 | 已有归属（§1.3），不重复接管 |

---

## 四、分步实施计划（S1–S5）

> 每批固定四要素：**目标 / 改动清单 / 新守卫（能红纪律）/ 回滚动作**。
> 批次间无依赖，可独立提交；S5 是纯文本批，可与任何批次并行。
> ⭐ 全仓纪律：**新写的守卫必须证明自己能红**（变异产品行为 → 守卫应变红，用 `backend/scripts/dev/verify_e2e_catches_regressions.py` 登记），否则它只是一句愿望。

### S1（P0）：router 图缓存分叉

- **目标**：同步图（无 checkpointer，仅测试用）与异步图（带 checkpointer，生产入口）**缓存彻底隔离**，消灭"先同步后异步 → 异步拿到裸图 → 多轮记忆静默失效"的隐蔽通道。
- **改动清单**：
  - `backend/app/graph/router.py:80-97`：拆成两个独立缓存（如 `_graph_sync` / `_graph_async`），或同步路径不缓存（同步版无 checkpointer 仅测试用，重复构建无生产成本）。⭐ 选**双缓存键**：保留同步路径的构建成本节约，且语义显式。
  - 同步清理：`router.py` 模块 docstring 补一段「为什么必须分缓存」的 why 注释（引本 SPEC §2.1 A1）。
- **新守卫**：`backend/tests/graph/test_router_cache_separation.py`
  - 核心断言：同一进程先调 `get_graph()` 再调 `get_graph_async()`，后者编译产物**必须带 checkpointer**（探 `graph.checkpointer is not None` / builder 构造参数）；
  - 反向断言：先异步后同步，同步产物**必须无** checkpointer（防两个方向都分叉）；
  - 能红证明：把 router.py 还原成共享缓存 → 守卫红（变异登记进验证脚本）。
- **回滚**：`git checkout -- backend/app/graph/router.py backend/tests/graph/test_router_cache_separation.py`（带路径，禁 `git restore .`）。

### S2（P1）：ActionBus 审批原子性 + EXECUTING 巡检

- **目标**：① `invoke()` 恢复「永不抛异常」契约；② EXECUTING 卡死动作有恢复路径，不再依赖进程永生。
- **改动清单**：
  - `backend/app/actions/bus.py:389-404`：`create_approval` 纳入 try；`create_approval` 与 CAS `EXECUTING→WAITING_APPROVAL` 合并到**同一连接同一事务**（`repo.py` 先例：`compare_and_set_status` 同事务写 task_events，repo.py:587-595 同款手法）；失败路径落 FAILED 并吞异常（保 `:290` docstring 承诺）。
  - `backend/app/tasks/runner.py`：在现有巡检入口 `sweep_expired_approvals`（:314-347，挂 `POST /api/tasks/hooks/scan`）旁新增 `sweep_stuck_executing_actions`：扫 `task_actions` 中 `status=EXECUTING` 且停留超过阈值（默认 30 分钟，常量进 config）的行 → 尝试 `_replay` 重放；重放不可行则 `finish_action(FAILED)` 并记审计。⭐ 阈值常量放 `app/config.py`（`Settings` 类内，带 why 注释 + 回滚语义），**不要**塞 `judgment_thresholds.py`（那是判定层专属可调面）。
- **新守卫**：`backend/tests/actions/test_executing_recovery.py`
  - 断言①：模拟 `create_approval` 抛异常（monkeypatch）→ `invoke()` 返回 FAILED verdict 而不抛；
  - 断言②：手工造一条 EXECUTING 且 `executed_at` 早于阈值的动作行 → 跑巡检 → 行收敛到 EXECUTED 或 FAILED，绝不留在 EXECUTING；
  - 断言③（能红）：注释掉巡检调用 → 断言②红（变异登记）。
- **回滚**：巡检阈值调到极大值即等效关闭；代码级回滚 `git checkout -- backend/app/actions/bus.py backend/app/tasks/runner.py backend/app/config.py`。

### S3（P1）：高风险分支回传对齐 + resume_node 白名单

- **目标**：① business/claim 高风险路径下 citations 侧车不再恒空（三处口径以 knowledge 为准）；② 诊断门恢复轮消灭唯一一条无兜底 KeyError 路径。
- **改动清单**：
  - `backend/app/agents/business.py:57-68`、`backend/app/agents/claim.py:55-64`：高风险早退分支补回传 `retrieval_results`，对齐 `knowledge.py:93-107` 的写法（检索已执行，回传的是事实不是新开销）。
  - `backend/app/graph/supervisor.py:803-808`：`resume_node` 校验 ∈ `_AGENT_BY_NODE`（或图注册表成员集合），非法值走与 LLM 失败同款兜底路径（静态映射），并记 dispatch_log error。
- **新守卫**：`backend/tests/agents/test_highrisk_retrieval_return.py` + `backend/tests/graph/test_resume_node_whitelist.py`
  - 前者：分别以 business/claim 高风险输入跑 agent → 断言返回 state 含非空 `retrieval_results`（能红证明：删掉回传行 → 红）；
  - 后者：`resume_node="not_a_node"` 走恢复分支 → 断言不抛 KeyError、落到兜底（能红证明：去掉白名单校验 → 红）。
- **回滚**：`git checkout -- backend/app/agents/business.py backend/app/agents/claim.py backend/app/graph/supervisor.py`。
- ⚠️ 实施后必须跑黄金集冒烟（`python -m app.evaluation.runner --limit 5`）：B1 改动会改变 business/claim 高风险路径下 safety 的 context_text，**可能**触发此前不存在的回环升级判据（`no_citation_with_evidence`）——若水位变化，优先怀疑是**回环判据第一次看见真实证据**而非改动引入缺陷，逐条落盘报告判断（`data/eval_reports/`）。

### S4（P2）：常量收敛到"唯一可调面"

- **目标**：散落的魔法数字 / 两份真相的常量收敛，调优变成一次常量改动走 code review。
- **改动清单**：
  - `safety.py:438` 的连续未解决阈值 `3` → `app/config.py` 新常量（如 `UNRESOLVED_TRANSFER_THRESHOLD: int = 3`，带 why 注释）；
  - `citation.py:165` 的 `0.5` → 同上（或收进 citation 模块级具名常量并加 why——它是观测口径不是产品开关，模块级常量即可，**不进** config）；
  - `supervisor.py:266` 的 600、`:225` 的 `duties[:2]` → supervisor 模块级具名常量（纯展示截断，不进 config）；
  - `resume.py:98` 硬编码终态元组 → 改 import `state_machine.TERMINAL_STATES`（`state_machine.py:77-79`），消灭两份真相；
  - 判定口径纪律：**只有"产品可调"的阈值进 config，观测口径进模块常量**——全塞 config 会把可调面撑成新的第二真相源（`utils/judgment_thresholds.py:190` 的分组先例：意图分类/rag 闸门/护栏各自成组）。
- **新守卫**：并入既有 `backend/tests/test_judgment_thresholds.py` 风格，新增断言：`safety.py` 源码（AST 扫描）中不再出现裸 `>= 3` 判断（能红证明：还原字面量 → 红）。
- **回滚**：常量改动逐文件 `git checkout --`（带路径）。

### S5（P3）：文档/注释同步批处理（纯文本，零行为变更）

- **目标**：一次性清掉所有 docstring/注释与代码的漂移——**一次批处理而非顺手改**，这类漂移在本仓历史上反复出现（AGENTS.md §23 dagTopology 手抄数同款）。
- **改动清单**（全部纯文本）：
  - `supervisor.py:959-961` "4 subagent" → 5；
  - `employees.py:14` "5 个 Agent 节点" → 7；`:103-104` "三条退化路径" → 四条；`:784-792` 注释序号与字典顺序对齐；
  - `state.py:156` "侧车三字段" 注释改为不写死数量的表述；
  - `safety.py:69` 规则编号与 docstring（:6-10）对齐；`:434-458` 两段重复注释合并；`:463` 日志文案改为与触发条件一致（"未解决转人工"而非"高风险拒答"）；
  - `queue.py:178` 死表达式 `{existing and ''}` 删除（⚠️ 这是报错文案里的纯文本，但改完必须跑 `tests/tasks/test_queue.py` 确认无断言钉住旧文案）；
  - `troubleshoot.py:82-83` "22.9%" 无出处数字删除或补出处；
  - `safety.py:242-244` `_empty_verdict` 死代码删除（唯一一个"删代码"项：全仓零调用已证实，删除属文本级清理）。
- **新守卫**：无（纯文本批不配守卫；配守卫的成本高于收益——但 `tests/docs/` 与 `tests/test_docs_interview_numbers_guard.py` 等既有数字守卫必须保持全绿）。
- **回滚**：逐文件 `git checkout --`（带路径）。

---

## 五、语义不变式（实施不得破坏的既有约束）

每批实施后，以下存量守卫必须全绿（tests/graph 9 个、tests/actions 10 个、tests/tasks 12 个现存文件）：

- **编排域**：`test_escalation_guard.py`（回环判据/预算/换人/侧车）、`test_state_declared_keys_guard.py`（节点返回键先声明）、`test_chief_consult_loop_guard.py`（咨询回环 29 条）、`test_llm_cost_guard.py`（直连三重前置）、`test_used_agents_counts_producers.py`、`test_fusion_hop_alignment_guard.py`、`test_employee_nodes.py`、`test_employee_tools.py`、`test_dag_canvas_matches_live_graph.py`；
- **动作域**：`test_risk_gate.py`（四档归一/自审批拦截）、`test_idempotency.py`（幂等键/重放）、`test_mcp_wiring.py` + `test_mcp_transport.py`（失败三语义）、`test_bypass_guard.py` + `test_exit_point_guard.py`（AST 两件套）、`test_resume.py`、`test_workspace_server.py`、`test_shell_server.py`、`test_action_sink.py`、`test_real_mcp_path.py`、`test_demo_mcp_servers.py`；
- **任务域**：`test_state_machine.py`（9 状态 15 转移穷尽表）、`test_repo.py`（CAS 唯一写入口）、`test_runner.py`、`test_queue.py` + `test_queue_race_guard.py`、`test_approval*.py`、`test_handoff.py`、`test_task_api_routes.py`、`test_action_executed_at_truth.py` 等；
- **AGENTS.md 已声明不变量**（摘与本 SPEC 相关的）：幂等键构成不含 risk_level（bus.py:76-83 注释）；双闸 = 状态机闸 + 风险闸；安全 4 规则按**答案内容**判定不是轮次标志；`compare_and_set_status` 是状态唯一写入口；生产入口一律 `await get_graph_async()`（S1 修复的正是这条的隐蔽破口）；
- **黄金集冒烟**：S1-S3 每批后跑 `python -m app.evaluation.runner --limit 5`；S3 后跑 `--suite multihop`（跳数上限/不重复承接/引用自洽三个确定性不变量）。

---

## 六、守卫清单

### 6.1 新建（4 条，全部遵守能红纪律）

| 守卫 | 批次 | 守的性质 |
|---|---|---|
| `tests/graph/test_router_cache_separation.py` | S1 | 同步/异步图缓存隔离，双方向 |
| `tests/actions/test_executing_recovery.py` | S2 | invoke 不抛契约 + EXECUTING 必有收敛路径 |
| `tests/agents/test_highrisk_retrieval_return.py` | S3 | 高风险早退回传检索上下文（business/claim） |
| `tests/graph/test_resume_node_whitelist.py` | S3 | 恢复轮节点白名单 + 兜底 |

### 6.2 改写

无。S4 的阈值守卫**并入**既有 `tests/test_judgment_thresholds.py`（新文件无必要）。

---

## 七、验证命令

```bash
# 每批（以 S1 为例，替换对应测试子集）
cd backend && pytest tests/graph/test_router_cache_separation.py -v
cd backend && pytest tests/graph/ tests/actions/ tests/tasks/ -q     # 批次所在域全量
cd backend && python -m app.evaluation.runner --limit 5              # 黄金集冒烟（S1-S3）
cd backend && python -m app.evaluation.runner --suite multihop       # S3 收尾

# 收尾（每批都要——分目录验证有盲区，AGENTS.md §7 实测教训：根目录测试必须跑到）
cd backend && pytest tests/
make lint
```

---

## 八、风险与回退

| 批次 | 主要风险 | 回退动作 |
|---|---|---|
| S1 | 同步路径行为变化（若有隐式调用方依赖共享缓存） | 双缓存键对同步调用方零感知；异常时还原 router.py 单文件 |
| S2 | 巡检误伤慢动作（长任务合法 EXECUTING 被判卡死） | 阈值默认 30min + 只重放不抢跑；等效关闭 = 阈值调极大；代码回退 = 还原 bus.py/runner.py |
| S3 | B1 改变 safety 可见证据 → 回环判据首次命中 → 黄金集水位波动 | 冒烟先行（§S3 ⚠️）；确认是"判据第一次看见真实证据"后按逐条报告处置；代码回退 = 还原三个文件 |
| S4 | 常量搬家漏改引用（import 断链） | 全量 pytest 兜底；逐文件带路径还原 |
| S5 | 删除死代码/死表达式碰上未知的隐式引用 | `_empty_verdict` 已证实零调用；queue 死表达式改后必须跑 `tests/tasks/test_queue.py`；逐文件带路径还原 |

回退纪律（全批适用）：**只带路径还原**（`git checkout -- <file>`），绝不用 `git checkout .` / `git restore .`——会把在途改动一起冲掉（AGENTS.md 变异脚本纪律实测踩过）。

---

## 九、未决与可推翻项

（实施期新发现记在此处，含处置结论；本节初始为空。）

- 登记不排期项（来自 §3.1）：A4-A9、B2/B3/B7-B11、C3/C5-C12 —— 实施期若发现其中某条与批次改动强耦合（改 A 必须顺手改 B 才安全），先在本节登记决策再动，不允许无痕扩散。

### 2026-11-04 实施（S1-S5 落地批次）的发现与偏差

1. **S2 · C2 与 Super-agent 看门狗的分工**：SPEC 落盘（10-30）之后，11-02 的 Super-agent
   批次 2 新增了 `tasks/watchdog.py`（任务级卡死清扫，feature-flag 默认关，已在
   `run_due_tasks` 无条件挂载）。它看 **tasks 表**；C2 的缺口是 **task_actions 表**
   的 EXECUTING 停滞行（claim 后进程崩溃遗留），两者正交。本批按 SPEC 原计划在
   runner.py 新增 `sweep_stuck_executing_actions`，与看门狗同轮挂载。
2. **S2 · C2 收敛语义从"尝试重放"改为"收敛 FAILED"**：认领后执行器可能已产生部分
   副作用（如 shell 命令已跑），自动重跑把"不确定是否执行过"变成"确定执行两次"，
   违背总线"重放=读存储结果不重跑"的幂等哲学。收敛 FAILED + 错误文案留审计，
   与 `sweep_expired_approvals`"重做由人新建子任务"同一先例。
3. **S2 · C1 实现落点**：合并事务做成 repo 新函数 `create_approval_and_suspend_task`
   （返回 `(approval_id, task_suspended)`），`create_approval` 保留（多个测试直接用），
   总线切到新函数。CAS 落空（任务不在 EXECUTING）返回 `suspended=False` 不算错误，
   与旧 best-effort 语义逐字一致。
4. **S4 快照漂移**：`supervisor.py:266` 的 600 在 SPEC 快照后已是具名常量
   `_REPLY_SNIPPET_MAX_CHARS`，只剩 `duties[:2]` 收敛为 `_ROSTER_DUTIES_MAX`。
   ⚠️ 该常量必须定义在 `_build_consult_tools()` 的 import 期调用点**之前**
   （实测：放后面 = NameError，pytest 收集期炸成一片）。
5. **S3 · A2 侧车回传**：error 条目只追加到局部 state 会被覆盖式 state 更新静默丢弃
   （AGENTS.md 侧车三字段同款坑），两条返回路径都必须带上 `**resume_extra`。

### 2026-11-05 code-review 双轴审查的补记（提交前修复）

6. **S3 · A2 再修**：`**resume_extra` 放在返回值展开**最后**会把恢复 agent 自带的
   dispatch_log（输入 error 条目 + 它自己 with_producer 的 produce 条目的**超集**）
   反转成覆盖 ⇒ 恢复轮的生产者归属静默丢失。改为优先取 agent 返回的 dispatch_log，
   守卫补 `test_agent_returned_dispatch_log_survives_resume_extra`。
7. **S2 · C1 补充提炼**：状态翻转从本函数内联 SQL 改走 `_cas_status_in_conn`
   共享原语（与 compare_and_set_status 共用）—— "UPDATE tasks SET status 只此一处"
   的纪律由代码兑现而不是注释自觉。⚠️ CAS 落空（任务不在 from_status）**不回滚**：
   审批单照常提交（旧 bus 语义 = 建单无条件 + 挂起 best-effort，
   `test_suspend_miss_is_not_an_error` 钉这条）。
8. **S5 "4 subagent → 5" 未按字面执行**：SPEC 快照（10-30）之后员工已到 7 个，
   写"5"是新的失真 —— 按当前拓扑如实改写（"4 业务 agent / 员工节点(含 consult)"）。
   偏差在此登记。
9. **S2 · C2 "记审计"的落点**：收敛 FAILED 的审计落在**动作行**（status=FAILED +
   error 文案）与巡检返回值，**不写 task_events** —— 那张表是任务**迁移**账，
   动作行收敛不构成任务迁移，写进去=谎报迁移。
10. **范围补记**：① `tests_e2e/test_e2e_task_lifecycle.py::test_task_visible_in_list_and_detail`
    在 HEAD 上恒 TypeError（8-L 改了返回形状、E2E 没跟）——E2E offline 门禁要绿
    必须修它，属于验证前提而非范围蔓延；② 两份历史报告（optimization-audit E-8 /
    intent-boundary on_chain_start）加更正横幅 —— 是 AGENTS.md "7 处矛盾回填"
    项的落点（那 7 处本就分布在 AGENTS 与历史报告里）。
11. **C8 反模式不复制**：`find_stuck_executing_actions` 的过期比较用
    `julianday()` 而非 ISO 字典序（混格式会错判），并把"无审批单的 EXECUTING
    不会被扫"的边界写进 docstring（若未来出现不经审批的 EXECUTING 路径需加列）。
