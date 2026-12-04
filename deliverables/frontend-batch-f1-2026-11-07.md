# 批次 F1：前端布局细节优化（2026-11-07）

> 三路只读侦察（全局外壳 / 六份视图样式层 / 守卫红线盘点）→ 约 20 项修复一次落地。
> 红线全守：不动 SIDER_WIDTH/模块切换排布/左栏分组/顶栏内容/ChatWindow 滚动结构/
> 办公室 DOM；不碰被 themeTokens 钉值的 token；类名与组件同批改。

## 1. 外壳节奏（Wave 1）

| # | 修复 | 位置 |
|---|---|---|
| 1 | 左列左缘锚轨归一：组标题竖线锚 x=10 悬空 → x=0 与激活项色条共线，文字 28→18px 与 item 对齐 | shell.css `.rail-group-title` |
| 2 | 死 token 清理：`--sider-width:240`（与 views.ts 260 打架）/ `--sider-collapsed` / `--topbar-height:52`（指向已删 TopBar）全删，gen:tokens 重跑 | tokens.css + tokens.gen.ts |
| 3 | FAB 半隐藏态：退场条件「通知抽屉」→「**任一抽屉**」——文档/图谱/员工/检索配置抽屉(z 1000)此前把 FAB(z 900) 盖住、关闭又弹回 | MessageDock.tsx |
| 4 | admin 画布底色 `bg-canvas`(白) → `bg-app`，层级回归描边+投影 | App.tsx |
| 5 | GraphView 图例 z-index 1000（与 antd Drawer 同值靠 DOM 顺序裁决）→ 20 | GraphView.tsx |

## 2. 页面容器 / 页签条 / 空态 / 网格（Wave 2）

- **页面容器统一 32px**（落地 tokens.css 注释里「页面 24→32」的既有决策）：chief / office / roster / workforce / obs / orch / admin / ExtensionManager 全部 `padding: var(--page-padding)` + `max-width: var(--content-max-width)`；语义类替代 codemod 快照名（chief-block / roster-box-p / obs-block / orch-block / wf-block-p / ext-block）。
- **名册双层留白 bug**：EmployeesPage 外层 20px + roster 内层 24px = 44px → 拆一层，32px 单层。
- **页签条归一**：admin Tabs 根 padding 32 + 居中限宽 1600（此前 `'0 24px'` 贴顶且双层）、子页只补垂直间距（role/usrm/team 三页三种写法收敛，TeamManager 的类此前**无 CSS 规则**）、workspace 页签水平 24→32。
- **空态归一**：新建 `PageEmpty`（page=48px 上下/默认图、panel=32px 上下/SIMPLE 图；**只给上下留白，水平归宿主容器**——宿主几乎都自带水平 padding，再嵌一层就是 56-64px 双层；唯一裸宿主名册空态由调用方包进 `.roster-box-p`，空态与填充态同一条左缘轴），替换 **12 处** 5 种写法（roster/office×2/workspace×3/员工抽屉/obs/orch/sidebar×3）；fetchState 豁免表登记（渲染出口非断言点）。
- **卡阵网格两档**：内容卡 240px（chief 的 200/220/280 三种合一）、指标卡 180px（trace 170 / golden 180 / **AutonomyPanel 130px——该类没有 CSS 规则，codemod 丢失导致漏斗一直退化成堆叠块，顺带修掉**）。
- **快捷入口卡**：说明文字独占一行（此前 margin-left 拼在标题后，窄卡挤在一行）。

## 3. 各视图刺眼修复（Wave 3）

- chat：空态欢迎语限宽 1080 且左对齐——欢迎语/推荐词/输入区共用一条左缘轴（此前整幅居中，超宽屏上文字左缘错位）；`.sources-panel` 从 tokens.css 迁回 chat.css（样式层归位）。
- workspace：h1 nowrap → ellipsis + 头部允许 wrap（长名字+能力 Tag 窄窗必溢出被裁切）；任务 tab 双列 grid 补 `@media (max-width:720px)` 单列退化。
- workforce：审批表 `size="middle"` → `"small"`（兑现同文件「全站统一 small」注释）+ 任务标题列补 `ellipsis: true`。
- employees.css：5 处 `-webkit--user-select` 死属性（codemod 双横线错转）全删；5 个 panel-hover 变体合并——公共卡面提 `.panel-hover` 底座，名册卡/主管卡（只差 brand-text 描边）并入选择器列表。
- LoginPage：380px 固定宽卡补 `max-width: calc(100vw - var(--space-8))`。

## 3.5 审查修正（code-review 双轴发现，2026-11-07）

| # | 发现 | 处置 |
|---|---|---|
| 1 | PageEmpty panel 档宣称 32px 实际 `--space-6`=24px（注释/计划/实现三者不一致） | 改 `--space-8`(32px)；注释同步 |
| 2 | PageEmpty 内嵌水平 `--page-padding` 在 office/workspace/抽屉等自带 padding 的宿主里制造 56–64px 双层、空态与填充态左缘不同轴 | **只给上下留白**；名册空态（唯一裸宿主）包进 `.roster-box-p` |
| 3 | admin Tabs 与 ext-block 漏了 max-width（计划条目 6 要求、报告声称了） | 两处补 `max-width: var(--content-max-width)` + 居中 |
| 4 | `.chief-row--…240` 与 `.chief-row-gtc--…240` 统一后规则体逐字相同（漏合并的一对） | 并入选择器列表 |
| 5 | LoginPage 的 `32px` 字面量违反 views css「间距一律 var(--token)」 | 改 `var(--space-8)` |
| 6 | 「跨视图原语住 tokens.css」的判据只在组件头注释里，AGENTS.md 没有记录 | AGENTS.md 样式层段补一行判据 |

Standards 轴另有两个判断题记录在案（ChatWindow 新类名是快照名加长而非语义名——沿用该元素既有命名法、改语义名要连守卫动类名，保持现状；DashboardView styles.page 删 padding 实为计划条目 6「双层去一层」的组成部分，非 scope creep）。Spec 轴核对：条目 1-5/7-8/10-15 全部按计划落地，红线全守。

## 4. 验证

- `npx tsc --noEmit` rc=0；vitest 全量 **853 测试**（1 处红为 fetchState 空态登记守卫——PageEmpty 按规则登记豁免后全绿）
- 浏览器级 e2e（shell.spec 几何断言：模块切换水平排布/折叠态不出界/FAB 退场/通知抽屉视口内/抽屉非模态/图谱 70vw）
- 中途体检三轮：deadCss/shellClass/themeTokens/tokensGenSync 全绿

## 5. 明确不做（边界）

内联样式二批收编（DashboardView styles 对象 / FetchNotice / ThinkingProcess / ChatWindow LAYOUT 常量）留给 F2；`--space-*` 刻度不动（SPEC §14.3）；Segmented vs Tabs 两种控件不强改；z-index 不建整套 token 体系。
