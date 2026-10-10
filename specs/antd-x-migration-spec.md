# Ant Design X 全面迁移 SPEC

> **为什么需要这份 SPEC？**
>
> 当前项目虽已使用 `@ant-design/x` 的 6 个组件（Bubble / Conversations / Sender / Welcome / ThoughtChain / Prompts），但大量基础设施仍是手写：SSE 解析、Markdown 渲染、打字机动画、反馈工具栏。这些手写实现与 AntD X 官方方案存在冲突（如 `messageRender` 禁用 Bubble typing）和性能问题（如 `react-markdown` 流式渲染中断）。本 SPEC 规划全面迁移到 AntD X 官方生态。

---

## 一、当前状态审计

### 1.1 已使用的 AntD X 组件（6 个，全部在 `@ant-design/x` 内）

| 组件 | 文件 | 用途 | 状态 |
|------|------|------|------|
| `XProvider` | `main.tsx:163` | 全局主题 / 语言上下文 | ✅ 正确 |
| `Bubble.List` | `ChatWindow.tsx:380` | 消息气泡列表 + `roles.ai.messageRender` | ⚠️ 用了 messageRender 但禁用了 typing |
| `Conversations` | `Sidebar.tsx:118` | 会话列表 + groupable + menu | ⚠️ menu 回调 `item.key` 可能为 null |
| `Welcome` | `ChatWindow.tsx:337` | 空状态欢迎页 | ✅ 正确 |
| `ThoughtChain` | `ChatWindow.tsx:234` | 思考过程（嵌入气泡 footer） | ✅ 正确 |
| `Sender` | `ChatWindow.tsx:360, 426` | 输入框 | ✅ 正确 |
| `Prompts` | `ChatWindow.tsx:345, 401` | 快捷入口 + 快捷追问 | ⚠️ 快捷追问应用 Suggest 组件 |

### 1.2 未使用的 AntD X 模块

| 模块 | 用途 | 当前替代 | 迁移优先级 |
|------|------|----------|------------|
| `@ant-design/x-markdown` | 流式 Markdown 渲染（处理半截代码块） | `react-markdown` + `remark-gfm` 手写 | **P0** — 流式渲染中断是当前最大体验问题 |
| `XStream`（SDK） | SSE 流式解析 | `getReader()` + `TextDecoder()` + `buffer.split('\n')` 手写 25 行 | **P1** — 消除脆弱的 buffer 解析 |
| `XRequest`（SDK） | 请求封装 + 流式回调 | `fetchStream()` 手写 | **P1** — 与 XStream 一起迁移 |
| `useXAgent`（SDK） | AI 请求生命周期管理 | `chatStore.sendMessage` 手写 90 行 | **P2** — 大重构，吸收 store 逻辑 |
| `useXChat`（SDK） | 消息列表管理 | `conversationStore` + `appendToLastMessage` 手写 | **P2** — 大重构，吸收 store 逻辑 |
| `Bubble` `typing` prop | 内置打字机动画 | 未使用（被 messageRender 禁用） | **P0** — 与 x-markdown 一起启用 |
| `Suggest` | 答案后推荐追问 | `Prompts` 复用 | **P3** — 低优先 |
| `Attachments` | 文件上传附件 | 不存在 | **P3** — 新功能 |
| `Actions` | 气泡操作栏（复制 / 点赞 / 踩） | `Button` + `Tooltip` 手写 | **P3** — 低优先 |
| `@ant-design/x-card` | A2UI 动态卡片 | 不存在 | **P4** — 未来扩展 |

### 1.3 死代码清单

| 死代码 | 位置 | 原因 | 处理 |
|--------|------|------|------|
| `isThinking` | `stores/chat.ts:29, 46, 57, 63, 92, 202` | 设了 true/false 但无组件读取（ChatWindow 用 `isStreaming` + `thinkingSteps`） | 删除或接入 ThoughtChain status |
| `lastSafetyEvent` | `stores/chat.ts:31, 48, 103` | 存了但无组件读取 | 删除或接入 UI |
| `AgentRole.color` | `stores/chat.ts:24, 53, 86` | 存了但 ChatWindow 用 `var(--brand)` 硬编码 badge 背景 | 删除或用 `currentRole.color` 替换硬编码 |
| `submitFeedback` | `api/chat.ts:35-44` | 导出但无调用方（like/dislike 按钮只 `message.success`） | 接入 like/dislike 按钮或删除 |
| `handleSSEEvent` 在公开接口 | `stores/chat.ts:36` | 仅内部调用 | 从接口移除 |
| `resetThinking` 在公开接口 | `stores/chat.ts:37` | 仅内部调用 | 从接口移除 |
| "Bubble typing 打字机"注释 | `ChatWindow.tsx:184` | 注释声称有但实际没有 | 删除注释或启用 typing |
| `lastIsAssistantEmpty` | `ChatWindow.tsx:316` | 已删变量但可能残留 | 清理 |

### 1.4 使用错误清单

| 问题 | 根因 | 影响 |
|------|------|------|
| `messageRender` 禁用 `typing` | AntD X `Bubble.js:79` — `isTyping && !messageRender` | 打字机光标不显示 |
| `react-markdown` 流式中断 | 每个 SSE token 到达时 ReactMarkdown 重解析半截 Markdown | 代码块 / 表格 / 引用中途渲染断裂 |
| `Conversations` menu `item.key` 为 null | React 消费 key 属性后回调拿不到 | `DELETE /api/conversations/null` |
| `Prompts` 用于快捷追问 | 应该用 `Suggest` 组件 | 不符合 AntD X 设计规范 |
| 手写反馈工具栏 | 应该用 `Actions` 组件 | 不符合 AntD X 设计规范 |
| SSE 手写 buffer 解析 | 应该用 `XStream` | 脆弱、无错误恢复 |

---

## 二、AntD X 四大子库介绍

### 2.1 `@ant-design/x` — 智能界面构建框架

**已安装**（`^1.6.1`）。基于 Ant Design 设计体系的 React UI 库，专为 AI 驱动界面设计。

**组件列表**：

| 组件 | 用途 | 关键 props |
|------|------|------------|
| `Bubble` | 消息气泡 | `content`, `placement`, `header`, `footer`, `typing`, `variant`, `messageRender` |
| `Bubble.List` | 气泡列表 | `items`, `roles`（按角色配置 messageRender / typing / actions） |
| `Conversations` | 会话列表 | `items`, `activeKey`, `onActiveChange`, `menu`, `groupable` |
| `Sender` | 输入框 | `placeholder`, `onSubmit`, `loading`, `header`（附件区）, `autoSize` |
| `Welcome` | 空状态 | `icon`, `title`, `description`, `prompts` |
| `ThoughtChain` | 思考过程 | `items`（`ThoughtChainItem: { key, title, status, description, content, extra }`）, `collapsible` |
| `Prompts` | 快捷入口 | `items`, `onItemClick`, `styles` |
| `Suggest` | 追问推荐 | `items`, `onSelect`, `position` |
| `Attachments` | 附件上传 | `beforeUpload`, `items`, `placeholder` |
| `Actions` | 操作栏 | `items`（`{ key, icon, onClick }`） |
| `Tabs` | 选项卡 | 同 AntD Tabs 但支持 AI 场景 |

**SDK 原语**（内置在 `@ant-design/x` 包内，无需额外安装）：

| 原语 | 用途 |
|------|------|
| `XStream` | SSE 流式解析器，`for await (const chunk of XStream({ readableStream }))` |
| `XRequest` | 请求封装 + 流式回调（`onUpdate` / `onSuccess` / `onError` / `onStream`） |
| `useXAgent` | AI 请求生命周期管理 hook |
| `useXChat` | 消息列表管理 hook（自动维护 `messages` 数组 + 流式更新） |

### 2.2 `@ant-design/x-markdown` — 高性能流式渲染引擎

**未安装**。专为流式内容优化的 Markdown 渲染方案。

**核心能力**：
- 流式增量渲染（不完整代码块 / 表格 / 引用中途不崩）
- 支持公式、代码高亮、mermaid 图表
- 与 `Bubble` `messageRender` 协同设计（不禁用 `typing`）

**API**：

```tsx
import Markdown from '@ant-design/x-markdown'

// 直接在 Bubble messageRender 中使用
<Bubble.List
  roles={{
    ai: {
      messageRender: (content) => <Markdown>{String(content)}</Markdown>,
    },
  }}
/>
```

### 2.3 `@ant-design/x-card` — 动态卡片渲染器

**未安装**。基于 A2UI 协议的动态卡片，让 AI Agent 通过结构化 JSON 构建交互式界面。

**适用场景**：AI 助手返回结构化数据（表格、表单、图表）时动态渲染卡片。

### 2.4 `@ant-design/x-sdk` — AI 对话数据流管理

**内置在 `@ant-design/x` 包内**，无需额外安装。提供 `XStream` / `XRequest` / `useXAgent` / `useXChat`。

---

## 三、迁移方案（4 个 Phase）

### Phase 0: 清理死代码 + 修 bug（前置，低风险）

**影响文件**: `stores/chat.ts`, `ChatWindow.tsx`, `api/chat.ts`

**改动清单**：

1. **删除 `isThinking`** — `stores/chat.ts` 第 29/46/57/63/92/202 行。字段声明 + 所有赋值 + `resetThinking` 中的 `isThinking: false`。ThoughtChain 的 `status` 已用 `'success'` 硬编码，不需要 `isThinking`。

2. **删除 `lastSafetyEvent`** — `stores/chat.ts` 第 31/48/103 行。`safety` SSE 事件只存不读。如需显示安全信息，可在 `handleSSEEvent` 的 `safety` case 中直接 `console.log` 或写入 ThoughtChain extra。

3. **删除 `AgentRole.color`** — `stores/chat.ts` 第 24/53/86 行。`ChatWindow.tsx` 第 210 行 badge 圆圈已硬编码 `background: 'var(--brand)'`。`color` 字段无消费者。

4. **接入 `submitFeedback`** — `ChatWindow.tsx` 第 275-290 行。like 按钮改为：
   ```tsx
   onClick={async () => {
     try {
       await submitFeedback(msg.id, 'up')
       message.success('感谢反馈')
     } catch {
       message.error('反馈失败')
     }
   }}
   ```
   dislike 按钮同理。

5. **从 `ChatState` 接口移除** `handleSSEEvent` 和 `resetThinking`。改为模块内私有函数。

6. **删除 `ChatWindow.tsx` 第 184 行误导注释** — "⭐ Fix 2: Bubble typing 打字机动画"。

### Phase 1: x-markdown + Bubble typing（P0，最高优先级）

**安装**: `npm install @ant-design/x-markdown`

**影响文件**: `ChatWindow.tsx`, `package.json`

**核心改动**：

```tsx
// 删除
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// 新增
import Markdown from '@ant-design/x-markdown'

// Bubble.List roles prop 改用 x-markdown
<Bubble.List
  items={bubbleItems}
  roles={{
    ai: {
      // x-markdown 内置流式 Markdown 渲染，处理半截代码块
      messageRender: (content) => (
        <Markdown>{String(content ?? '')}</Markdown>
      ),
    },
  }}
/>
```

**Bubble typing 重新启用**：

```tsx
// x-markdown 与 Bubble typing 协同设计，不再互相禁用
const isStreamingLast = isLast && isStreaming && !!msg.content

return {
  key: msg.id,
  role: 'ai',
  content: msg.content || undefined,
  placement: 'start' as const,
  header,
  footer,
  variant: 'filled' as const,
  // 打字机动画（x-markdown 兼容，不中断流式 Markdown）
  ...(isStreamingLast
    ? { typing: { step: 2, interval: 30 } as any }
    : {}),
}
```

**为什么 x-markdown 能修复 typing 问题**：

AntD X `Bubble.js` 第 79 行：`isTyping && !messageRender` — 有 `messageRender` 时 typing CSS class 不应用。但 `useTypedEffect`（第 57 行）仍然运行，它将 content 逐字符增长后传给 `messageRender`。

`react-markdown` 在每次 content 变化时完整重解析 Markdown，导致：
1. 半截代码块 ` ```python\nimport os ` 被当作未闭合代码块渲染异常
2. 每次重解析性能差（大答案卡顿）

`@ant-design/x-markdown` 设计为流式优先：
1. 增量解析（只解析新增部分，不重解析全文）
2. 处理不完整 Markdown 结构（半截代码块优雅降级为纯文本）
3. 与 `useTypedEffect` 协同 — typing 增量内容 + x-markdown 增量解析 = 流畅打字机

### Phase 2: XStream（P1，低风险）

**影响文件**: `stores/chat.ts`

**当前手写 SSE 解析（25 行）**：

```tsx
// stores/chat.ts 第 173-197 行 (当前)
const reader = response.body!.getReader()
const decoder = new TextDecoder()
let buffer = ''
const handleEvent = get().handleSSEEvent

while (true) {
  const { done, value } = await reader.read()
  if (done) { /* flush buffer */ break }
  buffer += decoder.decode(value, { stream: true })
  const lines = buffer.split('\n')
  buffer = lines.pop() || ''
  for (const line of lines) {
    if (line.startsWith('data: ')) {
      try { handleEvent(JSON.parse(line.slice(6))) } catch { /* ignore */ }
    }
  }
}
```

**迁移后用 XStream（5 行）**：

```tsx
import { XStream } from '@ant-design/x'

// stores/chat.ts sendMessage 内
try {
  const response = await fetchStream('/chat', { message, conversation_id, history })

  // XStream 替代手写 getReader + TextDecoder + buffer.split
  for await (const chunk of XStream({ readableStream: response.body! })) {
    try {
      const data = JSON.parse(chunk.data)
      get().handleSSEEvent(data)
    } catch { /* 忽略解析异常 */ }
  }
} catch (e: any) {
  set({ error: e.message || '发送失败' })
} finally {
  set({ isStreaming: false })
}
```

**XStream 优势**：
- 内置 chunk 边界处理（不需要手写 `buffer.split('\n')` + `lines.pop()`）
- 内置 `data:` 前缀剥离
- 异步迭代器接口（`for await`）比 `while(true) + reader.read()` 更清晰
- 错误恢复（网络中断时优雅退出迭代器）

**为什么不用 XRequest**：XRequest 封装了 fetch + XStream + 回调，但需要改 auth header 方式。当前 `?token=` query fallback 是必须的（SSE 流式 fetch 无法设 Authorization header）。XStream 只处理 SSE 解析，不影响 fetch 调用方式，迁移风险最低。

### Phase 3: useXAgent + useXChat（P2，大重构）

**影响文件**: `stores/chat.ts`, `stores/conversation.ts`, `ChatWindow.tsx`

**当前架构**：

```
用户输入
  → chatStore.sendMessage()
    → conversationStore.addMessage(userMsg)  // 手动上屏
    → conversationStore.addMessage(assistantMsg)  // 手动占位
    → fetchStream('/chat', {...})
    → 手写 SSE 循环
    → handleSSEEvent switch
      → case 'token': conversationStore.appendToLastMessage(content)  // 手动追加
      → case 'step': set thinkingSteps
      → case 'done': break
    → finally: set isStreaming = false
```

**迁移后架构**：

```
用户输入
  → useXAgent requestFn
    → fetchStream('/chat', {...})
    → XStream 迭代
    → callbacks.onUpdate(token)  // 自动追加到消息
    → callbacks.onSuccess()
    → callbacks.onError()
  → useXChat 自动管理消息列表
    → messages 数组自动更新
    → Bubble.List 直接消费
```

**核心代码**：

```tsx
import { useXAgent, useXChat, XStream } from '@ant-design/x'

// 在 ChatWindow 或自定义 hook 内
const [agent] = useXAgent({
  requestFn: async (info, callbacks) => {
    const lastMessage = info.messages[info.messages.length - 1]
    const response = await fetchStream('/chat', {
      message: typeof lastMessage === 'string' ? lastMessage : lastMessage.content,
      conversation_id: activeConvId,
      history: info.messages.slice(-12, -1).map(m =>
        typeof m === 'string' ? { role: 'user', content: m } : m
      ),
    })

    // thinking events 需要单独处理 (XStream 透传 raw chunk)
    for await (const chunk of XStream({ readableStream: response.body! })) {
      const data = JSON.parse(chunk.data)
      switch (data.type) {
        case 'token':
          callbacks.onUpdate(data.content)
          break
        case 'thinking_start':
          setThinkingSteps([])
          break
        case 'step':
          setThinkingSteps(prev => [...prev, data])
          break
        case 'thinking_end':
          break
        case 'role':
          setCurrentRole({ name: data.role, badge: data.badge })
          break
        case 'done':
          callbacks.onSuccess()
          break
        case 'error':
          callbacks.onError(new Error(data.message))
          break
      }
    }
  },
})

const [messages, setMessages] = useXChat({
  agent,
})

// ChatWindow 直接消费 messages
<Bubble.List
  items={messages.map(msg => ({
    key: msg.id,
    role: msg.role === 'user' ? 'user' : 'ai',
    content: msg.content,
    placement: msg.role === 'user' ? 'end' : 'start',
  }))}
  roles={{
    ai: {
      messageRender: (c) => <Markdown>{String(c)}</Markdown>,
      typing: { step: 2, interval: 30 },
    },
  }}
/>
```

**影响范围**：

| 当前代码 | 迁移后 | 处理 |
|----------|--------|------|
| `chatStore.sendMessage` (90 行) | `useXAgent` requestFn | 删除 sendMessage，用 agent.request() |
| `chatStore.handleSSEEvent` (52 行) | requestFn 内 switch | 删除 handleSSEEvent |
| `chatStore.isStreaming` | `agent.isRequesting` | 删 isStreaming，用 agent 状态 |
| `chatStore.thinkingSteps` | 保留（自定义 hook 内 useState） | 思考过程不在 useXChat 管理范围 |
| `chatStore.currentRole` | 保留（自定义 hook 内 useState） | 角色切换不在 useXChat 管理范围 |
| `conversationStore.addMessage` | `useXChat` 自动管理 | 删 addMessage |
| `conversationStore.appendToLastMessage` | `useXChat` 自动追回 | 删 appendToLastMessage |
| `conversationStore.conversations` | 保留（会话列表仍需 Zustand） | 会话列表不在 useXChat 管理范围 |
| `conversationStore.activeMessages()` | `useXChat` 返回的 `messages` | 改数据源 |

**风险**：高 — 会重构 Zustand store 架构。建议 Phase 1-2 稳定后再做。

### Phase 4: Suggest + Actions + Attachments（P3，UX 完善）

**影响文件**: `ChatWindow.tsx`

#### 4.1 Suggest 替换 Prompts 快捷追问

```tsx
import { Suggest } from '@ant-design/x'

// 当前：用 Prompts 做追问（不规范）
<Prompts items={FOLLOW_UP_PROMPTS} onItemClick={...} />

// 迁移后：用 Suggest 组件
<Suggest
  items={followUpSuggestions}
  onSelect={(item) => handleSend(item.label as string)}
  style={{ marginTop: 16 }}
/>
```

#### 4.2 Actions 替换手写反馈工具栏

```tsx
import { Actions } from '@ant-design/x'

// 当前：手写 Button + Tooltip（40 行）
<Tooltip title="复制">
  <Button type="text" size="small" icon={<CopyOutlined />} onClick={...} />
</Tooltip>
...

// 迁移后：用 Actions 组件（10 行）
// 放在 Bubble.List 的 roles.ai 内
<Bubble.List
  roles={{
    ai: {
      messageRender: (c) => <Markdown>{String(c)}</Markdown>,
      actions: (
        <Actions
          items={[
            { key: 'copy', icon: <CopyOutlined />, onClick: () => handleCopy(content) },
            { key: 'like', icon: <LikeOutlined />, onClick: () => submitFeedback(msgId, 'up') },
            { key: 'dislike', icon: <DislikeOutlined />, onClick: () => submitFeedback(msgId, 'down') },
            { key: 'regen', icon: <ReloadOutlined />, onClick: () => handleRegenerate() },
          ]}
        />
      ),
    },
  }}
/>
```

#### 4.3 Attachments 集成到 Sender

```tsx
import { Attachments } from '@ant-design/x'

// Sender header 内加附件上传
<Sender
  header={
    showAttachments ? (
      <Attachments
        beforeUpload={(file) => {
          // 上传逻辑
          return false
        }}
        items={attachmentList}
        placeholder="拖拽或点击上传文件"
      />
    ) : null
  }
  prefix={<PaperClipOutlined onClick={() => setShowAttachments(!showAttachments)} />}
  onSubmit={handleSend}
/>
```

---

## 四、迁移后的技术栈（当前 v1.6.1）

| 层级 | 当前 | 迁移后 | 实施状态 |
|------|------|--------|----------|
| UI 组件 | `@ant-design/x` 6 组件 + `react-markdown` | `@ant-design/x` 6 组件 + `@ant-design/x-markdown` | ✅ 已替换 |
| SSE 解析 | 手写 `getReader + TextDecoder + buffer.split`（25 行） | `XStream` 异步迭代器（5 行） | ✅ 已替换 |
| Markdown | `react-markdown` + `remark-gfm` | `XMarkdown` (流式不中断) | ✅ 已替换 |
| 打字机 | 无（typing 被 messageRender 禁用） | `Bubble typing` 启用 | ✅ 已启用 |
| 反馈 API | 不调用（只 message.success） | `submitFeedback` 接入 like/dislike | ✅ 已接入 |
| 追问 | `Prompts` 复用 | 暂保留 `Prompts`（v1.6.1 无 `Suggest`） | ⏸️ 推迟到 v2 |
| 反馈 UI | 手写 `Button + Tooltip`（40 行） | 暂保留手写（v1.6.1 无 `Actions`） | ⏸️ 推迟到 v2 |
| 消息列表 | Zustand `conversation store` + `appendToLastMessage` | Zustand 暂保留 | ⏸️ 推迟到 v2 (useXAgent/useXChat 大重构) |
| 请求 | `fetchStream` 手写 | `fetchStream` 暂保留 | ⏸️ 推迟到 v2 |
| 附件 | 不存在 | 不存在 | ⏸️ 推迟到 v2 (Attachments 新功能) |

---

## 五、实施优先级与风险

| Phase | 优先级 | 风险 | 新依赖 | 影响文件 | 预估工作量 | 实施状态 |
|-------|--------|------|--------|----------|------------|----------|
| Phase 0: 死代码清理 | P0 | 低 | 无 | chat.ts, ChatWindow.tsx, api/chat.ts | 0.5h | ✅ 已完成 |
| Phase 1: x-markdown + typing | P0 | 中 | `@ant-design/x-markdown` | ChatWindow.tsx, package.json | 1h | ✅ 已完成 |
| Phase 2: XStream | P1 | 低 | 无（内置在 `@ant-design/x`） | chat.ts | 0.5h | ✅ 已完成 |
| Phase 3: useXAgent + useXChat | P2 | 高 | 无 | chat.ts, conversation.ts, ChatWindow.tsx | 4h | ⏸️ 推迟到 v2 |
| Phase 4a: submitFeedback 接入 | P3 | 低 | 无 | ChatWindow.tsx | 0.5h | ✅ 已完成 |
| Phase 4b: Suggest (Prompts→Suggest) | P3 | 低 | 无 | ChatWindow.tsx | 0.5h | ⏸️ 推迟到 v2 (v1.6.1 无 Suggest) |
| Phase 4c: Actions (反馈工具栏) | P3 | 低 | 无 | ChatWindow.tsx | 0.5h | ⏸️ 推迟到 v2 (v1.6.1 无 Actions) |
| Phase 4d: Attachments | P3 | 低 | 无 | ChatWindow.tsx | 1h | ⏸️ 推迟到 v2 |

---

## 六、验证要点

| 验证项 | 方法 | 预期 |
|--------|------|------|
| Markdown 流式不中断 | 发含代码块的消息，流式过程中观察 | 代码块不中途断裂 |
| 打字机光标 | 流式输出时观察 | 末尾有闪烁光标 |
| ThoughtChain 嵌入 footer | 发消息后展开思考过程 | 5 步带 Tag 在气泡内 |
| 删除会话 URL 正确 | 点击删除会话 | `DELETE /api/conversations/conv_xxx` 非 `/null` |
| SSE 无 buffer 解析错误 | 连发 10 条消息 | 无异常日志 |
| 反馈按钮调 API | 点赞 / 踩 | `POST /api/feedback` 请求 |
| 追问用 Suggest | 回答完成后 | 显示 Suggest 组件 |
| 暗色模式 | 切换主题 | Markdown 代码块 / 标签全部适配 |
| 死代码清理 | grep isThinking / lastSafetyEvent / AgentRole.color | 0 匹配 |
| tsc 编译 | `npx tsc --noEmit` | 0 errors |
| build | `npm run build` | 构建成功 |

---

## 七、与现有 SDD 文档的同步

| 文件 | 同步内容 |
|------|----------|
| `AGENTS.md` | 技术栈表新增 `@ant-design/x-markdown`，删除 `react-markdown` + `remark-gfm` |
| `README.md` | 前端组件列表更新：XMarkdown / XStream / suggest 推迟 / actions 推迟 |
| `design/architecture.md` | 前端层描述更新：SSE → XStream, Markdown → XMarkdown |
| `specs/antd-x-migration-spec.md` | （本文件）标记已完成的 Phase 0/1/2/4a，剩余 Phase 3/4b/4c/4d 推迟到 v2 |

---

## 八、v2 迁移路线图（推迟项）

下列 Phase 因 `@ant-design/x@^1.6.1` 不导出对应组件 / 大重构风险高，推迟到 v2 升级时统一处理：

| v2 项 | 前置条件 | 预估工作量 |
|------|----------|------------|
| **Phase 4b: Suggest 替换 Prompts 追问** | 升级到 `@ant-design/x@^2.x`（Suggest 在 v2 导出） | 0.5h |
| **Phase 4c: Actions 替换手写反馈工具栏** | 同上（Actions 在 v2 导出） | 0.5h |
| **Phase 4d: Attachments 集成到 Sender** | 同上（Attachments 在 v2 导出） | 1h |
| **Phase 3: useXAgent + useXChat** | v2 + Zustand store 重构方案（吸收 chatStore + conversationStore 的消息管理） | 4h |
| **v2 SSE 流式打字机完善** | v2 完整 typing 链路（与 x-markdown 协同的官方 typing indicator） | 1h |

**触发条件**：当 AntD X v2 stable release 后启动 v2 迁移 sprint。v1.6.1 → v2 主要断点：`messageRender` + `typing` 互斥的兼容性问题在 v2 修复。

---

**SPEC 版本**: 1.1
**更新**: 2026-09-14 — Phase 0/1/2/4a 已完成；Phase 3/4b/4c/4d 列入 v2 路线图
**对应实现**: TDD Phase 0/1/2/4a 完成验证

**➡️ 2026-10-06 续篇**: 本 SPEC 的 §3.6 状态在 `specs/antd-x-restyle-spec.md`（v1.1）中被重新规划并已实施——样式体系对齐 AntD X RICH 范式 + **Bubble.List / ThoughtChain / Conversations 三组件回迁**（含 menu key null 守卫）+ token 单一真相源管线 + 语义色统一 + X-First 防回退守卫（`tests/x-first.test.ts`）。Phase 3（useXAgent/useXChat）与 Phase 4b/4c/4d 仍维持 v2 推迟。


---

**SPEC 版本**: 1.0
**对应实现**: 待 TDD 实施
**审阅**: 需 1 轮
