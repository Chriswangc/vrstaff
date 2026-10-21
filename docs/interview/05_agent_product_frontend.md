# Agent 产品前端设计（Phase 5 实战记录）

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

## 5. 设计系统：浅色单主题 + "锐利预算" + 暗→浅迁移三纪律

本项目的设计系统是 **冷灰白纸面的浅色单主题**（`frontend/src/styles/tokens.css`，唯一真相源）。2026-10-21 由暗色迁来，相对旧版有三个关键变化：

- **只有浅色**。更早的 light/dark 双层实现与两张不对称的组件表
  （`lightComponents` 9 组 / `darkComponents` 16 组）已移除；
  `themeTokens.test.ts` 会拒绝任何主题分支回归
- **强调色是冷蓝**（浅底档 `#2F62B8`），刻意避开 Tailwind `blue-500`（旧值 `#3B82F6` 字面就是）。
  同时删除旧的蓝→靛 `--brand-gradient`——"蓝色渐变"是 AI 生成界面的特征之一
- **锐利预算只花在结构层**：圆角上限 8px→4px、发丝边、**表面一律哑光零辉光**；
  辉光只作**状态编码**（员工在线灯 / 运行中节点 / 待审批徽标 / 风险升级徽标）

### ⭐ 暗→浅迁移的三条纪律（**这一节比"我们做了个暗色主题"值钱得多**）

主题翻转不是"把颜色反过来"，有三个反直觉的坑，**每一条都做成了守卫断言**：

1. **发丝边必须改成实色**。暗色版的边框是 `rgba(255,255,255,.10)`——靠**白色叠白底**显形。
   浅底上白色叠白色**等于没有边**，界面会整个塌掉。所以 `--border-*` 全部换成实色冷灰。
2. **"凹陷面"的语义要翻面**。暗色下"更暗 = 更靠后"，浅色下**"更浅 = 更靠前"**。
   于是代码块、表头、引用块、提示条这些"凹陷"元素，从 `bg-subtle` 改成 `bg-hover`——
   留在 `bg-subtle` 的话它们会变成"白卡涂白"，直接隐形。
3. **状态色必须重算**。暗色版的成功绿 `#34D399` 在白底只有 **1.9:1**，连图形的 3:1 下限都不到。
   浅色档换成 `#047857/#B45309/#BE123C`。

**面试采分点**：设计 token 的价值是"改主色 = 改一处"，且新增旧禁令
（蓝色渐变、两套主题分支）只在一个文件 `tests/themeTokens.test.ts` 里管。
它执行前**先剥除注释**——否则文档里"已删除的值"会把守卫自己弄红。
（这条正是本项目真实踩过的：守卫扫自己的解释性注释而永远为真，等于没有守卫。）

**再加一条**（更能体现工程判断）：**守卫文件的名字本身也要能自解释**。
主题从暗翻成浅之后，`darkOnlyTokens.test.ts` 这个名字就成了误导词，
于是改名 `themeTokens.test.ts` —— 并把"迁移三纪律"写成三条会红的断言
（边框必须是实色 / 凹陷面必须比卡片面深 / 状态色在白底过 3:1）。
**设计决策不写进守卫，就会退化成"下一个人随手改回去"。**

**员工为一等对象的前端 IA**（可深挖）：`frontend/src/views.ts` 是视图注册表的
唯一真源；首屏是 `EmployeesRoster` 卡阵，点进去是 `EmployeeWorkspace`
（对话 / 任务 / 动作账本）。员工头像是手绘的内联 SVG（共用外框），
不识别的 `employee_id` 走 **FNV-1a 确定性 identicon** 兜底 —— 新增员工无需等美术产出。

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
