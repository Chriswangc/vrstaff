# 浏览器级模块审计 · 批次 8-V —— 会话生命周期族（2026-10-31）

> **主题**：**会话**这个东西的生命周期 —— 建 / 切 / 删 / 删后 / 重排。
> 8-I 盯的是「挂起追问的横幅说真话」，8-K 盯的是「搜索」，8-V 盯的是**会话本身**：
> 用户删掉一条会话之后，系统里**还剩下什么**；用户切走一条会话时，**这一轮的答案落在哪**。

---

## 0. 本批的授权与边界（如实声明）

- ⚠️ **问卷 60 秒超时自动选中推荐项 ⇒ 非用户确认，用户随时可改**（两轮问卷，3 问 + 4 问）。
- ⚠️ **改动只在工作区，未提交、未推送**（8-M~8-V 累积 325+ 个未提交文件）。
- ⚠️ 官方 `playwright@claude-plugins-official` 插件本轮**不可用** ⇒ 全程用项目自带
  `@playwright/test` 1.64 + **隔离 uvicorn 子进程** + **假 LLM** 跨进程桥接。
- ⚠️ 检索链路本机不可用（bge-m3 权重读不出）⇒ 后端永不下发 `sources`；
  `chat.spec.ts`「需要检索」档 2 条按设计 skip。

---

## 1. 事实层：三族探针（结论均**由本人逐条复核**，非采信子代理转述）

| 族 | 条数 | 结论 |
|---|---|---|
| **会话生命周期族** | **8 条**（3 高危 / 3 中危 / 2 低危） | **本批范围** |
| 抽屉族 | 9 条 | 单开下一批（Q3 决定） |
| P3 数字族 + e2e 竞态清扫 | 3 + 13 处 | 单开下一批（Q3 决定） |

### 1.1 会话生命周期族 9 条（D1~D9）

| # | 档 | 缺陷 | 后果 |
|---|---|---|---|
| **D1** | 高 | 切会话不终止流 | **A 的 token 写进 B**（内容污染 + A 丢答案） |
| **D2** | 高 | 删除流式中会话 ⇒ 后端 `ensure_conversation` **复活**成 `user_id=NULL` 孤儿行 | 原属主看不见、admin 看得见；**属主再也删不掉它**（404） |
| **D3** | 高 | 删除不清 LangGraph checkpoint | interrupt 残留 ⇒ 新问题被 `Command(resume)` 吞掉；**正文还躺在库里** |
| **D4** | 中 | 删挂起会话后前端 `pendingCount/pendingConversations` 陈旧 | 点「去补充」⇒ 已删会话复活 |
| **D5** | 中 | 删除后 `serverRowsServed` 不减 | 服务端第 50 行**永远看不到** |
| **D6** | 中 | 截断式重新生成只截本地 | 待下一批（需后端"截断到某条消息"端点） |
| **D7** | 低 | 停止生成不落库 | 待下一批 |
| **D8** | 低 | 本地列表不按 `updated_at DESC` 重排 | 刷新一下就跳位 |
| **D9** | 高 | `fetchMessages` 用 **await 前的旧快照**写回 | 期间新发的消息**被整个抹掉** ⇒ **提问在界面上凭空消失**（收尾时由本批浏览器级回归抓到） |

### 1.2 为什么 D2 的症状是「属主再也删不掉它」

复活出来的那一行 **`user_id` 是 NULL**（收尾处的 `ensure_conversation` 没带 `user_id`）⇒
删除端点的归属判据 `conv["user_id"] != user.id` **不匹配** ⇒ 走 404 ⇒
**用户点了删除，后端说「对话不存在」** —— 而 admin 在列表里看得见它。

---

## 2. 本批的改动（产品）

### 2.1 后端（`app/api/conversation.py` / `app/api/chat.py`）

- ⭐⭐⭐ **建行只保留在请求入口**（带 `user_id`）；收尾落库改走新的 `persist_turn()`。
- ⭐⭐⭐ 新增 `persist_turn(conversation_id, msg_id, user_content, assistant_content) -> bool`：
  落库前查存在性（`conversation_exists`，**只读不写**）；会话已删 ⇒ **整轮跳过**；
  另接住 `sqlite3.IntegrityError`（外键竞态）⇒ 那一轮安静跳过，而不是 500。
- ⭐⭐⭐ `delete_conversation` 由 `def` 改 **`async def`**（要 `await saver.adelete_thread`），
  业务库两行走 `asyncio.to_thread`；**清 checkpoint 失败只记 warning，不阻断删除**
  （业务库已删 ⇒ 抛 500 会让前端以为「什么都没删」）。

### 2.2 前端（`stores/conversation.ts` / `stores/chat.ts` / `shell/ConversationRailGroup.tsx`）

- ⭐⭐⭐ **D1 落点按会话 id 归属**：新增 `appendToMessageOf` / `replaceMessageOf`；
  规则只写一处（`appendToAssistantOf` / `replaceAssistantOf` 两个纯函数，
  现有「当前会话版」复用之 ⇒ 不会漂）。
  打字机缓冲的 emit **闭包捕获本轮的 convId**（不读模块级变量 ⇒ 下一轮不会覆盖上一轮的尾巴）。
- ⭐⭐⭐ **D1 切走即中止**：`abortOnSwitch()`（中止网络 + 冲回缓冲 + `isStreaming=false`）；
  rail 的 `onSelect` / `onCreate` / `onDelete` 都接上。
  ⭐ **`abortKind` 区分 `'stop'` 与 `'switch'`** ⇒ 切走**不置** `stopNotice`
  （在别的会话上弹「已停止生成」是说谎）。
- ⭐⭐ **D4**：`remove()` 同步 `pendingCount`（挂起态才减）/ `pendingConversations`（剔 id），
  并登记 `deletedIds`（防已删会话被 `setActive` 从挂起摘要补回）。
- ⭐⭐ **D5**：`remove()` 收缩 `serverRowsServed`（**非草稿**才减 ⇒ 草稿从没进过服务端窗口）。
- ⭐ **D8**：`promoteConversation(conversations, targetId)` —— 只把**被操作的那一条**提到
  **所有草稿之后**的第一位（不做全量重排：会把本地草稿沉底，且与 8-K 的草稿置顶冲突）。
- ⭐⭐⭐ **D9 合并语义**：`fetchMessages` 在 `await getConversation(id)` 之后
  **重新读当前状态**（不用 await 前的旧快照），并把写回改成
  **服务端历史 ++ 本地独有的那几条（按 id 去重）**。
  ⭐ 为什么不是「覆盖」也不是「整份放弃」：两份**都是真的** ——
  服务端快照是"更早的真相"、本地消息是"更新的真相"
  ⇒ 覆盖 ⇒ 丢新消息（提问消失）；放弃 ⇒ 丢旧问答（切回来是空的）。

---

## 3. 三层守卫

| 层 | 文件 | 条数 | 钉住的性质 |
|---|---|---|---|
| 后端 pytest | `backend/tests/test_conversation_delete_semantics.py` | **8** | 落库跳过 / 复活行必须是「根本没有这一行」/ **正向对照**（还在 ⇒ 照常落库 2 条 + 属主不变）/ `conversation_exists` 说真话 / **真 `AsyncSqliteSaver` 验证 checkpoint thread 真的消失** / 非 owner ⇒ 404 / 删不存在 ⇒ 404 / 源码断言（剥注释后 `ensure_conversation, conversation_id` **恰好 1 处**且带 `user_id`） |
| 前端 vitest | `frontend/tests/conversationLifecycle.test.ts` | **25** | 切走 ⇒ 字落回原会话 / 中止标记也落在原会话 / 切走**不置** stopNotice / **迟到 token**（无缓冲直写分支）/ 原语只写指定会话 / rail 三个入口都先中止 / 删挂起 ⇒ 横幅数与目标同步 / 摘要陈旧也不许补回 / 整页刷新后端真值优先 / 游标减一 / **下一次翻页请求的 offset 跟着减** / 草稿不减游标 / rename 与 addMessage 后重排 / 草稿仍在最前 / `promoteConversation` 两个纯函数口径 / ⭐ **D9 四条**（竞态里新消息必须活下来 / 旧问答也不能被吃掉 / 按 id 去重 / 没有竞态时行为不变） |
| 浏览器级 | `frontend/e2e/conversationLifecycle.spec.ts` | **2** | 真实点击切会话 ⇒ 新会话不显示「正在生成」+ 字不落进 B + 切回原会话答案不丢；删会话 ⇒ 列表消失 **且后端也没了** |

⭐ **D9 的守卫放在 vitest 层**（不是浏览器层）：浏览器层那条用例是**负载相关**的
（单跑必过、夹在重用例后跑就红）⇒ 承重墙不能建在它上面。
vitest 层用**受控 `resolve` 的 promise**造出那个竞态 ⇒ **不靠计时器**，
且断**两条**（新消息还在 **且** 旧问答还在）⇒ 只断前者会把「整份放弃」放过去。

---

## 4. ⭐⭐⭐ 本批最值钱的七个发现

### 4.1 ⭐⭐⭐ 「把存在性检查整条去掉」是**等价变异** ⇒ 它永远绿

第一版把 `if not conversation_exists(conversation_id):` 改成 `if False:` ⇒
**守卫仍然全绿**。

真因：**外键约束已经在数据库层挡住了复活** ——
`messages.conversation_id REFERENCES conversations(id)`，
且 `INSERT OR IGNORE` **不吞**外键违规（实测抛 `IntegrityError`）⇒
被 `except sqlite3.IntegrityError` 接住 ⇒ 返回 `False`。
⇒ 「查存在性」与「外键兜底」是**两条可互相顶替的防线** ⇒ 任何**单条**变异都抓不住。

⇒ 处置：把这条变异换成**真正不等价**的形态 ——
**「存在性判据查错了对象」**（`conversation_exists(msg_id)`）：
症状是**正常会话也不再落库**（用户正常聊天，历史却不再保存）⇒ 守卫红 ✔。

> ⭐ 通用化：**等价变异不是「守卫没红」，是「那条性质根本没被破坏」**
> ⇒ 遇到「怎么都不红」时，先问「这个变异**真的**改变了行为吗」，
> 而不是直接怀疑判据。

### 4.2 ⭐⭐⭐ 「窗口太短」⇒ 断言**空跑**（它恒绿，与产品无关）

浏览器级守卫第一版用 **600 字**的填充文本制造「生成途中」的窗口 ⇒
打字机缓冲约 700 字/秒 ⇒ **1.3 秒就放完了** ⇒
用户点另一条会话时**流早就结束了** ⇒
「切走后不该还显示正在生成」这条断言**恒绿**（第一次跑就是绿的）。

⇒ 处置：填充文本加到 **12000 字**（≈17 秒窗口）⇒
断言的超时取 **3 秒**（修好后几十毫秒就消失；没修会挂满 17 秒 ⇒ 必红）。

> ⭐ 通用化：**断言的「窗口」必须与被测时间尺度同量级** ——
> 窗口比事件还短 ⇒ 它测的是「事件已经结束了」而不是「事件的行为对不对」。

### 4.3 ⭐⭐⭐ 中止发生在切换**之前** ⇒ 落点归属在浏览器层**原理上观察不到**

浏览器层手工变红自证（M1/M2/M3）实测：

| 变异 | 浏览器级 | vitest | 说明 |
|---|---|---|---|
| M1：切会话不中止流 | 🔴 **红**（红因：切走后仍在显示「正在生成」） | 🔴 红 | 承重墙在浏览器层 |
| M2：落点改回「当前选中会话」 | 🟢 **绿** | 🔴 红 | 被「中止发生在切换之前」掩盖 |
| M3：M1 + M2（8-V 的**原始缺陷形态**） | 🔴 **红**（同 M1） | 🔴 红 | — |

真因：`abortOnSwitch()` 在 rail 的 `onSelect` 里**先于** `setActive(id)` 调用
⇒ 中止那一刻「当前选中会话」**还是原会话** ⇒ 冲回的字必然落在原会话
⇒ **落点归属在浏览器层原理上就观察不到**。

⇒ 处置：**层与层不能互相顶替** ——
浏览器层守「切走即中止」，vitest 层守「落点按会话 id 归属」
（那条「迟到 token」用例专门走**无缓冲的直写分支**，浏览器层够不着）。

### 4.4 ⭐⭐⭐ 分片脚本**空跑**却 `EXIT=0` ⇒ 「没跑」与「绿」必须能区分

第一版分片脚本在子 powershell 里用 `& npx @args` ⇒
`npx` 只打印了 Windows 的 banner，**一条用例都没跑**，而每片的 `EXIT=0`。
⇒ 若只看退出码，这一轮会报「6 片全绿、0 条失败」——**而实际跑了 0 条**。

⇒ 处置：改直调 `node node_modules/@playwright/test/cli.js`，
并给每片加**闸门**：`passed + skipped + failed` 必须等于该片的**预期条数**，
不等就打印「THIS SHARD IS NOT VALID」并计入失败。

> ⭐ 通用化（与 8-U 的「变异替换串是空串 ⇒ 跑了一遍基线」同源）：
> **「没跑」与「跑完没红」在退出码上完全一样** ⇒ 任何编排脚本都必须
> 有一个**可观测的正信号**证明它真的干了活。

### 4.5 ⭐⭐⭐ `await` 之后用 await 前的快照写回 ⇒ 期间的新写入**被整个抹掉**

浏览器级 6 片回归跑完时，本批新写的 e2e 用例**红了一次**，红因是
「第一段都没出现 ⇒ 夹具没生效」。⚠️ **这个红因是假的** ——
`error-context.md` 显示画布处于**空态**（`chat-empty-welcome` 在渲染）
而 `isStreaming` 还是 true ⇒ 夹具**生效了**，是**消息被抹掉了**。

真因：`stores/conversation.ts` 的 `fetchMessages` 在 `await getConversation(id)` 之后，
用**请求前抓的旧快照** `state.conversations` 写回 ⇒ 这期间用户发出的消息**被整个抹掉**
⇒ **提问在界面上凭空消失**。触发路径：左栏点会话会调 `fetchMessages`
⇒ 与「发消息」并发 ⇒ **后端越慢越容易撞上**（单跑必过、夹在重用例后跑就红）。

⭐⭐⭐ 修法的选择本身是个判断题：**新旧两份都是真的**
（服务端快照 = 更早的真相；本地消息 = 更新的真相）⇒
「覆盖」丢新消息、「整份放弃」丢旧问答 ⇒ **两个都会丢信息**
⇒ 正确动作是**合并**：服务端历史 **++** 本地独有的那几条（按 `id` 去重）。

### 4.6 ⭐⭐⭐ 「红」不一定是产品坏了 —— 红因是 **timeout** 而不是 assertion failed

D9 的守卫第一版**红了**，但红因是「用例超时 20000ms」而不是「断言不成立」⇒
**产品一行没动**，错在守卫自己：`let release = noop` → 在 promise executor 里
`release = resolve` → `return release` ⇒ **`return` 交出去的是那一刻的值**
（还是那个空函数）⇒ 后续对 `release` 的重新赋值**改不到已交出去的引用**
⇒ `release()` 永远调不到真 `resolve` ⇒ 3 条用例挂到 20s 超时。

⇒ 处置：交出去的是**对象**（`{ release: (v) => resolveFn(v) }`），不是值。

> ⭐ 通用化：**红先分诊**（断言错 / 契约变了 / 负载抖动 / 判据漂移 / 产品改动物 /
> **守卫自己写错**）⇒ 第六种的**判别信号**就是
> 「红因是 **timeout** 而不是 **assertion failed**」。

### 4.7 ⭐⭐⭐ 探针一旦开始「**复刻**产品逻辑」，它就会过期并开始**说谎**

8-V 的探针用「**复刻** DELETE 端点的两条 SQL」来模拟删除、用
`ensure_conversation` + `save_message` 模拟收尾落库
⇒ D2/D3 **修好之后**，它**仍然报**「resurrect_after_delete = True」
「checkpoint_interrupt_survives_delete = True」
⇒ 读报告的人会以为**缺陷还在** ⇒ 差点去**改已经正确的代码**。

⭐⭐⭐ 根因：**复刻 = 副本**。探针报告的是「**它自己写的那套逻辑**」，
不是「**产品当前的行为**」⇒ 产品改了，副本不会跟着改 ⇒ 副本永远是旧的
⇒ **它不是失明，它是反向说谎**（比失明更坏：失明会被发现，说谎会被采信）。

⇒ 处置：改成真调 `delete_conversation` / `persist_turn`；
重跑后它报告的是**真实产品行为**（不复活 / 没有孤儿行 / checkpoint 已清，残留行 **0**）。
⚠️ 走真路径会**继承产品的副作用**：真端点会创建进程级 checkpointer 单例
⇒ 其 aiosqlite 后台线程 ⇒ **探针打完结论却不退出** ⇒ 必须补收尾清理。

---

## 5. 顺手修掉的两处**假绿守卫**（8-U 遗留，本批按 Q4 修）

| 文件 | 假绿形态 | 修法 |
|---|---|---|
| `frontend/e2e/numberTruth.spec.ts:136-156` | ⭐ 夹具只有一个「等审批」的人 ⇒ 加载完成后的文案是「暂无员工在执行任务」，而**还没加载完**时文案**一字不差**也是这句 ⇒ 断言无法区分「数据到了」与「数据还没到」 ⇒ **数据没到就已经绿** | 夹具里**再加一个真在跑的人** ⇒ 加载后文案变成「1 名员工正在执行任务」⇒ 用**会重试**的 `toHaveText` 等它 ⇒ 等到即证明「数据已应用」；否定式也从「不含『正在执行任务』」改成**精确文本**（1 名 ≠ 2 名） |
| `frontend/e2e/identity.spec.ts:87-92` | ⭐ `if (await suggestions.count()) { …否定断言… }` —— `count` 是**读一次**的，推荐词**还没渲染**时它是 0 ⇒ 整块被跳过 ⇒ 那条否定断言**从未执行** | 先等**空态本身**渲染出来（`chat-empty-welcome` 可见）⇒ 此时 DOM 已定；否定断言改用 `allInnerTexts()` **无条件执行**（元素不存在时返回 `[]` ⇒ 校验空串 ⇒ 恒真，而那正是「确实没有推荐词」的正确结果） |

---

## 6. 变异登记（`scripts/dev/verify_e2e_catches_regressions.py`）

- 注册表：**892 → 900 条**（8-V 加 **8** 条；第 ⑧ 条是**收尾时补的**，对应 D9）。
- `--check-anchors`：✅ **900 条，锚点全部恰好命中 1 次**。
- `--only='[8-V]'` 子集实跑：**基线绿（2 个用例文件）⇒ 8/8 全部变红**，
  且**红因逐条指名道姓**（用 `--timings-out` 取到精确 nodeid / vitest 用例标题）。
  实测：基线 17.1s / 变异 49.0s / 每条 6.13s / 整轮 1.1 分钟
  ⇒ 8 条上界 ≈ 49s ≈ 0.8 分钟，落在最慢片 231 分钟 vs 上限 360 的余量内。

| 变异 | 打红的用例 |
|---|---|
| 落库前的存在性判据查错了对象 | `test_persist_turn_writes_when_conversation_exists`（**正向对照**那条） |
| 删除会话不清 checkpoint | `test_delete_conversation_clears_checkpoint` |
| 收尾落库改回直接建行 | `test_chat_stream_never_recreates_a_deleted_conversation` |
| token 落点改回当前选中会话 | `会话生命周期 · D1 写回按会话归属 > ⭐⭐⭐ 缓冲被中止后再来的迟到 token…` |
| 切会话不中止流 | `… > ⭐⭐ rail 的 onSelect / onCreate / onDelete 都必须先中止流` |
| 删除会话不同步 pending 横幅 | `… D4 删挂起会话 > ⭐⭐ 删掉一条挂起会话 ⇒ 横幅的目标列表里不再有它` |
| 删除会话不收缩翻页游标 | `… D5 删除后翻页游标 > ⭐⭐⭐ 删掉一条服务端行 ⇒ 游标减一`（+ 效果那条） |
| **写回用 await 前的旧快照** | `… D9 载入历史不许吃掉新消息 > ⭐⭐⭐ 载入历史期间用户发了消息 ⇒ 那条消息必须活下来…`（+ 旧问答那条 + id 去重那条；**「没有竞态时行为不变」那条正确保持绿**） |

### 6.1 ⭐ 修掉的**锚点漂移**（静默失效）

- 8-V 在 `ensure_conversation` 与 `save_message` 之间插了两个函数 ⇒
  既有 `[w8] 会话写入不提交` 那条的前瞻（`…def save_message`）**命中 0 次**
  ⇒ 那条变异**静默失效**（症状与「守卫没红」完全一样）。
  ⇒ 前瞻改成当前真正的后继（`def conversation_exists`），**目标与意图一字未改**。
- ⭐⭐ **`frontend/src/stores/conversation.ts` 是 CRLF** ⇒ 行尾锚点必须写 `\r?$`
  （不带 ⇒ 命中 0 次 ⇒ 静默失效）。
- ⭐⭐ 多行锚点必须**覆盖整个块**：只锚第一行 ⇒ 替换后**留下原来的参数行** ⇒
  语法错误（`unexpected indent`）⇒ 那是一条**无效变异**。

---

## 7. 回归数字（全部**实跑**，不是推断）

见 §9「收官数字」。

---

## 8. 本批**没有**做的（诚实登记）

| 项 | 原因 |
|---|---|
| D6（截断式重新生成只截本地） | 需要后端「截断到某条消息」端点 + checkpoint 重置 ⇒ 下一批 |
| D7（停止生成不落库） | 与 D6 同族 ⇒ 下一批 |
| 抽屉族 9 条 | Q3 决定单开一批 |
| P3 数字族 3 条 + e2e 竞态 13 处 | Q3 决定单开一批 |
| 名册卡徽标仍是 busy/idle 二值 | 登记为下一批 |
| 浏览器级**专属性质**的自动变异 | 变异脚本**跑不了 Playwright spec** ⇒ 只能手工逐条自证（§6.1 前的 M1/M2/M3） |

---

## 9. 收官数字

（见本文件末尾「附录 A：收官实测数字」）

---

## 附录 A：收官实测数字

> 全部**逐条实跑**，不是推断。8-V 收官于 2026-10-31。

### A.1 回归数字

| 项 | 结果 | 对比 8-U 收官 |
|---|---|---|
| 后端全量 pytest | **3358 passed / 0 failed / 5 skipped**（1070.86s ≈ 17:50） | 3350 ⇒ **+8**（本批新增 `test_conversation_delete_semantics.py` 8 条） |
| 前端全量 vitest | **81 文件 / 775 passed / 0 failed**（112.33s） | 80 文件 / 750 ⇒ **+1 文件 / +25 条**（`conversationLifecycle.test.ts` 21 ⇒ 25） |
| `npx tsc --noEmit` | **EXIT=0** | 同 |
| `npx tsc -p tsconfig.tests.json --noEmit` | **EXIT=0** | 同 |
| ruff（`app/ tests/ scripts/`） | **All checks passed!** | 同 |
| CI 预算核对（`ci_timeout_budget.py check`） | ✅ **entries 900 / 6 片 / 自洽**；最慢片 模型口径 420 分钟、实测口径 231 分钟 vs 上限 360 | entries 892 ⇒ **+8** |
| 变异注册表 | **900 条**；`--check-anchors` ✅ **900 条锚点全部恰好命中 1 次** | 892 ⇒ +8 |
| 变异实跑（`--only='[8-V]'`） | ✅ **8/8 全部变红**，红因逐条点名；基线 17.1s / 变异 49.0s / 每条 6.13s / 整轮 1.1 分钟 | 8-U 是 12/12 |

### A.2 浏览器级（6 片 · 端口 19220~19225 / 13320~13325 · 184 条）

| 片 | specs | 结果 |
|---|---|---|
| 1 | shell / views / taskflow / sidebarCount | **34 / 34** ✅ |
| 2 | office / workforce / workspace / approvals / observability | **34 / 34** ✅ |
| 3 | documents / docs / graph / identity / displayNames / hitl | **32 / 32** ✅ |
| 4 | admin / extensions / permissions / permissionVisibility / rolePermissions / actionBusAudit | 首跑 **15 passed + 18 failed** ⇒ **换端口单独复跑 33 / 33 全绿** ✅ |
| 5 | chat / chatDegraded / conversations / conversationSearch / countSemantics / entryOutcome / dashboard / dagCanvas | **31 passed / 3 skipped**（3 个 skip = 「需要检索」档，本机 bge-m3 权重读不出 ⇒ 按设计跳过） |
| 6 | fetchState / numberTruth / pendingBanner / promiseHonesty / **conversationLifecycle** | **17 / 17** ✅（含本批新增的 2 条） |

**合计：184 条 ⇒ 181 passed / 3 skipped / 0 failed。**

⚠️ **片 4 那 18 条红的定性（必须写清楚，不能只报"复跑就绿"）**：
红因**全部**是 `page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:13323/`
⇒ 该片的 **vite dev server 中途挂了** ⇒ 页面根本没打开 ⇒ 用例在第一步就红。
⇒ 这是**环境**问题（本机空闲内存长期 < 1.1GB ⇒ 进程被 Windows 以 `0xC0000409` fail-fast 杀掉，
   或 vite 直接退出），**不是产品缺陷**。
⇒ 处置：换一对新端口单独复跑 ⇒ **33/33 全绿** ⇒ 同一份代码、同一批用例，只是换了个端口。

### A.3 本批自己踩到的两个"工具说谎"（已修）

- ⭐⭐⭐ **探针复刻了产品逻辑** ⇒ D2/D3 修好之后它**仍然报"缺陷还在"**
  ⇒ 一个会**反向说谎**的诊断器（比失明更坏：失明会被发现，说谎会被采信）。
  ⇒ 改成真调 `delete_conversation` / `persist_turn` ⇒ 重跑后报告的是**真实产品行为**
  （Q1 不再复活 / Q2 没有孤儿行 / Q3 checkpoint 已清，残留行 **0**）。
- ⭐⭐ **依赖契约守卫抓到探针直接 import 了 `typing_extensions`** ⇒ 查全仓后发现
  **只有这一个文件**这么写（`app/graph/state.py`、所有 `app/learn/**`、其他探针、测试
  一律用 stdlib `from typing import TypedDict`）⇒ 改成 stdlib，与全仓一致，
  也不必给 `requirements.txt`（必须纯 ASCII 的运行时清单）加一条只服务于开发脚本的依赖。

