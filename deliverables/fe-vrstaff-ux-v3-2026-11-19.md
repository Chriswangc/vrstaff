# fe-vrstaff-ux-v3 — 前端 UX 批次 v3 交付报告（2026-11-19）

> 分支：`feature/fe-ux-v3-2026-11-19`（工作树 `C:\codePlace\VRstaff\.wtfe3`，基线 `release/vrstaff-v2-2026-11-19` = `cdb6ecb`）
> 批次范围：设计 P0-3 / P0-9 / P0-10 / P0-11 / P0-13 / P1-1 / P1-4 / P1-5 / P1-8 / P1-9 + PRD F-11 / F-12
> 纪律：本报告里的每个数字都是**本机实跑**的结果；没跑的写「未验证」。

---

## 0. 结论先行

| 项 | 结果 |
|---|---|
| 交付条目 | 12 条（10 条设计项 + F-11 / F-12 两条 PRD 项），**全部落地** |
| 前端单测 | **100 文件 / 918 用例全绿 / 0 失败**（基线 93 文件 / 880 用例 ⇒ **+7 文件 / +38 用例**） |
| 类型检查 | `npx tsc --noEmit` rc=0；`npx tsc -p tsconfig.tests.json --noEmit` rc=0 |
| token 管线 | `npm run gen:tokens` ⇒ `src/theme/tokens.gen.ts` 与 `tokens.css` **逐字一致**（`git diff --exit-code` 干净） |
| 后端守卫 | `pytest tests/test_frontend_case_mutation_coverage_guard.py tests/test_frontend_measurement_backing_guard.py -q` ⇒ **20 passed** |
| 变异锚点 | `python -m scripts.dev.verify_e2e_catches_regressions --check-anchors` ⇒ **1127 条，锚点全部恰好命中 1 次**（与基线同数 ⇒ 本批**没挪任何锚点**） |
| 浏览器级实测 | Playwright chromium（1440×900 / 1024×800 / 375×812），console error **1**（antd 的 `message` 静态函数告警，**非本批引入**） |
| 新守卫的「能红」证明 | **8/8** 条变异探针把对应守卫打红（逐条见 §4.3） |
| 后端改动 | **0 行**（`backend/` 未动；`frontend/e2e/` 只改断言口径，见 §2.4） |

---

## 1. 改了什么（12 条）

### 1.1 P0-3 折叠态左栏：会话组不再溢出

| 项 | 内容 |
|---|---|
| 问题 | 折叠态（64px）仍把整个会话列表塞进左栏 ⇒「新建会话」块按钮（100% 宽）与搜索框被裁 ⇒ **左栏内溢出元素 ≥ 14 个**（设计侧实测），折叠态不可用 |
| 改法 | `shell/ConversationRailGroup.tsx` 拆成**折叠分支**（只出一枚图标按钮，带 `aria-label`）与展开分支（原来的 `<Sidebar>`）；`shell/ModuleRail.tsx` 传 `collapsed` / `groupTitle` / `onExpand`；`shell/RailGroup.tsx` 的 `RailItem` **无条件**补 `aria-label`（折叠态按钮没有文字子节点 ⇒ 没有 aria-label 就是「无名按钮」） |
| 为什么不做成抽屉 | 设计把「会话列表抽屉化」单列为 **P2-4**（要裁定：抽屉 kind 要不要加第 6 种 / 绕不绕开 `resolveNavigation`）⇒ 本批**不做**那个决定，只先消灭溢出（P0-3 的验收口径就是「溢出 = 0」+「图标按钮有 aria-label」）。折叠态那枚按钮的行为是**展开左栏**（列表随即出现），不是死按钮 |
| 实测 | 折叠态左栏宽 **64px**；**溢出元素数 = 0**（逐元素比对左栏边界，0 个越界）；`.module-rail-body` `scrollWidth 63 = clientWidth 63`；会话列表本体不渲染（`sidebar-embedded` 不在 DOM）；图标按钮 `aria-label = 会话`；点它 ⇒ 左栏展开、列表出现 |

### 1.2 P0-9 四个网格定死列数 + 能力条/快捷入口补到 4 条

| 项 | 内容 |
|---|---|
| 问题 | 主管页四个区块各写各的列数（`auto-fit 240px` / `auto-fill 240px` / …）⇒ 同屏**列数不一样、卡宽不一样** ⇒「常见问题」行右缘与「团队」行右缘错开 |
| 改法 | 新增 token `--card-cols: 4`（`styles/tokens.css`）；四个网格全部改成 `repeat(var(--card-cols), minmax(0, 1fr))`；**类名同步改**（原名里写着 `auto-fit/auto-fill-minmax-240px` ⇒ 改完就是说谎的类名）——类名与组件**同批改、同批回滚**；能力条补「过程留痕」、快捷入口补「观测面板」（既有视图 ⇒ **不新增 view id**，可达性契约不动） |
| 实测（1440×900） | 四个网格 `grid-template-columns` **全部** = `270px 270px 270px 270px`；四个区块右缘**全部 = 1408px**（对齐）；卡宽全部 270px；能力条 **4** 条；快捷入口 **4** 条；375px 下 `--card-cols` 自动降档为 **1**（`311px` 单列） |

### 1.3 P0-10 推荐词改 chip 形态 + 空态三块成组

| 项 | 内容 |
|---|---|
| 问题 | 推荐词是 `width: calc(50% - 6px)` 的**整宽带框长条**（实测 510px / 858px 不等）⇒ 与下方真正的输入框在边框/圆角/高度上几乎同款 ⇒ 用户分不清「候选」与「输入」；且空态三块散在屏幕上三个位置（欢迎卡↔推荐词 ≈ 285px、推荐词↔输入区 ≈ 35px，差 8 倍） |
| 改法 | 形态收进**样式层**（`styles/views/chat.css` 的 `.chat-prompts`）：宽度内容自适应、`--radius-full` 圆角 chip、hover 反馈、右端一枚 12px `→`（“点了就发”的通用语言）；`ChatWindow.tsx` 去掉内联 `styles`，两处 `Prompts`（空态 + 追问）共用同一套形态；空态欢迎区改 `flex: 0 0 auto` + `margin-top: auto` ⇒ 引导区贴着输入区排成一组（PRD **F-05-a** 的口径：两个相邻间距 `max − min ≤ 32px`） |
| 实测 | chip **4** 枚，宽度 **214 / 200 / 287 / 144px**（内容自适应，不再 510/858）；圆角 `9999px`；列表 `display:flex`；空态三块相邻间距 **24px**（欢迎→推荐词）与 **12px**（推荐词→输入区）⇒ `max − min = 12 ≤ 32` ✅ |

### 1.4 P0-11 能力 chip 的 `(demo)` 改 DemoBadge + 统一中性色

| 项 | 内容 |
|---|---|
| 问题 | `(demo)` 是**内联文本**（不是角标）；chip 又**按 risk 档染色** ⇒ 同一排里橙红/红/灰混着 ⇒ 用户读成「这几个能力出错了」 |
| 改法 | 演示标记的识别与剥离规则收在 `components/DemoBadge.tsx`（`splitDemoSuffix`，名册页与员工工作台**共用同一份**）；chip 文案剥掉后缀并挂 `<DemoBadge>`；去掉 risk 染色（文字色统一 `--text-secondary`），**风险档信息保留在 `title`** 里（需要时能查） |
| 连带 | `components/EmployeeWorkspace.tsx` 的能力 Tag 是**同一个缺陷的第二个现场**（截图里同样写着「工作区文件 (demo)」）⇒ 同批同法修掉 |
| 实测 | 名册页 chip 文字 **6 枚全部** = `rgb(86, 99, 109)`（`--text-secondary`，只有一种颜色）；`DemoBadge` **6** 枚；页面正文**不再出现** `(demo)` 字面量（`rawDemoText = false`）；员工工作台同样 2 枚角标、1 种颜色 |

### 1.5 P0-13 发送键不再是圆球

| 项 | 内容 |
|---|---|
| 问题 | antd X 的 Sender 默认发一枚**圆形灰色按钮**（`shape="circle"`）⇒ 与全站 8px 圆角的控件语言不是一路（TEAM.md「禁止框架默认长相」） |
| 改法 | `styles/views/chat.css` 接管 `.ant-sender .ant-sender-actions-btn.ant-btn`（32×32、`--radius-md` 8px、`--brand` 深色、hover/active 两态）。⚠️ 权重说明：antd v5 的 CSS-in-JS 样式是**运行时注入**在 `<head>` 里的、排在静态样式表之后 ⇒ 同权重时它赢 ⇒ 选择器必须比 `.ant-btn-circle` 更重（用 `.ant-btn` 一起带上） |
| 实测 | 发送键 **32×32px**，`border-radius = 8px`（不再是 50%），底色 `rgb(49,54,59)` = `#31363B`；空输入时是 antd 的 **disabled** 灰态（语义正确），形状仍是 8px 方钮 |

### 1.6 P1-1 `--bg-app` 降一档

| 项 | 内容 |
|---|---|
| 改法 | `styles/tokens.css`：`--bg-app: #F7F9FA` → **`#F1F4F7`**（同色相冷灰，不引入新色相）⇒ 白卡（`--bg-subtle #FFFFFF`）与画布的明度差从 ~2% 提到 ~4% |
| 管线 | `npm run gen:tokens` ⇒ `src/theme/tokens.gen.ts`：`bgApp: '#F1F4F7'`（**生成物，不手改**） |

### 1.7 P1-4 工位状态牌与名牌合并成一体

| 项 | 内容 |
|---|---|
| 问题 | 状态牌浮在**人像正上方**（实测 y=427），名牌在**人像正下方**（y=601）⇒ 中间隔 **174px** 的人像 ⇒ 看一个人要来回跳两趟；名牌第二行还常与姓名重复（「财务专员 / 财务专员」） |
| 改法 | `components/OfficeDesk.tsx`：`.office-state-line` **移进** `.office-nameplate`（同一块牌）；`styles/office.css`：状态牌**不再是绝对定位**、摘掉气泡底色（状态弱化到与名牌同族，徽标的色/形与文字两处表达都保留）；姓名与岗位**同名时不渲染第二行**（与 R-1 办公室 DOM 结构不动的红线不冲突——改的是名牌内部） |
| 实测 | 状态牌↔名牌垂直距离 **1px**（验收 ≤ 24px）；名牌高 37px（同名）/ 51px（不同名）；徽标/文字两处表达仍在 |

### 1.8 P1-5 观测指标卡按语义分 2 组 × 4 张

| 项 | 内容 |
|---|---|
| 问题 | 8 张卡塞进一个 `auto-fill minmax(180px,1fr)` 网格 ⇒ 1600px 视口排成 5+3 ⇒ **第二排留 848px 的空** |
| 改法 | `components/pages/ObservabilityPage.tsx`：分成「运行与调用」4 张 + 「质量与用量」4 张两组，每组一排 4 列（列数同样走 `--card-cols` ⇒ 与主管页同口径）；`styles/views/workforce.css` 新增 `.obs-metric-groups / .obs-metric-group / .obs-metric-group-title / .obs-metric-grid` |
| 实测 | **2 组 × 4 张**；每组 `grid-template-columns = 270px 270px 270px 270px`（无空缺排）；每张卡的 `trace-metric-<key>` testid 保持不变（下游断言不受影响） |

### 1.9 P1-8 任务页签双列改容器自适应

| 项 | 内容 |
|---|---|
| 问题 | `minmax(320px,1fr) minmax(0,1.2fr)` —— 第二列的 min 是 0（容器一窄就能被压成 0 ⇒ 内容被裁）；退化断点按**视口**判（≤720px），而 1024px 视口时容器只有 700px ⇒ 断点**没触发** |
| 改法 | `repeat(auto-fit, minmax(360px, 1fr))`，并**删掉** `@media (max-width: 720px)` 那条视口断点；类名同步改 |
| ⚠️ 与设计稿的一处偏离（已记账） | 设计稿 §2.5 W-3 写的是 `minmax(320px, 1fr)`；按它的字面处方，1024px 视口下容器 700px 仍排得下两列（2×320+16 = 656 ≤ 700 ⇒ 实测 2 列 × 342px），**达不到该条自己的验收口径「1024px 视口下自动单列」**。⇒ 本批按**验收口径**把 min 提到 **360px**（2×360+16 = 736 > 700 ⇒ 折成单列） |
| 实测 | 1440px 视口：容器 1116px ⇒ **2 列**（550px + 550px）；1024px 视口：容器 700px ⇒ **1 列**（700px）✅ |

### 1.10 P1-9 名册页头汇总条

| 项 | 内容 |
|---|---|
| 改法 | `components/EmployeesRoster.tsx`：页头右侧加「N 人在册 · X 执行中 · Y 等审批 · Z 空闲」；**口径纪律**：状态分布**只数 `work_state` 说得清的人**，一个都没有时**整段不显示**（老后端/降级时 `work_state` 是 `undefined` ⇒ 写「0 执行中」就是把「算不出来」说成「没有」） |
| 实测 | 汇总条 = 「**7 人在册 · 0 执行中 · 0 等审批 · 6 空闲**」；`work_state` 全缺时只显示「N 人在册」 |

### 1.11 F-11 同一目的地只有一个名字

| 项 | 内容 |
|---|---|
| 问题 | 同一个抽屉有**三个名字**：左栏底部「全局配置」/ 对话工具条「检索配置」/ 抽屉标题「全局配置」⇒ 用户以为是三样东西（PRD F-11 证据） |
| 改法 | `src/views.ts` 新增 `DRAWER_LABELS`（抽屉目的地名字的**唯一出处**）；`shell/ModuleRail.tsx` / `components/pages/ChatRetrievalPage.tsx` / `components/AppDrawer.tsx` 三处**只读不存** |
| 实测 | 三处名字**全部** = 「检索配置」（左栏条目文本 / 对话工具条按钮文本 / 抽屉标题文本） |

### 1.12 F-12 左栏里同一批人只列一次

| 项 | 内容 |
|---|---|
| 现状核对（实测） | 左栏工位组 7 人，`rail-employee-*` **7 个且唯一 7**（无重复）；左栏条目**只含姓名与忙闲点**，**不含**岗位与职责文案；名册画布那张卡**有**职责文案 ⇒ F-12-a 要求的「信息差」在产品上**已经成立** |
| 本批做的东西 | ① **锁进守卫**（`tests/railPersonList.test.tsx`）：同一个人在左栏只出现一次 / 左栏条目不含岗位与职责 / 画布那一侧**确实**有职责（否则就成了「两边都没有」，信息差无从谈起）；② **产品侧补一处真实重复**：名册卡头此前把「姓名 / 岗位」两行都写出来，同名时同一句话写两遍（「财务专员 / 财务专员」）⇒ 现在同名**不渲染第二行**（与办公室名牌同一条纪律） |
| 明确不做 | ① 删左栏的人条目 ⇒ 会破 `e2e/shell.spec.ts` / `views.spec.ts` / `workspace.spec.ts` 等**浏览器级回归**（它们用 `rail-employee-*` 定位），且 PRD F-12-a 本身要求「左栏只给谁在忙 + 进工作台」；② 把人从左栏挪进画布 ⇒ 与上一条冲突 |

---

## 2. 怎么验证（命令 + 输出）

### 2.1 前端

```powershell
cd C:\codePlace\VRstaff\.wtfe3\frontend
npx tsc --noEmit                        # rc=0
npx tsc -p tsconfig.tests.json --noEmit # rc=0
npm run gen:tokens                      # [gen-tokens] tokens=184 → src/theme/tokens.gen.ts
git diff --exit-code src/theme/tokens.gen.ts   # rc=0 (与 tokens.css 逐字一致)
npx vitest run                          # Test Files 100 passed (100) | Tests 918 passed (918)
```

### 2.2 后端守卫（本批未改后端）

```powershell
cd C:\codePlace\VRstaff\.wtfe3\backend
.venv\Scripts\python.exe -m pytest tests/test_frontend_case_mutation_coverage_guard.py tests/test_frontend_measurement_backing_guard.py -q
# 20 passed, 1 warning in 4.67s

.venv\Scripts\python.exe -m scripts.dev.verify_e2e_catches_regressions --check-anchors
# [check-anchors] ✅ 变异清单健康: 1127 条, 锚点全部恰好命中 1 次
```

### 2.3 浏览器级实测（Playwright chromium）

- 起后端：`backend/.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18000`（隔离数据目录 `VRSTAFF_DATA_DIR`；`JWT_SECRET_KEY` / `ADMIN_SEED_PASSWORD` 会话期注入）
- 起前端：`npx vite --port 3000`（`/api` 代理到 18000）
- 截图 + 量测脚本（临时，用完即删）：登录 → 逐视图 → 1440×900 / 1024×800 / 375×812

**截图目录**：`dev-team/evidence/frontend-2026-11-19/`（仓库内 `evidence/` 被 gitignore ⇒ 归档在部门工作区）

| 文件 | 对应条目 | 视口 |
|---|---|---|
| `uxv3-P0-10-P0-13-F11-chat-1440x900.png` | P0-10 / P0-13 / F-11 | 1440×900 |
| `uxv3-F11-drawer-retrieval-config-1440x900.png` | F-11（抽屉标题） | 1440×900 |
| `uxv3-P0-9-chief-1440x900.png` / `-375x812.png` | P0-9 | 1440×900 / 375×812 |
| `uxv3-P0-11-P1-9-F12-employees-1440x900.png` / `-375x812.png` | P0-11 / P1-9 / F-12 | 1440×900 / 375×812 |
| `uxv3-P1-4-office-1440x900.png` / `-375x812.png` | P1-4 | 1440×900 / 375×812 |
| `uxv3-P1-5-observability-1440x900.png` / `-375x812.png` | P1-5 | 1440×900 / 375×812 |
| `uxv3-P1-8-workspace-1440x900.png` / `-1024x800.png` | P1-8 | 1440×900 / 1024×800 |
| `uxv3-P0-3-rail-collapsed-1440x900.png` / `-rail-expanded-after-icon-1440x900.png` | P0-3 | 1440×900 |
| `uxv3-P0-10-chat-375x812.png` | P0-10 | 375×812 |

**实测数字（1440×900）**

| 项 | 实测值 | 验收口径 | 判定 |
|---|---|---|---|
| 折叠态左栏宽度 | 64px | — | — |
| 折叠态左栏**溢出元素数** | **0** | = 0 | ✅ |
| `.module-rail-body` | `scrollWidth 63 = clientWidth 63` | 无横向溢出 | ✅ |
| 折叠态会话组 | 一枚图标按钮，`aria-label="会话"`，列表本体不渲染 | 图标按钮有 aria-label | ✅ |
| 主管页四个网格列数 | 全部 `270px ×4` | 列数一致 | ✅ |
| 主管页四个区块右缘 | 全部 `1408px` | 右缘对齐 | ✅ |
| 能力条 / 快捷入口 | 4 / 4 | 各 4 条 | ✅ |
| 推荐词 chip 宽度 | 214 / 200 / 287 / 144px | 内容自适应（此前 510 / 858） | ✅ |
| 推荐词 chip 圆角 | `9999px` | chip 形态 | ✅ |
| 空态三块相邻间距 | 24px / 12px ⇒ `max−min = 12` | ≤ 32px | ✅ |
| 发送键 | 32×32px，圆角 `8px`，`#31363B` | 8px 圆角深色方钮 | ✅ |
| 能力 chip 颜色 | 全部 `rgb(86,99,109)`（1 种） | 统一中性色 | ✅ |
| `(demo)` 字面量 | 0 处 | 不出现 | ✅ |
| 工位状态牌↔名牌 | **1px** | ≤ 24px | ✅ |
| 观测指标卡 | 2 组 × 4 张，每组 4 列 | 2 组 × 4 | ✅ |
| 任务页签网格（1440 / 1024） | 2 列 550px / **1 列** | 1024px 视口单列 | ✅ |
| 名册汇总条 | 「7 人在册 · 0 执行中 · 0 等审批 · 6 空闲」 | 有汇总 | ✅ |
| 左栏人员 | 7 个且唯一 7 | 每人一次 | ✅ |
| 三处抽屉名字 | 全部「检索配置」 | 全局同名 | ✅ |
| console error | **1**（antd `message` 静态函数告警，非本批引入） | — | — |

### 2.4 浏览器级回归（Playwright）断言口径的同步（3 处）

| 文件 | 改动 | 原因 |
|---|---|---|
| `e2e/chief.spec.ts` | `chief-abilities > div` 计数 **3 → 4** | **规格变了**（设计 P0-9 要求能力条补到 4 条），不是迁就实现 |
| `e2e/shell.spec.ts` | 同上 | 同上 |
| `e2e/observability.spec.ts` | 「运行数」那张卡的定位从 `[data-testid="trace-summary"] > div` 改成 **`[data-testid="trace-metric-runs"]`** | P1-5 把指标卡收进分组 ⇒ 直接子节点不再是卡；**改用每张卡的稳定 testid**（钉语义不钉 DOM 层级） |

其余浏览器级用例涉及的 testid（`sidebar-embedded` / `chat-empty-welcome` / `chat-empty-suggestions` / `office-nameplate-name` / `rail-settings-config` / `app-drawer-retrieval-config` / `.ant-sender-actions-btn` / `trace-summary`）**全部未变** ⇒ 不受影响。

### 2.5 新守卫的「能红」证明（变异探针 8/8）

每条探针 = 临时改一处产品代码 → 跑对应守卫 → 记录红 → 立即还原（还原已用 `git status` 核对，**工作树只剩本批改动**）。

| # | 探针（改了什么） | 守卫 | 结果 |
|---|---|---|---|
| 1 | `ConversationRailGroup` 的折叠分支改成 `if (false)`（会话列表又塞回 64px 栏） | `tests/railCollapsed.test.tsx` | 🔴 红 |
| 2 | 主管页某个网格改回 `repeat(auto-fit, minmax(240px,1fr))` | `tests/cardColumns.test.tsx` | 🔴 红 |
| 3 | 左栏把抽屉名字抄成字面量「全局配置」 | `tests/drawerNaming.test.tsx` | 🔴 红 |
| 4 | 能力 chip 又渲染 `{c.name}`（`(demo)` 回到正文） | `tests/rosterChips.test.tsx` | 🔴 红 |
| 5 | 推荐词又加回 `styles={{ item: { width: 'calc(50% - 6px)' } }}` | `tests/chatChips.test.ts` | 🔴 红 |
| 6 | 发送键圆角改回 `50%` | `tests/chatChips.test.ts` | 🔴 红 |
| 7 | `.office-state-line` 样式改回 `position: absolute`（状态牌浮回人像头顶） | `tests/officeNameplate.test.tsx` | 🔴 红（1 failed / 3 passed） |
| 8 | 左栏条目文案改成「姓名 · 岗位」（与名册卡重复） | `tests/railPersonList.test.tsx` | 🔴 红（`expected '财务专员 · 报销结算专员' not to contain '报销结算专员'`） |

### 2.6 新增守卫清单（7 个测试文件 / 38 条用例）

| 文件 | 条数 | 守的性质 |
|---|---|---|
| `tests/railCollapsed.test.tsx` | 6 | P0-3 折叠态不渲染会话列表本体 / 无输入框与整宽块按钮 / 图标按钮有 aria-label / 每个条目都有可访问名 / 点它能展开左栏 / 源码层分叉 |
| `tests/railPersonList.test.tsx` | 3 | F-12 同一个人在左栏只出现一次 / 左栏不含岗位与职责 / 画布那一侧确实有职责 |
| `tests/cardColumns.test.tsx` | 9 | P0-9 列数口径只有一处（token + 四条规则 + 类名与组件同批改 + 旧写法消失）/ 能力条与快捷入口各 4 条 / P1-5 指标卡走同一 token / P1-8 auto-fit + 视口断点已删 |
| `tests/drawerNaming.test.tsx` | 5 | F-11 名字单一出处 + 三个界面逐字相同 + 都不许自己抄字面量 |
| `tests/rosterChips.test.tsx` | 5 | P0-11 无 `(demo)` 字面量 + 挂 DemoBadge + 中性色 + 风险档仍在 title / P1-9 汇总条 + 状态分布只数说得清的人 |
| `tests/chatChips.test.ts` | 6 | P0-10 不是整宽长条 + chip 形态在样式层 + hover + 空态节奏 / P0-13 发送键 8px 方钮 |
| `tests/officeNameplate.test.tsx` | 4 | P1-4 状态牌在名牌里 + 不再绝对定位 + 同名不写两遍 + 岗位不同时仍在 |
| `tests/helpers/cssRule.ts` | （工具） | 取「生效的那条」规则体：注释命中 / 覆盖规则 / 选择器列表 三种判据失明都在这里堵掉 |

> ⚠️ 这 7 个新文件**不在** 37 文件覆盖矩阵里（矩阵只管「用例 ↔ 变异」一一对应，新登记需要改 `backend/scripts/dev/verify_e2e_catches_regressions.py` 的变异注册表 ⇒ 超出本批「后端零改动」的边界）。本批**没有改动任何受管测试文件的用例集合**（37 个文件的 `it()` 名称一个没动）⇒ 矩阵与实测背书两份清单**都无需改动**。

---

## 3. 影响面

| 层 | 影响 |
|---|---|
| `views.ts` | 新增 `DRAWER_LABELS`（**只增不改**）⇒ 14 个 view id、可达性契约、`nav` 槽位判定**全部未动** |
| 导航判定 | **未新增**任何 `nav === 'drawer'` 分支（`shell/navigation.ts` 仍是唯一主人；`tests/moduleDeepLink.test.ts` 原样绿） |
| Token 管线 | `--bg-app` 改值 + 新增 `--card-cols` ⇒ 走 `tokens.css → gen:tokens.mjs → tokens.gen.ts`，**生成物与源逐字一致**（`tokensGenSync.test.ts` 绿） |
| 样式层 | 新增 `--card-cols` / `.chat-prompts*` / `.obs-metric-*` / `.roster-head-meta` / `.roster-summary` / `.roster-cap-chip(s)`；改 `.office-state-line` / `.office-nameplate` / 四个 chief 网格 / `.ws-row-d`（**无死规则**：`deadCssClassGuard.test.ts` 绿） |
| 窄屏 | `--card-cols` 的降档写在**视图层**（`.chief-block` / `.obs-block` 各自覆盖）⇒ 不写进 `tokens.css` 的 `:root`（理由见 §6 已知风险 3） |
| 后端 | **零改动**：`backend/` 下 0 行 diff（`git diff --stat` 只有 `frontend/`） |
| 文档 | 本报告 + `deliverables/`；**未改** README 与 `docs/interview/`（本批无「界面与文档口径」类条目） |

---

## 4. 回滚方式

| 场景 | 处置 |
|---|---|
| 回滚整批 | `git revert <本批 commit>`（单 commit）⇒ 前端回到 `release/vrstaff-v2-2026-11-19` 的形态；后端不受影响 |
| 只回滚 token 批（P1-1 + `--card-cols`） | 改 `tokens.css` 两处 → `npm run gen:tokens` → 连 `tokens.gen.ts` 一起提交（**必须同 commit**，否则 `tokensGenSync` 红） |
| 只回滚类名批（P0-9 / P1-8） | 类名与组件**同批改、同批回滚**：4 个 chief 网格类名 + 1 个 `ws-row-d` 类名，`employees.css` 与 `ChiefHome.tsx` / `EmployeeWorkspace.tsx` 一起回 |
| 回滚 F-11 改名 | 改 `views.ts::DRAWER_LABELS` 的**一个值** ⇒ 三处一起变（单一出处 ⇒ 一处回滚即全体回滚） |
| 只想撤掉折叠态的新形态 | `shell/ConversationRailGroup.tsx` 去掉折叠分支 + `ModuleRail.tsx` 去掉 `collapsed` 传参 ⇒ 回到旧行为（代价：折叠态又溢出） |
| 兜底 | 回滚前用同一套 Playwright 脚本重拍一轮截图对照（脚本已随报告留在部门工作区外的临时目录，未入库） |

---

## 5. 已知风险

1. **F-11 的改名是可见变化**：左栏底部与抽屉标题从「全局配置」改成「检索配置」。PRD §7.1 Q3 采用「选项 B：两个模块都保留，但改名」⇒ 入口**没动**（两个模块都还在），只是名字统一。若产品侧更倾向中性词（如「系统设置」），改 `views.ts::DRAWER_LABELS` 一个值即可（三处一起变）。
2. **F-11-b / F-11-c 未做（待裁定）**：
   - **F-11-b**「5 种抽屉 kind 全部在 `views.ts` 有登记条目（`nav:'drawer'`）」—— 要加 5 个 view id ⇒ **破「14 个 view id 一个都可达」的红线**（`viewsRegistry.test.ts` 的可达性契约）⇒ 本批**不做**，记为待技术总监裁定。
   - **F-11-c**「左栏底部「全局配置」入口是否两个模块都出现」—— PRD §7.1 Q3 已采用「两个模块都保留 + 改名」，本批按该口径落地（两个模块都还在）；**仍记为待确认**。
3. **`--card-cols` 的窄屏降档写在视图层而不是 `tokens.css`**：`gen-tokens.mjs` 用 `:root { … }` 正则解析 token，`:root` 里的媒体查询块会被读成「token 的最后一个值」⇒ 生成物与基线值对不上（`tokensGenSync` 会红）⇒ 降档必须写在**消费点所在的视图层**（`.chief-block` / `.obs-block` 各自覆盖）。代价：降档规则不在 token 文件里，将来加新的卡片网格时**要记得自己写一条**（本批的 `cardColumns.test.tsx` 守住了「四个网格都走同一 token」这一半）。
4. **P1-8 的 min 取 360px 而不是设计稿写的 320px**（§1.9）：按设计稿字面处方达不到它自己的验收口径（「1024px 视口下自动单列」）⇒ 按验收口径取值。若技术总监要求严格照设计稿处方，改回 320px 只需改 `employees.css` 一处 + 类名同步，**但 1024px 视口会回到 2 列**。
5. **空态布局改成「引导区贴输入区」**：设计 C-3 的正文写的是「顶部对齐 + 固定上边距 96px」，而 PRD F-05-a 的验收是「三块的**两个相邻间距** `max − min ≤ 32px`」—— 两者互斥（顶部对齐 ⇒ 推荐词与输入区之间会留几百像素）。本批按 **PRD 的验收口径**落地（引导区底部对齐，空白收在画布上方），实测相邻间距 24px / 12px。
6. **本批未跑浏览器级 E2E 全量**：Playwright 全量在本机约 90 分钟（review-vrstaff-v3 §D-7 实测 ~29s/条），本批只跑了**与改动直接相关的量测脚本**（逐视图截图 + 几何量测）与 §2.4 列出的 3 处断言同步。**CI 的浏览器 E2E 档仍是未验证项** —— 3 处断言同步已按「规格变更」逐条说明，但**没有在本机实跑全量 E2E**。
7. **未在 Firefox / Safari 验证**；375px 只做了 Chromium 实测（截图在 `evidence/frontend-2026-11-19/`）。
8. **视觉未做人工评审**：本批的「好看」由**设计侧的验收口径**（列数/右缘/间距/形状/颜色）逐条量测代替；颜色口径只验了「chip 只有一种中性色」，没有做主观评审。
9. **`(demo)` 的识别仍是前端兜底**：后端 `capabilities[].name` 里仍混着 `(demo)` 后缀（该由后端补独立 `is_demo` 字段）⇒ 前端用正则剥离后缀（`DemoBadge.tsx::splitDemoSuffix`）。后端补字段后，这条兜底可删（届时 `splitDemoSuffix` 与两处消费点一起改）。
10. **F-12 的产品侧只补了「同名不写两遍」**：PRD F-12-a 要求的「左栏与画布的信息差」在产品上**本来就成立**（实测：左栏只有姓名与忙闲点，画布才有职责/能力/转交）⇒ 本批把它**锁进守卫**，没有为了「看起来有改动」去动导航结构（那会破浏览器级回归）。

---

## 6. 附：本批**明确不做**的项（沿用批次口径）

设计 P2-2（合并编排/审批/观测组）、P2-1（19 条 codemod 类名改语义名）、P2-4（会话列表抽屉化）、P2-5/P1-6（后端 run 端点）、P2-6（深色档）—— 均不在本批；理由与风险沿用上一批口径，本报告不重复。
