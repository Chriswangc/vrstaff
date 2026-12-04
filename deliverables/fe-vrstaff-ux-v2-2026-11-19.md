# fe-vrstaff-ux-v2 — VRstaff 前端 UX v2 批次（F-1~F-4 + 设计 P0 批）

> 基线：`C:\codePlace\VRstaff` @ `8cea716`（dev）· 分支 `feature/fe-ux-v2-2026-11-19`（worktree `.wtfe2`）
> 依据：`prd-vrstaff-ux-2026-11-19.md`（F-01~F-04 / F-09）、`design-vrstaff-ux-v2-2026-11-19.md`（P0-1~P0-8 / IA-1~IA-5）、
> `tech-vrstaff-optimization-2026-11-19.md` §3.1（F-1~F-4）、`review-vrstaff-v2-2026-11-19.md` §2.1（**裁定口径**）
> 本批**只动前端 + 一处后端变异锚点**；后端行为零改动。

---

## 0. 一句话

左栏从「常驻 260px + 组标题当条目名」改成「**窄屏覆盖层** + **一段式条目**」，补上知识库的常驻入口；
切画布时右抽屉自动让位；字号阶梯按部门红线收敛到 12/14/16/20/24/32；办公室零状态不再读作告警；
通知 FAB 不再压住对话发送键。

**红线守项**（全部为「改实现」，无一条靠改期望值绕过）：

| 红线 | 守法 |
|---|---|
| `views.ts` 是导航唯一真相源 | 条目文案**取** `VIEWS[v].label`（只读不写）；**新增**一个分组是 IA-4 的裁定授权项 |
| 可达性契约 = 静态项 ∪ 动态列表 ∪ 设置区 ∪ 页签 | 加了 `knowledge-home.canvas=['chat']` ⇒ `chat` 被算两次，**去重后仍恰好 14 个 view id** |
| 「抽屉 vs 画布」只有一个主人 | 关抽屉的判据是 `resolveNavigation` 的**解析结果** `r.drawer`，**没有**新增 `nav === 'drawer'` 分支 |
| token 管线 | 只改 `tokens.css` → `npm run gen:tokens` → `tokens.gen.ts` 同批提交；**手改生成物 = 0** |
| X-First / DemoBadge / 权限可见性 / 计数一致性 | 本批零触碰（`x-first.test.ts` / `demoBadgeGuard.test.tsx` / `permissionVisibility.test.tsx` / `countSemantics.test.tsx` 全绿） |
| **无新增画布页头条** | 全仓 **没有** `.canvas-head`；顶栏仍是「品牌位 + 用户菜单（+ 窄屏汉堡钮）」 |
| 单主题 / 办公室场景色板 | `--office-*` / `--avatar-*` / `--emp-*` **一个值都没动**；公告板改的是**消费它的规则**，不是色板 |
| `--space-*` 刻度 | 零改动 |

---

## 1. 改了什么（逐条 · 标明「改实现」/「改期望值」）

> **本批 0 条「改期望值」。** 唯一改到守卫断言的地方是评审 §2.1 **明确授权**的一处（IA-4），已在 §3 单列。

### 1.1 F-1 窄屏策略（<768px 左栏改覆盖层）— 改实现

| 项 | 落地 | 位置 |
|---|---|---|
| 断点判定在 **JS**（`window.innerWidth ≤ 768`） | AntD `<Sider width>` 是 **props**，读不到 CSS var（`views.ts` 顶注已写明「侧栏宽度是两处真相」）⇒ 纯 CSS 改不了「这一版要不要占常驻宽度」 | `src/hooks/useNarrowViewport.ts`（新增） |
| 覆盖层形态 | `position: fixed` ⇒ 脱离文档流 ⇒ **画布占满 100vw**，唤出时**不挤压**画布 | `styles/shell.css` `.module-rail.module-rail-overlay` |
| 顶栏汉堡入口 | 窄屏才渲染；`aria-label` 随开合切换（`打开导航菜单` / `关闭导航菜单`）+ `aria-expanded` | `src/components/TopNav.tsx` |
| 遮罩 + ESC | 点遮罩或按 ESC 收起（键盘可达，TEAM.md §3-7） | `App.tsx` / `ModuleRail.tsx` |
| ⭐ 覆盖层类名必须**两个类** | antd 用 CSS-in-JS 注入 `.ant-layout-sider { position: relative; transition: all … }`，是**运行时注入** ⇒ 同权重时它赢 ⇒ 只写 `.module-rail-overlay` 的话 `position` 会被盖回去 | `.module-rail.module-rail-overlay`（权重 0,2,0） |
| ⭐⭐ 补上被 antd 打断的 flex 链 | antd 把 children 包进 `.ant-layout-sider-children`（**不是** flex 容器）⇒ `.module-rail-body { flex: 1 }` **完全无效** ⇒ 它的自然高度（会话列表多长就有多高，实测 847px）把底部设置区顶出视口（y=944..1057，800/900/812 三个视口高度下**全部**在视口外，且被 `overflow:hidden` 裁掉 ⇒ 页面不滚动 ⇒ 滚不到）。**这一条同时是设计 P0-5 的真根因**（评审 §2.1 说「待设计侧澄清测量口径」——本批澄清了：不是视口高度问题，是 **flex 链断了**） | `.module-rail .ant-layout-sider-children { display:flex; flex-direction:column; min-height:0 }` |

**验收**：375×812 下 `.ant-layout-content` 宽 = 375px ≥ 验收线 343px（此前 115px）。

### 1.2 F-2 切画布自动收起覆盖层抽屉 — 改实现

- `App.tsx::navigate()`：拿到 `resolveNavigation` 的解析结果后，**`r.drawer === null`（这次是换画布）⇒ `closeDrawer()`**。
- ⚠️ 判据用的是**解析结果**，**不是**重新判断 `nav` 槽位 —— 后者会把「抽屉 vs 画布」变成第二个主人（`moduleDeepLink.test.ts:164-173` 守的正是这一条，本批**未新增**任何 `nav === 'drawer'` 分支）。
- 窄屏覆盖层左栏同样在换画布时收起（`navigate` 里 `setRailOpen(false)`）。
- **效果**：此前 70vw 的知识图谱抽屉开着就一直开着（实测 8 个视图的截图里它都盖着画布）⇒ 用户点左栏「像没反应」。

### 1.3 F-3 左栏去冗余（组标题 ≠ 条目名）— 改实现

| 项 | 此前 | 现在 |
|---|---|---|
| 静态条目文案 | `label={g.title}`（组标题） | `label={VIEWS[v].label}`（注册表唯一出处） |
| 静态条目图标 | **没有** | `icon={<VIEWS[v].icon />}`，图标槽统一 **16×16** |
| 单条目组 | 「编排」标题下压着一个也叫「编排」的条目 | **单条目组不渲染组标题**（带动态列表的组仍保留标题 —— 那是「分组」，不是一条入口） |
| 文字左缘 | **三条轴** 18 / 38 / 46px | **一条轴 38px**（左内边距 16→12 + 图标槽 16 + 间距 8 + 边框 2） |
| 员工头像 | 20px | **16px**（否则头像条目比图标条目多出 8px ⇒ 多一条轴） |

⚠️ **没有**用 `VIEWS[v].title`（「任务编排 · Supervisor 多智能体」在 260px 左栏里会截成「任务编排 · Sup…」），按评审 §2.1 的口径用 `label`。

### 1.4 F-4 知识库常驻静态入口「对话检索」（IA-4）— 改实现

- `RAIL_GROUPS` 新增 `{ id: 'knowledge-home', module: 'knowledge', title: '知识库', canvas: ['chat'] }`（排在会话组之前）。
- **为什么**：此前「对话检索」只能从**会话列表里的某一条**进 ⇒ 会话列表为空时，左栏里**没有任何东西**指向当前画布。
- **可达性契约不破**：`chat` 同时出现在静态项与 `LIST_VIEWS.conversations` ⇒ 去重后仍**恰好 14 个 view id**（`viewsRegistry.test.ts` 的两条可达性断言原样绿）。

### 1.5 设计 P0-6/7/8：字号阶梯按 TEAM.md §3 收敛 — 改实现

| 档 | 此前 | 现在 | 归属 |
|---|---|---|---|
| `--text-xs` | 11px | **12px** | 徽标 / 元信息 / 表格角标 |
| `--text-sm` | 12px | 12px | 左栏条目 / 次级说明 |
| `--text-base` | 13px | **14px** | 正文基线（antd `fontSize`）/ 卡片标题 |
| `--text-md` | 14px | **16px** | 小标题 / 抽屉标题 / markdown 正文 |
| `--text-lg` | 16px | **20px** | 区块标题（SectionTitle）/ 名册卡标题 |
| `--text-xl` | 20px | **24px** | 页面 h1 |
| `--text-2xl` | 24px | **32px** | 页面主标题 / 看板主指标 |
| `--text-3xl` | 32px | 32px | 预留（大屏 h1） |
| `--text-stat` | 28px | **32px** | KPI 数字（等宽 + tabular-nums） |
| `--text-table` | — | **12px（新增）** | 表格专用档（正文 +1px 后密集表格会整页变松） |

- 行高：`--leading-body` 1.55 → **1.5**、`--leading-display` 1.25 → **1.3**。
- 动效刻度：`--motion-fast` 120 → **150ms**、`--motion-base` 200ms、`--motion-slow` 320 → **250ms**；`tokens.css` 的 `300ms` 字面量 → `var(--motion-slow)`。
- ⭐ `--text-xs` 与 `--text-sm` **同为 12px 是有意的**：xs 给**有底色的徽标**，sm 给**无底面的正文**（角色不同、视觉密度不同）。
- ⭐ 样式层字面量归 token（设计 T-2 的 30 处口径）：圆角 3px→`--radius-xs`、4px/6px→`--radius-sm`、2px→`--radius-xs`；字号 11/12/13/20px→`--text-*`；时长 `.2s`/`.4s`/`300ms`→`--motion-*`。**office.css 的 `56px 56px 0 0` 是场景造型（设计 T-2 明写「不计」），保留。**
- 循环动效（骨架呼吸 / 头像脉冲 / 办公室滚动）**不动**（设计 §3.9 明写「保留，不动」）。

### 1.6 F-09 零状态不得读作告警（P0 批）— 改实现

- 办公室公告板（`.office-hud`）：底色 `--office-board-bg`(米色) + 木框 `--office-board-frame` → **中性面** `--bg-canvas` + `--border-default`（与观测页指标卡同一套语汇）。
  ⚠️ **改的是「消费规则」，不是色板**：`--office-*` 的**值一个都没动**（R-13）。
  ⚠️ **木牌质感留给真正在场景里的物件**（工位名牌 / 白板）。
- 语义色只在**有值**时挂（新增 `office-hud-item-active`）：「0 人等审批」走中性色，「3 人等审批」才带 `--warning`（F-09-b）。
- ⚠️ 类名**不含 `--`**（`office.css` 有守卫钉着「双横线类名会被 gen-tokens 解析成假 token」）。

### 1.7 P0-4 通知 FAB 避让发送键 — 改实现

- `.msgdock { bottom: var(--msgdock-bottom, var(--space-5)) }`；有底部输入框的画布（对话 / 员工工作台）由 `.content--composer` 把它抬到 **108px**（composer 88px + 20px 间距）。
- **验收**：1280×800 下 FAB 与发送按钮**重叠面积 = 0**（此前 896px² ⇒ 发送键的 87% 被压住，点不到）。

---

## 2. 怎么验证（复现命令）

```bash
# 1) 类型
cd frontend && npx tsc --noEmit                      # rc=0
cd frontend && npx tsc -p tsconfig.tests.json --noEmit # rc=0

# 2) token 同步（改了 tokens.css 必须重跑；生成物逐字节比对）
cd frontend && npm run gen:tokens
git diff --exit-code src/theme/tokens.gen.ts        # 跑完无新增差异

# 3) 单测（基线 853 → 现在 880）
cd frontend && npx vitest run                        # 93 files / 880 passed

# 4) 浏览器级（含本批新增的窄屏/抽屉让位/FAB 几何断言）
cd frontend && npx playwright test                    # 全量绿
cd frontend && npx playwright test e2e/narrowRail.spec.ts

# 5) 跨栈后端守卫（37 文件用例矩阵 + 实测背书层）
cd backend && .venv/Scripts/python.exe -m pytest \
  tests/test_frontend_case_mutation_coverage_guard.py \
  tests/test_frontend_measurement_backing_guard.py -q     # 20 passed

# 6) 变异锚点健康（改动样式层后锚点必须仍恰好命中 1 次）
cd backend && .venv/Scripts/python.exe -m scripts.dev.verify_e2e_catches_regressions --check-anchors
# ⇒ 1112 条, 锚点全部恰好命中 1 次
```

### 2.1 本批新增的守卫（4 个文件 · 27 条用例）

| 文件 | 守什么 |
|---|---|
| `frontend/tests/railDensity.test.tsx`（新增） | 条目文案取注册表 + 必带图标；单条目组不出标题；带列表的组仍出标题；知识库常驻静态入口**真的能进主画布**；窄屏覆盖层类/遮罩/忽略折叠态 |
| `frontend/tests/fontLadder.test.ts`（新增） | 阶梯 12/14/16/20/24/32 + `--text-table` + 行高 1.5/1.3 + 动效 150/200/250；**样式层不再有字号/过渡时长字面量** |
| `frontend/tests/officeHudZeroState.test.tsx`（新增） | 零值不带语义色 / 有值才带；公告板底色框色是中性面、**不含任何语义色 token** |
| `frontend/e2e/narrowRail.spec.ts`（新增） | 375px 画布 ≥ 视口宽−32px；汉堡唤出覆盖层且**不挤压**画布；点入口后覆盖层收起；窄屏可达性四路并集不减少；切画布 ⇒ 抽屉让位；1280px 下 FAB 与发送键**重叠面积 = 0** |

---

## 3. 影响面（含唯一一处「守卫断言同步」）

### 3.1 唯一一处守卫断言同步（评审 §2.1 明确授权）

`frontend/tests/viewsRegistry.test.ts:197` 的分组全等断言：

```
知识库 = 会话 + 文档          →  知识库 = 对话检索 + 会话 + 文档
```

- **授权依据**：`review-vrstaff-v2-2026-11-19.md` §2.1 末两行 ——
  「设计 IA-4 … **需同步改 `viewsRegistry.test.ts:197-205` 一处断言**；可达性契约不破（`chat` 静态项 + 动态列表各算一次，集合仍为 14）」。
- **不是「改期望值绕过失败」**：可达性两条断言（`142-146` / `148-150`）**原样未动**且全绿 —— 变的只是「分组 id 列表」这一条**事实描述**，不是性质。
- 另加一条新断言（「知识库有常驻静态入口指向主画布」）把 IA-4 本身钉住。

### 3.2 一处后端变异锚点搬家（不是后端行为改动）

`backend/scripts/dev/verify_e2e_catches_regressions.py`：
「办公室样式守卫（office.css 出现裸 hex）」的锚点由 `background: var(--office-board-bg);` 改指 `background: var(--bg-canvas);`。
**为什么必须改**：公告板改中性面后旧锚点那行**不存在**了 ⇒ 命中 0 次 ⇒ 这条变异会被**静默跳过**（不是变红）⇒「office.css 里没有裸 hex」这个性质本轮就没人验证了。
**校验**：`--check-anchors` ⇒ 1112 条锚点全部恰好命中 1 次；变异**标签未变** ⇒ 37 文件用例矩阵**零改动**（`frontend_case_coverage.json` 不需要动）。

### 3.3 前端改动清单（19 个文件 + 5 个新文件）

| 域 | 文件 |
|---|---|
| 导航/外壳 | `src/views.ts`、`src/App.tsx`、`src/shell/ModuleRail.tsx`、`src/shell/RailGroup.tsx`、`src/shell/StationRailGroup.tsx`、`src/components/TopNav.tsx`、`src/hooks/useNarrowViewport.ts`（新） |
| 样式/token | `src/styles/tokens.css`、`src/styles/shell.css`、`src/styles/office.css`、`src/styles/views/{chat,knowledge,workforce,employees,admin,app}.css`、`src/theme/antdTheme.ts`、`src/theme/tokens.gen.ts`（生成物） |
| 组件 | `src/components/VirtualOffice.tsx` |
| 测试 | `frontend/tests/viewsRegistry.test.ts`（同步断言）、`frontend/tests/{railDensity,fontLadder,officeHudZeroState}`（新）、`frontend/e2e/narrowRail.spec.ts`（新） |

**没有触碰**：`backend/app/**`（零）、`views.ts` 的 `VIEWS` 表结构（只**读**）、`SIDER_WIDTH`/`SIDER_COLLAPSED`（260/64 不变）、`theme/semantic.ts`、`--space-*` 刻度、`--office-*` 色板值、`.canvas-head`（全仓不存在）。

### 3.4 对用户可见的变化（可能需要产品知情）

1. **全站字号 +1~2px**（正文 13→14、区块标题 16→20、markdown 正文 14→16、KPI 28→32）—— 部门红线要求，但**密集表格页会略松**（用 `--text-table: 12px` 兜住）。
2. **左栏少了三个组标题**（编排 / 审批 / 观测），条目改为「编排 / 审批 / 观测」+ 16px 图标。
3. **知识库左栏顶部多一条「对话检索」**。
4. **窄屏左栏默认收起**，由顶栏汉堡唤出。
5. **办公室公告板从米色木牌变中性白条**；零计数不再发琥珀色。

---

## 4. 出问题怎么回滚

本批拆成 **3 个 commit**，按「先 token/样式、后左栏/外壳、最后报告」分层：

| commit | 内容 | 回滚代价 |
|---|---|---|
| **A** `feat(frontend): P0 字号阶梯收敛 + 字面量归 token + F-09 零状态中性色` | tokens.css / tokens.gen.ts / 各视图 css / antdTheme / office.css / VirtualOffice.tsx / 后端变异锚点 / 两个新守卫 | 纯 revert。⚠️ `tokens.css` 与 `tokens.gen.ts` **必须同批回滚**（否则 `tokensGenSync.test.ts` 红） |
| **B** `feat(frontend): F-1/F-2/F-3/F-4 左栏重做 + P0-4 FAB 避让` | views.ts / shell/* / TopNav / useNarrowViewport / App.tsx / shell.css / viewsRegistry.test.ts / railDensity.test.tsx / narrowRail.spec.ts | 纯 revert。⚠️ `views.ts` + `tests/viewsRegistry.test.ts` **必须同批回滚**（IA-4 的断言同步，评审 §2.2 明确要求） |
| **C** `docs(frontend): fe-vrstaff-ux-v2-2026-11-19 交付报告` | 本文件 + 证据截图 | 纯 revert |

**单条回滚指引**（某一条出问题、不想整批退）：

| 只回滚 | 怎么退 |
|---|---|
| F-1（窄屏覆盖层） | `App.tsx` 的 `narrow`/`railOpen` 三处 + `ModuleRail` 的 `overlay*` 三个 prop + `TopNav` 的 `narrow` + `shell.css` 的 `.module-rail*.module-rail-overlay*` 块 + `useNarrowViewport.ts` 整体 + `narrowRail.spec.ts` 的第一组用例 |
| F-2（抽屉让位） | `App.tsx::navigate` 里的 `closeDrawer()` 一行（**注意**：删掉它会让 `moduleDeepLink` 的「单一主人」仍然绿，但抽屉会一直盖着画布） |
| F-3（左栏去冗余） | `ModuleRail` 的 `label/icon` 与 `RailGroup` 的 `hideTitle` 两处（不动 `views.ts` ⇒ 无需回滚测试） |
| F-4 / IA-4 | **`views.ts` + `tests/viewsRegistry.test.ts` 一起退**（否则可达性断言红） |
| 字号阶梯 | `git revert A`（含生成物）；只想保留 13px 正文的话改回 `--text-base` 一个值即可，其余不动（设计 §3.1 的降级开关） |
| F-09 零状态 | `office.css` 的 `.office-hud` 三行 + `VirtualOffice.tsx` 的两个 `office-hud-item-active` 条件 + **后端变异锚点一起退**（否则 `--check-anchors` 红） |

**兜底**：合入前用 `npx playwright test e2e/narrowRail.spec.ts` 出一轮几何断言；回滚后用同一条命令重跑比对。

---

## 5. 明确不做（本批边界）

- **不新增画布页头条**（`.canvas-head`）—— 评审 §2.2 打回设计 P0-12，维持「无页头」。
- **不动 `views.ts` 的 `VIEWS` 表结构与 `SIDER_WIDTH`/`SIDER_COLLAPSED`**（红线）。
- **不合并「编排/审批/观测」为一组**（IA-3，评审 §5 推迟到 P2 —— 会破分组全等断言且与 token 改动混批会放大回归面）。
- **不改后端任何行为**（本批只有一处变异**锚点**搬家，不是后端逻辑）。
- **不动 19 条 codemod 快照类名**（设计 §5 P2-1：改名要类名与组件同批改，本批只改**声明值**）。
- **不改 `--space-*` 刻度 / 圆角档位 / 语义色 / 办公室场景色板**。
- **不新增 antd 依赖**（TEAM.md）。
