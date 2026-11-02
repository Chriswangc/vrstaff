# 浏览器级模块审计报告 · 批次 8-Q

> 日期：2026-10-31
> 主题：**同一份数据的每个渲染点都要同一口径 —— 清单式守卫改成推导式 + 效果级判据**
> 配套规格：`specs/render-point-consistency-spec.md`
> ⚠️ 本批的**问卷为 60 秒超时自动选中推荐项** ⇒ 决策来源是**自动选择**，
> **不是用户确认**；用户随时可改。
> ⚠️ 本批**只改了工作区**，**未提交、未推送、未对外暴露**。

---

## 0. 一句话

> 前四个批次（8-N / 8-O / 8-P / 8-Q 的前半）都在修**同一族**缺陷：
> **同一份数据被多个组件渲染，每个渲染点各写各的**。
> 8-N 修了 actor 漏了第三个渲染点，8-O 补上 actor 漏了 status，8-P 统一了窗口却手写了两处清单。
>
> 本批的结论是：**光修不够，得改判据** ——
> 旧判据「该组件被某个测试 import 过」是一条**弱代理**，
> 而查出的活缺陷恰恰**既在清单里、又被 import 过** ⇒ 结构上抓不到。
>
> ⇒ 判据换成三层：**推导式**（清单 == 推导结果）/ **效果级**（走没走真相源）/ **元守卫**（清单只许住一处）。

---

## 1. 活缺陷（3 条，均由本轮亲自读码复核确认，非采信子代理转述）

| 编号 | 缺陷 | 位置 | 修法 |
|---|---|---|---|
| **G-44** | 编排页事件流水把**状态**直接插值 ⇒ 摊裸英文枚举 | `frontend/src/components/pages/OrchestrationPage.tsx::eventLines()` | 内联查 `STATUS_LABELS[e.from_status as TaskStatus] ?? e.from_status`（与任务台/员工工作台**逐字同款**） |
| **G-45** | 审批 toast 的「未变更」分支摊裸**审批状态**枚举 | `frontend/src/components/WorkforceView.tsx:284` 与 `:309` | `${APPROVAL_LABELS[row.status] ?? row.status}` |
| **G-46** | 拒绝 toast 摊裸**动作结局**枚举 | `frontend/src/components/WorkforceView.tsx:304` | `已拒绝, 动作状态将标记为「${ACTION_LABELS.REJECTED}」` |

### 1.1 已剔除的误报（如实记录）

子代理报的「编排页『待审批 N』前端自己数已加载行」—— 复核后确认**不是缺陷**：
那是**当前选中任务**的动作数（`selectedActions`），
与 MessageDock 的**全局**待批徽标不是同一个量，语义正确。

---

## 2. 判据升级：三层

| 层 | 判据 | 落在哪 |
|---|---|---|
| ① 推导式 | 手写清单必须 **==** 从源码推导出的渲染点集合（双向对账） | `backend/tests/test_render_point_consistency.py::test_t1_*`（9 族参数化） |
| ② 效果级 | 每个推导出的渲染点必须**走该族的真相源** | 同文件 `test_t3_*` + `frontend/tests/displayNames.test.tsx`（+5 条） |
| ③ 元守卫 | 渲染点清单**只许**住在 `backend/tests/render_points.py` 一处 | 同文件 `test_t4_*` |

**新建共享层 `backend/tests/render_points.py`**（核心逻辑住独立模块，
理由同 `tests/_mcp_guard.py`：变异改测试文件时不会顺手把判据删掉）：

- 扫描范围：`components/` + `shell/` + 顶层 `App.tsx`
  ⇒ 修掉 8-O「硬过滤 `components/` 前缀」造成的**结构性盲区**（shell/ 下 4 个 + App.tsx 永远进不了任何清单）。
- 剥注释用**正则**且**位置保持**（等长空白替换）：
  Python `tokenize` 不认 `//`（那是整除运算符）⇒ 一行都剥不掉；
  删掉而不是等长替换会把 `STATUS_LABELS[ev.to_status]` 变成 `STATUS_LABELS[ ev . to_status ]`。
- 9 个族（声明清单 == 推导清单，已逐族对账一致）：
  `employees`(9) / `approvals`(3) / `selected_events`(3) / `selected_actions`(3) /
  `employee_stats`(2) / `tasks`(3) / `documents`(5) / `transfer`(2) / `observability_snapshot`(1)。
- `Property.scope` 区分**宿主**与**内容渲染者**（转人工族：宿主 `ChatWindow` 只传 prop）。

**既有守卫改造**（规则只写一处）：

- `backend/tests/test_promise_honesty.py`：删 5 条跨源判据 ⇒ **上收**为族性质；
  helper 改别名到 `rp.*`；单点断言目标收编进 `rp.PATHS`。
  ⇒ **条数 16 → 11**（覆盖面反而扩大：对手写清单的 2~3 个点 ⇒ 对**所有推导出的渲染点**统一施加）。
- `backend/tests/test_permission_capability_visibility.py`：3 份清单接共享模块；
  T6 保留**覆盖度**信号（被 import）并注明与效果级**互补不顶替**。

---

## 3. ⭐ 本批顺手修掉的一个**守卫缺陷**（自证，不是顺手）

`selected_actions` 族原用 `requires_field("RISK_LABELS")` 要求「必须用标签表」。
而 `requires_field` 只问"这个标识符在文件里出现过吗" ⇒ **import 行就足以满足它**
⇒ 把那一列的查表整个删掉也照样通过 ⇒ 这是一条**空判据**。
（与 8-O 那条「被 import 过」的弱代理是**同一族病，只是低了一层**。）

⇒ 新增 `requires_lookup_property(labels)`：要求存在**真的** `LABELS[...]` 表达式，import 行不满足。
⇒ 用一条变异（删掉审计表的 `RISK_LABELS[v]?.text ?? v`）证明它**会红**。

---

## 4. 浏览器层：ActionBus 审计流水页签

**新建 `frontend/e2e/actionBusAudit.spec.ts`（4 条）**，
并把 `office.spec.ts` 里那条**二选一**断言删掉 ——
`emptyHint.or(table).first()` 在「空态出现」与「表格出现」**两种形态下都通过** ⇒ 检出能力为零。

| 用例 | 断言 |
|---|---|
| 动作账本 | 6 个表头齐全；风险档 = 「外部副作用」且**不含** `EXTERNAL`；结局 = 「待审批」且**不含** `PENDING_APPROVAL`；高风险行有 `audit-row-highrisk`；幂等键被截断（带 `…`、不含整条、长度有界）；待审批计数徽标 = 「待审批 1」 |
| 事件流水 | 状态迁移是中文（`已规划 → 执行中`），**不含** `PLANNED` / `EXECUTING`（G-44 的浏览器级兜底） |
| 「去审批」入口 | 按钮存在、文案是「去审批」、点了**真的**落到审批中心 |
| 空库 | 明确空态 + **没有**表格（`toBeHidden`，不是"不存在"） |

**为什么用路由拦截而不是等后端造数据**：完整链路已由 `taskflow.spec.ts` 走真链路覆盖；
这里要验的是**面板的渲染**，那些依赖"恰好有一条 EXTERNAL + PENDING_APPROVAL 的动作"。
⇒ 拦的只是**载荷**；页面是真浏览器，组件是真组件。

### 4.1 ⚠️ 踩到的坑：拦截 glob 会误伤 **vite 提供的源码模块**

第一条 `api/tasks` 前缀的 glob 把 vite 的源码模块
`http://localhost:13211/src/api/tasks.ts` **一起匹配上**（两者同形！）
⇒ 那个模块请求被 fulfill 成 JSON ⇒ 前端模块图当场断掉 ⇒ **整个应用外壳挂不上**。
症状极具欺骗性：`module-rail` 永远不出现、4 条用例**全在第一步**就红，
看起来像"登录态坏了"，真因却在拦截规则。

⇒ 改用 **URL 判定函数**（只认 `/api/tasks` 与 `/api/tasks/...` 的 pathname）。

### 4.2 浏览器层的**自证**（逐条变红，字节级还原）

| 变异 | 期望 | 实测 |
|---|---|---|
| 事件流水的 `from_status` 摊成裸枚举 | 事件流水用例红 | ✅ 红因正确：`事件流水里摊出了裸英文枚举 PLANNED`（收到 `PLANNED → 执行中`） |
| 审计表**风险档列**不查标签表 | 动作账本用例红 | ✅ 红因正确：`风险档摊出了裸英文枚举 EXTERNAL` |
| 审计表**结局列**不查标签表 | 动作账本用例红 | ✅ 红因正确：`结局摊出了裸英文枚举 PENDING_APPROVAL` |

⇒ 每次变异后按 **SHA-256** 校验目标文件**逐字节还原**（`OrchestrationPage.tsx`
哈希回到 `44E7D1B7…`、11149 字节、0 CRLF）。

---

## 5. 变异自证（注册表 `[8-Q]` 6 条，逐条实跑变红）

`--check-anchors`：**851 条全部锚点恰好命中 1 次**（845 → 851）。

| # | 变异 | 打在哪 |
|---|---|---|
| 1 | 编排页事件流水摊裸状态枚举（G-44） | `OrchestrationPage.tsx` |
| 2 | 审批 toast 摊裸审批状态（G-45） | `WorkforceView.tsx`（锚点靠独有的「不能再批」区分两条同款分支） |
| 3 | 拒绝 toast 摊裸动作枚举（G-46） | `WorkforceView.tsx` |
| 4 | 渲染点扫描漏掉 `shell/` | `backend/tests/render_points.py` |
| 5 | 审计表风险档不查标签表 | `OrchestrationPage.tsx` |
| 6 | 渲染点路径硬编码在测试文件里 | `backend/tests/test_promise_honesty.py` |

实测（子集口径 `--only "[8-Q]"`）：**6/6 变红**，基线 55.0 秒 / 变异 186.6 秒 /
每条 31.10 秒 / 整轮 4.0 分钟。

---

## 6. 收官数字

| 层 | 结果 | 对比 8-P |
|---|---|---|
| 后端 pytest（全量） | **3297 passed / 0 failed / 5 skipped**（1142.83s = 19:02） | 3267 → 3297 |
| vitest（全量） | **75 文件 / 691 passed**（120.39s） | 686 → 691 |
| 浏览器级（3 片，换端口） | **163 passed / 2 skipped（165）** —— S1 59+2skip / S2 52 / S3 52 | 160+2skip → 163+2skip |
| 两套 tsc | `tsc --noEmit` EXIT=0 / `tsc -p tsconfig.tests.json --noEmit` EXIT=0 | 同 |
| 变异注册表 | 845 → **851** 条；`--check-anchors` ✅；`[8-Q]` **6/6 变红**（且点名用例） | 845 → 851 |
| CI 预算 | `ci_timeout_budget.py check` ✅ 预算与上限自洽 | entries 845 → 851 |

### 6.1 浏览器级 3 片的端口与一次环境抖动（如实记录）

| 片 | 后端端口 / 前端端口 | 结果 |
|---|---|---|
| 1/3 | 19121 / 13221 | 59 passed / 2 skipped（6.5m） |
| 2/3 | 19122 / 13222 | ⚠️ **首跑 13 passed 后整片红**（`ERR_CONNECTION_REFUSED` ⇒ vite 被 Windows fail-fast 杀掉；启动时空闲内存仅 **546MB**） |
| 2/3（重跑） | 19124 / 13224 | **52 passed**（4.6m） |
| 3/3 | 19125 / 13225 | **52 passed**（3.9m） |

⇒ 2 skipped 是 `chat.spec.ts` 里「需要检索」那两条 ——
**本机检索链路不可用**（bge-m3 权重读不出 + 空闲内存 < 6GB 门槛）⇒ 按设计 skip，**非本批引入**。

### 6.2 变异自证的**红因点名**（逐条，不是"变红"就完）

| 变异 | 实测打红的用例 |
|---|---|
| 编排页事件流水摊裸状态枚举（G-44） | `test_t3_...[selected_events-from_status 必须经 STATUS_LABELS 内联查表]` + vitest `编排页的事件流水: 裸英文状态不得出现在界面上` |
| 审批 toast 摊裸审批状态（G-45） | vitest `审批状态未变更时, toast 必须显示中文而不是裸英文枚举` |
| 拒绝 toast 摊裸动作枚举（G-46） | vitest `拒绝后的 toast 不得出现裸英文动作枚举` |
| 渲染点扫描漏掉 `shell/` | `test_t1_...[documents]` + `test_t1_...[employees]`（**恰好是**有 shell/ 渲染点的两个族） |
| 审计表风险档不查标签表 | `test_t3_...[selected_actions-必须用 RISK_LABELS 查表]`（**不是**旧的那条 `requires_field` 变体 ⇒ 证明空判据真的被修掉了） |
| 渲染点路径硬编码在测试文件里 | `test_t4_no_hardcoded_render_point_paths_outside_shared_module` |


---

## 7. 已知边界（如实记录，不假装覆盖）

- **字段名 `status` 跨族重载**（审批 `pending`/`approved`/… vs 任务 `PENDING`/`PLANNING`/… vs 员工 `busy`/`idle`）
  ⇒ 词法层面分不出"这个 `.status` 是哪一族的"
  ⇒ **审批状态的中文化只在效果层（vitest + 浏览器层）判**，源码层不硬判
  （实测硬判会让 `MessageDock` 的 `e.status === 'busy'` 假红）。
- **词法推导是超集不是精确集合**：假阳性（只读 action、只 import 类型）可接受 ——
  性质检查只在文件**真的渲染该族字段**时才触发 ⇒ 不会假红；
  但**同名不同源**（`useOfficeStore` vs `useWorkforceStore` 的 `employees`）必须用 `exclude` 分开。
- **浏览器级性质没有 vitest/pytest 兜底**（变异跑器只支持 pytest 与 vitest，跑不了 Playwright spec）
  ⇒ 浏览器层的 4 条已**手工逐条变红自证**（见 §4.2）。

---

## 8. 收官表（实测）

见 §6。

---

## 9. 本批踩到的坑（值得记下来）

1. ⭐ **拦截 glob 会误伤 dev server 的源码模块**（`/src/api/tasks.ts` 与 `/api/tasks` 同形）
   ⇒ 整个应用外壳挂不上，4 条用例**全在第一步**就红 ⇒ 症状像"登录态坏了"，真因在拦截规则。
2. ⭐ **JS/TS 块注释里写 `**/` 会提前闭合注释** —— 本批**踩了两次**
   （第一次是注释、第二次是修注释时又写回去）⇒ 报错是 `TS1005` + 一串 `TS1127`，完全指不到真正的原因。
3. ⭐ **`Path.write_text()` 在 Windows 是文本模式** ⇒ `\n` 被翻成 `\r\n`
   ⇒ 把 LF-only 文件整份改成 CRLF（git diff 显示"整份都变了"）。
   ⇒ 任何"改完再写回原文件"的脚本必须用 `read_bytes()` / `write_bytes()`。
4. ⭐ **变异脚本被中途杀掉 ⇒ 变异残留** ⇒ 后续断言以「产品坏了」的假象变红。
   ⇒ 取消后必须做残留体检（覆盖 `backend/app` + `frontend/src` + `backend/tests`，
   按**变异后的特征字面量**扫，且要区分代码与注释）。
   ⇒ 本批收尾时扫了 5 个特征串 ⇒ **0 命中** ⇒ 工作区干净。

