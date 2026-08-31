# API 设计文档（保险垂类）

## 概述

基于 FastAPI 的 RESTful API，核心对话接口使用 SSE（Server-Sent Events）实现流式输出。安全合规信息（保险合同声明 / 理赔时效 / 投资风险 / 脱敏标记）通过 SSE 事件单独下发，便于前端高亮展示。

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
  "message": "重疾理赔需要什么材料？",
  "conversation_id": "conv_abc123"  // 可选，不传则新建对话
}
```

**响应**（SSE 流）：

```
data: {"type": "token", "content": "重疾", "conversation_id": "conv_abc123"}

data: {"type": "token", "content": "理赔", "conversation_id": "conv_abc123"}

data: {"type": "token", "content": "需要", "conversation_id": "conv_abc123"}

...

data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_xyz789"}

data: {"type": "safety", "disclaimer": true, "claim_timeline": true, "sensitive_masked": false, "investment_risk": false}
```

**SSE 事件类型**：

| type | 说明 | 额外字段 |
|------|------|---------|
| `token` | 流式输出的文本片段 | `content`, `conversation_id` |
| `done` | 回答完成 | `conversation_id`, `message_id` |
| `error` | 发生错误 | `message` |
| `safety` | 安全合规信息 | `disclaimer` (bool), `claim_timeline` (bool), `sensitive_masked` (bool), `investment_risk` (bool) |
| `role` | 当前回答对应的客服角色 | `name`, `badge`, `color` |
| `thinking` | 思考链路步骤 | `step`, `label`, `desc` |
| `transfer` | 建议转人工 | `reason`, `summary` |

**`role` 字段取值**（保险垂类 7 角色）：

| role | name | badge | color |
|------|------|-------|-------|
| product | 保险销售 | 销 | #2563eb |
| troubleshoot | IT支持 | 技 | #059669 |
| order | 保单员 | 单 | #d97706 |
| policy | 法务 | 法 | #475569 |
| claim | 理赔员 | 赔 | #0891b2 |
| transfer | 接线员 | 线 | #dc2626 |
| general | 机器人 | 机 | #7c3aed |

**`safety` 字段对照 4 条安全规则**：

| 字段 | 对应规则 | 含义 |
|------|---------|------|
| `disclaimer` | 规则 1 保险合同声明 | 是否追加了合同声明 |
| `claim_timeline` | 规则 2 理赔时效提示 | 是否追加了理赔时效提示 |
| `sensitive_masked` | 规则 3 敏感信息脱敏 | 是否执行了脱敏 |
| `investment_risk` | 规则 4 投资风险提示 | 是否追加了投资风险提示 |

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
      "title": "重疾理赔材料咨询",
      "created_at": "2026-08-31T10:30:00",
      "updated_at": "2026-08-31T10:30:45",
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
  "created_at": "2026-08-31T11:00:00"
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
  "title": "重疾理赔材料咨询",
  "created_at": "2026-08-31T10:30:00",
  "updated_at": "2026-08-31T10:30:45",
  "messages": [
    {
      "id": "msg_001",
      "role": "user",
      "content": "重疾理赔需要什么材料？",
      "created_at": "2026-08-31T10:30:00"
    },
    {
      "id": "msg_002",
      "role": "assistant",
      "content": "重疾险理赔一般需要准备以下材料：1. 理赔申请书；2. 重大疾病确诊证明书（二级及以上医院出具）；3. 门诊/住院病历；4. 被保险人身份证；5. 受益人银行账户信息……\n\n> 理赔时效提示：简单案件 3-5 个工作日，常规 5-15 个工作日，复杂案件 30 日内核定。达成协议后 10 日内赔款到账。\n\n---\n以上信息仅供参考，具体保障内容、责任免除及理赔条件以保险合同条款为准。如有疑问，请联系您的保险顾问或拨打客服热线确认。",
      "safety": {
        "disclaimer": true,
        "claim_timeline": true,
        "sensitive_masked": false,
        "investment_risk": false
      },
      "created_at": "2026-08-31T10:30:30"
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
  "comment": "材料清单很详细"  // 可选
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

### 示例 A：产品咨询（触发规则 1 + 规则 4）

**请求**：
```json
{ "message": "康宁终身重疾险保哪些病？", "conversation_id": null }
```

**SSE 流**：
```
data: {"type": "role", "name": "保险销售", "badge": "销", "color": "#2563eb"}
data: {"type": "thinking", "step": "intent_recognition", "label": "意图识别", "desc": "分析您的问题类型"}
data: {"type": "thinking", "step": "entity_extraction", "label": "信息提取", "desc": "提取关键保险实体"}
data: {"type": "thinking", "step": "product_qa", "label": "产品查询", "desc": "检索保险产品知识库"}
data: {"type": "token", "content": "康宁"}
data: {"type": "token", "content": "终身"}
data: {"type": "token", "content": "重大疾病保险"}
...
data: {"type": "token", "content": "提供 120 种重大疾病确诊即赔保障，按基本保额 100% 给付……"}
...
data: {"type": "done", "conversation_id": "conv_abc123", "message_id": "msg_001"}
data: {"type": "safety", "disclaimer": true, "claim_timeline": false, "sensitive_masked": false, "investment_risk": false}
```

### 示例 B：理赔服务（触发规则 1 + 规则 2）

见上文「流式对话」与「对话详情」示例：`disclaimer=true, claim_timeline=true`。

### 示例 C：投资型产品（触发规则 1 + 规则 4）

**请求**：
```json
{ "message": "福禄年金险多少岁可以开始领钱？", "conversation_id": "conv_abc123" }
```

**安全事件**：
```
data: {"type": "safety", "disclaimer": true, "claim_timeline": false, "sensitive_masked": false, "investment_risk": true}
```

回答末尾将包含投资风险提示："年金险……不保证收益，演示利益基于精算假设，过往业绩不代表未来表现。"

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
            claimTimeline: data.claim_timeline,
            sensitiveMasked: data.sensitive_masked,
            investmentRisk: data.investment_risk,
          })
        } else if (data.type === 'error') {
          onError(data.message)
        }
      }
    }
  }
}
```
