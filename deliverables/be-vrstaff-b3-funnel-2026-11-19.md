# 批次 B3：后端实现 —— 触发漏斗口径修对 + 投机只读预跑可用性诊断 + 巡检前置链条

> **分支**：`be/b3-funnel-2026-11-19`（独立 worktree `C:\codePlace\VRstaff\.wtb3`）
> **基线 commit**：`fc46ed1`（`release/vrstaff-v2-2026-11-19`；含 B2 的 `47c7b09`）
> **日期**：2026-11-19 · **角色**：后端工程师
> **派单**：`dev-team/brief-be-b3-2026-11-19.md`
> **输入材料**：`dev-team/ai-vrstaff-superagent-v3-2026-11-19.md`（§1.3 漏斗口径 / §2 缺口 2·3·4 / §5.1 前置条件）
>
> **红线自检**：四个 `super_agent.*` 开关默认值仍 `False`，本批**一个都没打开**；
> `TASK_SCHEDULER_ENABLED` 默认值**未改**；无 schema 变更；无新依赖；
> 对外契约**只增不改**（字段名与类型全部保留，只新增桶 + 修正取值口径）。

---

## 0. 结论先行

| # | 事项 | 结论 |
|---|---|---|
| 1 | **触发漏斗口径修对** | **已修**。查出**三个**口径缺陷（派单说的是两个，第三个是本批新查出来的）：① `task_created` 与 `llm_accepted` 是**同一个 COUNT** ⇒ 面板把两段画成漏斗必然暗示"二筛采纳了却没建出任务"；② `STATUS_FAILED_CREATE` 不进任何桶 ⇒ 漏斗不闭合；③ ⭐**`prefilter_rejected` 用 `prefilter_result LIKE '%预筛%'` 判定，而"预筛通过"也以"预筛"开头 ⇒ 同一行被重复计数**（既算预筛拒、又算二筛拒），**预筛通过率是假的**。修法：新增 `task_create_failed` / `skipped_other` 两个桶 + 修正 `llm_accepted` / `task_created` 两个桶的取值口径（字段名与类型不变）。三条恒等式闭合，守卫 5 条，变异 2 条逐条验过能红。 |
| 2 | **投机只读预跑可用性** | **已查清，没改任何 profile 声明**（那是产品裁定）。事实表见 §3：**`it_support` 名下 READ 档 server = 0**（`workspace_server`=WRITE 带 3 个工具 `read/write/edit`、`shell_server`=DESTRUCTIVE 带 1 个 `bash`）⇒ 4 个工具**全部**被投机 READ 闸 DENY ⇒ 这条路当前**必然跑不出东西**。最小修法建议见 §3.3（只提建议）。 |
| 3 | **`TASK_SCHEDULER_ENABLED` 与巡检** | **已写清链条 + 给了可执行的检查方法**（新增 `python -m app.tasks.patrol`：一条命令打出配置层/进程层/数据层三层事实 + 投机任务状态分布）。链条：判据命中 → 建任务(PENDING) → `mark_due` 即刻到期 → 巡检轮 `scan_due()` 入队 → `claim_next()` 领走 → `execute_task()` 推进状态。**巡检没跑 ⇒ 投机任务永远停在 PENDING**，而面板上"投机在跑"三个字仍然成立。 |

**本批没做的事（如实说）**：

- **没改 profile 的意图-工具声明**（改哪个意图拿哪些工具是产品裁定，本批只报告现状 + 给最小修法建议）。
- **没开任何开关**：`super_agent.*` 四个默认值仍 `False`；`TASK_SCHEDULER_ENABLED` 默认值仍 `False`（那是部署配置，不是代码默认值）。
- **没改前端**：`frontend/src/api/autonomy.ts` 的 `TriggerFunnel` 类型**缺本批新增的两个键**（`task_create_failed` / `skipped_other`），前端要自己加；`AutonomyPanel.tsx` 的 7 个漏斗磁贴**没动**（前端模块）。契约同步**已发给前端工程师**，但**那一轮被同样的账号额度上限打断**（见 §5.2 末）⇒ 前端是否落地**未验证**。
- **没做压测**：本批没新增 IO 路径，只把漏斗的 SQL 从 3 条变 8 条（`trigger_inbox` 表量级 ≤ 10²）⇒ **未压测 + 预估依据**（§6.4 按口径写，不编数字）。

> 📌 **章节对照**（派单条目 ↔ 本报告章节）：
> 派单 §2「投机 READ 工具可用性」⇒ 本报告 **§3**（事实表 §3.2 / 最小修法建议 §3.3）；
> 派单 §3「`TASK_SCHEDULER_ENABLED` 与巡检」⇒ 本报告 **§4**（链条 §4.1 / 运维检查方法 §4.2）。

**2026-11-20 续做这一轮做了什么**（上一轮被账号额度上限打断，代码已存档为 `ce55a12`）：

| 评审意见 | 本轮处置 | 落点 |
|---|---|---|
| ① 口径变更**不是**纯加法 ⇒ 要列消费点影响面 | 新增 **§5.3 消费点影响清单**（全仓 grep 出的 9 个消费点逐个判定受影响与否） | §5.3 |
| ② `prefilter_rejected` 的判定前提要写明 + 给证据 | 新增 **§2.1.1**：列出 P1/P2/P3 三条前提 + 逐条代码证据；并新增 **守卫 F6**（走真实二筛路径造 dedup 冲突，验证它落 `skipped_other` 而非 `prefilter_rejected`）⇒ 前提从"文档承诺"变成"可执行断言" | §2.1.1 / §2.4 / 守卫 F6 |
| ③ 实测数字表留占位、不要编数字 | §6.1 重写：**实跑过的照抄输出**；段 1（后端全量）**未拿到结果 ⇒ 明确写"未验证 + 待技术总监统一跑"**，不写"通过" | §6.1 / §9 风险 11 |
| ④ 资源纪律（不跑 pytest 全量 / playwright / npm build） | 本轮只跑**指定文件**的轻量 pytest（新增守卫 16 条 + 相关既有测试 45 条）+ ruff + mypy + 锚点自检 + 变异验证 | §6.1 |

---

## 1. 分支、基线与回滚

| 项 | 值 |
|---|---|
| 工作目录 | `C:\codePlace\VRstaff\.wtb3`（独立 worktree；**未动** dev / release / `.wtb0` / `.wtb2` / `.wtfe2` / `.wtfe3` / `.wtfe4`） |
| 分支 | `be/b3-funnel-2026-11-19` |
| 基线 | `fc46ed1`（`release/vrstaff-v2-2026-11-19` 当前 HEAD；`47c7b09`=B2 合并点是其祖先） |
| 解释器 | 复用主仓 venv：`C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe`（worktree 内不装第二份 venv） |
| **回滚** | `git -C C:\codePlace\VRstaff\.wtb3 checkout -- . && git -C C:\codePlace\VRstaff\.wtb3 clean -fd` ⇒ worktree 回到基线；本分支**未合并到任何分支** ⇒ 主仓零影响 |

> ⚠️ 基线口径说明：派单正文写的是 `47c7b09`，速览写的是 `fc46ed1`。本批用 `fc46ed1` ——
> 它是 release 分支当前 HEAD，`47c7b09` 是它的祖先（多了一个 e2e 导航辅助修复），**包含 B2**。

---

## 2. 触发漏斗口径修对

### 2.1 查出的三个缺陷（逐条 file:line）

| # | 缺陷 | 落点 | 症状 | 本批处置 |
|---|---|---|---|---|
| **①** | `task_created` 与 `llm_accepted` **是同一个 COUNT** | `app/tasks/trigger_inbox.py`（原 `:211` 与 `:214`，两行都取 `by_status.get(STATUS_ACCEPTED, 0)`） | 面板把两者并排画成两段 ⇒ 暗示"二筛采纳了却没建出任务"，而事实上是同一批行 | 两个桶**各归各的口径**（见 §2.2） |
| **②** | `STATUS_FAILED_CREATE` 不进任何桶 | 原 `:207-216`（`by_status` 里没有它） | 二筛采纳但建任务失败 ⇒ 漏斗不闭合（只在 `received` 里） | 新增 `task_create_failed` 桶 |
| **③** ⭐ | `prefilter_rejected` **重复计数** | 原 `:193-196`：`status=SKIPPED AND prefilter_result LIKE '%预筛%'` | **"预筛通过"也以"预筛"开头** ⇒ 二筛拒绝的行（`prefilter_result` 仍是"预筛通过"，`llm_result`="LLM 拒绝: …"）被**同时**计进 `prefilter_rejected` 与 `llm_rejected` ⇒ `prefilter_passed` 偏小、**预筛通过率是假的** | 改用"这一行**从没进过二筛**"（`llm_result` 为空）判定预筛拒绝 |

> ③ 是本批**新查出来的**（AI 规约 §1.3 只写了 ①②）。它比 ① 更隐蔽：① 只让面板画出自相矛盾的图形，
> ③ 直接让**面板上的数字是假的**（预筛通过率虚低、且拒收原因混在一起）。

### 2.1.1 `prefilter_rejected` 判定的前提与证据（评审意见 4）

**新判据**：`prefilter_rejected = COUNT(status='SKIPPED' AND llm_result = '')`
（原来是 `status='SKIPPED' AND prefilter_result LIKE '%预筛%'`）。

**它在断言什么**：「`llm_result` 为空」⇒「这一行**从没进过二筛**」⇒「它是在**预筛阶段**被拒的」。

**这个等价关系依赖两个前提**，逐条给证据：

| # | 前提 | 证据（代码 / 可执行断言） | 状态 |
|---|---|---|---|
| **P1** | 预筛拒的行**落箱时**就是 `SKIPPED`，且 `llm_result` 取列默认值 `''` | `app/api/tasks.py:470-483`：`pre.verdict == 'rejected'` ⇒ `status=STATUS_SKIPPED`，`record()` 不传 `llm_result` ⇒ 列默认 `''`（`trigger_inbox.py:61-64` 的 `llm_result TEXT NOT NULL DEFAULT ''`） | ✅ 代码可查 |
| **P2** | 预筛**放行后**被改成 `SKIPPED` 的每一条，**都写了非空 `llm_result`** | `app/tasks/trigger_inbox.py` 里 `set_screened()` 只有 **3 个**调用点，全部写非空：<br>① 二筛判不采纳 → `llm_result="LLM 拒绝: …"`<br>② dedup 冲突 → `llm_result="dedup_conflict: …"`<br>③ 建任务失败 → `status=FAILED_CREATE`（**不是** SKIPPED）<br>⇒ 预筛放行后的 SKIPPED 行 **只会**是 ①② 两种，`llm_result` 必非空 | ✅ 代码可查 + 守卫 F6 |
| **P3** | 没有任何路径把 `llm_result` 写成空串 | `set_screened()` 的 `llm_result` 是**必填**位置参数，3 个调用点都传了非空串；`record()` 不接受 `llm_result` 参数 | ✅ 代码可查 |

⇒ P1 ∧ P2 ∧ P3 ⇒ 「`SKIPPED` 且 `llm_result=''`」⟺「预筛阶段拒收」。

**守卫把前提钉成可执行的**（不靠文档承诺）：
`tests/tasks/test_trigger_funnel_closure_guard.py::test_dedup_conflict_row_lands_in_skipped_other_not_prefilter_rejected`
走**真实** `screen_pending_with_llm()` 路径，构造 dedup 冲突（先造一条同 `dedup_key`、载荷不同的任务），
断言该行落在 `skipped_other`、**不**落 `prefilter_rejected`，且恒等式②仍成立。
⇒ 将来谁加一条「跳过但不写 `llm_result`」的路径，这条守卫立刻红。

⚠️ **这条前提是「实现约定」而不是「数据库约束」**：如果将来有人新增一种跳过路径并忘了写 `llm_result`，
`prefilter_rejected` 会**多算**（预筛拒的行被算成"没进过二筛"）。
⇒ 处置约定：**新增任何 `set_screened(..., status=STATUS_SKIPPED, ...)` 调用点时，`llm_result` 必须非空**
（守卫 F6 只覆盖 dedup 这一条；其余路径靠代码评审把这条约定守住）。

### 2.2 改了什么

**改** `backend/app/tasks/trigger_inbox.py::funnel_counts()`（只增不改，见 §2.3 口径表）。
新增两个桶、修正两个桶的**取值口径**（字段名与类型全部保留）：

| 桶 | 口径（改后） | 与改前的关系 |
|---|---|---|
| `received` | 全部收件行 | 不变 |
| `prefilter_rejected` | **预筛阶段**拒收的行（从未进过二筛 ⇒ `llm_result` 为空） | **口径修正**（改前会把二筛拒的行算进来） |
| `prefilter_passed` | `received - prefilter_rejected` | 公式不变，**取值随 ③ 修正** |
| `llm_pending` | 待二筛（`status=PENDING_LLM`） | 不变 |
| `llm_rejected` | 二筛判不采纳（`llm_result` 以"LLM 拒绝"开头） | 不变（口径对，改前是被**重复**计数的那一方） |
| `llm_accepted` | **二筛采纳**的行数 = 已建成任务 + 建任务失败 | **口径修正**（改前只算已建成的） |
| `task_created` | **真建出任务**的行数（`status=ACCEPTED` 且带 `task_id`） | **口径修正**（改前与 `llm_accepted` 同数） |
| **`task_create_failed`** | 二筛采纳但建任务失败（`status=FAILED_CREATE`） | **新增桶** |
| **`skipped_other`** | 预筛放行后被跳过、但不是二筛拒绝的行（当前唯一成因：同一 hook 键已有任务 ⇒ dedup 冲突） | **新增桶** |
| `skipped` | `status=SKIPPED` 合计 | 不变 |

### 2.3 三条恒等式（漏斗闭合 = 可对账）

```
① received        = prefilter_rejected + prefilter_passed
② prefilter_passed = llm_pending + llm_accepted + llm_rejected + skipped_other
③ llm_accepted     = task_created + task_create_failed
```

③ 就是派单要的**「二筛采纳 → 建出任务」可对账**：采纳的条数 = 建出来的 + 建失败的。
⇒ 前端可以把 `llm_accepted → task_created` 画成**一段真漏斗**（两数不同、差值有名字），
而不是两个同数并排。

> ③ 的前提：`ACCEPTED` 行必带 `task_id`（`set_screened()` 在**同一个 UPDATE** 里写 `status` 与
> `task_id`，二者不会分开）。若将来不等 ⇒ 是数据异常，守卫会红。

### 2.4 守卫（新增，能红）

`backend/tests/tasks/test_trigger_funnel_closure_guard.py`（5 条）：

| 守卫 | 钉住的性质 |
|---|---|
| F1 | 二筛拒绝的行**不得**进 `prefilter_rejected`（预筛通过率必须是真的） |
| F2 | `FAILED_CREATE` 行进 `task_create_failed` 桶（失败看得见） |
| F3 | `llm_accepted ≠ task_created`（两个桶是两个真口径，不是同一个数） |
| F4 | 三条恒等式在混合数据（预筛拒/二筛拒/建成/建失败/待筛）下同时成立 |
| F5 | 既有桶名与类型全部保留（只增不改） |
| **F6** ⭐ | **dedup 冲突行落 `skipped_other`、不落 `prefilter_rejected`**（走真实二筛路径）⇒ 把 §2.1.1 的判定前提**钉成可执行的** |

变异证据（§6.3）：把产品行为改坏 → F1 红（M1）、F2/F3 红（M2）、F6 红（M6）。

---

## 3. 投机只读预跑可用性（事实表 + 建议）

### 3.1 机制回顾（为什么"没有 READ 工具 = 什么都做不了"）

投机任务的闸门在 **ActionBus 唯一收口点**：`app/actions/bus.py:371-381` 只放行
`risk=READ` 的动作，其余一律 `DENIED`（理由文案：「投机任务为只读预跑, 禁止执行非 READ 动作; 正式执行请人工建任务」）。
而 **risk 是 server 级的**（`extensions.config.risk`，见 `app/api/extensions.py:31-33`
「风险档是 **server 级**(同一 server 内所有工具共享); 要按工具分档就拆 server」）。

⇒ **一个 server 里的所有工具同档** ⇒ 员工名下没有 READ 档 server ⇒ 该员工的任务
拿到的**每一个**工具都会被 DENY ⇒ "投机在跑"是个空壳。

### 3.2 事实表（实测，非推断）

**数据来源**：`extensions` 表（`config.employee_id` = 绑定，`config.risk` = 档位）+ MCP `tools/list` 枚举。
**命令**（见 §6.2）：`python -m app.agents.speculative`（事实表）与探针脚本（工具级）。

| intent | 投机判据覆盖 | 受理员工 | READ 档 server | WRITE | EXTERNAL | DESTRUCTIVE | 该员工名下工具（实测） | 只读预跑可用? |
|---|---|---|---|---|---|---|---|---|
| `troubleshoot` | ✅ | `it_support` | **0** | 1（`workspace_server`） | 0 | 1（`shell_server`） | `workspace_server`: `read` / `write` / `edit`（3 个）<br>`shell_server`: `bash`（1 个） | ❌ **必然全 DENY** |
| `claim` | ✅ | `it_support` | **0** | 1 | 0 | 1 | 同上（同一个员工，同一批工具） | ❌ **必然全 DENY** |
| `knowledge` | ❌ | —（判据不覆盖） | — | — | — | — | — | 不建投机任务 |
| `business` | ❌ | —（判据不覆盖） | — | — | — | — | — | 不建投机任务 |
| `transfer` | ❌ | —（判据不覆盖） | — | — | — | — | — | 不建投机任务 |
| `general` | ❌ | —（判据不覆盖） | — | — | — | — | — | 不建投机任务 |

**工具级闸门判定**（逐个 server 代入 `speculative_read_only_guard`）：

| server | risk | 工具数 | 投机 READ 闸判定 |
|---|---|---|---|
| `workspace_server` | WRITE | 3（`read`/`write`/`edit`） | **DENY** |
| `shell_server` | DESTRUCTIVE | 1（`bash`） | **DENY** |

⚠️ **关键细节**：工具名字叫 `read` 并**不能**让它通过 —— 闸门看的是 **server 级 risk**，
`workspace_server` 是 WRITE 档 ⇒ 它的 `read` 工具也按 WRITE 判 ⇒ DENY。
这正是 extensions 设计注释说的「要按工具分档就拆 server」。

**结论**：当前**唯一**两个投机意图（`troubleshoot` / `claim`）的只读预跑**必然被全 DENY** ⇒
投机任务即便被巡检取走、进了执行，也是**空跑**（拿不到任何工具结果）。

### 3.3 最小修法建议（只提建议，**未改**）

> ⚠️ 以下是**建议**，不是已做的改动。改哪个意图拿哪些工具 = **产品裁定**，本批不动。

| 方案 | 改动面 | 效果 | 代价 / 风险 |
|---|---|---|---|
| **A（推荐）** 拆 server：把 `workspace_server` 的**只读**部分拆成独立 server（`risk=READ`，只暴露 `read`），另建一个 WRITE 档 `workspace_write_server`（`write`/`edit`） | `app/api/extensions.py` 的 `BUILTIN_MCP_SERVERS` 增 1 行 + 绑定改 1 行 | `it_support` 名下立刻有 READ 档 server ⇒ 只读预跑**真的能跑**；**投机闸的安全边界不变**（投机任务仍然拿不到 write/edit/bash） | 需新增一个 MCP server 脚本（可从 `mcp_servers/_workspace.py` 复用同一实现，只暴露只读工具）；存量库要迁移绑定 |
| **B** 把 `ops_server`（唯一 READ 档 server）的绑定从 `ops` 改到 `it_support` | `BUILTIN_MCP_SERVERS` 改 1 行 `employee_id` | 一行改动即生效 | **副作用大**：`ops` 员工会失去唯一的只读能力；且 `ops_server` 暴露的是经营指标类工具，与故障排查语义不合 ⇒ **不推荐** |
| **C** 放宽投机闸（允许 WRITE 档动作） | `app/agents/speculative.py::speculative_read_only_guard` | 投机任务能真的动手 | ❌ **违反机制本质**（投机 = 只读预跑），且 WRITE 档自动执行、无审批 ⇒ **不建议，强烈反对** |

**建议**：走 **A**。A 的关键是「**按工具分档就拆 server**」这条既有设计规则，而不是给闸门开后门。

### 3.4 后端侧的可观测落地（本批做的那部分）

新增 `backend/app/agents/speculative.py`：

| 函数 | 作用 |
|---|---|
| `speculative_employee_ids()` | 投机判据可能落到哪些员工（由 `SPECULATIVE_INTENTS` 派生，不查注册表） |
| `read_policy(employee_id)` | 该员工的只读预跑可用性**事实**（server 级风险档分布 + 可用工具 + 阻塞原因） |
| `speculative_read_policy()` | 上面那个的聚合视图（面板读侧） |

并在 `GET /api/observability/autonomy` 的 `speculative` 段**新增** `read_policy` 字段（§5）。

⚠️ **只读 extensions 表，不做 MCP 工具发现**：`tools/list` 要拉起子进程（实测 ~1.2s/server），
放进观测端点会让每次打开面板都等几秒。
⇒ 没有 READ server 时「可用工具 = 0」是**确定**的；有 READ server 时工具名是**未知**（`null`）——
**未知就说未知**，不猜（与「降级用 `null` 表示未知」同款纪律）。

**守卫**（`backend/tests/tasks/test_speculative_read_policy_guard.py`，6 条）：

| 守卫 | 钉住的性质 |
|---|---|
| R1 | 投机判据覆盖的意图 → 受理员工映射（`troubleshoot`/`claim` ⇒ `it_support`） |
| R2 | **事实表**：it_support 名下 READ 档 server 数 = 0 ⇒ `usable=false`、`allowed_tools=[]` |
| R3 | **正向对照**：绑一个 READ 档 server 后 ⇒ `usable=true`（证明这条诊断不是恒假的） |
| R4 | 缺 `risk` 声明的 server 按**最严档**算（不得静默当 READ） |
| R5 | 不可用 ⇒ 名下每个 server 的档位**都会被投机 READ 闸 DENY**（事实表与闸门行为对得上） |
| R6 | 观测端点的 `speculative.read_policy` 说真话（字段在、值与诊断函数一致） |

变异证据（§6.3）：M3（诊断恒说可用）、M4（投机闸被拆掉）两条各自能红。

---

## 4. `TASK_SCHEDULER_ENABLED` 与巡检：完整链条 + 运维检查方法

### 4.1 「开关全开 ≠ 看得见在跑」的完整链条

```
[1] 配置层   TASK_SCHEDULER_ENABLED=false(默认)  ⇒ lifespan 不起调度协程 ⇒ 后面全不发生
      ↓ (改 backend/.env + **重启后端**; 启动期读, 热改不生效)
[2] 进程层   调度协程活着(main.py 的 lifespan 循环) ⇒ 每 60s 跑一轮 run_due_tasks()
      ↓
[3] 判据层   super_agent.speculative 开 ⇒ 判据被调用 ⇒ judge_hit/miss 计数动
      ↓
[4] 建任务   判据命中 ⇒ create_task(status=PENDING, source=speculative) + mark_due(即刻到期)
      ↓
[5] 入队     巡检轮 scan_due() 把到期的 PENDING 任务收进 task_queue(queue_status=QUEUED)
      ↓
[6] 领走     巡检轮 claim_next() 认领(queue_status=CLAIMED) ⇒ execute_task()
      ↓
[7] 推进     PENDING → PLANNING → PLANNED → EXECUTING → VERIFYING → DONE/FAILED
```

**卡在哪一环 ⇒ 看到什么**：

| 卡点 | 现象 | 怎么确认 |
|---|---|---|
| [1]/[2] 巡检没跑 | 投机任务**永远停在 PENDING**；`patrol.running=false`；`patrol.blockers` 非空；`last_patrol_at=null` | `python -m app.tasks.patrol`（§4.2） |
| [3] 投机开关没开 | 连判据都不跑 ⇒ `judge_hit_rate=null`、列表空 | 看 `speculative.counters` |
| [5]/[6] 巡检跑了但没取走 | 任务仍 PENDING，但 `task_queue` 里有 QUEUED 行 | `python -m app.tasks.patrol` 的队列段 |
| [7] 跑起来了但空跑 | 状态推进了，**没有产出** ⇒ 因为工具全被 DENY（§3） | `speculative.read_policy.usable=false` |

> ⭐ **最关键的一条**：**巡检没跑时，投机任务照样会被建出来**（[3][4] 与巡检无关）⇒
> 面板上「已建投机任务 N 条」+「状态 PENDING」= **巡检没在跑**，
> 不是「投机判据不准」也不是「任务建不出来」。

### 4.2 运维可执行的检查方法

**新增一条命令**（本批加的，只读，不写业务数据）：

```bash
cd C:\codePlace\VRstaff\.wtb3\backend
C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe -m app.tasks.patrol
```

实际输出（本地库，四个开关全关、调度器未开）：

```
巡检前置检查
  1) 配置层 TASK_SCHEDULER_ENABLED = False  → 不会跑(改 .env 并重启后端)
  2) 进程层 调度协程 alive      = False  → 本进程没有常驻巡检协程
  3) 巡检 running               = False
  已开启的机制: (四个全关)
  上次巡检: 从未巡检(开关全关期间心跳不落盘) / 有产出=None
  上次巡检明细: (无)
  投机任务状态分布: (一条都没有)
  队列待领(QUEUED): 0
```

**配套的三条人工核对**（同一件事的三个视角）：

```sql
-- ① 巡检心跳(开关全开时才有; 全关期间**不落盘**是设计, 不是故障)
SELECT value FROM app_settings WHERE key = 'internal.patrol.last_round';

-- ② 投机任务卡在哪儿(全卡 PENDING ⇒ 巡检没在跑)
SELECT status, COUNT(*) FROM tasks WHERE source = 'speculative' GROUP BY status;

-- ③ 队列里有没有待领的(= QUEUED 而任务还是 PENDING ⇒ 巡检领不动/执行器卡住)
SELECT task_id, queue_status, enqueued_at FROM task_queue WHERE queue_status = 'QUEUED';
```

**端点口径**（面板同源数据，恒 200）：

```
GET /api/observability/autonomy
  patrol.scheduler_enabled  配置层: 该跑吗
  patrol.loop_alive         进程层: 协程活着吗
  patrol.running            两者皆真
  patrol.last_patrol_at     上次落过心跳的时刻(null = 从没落过)
  patrol.last_patrol_detail 上次那一轮的明细(5 个计数)
  patrol.blockers           为什么不会生效(原文, 前端可直接展示)
  patrol.switches_on        当前开着的开关键
```

**手动跑一轮**（演示/排障用，**真的跑动作**，需 `action:execute` 权限）：

```bash
POST /api/tasks/hooks/scan
```

⚠️ 注意：这个端点**排空队列**（会真的执行任务、真的发动作），不是只扫。

**守卫**（`backend/tests/tasks/test_patrol_speculative_chain_guard.py`，4 条）：

| 守卫 | 钉住的性质 |
|---|---|
| C1 | 投机任务建出来 = `PENDING` **且已到期**（`due_at` 有值 ⇒ 下一轮巡检就能取走） |
| C2 | 巡检跑一轮 ⇒ 投机任务**被取走**（队列行变 `CLAIMED`）+ 巡检心跳落盘 |
| C3 | 巡检没跑 ⇒ 任务停在 `PENDING`、队列里没有它、快照明确报「巡检没在跑」（`blockers` 非空） |
| C4 | 四个 `super_agent.*` 开关默认**全关**、`TASK_SCHEDULER_ENABLED` 默认值未改（本批一个都没打开） |

变异证据（§6.3）：M5（巡检快照恒说"在跑"）能红。

---

## 5. 对外契约变更（只增不改）

### 5.1 `GET /api/observability/autonomy` —— `trigger.funnel` 新增 2 个桶

| 字段 | 类型 | 语义 | 空值口径 |
|---|---|---|---|
| `task_create_failed` | int | 二筛采纳但建任务失败（`status=FAILED_CREATE`） | `0` = 没发生过建任务失败 |
| `skipped_other` | int | 预筛放行后被跳过、但不是二筛拒绝的行（当前唯一成因：dedup 冲突） | `0` = 没有这类跳过 |

**取值口径被修正的 2 个既有桶**（字段名、类型、层级全部不变）：

| 字段 | 改前 | 改后 | 影响 |
|---|---|---|---|
| `llm_accepted` | `status=ACCEPTED` 的行数 | 二筛采纳的行数（= 建成 + 建任务失败） | 值**只增不减**（多了建失败的行） |
| `task_created` | `status=ACCEPTED` 的行数 | `status=ACCEPTED` 且带 `task_id` 的行数 | 与 `llm_accepted` **不再是同一个数** |
| `prefilter_rejected` | `SKIPPED` 且 `prefilter_result` 以"预筛"开头 | `SKIPPED` 且**从没进过二筛**（`llm_result` 为空） | 值**变小**（不再把二筛拒的行算进来）⇒ 预筛通过率变真 |

⇒ **前端必须改的**（前端模块，本批未动）：
`frontend/src/api/autonomy.ts` 的 `TriggerFunnel` 接口加两个键（可选加，不加也不报错）：

```ts
  /** 二筛采纳但建任务失败（status=FAILED_CREATE）。0 = 没发生过 */
  task_create_failed: number
  /** 预筛放行后被跳过但非二筛拒绝的行（当前成因: dedup 冲突）。0 = 没有 */
  skipped_other: number
```

⇒ **前端可以继续照抄的规约**（AI 规约 §3.3 的口径按本表更新）：
- `llm_accepted`（"二筛采纳"）与 `task_created`（"建成任务"）**现在是两个数** ⇒
  画成两段漏斗**不再自相矛盾**；差值 = `task_create_failed`。
- `prefilter_rejected` 现在只含**预筛阶段**的拒收 ⇒ 「预筛通过率」可以放心画。

### 5.2 `GET /api/observability/autonomy` —— `speculative` 新增 `read_policy`

```json
"read_policy": {
  "employee_ids": ["it_support"],
  "usable": false,
  "allowed_tools": [],
  "blocked_reason": "员工 it_support 名下没有 READ 档 MCP server(现有: shell_server(DESTRUCTIVE)、workspace_server(WRITE)) ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果",
  "risk_counts": { "it_support": { "READ": 0, "WRITE": 1, "EXTERNAL": 0, "DESTRUCTIVE": 1 } },
  "servers": [
    { "employee_id": "it_support", "id": "shell_server", "risk": "DESTRUCTIVE" },
    { "employee_id": "it_support", "id": "workspace_server", "risk": "WRITE" }
  ],
  "degraded": false
}
```

| 字段 | 空值口径（**未知 ≠ 没有**） |
|---|---|
| `usable` | `false` = 确实没有 READ 档工具；**`null` = 未知**（读不到扩展源表），不是 `false` |
| `allowed_tools` | `[]` = 确定没有可用只读工具；**`null` = 未知**（有 READ server 但本次没做 MCP 工具发现） |
| `blocked_reason` | 不可用时的人话原因（前端可**原文**展示，不必自己改写） |
| `degraded` | `true` = 该源取不到 |

> ⚠️ 投机源整体降级时，`speculative.read_policy` 走占位：`usable=null`、`allowed_tools=null`、
> `degraded=true` —— **不许**用 `false`/`[]` 冒充"读不出来"。

### 5.3 消费点影响清单 —— 口径变更**不是**纯加法（评审意见 3）

⚠️ **本批的字段名与类型是纯加法，但三个既有桶的**取值口径**变了** ⇒
凡是"按这些数算比率 / 画漏斗 / 做断言"的地方都要重看一眼。下面是**全仓 grep 出来的完整消费点**：

| # | 消费点 | file:line | 怎么消费这三个数 | 受影响？ | 处置 |
|---|---|---|---|---|---|
| 1 | 前端类型层 | `frontend/src/api/autonomy.ts:29-38` | `TriggerFunnel` 接口声明 7 个桶；注释只写「口径由后端 `funnel_counts` 决定, 前端不许自己算」 | **是** | 缺 `task_create_failed` / `skipped_other` 两个键 ⇒ TS 层看不见（运行时无碍）；另建议把 §5.1 的口径写进字段注释 |
| 2 | 前端面板 | `frontend/src/components/AutonomyPanel.tsx:36-44`、`:120-131` | 7 个磁贴按 key 取值渲染**原始计数**（**不计算比率**，逐行核过） | **是（语义）** | 代码不用改就能渲染；但「二筛采纳」与「建成任务」现在**是两个数**（可画真漏斗），「预筛拒绝」值变小（真实了）。文案与磁贴增删由前端决定 |
| 3 | 前端测试夹具 | `frontend/tests/autonomyPanel.test.tsx:38-46`、`:79-82` | **手写假数据**（`received 10` / `prefilter_passed 6` / `prefilter_rejected 4` / `llm_accepted 3` / `task_created 3`） | **是（夹具在教旧口径）** | 夹具里 `llm_accepted` 与 `task_created` **同为 3** —— 那是**旧口径**的写照。建议改成不同值（3 与 2）并补 `task_create_failed: 1`，否则测试等于在固化"这俩同数"。⚠️ 该夹具**不连后端** ⇒ 后端口径变更**不会**让它红，**必须人工改** |
| 4 | 后端既有测试 | `backend/tests/tasks/test_trigger_filter.py:224`（`prefilter_rejected == 1`）、`:310`（`task_created == 1`） | 直接断言桶值 | **否** | 实测仍绿（见 §6.1 段 0），无需改 |
| 5 | 后端端点 | `backend/app/api/autonomy.py:70` | `funnel_counts()` 原样透传 | **否** | 返回包络/形状不变，只是多了两个键 |
| 6 | 仓内脚本 / 定时任务 | —— | —— | **无** | 全仓 grep（`llm_accepted\|task_created\|prefilter_rejected\|prefilter_passed\|skipped_other\|task_create_failed`）只命中上表这些；`funnel_counts()` 的**调用点只有** `app/api/autonomy.py:70` 与测试 ⇒ **仓内没有任何脚本按这些数算比率**（比率若要出现，是前端现算的，规则由前端定） |
| 7 | 规约文档 | `specs/super-agent-alignment-spec.md:114` | 「trigger 漏斗（received → prefilter_passed → llm_accepted → task_created / skipped 计数）」 | **否** | 改后**仍然成立**，而且现在真的是两级 ⇒ 不用改；若要加一句「口径见 `deliverables/be-vrstaff-b3-funnel-2026-11-19.md` §2」更好 |
| 8 | 仓外 AI 规约 | `dev-team/ai-vrstaff-superagent-v3-2026-11-19.md` §1.3 | 口径表 + §3.3 展示文案表 | **是** | `llm_accepted` / `prefilter_rejected` 的措辞**已过时**（写于旧口径）。那是 AI 应用工程师的文档，**本批不改** ⇒ 已列进 §9 风险 1，请技术总监裁定由谁更新 |
| 9 | 观测/运维脚本 | —— | —— | **无** | 仓内无按这些数做断言的运维脚本；本批新增的 `python -m app.tasks.patrol` 只读 `tasks` / `task_queue` / `app_settings`，**不碰漏斗** |

**一句话结论**：**只有前端（类型层 / 面板 / 测试夹具）与那份仓外 AI 规约会受影响**；
后端自身、仓内脚本、规约文档都不受影响。前端测试夹具因为是手写假数据，**必须人工改**（不会自动变红）。

> 📌 **前端契约同步的状态**：同步消息已发给前端工程师（含两个新键、三个改口径的桶、`read_policy` 的形状与空值口径），
> 但**那一轮被账号级 Token Plan 额度上限打断**（provider rate-limit 2056，37 次工具调用后终止）⇒
> **前端是否已落地未验证**。本批**没有**改任何前端文件。

---

## 6. 怎么验证（命令 + 输出）

### 6.1 四段全量 + ruff + mypy + 锚点自检

> 全部在 `C:\codePlace\VRstaff\.wtb3\backend` 下执行，解释器复用主仓 venv
> （`C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe`）。

**本轮（2026-11-20 续做）实跑 —— 轻量项**（技术总监要求：不要跑 pytest 全量 / playwright / npm build）：

| 项 | 命令 | 输出 |
|---|---|---|
| 本批新增守卫（3 个文件） | `python -m pytest tests/tasks/test_trigger_funnel_closure_guard.py tests/tasks/test_speculative_read_policy_guard.py tests/tasks/test_patrol_speculative_chain_guard.py -q` | `16 passed in 4.02s` |
| 受影响的既有测试（5 个文件） | `python -m pytest tests/tasks/test_trigger_filter.py tests/tasks/test_autonomy_endpoint.py tests/tasks/test_autonomy_patrol_contract.py tests/tasks/test_speculative_delivery_observability_guard.py tests/agents/test_speculative.py -q` | `45 passed in 16.49s` |
| ruff | `python -m ruff check app/ tests/ scripts/` | `All checks passed!` |
| mypy | `python -m mypy --no-warn-unused-ignores` | `Success: no issues found in 158 source files` |
| 锚点自检 | `python scripts/dev/verify_e2e_catches_regressions.py --check-anchors` | `[check-anchors] ✅ 变异清单健康: 1127 条, 锚点全部恰好命中 1 次` |
| 变异验证（6 条） | `python C:\Users\王海彬\AppData\Local\Temp\opencode\b3_mutation_check.py` | `结果: 全部能红`（6/6） |

**上一轮（2026-11-19，存档提交 `ce55a12` 之前）实跑 —— 重的三段**：

| 段 | 命令 | 输出 |
|---|---|---|
| 段 2 | `python -m pytest tests/evaluation --tb=short -q` | `111 passed, 1 warning in 17.72s` |
| 段 3 | `python -m pytest tests/learn_l1 tests/learn_l2 --tb=short -q` | `51 passed, 28 warnings in 7.71s` |
| 段 4 | `python -m pytest tests/learn_l3 tests/learn_l4 tests/learn_l5 --tb=short -q` | `168 passed in 21.07s` |
| 段 1（后端全量） | `python -m pytest tests/ --ignore=tests/learn_l1 … --ignore=tests/evaluation --tb=short -q` | ⛔ **未拿到结果** —— 后台跑到一半被账号额度上限打断 ⇒ **未验证** |

⚠️ **两处如实标注**：
1. **段 1（后端全量）未验证** —— 上一轮后台任务在额度上限时被终止，**没有拿到 pytest 汇总行** ⇒ 不写"通过"。
   ⇒ **待技术总监统一跑**（命令见上表，仓内已带 `ce55a12` 与本轮提交）。
2. 段 2/3/4 跑在"把两处字面量换成同名常量"（`_LLM_REJECTED_PREFIX` / `_CREATE_FAILED_PREFIX`，**写入值逐字不变**）
   **之前**；该改动之后已用「相关既有测试」重跑（45 passed）确认未受影响。

**未压测**：见 §6.4（未压测 + 预估依据，不编数字）。

### 6.2 本批新增守卫（能红）

```bash
C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe -m pytest \
  tests/tasks/test_trigger_funnel_closure_guard.py \
  tests/tasks/test_speculative_read_policy_guard.py \
  tests/tasks/test_patrol_speculative_chain_guard.py -q
# → 16 passed in 4.02s
```

（漏斗 6 条 + 只读预跑事实表 6 条 + 巡检链条 4 条；逐条性质见 §2.4 / §3.4 / §4.2）

### 6.3 变异证据（守卫**能红**）

变异脚本：`C:\Users\王海彬\AppData\Local\Temp\opencode\b3_mutation_check.py`
（逐条把产品行为改坏 → 跑对应守卫 → 还原；**只改本 worktree 的文件**）。

| # | 变异 | 期望 | 实测 |
|---|---|---|---|
| M1 | `prefilter_rejected` 改回 `LIKE '%预筛%'`（恢复双计数 bug） | F1 红 | **RED** `1 failed` |
| M2 | `llm_accepted = accepted_rows`（回到"两个桶同数"） | F2/F3 红 | **RED** `1 failed, 2 passed` |
| M3 | `usable = True`（只读诊断恒说可用） | R2 红 | **RED** `1 failed, 1 passed` |
| M4 | 投机 READ 闸返回 `None`（闸门被拆掉） | R5 红 | **RED** `1 failed, 4 passed` |
| M5 | `running = True`（巡检快照恒说在跑） | C3 红 | **RED** `1 failed, 2 passed` |
| M6 | `skipped_other` 丢掉 `llm_result` 非空前提（把预筛拒的行也算进去） | F6 红 | **RED** `1 failed, 3 passed` |

脚本末尾输出：`结果: 全部能红`（6/6）。变异后产品文件已全部还原（`git diff -- backend/app` 为空，
只余 CRLF/LF 的规范化提示，内容逐字一致）。

### 6.4 性能：未压测 + 预估依据

**未压测**（本批没有压测数据，如实写明）。预估依据：

- 本批**没有新增 IO 路径**：漏斗计数从 3 条 SQL 变成 8 条，全部打在 `trigger_inbox` 单表上
  （`COUNT(*) WHERE status=?` / `LIKE` 前缀匹配），无 JOIN、无索引变更、无 schema 变更。
- 该表是**收件箱**，一行 = 一个 webhook 事件，生命周期内只被巡检轮写 1~2 次 ⇒ 行数随时间线性增长。
- ⚠️ **本地库的实测值：表尚未创建**（`super_agent.trigger` 在这台机器上从未打开过，
  `SELECT COUNT(*) FROM trigger_inbox` 报 `no such table: trigger_inbox`）⇒
  **本机没有真实行数样本**，上条的量级判断来自"一行 = 一个事件"的模型，**不是实测**。
- 按 SQLite 单表 COUNT 的量级估算：10² 行 ⇒ 单次 `funnel_counts()` 在**亚毫秒**级；
  10⁴ 行 ⇒ **毫秒级**，相对一次面板刷新可忽略。
  ⚠️ 这是**量级推断**，不是实测延迟 —— 真要数字得先造数据再压（§6.4 的"未压测"就是指这个）。
- **真正的容量风险不在这里**，而在 `speculative.tasks`（固定 20 条）与 `watchdog.events`（固定 20 条），
  这两处本批**未改**。

### 6.5 事实表探针（工具级实测）

探针脚本：`C:\Users\王海彬\AppData\Local\Temp\opencode\b3_probe_read_policy.py`
（只读：只调 MCP 的 `tools/list` 协议枚举，**不调任何业务工具**、不写业务数据）。

```bash
cd C:\codePlace\VRstaff\.wtb3\backend
$env:PYTHONPATH='C:\codePlace\VRstaff\.wtb3\backend'
C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe C:\Users\王海彬\AppData\Local\Temp\opencode\b3_probe_read_policy.py
```

输出（本地库实测）：

```json
== 事实表(it_support) ==
{
  "employee_id": "it_support",
  "read_servers": 0,
  "write_servers": 1,
  "external_servers": 0,
  "destructive_servers": 1,
  "servers": [
    { "id": "shell_server",    "risk": "DESTRUCTIVE" },
    { "id": "workspace_server", "risk": "WRITE" }
  ],
  "allowed_tools": [],
  "usable": false,
  "blocked_reason": "员工 it_support 名下没有 READ 档 MCP server(现有: shell_server(DESTRUCTIVE)、workspace_server(WRITE)) ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果",
  "degraded": false
}

== 工具级实测(tools/list, 不调业务工具) ==
  workspace_server (risk=WRITE) 工具 3 个: ['read', 'write', 'edit']
    投机 READ 闸: DENY — 投机任务为只读预跑, 禁止执行非 READ 动作; 正式执行请人工建任务
  shell_server (risk=DESTRUCTIVE) 工具 1 个: ['bash']
    投机 READ 闸: DENY — 投机任务为只读预跑, 禁止执行非 READ 动作; 正式执行请人工建任务

结论: 投机只读预跑在 it_support 上**必然全 DENY**
```

同一份事实表也可直接用模块自检命令拿到（不需要探针脚本）：

```bash
C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe -m app.agents.speculative
```

```
OK: speculative 纯函数判据 全部通过

投机只读预跑可用性(事实表):
  intent=claim        employee=it_support   READ=0 WRITE=1 EXTERNAL=0 DESTRUCTIVE=1 usable=False
  intent=troubleshoot employee=it_support   READ=0 WRITE=1 EXTERNAL=0 DESTRUCTIVE=1 usable=False
  [DENY] 员工 it_support 名下没有 READ 档 MCP server(现有: shell_server(DESTRUCTIVE)、workspace_server(WRITE)) ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果
```

---

## 7. 影响面

| 面 | 影响 | 说明 |
|---|---|---|
| **对外 API** | `GET /api/observability/autonomy` **只增**：`trigger.funnel` 加 2 个桶、`speculative` 加 `read_policy` 段 | 路径/状态码/包络/权限不变；恒 200 不变 |
| **既有字段取值** | `llm_accepted` 只增不减；`task_created` 基本不变；`prefilter_rejected` 变小 | 前端若画"预筛通过率"，改后才是真的。**逐个消费点的影响见 §5.3** |
| **前端** | `frontend/src/api/autonomy.ts` 的 `TriggerFunnel` 建议加 2 个键；`AutonomyPanel.tsx` 可选加磁贴；**测试夹具必须人工改**（不连后端 ⇒ 不会自动变红） | **前端模块，本批未动**；契约同步已发（§5.3 末），前端那轮被额度上限打断 ⇒ **落地状态未验证** |
| **数据库** | **无 schema 变更**、无迁移脚本、无新表 | `trigger_inbox` 结构一字未动 |
| **依赖** | **无新依赖** | 只用标准库（`sqlite3` / `json`）+ 既有 `app.actions.risk` |
| **开关** | 四个 `super_agent.*` 默认仍 `False`，**一个都没打开**；`TASK_SCHEDULER_ENABLED` 默认值未改 | 开关关闭时行为与现状**逐字一致**（本批改的全是**读侧**口径与诊断，不在写路径上） |
| **写路径** | `screen_pending_with_llm()` 只改了**两处字符串常量引用**（`_LLM_REJECTED_PREFIX` / `_CREATE_FAILED_PREFIX`，值不变） | 写入的 `llm_result` 内容逐字不变 ⇒ 存量行的判定不受影响 |
| **投机闸** | `speculative_read_only_guard()` **一字未改** | 只加了诊断函数读它的结论 |
| **其他模块** | 未动 dev / release 分支与别人的 worktree（`.wtb0` / `.wtb2` / `.wtfe2` / `.wtfe3` / `.wtfe4`） | 本批只在 `.wtb3` |

---

## 8. 回滚方式

| 场景 | 命令 | 结果 |
|---|---|---|
| **整体回滚**（本批未合并，删分支即可） | `git -C C:\codePlace\VRstaff branch -D be/b3-funnel-2026-11-19` + `git -C C:\codePlace\VRstaff worktree remove --force C:\codePlace\VRstaff\.wtb3` | 主仓零影响（release/dev 未被碰过） |
| **只回滚漏斗口径** | `git -C C:\codePlace\VRstaff\.wtb3 checkout fc46ed1 -- backend/app/tasks/trigger_inbox.py` | 漏斗回到旧口径（**前端要同时把两个新桶当未知**，否则会显示 `undefined`） |
| **只回滚只读诊断** | `git -C C:\codePlace\VRstaff\.wtb3 checkout fc46ed1 -- backend/app/agents/speculative.py backend/app/api/autonomy.py` | `speculative.read_policy` 消失（前端按"字段缺失 ⇒ 未知"处理） |
| **只回滚巡检检查命令** | `git -C C:\codePlace\VRstaff\.wtb3 checkout fc46ed1 -- backend/app/tasks/patrol.py` | `python -m app.tasks.patrol` 消失，其余不变 |
| **配置回滚** | 四个开关在管理页关掉即回滚（逃生舱纪律：关闭 ⇒ 行为与未上线逐字一致）；`TASK_SCHEDULER_ENABLED` 改回 `false` 并重启 | 不涉及本批代码 |

⚠️ 本批**没有**改任何默认开关值 ⇒ **不存在"忘了关开关"这种回滚风险**。

---

## 9. 已知风险 / 未验证

| # | 风险 / 待验 | 严重级别 | 说明 / 需要什么才能验 |
|---|---|---|---|
| 1 | **`llm_accepted` 取值口径变了**（只增不减） | 中 | 字段名与类型不变，但**值变大了**。若前端/其它消费方把 `llm_accepted` 当"建成任务数"用，会偏大 ⇒ 需前端改用 `task_created` 表达"建成任务"。已同步（§5.3）。**这与 AI 规约 §1.3 的措辞（"`status=ACCEPTED` 的行数"）有一处偏离**，按本批"二筛采纳"的字面口径修正 —— 请技术总监裁定是否接受 |
| 2 | **`prefilter_rejected` 值变小** | 低 | 改后才是真的（旧值把二筛拒的行也算进来）。历史面板数据不可直接与新值比 |
| 3 | **存量脏行会让恒等式③不等** | 低 | 前提是 `ACCEPTED` 行必带 `task_id`（同一 UPDATE 写入）。若库里已有手工造的 `ACCEPTED` 空 `task_id` 行，③ 不成立 ⇒ 守卫会红（这正是守卫的用途）。⚠️ **本机没法验**：本地库的 `trigger_inbox` 表**尚未创建**（触发开关从未打开过）⇒ 没有存量行样本；该性质由守卫 F3/F4 在测试库上覆盖 |
| 4 | **`skipped_other` 当前恒为 0** | 低 | dedup 冲突在 Trigger 路径上几乎不可达（`event_id` 为空 ⇒ 无 dedup 键；非空 ⇒ 收件箱 UNIQUE 先挡住）。桶留着是为了让 ② 恒等式**将来**也成立。⚠️ 守卫 F6 **人为构造**了这条路径（先造同 dedup_key 任务 + 不同载荷）来验证归桶正确 |
| 5 | ⭐ **`prefilter_rejected` 的判定依赖一条"实现约定"** | 中 | 判据是「`SKIPPED` 且 `llm_result` 为空」⇒ 依赖"预筛放行后的每一次跳过都写非空 `llm_result`"。三条前提与证据见 **§2.1.1**；其中最容易漏的 dedup 冲突路径已由守卫 F6 钉死。**但这是约定不是数据库约束** ⇒ 将来新增跳过路径若忘写 `llm_result`，`prefilter_rejected` 会多算。处置：新增 `set_screened(..., STATUS_SKIPPED, ...)` 时 `llm_result` 必须非空（代码评审把住这条） |
| 6 | **投机只读预跑仍必然全 DENY** | **高（本批不修）** | 这是**产品裁定**：拆 server（建议 A）还是接受"投机只读预跑没有产出"。本批只报告事实 + 给建议，**未改任何绑定**。⇒ 演示时"投机在跑但没产出"仍会出现，除非走建议 A |
| 7 | **端到端"投机任务跑到 DONE"未验证** | 中 | 需要真 LLM key + `TASK_SCHEDULER_ENABLED=true` 起真后端 + 一条真对话。本批只验到「任务被巡检取走」（用执行器替身）+「工具必然全 DENY」（静态判定 + tools/list 实测）。**没有**跑过真实 LLM 执行 |
| 8 | **`python -m app.tasks.patrol` 读的是 `settings.SQLITE_PATH`** | 低 | 与后端进程同一个库；若运维在别的目录/容器里跑，要保证 `.env` 的数据根一致（`VRSTAFF_DATA_DIR`） |
| 9 | **未压测** | 低 | 见 §6.4（未压测 + 预估依据）。真要压，量的是 `funnel_counts()` 在 10⁴ 行 `trigger_inbox` 下的耗时；本机该表尚未建，**没有真实行数样本** |
| 10 | **前端契约同步已落地**（但未做真实联调） | 低 | 前端已按新口径实现（分支 `feature/fe-ux-v4-b3-2026-11-20` @ `7c4b9cc`）：新桶定为**可选键**（B3 未合并时缺失=未知，显示「—」不是 0）、`llm_accepted → task_created` 画真漏斗、补「预筛通过率」（前端派生并标注来源）、新增「只读预跑可用性」块、夹具改成 `llm_accepted:3 / task_created:2 / task_create_failed:1`，并加了前后端漏斗桶**同源守卫**（`frontend/tests/autonomyContractParity.test.ts`）。⚠️ **前端没起真后端**，预览是 fetch 打桩 ⇒ 合并后需按 §5 用真接口再核一次口径 |
| 11 | **段 1（后端全量 pytest）未拿到结果** | 中 | 上一轮后台任务被额度上限打断 ⇒ **未验证**；命令见 §6.1，**待技术总监统一跑**。其余三段（evaluation / learn_l1+l2 / learn_l3+l4+l5）上一轮实跑通过 |

---

## 10. 交付清单

| 文件 | 说明 |
|---|---|
| `backend/app/tasks/trigger_inbox.py` | 漏斗口径修正（新增 2 桶 + 修正 3 桶取值 + 3 条恒等式 + 自检扩充） |
| `backend/app/agents/speculative.py` | 只读预跑可用性诊断（`read_policy` / `speculative_read_policy` / `speculative_employee_ids`）+ 事实表自检输出 |
| `backend/app/api/autonomy.py` | `speculative.read_policy` 字段（只增）+ 降级占位 |
| `backend/app/tasks/patrol.py` | `python -m app.tasks.patrol` 运维前置检查命令（只读） |
| `backend/tests/tasks/test_trigger_funnel_closure_guard.py` | 漏斗守卫 **6** 条（含 F6：dedup 冲突归桶） |
| `backend/tests/tasks/test_speculative_read_policy_guard.py` | 只读预跑事实表守卫 6 条 |
| `backend/tests/tasks/test_patrol_speculative_chain_guard.py` | 巡检链条守卫 4 条 |
| `deliverables/be-vrstaff-b3-funnel-2026-11-19.md` | 本文件 |

---

## 11. 后续状态与待裁定（2026-11-20 00:40 补）

| 事项 | 状态 | 谁来定 |
|---|---|---|
| **前端契约同步** | ✅ 已落地：`feature/fe-ux-v4-b3-2026-11-20` @ `7c4b9cc`（后端零改动，已核 `git show --stat 7c4b9cc -- backend` 为空）。后端这边复核了它的**同源守卫**：在**本分支**的 `trigger_inbox.py` 上按它的解析口径（花括号配对 + 正则）抽到的正是 10 个桶（`received / prefilter_passed / prefilter_rejected / llm_accepted / llm_pending / llm_rejected / task_created / task_create_failed / skipped_other / skipped`），与前端声明**完全一致** ⇒ 合并后仍绿，且**后端将来加桶而前端没跟上会红** | 已定 |
| **AI 规约 §1.3 已过时** | ✅ **AI 应用工程师已更新到 v3.1**（只动他们那一份 `dev-team/ai-vrstaff-superagent-v3-2026-11-19.md`，加了「口径修订记录」）。后端这边复核过：① §1.3 字段表 11 行与本报告 §2.2 **逐条一致**；② 他们标的 file:line（`prefilter_rejected`=`:238-241`、`llm_accepted`=`:272`、`task_created`=`:255-259`、`task_create_failed`=`:260-262`、`skipped_other`=`:247-251`）与本分支实现**对得上**；③ §3.2 的非平凡示例 `10/4/6/1/2/0/3/2/1/6` 我逐条验过恒等式：① `10=4+6` ② `6=1+3+2+0` ③ `3=2+1` `skipped=4+2+0` —— 自洽，且与前端夹具（`3/2/1`）一致 ⇒ **过期契约已消除** | 已定 |
| **合并顺序** | 建议：**UX-v4 主批 → B3 后端 → FE 契约支**。⚠️ 注意 FE 契约支是从 WIP 存档 `8d39c9e` 起的，其 worktree 里的 `backend/` **还没有 B3** ⇒ 那条同源守卫现在读到的是旧后端文件（绿，但**没真正校验到新桶**）⇒ 合并 B3 后要让 FE 支 rebase/merge 一次，把 frontend worktree 的 `backend/` 带上来，否则该守卫等于空转 | 技术总监 |
| **`frontend/preview/` 是否留在仓里** | 前端自己的模块，后端不越界。若不打算长期维护，删整个目录即可（不进应用构建，不影响生产路径） | 前端工程师 / 技术总监 |
| **§2.1.1 那条实现约定要不要写进 AI 规约** | **不写**（已定）。它是**后端维护约束**（新增 `set_screened(status=SKIPPED)` 时 `llm_result` 必须非空），不是消费方契约 ⇒ 放进展示规约是噪音。它该待的地方已经待着：代码 docstring（`funnel_counts()`）+ **守卫 F6**（可执行断言）+ 本报告 §2.1.1。消费方需要的部分（"为什么口径变过"）已经写进 AI 规约的 v3.1 口径变更史 | 已定（后端口径归属权） |
| **段 1 后端全量 pytest** | **未验证**（命令见 §6.1） | 待技术总监统一跑 |
