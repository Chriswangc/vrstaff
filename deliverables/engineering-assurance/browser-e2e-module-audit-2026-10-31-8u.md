# 浏览器级模块审计报告 · 批次 8-U

> 主题：**界面上的数字必须是真的** —— 「这一页有几条」永远不是总数。
> 日期：2026-10-31
> 上一批：[8-T](browser-e2e-module-audit-2026-10-31-8t.md)（「取不到」必须显示成「取不到」）

---

## 0. 一句话

8-S 盯「面板上写死的声明本身是不是真的」，8-T 盯「界面说的话对应的是哪一种现实（取得到 vs 取不到）」，
**8-U 盯的是再往下一层：界面上的那个数，指向的是哪一份数据** ——
实测 **5 条真缺陷**（全部**无守卫**），根因是同一个形状：
**列表接口返回的是一页，`.length` 是这一页的条数，而界面把它当总数**。

- ⚠️ **本批的问卷为 60 秒超时自动选中推荐项 ⇒ 非用户确认，用户随时可改。**
- ⚠️ **改动只在工作区，未提交、未推送。**

---

## 1. 活缺陷（5 条 · 数字真相源族 P1+P2 · 均由本人逐条复核，非采信子代理转述）

事实查实分三个 explore 探针（数字真相源族 / 会话生命周期族 / 抽屉族）。
数字真相源族扫出 **8 条候选**，按 P1（2）/ P2（3）/ P3（3）分档；
**本批范围由问卷 Q2 限定在 P1+P2 共 5 条**，P3 三条登记为下一批候选（见 §7）。

| # | 档 | 缺陷 | 真相 | 8-U 修法 |
|---|---|---|---|---|
| ① | P1 | 办公室抽屉标题写「任务 (20)」 | 那 20 是 `recent_tasks` 这一**页**的长度（真实 137 条） | 后端下发 `task_total`（`repo.count_tasks`，不受 limit=20 影响）；界面说「共 N 条 · 显示最近 M 条」 |
| ② | P1 | 「N 名员工正在执行任务」把**等审批**的人算成在忙 | 名册口径「有没有非终态任务」（含 `WAITING_APPROVAL`）vs 办公室口径「等审批单列」 | 名册与办公室**共用同一个纯函数 + 同一份聚合** |
| ③ | P2 | 图谱抽屉「关联节点 (50)」 | 那个 50 是 `LIMIT 50` 的**截顶** | 后端下发 `neighbors_total`（权限过滤后、不限 50） |
| ④ | P2 | `active_task_count` 被 `limit=50` 封顶 | 数据量一涨，数字**永久停在上限** | 改用**聚合计数**（不受 limit 影响） |
| ⑤ | P2 | 编排页写死「真实 22 节点快照 · 7 岗位 / 任务 9 态状态机」 | 拓扑或状态机一改，界面就在说一件**已经不成立**的事 | 三个数全部**实时算** |

### 1.1 ⭐⭐⭐ 口径分裂的样子：同一个人，两处都在说谎

缺陷 ② 不是"文案写得不够细"，是**两个端点对同一件事各写了一套判据**：

- 名册 `/api/employees` 的 `status` = `"busy" if stats["active"] else "idle"`，
  而 `active` = **非终态任务数**（`WAITING_APPROVAL` 满足）⇒ 等审批的人被算成「在忙」；
- 办公室 `/api/office` 的 `work_state` 把等审批**单列**成一态 ⇒ 写「等审批」。

⇒ 同一个人：办公室页写「等审批」，通知抽屉写「N 名员工正在执行任务」。

⇒ **修法不是「两边各改一句文案」，是让两边喂同一个判据**：
新增 `repo.employee_status_counts()`（一条 `GROUP BY employee_id, status` 聚合，只含非终态，**不受 limit 影响**）
+ 新增 `office.py::derive_work_state_from_counts()`（与 `derive_work_state` **共用** `_classify_status` / `_state_from_groups`）⇒ **规则只写一处**。

### 1.2 ⭐⭐ 顺带修掉（同族，8-U 复核时发现）

- **图谱抽屉的邻居可见性与主图谱不是同一个谓词**，且此前**没管 `read_deny_user`**
  ⇒ 抽屉能看到主图谱里已被拉黑的文档。
  改为走 `_visibility_clause("m")` —— 仓库**自己的守卫**写着「三处口径必须一致」，这次是把实现补到守卫说的那样。

### 1.3 已剔除的误报（如实记录）

- 「名册 `status` 的 busy 判定是第二份口径」—— **保留不动**：它是**已发布契约**，
  8-U 的做法是**加**一个精确口径的 `work_state`（**不是替换**）⇒ 既有守卫与外部调用方都不被打断。
  （守卫 `test_roster_keeps_legacy_status_field_for_backward_compat` 钉住这一点。）

---

## 2. 判据：三层守卫，互不顶替

### 2.1 后端 23 条（pytest）—— `backend/tests/test_number_truth_source.py`

| 组 | 条数 | 钉住的性质 |
|---|---|---|
| 名册 ↔ 办公室**跨端点对账** | 4 | 四个员工、四种负载（PENDING / EXECUTING / WAITING_APPROVAL / 无任务），两个**各自独立读库**的端点必须给出**同一个** `work_state` |
| 计数不被 limit 封顶 | 4 | 造 60 条 ⇒ `task_total == 60`（页长 20）、`active_task_count == 60`（页长 50）；概览与详情一致 |
| 聚合真值本身 | 1 | 只含**非终态**、不被 limit 封顶 |
| 两个推导入口**同源** | 2 | 10 组状态组合下 `derive_work_state_from_counts` 与 `derive_work_state` **逐字相同**；`waiting_approval_count` 按**条数**算 |
| 图谱 | 4 | `neighbors_total` 来自 count 查询（mock Neo4j）；邻居列表与计数**共用同一谓词**且含 `read_deny_user`；admin 路径**不过滤**（防止修过头） |

### 2.2 前端 16 条（vitest）—— `frontend/tests/numberTruth.test.tsx`

| 组 | 条数 | 钉住的性质 |
|---|---|---|
| 编排页数字**实时算** | 3 | **注入替身拓扑**（3 节点 / 1 岗位 / 3 个状态标签）⇒ 写死 22/7/9 必红；源码层**肯定式**（`DAG_NODES.length` 表达式，import 行不算） |
| 抽屉标题用 `task_total` | 4 | 共 25 / 显示 20 ⇒ 「共 25 条 · 显示最近 20 条」；总数 == 显示条数；**后端没下发总数不许编**；降级时只说「任务」 |
| FAB 口径 | 4 | 等审批/排队**不算**在执行；全员等审批 ⇒ 「暂无员工在执行任务」；全员 unknown ⇒ 必须说「不知道」；正对照（真空闲） |
| 图谱关联节点 | 4 | 「共 137 条 · 只显示前 50 条」；总数 == 显示数；**后端没下发总数不许编**；源码层肯定式（`\.neighbors_total`） |
| 通知抽屉口径 | 1 | 源码层肯定式（`work_state === 'running'`）+ 否定式（**剥掉行注释后**不许再出现 `status === 'busy'`） |

### 2.3 浏览器级 3 条（Playwright）—— `frontend/e2e/numberTruth.spec.ts`

| # | 断言 | 两个独立来源 |
|---|---|---|
| ① | 编排页标题的节点数/岗位数 == **画布上实际渲染的**节点数 / `data-node-type="employee"` 节点数 | 标题文本 vs **DOM 实测**（不是投影常量） |
| ② | 只有等审批任务的人 ⇒ 通知 FAB 的读屏文案**不许**出现「正在执行任务」 | 真实名册载荷（`status:'busy'` + `work_state:'awaiting_approval'`）→ store → FAB |
| ③ | **正对照**：真的在执行的人**要**被算进去（「1 名员工正在执行任务」） | 同上 |

### 2.4 ⭐⭐⭐ 三层为什么不能互相顶替（附变异实测）

- 只守**源码层**：把 `DAG_NODES.length` 换成 `22`，源码层的"用了 `DAG_NODES`"仍绿（`DAG_NODES` 还被 `dagEmployeeCount` 用着）
  ⇒ **只有效果层**（替身拓扑）能红。
- 只守**效果层**（不注入替身）：写死的 22 与实时算的 22 在真拓扑下**完全一样** ⇒ 守卫是**空判据**。
- 只守**后端**：前端把 `task_total` 换成 `recent_tasks.length`，后端全绿 ⇒ **只有前端层**能红。

⇒ 三层各守一段，缺一层就有一类失效**无人负责**。

---

## 3. 修法：规则只写一处（后端真相源 + 前端消费点）

### 3.1 后端

| 文件 | 改动 |
|---|---|
| `app/tasks/repo.py` | **新增** `employee_status_counts()` —— 一条 `GROUP BY employee_id, status` 聚合；只含非终态；**不受 limit 影响**；下发**原始状态条数**（**不自己分组**，避免第三份状态名单） |
| `app/tasks/office.py` | 抽出 `_classify_status()` / `_state_from_groups()`；`derive_work_state(tasks)` 改为共享核心的包装；**新增** `derive_work_state_from_counts(counts)` ⇒ 两个输入形状共用**同一套判据** |
| `app/api/tasks.py` | **新增** `_employee_work_states()`（名册与办公室共用判据；取不到 ⇒ `unknown` 不是 `idle`）；`_office_employee_payload()` 改用 `status_counts` 推导；`active_task_count` 改**聚合计数**；详情载荷**新增** `task_total`；名册**新增** `work_state`（保留旧 `status`） |
| `app/kg/queries.py` | `get_node_detail` 的邻居可见性改走 `_visibility_clause("m")`（与主图谱**同一谓词**，并补上此前缺失的 `read_deny_user`）；**新增** `neighbors_total`（同谓词过滤后的真实条数，不限 50） |

### 3.2 前端

| 文件 | 改动 |
|---|---|
| `src/api/office.ts` | 加 `task_total?` |
| `src/api/graph.ts` | 加 `neighbors_total?` |
| `src/api/tasks.ts` | 加 `work_state?: WorkState`（类型复用 `./office` 的 `WorkState`） |
| `src/components/graphNeighborTitle.ts` | **新增纯函数模块** `buildNeighborTotalText()` —— 与既有的 `graphStatsTitle.ts` **同款理由**（别把 G6 拖进单测） |
| `src/components/GraphView.tsx` | 用该纯函数算标题 |
| `src/components/OfficeEmployeeDrawer.tsx` | 标题改 `taskListTitle`（共 N 条 · 显示最近 M 条）；降级时只说「任务」 |
| `src/components/pages/OrchestrationPage.tsx` | 导入 `DAG_NODES`，**实时算** `dagNodeCount` / `dagEmployeeCount` / `taskStatusCount` |
| `src/components/MessageDock.tsx` | 改数 `work_state === 'running'`；新增 `unknownStateCount` 分支文案 |
| `src/components/NotificationDrawer.tsx` | 「员工动态」改列 running + 空态文案 |
| `src/shell/StationRailGroup.tsx` | 状态点改 `work_state === 'running'` |
| `src/components/pages/DagCanvas.tsx` | 节点组加 `data-node-type={n.type}`（与既有 `data-edge-from/to` **同款纪律** ⇒ 类型在 DOM 上可数） |
| `src/assets/office/furniture.tsx` | 注释改为说明 8-U 后端已改成聚合计数（**假断言修正**） |

---

## 4. 变异自证（注册表 `[8-U]` 12 条，逐条实跑变红，**且点名用例**）

- 注册表 **880 → 892** 条；`--check-anchors` ✅ **892 条锚点恰好命中 1 次**。
- `--only='[8-U]'` 实跑：**基线绿 → 12/12 变异后变红，且点名用例 12 条**。
- 实测：基线 43.3s / 变异 239.5s / 每条 19.96s / 整轮 **4.7 分钟**。
- ⚠️ 这是**子集**结论，不代表全量 892 条本轮都被验证。

| # | 变异 | 期望红因 |
|---|---|---|
| 1 | 编排页节点数写死 | 替身拓扑 3 ≠ 22 |
| 2 | 编排页态数写死 | 替身状态表 3 ≠ 9 |
| 3 | 抽屉标题拿页长当总数 | 「显示最近 20 条」不见了 |
| 4 | FAB 回到 `status === 'busy'` | 等审批的人被算成在执行 |
| 5 | 图谱邻居总数被忽略 | 截顶又被当成总数 |
| 6 | 后端 `active_task_count` 拿页长 | 60 ≠ 50 |
| 7 | 后端 `task_total` 拿页长 | 60 ≠ 20 |
| 8 | 名册自己写一份忙闲口径 | 名册 running ≠ 办公室 awaiting_approval |
| 9 | 名册判据不可信时落回 idle | unknown 变 idle |
| 10 | 后端图谱邻居总数取成页长 | 7 ≠ 2 |
| 11 | 后端图谱邻居可见性不走同一谓词 | 谓词里没有 `read_deny_user` |
| 12 | 聚合计数把终态也算进去 | DONE 进了 bucket |

### 4.1 ⭐⭐⭐ 本批在变异自证里**当场咬出的一个判据缺陷**

- 第 12 条最初写成把 `WHERE status NOT IN (...)` 改成 `WHERE 1=1  # 变异: ...`
  —— 但那行**在 SQL 字符串里**，`#` 不是 SQLite 的注释符 ⇒ SQL 语法错误 ⇒
  **红因是"运行失败"而不是"断言失败"** ⇒ 那是一条**无效变异**。
  ⇒ 改用 `--`（SQLite 认的注释符）⇒ SQL 仍合法，红因回到断言层。

### 4.2 ⭐⭐⭐ `edit` 写入时的转义陷阱（差点让整轮自证报废）

- 锚点 `r"^(\s+)WHERE status NOT IN \(\{placeholders\}\)$"` 写入后，
  `\)` 变成了**裸 `)`** ⇒ 正则**括号不配对** ⇒ `--check-anchors` 直接
  `re.error: unbalanced parenthesis`。
- ⭐ 定位手段：**AST 扫描**（把清单里每条 pattern 单独 `re.compile` 一次）
  ⇒ 直接点名是**哪一条**，而不是在 `finditer` 的 traceback 里猜。
- ⇒ 修法：锚点改成**不需要转义括号**的写法（`^(\s+)WHERE status NOT IN .*$`），
  避免"转义层数"这个变量。

### 4.3 ⭐⭐⭐ 取消一个后台脚本 ⇒ 必须做**残留体检**

- 定位坏锚点时误调了变异脚本的 `main()`（没传 `--check-anchors`）⇒ 它会**整轮开跑**
  （880+ 条、逐条改产品文件）⇒ 立刻 `task_stop`。
- ⇒ 按纪律做残留体检：全仓扫**变异特征串**（`变异:`）⇒ **0 处** ⇒ 工作区干净。
- ⇒ 顺带确认了脚本用的是 `finally` 还原：**被取消时确实可能留残留** ⇒ 体检不能省。

---

## 5. 收官数字

| 维度 | 8-T 收官 | **8-U 收官** | 变化 |
|---|---|---|---|
| 后端 pytest | 3327 passed / 0 failed / 5 skipped | **3350 passed / 0 failed / 5 skipped**（21:14） | +23（本批新守卫） |
| 前端 vitest | 79 文件 / 734 passed | **80 文件 / 750 passed**（151.5s） | +1 文件 / +16 |
| 两套 tsc | EXIT=0 | **EXIT=0** | — |
| ruff | ✅ | ✅ | — |
| 变异注册表 | 880 条 | **892 条**（+12 条 `[8-U]`） | `--check-anchors` ✅ 892 条锚点恰好命中 1 次 |
| 变异自证 | `[8-T]` 12/12 变红且点名用例 | **`[8-U]` 12/12 变红且点名用例**（基线 43.3s / 变异 239.5s / 每条 19.96s / 整轮 4.7 分钟） | — |
| 浏览器级 | 179 条 ⇒ 176 passed / 3 skipped | **182 条 ⇒ 179 passed / 3 skipped** | +3（本批新增） |
| CI 预算 | entries 880 | **entries 892**（`ci_timeout_budget.py check` ✅） | 平台上限仍 360 分钟（截断） |

### 5.1 ⭐ 首跑红过的一处（如实记录，**分诊后不是产品缺陷**）

- **片 5 首跑**：`countSemantics.spec.ts` → 「任务台页签写的是 "任务台 (0)", 后端 total 是 60」。
- 分诊：**负载抖动**（不是产品回归，也不是断言错）。
  - 单独复跑该 spec：**4 passed**（1.1m）⇒ 不是稳定复现的回归；
  - 根因：那条断言是**读一次** `innerText()` 再比对，而页签的计数是
    **异步**到位的（`store.tasksTotal` 要等 `/api/tasks` 返回才变）
    ⇒ 页签先以「任务台 (0)」渲染出来，断言读到的就是那个 0
    ⇒ 机器负载重时（本次有用户自己的常驻服务在吃 CPU）这个窗口就变宽。
- ⇒ **处置：修守卫，不动产品**：
  - 改成 `await expect(tab).toContainText(\`(${body.total})\`, { timeout: 30_000 })`
    —— 用**会重试**的断言等到真值出现；
  - ⭐⭐ **顺序不能反**：否定断言（「不许出现 (50)」）必须放在**后面**，
    否则它会在文本还是「(0)」时就"通过"（**空跑**）。
- ⇒ 复跑片 5：**31 passed** ✅。
- ⭐⭐ **兄弟模式如实登记**：全仓 e2e 里还有 **42 处**「读一次 `innerText()` 再断言」的写法
  （`conversations` 分组计数 / `dashboard` KPI / `actionBusAudit` 面板 / `documents` 行数 …），
  它们**今天没有红**，但**同样的竞态**存在
  ⇒ 本批**只修实测红的那一条**（不扩散改动面），其余登记为下一批候选。

---

## 6. 浏览器级的分片与端口

### 6.1 为什么必须分片（沿用 8-S / 8-R / 8-T 的实测教训）

本机 15.41GB / 16 逻辑核，空闲长期 **0.36~1.5GB**（MiniMax Code ~4GB + WebStorm 522MB 占着）
⇒ **片太大 ⇒ worker 内存累积 ⇒ Windows 以 `0xC0000409` fail-fast**。
8-S 已证明**按 ≤36 条/片**一次切对即可零抖动 ⇒ 本批沿用（最大片 34 条）。
⚠️ 用户自己的开发实例 **18000 全程未动**。

### 6.2 本批的分片表（182 条 / 6 片 · 端口 19190~19195 / 13290~13295）

| 片 | 端口（后端/前端） | spec | 条数 | 结果 |
|---|---|---|---|---|
| 1 | 19190 / 13290 | `shell` 27 + `views` 3 + `taskflow` 1 + `sidebarCount` 3 | **34** | ✅ 34 passed（3.3m） |
| 2 | 19191 / 13291 | `office` 12 + `workforce` 5 + `workspace` 5 + `approvals` 5 + `observability` 7 | **34** | ✅ 34 passed（3.0m） |
| 3 | 19192 / 13292 | `documents` 9 + `docs` 4 + `graph` 6 + `identity` 7 + `displayNames` 3 + `hitl` 3 | **32** | ✅ 32 passed（4.4m） |
| 4 | 19193 / 13293 | `admin` 9 + `extensions` 8 + `permissions` 4 + `permissionVisibility` 5 + `rolePermissions` 3 + `actionBusAudit` 4 | **33** | ✅ 33 passed（4.1m） |
| 5 | 19194 / 13294 | `chat` 4 + `chatDegraded` 1 + `conversations` 7 + `conversationSearch` 3 + `countSemantics` 4 + `entryOutcome` 6 + `dashboard` 5 + `dagCanvas` 4 | **34** | ⚠️ 首跑 30 passed + **1 failed**（负载抖动，见 §5.1）⇒ 修守卫后复跑 **31 passed + 3 skipped**（3.7m） |
| 6 | 19195 / 13295 | `fetchState` 5 + `numberTruth` 3 + `pendingBanner` 2 + `promiseHonesty` 5 | **15** | ✅ 15 passed（2.1m） |

⇒ 合计 **182** 条（8-T 收官 179 + 本批新增 3）⇒ **179 passed / 3 skipped**。

### 6.3 skip 的归属（如实记录，全部是**环境设计内**）

| 档位 | 原因 |
|---|---|
| 检索类（`chat.spec.ts` 2 条） | 本机 bge-m3 权重读不出来 ⇒ 检索不可用 ⇒ 按设计 skip |
| 文档预览成功路径 | 本机没有任何可预览的文档（导入流水线到不了 `ok`/`partial`）⇒ 显式 skip（由 vitest `documentPreview.test.tsx` 10 条守） |

---

## 7. 已知边界（如实记录，不假装覆盖）

- ⭐ **P3 三条本批未做**（问卷 Q2 把范围限定在 P1+P2 共 5 条）：
  大盘 Top 5/10 的 `top_n`、办公室 9 工位封顶、概览 200 截顶
  ⇒ 登记为**下一批候选**，本批**没有**声称修掉。
- ⭐ **名册卡徽标仍是 busy/idle 二值**（语义是「有活」，不算说谎）；
  但名册 `work_state` 的 `unknown` 情形在 **FAB 侧**已有文案分支，
  名册**卡片**侧尚未按 `unknown` 呈现。
- ⭐ **图谱抽屉的 `neighbors_total`** 只覆盖 `get_node_detail`；
  主图谱工具条的 `total_node_count` 是 8-N 的另一条线，本批未动。
- ⭐ **浏览器级只有 3 条**（问卷 Q4 限定"只给便宜造数的"）：
  未造 60 条任务去顶穿 `limit`（那要真造数、成本高）⇒
  "60 条不被封顶"这条性质**只在 pytest 层证明**，浏览器层未复现。
- ⭐⭐ **e2e 里还有 42 处「读一次 `innerText()` 再断言」的写法**（`conversations` 分组计数 /
  `dashboard` KPI / `actionBusAudit` / `documents` 行数 …）⇒ 它们与 §5.1 那条**同款竞态**，
  今天**没有红**，但机器负载重时可能假红 ⇒ 本批**只修实测红的那一条**（不扩散改动面），
  其余登记为下一批候选。
- ⭐ **会话生命周期族（4 条候选全真 + 5 条新发现，含 2 条高危：
  删除流式中会话被后端 `ensure_conversation` 复活成孤儿行 / 删除会话不清 LangGraph checkpoint）**
  ⇒ **本批未做**（另一个族）。
- ⭐ **抽屉族（4 条真缺陷 + 2 条新发现：遮罩堵左栏的残留实例、切员工显示上一个人的数据、
  `AppDrawer` 被塞在 `key={view}` 画布内、关闭即卸载导致焦点不回落、ESC 作用域分裂、宽度/标题双源）**
  ⇒ **本批未做**（另一个族）。
- ⚠️ **官方 Playwright 插件本轮不可用** ⇒ 用项目自带 `@playwright/test` 1.64 +
  隔离 uvicorn 子进程 + 假 LLM 跨进程桥接。
- ⚠️ **变异脚本跑不了 Playwright spec** ⇒ 浏览器级的**专属性质**只能**手工逐条变红自证**。

---

## 8. 浏览器级的**手工逐条变红自证**

> 为什么必须手工做：变异脚本**跑不了 Playwright spec**（它只 dispatch 到 pytest / vitest）
> ⇒ 浏览器级的**专属性质**（两个独立来源、画布 DOM 实测）只能手工逐条证。

做法（每一步都留痕）：
① `Copy-Item` 备份目标文件 + 记 SHA-256；
② 用 `edit` 施加变异（**只改一个点**）；
③ 跑 `npx playwright test e2e/numberTruth.spec.ts`（**只跑受影响的 spec**，用新端口）；
④ `Copy-Item` 还原 + 核对 SHA-256 **字节级一致**；
⑤ 全部还原后再复跑一次 ⇒ 证明"还原"是真的还原。

| # | 变异 | 红因（**指名道姓**） | 该红的红了？ | 不该红的红了吗？ | 还原校验 |
|---|---|---|---|---|---|
| M1′ | `OrchestrationPage.tsx`：`dagNodeCount = DAG_NODES.length` → `21` | 「标题说 21 个节点, 画布上画了 22 个 ⇒ 标题在说一件不成立的事」 | ✅ 第 1 条红 | ❌ 第 2/3 条**仍绿**（2 passed） | SHA-256 MATCH `0CD5040691783990…` |
| M2′ | `MessageDock.tsx`：`work_state === 'running'` → `status === 'busy'` | 「只有等审批任务的人被说成「正在执行任务」⇒ 口径分裂（办公室页写的是「等审批」）」 | ✅ 第 2 条红 | ❌ 第 1/3 条**仍绿**（2 passed，**正对照没被误伤**） | SHA-256 MATCH `C8E105A0534A92F0…` |
| M3′ | `DagCanvas.tsx`：`DAG_NODES.map` → `DAG_NODES.slice(0, -1).map`（**画布少画一个节点**） | 「标题说 22 个节点, 画布上画了 21 个 ⇒ 标题在说一件不成立的事」 | ✅ 第 1 条红 | ❌ 第 2/3 条**仍绿**（2 passed） | SHA-256 MATCH `E56C9144043DD42E…` |

### 8.1 ⭐⭐⭐ M3′ 是本批最有价值的一步

- M1′ 改**标题** ⇒ 证明断言**抓得住**"标题与画布对不上"；
- M3′ 改**画布**（标题一个字没动）⇒ 证明断言的第二来源**真的是 DOM 实测**，
  **不是**"标题 == 投影常量"那种自己判自己的空转。
- ⇒ 两条一起，浏览器层那条守卫才真的站在**两个独立来源**上。

### 8.2 ⭐ 三步还原后最终复跑

- 三个文件全部**字节级还原**（SHA-256 逐一 MATCH）；
- 还原后复跑 `numberTruth.spec.ts`：**3 passed**（27.5s）⇒ 还原是真的还原。

---

## 9. 本批踩到的坑（值得记下来）

### 9.1 ⭐⭐⭐ 「真值恰好等于写死值」⇒ 那条守卫是**空判据**

- 直接断言「标题里的数 == `DAG_NODES.length`」在今天**永远绿** ——
  真拓扑恰好 22 ⇒ **写死的 22** 与 **实时算的 22** 无法区分。
- ⇒ 通用化：**任何"这个值是从 X 算出来的"的守卫，若 X 的当前值恰好等于写死值，它就是空判据**
  ⇒ 必须能**换掉 X**（替身模块 / 造数 / 注入）才能证明它活着。
- ⇒ 本批的落法：单测里 `vi.mock` 掉拓扑模块，给一个**故意不同**的替身（3 节点 / 1 岗位 / 3 个状态标签）。

### 9.2 ⭐⭐⭐ 否定式源码判据会把**注释**当成"缺陷还在"

- 「通知抽屉不许再出现 `status === 'busy'`」这条，第一版**红**了 ——
  但命中的是**注释** `// 此前列的是 status === 'busy'`，
  而那句注释恰恰是**该保留的**（它记录历史、讲清改动）。
- ⇒ 修法：否定式判据**先剥掉行注释**再比对（`stripLineComments`）。
- ⇒ 通用化：**否定式判据的"命中"必须区分代码与注释**；注释里的历史说明是**资产**，不是残留。

### 9.3 ⭐⭐ 两个独立来源：拿**同一个函数的两份输出**自比是**空转**

- 名册 ↔ 办公室对账必须用**两个各自独立读库的端点**；
  同一屏的两个数（标题 vs 画布）必须用**DOM 实测**做第二来源。
- ⇒ 落法：`data-node-type={n.type}` ⇒ 节点类型在 DOM 上**可数**，不必回读投影常量。

### 9.4 ⭐⭐ SQL 字符串里的 `#` 不是注释符 ⇒ 那是一条**无效变异**

- 把 `WHERE status NOT IN (...)` 改成 `WHERE 1=1  # 变异: ...` ⇒ `#` 在 SQLite 里**不是**注释
  ⇒ SQL 语法错误 ⇒ 守卫是"**运行失败**"而不是"**断言失败**" ⇒ 那条变异**无效**。
- ⇒ 判据必须分「① 断言失败（有效红）vs ② 运行失败（无效红）」。

### 9.5 ⭐⭐ `edit` 写入时的转义层数是个**隐藏变量**

- `\)` 可能变成裸 `)` ⇒ 正则括号不配对 ⇒ `--check-anchors` 直接抛 `re.error`。
- ⇒ 定位手段：**AST 扫描**逐条 `re.compile`，直接点名是哪一条。

### 9.6 ⭐⭐ 后台跑批被取消 ⇒ 立刻做**残留体检**

- 变异脚本会**就地改产品文件**；进程被杀掉时 `finally` 不执行 ⇒ 变异态留在磁盘上
  ⇒ 后续任何检查都会红，且**红因不在它们守的性质上**。
- ⇒ 体检判据是**变异后的特征串**（`变异:`），且要区分**代码**与**注释**。

### 9.7 ⭐⭐⭐ 断言**读一次** vs **会重试**：异步到位的值上，前者会**假红**

- 页签的计数是**异步**的（`store.tasksTotal` 要等接口返回）⇒
  元素**先可见**（值还是 0），**后**变真值。
- ⇒ `const text = await el.innerText()` + `expect(text).toContain(...)` 读一次就判 ⇒
  在负载重时读到中间态 ⇒ **假红**（而真相是"它最终是对的"）。
- ⇒ 修法：用 **Playwright 会自动重试的断言**（`await expect(el).toContainText(...)`）。
- ⭐⭐⭐ **否定断言必须放在肯定断言之后**：
  `not.toContainText('(50)')` 在文本还是「(0)」时就会**通过** ⇒ 放前面等于**空跑**。
- ⇒ 通用形态：**断言异步到位的值 ⇒ 用会重试的断言，且先肯定后否定**。

### 9.8 ⭐⭐ 正对照是「守卫只打中该打中的」的**唯一证据**

- M2′（FAB 回到旧口径）只让第 2 条红，而第 3 条（正对照：真在跑的人**要**被算进去）**仍绿**
  ⇒ 这证明这条守卫**不是"什么都能红"**，而是真的在守"等审批 ≠ 在执行"。
- ⇒ 没有正对照时，"守卫红了"这句话**无法区分**"守住了性质"与"守卫坏了"。
