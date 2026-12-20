# VRstaff 双模块 IA 重塑 · 知识库 / 虚拟员工 SPEC（ChatGPT 桌面端哲学）

> **后续（2026-12-21）**：本 SPEC 定下的 token 取值（青绿主色 `#0D7480`、冷灰纸面、6/8/12 圆角、1200 断点）
> 已由 `specs/doccrm-alignment-refactor-spec.md` 接管（DocCRM 对齐：品牌蓝 `#1769E0`、淡蓝白纸面、
> 5/9/16 圆角、1350/900/768/480 断点）；单模块信息架构与无路由外壳正由同一份规约接管（实施中）。
> 本文只作决策沿革留档。

> **为什么需要这份 SPEC？**
>
> 2026-10-26 品牌重塑把前端换成了「顶栏 + 工位栏 + 浮动消息面板」三栏架构（见 `specs/brand-restyle-spec.md`）。
> 2026-10-29 用户判定**页面布局仍然杂乱**，并要求按 ChatGPT 桌面端的设计哲学重排，
> 拆成**知识库 / 虚拟员工**两大模块。
>
> 本轮与上一轮的关系：上一轮换的是**皮肤**（配色 token + 圆角 + 字体），
> 这一轮换的是**骨架**（信息架构 + 布局 + 交互）。
> ⚠️ 本 SPEC **正式推翻** `brand-restyle-spec.md` 的「三栏新架构 + 六大页面」信息架构（§四）
> 与「浅/深双主题」决策（§二/§三），推翻记录见 §九。
>
> **本文件即 `specs/ia-restyle-spec.md` 的正文内容**——实施时由任务 T0 原样落盘。

---

## 一、需求原文与用户确认决策

### 1.1 需求原文（2026-10-29）

> 「页面的布局还是有点杂乱，请根据 ChatGPT 桌面端的设计哲学，帮我优化页面布局与用户交互。
> 分成知识库、虚拟员工两大模块。有不清楚的细节请询问我，我来告诉你。」

补充约束（同一轮对话内确认）：

- **纯前端**，不改后端、不新增端点、不改现有端点语义。
- **分两期交付**：先 IA 骨架，再视觉打磨。
- **直接替换**，不保留新旧双壳并行；出问题靠 git 回退。

### 1.2 用户已确认的决策（2026-10-29 六轮问答台账）

| 轮次 | 议题 | 结论 |
|---|---|---|
| R1 | 模块切换载体 | **左栏顶部两个入口**（知识库 / 虚拟员工） |
| R1 | 知识库模块主表面 | **对话为主**（文档 / 图谱收进左栏与抽屉） |
| R1 | 虚拟员工模块主表面 | **办公室场景为主** |
| R1 | ChatGPT 硬原则（多选） | **撤页头** + **详情走右抽屉** |
| R1 | 同上（未选项） | ❌「换对象不换页」、❌「取消浮动悬浮入口」⇒ **模块内保留画布粒度**；**MessageDock 保留** |
| R2 | 编排 / 审批 / 观测落位 | **左栏分组切换整块画布** |
| R2 | 文档管理操作落位 | **左栏文档分组 + 右抽屉** |
| R2 | 知识图谱落位 | **宽抽屉（70% 全屏宽）** |
| R2 | 视觉语言 | **收敛为中性灰单主题** |
| R3 | 中性灰范围 | **只换品牌主色与表面 / 描边，风险与状态语义色全部保留** |
| R3 | 左栏分组 | **平铺不折叠**：知识库 = 会话+文档；虚拟员工 = 工位+编排+审批+观测 |
| R3 | 员工工作台 | **保留为独立页**（换整块画布，不是抽屉） |
| R3 | MessageDock | **改为纯通知列表** |
| R4 | 交付节奏 | **分两期** |
| R4 | 改造边界 | **纯前端，不动后端** |
| R4 | 顶栏终态 | **只留品牌 + 用户菜单** |
| R4 | 尺寸规格 | **跟 ChatGPT**：圆角 12–16px + 宽松留白 |
| R5 | 回退策略 | **直接替换，靠 git 回退** |
| R5 | 中性灰冷暖 | **冷灰**（沿用 `#F7F9FA` / `#E4E9ED`，主色转近黑） |
| R5 | 配置型页面（拓展 / 管理） | **左栏底部设置区** |
| R5 | 全局搜索 ⌘K | **本期不做** |
| R6 | 工位组内部结构 | **组首一项「办公室场景」，下面主管 + 员工位** |
| R6 | 检索配置面板（264px 第三栏） | **收进右抽屉，按需展开** |
| R7 | 模块切换器的排布 | **水平按钮排布**（2026-10-29 实施后追加）：竖排 → 横排 ⇒ 头部一行高，激活分段自带模块名 ⇒ 旁边那个"当前模块名"标题纯属重复，**一并删掉** |

---

## 二、问题诊断：现状「杂乱」的实证

### 2.1 当前外壳构成

```
<Layout style="height:100dvh">                                  App.tsx:177
├─ <Header class="topnav-shell">                                 App.tsx:179
│   └─ <TopNav>  品牌 + 6 个一级页按钮 + 次级▾(拓展/管理) + 主题钮 + 用户菜单   TopNav.tsx:52-105
└─ <Layout>
    ├─ <StationRail>  antd <Sider> width=224 collapsedWidth=64  App.tsx:185-190
    │    └─ .station-body 主管位 → divider → 7 员工位(30s 名册轮询)  StationRail.tsx:114-167
    └─ <Layout>
        ├─ <TopBar class="shell-topbar"> 页标题 + 上下文指标 + 页操作  TopBar.tsx:102-123
        └─ <Content key={view} class="view-enter">              App.tsx:197-210
            ├─ 视图渲染分支（14 个 view）                       App.tsx:212-278
            └─ <MessageDock>  position:fixed; z-index:900      App.tsx:281 / shell.css:324-333
```

### 2.2 杂乱来源（8 条，全部带 file:line 实证）

1. **同一目的地 4–5 条入口**：`approvals` 可从 TopNav 一级、MessageDock 项、ChiefHome 快捷入口、编排页审计行到达；`employees` 可从品牌位、MessageDock、名册主管卡到达。
2. **四块并列导航面**：TopNav 6 项 + TopNav 次级 2 项 + StationRail（主管+7 员工）+ MessageDock 3 项 + ChiefHome 快捷入口 3 项 + OverviewPage 控制面板 2 按钮。
3. **页头与页内标题并存**：TopBar 常驻渲染，沉浸态要单独写 CSS 规则把它藏掉（`office.css:627`）。
4. **浮层压内容**：`.msgdock` 为 `position:fixed; z-index:900`，`.view-enter` 的 `transform` 使其相对内容区而非视口定位（`office.css:599-603` 已记录该机理）。
5. **对话页横向四栏**：224（工位）+ 280（会话历史，`Sidebar.tsx:213`）+ ChatWindow + 264（检索配置，`ChatRetrievalPage.tsx:145`）≈ 1000px 起。
6. **样式层几乎不存在**：全 src **636 处 `style={{`**，分布在 44/93 个 ts/tsx；`shell.css` 仅 455 行且只覆盖外壳四类。
7. **`dashboard` 无 UI 入口**：全 src 无 `jumpToView('dashboard')`，观测页用本地 tab state 直接渲染（`App.tsx:258` 分支为死分支）。
8. **跨模块耦合**：`ChatWindow` 同时服务知识库侧 chat 与员工侧工作台 tab（`ChatWindow.tsx:37,182`、`ChatRetrievalPage.tsx:74`）；`OverviewPage.tsx:81-96` 控制面板里放着检索策略 / 五路 RRF / 检索层权限（知识库 concern 混在员工页）；`MessageDock.tsx:63-92` 一个浮层同时暴露对话与员工动态；`DashboardView.tsx:197` 有「知识库总览」卡片却挂在观测页下。

### 2.3 可直接复用的 ChatGPT 式惯例（不重造）

- 左会话列表 / 中对话 / 右配置三栏：`ChatRetrievalPage.tsx:50-154`
- X `Conversations` 分组列表：`Sidebar.tsx:91-124`
- 滚动区与输入框为兄弟节点（sticky composer 不变量）：`ChatWindow.tsx:870-872`
- 底部固定 composer + 渐隐遮罩：`ChatWindow.tsx:961-990`
- X `Sender` / `Bubble.List` / `Welcome`+`Prompts` / 自建钉底 `stickToBottom`：`ChatWindow.tsx:1008-1013, 902-907, 802-856, 899-901, 550`
- 右侧 Drawer 详情：`OfficeEmployeeDrawer.tsx:57-62`、`GraphView.tsx:440`、`TraceRunDrawer`
- 沉浸模式（藏侧栏顶栏）+ 系统全屏：`VirtualOffice.tsx:224-260`、`useOfficeFullscreen`

### 2.4 必须尊重的既有契约

- `views.ts` 单一真相源：`View` 联合（14 id，`views.ts:47-61`）、`NavSlot`（`:64`）、`VIEWS`（`:77-165`）、`viewTitle()`（`:181-183`）、`canSee()`（`:186-189`）、`SIDER_WIDTH/SIDER_COLLAPSED`（`:44-45`）
- 导航 store 管线：`pendingView`/`pendingDocId`/`openPreviewAfterJump`/`pendingEmployeeId`/`pendingQuestion` + `jumpToView`/`jumpToEmployee`/`jumpToDocument`/`jumpToChatWithQuestion` + `consume*`（`stores/navigation.ts:34-126`），App 侧订阅 `App.tsx:116-125`
- 视图切换真源是 `App.tsx` 私有 useState（`view`/`activeEmployeeId`/`navCollapsed`，`App.tsx:62-64`）
- token 管线：`styles/tokens.css` → `scripts/gen-tokens.mjs` → `theme/tokens.gen.ts` → `main.tsx` 的 `buildThemeConfig(mode)`（`main.tsx:30-54`）；改色必须跑 `npm run gen:tokens`
- X-First 白名单、antd Tag 禁 `var()`、语义色唯一出处 `theme/semantic.ts`、演示数据必带 `DemoBadge`
- 后端两套员工数据源刻意并存：`/api/office`（场景）与 `/api/employees`（名册），**不合并**
- **会话不带 `employee_id` 维度**：`employee_id` 只在每轮请求携带（`backend/app/api/chat.py:63,1363`），不落库 ⇒ 员工工作台对话与主管对话共用同一会话池，左栏**无法**按员工过滤会话（既有缺口，本轮纯前端不改）

---

## 三、信息架构（目标形态）

```
┌ TopNav（细品牌条，仅品牌位 + 用户菜单）────────────────────────────────────┐
├ ModuleRail（260px，可折叠 64px）┬ Content（主画布，⛔无页头）───┬ Drawer（可选）┤
│  [知识库] [虚拟员工] ← 模块切换  │                              │  详情 480px  │
│  ─────────────────────           │                              │  图谱 70vw   │
│  知识库模块：                     │   对话 / 办公室场景 /         │              │
│   ⌕ 会话                          │   主管首页 / 员工工作台 /     │              │
│   ▤ 文档                          │   编排 / 审批 / 观测          │              │
│  虚拟员工模块：                    │                              │              │
│   🏢 工位                         │                              │              │
│      · 办公室场景                 │                              │              │
│      · 主管                       │                              │              │
│      · IT 服务台 …                │                              │              │
│   ⛓ 编排                         │                              │              │
│   ✓ 审批                         │                              │              │
│   📈 观测                         │                              │              │
│  ─────────────────────           │                              │              │
│  ⚙ 设置：检索配置 / 拓展 / 管理   │                              │              │
└──────────────────────────────────┴──────────────────────────────┴──────────────┘
                                              [MessageDock 通知 FAB，右下]
```

### 3.1 壳层

| 元素 | 处置 | 依据 |
|---|---|---|
| `TopNav` | **保留但瘦身为品牌条**：品牌位 + 用户菜单。删 6 个一级页按钮、删次级▾、删主题切换钮 | R1 / R4 |
| `TopBar` | **删除组件 + 删除 `.shell-topbar-*` 样式**；页标题改由左栏分组标题与对话内标题承担 | R1 |
| `StationRail` | **删除组件**，工位组并入新 `ModuleRail` | R3 / R6 |
| `MessageDock` | **保留**：改纯通知列表；点击展开在右抽屉内，**不再跳页** | R3 |
| `Sidebar`（会话历史） | **保留组件**，从 `ChatRetrievalPage` 抽出，成为左栏「会话」组 | R3 |
| 侧栏宽度 | 224 → **260px**（折叠态仍 64px） | R4 |

### 3.2 知识库模块

- **主画布** = 对话。`ChatRetrievalPage` 重写为「对话画布」——**只剩 `ChatWindow`**。会话历史移至左栏，检索配置移至右抽屉，底部「检索结果 / 图谱」可折叠面板移除（图谱改走宽抽屉）。
- **左栏「会话」组**：`Sidebar.tsx` 原样复用（`Conversations` 分组「我的会话 / 其他用户」，`Sidebar.tsx:91-124`），组标题 + 搜索框保留。
- **左栏「文档」组**：文档列表（新组件 `DocumentRailList`），组末放一个动作项「知识图谱」。
- **右抽屉**：文档预览 + 管理（上传 / 权限 / 版本 / 删除，`DocumentManager` 的表格与权限 Modal 搬进抽屉）；知识图谱（`GraphView` 搬进 **70vw 宽抽屉**）；检索配置（现 `ChatRetrievalPage.tsx:145-181` 的 264px 常驻面板，按需推出）。
- **设置区**：`OverviewPage.tsx:81-96` 的演示档控制面板（模型服务商 / 检索策略 / 全局权限）搬到这里——**检索与权限是知识库 concern**，不该出现在员工总览。

### 3.3 虚拟员工模块

- **主画布默认 = 办公室场景**：`VirtualOffice` → `OfficeScene` → `OfficeDesk`（四态视觉契约不变）。
- **左栏「工位」组**（组首一项 + 主管 + 员工位）：`办公室场景` → 画布 `office`；`主管` → 画布 `chief`（`ChiefHome`）；7 个员工位（名册数据渲染，带状态点）→ 画布 `workspace`（`EmployeeWorkspace` 三 tab 保留）。
- **左栏其余分组**：`编排` → 画布 `orchestration`；`审批` → 画布 `approvals`；`观测` → 画布 `observability`。
- **右抽屉**：点办公室场景里的工位 → `OfficeEmployeeDrawer`（现有），**新增「进入工作台」按钮** → 换整块画布到 `workspace`。
- **名册卡阵（`EmployeesRoster`）**：作为工位组的展开形态放在左栏底部「全部员工」项（R6-Q1 的细化，**实施时可推翻**）。

### 3.4 右侧抽屉（统一详情载体）

| 抽屉内容 | 宽度 | 来源 |
|---|---|---|
| 员工详情 | `min(480px, 100vw)`（沿用） | `OfficeEmployeeDrawer.tsx:57-62` |
| 文档预览 + 管理 | 480–560px | `DocumentManager` 的 Modal → `Drawer` |
| 知识图谱 | **70vw** | `GraphView.tsx:316-440` |
| 检索配置（演示档） | 264–320px | `ChatRetrievalPage.tsx:145-181` |
| 通知内容（MessageDock 展开） | 320px | `MessageDock.tsx:57-94` |

抽屉状态统一收进 `stores/navigation.ts`（或新建 `stores/drawer.ts`）：`{ open, kind, payload, width }`。

### 3.5 左栏底部设置区

`检索配置`（演示档，知识库 concern）｜`拓展`（`extensions`）｜`管理`（`admin`，`requiresRole: 'admin'`，`views.ts:123-127`）。

### 3.6 视图 id 映射与可达性契约（14 个 id 全部保留）

| view id | 新归属 | 触发入口 | 说明 |
|---|---|---|---|
| `chat` | 知识库 · 画布 | 左栏「会话」组选中 | 主管受理链路（`employee_id` 空） |
| `docs` | 知识库 · 抽屉 | 左栏「文档」组 | 深链时开抽屉并定位 `pendingDocId`（复用 `stores/navigation.ts:46` 机制） |
| `graph` | 知识库 · 宽抽屉 | 左栏「文档」组末项 | 深链时开 70vw 抽屉 |
| `office` | 虚拟员工 · 画布 | 左栏「工位」组首项 | 默认主画布 |
| `chief` | 虚拟员工 · 画布 | 左栏「工位」组主管位 | — |
| `workspace` | 虚拟员工 · 画布 | 左栏员工位 / 办公室抽屉按钮 | — |
| `orchestration` | 虚拟员工 · 画布 | 左栏「编排」 | — |
| `approvals` | 虚拟员工 · 画布 | 左栏「审批」 | — |
| `observability` | 虚拟员工 · 画布 | 左栏「观测」 | — |
| `employees` | 虚拟员工 · 画布 | 左栏「全部员工」 | 演示档控制面板拆走（→ 知识库设置区） |
| `tasks` | 虚拟员工 · 画布 | 编排页第三页签 | 深链保留 |
| `dashboard` | 虚拟员工 · 画布 | 观测页页签 | **当前无 UI 入口**（`App.tsx:258` 死分支）→ 保留深链，改为跳观测页并激活 dashboard 页签 |
| `extensions` | 设置区 | 左栏底部 | — |
| `admin` | 设置区 | 左栏底部（admin 角色） | — |

**不变式**：任一 view id 均可通过 `jumpToView(id)` 到达；模块切换不丢失可达性。

---

## 四、视觉规格

### 4.1 token 映射表

| 项 | 现值 | 目标值 | 处置 |
|---|---|---|---|
| `--brand` | `#163A4A`（深青蓝） | **`#31363B`**（近黑冷灰；白字 ≈9.8:1） | 换 |
| `--brand-text` | `#1C4A5E` | `#2B3034` | 换 |
| `--bg-app` / `--bg-subtle` | `#F7F9FA` / `#FFFFFF` | 沿用（冷灰） | 留 |
| `--border-default` | `#E4E9ED` | 沿用 | 留 |
| `--text-primary` / `-secondary` / `-tertiary` | `#263238` / `#56636D` / `#909CA6` | 沿用 | 留 |
| 风险四级 | `#48A878`/`#D49048`/`#D1604A`/`#757575` | **全部保留** | 留 |
| Agent 紫 / 检索青 | `#635B99` / `#379392` | **全部保留** | 留 |
| 圆角 | 4 / 6 / 8 / 8 | **6 / 8 / 12 / 16**（`--radius-lg/xl`） | 换 |
| 页面内边距 | 24px | **32px**；卡片内边距 16px → **20px** | 换 |
| 正文字号 / 标题 | 14px / — | 14px 沿用，标题 18 / 22px | 部分 |
| 主题 | 浅 + 深双档 | **仅浅档**（`[data-theme="dark"]` 块整体删除） | 换 |
| 侧栏宽 | 224px | **260px**（折叠 64px 沿用） | 换 |

### 4.2 单主题化的连锁改动（必须同批完成）

`tokens.css` 删 `[data-theme="dark"]` 块 → `scripts/gen-tokens.mjs` 改单块解析 → `theme/tokens.gen.ts` 只留 `tokens`（删 `darkTokens` 与 `themeTokenMaps` 的 dark 分支）→ `main.tsx` 的 `buildThemeConfig(mode)` 简化为恒定 `defaultAlgorithm` → `stores/theme.ts` 的切换钮与 `vrstaff_theme` 持久化移除 → `index.html` 首帧防闪烁内联脚本移除 → 守卫 `themeTokens.test.ts` / `tokenContrast.test.ts`（浅深双档 → 单档 AA）/ `tokensGenSync.test.ts` / `themeToggle.test.tsx`（改为断言**不存在**主题切换钮）同步改写。

> ⚠️ `office-` / `avatar-` / `emp-` 前缀 token 仍锁浅色；单主题化后自然满足（浅色即唯一档），但**不得**被主色改写波及。

---

## 五、交互规格（用户故事 + 验收标准）

### US-1 模块切换

> 作为用户，我想在「知识库」和「虚拟员工」两个模块间一键切换，以便专注在当前任务上而不被另一模块的入口干扰。

**验收**
- Given 处于任一模块，When 点击左栏顶部另一模块入口，Then 左栏分组整体替换为该模块的分组，主画布切到该模块的默认画布（知识库→对话；虚拟员工→办公室场景）。
- Given 曾在两个模块各选过画布，When 来回切换，Then 各自记住上次的画布选择。
- Given 处于虚拟员工模块，When 切到知识库模块，Then 名册 30s 轮询停止。

### US-2 知识库模块

> 作为用户，我想左栏就是我的会话与文档，中间永远是对话，这样我提问与查证不需要在页面之间来回跳。

**验收**
- Given 在知识库模块，When 观察主画布，Then 只看到对话，**看不到**任何页头标题条。
- Given 在知识库模块，When 点左栏「文档」组某文档，Then 右侧推出预览 + 管理抽屉，**主画布不变**（仍是当前会话）。
- Given 抽屉里的文档，When 点「删除 / 编辑权限」，Then 动作可达且不跳转页面。
- Given 在对话页，When 需要调整五路检索权重，Then 点工具条按钮后右抽屉推出检索配置面板，而非常驻第三栏。

### US-3 虚拟员工模块

> 作为用户，我想一进模块就看到办公室里谁在忙，点谁就展开他的详情，需要深聊时再进他的工作台。

**验收**
- Given 进入虚拟员工模块，Then 主画布默认是办公室场景（9 个工位，四态徽标不变）。
- Given 在办公室场景，When 点某工位，Then 右侧抽屉展开该员工详情（状态 / 职责 / 在办任务 / 动作账本）。
- Given 抽屉已展开，When 点「进入工作台」，Then 主画布换成该员工工作台（对话 / 任务 / 动作账本 三 tab）。
- Given 在虚拟员工模块，When 点左栏「编排 / 审批 / 观测」，Then 主画布整体替换为对应画布，**不是**抽屉。

### US-4 通知

> 作为用户，我想要一个不打断我的通知入口，告诉我「有东西等我」，但点开之前不替我做跳转决定。

**验收**
- Given 右下角通知 FAB 存在，When 点击展开，Then 展开的是通知内容（待审批数 / 员工动态 / 流式状态），**当前画布不变**。
- Given 展开的通知面板，When 点击其中一项，Then 内容在右抽屉内展示，**不发生画布跳转**。

### US-5 失效与降级

> 作为用户，当某个数据源坏了，我要看到"算不出来"，而不是看到"一切正常"。

**验收**
- Given 办公室数据源降级，Then 全员显示 `unknown`（桌面留空 + 灰问号徽标）+ 顶层降级横幅，**绝不**显示成「全员空闲」。
- Given 抽屉内容加载失败，Then 抽屉内显示错误原因 + 「重试」按钮，主画布不受影响。
- Given 图谱加载失败，Then 抽屉内 error 态，**对话画布不阻塞**。

---

## 六、状态 / 所有权 / 并发 / 失败 / 恢复语义

### 6.1 状态归属

| 状态 | 归属 | 说明 |
|---|---|---|
| `module`（knowledge / workforce） | `App.tsx` useState（与现有 `view` 同级，`App.tsx:62-64`） | 切走再切回**保留各模块上次画布** |
| `view` / `activeEmployeeId` | `App.tsx` useState | 不变 |
| 抽屉 `{open, kind, payload, width}` | navigation store（跨组件共享） | 单一真相源，避免多处各开各的 |
| 会话 / 消息 / 流式 | `stores/conversation.ts`、`stores/chat.ts` | 不变 |
| 名册 | `stores/workforce.ts` | 不变 |
| 办公室态势 | `stores/office.ts`（10s 轮询） | 不变；**与名册两套数据源不合并** |

### 6.2 并发与轮询

- **名册轮询收敛为一处**：现状 `loadRoster` 有 4 个并发挂载点（`StationRail` / `EmployeesRoster` / `ChiefHome` / `MessageDock`，`stores/workforce.ts:156-177`）→ 一期合并到 `ModuleRail` 单点，其余组件只读 store。
- **办公室 10s 轮询**：仅在 `office` 画布激活时运行；离开画布停表。
- **知识库模块不触发名册轮询**（工位组不在该模块）⇒ 模块切换天然减少请求。
- **抽屉请求与画布请求互不阻塞**；抽屉关闭不取消画布的流式输出。

### 6.3 语义不变式（改版最容易破的地方）

- 沉浸态必须藏**外壳两根栏**——新类名 `.module-rail` 与 `.topnav-shell`；`shellClassGuard.test.ts` 同步改写并**自证会红**。
- `office-*` / `avatar-*` / `emp-*` 前缀 token 仍锁浅色。
- `ChatWindow` 的「滚动区与输入框为兄弟节点」不变量（`ChatWindow.tsx:870-872`）不得破坏——否则输入框会浮起来。
- 语义色仍只有 `theme/semantic.ts` 一个出处；antd Tag 仍禁 `var()`。
- 演示数据仍必须带 `DemoBadge`。
- 四态视觉契约（`OfficeDesk.tsx:52-110`）：执行中 = 代码条在滚；等审批 = 待批文件 + 琥珀徽标；排队 = 号码牌且**静止无循环动画**；空闲 = 杯口热气且**无徽标**；未知 = 桌面留空 + 灰问号徽标。

---

## 七、实施纪律

1. **单一真相源**：视图注册表 `frontend/src/views.ts` 仍是唯一真相源；`NavSlot` 语义随本轮改写，但注册表机制不变（不再出现第二份导航声明）。
2. **可达性不断**：14 个 view id 一个不少，任一 id 可被 `jumpToView` 到达。
3. **演示数据必带角标**：无后端的配置项（模型切换 / 检索权重 / 评测快照 / 守卫报表）一律带 `DemoBadge`。
4. **语义色唯一出处**：`theme/semantic.ts`；antd Tag 禁塞 `var()`。
5. **守卫必须自证会红**：新写 / 改写的守卫要用 `scripts/dev/verify_e2e_catches_regressions.py` 证明自己能红；断言要**指向它要守的性质**，不只判退出码。
6. **样式层收拢**：新增样式进 `styles/`；一期不碰存量内联样式（避免一期爆炸），二期按视图逐个收拢。
7. **文档同步**：代码与 `AGENTS.md` / `specs/` 必须同批更新，否则下一个 agent 会按旧文档改错。

---

## 八、守卫清单

### 8.1 需改写

| 守卫 | 改写要点 |
|---|---|
| `tests/viewsRegistry.test.ts` | **整份重写**：断言 14 个 id 一个不少；每 view 有 `module` 与合法槽位；左栏分组表与 `VIEWS` 一致；`SIDER_WIDTH` 单一真相源。原文硬编码了 `PRIMARY_NAV` 六大页 / 四槽位 / `station=['chief']` / `programmatic` 五视图（`viewsRegistry.test.ts:47-99`） |
| `tests/shellClassGuard.test.ts` | 沉浸态选择器须命中 `.module-rail` 与 `.topnav-shell`；不许残留已删组件类名；每个被提及类名必须真被组件用上（原文 `:99-131` 依赖 `.station-rail`） |
| `tests/stationRail.test.tsx` | 改名 `moduleRail.test.tsx`：模块切换器切换后左栏分组整体替换；分组项与预期一致；折叠态只出图标 |
| `tests/messageDock.test.tsx` | 断言点击通知项**不改变当前 view**（钉住「纯通知」语义） |
| `tests/sidebarConversations.test.tsx` | 侧栏改为左栏分组后的挂载点，断言相应调整 |
| `tests/chiefPresence.test.tsx`、`chiefHome.test.tsx` | 主管位从工位栏迁到左栏「工位」组，入口路径变了 |
| `tests/virtualOffice.test.tsx`、`officeScene.test.tsx` | 办公室成为虚拟员工模块默认画布，入口路径变了；四态契约断言不变 |
| `tests/themeTokens.test.ts`、`tokenContrast.test.ts`、`tokensGenSync.test.ts`、`themeToggle.test.tsx` | 二期：单档断言 + 断言**不存在**主题切换钮 |

### 8.2 需新建

- `tests/moduleRail.test.tsx`（新，见 8.1）
- `tests/documentDrawer.test.tsx`（新）：文档项点击开抽屉而非换画布；权限 / 删除动作仍可达
- `tests/moduleDeepLink.test.ts`（新）：14 个 view id 的 `jumpToView` 可达性 + `docs`/`graph` 走抽屉而非换画布

### 8.3 浏览器级回归（`frontend/e2e/`）

- `shell.spec.ts` 改写：① 两模块切换器可达；② 每个模块的每条左栏入口都到达对应画布（断言**目标视图的标志性元素**出现，不写死业务文案）；③ **页头标题条不存在**（断言「看不见」而非「不存在」）；④ 抽屉开合；⑤ 通知 FAB 不跳页。
- `office.spec.ts`：工位组「办公室场景」为虚拟员工模块默认画布；点工位开抽屉；抽屉「进入工作台」换画布。
- **纪律**（AGENTS.md §51）：不写死业务文案；断言「看不见」而非「不存在」；跨视图跳转用目标视图的标志性元素落地。

---

## 九、推翻记录（对 `specs/brand-restyle-spec.md`）

| 项 | brand-restyle-spec（2026-10-26） | 本 SPEC（2026-10-29） |
|---|---|---|
| 信息架构 | 三栏（顶栏 + 工位栏 + 主画布 + 浮动消息面板）+ 六大一级页 | **双模块左栏**（知识库 / 虚拟员工），无六大一级页，页头标题条撤除 |
| 视图槽位 | `NavSlot = primary \| secondary \| station \| programmatic` | 改写为 `canvas \| drawer \| rail \| settings` + 新增 `module` 字段 |
| 主题 | 浅 + 深双档，`buildThemeConfig(mode)` 工厂 | **单档**（仅浅色），工厂简化为恒定 `defaultAlgorithm` |
| 主色 | 深青蓝 `#163A4A` | **近黑冷灰 `#31363B`**（语义色全留） |
| 圆角 | 4 → 8px 上限 | **6 / 8 / 12 / 16px** |
| 详情呈现 | 各页内 Modal / 独立页 | **统一右抽屉**（图谱 70vw 宽抽屉） |
| MessageDock | 聚合三个**跳转入口** | **纯通知列表**（不跳页） |
| 配置型页面 | 顶栏次级▾ | **左栏底部设置区** |

**保留不推翻**：语义色唯一出处 `theme/semantic.ts`、antd Tag 禁 `var()`、X-First 白名单、演示数据必带 `DemoBadge`、`office-`/`avatar-`/`emp-` 前缀 token 锁浅色、canvas 读不到 CSS var() 的纪律、双主题五条纪律中的**机制**部分（发丝边实色 / 凹陷面更深 / 状态色按底色重算 —— 在单档下继续成立）。

---

## 十、实施顺序

### 10.1 T0 — SPEC 落盘（第一件事）

把本文件正文原样写入 **`specs/ia-restyle-spec.md`**；在 `specs/brand-restyle-spec.md` 顶部加「被 `ia-restyle-spec.md` 推翻（2026-10-29）」标注并保留原文（推翻记录本身是资产）。

### 10.2 一期：IA 骨架（布局 + 交互 + 守卫跑绿）

| # | 任务 | 文件 |
|---|---|---|
| T1 | `views.ts` 重构：新增 `export type Module = 'knowledge' \| 'workforce'`；`VIEWS` 每项加 `module` 字段；`NavSlot` 改为 `'canvas' \| 'drawer' \| 'rail' \| 'settings'`；删 `PRIMARY_NAV`/`SECONDARY_NAV`，新增按模块的左栏分组表；`SIDER_WIDTH` → 260；保留 `viewTitle`/`canSee` | `frontend/src/views.ts` |
| T2 | 新建统一左栏：模块切换器 + 按模块渲染分组 + 底部设置区 + 折叠态；**唯一名册轮询挂载点**（吸收 `StationRail.tsx:54-60` 的 30s 轮询，消除 `EmployeesRoster`/`ChiefHome`/`MessageDock` 三处重复挂载） | 新建 `frontend/src/shell/ModuleRail.tsx`、`shell/ModuleSwitch.tsx`、`shell/RailGroup.tsx` |
| T3 | `App.tsx` 重写：删 `TopBar`；引入 `module` state；按 module 渲染左栏；`Content` 分支改为画布语义；`actions` 分支迁到各画布组件内部（页头没了，按钮得自己找地方） | `frontend/src/App.tsx` |
| T4 | `TopNav` 瘦身：只留品牌位 + `UserMenu`；删 6 个一级页按钮、次级▾、主题钮 | `frontend/src/components/TopNav.tsx` |
| T5 | 删除 `TopBar.tsx`、`StationRail.tsx`；清 `shell.css` 的 `.shell-topbar-*` / `.station-*` 规则；`office.css:627` 的沉浸态隐藏规则改指新类名 | `frontend/src/components/`、`frontend/src/styles/shell.css`、`frontend/src/styles/office.css` |
| T6 | `Sidebar` 抽离出 `ChatRetrievalPage`，改为左栏「会话」组 | `frontend/src/components/Sidebar.tsx`、`components/pages/ChatRetrievalPage.tsx` |
| T7 | `ChatRetrievalPage` 重写为对话画布：只留 `ChatWindow`；底部图谱面板移除；检索配置 → 抽屉触发 | `components/pages/ChatRetrievalPage.tsx` |
| T8 | `DocumentManager` 拆两半：列表 → 左栏「文档」组（新建 `DocumentRailList`）；表格 + 权限 Modal + 预览 → 抽屉 | `components/DocumentManager.tsx`、`components/DocumentPreview.tsx`、新建 `components/DocumentDrawer.tsx` |
| T9 | `OverviewPage` 拆分：演示档控制面板 → 知识库设置区；名册卡阵 → 虚拟员工左栏「全部员工」入口 | `components/pages/OverviewPage.tsx`、`components/EmployeesRoster.tsx` |
| T10 | `MessageDock` 改纯通知列表：点击不再跳页，展开在右抽屉；保留 FAB 与待审批角标 | `components/MessageDock.tsx` |
| T11 | 办公室抽屉加「进入工作台」按钮 → 换画布到 `workspace` | `components/OfficeEmployeeDrawer.tsx` |
| T12 | 导航 store 扩展：`module` 切换动作、抽屉状态 `{open, kind, payload, width}`、按模块记住上次画布 | `frontend/src/stores/navigation.ts`（或新建 `stores/drawer.ts`） |
| T13 | 守卫改写与新建（§8.1 / §8.2） | `frontend/tests/` |
| T14 | e2e 改写（§8.3） | `frontend/e2e/` |

**一期验收**：① `npm test` 全绿；② `npm run test-browser-e2e` 全绿（假 LLM 档）；③ 两个模块的每条左栏入口都可达对应画布；④ 无页头标题条；⑤ 所有详情走抽屉；⑥ US-1 ~ US-5 验收标准全部满足。

### 10.3 二期：视觉打磨

| # | 任务 | 文件 |
|---|---|---|
| T15 | token 中性化与尺寸放宽（§4.1 全表） | `frontend/src/styles/tokens.css` |
| T16 | token 管线单档化（§4.2） | `scripts/gen-tokens.mjs`、`theme/tokens.gen.ts`、`theme/antdTheme.ts`、`main.tsx`、`stores/theme.ts`、`index.html` |
| T17 | 守卫改写（§8.1 末行） | `themeTokens.test.ts`、`tokenContrast.test.ts`、`tokensGenSync.test.ts`、`themeToggle.test.tsx` |
| T18 | 636 处内联样式按视图收进样式层（新增 `styles/views/*.css`），对齐 `shell.css` 现有模式 | `frontend/src/components/**` |
| T19 | 文档同步：`AGENTS.md`（前端样式体系小节 + 视图注册表小节 + 目录树）、`docs/interview/` | `AGENTS.md`、`docs/` |

**二期验收**：① `npm run gen:tokens` 后 `tokensGenSync` 绿；② 单档全部 token 过 AA（文字 4.5:1 / 图形 3:1）；③ 内联样式计数显著下降且每处都有归属类名；④ `npm test` + 浏览器 e2e 全绿。

---

## 十一、验证记录（实施时填写）

| 项 | 命令 / 方式 | 结果 | 日期 | 提交号 |
|---|---|---|---|---|
| 前端单测 | `cd frontend && npx vitest run` | ✅ **56 文件 / 521 passed / 0 failed** | 2026-10-29 | 工作区未提交（基线 `6379d48`） |
| 浏览器回归 | `cd frontend && npx playwright test` | ✅ **85 passed / 7 skipped / 0 failed**（假 LLM 档；含新增的「模块切换水平排布」「折叠态不溢出」两条） | 2026-10-29 | 同上 |
| 类型检查 | `cd frontend && npx tsc --noEmit` | ✅ exit=0 | 2026-10-29 | 同上 |
| token 同步 | `npm run gen:tokens` + `tokensGenSync` | ✅ `tokens=185` → `theme/tokens.gen.ts`（单表） | 2026-10-29 | 同上 |
| 守卫自证（IA 骨架） | `node scripts/dev/verify_ia_guards_catch_regressions.mjs` | ✅ **10/10 全部自证会红** | 2026-10-29 | 同上 |
| 守卫自证（样式层） | `node scripts/dev/probe_chatinput_guard_red.mjs` | ✅ **3/3 变红 + 还原后全绿** | 2026-10-29 | 同上 |
| 守卫自证（模块切换排布） | `node scripts/dev/probe_moduleswitch_layout_red.mjs` | ✅ 把 `.module-switch` 改回竖排 ⇒ **「水平排布」那条用例真的红了**（不是别的用例红）+ 还原后全绿 | 2026-10-29 | 同上 |
| 内联样式收编 | `node scripts/dev/probe_inline_style_count.mjs` | ✅ `style={{` **612 → 173（降 72%）**；`styles/views/*.css` 六份共 364 条规则 / 401 个选择器 | 2026-10-29 | 同上 |
| 迁移完成度检查 | `node scripts/dev/codemod_inline_styles.mjs` | ✅ **可转换站点 0**（静态内联已全部收进样式层；余下 299 处为**故意留下**的动态值 / antd 组件样式） | 2026-10-29 | 同上 |
| 后端回归 | `cd backend && pytest tests/` | 未跑（**预期零改动**：本轮纯前端，未触碰 `backend/`） | — | — |

> ⚠️ 「实测记录」是**某个提交态**的证据，不是「仓库当前状态」的证据。交付前要能回答：这份记录**对应哪个提交**？之后对被测文件的改动是否让它过期？
>
> ⭐ 本轮**未提交**（遵循「零 Git 状态变更」约束：只叠加在前序 114 项未提交改动之上，不建分支、不提交、不改 Git 配置）。
> ⇒ 上表「提交号」一列记的是**基线提交** `6379d48`，实际被测的是**工作区状态**。
> ⇒ 复现时必须用同一工作区状态；`git checkout 6379d48` 得到的是**旧架构**，不是本轮结果。

---

## 十二、风险与回退

| # | 风险 | 处置 |
|---|---|---|
| R1 | **单主题化推翻 `AGENTS.md`「双主题五条纪律」与 `brand-restyle-spec.md` §二/§五**，下一个 agent 按旧文档改会改错 | T19 文档同步列为**同期必做**，与 T15–T17 同批 |
| R2 | `ChatWindow` 被两个模块共用，复制会漂 | 一期用 props 化差异，**不复制**；共用同一 `chat` store |
| R3 | `viewsRegistry.test.ts` 重写后可能变成「断言新实现的镜子」 | 重写后必须用 `scripts/dev/verify_e2e_catches_regressions.py` 证明它能红 |
| R4 | 636 处内联样式全量收拢会拖垮一期 | 严格分两期：一期只加新样式层，不动存量内联；二期逐视图收拢 |
| R5 | `shellClassGuard` 依赖 `.station-rail` 类名，删组件后静默失效 | 随 T5 同批改写，并验证「沉浸态真的藏起了外壳」而非「类名写对了」 |
| R6 | 员工工作台对话会出现在知识库模块会话列表（会话无 `employee_id` 维度） | 已知既有行为，本轮不改；UI 上给员工来源会话加小标记（可选） |
| R7 | `dashboard` 当前是死分支，改造时可能丢失 | §3.6 明确保留深链，改为跳观测页并激活页签 |
| R8 | 一期改动面大（14 view + 12 视图组件 + 60 测试文件） | 一期拆成 T1–T14 顺序提交，每步跑 `npm test`；回退靠 git（用户已确认不做双壳并行） |
| R9 | **T18 搬样式会让"断言内联样式字面量"的守卫集体变红** —— 属性没变、只是换了住处，但守卫守的是"写法"不是"效果" | 不回搬样式（那等于撤销 T18）；改守卫让它**跟着属性走到新住处**（断言"这个元素的类在 CSS 里声明了什么"），并用 `scripts/dev/probe_chatinput_guard_red.mjs` 证明它还会红。实测只有 `chatInputFixed.test.ts` 命中，其余 55 个文件无感 |
| R10 | **antd v5 是 CSS-in-JS**：运行时注入的 `<style>` 排在静态样式表**之后**，同特异性时 antd 会赢 | 组件（`Card`/`Tag`/`Select`/`SemanticTag`…）上的 `style` **一律留在内联**（内联本来压过 antd，搬成 className 会翻车）；只搬 DOM 元素（`<div>`/`<span>`…）上的静态样式 |

---

## 十三、授权边界

- **纯前端**：不改 `backend/` 任何文件，不新增 / 修改任何 API 端点与契约。
- **零 Git 状态变更**：**实施阶段同样未提交、不建分支、不改 Git 配置** —— 本轮所有改动只叠加在工作区既有的 114 项未提交改动之上（当前 `git status --short` 158 行，含本轮新增的 `styles/views/`、`shell/`、`specs/ia-restyle-spec.md` 等）。
- **不做**：⌘K 全局搜索、新旧双壳并行、设计稿产出。
- **保留**：14 个 view id 全部可达；后端两套员工数据源不合并；`office-`/`avatar-`/`emp-` token 锁浅色；演示数据必带 `DemoBadge`；语义色唯一出处不变；四态视觉契约不变。
- **回退**：直接替换，靠 git 回退（不保留 feature flag）。⚠️ 注意：工作区未提交 ⇒ `git checkout` 会**连同前序 114 项改动一起回退**；要只回退本轮，需按文件挑（`git checkout -- frontend/src/styles/ frontend/src/shell/` 之类）。

---

## 十四、未决与可推翻项

以下为实施期自定项，用户可在实施时推翻（**已实施**项标注了落地形态）：

1. **名册卡阵（`EmployeesRoster`）的最终落位**（§3.3 放在左栏「全部员工」项）——与 R6 答案「组首一项办公室场景，下面主管+员工位」是细化关系，非冲突。
   ⭐ **已实施**：`employees` 独立成**画布**（`components/pages/EmployeesPage.tsx` = 名册卡阵 + 图谱背景），
   左栏「工位」组组首是「办公室场景」，其后是「主管」与员工位。
2. **中性灰主色具体值** `--brand: #31363B`（§4.1）——R5 只定了冷暖与方向，未定具体色值。
   ⭐ **已实施**：`--brand:#31363B` / hover `#3C4249` / active `#24292E` / soft `rgba(49,54,59,…)`；
   **语义色（风险四级 / Agent 紫 / 检索青）与 `chart-1` 分类色板一律不动**。
3. **圆角 / 间距的具体档位**（12/16px、32px padding 等）——R4 只定了「跟 ChatGPT」的方向。
   ⭐ **已实施**：圆角 4/6/8/8 → **6/8/12/16**；新增 `--page-padding:32px` / `--card-padding:20px`；
   **间距刻度不动**（改刻度会牵动全站几百处）。
4. **单主题下 antd 算法**：恒定 `defaultAlgorithm`，是否需微调 antd 派生色阶由实施期核对。
   ⭐ **已实施**：`buildThemeConfig()` 无参常量，恒 `defaultAlgorithm`；派生色阶未做微调。
5. **左栏分组是否需要二级折叠**——R3 明确「平铺不折叠」，若实际内容超一屏需复核。
   ⭐ **已实施**：平铺不折叠（组头 `rail-group-title-{title}` 独立 testid，折叠态由左栏自身的折叠按钮控制，不是二级折叠）。

### 14.1 实施期新发现（已处置，记录在案）

- **`dashboard:refresh` 是只进不出的死通道**：TopBar 删除后**只剩监听方、没有派发方**。
  已删除监听，并清理 `stores/navigation.ts` 里把它当反例的注释（留着会让后来人以为"刷新能从外部触发"）。
- **迁移工具自己也会骗人**：codemod 迁移完后报告「保留内联 0 处」——因为它只统计"有可转换站点"的文件，
  而迁移后没有这种文件 ⇒ 跳过计数被漏掉。**一个报数失真的检查器比没有检查器更糟**，已修（统计口径改为全量文件）。
- **回收站删除对目录无效**（本机 .NET `DeleteDirectory` 不支持）：文件级可回收、目录级不行 ⇒
  清理误建的目录树时只能"先逐个回收文件，再回收空目录"。
- ⭐⭐ **验证脚本自己也会瞎**（本轮连栽两次）：`probe_moduleswitch_layout_red.mjs` 用 playwright 的 `-g`
  去筛用例，而 **`-g` 吃的是正则不是子串** —— 守卫标题 `⭐ 模块切换是**水平**排布（...）` 里那对 `**`
  在正则里是"重复前面"（非法），子串 `水平排布` 也因为中间夹着 `**` 匹配不上
  ⇒ 结果是**一条用例都没跑**，探针却报"守卫没有红"（实际是"根本没跑"）。
  ⇒ 教训与已有的「子进程输出解析」条同源：**"没红"与"没跑"必须能区分**
  —— 探针现在会在「一条用例都没匹配到」时打印**原始输出尾部**并单独判失败。
