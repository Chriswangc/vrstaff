# Ant Design X 规范对齐 · 前端样式重构 SPEC

> **为什么需要这份 SPEC？**
>
> 项目在 2026-09 已完成一轮 AntD X **组件迁移**（见 `specs/antd-x-migration-spec.md` v1.1），但**样式体系**从未对齐 Ant Design X 的设计规范（RICH 范式）。当前前端存在三类结构性问题：token 双份真相源（main.tsx 与 tokens.css 手工同步约 40 处）、同一语义多套色（意图色/任务状态/风险档各有 2 套编码）、以及规范明确要求但缺失的能力（思考细节默认收敛、代码复制按钮、失败/终止保留内容）。本 SPEC 规划一次**以规范为依据的样式重构**，并在用户确认下确立「X 组件优先」硬性原则：消息渲染迁回 `Bubble.List`、思考过程迁到 `ThoughtChain`、会话历史迁回 `Conversations`。
>
> **与旧迁移 SPEC 的关系**：旧 SPEC 管"组件换成什么"，本 SPEC 管"样式语言怎么统一 + 组件回迁"。两者不重叠的部分（XStream/XMarkdown/useXAgent 推迟项）维持旧 SPEC 结论不变。

---

## 一、背景与目标

### 1.1 需求原文

> 充分研究 https://ant-design-x.antgroup.com/docs/spec/introduce-cn 之后重构前端样式

### 1.2 用户已确认的决策（2026-10-06）

| 决策点 | 结论 |
|--------|------|
| 重构深度 | **最深档**：token 收口 + 语义色统一 + 规范对齐 + 细节修复，**且消息渲染迁移到 `Bubble.List`、思考过程迁移到 `ThoughtChain`** |
| TraceRail 默认态 | **流式进行中自动展开、回答完成后自动收起**为单行轨道，用户手动展开后不被自动覆盖 |
| 组件策略（2026-10-06 二次确认） | **规定使用 Ant Design X 组件**：AI 会话界面的构成单元一律用 `@ant-design/x` 组件（含会话历史侧栏回迁 `Conversations`），自建仅限登记白名单（§四.D0） |

### 1.3 目标

1. 设计 token 单一真相源：`tokens.css` 是唯一色值出处，main.tsx 变为派生方（消灭手工同步）
2. 同一语义只有一套色：意图色 / 任务状态色 / 风险档色各只有一个定义点
3. 规范四阶段（唤醒/表达/确认/反馈）在 UI 上逐条对齐，补齐缺失能力
4. 清扫全部样式不一致（裸 hex、antd 预设色混用、裸字号/间距、重复 SVG）
5. 消息渲染与思考过程回到 AntD X 组件外壳，自建行为零损失
6. 会话历史侧栏回迁 `Conversations` 组件；确立「X 组件优先」原则并配自建白名单与防回退守卫

### 1.4 非目标（有意不做，勿当成遗漏）

- **不动 SSE 数据链路**：`XStream`（stores/chat.ts:360 动态 import）、`streamBuffer` rAF 打字机缓冲、`chatSseReducer` 纯函数、controlled 钉底逻辑（距底 <60px 判定，ChatWindow.tsx:391-395）原样保留——Bubble.List 是纯渲染层，滚动容器仍是自己的
- **不动 ThinkingProcess 的 5 个 deprecated 演示 mode**（react/plan_solve/self_reflect/agentic_rag/multi_agent，文件头声明保留原因），只迁移生产使用的 `mode="static"`
- **TraceRail 拓扑轨道保持自建**：它是签名元素（AGENTS.md 明言），X 没有对应组件，不迁移
- **暗色单主题不变**（tokens.css 无 light 分支，守卫测试盯着）
  → ⚠️ **已被 v2.0 推翻**（2026-10-21，迁到浅色单主题）—— 见 §九。
- **Suggest / Actions / Attachments 不做**：`@ant-design/x@1.6.1` 不导出（旧 SPEC §八 已推迟到 v2）
- 后端零改动

---

## 二、规范依据（Ant Design X RICH 范式）

### 2.1 RICH 四要素

| 要素 | 含义 | 本项目对应 |
|------|------|-----------|
| **R**ole 角色 | AI 扮演身份，一致性/自然性/情感化 | 数字员工五岗位（duties 驱动身份，已有） |
| **I**ntention 意图 | 明确意图类型/提供意图预期/引导意图表达 | 意图分类 + Prompts 推荐词（已有） |
| **C**onversation 会话 | 信息充分真实（写明引用数据源）、清晰易懂、自然友好 | sources 引用溯源（已有，呈现方式待对齐） |
| **H**ybrid UI 混合界面 | 唤醒→表达→确认→反馈 四阶段资产 | **本 SPEC 的主要落点** |

### 2.2 有直接行动力的规则 → 本 SPEC 落点映射

| 规范规则（摘录） | 规范页面 | 本项目落点 | 现状差距 |
|------|------|------|------|
| 思考细节以「可展开/收起」呈现，**默认收敛**；耗时短仅展示当前思考状态 | 确认｜生成过程 | TraceRail 展开态 | 默认展开（2026-09-29 改回），信息过载 → D6 状态机 |
| 流式输出默认打字机；**响应快时直接展示完整内容** | 确认｜生成过程 | streamBuffer rAF 缓冲 | 已符合，不动 |
| 失败提示「醒目但不刺激」，给**重试**等后续操作 | 确认｜生成过程 | ChatWindow error 展示 | 待统一为横幅 + 重试按钮 |
| 生成终止后**保留已生成内容**，清晰提示当前状态 | 确认｜生成过程 | 停止生成路径 | 待补"已停止"状态提示 |
| 代码：等宽字体、**语法高亮、复制功能**、横向滚动 | 反馈｜结果展示 | markdown-body pre | 复制按钮缺失 |
| 长内容**默认展示预览**，折叠有明确提示 | 反馈｜结果展示 | AI 长回答 | 评估后可选，不在本期硬性范围 |
| **参考来源默认收起**，hover/点击查看 | 反馈｜结果展示 | SourcesPanel | 随 TraceRail 展开态出现，D6 收起后即收起 |
| 欢迎组件让用户**快速理解 AI 能做什么** | 唤醒 | Welcome + Prompts 空态 | 结构已符合；图标走 CDN 待本地化 |

### 2.3 规范页面清单（已抓取核对）

- 总览：`/docs/spec/introduce-cn`（RICH 范式出处）
- Role：`/docs/spec/role-design-cn`（+ authentic-consistent / smooth-natural / human-touch 三子页）
- Intention：`/docs/spec/intention-introduce-cn`（+ define-intention-type / provide-intention-expectation / guide-intention-expression）
- Conversation：`/docs/spec/conversation-design-cn`（+ start / follow-up / hint / confirm / error / end）
- Hybrid UI：`/docs/spec/hybrid-ui-design-cn`（+ wake-up-* / expression-* / confirm-generation-process / feedback-result-*）
- 本次重点实操页：`/docs/spec/confirm-generation-process-cn`、`/docs/spec/feedback-result-display-cn`

---

## 三、现状审计（证据级）

### 3.1 token 双份真相源

- `tokens.css:13-207` 的 `:root` 是设计系统唯一真相源（774 行文件，纪律严格：辉光预算/锐利预算/reduced-motion 全有守卫）
- `main.tsx:28-162` 的 `baseToken` + `components` 两张表**手工复制约 40 处 hex**（`colorPrimary: '#4C82D6'` ↔ `--brand`；`siderBg '#16161A'` ↔ `--bg-subtle`；Table `headerColor '#A8A8B0'` ↔ `--text-secondary`……）
- `darkOnlyTokens.test.ts:62-71` 把 main.tsx 列入裸 hex 白名单，理由原文："**刻意重复，改一处必须同步另一处**"，由 ：153-156 的 `colorPrimary` 同源断言盯着——即**双份是被守卫承认的既有决策**，本 SPEC 要把它升级成"单一真相源 + 生成派生"（D1）

### 3.2 同一语义多套色（3 组）

| 语义 | 编码 A | 编码 B | 后果 |
|------|--------|--------|------|
| 意图色 | `ThinkingProcess.tsx:131-138` `INTENT_COLOR`（antd 预设 blue/purple/orange/green/red） | `TraceRail.tsx:75-80` `INTENT_TINT`（硬编码 rgba） | 同一意图在两个面板颜色语言不同 |
| 任务状态 | `WorkforceView.tsx:289-297` Timeline 用 antd 预设 `'green'/'red'/'gold'/'blue'`；:107 `<Tag color={statusTone(s)}>` 把 `var()` 字符串塞给 antd Tag | `EmployeeWorkspace.tsx:379-381` 同一 Timeline 用 `statusTone()`；:305 用 `<span style={{color}}>` | 两页两套渲染机制；antd Tag 收 `var()` 会按"自定义色"处理（深色底+白字），浅色 token 上**白字压浅底可读性差** |
| 风险档 | `stores/workforce.ts:54-59` `RISK_LABELS[level].color`（antd 预设 default/blue/orange/red，消费于 `WorkforceView.tsx:55-61`） | `employeesTokens.ts:44-49` `RISK_TONE_BY_RISK`（CSS var，消费于 EmployeesRoster:126-137 / EmployeeWorkspace:135-143 / EmployeeActivityBar:144） | 两套风险色并存 |

### 3.3 被禁色值从守卫盲区溜过 ⚠️

`TraceRail.tsx:76` 写 `rgba(59, 130, 246, 0.10)`——这就是 `#3B82F6`（Tailwind blue-500，tokens.css:14-17 明文"刻意避开"，darkOnlyTokens.test.ts:78 禁的值）的 10% 透明形式。**守卫只扫 `#3B82F6` 字面量，rgba 三元组形式命中不了**——这是守卫缺口，Phase 6 要补。

### 3.4 其余不一致清单（文件:行号）

1. ChatWindow.tsx:720、:811 渐变 `rgba(10, 10, 10, 0)`——`--bg-app`(#0A0A0A) 的 RGB 手抄，两处
2. 品牌 SVG 三份复制：LeftNav.tsx:119-127、:143-152（折叠态）、LoginPage.tsx:87-96
3. 裸字号/间距（token 已定义却不用）：UserManager.tsx:150 `padding:24`、:161 `fontSize:13`；RoleManager.tsx:99 `fontSize:13`；TeamManager.tsx:70 `padding:24`；Sidebar.tsx:194 `fontSize:13`、:205 `fontSize:11`；WorkforceView.tsx:183 `padding:16`；DashboardView.tsx:164 `fontSize:28`
4. DashboardView 混用 antd 浅色调校预设色：:307 `'blue'/'cyan'/'default'`、:421 `'green'/'blue'/'red'`；图表 `theme="dark"` 写死（:73）+ 裸字号（styles 对象 ：482-530）
5. cssToken fallback 抄第二份：GraphView.tsx:56,64,127,137,145,303-304（`'#26262B'/'#1B2E4A'/'#D4D4D8'/'#9CBEF0'`）；employeesTokens.ts:37-40——与 tokens.css:126-147 `--node-*` 重复
6. ChatWindow.tsx:19 静态 `import { message } from 'antd'`（全站 48 处 message 调用里唯一不走 `AntApp.useApp()` 的）；Sidebar.tsx:135,150 静态 `Modal.confirm` + `zIndex:1100` 手动压层 hack
7. DocumentPreview.tsx:161-165 docx 预览注入亮色 hex——**保留不动**（守卫已登记豁免理由：作用对象是用户文档，不是产品界面）

### 3.5 规范要求但缺失的能力

| 能力 | 现状 |
|------|------|
| 代码块复制按钮 | markdown-body pre（tokens.css:324-331）无任何复制 UI |
| Welcome 图标本地化 | ChatWindow 空态（:661-678）icon 用 alipay CDN 图——与项目"离线可跑"原则冲突（字体都自托管了） |
| 失败/终止状态提示 | store 有 `error`/stop 链路，展示未按"保留内容 + 状态说明 + 重试"统一（实施时先核对现有 UI 再改） |
| XProvider 主题透传 | `main.tsx:174` `<XProvider>` 无 props——Welcome/Prompts/Sender 未继承 antd 暗色 token，靠零散 CSS 覆盖（如 `.ant-x-welcome`） |

### 3.6 与旧迁移 SPEC（v1.1）的对照

| 旧 SPEC 项 | 状态 | 本 SPEC 处理 |
|------|------|------|
| Phase 1/2：XMarkdown + XStream | ✅ 已完成且在用（ChatWindow:310 / chat.ts:360） | 保留，不动 |
| Phase 0/4a：死代码清理 + submitFeedback | ✅ 已完成 | 保留 |
| Bubble.List 迁移 | **曾完成，现已回退**（当前 ChatWindow 840 行全自绘消息渲染） | **本 SPEC Phase 4 回迁**（含回退原因考古，见 Phase 0） |
| ThoughtChain 迁移 | 同上回退（ThinkingProcess 自绘 StaticTimeline） | **本 SPEC Phase 4 回迁**（仅 static mode） |
| Conversations（Sidebar） | 曾用，已回退自绘（历史 bug：menu 回调 `item.key` 可能为 null → `DELETE /api/conversations/null`，旧 SPEC §1.4 有记录） | **本 SPEC Phase 4 回迁**，带 key 守卫修复 |
| Phase 3 useXAgent/useXChat、Phase 4b/4c/4d | 推迟 v2 | 维持推迟，不接手 |

> ⚠️ 历史教训：Bubble.List 在 9 月中迁移"完成"后又被整体回退，说明第一次迁移有未记录的踩坑。**本 SPEC 不假设"照旧 SPEC 代码抄回来就行"**——Phase 0 必须先考古。

---

## 四、设计决策

### D0 — X 组件优先原则（X-First，硬性规定）⭐

AI 会话界面的构成单元**一律优先使用 `@ant-design/x` 导出的组件**（Bubble / Bubble.List / ThoughtChain / Conversations / Sender / Welcome / Prompts / XMarkdown / XStream / XProvider）；只有 X 没有对应组件时才允许自建，且自建必须登记进下方白名单——**新条目必须写理由**，防止白名单退化成"这里我不想管"的垃圾桶（守卫测试注释文化的同款纪律）。

| 自建白名单 | 理由 |
|------|------|
| TraceRail 拓扑轨道 | X 无拓扑轨道组件；签名元素（AGENTS.md 明言） |
| EmployeeAvatar / EmployeeStatusChip | 领域拟人资产（手绘 SVG + 状态灯），X 无对应 |
| OfficeScene / OfficeRoom / OfficeDesk / OfficeDeskArt / OfficePerson | 领域场景资产（内联 SVG 绘制的房间与人物），X 无对应；且**不是 AI 会话界面构成单元**，D0 不适用（2026-10-23 虚拟办公室场景化，SPEC `office-scene-spec.md`） |
| SemanticTag | 基于 **antd Tag** 的受控封装（见 D3），承载设计系统语义色；X 无 Tag 类组件 |
| DispatchStrip / rail-pulse 等动画 | tokens.css 类，非组件 |
| Dashboard 图表（@ant-design/charts） | X 无图表组件 |
| 「新建对话」按钮等 Conversations 之外的外围件 | Conversations 只管列表本体 |

**可执行守卫**（Phase 6-3）：新增 `x-first.test.ts`，断言 ChatWindow / Sidebar / ThinkingProcess 分别 import `Bubble.List` / `Conversations` / `ThoughtChain`——历史上组件曾从"迁移完成"无声回退为自绘（§3.6），这条测试让再次回退必须显式改测试。

### D1 — token 单一真相源 = tokens.css + 代码生成派生层

**方案**：新建 `frontend/scripts/gen-tokens.mjs`，解析 `tokens.css` 的 `:root` 自定义属性（`--x: value;`），camelCase 化后生成 `src/theme/tokens.gen.ts`（`export const tokens = { brand: '#4C82D6', bgApp: '#0A0A0A', ... } as const`）。`main.tsx` 的两张表全部改读 `tokens.*`。`package.json` 增加 `gen:tokens` 并挂 `predev` / `prebuild`。

**备选方案对比**：

| 方案 | 否决/采纳理由 |
|------|------|
| (a) 运行时 `getComputedStyle` 读 CSS 变量喂 ConfigProvider | 否决：ConfigProvider 需要首次渲染前拿到值，CSS 加载时序存在边界情况；缺省 fallback 又变成第三份色值 |
| (b) TS 单一源 + 运行时注入 `:root` | 否决：tokens.css 失去自包含可读性；tokenContrast/darkOnlyTokens 两个守卫测试全要重写解析逻辑 |
| **(c) 生成式（采纳）** | tokens.css 仍是人类可读的真相源；两个守卫测试几乎不动（仍读 tokens.css）；唯一失败模式"生成物陈旧"用同步性测试拦截（Phase 6） |

**约束**：`tokens.gen.ts` 头部必须有 `// ⚠️ GENERATED FILE — DO NOT EDIT` 注释；它允许含裸 hex（生成物，值唯一出处是 tokens.css），darkOnlyTokens 白名单同步调整。

### D2 — 语义色统一模块 `src/theme/semantic.ts`

唯一允许出现语义色映射的地方，全部值经 `var(--*)` 或 `tokens.*` 引用，**禁止裸 hex / 裸 rgb 三元组**：

```ts
// 意图 → { color: 文字/图标色, tint: 弱色底 }（替换 INTENT_COLOR + INTENT_TINT）
export const INTENT_TONES: Record<IntentKey, { color: string; tint: string }>
// 任务状态 → token（替换 WorkforceView antd 预设 与 statusTone 双轨）
export const STATUS_TONES: Record<TaskStatus, string>
// 风险档 → token（合并 RISK_LABELS.color 与 RISK_TONE_BY_RISK）
export const RISK_TONES: Record<RiskLevel, string>
// 检索来源 → token（SourcesPanel 用）
export const SOURCE_TONES: Record<SourceKind, string>
```

弱色底（原 `rgba(59,130,246,0.10)` 一类）统一改 `color-mix(in srgb, var(--x) 10%, transparent)`——同时消灭被禁 RGB 三元组（§3.3）。

### D3 — `SemanticTag` 组件（基于 antd Tag 的受控封装）

修复"antd Tag 收 `var()` 色被当自定义色、白字压浅底"问题：**仍以 antd Tag 为基座**（不传 `color` prop，改传受控 `style`：软底色 + 同色系文字 + `--border-default` 发丝边），对比度天然安全（文字色即 token 本身，均已过 AA）。**禁止再出现向 antd Tag 的 `color` prop 塞 `var()` 字符串的用法**（`WorkforceView.tsx:107` 是现存反例，本次一并清除）。消费方：WorkforceView / EmployeeWorkspace / DashboardView / EmployeesRoster 的状态与风险标签；antd Timeline 的 `color` prop 直接传 STATUS_TONES 值（Timeline 点是纯色圆点，var() 可用）。

### D4 — Bubble.List 迁移边界

| 保留自建（不许动） | 迁到 Bubble 外壳 |
|------|------|
| 滚动容器 + 可控钉底（<60px 判定、overflowAnchor） | `placement`（AI=start / user=end） |
| rAF streamBuffer 打字机缓冲 | `variant`（AI=borderless 保持现透明底 / user=filled 保持浅色卡） |
| MemoMarkdown（memo 化防全列表重渲染） | `avatar`（AI 头像槽） |
| 用户消息编辑卡片（仅最后一条且非流式） | `header`（AI：TraceRail） |
| 停止/截断重发/反馈动作逻辑 | `footer`（AI：MessageActions；必要时 EmployeeActivityBar/TransferHandoff 挂 last 消息） |
| `messageRender` 内容 = 现 XMarkdown 渲染（已验证组合） | `roles` 按角色配置一次，items 只喂数据 |

**⚠️ typing prop 必须禁用**：我们有自己的 rAF streamBuffer，开 Bubble `typing` = 双打字机；且 v1.6.1 `Bubble.js:79` 行为是 `isTyping && !messageRender` 才应用 typing 样式类（旧 SPEC 已核实），`messageRender` 与 typing 组合本就互相干扰。

**兜底策略**：实施前读 `node_modules/@ant-design/x@1.6.1` 的 Bubble 类型定义，若 `header`/`footer`/`variant` 任一槽位在 1.6.1 缺失，则将该元素降级为 items 数组中的独立 item（同 placement 连排），**不升级依赖**。

### D5 — ThoughtChain 迁移边界（仅 static mode）

`thinkingSteps` → items 映射：`{ key: step, title: label, description: desc, status, content: <StepDetail/> }`。已完成步骤 `status='success'`、进行中 `status='pending'`；ProbBar / DispatchStrip / 员工卡 / 检索门控 / 安全护栏等富内容**原样作为 content 节点嵌入**，零功能损失。5 个 deprecated mode 不碰。**兜底**：若 1.6.1 ThoughtChain 视觉（间距/连接线）与设计系统冲突且无法用 styles/token 校平，保留 StaticTimeline 作为可切换 fallback（一个布尔常量），不阻塞其余 Phase。

### D6 — TraceRail 展开态状态机

```
phase: 'streaming' | 'completed'          ← ChatWindow 传下（isStreaming 推导）
expanded: boolean（组件内 state）
manualOverride: boolean（用户点过折叠/展开后置 true，下一次 phase 跃迁时清除）

effect: phase 跃迁时：
  streaming → setExpanded(true)
  completed → 若 !manualOverride → setExpanded(false)   // 规范：默认收敛
用户点击 → toggle expanded + manualOverride = true
```

SourcesPanel 挂在展开态内（现状不动），D6 生效后自然满足"参考来源默认收起"。

---

## 五、分 Phase 实施方案

> 每个 Phase 独立提交、独立可回滚；Phase 内验收不过不进下一 Phase。总预估 ≈ 13.5h（不含浏览器回归）。

### Phase 0 — 前置考古与 API 钉死（0.5h，零代码改动）

1. `git log -S "Bubble.List" --oneline -- frontend/src` + 回退 commit 的 message / 关联文档，**确认当年回退原因**（怀疑方向：typing 冲突、样式失控、性能）。结论写进 Phase 4 的实施注意事项；若回退原因是本 SPEC 未覆盖的新问题，先回来修本 SPEC 再动手
2. 读 `node_modules/@ant-design/x@1.6.1` 类型定义，钉死 `Bubble/Bubble.List/ThoughtChain/XProvider` 实际可用 props（对照 D4/D5 兜底策略）。**约定 #11.1：框架 API 必须实测，不照文档推断**

### Phase 1 — token 收口（1.5h）

| 文件 | 改动 |
|------|------|
| `scripts/gen-tokens.mjs`（新建） | 解析 tokens.css `:root` → 生成 `src/theme/tokens.gen.ts` |
| `src/theme/tokens.gen.ts`（生成） | 生成物，头部 DO NOT EDIT |
| `main.tsx` | baseToken/components ≈40 处 hex → `tokens.*`；`colorPrimary: tokens.brand` |
| `package.json` | `"gen:tokens"` script；`predev`/`prebuild` 挂钩 |

**验收**：main.tsx 源码 hex 数 = 0（注释除外）；`npm run dev` / `build` 前自动生成成功；vitest 全绿。

### Phase 2 — 语义色统一（2h）

| 文件 | 改动 |
|------|------|
| `src/theme/semantic.ts`（新建） | D2 四张表；TraceRail tint 换 color-mix（**顺带消灭 rgba(59,130,246)**） |
| `src/components/SemanticTag.tsx`（新建） | D3：基于 antd Tag 的受控封装 |
| `ThinkingProcess.tsx` / `TraceRail.tsx` | INTENT_COLOR / INTENT_TINT → `INTENT_TONES` |
| `WorkforceView.tsx` | RiskTag → SemanticTag + RISK_TONES；Timeline → STATUS_TONES；:107 var() Tag → SemanticTag |
| `EmployeeWorkspace.tsx` | statusTone/RISK_TONE_BY_RISK 改从 semantic.ts 取（本地删除） |
| `employeesTokens.ts` | 改为从 semantic.ts 再导出（消第二份定义） |
| `DashboardView.tsx` | 预设色 Tag → SemanticTag；图表系列色走 token |
| `stores/workforce.ts` | RISK_LABELS 保留文案，颜色字段删除（消费方改 semantic） |

**验收**：`grep -rn 'color="(green\|red\|blue\|gold\|cyan\|orange\|purple)"' frontend/src` 命中 = 0；`grep -rn 'rgba(59, 130, 246' frontend/src` 命中 = 0。

### Phase 3 — 规范对齐（2h）

| 项 | 改动 | 规范依据 |
|----|------|------|
| XProvider theme | main.tsx 把同一 theme 对象传 `<XProvider theme={...}>` | 表达阶段组件继承暗色 token |
| Welcome 图标本地化 | 新本地 SVG 资产替换 alipay CDN 图 | 唤醒 + 离线可跑 |
| 代码复制按钮 | 方案 A：XMarkdown 自定义 code 渲染；方案 B：容器事件委托 + tokens.css 定位样式。**实施时以流式性能实测选型**（大代码块流式时 A 每块重建 vs B 零重渲染） | 代码复制功能 |
| 失败/停止横幅 | ChatWindow：错误/中止时保留已生成内容 + 一条横幅（状态说明 + 重新生成按钮），样式走 token，"醒目不刺激" | 确认｜生成过程 异常态 |
| TraceRail D6 | §四.6 状态机落进 TraceRail + ChatWindow 传 phase | 思考细节默认收敛 |

**验收**：流式中 TraceRail 展开、完成后自动收起；手动展开后完成态不再自动收；错误路径人工触发（断后端）显示横幅且内容保留。

### Phase 4 — X 组件回迁（5.5h，风险最高，放最后做）

1. `ChatWindow.tsx` 消息列表 → `Bubble.List`（按 D4 边界表与槽位映射；滚动/钉底/缓冲逻辑**一行不动**）
2. `ThinkingProcess.tsx` static mode → `ThoughtChain`（按 D5 映射；deprecated modes 不碰）
3. 兜底路径按 Phase 0 的 API 核对结论执行
4. **`Sidebar.tsx` 会话历史 → `Conversations` 组件**（D0 X-First，v1.1 新增）：
   - items 映射：`key=id`、`label=会话名`，按更新时间 `groupable` 分组；`activeKey` 绑定 conversation store，`onActiveChange` 切换会话
   - menu（重命名/删除）：**`const id = String(item.key ?? '')` 守卫**——menu 回调 key 可能为 null 是旧 SPEC §1.4 记录过的真实 bug（`DELETE /api/conversations/null`），本次修复且纳入验收
   - 「新建对话」按钮保留在组件上方（D0 白名单：Conversations 只管列表本体）
   - 自绘重命名弹层与删除确认一并换 antd 上下文 `modal`（与 Phase 5-5 合并，顺带消灭 `zIndex:1100` hack）

**验收（全交互回归）**：流式逐 token 上屏（无双打字机）；钉底/上翻暂停/距底恢复；停止保留内容；截断重发与编辑仅最后一条；来源点击跳知识库；审批横幅/动作流水/转交动画照常；切换员工身份欢迎语与推荐词正确（`chatEmptyState` 链路不受影响）。

### Phase 5 — 细节修复（1.5h）

1. ChatWindow 渐变 `rgba(10,10,10,0)` → `color-mix(in srgb, var(--bg-app) 0%, transparent)`（两处，附注释说明为何不用裸 transparent——渐变灰边）
2. `components/BrandMark.tsx`（新建）收敛 3 份品牌 SVG；LeftNav/LoginPage 改引
3. §3.4-3 的 6 文件 8 处裸字号/间距 → `var(--text-*)` / `var(--space-*)`
4. GraphView / employeesTokens 的 cssToken fallback 改传 `tokens.gen` 值（消灭第三份 hex）
5. ChatWindow 静态 `message` → `AntApp.useApp()`；Sidebar 静态 `Modal.confirm` → 上下文 `modal`（验证后移除 `zIndex:1100` hack）

**验收**：`grep -rnE '#[0-9A-Fa-f]{6}' frontend/src --include='*.tsx'`（剔 tokens.gen/DocumentPreview/cssToken 行）命中 = 0。

### Phase 6 — 守卫与验证（2h）

1. **darkOnlyTokens.test.ts 更新**：
   - ALLOWED_HEX_FILES：移除 `main.tsx`（理由条目一并删），新增 `theme/tokens.gen.ts`（理由："生成物，值唯一出处 tokens.css"）
   - 强调色同源断言（:153-156）改为断言 `colorPrimary:\s*tokens\.brand`
   - **新增守卫缺口补丁**：扫描 `rgba\(\s*59,\s*130,\s*246` 与 `rgba\(\s*99,\s*102,\s*241`（§3.3 教训：禁 hex 不如禁 RGB 三元组彻底）
2. **新增 tokens.gen 同步性测试**（frontend/tests/）：测试内重新执行解析逻辑与生成物逐键比对，陈旧即红
3. **新增 `x-first.test.ts`**（D0 可执行化）：断言 ChatWindow / Sidebar / ThinkingProcess 分别 import `Bubble.List` / `Conversations` / `ThoughtChain`，防止组件再次无声回退为自绘
4. `npx vitest run` 全绿；`npm run build` 通过
5. **浏览器真实路径回归**（backend:18000 + frontend:3000，走 vite 代理不直连）：登录 → 名册 → 工作台三 tab → 对话真实流式（TraceRail 展开/收起、代码复制、停止/重发/编辑、来源跳转）→ 任务台/审批中心 → 大盘 → 知识库（含文档预览）/图谱/拓展/管理 → 错误路径（停后端看横幅）。逐视图截图核对暗色一致性
6. tokenContrast.test.ts 预期不动（真相源仍是 tokens.css）——跑一遍确认

---

## 六、风险与回滚

| 风险 | 等级 | 对策 |
|------|------|------|
| Bubble.List 二次回退（重蹈 9 月覆辙） | 高 | Phase 0 考古先行；D4 边界表把自建行为列成不许动清单；Phase 4 独立提交，回滚 = revert 单 commit |
| Conversations 二次回退 / menu key null 复发 | 中 | Phase 0 考古覆盖三个组件；`String(item.key ?? '')` 守卫入验收；x-first.test.ts 让无声回退必须显式改测试 |
| X 1.6.1 槽位缺失 | 中 | Phase 0 类型定义核对；D4/D5 各有兜底路径，不升级依赖 |
| 生成物陈旧导致 main.tsx 与 tokens.css 漂移 | 中 | 同步性测试（Phase 6-2）+ predev/prebuild 自动生成 |
| color-mix 兼容性 | 低 | 2023 起全主流支持；README 目标环境为现代浏览器 |
| 语义色切换引发个别页面对比度回归 | 中 | tokenContrast 测试 + 浏览器逐视图截图；SemanticTag 文字色 = token 本身（已过 AA） |
| 视觉风格漂移 | — | **预期视觉不变式**：吸光黑画布、4px 锐利圆角、辉光仅 4 个状态位置、零投影靠明度分层——本 SPEC 只收敛色值来源与语义统一，不改设计语言 |

---

## 七、与 SDD 文档的同步（实施完成后）

| 文件 | 同步内容 |
|------|------|
| `AGENTS.md` | 前端架构边界补：token 生成管线（gen-tokens → tokens.gen.ts）、`theme/semantic.ts` 语义色唯一出处、Bubble.List/ThoughtChain/Conversations 回迁事实与 typing 禁用原因、X-First 自建白名单 |
| `design/architecture.md` | 前端层描述更新（组件外壳与主题来源） |
| `specs/antd-x-migration-spec.md` | §3.6 对照表补一行：样式对齐与组件回迁见本 SPEC |
| `tokens.css` 头注释 | "单一来源"段落改述为"tokens.css → gen → tokens.gen.ts → main.tsx"管线 |

---

## 八、验证要点汇总

| 验证项 | 方法 | 预期 |
|--------|------|------|
| token 单源 | grep main.tsx 裸 hex | 0 命中 |
| 生成物同步 | 同步性测试 | 绿 |
| 禁值扫描（含 RGB 三元组新守卫） | darkOnlyTokens.test.ts | 绿 |
| 对比度 | tokenContrast.test.ts | 全部 ≥ AA |
| 语义色单点 | grep antd 预设色 Tag/Timeline | 0 命中 |
| 流式体验 | 真实对话：逐 token、无跳变、无双打字机 | 通过 |
| TraceRail 状态机 | 流式展开/完成收起/手动优先 | 通过 |
| 代码复制 | 点击复制 → 剪贴板内容一致 | 通过 |
| 失败/停止 | 断后端 / 手动停止 | 内容保留 + 横幅 + 可重试 |
| 全交互回归 | Phase 4 验收清单 | 通过 |
| 会话列表 | 重命名/删除/切换/分组真实点击，网络面板无 `/conversations/null` 请求 | 通过 |
| X-First 守卫 | x-first.test.ts | 绿 |
| 编译 | `npx tsc --noEmit` / `npm run build` | 0 错误 |
| 全测试 | `npx vitest run` | 全绿 |

---

## 九、v2.0 · 浅色主题迁移（2026-10-21）

> ⚠️ **本节推翻 §1.4 的非目标「暗色单主题不变」。**
> 原 SPEC 的暗色单主题决策（2026-10-06）已被用户显式推翻，理由与实施见下。

### 9.1 决策

| 决策点 | 结论 |
|--------|------|
| 主题形态 | **浅色单主题**（无主题切换，无 `[data-theme]` 分支） |
| 底色气质 | **冷灰白纸面**：画布 `#F5F7FA` / 顶栏与侧栏白 / 卡片白浮起 |
| 强调色 | **保留冷蓝色相**，只为浅底重定明度（`#4C82D6` → `#2F62B8`，文字版 `#24529C`） |
| 分层机制 | 白侧栏 + 白顶栏 + 浅灰画布 + 白卡（描边 + 极淡冷黑投影）浮起 |
| 主战场 | **全局外壳**（侧栏 + 顶栏）——本轮把它们的排版规则抽进 `styles/shell.css` 样式层 |
| 顶栏形态 | **去掉面包屑**，改为「视图名标题 + 右侧操作区」（面包屑首项是 `href="#"` 死链，且与持久侧栏职责重复） |
| 中文排版 | **不引入中文 webfont**（CJK 完整可变字重 5-8MB，且正文是 LLM 动态生成无法 subset），改用**排版角色**（`--weight-display/--tracking-display/--leading-display`）与字形工艺（`text-wrap: balance/pretty`、`text-spacing-trim`） |
| 侧栏分组标题 | **去模板感**：11px + 字距 0.02em + 次级文字色 + 左侧 2px 竖线锚（中文不吃 `uppercase`；给汉字拉开 0.08em 只会显松散） |

### 9.2 ⭐ 迁移三纪律（**本节最重要的产出**）

主题翻转**不是**"把颜色反过来"。三个反直觉的坑，每一条都写成了会红的守卫断言
（`frontend/tests/themeTokens.test.ts` 的「浅色迁移三条纪律」）：

| # | 纪律 | 原因 | 守卫断言 |
|---|------|------|----------|
| 1 | **发丝边必须实色** | 暗色版的 `--border-*` 是 `rgba(255,255,255,.06/.10/.16)`——靠**白色叠白底**显形。浅底上白色叠白色**等于没有边**，界面整个塌掉 | 边框 token 不得是半透明白，且必须是 6 位实色 hex |
| 2 | **凹陷面必须更深** | 浅色下"更浅=更靠前"，所以代码块 / 表头 / 引用块 / 提示条这些"凹陷"元素一律改用 `var(--bg-hover)`；留在 `var(--bg-subtle)` 就变成"白卡涂白"直接隐形 | `--bg-hover` 明度必须 < `--bg-subtle`；`--bg-app` 明度必须 < `--bg-subtle` |
| 3 | **状态色必须重算** | 暗色版 `#34D399/#FBBF24/#FB7185` 是给黑底调的，在白底只有 **≈1.9:1**，连图形的 3:1 下限都不到 | 状态色在白底 ≥ 3:1 |

> 纪律 2 的连带修正：原暗色版里 `--bg-subtle`（卡片面）是比画布**更亮**的一档，
> 浅色版里它是白（与 `--bg-canvas` 同值），"凹陷"语义整体翻到了 `--bg-hover`。

### 9.3 其他实施要点

- **守卫改名**：`darkOnlyTokens.test.ts` → `themeTokens.test.ts`（"darkOnly" 在浅色主题下是误导词）。
  新增「浅色单主题形态断言」（`color-scheme: light` / `defaultAlgorithm` / `mode: 'light'`）与上述三纪律。
- **对比度守卫重写**：`tokenContrast.test.ts` 的"暗色底不带紫调"用的是**代理量**（RGB 跨度 < 12 且 b-r ≤ 6）——
  它是给近黑底设计的，浅色底的 b-r 天然更大。改为**直接算色相**：紫调带 255°-305°，
  冷灰在 216° 附近，两者相距很远。
- **G6 图谱节点改为「白底 + 彩色描边 + 彩色文字」**：分类由描边色与标签色编码（`--node-*-accent`），
  底色不再承载分类——七个标签类同时用彩色底，在白画布上就是一片马赛克，会盖过内容本身。
- **大盘图表色板收归 token**：`CHART_PALETTE`（`--chart-1..8`）+ 自定义 G2 `theme={type:'light', colors: CHART_PALETTE}`。
  此前用 G2 内置 `theme="dark"` 的调色板——那是和产品语义无关的一套颜色，"大盘看起来和全站不是一套"。
- **样式层建立**：`frontend/src/styles/shell.css` 收全局外壳的排版规则。
  内联 `style={{}}` 全 src 尚有 ~390 处，下一轮按此模式逐视图收进样式层。

### 9.4 顺带修掉的既有硬伤

- 圆角破口 3 处（`ChatWindow` 的 `8` / `DocumentManager` 的 `6` / `DocumentPreview` 的 `6` ×2 / `ThinkingProcess` 的 `6`）——破掉"圆角上限 4px"的锐利预算
- 任务台表格 `size="middle"` 而其余 6 张表是 `"small"`——密度差一档
- `GraphView` 把 hex 塞给 antd `Tag` 的 `color` prop——走"自定义色"反色逻辑，浅底上深底白字
- 裸字号 41 处收进 token（`fontSize: 10/11/12/13/14`）
- `LeftNav` 用 `onMouseEnter` 直接改 `element.style.background`——绕过 CSS 伪类，改用 `:hover`

### 9.5 视觉核验揪出的**渲染缺陷**（单测与类型检查都看不见的那一层）

⭐ **本节是这一轮最反直觉的产出**：主题迁完之后，代码全绿、类型全绿、312 个单测全绿，
但**渲染出来是坏的**。四个缺陷只有把每个视图**截图看一眼**才会暴露：

1. **兜底头像像坏图**——`EmployeeAvatar` 的 identicon 路径是"直角白方块 + 灰格铺满整块"，
   而手绘头像是"圆角矩形 + 人物坐在中间"。两者不像一家人：新员工的头像在名册卡阵里
   是个**大号马赛克方块**。→ 兜底头像改为**与手绘头像共用同一块底板**（同 viewBox /
   同 `rx=11` / 同 `--bg-active` 填充 / 同描边），图案缩到中间居中留白。
   守卫：`tests/employeeAvatar.test.tsx`（底板几何逐项一致 + 图案不铺满底板）。
2. **趋势图左上角压着一条灰带**——`colorField="count"` 把**数值字段**当颜色字段，
   G2 为每个不同的 count 建一条 series，图上多出一条颜色标尺的灰带。→ 单色实线。
3. **热点条形图的轴与条对不上**——`xField="count" / yField="keyword"` 不符合 G2 v5
   规范写法；G2 按**字段类型**推断类目轴/数值轴，与通道名不是一回事，于是"条是横的、
   值轴在左、类目轴在下"，关键词还被画两遍（轴上一遍、条末标签一遍，压在条上）。
   → 规范写法（x=类目、y=数值）+ `coordinate={{transform:[{type:'transpose'}]}}`。
4. **环形图用的是 G2 内置调色板**——`scale={{type:'ordinal'}}` 顶掉主题色板，
   而 `theme.colors` 也不保证落到 color scale 上。→ 显式
   `scale={{color:{range: CHART_PALETTE}}}`；小扇区数字叠字 → 只给占比 ≥6% 的扇区标数。

⭐ **教训（写进守则）**：**渲染缺陷是单测看不见的那一层**。主题/布局这类改动的验收
不能只有"测试全绿"，必须有**逐视图截图核验**。为此新增
`frontend/scripts/shoot-views.mjs`（凭据走环境变量，不硬编码），
输出目录 `.theme-shots/` 进 `.gitignore`。

### 9.6 连带修掉的**基础设施事故**（与主题无关，但撞在同一轮）

浏览器级 E2E 的数据隔离被**数据根迁移**废掉了：`backend/app/config.py::_derive_runtime_paths`
的规则是"根被显式设置 → 根是整棵树的权威"，而本机 `backend/.env` 钉了 `VRSTAFF_DATA_DIR`，
于是 E2E 子进程里显式注入的 `SQLITE_PATH` **全部被覆盖** → E2E 后端实际读写**真实开发库**。

症状极具欺骗性：隔离库里 `users` 表非空 → `seed_initial_admin` 跳过 → 用注入密码登录必然 401，
看起来像"凭据没生效"，真因是**连错了库**。更糟的是 `admin.spec.ts` 会改 admin 密码——
一旦登录这关过了，E2E 就在往开发库里写真实数据。

修法 = 遵守那条契约：想隔离就钉**根**（`VRSTAFF_DATA_DIR`），让 6 个路径从根派生。
副作用：模型目录也随根派生 → 隔离目录无模型 → 嵌入/重排降级（与 E2E 环境定位一致）。

---

**SPEC 版本**：2.0
**日期**：2026-10-06（v1.1）· 2026-10-21（v2.0 浅色主题迁移）

> **v1.1 变更**（用户指令："spec 里面规定使用 ant design X 组件"）：
> ① 新增 **D0「X 组件优先原则」**——AI 会话界面一律用 `@ant-design/x` 组件，自建仅限登记白名单，配 `x-first.test.ts` 防回退守卫；
> ② **Sidebar 会话历史回迁 `Conversations`** 列入 Phase 4.4（含旧 SPEC 记录过的 `item.key` null bug 修复），从非目标中撤销；
> ③ D3 SemanticTag 从"自绘 span"改为"基于 antd Tag 的受控封装"；
> ④ Phase 4 工时 4h → 5.5h，总预估 12h → 13.5h。

> **v2.0 变更**（用户指令："改为浅色"+"允许突破"+"主战场=全局外壳"）：
> ① **推翻 §1.4 非目标「暗色单主题不变」**，改为浅色单主题（§九）；
> ② 新增 **§9.2 迁移三纪律**并写成会红的守卫断言——这是本次迁移真正的产出；
> ③ 守卫 `darkOnlyTokens.test.ts` → `themeTokens.test.ts`；
> ④ 新增 `styles/shell.css` 样式层，全局外壳排版规则出 TSX；
> ⑤ 新增 **§9.5 视觉核验**章节——记录"单测看不见的那一层"，并落成
>    `frontend/scripts/shoot-views.mjs` 逐视图截图工具。

**状态**: ✅ v1.1 已实施（2026-10-06，Phase 0-6 全部完成）；✅ v2.0 浅色主题迁移已实施（2026-10-21）
**关联文档**: `specs/antd-x-migration-spec.md`（v1.1，组件迁移史）· `frontend/src/styles/tokens.css`（设计系统真相源）· `frontend/src/styles/shell.css`（外壳样式层）· `frontend/tests/themeTokens.test.ts`（设计决策的可执行形式）· `frontend/scripts/shoot-views.mjs`（逐视图截图核验工具）
