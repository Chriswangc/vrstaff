# API 设计文档（企业内部知识库）

## 概述

基于 FastAPI 的 RESTful API，核心对话接口使用 SSE（Server-Sent Events）实现流式输出。安全合规信息（信息声明 / 工单时效 / 脱敏标记 / 保密提示）通过 SSE 事件单独下发，便于前端高亮展示。

---

## 端点列表

### 1. 流式对话

```
POST /api/chat
Content-Type: application/json
Accept: text/event-stream
```

**请求体**：

```json
{
  "message": "支付网关报 ERR-SYS5001 怎么处理？",
  "conversation_id": "conv_abc123"  // 可选，不传则新建对话
}
```

**响应**（SSE 流）：

```
data: {"type": "token", "content": "ERR-SYS5001", "conversation_id": "conv_abc123"}

data: {"type": "token", "content": "为", "conversation_id": "conv_abc123"}

data: {"type": "token", "content": "支付网关", "conversation_id": "conv_abc123"}

...

data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_xyz789"}

data: {"type": "safety", "disclaimer": true, "ticket_timeline": false, "sensitive_masked": false, "confidential_notice": true}
```

**SSE 事件类型**：

| type | 说明 | 额外字段 |
|------|------|---------|
| `token` | 流式输出的文本片段 | `content`, `conversation_id` |
| `done` | 回答完成 | `conversation_id`, `message_id` |
| `error` | 发生错误 | `message` |
| `safety` | 安全合规信息 | `disclaimer` (bool), `ticket_timeline` (bool), `sensitive_masked` (bool), `confidential_notice` (bool) |
| `role` | 当前回答对应的客服角色 | `name`, `badge`, `color` |
| `thinking` | 思考链路步骤 | `step`, `label`, `desc` |
| `transfer` | 建议转人工 | `reason`, `summary` |

**`role` 字段取值**（企业知识库 6 角色）：

| role | name | badge | color |
|------|------|-------|-------|
| knowledge | 知识管家 | 知 | #2563eb |
| business | 业务专家 | 业 | #0891b2 |
| troubleshoot | IT工程师 | 技 | #059669 |
| claim | 工单专员 | 单 | #d97706 |
| transfer | 接线员 | 线 | #dc2626 |
| general | 小助手 | 助 | #7c3aed |

**`safety` 字段对照 4 条安全规则**：

| 字段 | 对应规则 | 含义 |
|------|---------|------|
| `disclaimer` | 规则 1 信息声明 | 是否追加了"以最新技术文档和系统实际配置为准"声明 |
| `ticket_timeline` | 规则 2 工单时效提示 | 是否追加了 P1 4h / P2 8h / 标准 2 工作日时效提示 |
| `sensitive_masked` | 规则 3 敏感信息脱敏 | 是否执行了脱敏 |
| `confidential_notice` | 规则 4 保密提示 | 是否追加了"内部资料不得外传"保密提示 |

**设计要点**：
- 使用 `async generator` 实现 SSE 流式输出
- 每收到一个 token 就通过 SSE 推送，前端实时渲染
- 对话 ID 在首次请求时自动生成，后续请求复用
- 安全信息最后单独下发，前端可据此在消息气泡底部高亮合规提示条

---

### 2. 对话列表

```
GET /api/conversations
```

**响应**：

```json
{
  "conversations": [
    {
      "id": "conv_abc123",
      "title": "支付网关 ERR-SYS5001 排查",
      "created_at": "2026-09-01T10:30:00",
      "updated_at": "2026-09-01T10:30:45",
      "message_count": 3
    }
  ]
}
```

**设计要点**：
- `title` 由第一条用户消息自动生成（取前 20 字）
- 按 `updated_at` 降序排列
- 分页预留（demo 阶段不分页）

---

### 3. 新建对话

```
POST /api/conversations
```

**请求体**（可选）：
```json
{
  "title": "自定义标题"
}
```

**响应**：

```json
{
  "id": "conv_new456",
  "title": "自定义标题",
  "created_at": "2026-09-01T11:00:00"
}
```

**设计要点**：
- 通常不需要手动调用，`POST /api/chat` 不传 `conversation_id` 时自动创建
- 此接口用于前端"新建对话"按钮

---

### 4. 对话详情

```
GET /api/conversations/{conversation_id}
```

**响应**：

```json
{
  "id": "conv_abc123",
  "title": "支付网关 ERR-SYS5001 排查",
  "created_at": "2026-09-01T10:30:00",
  "updated_at": "2026-09-01T10:30:45",
  "messages": [
    {
      "id": "msg_001",
      "role": "user",
      "content": "支付网关报 ERR-SYS5001 怎么处理？",
      "created_at": "2026-09-01T10:30:00"
    },
    {
      "id": "msg_002",
      "role": "assistant",
      "content": "ERR-SYS5001 为支付网关超时错误，建议按以下步骤排查：1. 检查支付网关实例健康状态；2. 确认下游银行通道是否正常；3. 查看限流计数是否触发 ERR-API2003；4. 必要时切流或重启实例。若 P1 紧急请提交工单升级。\n\n> 保密提示：以上内容涉及公司内部系统信息，仅供内部技术人员参考，不得外传或用于非工作用途。\n\n---\n以上信息仅供参考，请以最新技术文档和系统实际配置为准。如有疑问，请咨询对应系统的负责团队或提交工单确认。",
      "safety": {
        "disclaimer": true,
        "ticket_timeline": false,
        "sensitive_masked": false,
        "confidential_notice": true
      },
      "created_at": "2026-09-01T10:30:30"
    }
  ]
}
```

---

### 5. 删除对话

```
DELETE /api/conversations/{conversation_id}
```

**响应**：

```json
{
  "deleted": true,
  "id": "conv_abc123"
}
```

---

### 6. 用户反馈

```
POST /api/feedback
```

**请求体**：

```json
{
  "message_id": "msg_002",
  "rating": "up",  // "up" 或 "down"
  "comment": "排查步骤很清晰"  // 可选
}
```

**响应**：

```json
{
  "received": true
}
```

---

### 7. 健康检查

```
GET /api/health
```

**响应**：

```json
{
  "status": "healthy",
  "neo4j": "connected",
  "chromadb": "connected",
  "llm": "available"
}
```

---

## 错误处理

**统一错误响应格式**：

```json
{
  "error": {
    "code": "LLM_TIMEOUT",
    "message": "LLM 服务响应超时，请稍后重试"
  }
}
```

**错误码**：

| 错误码 | HTTP 状态 | 说明 |
|--------|----------|------|
| `LLM_TIMEOUT` | 504 | LLM 调用超时 |
| `LLM_ERROR` | 502 | LLM 服务异常 |
| `NEO4J_ERROR` | 502 | 知识图谱查询失败 |
| `CHROMADB_ERROR` | 502 | 向量检索失败 |
| `INVALID_INPUT` | 400 | 输入参数无效 |
| `NOT_FOUND` | 404 | 对话不存在 |
| `INTERNAL_ERROR` | 500 | 内部未知错误 |

---

## 中间件

| 中间件 | 说明 |
|--------|------|
| CORS | 允许前端跨域访问 |
| 请求日志 | 记录每个请求的方法、路径、耗时 |
| 异常处理 | 统一捕获异常，返回标准错误格式 |
| 敏感信息脱敏 | 请求体中的手机号/身份证/银行卡自动脱敏（`app/utils/security.py`，规则 3 前置） |

---

## 典型对话示例

### 示例 A：知识查询（触发规则 1）

**请求**：
```json
{ "message": "支付网关有哪些核心功能？", "conversation_id": null }
```

**SSE 流**：
```
data: {"type": "role", "name": "知识管家", "badge": "知", "color": "#2563eb"}
data: {"type": "thinking", "step": "intent_recognition", "label": "意图识别", "desc": "分析您的问题类型"}
data: {"type": "thinking", "step": "entity_extraction", "label": "信息提取", "desc": "提取关键系统/功能实体"}
data: {"type": "thinking", "step": "knowledge_qa", "label": "知识查询", "desc": "检索内部系统知识库"}
data: {"type": "token", "content": "支付"}
data: {"type": "token", "content": "网关"}
data: {"type": "token", "content": "核心功能包括……"}
...
data: {"type": "token", "content": "支付回调（接收渠道异步通知、幂等校验）、对账、渠道路由等。"}
...
data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_001"}
data: {"type": "safety", "disclaimer": true, "ticket_timeline": false, "sensitive_masked": false, "confidential_notice": false}
```

### 示例 B：业务流程（触发规则 1 + 规则 4）

**请求**：
```json
{ "message": "订单支付流程是怎样的？", "conversation_id": "conv_abc123" }
```

**SSE 流**：
```
data: {"type": "role", "name": "业务专家", "badge": "业", "color": "#0891b2"}
data: {"type": "thinking", "step": "intent_recognition", "label": "意图识别", "desc": "分析您的问题类型"}
data: {"type": "thinking", "step": "entity_extraction", "label": "信息提取", "desc": "提取流程相关实体"}
data: {"type": "thinking", "step": "business_process", "label": "业务流程", "desc": "检索业务流程与运维制度"}
data: {"type": "token", "content": "订单"}
data: {"type": "token", "content": "支付"}
data: {"type": "token", "content": "流程如下：1. 订单中心创建订单（待支付）；2. 拉起支付网关调用渠道；3. 渠道扣款后异步回调支付网关；4. 支付回调幂等校验后回写订单状态机为已支付……"}
...
data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_002"}
data: {"type": "safety", "disclaimer": true, "ticket_timeline": false, "sensitive_masked": false, "confidential_notice": true}
```

回答末尾将包含信息声明与保密提示（因涉及内部系统流程）。

### 示例 C：故障排查（触发规则 1 + 规则 4）

**请求**：
```json
{ "message": "支付网关报 ERR-SYS5001 怎么处理？", "conversation_id": "conv_abc123" }
```

**SSE 流**：
```
data: {"type": "role", "name": "IT工程师", "badge": "技", "color": "#059669"}
data: {"type": "thinking", "step": "intent_recognition", "label": "意图识别", "desc": "分析您的问题类型"}
data: {"type": "thinking", "step": "entity_extraction", "label": "信息提取", "desc": "提取错误码与系统实体"}
data: {"type": "thinking", "step": "troubleshooting", "label": "故障排查", "desc": "检索错误码与排障知识"}
data: {"type": "token", "content": "ERR-SYS5001"}
data: {"type": "token", "content": "为"}
data: {"type": "token", "content": "支付网关超时错误，建议排查：1. 检查实例健康；2. 确认下游通道；3. 查看限流；4. 必要时切流重启。P1 紧急请提工单升级。"}
...
data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_003"}
data: {"type": "safety", "disclaimer": true, "ticket_timeline": false, "sensitive_masked": false, "confidential_notice": true}
```

回答末尾将包含信息声明与保密提示（因涉及内部系统架构）。

---

## 前端调用示例

```typescript
// api/chat.ts — 前端 SSE 调用封装

/**
 * 发送消息并处理 SSE 流式响应
 *
 * 为什么用 SSE 而不是 WebSocket？
 * - SSE 是单向的（服务端→客户端），正好匹配对话场景
 * - 比 WebSocket 更简单，不需要握手和心跳
 * - FastAPI 原生支持，实现简洁
 */
export async function sendMessage(
  message: string,
  conversationId: string | null,
  onToken: (token: string) => void,
  onDone: (conversationId: string, messageId: string) => void,
  onError: (error: string) => void,
  onSafety?: (safety: SafetyInfo) => void
): Promise<void> {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      conversation_id: conversationId,
    }),
  })

  if (!response.ok) {
    const error = await response.json()
    onError(error.error?.message || '请求失败')
    return
  }

  const reader = response.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        const data = JSON.parse(line.slice(6))
        if (data.type === 'token') {
          onToken(data.content)
        } else if (data.type === 'done') {
          onDone(data.conversation_id, data.message_id)
        } else if (data.type === 'safety') {
          onSafety?.({
            disclaimer: data.disclaimer,
            ticketTimeline: data.ticket_timeline,
            sensitiveMasked: data.sensitive_masked,
            confidentialNotice: data.confidential_notice,
          })
        } else if (data.type === 'error') {
          onError(data.message)
        }
      }
    }
  }
}
```
