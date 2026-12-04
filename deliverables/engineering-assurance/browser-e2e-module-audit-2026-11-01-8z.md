# 浏览器级模块审计 · 批次 8-Z —— 员工工作台 / 管理台 / 审批中心（2026-11-01）

> ⚠️ **本批的问卷答案全部是 60 秒超时自动选中推荐项** ⇒ **非用户确认，用户随时可改**；
> 改动只在工作区，**未提交、未推送**。

---

## 0. 为什么是这一族

- 8-Y 盯**主管 · 首页 + 员工名册**，8-Z 盯**员工工作台 + 管理台 + 审批中心** ——
  这三块是「人怎么派活」与「人怎么管权」的两条承重墙。
- ⭐⭐⭐ 本批的选题依据**不是感觉**，是一条**实测出来的覆盖率缺口**：
  浏览器级里**制造过失败态**的 API 只有 **5 个**
  （`/api/employees` / `/api/extensions` / `/api/profile` / `/api/traces/cost` / `/api/traces/summary`）
  ⇒ **14 个视图中 7 个的「取不到」语义浏览器级零覆盖**：
  `workspace` / `admin` / `approvals` / `docs` / `graph` / `dashboard` / `orchestration`
  （403 权限失败**不等于**「取不到」—— 那是另一条语义，8-F 已单独做对）。
- 边界（问卷第 2 问，自动选中推荐项）：**前端 + e2e + 后端端点可改，不动 schema**。

---

## 1. 事实层（逐条复核，不靠推演）

### 1.1 覆盖面盘点

| 项 | 值 |
|---|---|
| e2e spec 文件 | **36** 个 |
| e2e 用例（8-Y 收官） | **193** 条 ⇒ 本批新增 3 条 ⇒ **196** 条 |
| 「取不到」语义被浏览器级制造过的端点 | **5** 个（见 §0） |
| 零「取不到」浏览器级覆盖的视图 | **7** 个（见 §0） |

### 1.2 ⭐ 先排除一个怀疑：`UserManager` 的 `rowKey="id"` **是对的**

后端 `list_users` 返回的是 `"id": r[0]` ⇒ `rowKey="id"` 与后端一致
⇒ **不是**缺陷 ⇒ 不改（避免制造无谓改动）。

### 1.3 ⭐⭐ 16 个 `FETCH_STATE_CONSUMERS` 逐个审计（脚本 `backend/zz8z_audit.py`）

结论：**全部消费点都接了失败信号，且字段归属正确** ——
`ChiefHome` / `EmployeesRoster` / `MessageDock` → `rosterError`；
`DocumentManager` → documents store 的 `error`（**简写**）；
`Role` / `Team` / `UserManager` → 各自局部 `loadError`；
`WorkforceView` / `OrchestrationPage` → `detailError` / `tasksErrorIsMine`。

⚠️ **审计脚本自己踩了两个坑**（都不是产品缺陷，但都差点让审计结论错）：

| 坑 | 症状 | 沉淀 |
|---|---|---|
| 判据**没剥注释** ⇒ 注释里的代码样例被数成真 `fetchPhase` 调用 | 差点去改产品的**注释** | §162（提取器必须自己剥注释） |
| 判据**只认 `error:` 不认简写** ⇒ `fetchPhase({ loading, error, count })` 被判成「没接失败信号」 | `DocumentManager.tsx` 差点被误报 | §145（提取器失明 = 判据失明） |

### 1.4 ⭐⭐⭐ 探针实测（**不是推演**）：管理台把独立数据源绑成一个失败单元

一次性探针 `frontend/tests/probeAdminBind.test.tsx`（收尾已删）：

| 探针 | 制造 | 实测结果 |
|---|---|---|
| 1 | `listRoles` **成功返回 2 个角色**，只让 `listPermissions` 失败 | 角色表里那 **2 行不见了**；界面显示「取不到这份数据 …… **权限清单端点 500**」 |
| 2 | `listUsers` **成功返回 1 个用户**，只让 `listRoles` 失败 | 用户表里**那一行不见了** |

⇒ 根因（源码即证）：

- `RoleManager.load()` = `Promise.all([listRoles(), listPermissions()])`
- `UserManager.loadAll()` = `Promise.all([listUsers(), listRoles(), listTeams()])`

⇒ **两个后果**：

1. ⭐⭐⭐ **可用的数据被绑到了不可用的数据上** ——
   管理员以为系统里一个角色/用户都没有（后端**永远**有 `admin`/`editor`/`viewer`）
   ⇒ 于是去**重建**角色/用户/重置密码；
2. ⭐⭐⭐ **失败原因指向错的对象** ——
   界面标题说的是「角色列表 / 用户列表」，真正的失败端点是
   `/admin/permissions` / `/admin/roles` ⇒ **排查被引错**。

### 1.5 ⭐ 排除另一个怀疑：审批中心与员工工作台**已经做对**

8-F 的 `approvalsForbidden` / `approvalsLoadError` **分域**、403≠500、
集合口径 `approvalsScope`、过期响应丢弃；`EmployeeWorkspace` 的 scope 认作用域 +
逐任务 `failedTaskIds` ⇒ 本批**不重复修**它们（只登记它们浏览器级零覆盖）。

---

## 2. 改了什么

### 2.1 前端（产品）—— **不动后端、不动 schema**

| 文件 | 改动 | 行尾 |
|---|---|---|
| `frontend/src/components/RoleManager.tsx` | `Promise.allSettled([listRoles(), listPermissions()])` **各自独立结算**；新增 `permissionsError`；权限矩阵失败时渲染 `data-testid="role-perm-matrix-error"` + `Alert`「权限清单取不到」；矩阵 `data-readonly` 与 `disabled` 均被 `permissionsError !== null` 强制 | **CRLF 保持 230/0** |
| `frontend/src/components/UserManager.tsx` | `Promise.allSettled([listUsers(), listRoles(), listTeams()])` **各自独立结算**；新增 `rolesError` / `teamsError`；表格上方渲染 `data-testid="user-admin-partial-error"`（`Alert` warning「部分清单取不到」，**逐条点名**角色/团队清单） | **CRLF 保持 284/0** |

⭐ **期望形态（由 agent 定，属实现细节而非方向分叉）**：

- 角色清单失败 ⇒ 角色表**照常显示** + 权限矩阵**只读**并说明取不到；
- 用户清单失败 ⇒ 用户表说取不到；
- 角色 / 团队清单失败 ⇒ 用户表**照常显示** + 表上方**局部**说明
  「角色清单取不到 / 团队清单取不到」。

### 2.2 后端

**零改动** —— 缺陷全在前端的失败结算方式 ⇒ 改后端只会掩盖前端的问题。

### 2.3 守卫

| 文件 | 条数 | 断言的性质（效果层，不是机制层） |
|---|---|---|
| `frontend/tests/adminIndependentSources.test.tsx`（新增） | **4** | ① 权限清单取不到 ⇒ 角色表**照常显示**两行且无「取不到」<br>② 权限清单取不到 ⇒ 矩阵**说明**取不到 + `data-readonly="true"` + 无可勾框<br>③ 角色清单取不到 ⇒ 用户表**照常显示**且无「取不到」<br>④ 团队清单取不到 ⇒ 只**局部**说明「团队清单取不到」 |
| `frontend/e2e/fetchState.spec.ts` | 7 → **10** | ① 浏览器级：权限清单取不到 ⇒ 角色表照常显示 + 矩阵只读并说明取不到<br>② 浏览器级：角色清单取不到 ⇒ 用户表照常显示 + 只局部说明<br>③ 浏览器级**正对照**：权限清单取得到 ⇒ 矩阵**不是**只读 |

---

## 3. 新纪律（AGENTS.md §131 补丁 + §168~§169）

| § | 纪律 | 由来 |
|---|---|---|
| **131（补丁）** | **空判据的第五种形态：被测对象整组不存在** —— 断言「矩阵里**没有可勾的**框」，而清单取不到时矩阵**根本不渲染框** ⇒ `querySelectorAll` 返回 **0 个** ⇒ 断言恒真 | 守卫② 初版写的是「勾选框都 disabled」⇒ **空断言**（0 个 input ⇒ 循环空跑 ⇒ 恒绿）⇒ 改用**一定会渲染**的肯定式信号 `data-readonly="true"` |
| **168** | ⭐⭐⭐ **独立的数据源不许绑成一个失败单元** —— 一个端点挂 ≠ 整张表都读不出来；**失败原因必须指向它自己** | Z1：`Promise.all` 把互不依赖的请求绑在一起 ⇒ **已经取到的那份数据也被丢掉**；且错误详情指向错的对象 ⇒ 排查被引错 |
| **169** | ⭐⭐ 「一条变异只打红一条用例」是**设计**出来的，不是**登记**出来的 —— 守卫的**失败端点必须错开** | 守卫③只让 `listRoles` 失败、守卫④只让 `listTeams` 失败 ⇒ 两个失败端点**完全不相交** ⇒ 逐文件 1:1 可达 |
| **170** | ⭐⭐⭐ 变异必须**恰好**破坏要证明的那条性质 —— 「全红」不是证据 | 手工变红自证的**第一版**把 `allSettled` 换成 `all` ⇒ 顺手改了**结果形状** ⇒ 所有源都被当成失败 ⇒ **连正对照都红** ⇒ 测到的是「组件整个坏了」；改成**只动落地条件**的忠实版后 **① 红 / ② 红 / ③ 绿** 精确命中 ⇒ 判据才有区分力 |

---

## 4. 变异

### 4.1 注册（4 条，**单行替换** ⇒ 绕开 CRLF 行尾风险）

| 标签 | 落点 | 打的是什么 |
|---|---|---|
| `[8-Z] 角色清单与权限清单又绑成一个失败单元` | `RoleManager` 的 `Promise.allSettled` → `Promise.all` | 「可用的数据不许被丢弃」 |
| `[8-Z] 权限矩阵不再说明取不到` | `{permissionsError ? (` → `{false ? (` | 「失败原因必须指向它自己 / 必须说出来」 |
| `[8-Z] 用户清单与角色团队清单又绑成一个失败单元` | `UserManager` 的 `allSettled` → `all` | 「可用的数据不许被丢弃」 |
| `[8-Z] 局部说明不再渲染` | `{rolesError \|\| teamsError ? (` → `{false ? (` | 「失败原因必须指向它自己」 |

### 4.2 ⭐⭐⭐ 改产品 ⇒ `--check-anchors` **当场抓到既有锚点漂移**

`[8-M] 前端系统角色的权限矩阵仍可勾` 的锚点写的是 `disabled=\{disabled\}`，
而 8-Z 把它改成 `disabled={disabled || permissionsError !== null}` ⇒ **命中 0 次**
⇒ 那条变异会**静默失效** ⇒ 按 8-E 纪律「属性搬家，锚点跟着搬」修好
（保留 `\1` 捕获组写法）⇒ 复跑 **986 / 986 恰好命中 1 次** ✅。

### 4.3 ⭐⭐⭐ 本批专属实跑（`--only='[8-Z]'`）

- 基线绿 + **4 / 4 变红**，exit=0；
- 第二轮带 `--timings-out` ⇒ 成本制品报告
  **「变红 4 条（其中点名用例 4 条）」** ⇒ 点名口径 **1:1**；
- 实测：基线 **14.8s** / 变异 **117.7s** / 每条 **29.43s** / 整轮 **2.2 分钟**。

⭐⭐ **必须如实说清的一点**：点名口径 1:1 **不等于**「一条变异只打红一条用例」。
实测里 `[8-Z] 角色清单与权限清单又绑成一个失败单元` 会**连带**打红同文件的守卫②
（同一个组件、同一次加载，`Promise.all` 一挂 ⇒ 角色表和「说明取不到」**两条性质同时**坏）
—— 这是**性质上的必然**，不是变异写歪了。
守卫③/④ 之间的**失败端点不相交**是本批**能控制**的部分，已做（§169）。

### 4.4 ⭐⭐⭐ 早先批次变异的**复验**（8-W 纪律的延续）

本批改了 `RoleManager.tsx` / `UserManager.tsx` ⇒ 按「**目标文件**落在本批改动清单里」圈定：

| 族 | 条数 | 结果 | 实测 |
|---|---|---|---|
| `[8-M]`（含 `RoleManager.tsx` 上 2 条） | **11** | ✅ **11/11 变红** | 263.83s（每条 23.99s） |
| `[8-T]`（含 `RoleManager.tsx` 上 1 条） | **29** | ✅ **29/29 变红** | 326.46s（每条 11.26s） |
| **合计** | **40** | ✅ **40 / 40 变红** | 590.3s ≈ 9.8 分钟 |

⇒ 证明「本批改过 `RoleManager.tsx`」之后，挂在它上面的**早先批次守卫仍然咬得住**。

---

## 5. 覆盖矩阵

| 项 | 值 |
|---|---|
| 受管文件 | 23 → **24** |
| 用例 | 260 → **264** |
| 挂载变异 | **264**（逐文件 1:1） |
| 新增登记 | `tests/adminIndependentSources.test.tsx` 4 条 ↔ 4 条 `[8-Z]` 变异 |
| 守卫 | `backend/tests/test_frontend_case_mutation_coverage_guard.py` → **9 passed** ✅ |

⭐ 补登脚本**自己核对了三件事**才落盘（**写入前**）：
① 现有 JSON 格式**往返字节一致**（写回不 churn 无关行）；
② 用例名用**判据同款正则**从测试文件里读出来**双向比对**（不靠手抄）；
③ 每条变异**在注册表里存在**且**挂在这个测试文件上**（「冲着它来」否则是谎称）。

---

## 6. 浏览器级

### 6.1 分片与实数（196 条 = 193 + 本批新增 3）

| 片 | spec | 后端/前端端口 | 结果 | 耗时 |
|---|---|---|---|---|
| 1 | shell / chatDegraded / taskflow / taskActionScope / pendingBanner | 19490/20490 | ✅ **32 passed**（32 条） | 2.4m |
| 2 | office / admin / dashboard / conversationLifecycle / hitl | 19491/20491 | ✅ **31 passed**（31 条） | 3.0m |
| 3 | documents / extensions / conversations / identity | 19492/20492 | ✅ **31 passed**（31 条） | 3.2m |
| 4 | fetchState / observability / workforce / workspace / chat / numberTruth | 19493/20493 | ✅ **32 passed** + 2 skipped（34 条） | 2.3m |
| 5 | drawerContract / entryOutcome / graph / approvals / permissionVisibility / rolePermissions | 19494/20494 | ✅ **30 passed** + 1 skipped（31 条） | 3.5m |
| 6 | promiseHonesty / actionBusAudit / countSemantics / dagCanvas / docs / permissions / conversationSearch / displayNames / sidebarCount / views | 19496/20496 | ✅ **37 passed**（37 条）（**换端口复跑**，见 §6.2） | 1.7m |

⭐ **本批新增的 3 条管理台降级用例都在片 4，且都一次绿**：

| 用例 | 断言的性质 |
|---|---|
| `fetchState.spec.ts:376` | 权限清单取不到 ⇒ 角色表**照常显示** + 矩阵**只读**并说明取不到 + 无可勾框 |
| `fetchState.spec.ts:424` | 角色清单取不到 ⇒ 用户表**照常显示** + **只局部**说明「角色清单取不到」 |
| `fetchState.spec.ts:454` | **正对照**：权限清单取得到 ⇒ 矩阵**不是**只读 |

⭐⭐ **为什么「矩阵只读」这条断言放在「创建角色」弹窗里**（而不是「编辑角色」）——
系统角色的矩阵**本来就** `disabled`（`editRole.is_system === true`）
⇒ 它的 `data-readonly` **恒为** `'true'`
⇒ 在那儿断言 = **空断言**（恒绿，任何回归都抓不到）
⇒ 只有**创建角色**弹窗（`disabled=false`）的 `data-readonly='true'` 才**只可能**来自
`permissionsError` ⇒ 判据才有区分力。

### 6.2 ⭐⭐⭐ 片 6 首跑的 31 红 ⇒ **同一个根因**：vite dev server 中途死了

首跑片 6：**6 passed / 31 failed**。31 条红**不是 31 个缺陷**，取证显示它们**共享一个根因**：

| 证据 | 内容 |
|---|---|
| 红因（逐条） | `page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:20495/`（**前端**端口） |
| 红因（接口侧） | `apiRequestContext.post: connect ECONNREFUSED ::1:20495` / `apiRequestContext.delete: read ECONNRESET` |
| 时序 | 前 **6** 条绿（1.7m）⇒ 之后**连续 31** 条红 ⇒ vite 进程在片中途**不再接连接** |
| vite 日志 | **没有任何崩溃栈** ⇒ 不是异常退出，是**被系统挤死**（内存） |
| 本机内存 | 片 6 跑完后空闲仅 **518MB**（`webstorm64` 2.9GB + MiniMax Code 2.4GB + WSL 773MB）⇒ 与 8-Y 片 5 的同款故障（当时也是 vite 中途挂） |

⇒ **处置**：换一对**新端口**（19496/20496）**单独复跑整个片 6**
⇒ 复跑结果 **37 passed + 0 skipped + 0 failed** ⇒ **全绿**
⇒ 判为**环境问题**，**不是产品缺陷**（本批产品改动只碰了 `RoleManager` / `UserManager`，
而片 6 里**没有任何一条**用例碰这两个组件）。

### 6.3 ⭐⭐⭐ 手工变红自证（浏览器级用例**不在**变异脚本覆盖内）

浏览器级 spec **不在**变异注册表覆盖内（变异跑器只驱动 vitest / pytest）
⇒ 「这 3 条新用例能不能真的红」必须**手工证明**：

- 把缺陷 Z1 **放回**（`RoleManager` / `UserManager` 的 `Promise.allSettled` → `Promise.all`，
  **字节级**单行替换）⇒ 只跑这 3 条（`-g 管理台`）；
- 期望：① **红**、② **红**、③ **绿**（③ 是正对照，Z1 不影响它）；
- 跑完按**内存里的字节快照**还原两个文件，并校验 **byte-identical**。

⇒ 实测结果见 §6.4。

### 6.4 ⭐ 手工变红自证的结论

**忠实版变异**（只改**落地条件**，**不动结果形状**）实测：

| 用例 | 期望 | 实测 | 红因（摘自 playwright 现场） |
|---|---|---|---|
| ① 权限清单取不到 ⇒ 角色表照常显示 | 红 | **红** | 角色表被清空 ⇒ 「可用的数据被丢弃」 |
| ② 角色清单取不到 ⇒ 用户表照常显示 | 红 | **红** | `角色清单一挂, 用户表里的 admin 就消失了 ⇒ 可用的数据被丢弃了` |
| ③ **正对照**：权限清单取得到 ⇒ 矩阵**不是**只读 | 绿 | **绿** | — |

⇒ 合计 **2 failed / 1 passed** ⇒ **精确命中期望**
⇒ 两个文件按**内存里的字节快照**还原 ⇒ `byte-identical: True` ✅
⇒ 残留体检：两个文件的**健康形态**在位、**CRLF 保持** ⇒ ✅

⭐⭐⭐ **第一版（不忠实）变异也是"3 条全红"，但它什么都不能证明** ——
`Promise.all` 顺手改了**结果形状**（`rolesRes` 从 `{status, value}` 变成裸数组）
⇒ `.status` 恒 `undefined` ⇒ **所有**源都被当成失败 ⇒ **连正对照都红**
⇒ 测到的是「组件整个坏了」，**不是**「这条性质坏了」
⇒ 详见 AGENTS.md **§170**（变异必须**恰好**破坏要证明的那条性质）。

### 6.5 ⭐⭐⭐ 浏览器级**最终态**（逐片数，退出码不作为证据）

| 片 | 结果 | 判定 |
|---|---|---|
| 1 | 32 passed + 0 skipped + 0 failed | ✅ |
| 2 | 31 passed + 0 skipped + 0 failed | ✅ |
| 3 | 31 passed + 0 skipped + 0 failed | ✅ |
| 4 | 32 passed + 2 skipped + 0 failed | ✅ |
| 5 | 30 passed + 1 skipped + 0 failed | ✅ |
| 6 | 37 passed + 0 skipped + 0 failed | ✅ |
| **合计** | **193 passed / 3 skipped / 0 failed**（196 条） | ✅ |

⭐ 与 8-Y 的口径互证：8-Y = **193 条 / 190 passed / 3 skipped**；
8-Z = **196 条 / 193 passed / 3 skipped**
⇒ **+3 条**（本批新增的 3 条管理台降级）
⇒ **两个独立口径（分片表条数 vs 逐片实数）对得上**。

⭐ 3 条 skipped = **检索链路本机不可用**
（bge-m3 权重缺失 + BM25 索引不存在 ⇒ 后端永不下发 `sources`）⇒ 按设计 skip，
与 8-Y 的 3 条**同因**、**同数**。

---

## 7. 已知边界 / 欠账登记

| 欠账 | 为什么本批不做 |
|---|---|
| `workspace` / `approvals` / `docs` / `graph` / `dashboard` / `orchestration` 六个视图的浏览器级「取不到」覆盖 | 属**别的族**（本批只补 `admin`）；8-F 已把审批中心与员工工作台的**语义**做对（403≠500、分域、集合口径、过期响应丢弃）⇒ 不重复 |
| **`TraceRail` 的 `sources.length > 0 &&`** ⇒ 引用来源条静默消失 | 属 **chat 族**；且**本机测不了**（bge-m3 权重缺失 + BM25 索引不存在 ⇒ 后端永不下发 `sources`）⇒ 已登记进 `FETCH_STATE_LENGTH_GATED_FILES` 的理由（**登记 ≠ 修**） |
| **多进程部署的并发租约**（DB 级） | 8-X 已确认不动 schema（8-Z 沿用该边界） |
| **两个抽屉并入全局 drawer store（D6）** / **GraphView 节点详情改内联面板** | 问卷第 4 问：两项大改造继续欠账 |
| **FAB 角标把「取不到」显示成 0** | 属通知/拓展族，本批不动 |
| **覆盖矩阵存量欠账** | 问卷第 3 问：只补本批动的守卫文件；存量 **560 条**（43 文件挂载变异 = 0，共 334 条）继续按族补 |

---

## 8. 收官数字

| 项 | 8-Z 收官值 | 8-Y 收官值 | 增量与口径 |
|---|---|---|---|
| 后端全量 pytest | **3374 passed / 0 failed / 5 skipped**（1171.86s） | 3374 / 0 / 5 | **+0** —— 本批**没有新增后端守卫**（后端只改了覆盖矩阵 JSON 与变异脚本 ⇒ 都不是 pytest 用例）⇒ 口径自洽 |
| 前端全量 vitest | **87 文件 / 830 passed / 0 failed**（148.42s） | 86 / 826 | **+1 文件 / +4 条**（`adminIndependentSources.test.tsx` 4 条）⇒ 与 8-Y 的 86/826 **+4** 对得上 |
| `tsc --noEmit`（产品码） | **EXIT=0** | EXIT=0 | 同 |
| `tsc -p tsconfig.tests.json --noEmit`（tests + e2e） | **EXIT=0** | EXIT=0 | 含本批新增的 `adminIndependentSources.test.tsx` + 改过的 `fetchState.spec.ts` |
| ruff | **All checks passed!**（`app/ tests/`，Makefile:163 的门禁口径） | 同 | ⭐ 口径必须是 `app/ tests/`：`ruff check .` 会把**门禁外**的存量目录算进来 ⇒ 那不是回归 |
| 浏览器级 | **193 passed / 3 skipped / 0 failed**（196 条 = 193 + 本批新增 3） | 190 / 3 / 193 | **+3 条**（本批新增的 3 条管理台降级）⇒ 与 8-Y 的 +2 条**互证口径一致** |
| 变异注册表 | **986 条**，锚点 **986/986 恰好命中 1 次** | 982 | 982 **+4**（4 条 `[8-Z]`）= **986** |
| 变异实跑取证 | ① 本批专属 **4 条** ⇒ **4/4 变红**（基线 14.787s / 变异 117.712s）<br>② 早先批次复验 `[8-M]` **11** + `[8-T]` **29** = **40 条** ⇒ **40/40 变红**（263.83s + 326.462s） | ① 21 条 ② 105 条 | ⭐ 两行**口径不同**（① 是本批新增，② 是早先批次复验）⇒ **不相加** |
| 覆盖矩阵 | **24 受管文件 / 264 用例 / 264 挂载变异**（逐文件 1:1） | 23 / 260 / 260 | **+1 文件 / +4 用例**（`adminIndependentSources.test.tsx` 4 条 ↔ 4 条 `[8-Z]` 变异） |
| CI 预算 | `@budget entries: 986`；`ci_timeout_budget.py check` ✅ **自洽** | 982 | 实测口径最慢片 **231 分钟** ≤ 平台上限 360 ⇒ 装得下（模型口径 446 > 360 ⇒ 按平台上限截断） |

---

## 9. 附录

### 9.1 本批改动清单（工作区，**未提交、未推送**）

| 类型 | 文件 | 改动 |
|---|---|---|
| 产品 | `frontend/src/components/RoleManager.tsx` | `allSettled` + `permissionsError` + 矩阵只读/说明（**CRLF 保持**） |
| 产品 | `frontend/src/components/UserManager.tsx` | `allSettled` + `rolesError`/`teamsError` + 局部说明（**CRLF 保持**） |
| 守卫 | `frontend/tests/adminIndependentSources.test.tsx`（新增） | **4** 条（失败端点**刻意不相交**） |
| 守卫 | `frontend/e2e/fetchState.spec.ts` | 7 → **10**（新增 3 条管理台降级） |
| 注册表 | `backend/scripts/dev/verify_e2e_catches_regressions.py` | 追加 **4** 条 `[8-Z]` 变异；`[8-M]` 锚点跟着 `disabled` 属性搬家 |
| 数据 | `backend/tests/data/frontend_case_coverage.json` | 23 → **24** 受管文件 / 260 → **264** 条用例 |
| 文档 | `AGENTS.md` | §131 补「第五种空判据形态」+ 新增 §168 / §169 / §170 |
| 文档 | `CHANGELOG.md` | 新增 8-Z 节 |
| 文档 | `.github/workflows/ci.yml` | `@budget entries: 982 → 986` + 8-Z 诚实账目块（**CRLF 保持**） |

### 9.2 ⭐ 本批**没有**做的事（如实记账）

| 没做 | 为什么 |
|---|---|
| **后端零改动** | 缺陷全在前端的失败结算方式 ⇒ 改后端只会掩盖前端的问题 |
| **不动 schema** | 问卷第 2 问（自动选中推荐项） |
| **覆盖矩阵存量不补** | 问卷第 3 问：只补本批动的守卫文件；存量 **560 条**继续按族补 |
| **D6 两个抽屉并入 / GraphView 内联面板** | 问卷第 4 问：两项大改造都继续欠账 |
| **没有新增 `docs`/`graph`/`dashboard`/`orchestration` 的浏览器级降级用例** | 属别的族；本批把 `admin` 这一族的「取不到」补齐即止 |
| **没有为浏览器级用例做变异登记** | 浏览器级**不在**变异脚本覆盖内 ⇒ 改用**手工变红自证**（见 §6） |

### 9.3 ⭐ 本批**踩到并沉淀**的坑（都不是产品 bug，但都差点被当成产品 bug）

| 坑 | 差点怎样 | 沉淀 |
|---|---|---|
| 审计脚本**没剥注释** ⇒ 注释里的代码样例被数成真调用 | 逼着人去改产品的**注释** | §162 |
| 审计脚本**只认 `error:` 不认简写** | `DocumentManager` 差点被误报成「没接失败信号」 | §145 |
| 覆盖矩阵补登脚本**f-string 里带反斜杠** ⇒ `SyntaxError` | 矩阵**没被写入** ⇒ 新守卫文件不在矩阵里 ⇒ **静默缺口** | 先算差集再写 + 写入前自检 |
| 守卫②的「勾选框都 disabled」是**空断言** | 权限清单挂了 ⇒ **根本没有勾选框** ⇒ 0 个 input ⇒ 循环空跑 ⇒ **恒绿** | §131 第五形态（改用 `data-readonly`） |
| 浏览器级若断言**「编辑角色」弹窗的 `data-readonly`** | 系统角色本来就 `disabled` ⇒ 该属性恒为 `'true'` ⇒ **空断言** | 只读性断言放**「创建角色」**弹窗（那里 `disabled=false`） |
| 改产品让 `[8-M]` 的锚点**漂移** | 那条变异会**静默失效** | 改产品后必跑 `--check-anchors`（§146 / §150） |
| `ruff check .` vs 门禁口径 `app/ tests/` | 差点把**门禁外**的 25 个存量错当成回归 | 两个口径不能互相顶替 |
| 手工变红自证的**第一版变异不忠实**（`allSettled`→`all` 顺手改了**结果形状**） | 「3 条全红」看起来很有力，实际测的是「组件整个坏了」⇒ **什么都不能证明** | §170（变异必须**恰好**破坏要证明的那条性质；正对照是区分器） |
| 浏览器级若断言**「编辑角色」弹窗**的 `data-readonly` | 系统角色本来就 `disabled` ⇒ 该属性恒为 `'true'` ⇒ **空断言** | 只读性断言放**「创建角色」**弹窗（那里 `disabled=false`） |

### 9.4 收尾清理

| 类别 | 数量 | 说明 |
|---|---|---|
| `backend/zz8z_*` 临时产物（脚本 + 日志 + 成本制品） | **32** | 本批的一次性脚本与日志（矩阵补登 / 文档补丁 / 分片跑器 / 复验 / 变红自证 / 收尾脚本）+ 成本制品 JSON |
| `backend/zz8z_browser/` 分片日志目录 | **1** | 6 片首跑日志 + 片 6 换端口复跑日志 |
| `frontend/tests/probeAdminBind.test.tsx` | **0** | ⭐ **一次性探针**（Z1 取证用的 2 条）⇒ **已删** ⇒ 复跑 vitest 确认 **87 文件 / 830 条**（首跑是 88 / 832 ⇒ 多出的 1 文件 / 2 条正是它 ⇒ **探针没删 = 收尾没做完**） |
| `frontend/e2e/.backend.log` / `.auth-state.json` | **2** | 浏览器级跑出来的隔离后端日志与登录态 |
| `frontend/test-results/` | **1** | Playwright 失败现场（片 6 首跑 + 变红自证的失败截图/trace） |

⚠️ **故意保留**：`frontend/e2e/.retrieval-probe.json` ——
删了会让下次 e2e **重新探 bge-m3 权重** ⇒ 本机泄漏永久占 ~450MB 且杀不掉的进程。

**残留体检（收尾的收尾）**：

| 检查 | 结果 |
|---|---|
| 全仓 `zz8z_*`（排除 node_modules 与 .git） | ✅ **0** |
| 全仓 `probeAdminBind*`（一次性探针） | ✅ **0** |
| 变异标记残留（`变异` / `MUTANT` / `__mut`，扫本批改过的产品/守卫文件） | ✅ **0** |
| 锚点漂移 `--check-anchors` | ✅ **986 / 986 恰好命中 1 次** |
| 覆盖矩阵守卫 | ✅ **9 passed** |
| CI 预算守卫 | ✅ 自洽（`entries` 986 = AST 实数 986） |

### 9.5 ⚠️ 本批的问卷答案是**自动选中**的，不是用户确认

问卷 4 问全部 **60 秒超时 ⇒ 自动选中推荐项**：

| # | 问题 | 自动选中的推荐项 |
|---|---|---|
| 1 | 主攻哪一族 | 员工工作台 + 管理台 + 审批中心（依据：实测 14 个视图中 7 个的「取不到」语义浏览器级零覆盖） |
| 2 | 改动边界 | 前端 + e2e + 后端端点可改，**不动 schema** |
| 3 | 覆盖矩阵范围 | 只补本批动的守卫文件，存量 560 条继续欠账 |
| 4 | D6 两个抽屉并入 / GraphView 内联面板 | 两项**都不做**，继续欠账 |

⇒ **非用户确认，用户随时可改**；改动只在工作区，**未提交、未推送**。
