# 规格 · 挂起追问的横幅必须说真话（批次 8-I）

> 日期：2026-10-30
> 目标模块：知识库模块 · 应用左栏「会话」组（顶部横幅）
> 性质：**界面上出现的信号，必须覆盖它声称的那个集合的全部成员**
> 前置：批次 8-H（侧栏分组计数）已收官（137 条浏览器用例全绿）

---

## 1. 事实基线（探针实测，非推理）

探针：`backend/tests/zzprobe_pending.py`（临时，收工后删）。
种子：admin 自己 60 条会话（`updated_at` 最新的 50 条 + 最旧的 10 条），
其中**最旧的那 1 条** `pending_interrupt = 1` ⇒ 排序 `updated_at DESC` ⇒ 它落在**第二页**。

| 事实 | 实测值 |
|---|---|
| 第一页返回行数 | 50 |
| ⭐ **第一页里 `pending_interrupt = 1` 的条数** | **0** |
| 第二页里 `pending_interrupt = 1` 的条数 | 1 |
| 响应顶层字段 | `conversations` / `mine_count` / `others_count` / `total` |
| ⭐ **有没有「挂起总数」的聚合字段** | **没有**（`[k for k in body if 'pending' in k.lower()]` = `[]`） |
| 单条详情接口带 `pending_interrupt` 吗 | 带（但前端**不逐条**拉详情） |

### 1.1 前端怎么算的

`frontend/src/components/Sidebar.tsx:146`

```ts
const pendingConversations = useMemo(
  () => conversations.filter((c) => c.pending_interrupt),
  [conversations],
)
```

`conversations` = **已加载的那一页**（≤ 50）⇒ 挂在第一页之外的挂起会话**根本不在这个集合里**。

---

## 2. 缺陷定义

### G-9 · 挂起追问的横幅只数**已加载的那一页** ⇒ 该提示**整个消失**

- 横幅写「有 N 个对话在等你补充信息」⇒ 用户读作**全部**等我补充的对话。
- 实际 N = **已加载页里** `pending_interrupt` 的条数。
- ⇒ **挂起对话排在第一页之外时，横幅整个不渲染**
  （`{pendingFirst && …}` ⇒ `pendingFirst` 为 `undefined`）。
- ⚠️ **比 G-4 更重**：G-4 是"数字错"，G-9 是**信号缺失** ——
  那条对话从此"半死不活"，而**这个横幅存在的理由正是让它可见**。

### G-9b · 就算只补「数量」也修不好 —— 「去补充」会跳到**空白**

- 横幅的「去补充」调 `onSelect(pendingFirst.id)` ⇒ `setActive(id)` + `fetchMessages(id)`。
- `stores/conversation.ts::fetchMessages` 第一行：
  ```ts
  const conv = state.conversations.find((c) => c.id === id)
  if (!conv || conv.messages.length > 0) return   // ← 找不到就**直接返回**
  ```
  ⇒ 目标会话**不在已加载列表里** ⇒ 正文**永远不会去拉**。
- 而 `activeMessages` 是
  `conversations.find(c => c.id === activeConversationId)?.messages ?? []`
  ⇒ 那行不在列表里 ⇒ ChatWindow 渲染**空数组** ⇒ **跳过去是一片空白**。
- ⇒ 所以「补一个计数」是不够的，**必须同时让目标会话可被载入**。

---

## 3. 修法

### 3.1 后端：`GET /api/conversations` 增加两个字段

```python
"pending_count": pending_count,              # 我名下挂起会话的**总数**(不受分页限制)
"pending_conversations": pending_rows,       # 挂起会话的**摘要列表**(id/title/时间), 供前端跳过去
```

⭐ **口径必须与产品逐字一致**：横幅说的是「**等我**补充」⇒ 只算**我的**挂起会话
⇒ **可见范围 × 归属**（与 8-H 的 `mine_count` 同一个复合）：

```sql
WHERE (? = 1 OR c.user_id = ?)            -- 与列表**同一**可见范围
  AND (c.user_id IS NULL OR c.user_id = ?) -- 归属: 缺省即自己
  AND c.pending_interrupt = 1
```

- admin（flag=1）：可见=全部 ⇒ 自己的 + 无归属的挂起会话都算 ⇒ **别人的不算**（不是等 admin 补的）。
- viewer（flag=0）：可见=自己 ⇒ 无归属那条**不可见** ⇒ **不计入**（8-H 踩过的坑，不能再踩）。
- `pending_conversations` 按 `updated_at DESC` 取（与列表同序 ⇒ 跳的是**最近**那条，与旧行为一致），
  数量设上限（20）—— `pending_count` 始终是**真总数**。

⚠️ `total` / `mine_count` / `others_count` **语义不变**（只加不改 ⇒ 老前端不受影响）。

### 3.2 前端：横幅用真总数，且**跳得到**

- store 存 `pendingCount` / `pendingConversations`（后端没给 ⇒ `undefined` ⇒ 退回旧口径）。
- 横幅**存在性** = `pendingCount > 0`（或后端没给时用已加载页里的挂起数）。
- 横幅**文字**用 `pendingCount`（真总数）。
- 「去补充」的**目标**：
  1. 优先：已加载列表里的挂起会话（旧行为，逐字保留）；
  2. 否则：后端给的 `pending_conversations[0]` ⇒ ⭐ **先把这一行补进列表**。

### 3.3 ⭐ 前端：补行必须发生在 `setActive` 里（唯一的切换漏斗）

- `setActive(id)` 是"切到某条会话"的**唯一入口** ⇒ 在这里判断：
  - 这条**已在**列表里 ⇒ 原样切；
  - 不在 ⇒ 从 `pendingConversations` 里找到摘要 ⇒ **补进列表**（带 `messages: []`）⇒ 再切。
- ⇒ 补完行之后，`fetchMessages` 能找到它 ⇒ 正文会拉 ⇒ ChatWindow 有内容 ⇒ **不空白**。
- ⚠️ 补的行放在**列表最前** ⇒ 用户点了"去补充"就能**看见**它。
- ✅ `loadFromServer(append)` **本来就按 id 去重**（`seen` Set）⇒ 之后翻到它所在的那页**不会重复**。

---

## 4. 守卫（必须能红）

| 层 | 文件 | 钉的性质 |
|---|---|---|
| ① **后端口径** | `backend/tests/test_conversation_pending_counts.py`（新） | admin 的 pending_count 正确；**别人的挂起不算**；viewer 只算自己的；无归属对 viewer **不计入**；**不受分页限制**；`pending_conversations` 带得出 id；空库为 0 |
| ② **前端渲染/状态** | `frontend/tests/pendingBanner.test.tsx`（新） | 横幅用**真总数**；后端没给时退回旧口径；**列表外的挂起会话也能被选中且不空白**（补行）；后端没给摘要时退回旧目标 |
| ③ **浏览器级** | `frontend/e2e/pendingBanner.spec.ts`（新） | 挂起会话排在**第一页之外**时横幅**仍然出现**且数字是真实的；点「去补充」能**跳到那条会话**（不是空白） |

⭐ **浏览器级那条必须造超过一页的数据** —— 只有挂起会话排在第一页之外时，
"横幅出不出来"才会分叉 ⇒ 不造够数据，用例**碰不到它要守的性质**。

⭐ **变异必须逐条实跑证明能红**（注册表进 `verify_e2e_catches_regressions.py`）。

---

## 5. 验收判据

- 浏览器级：造 51+ 条会话、让挂起的那条排在最后 ⇒ 横幅**出现**且写的是真实条数；点「去补充」跳过去能看到那条会话（**不是空白**）。
- 后端全量 pytest 绿；前端 vitest / tsc / ruff 绿。
- 三处数字（报告 / CHANGELOG / AGENTS.md）一致。

---

## 6. 风险与边界

- ⚠️ **接口形状变更**：`GET /api/conversations` 多两个字段 ⇒ **只加不改**，老前端不受影响；
  新前端**必须容忍字段缺失**（后端没升级时退回旧口径）⇒ 读取要用 `?? 旧口径兜底`。
- ⚠️ **补行的副作用**：列表里会多出一条不在第一页的会话 ⇒
  ① 8-H 的分组计数来自**后端总数**，不受影响 ✅；
  ② ⭐⭐ **`conversations.length` 从此比「服务器给的行数」多 1** ⇒ **两个数**从同一处派生：
     - **翻页 offset** 必须用**服务器给的行数**（新增 `serverRowsServed`）
       ⇒ 用数组长度 ⇒ offset 多 1 ⇒ **中间那一条会话被静默跳过**（用户永远看不到它）；
     - **底部「已加载 X / Y 条」** 必须**继续用** `conversations.length`
       ⇒ 补进去的那条**确实显示在界面上** ⇒「已加载 51 / 71」是**真话**；
       改成 50 才是**谎报**。
     ⇒ ⚠️ 两个口径**不能互相顶替** —— 顶替了就必有一处变成谎报（报告 §6.4）。
- ⚠️ **`pending_conversations` 有上限（20）**：横幅的**数字**用 `pending_count`（真总数），
  跳转目标用列表第一条 ⇒ 超过 20 条挂起时**仍然能跳**、数字**仍然是真**。
- ⚠️ **内存限制**：本机空闲内存长期 < 2GB ⇒ 浏览器级必须分片跑，
  且后端全量 pytest **不得**与浏览器回归并发。
