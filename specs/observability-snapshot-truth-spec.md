# SPEC · 观测面板的演示档快照必须是真的

> 批次 **8-S** (2026-10-31) · 主题: **面板宣称的东西必须是真的 —— 演示档快照会腐化**
> 上一批: [8-R · 入口的「后果」必须被验](./entry-outcome-spec.md)

---

## 1. 背景

观测页（`components/pages/ObservabilityPage.tsx`）有五个页签，其中两个是**演示档**：

| 页签 | 数据来源 | 角标 |
|---|---|---|
| Trace 链路 / 运行大盘 / FinOps 账单 | **真实**（后端端点） | 无 |
| 黄金评测集 / 守卫报表 | **演示档**（提交态快照常量） | `DemoBadge` |

演示档的纪律是"**把演示数据当真实数据展示，比不展示更糟**"（`demoBadgeGuard.test.tsx` 守着）。
但 8-P 已经把会腐化的**实测数字**删掉了，剩下的是**静态声明**——而静态声明**一样会腐化**：

> 8-P 删掉了「意图准确率 91.7%」这类**成绩**，却留下了「用例总数 48」这个**真值**
> 和一整块「守卫报表清单」。前者当时**没有任何机制**跟着金标集走；后者里的
> 两条记录**已经和现实对不上了**。

8-S 的主题因此不是"再删几个数字"，而是：

> **面板宣称的东西必须是真的。**
> 面板可以写死（后端没有查询端点），但**写死的东西必须被钉住**。

---

## 2. 坐实的活缺陷（3 条）

全部由本人逐条复核（源码 + 磁盘 + 后端对账），非采信子代理转述。

### G-52 · 面板点名了一个**根本不存在的守卫**

`GUARD_SNAPSHOT` 写着 `PASS  demoBadgeGuard.test.ts    演示档面板必有角标`。
该文件**不存在**——真身是 `frontend/tests/demoBadgeGuard.test.tsx`。

⇒ 面板展示的是一个**不存在的守卫**。而**没有任何守卫**校验"面板点名的文件是否还存在"。

### G-53 · 面板转述的是一个**早已不守**的性质

`PASS  messageDock.test.tsx    右下角浮动消息面板存在性`。
而 `messageDock.test.tsx` 现在守的是：

- `FAB 常驻`
- `⭐ 点击 FAB → 打开通知抽屉 (kind=notification)`
- `⭐⭐ 点击通知**不发生任何画布跳转** (本轮的核心语义)`

源码里早已**没有"浮动消息面板"**这个东西 ⇒ 面板在转述一个已经改掉的性质。

### G-54 · 「用例总数」**没有任何守卫覆盖**

`GOLDEN_SNAPSHOT` 上方的注释写着「有 docs 守卫钉着」——**这句话是假的**：

| 守卫 | 实际覆盖 |
|---|---|
| `backend/tests/test_docs_interview_numbers_guard.py` | `docs/interview/README.md` + glossary |
| `backend/tests/docs/test_docs_match_code.py::test_golden_set_size` | `AGENTS.md` |
| `render_points.py::snapshot_no_rotting_score_property` | 只**禁词**（passed/skipped/准确率/覆盖率/脱敏率/裸百分比），**不校数** |

**没有一条**覆盖前端这一份。真值恰好还是 48 ⇒ 看起来没问题，但那是**巧合**，不是机制。

---

## 3. 处置决策（问卷自动选中，**非用户确认，用户随时可改**）

| # | 议题 | 选中项 | 理由 |
|---|---|---|---|
| Q1 | 本批主线 | 修观测页演示档面板的 3 条已坐实缺陷（+ 两个演示档页签的内容断言） | 缺陷已坐实且同源 |
| Q2 | 「48」怎么修 | **保留写死的数字 + 补一条守卫把它钉住**（声明侧 vs 推导侧对账） | 改成运行时读取 = 演示档伪装成真实档；改成指向路径 = 面板变成链接 |
| Q3 | 守卫报表清单 | **保留代表性 9 条**，但每条必须**真实存在**且**描述对得上**，并加守卫钉住 | 不删除、不改成自动生成（那会掩盖"代表性"这个取舍） |
| Q4 | 顺带补 | 文档权限弹窗的**第 3 个 Select**（`doc_status`） | draft/published/archived 有真实业务后果 |

---

## 4. 判据设计

### 4.1 三条性质

| 性质 | 问的问题 | 推导侧（独立来源） |
|---|---|---|
| **T1 数字** | 面板说的用例总数 == 金标集真值吗？ | `specs/evaluation-golden-set.json` 的 `golden_set` 长度 |
| **T2 文件** | 面板点名的每个守卫文件**在磁盘上**吗？ | `frontend/tests/` 目录 |
| **T3 描述** | 面板转述的那句话，是那个文件里**真实用例标题**的子串吗？ | 该文件里 `it()` / `test()` 的**第一个参数** |

T3 的判据（已定型）：

> **desc（归一化：只留字母数字/中日韩字符）是该守卫文件里某条 `it()` 标题
> （同样归一化）的子串。**

- 允许面板做**忠实摘录**（改标点 / 加空格 / 去 `**` 强调标记）；
- 不许转述一个那条守卫现在**不守**的性质；
- **文件名必须逐字真实存在**；
- 归一化后不足 8 字的描述 ⇒ 判为「太短，落进任何标题都不算对得上」（防空判据）。

### 4.2 三层，互不顶替

| 层 | 文件 | 守的是 |
|---|---|---|
| **源码层** | `backend/tests/test_observability_snapshot_truth.py`（12 条） | **常量**里写的 |
| **效果层** | `frontend/tests/observabilitySnapshot.test.tsx`（3 条） | **jsdom 渲染**出来的 |
| **浏览器层** | `frontend/e2e/observability.spec.ts`（+2 条） | **真实浏览器**渲染出来的 |

⚠️ **刻意不重写**「描述 ⊆ 用例标题」这条规则——同一规则的 N 个消费点 ⇒ 规则只写一处
（`AGENTS.md`）。效果层与浏览器层只做源码层做不到的事：**看渲染结果**。

### 4.3 判据住在**共享模块**

`backend/tests/render_points.py`（8-S 新增）：
`SnapshotClaims` / `observability_snapshot_claims()` / `frontend_guard_titles()` /
`resolve_guard_titles()` / `snapshot_claim_violations()` / `_normalize_claim()`。

理由与 `render_points.py` 的存在理由同款：**变异注册表里有直接改测试文件的变异** ⇒
判据若与测试文件同生共死，变异"顺手"把判据改弱，变异就变成 no-op（7-X 实测踩过）。

### 4.4 违规按"红因"分流

`snapshot_claim_violations()` 返回带 `kind` 的结构化违规，而不是一坨字符串：

| kind | 含义 |
|---|---|
| `golden_total` | 数字与金标集真值不一致 |
| `guard_missing` | 点名的守卫文件不存在 |
| `guard_desc` | 描述对不上任何真实用例标题 |
| `anchor_drift` | 快照常量改名/搬走 ⇒ **抽不出来**（静默失效的前兆） |
| `claim_too_short` | 描述太短 ⇒ 判据会失明 |

一条"总"断言红了，你得知道是**数字**错了还是**文件名**错了——否则那条断言本身就没有诊断力。

### 4.5 顺带修的共享层 bug

`extract_js_block()` 旧实现只认 `{` ⇒ 抽 `const GUARD_SNAPSHOT = [` 时配对起点落到
后面某个对象字面量上，**块一路吃到后面函数的体** ⇒ 守卫实际守的范围比它以为的大
（8-Q 的 `observability_snapshot` 那条性质曾把面板渲染函数一起扫进去）。
**现在取最早出现的 `{` 或 `[`，按它自己的配对符收尾。**

---

## 5. 明确排除的误报（2 条）

| 疑点 | 结论 | 依据 |
|---|---|---|
| 审批「批准/拒绝」按钮无 `action:approve` 门控 | **不是缺陷** | 8-F 已用 `store.approvalsForbidden` ⇒「取不到就不给看」覆盖；`decide(` 只在 `WorkforceView` 调用 |
| `LlmCostPanel` 的 `getLlmCostBreakdown(30)` vs `summary.window_days` | **不是第二真相源** | 两窗口收敛到同一个值 |

其他复核结论：
- VIEWS = **14** 个（与快照描述一致）；
- 办公室 9 工位 / 6 人 ⇒ 工位是设计常量、占用是**推导**；
- DAG「22 节点」有 `test_dag_canvas_matches_live_graph.py` + `dagTopologySync.test.ts` 对账；
- 前端用到的权限码只有 3 个文件 ⇒ 与 `GATE_FILES["permission"]` 完全对齐。

---

## 6. 产品改动清单

| 文件 | 改动 |
|---|---|
| `frontend/src/components/pages/ObservabilityPage.tsx` | ① `demoBadgeGuard.test.ts` → `.tsx`；② 9 条 PASS 描述改成**真实 `it()` 标题的忠实摘录**；③ 「用例总数」的注释改正（说清哪个守卫钉着）；④ 导出 `GOLDEN_SNAPSHOT` / `GUARD_SNAPSHOT`；⑤ metrics 加稳定语义键 `key` + `data-testid`（`golden-metric-total` / `golden-metric-value-total`） |
| `backend/tests/render_points.py` | ① `extract_js_block` 认 `[`；② 8-S 对账器全家桶 |
| `backend/tests/test_observability_snapshot_truth.py` | 新建（12 条） |
| `frontend/tests/observabilitySnapshot.test.tsx` | 新建（3 条） |
| `frontend/e2e/observability.spec.ts` | 新增 2 条（演示档快照） |
| `frontend/e2e/documents.spec.ts` | 新增 1 条（第 3 个 Select / `doc_status`） |

---

## 7. 不变量（守完必须成立）

1. 面板上出现的每个 `*.test.ts(x)` 文件名，在 `frontend/tests/` 下**真实存在**。
2. 面板转述的每条描述，都能在该守卫文件里找到对应的**真实用例标题**。
3. 面板上的「用例总数」== `specs/evaluation-golden-set.json` 的 `golden_set` 长度。
4. 快照常量改名/搬走 ⇒ 守卫**必须红**（不许静默失效）。
5. 三层守卫**各自**能红，且**红因不同**（源码层红数字 / 效果层红渲染 / 浏览器层红界面）。

---

## 8. 验收数字

见 `deliverables/engineering-assurance/browser-e2e-module-audit-2026-10-31-8s.md`。
