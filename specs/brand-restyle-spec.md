# VRstaff 品牌重塑 · 浅/深双主题 + 三栏新架构 SPEC

> ⚠️⚠️ **本 SPEC 已被部分推翻（2026-10-29）—— 详见 `specs/ia-restyle-spec.md`**
>
> 用户判定本 SPEC 的「三栏新架构 + 六大页面」布局**仍然杂乱**，要求按 ChatGPT 桌面端
> 设计哲学重排为**知识库 / 虚拟员工**双模块。推翻范围：
>
> | 项 | 本 SPEC（2026-10-26） | 现行（`ia-restyle-spec.md`，2026-10-29） |
> |---|---|---|
> | 信息架构 | 三栏 + 六大一级页 | **双模块左栏**（知识库 / 虚拟员工），无六大一级页 |
> | 视图槽位 | `primary \| secondary \| station \| programmatic` | `canvas \| drawer \| rail \| settings` + `module` 字段 |
> | 主题 | 浅 + 深双档 | **单档**（仅浅色） |
> | 主色 | 深青蓝 `#163A4A` | **近黑冷灰 `#31363B`**（语义色全留） |
> | 详情呈现 | 各页内 Modal / 独立页 | **统一右抽屉** |
> | 配置型页面 | 顶栏次级▾ | **左栏底部设置区** |
>
> **仍然有效、继续继承**：语义色唯一出处 `theme/semantic.ts`、antd Tag 禁 `var()`、
> X-First 白名单、演示数据必带 `DemoBadge`、`office-`/`avatar-`/`emp-` 前缀 token 锁浅色、
> canvas 读不到 CSS var() 的纪律、双主题五条纪律中的**机制**部分（发丝边实色 / 凹陷面更深 /
> 状态色按底色重算 —— 在单档下继续成立）。
>
> ⬇️ 以下为原文，**保留不动**（推翻记录本身是资产）。

---

> **为什么需要这份 SPEC？**
>
> 2026-10-21 那轮把前端迁到「浅色单主题」（`antd-x-restyle-spec.md` v2.0）。
> 2026-10-26 用户提交完整的**品牌 UI 设计 brief**：高级克制、科技商务的品牌基调
> （深青蓝主色 `#163A4A`），要求**浅/深双模式**、**三栏新架构**（顶部全局导航 +
> 左侧数字员工工位栏 + 主画布 + 右下浮动消息面板）与**六大页面**重组。
> 本轮按该 brief 全量落地，并**正式推翻 v2.0 的「浅色单主题、无主题切换」决策**
> （推翻记录见 §三；v2.0 的浅色三条迁移纪律中仍然成立的部分被继承，见 §五）。

---

## 一、需求原文与用户确认决策

### 1.1 品牌基调（brief 摘录）

- 高级克制、科技商务；**拒绝**赛博朋克/霓虹/荧光/粒子/卡通Q版
- 关键词：SDD、可控 AI、可审计、Human-in-the-loop、多数字员工、知识图谱、ActionBus、审计链路
- 色彩（严格遵守）：主色深青蓝 `#163A4A`；辅助1 知识检索浅青 `#379392`；
  辅助2 Agent 淡靭紫 `#635B99`；风险四级 `#48A878|#D49048|#D1604A|#757575`；
  中性浅底 `#F7F9FA`/白卡、深色基底 `#101822`；正文 `#263238`、次要 `#62727B`、占位 `#909CA6`
- 字体：中文思源黑体、英文/代码 Inter、等宽 JetBrains Mono（Trace/审计/Shell）
- 布局：卡片圆角 8px、细描边 `#E4E9ED`、弱投影；动效慢轻克制；页面切换 300ms
- 双模式：浅色 + 深色（深色主色降明度，WCAG AA 达标）

### 1.2 用户已确认的决策（2026-10-26 两轮问答）

| 决策点 | 结论 |
|--------|------|
| 交付形态 | **直接改造真实前端**（非设计稿） |
| 信息架构 | **按 brief 三栏新架构**（顶部导航 + 工位侧栏 + 主画布 + 浮动消息面板） |
| 执行节奏 | **一次性全量到位**（不分期） |
| 深色范围 | **核心六页双主题；办公室卡通场景视图锁定浅色**（场景美术不做暗色档） |
| 接线深度 | **真实 API 优先 + 演示档兜底（`DemoBadge` 标注），不新增后端端点** |
| 旧视图 | **全保留并归位**（映射表见 §四.3） |
| 内容口径 | **真实产品数据**：7 员工 + 主管、真实意图/风险档、真实 21 节点拓扑 |
| 交互程度 | 轻交互（浅/深切换为真实功能） |

---

## 二、色彩 token 映射（brief 值 → 实现）

### 2.1 浅色档（`:root`）

| brief 值 | token | 说明 |
|---|---|---|
| `#163A4A` 主色 | `--brand` | 白底 12.1:1；实心按钮白字 ≈10:1 |
| —（派生） | `--brand-text #1C4A5E` | 品牌文字/链接档，白底 9.6:1 |
| —（派生） | `--brand-soft / --brand-hover / --brand-active / --brand-ring` | hover 向明度上方推导 |
| `#379392` 辅助1 | `--brand-secondary` | ⚠️ 白底仅 ≈3.5:1 —— **仅作图形/soft 底，禁作小字文字色**（tokenContrast 守卫钉死） |
| `#635B99` 辅助2 | `--agent-accent` | Agent/员工语义色；文字档用 `--agent-accent-text` |
| `#48A878` | `--risk-safe`（READ 图形档） | 文字档 `--risk-safe-text #2E7D57` |
| `#D49048` | `--risk-review`（EXTERNAL 图形档） | 文字档 `--risk-review-text #8F5A17` |
| `#D1604A` | `--risk-warn`（DESTRUCTIVE 图形档） | 文字档 `--risk-warn-text #B03A26` |
| `#757575` | `--risk-off`（WRITE 走 brand-text） | 四档与 ActionBus `risk.py` 的 READ/WRITE/EXTERNAL/DESTRUCTIVE 对齐 |
| `#F7F9FA` | `--bg-app` | 画布 |
| `#101822` | `--code-bg` | **代码块双模式恒暗**（brief：深色代码块） |
| `#E4E9ED` | `--border-default` | 细描边三档 `#EDEFF3/#E2E6EC/#CDD3DD` → 对齐为 brand 系冷灰 |
| `#263238` | `--text-primary` | 正文 |
| `#62727B` | brief 原值仅 4.39:1（hover 面上）→ `--text-secondary` 落 `#56636D`、`--text-secondary-hover` 落 `#5F6C77` | ⚠️ **brief 值直接用会破 AA**，加深一档（守卫记录原因） |
| `#909CA6` | `--text-tertiary` | 仅 disabled/占位，不作正文 |

### 2.2 深色档（`[data-theme="dark"]`，84 覆盖项）

- 基底：`--bg-app #0B131C` / `--bg-subtle #101822`（brief 深色基底）/ 卡面 `#16202C` / hover `#1B2836`
- 主色降明度提亮：`--brand #2E5E78`（深底白字 7.0:1）、`--brand-text #7FB3C9`（深底 7.8:1）
- **office-/avatar-/emp- 前缀 token 不覆盖**（场景/手绘头像锁浅色，见 §五.4）
- 字面量颜色 token 深色全覆盖由 `themeTokens.test.ts` 结构性断言（豁免：var() 派生 + 三前缀）

### 2.3 圆角与字体

- 圆角预算 4px → **8px**（`--radius-lg/--radius-xl: 8px`、md 6、sm 4）—— 推翻 v2.0「上限 4px」
- 字体栈：`Inter Variable` + `Noto Sans SC Variable`（@fontsource-variable，unicode-range 子集按需加载，
  解决此前「思源黑体 5-8MB 全量」顾虑）+ `JetBrains Mono`（Trace/审计/Shell/代码块）

---

## 三、推翻 v2.0「浅色单主题」决策的记录

| 项 | v2.0（2026-10-21） | 本 SPEC（2026-10-26） |
|---|---|---|
| 主题 | 浅色单主题，无切换 | 浅/深双主题，TopNav 切换钮 |
| 持久化 | 主动清除 `vrstaff_theme` | `vrstaff_theme` localStorage 持久化 + index.html 首帧防闪烁内联脚本 |
| antd | 恒 `defaultAlgorithm` | `buildThemeConfig(mode)` 工厂按 mode 切 `defaultAlgorithm/darkAlgorithm` |
| tokens 生成 | 单表 | 双表（`tokens` / `darkTokens` / `themeTokenMaps`） |
| gen-tokens.mjs | 块内平铺解析 | `(:root|\[data-theme="dark"\])` 块级双解析 + 深色孤儿键校验 |

**继承不变**：v2.0 浅色迁移三纪律中「发丝边实色」「凹陷面更深」「状态色重算」的**机制**
（浅色下对比度必须重算，不能照抄暗色值）继续有效；`semantic.ts` 唯一语义色出处、
antd Tag 禁 var()、X-First 白名单等全部原样保留。

---

## 四、信息架构（三栏 + 六页）

### 4.1 壳层

- **TopNav**（顶部全局导航）：品牌位 + 六页主导航（`topnav-<view>`）+ 次级下拉（拓展/管理，
  `topnav-secondary`）+ 主题切换钮（`theme-toggle`）+ 用户菜单
- **StationRail**（左侧工位栏）：主管位（`station-chief`）+ 7 员工工位（`station-employee-<id>`），
  EmployeeAvatar + StatusDot；**复用** office store 10s 轮询与名册 30s 轮询，不新增重复请求
- **MessageDock**（右下浮动消息面板，`message-dock`）：聚合流式状态/待审批数/忙碌员工，
  收起为胶囊 FAB
- 旧 LeftNav 删除；TopBar 演化为页面层标题条

### 4.2 六大页面（`components/pages/`）

| brief 页 | 实现 | 要点 |
|---|---|---|
| ① 总览 | `OverviewPage` | 全局控制面板（模型/检索策略 = 演示档 `DemoBadge`；角色 = 真实）+ 名册卡阵 + 图谱暗纹 + 场景入口 |
| ② 对话检索 | `ChatRetrievalPage` | Sidebar + ChatWindow + 右侧检索配置面板（五路权重 = 演示档）+ 底部检索结果/知识图谱双页签 |
| ③ 任务编排 | `OrchestrationPage` | **DAG 画布**（`dagTopology.ts` 真实 21 节点/49 边 + `DagCanvas` 内联 SVG，七类着色）+ ActionBus 审计流水（真实 task_actions）+ 任务台 |
| ④ 知识库 | `KnowledgeBasePage` | 摘要条（权限分组/版本/Milvus 索引 = 演示档）+ DocumentManager |
| ⑤ 观测验收 | `ObservabilityPage` | 五页签：Trace 链路（真实）/ 运行大盘（lazy DashboardView）/ FinOps（真实）/ 黄金评测集（演示档快照）/ 守卫报表（演示档快照） |
| ⑥ 审批中心 | `WorkforceView(initialTab='approvals')` | 既有实现独立成页 |

### 4.3 旧视图归位（全保留）

`office`（总览页场景入口）/ `tasks`（编排页第三页签）/ `dashboard`（观测页页签）/
`graph`（对话页底部页签）/ `workspace` + `chief`（工位栏）/ `extensions` + `admin`（次级下拉）
—— `views.ts` 的 `NavSlot = primary | secondary | station | programmatic` 四槽位模型。

---

## 五、双主题五条纪律（改样式前先读）

1. **canvas 读不到 CSS var()**：G6/G2 色板必须经 `useChartTheme()` / getter 订阅 theme store
   （模块级一次 `getComputedStyle` 读取 = 切主题不跟随且**不报错**）。会被 canvas 消费的
   token 保持字面量（v2.0 原纪律，继续有效）。
2. **字面量颜色 token 必须有深色档**：`[data-theme="dark"]` 块对浅色块结构性全覆盖
   （豁免：var() 派生、office-/avatar-/emp- 前缀）。守卫：`themeTokens.test.ts`。
3. **代码/审计/Shell 块恒暗**：`--code-bg` 双模式都是深底浅字，**不随主题反转**
   （brief 明确；也是「审计内容」的视觉恒定锚点）。`CodePane` 是唯一封装。
4. **办公室场景锁浅色**：`--office-*` 30+ token 无深色档是有意为之；深色模式下进入场景
   呈现为「深色外壳 + 浅色画框」，不是缺陷（截图核验通过）。改场景色 = 改浅色档即可。
5. **演示数据必须带角标**：`DemoBadge`（`data-testid="demo-badge"`）。真实 API 与演示档
   在 UI 上必须可区分 —— 把演示数据当真实数据展示比不展示更糟。守卫：
   `demoBadgeGuard.test.tsx`（四个含演示档的页面源扫描必含 DemoBadge）。

另：brief 次要文字 `#62727B` 在浅色 hover 面上只有 4.39:1，落 token 时加深为 `#56636D`
（正文档）——**brief 值与 AA 冲突时 AA 赢**，守卫 `tokenContrast.test.ts` 记录原因。

---

## 六、守卫清单

| 守卫 | 守什么 |
|---|---|
| `tests/themeTokens.test.ts` | 双主题形态（唯一 dark 块、双 color-scheme）、深色全覆盖、`--brand:#163A4A`、brand-secondary ≠ accent-cyan、持久化 key 存在、v2.0 纪律继承项 |
| `tests/tokenContrast.test.ts` | 浅/深两档全 token WCAG AA（文字 4.5:1 / 图形 3:1）；`#379392` 钉死图形档专用；深档画布冷区饱和度 ≤0.55；代码块恒暗可读 |
| `tests/tokensGenSync.test.ts` | tokens.gen.ts 双表与 tokens.css 逐字节同步 |
| `tests/themeToggle.test.tsx` | toggle 翻转 dataset.theme + localStorage + antd algorithm 恒等；TopNav 六页导航 + 切换钮行为 |
| `tests/viewsRegistry.test.ts` | NavSlot 四槽位模型、六页顺序、chief 唯一 station、程序化五视图、旧 12 视图全保留 |
| `tests/dagCanvas.test.tsx` | 21 节点、六员工节点、无悬空边、主链路、图例七类、七类着色互异 |
| `tests/messageDock.test.tsx` / `stationRail.test.tsx` | 浮动面板聚合逻辑 / 工位栏主管位 + 员工列表 |
| `tests/demoBadgeGuard.test.tsx` | 四个含演示档的页面必含 DemoBadge |

---

## 七、验证记录（2026-10-26）

- `npm test` **480/480** 通过；`tsc --noEmit` 干净；`npm run build` 成功
- 截图核验 `scripts/shoot-views.mjs`：14 视图 × 浅/深 + office 抽屉，console error 全程 0；
  逐张目检关键页（总览/编排 DAG/对话/大盘/观测/任务台/办公室 双档）全部通过
- ⚠️ 截图工具坑（已修）：`/api/dashboard/stats` 聚合接口实测 ≈4.4s，固定 2600ms 等待
  拍到的全是骨架屏 —— 现在**等 `.ant-skeleton` 消失才截图**（15s 超时照拍留证据），
  并支持 `SHOT_ONLY=<view>` 只重拍目标视图
