# 知识图谱 Schema 设计（企业内部知识库）

## 设计理念

> **为什么用知识图谱而不是纯向量检索？**
>
> 向量检索只能理解"语义相似"（比如 "支付网关" 和 "支付服务"），但不理解结构化关系。
> 知识图谱可以回答"支付网关有哪些功能"、"错误码 ERR-SYS5001 对应哪个 FAQ"、"DBA 组负责哪些系统" 这类需要关系推理的问题。
> GraphRAG 的核心思想就是：向量检索 + 图谱扩展，两者互补。

---

## 节点类型（8 种）

### Product（内部系统）

公司内部的核心业务系统 / 中间件 / 基础设施。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 系统名称（唯一） |
| category | str | 分类：order/payment/user/mq/config/cicd/monitor/auth/other |
| status | str | 状态：active/deprecated/coming_soon |
| description | str | 系统简介 |

**示例数据**：
- 订单中心 (order, active)：负责订单创建、状态流转、履约编排
- 支付网关 (payment, active)：对接多渠道支付、回调处理、对账
- 用户中心 (user, active)：账号、权限、用户画像
- 消息队列 (mq, active)：异步解耦、削峰填谷、事件驱动
- 配置中心 (config, active)：动态配置下发、灰度开关
- CI-CD 流水线 (cicd, active)：代码构建、自动化测试、灰度发布

---

### Feature（系统功能）

内部系统包含的功能模块 / 核心能力。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 功能名称 |
| module | str | 所属模块：order/payment/user/mq/config/cicd/monitor/auth |
| description | str | 功能说明 |
| tier | str | 适用系统：订单中心/支付网关/用户中心/消息队列/配置中心/CI-CD 流水线 |

**示例数据**：
- 支付回调 (payment, 支付网关)：接收渠道异步通知、幂等校验、订单状态回写
- 订单状态机 (order, 订单中心)：待支付/已支付/已发货/已完成/已关闭 状态流转
- 权限校验 (auth, 用户中心)：接口鉴权、数据权限、操作权限三级校验
- 灰度发布 (cicd, CI-CD 流水线)：按流量/用户标签灰度放量，支持一键回滚
- 告警规则 (monitor, 监控)：阈值告警、同比环比、异常检测

---

### FAQ（常见问题）

预定义的内部知识和排障问答。

| 属性 | 类型 | 说明 |
|------|------|------|
| question | str | 问题标题 |
| answer | str | 答案内容 |
| category | str | 分类：system(系统)/process(流程)/troubleshoot(排障)/ops(运维)/permission(权限) |
| tags | list[str] | 标签 |
| priority | int | 优先级 1-5 |

**示例数据**：
- "订单支付流程是怎样的？" (process, priority=5)：下单 → 拉起支付 → 渠道扣款 → 支付回调 → 订单状态机流转
- "ERR-SYS5001 怎么处理？" (troubleshoot, priority=5)：支付网关超时，检查实例健康与下游通道
- "如何申请权限？" (permission, priority=4)：提交工单 → 审批 → DBA/运维开通
- "灰度发布怎么操作？" (process, priority=4)：灰度配置 → 灰度验证 → 全量发布

---

### ErrorCode（错误码）

内部系统（支付 / 订单 / 数据库 / 鉴权 / 接口）的错误码及含义。前缀分组：SYS=系统级、DB=数据库、AUTH=鉴权、API=接口、OPS=运维。

| 属性 | 类型 | 说明 |
|------|------|------|
| code | str | 错误码（唯一） |
| message | str | 错误信息 |
| severity | str | 严重程度：info/warning/error/critical |
| cause | str | 常见原因 |
| solution | str | 解决方案 |

**示例数据**：
- ERR-SYS5001: "支付网关超时" (critical, "下游渠道响应超时或实例过载")
- ERR-DB3002: "数据库连接池耗尽" (critical, "连接泄漏或突发流量打满连接池")
- ERR-AUTH1001: "鉴权失败" (error, "Token 过期或权限不足")
- ERR-API2003: "接口限流" (warning, "QPS 超过限流阈值 1000 次/秒")

---

### Policy（运维制度）

公司内部技术管理制度、规范、流程要求。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 制度名称（唯一） |
| category | str | 分类：release_mgmt(发布管理)/on_duty(值班)/emergency(应急预案)/permission(权限申请)/data_governance(数据治理)/security(安全)/change_mgmt(变更管理) |
| content | str | 制度内容摘要 |
| effective_date | str | 生效日期 |
| source_url | str | 原文链接 |

**示例数据**：
- 发布管理制度 (release_mgmt, "发布窗口周一至周四 10:00-18:00，禁止周五及节前发布")
- 值班制度 (on_duty, "7x24 轮值，P1 事故 15 分钟内响应，值班人负责首响应与升级")
- 应急预案 (emergency, "P1 事故：先止损再排查，优先切流/回滚，保留现场")
- 权限申请流程 (permission, "提工单 → 直属上级审批 → DBA/运维执行 → 留痕审计")

---

### Department（技术团队）

负责特定内部系统的技术团队 / 岗位组。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 团队名称 |
| responsibility | str | 职责范围 |
| contact | str | 联系方式（值班群/工单平台） |

**示例数据**：
- 研发部 (业务系统开发、需求落地、线上问题修复)
- 运维部 (系统部署、监控告警、值班响应、容量规划)
- DBA 组 (数据库变更、慢查询优化、数据订正、备份恢复)
- 测试部 (测试用例、自动化回归、发布卡点)

---

### Restriction（系统限制）

内部系统的配置限制、性能边界、操作约束。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 限制名称 |
| value | str | 限制值 |
| unit | str | 单位 |
| description | str | 说明 |

**示例数据**：
- API 限流 (1000, "次/秒", "支付网关接口默认限流，超限返回 ERR-API2003")
- DB 连接池 (200, "个", "支付网关数据库连接池上限，超限报 ERR-DB3002")
- 发布窗口 (周一至周四, "10:00-18:00", "禁止周五及节前发布，对应发布管理制度")
- 灰度比例 (10, "%", "灰度发布初始流量比例，验证通过后逐步放量")

---

### PricePlan（SLA 等级）

工单 / 服务的 SLA 等级与响应时效承诺。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 等级名称 |
| price | float | 保留字段（企业内部不收钱，对齐管线字段） |
| currency | str | 货币 |
| billing_cycle | str | 计费周期：sla_4h/sla_8h/sla_2day |
| user_range | str | 适用范围 |

**示例数据**：
- P1 紧急 (0, CNY, sla_4h, "生产事故/P0 故障") → 4 小时内响应
- P2 优先 (0, CNY, sla_8h, "影响部分功能/有绕过") → 8 小时内响应
- 标准 (0, CNY, sla_2day, "一般问题/咨询") → 2 个工作日内处理

---

## 关系类型（12 种）

| 关系 | 方向 | 说明 | 示例 |
|------|------|------|------|
| HAS_FEATURE | Product → Feature | 系统含功能 | 支付网关 → 支付回调 |
| HAS_FAQ | Product → FAQ | 系统关联 FAQ | 支付网关 → ERR-SYS5001 怎么处理？ |
| HAS_RESTRICTION | Product → Restriction | 系统有限制 | 支付网关 → API 限流 |
| HAS_PLAN | Product → PricePlan | 系统有 SLA 等级 | 支付网关 → P1 紧急 |
| CAUSES_ERROR | Feature → ErrorCode | 功能可能产生错误 | 支付回调 → ERR-SYS5001 |
| RESOLVES | ErrorCode → FAQ | 错误码对应解决方案 | ERR-SYS5001 → ERR-SYS5001 怎么处理？ |
| RELATES_TO | FAQ → FAQ | FAQ 间关联 | 订单支付流程是怎样的？ → 支付回调流程是怎么走的？ |
| GOVERNS | Policy → Product | 制度适用于系统 | 发布管理制度 → CI-CD 流水线 |
| APPLIES_TO | Policy → Feature | 制度适用于功能 | 权限申请流程 → 权限校验 |
| HANDLES | Department → FAQ | 团队负责 FAQ | 运维部 → ERR-DB3002 怎么解决？ |
| RECOMMENDS | FAQ → Department | 建议联系团队 | 消息队列积压了怎么办？ → 运维部 |
| REQUIRES | Feature → Feature | 功能依赖 | 支付回调 → 订单状态机 |

---

## 图谱可视化（企业内部知识库实体）

```
                    ┌──────────────┐
                    │ 发布管理制度  │ ← Policy（release_mgmt）
                    └──────┬───────┘
                           │ GOVERNS
                    ┌──────▼────────────────┐
                    │ 支付网关               │ ← Product
                    └──┬───┬───┬───┬────────┘
          HAS_FEATURE │   │   │   │ HAS_PLAN
        ┌─────────────┘   │   │   └──────────┐
        ▼                 │   │              ▼
┌──────────────┐          │   │     ┌──────────────────┐
│ 支付回调     │← Feature │   │     │ P1 紧急 4h        │ ← PricePlan
└──────┬───────┘          │   │     │ 生产事故/P0 故障 │
       │ CAUSES_ERROR     │   │     └──────────────────┘
       ▼                  │   │ HAS_RESTRICTION
┌──────────────┐          │   ▼
│ ERR-SYS5001 │  ┌──────────────────┐
│ 支付网关超时  │  │ API 限流          │ ← Restriction
└──────┬───────┘  │ 1000 次/秒        │
       │ RESOLVES  └──────────────────┘
       ▼                 │ HAS_FAQ
┌──────────────┐         ▼
│ERR-SYS5001   │  ┌──────────────────────┐         ┌──────────────┐
│怎么处理？    │  │ 订单支付流程是怎样的？│← FAQ    │  运维部      │← Department
└──────────────┘  └──────────┬───────────┘        └──────┬───────┘
                             │ HANDLES                    │
                             └────────────────────────────┘
```

---

## Entity Linking 策略

**问题**：用户口语化表达（"支付网关挂了"、"5001"、"那个管订单的系统"）与知识图谱中的规范实体（"支付网关"、"ERR-SYS5001"、"订单中心"）不匹配。

**解决方案**：Entity Linking，阈值 0.85

```python
# 用户说 "支付网关报 5001 怎么处理"
# 1. LLM 抽取实体: {"value": "支付网关", "type": "product"},
#                   {"value": "5001", "type": "error_code"}
# 2. 向量化 → ChromaDB 搜索 Product 节点（entities 集合）
# 3. 相似度最高: "支付网关" = 0.91
#    内部系统名多含通用词（支付/网关/订单），语义向量化对简称有较好鲁棒性
# 4. 0.91 > 0.85 → 链接成功，canonical = "支付网关"
# 5. 如果最高相似度 < 0.85 → 宁漏勿错，不强行链接，交由业务 Agent 兜底拒答
```

**为什么阈值是 0.85？**
- 太低（0.7）：容易错误链接（"支付服务" 匹配到 "支付网关"——两个系统名相近但职责不同）
- 太高（0.95）：很多有效链接被拒绝（"订单" 与 "订单中心" 相似度约 0.87）
- 0.85 是经验值，平衡准确率和召回率

**企业知识库场景的特殊处理**：
- 错误码正则化：用户输入"5001"应补全为"ERR-SYS5001"再匹配 ErrorCode 节点（前缀分组：SYS/DB/AUTH/API/OPS）
- 系统简称泛化：用户说"支付"应保留为泛化实体，用于多系统召回（支付网关、支付回调等）
- 工单号正则化：用户输入"2024001"应补全为"TKT-2024001"再匹配

---

## 权限属性（⭐ 新增）

对应规约：`specs/auth-permissions-spec.md` 第 2.1 / 2.4 / 2.5 节。权限不是后置过滤，而是嵌入全链路元数据——PostgreSQL + pgvector 向量元数据 + Neo4j 三处存储必须打相同权限标签。

### Document 节点（直接挂载全部权限字段）

| 属性 | 类型 | 说明 |
|------|------|------|
| `author_id` | str | 上传者 user_id |
| `team_id` | str | 所属团队 |
| `is_public` | bool | true = 所有认证用户可见 |
| `status` | str | draft / published / archived |
| `read_deny_user` | list[str] | 黑名单用户 ID 列表（最高优先级） |
| `security_level` | str | public / internal / confidential |

**Cypher 写入**（在 `_write_to_graph` 步骤）：
```cypher
MERGE (d:Document {doc_id: $doc_id})
SET d.name = $name,
    d.author_id = $author_id,
    d.team_id = $team_id,
    d.is_public = $is_public,
    d.status = $status,
    d.read_deny_user = $read_deny_user,
    d.security_level = $security_level,
    d.created_at = datetime()
```

### Entity 节点（继承来源文档权限 + `source_doc_ids`）

Entity 节点不直接复制权限字段，而是记录"我从哪些文档来"——权限通过 source_doc_ids 动态计算。

| 属性 | 类型 | 说明 |
|------|------|------|
| `source_doc_ids` | list[str] | 该实体是从哪些文档抽取出来的（可能来自多篇） |

**为什么用 source_doc_ids 而不是复制权限？**
- 同一实体可能来自多篇文档，若复制权限会出现"实体本身可见但来源冲突"的不一致
- `source_doc_ids` 配合文档权限层是单一事实源——文档权限改，实体可见性自动跟着变
- 实体抽取时写入 source_doc_ids，运行时通过 Cypher ANY 谓词动态校验

### Relationship 边（同 Entity）

边同样绑定 `source_doc_ids` 属性，记录"这条关系是从哪些文档抽取的"。检索时只返回 source_doc_ids 与 permitted_doc_ids 有交集的边。

### 图谱查询规则（鉴权下推）

```cypher
// 实体可见 = 至少一个来源文档用户有权访问
MATCH (e:Entity)-[r:REL]->(e2:Entity)
WHERE ANY(doc_id IN e.source_doc_ids
          WHERE doc_id IN $permitted_doc_ids)
  AND NOT $user_id IN e.read_deny_user
RETURN e, r, e2
```

**全部来源文档无权访问** → 实体直接隐藏，不返回。
**部分文档有权** → 只返回有权文档对应的实体关系，屏蔽涉密来源子图。

### ⚠️ 关键：不要图谱查出实体后前端隐藏

必须在 Cypher WHERE 中过滤，无权子图不加载。前端隐藏无法防止：
- 网络抓包：API 直接返回无权实体
- 二次查询：通过别的接口绕开前端 UI
- LLM prompt 注入：实体已送入上下文，前端隐藏无意义

### 权限变更时的图谱更新

修改文档权限字段（PUT `/api/documents/{id}/permissions`）的清理链：

```cypher
// 1. 更新 Document 节点属性
MATCH (d:Document {doc_id: $doc_id})
SET d.is_public = $is_public,
    d.status = $status,
    d.read_deny_user = $read_deny_user,
    d.security_level = $security_level

// 2. Entity 节点无需修改属性 (权限通过 source_doc_ids 动态计算)
//    检索时 ANY 子句自动用最新文档权限重算
```

**为什么实体节点不需要更新？** 因为可见性 = `ANY(source_doc_ids IN permitted_doc_ids)`，而 `permitted_doc_ids` 是运行时计算的最新结果。这是单一事实源 + 实时生效架构。

### 实现状态（2026-12-05 评审修复）

上面这套设计写下来之后一直没有落地：**没有任何代码写 `source_doc_ids`**，可见性子句的第一析取项
`NOT 'Document' IN labels(n)` 对所有实体恒为真——用户从私密文档里抽出的实体全员可见。现在：

- **写入 / 回填 / 删除**：`backend/app/kg/entity_provenance.py`。导入时写来源；启动时按已有的
  MENTIONS 边回填存量；删除文档时把这份文档从来源里摘掉，导入建出且再无来源的实体一并删除。
- **多了一个出身标记 `ingest_created`**（bool，导入 `ON CREATE` 才打）。可见性先看出身再看来源：
  不是导入建出的节点（内置种子，或与种子同名合并的节点）始终可见；导入建出的才按
  `ANY(source_doc_ids IN permitted_doc_ids)` 授权。原因是实体按 name+label 与种子合并——
  「有来源就按来源授权」会让种子节点因为被一份私密文档提到过而对其他人消失。
- **存量实体的出身判定**：导入侧有史以来只给实体写过 `name` + `description`，而种子节点必带自有属性
  （`status` / `answer` / `tier` …）⇒「被文档提到 + 除 name/description 外没有任何属性」= 导入建出。
- **黑名单**：`read_deny_user` 在图里是 JSON **字符串**，`NOT $user_id IN e.read_deny_user` 对字符串
  恒为 False（取反恒真，等于没有黑名单）。现由 `kg/queries._not_denied_clause` 按存储形态判定。
- **仍未实现**：边（Relationship）上的 `source_doc_ids`——文档抽取的关系没有来源记录，删除文档后
  关系仍在（只泄露结构，不带正文）。
