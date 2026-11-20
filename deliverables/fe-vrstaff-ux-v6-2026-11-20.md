# VRstaff 前端 UX-v6 · 阶段二交付报告（C 组 / A 组 / B 组 / D 组）

> 交付人：前端工程师　派单：技术总监　日期：2026-11-20
> 分支 **`feature/fe-ux-v6-2026-11-20`**（工作树 `C:\codePlace\VRstaff\.wtfe8`）
> 基线 `release/vrstaff-v2-2026-11-19` @ **`999709f`**　**未合并任何分支**

---

## 0. 结论先行

四组全部落地，每组一个提交：

| 组 | 提交 | 一句话 |
|---|---|---|
| **C 组** | `4851406` | 行高 21 处 + 动效时长 20 处字面量 → token，样式层字面量归零 |
| **P2 先行件** | `b81052b` → `e374d2b` | 36 条 token 映射表（**后修正为 59 条**，见 §6-1） |
| **A 组** | `917a50c` | 114 处模块级样式对象 → 样式层，模块级引用归零 |
| **B 组** | `31fa8bb` | 64 条语义类名改名 + 61 处孤儿基础类摘除 |
| **D 组** | `6148e6f` | UX-v4/UX-v5 逐屏截图 16 张 |

**三处需要你裁定**（我已按"不改行为"取默认值，见 §7）：C 组的两套时长刻度、C 组逼出来的 2 条额外改名、映射表里 3 处有视觉差的取舍。

**一条口径更正**：阶段一交的映射表写"36 条"，**少算了 23 条** —— 清单脚本在 flat 形态分支把 `needsToken()` 的"属性名"参数误传成了"值"，导致 `ThinkingProcess.tsx` 的 17 个 flat 对象里的字面量从未被数进去。已在编码时发现并修正（§6-1）。

---

## 1. 提交清单

```
6148e6f  feat(frontend): 批次 UX-v6 P4 (D 组) —— UX-v4/UX-v5 逐屏截图证据 (16 张)
31fa8bb  feat(frontend): 批次 UX-v6 P3 (B 组) —— 64 条语义类名改名 + 孤儿基础类摘除
917a50c  feat(frontend): 批次 UX-v6 P2 (A 组) —— 114 处模块级样式对象收编进样式层
e374d2b  fix(docs): P2 映射表修正 —— 清单脚本漏数 flat 形态 23 条 (36 → 59)
b81052b  docs(frontend): UX-v6 P2 token 映射表 —— 36 条含字面量声明的去向 (先行件)
4851406  feat(frontend): 批次 UX-v6 C 组 - 行高/动效时长全部走 token (41 处字面量清零)
```

**基线 `999709f` → `6148e6f`，6 个提交，backend/ 只改了 1 个文件（变异锚点跟迁，见 §3.3）。**

---

## 2. 每组改了什么

### 2.1 C 组（`4851406`）：行高 + 动效时长全部走 token

| 项 | 前 | 后 |
|---|---|---|
| 样式层**行高**字面量 | 21 处 | **0** |
| 样式层**时长**字面量 | 20 处 | **0** |

- 21 = 派单点的 17 处（1.6×5 / 1.4×3 / 1×3 / 1.65 / 1.7 / 1.9 / 16px / 14px / 20px）+ 3 处"值合规（1.5）但仍写字面量"+ 1 处 `line-height: normal`。
- 20 = tokens.css 18 + shell.css 2。
- 新增 token：`--loop-caret/march/shimmer/flow/scroll/pulse/breathe/steam`（1.1s~2.6s）、`--stagger-step`(40ms)、`--flow-step`(140ms)、`--motion-instant`(0s)。**同批 `npm run gen:tokens` 生成 `tokens.gen.ts`，手改生成物 = 0。**
- 新增守卫 `tests/uxv6StyleLiteralGuard.test.ts`（6 条）+ 变异探针 `scripts/dev/fe-ux-v6-probe-style-literals.mjs`（6 个变异全打红）。

### 2.2 A 组（`917a50c`）：114 处模块级样式对象收编进样式层

- **map 形态**（6 个对象 / 46 个语义键 / 202 条声明）：每个语义键 ⇒ 一条类名，规则体写死。
- **flat 形态**（17 个对象 / 76 条声明，全在 `ThinkingProcess.tsx`）：一个对象一条类名。阶段一判为"运行时"的 3 条叶子实测是**模块常量**（`COLORS.primary='var(--brand)'` / `subtle='var(--bg-hover)'` / `border='var(--border-default)'`）⇒ **静态**，直接落进 CSS，**不新增 cssVars 站点**。
- 死对象 `probLabelStyle` / `probFillStyle` ⇒ **直接删**。
- 新增类名 63 条，归位到**按视图**的样式层（`cssFileSemantics` 的"一个类名只住在一个视图文件"仍成立）：`workforce.css`（dash-*/cost-*/cqp-*）、`knowledge.css`（doc-page*/doc-drop*/doc-preview-*/graph-*）、`chat.css`（tp-*）。
- 新增守卫 `tests/uxv6StyleObjectGuard.test.ts`（5 条）+ 变异探针 `scripts/dev/fe-ux-v6-probe-style-objects.mjs`（4 个变异全打红）。
- **豁免 1 处**（登记在 `inlineStyleBudget.test.ts` 的 EXCEPTIONS）：`DocumentManager` 的 antd `<Dragger>` style prop —— antd 的 CSS-in-JS 给 `.ant-upload-wrapper .ant-upload-drag` 写了 background/border/border-radius，悬停态还有更高特异性的描边色（0,4,0）；**内联压得住它，单类名压不住** ⇒ 搬进类名等于把 antd 的默认灰实线描边放回来 ⇒ 保留内联并写清理由。

### 2.3 B 组（`31fa8bb`）：64 条语义类名改名 + 孤儿基础类摘除

- 范围（机器判定，`scripts/dev/fe-ux-v6-inventory-css.mjs` 复用 codemod 的 slug 规则）：**a) 机器快照名 32 + b) 名实不符 32 = 64**（派单写 62，多出的 2 条是 C 组带出来的，见 §7-2）。
- **孤儿基础类摘除 61 处**（55 个基础类 = 51 个来自本批改名 + 派单点名的 `app-block`/`app-text`/`app-box`/`app-block-ai`）—— 它们在样式层**没有规则**，留着就是"有类名无规则"。
- **前缀口径真的咬到了东西**：`e2e/uxv4Layout.spec.ts` 写的是 `.chief-row-gtc` / `.chief-row-item` —— 那是旧名的**前半截** ⇒ 完整旧名查不到它，浏览器级用例会一直红。已同步改成 `.employees-chief-grid-row` / `.employees-card-cell`。
- 守卫 `tests/snapshotClassRename.test.ts` 同步加强（对照表 19→83、存量预算 383→319、"新类名有规则"改成**类名边界**判据、RENAME_RECORDS 增加改名记录文件）。

### 2.4 D 组（`6148e6f`）：逐屏截图证据 16 张

| 条目 | 屏 | 产物 |
|---|---|---|
| UX-v4 F-05-b | 对话空态三块 | `uxv4-F-05-b-chat-empty-{1440x900,375x812}.png` |
| UX-v4 F-06-a | 文档抽屉表头 | `uxv4-F-06-a-docs-drawer-{1440x900,375x812}.png` |
| UX-v4 F-10-a | 主管页团队网格 | `uxv4-F-10-a-chief-team-grid-{1440x900,375x812}.png` |
| UX-v4 P1-13 | 侧栏组标题同屏 | `uxv4-P1-13-rail-groups-{1440x900,375x812,1280x800}.png` |
| UX-v5 P1-2 | 办公室 9 工位一屏 | `uxv5-P1-2-office-workspace-{1440x900,375x812,1600x1000}.png` |
| UX-v5 P1-15 | 对话空态 | `uxv5-P1-15-chat-empty-{1440x900,375x812}.png` |
| UX-v5 P1-15 | 全部员工空态 | `uxv5-P1-15-employees-empty-{1440x900,375x812}.png` |

两档派单口径（1440×900 / 375×812）+ **两条条目自带的视口**（P1-13 是 1280×800，P1-2 是 1600×1000 —— 拍别的尺寸证明不了那一条）。
产物落在 `dev-team/evidence/frontend-2026-11-19/`（与 UX-v3 的 `uxv3-*` 同一套命名口径）。

---

## 3. 怎么验证（命令 + 输出）

### 3.1 类型与单测

```
> cd frontend
> npx tsc --noEmit                              → rc=0
> npx tsc -p tsconfig.tests.json --noEmit        → rc=0
> npx vitest run
    Test Files  393 passed (393)
    Tests       1037 passed (1037)
    Duration    162.83s
```
基线：113 文件 / 1026 用例 ⇒ **+1 文件 / +11 用例**（`uxv6StyleLiteralGuard` 6 条 + `uxv6StyleObjectGuard` 5 条）。

### 3.2 token 管线幂等

```
> npm run gen:tokens
  [gen-tokens] tokens=184 → src/theme/tokens.gen.ts
> git diff --exit-code src/theme/tokens.gen.ts   → 无差异（生成物已同批提交）
```

### 3.3 e2e 变异锚点（**本批打断了 4 条 ⇒ 跟迁 + 实跑**）

```
> cd backend
> python -m scripts.dev.verify_e2e_catches_regressions --check-anchors
  [check-anchors] ✅ 变异清单健康: 1127 条 · 锚点全部恰好命中 1 次     (rc=0)

> python -m scripts.dev.verify_e2e_catches_regressions --only "文档预览守卫"
  … 9 条守卫全部变红 ⇒ 子集结论
> python -m scripts.dev.verify_e2e_catches_regressions --only "凹陷面纪律守卫（文档预览"
  … 1 条守卫变红 ⇒ 子集结论
```

跟迁的 4 条：3 条 `DocumentPreview.tsx` 的 JSX 锚点（`style={styles.pre}` → `className="doc-preview-pre"` 等）+ 1 条凹陷面规则锚点（从 `DocumentPreview.tsx` 改指 `knowledge.css` 的 `.doc-preview-error`）。

### 3.4 变异探针（每条守卫都证明过能红）

```
> node scripts/dev/fe-ux-v6-probe-style-literals.mjs     → 6/6 变异全打红, 还原后全绿
> node scripts/dev/fe-ux-v6-probe-style-objects.mjs       → 4/4 变异全打红, 还原后全绿
> node scripts/dev/mutation_probe.mjs                    → 探针 19 条, 能红 19 条
```
（`mutation_probe.mjs` 本批补了 3 条 P3 专用：把旧类名放回组件 / e2e 用**前缀选择器**指向已改名的类 / 新类名在样式层没有规则。）

### 3.5 浏览器级（Playwright）

**这台的浏览器级回归有一批环境性失败**（字体文件 403 / Neo4j 没起 / 检索降级 ⇒ 一批用例超时）。只看"我这批红了 N 条"没有意义 ⇒ 做的是**基线 vs 本批**的差集。

**全量回归（两边各单独跑一次，互不并发）**：

| | 基线 `999709f` | 本批 `e36eb43` |
|---|---|---|
| 失败 | 16 | **16** |
| 通过 | 217 | **217** |
| 跳过 | 3 | 4（本批多 1 个 = 新增的 `uxv6Evidence.spec.ts` 无 `EVIDENCE_DIR` 时跳过） |
| 耗时 | 23.1m | 22.9m |

**失败清单差集**（`scripts/dev/fe-ux-v6-diff-e2e-results.mjs` 比对两次运行的 `test-results/` 失败目录）：

```
基线失败目录 16 个 · 本批失败目录 16 个
=== 本批**新增**的失败 (本批引入的回归) 0 个 ===
=== 本批**不再**失败的 (基线红、本批绿) 0 个 ===
```

⇒ **本批在浏览器级回归上零新增失败**：两边的失败**集合完全相同**，都是环境性的（字体 403 / Neo4j 未启动 / 检索降级）。

**针对性比对（改名直接相关的两个 spec）**：基线与本批各跑一次，都是 **3 failed / 4 passed**，失败的是同样 3 条：
- `uxv4Layout.spec.ts` · F-06-a 文档抽屉 (560px) 的表头不出现「单字独占一行」
- `uxv5Layout.spec.ts` · P1-2 办公室 9 个工位一屏可见（scrollHeight ≤ clientHeight）
- `uxv5Layout.spec.ts` · P1-15 两处空态形态一致

⚠️ **一次自曝**：第一次跑本批全量时，我同时在另一端口上跑了基线的定向 spec ⇒ **两个套件并发** ⇒ 本批那次出现约 100 条失败（资源争抢，不是回归）。改成**单独跑**后是 16 条，与基线逐条相同。上面的数字是单独跑的那次。

### 3.6 样式层 token 自查

```
> node scripts/dev/fe-ux-v6-verify-css-vars.mjs .
  样式层 var() 引用 1250 处, tokens.css :root 定义 184 个
  ✅ 样式层用到的 token 全部有定义 (运行时变量除外)
```
（运行时变量 = `--fe-*`（`theme/cssVars.ts` 的逐元素约定）+ 场景/布局的逐实例变量（`--office-fit-*` / `--msgdock-bottom` / `--stagger` / `--dag-fit-*`），它们由 JS/CSS 在具体元素上赋值，本来就不在 `:root`。）

### 3.7 红线自查（TEAM.md §3 前端美观）

| 项 | 状态 | 依据 |
|---|---|---|
| 375px 窄屏 | ✅ | D 组 16 张截图里 7 张是 375×812；窄屏形态由 `useNarrowViewport`（≤768px）切 |
| 截图缩到 50% 仍可读 | ⚠️ 部分 | 1440×900 缩到 720×450 后：分区结构、卡片网格、左缘对齐仍清楚；**12px 正文不可读**（缩放必然如此）—— 这是"截图 50%"这条自检的固有下限，不是本批引入的 |
| 纯键盘操作 | ✅ 未受影响 | 本批只动类名与声明搬家，不动 DOM 结构与事件；键盘相关的既有守卫（`x-first` / `iconButtonNames` / `drawerFamily` 等）全绿 |
| prefers-reduced-motion | ✅ 未动 | C 组只改**时长**不改关键帧；`tokens.css` 里既有的 `prefers-reduced-motion` 块未触碰 |
| 对比度 | ✅ 未动 | 本批不引入新色值；`--text-*` / `--bg-*` 全是既有 token |
| 间距 8pt 栅格 | ⚠️ 部分 | 见 §6-5 / §6-8：派单点名的字面量已收进刻度；样式层的间距刻度本仓**未**强制（本批不扩大范围） |
| 默认圆角/渐变/阴影换 token | ✅ | P2 搬进样式层的 63 条新规则里，圆角走 `--radius-*`、阴影走 `--shadow-*`、无渐变 |

---

## 4. 数字与口径（每处标明口径，别混用）

| 口径 | 含义 | 前 | 后 |
|---|---|---|---|
| **①** `.tsx` 真实站点的 `style={` 属性 | JSX 里 `style={…}` 出现次数（跨行算一次） | **172** | **59** ✅ ≤60 |
| ①-a | 其中 `style={cssVars(` | 运行时值通道 | 53 | **53** ✅ ≥53 |
| ①-b | 其中 `style={styles.xxx}`（map 形态模块级对象） | | 70 | **0** ✅ |
| ①-c | 其中 `style={xxxStyle}`（flat 形态模块级对象） | | 44 | **0** ✅ |
| ①-d | 其中 `style={merged}`（局部合并对象） | | 3 | 3（登记豁免） |
| ①-e | 其中 `style={{…}}`（对象字面量） | | 1 | 2（图表图形属性 + antd Dragger） |
| **②** PRD F-13-a `style={{` 对象字面量条数 | `inlineStyleBudget.test.ts` 量的那一条 | 177（基线） | **2** ✅ ≤60 |
| **③** 样式层行高 / 时长 / 字号字面量 | `src/styles/**`，tokens.css 的 `:root` token 定义除外 | 21 / 20 / 0 | **0 / 0 / 0** ✅ |
| **④** 样式层带 `--` 的快照类名存量 | `snapshotClassRename.test.ts` 的预算口径 | 402 | **319**（UX-v5 383 → 本批 319） |
| ⑤ | 模块级样式对象引用合计 | ①-b + ①-c | 114 | **0** ✅ |

**⚠️ 口径① 与口径② 是两条不同的验收线**（派单已指出）：① 是"`.tsx` 真实站点的 `style={` 全部"，② 是"对象字面量条数"。本批两条都记。

---

## 5. 影响面

| 面 | 影响 |
|---|---|
| **运行时行为** | 声明搬家，**不改行为**；唯一有意为之的视觉差是映射表里 3 处（§7-3）与 C 组把 chip 行高从 14/16/20px 归到 `--leading-body`（12px 字号下 14→18px） |
| **组件** | 7 个 TSX（CitationQualityPanel / LlmCostPanel / DashboardView / DocumentManager / DocumentPreview / GraphView / ThinkingProcess）+ 另 25 个 TSX（改类名） |
| **样式层** | 9 个 CSS（3 个视图文件新增 600 行规则 / 7 个文件改类名） |
| **token** | `tokens.css` +11 个 token；`tokens.gen.ts` 同批生成 |
| **测试** | +2 个守卫文件；1 个守卫（snapshotClassRename）扩到 83 条对照表；1 个守卫（traceDegradation）改写；3 个测试文件的断言随改名更新 |
| **e2e** | `uxv4Layout.spec.ts` 2 处选择器；新增 `uxv6Evidence.spec.ts`（无 EVIDENCE_DIR 时跳过） |
| **backend** | **只改了 1 个文件**：`backend/scripts/dev/verify_e2e_catches_regressions.py`（4 条变异锚点跟迁）。**产品代码零改动。** |
| **依赖** | 无新依赖。 |

---

## 6. 未做的条目（逐条 + 原因）

### 6-1 「36 条」这个数是**少算**的（已修正为 59 条）

- **根因**：`scripts/dev/fe-ux-v6-inventory-styles.mjs` 的 flat 分支写的是 `needsToken(e.valueText)` —— 把**值**当成了"属性名"参数 ⇒ 属性正则（fontSize/fontWeight/spacing/borderRadius/lineHeight）一条都匹配不上 ⇒ `ThinkingProcess.tsx` 的 17 个 flat 对象里的字面量**从来没被数进去**。
- **怎么发现的**：编码时 `tests/antdComponentTokens.test.ts` 的 F7-c 守卫（样式层 `border-radius` 字面量 = 0）打红 —— 正是那条被漏数的 `probTrackStyle.borderRadius: 3`。
- **处置**：脚本已修（`needsToken(e.key, e.valueText)`），映射表重新出了 59 条（`e374d2b`）。

### 6-2 走消息渲染库 `styles` prop 的 8 个模块级对象 —— **不收编**

`AI_CONTENT_STYLE` / `USER_CONTENT_STYLE` / `USER_EDITING_CONTENT_STYLE` / `BUBBLE_ROLES` / `CHAIN_CONTENT_STYLE` / `MODE_META` + 2 个死对象。理由：第三方组件的 API ⇒ 收编=把技术债搬家（派单口径）。其中 `probLabelStyle` / `probFillStyle` 是**死对象**（定义了无人引用）⇒ 本批**直接删**。

### 6-3 3 处 `merged` 局部合并对象 —— **保留，登记豁免**

CodePane / SemanticTag / StatusDot。它们的**静态那半已经在样式层**（UX-v5 收编），剩下的是"调用方透传 + 运行时值"（`--fe-max-height` / `--fe-tone` / `--fe-size`）。豁免是**具名**的：新增一处必须先进 `tests/uxv6StyleObjectGuard.test.ts` 的 `REGISTERED_LOCAL_MERGES`。

### 6-4 c 类 307 条 —— **下一批**

派单明确排除（"c 类虽是直译但名实相符，照着改不会错"）。本批**没有**碰 c 类 —— 但 C 组把其中 2 条的声明改了 ⇒ 这 2 条**名实不符**了 ⇒ 必须跟着改（§7-2）。

### 6-5 字符串形态的 px 间距（flat 对象里约 10 条）—— **原样搬进样式层**

如 `padding: '2px 0'` / `padding: '6px 8px'` / `margin: '0 0 0 4px'`。阶段一的判据只抓**数字字面量**。这些值同样**不在 4px 刻度上** ⇒ 本批**不重新栅格化**（收编是搬家，不是改版式）。登记为下一批候选。

### 6-6 容器尺寸 3 条（1100 / 360 / 120）—— **保留 px**

不是"元素之间的间距"，不参与 4px 间距刻度；仓库同类先例（`--chat-max-width` / `--content-max-width` / `--topnav-height`）都是**跨视图共用**的才进 token 表，这 3 个都是单视图单点。

### 6-7 `font-size: 0.875em`（tokens.css）—— **保留**

相对单位（em）不是刻度值；改成 px 会让它在嵌套上下文里失去"跟着上下文缩放"的语义。`fontLadder.test.ts` 的守卫也只查 px。

### 6-8 间距栅格未在样式层强制

本仓的 `--space-*` 刻度**没有**被守卫强制（样式层本来就满是 px 间距）。本批只把**派单点名的**字面量收进 token ⇒ 样式层的间距刻度仍是"未强制"状态。

### 6-9 `doc-page-inner` 的 `max-width: 1100px` 是**死约束**

文档抽屉只有 560px 宽 ⇒ 这个上限永远不生效。**本批原样搬进样式层**（不改行为），在这里点名。

### 6-10 D 组只拍 UX-v4 / UX-v5 的条目

派单口径是"UX-v4 + UX-v5 的条目" ⇒ 本批只拍这两批的 7 屏。UX-v3 的证据仍在 `evidence/frontend-2026-11-19/uxv3-*`（未重拍）。

### 6-11 没有跑后端 pytest 全量

派单资源纪律明确"不要跑后端 pytest 全量（那是技术总监的活）"。本批只跑了 `backend/scripts/dev/verify_e2e_catches_regressions.py` 的 `--check-anchors` 与两个 `--only` 子集。

---

## 7. 待你裁定的三处

### 7-1 C 组的两套时长刻度（**已按方案 B 落地**）

派单写"动画刻度只允许 150/200/250ms"。若把**环境循环**动效也压进这档：

| 动效 | 现值 | 压到 250ms 的后果 |
|---|---|---|
| 办公室蒸汽升腾 | 2.6s | 每秒 4 轮 ⇒ 满屏频闪 |
| 在线状态呼吸 | 2.4s | 同上 |
| 头像脉冲 | 2.2s | 同上 |
| 骨架微光 | 1.4s | 变成快速扫光，失去"在加载"的暗示 |

**方案 B（我落地的）**：`--motion-fast/base/slow` = 150/200/250ms 管**状态过渡**（不变）；新增 `--loop-*` = 1.1s~2.6s 管**环境循环**；样式层**零时长字面量**，过渡动效仍锁 150/200/250。守卫 `uxv6StyleLiteralGuard` 把这条分工钉住了（"过渡不许引用 --loop-*" + "循环周期必须 ≥ 1s"）。
**推翻只需改 `tokens.css` 里那 8 行**（已写进注释）。

### 7-2 C 组逼出来的 2 条额外改名（**已改**）

`handoff-text--fs-base-lh-1d9-c-secondary` 与 `rcfg-text-lh--fs-xs-c-muted-lh-1d6`：C 组把它们的 line-height 从字面量改成 token 后，**名字里编码的旧值就不成立了** ⇒ 留着一个骗人的名字比改掉更糟。新名：`chat-handoff-text` / `knowledge-retrieval-hint`。若你要保留旧名，我改回并在报告登记。

### 7-3 映射表里 3 处有视觉差的取舍（**已按 A 落地**）

| 项 | 取值 | 视觉差 | 备选 |
|---|---|---|---|
| 上传空态图标 `fontSize: 36` | `--text-2xl`（32px） | **小 4px** | 新增 `--icon-size-lg: 36px`（脱离字号阶梯） |
| 图例标题 `marginBottom: 2` | `--space-1`（4px） | **多 2px** | 保留 2px 字面量 |
| KPI 标签 `fontWeight: 500` | `--weight-body`（450） | **轻 50/1000** | `--weight-display`（600）⇒ 标签与 KPI 数字同级，层级塌陷 |

---

## 8. 已知风险

1. **chip 行高归一后变高**：C 组把 `line-height` 从 14px / 16px / 20px 归到 `--leading-body`（1.5 × 12px = 18px）⇒ `fe-tag-cap` / `fe-tag-user` / `demo-badge` / `employees-status-chip` / `tp-mini-tag` 五个小徽标比原来高 2~4px。**这是"行高只能走刻度"的必然结果**，但它确实改了观感。
2. **`.ant-tag.tp-mini-tag` 用了复合选择器**：antd 给 Tag 定了 `line-height: 20px` / `padding-inline` / `margin-inline-end`，组件内联样式时代是"内联压 antd"，搬进类名后必须靠**特异性 (0,2,0)** 保住 ⇒ 将来若 antd 改这些声明，需要重看这条。
3. **`DocumentManager` 的 `<Dragger>` 仍带内联样式**（豁免 #1）—— 改 antd 版本时这条要重测。
4. **D 组的截图是"改完之后"拍的**，与 UX-v4/UX-v5 当初拍的那批**不可逐像素对比**（类名改了、chip 行高变了）。若要做回归对比，要用同一套基线重拍。
5. **`chat-handoff-text` 的行高从 1.9 归到 1.5** —— 交接说明文字变紧 0.4（约 5.6px/行）。
6. **P3 的改名只覆盖 a+b 两类**；c 类 307 条仍在样式层里，其中 2 条已被 C 组改成名实不符（已跟着改），**后续每批改声明都要回头看类名是否还名实相符**。

---

## 9. 回滚

| 粒度 | 命令 |
|---|---|
| 整批回退 | `git -C C:\codePlace\VRstaff\.wtfe8 reset --hard 999709f` |
| 只回退某一组 | `git -C C:\codePlace\VRstaff\.wtfe8 revert <该组 commit>` |
| 只回退映射表修正 | `git revert e374d2b`（回到 36 条口径的表） |
| 只推翻两套时长刻度 | 改 `src/styles/tokens.css` 的 `--loop-*` 8 行 → `npm run gen:tokens`（**不**回退 C 组提交） |
| 证据截图 | 删 `dev-team/evidence/frontend-2026-11-19/uxv4-*` 与 `uxv5-*`（16 个文件，不影响仓库） |

**未合并任何分支**：本分支只存在于 `feature/fe-ux-v6-2026-11-20`，`release/vrstaff-v2-2026-11-19` 与 `dev` 均未动。

---

## 10. 复现命令（全部可重跑）

```powershell
cd C:\codePlace\VRstaff\.wtfe8\frontend

# 口径与数字
node scripts/dev/fe-ux-v6-final-numbers.mjs C:/codePlace/VRstaff/.wtfe8/frontend
node scripts/dev/fe-ux-v6-inventory-styles.mjs C:/codePlace/VRstaff/.wtfe8/frontend inv.json
node scripts/dev/fe-ux-v6-inventory-css.mjs    C:/codePlace/VRstaff/.wtfe8/frontend css.json
node scripts/dev/fe-ux-v6-rename-plan.mjs       C:/codePlace/VRstaff/.wtfe8/frontend css.json

# token 映射表（要在**搬迁前**的代码上跑）
node scripts/dev/fe-ux-v6-gen-token-map.mjs inv.json rows.md

# 守卫与探针
npx vitest run
npx tsc --noEmit ; npx tsc -p tsconfig.tests.json --noEmit
node scripts/dev/fe-ux-v6-probe-style-literals.mjs
node scripts/dev/fe-ux-v6-probe-style-objects.mjs
node scripts/dev/mutation_probe.mjs

# e2e 变异锚点（从 backend/ 跑）
cd ..\backend
python -m scripts.dev.verify_e2e_catches_regressions --check-anchors

# D 组截图（需要 backend 的 venv: 假 LLM 桥接要 langchain_core）
cd ..\frontend
$env:PATH="C:\codePlace\VRstaff\backend\.venv\Scripts;" + $env:PATH
$env:EVIDENCE_DIR="<输出目录>"
npx playwright test e2e/uxv6Evidence.spec.ts
```
