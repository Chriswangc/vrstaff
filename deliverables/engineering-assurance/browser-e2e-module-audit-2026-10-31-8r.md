# 浏览器级模块审计报告 · 批次 8-R

> 日期：2026-10-31
> 主题：**按钮存在 ≠ 事情会发生 —— 入口的后果必须被验**
> 配套规格：`specs/entry-outcome-spec.md`
> ⚠️ 本批的**问卷为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。
> ⚠️ 本批**只改了工作区**，**未提交、未推送、未对外暴露**。

---

## 0. 一句话

> 前几批（8-N ~ 8-Q）守的都是**同一层**性质：
> 「同一份数据被多个渲染点消费时，各渲染点的口径要一致」。
> 那一层的判据已经相当扎实（推导式 + 效果级 + 元守卫）。
>
> 本批往**下一层**走了一步：
> 一个按钮**长什么样**是**渲染层**的事；**点了它之后发生了什么**是**后果层**的事。
> 前者测得很细，后者**几乎没测**。
>
> ⇒ 本批坐实 **5 条活缺陷**，全部属于**后果层**：
> 无权限的按钮摆在那儿（点了必然 403）／成功了**一声不吭**／
> 失败了**静默卡住**／建完顺手把别人的口径冲掉／
> 引用溯源跳过去**认不出是哪份文档**。
>
> ⇒ 判据从「这个按钮在不在」换成「**点了之后该发生什么有没有发生**」。
>
> ⇒ 收尾时**还有第 6、7 条**，但它们不是产品缺陷，是**判据本身的缺口**：
> 本批给工作台加的权限门控让 8-O 那条「新增门控点必须登记」当场变红（见 §1.4），
> 而顺着它补断言时又发现「**清单齐了 ≠ 有人覆盖**」⇒ 守卫自己也补了一条。

---

## 1. 活缺陷（5 条，均由本轮亲自读码复核确认，非采信子代理转述）

| 编号 | 缺陷 | 位置 | 修法 |
|---|---|---|---|
| **G-47** | 工作台「交办任务」**无 `task:create` 门控** ⇒ viewer 点它必然 403 | `frontend/src/components/EmployeeWorkspace.tsx` | 按**权限码**（`userPermissions.includes('task:create')`）门控，与任务台「新建任务」**逐字同款** |
| **G-48** | 交办成功后**零反馈** ⇒ 用户不知道派没派出去 | 同上 `onOk` | 成功 `message.success(...)` |
| **G-49** | 交办弹窗 `onOk` **无 `try/catch`** ⇒ 403/500 静默、弹窗卡住 | 同上 + `WorkforceView.tsx`（同族） | `try/catch` + `message.error(...)`；`errorFields` 时**不**弹 toast（表单没填完 ≠ 系统错了） |
| **G-50** | 建完任务的 `loadTasks()` **无 filter** ⇒ 覆写共享槽位，工作台口径被冲掉 | `frontend/src/stores/workforce.ts` | `createTask(data, filter?)` **原样回传** filter 给 `loadTasks` |
| **G-51** | 文档详情抽屉**一个文件名都不显示** ⇒ 引用溯源断在最后一步 | `frontend/src/components/DocumentDetailPanel.tsx` | 新增 `data-testid="document-detail-name"` + `{doc.name}` |

### 1.1 缺陷的**复合形态**（比单条更致命）

G-47 + G-49 叠在一起 ⇒ **viewer 点「交办任务」→ 填表 → 点「创建」→ 什么都没发生**：
既没有按钮该有的隐藏（缺权限的人看得见），也没有失败该有的报错（失败时一声不吭）。
⇒ **单测任何一条都抓不到这个形状** ⇒ 必须有**端到端的一条**（本批的浏览器层第 2 条正是它）。

### 1.2 已剔除的误报（如实记录）

子代理把「文档原文件预览」列为**零覆盖** —— 复核后确认**不是**：
`DocumentDetailPanel` 里**有**内联预览，只是**零断言**。
⇒ 它被归进「**有实现、没守卫**」，而不是「**没有实现**」——
这两类的修法完全不同（前者补断言，后者补实现）。

### 1.3 G-51 是**浏览器级首跑**才暴露的

前四层守卫（vitest 效果层 / pytest 源码层）在本批开跑前**都还没写**，
是浏览器级那条「引用来源 → 文档抽屉」用例**首跑就红了**才把它挖出来。
⇒ ⭐ 这正是「浏览器级补的不是重复覆盖，而是**另一层**证据」的实证。

### 1.4 ⭐⭐⭐ 本批的**第 6 条**：**守卫自己抓到了本批的改动**

全量 pytest 跑完时，8-O 立的 `test_t4_permission_gate_file_list_is_complete`
**当场变红**：

> 「前端文件 `components/EmployeeWorkspace.tsx` 里出现了权限码 `['task:create']`，
> 但它不在 `PERMISSION_GATE_FILES` 里 ⇒ 它的门控逻辑不在任何守卫的覆盖范围内。」

**分诊**：这是**契约变了**，不是假红 ——
本批给 `EmployeeWorkspace.tsx` 加了 `task:create` 门控 ⇒ 它**成了**一个能力门控点
⇒ 而那条清单的契约就是「声明**所有**门控点」⇒ 清单必须跟着变。
⇒ 处置：**改清单**（登记）+ **补对应断言**，**绝不把产品改回去**
（把门控撤掉 = 把刚修掉的 G-47 放回去）。

⭐ 而「补对应断言」这一步逼出了本批的**第 7 条**：清单是**声明侧**，
`permission_code_files()` 是**推导侧** ⇒ 双向对账只保证「**没漏登记**」，
**保证不了**「登记了的那几个**真的有人管**」⇒ 与 8-Q 那条「清单 ≠ 覆盖」同族。

⇒ 补：`render_points.permission_gate_guard_refs()` +
`test_t4_every_permission_gate_file_has_a_covering_guard`。
⚠️ 三条纪律：① 只认**代码**里的路径字面量（注释不算）；
② ⭐ **判据所在的文件自己不算覆盖**（不许断言自己）；
③ 它是**覆盖度信号**，与效果级判据**互补不顶替**。

---

## 2. 判据升级：从「按钮在不在」到「点了之后该发生什么」

| 层 | 判据 | 落在哪 | 条数 |
|---|---|---|---|
| ① 效果层（vitest） | 渲染一个用户、点一次按钮、断言**后果** | `frontend/tests/entryOutcome.test.tsx` | 8 |
| ② 源码层（pytest） | 同族两份实现**一起**守，且不许再漂 | `backend/tests/test_entry_outcome_guard.py` | 14 |
| ③ 效果层（vitest，补 G-51） | 详情面板必须显示**文档名** | `frontend/tests/documentDetailStatus.test.tsx` | +2 |
| ④ 浏览器级（Playwright） | 真浏览器里走完**一整条**用户路径 | `frontend/e2e/entryOutcome.spec.ts` | 6 |
| ⑤ 跨源层（pytest，扩 8-O 守卫） | 登记的门控点必须**真的**有人盯着（清单 ≠ 覆盖） | `backend/tests/test_permission_capability_visibility.py` | +1 |

### 2.1 效果层 8 条（vitest）—— 断言**后果**，不是断言**元素**

| 断言 | 性质 |
|---|---|
| 没有 `task:create` 的用户**看不到**「交办任务」按钮 | 缺权限 ⇒ 入口不摆出来 |
| 没有 `task:create` 时，**空态文案不许提到那个按钮** | ⭐ 空态不许**指死路** |
| 有 `task:create` 的用户**看得见**按钮 | 肯定式口径 |
| 有 `task:create` 时，空态**必须**提到那个按钮 | ⭐ 两个口径**互补不顶替** |
| 交办成功后**必须有成功提示** | 后果看得见 |
| 交办后的重载**必须带着 `employee_id`** | 不许冲掉工作台口径（G-50） |
| 交办失败**必须报错** | 不许静默卡住（G-49） |
| 表单没填完**不许弹错误提示** | 别把「没填」说成「系统错了」 |

### 2.2 源码层 14 条（pytest）—— **同族两份实现一起守**

关键判据（都是**结构级**，不写死业务文案/数量）：

- `canCreateTask` **必须**由 `includes('task:create')` 算出，且**不含** `roles`
  ⇒ 判据钉的是**权限码**而不是**角色名**（角色名会漂）。
- 权限码**必须**来自 `useAuthStore((s) => s.user?.permissions)`。
- **两个** `onOk`（交办 + 新建任务）**都**必须有 `try` / `catch` / `message.error` / `errorFields`
  ⇒ 同族漂移当场红。
- `createTask` **必须**透传 filter，且**不许**存在无 filter 的重载。
- `ChatWindow` 里**每一个** `jumpToDocument` **都**必须带第三参 `true`。
- `DocumentManager` 消费后**真的** `setPreviewDoc`。
- `DocumentDetailPanel` **必须**渲染 `{doc.name}`。

**另有 6 条反向自检**（喂坏源码必须报问题）⇒ 证明这些判据不是「恒真」。

---

## 3. ⭐ 同族纪律：两份实现一起修 + 守卫让它们不许再漂

「交办任务」（工作台）与「新建任务」（任务台）是**同一个动作的两份实现**。
本批发现它们**各自缺了一半**：

| | 交办任务 | 新建任务 |
|---|---|---|
| 权限门控 | ❌ 缺（G-47） | ✅ 有 |
| 成功反馈 | ❌ 缺（G-48） | ✅ 有 |
| 失败处理 | ❌ 缺（G-49） | ❌ 缺（G-49 同族） |

⇒ 处置：**两份一起修**（只修一份 ⇒ 下次必漂），
并加一条源码层判据让「同族两份都缺 try/catch」当场红。

⭐ **判据选的是「都缺 ⇒ 红」，不是「缺一个 ⇒ 红」** ——
前者守的是**性质**，后者守的是**当前实现的样子**，后者会随重构误红。

---

## 4. 浏览器层：`entryOutcome.spec.ts`（6 条）

| # | 用例 | 验的是 |
|---|---|---|
| 1 | 交办任务闭环 | 成功 toast + 任务真在列表里 + **计数不退化** + 与后端 `total` **交叉核对** |
| 2 | 无 `task:create` 的用户 | 看不到入口，且**空态不指死路**（自定义角色 `perm_task_read` + `freshContext` + `loginAs`） |
| 3 | 引用来源 → 文档抽屉 | `page.route` 用 **URL 判定函数**拦 SSE 造 `sources` ⇒ 点引用 ⇒ 抽屉打开且**显示文档名** |
| 4 | 总表预览可点性 | 与后端 `status` **交叉核对**（可预览 ⇔ status ∈ ok/partial） |
| 5 | 点文件名 → 预览弹窗 | 本机**没有一份可预览的文档** ⇒ **显式 skip**（环境事实，非缺陷） |
| 6 | 设置区「拓展」不切模块 | `aria-selected` + 左栏**仍是** workforce 分组 + 拓展页 columnheader「名称」 |

**实测**：**5 passed / 1 skipped**（1.3 分钟，端口 19131 / 13231）。

### 4.1 ⚠️ 造 SSE 的两个硬条件（缺一个就「静默什么都不发生」）

1. **必须带 `step` 事件** ⇒ `TraceRail.tsx:262` 是
   `if (steps.length === 0 && !isStreaming) return null`
   ⇒ 只有 `sources` 没有 `step` ⇒ **引用面板无处安放**（页面看起来"引用没渲染"）。
2. **XStream 按 `\n\n` 切块、每行须含 `:`** ⇒ 载荷要按 SSE 帧格式拼，不能一行 JSON 了事。

### 4.2 ⚠️ 路由拦截必须用 **URL 判定函数**，不能用 glob

`page.route('**/api/chat**')` 会把 vite 的源码模块
`http://localhost:13211/src/api/chat.ts` **一起匹配上**（同形！）
⇒ 那个模块请求被 fulfill 成 JSON ⇒ 前端模块图当场断掉。
⇒ 改用 `url.pathname === '/api/chat'`。

> ⚠️ 写注释时**别在块注释里写 `**/`** —— 会提前闭合 `*/`
> （本批又踩了一次：注释里写了 `**/api/chat**`）。

### 4.3 「跨系统校验用**两个独立来源**」的具体落法

第 1 条与第 4 条都不是「断言一个数字」而是
**把界面上的计数/可点性拿去和后端返回的 `total` / `status` 对账**。
⇒ 单一来源漂了（比如前端写死）立刻被抓。

---

## 5. 变异自证（注册表 `[8-R]` 11 条，逐条实跑变红，**且点名用例**）

`--check-anchors`：**862 条全部锚点恰好命中 1 次**（851 → 862）。

实测（子集口径 `--only "[8-R]"`）：**11/11 变红**，
基线 79.9 秒 / 变异 343.7 秒 / 每条 31.25 秒 / 整轮 7.1 分钟。

### 5.1 ⭐ 红因点名（逐条，不是「变红」就完）

| # | 变异 | 实测打红的用例 |
|---|---|---|
| 1 | 交办任务按钮撤掉权限门控 | `test_entry_outcome_guard.py::test_workspace_assign_entry_is_permission_gated` + `::test_detects_unGated_assign_button` + vitest `没有 task:create 的用户看不到「交办任务」按钮` |
| 2 | 空态派单引导撤掉权限门控 | `::test_workspace_assign_entry_is_permission_gated` + `::test_detects_unGated_assign_button` + vitest `没有 task:create 时, 空态文案不许提到那个按钮` |
| 3 | 权限门控换成别的权限码 | `::test_workspace_assign_entry_is_permission_gated` + `::test_detects_role_name_judgement` + vitest **6 条**（按钮可见 / 空态必须提 / 成功提示 / 重载带 filter / 失败报错 / 表单没填完不弹 toast） |
| 4 | 交办成功没有提示 | vitest `交办成功后必须有成功提示(不是静默关掉弹窗)` |
| 5 | 交办失败不报错 | `::test_workspace_assign_dialog_reports_failures` + vitest `交办失败必须报错(不许静默卡住)` |
| 6 | 新建任务失败不报错 | `::test_task_board_create_dialog_reports_failures`（**恰好是**同族那一份 ⇒ 证明同族判据真的覆盖到了任务台） |
| 7 | 建完任务的重载不带 filter | `::test_create_task_reload_keeps_the_callers_scope` + `::test_detects_unfiltered_reload` + vitest `交办后的重载必须带着 employee_id` |
| 8 | 引用来源跳转不请求开预览 | `::test_citation_jump_always_asks_for_preview` |
| 9 | 消费了预览请求却不打开预览 | `::test_document_manager_opens_preview_when_asked` + `::test_detects_preview_request_without_opening` |
| 10 | 详情抽屉显示文档 id 而不是文件名 | `::test_document_detail_panel_shows_the_document_name` + `::test_detects_document_name_replaced_by_id` + vitest **2 条**（必须显示文档名 / 文档名不许被元信息吞掉） |
| 11 | 门控点覆盖度扫描漏掉前端守卫目录 | `test_permission_capability_visibility.py::TestFrontendPermissionCodesAreReal::test_t4_every_permission_gate_file_has_a_covering_guard`（**恰好是**新加的那条 ⇒ 证明它不是空判据） |

> ⭐ 第 6 条特别值得记：它打红的是**任务台那一份**（不是工作台）
> ⇒ 证明「同族两份一起守」不是纸面承诺。
> ⭐ 第 11 条同样值得记：它打红的是**门控点覆盖度**那条判据，
> 且红因是「`views.ts` 登记在案却**没有任何守卫文件**提到它」——
> ⇒ 证明「清单 ≠ 覆盖」这条判据**不是空判据**。

---

## 6. 收官数字

| 层 | 结果 | 对比 8-Q |
|---|---|---|
| 后端 pytest（全量） | **3312 passed / 0 failed / 5 skipped**（1179.22s = 19:39） | 3297 → 3312 |
| vitest（全量） | **76 文件 / 701 passed**（136.78s） | 75 文件 / 691 → 76 / 701 |
| 浏览器级（171 条，分片换端口） | **168 passed / 3 skipped（171）** | 163+2skip → 168+3skip |
| 两套 tsc | `tsc --noEmit` EXIT=0 / `tsc -p tsconfig.tests.json --noEmit` EXIT=0 | 同 |
| 变异注册表 | 851 → **862** 条；`--check-anchors` ✅；`[8-R]` **11/11 变红**（且点名用例） | 851 → 862 |
| CI 预算 | `ci_timeout_budget.py check` ✅ 预算与上限自洽（entries 862） | 851 → 862 |
| 新增守卫 | vitest 8+2 / pytest 14+1 / 浏览器 6 | — |

### 6.1 浏览器级的分片与端口（含**三次环境抖动**的如实记录）

| 片 | 后端 / 前端端口 | 用例 | 结果 |
|---|---|---|---|
| 1/5 | 19140 / 13240 | 60 | **60 passed**（3.5m） |
| 2/5（首跑） | 19141 / 13241 | 58 | ⚠️ **56 passed / 1 failed / 1 skipped** —— `documents.spec.ts:254` 报 `worker process exited unexpectedly (code=3221226505)`；启动时空闲内存 **578MB** |
| 2/5（重跑） | 19143 / 13243 | 58 | ⚠️ **56 passed / 1 failed / 1 skipped** —— **这次红的是另一条**（`observability.spec.ts:87`），同样是 `3221226505` |
| 2a/5 | 19144 / 13244 | 36 | **35 passed / 1 skipped**（3.9m） |
| 2b/5 | 19145 / 13245 | 22 | **22 passed**（2.1m） |
| 3a/5 | 19146 / 13246 | 34 | **32 passed / 2 skipped**（3.2m） |
| 3b/5（首跑） | 19147 / 13247 | 19 | ⚠️ 第 1 条 `countSemantics` 断言失败（页签写 `(0)`，后端 total=60），**其后全部** `ERR_CONNECTION_REFUSED`（vite 已被杀） |
| 3b/5（拆开重跑） | 19148 / 13248 + 19149 / 13249 | 4 + 15 | **4 passed**（52.3s）+ **15 passed**（1.7m） |

⇒ **三次抖动全部是环境问题，不是产品回归**，判据三条：
① 失败形态是 **worker/服务进程被杀**（`0xC0000409` = Windows fail-fast / `ERR_CONNECTION_REFUSED`），
   **不是**断言失败；
② **两轮重跑红的是不同用例**（documents → observability）⇒ 与代码无关；
③ `countSemantics` 那条**单独重跑 4 passed** ⇒ 它在前一片里是被**环境**带崩的。

⇒ 处置：把 58 条 / 19 条的片**再拆细**（2a/2b/3b），压住 worker 内的内存累积 ⇒ 全部转绿。
⭐ 与 8-Q 是**同一形状**（8-Q 的 2/3 片也是重跑才绿），本机 15.41GB 内存、长期空闲 < 2GB 是**硬约束**。

### 6.2 变异自证的**红因点名**（逐条，不是"变红"就完）

见 §5.1 的表。

## 7. 已知边界（如实记录，不假装覆盖）

- **本机没有任何一份可预览的文档** ⇒ 导入流水线到不了 `ok`/`partial`（bge-m3 权重读不出）
  ⇒ 浏览器级第 5 条**显式 skip**（环境事实，非产品缺陷）
  ⇒ 预览的**成功**路径由 vitest 层 `documentPreview.test.tsx`（10 条）守着。
- **检索链路本机不可用** ⇒ 后端永不下发 `sources` 事件
  ⇒ 浏览器级第 3 条靠**拦截 SSE 造**；真实链路由 `chat.spec.ts` 的「需要检索」档按设计 skip。
- **浏览器级性质没有 vitest/pytest 兜底**（变异跑器只支持 pytest 与 vitest，跑不了 Playwright spec）
  ⇒ 浏览器层 6 条**手工逐条变红自证**（见 §8）。
- **`store.runTask` / `store.decide` 仍用无 filter 的 `loadTasks()`**
  ⇒ 它们由**任务台**调用，任务台口径本就是全量 ⇒ 不在本批范围，**未改**。
- **交办任务创建出的任务无后端删除端点** ⇒ 会留在隔离库
  ⇒ 隔离库每次运行重建 ⇒ **不污染开发实例**。
- **新文件未登记进变异覆盖矩阵** `backend/tests/data/frontend_case_coverage.json`
  ⇒ 该矩阵只管 16 个既有文件；`entryOutcome.test.tsx` 未登记**是允许的**
  （与 8-Q 的 `displayNames.test.tsx` 同款先例）
  ⇒ 若登记进去，就必须为每条 `it()` 配 1:1 专属变异。

---

## 8. 浏览器级的**手工逐条变红自证**（含字节级还原）

变异跑器只支持 pytest 与 vitest，**跑不了 Playwright spec**
⇒ 浏览器层的性质没有 vitest/pytest 兜底
⇒ 这 6 条必须**手工逐条变红自证**：改坏产品 → 跑那一条浏览器用例 → 确认**红因正确** → **逐字节还原**。

| 变异 | 期望红的那条用例 | 实测 |
|---|---|---|
| **A** 交办任务按钮撤掉权限门控（`{canCreateTask && (` → `{true && (`） | 「没有 `task:create` 的用户: 工作台既没有入口, 空态也不指死路」 | 见下 |
| **B** 详情抽屉退回显示文档 id（`{doc.name}` → `{doc.id}`，即**回退 G-51 的修复**） | 「点引用来源 → 文档抽屉打开, 且就是**那一份**文档」 | 见下 |
| **C** 设置区「拓展」被改成会切模块（`views.ts` 里 `extensions` 的 `module: null` → `'knowledge'`） | 「在虚拟员工模块点「拓展」: 模块不许被换掉」 | 见下 |

⭐ **B 的一处修正（值得记下来）**：最初打算用「引用跳转不请求开预览」
（摘掉 `jumpToDocument(..., 'docs', true)` 的第三参）做 B 的变异 ——
**但那条变异在浏览器级不会红**：该用例对预览区的断言是
「后端说可预览 ⇒ 有预览区；不可预览 ⇒ **没有**预览区」，
而本机**一份文档都不可预览** ⇒ 「没有预览区」在两种形态下都成立
⇒ 摘掉第三参不改变任何可观测结果。
⇒ 换成**回退 G-51 的修复**（`{doc.name}` → `{doc.id}`）——
它改的是**抽屉里显示什么**，正是那条用例的交叉核对点。
⇒ ⭐ **「应该会红」不等于「会红」**：浏览器级的变异必须真的跑一遍才知道红不红。

**实测（每条都红，且红因正确）：**

| 变异 | 实测红因（Playwright 原话） |
|---|---|
| **A** | `没有 task:create 的用户看见了「交办任务」 ⇒ 点它必然拿到 403`（`expect(locator).toHaveCount(expected) failed / Expected: 0 / Received: 1`） |
| **B** | `抽屉里显示的不是被引用的那份文档 (期望 doc_51a5c68be30c / e2e-8r-引用 mvvkazmn.md)` —— 实收 `doc_51a5c68be30c`（**id** 而不是文件名） |
| **C** | `点「拓展」把用户换到了另一个模块 ⇒ 画布被悄悄换掉了`（`toHaveAttribute / Expected: "true" / Received: "false"`） |

**还原校验（SHA-256，字节级）：**

| 文件 | 基线 | 变异后 | 还原后 | CRLF |
|---|---|---|---|---|
| `frontend/src/components/EmployeeWorkspace.tsx` | `5f3304f5d586f743` | `c7d4a20642af7734` | ✅ `5f3304f5d586f743` | 0 |
| `frontend/src/components/DocumentDetailPanel.tsx` | `bbcc494ade7e7490` | `ad68931fd665e5e6` | ✅ `bbcc494ade7e7490` | 0 |
| `frontend/src/views.ts` | `a02662d0a5450a96` | `599032adec2390ca` | ✅ `a02662d0a5450a96` | 0 |

⚠️ 三条筛选都**先 `--list` 确认过恰好命中 1 条**
（`没有 task:create 的用户` / `文档抽屉打开` / `模块不许被换掉`）
⇒ 避免「筛选用例没匹配上 ⇒ 一条都没跑 ⇒ 报『守卫没红』」的假阴性。

⭐ **收尾再验一次**：三条手工变异全部还原后，重跑 `entryOutcome.spec.ts` 全 6 条
⇒ **5 passed / 1 skipped** ⇒ 证明「还原」是真的还原（不是把产品改成了另一个样子）。

⚠️ **还原纪律**（8-P 踩过：脚本被中途杀掉 ⇒ 变异残留 ⇒ 后续断言以「产品坏了」的假象变红）：
每次变异前先存**字节级备份**（`read_bytes`/`write_bytes`，**不是** `write_text` ——
后者在 Windows 是文本模式 ⇒ `\n` 被翻成 `\r\n`），
还原后按 **SHA-256** 校验目标文件**逐字节**回到原值。

---

## 9. 本批踩到的坑（值得记下来）

1. ⭐⭐ **变异替换串不许带捕获组** —— 落盘前有「读回探针」校验
   （探针 = 替换串去掉 `\1` 后 `.strip()` 的字面量，**必须是结果的连续子串**）
   ⇒ 带 `\1` 会让探针变成 `{<Button` 这种**不存在的串**
   ⇒ 报「变异替换未写入文件」⇒ 看起来像"锚点漂移"，真相是**替换串形状不对**。
2. ⭐⭐ **门控块的 `{` 在标记**之前** ⇒ 「标记之后找第一个 `{`」会抓到 JSX **内部**
   箭头函数的 `{` ⇒ 门控块解析**偏位** ⇒ 守卫在**解析错的那块**上判空。
   ⇒ 必须用**正则定位起点**再取配平的块。
3. ⭐ **组件挂载时会自己重拉数据** ⇒ **直接往 store 塞数据会被覆盖**
   ⇒ 必须 mock API 返回值。（本批「交办后的重载必须带着 `employee_id`」这条就踩到了。）
4. ⭐ **ChatWindow 渲染进 jsdom 很慢**（整文件 62 秒）
   ⇒ 用 `vi.mock('../src/components/ChatWindow')` 替身掉（整文件降到 26 秒）。
5. ⭐ **antd `message` toast 渲染进 `document.body` portal** ⇒ `screen.findByText` 能找到
   ⇒ 但要等它**出现**（异步），不能同步 `getByText`。
6. ⭐ **块注释里写 `**/` 会提前闭合注释** —— 本批又踩了一次。
7. ⭐⭐ **守卫红了，先分诊再动手**：本批全量 pytest 红了 1 条，
   红的恰好是 8-O 立的「新增门控点必须登记」那条
   ⇒ 它的红**不是**「产品坏了」，而是「**契约变了**」（本批给工作台加了门控）。
   ⇒ 处置是**改清单 + 补断言**，不是把门控撤回去 ——
   后者等于把刚修掉的 G-47 原样放回去，而且**没有任何证据支持**。
8. ⭐⭐ **「清单」与「覆盖」是两个口径** —— 清单登记了 `EmployeeWorkspace.tsx`，
   并不等于有人盯着它 ⇒ 补判据时才发现 8-O 那条只管「没漏登记」；
   ⇒ 顺带把「不许断言自己」写进推导：**判据所在文件自己不算覆盖**。
