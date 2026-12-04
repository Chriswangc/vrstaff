# 规格 · 全站「计数 / 信号」口径必须单一（批次 8-L）

> 日期：2026-10-30
> 目标模块：全站 —— 任务台 / 审批中心 / 通知抽屉 / 右下角角标 / 员工工作台 / 概览大盘 / 运行大盘 / 观测页
> 性质：**界面显示的数，必须是后端真的统计的那个范围**
> 前置：批次 8-K（会话搜索跨页）已收官

---

## 1. 事实基线（探针实测，非推理）

探针：`backend/tests/zzprobe_counts.py`（临时，收工后删）。
⭐ 探针自己也会骗人 —— 本轮实测中它错了两次，都已修正（见 §6.1）。

| 编号 | 事实 | 实测值 |
|---|---|---|
| [A] | 大盘 KPI「提问」vs 趋势图 30 天窗口 | **全量 3** / **窗口内 2** ⇒ 同屏两个范围 |
| [B] | 5001 条提问时热点覆盖 | 只覆盖**最近 5000 条**（老提问完全不在热点里） |
| [C] | 真实 ingest 形态下 error/processing 文档的 `chunk_count` | **0** ⇒ 失败文档**只**污染 `doc_count`，不污染 `chunk_count` |
| [D] | trace 保留期 | **7 天** ⇒ 20 天前那行在 30 天窗口能查到，保留期清理后消失 ⇒ 「近 30 天」后 23 天**恒空** |
| [E] | 真实 60 条任务 → `GET /api/tasks` | 返回 **50 行**，响应体**无 `total` 字段** |
| [E2] | 真实 60 条 pending 审批 → `GET /api/approvals` | 返回 **50 行** |
| [F] | 大盘 `doc_count` vs 文档页（**同一 viewer 身份**） | **4**（无权限过滤）vs **3**（有权限过滤） |

### 1.1 旧实现长什么样

- `GET /api/tasks` / `GET /api/approvals` 返回**裸 list**（`limit=50`）
  ⇒ 前端只能拿 `.length` 当"总数" ⇒ 数据量超过 limit 时那个数**永久封顶**。
- 大盘 `doc_count` 走 `SELECT COUNT(*) FROM documents` ⇒ **绕过权限过滤**。
- 大盘 KPI `question_count` 走 `COUNT(*)`（全量），趋势图走 30 天窗口，热点走 `LIMIT 5000` 采样
  ⇒ **同屏三个"提问量"三个范围**，而顶栏副标题声称「每 30 天滚动窗口」。
- trace 面板写死「近 30 天」，而保留期只有 7 天。
- 前端多处**自己写死**天数（第二份真相源）。

---

## 2. 缺陷定义

### G-14 · 任务 / 审批徽标**封顶在 50**

列表接口有 `limit=50`，裸 list 时前端只能拿 `.length` 当"总数"
⇒ 真实 60 条时界面写「任务台 (50)」，而库里其实有 60 条。
⇒ 用户以为只剩 50 个待办，剩下的**永远不被处理**。

### G-15 · 大盘「文档总数」有两个口径

大盘 4 / 文档页 3（同一身份）⇒ 同一产品两个同名不同义的「文档总数」。

### G-16 · trace「近 30 天」名不副实

保留期 7 天 ⇒ 30 天窗口后 23 天**恒为空** ⇒ 面板写「近 30 天」是在撒谎。

### G-17 · 大盘同屏三个「提问量」三个范围

KPI 全量 / 趋势 30 天 / 热点 LIMIT 5000 采样，而副标题声称「每 30 天滚动窗口」。

### G-18 · 前端自己写死「N 天」

后端窗口一改，界面就在撒谎 ⇒ 前端写死的每个 N 都是**第二份真相源**。

### G-20 · 计数徽标在**渲染层**又封一次顶（本批新发现）

⚠️ G-14 修好之后才暴露：后端把精确总数送到前端，antd 的 `Badge` 默认
`overflowCount=99` ⇒ **137 被渲染成「99+」**。
⇒ 「50」是在撒谎（它看起来像个精确值），「99+」至少诚实，但**换了个数字继续封顶**，
而且同屏出现两个数（通知抽屉写 137 / 角标写 99+）。

### G-19 · 遗留项（本批**不做**）

图谱视图标题写「全量」，实为 `LIMIT 300` + 权限过滤后的子集。
⇒ 已知但不在本批范围（改动面在图谱视图，不在计数口径主链上）。

---

## 3. 修法

### 3.1 后端：补真值（而不是让前端猜）

- `app/tasks/repo.py`：新增 `count_tasks` / `count_active_tasks` / `count_approvals`
  ⇒ 过滤条件与对应 `list_*` **逐条一致**（否则两个数不是同一个集合）。
- `app/api/tasks.py`：`GET /tasks` → `{"tasks", "total", "active_total"}`；
  `GET /approvals` → `{"approvals", "total"}`（裸 list → 对象，与 `/api/conversations` 同惯例）。
- `app/observability/tracer.py`：新增 `effective_trace_window_days(requested)`
  ⇒ 窗口按 `TRACE_RETENTION_ENABLED` / `TRACE_RETENTION_DAYS` 收敛（保留期关掉时返回请求值）；
  `aggregate_traces` / `aggregate_llm_cost` 下发 `window_days`。
- `app/api/dashboard.py`：新增 `_permitted_documents(user)`
  ⇒ 走 `permissions.row_adapter.to_checkable_doc` + `retrieval_filter.compute_permitted_doc_ids`
  **唯一实现**（ADR-0003 纪律），文档类数字全部同源；
  提问量三处统一到同一 30 天窗口；采样截断时下发 `hot_truncated` 如实告知。

### 3.2 前端：照实显示

- `api/tasks.ts`：`TaskListResponse` / `ApprovalListResponse`（响应体形状跟着后端走）。
- `stores/workforce.ts`：`tasksTotal` / `tasksActiveTotal` / `approvalsTotal` / `tasksScope`
  ⇒ **一次响应同时落数据与总数**；失败分支 total 归零（403 与 500 两条路径都清）。
- 组件：`WorkforceView`（任务台/审批中心徽标）、`NotificationDrawer`、`MessageDock`、
  `EmployeeWorkspace`（**scope 校验**：共享槽位里的数不属于这个员工时显示「—」）。
- 窗口文案：全部读后端 `window_days`，前端**不写死天数**。

### 3.3 ⭐ 渲染层：`CountBadge`（本批新增组件）

`frontend/src/components/CountBadge.tsx` —— antd `Badge` 的唯一入口，
`overflowCount` 拉满 ⇒ 计数**照实显示**。
⭐ 收进组件而不是写在两个调用点，是为了让它成为**单一真相源** + 一处**防回退闸**
（守卫扫描 src：任何 `<Badge count=` 写法都让守卫变红）。

---

## 4. 守卫（三层）

| 层 | 文件 | 条数 | 守的性质 |
|---|---|---|---|
| 后端 pytest | `backend/tests/test_count_semantics.py` | 19 | 端点下发 total / 窗口按保留期收敛 / 大盘文档数与文档页同集合 / 提问量同窗口 / 采样截断如实告知 |
| 前端 vitest | `frontend/tests/countSemantics.test.tsx` | 12 | store 落 total / 不许 `.length` 顶替 / scope 校验 / 角标 / 徽标 / **不许写死天数** |
| 前端 vitest | `frontend/tests/countBadge.test.tsx` | 5 | 徽标精确显示 / 溢出阈值 / **src 下只有 CountBadge 能导入 Badge** |
| 浏览器 e2e | `frontend/e2e/countSemantics.spec.ts` | 4 | 任务台徽标**超过一页时也不封顶**（真造 60 条）/ 窗口天数来自后端 / 大盘文档数与文档页行数同集合 |

---

## 5. 变异自证

注册表新增 **15 条** 8-L 条目（`backend/scripts/dev/verify_e2e_catches_regressions.py`），
命名一律带 `[8-L]` 前缀，子集口径 `--only "[8-L]"`。
每条只破坏**一个**性质，好让"变红"能指到具体那条。

| 面 | 变异 | 应红的用例 |
|---|---|---|
| 后端 | `/api/tasks` 的 total ← `len(rows)` | `test_api_returns_total_in_response_body` |
| 后端 | `active_total` ← 0 | `test_api_returns_active_total` |
| 后端 | `/api/approvals` 的 total ← `len(rows)` | `test_api_returns_total_for_approvals` |
| 后端 | trace 窗口不再按保留期收敛 | `test_window_is_capped_by_retention` |
| 后端 | 下发的 `window_days` ← 30 | `test_summary_reports_the_window_it_used` |
| 后端 | 大盘文档数关掉权限过滤 | `test_doc_count_matches_documents_page` |
| 后端 | 趋势图用了另一个窗口 | `test_question_count_and_trend_share_the_same_window` |
| 后端 | 采样截断不告知 | `test_hot_sample_is_reported_and_truncation_is_flagged` |
| 前端 | store 的 `tasksTotal` ← `.length` | `listTasks 的 total 与 active_total 必须原样落到 store` |
| 前端 | store 的 `approvalsTotal` ← `.length` | `listApprovals 的 total 必须落到 store` |
| 前端 | 角标 ← `approvals.length` | `messageDock` 的角标用例 |
| 前端 | 任务台页签徽标 ← `tasks.length` | `任务台页签徽标` |
| 前端 | 员工工作台不校验 scope | `scope 不匹配时显示"—"` |
| 前端 | `COUNT_OVERFLOW_THRESHOLD` ← 99 | `三位数必须精确显示` |
| 前端 | 窗口天数写死在 JSX | `src 里不得出现写死的「近 N 天」` |

---

## 6. ⭐ 本批的两条自我纠正

### 6.1 ⭐ 探针自己也会骗人

- [C] 最初给 error/processing 文档塞了 `chunk_count=5`（**不真实**的形态）
  ⇒ 改用真实 ingest 行为（失败路径不写 `chunk_count`）。
- [F] 最初用 **admin** 身份做对照（admin 看得见全部 ⇒ 4 vs 4 测不出差异）
  ⇒ 改用 **viewer** 同身份对照。
- ⇒ **探针的数据形态必须与真实行为一致，对照必须同身份**，否则探针的结论是空的。

### 6.2 ⭐⭐ 我自己先前的判断是错的（已纠正）

中途一度把大盘 `doc_count` 改成「只算 `status ∈ (ok, partial)` 的可用文档」，
理由是"失败文档没有可用分片"。**那个判断是错的**，代价有两处：

1. 大盘写「文档总数 3」而文档管理页列着 4 份 ⇒ **同名不同义**（8-L 要消灭的正是它）；
2. `doc_status` 分布里**永远不可能出现"失败"** ⇒
   一次导入失败在大盘上变成了"这份文档不存在"，用户连"该去修"都不知道。

⇒ 改回「**全部可见文档**」（与文档管理页同一集合、同一权限口径）；
失败文档照样计入「文档总数」，但它对「知识分片」的贡献**天然是 0**
（失败路径不写 `chunk_count`）⇒ 「文档数」与「分片数」本来就是两个集合，**这是事实**。

---

## 7. 覆盖面上的诚实说明

- **审批徽标不封顶**这一条**没有**浏览器级用例：
  要看出封顶得造 50+ 条待审批，而每条审批单都得让一个任务真的跑到风险闸上
  （本机降级档一条 ~15-60s）⇒ 造 50 条要跑一小时。
  ⇒ 该性质由 vitest（mock `total=137` 读哪个字段）+ pytest（真造 60 条审批单）两层覆盖。
- **窗口文案**在浏览器级与后端级都有覆盖；但"前端不许写死天数"这条**静态**性质
  只有前端 vitest 能守（变异脚本跑不了 Playwright spec）。
