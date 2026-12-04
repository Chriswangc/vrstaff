# 规格 · 按钮存在 ≠ 事情会发生（批次 8-R）

> 日期：2026-10-31
> 前置批次：8-F（取不到 ≠ 没有）/ 8-N（界面不得摊内部标识）/ 8-O（界面显示的 = 后端实际生效的那份）/ 8-P（界面不许许诺做不到的事）/ 8-Q（同一份数据的每个渲染点都要同一口径）
> 配套报告：`deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-31-8r.md`
> ⚠️ 本批的**问卷为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。

---

## 0. 一句话

> 前几批（8-O/8-P/8-Q）守的都是「界面上那**一句话**是不是真的」——
> 显示的是不是后端生效的那份、会不会许诺做不到的事、同一份数据的几个渲染点
> 是不是同一口径。
>
> 这一批盯的是**更靠下的一层**：**点下去之后到底发生了什么**。
>
> ⭐ 那一层此前在浏览器级**一条都没有**：
> 「交办任务」全文搜不到四个字；引用来源的闭环只在 `chat.spec.ts` 的**头注释**里
> 声称存在、全文无一条断言；文档原文件预览**没一条用例点开过原文**；
> 设置区「不换模块」只有纯函数层覆盖。

⇒ 8-R 的主题：**入口存在 ≠ 事情会发生** —— 入口的**后果**必须被验。

---

## 1. 事实基线（源码复核，非推理）

| 编号 | 事实 | 证据 |
|---|---|---|
| [A] | 员工工作台的「交办任务」按钮**没有权限门控** —— 后端 `POST /api/tasks` 是 `require_permission("task:create")` 的硬门，而 `viewer` 只有 `task:read` ⇒ 没有权限的用户点它**必然 403** | `backend/app/api/tasks.py:102`；`backend/app/rbac.py:70-73`；`frontend/src/components/EmployeeWorkspace.tsx`（按钮处无 `canCreateTask`） |
| [B] | 同一份文件的**任务台**「新建任务」**有**门控（`canCreateTask`），且注释写着「别给注定失败的按钮」⇒ 工作台是它的一个**更差的孪生兄弟** | `frontend/src/components/WorkforceView.tsx:344-352` |
| [C] | 交办任务弹窗的 `onOk` **没有 try/catch** ⇒ `createTask` 抛错（403/500）时**静默**：弹窗卡住、无任何提示 | `frontend/src/components/EmployeeWorkspace.tsx`（`onOk`） |
| [D] | 交办成功后**没有任何反馈**（无 toast）⇒ 用户点完「创建」界面毫无变化 ⇒ 不知道派没派出去；而任务台的同款弹窗**有** `message.success` | `EmployeeWorkspace.tsx`（`onOk`）vs `WorkforceView.tsx:549` |
| [E] | `store.createTask` 用**无 filter** 的 `loadTasks()` 覆写共享槽位 `store.tasks` / `store.tasksScope` ⇒ 工作台的「按员工」口径被冲掉 ⇒ 徽标从「共 N 个任务」退化成「—」，提示文案谎称「正在取这个员工的任务…」（其实请求早已结束） | `frontend/src/stores/workforce.ts`（`createTask`）+ `EmployeeWorkspace.tsx`（`scopeMatches`） |
| [F] | 8-L 立的「**计数必须同源**」契约正是被 [E] 打破的 ⇒ 同一个共享槽位上，两处调用方要的是**不同的集合** | 同上 |
| [G] | 引用来源 → 跳文档抽屉 → 看到那份文档：e2e 中 `citation-chip` / `sources-panel` / `jumpToDocument` / `pendingDocId` **全部 0 命中**；`chat.spec.ts` 的文件头注释**声称**覆盖了「引用来源可点」 | `frontend/e2e/chat.spec.ts`（文件头第 8 行） |
| [H] | 文档**原文件预览**：e2e 中 `document-preview-inline` **0 命中**；`documents.spec.ts` 的 8 条用例没有一条点开过原文 | `frontend/e2e/documents.spec.ts` |
| [I] | ⭐ **单文档详情抽屉里一个文件名都不显示** —— 只有 `MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系`，而抽屉标题又只是通用的「文档」⇒ 用户从引用来源跳过来，**认不出是哪份文档** ⇒ 「引用溯源」断在最后一步 | `frontend/src/components/DocumentDetailPanel.tsx`（8-R 修复前） |
| [J] | 设置区（拓展/管理）的 `module` 是 `null` ⇒ `moduleOf()` 归属**当前模块**；浏览器层零覆盖（只有纯函数层 `moduleDeepLink.test.ts` 覆盖） | `frontend/src/views.ts:197-212, 323-326` |
| [K] | 浏览器级**一处引用来源都造不出来**：本机读不出 bge-m3 权重 ⇒ 检索链路不可用 ⇒ 后端永远不下发 `sources` 事件 ⇒ 该闭环在本机只能靠**拦截 SSE** 造出来 | `backend/tests_e2e/conftest.py`（模型预热段）+ `frontend/e2e/globalSetup.ts` |
| [L] | ⭐ **给 `EmployeeWorkspace.tsx` 加了 `task:create` 门控 ⇒ 它成了一个新的「能力门控点」** ⇒ 按 8-O 立的那条「新增能力门控点必须登记」，它**必须**登记进 `GATE_FILES["permission"]` ⇒ 否则它的门控逻辑**不在任何守卫的覆盖范围内** | `backend/tests/render_points.py::GATE_FILES` + `backend/tests/test_permission_capability_visibility.py::test_t4_permission_gate_file_list_is_complete` |
| [M] | ⭐⭐ 「门控点清单」是**声明侧**，`permission_code_files()` 是**推导侧** —— 双向对账只保证「**没漏登记**」，**保证不了**「登记了的那几个真的有人管」⇒ 与 8-Q 那条「**清单 ≠ 覆盖**」同族 | `backend/tests/render_points.py` + `backend/tests/test_permission_capability_visibility.py` |

---

## 2. 缺陷清单（本批修的 5 条）

| 编号 | 缺陷 | 严重度 | 修法 |
|---|---|---|---|
| **G-47** | 工作台「交办任务」没有 `task:create` 门控 ⇒ 无权限用户点它必 403，且因 [C] **静默** | 高 | 按**权限码**门控（与任务台同款） |
| **G-48** | 交办成功后零反馈 | 中 | 加 `message.success` |
| **G-49** | 交办失败静默（`onOk` 无 try/catch） | 高 | `try/catch` + `message.error`；403 与其它错误分开说 |
| **G-50** | 创建后的重载不带 filter ⇒ 工作台口径被冲掉、计数退化 | 高 | `store.createTask(data, filter?)` 把 filter 原样回传 |
| **G-51** | 文档详情抽屉不显示文档名 ⇒ 引用溯源断在最后一步 | 中 | 详情面板显示 `doc.name` |

⭐ **G-47 + G-49 复合出一条用户可见的静默失败**：viewer 点「交办任务」→ 填表 →
点「创建」→ **什么都没发生**（弹窗不关、无报错）。

⭐ **G-50 是 8-L 那条契约的复发**：8-L 立了「计数必须同源」，
8-R 查出建任务路径**根本没遵守**它。

⭐ **同族纪律**：「新建任务」与「交办任务」是**同一件事的两份实现**。
只修一份，另一份照旧 ⇒ 缺陷就是这么长出来的 ⇒ 本批**两份一起修**，
并加一条源码层守卫让两份不许再漂。

---

## 3. 守卫设计（三层）

### 3.1 效果层（vitest）—— `frontend/tests/entryOutcome.test.tsx`（8 条）

断言的是**用户看得见的东西**（按钮在不在 / toast 有没有 / 列表里有没有），
不是 store 里有没有那个方法。

| 用例 | 性质 |
|---|---|
| 没有 `task:create` ⇒ 看不到「交办任务」按钮 | G-47 |
| 没有 `task:create` ⇒ 空态**不许**提到那个按钮 | G-47 + 8-P 同族 |
| 有 `task:create` ⇒ 空态**必须**提到那个按钮 | ⭐ 两个口径**互补不顶替**（把 CTA 整段删掉也过不了上一条） |
| 有 `task:create` ⇒ 按钮出现 | 反向自检 |
| 交办成功 ⇒ 有成功提示 | G-48 |
| 交办后的重载**每一次**都带 `employee_id` | G-50 |
| 交办失败 ⇒ 有错误提示，且弹窗**不关** | G-49 |
| 表单没填完 ⇒ **不弹**错误提示 | 别把「你没填完」说成「系统出错了」 |

⚠️ **ChatWindow 被替身掉**：本文件守的是「任务」页签，
而 ChatWindow 会把整条 `@ant-design/x` + antd 链拖进来（单条用例多花 5~6 秒）。
替身只替掉**对话**页签 ⇒ 与本文件断言的性质无关。

### 3.2 源码层（pytest）—— `backend/tests/test_entry_outcome_guard.py`（14 条）

效果层能证明「**现在**对了」，证明不了「**下一次**有人加第二个建任务弹窗时也会对」。
⇒ 这一层守**结构契约**，且每条判据都带**反向自检**（喂坏源码必须报出问题）。

| 判据 | 性质 |
|---|---|
| 交办按钮在**某个** `canCreateTask && (` 门控块里 | G-47 |
| 空态 CTA 在**某个**门控块里 | G-47 |
| `canCreateTask` 由 `includes('task:create')` 算出来，且那一行**不含** `roles` | 权限码 ≠ 角色名（8-O 原教训） |
| 权限码来自 `useAuthStore((s) => s.user?.permissions)` | 与后端同口径 |
| 两个建任务弹窗的 `onOk` **都**有 `try` / `catch` / `message.error` / `errorFields` | G-49 + 不许漂 |
| `store.createTask` 把 `filter` 透传给 `loadTasks`，且**没有**无 filter 的重载 | G-50 |
| `ChatWindow` 的**每一个** `jumpToDocument` 调用点都带第三参 `true` | 引用跳转要开预览 |
| `DocumentManager` 消费了预览请求**并且**真的 `setPreviewDoc` | 闭环的下半段 |
| `DocumentDetailPanel` 渲染 `{doc.name}` | G-51 |

⭐ **判据纪律**（每条都对应一次踩坑）：
① 判据不许是「提到过」⇒ 要求**真的表达式**；
② 「存在一个」型判据在同族调用点多于一处时天然失明 ⇒ 按**每个**门控块/调用点分别核对；
③ 锚点漂移是静默失效 ⇒ 每个判据都先断言锚点命中；
④ 反向自检 ⇒ 喂坏源码必须报出问题。

### 3.3 浏览器层（Playwright）—— `frontend/e2e/entryOutcome.spec.ts`（6 条）

| 用例 | 性质 |
|---|---|
| ⭐⭐⭐ 交办任务：创建成功 → 有提示 → 任务真的在列表里 → **计数不退化**（与后端 `total` 交叉核对） | G-48/G-50 |
| ⭐⭐ 没有 `task:create` 的用户：既没有入口，空态也不指死路 | G-47 |
| ⭐⭐⭐ 点引用来源 → 文档抽屉打开，且**就是那一份**（与后端 id/name 交叉核对） | 闭环 |
| ⭐⭐ 总表里每一行的预览可点性，必须与后端的 `status` 一致 | H |
| ⭐⭐ 总表里可预览的文档 → 点文件名 → 预览弹窗真的打开 | H（本机环境受阻 ⇒ 显式 skip） |
| ⭐⭐ 在虚拟员工模块点「拓展」：**模块不许被换掉** | J |

⚠️ **引用来源的 SSE 必须拦截**：本机检索链路不可用 ⇒ 后端永不下发 `sources`
⇒ 只能拦下 `POST /api/chat` 喂一条带引用的假流。
⚠️ 拦截必须用 **URL 判定函数**（只判 `pathname`）而不是 glob ——
vite dev server 的**源码模块** `/src/api/chat.ts` 与 `/api/chat` 同形，
glob 会把源码模块一起拦下来 ⇒ 模块图断掉 ⇒ 整个外壳挂不上。

### 3.4 ⭐⭐ 跨源：门控点清单 ≠ 门控点覆盖（[L] / [M]）

本批给 `EmployeeWorkspace.tsx` 加了 `task:create` 门控 ⇒ 它**成了**一个门控点 ⇒
8-O 那条守卫（`test_t4_permission_gate_file_list_is_complete`）**当场变红**：

> 「前端文件 components/EmployeeWorkspace.tsx 里出现了权限码 ['task:create'],
> 但它不在 PERMISSION_GATE_FILES 里 ⇒ 它的门控逻辑不在任何守卫的覆盖范围内。」

⭐ 这**不是假红** —— 它是「清单的契约就是声明所有门控点」这条规矩在正常工作
⇒ 处置是**改清单**（登记）+ **补对应断言**，**不是**把产品改回去。

⇒ 并且顺手补上「清单 ≠ 覆盖」那一半（[M]）：

| 判据 | 落在哪 | 性质 |
|---|---|---|
| 每个**扫出来的**权限码文件都**在**清单里（漏登记 ⇒ 红） | 8-O 既有 `test_t4_permission_gate_file_list_is_complete` | 完整性 |
| 每个**登记的**门控点都被**至少一个守卫文件在代码里**点名（没人管 ⇒ 红） | 新增 `test_t4_every_permission_gate_file_has_a_covering_guard` + `render_points.permission_gate_guard_refs()` | ⭐ 覆盖度 |

⚠️ 覆盖度推导的三条纪律：
① 只认**代码**里的路径字面量（注释被剥掉）—— 否则「在注释里写一句『这个文件由 xxx 守』」就能骗过它；
② ⭐ **判据所在的文件自己不算覆盖**（凡调用 `permission_gate_guard_refs()` 的文件一律排除）
   —— 否则这条判据可以被「在自己文件里提一句文件名」骗过（**不许断言自己**）；
③ 它是**覆盖度信号**，不是「证明有守卫」⇒ 与效果级判据**互补**，不能互相顶替。

---

## 4. 变异自证（注册表 851 → 862）

11 条，覆盖本批的每一条性质。`--check-anchors` ✅ **862 条全部恰好命中 1 次**。

| # | 变异 | 守的性质 |
|---|---|---|
| 1 | 交办按钮撤掉权限门控 | G-47 |
| 2 | 空态派单引导撤掉权限门控 | G-47 |
| 3 | 权限门控换成别的权限码 | 权限码 ≠ 角色名 |
| 4 | 交办成功没有提示 | G-48 |
| 5 | 交办失败不报错 | G-49 |
| 6 | 新建任务失败不报错 | 同族不许漂 |
| 7 | 建完任务的重载不带 filter | G-50 |
| 8 | 引用来源跳转不请求开预览 | 闭环上半段 |
| 9 | 消费了预览请求却不打开预览 | 闭环下半段 |
| 10 | 详情抽屉显示文档 id 而不是文件名 | G-51 |
| 11 | 门控点覆盖度扫描漏掉前端守卫目录 | 清单 ≠ 覆盖 |

⭐ **替换串不许带捕获组**：变异脚本的探针（替换串去掉 `\1` 后的字面量）
必须是结果的**连续子串** —— 带 `\1` 的写法会让探针变成实际不存在的串，
变异被自己的探针拦下（8-R 实测踩过一次）。

---

## 5. 已知边界（如实记录）

- **本机没有任何一份可预览的文档**：读不出 bge-m3 ⇒ 导入流水线到不了
  `ok`/`partial` ⇒ 「点文件名 → 预览弹窗真的打开」那条**显式 skip**
  （与 `chat.spec.ts` 的检索门同款；环境满足后自动恢复）。
  ⇒ 预览**成功**路径在本机由 vitest 层
  （`frontend/tests/documentPreview.test.tsx`，10 条）守着。
- **引用来源的浏览器级闭环靠拦截 SSE**（本机检索不可用）⇒
  它验的是**前端**的跳转与渲染链，**不**验后端真的会在有检索时下发 `sources`
  （那一条由后端 `test_sources_jump.py` 等守着）。
- `store.runTask` / `store.decide` 仍然用**无 filter** 的 `loadTasks()` 重载 ——
  它们由**任务台**调用，而任务台的口径本就是全量 ⇒ 不在本批范围。
- 交办任务创建出的任务**没有后端删除端点** ⇒ 浏览器级用例造出的任务会留在
  隔离库里；隔离库每次运行重建 ⇒ 不污染开发实例。
- ⭐ **「门控点覆盖度」是覆盖度信号，不是「证明有守卫」**：它只说明「某个守卫文件
  在代码里提到了这个文件」，**不**说明那里的断言真的有效
  ⇒ 它与效果级判据**互补**，不能互相顶替（与 8-Q 的 `test_files_importing` 同款定位）。
- ⭐ **判据所在的文件自己不算覆盖** ⇒ `views.ts` 的覆盖**只**由前端测试
  （`permissionVisibility` / `viewsRegistry` / `moduleDeepLink` / `moduleRail`）提供；
  后端那条 `test_t4_view_registry_permission_gates_are_real_codes` 因为住在判据文件里
  ⇒ 按「不许断言自己」的纪律**不计入**。
