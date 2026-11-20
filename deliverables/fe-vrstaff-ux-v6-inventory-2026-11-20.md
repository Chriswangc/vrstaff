# VRstaff 前端 UX-v6 · 阶段一 · 样式层清单（只读）

> 交付人：前端工程师　派单：技术总监　日期：2026-11-20
> 仓库 `C:\codePlace\VRstaff`　基线 `release/vrstaff-v2-2026-11-19` @ `ef152e8`（含基线 9229012 + 1 个文档提交），工作区干净。
> **本轮只做清单**：未改任何产品代码、未建分支、未提交、未跑测试、未启动浏览器、未跑 `npm run gen:tokens`。

---

## 0. 结论先行

1. **派单里的 `172` 可以复现**：`style={` 在 `frontend/src` 下 **`.tsx` 口径 = 172**（`src` 全量是 178，多出的 6 处在 `theme/cssVars.ts` 的注释和两个 `.css` 的注释里，不是真实站点）。
2. **派单里的 `56` 与 `116` 复现不了**，实测口径如下（每条都给命令）：
   - `cssVars`：**53**（`.tsx` 真实站点）。`src` 全量含注释 = 55；`cssVars(` 全部出现 = 59。
   - **模块级样式对象引用 = 114**（`styles.xxx` 70 + `const xxxStyle` 44）。若把 3 处函数内 `merged` 也算进去 = 117。
3. **`style={styles.xxx}` 这 70 处 100% 是静态声明**（0 处运行时值）—— 全部可以搬进样式层；模块级 `const xxxStyle` 44 处里只有 **3 条叶子**是运行时值（要走 `cssVars`）。
4. **派单对 `app.css` 的描述与现状不符**：`app.css` 117 个唯一类名里，**codemod 风格名只有 5 条**（b 类 1 + c 类 4），其余 112 条已是 `fe-*` 语义名。真正的乱码集中在 `chat.css / employees.css / knowledge.css / workforce.css / admin.css`（全站 codemod 风格名 **369** 条，其中 a 类 32、b 类 30、c 类 307）。
5. 派单说"app.css 655 行、600 多条乱码"——本次实测 `app.css` 实际行数 718、唯一类名 117。**"600 多条"这个量级在 app.css 里不存在**；建议阶段二把 B 组范围从"app.css"扩到"全站 369 条"，否则改完 app.css 仍然是满仓库乱码。

---

## 1. 三个数的复核（派单给：172 / 56 / 116）

| 口径 | 命令 | 结果 |
|---|---|---|
| `style={` 全量（src 全目录，含注释） | `git grep -o "style={" -- frontend/src` | **178** |
| `style={` 仅 `.tsx`（真实站点） | `git grep -o "style={" -- "frontend/src/**/*.tsx"` | **172** ✅ 复现派单的 172 |
| 非 `.tsx` 的 6 处命中 | `theme/cssVars.ts` 4 处（3 处 `style={{` 注释 + 1 处 `style={cssVars(...)}` 文档示例）、`styles/office.css` 1 处、`styles/shell.css` 1 处 | 注释文本，非站点 |
| `style={cssVars(` 全量 | `git grep -o "style={cssVars(" -- frontend/src` | 55（其中 2 处在 `cssVars.ts` 注释里） |
| `style={cssVars(` 仅 `.tsx` | 脚本统计 | **53** ← 派单写 56，差 3 |
| `cssVars(` 全部出现（含 `const merged = {...cssVars()}`、函数定义、注释） | `git grep -o "cssVars(" -- frontend/src` | 59 |
| `style={styles.` 仅 `.tsx` | 脚本统计 | **70** |
| `style={constXxxStyle}` 仅 `.tsx` | 脚本统计 | **44** |
| **模块级样式对象引用合计** | 70 + 44 | **114** ← 派单写 116，差 2 |
| 含 3 处函数内 `merged` | 114 + 3 | 117 |

**结论**：派单的 172 是「`.tsx` 口径的真实站点数」，可复现；56 与 116 应是把两种口径混着数了（`cssVars` 用了含注释的全量口径，`styles` 用了含 `merged` 的口径）。**建议阶段二统一按 `.tsx` 真实站点口径记账**，否则改前/改后数字不可比。

---

## 2. 清单①：`style={styles.xxx}` 模块级样式对象站点清单

### 2.1 口径与判据

- **站点**：`frontend/src` 下 `.tsx` 文件里 `style={` 这个 JSX 属性出现的次数（跨行写法算一次），共 **172**。
- **形态分类**（脚本判定，非人眼）：
  | 形态 | 数量 | 含义 |
  |---|---|---|
  | `cssVars(...)` | 53 | 运行时值，已在正确通道 |
  | `styles.xxx` | 70 | 模块级样式对象（映射表形态） |
  | `const xxxStyle` | 44 | 模块级样式对象（扁平 CSSProperties 形态） |
  | `merged` | 3 | 函数内局部合并对象（CodePane / SemanticTag / StatusDot） |
  | 对象字面量 | 1 | `DashboardView.tsx` 的 `{ stroke, lineWidth }` |
  | 条件表达式 | 1 | `pages/DagCanvas.tsx` 的 `fit.w > 0 ? ({...}) : ...` |
- **静态 / 运行时判据**（词法级判定，可复跑）：
  - **静态声明** = 声明值是**字面量**：数字 / 字符串字面量（含 `'var(--token)'`）/ 无插值模板 / 纯字面量对象（递归判定）。
  - **运行时值** = 其它一切：标识符、函数调用、成员访问（`COLORS.primary`）、条件表达式、数组下标、带插值的模板。
- **两种对象形态**（脚本按"值的形状"自动区分，不是靠命名猜）：
  - **map 形态**：`const styles = { metricLabel: { fontSize, color }, ... }` —— 键是语义名，值是 CSSProperties 对象 ⇒ 站点是 `style={styles.metricLabel}`。
  - **flat 形态**：`const containerStyle: React.CSSProperties = { ... }` —— 键直接是 CSS 属性 ⇒ 站点是 `style={containerStyle}`。

### 2.2 按文件分组的站点表

| 文件 | `style={` 站点 | cssVars | `styles.xxx` | `const xxxStyle` | 模块级对象声明条数 | 静态/运行时 |
|---|---|---|---|---|---|---|
| ChatWindow.tsx | 4 | 4 | 0 | 0 | — | — |
| CitationQualityPanel.tsx | 10 | 0 | 10 | 0 | 5 键 / 19 声明 | 19/0 |
| CodePane.tsx | 1 | 0 | 0 | 0 | — | — |
| DashboardView.tsx | 19 | 0 | 18 | 0 | 8 键 / 30 声明 | 30/0 |
| DocumentManager.tsx | 12 | 2 | 10 | 0 | 10 键 / 30 声明 | 30/0 |
| DocumentPreview.tsx | 10 | 0 | 10 | 0 | 7 键 / 38 声明 | 38/0 |
| EmployeeActivityBar.tsx | 1 | 1 | 0 | 0 | — | — |
| EmployeeAvatar.tsx | 1 | 1 | 0 | 0 | — | — |
| EmployeesRoster.tsx | 1 | 1 | 0 | 0 | — | — |
| EmployeeStatusChip.tsx | 1 | 1 | 0 | 0 | — | — |
| EmployeeWorkspace.tsx | 4 | 4 | 0 | 0 | — | — |
| FetchNotice.tsx | 2 | 2 | 0 | 0 | — | — |
| GraphView.tsx | 16 | 4 | 12 | 0 | 12 键 / 70 声明 | 70/0 |
| LlmCostPanel.tsx | 10 | 0 | 10 | 0 | 4 键 / 15 声明 | 15/0 |
| OfficeDesk.tsx | 1 | 1 | 0 | 0 | — | — |
| OfficeEmployeeDrawer.tsx | 5 | 5 | 0 | 0 | — | — |
| pages/DagCanvas.tsx | 2 | 1 | 0 | 0 | — | — |
| pages/ObservabilityPage.tsx | 1 | 1 | 0 | 0 | — | — |
| RetrievalConfigDrawer.tsx | 1 | 1 | 0 | 0 | — | — |
| SemanticTag.tsx | 1 | 0 | 0 | 0 | — | — |
| Sidebar.tsx | 1 | 1 | 0 | 0 | — | — |
| StatusDot.tsx | 1 | 0 | 0 | 0 | — | — |
| ThinkingProcess.tsx | 58 | 14 | 0 | 44 | 17 个对象 / 76 声明 | 73/3 |
| TraceRail.tsx | 4 | 4 | 0 | 0 | — | — |
| TraceRunDrawer.tsx | 1 | 1 | 0 | 0 | — | — |
| TransferHandoff.tsx | 3 | 3 | 0 | 0 | — | — |
| VirtualOffice.tsx | 1 | 1 | 0 | 0 | — | — |
| **合计（27 个文件）** | **172** | **53** | **70** | **44** | **23 个对象 / 46 语义键 + 76 声明 / 合计 278 条声明** | **275/3** |

### 2.3 模块级样式对象逐个清单（23 个被 `style={}` 引用的）

**map 形态（6 个）—— 键是语义名，值是 CSSProperties**

| 文件:行 | 对象 | 语义键（= 站点） | 叶子声明 | 静态/运行时 | 需映射 token 的字面量 |
|---|---|---|---|---|---|
| CitationQualityPanel.tsx:167 | `styles` | cardExtra / metricLabel / metricValue / metricSub / note | 19 | 19/0 | 6 |
| DashboardView.tsx:620 | `styles` | page / center / header / title / subtitle / kpiTitle / cardExtra / subTitle | 30 | 30/0 | 7 |
| DocumentManager.tsx:429 | `styles` | container / inner / title / subtitle / dragger / dropZoneContent / dropIcon / dropText / dropHint / processingTip | 30 | 30/0 | 4 |
| DocumentPreview.tsx:195 | `styles` | body / center / loadingText / errorBox / frame / scrollArea / pre | 38 | 38/0 | 7 |
| GraphView.tsx:551 | `styles` | layout / toolbar / stats / canvasWrap / loadingOverlay / center / canvas / legend / legendTitle / attrRow / attrKey / neighborRow | 70 | 70/0 | 8 |
| LlmCostPanel.tsx:289 | `styles` | cardExtra / metricLabel / metricValue / note | 15 | 15/0 | 4 |

**flat 形态（17 个，全在 ThinkingProcess.tsx）**

| 文件:行 | 对象 | 声明条数 | 静态/运行时 | 引用站点数 |
|---|---|---|---|---|
| 858 | `containerStyle` | 3 | 3/0 | 7 |
| 864 | `headerStyle` | 8 | 8/0 | 7 |
| 877 | `subHeaderStyle` | 4 | 4/0 | 2 |
| 884 | `stepRowStyle` | 6 | 6/0 | 1 |
| 893 | `stepBlockStyle` | 1 | 1/0 | 1 |
| 897 | `stepIndexStyle` | 3 | 3/0 | 1 |
| 903 | `miniTagStyle` | 4 | 4/0 | 4 |
| 910 | `stepDescStyle` | 3 | 3/0 | 2 |
| 916 | `detailBoxStyle` | 8 | 7/**1** | 9 |
| 928 | `detailRowStyle` | 5 | 5/0 | 1 |
| 936 | `detailKeyStyle` | 3 | 3/0 | 3 |
| 942 | `detailValStyle` | 2 | 2/0 | 1 |
| 947 | `probRowStyle` | 4 | 4/0 | 1 |
| 959 | `probTrackStyle` | 5 | 5/0 | 1 |
| 973 | `probValueStyle` | 3 | 3/0 | 1 |
| 979 | `probHintStyle` | 4 | 4/0 | 1 |
| 986 | `streamingBoxStyle` | 10 | 8/**2** | 1 |

**全部 3 条运行时值叶子（这 3 条必须留在 JS 侧，走 `cssVars`）**

| 文件 | 对象.键 | 值 |
|---|---|---|
| ThinkingProcess.tsx | `detailBoxStyle.borderLeft` | `` `2px solid ${COLORS.primary}` `` |
| ThinkingProcess.tsx | `streamingBoxStyle.background` | `COLORS.subtle` |
| ThinkingProcess.tsx | `streamingBoxStyle.border` | `` `1px dashed ${COLORS.border}` `` |

### 2.4 静态声明里的 token 欠账（搬进样式层前必须先解决）

275 条静态叶子中：

- **112 条已经引用 `var(--token)`** ⇒ 可直接搬。
- **36 条含字面量**，搬进样式层前必须映射到 token，否则违反"样式层不许留字号/时长/行高字面量"：

| 类型 | 条数 | 分布 |
|---|---|---|
| 间距/尺寸字面量 | 23 | 6 个 `styles` 映射表内 |
| font-weight 字面量 | 8 | 同上 |
| line-height 字面量 | 4 | 同上 |
| font-size 字面量 | 1 | 同上 |

⇒ 这 36 条**全部集中在 6 个 map 形态对象里**，`ThinkingProcess` 的 17 个 flat 对象已经全 token 化。

### 2.5 不在 `style={}` 通道的模块级样式对象（8 个，建议一并收编）

这些对象也带内联样式，但走的是**消息渲染库的 `styles` prop**，不是 `style={}`，所以上一批的 codemod 没抓到、这批的 `style={}` 口径也数不到：

| 文件 | 对象 | 形态 | 说明 |
|---|---|---|---|
| ChatWindow.tsx | `AI_CONTENT_STYLE` | flat 3 条 | 传给 `styles: { content: AI_CONTENT_STYLE }` |
| ChatWindow.tsx | `USER_CONTENT_STYLE` | flat 9 条 | 同上 |
| ChatWindow.tsx | `USER_EDITING_CONTENT_STYLE` | flat 2 条 | 展开自 `USER_CONTENT_STYLE` |
| ChatWindow.tsx | `BUBBLE_ROLES` | map | 非样式（角色配置），**不改** |
| ThinkingProcess.tsx | `CHAIN_CONTENT_STYLE` | flat 4 条 | 传给 `styles={{ itemContent: ... }}` |
| ThinkingProcess.tsx | `probLabelStyle` | flat 2 条 | **定义了但无人引用（死对象）** |
| ThinkingProcess.tsx | `probFillStyle` | flat 3 条 | **定义了但无人引用（死对象）** |
| ThinkingProcess.tsx | `MODE_META` | map | 非样式（模式配置），**不改** |

⇒ 建议阶段二把前 3 + `CHAIN_CONTENT_STYLE` 一并收编（4 个，共 18 条声明），`probLabelStyle` / `probFillStyle` 直接删（死代码），两个配置表不动。

### 2.6 编码阶段建议（按形态给搬法，尚未实施）

1. **map 形态（6 个对象 / 46 个语义键 / 202 条声明）**：每个语义键 ⇒ 一条类名，规则体写死，组件改成 `className="..."`。
   - 类名建议沿用"元素角色"命名，如 `styles.metricLabel` ⇒ `.dash-metric-label`。
   - 搬之前先把 §2.4 的 36 条字面量映射成 token（`fontSize: 14` ⇒ `var(--text-sm)`），映射表要跟 `tokens.css` 一起走 `npm run gen:tokens` 管线。
2. **flat 形态（17 个对象 / 76 条声明）**：一个对象一条类名即可（对象本身就是一组声明），如 `containerStyle` ⇒ `.tp-process-container`。`detailBoxStyle` / `streamingBoxStyle` 的 3 条运行时叶子留在 JS，改用 `cssVars` 送 `--fe-*`。
3. **豁免清单（阶段二要登记的）**：
   - 3 处 `merged`（CodePane / SemanticTag / StatusDot）：对象是"静态 + 运行时"合并，保留 JS 合并逻辑，但**静态那半**应落成类名。
   - 1 处对象字面量（DashboardView 的 stroke/lineWidth）：这是 antd 图表配置，直接删样式属性或走 `cssVars`。
   - 1 处条件表达式（DagCanvas 的 `--dag-fit-w`）：运行时尺寸，保留 `cssVars`。

---

### 2.7 顺带发现：样式层的字面量盘点（只读，供 C 组定范围）

派单 C 组只列了 3 处行高不合规（`office.css` 1.6 / `knowledge.css` 1.6 / `tokens.css` `.markdown-body` 1.65）。**按 TEAM.md §3-2（正文 1.5 / 标题 1.3）全量扫，样式层不合规行高有 17 处**：

| 值 | 处数 | 位置 |
|---|---|---|
| `1.6` | 5 | `office.css`、`views/employees.css`（3 处）、`views/knowledge.css` |
| `1.4` | 3 | `office.css`、`views/chat.css`、`views/knowledge.css` |
| `1` | 3 | `shell.css`、`tokens.css`、`views/admin.css` |
| `1.65` | 1 | `tokens.css`（`.markdown-body`） |
| `1.7` | 1 | `views/admin.css` |
| `1.9` | 1 | `views/chat.css` |
| `16px` / `14px` | 2 | `views/app.css`（`.fe-tag-cap` / `.fe-tag-user` 的定高 chip） |
| `20` | 1 | `views/employees.css` |
| `1.5` | 3 | `views/workforce.css` ✅ 合规 |

同时扫到（**超出 C 组范围，只报不改**）：

- **字号**：样式层只剩 1 处字面量 `font-size: 0.875em`（`tokens.css`）⇒ 字号阶梯基本已 token 化 ✅。
- **动效时长**：`tokens.css` 里还有 17 条 `animation` 用了秒/毫秒字面量（`1.4s` / `2.4s` / `2.2s` / `1.8s` / `1.1s` / `2.6s` / `1.3s` / `1.6s` / `140ms` / `280ms` / `560ms` / `40ms` / `80ms` / `120ms` 等），对应 `skeleton-shimmer` / `breathe` / `avatar-pulse` / `office-*` 等**装饰动画**。TEAM.md §3-6 的刻度是 150/200/250ms 且"只做状态过渡不做装饰动画" ⇒ 这批是比 C 组更大的一块，**需要技术总监定要不要在这批里一起收**。
- `border-radius: 50`（50%，10 处）是圆形头像/状态点，不是"默认圆角"问题，不计入红线。

---

## 3. 清单②：`styles/views/app.css` 类名 → 语义名映射草案

### 3.1 判定方法（机械判据，可复跑）

类名形态来自 `scripts/dev/codemod_inline_styles.mjs` 的 `styleSlug()`：

```
slug = 声明逐条 `${缩写}-${值slug}` 用 '-' 连接
若 slug.length > 56 ⇒ 截成前 48 位 + '-' + hash(6 位 base36)   // 长度恰好 55
```

本清单**直接复用 codemod 自己的 `PROP_ABBR` / `VALUE_WORDS` / `valueSlug` / `hash`**（从 codemod 源文件里抽取，不另写一套），因此判定口径与生成端一致。三类的机械判据：

| 类别 | 判据 |
|---|---|
| **a) 机器快照名** | slug 段长度**恰好 55**且形如 `<48 位>-<6 位哈希>`（哈希表 = codemod 的 `hash()` 输出）。 |
| **b) 名实不符** | 规则体与类名**双向对账**后至少一项不成立：<br>① **规则体 → 名字**：每条声明按 codemod 规则算出应有的 token（`abbr-值slug`，数字字面量同时试 `12` 与 `12px` 两种写法），名字里找不到 ⇒ 不符；<br>② **名字 → 规则体**：名字里解码出的属性在规则体里没有 ⇒ 不符。 |
| **c) 其它 codemod 风格名** | 有 `base--slug` 结构、slug 能解成 (缩写, 值) 对，但双向对账**一致**。 |
| （不在范围）| 无 `base--slug` 结构，或 slug 解不出 (缩写, 值) 对 ⇒ 已是**人写的语义名**（含 `side-panel--embedded` 这类带 `--` 的语义名，共 10 条，不在改名范围）。 |

解析时先剥注释（保留换行以保住行号），否则注释里提到的类名会被当成选择器 —— `knowledge.css` 里有一段讲"已删除的死规则"的注释，正文里点名了 3 个类名，不剥注释会误判成名实不符。

### 3.2 `app.css` 现状

`src/styles/views/app.css`：实际 **718 行**，**117 个唯一类名**，其中 codemod 风格名 **5 条**（a 类 0、b 类 1、c 类 4），其余 112 条已是 `fe-*` / `ant-*` 语义名。

### 3.3 `app.css` 映射表（5 条，全部要改）

| # | 旧类名 | 类别 | 规则体 | 用在哪 | **新语义名** | 取名依据 |
|---|---|---|---|---|---|---|
| 1 | `app-block--d-flex-jc-center-pt-120` | c | `display:flex; justify-content:center; padding-top:120px` | `App.tsx:66` 首屏加载态容器 | `app-loading-stage` | 这是"**加载骨架所在的居中舞台**"，不是"一个 flex 盒子" |
| 2 | `skeleton--w-160-h-16-br-4` | **b** | `width:160px; height:16px; border-radius:var(--radius-sm)` | `App.tsx:67` 骨架条 | `app-skeleton-bar` | 这是"**首屏骨架条的占位横条**"。⚠️ 名实不符：名字写 `br-4`（4px），规则体是 `var(--radius-sm)` ⇒ 改名时要顺带确认圆角取哪个 |
| 3 | `app-block-ai--d-flex-ai-center-jc-center-h-full` | c | `display:flex; align-items:center; justify-content:center; height:100%` | `App.tsx:314` AI 生成中容器 | `app-ai-pending-stage` | 这是"**AI 回答生成中的全高等待区**" |
| 4 | `app-text--c-secondary` | c | `color:var(--text-secondary)` | `App.tsx:317` 说明文字 | `app-secondary-text` | 这是"**次要说明文字**"（不是"一个灰盒子"） |
| 5 | `app-box--c-brand-text-ml-4-cur-pointer` | c | `color:var(--brand-text); margin-left:4px; cursor:pointer` | `App.tsx:321` 可点击提示 | `app-brand-link` | 这是"**品牌色可点击链接**"（不是"一个盒子"） |

**顺带要处理的孤儿基础类名**：`app-block` / `app-text` / `app-box` / `app-block-ai` 这 4 个基础类在样式层**没有任何规则**（`git grep "^\.app-block\s*[{,]"` 无命中）⇒ 改完名按 P2-1 脚本的做法把它们从 `className` 里摘掉；`.skeleton` 在 `tokens.css:458/589` 有规则（动画），**保留**。

### 3.4 全站分布（供阶段二定范围）

样式层 9 个 CSS 文件、**772 个唯一类名**：

| 文件 | 唯一类名 | a 机器快照 | b 名实不符 | c 其它 codemod 风格 | 已是语义名 |
|---|---|---|---|---|---|
| styles/office.css | 83 | 0 | 0 | 0 | 83 |
| styles/shell.css | 46 | 1 | 0 | 0 | 45 |
| styles/tokens.css | 81 | 0 | 0 | 0 | 81 |
| styles/views/admin.css | 55 | 6 | 1 | 43 | 5 |
| styles/views/app.css | 117 | 0 | 1 | 4 | 112 |
| styles/views/chat.css | 114 | 5 | 5 | 79 | 25 |
| styles/views/employees.css | 123 | 14 | 5 | 88 | 16 |
| styles/views/knowledge.css | 53 | 1 | 11 | 34 | 7 |
| styles/views/workforce.css | 100 | 5 | 7 | 59 | 29 |
| **合计** | **772** | **32** | **30** | **307** | **403** |

⇒ codemod 风格名合计 **369 条**（32 + 30 + 307）。**只改 app.css 的 5 条 = 改掉全站乱码的 1.4%**。

### 3.5 优先改名对象（a + b 共 62 条）与语义名草案

沿用 P2-1 的取名风格：**说清"这是什么元素"，不是"它长什么样"**；同一视图内用视图前缀（`chat-` / `employees-` / `knowledge-` / `workforce-` / `admin-` / `app-`）避免跨视图撞名。

**a) 机器快照名 32 条**

| 旧名 | 新语义名 | 依据（元素角色） |
|---|---|---|
| `brand-block--d-inline-flex-ai-center-jc-center-w-64-h-64-br-r-1u4e1e` | `brand-mark-box` | 64×64 居中的品牌标识方块 |
| `code-block--d-flex-fd-col-mh-0-bg-code-bg-bd-1px-solid-var-c-1djqe5` | `admin-code-panel` | 代码块的纵向面板容器 |
| `code-block-ai--d-flex-ai-center-g-space-2-p-6px-12px-bdb-1px-so-z1x52e` | `admin-code-ai-row` | 代码块里的 AI 生成行 |
| `code-block-m--m-0-p-10px-12px-ov-auto-ff-font-mono-fs-12-lh-1d-ihjg7p` | `admin-code-body` | 代码块正文（等宽、可滚动） |
| `err-box--m-space-6-p-space-6-bg-bg-canvas-bd-1px-solid-va-lf5kq4` | `admin-error-panel` | 危险边���的错误面板 |
| `err-box-p--p-6px-12px-bd-1px-solid-var-border-default-bg-bg-1x7rys` | `admin-error-notice` | 错误说明条（弱边框版） |
| `login-box--w-380-p-40px-32px-bg-bg-canvas-bd-1px-solid-var--1pye1k` | `admin-login-card` | 登录卡片 |
| `eab-block--d-flex-fd-col-g-space-2-p-space-3-mb-space-3-bg--bi0088` | `chat-employee-activity-panel` | 员工活动栏面板 |
| `eab-row-ff-2--ff-font-mono-c-secondary-ov-hidden-tov-ellipsis--guf1rf` | `chat-employee-activity-meta` | 活动栏里的等宽省略行 |
| `side-block-p--p-12px-12px-8px-bdb-1px-solid-var-border-subtle--1yhvku` | `chat-side-section` | 侧栏里的分段块 |
| `rail-block-d--d-flex-ai-center-g-8-mh-24-cur-pointer-us-none-b-125hxl` | `chat-rail-item` | 右侧轨道的可点击条目 |
| `handoff-box--m-12px-0-4px-p-14px-16px-br-radius-xl-tr-backgro-9x5l8s` | `chat-handoff-card` | 交接（handoff）卡片 |
| `chief-box--m-0-0-var-space-3-ff-font-display-fs-base-fw-600-1v590c` | `employees-chief-section-title` | 主管区分组标题 |
| `chief-box-m--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws` | `employees-chief-heading` | 主管区主标题 |
| `roster-box-m-2--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws` | `employees-roster-heading` | 花名册主标题 |
| `chief-box-p--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg` | `employees-chief-panel` | 主管区的带边框面板 |
| `stagger-in--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg` | `employees-stagger-panel` | 交错入场动画的面板 |
| `panel-hover--d-flex-ai-center-g-space-3-p-var-space-3-var-spa-xuoh65` | `employees-card-row` | 可悬停的卡片行 |
| `panel-hover--d-flex-ai-baseline-jc-between-g-space-2-p-var-sp-1py7d9` | `employees-card-head` | 可悬停卡片的表头行 |
| `roster-box-fs--fs-xs-bd-1px-solid-var-border-subtle-br-radius-s-1ezc79` | `employees-roster-chip` | 花名册里的能力标签 |
| `chip-block--d-inline-flex-ai-center-g-6-h-20-p-0-8px-br-radi-b5y03w` | `employees-status-chip` | 忙/闲状态 chip |
| `ws-block-p--p-var-space-5-var-space-6-bdb-1px-solid-var-bord-tgrdcm` | `employees-workspace-section` | 工作区的分段块 |
| `ws-box--m-0-ff-font-display-fs-xl-fw-600-ls-0d02em-c-pri-14pfy3` | `employees-workspace-heading` | 工作区标题 |
| `ws-block-fs--fs-sm-c-muted-mt-space-1-ov-hidden-tov-ellipsis--47enkp` | `employees-workspace-subtitle` | 工作区副标题（省略号） |
| `ws-block-w--w-full-d-flex-ai-center-jc-between-g-12-p-12-bg--1g9ap9` | `employees-workspace-toolbar` | 工作区顶部的左右对齐工具条 |
| `oed-block--d-flex-ai-center-g-12-pb-space-3-mb-space-3-bdb--f3si80` | `employees-oed-section-head` | OED 分区的分隔头 |
| `rcfg-block-d--d-inline-flex-ai-center-g-6-fs-xs-c-secondary-fw-5vc9ut` | `knowledge-retrieval-config-row` | 检索配置的一行 |
| `dash-row--fx-1-c-primary-fs-base-ov-hidden-tov-ellipsis-ws-nowrap` | `workforce-dashboard-row` | 仪表盘上的一行 |
| `dag-block--d-flex-fd-col-h-full-mh-0-p-space-4-bg-bg-canvas-thoctv` | `workforce-dag-canvas` | DAG 画布容器 |
| `orch-block-fx-2--fx-1-mw-0-d-flex-fd-col-bg-bg-canvas-bd-1px-soli-17cm1n` | `workforce-orchestration-body` | 编排主区（可伸展纵向） |
| `orch-block-ai-3--d-flex-ai-center-g-10-p-8px-12px-bdb-1px-solid-v-t8wixc` | `workforce-orchestration-section-head` | 编排里的分段头 |
| `trd-box-mb--mb-12-p-8px-12px-br-6-bg-bg-hover-bd-1px-solid-v-1qzoz0` | `workforce-trace-drawer-block` | trace 抽屉里的信息块 |

**b) 名实不符 30 条**（改名时必须同时修声明）

| 旧名 | 类别/成因 | 新语义名 | 不符点 |
|---|---|---|---|
| `usrm-text-c--c-muted-fs-12` | b · 值被换成 token | `admin-user-hint` | `fs-12` vs 规则体 `font-size:var(--text-xs)` |
| `skeleton--w-160-h-16-br-4`（app.css） | b · 值被换成 token | `app-skeleton-bar` | `br-4` vs `border-radius:var(--radius-sm)` |
| `chat-box-fw--fs-xs-fw-600-c-muted-ls-0d4-mb-6` | b · 值被换成 token | `chat-bubble-footnote` | `ls-0d4` vs `letter-spacing:0.4px` |
| `side-row-fx--fx-1-ov-auto` | b · 规则体多声明 | `chat-side-scroll-list` | 规则体多了 `min-height:0` |
| `tp-box-h--h-full-br-3-tr-width-d2s-ease` | b · 值被换成 token | `chat-progress-track` | `br-3` vs `var(--radius-xs)`；`tr-width-d2s-ease` vs `transition:width var(--motion-base) var(--ease-out-expo)` |
| `tp-box-ml--ml-6-c-muted-fs-11` | b · 值被换成 token | `chat-progress-caption` | `fs-11` vs `var(--text-xs)` |
| `tp-box-p--p-4px-0-fs-12` | b · 值被换成 token | `chat-progress-item` | `fs-12` vs `var(--text-sm)` |
| `chief-row--d-flex-fw-wrap-g-space-3` | b · **缩写表漂移** | `employees-chief-row` | 名字里 `fw` 当 flexWrap 用，现表里 `fw`=fontWeight ⇒ 名字会误导后人 |
| `chief-row-gtc--d-flex-fw-wrap-g-space-3` | b · 缩写表漂移 | `employees-chief-grid-row` | 同上 |
| `chief-row-item--fb-1-1-card-cols` | b · 双向不符 | `employees-card-cell` | 名字说 flexBasis，规则体是 `flex:1 1 calc(...)` + `min-width:0` |
| `chief-row-gtc-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-space-3` | b · 值被换成 token | `employees-card-grid` | `gtc-repeat-card-cols-minmax-0-1fr` vs `repeat(var(--card-cols), minmax(0,1fr))` |
| `roster-text--ff-font-display-fs-lg-fw-600-ls-0d01em-c-primary-lh-1d3` | b · 值被换成 token | `employees-roster-title` | `lh-1d3` vs `line-height:var(--leading-display)` |
| `docdetail-name--fs-md-c-primary` | b · 规则体多声明 | `knowledge-doc-name` | 规则体多 `font-weight/line-height/word-break` |
| `doc-row--d-flex-ai-center-jc-space-between-mb-8` | b · 值词表漂移 + 多声明 | `knowledge-doc-row` | `jc-space-between` 是旧词表写法（现行表映射成 `jc-between`）；规则体多 `gap:var(--space-3)` |
| `skeleton--w-60-h-16-br-4` | b · 值被换成 token | `knowledge-skeleton-line-sm` | `br-4` vs `var(--radius-sm)` |
| `skeleton--w-140-h-12-br-4-mb-12` | b · 值被换成 token | `knowledge-skeleton-line-md` | 同上 |
| `skeleton--w-220-h-12-br-4-mb-12` | b · 值被换成 token | `knowledge-skeleton-line-lg` | 同上 |
| `skeleton--w-180-h-12-br-4` | b · 值被换成 token | `knowledge-skeleton-line-md2` | 同上 |
| `skeleton--w-60pct-h-12-br-4-mb-10` | b · 值被换成 token | `knowledge-skeleton-line-60` | 同上 |
| `skeleton--w-90pct-h-12-br-4-mb-10` | b · 值被换成 token | `knowledge-skeleton-line-90` | 同上 |
| `skeleton--w-70pct-h-12-br-4` | b · 值被换成 token | `knowledge-skeleton-line-70` | 同上 |
| `docperm-text--c-muted-fs-12` | b · 值被换成 token | `knowledge-doc-permission-note` | `fs-12` vs `var(--text-xs)` |
| `rcfg-box-w--w-8-h-8-br-2-fs2-0` | b · 值被换成 token | `knowledge-retrieval-swatch` | `br-2` vs `var(--radius-xs)` |
| `dag-box--w-10-h-10-br-3-bg-node-fill-fs2-0` | b · 值被换成 token | `workforce-dag-node-dot` | `br-3` vs `var(--radius-xs)` |
| `stat-number--fs-20-fw-600` | b · 值被换成 token | `workforce-metric-value` | `fs-20` vs `var(--text-lg)` |
| `stat-number--fs-12` | b · 值被换成 token | `workforce-metric-value-sm` | `fs-12` vs `var(--text-xs)` |
| `obs-text--ff-font-mono-fs-12` | b · 值被换成 token | `workforce-obs-mono-cell` | `fs-12` vs `var(--text-xs)` |
| `orch-text-ff--ff-font-mono-fs-12` | b · 值被换成 token | `workforce-orch-mono-text` | `fs-12` vs `var(--text-xs)` |
| `orch-text-ff-2--ff-font-mono-fs-11-c-muted` | b · 值被换成 token | `workforce-orch-mono-caption` | `fs-11` vs `var(--text-xs)` |
| `wf-text-op--op-0d45-fs-12` | b · 值被换成 token | `workforce-muted-note` | `fs-12` vs `var(--text-sm)` |

### 3.6 不确定项（按派单要求点名，不猜）

1. **c 类 307 条**本轮只做了机械分类，**没逐条拟语义名**——307 条需要逐个看使用点的 DOM 结构才能命名，工作量与风险都在"看错元素角色"上。阶段二建议先做 §3.5 的 62 条（a+b，有优先依据），c 类按视图分批做，每批配一条改名脚本 + 全仓 0 残留守卫。
2. **"缩写表漂移"只有 2 条命中**（`chief-row` / `chief-row-gtc` 的 `fw`）。旧 codemod 的缩写表没有留档，脚本只能靠"同名缩写 + 同值"反推 ⇒ **这 2 条是确认的，其余历史漂移查不出来**。
3. **`skeleton--*` 这 9 条**（knowledge.css）名字里带了宽度（60/70/90/140/180/220/60pct/90pct），改名时是保留尺寸语义（`…-line-md`）还是并成一条 `knowledge-skeleton-line` + 宽度走内联，需设计/技术总监定。**本草案按"保留尺寸语义"给名，但这一条我不替设计拍板。**
4. **b 类里 4 条 `doc-*`**（`docdetail-name` / `doc-row` / `docperm-text` / `doc-text-c`）判定为"名实不符"的前提是规则体与名字**双向**对账；其中 `doc-text-c--fs-sm-c-secondary` 的规则体里出现了 `color:var(--danger)`，与名字里的 `c-secondary` 直接矛盾 ⇒ 判定可靠，但**要确认这是有意为之（错误态复用）还是历史手误**。

---

## 4. 脚本与复现

本轮所有数字都由脚本产出（无人工读文件），脚本在本机工作区，**未进仓库**（阶段一不改产品代码）：

| 脚本 | 绝对路径 | 作用 |
|---|---|---|
| `fe-ux-v6-inventory-styles.mjs` | `C:\Users\王海彬\.openmausbot\workspaces\fc0d02ec-2a66-4224-8f96-b48cd86016f5\dev-team\analysis\fe-ux-v6-inventory-styles.mjs` | 清单①：词法级扫 `style={}` 站点、解析模块级样式对象、判静态/运行时 |
| `fe-ux-v6-inventory-css.mjs` | 同目录 `analysis\fe-ux-v6-inventory-css.mjs` | 清单②：解析样式层 CSS（剥注释 + @块）、复用 codemod 的 slug 规则做 a/b/c 判定 |
| `fe-ux-v6-usage.mjs` | 同目录 `analysis\fe-ux-v6-usage.mjs` | 找类名在 TSX/单测/e2e 的使用点（带边界匹配与上下文） |
| `md-rows.mjs` | 同目录 `analysis\md-rows.mjs` | 把清单①结果渲染成 Markdown 表 |

复现命令：

```powershell
cd C:\codePlace\VRstaff
git grep -o "style={" -- "frontend/src/**/*.tsx"          # 172
git grep -o "style={cssVars(" -- frontend/src               # 55 (含 2 处注释)
git grep -o "style={styles\." -- frontend/src               # 70
cd analysis
node fe-ux-v6-inventory-styles.mjs C:\codePlace\VRstaff\frontend inv.json
node fe-ux-v6-inventory-css.mjs    C:\codePlace\VRstaff\frontend css.json
node fe-ux-v6-usage.mjs             C:\codePlace\VRstaff\frontend css.json usage.json
```

⇒ 阶段二编码前，请把前 3 个脚本迁进 `frontend/scripts/dev/`（带 `fe-` 前缀）并随编码提交，这样清单可复跑、守卫可复用。

---

## 5. 交付四要素（TEAM.md §3 交付 1）

### 改了什么

- **产品代码：0 改动**。本轮只产出清单。
- 仓库内新增 1 个文件（未提交）：`deliverables/fe-vrstaff-ux-v6-inventory-2026-11-20.md`（本文件）。
- 同名副本另存于 `dev-team/fe-vrstaff-ux-v6-inventory-2026-11-20.md`（TEAM.md §5 的目录约定）。
- 4 个只读分析脚本放在 `dev-team/analysis/`（`fe-ux-v6-inventory-styles.mjs` / `fe-ux-v6-inventory-css.mjs` / `fe-ux-v6-usage.mjs` / `fe-ux-v6-literal-scan.mjs` + `md-rows.mjs`），**未进仓库**，阶段二编码前应迁进 `frontend/scripts/dev/` 并随编码提交。

### 怎么验证（命令 + 输出）

本轮没有代码改动，因此**没有可跑的测试**；验证方式是"清单数字可复跑"：

```powershell
cd C:\codePlace\VRstaff
git grep -o "style={" -- "frontend/src/**/*.tsx"     # 172  ✅ 与派单一致
git grep -o "style={cssVars(" -- frontend/src          # 55   (含 2 处注释 ⇒ .tsx 真实 53)
git grep -o "style={styles\." -- frontend/src          # 70
cd dev-team\analysis
node fe-ux-v6-inventory-styles.mjs C:\codePlace\VRstaff\frontend inv.json
#   totals  {"styleAttr":172,"cssVars":53,"stylesDot":70,"constStyle":44,"merged":3,"inlineObj":1,"other":1}
#   summary {"siteTotal":172,"objectsTotal":23,"leafTotal":278,"leafStatic":275,"leafRuntime":3}
node fe-ux-v6-inventory-css.mjs C:\codePlace\VRstaff\frontend css.json
#   totals  {"uniqueClasses":772,"a_machineSnapshot":32,"b_nameMismatch":30,"c_otherCodemod":307,"notCodemod":403}
```

### 影响面

- 本轮**零运行时影响**（未改代码、未改样式、未改测试）。
- 阶段二若按本清单执行，影响面 = 27 个 TSX 文件（样式对象收编）+ 9 个 CSS 文件（类名改名）+ 4 个 TSX/单测/e2e 引用点（`frontend/tests/snapshotClassRename.test.ts` 等守卫）。
- 已知连带风险：类名改名会牵动**单测与 e2e 选择器**（上一批 P2-1 已经踩过"e2e 写的是基础类前缀而不是完整旧名 ⇒ 旧名 0 残留守卫绿灯但 e2e 红"这个坑，本轮清单里 `app-block` / `app-text` / `app-box` / `app-block-ai` 4 个孤儿基础类正是同一类问题）。

### 回滚方式

删掉本文件即可（无代码改动）。仓库其余部分与基线 `ef152e8` 一致。

### 已知风险

1. **派单的 56 / 116 两个数复现不了**，阶段二记账口径需要技术总监拍板（§1）。
2. **派单说 app.css 有 600 多条乱码，实际只有 5 条**；若阶段二仍只改 app.css，改完仍是"半仓库乱码 + 半仓库语义名"并存的状态（与派单 §B 的验收口径"改完仓库里不应再有…并存"直接冲突）。
3. **c 类 307 条的语义名本轮没做**（§3.6-1），是阶段二最大的工作量与返工风险点。
4. `skeleton--*` 9 条的命名取舍（保留尺寸语义 vs 合并 + 内联宽度）需要设计裁定（§3.6-3）。
5. 36 条 token 字面量的映射目标未确定（§2.4）。
6. **`tokens.css` 里 17 条装饰动画的秒/毫秒字面量**（§2.7）超出 C 组范围，不处理则"动效走 150/200/250ms 刻度"这条红线仍不过。

---

## 6. 本轮没做的 / 未验证的

| 项 | 状态 | 原因 |
|---|---|---|
| 未改任何产品代码 | 已确认 | 本轮只读分析；`git status` 在仓库里除本文件外无改动 |
| 未建分支、未提交 | 已确认 | 派单要求阶段一不动 Git；本文件是仓库内唯一新增文件（未提交） |
| 未跑测试、未跑 `tsc`、未跑 `gen:tokens` | 未执行 | 派单要求；且技术总监正在本机跑 Playwright 分片，避免抢内存 |
| 未启动浏览器、未截图 | 未执行 | 同上；D 组截图等放行 |
| c 类 307 条的语义名 | **未做** | 需逐条看使用点 DOM；见 §3.6-1 |
| `style={styles.xxx}` 的实际搬迁 | **未做** | 阶段二；本轮只出清单与判据 |
| 36 条 token 字面量的映射方案 | **未做** | 需与技术总监/界面设计师确认映射到哪个 token（`--text-sm` / `--space-3` 等） |
| 4 条 `skeleton--*` 的命名取舍 | **待裁定** | 见 §3.6-3 |
| 派单里的 56 / 116 两个数 | **未复现** | 口径不一致，见 §1；请技术总监确认阶段二按哪个口径记账 |

## 7. 回滚

本轮无代码改动，回滚 = 删除本文件（`deliverables/fe-vrstaff-ux-v6-inventory-2026-11-20.md`）。仓库工作区其余部分与基线 `ef152e8` 一致。
