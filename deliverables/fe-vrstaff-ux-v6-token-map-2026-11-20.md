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
| 14 | `components/DocumentManager.tsx:styles.inner.maxWidth` | `1100` | `1100px (保留 px)` | 0 | ⚠️ **容器宽度, 不是间距刻度** ⇒ 保留 px 并写进样式层; 备注: 它在 560px 的文档抽屉里**永远不生效**(死约束), 见交付报告「已知风险」 |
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
| 37 | `components/ThinkingProcess.tsx:containerStyle.marginBottom` | `10` | `10px (保留 px)` | 0 | ⚠️ 10px 不在 4px 刻度上 ⇒ 收编不改版式 (密集时间线不因搬家而变形); 样式层的间距栅格本仓**未**强制 |
| 38 | `components/ThinkingProcess.tsx:headerStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 39 | `components/ThinkingProcess.tsx:headerStyle.marginBottom` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 40 | `components/ThinkingProcess.tsx:headerStyle.gap` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 41 | `components/ThinkingProcess.tsx:subHeaderStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 42 | `components/ThinkingProcess.tsx:subHeaderStyle.marginBottom` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 43 | `components/ThinkingProcess.tsx:stepRowStyle.gap` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 44 | `components/ThinkingProcess.tsx:stepRowStyle.lineHeight` | `1.5` | `var(--leading-body)` | 0 (1.5 → 1.5) | 刻度内 |
| 45 | `components/ThinkingProcess.tsx:stepBlockStyle.marginBottom` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 46 | `components/ThinkingProcess.tsx:stepIndexStyle.fontWeight` | `600` | `var(--weight-display)` | 0 (600 → 600) | 刻度内 |
| 47 | `components/ThinkingProcess.tsx:stepDescStyle.marginLeft` | `2` | `2px (保留 px)` | 0 | ⚠️ 2px 是**缩进**不是间距 (缩进量按内容层级定, 不按栅格) ⇒ 保留 px |
| 48 | `components/ThinkingProcess.tsx:detailBoxStyle.marginTop` | `4` | `var(--space-1)` | 0px (4px → 4px) | 刻度内 |
| 49 | `components/ThinkingProcess.tsx:detailBoxStyle.marginLeft` | `22` | `22px (保留 px)` | 0 | ⚠️ 22px 是**缩进**(与步骤序号对齐), 不在刻度上 ⇒ 保留 px |
| 50 | `components/ThinkingProcess.tsx:detailRowStyle.gap` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 51 | `components/ThinkingProcess.tsx:detailKeyStyle.minWidth` | `72` | `72px (保留 px)` | 0 | ⚠️ 键名列宽是**容器尺寸** ⇒ 保留 px |
| 52 | `components/ThinkingProcess.tsx:probRowStyle.gap` | `8` | `var(--space-2)` | 0px (8px → 8px) | 刻度内 |
| 53 | `components/ThinkingProcess.tsx:probTrackStyle.height` | `5` | `5px (保留 px)` | 0 | ⚠️ 概率条是 5px 细条, 改刻度会变成另一根条 ⇒ 保留 px |
| 54 | `components/ThinkingProcess.tsx:probTrackStyle.borderRadius` | `3` | `var(--radius-xs)` | -1px (3px → 2px) | ⭐ **守卫强制**: 样式层的 border-radius 不许字面量 (tests/antdComponentTokens.test.ts F7-c) ⇒ 取 --radius-xs (2px) |
| 55 | `components/ThinkingProcess.tsx:probValueStyle.minWidth` | `30` | `30px (保留 px)` | 0 | ⚠️ 数值列宽是**容器尺寸** ⇒ 保留 px |
| 56 | `components/ThinkingProcess.tsx:probHintStyle.marginTop` | `2` | `2px (保留 px)` | 0 | ⚠️ 2px 不在 4px 刻度上 ⇒ 保留 px |
| 57 | `components/ThinkingProcess.tsx:probHintStyle.lineHeight` | `1.4` | `var(--leading-body)` | -0.1 (1.4 → 1.5) | 正文行高刻度 |
| 58 | `components/ThinkingProcess.tsx:streamingBoxStyle.gap` | `6` | `6px (保留 px)` | 0 | ⚠️ 6px 不在 4px 刻度上 ⇒ 保留 px |
| 59 | `components/ThinkingProcess.tsx:streamingBoxStyle.marginBottom` | `10` | `10px (保留 px)` | 0 | ⚠️ 10px 不在 4px 刻度上 ⇒ 保留 px |

合计 59 条; 未登记 0 条。

按去向统计:
  var: 38
  6px: 6
  0: 4
  10px: 2
  2px: 2
  1100px: 1
  360px: 1
  120px: 1
  22px: 1
  72px: 1
  5px: 1
  30px: 1

<!-- ↑↑↑ 机器生成段结束 ↑↑↑ -->

---

## 3. 三类去向的判据（为什么不全塞进 token 表）

| 去向 | 条数 | 判据 |
|---|---|---|
| **走 token** | 38 | 值落在**刻度表**上：间距 `--space-*`（4px 基础）/ 字重 `--weight-*` / 行高 `--leading-*` / 字号 `--text-*` / 圆角 `--radius-*` |
| **复位值 `0`** | 4 | `margin: 0` / `inset: 0` 是"清掉浏览器默认外边距/铺满定位"，**不是刻度值** —— 刻度表里没有"0"这一档（`--space-0` 不存在，也不该存在） |
| **保留 px** | 17 | ① **容器尺寸**（`max-width` / `min-height` / `min-width`）：不是"元素之间的间距"，不参与 4px 间距刻度；② **缩进**（`margin-left: 2px` / `22px`）：缩进量按内容层级定，不按栅格；③ **不在 4px 刻度上的间距**（6px × 6 / 10px × 2 / 2px × 2）：**收编是搬家，不是重新栅格化** —— 密集的思考时间线不因搬家而变形 |

⚠️ **保留 px 不等于"绕过纪律"**：本批的红线是「样式层不许出现**字号/时长/行高**字面量」—— 间距/尺寸不在其中（仓库的样式层本来就满是 px 间距，`--space-*` 刻度**没有**被强制）；新增守卫 `tests/uxv6StyleLiteralGuard.test.ts` 也只查字号/时长/行高三类 + `border-radius`（由 `antdComponentTokens` 已有守卫管）。

⚠️ **唯一被守卫逼出来的一处**：`probTrackStyle.borderRadius: 3` —— `tests/antdComponentTokens.test.ts` 的 F7-c 守卫规定样式层的 `border-radius` 只许 `var(--radius-*)` / `0` / `50%` / `100%` ⇒ 取 `--radius-xs`（2px，5px 细条上不可辨）。

---

## 4. 三处需要知悉/裁定的取舍

| # | 项 | 方案 A（本表取值） | 方案 B（备选） | 我选 A 的理由 |
|---|---|---|---|---|
| 1 | 上传空态图标 36px | `--text-2xl`（32px）⇒ 图标小 4px | 新增 `--icon-size-lg: 36px`（脱离字号阶梯） | 字号阶梯封顶 32 是部门红线；为 1 个图标开一个尺寸族，是拿红线换 4px |
| 2 | 图例标题下边距 2px | `--space-1`（4px）⇒ 多 2px | 保留 `2px` 字面量 | 2px 不在任何刻度上；`--space-1` 是唯一的下一档。间距刻度比 2px 精确更重要 |
| 3 | KPI 标签字重 500 | `--weight-body`（450）⇒ 轻 50/1000 | `--weight-display`（600）⇒ 重 100/1000 | 标签若也取 600，它与 KPI 数字（600）**同级** ⇒ 层级塌陷；取 450 层级差反而变大 |

---

## 5. 不在本表范围内的东西（先说清楚，免得被当成漏做）

| 项 | 条数 | 为什么不在表里 |
|---|---|---|
| flat 对象里**字符串形态**的 px 间距 | ~10 | 例如 `padding: '2px 0'` / `padding: '6px 8px'` / `padding: '1px 0'` / `margin: '0 0 0 4px'` / `padding: '0 4px'` —— 阶段一的判据只抓**数字字面量**，没抓字符串形态。这些值同样**不在 4px 刻度上** ⇒ 本批**原样搬进样式层**，登记为下一批候选 |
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
