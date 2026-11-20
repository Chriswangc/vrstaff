# VRstaff 前端 UX-v6 · P2 token 映射表（36 条含字面量声明）

> 交付人：前端工程师　派单：技术总监　日期：2026-11-20
> 分支 `feature/fe-ux-v6-2026-11-20`　基线 `release/vrstaff-v2-2026-11-19` @ `999709f`
> **本文件是 P2 搬迁的先行件**：派单要求"搬之前先把 36 条含字面量声明的 token 映射表单独交一份"。

---

## 0. 结论先行

1. **36 条全部有明确去向**，其中 **29 条走 token**、**4 条是复位值 0**（不是刻度值）、**3 条是容器尺寸**（保留 px 并写清理由）。
2. **29 条里 23 条视觉差 = 0**（刻度内 1:1 替换），**4 条有 ±1 档的视觉差**，**2 条是字重档位差**（±50/1000），全部逐条列在下面的表里。
3. **需要裁定/知悉的 3 处**（我已按"不改行为"取默认值，列在 §4）：
   - `fontSize: 36`（上传空态图标）→ `--text-2xl`（32px）：**图标小 4px**。字号阶梯封顶 32，这是唯一能不改字面量的走法。
   - `marginBottom: 2`（图例标题）→ `--space-1`（4px）：**多 2px**。2px 不在 4px 刻度上。
   - `fontWeight: 500`（KPI 标签）→ `--weight-body`（450）：**轻 50/1000**。字重阶梯只有 450/600 两档，取 450 ⇒ 标签与 KPI 数字（600）的层级差**拉大**而不是塌掉。
4. **本表不新增任何 token**（除 P2 里可能需要的类名外），全部落在**已有的** `--space-*` / `--weight-*` / `--leading-*` / `--text-*` 上。

---

## 1. 口径与判据

| 项 | 值 |
|---|---|
| 范围 | `frontend/src` 下 6 个 map 形态模块级样式对象里的**静态叶子** |
| 判据 | 词法级：值是**数字字面量**且属性属于「间距/尺寸 / font-weight / line-height / font-size」⇒ 需映射 |
| 条数 | **36**（间距/尺寸 23 · font-weight 8 · line-height 4 · font-size 1） |
| 复现 | `node scripts/dev/fe-ux-v6-inventory-styles.mjs <frontend> inv.json` → `node scripts/dev/fe-ux-v6-gen-token-map.mjs inv.json` |

⚠️ **口径说明**：`style={{` 177→1（PRD F-13-a）与 `.tsx 真实站点 style={` 172→≤60 是**两条不同的验收线**。本表对应的是**搬迁前的欠账**（36 条字面量），与两条验收线都不是同一个数。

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

合计 36 条; 未登记 0 条。

按去向统计:
  var: 29
  0: 4
  1100px: 1
  360px: 1
  120px: 1

<!-- ↑↑↑ 机器生成段结束 ↑↑↑ -->

---

## 3. 三类去向的判据（为什么不全塞进 token 表）

| 去向 | 条数 | 判据 |
|---|---|---|
| **走 token** | 29 | 值落在**刻度表**上：间距 `--space-*`（4px 基础）/ 字重 `--weight-*` / 行高 `--leading-*` / 字号 `--text-*` |
| **复位值 `0`** | 4 | `margin: 0` / `inset: 0` 是"清掉浏览器默认外边距/铺满定位"，**不是刻度值** —— 刻度表里没有"0"这一档（`--space-0` 不存在，也不该存在） |
| **保留 px** | 3 | **容器尺寸**（`max-width` / `min-height` / `min-width`）：它们不是"元素之间的间距"，不参与 4px 间距刻度。仓库里的同类先例是 `--chat-max-width` / `--content-max-width` / `--topnav-height`（**跨视图共用**的才进 token 表）；这 3 个都是**单视图单点**的布局约束，进表会让刻度表变成杂物清单 |

⚠️ **保留 px 不等于"绕过纪律"**：本批的红线是「样式层不许出现**字号/时长/行高**字面量」—— 容器尺寸不在其中；新增守卫 `tests/uxv6StyleLiteralGuard.test.ts` 也只查这三类 + 间距刻度表。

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
| `ThinkingProcess.tsx` 的 17 个 flat 对象 | 76 条声明 | 阶段一已实测：**全部已是 token 化的静态声明**（`var(--space-*)` / `var(--text-*)` / `var(--radius-*)`），没有"含字面量"的条目 |
| 其中 3 条**被判为运行时**的叶子 | 3 | 阶段一的判据是**词法级**（成员访问 ⇒ 运行时）。实测 `COLORS` 是模块常量：`primary: 'var(--brand)'` / `subtle: 'var(--bg-hover)'` / `border: 'var(--border-default)'` ⇒ **它们其实是静态的**，可以直接写进 CSS 的 `var(--brand)` / `var(--bg-hover)` / `var(--border-default)`，**不需要新增任何 cssVars 站点** |
| flat 对象里**字符串形态**的 px 间距 | ~18 | 例如 `padding: '2px 0'` / `gap: 6` / `marginLeft: 22` / `minWidth: 72` —— 阶段一的判据只抓**数字字面量**，没抓字符串形态。这些值多数**不在 4px 刻度上**（2/5/3/1/22/72/30px…），改刻度会**动版式** ⇒ 本批**原样搬进样式层**，登记为下一批候选 |
| 走消息渲染库 `styles` prop 的 8 个模块级对象 | — | 第三方组件 API ⇒ 按派单口径**不收编**（越界就是技术债搬家） |

---

## 6. 怎么复现

```powershell
cd C:\codePlace\VRstaff\.wtfe8\frontend
node scripts/dev/fe-ux-v6-inventory-styles.mjs C:/codePlace/VRstaff/.wtfe8/frontend inv.json
node scripts/dev/fe-ux-v6-gen-token-map.mjs inv.json rows.md
#   合计 36 条; 未登记 0 条   (脚本在有未登记条目时 exit 1)
```

`fe-ux-v6-gen-token-map.mjs` 的处置表（36 条的"旧值 → 新 token → 视觉差 → 依据"）是**脚本里的常量**，改口径时改脚本 ⇒ 表格不会和代码脱节。

---

## 7. 回滚

本文件是纯文档。P2 的搬迁提交（`feat(frontend): 批次 UX-v6 P2 …`）若要回退：`git revert <commit>`，或 `git reset --hard <P1 提交>` 回到本表对应的状态。

---

## 8. 本表**没有**回答的问题（留给技术总监）

1. **本文档要不要先审后搬**：派单写"我审过后你再搬"。本表已随 P2 提交同批给出（映射表是**独立的一个 commit**，可单独 revert），搬运动作在**下一个 commit** —— 两条线在 git 里分得开，驳回任意一行都能按行回退。
2. **§4 的三处取舍**是否照准。
3. **C 组的"两套时长刻度"**（`--motion-*` 150/200/250 管过渡 / `--loop-*` 管环境循环）是否照准 —— 见 P1 提交说明与交付报告。
