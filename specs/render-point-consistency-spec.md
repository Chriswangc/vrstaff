# 规格 · 同一份数据的每个渲染点都要同一口径（批次 8-Q）

> 日期：2026-10-31
> 前置批次：8-F（取不到 ≠ 没有）/ 8-N（界面不得摊内部标识）/ 8-O（界面显示的 = 后端实际生效的那份）/ 8-P（界面不许许诺做不到的事）
> 配套报告：`deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-31-8q.md`
> ⚠️ 本批的**问卷为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。

---

## 0. 一句话

> 这一族缺陷的共同形状是：**同一份数据被多个组件渲染，而每个渲染点各写各的**。
>
> 8-N 修了任务台/员工工作台/编排页三处的 **actor**，漏了第三个渲染点；
> 8-O 补上了第三个，却漏了同一处的 **status**；
> 8-P 把统计窗口统一了，守卫里却**手写了两个渲染点**。
>
> ⭐ 真正的根因不是"忘了改"，而是**守卫钉的是「已知的渲染点」**：
> 8-O 的判据是「该组件**被某个测试 import 过**」—— 而本批查出的活缺陷
> 恰恰**既在手写清单里、又被 import 过** ⇒ 那条判据**结构上就抓不到它**。

⇒ 本批把判据换成三层：**推导式**（清单必须 == 从源码推导的结果）、
**效果级**（每个渲染点必须走该族的真相源）、**元守卫**（清单只许住一处）。

---

## 1. 事实基线（源码复核，非推理）

| 编号 | 事实 | 证据 |
|---|---|---|
| [A] | 编排页事件流水把**状态**直接插值渲染：`${e.from_status} → ${e.to_status}` ⇒ 摊的是裸英文枚举；**同一条时间线**在任务台（`WorkforceView`）与员工工作台（`EmployeeWorkspace`）都走 `STATUS_LABELS` | `components/pages/OrchestrationPage.tsx`（原 `eventLines()`） |
| [B] | 审批中心点「批准」但后端返回的不是 `approved`/`expired` 时，toast 走「未变更」那条分支，文案是 `审批单当前状态: ${row.status}` ⇒ 裸英文；而**同一个审批状态**在通知抽屉里走 `APPROVAL_LABELS`（「待审批」） | `components/WorkforceView.tsx`（批准分支 + 拒绝分支各一处） |
| [C] | 拒绝后的 toast 写 `已拒绝, 动作将标记为 REJECTED` ⇒ 摊的是**动作结局**枚举；而同一屏的动作结局列（8-N 修过）走 `ACTION_LABELS` | `components/WorkforceView.tsx` |
| [D] | 8-O 的三份手写清单（`APPROVAL_CONSUMERS` / `TASK_EVENT_CONSUMERS` / `PERMISSION_GATE_FILES`）与 8-P 那份**互不知道对方** ⇒ 各自漂移、各自漏点 | `backend/tests/test_permission_capability_visibility.py`、`test_promise_honesty.py` |
| [E] | 8-O 的清单**硬过滤 `components/` 前缀** ⇒ `shell/` 下的 4 个渲染点与顶层 `App.tsx` **永远进不了任何清单**（结构性盲区） | 8-O 的扫描实现 |
| [F] | 8-P 的那 5 条跨源判据**手写了 2~3 个渲染点** ⇒ 只覆盖手写的那几个，新增渲染点不会被覆盖 | 8-P 的 `test_promise_honesty.py` |
| [G] | 「ActionBus 审计流水」页签在浏览器层只有一条 `emptyHint.or(table).first()` 的**二选一**断言 —— 空态出现时通过，表格出现时**也**通过 ⇒ 检出能力为零 | `frontend/e2e/office.spec.ts`（原 `:279-290`） |
| [H] | 9 个数据族里，`selected_actions`（动作账本）与 `documents`（文档清单）此前**没有任何清单** | 8-O / 8-P 的清单内容 |

---

## 2. 缺陷定义

| 编号 | 缺陷 | 位置 | 后果 |
|---|---|---|---|
| **G-44** | 编排页事件流水摊裸**状态**枚举 | `components/pages/OrchestrationPage.tsx::eventLines()` | 同一条状态迁移时间线，三个渲染点两个口径 |
| **G-45** | 审批 toast 摊裸**审批状态**枚举 | `components/WorkforceView.tsx`（批准 / 拒绝两条分支各一处） | 同一个审批状态，通知抽屉是「待审批」、toast 是 `pending` |
| **G-46** | 拒绝 toast 摊裸**动作结局**枚举 | `components/WorkforceView.tsx` | 同一屏的动作结局列是「已拒绝」、toast 是 `REJECTED` |

### 2.1 已剔除的误报（同样如实记录）

- **「编排页『待审批 N』前端自己数已加载行」** —— 复核后确认**不是缺陷**：
  那是**当前选中任务**的动作数（`selectedActions`），与 MessageDock 的
  **全局**待批徽标不是同一个量，语义正确。

---

## 3. 判据升级（本批的核心）

### 3.1 三层判据

| 层 | 判据 | 打在什么上 | 谁守 |
|---|---|---|---|
| ① **推导式** | 手写清单必须 **==** 从源码推导出的渲染点集合（双向对账） | **集合** | `test_render_point_consistency.py::test_t1_*` |
| ② **效果级** | 每个推导出的渲染点必须**走该族的真相源**（标签表 / 显示名 / 后端下发字段） | **效果** | `test_render_point_consistency.py::test_t3_*` + 效果层 vitest |
| ③ **元守卫** | 渲染点清单**只许**住在 `backend/tests/render_points.py` 一处 | **结构** | `test_render_point_consistency.py::test_t4_*` |

> ⭐ 8-O 的覆盖度信号（「该组件被某个测试 import 过」）**保留但降级为辅助** ——
> 它与效果级**互补，不顶替**：前者回答"有没有人碰过"，后者回答"走没走真相源"。

### 3.2 为什么旧判据**结构上**抓不到 G-44

旧判据 = 「该组件被某个测试 import 过」。
G-44 所在的 `OrchestrationPage.tsx`：
- **在** 8-O 的清单里（它 import 了 `selectedEvents`）；
- **也**被 `displayNames.test.tsx` import 过（8-N 就在那儿加的用例）。

⇒ 旧判据对这一处**恒绿**。这不是"守卫不够努力"，是**判据选错了维度**。

### 3.3 共享层 `backend/tests/render_points.py`

- **核心逻辑住独立模块**，不住在测试文件里 ——
  变异注册表里有**直接改测试文件**的变异 ⇒ 判据若与测试文件同生共死，
  变异"顺手"就把判据删掉了（7-X 实测踩过）。
  ⇒ 与 `tests/_mcp_guard.py` 同款理由。
- **扫描范围**：`components/` + `shell/` + 顶层 `App.tsx`（修掉 [E] 的结构性盲区）。
- **剥注释**：用**正则**（`//[^\n]*|/\*.*?\*/`）且**位置保持**（等长空白替换）。
  - ⚠️ Python 的 `tokenize` 不认 `//`（那是整除运算符）⇒ 一行都剥不掉；
  - ⚠️ 删掉而不是等长替换会把 `STATUS_LABELS[ev.to_status]` 变成
    `STATUS_LABELS[ ev . to_status ]` ⇒ 查表与字段相邻性判断全部失效。
- **查表表达式抽取**：按方括号深度抽 `LABELS[<表达式>]`（不能用正则
  `LABELS\[[^\]]*\]` —— 属性值里可能有 `]`）。

### 3.4 九个族（声明清单 == 推导清单，已逐族对账一致）

| 族 | 渲染点数 | 锚（独占字段优先） | 性质 |
|---|---|---|---|
| `employees` | 9 | `s.employees` / `employees.find` | `employee_id` 不得插值进渲染文本 |
| `approvals` | 3 | `s.approvals` / `approvalsTotal` / `approvalsScope` + store 导出纯函数名 | `requested_by` 配 `requested_by_name`；`task_id` 配 `task_title` |
| `selected_events` | 3 | `selectedEvents` | `from_status`/`to_status` 必须经 `STATUS_LABELS` 内联查表；`actor` 配 `actor_name` |
| `selected_actions` | 3 | `selectedActions` | 必须用 `RISK_LABELS[...]` / `ACTION_LABELS[...]` **查表表达式** |
| `employee_stats` | 2 | `done_7d` / `failed_7d`（独占） | 必须用 `window_days`；不许写死「N 日」 |
| `tasks` | 3 | `s.tasks` / `tasksTotal` / `tasksActiveTotal` / `tasksScope` | — |
| `documents` | 5 | `s.documents` / `useDocumentsStore` | 不许留假分组筛选；不许写死「N 份」 |
| `transfer` | 2 | `slaText` / `TransferInfo` / `s.transfer` | 必须用 `slaText`；不许有死按钮（**仅内容渲染者**） |
| `observability_snapshot` | 1 | `GOLDEN_SNAPSHOT` / `GUARD_SNAPSHOT` | 快照里不许有会腐化的实测数 |

### 3.5 宿主 vs 内容渲染者

`Property.scope` 区分两者：转人工这条数据的**宿主**是 `ChatWindow`
（它只决定"要不要显示这张卡片"，把整个对象当 prop 传下去），
**内容渲染者**是 `TransferHandoff`。
⇒ 「不许有死按钮」「必须用 `slaText`」这类**内容级**性质只对后者成立；
对宿主要求它们 ⇒ 假红。

### 3.6 ⭐ 已知覆盖边界（如实记录，不假装覆盖）

- **字段名 `status` 跨族重载**（审批的 `pending`/`approved`/`rejected`/`expired`
  vs 任务的 `PENDING`/`PLANNING`… vs 员工的 `busy`/`idle`）
  ⇒ 词法层面分不出"这个 `.status` 是哪一族的"
  ⇒ **审批状态的中文化只在效果层（vitest / 浏览器层）判**，源码层不硬判。
  （实测：硬判会让 `MessageDock` 里的 `e.status === 'busy'` 假红。）
- **词法推导是超集，不是精确集合**：假阳性（只读 action、只 import 类型）
  可接受 —— 性质检查只在文件**真的渲染该族字段**时才触发 ⇒ 不会假红。
  但**同名不同源**（`useOfficeStore` vs `useWorkforceStore` 的 `employees`）
  必须用 `exclude` 分开。

---

## 4. 浏览器层：ActionBus 审计流水页签

新建 `frontend/e2e/actionBusAudit.spec.ts`（4 条），并把 `office.spec.ts` 里那条
**二选一**断言（[G]）删掉 —— 它在两种形态下都通过，检出能力为零；
规则只写一处：这个页签的契约只归新文件管。

| 用例 | 断言 |
|---|---|
| 动作账本 | 6 个表头齐全；风险档 = 「外部副作用」且**不含** `EXTERNAL`；结局 = 「待审批」且**不含** `PENDING_APPROVAL`；高风险行有 `audit-row-highrisk`；幂等键被截断（带 `…`、不含整条）；待审批计数徽标 = 「待审批 1」 |
| 事件流水 | 状态迁移是中文（`已规划 → 执行中`），**不含** `PLANNED` / `EXECUTING`（G-44 的浏览器级兜底） |
| 「去审批」入口 | 按钮存在且点了**真的**落到审批中心 |
| 空库 | 明确空态 + **没有**表格 |

### 4.1 为什么用**路由拦截**而不是"等后端造出这条数据"

- 完整链路（建任务 → 运行 → 等审批 → 批准 → 重放）已由 `taskflow.spec.ts`
  走**真链路**覆盖；这里要验的是**面板的渲染**（列 / 口径 / 截断 / 高亮 / 入口），
  那些依赖"恰好有一条 EXTERNAL + PENDING_APPROVAL 的动作"，用真数据要等一整轮跑图。
- ⇒ 拦的只是**载荷**；页面是**真浏览器**，组件是**真组件**，
  antd 的表格 / 标签 / 省略号都是真的。

### 4.2 ⚠️ 拦截必须用 **URL 判定函数**，不能用 glob

一条 `api/tasks` 前缀的 glob 会把 vite 提供的**源码模块**
`http://localhost:13211/src/api/tasks.ts` **一起匹配上** —— 两者同形！
⇒ 那个模块请求被 fulfill 成 JSON，前端的模块图当场断掉，
**整个应用外壳都挂不上**（症状：`module-rail` 永远不出现，4 条用例全在第一步就红，
看起来像"登录态坏了"，真因却在拦截规则）。
⇒ 只按 **pathname** 判定：必须是 `/api/tasks` 或 `/api/tasks/...`。

---

## 5. 验收口径

| 层 | 口径 |
|---|---|
| 后端 | `pytest tests/test_render_point_consistency.py tests/test_promise_honesty.py tests/test_permission_capability_visibility.py` 全绿 |
| 效果层 | `vitest run tests/displayNames.test.tsx` 全绿（8-Q 新增 5 条） |
| 浏览器层 | `playwright test e2e/actionBusAudit.spec.ts` 4 条全绿；**且两处产品变异后必须按预期变红** |
| 变异 | 注册表 `[8-Q]` 6 条**逐条实跑变红**并点名用例；`--check-anchors` 全部锚点恰好命中 1 次 |
| 收官 | 后端全量 pytest / vitest / 浏览器 3 片（换端口）全绿 |

---

## 6. 本批顺手修掉的一个**守卫缺陷**（自证）

`selected_actions` 族原用 `requires_field("RISK_LABELS")` 要求"必须用标签表"。
而 `requires_field` 只问"这个标识符在文件里出现过吗" ⇒ **import 行就足以满足它**
⇒ 把那一列的查表整个删掉也照样通过 ⇒ 这是一条**空判据**。
（这与 8-O 那条「被 import 过」的弱代理是**同一族病，只是低了一层**。）

⇒ 新增 `requires_lookup_property(labels)`：要求存在**真的** `LABELS[...]` 表达式，
import 行不满足。
⇒ 并用一条变异（删掉审计表的 `RISK_LABELS[v]?.text ?? v`）证明它**会红**。
