# 浏览器级端到端走查报告（分功能模块 · 第二轮）

**日期**：2026-10-29
**工具**：Playwright 1.64（Chromium 1248）+ 真实隔离后端（uvicorn 子进程，端口 18999）+ 假 LLM（跨进程桥接）
**范围**：VRstaff 双模块 IA 的**五处零覆盖模块** —— 文档链（总表 / 单文档详情 / 权限编辑 / 删除）、员工工作台三页签、观测页、左栏会话组、权限门（非 admin 真实账号）
**执行方式**：真实浏览器 + 真实 HTTP + 真实 SSE；每条用例走**真实入口**（点导航、点按钮），不 mock `/api`；断言一律与**后端真值交叉核对**

---

## 📌 TL;DR

- **基线**：既有 92 条浏览器级用例跑通 **85 passed / 7 skipped / 0 failed**（7.8m）。
  7 条 skip 全是检索类 —— 本机读不出 bge-m3 权重 + 空闲内存不足 6GB，属**环境事实**。
- **覆盖缺口**：用 `views.ts` 的 14 个 view id 逐个对照后实测出 **5 处零覆盖**（详见 §2）。
  零覆盖的根因不是"没写"，而是**改版之后入口变了** —— 组件搬了家、组件名在
  `frontend/tests/` 与 `frontend/e2e/` 里**一次都没出现过**。
- **本轮新增 30 条浏览器级用例 + 5 个守卫文件（前端 4 + 后端 1，共 21 条），揪出 4 个真缺陷**，均已修复并配**能红的守卫**。
- **收官状态**：浏览器级 **118 passed / 4 skipped / 0 failed**（122 条，10.5m）；
  vitest **60 文件 / 537 用例全绿**；`tsc --noEmit` 干净；后端新增 5 条用例全绿；`ruff check app/` 干净；
  ⭐ 守卫自证会红 **7/7 条**。

---

## 🐛 缺陷清单

| # | 缺陷 | 严重度 | 类型 | 状态 |
|---|------|--------|------|------|
| D-1 | 单文档详情面板**不显示导入失败**，也不显示失败原因 | 中（真相被藏） | 产品缺陷 | ✅ 已修 |
| D-2 | 会话"首次自动命名"**只改内存不落库** ⇒ 刷新后打回"新对话" | 中（用户数据丢失） | 产品缺陷 | ✅ 已修 |
| D-3 | 「新建会话」是**本地草稿** ⇒ 给它改名必然 404 ⇒ 名字与会话一起消失 | 中（用户数据丢失） | 产品缺陷 | ✅ 已修 |
| D-4 | 查一个**不存在的 run_id** ⇒ 界面一片空白，无任何说明 | 中（"算不出来"被演成"没有"） | 产品缺陷 | ✅ 已修 |
| T-1 | 文档用例按 `E2E_RETRIEVAL_AVAILABLE` skip ⇒ 3 条白扔，**收尾那条也一并不跑**（探针文档永远留在共享 Milvus/Neo4j） | 中（覆盖流失） | 测试基建缺陷 | ✅ 已修 |
| T-2 | 3 条新用例的断言写错（我的） | — | 用例缺陷（我的） | ✅ 已修 |
| T-3 | 共享导航 helper `nav.ts::gotoModule` **没有超时收口** ⇒ "页面还没打开"这类错因被盖成"click 超时 2 分钟" | 高（诊断被误导） | 测试基建缺陷 | ✅ 已修 |
| T-4 | `permissions.spec.ts` 漏了 `storageState` ⇒ admin 侧用例红在"找不到 `module-rail`"，真因（没登录）完全看不出来 | 中 | 用例缺陷（我的） | ✅ 已修 |
| T-5 | 修 T-4 时把 `test.use` 写在**文件级** ⇒ 反过来把 3 条 viewer 用例弄红（登录表单消失） | 中 | 用例缺陷（我的，**引入即被抓**） | ✅ 已修 |
| T-6 | 守卫自证脚本的**多行锚点**在 CRLF 文件上恒命中 0 次 ⇒ 2 条本该自证会红的验证白跑 | 中（工具自伤） | 工具缺陷 | ✅ 已修 |

> ⚠️ **D-1 ~ D-4 都不会让任何既有测试变红** —— 这正是它们活到今天的原因。
> 每条的"为什么能活这么久"见下。
>
> ⚠️ **T-2 ~ T-6 全是本轮我自己写的** —— 但它们同样是**真缺陷**：
> 一个**把真因盖住**的测试基建缺陷，代价是让后面每一轮排障都从错误的方向开始。

---

## D-1 · 单文档详情面板把一次导入失败演成"文档是空的"

### 现象（浏览器实测）

2026-10-29 双模块 IA 重塑后，文档有两个入口：左栏点某份文档 → 抽屉里是**单文档详情**；
左栏点「文档管理」→ 抽屉里是**总表**。两个入口共用同一套权限编辑与删除动作。

在降级档（本机无嵌入模型）上传一份 markdown，后端 22 秒后给出终态：

```json
{"status":"error","chunk_count":0,
 "error_msg":"RuntimeError: 嵌入模型加载失败或超时 (...), 已降级 (向量路将不可用)"}
```

| 入口 | 界面显示 |
|------|----------|
| 总表「状态」列 | `RuntimeError: 嵌入模型加载失败或超时 …`（红色，**有原因**） |
| 单文档详情 | `MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系` + 三个按钮 |

⇒ 详情这一处**连"失败了"都没说**。用户看到的是"文档是空的"，而不是"导入失败了、原因是嵌入模型没起来"。

### 为什么能活这么久

1. `DocumentDetailPanel.tsx` / `DocumentPermissionModal.tsx` / `documentActions.ts`
   三个文件在改动之前，**全仓零测试引用**（`frontend/tests/` 与 `frontend/e2e/` 都搜不到）。
2. 既有的 `docs.spec.ts` 只测"上传后出现在列表里"，**从没点开过任何一份文档**。
3. 而"详情面板"是 10-29 新建的挂载点 —— 新代码没有守卫，是常态。

### 修法

`DocumentDetailPanel.tsx` 增加 `status === 'error'` 分支：**"导入失败" + `error_msg` 原文**，
与总表那一档说同一件事（`status==='processing'` 的空态原本就有，缺的是 error 这一档）。

### 守卫

- 浏览器级：`e2e/documents.spec.ts`「详情面板的状态呈现必须与后端一致(失败要说出原因)」
  —— 断言从**后端真值**推导（`error` → 必须出现"失败"与原因；`ok/partial` → 必须出现分块数），
  所以它在"模型可用"与"模型不可用"两种环境里守的是**同一条契约**。
- 组件级：`frontend/tests/documentDetailStatus.test.tsx`（4 条）—— 直接摆一份失败文档，
  不必等 20 秒的导入流水线。

---

## D-2 · 会话"首次自动命名"只改内存 ⇒ 刷新后打回"新对话"

### 现象（浏览器实测，降级档真实后端）

用户发第一条消息后：

| 位置 | 显示 |
|------|------|
| 左栏（发送后） | `E2E 探针: 报销额度标准是多少`（首条消息前 20 字） |
| `GET /api/conversations` | `{"title":"新对话","message_count":2}` |
| 左栏（刷新后） | `新对话` |

⇒ **界面上改名成功，后端没改名，刷新就打回原形。**

### 根因（三层叠加）

1. `stores/conversation.ts::addMessage` 只在**内存**里把占位标题换成首条消息 —— 从没发给后端。
2. 后端 `chat.py` 里那两处 `ensure_conversation(conversation_id, title=message[:20])`
   看着像在命名，**其实是空转** —— `ensure_conversation` 用 `INSERT OR IGNORE`，
   而请求入口处（响应头发出之前）已经用默认标题建好了这一行 ⇒ "命名"这一步永远不生效。
3. `api/chat.ts::createConversation`（POST /conversations）**定义了但没人调** —— 一个
   读起来"像那条路"的死函数。

### 为什么能活这么久

`chat.spec.ts` 里有一条「回答真的落库: 刷新后能从历史里重新打开」—— **它被整组 skip 了**
（按检索能力 gate，本机读不出权重）⇒ 这条本该抓住它的用例**在本机一条都不跑**。

### 修法（命名规则只留一处）

- **前端拥有命名规则**（它已经在算、也已经在显示）：`addMessage` 把算出来的标题记进
  `pendingTitle`；等**拿到响应头**（此刻后端已 ensure 出这一行）后调 `flushPendingTitle`
  落库。⚠️ 不能在 `addMessage` 里立刻 PATCH —— 那时后端还没这条会话，必然 404。
- **后端不再另算一份**：`ensure_conversation(conversation_id, title=...)` 的 `title` 参数
  被去掉（连同两处调用点），并留下注释说明"为什么不要顺手改成 UPDATE title"——
  两份截断规则（20 字 / 20 字+省略号）迟早漂。

### 守卫

- `frontend/tests/conversationAutoTitle.test.ts`（7 条）：改名 → 记 pendingTitle → flush 落库 →
  标记清掉；落库失败保留标记（不丢名字）；用户改过的名不被自动命名接管；**接线守卫**
  （`chat.ts` 必须在拿到响应头**之后**调 `flushPendingTitle`）。
- 浏览器级：`e2e/chatDegraded.spec.ts`（降级档真实提问 → 后端标题必须与界面一致 → 刷新后还在）。

---

## D-3 · 给"新建会话"改名必然 404 ⇒ 名字与会话一起消失

### 现象（浏览器实测）

「新建会话」是**本地草稿**：前端自己生成 id，后端要等第一条消息走完才 ensure 出这一行。
于是"新建 → 改名"这一步：`PUT /api/conversations/{id}/title` 对着一条**不存在的行** ⇒ 404，
而 `rename()` 吞掉异常 ⇒ 界面上"改名成功"只是本地乐观更新给的假象。

⇒ **刷新后，名字和会话一起没了。**

### 修法（两处配套，缺一不可）

- **后端**：`POST /api/conversations` 接受**可选的客户端 id**（`CreateConversationRequest.id`）。
  ⚠️ id 是客户端给的 ⇒ **归属校验必须有**：已被**别人**占用的 id 一律 409（绝不顶掉别人的会话）；
  同一用户重复创建 ⇒ 幂等（更新标题）；id 形状必须收窄（`[A-Za-z0-9_-]{1,64}`，否则 400）。
- **前端**：`rename` 失败时改成"先把这条草稿建出来"（带本地 id），名字才有落点。

### 守卫

- 后端：`backend/tests/test_conversation_create_client_id.py`（5 条）—— 带 id 建出来就是那个 id；
  重复创建幂等；**别人的 id ⇒ 409 且原标题不变**；不带 id 行为不变；非法 id ⇒ 400。
- 前端：`frontend/tests/conversationRenamePersist.test.ts`（4 条）—— 草稿改名要**真的建出来**
  （带同一个 id）；已落库的会话**不许**重复创建；改名本地**即时**生效（不等往返）。

---

## D-4 · 查一个不存在的 run_id ⇒ 界面一片空白

### 现象（浏览器实测）

观测页「Trace 链路」页签输入一个不存在的 `run_id` → 后端回 `200 {"spans": []}` →
前端渲染一个**空的代码框** ⇒ 什么都没有。

⇒ 用户分不清"这个 run 没有 span"与"这个 run 根本不存在"。

### 为什么能活这么久

与本项目反复禁止的那一类**完全同形**：

- 办公室："降级" ≠ "全员空闲"（`unknown` 状态必须存在）
- 大盘："节点数"不是被静默降级掉的 0（`dashboard.spec.ts` 一直在守）

观测页是 10-29 双模块 IA 后的**唯一一条零专属浏览器级覆盖**的画布（整个 view 只有
`views.spec.ts` 里一行 `trace-summary` landmark 断言）⇒ 没人看过它空不空。

### 修法

`TracePanel` 在 `spans.length === 0` 时渲染**明确说明**（而不是空代码框）：
"没查到任何 span —— 这个 run_id 可能不存在, 或这次运行还没产生 span。"

### 守卫

- 组件级：`frontend/tests/observabilityRunEmpty.test.tsx` —— mock 出空 spans，断言界面上有那句话。
- 浏览器级：`e2e/observability.spec.ts`「查一个不存在的 run → 明确说明, 不是静默空白」。

---

## T-1 · 文档用例的 skip 门过宽 ⇒ 3 条覆盖白扔，探针文档还永远删不掉

`docs.spec.ts` 原本用 `E2E_RETRIEVAL_AVAILABLE`（**向量召回能不能用**）来 gate
"上传 / 终态 / **收尾**"三条用例，理由是"读不动权重时文档会永远停在导入中"。

⭐ **浏览器级实测证明那只部分成立**：

| 环境 | 导入终态 | 文档用例该不该跑 |
|------|----------|------------------|
| 模型已挂载 + 权重可读 | `ok` | 该跑 |
| 模型**没挂载**（内存门槛拦下，本机常态） | **`error`**（嵌入模型目录不存在 ⇒ 快速失败） | **该跑** |
| 模型已挂载 + 权重读不动 | 永远 `processing` | 不该跑 |

⇒ 旧写法只对第三种成立，却把前两种一起跳过了。代价里最要紧的是**收尾那条** ——
它是唯一负责删掉探针文档的用例，一 skip，探针文档就永远留在**共享的** Milvus/Neo4j 里
（隔离目录删不到）。

**修法**：`globalSetup` 多导出一个精确信号 `E2E_IMPORT_REACHES_TERMINAL`
（= 检索可用 **或** 模型未挂载 ⇒ 导入能到终态），`docs.spec.ts` 改用它；
终态断言也从"猜某句文案"改成**与后端真值对齐**（`ok`→"完成" / `partial`→"部分成功" /
`error`→`error_msg` 原文）。

---

## T-3 · 共享导航 helper 没有超时收口 ⇒ 真因被盖成"click 超时 2 分钟"

### 现象

`workspace.spec.ts` 的 4 条用例同时红，每条都红在**同一行**：

```
Error: locator.click: Test timeout of 120000ms exceeded.
Call log:
  - waiting for getByTestId('module-switch-workforce')
   at nav.ts:43
   at openEmployeeWorkspace (e2e/workspace.spec.ts:52:9)
```

### 根因（两层叠加）

1. `openEmployeeWorkspace` **没有先 `page.goto('/')`** —— 默认 `page` fixture 的起点是
   `about:blank`，左栏根本不存在 ⇒ `module-switch-workforce` 永远等不到。
2. `nav.ts::gotoModule` 自己就 `click()`，而 **Playwright 的 action 默认超时是 0**
   （只有 `expect` 有）⇒ 于是不是"3 秒后报找不到"，而是**干等 2 分钟到用例超时**。

⇒ 失败信息只说"click 超时"，**完全看不出**"页面还停在 about:blank"。
真正的错因在**离堆栈两帧之外**（`openEmployeeWorkspace` 少了一次导航）。

### 修法

- `nav.ts` 加 `clickWhenReady()`：`waitFor({state:'visible', timeout})` → 再 `click`。
  **共享入口 helper 自己负责超时收口** —— 让失败信息直指"哪个入口没出现"。
- `openEmployeeWorkspace` 改为复用 `openWorkforce`（它负责 `goto` + 等左栏）。
- `nav.ts` 里 `gotoEmployeeWorkspace` 补上"调用方必须先导航"的契约注释。

### ⭐ 通则

> **共享 helper 才是重灾区**：用例里写错一行，代价却由**所有**调用它的用例承担，
> 而且堆栈指向 helper，把真因推到栈外。
> ⇒ 凡是被多处调用的 helper，**必须自己把"等不到"变成一句清楚的失败**。
> ⭐ 同族：任何假定"已经在应用里"的 helper，都该在**自己开头** `goto`，
> 别把这件事留给调用方（调用方很容易漏，而且漏了看不出来）。

---

## T-4 · spec 漏了 `storageState` ⇒ admin 侧用例红在"找不到左栏"

`permissions.spec.ts` 里"admin 仍然看得到「管理」入口"这条稳定红在 31 s：

```
Error: expect(locator).toBeVisible() failed
Locator: getByTestId('module-rail')
Error: element(s) not found
```

失败现场的 DOM 快照直接给出了答案：**页面上是登录表单**（`textbox "用户名"` / `textbox "密码"`），
不是应用外壳。

⇒ 根因：`playwright.config.ts` 的 `use` 里**没有** `storageState`，
而这个 spec **没有** `test.use({ storageState: AUTH_STATE_PATH })` ⇒ 默认 `page` 是未登录的。

⇒ 修法：`test.use({ storageState: AUTH_STATE_PATH })` 补在 **admin 那个 `describe` 里**。

---

## T-5 · `test.use` 写在文件级 ⇒ 反过来把 3 条 viewer 用例弄红

T-4 的第一版修法是把 `test.use({ storageState })` 写在**文件级**。结果：

```
Error: 这个浏览器里没有登录表单 —— 登录态很可能被继承了(storageState)
Locator: getByPlaceholder('用户名')
Error: element(s) not found
```

⇒ **文件级** `test.use({ storageState })` 会被 `browser.newContext()` **继承** ——
而"新建一个不带登录态的 context"恰恰是那 3 条 viewer 用例的**全部前提**
（要真的走一遍登录表单，才测得到后端那一半）。

⭐ 值得记的是：**我自己写的那句断言当场抓住了它**（"登录态很可能被继承了"）——
这正是断言**指向它要守的性质**、而不是"点了按钮"的价值。

⇒ 修法：登录态的作用域**精确到 describe**。

### ⭐ 通则

> **"给测试补上缺失的上下文"这个动作，本身会破坏另一批依赖"上下文缺席"的测试** ——
> 而后者恰好是**验真实登录 / 真实权限**的那一半。
> ⇒ **上下文的作用域必须精确到最小的那一组用例**，不能图省事写在文件级。

---

## T-6 · 守卫自证脚本的**多行锚点**在 CRLF 文件上恒命中 0 次

首轮自证会红跑出 2/7 未通过，失败信息是：

```
❌ conv-pending-title-mark: 锚点命中 0 次(应为 1 次): "    if (nextConv.title !== conv.title) {\n      nextConv.pen"
```

⇒ 不是守卫无效，是**锚点没打中**：本仓库**混着** CRLF 与 LF ——
`src/stores/conversation.ts` 是 CRLF（422 个 `\r\n`），而 `chat.ts` / `DocumentDetailPanel.tsx` 是 LF。
⇒ 锚点里写死 `\n` 的**多行**锚点，打在 CRLF 文件上**必然命中 0 次**。

⭐ **判定依据不是猜的**：同一批里 `conv-rename-create-fallback` 打的也是
`conversation.ts`（同一个 CRLF 文件），但它用的是**单行**锚点 ⇒ **照常命中并自证会红**。
⇒ 于是"是文件的问题"被排除，**是"多行"的问题**被钉死。

⭐ **危险的不是"命中 0 次"本身** —— 脚本本来就会把它判成"变异没生效"并作废，
**不会假绿**（这是本工具最核心的判据，它挡住了）。真正的问题是：
它让一整批本该自证会红的验证**白跑**，而失败信息完全指不到"行尾"这个真因。

⇒ 修法：匹配前把文件与锚点统一归一成 LF，写回时按原文件的主导行尾转回去；
并在"锚点命中 0 次"的提示里写明这一类可能。

### ⭐ 通则

> **一个会"自己判废"的工具，比一个会"假绿"的工具安全得多** ——
> 但"会判废"只保证**不骗人**，不保证**能干活**。
> ⇒ 工具自检必须包含"它在自己的正常输入上能跑通"这一半，
> 否则你只是在稳定地生产"作废"。

---

## 📋 新增覆盖（30 条浏览器级用例）

### `frontend/e2e/documents.spec.ts`（8 条 · 新文件）

| 模块 | 条数 | 用例 |
|------|------|------|
| 左栏列表 | 3 | 文档进左栏且**状态标签与后端一致**（`data-status` + 显示文案双源核对）· 点左栏文档 → 抽屉开的是**单文档详情**（总表上传区必须看不见）· ⭐ 详情面板的状态呈现与后端一致（失败要说出原因） |
| 权限编辑 | 2 | ⭐ 权限弹窗**灌入文档当前权限**（密级下拉显示后端给的值）+ 改可见性 → **访问范围预览**随之变化 · ⭐ 保存权限 → **后端真的落库**（`security_level` 复核） |
| 删除 | 2 | ⭐ 删除走二次确认 → 确认后文档从左栏消失**且后端也没了** · ⭐ **总表与详情两个删除入口的后果描述一字不差**（`documentActions.ts` 存在的全部理由） |
| 收尾 | 1 | 清掉本文件所有探针文档 |

### `frontend/e2e/conversations.spec.ts`（7 条 · 新文件）

新建 → 出现在列表且是活跃项 · ⭐ 重命名 → 列表更新 + **刷新后仍是新名字**（后端复核）·
⭐ 删除自己的会话 → 从列表消失 + 后端也没了 · 搜索框能过滤 · ⭐ 分组标题计数与后端**交叉核对** ·
切模块再回来 → 会话列表还在（不丢不重）· 收尾清场。

### `frontend/e2e/workspace.spec.ts`（5 条 · 新文件）

⭐ 从左栏进工作台 → **三个页签都在**（对话 / 任务 / 动作账本）· ⭐ 任务页签的计数与
`/api/tasks?employee_id=` **交叉核对** · ⭐ 动作账本页签有内容或明确空态 ·
⭐ 换另一个员工 → 工作台**真的换人**（断言落在后端给的展示名上）· ⭐ 切回对话页签不丢员工上下文。

### `frontend/e2e/observability.spec.ts`（5 条 · 新文件）

⭐ 五个页签都在且每个真的换出各自内容 · ⭐ 汇总数字与 `/api/traces/summary` **交叉核对** ·
⭐ 查不存在的 run → **明确说明**（不是静默空白）· ⭐ 演示档面板必须挂 DemoBadge、真实档不许挂 ·
加载过程中不产生控制台错误。

### `frontend/e2e/permissions.spec.ts`（4 条 · 新文件）

建**真实 viewer 账号** → ⭐ 左栏**看不到**「管理」入口（但其它入口还在）· ⭐ viewer 走 API 也是 403
（不是前端藏起来而已）· ⭐ viewer 打开知识图谱看到的是种子图谱（不是空白页）· admin 仍看得到「管理」。

### `frontend/e2e/chatDegraded.spec.ts`（1 条 · 新文件）

⭐⭐ **降级档**（向量路全断）提问仍然得到回答 · 会话真的落库（`message_count == 2`）·
⭐ **界面标题 == 后端标题**（D-2 的浏览器级证据）· 刷新后标题与消息仍在。

> ⚠️ 降级档回答要 **~46 秒**才到（实测）：MCP 扩展源要逐个起 stdio 子进程探测工具，
> 嵌入模型加载要等超时。⇒ 预算给到 180s，且**只断言最终态**，不去断言"第几秒出答案"。

### 断言纪律（写这批用例时遵守的）

- **不写死业务文案**：岗位锚点、员工名、密级值、状态枚举全部从**后端**取。
- **不写死数量**：任务数 / 分组计数 / 文档状态与后端**交叉核对**（两个独立来源）。
- **断言"看得见"而不是"不存在"**：`toBeHidden()` / `toHaveCount(0)` 按语义选，
  `display:none` 的元素仍在 DOM 里，断言 count 会假红。
- **先探针观测真实行为，再写断言**：本轮 4 个临时探针 spec 全部在写断言之前跑过
  （观测真实 DOM、真实耗时、真实接口返回），探针跑完即删。

---

## ✅ 收官验证

| 检查 | 命令 | 结果 |
|------|------|------|
| 浏览器级**全量**（既有 11 + 新增 6 个 spec） | `npx playwright test` | **118 passed / 4 skipped / 0 failed**（122 条，10.5m） |
| ├ 基线对照 | 同上（改动前） | 92 条 → 85 passed / **7** skipped / 0 failed（7.8m） |
| ├ 本批新增 | 6 个新 spec | **+30 条**（documents 8 / conversations 7 / workspace 5 / observability 5 / permissions 4 / chatDegraded 1） |
| └ skip 数下降 | — | 7 → **4**（`docs.spec.ts` 的 3 条不再 skip，T-1 修复生效） |
| 前端单测全量 | `npx vitest run` | **60 文件 / 537 用例 passed**（新增 4 个守卫文件 / 16 条用例） |
| 类型检查 | `npx tsc --noEmit` | **干净**（exit 0） |
| 后端新增用例 | `pytest tests/test_conversation_create_client_id.py` | **5 passed** |
| 后端 lint | `python -m ruff check app/` | **干净**（All checks passed） |
| ⭐ 守卫自证会红 | `node scripts/dev/verify_docchain_guards_catch_regressions.mjs` | **7/7 条**全部自证会红 |

### 守卫有效性自证（⭐ 守卫生效，不是装饰）

按项目纪律"新写的守卫必须证明自己能红"，新增
`frontend/scripts/dev/verify_docchain_guards_catch_regressions.mjs`
（与既有 `verify_ia_guards_catch_regressions.mjs` **同一套判据**：

1. 必须真的变红 —— 退出码非 0 只是必要条件；
2. ⭐⭐ 必须是**预期的那条用例**变红 —— 别的用例红不算数；
3. 变异必须**恰好命中一次** —— 命中 0 次 = 变异没生效 = 那条验证是空跑；
4. 无论成败，**必须还原**被改的文件（finally 兜底）。

判据只建立在 vitest 的 **json reporter** 上（`numFailedTests` / `assertionResults[].status`），
不用人读输出做正则 —— 那份输出夹着 ANSI 颜色码，正则会静默失配（"守卫其实红了，脚本却判成没红"）。

**7 条变异逐条对应一个被守的性质**：

| 变异 id | 打坏什么 | 预期变红的用例 |
|---|---|---|
| `doc-detail-error` | 详情面板不再显示失败区块 | 单文档详情 · 状态呈现 |
| `doc-detail-error-reason` | 失败原因被吞掉 | 单文档详情 · 状态呈现 |
| `conv-pending-title-mark` | 改名只留在内存（不记待落库标题） | 会话首次自动命名 · 落库契约 |
| `conv-flush-wiring` | 没人调 `flushPendingTitle` | 会话首次自动命名 · **接线** |
| `conv-rename-optimistic` | 改名不等往返（本地不即时更新） | 会话首次自动命名 · 落库契约 |
| `conv-rename-create-fallback` | 改名失败不再把草稿建出来 | 会话改名 · 落库契约 |
| `obs-run-empty-state` | 查不到 run 时不再给说明 | 观测页 · 查 run 的空态 |

⭐ 本轮顺带修了**工具自身**的一个坑（T-6：多行锚点 vs CRLF）——
匹配前统一归一 LF，写回时按原文件主导行尾转回。

---

## ⚠️ 环境限制（未覆盖项，非缺陷）

- 本机检索链路不可用 ⇒ `chat.spec.ts` **4 条**显式 skip（`E2E_RETRIEVAL_AVAILABLE` 门控），
  原因写明在用例里。`docs.spec.ts` 原先还有 1 条同因 skip，已由 T-1 修复消除。
- 空闲内存 1.2–2.6GB < 6GB 门槛 ⇒ **不挂模型目录**（挂上去会 OOM，页文件在外接盘上）。
  ⚠️ 本轮实测发现这条正是 D-4/D-2 的放大器：降级档反而把"静默失效"的那条路暴露出来了。
- 降级档回答 **~46 秒**（MCP 扩展源逐个起 stdio 子进程 + 嵌入模型加载超时）。

---

## 📌 复现方式

```bash
cd frontend
npx playwright test                                          # 浏览器级全量(122 条)
npx playwright test e2e/documents.spec.ts e2e/conversations.spec.ts   # 本轮新增
npx playwright test e2e/chatDegraded.spec.ts                 # 降级档对话
npx vitest run tests/documentDetailStatus.test.tsx tests/conversationAutoTitle.test.ts \
                 tests/conversationRenamePersist.test.ts tests/observabilityRunEmpty.test.tsx
node scripts/dev/verify_docchain_guards_catch_regressions.mjs   # 守卫自证会红(7 条)
```

---

## 🎯 一句话总结

> 这一轮最有价值的产出不是"新增了 30 条用例"，而是
> **四个"守卫全绿 / 界面看着正常，但真相被藏起来"的缺陷**：
> 失败的文档被显示成"空的"、用户起的名字刷新就没了、给草稿改名静默 404、
> 查不到的 run 渲染成一片空白。
>
> 它们的共同点与上一轮那两个一致：**不报错**。
> CSS 匹配不到不报错、404 被吞掉不报错、空数组渲染成空框也不报错 ——
> 而凡是靠"匹配不到就不匹配了"活着的东西，都需要一条**能红的守卫**钉住它的**效果**。
>
> ⭐ 另有一条不是产品缺陷、但同样值钱：**skip 门过宽**。
> 文档用例按"向量能不能用"来 skip，于是"上传/终态/**收尾**"三条一起被跳 ——
> 而收尾那条正是唯一负责清理共享存储里探针文档的用例。
> **门开得太宽，丢的不只是覆盖，还有清理。**
>
> ⭐⭐ 而本轮**另一半**收获来自测试基建自己：
> **共享 helper 没有超时收口**（把"页面没打开"盖成"click 超时 2 分钟"）、
> **`test.use` 的作用域**（文件级 storageState 反过来弄红三条 viewer 用例）、
> **自证脚本的多行锚点 vs CRLF**（4 条验证白跑）。
> ⇒ 这三个都不是产品缺陷，但每一个都会**把后面的排障引向错误的方向** ——
> **一个会"自己判废"的工具，比一个会"假绿"的工具安全得多**；
> 但"会判废"只保证不骗人，不保证能干活。
