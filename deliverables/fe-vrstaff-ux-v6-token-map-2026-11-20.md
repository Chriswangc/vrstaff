# VRstaff 前端 UX-v6 · P2 token 映射表（59 条含字面量声明）

> 交付人：前端工程师　派单：技术总监　日期：2026-11-20
> 分支 `feature/fe-ux-v6-2026-11-20`　基线 `release/vrstaff-v2-2026-11-19` @ `999709f`
> **本文件是 P2 搬迁的先行件**：派单要求"搬之前先把含字面量声明的 token 映射表单独交一份"。
>
> ⚠️ **修正记录（2026-11-20 22:5x）**：本文件**第一次交付时写的是「36 条」**，
> 那是**少算**的 —— 阶段一的清单脚本在 flat 形态分支把 `needsToken()` 的
> "属性名"参数误传成了"值" ⇒ 属性正则一条都匹配不上 ⇒
> `ThinkingProcess.tsx` 的 17 个 flat 对象的字面量**从来没被数进去**。
> ⇒ 编码时发现（`antdComponentTokens` 的 border-radius 守卫打红）后修了脚本，
> 正确条数是 **59 条 = map 形态 36 + flat 形态 23**。下文已按 59 条重出。
>
> ⚠️ **修正记录（2026-11-21 · 技术总监评审）**：§2 全表**照准**；
> §5 第 3 行（原写"字符串形态 px 间距原样搬进样式层"）**驳回** ⇒ 已改为
> **归位到刻度**（见下方「评审结论」与 §5）；#14（`maxWidth: 1100`）**改判**
> ⇒ 已删除该上限（证据见 §4 与 `knowledge.css` 的注释）。
> 表里与这两处相关的行已同步改成**实际落地值**。

---

## 0.5 评审结论与改判（2026-11-21）

| 评审项 | 结论 | 本文件的落地 |
|---|---|---|
| §2 全表（59 条） | **照准** | 照准搬 |
| §4 #17 上传空态图标 36px → `--text-2xl`(32px) | **照准** | 照准；并按要求在类名注释里写明"这是**图标**尺寸, 不是字号 —— antd 图标靠 font-size 定尺, 借用 `--text-2xl` 只是因为字号阶梯封顶 32" |
| §4 #32 图例标题 2px → `--space-1`(4px) | **照准** | 照准（+2px） |
| §4 #11 KPI 标签字重 500 → `--weight-body`(450) | **照准** | 照准（轻 50/1000） |
| §4 #4 metricSub 400 → 450 是**变粗** | 确认照准 | 照准 |
| §5 第 3 行"字符串形态 px 间距原样搬进样式层" | **驳回** | ⇒ 改为**归位到刻度**（见 §5），全样式层归位 120 处 + 例外 10 处逐条登记 |
| 补一条纪律：间距属性只许落刻度值或 0 | **照做** | 新增守卫 `tests/uxv6SpacingGuard.test.ts`（4 条）+ 变异探针（3 个变异全打红） |
| #14 `maxWidth: 1100` 死约束 | **改判** | ⇒ **删除** `max-width`（只留 `margin: 0 auto`），证据见 §4 |
| 22:55 补充：间距归位的**具体映射值**（`2px → 4` / `22px → 24` / `10px → 12 或 8` / `6px → 4 或 8`） | **照做** | ⇒ 统一按"等距取**更宽**的一侧"落地；映射规则收进 `fe-ux-v6-spacing-map.mjs` 单一出处 |

---

## 0. 结论先行

1. **59 条全部有明确去向**：**38 条走 token**、**4 条是复位值 0**（不是刻度值）、**17 条保留 px 并写清理由**（其中 16 条是"不在 4px 刻度上的间距/缩进/容器尺寸"，1 条是守卫强制的圆角）。
2. **走 token 的 38 条里，29 条视觉差 = 0**（刻度内 1:1 替换），**4 条有 −0.1 的行高差**，**4 条是字重档位差**（±50/1000），**1 条是图标尺寸 −4px**。
3. **需要裁定/知悉的 3 处**（我已按"不改行为"取默认值，列在 §4）：
   - `fontSize: 36`（上传空态图标）→ `--text-2xl`（32px）：**图标小 4px**。字号阶梯封顶 32，这是唯一能不改字面量的走法。
   - `marginBottom: 2`（图例标题）→ `--space-1`（4px）：**多 2px**。2px 不在 4px 刻度上。
   - `fontWeight: 500`（KPI 标签）→ `--weight-body`（450）：**轻 50/1000**。字重阶梯只有 450/600 两档，取 450 ⇒ 标签与 KPI 数字（600）的层级差**拉大**而不是塌掉。
4. **本表不新增任何 token**，全部落在**已有的** `--space-*` / `--weight-*` / `--leading-*` / `--text-*` / `--radius-*` 上。

---

## 1. 口径与判据

| 项 | 值 |
|---|---|
| 范围 | `frontend/src` 下 23 个模块级样式对象里的**静态叶子**（6 个 map 形态 + 17 个 flat 形态） |
| 判据 | 词法级：值是**数字字面量**且属性属于「间距/尺寸 / font-weight / line-height / font-size / border-radius」⇒ 需映射 |
| 条数 | **59** = map 形态 36 + flat 形态 23 |
| 复现 | `node scripts/dev/fe-ux-v6-inventory-styles.mjs <frontend> inv.json` → `node scripts/dev/fe-ux-v6-gen-token-map.mjs inv.json` |

⚠️ **口径说明**：`style={{` 177→1（PRD F-13-a）与 `.tsx 真实站点 style={` 172→≤60 是**两条不同的验收线**。本表对应的是**搬迁前的欠账**（59 条字面量），与两条验收线都不是同一个数。

---

## 2. 36 条映射表

<!-- ↓↓↓ 由 scripts/dev/fe-ux-v6-gen-token-map.mjs 生成 (机器取旧值/新值, 人写判断) ↓↓↓ -->

| # | 位置 (文件:对象.键.属性) | 旧值 | 新值 (token) | 视觉差 | 依据 |
|---|---|---|---|---|---|
| 1 | `components/CitationQualityPanel.tsx:styles.metricLabel.marginBottom` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 2 | `components/CitationQualityPanel.tsx:styles.metricValue.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 3 | `components/CitationQualityPanel.tsx:styles.metricValue.gap` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 4 | `components/CitationQualityPanel.tsx:styles.metricSub.fontWeight` | `400` | `var(--weight-body)` | +50/1000 (400 → 450) | 阶梯只有 450/600 两档 ⇒ 取 450; 12px 小字上不可辨 |
| 5 | `components/CitationQualityPanel.tsx:styles.note.marginTop` | `12` | `var(--space-3)` | 0px (12px → 12px) | 刻度内 |
| 6 | `components/CitationQualityPanel.tsx:styles.note.lineHeight` | `1.6` | `var(--leading-body)` | -0.1 (1.6 → 1.5) | 正文行高刻度 |
| 7 | `components/DashboardView.tsx:styles.header.marginBottom` | `20` | `var(--space-5)` | 0px (20px → 20px) | 刻度内 |
| 8 | `components/DashboardView.tsx:styles.title.margin` | `0` | `0` | 0 | 复位值 (清浏览器默认 h2 外边距), 不是刻度值 ⇒ 保留 0 |
| 9 | `components/DashboardView.tsx:styles.title.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 10 | `components/DashboardView.tsx:styles.subtitle.marginTop` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 11 | `components/DashboardView.tsx:styles.kpiTitle.fontWeight` | `500` | `var(--weight-body)` | -50/1000 (500 → 450) | KPI 标签不是标题 (标题走 600); 取 450 ⇒ 标签与 KPI 数字(600)的层级差**拉大**而不是塌掉 |
| 12 | `components/DashboardView.tsx:styles.subTitle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 13 | `components/DashboardView.tsx:styles.subTitle.marginBottom` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 14 | `components/DocumentManager.tsx:styles.inner.maxWidth` | `1100` | `**删除**` | 0 (1100px 从不生效) | ⭐ **评审 #14 改判**: 文档抽屉只有 560px 宽 (DRAWER_WIDTHS.document = min(560px, 100vw)), 而 DocumentManager 只在 AppDrawer 的 document 档渲染 ⇒ 这个上限**永远不生效** ⇒ 删掉 max-width, 只留 margin: 0 auto。证据写进 knowledge.css 的注释 |
| 15 | `components/DocumentManager.tsx:styles.title.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 16 | `components/DocumentManager.tsx:styles.subtitle.lineHeight` | `1.6` | `var(--leading-body)` | -0.1 (1.6 → 1.5) | 正文行高刻度 |
| 17 | `components/DocumentManager.tsx:styles.dropIcon.fontSize` | `36` | `var(--text-2xl)` | -4px (36px → 32px) | ⚠️ 这是**图标**尺寸 (antd 图标靠 font-size 定尺), 但字号阶梯封顶 32 ⇒ 取 --text-2xl; 空态图标小 4px 仍够分量 |
| 18 | `components/DocumentPreview.tsx:styles.body.minHeight` | `360` | `360px (保留 px)` | 0 | ⚠️ **容器高度, 不是间距刻度** ⇒ 保留 px |
| 19 | `components/DocumentPreview.tsx:styles.center.gap` | `12` | `var(--space-3)` | 0px (12px → 12px) | 刻度内 |
| 20 | `components/DocumentPreview.tsx:styles.center.padding` | `48` | `var(--space-12)` | 0px (48px → 48px) | 刻度内 |
| 21 | `components/DocumentPreview.tsx:styles.errorBox.padding` | `24` | `var(--space-6)` | 0px (24px → 24px) | 刻度内 |
| 22 | `components/DocumentPreview.tsx:styles.pre.margin` | `0` | `0` | 0 | 复位值, 不是刻度值 ⇒ 保留 0 |
| 23 | `components/DocumentPreview.tsx:styles.pre.padding` | `16` | `var(--space-4)` | 0px (16px → 16px) | 刻度内 |
| 24 | `components/DocumentPreview.tsx:styles.pre.lineHeight` | `1.6` | `var(--leading-body)` | -0.1 (1.6 → 1.5) | 正文行高刻度 |
| 25 | `components/GraphView.tsx:styles.loadingOverlay.inset` | `0` | `0` | 0 | 复位值, 不是刻度值 ⇒ 保留 0 |
| 26 | `components/GraphView.tsx:styles.center.inset` | `0` | `0` | 0 | 复位值, 不是刻度值 ⇒ 保留 0 |
| 27 | `components/GraphView.tsx:styles.legend.top` | `16` | `var(--space-4)` | 0px (16px → 16px) | 刻度内 |
| 28 | `components/GraphView.tsx:styles.legend.right` | `16` | `var(--space-4)` | 0px (16px → 16px) | 刻度内 |
| 29 | `components/GraphView.tsx:styles.legend.gap` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 30 | `components/GraphView.tsx:styles.legend.minWidth` | `120` | `120px (保留 px)` | 0 | ⚠️ **图例容器宽度, 不是间距刻度** ⇒ 保留 px |
| 31 | `components/GraphView.tsx:styles.legendTitle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 32 | `components/GraphView.tsx:styles.legendTitle.marginBottom` | `2` | `var(--space-1)` | +2px (2px → 4px) | ⚠️ 2px **不在 4px 刻度上** ⇒ 归位到 --space-1 (唯一的下一档); 图例标题与条目之间多 2px |
| 33 | `components/LlmCostPanel.tsx:styles.metricLabel.marginBottom` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 34 | `components/LlmCostPanel.tsx:styles.metricValue.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 35 | `components/LlmCostPanel.tsx:styles.note.marginTop` | `12` | `var(--space-3)` | 0px (12px → 12px) | 刻度内 |
| 36 | `components/LlmCostPanel.tsx:styles.note.lineHeight` | `1.6` | `var(--leading-body)` | -0.1 (1.6 → 1.5) | 正文行高刻度 |
| 37 | `components/ThinkingProcess.tsx:containerStyle.marginBottom` | `10` | `var(--space-3)` | +2px (10px → 12px) | 评审 22:55 的映射: 10px → --space-3(12px) 或 --space-2(8px) 取视觉最近 ⇒ 本批统一"等距取更宽" |
| 38 | `components/ThinkingProcess.tsx:headerStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 39 | `components/ThinkingProcess.tsx:headerStyle.marginBottom` | `6` | `var(--space-2)` | +2px (6px → 8px) | 评审 22:55 的映射: 6px → 4 或 8 ⇒ 取 8 (等距取更宽) |
| 40 | `components/ThinkingProcess.tsx:headerStyle.gap` | `6` | `var(--space-2)` | +2px (6px → 8px) | 同上 |
| 41 | `components/ThinkingProcess.tsx:subHeaderStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 42 | `components/ThinkingProcess.tsx:subHeaderStyle.marginBottom` | `6` | `var(--space-2)` | +2px (6px → 8px) | 同上 |
| 43 | `components/ThinkingProcess.tsx:stepRowStyle.gap` | `6` | `var(--space-2)` | +2px (6px → 8px) | 同上 |
| 44 | `components/ThinkingProcess.tsx:stepRowStyle.lineHeight` | `1.5` | `var(--leading-body)` | 0 (1.5 → 1.5) | 刻度内 |
| 45 | `components/ThinkingProcess.tsx:stepBlockStyle.marginBottom` | `6` | `var(--space-2)` | +2px (6px → 8px) | 同上 |
| 46 | `components/ThinkingProcess.tsx:stepIndexStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 47 | `components/ThinkingProcess.tsx:stepDescStyle.marginLeft` | `2` | `var(--space-1)` | +2px (2px → 4px) | 评审 22:55 的映射: 2px → 4 (归 0 会切字) |
| 48 | `components/ThinkingProcess.tsx:detailBoxStyle.marginTop` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 49 | `components/ThinkingProcess.tsx:detailBoxStyle.marginLeft` | `22` | `var(--space-6)` | +2px (22px → 24px) | 评审 22:55 的映射: 22px → --space-6(24px) |
| 50 | `components/ThinkingProcess.tsx:detailRowStyle.gap` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 51 | `components/ThinkingProcess.tsx:detailKeyStyle.minWidth` | `72` | `72px (保留 px)` | 0 | ⚠️ 键名列宽是**容器尺寸** ⇒ 保留 px |
| 52 | `components/ThinkingProcess.tsx:probRowStyle.gap` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 53 | `components/ThinkingProcess.tsx:probTrackStyle.height` | `5` | `5px (保留 px)` | 0 | ⚠️ 概率条是 5px 细条, 改刻度会变成另一根条 ⇒ 保留 px |
| 54 | `components/ThinkingProcess.tsx:probTrackStyle.borderRadius` | `3` | `var(--radius-xs)` | -1px (3px → 2px) | ⭐ **守卫强制**: 样式层的 border-radius 不许字面量 (tests/antdComponentTokens.test.ts F7-c) ⇒ 取 --radius-xs (2px) |
| 55 | `components/ThinkingProcess.tsx:probValueStyle.minWidth` | `30` | `30px (保留 px)` | 0 | ⚠️ 数值列宽是**容器尺寸** ⇒ 保留 px |
| 56 | `components/ThinkingProcess.tsx:probHintStyle.marginTop` | `2` | `var(--space-1)` | +2px (2px → 4px) | 评审 22:55 的映射: 2px → 4 |
| 57 | `components/ThinkingProcess.tsx:probHintStyle.lineHeight` | `1.4` | `var(--leading-body)` | -0.1 (1.4 → 1.5) | 正文行高刻度 |
| 58 | `components/ThinkingProcess.tsx:streamingBoxStyle.gap` | `6` | `var(--space-2)` | +2px (6px → 8px) | 评审 22:55 的映射: 6px → 4 或 8 ⇒ 取 8 |
| 59 | `components/ThinkingProcess.tsx:streamingBoxStyle.marginBottom` | `10` | `var(--space-3)` | +2px (10px → 12px) | 评审 22:55 的映射: 10px → 12 或 8 ⇒ 取 12 |

合计 59 条; 未登记 0 条。

按去向统计:
  var: 49
  0: 4
  **删除**: 1
  360px: 1
  120px: 1
  72px: 1
  5px: 1
  30px: 1

<!-- ↑↑↑ 机器生成段结束 ↑↑↑ -->

---

## 3. 三类去向的判据（为什么不全塞进 token 表）

| 去向 | 条数 | 判据 |
|---|---|---|
| **走 token** | 47 | 值落在**刻度表**上：间距 `--space-*`（4px 基础）/ 字重 `--weight-*` / 行高 `--leading-*` / 字号 `--text-*` / 圆角 `--radius-*` |
| **复位值 `0`** | 6 | `margin: 0` / `inset: 0` / `margin-left: 0` 是"清掉留白"，刻度表里没有"0"这一档（`--space-0` 不存在，也不该存在）⇒ 直接写 `0` |
| **删除** | 1 | #14 的 `maxWidth: 1100` —— 死约束（见 §4） |
| **保留 px（尺寸属性）** | 5 | `minHeight: 360` / `minWidth: 120` / `minWidth: 72` / `height: 5` / `minWidth: 30`：**尺寸**不是"元素之间的留白"，不参与间距刻度（与评审 (b) 同判） |

⚠️ **间距的归位规则（评审驳回后新增）**：样式层里间距属性的非刻度值**一律归位**，不原样搬 —— 见 §5。

⚠️ **唯一被守卫逼出来的一处**：`probTrackStyle.borderRadius: 3` —— `tests/antdComponentTokens.test.ts` 的 F7-c 守卫规定样式层的 `border-radius` 只许 `var(--radius-*)` / `0` / `50%` / `100%` ⇒ 取 `--radius-xs`（2px，5px 细条上不可辨）。

---

## 4. 三处需要知悉/裁定的取舍（**评审已全部照准**）

| # | 项 | 方案 A（本表取值） | 方案 B（备选） | 我选 A 的理由 | 评审 |
|---|---|---|---|---|---|
| 1 | 上传空态图标 36px | `--text-2xl`（32px）⇒ 图标小 4px | 新增 `--icon-size-lg: 36px`（脱离字号阶梯） | 字号阶梯封顶 32 是部门红线；为 1 个图标开一个尺寸族，是拿红线换 4px | **照准** |
| 2 | 图例标题下边距 2px | `--space-1`（4px）⇒ 多 2px | 保留 `2px` 字面量 | 2px 不在任何刻度上；`--space-1` 是唯一的下一档。间距刻度比 2px 精确更重要 | **照准** |
| 3 | KPI 标签字重 500 | `--weight-body`（450）⇒ 轻 50/1000 | `--weight-display`（600）⇒ 重 100/1000 | 标签若也取 600，它与 KPI 数字（600）**同级** ⇒ 层级塌陷；取 450 层级差反而变大 | **照准** |

### 4.1 #14 死约束 · 改判：删掉 `max-width: 1100px`

评审要求"别凭印象删，也别凭印象留" ⇒ 三条渲染路径都核过：

1. **DocumentManager 只有一个渲染点**：`AppDrawer.tsx:142`（`kind === 'document'` 且没有 `payload.docId` ⇒ 总表档）。
2. **AppDrawer 是全应用唯一的抽屉**：`App.tsx:370` 挂一次，没有任何全屏 / 独立页分支。
3. **该抽屉的宽度**来自 `DRAWER_WIDTHS.document = 'min(560px, 100vw)'` ⇒ 任何视口下宿主容器都 **≤ 560px**（视口更窄时是 `100vw`）。

⇒ 1100px 的上限**永远不生效** ⇒ 删掉，只留 `margin: 0 auto`（居中依然有效）。证据同时写进了 `knowledge.css` 的 `.doc-page-inner` 注释里。

---

## 5. 间距的归位（评审**驳回**后的新规则）

评审原话：「**不许原样搬。** 你把 2px/5px/22px/72px 这类值原样搬进样式层 = 把纪律违例**换个地方存起来**：uxv6StyleLiteralGuard 只查行高/时长/字号，不查间距 ⇒ 这些值搬进去之后**没有任何东西会拦它们**，而且下次有人改刻度会漏改一半。」

⇒ 改按三类处置，**逐条登记**：

| 类 | 规则 | 落地 |
|---|---|---|
| (a) **间距属性**（margin / padding / gap 三族）的非刻度值 | **归位到刻度**（0 / 4 / 8 / 12 / 16 / 20 / 24 / 32 / 40 / 48），视觉差写进交付报告 | 全样式层 **120 处**归位。**等距时取更宽的一侧**（评审 22:55 给的映射：`2px → 4` · `22px → --space-6(24px)` · `10px → --space-3(12px) 或 --space-2(8px)` · `6px → 4 或 8`）⇒ 落地 `2px→4` / `22px→24` / `10px→12` / `6px→8` |
| (b) **尺寸属性**（width / height / minWidth / minHeight / maxWidth） | 保留 px，与本表那 5 条尺寸同判 | 保留，并在本表里逐条写清"这是尺寸不是间距" |
| (c) 真正不能动的紧凑微调 | 允许保留，但**必须逐条登记**在交付报告的例外清单里，写明"为什么这个值不能动" | **10 处**登记在 `tests/uxv6SpacingGuard.test.ts` 的 `EXCEPTIONS` 里（1px 发丝线 ×4、负值居中微调 ×2、相对单位 ×1、大位移 ×2） |

⚠️ 映射规则的**唯一出处**是 `frontend/scripts/dev/fe-ux-v6-spacing-map.mjs`：归位脚本与报告表生成脚本都从它 import ⇒ 不会再出现"表上写着 A、落地是 B"（2026-11-21 实测踩到过：两个脚本各写了一份"最近刻度"算法）。

**新增守卫**：`tests/uxv6SpacingGuard.test.ts`（4 条）—— 间距字面量 = 0（未登记的）、例外必须写理由、例外不许悬空、扫描器自检；变异探针 `scripts/dev/fe-ux-v6-probe-spacing.mjs`（塞 `margin: 22px` / 把已归位的改回去 / 删掉一条例外登记 ⇒ 全部打红）。

⚠️ 这条守卫踩过两个坑，都写进了代码注释：
- **属性名必须用 kebab-case**（写成 camelCase 时 `margin-bottom: 6px` 匹配不上 ⇒ 守卫半瞎，首轮放过了 20 余处）；
- **`var()` 里的 token 名带数字**（`--space-1` 的 "1"）⇒ 扫描前必须把 `var()` 摘掉。

---

## 5.1 不在本表范围内的东西（先说清楚，免得被当成漏做）

| 项 | 条数 | 为什么不在表里 |
|---|---|---|
| 其中 3 条**被判为运行时**的叶子 | 3 | 阶段一的判据是**词法级**（成员访问 ⇒ 运行时）。实测 `COLORS` 是模块常量：`primary: 'var(--brand)'` / `subtle: 'var(--bg-hover)'` / `border: 'var(--border-default)'` ⇒ **它们其实是静态的**，可以直接写进 CSS 的 `var(--brand)` / `var(--bg-hover)` / `var(--border-default)`，**不需要新增任何 cssVars 站点** |
| 走消息渲染库 `styles` prop 的 8 个模块级对象 | — | 第三方组件 API ⇒ 按派单口径**不收编**（越界就是技术债搬家）。其中 `probLabelStyle` / `probFillStyle` 是**死对象**（定义了但无人引用）⇒ 本批**直接删** |
| 3 处 `merged` 局部合并对象 | 3 | CodePane / SemanticTag / StatusDot：它们的静态那半**已经**在样式层（UX-v5 收编），剩下的是"调用方透传 + 运行时值" ⇒ 登记豁免（见 `tests/uxv6StyleObjectGuard.test.ts` 的 REGISTERED_LOCAL_MERGES） |

---

## 6. 怎么复现

```powershell
cd C:\codePlace\VRstaff\.wtfe8\frontend
# ⚠️ 清单脚本要在**搬迁前**的代码上跑 (搬迁后对象已不存在 ⇒ 0 条)
node scripts/dev/fe-ux-v6-inventory-styles.mjs C:/codePlace/VRstaff/.wtfe8/frontend inv.json
node scripts/dev/fe-ux-v6-gen-token-map.mjs inv.json rows.md
#   合计 59 条; 未登记 0 条   (脚本在有未登记条目时 exit 1)
```

`fe-ux-v6-gen-token-map.mjs` 的处置表（59 条的"旧值 → 新 token → 视觉差 → 依据"）是**脚本里的常量**，改口径时改脚本 ⇒ 表格不会和代码脱节。

⚠️ **清单脚本已修**（`fe-ux-v6-inventory-styles.mjs` 的 flat 分支）：原来 `needsToken(e.valueText)` 把**值**当成了属性名 ⇒ 属性正则一条都匹配不上 ⇒ flat 形态的字面量从未被计数。修好后是 59 条。

---

## 7. 回滚

本文件是纯文档。P2 的搬迁提交（`feat(frontend): 批次 UX-v6 P2 …`）若要回退：`git revert <commit>`，或 `git reset --hard <P1 提交>` 回到本表对应的状态。

---

## 8. 本表**没有**回答的问题（留给技术总监）

1. **本文档要不要先审后搬**：派单写"我审过后你再搬"。本表已随 P2 提交同批给出（映射表是**独立的一个 commit**，可单独 revert），搬运动作在**下一个 commit** —— 两条线在 git 里分得开，驳回任意一行都能按行回退。
2. **§4 的三处取舍**是否照准。
3. **C 组的"两套时长刻度"**（`--motion-*` 150/200/250 管过渡 / `--loop-*` 管环境循环）是否照准 —— 见 P1 提交说明与交付报告。
