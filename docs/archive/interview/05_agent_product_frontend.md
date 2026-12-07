# Agent 产品前端设计（Phase 5 实战记录）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：前端岗考"流式渲染与状态管理"，后端岗考"过程透明化与可控性
> 的产品化"。本篇是 agent demo 的"演示层弹药"。

## 1. 引用溯源 UI（RAG 可信度的最后一公里）

**设计**（`ChatWindow.tsx: SourcesPanel`）：
- SSE `sources` 事件 → zustand `chat.sources` → 最后一条 AI 消息下方渲染
- 每条来源: `[序号] 标题 · 路径 · 相关度 Tag`（≥0.6 绿 / >0 橙 / 无分灰）
- **时序细节**：sources 在 thinking_end 之后到达 → 来源面板不会打断
  思考过程动画；与答案尾部 delta 并行到达，无闪烁

**追问"相关度分数能直接展示给用户吗"**：能，但要标注语义——
RRF/重排分数不是概率、跨查询不可比；UI 用"相关度 0.92"而非"92% 置信度"。

## 2. 流式渲染的性能真相（每 token 全列表重渲染的根治）

**问题**：消息列表 `messages.map(renderMessageRow)`，每条 AI 消息内嵌
XMarkdown。流式时 `lastContent` 每 token 变化 → 整个列表组件树重渲染 →
长会话必卡。

**解法分层**（本项目落地了 1+2）：
1. **memo 化消息体**（`MemoMarkdown = memo(...)`）— props 是 content 字符串，
   历史消息 content 不变 → React.memo 直接跳过重渲染，只有最后一条
   消息随 token 重渲染。一行代码解决 90% 的卡顿
2. **可控钉底**：`stickToBottomRef` + onScroll 判定"距底 <60px"——
   用户上滚读历史时解除自动跟随，滚回底部恢复。体验细节：
   强制滚底 vs 用户阅读权的冲突是所有 chat 产品的必答题
3. **虚拟滚动**（列表 >200 条再上）：antd List virtual / react-window，
   变长 markdown 行高需要动态测量——复杂度高，demo 阶段 memo 已够

**采分点**：先说瓶颈定位（React Profiler 看 commit 次数），再说解法分层，
最后说"什么时候不做虚拟化"——过度设计也是扣分项。

## 3. 对话可控性（停止 / 重生成 / 编辑）

| 能力 | 实现 | 关键细节 |
|---|---|---|
| 停止生成 | AbortController + fetch signal | AbortError ≠ 错误，单独分支；气泡补"已停止"标记 |
| 重新生成 | **截断式**：`truncateFrom(用户消息id)` 删本地尾部 → 重发 | 旧实现是"追加式重发"——旧答案留在上下文里，模型会参考自己的错误回答，越改越歪 |
| 消息编辑 | 截断该消息及其后 → 新内容重发 | 只对最后一条用户消息开放（中间编辑会孤儿化后续对话） |

**截断式的诚实边界**：本地立即生效，但服务端 SQLite 历史/checkpoint 里的
旧消息仍在——刷新后合并旧历史。彻底解决需要后端消息删除 API +
checkpoint 分支管理，demo 明确标注为已知限制。

**追问"为什么编辑只开放最后一条"**：编辑中间消息 = 时间线分叉。
要么截断其后所有（本方案），要么 fork 一个分支（ChatGPT 的树形消息）。
fork 的存储与 UI 复杂度高一个量级，demo 价值密度低。

## 4. Agent 过程透明化的产品化

**演进路线**（对应本项目三代 UI）：
1. **静态步骤列表**（现 ThinkingBlock）：step 事件逐条上屏，
   label 来自后端 STEP_INFO 单一来源（角色名三处同步约定）——
   supervisor 重构后自动多出"智能调度/取证补充"步骤，前端零改动
2. **六模式可视化**（ThinkingProcess 组件，ReAct/Plan-Solve/
   Agentic RAG/Multi-Agent 各有图标与状态机）——写好了但 SSE 尚未下发
   mode 字段，**是死代码**；接入条件是后端 step 事件带 `mode` 元数据
3. **工具调用卡片**：tool 名/参数/耗时——Phase 4 trace 已采集，
   前端展示是纯透出工作

**采分点**：透明化的本质是"**把不可解释的 LLM 决策包装成可解释的
系统行为**"——用户要的不是 truth，是可审计的叙事。状态标签、步骤
计数、来源引用都是叙事设备。

## 5. 设计系统：中性灰单主题 + 双模块 IA（2026-10-29 现状）

本项目的设计系统是 **冷灰近黑主色的单主题**（`frontend/src/styles/tokens.css`，唯一真相源），
信息架构是 **知识库 / 虚拟员工 双模块**（`frontend/src/views.ts` 是唯一真相源，
`frontend/src/shell/navigation.ts` 是导航规则的唯一出处）。

### 5.1 单主题不是"懒得做两档"，是**维护面**的决策

2026-10-26 做过浅/深双主题（`tokens.css` 双块 + `stores/theme.ts` + `buildThemeConfig(mode)`），
2026-10-29 **推翻**了。双主题真正的成本不是多写一份色值，而是：

> 每个字面量颜色 token 都得在两档各有一个，**且两档的对比度必须各自重算**
> （同一个 `#34D399` 在暗底 4.5:1、在白底 1.9:1 —— 图形下限都不到）。

少一档 = 少一整类"必然漂移"的 bug。所以直接删掉 `[data-theme="dark"]` 块、
删掉 `stores/theme.ts`（不是留一个永远不变的 store）、`buildThemeConfig()` 变成**无参常量工厂**。

**中性灰的取舍**（面试采分点）：主色从品牌深青蓝转冷灰近黑 `#31363B`，
但**语义色全部保留**（风险四级 / Agent 紫 / 检索青不动）——
理由是"品牌色"和"状态色"是两件事：把状态色一起灰掉，
用户就分不清"这个任务在跑"还是"这个任务在等审批"。

**⭐ 暗→浅迁移的三条纪律**（历史沉淀，仍然有效，每条都做成了守卫断言）：

1. **发丝边必须改成实色**。暗色版的边框是 `rgba(255,255,255,.10)`——靠**白色叠白底**显形。
   浅底上白色叠白色**等于没有边**，界面会整个塌掉。所以 `--border-*` 全部换成实色冷灰。
2. **"凹陷面"的语义要翻面**。暗色下"更暗 = 更靠后"，浅色下**"更浅 = 更靠前"**。
   于是代码块、表头、引用块、提示条这些"凹陷"元素，从 `bg-subtle` 改成 `bg-hover`——
   留在 `bg-subtle` 的话它们会变成"白卡涂白"，直接隐形。
3. **状态色必须重算**。暗色版的成功绿 `#34D399` 在白底只有 **1.9:1**，连图形的 3:1 下限都不到。
   浅色档换成 `#047857/#B45309/#BE123C`。

**再加一条**（更能体现工程判断）：**守卫文件的名字本身也要能自解释**。
主题从暗翻成浅之后，`darkOnlyTokens.test.ts` 这个名字就成了误导词，
于是改名 `themeTokens.test.ts` —— 并把"迁移三纪律"写成三条会红的断言
（边框必须是实色 / 凹陷面必须比卡片面深 / 状态色在白底过 3:1）。
**设计决策不写进守卫，就会退化成"下一个人随手改回去"。**

### 5.2 ⭐⭐ 双模块 IA：把「三套并列导航面」收敛成「两大模块」

2026-10-26 的品牌重塑换的是**皮肤**（配色 / 圆角 / 字体），架构仍是
「顶栏六个一级页 + 左工位栏 + 右下浮动消息面板」**三套并列的导航面**。
用户判定"页面布局还是有点杂乱"，2026-10-29 按 ChatGPT 桌面端哲学重排：

| 改前（三套并列） | 改后（两大模块） |
|---|---|
| 顶栏：品牌 + 六个一级页 + 次级下拉 + 主题钮 | 顶栏：**只有品牌位 + 用户菜单** |
| 左工位栏：主管位 + 7 员工工位 | 左栏顶部：**两个模块入口**（知识库 / 虚拟员工，**水平排布**的分段按钮） |
| 六个一级页各是独立画布 | 每模块按分组换**整块画布**，**无页头标题条** |
| 右下浮动消息面板（点击跳页） | 右下：**纯通知 FAB**（点开通知抽屉，**不跳页**） |
| 详情在页面里 | 详情：**右抽屉**（非模态） |

**⭐ 面试可讲的四个判断（每条都踩过坑）**：

1. **抽屉必须非模态（`mask={false}`）**。antd 默认遮罩会拦掉左栏点击 ⇒
   "开抽屉 → 切模块"被堵死 —— 而抽屉化的全部意义就是让"看细节"这件事**变便宜**，
   遮罩把它变贵了。遮罩是模态的，而我们要的是 ChatGPT 桌面端那种**非模态右面板**。
2. **嵌套抽屉会把内容甩进 portal**。第一版用 `AppDrawer` 包 `OfficeEmployeeDrawer`，
   后者自己又渲染 `<Drawer>` ⇒ 内层 portal 到 `body`，外层抽屉只剩"员工详情"四个字。
   ⇒ 定规矩：**外壳归 `AppDrawer`，内容归各组件**（`OfficeEmployeeDetailBody` 模式）。
3. **深链的单一真相源**。`tasks` / `dashboard` 这两个 view id 的入口**不是左栏条目**，
   而是编排页 / 观测页的**页签**。而"页签的值"与"这个 view id"是同一个字符串却是两处字面量
   ⇒ 迟早漂（页签改名 → 深链静默失效，表现是"跳过去但页签没激活"）。
   ⇒ 用 `CANVAS_TAB_VIEWS` 让两个口径同源。
4. **可达性契约是四路并集**：左栏静态项 + 动态列表项 + 设置区 + **画布内页签**。
   把"页签入口"漏掉，守卫就会误报"这两个视图不可达"；反过来只看左栏，
   又会漏掉页签入口 —— 两种口径都只对一半。

**⭐⭐ 另一个能讲的坑：守卫要跟着属性走到新住处**。
`tests/chatInputFixed.test.ts` 守的是"滚动容器必须 `min-height:0`"（flex 子项不缩放的经典坑），
原本断言的是**源码里的内联样式字面量**。后来把内联样式批量收进样式层，
属性没变、只是换了住处 ⇒ 守卫照原样会**红**，因为它守的是"搬走前的写法"。
正确做法是让守卫断言"这个元素的类在 CSS 里声明了什么"，
并**用变异脚本证明它还会红**（抽掉 CSS 里的 `min-height:0` ⇒ 必须变红）。
否则属性丢了守卫反而变绿 —— 它守的是写法，不是布局。

### 5.3 员工为一等对象的前端 IA（可深挖）

`frontend/src/views.ts` 是视图注册表的唯一真源；
虚拟员工模块的主表面是**办公室场景**（`VirtualOffice.tsx` 卡通拟真房间 + 工位），
与名册卡阵（`EmployeesPage` / `EmployeesRoster`）**互补**——名册回答"有谁"，办公室回答"此刻"，
且办公室刻意**不假装实时**：in-flight 的工具调用根本不落库，能给的只有"已持久化的事实"
（所以有 `unknown` 态，且降级时**绝不**显示成"全员空闲"）。
员工头像是手绘的内联 SVG（共用外框），不识别的 `employee_id` 走
**FNV-1a 确定性 identicon** 兜底 —— 新增员工无需等美术产出。

## 6. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| 引用来源面板 | frontend/src/components/ChatWindow.tsx SourcesPanel |
| sources 状态接入 | frontend/src/stores/chat.ts handleSSEEvent 'sources' |
| memo 化 markdown | frontend/src/components/ChatWindow.tsx MemoMarkdown |
| 可控钉底 | frontend/src/components/ChatWindow.tsx stickToBottomRef/handleScroll |
| 截断式重新生成 | frontend/src/components/ChatWindow.tsx handleRegenerate + conversation.ts truncateFrom |
| 消息编辑 | frontend/src/components/ChatWindow.tsx handleEditMessage |
| 品牌化 token | frontend/src/styles/tokens.css 末段（Phase 5 品牌化升级） |
| 视图注册表（唯一真源） | frontend/src/views.ts（Module / NavSlot / CANVAS_TAB_VIEWS） |
| 导航规则（全局单主） | frontend/src/shell/navigation.ts resolveNavigation |
| 左栏（模块切换 + 分组） | frontend/src/shell/ModuleRail.tsx + RailGroup.tsx |
| 全局抽屉外壳 | frontend/src/components/AppDrawer.tsx（非模态） |
| 视图样式层 | frontend/src/styles/views/{chat,employees,knowledge,workforce,admin,app}.css |
