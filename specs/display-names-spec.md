# 规格 · 界面不得把系统内部的标识 / 原始枚举当人话显示（批次 8-N）

> 日期：2026-10-30
> 前置批次：8-M 的「本批明确不做」第 1、2 条（审批中心发起人显示 user id / G-19 图谱「全量」口径）
> 配套报告：`deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-30-8n.md`

---

## 0. 一句话

> 账本里存的是**标识**（`user_xxx` / `task_xxx` / `EXECUTED` / `manual`），
> 界面上显示的必须是**人话**（用户名 / 任务标题 / 「已执行」/ 「人工创建」）。
> 同表里「状态」列已经翻成中文、「发起人」列还是裸 id —— 那叫**同表两个口径**。

---

## 1. 事实基线（源码复核，非推理）

| 编号 | 事实 | 证据 |
|---|---|---|
| [A] | `task_approvals.requested_by` 存量有**两套口径** | `app/tasks/approval.py:61-63` 自承「username / user_id 两套都存过」（新数据写 user_id，旧数据是 username）；同审批链路已有 `decider_aliases` 机制专门处理这件事 |
| [B] | `users` 表只有 `username`，**没有** `display_name` | `app/auth/user_repo.py::_USERS_SCHEMA` ⇒ 「人名」只能是 username |
| [C] | 审批单的 `task_title` 只能由**后端 JOIN** 得到 | 前端拿不到：审批单列表与任务列表是**两个独立请求**，任务可能不在已加载那一页（`WorkforceView` 的旧写法 `t?.title ?? v` 就是这么漏出裸 id 的） |
| [D] | 办公室的最近动作查询**已经** JOIN 了 tasks 取 `task_title` | `app/tasks/repo.py::list_actions_by_employee` ⇒ 审批列表照既有先例办理即可 |
| [E] | `task_events.actor` 是**自由文本**，形态至少四种 | `repo.py:82` 写入；实测来源：`user:<id>`（api/tasks.py）、`employee:<eid>`（agents/employees.py）、`system`（actions/bus.py）、`queue`（tasks/queue.py）、`unknown`（repo 默认值） |
| [F] | 动作状态枚举是**后端常量**，前端只有**颜色表**没有**文字表** | `app/actions/bus.py:55-65` 定义 7 个状态；`theme/semantic.ts::ACTION_TONES` 只有颜色 |
| [G] | 任务来源的取值全集来自**两个独立来源** | `api/tasks.py` 的 `CreateTaskRequest.source` 描述（manual / event / schedule）+ `scripts/dev/seed_demo_tasks.py` 的 `DEMO_SOURCE`（demo） |
| [H] | G-19 坐实：`node_count` 是**截断后**的数 | `app/kg/queries.py:357` `limit=300` + `WITH n LIMIT $limit`；`:470` `node_count = len(nodes)` ⇒ title 写「全量 N」在节点 > 300 时是假的 |

---

## 2. 缺陷定义

| 编号 | 缺陷 | 位置 |
|---|---|---|
| **G-21** | 审批中心「发起人」= 裸 `requested_by`（user_id / username 两种形态） | `WorkforceView.tsx` |
| **G-22** | 审批中心「任务」= 裸 `task_id`（任务不在已加载那一页时） | `WorkforceView.tsx` |
| **G-23** | 动作账本「审批人」= 裸 `approved_by` | `WorkforceView.tsx` |
| **G-24** | 动作账本 / 员工工作台「结果」= 原始英文枚举（同表「风险」列已是中文 ⇒ 同表两个口径） | `WorkforceView.tsx`、`EmployeeWorkspace.tsx` |
| **G-25** | 状态流转 Timeline 的 `actor` = 裸 id（`user:` / `employee:` / `system` 三种形态） | `EmployeeWorkspace.tsx` |
| **G-26** | 任务台「来源」= 原始 `manual｜event｜schedule｜demo` | `WorkforceView.tsx` |
| **G-27** | 用户名解析只认一套口径 ⇒ 存量 username 那一半**永远**显示成裸 id | `app/auth/user_repo.py`（本批新增） |
| **G-28** | **G-19 正式修**：图谱「全量」= 截断后的加载数 | `app/kg/queries.py` + `GraphView.tsx` |

---

## 3. 修法

### 3.1 后端：id → 人名的解析放服务端

- **新增** `app/auth/user_repo.py::resolve_user_display_names(refs)` —— 批量解析，
  **user_id / username 两套口径都试**（事实 [A]），**认不出来就不进映射**。
- **新增** `app/tasks/display.py::resolve_actor_names(refs)` —— actor 的形态分流：
  - `user:<id|username>` → 去用户表解析；
  - `employee:<employee_id>` → 去员工名册解析；
  - `system` / `queue` / `unknown` → **直译**（它们是非人类行为体，
    去用户表里找是危险的：一个恰好叫 `system` 的**人**会被显示成「系统」）。
- ⭐ **「解析不出来」与「解析出来是空」必须可区分**：认不出来的引用**不进映射**，
  界面回落到原始值 —— **显示裸 id 是「难看但为真」，显示编出来的名字是「好读但撒谎」**。

### 3.2 后端：列表响应带 `*_name`（原始 id 保留）

| 端点 | 新增字段 | 原始字段 |
|---|---|---|
| `GET /api/approvals` | `task_title` / `requested_by_name` / `decided_by_name` | `task_id` / `requested_by` / `decided_by` |
| `GET /api/tasks/{id}/actions` | `approved_by_name` | `approved_by` |
| `GET /api/tasks/{id}/events` | `actor_name` | `actor` |

⭐ 名字是**给人看的**，id 是**给机器用的** —— 两者都在：界面把 id 放进 tooltip，
响应里两个字段都在（审计与排障仍要能定位到具体那个账号）。

### 3.3 后端：审批列表 JOIN tasks 取 `task_title`

`app/tasks/repo.py::list_approvals` 改用 **LEFT JOIN**（事实 [D] 的既有先例）：

- ⚠ **LEFT 而不是 INNER**：任务行意外缺失时退化成「标题为空」，
  而**不是整条审批单消失** —— 少一条待办比显示半条更危险。
- ⚠ **WHERE 必须在 JOIN 之后**（SQL 语序 `FROM … JOIN … WHERE …`）；
  写反的报错长这样：`near "LEFT": syntax error` —— 看着像「SQLite 不支持 LEFT JOIN」。

### 3.4 后端：图谱补真实总数与截断标记（G-19）

`stats` 从两个数变成四个数：

| 字段 | 含义 |
|---|---|
| `node_count` | **实际加载**出来的节点数（含经边补录的 dst） |
| `edge_count` | 实际加载出来的边数 |
| `total_node_count` | 可见节点的**真实总数**（与 `node_count` **同一个可见性谓词**） |
| `truncated` | `total_node_count > node_count`；算不出来时是 `null` |

⭐ **总数算不出来时是 `null` 而不是 `0`** —— `0` 会被界面读成「图谱是空的」，
那正是「降级把故障伪装成正常」。`0` 与 `null` 的区别见 §5.3。

### 3.5 前端：文案表与「照实显示」

- **新增** `stores/workforce.ts::ACTION_LABELS`（7 个动作状态）与 `SOURCE_LABELS`（4 个来源）
  —— 与 `STATUS_LABELS` / `RISK_LABELS` / `WORK_STATE_LABELS` **同居**；
  **颜色表仍在** `theme/semantic.ts`（语义色唯一出处），store 只管文案。
- 5 处列改人话 + 原始 id 放进 tooltip。
- `GraphView` 的 tooltip 改成 `buildGraphStatsTitle(stats)`（**纯函数**，单独成模块，
  这样单测不必把 G6 画布拖进 jsdom）。

---

## 4. 守卫（三层）

| 层 | 文件 | 条数 | 覆盖 |
|---|---|---|---|
| 后端 | `backend/tests/tasks/test_display_names.py` | **24** | 两套口径解析 / 认不出来不进映射 / actor 三形态 / 审批 JOIN + LEFT JOIN 退化 / API 三处 `*_name` / G-19 四种 stats 形态 / 跨源词表对齐 |
| 前端 | `frontend/tests/displayNames.test.tsx` | **14** | 审批发起人与任务列 / 任务台来源列 / 动作账本结果与审批人 / 员工工作台时间线 + **跨任务流水** / 编排页「结局」与事件流水 / 图谱 tooltip 三种形态 |
| 浏览器级 | `frontend/e2e/displayNames.spec.ts` | **3** | 真实链路造出的待审批单 ⇒ 界面上的名字 = 后端下发的名字；裸 id 不在界面上；图谱 tooltip 的数 = API 的 `total_node_count` |

⭐ **跨源词表对齐**（后端 pytest）读的是**两个独立来源**：
后端 `app/actions/bus.py` 的状态常量 + `app/api/tasks.py` 的来源描述 + `seed_demo_tasks.py` 的
`DEMO_SOURCE` ⇒ 前端两张表**必须覆盖**它们 ⇒ 后端加了新取值而前端没加，那条守卫会红。

---

## 5. 变异自证

`--only='[8-N]'`：**21 条逐条实跑，每条都点名的具体用例**（不是「某个文件里有失败」）。

| 变异 | 打红的性质 |
|---|---|
| 用户名解析只认 user_id 一套口径 | G-27 |
| 解析不出来的引用也给占位名 | 「编名字」 |
| `user:` 前缀不剥 | actor 解析不出来 |
| 保留标识不直译 | `system` 原样漏到界面 |
| `employee:` actor 不解析 | 时间线摆 `employee:hr` |
| 审批列表不 JOIN tasks | G-22 |
| 审批列表改用 INNER JOIN | 整条待办消失 |
| API 层不补显示名 | G-21 / G-23 / G-25 |
| 图谱总数用加载数冒充 | G-28 |
| 图谱总数算不出来时写 0 | 把故障伪装成空图 |
| 前端动作状态文案表少一个键 | 该状态以英文原样漏到界面 |
| 前端任务来源文案表少一个键 | `demo` 以英文原样漏到界面 |
| 前端动作结果列不再翻中文 | G-24 |
| 前端审批发起人不再用人名 | G-21 |
| 前端审批任务列不再用后端 JOIN 的标题 | G-22 |
| 前端任务台来源列不再翻中文 | G-26 |
| 前端员工工作台时间线不再用人名 | G-25 |
| 前端图谱 tooltip 用加载数冒充全量 | G-28 |
| 前端**跨任务流水**的结果列不再翻中文 | G-24（员工工作台**两个**动作表，只修一个 = 修了一处、另一处照旧） |
| 前端**编排页**的「结局」列不再翻中文 | G-24（编排页审计流水是**第三张**动作表） |
| 前端**编排页**事件流水不再用人名 | G-25（同一批 actor，**两个**渲染点） |

---

## 6. ⭐ 本批的四条纪律（值得单独记住）

### 6.1 ⭐「解析不出来」必须与「解析出来是空」可区分

`resolve_user_display_names` 对认不出来的引用**不进映射**（不是占位符、不是空串）。
界面据此回落到原始值。理由：**显示裸 id 是「难看但为真」；显示编出来的名字是「好读但撒谎」**。

### 6.2 ⭐ 后端加了一个新取值，前端没加 ⇒ 跨源守卫会红

`SOURCE_LABELS` 最初只写了 `manual / event / schedule` ——
但 `scripts/dev/seed_demo_tasks.py` 的 `DEMO_SOURCE = "demo"` **也是真取值**
（演示任务会进任务台）⇒ 漏了它，界面上会摆一个裸 `demo`。
⇒ 词表对齐守卫必须读**后端两个独立来源**，不能读人手抄的清单。

### 6.3 ⭐ 图谱的「总数」算不出来时是 `null`，不是 `0`

`0` 会被界面读成「图谱是空的」⇒ 那正是「降级把故障伪装成正常」。
⇒ `total_node_count` 与 `truncated` 都用 `null` 表示「不知道」，
前端据此写「节点总数未知」而不是编一个数。

### 6.4 ⭐⭐⭐ 产品行为被**有意改掉**时，守卫要**跟着契约改**，别把产品改回去

- 浏览器级回归第 3 片有 1 条失败：`frontend/e2e/taskflow.spec.ts` 早就断言
  「动作账本里出现 `EXECUTED`」—— 它守的是 **G-24 修走前的写法**。
- ⇒ ⭐ 处置：**改守卫**，且改法要**引用新的真相源**而不是换成新的硬编码 ——
  改成 `ledger.getByText(ACTION_LABELS.EXECUTED)`（从 `src/stores/workforce.ts` 直接 import），
  并**顺带**钉住「原始枚举不得出现」⇒ 旧守卫的**意图**（"动作被重放了"）保住了，覆盖还**变强**。
- ⇒ ⭐ **反面做法**：为了让用例变绿，把界面改回显示 `EXECUTED`
  ⇒ 等于**把一个刚修掉的缺陷放回去**，而且没有证据支持这个改动。
- ⇒ 与 §6.1 的区别：§6.1 讲「解析不出来不许编名字」；
  这条讲的是「**旧契约被有意换掉时，守卫不能拿旧契约当圣旨**」。

---

## 7. 本批明确**不做**（留给后续批次）

1. **前端 `user.roles` 快照滞后**：改用户角色后，前端仍显示旧角色
   （`stores/auth.ts` 把 `user.roles` 存 localStorage，`views.ts::canSee` 按角色名门控）；
   且自定义角色在快照里是 `role_<hex12>` 这个 **id** 而不是角色名。
2. **名册卡「任务」统计行从未被渲染过**（所有 fixture stats 全 0）—— 证据不足，未动。
3. **`users` 表没有 `display_name`** ⇒ 「人名」只能是 username。
   若将来要显示中文姓名，需要**加列 + 迁移 + 维护入口**，那是另一个批次的事。
4. **系统角色 `role_permissions` 表里的历史行**（8-M 之前种下的 13/5/1）仍在库里，
   但已**不参与鉴权** ⇒ 属可清理的历史遗留（清理 = 删数据，另议）。
