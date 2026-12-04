# 规格 · 界面显示的 = 后端实际生效的那份（批次 8-O）

> 日期：2026-10-30
> 前置批次：8-M（自定义角色功能在后端已放行）/ 8-N（界面不得把内部标识当人话）
> 配套报告：`deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-30-8o.md`
> ⚠️ 本批的**两轮问卷均为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。

---

## 0. 一句话

> **能力线**：前端按「角色名」判断能力，后端按「权限码」判断 ⇒ **两套口径**。
> 自定义角色的 `roles` 里是 `role_<hex12>` ⇒ 前端**一个能力都判不出来**，
> 而后端是放行的 ⇒ 界面显示的权限与实际生效的权限**脱节**。
> **数据线**：通知抽屉把「我没权限看」演成「没有待办」（8-F 的性质在第三个渲染点复发），
> 并摊裸 `task_id` / `requested_by` / 英文枚举；任务台状态流转仍显示裸 `actor`（8-N 漏掉的第三个渲染点）。

---

## 1. 事实基线（源码复核，非推理）

| 编号 | 事实 | 证据 |
|---|---|---|
| [A] | 后端的能力判据是**权限码**，唯一入口 `resolve_user_permissions` | `app/rbac.py::_SYSTEM_ROLE_PERMS`（admin 17 码 / editor 8 / viewer 2）；`app/api/deps.py::require_permission` |
| [B] | 角色的形态**有两种**：系统角色是短名（`admin`/`editor`/`viewer`），自定义角色是 id（`role_<hex12>`） | `app/rbac.py::SYSTEM_ROLE_ID_TO_NAME` = {role_admin: admin, …}；8-M 自定义角色落库用 `role_<hex12>` |
| [C] | 前端原实现按**角色名**判能力 | `frontend/src/views.ts`（原 `requiresRole` + `canSee(view, roles)`）、`WorkforceView.tsx`（原 `TASK_MANAGE_ROLES = ['admin','editor']`）、`ModuleRail.tsx`（原 `canSee('admin', roles)`） |
| [D] | 后端**每个请求现查** `user_roles`，前端把 `user` 冻在 localStorage | `app/api/deps.py:86` 每次请求查 `get_user_roles`；`frontend/src/stores/auth.ts::initFromStorage` 只读不刷新 |
| [E] | `/api/auth/refresh` 只换 access_token，**不带 user** | `app/api/auth.py::refresh` → `RefreshResponse` 只有 token |
| [F] | 审批状态在后端是**散落的字面量**（repo.py / api/tasks.py / actions/bus.py / actions/resume.py / tasks/runner.py / evaluation/action_guards.py 各写各的） | 本批新增 `app/tasks/repo.py::APPROVAL_STATUSES` 后**全部收编** |
| [G] | 通知抽屉是「审批待办」这份数据的**第三个渲染点** | 8-F 在审批中心钉住了「403 ≠ 空态」；`components/NotificationDrawer.tsx` 只判 `pending.length === 0` |
| [H] | 「审批待办」这份数据共有 **3 个渲染点**、「任务事件」共有 **3 个渲染点** | `components/{WorkforceView,NotificationDrawer,MessageDock}.tsx` / `components/{WorkforceView,EmployeeWorkspace}.tsx` + `components/pages/OrchestrationPage.tsx` |

---

## 2. 缺陷定义

| 编号 | 缺陷 | 位置 |
|---|---|---|
| **G-29** | 前端按**角色名**判能力、后端按**权限码**判 ⇒ 两套口径；自定义角色一个能力都判不出来 | `views.ts` / `WorkforceView.tsx` / `ModuleRail.tsx` |
| **G-30** | 角色快照**永不刷新** ⇒ 提权后界面不显示、降权后界面还在（点了就 403） | `stores/auth.ts`（无 `refreshUser`、无 `/api/auth/me`） |
| **G-31** | 角色徽标：`RetrievalConfigDrawer` 渲染裸 `{r}`；`UserMenu` 的 `ROLE_TAGS` 只认 admin/editor/viewer ⇒ 自定义角色用户**一个徽标都没有**（像"没角色"） | `RetrievalConfigDrawer.tsx:101` / `UserMenu.tsx:29-33` |
| **G-32** | 通知抽屉把 **403「没权限看」演成「没有待办」**（store 的 `approvalsForbidden`/`approvalsLoadError` 已备好却没读） | `NotificationDrawer.tsx` |
| **G-33** | 通知抽屉摊裸 `task_id` / `requested_by` / 英文枚举 `a.status` | `NotificationDrawer.tsx:79/81/92` |
| **G-34** | 任务台状态流转仍显示裸 `{ev.actor}` —— **8-N 只修了 2/3 个渲染点** | `WorkforceView.tsx:437` |

---

## 3. 修法

### 3.1 后端：把「实际生效的那份」下发下去

| 落点 | 改动 |
|---|---|
| `app/auth/user_repo.py` | **新增** `get_role_labels(role_refs)` —— 查 `roles` 表（`id` 与 `name` 都查：系统角色引用是短名、自定义角色引用是 id）；**查不到就回落成引用本身**（不编名字） |
| `app/auth/providers.py` | `authenticate()` 额外下发 `permissions`（`sorted(resolve_user_permissions(role_ids))`）与 `role_labels` |
| `app/api/auth.py` | `UserSummary` 扩 `permissions: list[str]` + `role_labels: dict[str,str]`；**新增 `GET /api/auth/me`**（现查 roles/permissions/role_labels；无 token ⇒ 401）；登录响应同步带新字段 |
| `app/tasks/repo.py` | **新增常量** `APPROVAL_PENDING/APPROVAL_APPROVED/APPROVAL_REJECTED/APPROVAL_EXPIRED` + `APPROVAL_STATUSES`；把原先散落在 6 个文件里的审批状态字面量**全部收编** |

⭐ **为什么必须先把散落字面量收编**：跨源守卫要读「后端审批状态的全集」。
不收编的话，那份「全集」本身就是假的（守卫读到的只是某一个文件里的四个值）⇒
前端按假全集配表，真多出来的那个状态照样漏英文。

### 3.2 前端：能力判断与后端**同口径**

- `stores/auth.ts`：`UserInfo` 增 `permissions?` / `role_labels?`；
  **新增 `refreshUser()`**（拉 `/api/auth/me` 覆盖 store + localStorage）；
  **新增两个纯函数** `hasPermission(user, code)` 与 `roleLabel(user, role)`。
- `views.ts`：`requiresRole` → **`requiresPermission`**（admin 视图 = `'role:manage'`）；
  `canSee(view, permissions)` 改按**权限码**判。
- `WorkforceView.tsx`：删掉 `TASK_MANAGE_ROLES` ⇒
  `canCreateTask = permissions.includes('task:create')` /
  `canRunTask = permissions.includes('action:execute')`；
  **补上 8-N 漏掉的第三个渲染点** `{ev.actor_name ?? ev.actor}`。
- `ModuleRail.tsx`：`canSee('admin', user?.permissions)`。
- `App.tsx`：启动时 `initFromStorage()` 之后调 `refreshUser()`。

⭐ **`refreshUser()` 拉不到时**保持原样不清空** —— 清空会把「取不到」演成「没登录」
（把用户踢出界面）。这与「unknown 必须存在」是同一族病：**算不出来 ≠ 算出来是没有**。

### 3.3 前端：角色徽标显示人名

- `UserMenu.tsx`：删掉写死的 `ROLE_TAGS` ⇒ 按 `user.roles` **逐个**渲染 `roleLabel(user, r)`；
  空时显示「未声明角色」。
- `RetrievalConfigDrawer.tsx`：角色徽标改 `{roleLabel(user, r)}`。

### 3.4 前端：通知抽屉三态 + 人话

- `NotificationDrawer.tsx`：**三态**
  （`notification-approvals-forbidden` / `notification-approvals-load-error` / 空态），
  任务标题、人名、**中文状态**；底部「还没有任何通知」在无权/加载失败时**不显示**。
- `stores/workforce.ts`：**新增 `APPROVAL_LABELS`**（pending/approved/rejected/expired）。

---

## 4. 守卫

### 4.1 后端（`backend/tests/test_permission_capability_visibility.py`，15 条）

| 组 | 断言 |
|---|---|
| T1 | 登录响应带 `permissions` / `role_labels`（键与 `roles` 逐字一致；显示名不是内部 id） |
| T2 | `/api/auth/me` 现查；**改了角色后同一个 token 立刻反映新权限**；无 token ⇒ 401 |
| T3 | **效果层**：自定义角色勾 `task:create` ⇒ `POST /api/tasks` 返 **201**（不是 403）；`get_role_labels` 查不到时回落不编名字 |
| T4 | **跨源**：前端用到的每个权限码 ⊆ 后端 `permissions` 表目录；「门控文件清单」不许漏；`requiresPermission` 是真码 |
| T5 | **跨源**：前端 `APPROVAL_LABELS` ⊇ 后端 `APPROVAL_STATUSES`；后端常量与仓库真正写入的一致（用 **AST** 判定「常量外无散落字面量」） |
| T6 | **渲染点清单不变量**：消费 `approvals` / `selectedEvents` 的组件必须被某个 `frontend/tests/` 文件 **import** |

⭐ T4/T5 的扫描**先剥注释**（JS 用正则、Python 用 `tokenize`）—— 否则注释里的字面量造成假红。

### 4.2 前端（`frontend/tests/permissionVisibility.test.tsx`，12 条）

- 能力判断按权限码（`['admin']` **不算** `role:manage`）；
- 自定义角色能拿到「新建任务」「运行」；无 `task:create` 则入口**消失**；
- `roleLabel` 显示名 / 回落；用户菜单徽标显示名；
- 通知抽屉三态（403 / 500 / 真空态）；
- 通知抽屉**不摊**裸 id 与英文枚举；
- 任务台时间线不摊裸 actor；
- `refreshUser` 覆盖快照；拉不到时**不清空**用户。

⭐ 403 那条**让接口真的 403**（不是往 store 里塞标志）—— 抽屉挂载时会自己 `loadApprovals()`，
那一趟会把标志重置掉 ⇒ 直接塞标志 = 测的是不可能发生的状态。

### 4.3 浏览器级（`frontend/e2e/permissionVisibility.spec.ts`，5 条）

自定义角色用户看得见「新建任务」/ 角色徽标显示角色名 /
无审批权限时通知抽屉显示「你没有审批权限」而非「暂无待审批动作」/
通知条目是标题与人名 / **改矩阵后刷新页面即得新权限**。

---

## 5. 本批明确**不做**（留给后续批次）

- 「检索配置」抽屉「权限」段没有 `DemoBadge`、两个开关改了不生效。
- 文档管理「文件夹权限分组」下拉不筛选表格，且下拉里写死文档份数。
- 转人工卡片「新建工单」是**死按钮**；转人工 SLA 前端写死第三份。
- 通知抽屉打开时 `/api/approvals` 打两次（审批侧还没有在飞去重范式）。
- 名册「7 日完成」窗口写死；观测页黄金评测集/守卫报表是提交态快照会静默过期。
- 审批 total 缺 scope 标记；`styles/views/*.css` 六份无死类名守卫。
