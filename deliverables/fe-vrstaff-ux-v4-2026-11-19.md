# fe-vrstaff-ux-v4 — 前端 UX 批次 v4 交付报告（2026-11-19 ~ 2026-11-20）

> 分支：`feature/fe-ux-v4-2026-11-19`（工作树 `C:\codePlace\VRstaff\.wtfe4`，基线 `release/vrstaff-v2-2026-11-19` = `fc46ed1`）
> 批次范围：A 组 F-04 / F-05 剩余 / F-06 / F-07 / F-10 / F-13-e ＋ B 组 P1-6 / P1-7 / P1-10 / P1-11 / P1-13 / P1-14 ＋ D 组 B-01 面板
> 纪律：本报告里的每个数字都是**本机实跑**的结果；本轮按技术总监的资源纪律**没有跑**的，一律写「未验证 + 待统一跑」，不编数字。

---

## 0. 结论先行

| 项 | 结果 |
|---|---|
| 落地条目 | **19 条**（A 组 6 + B 组 6 + D 组 1 + 守卫/文档 6），详见 §1 |
| 提交 | 8 个：`e9eedbc` `e7b1661` `8d39c9e` `42b9be6` `3413e2a` `b61d2ad` `c2d07dd` `3e26b44`（**未合入任何别的分支**） |
| 类型检查 | `npx tsc --noEmit` rc=0；`npx tsc -p tsconfig.tests.json --noEmit` rc=0（**本轮跑过**） |
| 前端单测 | **未验证** —— 本轮按资源纪律未跑 `npx vitest run`（技术总监同时在跑 Playwright 全量回归） |
| 浏览器级实测 | **未验证** —— 同上；本批新增 `frontend/e2e/uxv4Layout.spec.ts`（4 条断言）待统一跑 |
| token 管线 | **未跑 `npm run gen:tokens`** —— 本批**没有改 `tokens.css` 的任何 token 值**（只加了 CSS 规则），生成物无需重生成 |
| 后端守卫 | `pytest tests/test_frontend_dag_topology_parity_guard.py tests/test_readme_frontend_truth_guard.py -q` ⇒ **12 passed**（本轮跑过） |
| 既有后端守卫 | `pytest tests/test_frontend_case_mutation_coverage_guard.py tests/test_frontend_measurement_backing_guard.py -q` ⇒ **20 passed**（基线跑过，改动后**未重跑**） |
| 变异锚点 | `python -m scripts.dev.verify_e2e_catches_regressions --check-anchors` ⇒ **1127 条，锚点全部恰好命中 1 次**（本轮跑过两次：改 `OrchestrationPage` 后、改 `DagCanvas` 后） |
| 后端改动 | **产品代码 0 行**；新增 2 个守卫文件 + 1 个生成脚本 + 1 处**变异锚点迁移**（§2.4） |
| 死 CSS 清理 | 全仓样式层扫描：**0 条新增死规则**（本批删掉的 4 条已列 §1.4） |

---

## 1. 改了什么

### 1.1 D 组 · B-01「自主运行看得见在跑」面板（`e9eedbc`）

| 项 | 内容 |
|---|---|
| 问题 | 面板只接了 watchdog / trigger / speculative 三段，**没有** `patrol`（巡检）、没有 `speculative.counters`、没有 `speculative.delivery` ⇒ 界面显示不出「巡检在不在跑」「投机结果被引用几次」 |
| 改法 | ① `src/api/autonomy.ts` 补 `SpeculativeCounters` / `SpeculativeDelivery` / `PatrolStatus` 三块类型（字段与后端 `backend/app/api/autonomy.py` 逐字对齐）；② `AutonomyPanel.tsx` 加**巡检状态区**（调度器 / 上次巡检 / 上次巡检产出 / 已开启机制）+ **投机计数区**（判据命中 / 未命中 / 命中率 / 已建任务 / 派生判据调用总数）+ **交付区**（交付状态 / 引用数 / 后端 note 原文） |
| **三条硬约束** | ① **未知 ≠ 0**：引用数 `null` ⇒ 显示「未知」（并断言页面上不出现「0 次」）；② **不画两级漏斗**：`task_created` 与 `llm_accepted` 是同一个 COUNT ⇒ 「建成任务」**没有独立漏斗格**，合并进「二筛采纳」那一格并标注「同数」；③ **前置不满足要讲清楚**：`patrol.blockers` **原文**渲染在面板顶部（`data-testid="autonomy-patrol-blockers"`） |
| 顺带修 | 开关源 `degraded` 时显示「取不到」而不是「关」（此前把「读不出来」渲染成「关」）；巡检源降级时布尔字段显示「取不到」而不是「没在跑」；`last_patrol_at === null` 显示「从未巡检」而不是「巡检了但没产出」 |
| 守卫 | `frontend/tests/autonomyPanel.test.tsx`：V5（引用数 ⇒ 未知）、V5b（命中率 null ⇒ 未知）、V6（无独立 `task_created` 格 + 同数说明可见 + 漏斗区无层级元素）、V7（blockers 原文 + 巡检态三连）、V8（巡检降级 ⇒ 取不到）、V9（开关降级 ⇒ 取不到）—— 共 **10 条**（原 4 条 + 新 6 条） |

### 1.2 A 组 F-04 界面与文档口径一致（`e7b1661`）

| 项 | 内容 |
|---|---|
| F-04-a | README「前端设计系统」小节改成与 `tokens.css` **逐字一致**（画布 `#F1F4F7` / 圆角 `2px·6px·8px·12px·16px` / 强调色 `#31363B` / 发丝边 `#E4E9ED` / 字号阶梯 / 动效刻度）；「项目结构」目录树里 `tokens.css` 的注释从「暗色单主题」改成「浅色单主题」 |
| F-04-b | 新增 `backend/tests/test_frontend_dag_topology_parity_guard.py`：**运行时**那张图（`build_supervisor_graph().get_graph()`）的节点集合 vs 前端 `dagTopology.ts` 的节点集合，**差集为空**；另钉死口径「真节点 20 + 入口标记 2 = 22」。守卫带**反向自检**（塞一个幽灵节点必须被报出来） |
| F-04-c | 品牌位落点统一为 `views.ts::defaultViewOf('workforce')`（此前 `TopNav.tsx` 硬编码 `jumpToView('employees')`） |
| F-04-d | README 的测试数改成**由脚本生成**：`backend/scripts/dev/readme_test_counts.py` 跑一次 `pytest --collect-only` ⇒ 写 `docs/test-counts.json`（生成产物）+ 改写 README 的徽章/正文/目录树三处 ⇒ 三处**永远同值**（本轮：后端 **3583** / 前端静态 **962** / L0 **3364** + L1~L5 **219**） |
| F-04-e | PRD F-04 证据表的 7 行逐行标注见 **§6** |
| 连带 | 编排页标题的节点数改成**真节点 20 + 入口标记 2**（此前说「真实 22 节点快照」，而 22 里有 2 个是 `__start__`/`__end__`）；README 架构图与目录树里的「18 节点」改成「20 真节点 + 2 入口标记」 |
| 守卫 | `backend/tests/test_readme_frontend_truth_guard.py`（设计系统小节逐字一致 + 旧值残留 + 节点数口径 + 测试数同值不吹大，**7 条**）；`frontend/tests/brandLanding.test.tsx`（品牌位落点唯一出处，**4 条**） |

### 1.3 A 组 F-07 组件默认长相收口（`8d39c9e` 存档 + `42b9be6` 收口）

| 项 | 内容 |
|---|---|
| F-07-a | `theme/antdTheme.ts` 的组件映射从 18 种补到 **32 种**（新增 Alert / Avatar / Badge / Descriptions / Divider / Form / List / Timeline / Slider / Spin / Switch / Typography / Upload / Message 等）。所有值取自 `tokens.gen.ts` 投影，**不手抄 hex** |
| F-07-b | `boxShadow` / `boxShadowSecondary` / `boxShadowTertiary` 三档接管（取 `--shadow-md` / `--shadow-sm` / `--shadow-xs`）⇒ Modal / Drawer / Dropdown / Popover / Tooltip / Table 不再用 antd 默认阴影 |
| F-07-c | `styles/**/*.css` 的 `border-radius` **字面量清零**（只剩 `var(--radius-*)` / `0` / `50%` / `100%`）：办公室地毯 `56px 56px 0 0` → `var(--radius-xl) var(--radius-xl) 0 0`；头像脉冲 `28%` → `var(--radius-lg)` |
| 豁免登记 | antd **没有组件级 token** 的项（App / Checkbox / Col / Row / Grid / Space / ConfigProvider / `theme` API）进 `ANTD_COMPONENTS_WITHOUT_TOKENS` 表并**逐条写理由**（空理由 = 无效登记） |
| 守卫 | `frontend/tests/antdComponentTokens.test.ts`（**8 条**）：提取器自检（含注释/内联 `type` 修饰符/别名 `as`）、100% 登记、豁免必须写理由、每个登记项要么有非空 token 值要么在豁免表里、三档阴影接管、阴影值必须是本项目投影、`border-radius` 字面量 = 0 |

### 1.4 A 组 F-06 窄抽屉表格（`42b9be6`）

| 项 | 内容 |
|---|---|
| 问题 | 文档表格**只在 560px 抽屉**里出现，却有 7 列（固定列宽合计 740px）⇒ 「文件名」表头被压成「文/件/名」**三行单字** |
| 改法 | 按 PRD 的优先级收成 **3 列**（文件名 / 状态 / 操作）：`tableLayout="fixed"` + 文件名列 `ellipsis` + 状态 92px + 操作 88px；类型 / 大小 / 失败原因收进**文件名那列的第二行**（`.doc-name-cell-meta`）+ 完整信息进 `title`（**不是静默截断**）；导入进度收进状态标签（「导入中 42%」） |
| 连带清理 | 随之失效的 4 条死规则删掉：`.doc-text-c--fs-sm-c-secondary` / `.doc-box--mw-160` / `.skeleton--h-6-w-full-br-3-bg-brand` / `.doc-box-fs--fs-xs-c-muted-mt-2` |
| 守卫 | `frontend/tests/uxv4PrdItems.test.ts` F-06 组（**5 条**） |

### 1.5 A 组 F-10 卡片网格满宽 + 超长文本不丢信息（`3413e2a`）

| 项 | 内容 |
|---|---|
| F-10-a | 主管页「常见问题」「团队」两块（**条目数由数据决定**）改成 **flex 换行 + 每张卡按 `--card-cols` 算基准宽** ⇒ 3/5/7 张时**末行自动撑满**（定死列数时末行只占 k 格 ⇒ 半行空缺）。4 张时基准宽 = 1/4 ⇒ 与「定死 4 列」**逐像素同款**（310px @1600）。能力条 / 快捷入口 / 观测指标卡（条目数恒为 4）继续走 `repeat(var(--card-cols), minmax(0,1fr))` |
| F-10-b | 主管页团队卡副标题被 ellipsis 截断 ⇒ 补 `title` + `aria-label`（**末尾信息不再静默丢失**） |
| 连带 | `frontend/tests/cardColumns.test.ts` 同步改写口径（两类网格分别断言；**列数口径仍只有 `--card-cols` 一处**）；类名同步改（`chief-row--d-grid-gtc-…` → `chief-row--d-flex-fw-wrap-…`，**类名不再说谎**） |
| 守卫 | `frontend/tests/uxv4PrdItems.test.ts` F-10 组（**3 条**） |

### 1.6 A 组 F-13-e 断点补齐（`c2d07dd`）

| 项 | 内容 |
|---|---|
| 问题 | 宽度断点散着：办公室 760px / 主管·名册·观测 640px / 外壳 1100px ⇒ 而 JS 的窄屏判定是 **768px**（`useNarrowViewport`）⇒ **641~768px 之间 JS 已按窄屏收左栏、CSS 还按宽屏排版**（两套形态半屏重叠） |
| 改法 | 刻度全站统一为 **1200 / 768 / 480**；768 与 `NARROW_BREAKPOINT` 同值；**8 个样式文件逐个补 ≤768 与 ≤480 两档**（`tokens.css` 除外 —— 它是 token 真相源，`:root` 里的媒体查询会破坏 gen-tokens 管线） |
| 各档落点 | 外壳：品牌副标题退场 / 顶栏留白收窄；对话：三块**同时**收内边距（**必须同档同值**，否则破坏 F-05 的左缘轴）；办公室：单列工位 + 页面留白 16px；主管/名册/观测：卡片列数降档 + 页面留白 16px；文档：chip 行收紧，超窄档只留文件名（全文仍在 title）；管理台/用户菜单：留白与名字宽度收窄 |
| 守卫 | `frontend/tests/breakpoints.test.ts`（**5 条**）：只允许 1200/768/480 三档、**逐文件**核对两档齐全、`tokens.css` 不许有宽度断点、768 与 JS 同值、提取器反向自检 |

### 1.7 A 组 F-05 剩余（对话空态左缘对齐）（`3413e2a`）

| 项 | 内容 |
|---|---|
| 现状核实 | 三块（欢迎卡 / 推荐词组 / 输入区）的左缘**已经**由同一组 CSS 决定（限宽 `var(--chat-max-width)` + `margin: 0 auto` + 左内边距 24px，欢迎卡 `justify-content: flex-start`）⇒ **结构性满足**，缺的是**守卫** |
| 补的东西 | ① `ChatWindow.tsx` 给输入区加稳定锚点 `data-testid="chat-empty-input"`；② `frontend/tests/uxv4PrdItems.test.ts` F-05 组（**4 条**）：三块限宽/居中/左内边距一致、欢迎卡不居中、提取器反向自检；③ 浏览器级断言写进 `frontend/e2e/uxv4Layout.spec.ts`（`boundingBox.x` 差值 ≤ 1px） |

### 1.8 B 组 P1-10 GraphBackdrop 改造（`42b9be6`）

名册页的「知识图谱暗纹」此前画的是**节点 + 连线**⇒ 连线从**卡片缝隙**里露出来 ⇒ 读起来像「画坏了的图」。⇒ **去掉连线，只留极淡的圆点阵**（点是纹理，不是「图」⇒ 不会再被读成连接关系）。组件名与 testid 保留（装饰层，不是功能层）。

### 1.9 B 组 P1-11 说明文案从工具条移进卡片（`42b9be6`）

编排页/观测页的工具条此前夹着**说明文案**与**演示档角标**⇒ 工具条变成「标题条」。⇒ 两处都移进**内容区顶部**（`data-testid="orch-description"` / `obs-demo-badge-slot`），工具条**只剩控件**。⚠️ 演示档角标**仍然存在**（演示档纪律：快照必须标明是演示数据），只是换了位置。

### 1.10 B 组 P1-13 会话列表定高滚动（`42b9be6`）

| 问题 | 会话列表按内容长高（实测自然高度 847px）⇒ 把下面的「文档」组**顶出屏** ⇒ 1280×800 下两个组标题不同屏 |
|---|---|
| 改法 | ① 内嵌会话面板加 `max-height: min(360px, 42vh)`（列表自己滚动）；② 列表容器补 `min-height: 0`（flex 子项默认 `min-height:auto` ⇒ 内部 `overflow:auto` 形同虚设，列表会把父容器撑破）；③ 面板排版从**内联样式**收进样式层（`.side-panel` / `.side-panel--embedded` / `.side-panel--standalone`）—— 同时是 F-13「内联 ≤ 60 条」的推进 |

### 1.11 B 组 P1-14 会话标题字号 + 回落文案带序号（`42b9be6`）

① 会话标题 14px（`--text-base`）→ **12px**（`--text-sm`，与左栏条目同档），旧档规则删除（死规则）；② 未命名会话的回落文案**带序号**（「新会话 1」/「新会话 2」…）⇒ 一屏三条「新会话」时彼此可区分（序号只在无标题的会话之间递增，不跳号）。

### 1.12 B 组 P1-6 DAG 首次 fitView + 「适应画布」（`b61d2ad`）

| 问题 | 画布固定 `viewBox="0 0 1400 620"` 而 SVG 铺满容器 ⇒ 容器宽高比与拓扑不一致时 `preserveAspectRatio=meet` 留出**上下两条空白带** ⇒ 节点群只占画布 ~66% 面积 |
|---|---|
| 改法 | 量**节点群外接矩形** + 容器尺寸 ⇒ 算出 viewBox 与 SVG 元素尺寸（写进 CSS 变量 `--dag-fit-w/h`）；首次渲染即 fit（`useLayoutEffect`，不闪一帧旧布局）；容器尺寸变化自动重算（`ResizeObserver`）；图例行加一枚**「适应画布」**按钮（`data-testid="dag-fit-view"`）—— 它住在图例这一行，**不是页头**（F-08-b 红线） |
| 口径 | 节点群外接矩形 / SVG 元素外接矩形（验收 ≥ 75%；新实现 ≈ 100%）。浏览器级断言在 `e2e/uxv4Layout.spec.ts` |
| 连带 | 旧的 `.dag-block-w--w-full-mw-1000-h-full-d-block` 规则删除（死规则）；窄屏下画布保 1000px 最小宽度 + 容器横向滚动（不把 22 个节点压成一团） |

### 1.13 B 组 P1-7 能力 chip 移到姓名下方第二行（`3e26b44`）

员工工作台的能力 chip 此前在头部块的**最右端** ⇒ chip 与姓名的水平距离实测 ~1100px ⇒ 用户读「这位同事叫什么」要横跨整屏才能找到他的能力。⇒ chip 移到**姓名/职责下方的第二行**（`.ws-caps-row`，允许换行），加 `data-testid="ws-capability-row"`。

### 1.14 守卫与文档（6 项）
| 文件 | 条数 | 守的性质 |
|---|---|---|
| `frontend/tests/autonomyPanel.test.tsx`（改） | 10 | 面板三条硬约束 + 降级口径 |
| `frontend/tests/antdComponentTokens.test.ts`（新） | 8 | antd 组件 100% 映射 / 三档阴影 / 圆角字面量 0 |
| `frontend/tests/uxv4DesignItems.test.ts`（新） | 14 | P1-6 / P1-7 / P1-10 / P1-11 / P1-13 / P1-14 |
| `frontend/tests/uxv4PrdItems.test.ts`（新） | 12 | F-05 / F-06 / F-10 |
| `frontend/tests/breakpoints.test.ts`（新） | 5 | F-13-e 断点刻度 |
| `frontend/tests/brandLanding.test.tsx`（新） | 4 | F-04-c 品牌位落点 |
| `backend/tests/test_frontend_dag_topology_parity_guard.py`（新） | 5 | F-04-b 前后端节点同源 |
| `backend/tests/test_readme_frontend_truth_guard.py`（新） | 7 | F-04-a/d README 口径 |
| `frontend/e2e/uxv4Layout.spec.ts`（新） | 4 | F-05-b / F-06-a / F-10-a / P1-13 浏览器级 |

### 1.15 共享层的一处登记（`fetchState.ts`）

`components/fetchState.ts::FETCH_STATE_LENGTH_GATED_FILES`（**产品侧的共享登记表**）增一条：

```
{ file: 'components/AutonomyPanel.tsx', occurrences: 1,
  reason: '巡检前置不满足的提示条: blockers 非空才显示 —— 没有阻塞时什么都不用说(前置满足), 不是隐式空态' }
```

**为什么必须登记**：该表的守卫机械扫 `{ X.length > 0 && … }` 这种「用长度做门控」的写法；面板新增的 blockers 提示条命中这个形状 ⇒ **不登记 ⇒ `tests/fetchState.test.tsx` 会红**。仓库纪律是「要么改用 `fetchPhase` 并说明取数来源，要么进登记表并写清理由」⇒ 本批选了登记（这里确实是"有阻塞才说话"，不是"取不到 vs 没有"）。

---

## 2. 怎么验证（命令 + 输出）

### 2.1 本轮**实际跑过**的命令

```
$ cd C:\codePlace\VRstaff\.wtfe4\frontend
$ npx tsc --noEmit
（无输出）  ⇒ rc=0
$ npx tsc -p tsconfig.tests.json --noEmit
（无输出）  ⇒ rc=0
```

```
$ cd C:\codePlace\VRstaff\.wtfe4\backend
$ .venv/Scripts/python.exe -m pytest tests/test_frontend_dag_topology_parity_guard.py \
      tests/test_readme_frontend_truth_guard.py -q
12 passed, 1 warning in 15.82s
```

```
$ .venv/Scripts/python.exe -m scripts.dev.verify_e2e_catches_regressions --check-anchors
[check-anchors] ✅ 变异清单健康: 1127 条, 锚点全部恰好命中 1 次
（改 OrchestrationPage 后跑过一次、改 DagCanvas 后又跑过一次，两次都绿）
```

```
$ .venv/Scripts/python.exe -m scripts.dev.readme_test_counts --write
已刷新 docs\test-counts.json 与 README
$ .venv/Scripts/python.exe -m scripts.dev.readme_test_counts --check
README 测试数与收集数一致
```

```
$ cd C:\codePlace\VRstaff\.wtfe4\frontend\src
$ # 自写扫描: 样式层每个类名是否真的被组件用上（= deadCssClassGuard 的判据）
⇒ 只剩 7 条「可拼接前缀」的既有项（office-badge-* / office-desk-row-*），
  与本批改动无关；本批**没有新增死规则**。
```

### 2.2 本轮**未跑**（资源纪律：技术总监同时在跑 Playwright 全量回归）

| 命令 | 状态 | 谁来跑 |
|---|---|---|
| `npx vitest run` | **未跑** | 技术总监（浏览器回归结束后统一跑） |
| `npx playwright test`（含新增 `e2e/uxv4Layout.spec.ts`） | **未跑** | 同上 |
| `npm run build` | **未跑** | 同上 |
| `npm run gen:tokens` | **未跑**（本批**没改 `tokens.css` 的 token 值**，生成物无需重生成） | 同上 |
| `pytest tests/test_frontend_case_mutation_coverage_guard.py tests/test_frontend_measurement_backing_guard.py -q` | 基线跑过（20 passed），改动后**未重跑** | 技术总监 |
| 全仓样式层/守卫的 vitest | **未跑** | 技术总监 |

### 2.3 实测数字表（**占位 —— 待技术总监在浏览器回归结束后统一跑**）

> 下表的「实测」列**故意留空**：本轮没有跑浏览器与 vitest，填数字就是编造。

| 条目 | 验收口径 | 实测 | 状态 |
|---|---|---|---|
| F-04-b | 前后端 DAG 节点集合差集 = 0；真节点 20 + 入口标记 2 | — | ⏳ 待跑（pytest 部分已绿：12 passed） |
| F-05-b | 对话空态三块 `boundingBox.x` 差值 ≤ 1px（1440×900） | — | ⏳ 待跑（`e2e/uxv4Layout.spec.ts`） |
| F-06-a | 文档抽屉表头行高 ≤ 32px；每列表头 ≤ 1 行 | — | ⏳ 待跑（同上） |
| F-07-a | 全仓 antd 组件 100% 有 token 映射 | — | ⏳ 待跑（vitest） |
| F-07-b | `boxShadow*` 三档 = `--shadow-md/sm/xs` | — | ⏳ 待跑（vitest） |
| F-07-c | `border-radius` 字面量 = 0 | — | ⏳ 待跑（vitest） |
| F-10-a | 主管页团队网格末行右缘与容器右缘 ≤ 16px（1600×900） | — | ⏳ 待跑（`e2e/uxv4Layout.spec.ts`） |
| P1-6 | 节点群外接矩形 / SVG 元素外接矩形 ≥ 75% | — | ⏳ 待跑（vitest 守结构，浏览器级待跑） |
| P1-7 | chip 与姓名的水平距离 ≤ 200px | — | ⏳ 待跑 |
| P1-13 | 1280×800 下「会话」「文档」两个组标题同屏 | — | ⏳ 待跑（`e2e/uxv4Layout.spec.ts`） |
| P1-14 | 会话标题字号 = 12px | — | ⏳ 待跑（vitest） |
| F-13-e | 断点刻度只有 1200/768/480；逐文件两档齐全 | — | ⏳ 待跑（vitest） |
| 前端单测总数 | ≥ 918 + 本批新增 | — | ⏳ 待跑 |
| 后端收集数 | — | **3583**（本轮实测，`pytest --collect-only`） | ✅ |

### 2.4 变异注册表的锚点迁移（1 处）

`backend/scripts/dev/verify_e2e_catches_regressions.py` 里有一条变异锚在 `OrchestrationPage.tsx`：

- 旧：`^(\s+)const dagNodeCount = DAG_NODES\.length$`
- 新：`^(\s+)const dagRealNodeCount = DAG_NODES\.filter\(\(n\) => n\.type !== 'entry'\)\.length$`

**原因**：F-04 要求节点数分说「真节点」与「入口标记」⇒ 变量名与表达式都变了 ⇒ 按仓库纪律「动了被锚定的代码，锚点必须跟着迁」。**变异语义不变**（把实时算改成写死 ⇒ 界面与画布对不上）。`--check-anchors` 迁移后仍报 1127 条全部恰好命中 1 次。

---

## 3. 影响面

| 范围 | 影响 |
|---|---|
| `frontend/src/api/autonomy.ts` | 面板数据源类型扩面（三块）；**不改动任何端点/语义** |
| `frontend/src/components/AutonomyPanel.tsx` | 观测页「自主运行」页签的**结构变了**（多了三个区）；旧锚点 `autonomy-funnel-value-task_created` **已移除**（合并进 `llm_accepted` 格），`autonomy-funnel-value-llm_accepted` 是新锚点 |
| `frontend/src/theme/antdTheme.ts` | **全站** antd 组件长相（三档阴影 + 14 个组件的 token）⇒ 视觉上最广的一处改动；**不影响** `@ant-design/x` 的 Sender（那部分在 `chat.css` 里单独接管） |
| `frontend/src/components/pages/DagCanvas.tsx` | 编排页画布尺寸改为**量出来**的（首次 fit + 容器变化重算 + 手动按钮） |
| `frontend/src/components/Sidebar.tsx` | 会话标题字号 12px、回落文案带序号、面板定高、内联样式清空 ⇒ **左栏宽度/列数断言**（`railDensity` 等）不受影响（只改字号与高度） |
| `frontend/src/components/DocumentManager.tsx` | 文档抽屉表格 **7 列 → 3 列** ⇒ 若有别处按列名取值会受影响（全仓只有这一处渲染该表，已核） |
| `frontend/src/components/ChiefHome.tsx` | 「常见问题」「团队」两块网格换实现（flex）+ 副标题加 `title`/`aria-label` ⇒ **类名变了**（`chief-row--d-grid-…` → `chief-row--d-flex-…`），任何按类名选择的地方要跟着改（本批已同步 `cardColumns.test.ts`） |
| `frontend/src/styles/**` | 断点刻度统一（640/760/1100 → 768/1200）+ 新增 480 档 ⇒ **≤1100px 段落的顶栏副标题会在 1101~1200 之间消失**（刻度统一的副作用，已在 §5 记为风险） |
| `backend/` | **产品代码 0 行**；新增 2 个守卫文件 + 1 个生成脚本 + 1 处变异锚点迁移 |
| `README.md` | 「前端设计系统」小节、架构图、目录树、测试数徽章全部改写 |
| `docs/test-counts.json` | **新增生成产物**（由脚本写，不手写） |

---

## 4. 回滚方式

| 粒度 | 命令 |
|---|---|
| 整批回滚 | `git -C C:\codePlace\VRstaff\.wtfe4 revert --no-commit fc46ed1..feature/fe-ux-v4-2026-11-19 && git commit -m "revert: 批次 UX-v4"`（或直接 `git reset --hard fc46ed1`，**会丢本批全部改动**） |
| 单条回滚 | 每个条目一个独立 commit（见 §0 提交表）⇒ `git revert <commit>` 即可，**互不牵连** |
| 重点 | `42b9be6`（F-07 收口 + P1-10/11/13/14 + F-06）改动面最大且**视觉影响最广**（全站 antd 组件长相 + 三档阴影）⇒ 若只想回滚视觉那一半，`git revert 42b9be6` 即可（D 组面板与 F-04 文档口径不受影响） |
| token | 本批**没改 `tokens.css` 的任何 token 值** ⇒ **无需**回滚 token 管线（没有生成物要重生成） |
| 后端 | 两个守卫文件是**新增**的 ⇒ 回滚即删文件；变异锚点迁移随 `e7b1661` 一起回滚 |

---

## 5. 已知风险

1. **全站 antd 组件长相变了**（F-07）：14 个组件首次被 token 接管 ⇒ 视觉上是最广的一处改动，**本轮没有浏览器级复核**（`npm run build` / Playwright 都没跑）。⇒ 技术总监跑完回归后请重点看：表格、弹窗、下拉、气泡、徽标、时间线。
2. **断点刻度统一带来的边界变化**：办公室原 760px → 768px、主管/名册/观测原 640px → 768px、外壳原 1100px → 1200px ⇒ 641~768px 段落的工位/卡片列数会变（2 列 → 1 列），1101~1200px 段落的顶栏副标题会消失。**这是刻度统一的刻意结果**（与 JS 的窄屏判定对齐），但确实是可见变化。
3. **DAG 画布尺寸改为运行时量出**：首次渲染会有一帧用 CSS 兜底（100%）的旧布局（`useLayoutEffect` 在 paint 前跑，正常看不见）；若容器宽度 < 80px（极端窄）则**保持兜底尺寸**不 fit（代码里显式判过）。
4. **F-10 换了网格实现**：主管页「常见问题」「团队」两块由 grid 改 flex ⇒ 4 张时**逐像素同款**，但 3/5/7 张时**卡宽与整行不同**（末行撑满）⇒ 与「四块卡宽一致」这条旧口径的取舍已写进 `cardColumns.test.ts` 的注释。
5. **`docs/test-counts.json` 是生成产物**：后端每加一条测试，这个数就会过期 ⇒ 刷新命令 `python -m scripts.dev.readme_test_counts --write`（守卫只卡「吹大」与「两处不同值」，**不卡数字变老** —— 这是仓库既有口径）。
6. **新增 e2e 规格未跑过**：`frontend/e2e/uxv4Layout.spec.ts` 的 4 条断言是本轮新写的，**没有在浏览器里跑过** ⇒ 若失败，先怀疑断言写错而不是产品回归。

---

## 6. PRD F-04 §1.3 证据表 7 行逐行标注

| # | 差异项 | 文档说 | 实现是 | 本批处置 | 标注 |
|---|---|---|---|---|---|
| 1 | 后端图节点数 | 「18 节点」 | 20 真节点 + 2 入口标记 | README 架构图/目录树改成「20 真节点 + 2 入口标记」；编排页标题改成「真实 20 节点快照（画布另含 2 个入口标记）」；新增前后端节点集合同源守卫 | **已修文档** |
| 2 | 前端主题 | 目录树写「暗色单主题，唯一真相源」 | 浅色单主题（无 `data-theme`） | README 目录树改成「浅色单主题」；「前端设计系统」小节同步 | **已修文档** |
| 3 | 圆角 | 「圆角上限 4px」 | 2/6/8/12/16px | README 改成 `2px / 6px / 8px / 12px / 16px`（与 tokens.css 逐字一致，守卫钉住） | **已修文档** |
| 4 | 强调色 | 「冷蓝 #2F62B8」 | `--brand: #31363B` | README 改成「近黑冷灰 #31363B」（守卫钉住逐字一致） | **已修文档** |
| 5 | 品牌位落点 | 虚拟员工模块默认画布 = 办公室场景 | 此前点品牌位落到「全部员工」画布 | TopNav 改用 `defaultViewOf('workforce')` 单一出处；新增守卫 | **已一致**（本批改完即一致） |
| 6 | 后端用例数 | 徽章 2080 / 正文 2248 | 两处不一致 | 三处（徽章 / 正文 / 目录树）改成**同一生成值**（本轮 3583），由脚本写、守卫钉住 | **已修文档** |
| 7 | 画布节点数（界面） | 「真实 22 节点快照」 | 22 含 2 个入口标记，真节点 20 | 编排页标题改成「真实 20 节点快照（画布另含 2 个入口标记）」；e2e 断言按同一口径拆开比 | **已一致**（本批改完即一致） |

> 七行**没有留空白**；「需裁定」= 0 行（两条涉及抽屉/页头裁定的项都在「明确不做」清单里，不属 §1.3 这 7 行）。

---

## 7. 未做的条目 ＋ 原因（逐条）

### 7.1 派单里「明确不做」的（本批仍不做）

| 条目 | 原因 |
|---|---|
| 设计 P0-12 画布头 `.canvas-head` 与 PRD F-08-b | 用户 2026-10-29 已逐条确认「无页头」；PRD F-08-b 写死「不得新增横贯全宽的页头条」。本批 P1-11 的「说明文案」是**内容区顶部**的一行（不是横贯页头条），P1-6 的「适应画布」按钮住在**图例那一行**里 —— 两者都不构成页头条 |
| 设计 P2-2 编排/审批/观测三组合并为「运营」组 | 需裁定，且会动 `viewsRegistry.test.ts` 的分组断言 ⇒ 不做 |
| PRD F-11-b 5 种抽屉 kind 登记成 `nav:'drawer'` | 会给注册表加 5 个 view id ⇒ 破「14 个 view id 一个都可达」的红线 ⇒ 不做，记为待裁定 |
| PRD F-08-c 对话页右上角「检索配置」按钮归位 | 与 P0-12 的裁定耦合 ⇒ 等用户拍板后一起做 |

### 7.2 本批**未做**的条目 ＋ 原因（本批范围内）

| 条目 | 原因 |
|---|---|
| **A 组 F-13-a**（内联 `style={{` 179 → ≤ 60） | 涉及 **41 个文件**的重构，且本轮**无法跑 vitest/playwright**（资源纪律）⇒ 大范围无验证改动风险过高。**本批只做了两处内联清空**（Sidebar 面板排版、DAG 画布尺寸变量化）。**建议下一批单独做**，且要能跑测试 |
| **A 组 F-13-b**（13 个死 token 清零） | 删 token 必须重跑 `npm run gen:tokens` 同步 `tokens.gen.ts`，而本轮**明令不要跑 gen:tokens** ⇒ 做一半（只删 CSS 不删 token）会破生成管线 ⇒ **整条不做**，留待下一批 |
| **A 组 F-13-c**（9 个「有类名无规则」的类名） | 与 F-13-a 同批（改组件时顺带补规则/删类名）⇒ 单独做需要逐个定位用途，收益低于风险 |
| **A 组 F-13-d**（CSS 文件与页面语义对齐：`.brand-*` 归 shell.css、`.cost-*` 归 workforce.css、`.team-box` 只留一份） | 纯搬文件的大改动，无测试保护 ⇒ 不在本批做 |
| **A 组 F-10-c**（极端数据 0 / 99999 条下网格不塌不溢出） | 需要**造数据**才能测（后端造 99999 条）⇒ 本轮不能起后端造数；且 0 条路径已有 `fetchPhase` 空态守卫 ⇒ 只做了一部分 |
| **B 组 P1-2**（办公室 9 工位一屏可见，`scrollHeight ≤ clientHeight`） | 实现要**运行时测量**（ResizeObserver + `transform: scale` + CSS 变量），与 P1-6 的做法同款；本轮时间预算优先给了 P1-6/P1-7/D 组面板 ⇒ **未做**。设计给的现值是「实测 1219 vs 952」⇒ 下一批按 P1-6 的同款做法补 |
| **B 组 P1-15**（员工工作台对话页签空态与知识库对话页同构） | 核查后：工作台的对话页签**渲染的就是同一个 `ChatWindow`**（`EmployeeWorkspace.tsx:216`）⇒ 结构上**已经同构**；剩下的疑点是「同构到什么程度」（欢迎卡在窄容器里的排布）需要浏览器实测 ⇒ 本轮**未改**，列为待实测 |
| **C 组 P2-1**（19 条 codemod 快照类名改语义名） | 派单明确「**放最后做**（依赖 B 组的网格类名改名）」。本批改了两处网格类名（`chief-row--d-grid-…` → `chief-row--d-flex-…`、`side-row--fs-base-…` → `side-row--fs-sm-…`）与两条 CSS 档（`.dag-block-w--…`、`.doc-*`），**已把改名纪律示范出来**；但 19 条整体改名是**跨 41 文件**的批量改动，本轮无法跑测试 ⇒ **未做**。**下一批做，且必须能跑 vitest** |
| **B 组 P1-13 / P1-14 的浏览器级复核** | 结构性改动已做（+ 守卫），像素级复核待技术总监统一跑 |
| **done_when #7 的逐屏截图证据**（`dev-team/evidence/frontend-2026-11-19/`） | 截图要起前端 + 浏览器 = 与技术总监正在跑的 Playwright 回归**抢资源**（上一轮就是这样把回归打死在 21:29）⇒ 本轮**不截图**。目录里现有的是 UX-v3 批次的 `uxv3-*.png` / `w2-*.png` / `wide-*.png`。UX-v4 的截图请在回归结束后补，命名建议 `uxv4-<条目号>-<视图>-<宽>x<高>.png` |

---

## 8. 与并行批次（后端 B3 / `feature/fe-ux-v4-b3-2026-11-20`）的合并提示

> ⚠️ **这一节是给技术总监的合并指引**：本批与并行批次有**同一处语义冲突**与**一处文本冲突**。

### 8.1 语义冲突：Trigger 漏斗的「两级 vs 同数」

| 项 | 内容 |
|---|---|
| 事实 | 后端 B3（`be/b3-funnel-2026-11-19`，commit `de4c89a`）把漏斗口径**改了**：`llm_accepted` = 二筛采纳，`task_created` = **真建出了任务**（= `llm_accepted − task_create_failed`）⇒ 两者**不再是同一个 COUNT** ⇒ **真正的两级漏斗变成正确的画法** |
| 本分支的做法 | 按派单给的硬约束（"AI 工程师实测：`task_created ≡ llm_accepted` ⇒ 不许画两级"）⇒ 把两者**合并成一格**并标注「同数」⇒ **对 B3 之前的后端是正确的，对 B3 之后是错的** |
| 并行批次已改对 | `feature/fe-ux-v4-b3-2026-11-20`（工作树 `.wtfe5`，从本批的 `8d39c9e` 分出）已把面板改成**真正的两级漏斗**（新增 `AutonomyFunnel.tsx`，差额 = 建任务失败），并删掉了「同数」那句 |
| ⇒ 合并建议 | **先合 `.wtfe5`，再合本分支**（或把本分支 rebase 到 `.wtfe5` 之上）。本分支的 `AutonomyPanel.tsx` / `api/autonomy.ts` / `autonomyPanel.test.tsx` 会被 B3 的版本覆盖 ⇒ **本报告 §1.1 里关于漏斗「合并成一格」的描述，以 B3 批次为准**（本分支其余部分 —— patrol 巡检区 / counters / delivery 区 —— B3 没有动，仍然有效） |

### 8.2 文本冲突：只有 1 个文件

`git merge-tree feature/fe-ux-v4-2026-11-19 feature/fe-ux-v4-b3-2026-11-20` 的结果：

```
CONFLICT (content): Merge conflict in frontend/src/components/fetchState.ts
（其余文件全部自动合并：workforce.css / antdTheme.ts 均可自动合并）
```

**冲突原因**：两个分支**各自**往 `FETCH_STATE_LENGTH_GATED_FILES` 里登记了**同一条**（`components/AutonomyPanel.tsx` / `occurrences: 1`），措辞不同 ⇒ git 判成冲突。

**解法**：**只保留一条**（两条语义完全等价：都是"巡检阻塞条按 blockers 条数门控，空 = 前置满足，不是取不到"）。⚠️ **不要保留两条**（同一文件登记两次会让这张表失真）。

### 8.3 重复劳动说明

`frontend/src/theme/antdTheme.ts` 在两个分支上**内容完全一致**（`git diff` 为空）⇒ 两边各自实现了同一份 F-07 映射（合并时无冲突，但有一份重复劳动）。`frontend/src/theme/antdTheme.ts` / `brandLanding.test.tsx` / `numberTruth.test.tsx` 等在两个分支上都出现，是因为它们**同源于公共祖先 `8d39c9e`**（本批的 wip 存档），不是新冲突。

---

## 9. 回执

| 项 | 值 |
|---|---|
| 分支 | `feature/fe-ux-v4-2026-11-19`（工作树 `C:\codePlace\VRstaff\.wtfe4`，基线 `release/vrstaff-v2-2026-11-19` = `fc46ed1`） |
| 提交 | `e9eedbc` `e7b1661` `8d39c9e` `42b9be6` `3413e2a` `b61d2ad` `c2d07dd` `3e26b44` |
| 合并状态 | **未合入任何别的分支**（dev / release / 别人的 worktree 都没动） |
| 与并行批次的关系 | 与 `feature/fe-ux-v4-b3-2026-11-20`（后端 B3 前端同步）**有 1 处语义冲突 + 1 处文本冲突**，解法见 **§8**；建议**先合 B3 批次再合本分支** |
| 本机跑过的命令 | `npx tsc --noEmit`（rc=0）/ `npx tsc -p tsconfig.tests.json --noEmit`（rc=0）/ `pytest 两条新守卫 -q`（12 passed）/ `verify_e2e_catches_regressions --check-anchors`（1127 条全命中 1 次）/ `readme_test_counts --write` + `--check`（一致）/ 死类名自写扫描（0 条新增） |
| 未跑（待统一跑） | `npx vitest run` / `npx playwright test` / `npm run build` / `npm run gen:tokens` / 既有两条后端守卫复跑 / 逐屏截图 |
| 需要技术总监裁定或补的 | ① 回归后把 §2.3 的实测数字表填上；② C 组 P2-1 与 F-13-a/b/c/d 是否放下一批（需要能跑测试的窗口）；③ P1-2（办公室缩放）与 P1-15 的范围确认 |
