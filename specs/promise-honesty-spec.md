# 规格 · 界面不许许诺做不到的事（批次 8-P）

> 日期：2026-10-31
> 前置批次：8-L（计数口径与窗口元信息）/ 8-M（自定义角色）/ 8-N（界面不得摊内部标识）/ 8-O（界面显示的 = 后端实际生效的那份）
> 配套报告：`deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-31-8p.md`
> ⚠️ 本批的**问卷为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。

---

## 0. 一句话

> 这一族缺陷的共同形状是：**机制层面一切正常**（端点通、按钮在、字段有），
> **效果层面全错** —— 界面上摆着用户点不动、筛不了、算不出的东西，
> 或者摆着一个**已经不再成立**的承诺（写死的时限 / 写死的份数 / 会腐化的成绩）。
>
> 三条主线：
> **控件族**（选了不起作用的筛选器 / 没有 onClick 的死按钮 / 承诺不存在的入口）、
> **数字口径族**（同一句承诺 / 同一个窗口各有一份副本）、
> **工具侧**（同一份数据被请求两次 / 快照拿过期成绩当现状）。

---

## 1. 事实基线（源码复核，非推理）

| 编号 | 事实 | 证据 |
|---|---|---|
| [A] | 文档管理器的「文件夹权限分组」下拉**选了不起作用**：表格的 `dataSource` 就是 `documents`，**不按 `permGroup` 过滤** | `components/DocumentManager.tsx`（原 `dataSource={documents}` + `permGroup` state + `<Select>`） |
| [B] | 那三个份数（IT 支持组 78 / 人力组 24 / 财务组 19）是**写死的** —— 后端既没有分组，也没有「份数」这个概念 | 原 `PERM_GROUPS` 字面量；后端 `GET /api/documents` 只返回扁平列表 |
| [C] | 转人工卡片的「新建工单」按钮**既无 `onClick` 也无 `href`** ⇒ 死按钮 | 原 `components/TransferHandoff.tsx` 的 `<Button>` 块 |
| [D] | 后端 profile 的 `next_steps` 承诺「或在【拓展】页新建工单」，而**那一页只有「添加扩展源」** ⇒ 承诺链两处都断 | `app/domain/profiles/it_support.py::TRANSFER_SPEC.next_steps`；`components/ExtensionManager.tsx` |
| [E] | 统计窗口天数**写死三处**：`timedelta(days=7)` / 字段名 `done_7d`·`failed_7d` / 前端文案「7 日完成」；而**两个渲染点**各写了一份 | `app/tasks/repo.py::employee_task_stats`、`components/EmployeesRoster.tsx`、`components/OfficeEmployeeDrawer.tsx` |
| [F] | 转人工的响应时限有**三份副本**（profile 正文 / 前端卡片 / 后端不下发） | `it_support.py::next_steps` 第 3 条、`TransferHandoff.tsx` 原「紧急故障 15 分钟内响应」 |
| [G] | 「待我审批」这份数据有**两个并发调用点**：通知 FAB 点击时 + 通知抽屉挂载时 | `MessageDock.tsx::toggle` → `loadApprovals()`；`NotificationDrawer.tsx` 挂载 effect → `loadApprovals()` |
| [H] | `approvalsTotal` 是「`status` 这个集合的总数」，而界面把它标成「待批 N」⇒ 口径缺失 | `stores/workforce.ts`（有 `tasksScope` 无 `approvalsScope`） |
| [I] | 观测面板快照写着**会腐化的实测数** | `ObservabilityPage.tsx` 原「后端全量 2717 passed / 5 skipped」「变异验证 386 条」「意图准确率 91.7%」 |
| [J] | 「权限」段的两个开关是**纯前端 state**，却没挂演示档角标（同文件另两段都挂了） | `RetrievalConfigDrawer.tsx::SectionLabel` |
| [K] | `styles/` 六份 CSS 里唯一的**真死类名**是 `.shimmer-brand`（另 48 个"死"是 antd v5 运行时注入的覆盖类） | `frontend/src/styles/tokens.css` |

---

## 2. 缺陷定义

| 编号 | 缺陷 | 位置 |
|---|---|---|
| **G-35** | 「文件夹权限分组」下拉**选了不起作用** + 三个份数**写死** ⇒ 用户以为在缩小范围、于是**漏看文档** | `DocumentManager.tsx` |
| **G-36** | 转人工卡片的「新建工单」是**死按钮**（无 `onClick` 无 `href`）；profile 还承诺那个入口存在 | `TransferHandoff.tsx` + `it_support.py::next_steps` |
| **G-37** | 统计窗口**写死三处 / 两个渲染点** ⇒ 改后端窗口只改得到一半，界面继续挂着旧窗口而数是另一个窗口的 | `repo.py` / `EmployeesRoster.tsx` / `OfficeEmployeeDrawer.tsx` |
| **G-38** | 转人工时限**三份副本** ⇒ 界面显示的可能是后端**已经不承诺**的那句话 | `it_support.py` / `TransferHandoff.tsx` / `api/chat.py` |
| **G-39** | 「待批 N」**没有口径** ⇒ 显示的是**另一个集合**的数 | `stores/workforce.ts` + 三个消费点 |
| **G-40** | 通知 FAB 与通知抽屉**各拉一次**待办 ⇒ 开一次抽屉打两次端点 | `MessageDock.tsx` + `NotificationDrawer.tsx` |
| **G-41** | 观测面板快照写着**会腐化的实测数** ⇒ 拿过期成绩当现状展示 | `ObservabilityPage.tsx` |
| **G-42** | 「权限」段是纯前端 state 却**没挂演示档角标** ⇒ 演示数据被摆成真实配置 | `RetrievalConfigDrawer.tsx` |
| **G-43** | 样式层留**死规则** `.shimmer-brand` ⇒ 死规则是**误判的温床**（后来人会以为这个类还在用） | `styles/tokens.css` |

---

## 3. 修法

### 3.1 后端：把真相源**单点化**并随数据下发

| 落点 | 改动 |
|---|---|
| `app/tasks/repo.py` | **新增常量** `EMPLOYEE_STATS_WINDOW_DAYS = 7`（窗口**唯一**真相源）；cutoff 改用它；统计结果**带** `window_days` |
| `app/api/tasks.py` | **新增** `_empty_employee_stats()`（兜底形状，**逐字**与 repo 的真形状一致，含 `window_days`）；替换 3 处兜底字面量 |
| `app/domain/spec.py` | `TransferSpec` **新增** `sla_text: str = ""`（响应时限成为 profile 声明的字段） |
| `app/domain/profiles/it_support.py` | 填 `sla_text="受理人会在 30 分钟内（紧急故障 15 分钟）与您联系"`；`next_steps` 第 2 条改成**无条件为真**的「把系统/错误码/影响范围补充在对话里」（删掉不存在的【拓展】页入口） |
| `app/api/chat.py` | transfer 事件负载**新增** `sla_text`（`_transfer_payload` 是该事件的**唯一**产出点） |

⭐ **为什么字段名 `done_7d` 不改名**：那是**已发布的 API 契约**，改名会波及一批既有守卫。
⇒ 代价是字段名里**嵌着**窗口天数 ⇒ 用一条**机械守卫**兜住
（常量改了而字段名没改 ⇒ 守卫红）。

⭐ **为什么「窗口拿不到就不显示」而不是回落成 7**：回落 = 第二份真相源；
不显示 = 如实报未知（与「unknown 必须存在」同一族）。

### 3.2 前端：删掉做不到的，改为只读后端下发的

- `components/DocumentManager.tsx`：删 `PERM_GROUPS` / `permGroup` state / `<Select>` ⇒
  换成一句如实说明「**后端暂无分组能力, 暂不过滤**」+ `DemoBadge`。
- `components/TransferHandoff.tsx`：删「新建工单」按钮；SLA 行改读 `transfer.slaText`（**空则不显示**）。
- `stores/chat.ts` / `stores/chatSseReducer.ts`：`TransferInfo` 加 `slaText?: string`，SSE 的 `transfer` 事件收下它。
- `components/EmployeesRoster.tsx` / `components/OfficeEmployeeDrawer.tsx`：
  窗口改读 `stats.window_days`；**窗口缺失 ⇒ 这两项不显示**。
- `components/RetrievalConfigDrawer.tsx`：`<SectionLabel label="权限" badge />`。
- `stores/workforce.ts`：
  - **新增** `approvalsInFlight`（`Map<string, Promise<void>>`）⇒ `loadApprovals` 按 **`status` 分键**的在飞去重；
  - **新增** `approvalsScope: { status: string } | null`（成功 / 403 / 其它错误**三条路径都记**）；
  - **新增纯函数** `pendingApprovalCount(state)`：口径**明确是 pending** 才给数，否则 `null`。
- `components/MessageDock.tsx` / `NotificationDrawer.tsx` / `WorkforceView.tsx`：
  三处「待批 N」统一走 `pendingApprovalCount`（规则**只写一处**，不抄三份）。
- `components/pages/ObservabilityPage.tsx`：删掉会腐化的实测数；只留**真值**（用例总数 48）与**门槛**（意图门禁 ≥95%）；需要当前数字的地方指向**活的真相源**（`ci.yml` 的 `@budget entries` / 现跑 pytest）。
- `styles/tokens.css`：删掉死类名 `.shimmer-brand`（含其 `@keyframes`）。

⭐ **为什么去重要「按 status 分键」**：`loadApprovals(status)` 的 `status` 是**集合的口径**，
pending 与 approved 是两个集合 ⇒ 合并它们等于把一个集合的结果写进另一个的口袋。

⭐ **为什么是「在飞去重」而不是「有数据就跳过」**：审批完一条后要**刷新**（待办数要减 1）；
「有数据就不请求」会让界面永远停在第一帧 ⇒ 那是错的。⇒ 只合并**并发**。

---

## 4. 守卫与验收

### 4.1 三层守卫

| 层 | 文件 | 条数 | 守的性质 |
|---|---|---|---|
| 后端 pytest | `backend/tests/test_promise_honesty.py` | 15 | 端点真的下发 `window_days` / `sla_text`；兜底形状与真形状**逐字**一致；**机械守卫**（常量 ↔ 字段名）；`next_steps` 不承诺不存在的入口；**跨源扫描**（两个渲染点不许写死窗口 / 卡片不许写死时限 / 不许有死按钮 / 文档管理器不许写死份数 / 快照不许有腐化数） |
| 前端 vitest | `frontend/tests/promiseHonesty.test.tsx` | 16 | 文档管理器无下拉 + 如实说明 + 有角标；「权限」段有角标；两个渲染点按后端窗口显示（窗口缺失不显示）；转人工卡片显示后端那句且**没有死按钮**；**开一次抽屉只打一次** `/api/approvals`；「待批 N」口径三态；快照无腐化数 |
| 浏览器级 e2e | `frontend/e2e/promiseHonesty.spec.ts` | 5 | 文档抽屉无假筛选器；**开一次抽屉恰好 1 次** `/api/approvals`；名册与抽屉的窗口 = 后端下发（**路由拦截**把窗口改成 23）；观测页无实测数 |

⭐ **浏览器级为什么用路由拦截**：后端窗口现在是 7，而前端此前写死的也正好是 7 ⇒
「界面 == 后端」这条断言在两个值相等时**恒真**，哪怕前端压根没读后端字段 ⇒ **假绿**。
⇒ 拦截 `/api/employees` 与 `/api/office` 的响应，把 `window_days` 改成 **23**（不可能是写死值）
⇒ 前端只要还写死 7 就立刻露馅。**拦的只是载荷**，HTTP / RBAC / 渲染链路全是真的。

### 4.2 变异自证

`backend/scripts/dev/verify_e2e_catches_regressions.py` 新增 **17 条 `[8-P]`** 条目，
每条只破坏**一个**性质。判据 = **期望变红的用例 ⊆ 实测变红集合**，
且**收集期报错 ≠ 守卫变红**（那是"文件被改坏了"，不是"守卫守住了"）。

### 4.3 既有守卫的迁移（夹具也属旧契约）

| 文件 | 迁移 |
|---|---|
| `backend/tests/test_employees_roster_fields.py` | 三处 `set(e["stats"]) ==` → 加 `window_days` 并引用 `repo.EMPLOYEE_STATS_WINDOW_DAYS` |
| `backend/tests/test_office_endpoint.py` | `emp["stats"] == {...}` → 同上 |
| `frontend/tests/messageDock.test.tsx` | 角标夹具必须**同时**声明 `approvalsScope: { status: 'pending' }`（否则口径未知 ⇒ 角标不显示） |
| `frontend/tests/countSemantics.test.tsx` | 同上（角标 + 通知抽屉两处）；通知抽屉那条还要让**接口**返回同一个 total（否则挂载时那一趟把 total 冲成 0，断言变成测竞态） |
| `frontend/tests/displayNames.test.tsx` / `permissionVisibility.test.tsx` | store 复位夹具补 `approvalsScope: null` |
| `frontend/tests/rolePermissions.test.tsx` | **并行负载抖动**（全量跑 4 条各 5932~8364ms > 5s 预算，单跑 3s 过）⇒ 只给**本文件**放宽到 20s，其余仍 5s |

⚠️ **变异锚点漂移**：`[8-L] 右下角待审批角标改回数已加载行` 的锚点指向
`const badgeCount = useWorkforceStore((s) => s.approvalsTotal)` —— 8-P 把这一行改成了
`pendingApprovalCount` ⇒ **锚点命中 0 次**（静默失明）。⇒ 已**跟着产品代码搬家**，
性质未变（角标仍必须用后端给的总数，不是已加载行数）。
`--check-anchors` 是专门盯这件事的。

---

## 5. 决策来源与边界

- 本批 4 题问卷 **60 秒超时全部自动选中推荐项** ⇒ 决策来源是**自动选择**，**不是用户确认**；
  用户随时可改。本批只改工作区，**不提交、不推送、不对外暴露**。
- 8-O 报告 §6「本批明确不做」里列的候选（分组下拉 / 死按钮 / 写死数字 / 快照腐化 / 审批口径）
  ⇒ **已由 8-P 做完**（历史文档不改写，只加交叉引用）。
- ⭐ **本批的诚实边界**：
  - 浏览器级只覆盖了**能稳定复现**的五条；转人工卡片的死按钮/SLA 在浏览器层**没有**用例
    （需要真的触发 safety 转人工，依赖 LLM 输出 ⇒ 会被时序与模型行为污染）⇒
    该性质由**前端 vitest + 后端跨源扫描**兜底。
  - 样式层死规则守卫只覆盖 `src/styles` 下**规则头**的类名；**属性值**里的类名（如
    `content: ".foo"`）与**运行时拼接**出来的类名（模板字面量前缀 + 字面量后缀）
    只能部分识别 ⇒ 这是已知边界，不是"全覆盖"。
