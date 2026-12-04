# 浏览器级模块审计 · 批次 8-Y —— 主管 · 首页与员工名册族（2026-11-01）

> 主题：**主管 · 首页（`chief`）+ 员工名册（`employees`）**
> 一句话：**沉默的失败比说错话更坏** —— 名册接口一挂，主管首页把整块「团队」**藏掉**，
> 页面上既没有「取不到」也没有「没有」。

---

## 0. 为什么是这一族

- 8-X 盯**任务/审批动作族**，8-W 盯**抽屉家族**，8-V 盯**会话生命周期**；
  8-Y 盯**主管 · 首页 + 员工名册** —— 这是「进门第一眼」与「人都在哪」两件事的承重墙。
- ⭐⭐⭐ 这一族最刺眼的问题不是某个卡片坏了，而是**失败在两个消费点有两种样子**：
  名册页会明说「取不到」，主管首页却把整块藏掉。
- ⚠️ 本批问卷为 **60 秒超时自动选中推荐项** ⇒ **非用户确认**，用户随时可改；
  改动只在工作区，**未提交、未推送**。

---

## 1. 事实层（逐条复核，不靠推演）

### 1.1 覆盖面盘点

| 视图 | 浏览器级覆盖（8-Y 之前） | 降级覆盖 |
|---|---|---|
| `chief`（主管 · 首页） | ⚠️ **只有结构性**：`shell.spec.ts` 断言区块在不在、点击能不能走通 | ❌ **零** |
| `employees`（员工名册） | ✅ `fetchState.spec.ts` 有名册取不到/真的没有两向 | ✅ 8-T 已做对 |
| `office`（虚拟办公室） | ✅ 12 条，含 `unknown ≠ idle` | ✅ 8-T 已做对 |
| `workspace`（员工工作台） | ✅ 5 条 | ✅ 8-T 已做对 |

⇒ 事实层的第一条结论：**`chief` 是本族唯一的降级盲区**。

### 1.2 三处权威互相印证的 D6

| 出处 | 原话 |
|---|---|
| `stores/profile.ts`（数据的 owner） | 「失败语义（D6）: 取不到就**保持未加载态**, **不回退任何本地文案**」 |
| `api/profile.ts` | 「本文件**不得**加任何兜底常量：取不到就是不显示（D6）」 |
| `ChatWindow.tsx`（同款数据的另一个消费点） | 「刻意**不**给 title/description 兜底: 那是领域文案, 兜底值会在换域后继续说旧领域的话」 |

⇒ 结论：**chat 侧不兜底，chief 侧兜底** ⇒ 同一份 profile store，两个消费点两种口径。

### 1.3 探针实测（不是推演）

一次性探针 `tests/probeChiefDegrade.test.tsx`（收尾已清理）渲染真实组件、喂真的失败、看真的 DOM：

| 探针 | 观测到的事实 |
|---|---|
| 探针 1 · 名册取不到 | 页面全文**既无「取不到」也无「没有」**；「团队」这一节**整块消失** ⇒ **沉默的失败** |
| 探针 2 · profile 取不到 | hero 显示**本地硬编码兜底**「您好，我是主管」+「团队的主管：…派单/咨询/综合作答」 |
| 探针 3 · 一切正常 | 后端话术原样显示 ✅；团队区与能力条都在 ✅ |

### 1.4 全仓「隐式空态」分布（判据可落地性）

用 `{X.length > 0 && (` 实测全仓：**12 处 / 9 个文件**（`ChatWindow` 1、`ChiefHome` 2、
`DocumentPermissionModal` 2、`EmployeeActivityBar` 1、`EmployeesRoster` 1、`GraphView` 1、
`OfficeEmployeeDrawer` 2、`ThinkingProcess` 1、`TraceRail` 1）
⇒ **量级足够小** ⇒ 判据可以「凡出现即要求登记」，不必放宽。

---

## 2. 改了什么

### 2.1 前端（产品）

| # | 位置 | 改动 |
|---|---|---|
| **Y1** | `components/ChiefHome.tsx` | 团队速览改走共享判定 `fetchPhase({loading, error: rosterError, count})` + 共享呈现 `FetchNotice`：<br>· 取不到 ⇒ 明说「取不到」+ 错误详情 + **重试**；<br>· **真的没有** ⇒ 什么都不渲染（真的没员工时「没有团队可看」是事实，不是谎） |
| **Y2** | `components/ChiefHome.tsx` | hero 的 `description` **不再兜底**（取不到就不渲染）；标题的兜底收敛为**角色名**「主管」<br>⇒ 删掉的是**能力宣称**（接口挂了还在说能派单/咨询/综合作答 ⇒ 界面许诺做不到的事）<br>⇒ 且能力条已列同样三条 ⇒ 那本来就是**第二份重复宣称** |
| **Y3** | `components/fetchState.ts` | ① `ChiefHome` 登记为消费点（`kind: 'error'`）<br>② 新增 `FETCH_STATE_LENGTH_GATED_FILES` 登记表（**记处数** + 必填理由）——「反隐式空态」规则的**单一真相源** |

### 2.2 后端

**无改动** —— 本批的缺陷全在前端与守卫侧。

`backend/app/api/tasks.py::list_employees` 复核后判定**已合规**：
`work_state` 的 `unknown ≠ idle`（判据不可信时给 unknown）、`duties` 与 `capabilities` 分开、
按 `employee_id` 稳定排序 ⇒ 本批**不制造**无谓的后端改动。

### 2.3 守卫（本批自己的**测试**也改了）

| 文件 | 动作 | 条数 |
|---|---|---|
| `frontend/tests/chiefHome.test.tsx` | **改写 1 条 + 新增 6 条** | 9 → **15** |
| `frontend/tests/fetchState.test.tsx` | **新增 6 条**（含 3 条反向自检） | 17 → **23** |
| `frontend/e2e/fetchState.spec.ts` | **新增 2 条浏览器级**（chief 降级 + chief 话术兜底） | 5 → **7** |
| `frontend/e2e/shell.spec.ts` | **改 1 条注释**（它把缺陷写成了契约） | — |
| `frontend/e2e/sidebarCount.spec.ts` | ⭐ **Y4：改 1 条用例**（G-7 自己造基线会话 ⇒ 前置自足） | 条数不变 |

⭐⭐⭐ **「守卫锁住缺陷」的两处，本批都改了**：

1. `chiefHome.test.tsx` 原文第 6 条纪律写的是「欢迎语缺失 → **本地兜底文案**,
   仍然亮明主管身份」，对应用例还断言 hero 里有「主管」
   ⇒ 它锁住了 Y2 ⇒ **保留意图**（仍亮明主管身份）、**换掉机制**（本地领域话术兜底）。
2. `shell.spec.ts` 的注释「团队速览是**数据驱动**的: 名册没到时不渲染, 到了就渲染」
   ⇒ 把 Y1 也写成了契约 ⇒ 已改写。

---

## 3. 新纪律（AGENTS.md §161~§167）

| § | 纪律 | 由来 |
|---|---|---|
| 161 | 反向守卫只认**显式**空态 ⇒ **隐式**空态它完全看不见 | 判据的覆盖面 = 它能识别的「形态」清单 |
| 162 | 注释里的**代码样例**会被判据当成真代码 ⇒ 假红 | 我自己在注释里贴了旧写法 ⇒ 判据数成「3 处」 |
| 163 | 守卫可以**锁住缺陷** | 两条守卫/注释把 Y1/Y2 写成了契约 |
| 164 | 同一份数据的两个消费点可以有两种口径 | 名册页读了 `rosterError`，主管首页没读 |
| 165 | 失败态要从**接口**制造，不从 store 里塞 | `setState({rosterError})` 被组件自己的拉取清掉 |
| 166 | 登记表要记「**处数**」，不能只记文件 | 只记文件 ⇒ 改回旧写法（2 处）守卫照样绿 |

---

## 4. 守卫（新增 **14** 条 + 改写 1 条守卫 + 改写 1 条注释 + **改写 1 条 e2e 用例**）

| 文件 | 条数 | 性质 |
|---|---|---|
| `frontend/tests/chiefHome.test.tsx` | **15**（9 → 15，+6，其中 1 条是**改写**） | 降级语义 5 / 身份与话术 2 / 跳转与原子性 3 / 既有 5 |
| `frontend/tests/fetchState.test.tsx` | **23**（17 → 23，+6） | 反隐式空态 3 + 反向自检 3 + 既有 17 |
| `frontend/e2e/fetchState.spec.ts` | **7**（5 → 7，+2） | 浏览器级：chief 团队速览降级 / chief 话术兜底 |
| `frontend/e2e/shell.spec.ts` | 条数不变 | **改写 1 条注释**（它把缺陷写成了契约） |

⭐⭐ **判据的两处加固**：

- ① `sourceMap()` **剥注释** —— 否则注释里的代码样例被当真代码 ⇒ 假红
  （8-Y 实测踩到：我在 `ChiefHome.tsx` 的注释里贴了旧写法，判据当场把它数成一处）。
- ② 长度门控的**提取器自己**剥注释（不依赖调用方传进来的文本已经剥过）
  ⇒ 否则「喂一份带注释的坏数据」就能证明判据失明。

---

## 5. 变异

- 注册表 **961 → 982**（21 条：15 条 `chiefHome` + 6 条反隐式空态判据）。
- ⭐⭐⭐ 其中 **3 条打的是判据自己**（「判据失明」类）：
  隐式空态判据失明 / 处数判据不再报出不一致 / 提取器不再剥注释
  —— 唯一能证明它们看得见的办法，就是让它们看不见一次。

### 5.1 逐条实跑取证

| 项 | 值 |
|---|---|
| 条目 | **21** |
| 基线 | 20.2 秒（2 个用例文件） |
| 变异 | 296.2 秒 |
| 每条 | 14.10 秒 |
| 整轮 | **5.3 分钟** |
| 结果 | **21 / 21 变红** ✅（点名用例 21 条） |

### 5.2 ⭐⭐⭐ 早先批次的变异**复验**（8-W 纪律的延续）

本批改了 4 个文件 ⇒ 按「**目标文件**落在本批改动清单里」圈复验范围：

| 文件 | 本批改动性质 | 复验 |
|---|---|---|
| `frontend/src/components/fetchState.ts` | **行为**（新增两张表 + 新增一条消费点登记） | ✅ 跑 `[8-T]` 族（超集） |
| `frontend/tests/fetchState.test.tsx` | **行为**（新增 6 条用例 + 新判据 + 剥注释） | ✅ 同上 |
| `backend/tests/data/frontend_case_coverage.json` | **行为**（矩阵扩到 23 文件 / 260 用例） | ✅ 跑 `[w1]` 族 |
| `backend/scripts/dev/verify_e2e_catches_regressions.py` | **仅在清单字面量内追加 21 个元组**（一次结构性 edit） | ⭐ **按构造不受影响** ⇒ 不逐条复验，理由见下 |

⭐ **为什么「只加清单条目」可以不逐条复验**（不是免检，是**有据**）：

1. 本批对脚本的改动是**一次** `edit`：把 21 个元组插在 `BEHAVIOR_MUTATIONS` 字面量的收尾 `]` 之前
   ⇒ **结构上**落在清单内部，脚本的**任何函数体都未被触碰**；
2. 那 86 条挂在脚本上的变异，打的都是它的**判定函数**（结论段 / 用例抽取 / 分片 / 成本制品 /
   兜底还原 …）⇒ 函数体未变 ⇒ 它们的「能红」性质**按构造不变**；
3. `--check-anchors` **982 / 982 锚点恰好命中 1 次** ⇒ **无锚点漂移**
   （锚点漂移才是「静默跳过」的来源）；
4. 与清单**内容**有关的家族（`[w2]` 注册表自检 / 分片 / 成本制品）**仍然跑了** ——
   分片的条数分配确实随 +21 条而变 ⇒ 那一族必须复验，不能靠构造推论。

### 5.3 ⭐⭐⭐ 三族**实跑**复验结果（不是推断）

按 8-W 纪律圈定的范围（本批改的 4 个文件上共挂 **105** 条早先批次变异）逐族实跑：

| 族 | 条目 | 基线 | 变异耗时 | 每条 | 整轮 | 结果 |
|---|---|---|---|---|---|---|
| `[8-T]` | **29** | 22.5s | 364.5s | 12.57s | 6.4 分钟 | ✅ **29 / 29 变红**（exit=0） |
| `[w1]` | **42** | 21.9s | 587.9s | 14.00s | 10.2 分钟 | ✅ **42 / 42 变红**（exit=0） |
| `[w2]` | **34** | 36.4s | 341.9s | 10.06s | 6.3 分钟 | ✅ **34 / 34 变红**（exit=0） |
| **合计** | **105** | — | **1294.3s** | — | **22.9 分钟** | ✅ **105 / 105 变红** |

- `[8-T]` 是**超集**：它含 `[8-T]` + 与 `fetchState` 家族同源的条目 ⇒ 取超集也算数。
- `[w1]` 覆盖**覆盖矩阵守卫 / 用例抽取 / 插件 / 合并 / 归一化 / 选择器** ——
  它挂的正是本批改过的 `backend/tests/data/frontend_case_coverage.json` ⇒ **必须实跑**。
- `[w2]` 覆盖**注册表自检 / 分片解析 / 结论段 / CI 闸门 / 兜底还原 / 成本制品** ——
  分片的条数分配确实随 +21 条而变 ⇒ 那一族必须实跑，不能靠构造推论。
- ⚠️ 三族都是**子集**结论，不代表全量 982 条。

### 5.4 收尾体检（变异跑完 ⇒ 工作区必须干净）

| 检查 | 口径 | 结果 |
|---|---|---|
| 锚点漂移 | `--check-anchors` 要求每条**恰好命中 1 次** | ✅ **982 / 982** |
| 变异标记残留 | 扫 5 个本批改过的产品/守卫文件里的 `变异` / `MUTANT` / `__mut` | ✅ **0 处** |
| 结论段可信 | 只认「N 条守卫都证明了自己能红」，不认退出码 | ✅ 三族结论段各自点名 **29 / 42 / 34** 条 |

---

## 6. 浏览器级

### 6.1 分片与实数（193 条 = 191 + 本批新增 2）

| 片 | spec | 后端/前端端口 | 结果 | 耗时 |
|---|---|---|---|---|
| 1 | shell / chatDegraded / taskflow / taskActionScope / pendingBanner | 19380 / 20380 | ✅ **32 passed** | 2.9m |
| 2 | office / admin / dashboard / conversationLifecycle / hitl | 19381 / 20381 | ✅ **31 passed** | 3.3m |
| 3 | documents / extensions / conversations / identity | 19382 / 20382 | ✅ **31 passed** | 3.4m |
| 4 | **fetchState** / observability / workforce / workspace / chat / numberTruth | 19383 / 20383 | ✅ **29 passed + 2 skipped**（31 条） | 2.5m |
| 5 | drawerContract / entryOutcome / graph / approvals / permissionVisibility / rolePermissions | 19384 / 20384 | ⚠️ **28 passed + 1 skipped + 2 failed**（31 条）⇒ 见 §6.2 | 3.8m |
| 6 | promiseHonesty / actionBusAudit / countSemantics / dagCanvas / docs / permissions / conversationSearch / displayNames / sidebarCount / views | 19385 / 20385 | ⚠️ **36 passed + 1 failed**（37 条）⇒ 见 §6.3 | 4.5m |

⭐ **本批新增的 2 条 chief 降级用例都在片 4，且都绿**：
`fetchState.spec.ts:312`（团队速览取不到 ⇒ 说「取不到」+ 团队区必须在 + 不许渲染成员卡）
与 `fetchState.spec.ts:347`（领域文案取不到 ⇒ 不许本地兜底能力宣称）。

### 6.2 片 5 的 2 红 ⇒ **环境**（vite dev server 中途挂了）

| 用例 | 红因 |
|---|---|
| `rolePermissions.spec.ts:81` | `page.evaluate: TypeError: Failed to fetch`（`roles.ts:129` 的 `createRole` 发出请求时前端服务已死） |
| `rolePermissions.spec.ts:114` | `page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:20384/` |

⇒ **两条红是同一个根因**：片 5 后段 vite dev server 不再接连接（与 8-X 记过的片 4 同款环境故障）。
⇒ **取证**：换一对新端口（19390 / 20390）单独复跑 `rolePermissions.spec.ts` + `sidebarCount.spec.ts`
⇒ **rolePermissions 那 2 条转绿** ✅ ⇒ 判为**环境问题**，不是产品缺陷。

### 6.3 ⭐⭐⭐ 片 6 的 1 红 ⇒ **真缺陷，但红的是「守卫」不是「产品」**

用例：`sidebarCount.spec.ts:214`（G-7 · 新建会话草稿 → 改名落库后计数不能掉回原值）
红因：`左栏没有「我的会话」分组标题` —— 读计数的那一步就断了，**还没走到任何断言**。

**差分实验把根因钉死**：

| 实验 | 结果 | 排除了什么 |
|---|---|---|
| 换端口复跑**整个 spec 文件** | **仍红**（同一个红因） | 不是端口、不是环境、不是 vite |
| 查产品实现 `Sidebar.tsx` | antd `Conversations` 的 `groupable` **没有会话项就不渲染分组标题** | — |
| 查隔离后端 | 全新临时 SQLite ⇒ **admin 名下初始 0 条会话** | 不是"数据没造够" |
| 查 8-X 的分片顺序（`zz8x_browser/shard_1.log`） | 8-X = `shell → **sidebarCount** → taskActionScope → taskflow → views` ⇒ **sidebarCount 在片 1**；8-Y 我把它挪到**片 6** | ⭐ **不是产品回归，是分片表变更暴露出的顺序依赖** |
| 查产品计数逻辑 | `mineCount = serverMineCount + draftCount`，草稿落库后 `clearDraftFlag` 清标记 ⇒ 净 0 ⇒ **产品是对的** | — |

⇒ **结论**：这条用例的**前置条件不自足** —— 它依赖"同分片前面的 spec 留下了至少一条会话"
⇒ 换一张分片表就会红。8-X 绿是因为它排在片 1、前面有壳用例的残留。

**处置（修守卫，不动产品）**：`sidebarCount.spec.ts` 的 G-7 现在**自己造一条基线会话**当读数的前置，
用完在 `finally` 里删掉 ⇒ 与分片表无关 ⇒ 单跑也能绿。

### 6.4 ⭐⭐ 修复后的**手工变红自证**（浏览器级用例不在变异脚本覆盖内）

浏览器级用例不在变异注册表里（变异脚本跑不了 Playwright spec）⇒ 按 8-X 的口径走**手工变红自证**：

1. 临时把 `Sidebar.tsx` 的 `mineCount = serverMineCount + draftCount` 改成 `serverMineCount`
   （**去掉草稿计数** ⇒ 草稿不再 +1）⇒ 用例必须红；
2. 跑 `sidebarCount.spec.ts -g "G-7"` ⇒ 记录红因；
3. **按字节还原** `Sidebar.tsx`（它是 CRLF ⇒ `write_text` 会把整文件翻成 CRLF ⇒ 只用 `read_bytes`/`write_bytes`）
   ⇒ 还原后**校验字节完全一致**。

**自证结果（实跑）**：

| 项 | 值 |
|---|---|
| 锚点命中 | `const mineCount = serverMineCount !== undefined\r\n    ? serverMineCount + draftCount` ⇒ **恰好 1 次** |
| 变异后 | **exit=1 / 1 failed** ✅ |
| 红因 | `expect(received).toBe(expected)` ⇒ **Expected: 2, Received: 1**（草稿没被计入）<br>⇒ 红在**正确的断言**上，**不是**又红在「没有分组标题」⇒ 前置已自足 + 用例真的咬得住 |
| 还原 | `Sidebar.tsx` **按字节还原** ⇒ `restore verified` ✅ |

### 6.5 ⭐⭐⭐ 浏览器级**最终态**（逐片数，退出码不作为证据）

| 片 | 首跑 | 复跑 | 最终 |
|---|---|---|---|
| 1 | 32 passed | — | ✅ 32 |
| 2 | 31 passed | — | ✅ 31 |
| 3 | 31 passed | — | ✅ 31 |
| 4 | 29 passed + 2 skipped | — | ✅ 29 + 2 skip |
| 5 | 28 passed + 1 skipped + **2 failed** | 换端口复跑 `rolePermissions` ⇒ **3 passed** | ✅ 28 + 1 skip（2 条环境红已转绿） |
| 6 | 36 passed + **1 failed** | 修守卫后整个 spec 复跑 ⇒ **3 passed** | ✅ 37（1 条守卫红已转绿） |
| **合计** | **187 passed / 3 skipped / 3 failed**（193 条） | 3 条全部转绿 | ✅ **190 passed / 3 skipped / 0 failed** |

⭐ 与 8-X 的口径互证：8-X = **191 条 / 188 passed / 3 skipped**；
8-Y = **193 条 / 190 passed / 3 skipped** ⇒ **+2 条**（本批新增的 2 条 chief 降级）
⇒ **两个独立口径（分片表条数 vs 逐片实数）对得上**。

⚠️ **3 条 skipped 的成因**（按设计跳过，不是缺陷）：
`chat.spec.ts` 的「需要检索」2 条 + `entryOutcome.spec.ts` 的预览相关 ⇒
本机 bge-m3 权重缺失 + BM25 索引不存在 ⇒ 检索 5/5 路全空 ⇒ **后端永不下发 `sources`**。

---

## 7. 已知边界 / 欠账登记

| 欠账 | 为什么本批不做 |
|---|---|
| **`TraceRail` 的 `sources.length > 0 &&`** ⇒ 后端不下发 `sources` 时引用来源条**静默消失** ⇒ 「算不出来」被说成「没有」 | 属 **chat 族**（引用来源），不在本批范围 ⇒ 已登记进 `FETCH_STATE_LENGTH_GATED_FILES` 的理由里（**登记 ≠ 修**） |
| **多进程部署的并发租约**（DB 级） | 8-X 已确认本批不动 schema（8-Y 沿用该边界） |
| **两个抽屉并入全局 drawer store（D6）** | 8-W/8-X 登记，本批不动（问卷第 4 问：继续欠账） |
| **GraphView 节点详情改内联面板** | 同上 |
| **FAB 角标把「取不到」显示成 0** | 属通知/拓展族，本批不动 |
| **覆盖矩阵存量欠账** | 问卷第 3 问：只补本批动的守卫文件，存量继续按族补 |

---

## 8. 收官数字

| 项 | 8-Y 收官值 | 8-X 收官值 | 增量与口径 |
|---|---|---|---|
| 后端全量 pytest | **3374 passed / 0 failed / 5 skipped**（1038.78s ≈ 17:18） | 3374 / 0 / 5 | **+0** —— 本批**没有新增后端守卫**（后端只改了覆盖矩阵 JSON 与变异脚本 ⇒ 都不是 pytest 用例）⇒ 口径自洽 |
| 前端全量 vitest | **86 文件 / 826 passed / 0 failed** | 86 / 814 | **+12** = `chiefHome.test.tsx` +6（9→15）+ `fetchState.test.tsx` +6（17→23）<br>⚠️ 首跑是 **87 文件 / 829** ⇒ 多出的 1 文件 / 3 条是**一次性探针** `probeChiefDegrade.test.tsx` ⇒ **收尾已删** ⇒ 复跑确认 **86 / 826** |
| `tsc --noEmit`（产品码） | **EXIT=0** | EXIT=0 | 同 |
| `tsc -p tsconfig.tests.json --noEmit`（tests + e2e） | **EXIT=0** | EXIT=0 | 含本批改动的 4 个 e2e 文件 + 改过的 `sidebarCount.spec.ts` |
| ruff | **All checks passed!**（`app/ tests/`，Makefile:163 的门禁口径） | 同 | ⭐ 首跑我用了 `ruff check .` ⇒ 报 25 个错 ⇒ 全在**门禁外**的存量目录（`mcp_servers/` / `data/` / `demo_*` / `tests_e2e/`）⇒ **不是回归**，是**口径用错**（两个口径不能互相顶替） |
| 浏览器级 | **190 passed / 3 skipped / 0 failed**（193 条 = 191 + 本批新增 2） | 188 / 3 / 191 | **+2 条**（本批新增的 2 条 chief 降级）⇒ 与 8-X 的 +2 条**互证对得上** |
| 变异注册表 | **982 条**，锚点全部**恰好命中 1 次** | 961 | 961 **+21**（15 条 chiefHome + 6 条反隐式空态判据）= **982** |
| 变异实跑取证 | ① 本批专属 **21 条** ⇒ **21/21 变红**（基线 20.2s / 变异 296.2s / 整轮 5.3 分钟）<br>② 早先批次复验 `[8-T]` 29 + `[w1]` 42 + `[w2]` 34 = **105 条** ⇒ **105/105 变红**（整轮 22.9 分钟） | ① 93 条 ② 160 条 | ⭐ 两行**口径不同**（① 是本批新增，② 是早先批次复验）⇒ **不相加** |
| 覆盖矩阵 | **23 受管文件 / 260 用例 / 260 挂载变异**（逐文件 1:1） | 22 / 239 / 239 | **+1 文件 / +21 用例**（`chiefHome.test.tsx` 15 + `fetchState.test.tsx` 8 新增）<br>⭐ 挂载分布实测：no-tag 170 + `[8-T]` 30 + `[8-W]` 22 + `[8-X]` 17 + `[8-Y]` 21 = **260** ✅ |
| CI 预算 | `@budget entries: 982`；`ci_timeout_budget.py check` ✅ **自洽** | 961 | 实测口径最慢片 **231 分钟** ≤ 平台上限 360 ⇒ 装得下（模型口径 444 > 360 ⇒ 按平台上限截断） |

⭐⭐⭐ **本批的 3 处「首跑红」全部逐条取证，无一含糊**：

| # | 红 | 红因 | 判定 | 处置 |
|---|---|---|---|---|
| ① | 片 5 `rolePermissions:81` | `page.evaluate: Failed to fetch` | **环境**（vite dev server 中途挂了） | 换端口复跑 ⇒ **转绿** |
| ② | 片 5 `rolePermissions:114` | `ERR_CONNECTION_REFUSED :20384` | **环境**（同①的同一个根因） | 换端口复跑 ⇒ **转绿** |
| ③ | 片 6 `sidebarCount:214`（G-7） | `左栏没有「我的会话」分组标题`（**还没走到任何断言**） | ⭐ **守卫的前置不自足**（**不是产品缺陷**：产品逻辑是对的） | 修守卫（自造基线会话 + 收尾删掉）+ **手工变红自证**（红在 `Expected: 2, Received: 1`）⇒ 复跑 **3 passed** |

---

## 9. 附录

### 9.1 本批改动清单（工作区，**未提交、未推送**）

| 类型 | 文件 | 改动 |
|---|---|---|
| 产品 | `frontend/src/components/ChiefHome.tsx` | 团队速览走 `fetchPhase` + `FetchNotice`；hero 的 `description` 不再兜底、标题兜底收敛为角色名「主管」 |
| 产品 | `frontend/src/components/fetchState.ts` | 新增 `FETCH_STATE_CONSUMERS` 一条（ChiefHome）+ 新增 `FETCH_STATE_LENGTH_GATED_FILES` 登记表（9 文件 / 11 处，逐条含理由） |
| 守卫 | `frontend/tests/chiefHome.test.tsx` | 9 → **15**（改写 1 + 新增 6） |
| 守卫 | `frontend/tests/fetchState.test.tsx` | 17 → **23**（新增 6：3 条登记判据 + 3 条反向自检）；新增 `stripComments` 导出 |
| 守卫 | `frontend/e2e/fetchState.spec.ts` | 5 → **7**（新增 2 条 chief 降级） |
| 守卫 | `frontend/e2e/shell.spec.ts` | 改写 1 条**注释**（它把 Y1 写成了契约） |
| 守卫 | `frontend/e2e/sidebarCount.spec.ts` | **Y4**：G-7 自己的基线会话（前置自足）+ 收尾删掉 |
| 注册表 | `backend/scripts/dev/verify_e2e_catches_regressions.py` | 追加 **21** 个变异元组（`BEHAVIOR_MUTATIONS` 字面量内） |
| 数据 | `backend/tests/data/frontend_case_coverage.json` | 22 → **23** 受管文件 / 239 → **260** 条用例（逐文件 1:1） |
| 文档 | `AGENTS.md` | 新增 §161~§167 |
| 文档 | `CHANGELOG.md` | 新增 8-Y 节 |
| 文档 | `.github/workflows/ci.yml` | `@budget entries: 961 → 982` + 8-Y 诚实账目块（**CRLF 保持**） |

### 9.2 ⭐ 本批**没有**做的事（如实记账）

| 没做 | 为什么 |
|---|---|
| **后端零改动** | 复核 `backend/app/api/tasks.py::list_employees` ⇒ 已合规（`unknown ≠ idle`、duties/capabilities 分离、按 `employee_id` 稳定排序）⇒ 不制造无谓的后端改动 |
| **不动 schema** | 问卷第 2 问（自动选中推荐项）：前端 + e2e + 后端端点可改、schema 不动 |
| **覆盖矩阵存量不补** | 问卷第 3 问：只补本批动的守卫文件；存量 **560 条**（43 文件挂载变异 = 0，共 334 条）继续按族补 |
| **D6 两个抽屉并入 / GraphView 内联面板** | 问卷第 4 问：两项大改造都继续欠账 |
| **`TraceRail` 的 `sources` 静默消失** | 属 chat 族（引用来源），不在本批范围 ⇒ 只登记进 `FETCH_STATE_LENGTH_GATED_FILES` 的理由（**登记 ≠ 修**） |

### 9.3 ⭐ 本批**踩到并沉淀**的坑（都不是产品 bug，但都差点被当成产品 bug）

| 坑 | 差点怎样 | 沉淀 |
|---|---|---|
| 探针文件的旧写法被**新判据**数成第 3 处 | 逼着人去改产品的**注释** | §162（提取器必须自己剥注释） |
| `chiefHome.test.tsx` 有一条守卫**锁住了缺陷** | 每次"按契约改"都在固化缺陷 | §163（保留意图、换掉机制） |
| 失败态从 store 里塞 ⇒ 被组件自己的拉取清掉 | 症状像"断言偶发不成立" | §165（失败态从接口制造） |
| 登记表只记**文件** ⇒ 同一文件里再长一处看不见 | 改回旧写法守卫照样绿 | §166（登记要记处数） |
| G-7 的**前置**靠同片残留 ⇒ 换分片表就红 | 差点去改**产品**（其实产品是对的） | §167（用例的前置必须自足） |
| 变异脚本跑 `.` 范围 vs 门禁 `app/ tests/` | 差点把**门禁外**的存量当成回归 | 见 §8 备注（**两个口径不能互相顶替**） |

### 9.4 收尾清理（**先算差集再删**，不凭记忆）

| 类别 | 数量 | 说明 |
|---|---|---|
| `backend/zz8y_*` 临时产物 | **31** | 脚本（`lint` / `pytest` / `reverify` / `run_browser` / `rerun_red` / `verify_green` / `prove_red` / `matrix`）+ 日志（6 个分片 + 3 族复验 + 复跑 + 变红自证）+ 4 份成本制品 JSON |
| `frontend/e2e/.backend.log`、`.auth-state.json` | 2 | 浏览器级跑出来的隔离后端日志与登录态 |
| `frontend/test-results/`（含空目录） | 1 | Playwright 失败现场 |
| `frontend/tests/probeChiefDegrade.test.tsx` | 1 | ⭐ **一次性探针**（3 条）⇒ **收尾已删** ⇒ 复跑 vitest 确认 **86 文件 / 826** |

⚠️ **故意保留**：`frontend/e2e/.retrieval-probe.json` ——
删了会让下次 e2e **重新探 bge-m3 权重** ⇒ 本机泄漏永久占 ~450MB 且杀不掉的进程。

**残留体检（收尾的收尾）**：

| 检查 | 结果 |
|---|---|
| `backend/zz8y_*` | ✅ **0** |
| 全仓 `zz8y_*` / `zz8x_*` / `probeChiefDegrade*`（排除 node_modules 与 .git） | ✅ **0** |
| 变异标记残留（`变异` / `MUTANT` / `__mut`，扫 5 个本批改过的产品/守卫文件） | ✅ **0** |
| 锚点漂移 `--check-anchors` | ✅ **982 / 982 恰好命中 1 次** |
| 工作区 | `git status --porcelain` = **346** 条（8-X 是 345 ⇒ **+1** = 新增的 8-Y 报告；探针已删 ⇒ 抵消） |

### 9.5 ⚠️ 本批的问卷答案是**自动选中**的，不是用户确认

8-Y 的问卷 **4 问全部命中推荐项**（60 秒超时自动选中）⇒ **非用户确认，用户随时可改**。
影响面：改动只在**工作区**，**未提交、未推送** ⇒ 可整体回退。

---
