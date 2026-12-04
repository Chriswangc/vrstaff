# 登录与文档权限规约（企业内部知识库）

## 设计理念

> **为什么需要登录与权限系统？**
>
> VRstaff 当前完全无认证——所有 API 公开，任何人可上传 / 删除任意文档，对话全局共享，CORS `allow_origins=["*"]`。企业知识库必须解决三个核心问题：
> 1. **谁在用**——身份认证（Auth）
> 2. **能用什么**——角色与操作权限（RBAC）
> 3. **能看到什么数据**——文档级数据权限（Document ACL）
>
> 权限不是后置过滤，而是**嵌入全链路元数据**：向量库、知识图谱、关系数据库三套存储打相同权限标签，检索阶段统一鉴权过滤，**LLM 永远拿不到无权数据**——这是防 prompt 注入与误召回的核心架构原则。
>
> 架构上采用 **本地账号 + 抽象 IdentityProvider**，先以 `bcrypt + JWT` 自洽实现完整登录流，预留 OAuth2/SSO 接入点；权限模型采用**细粒度 RBAC + 数据层权限标签嵌入**双轨制：RBAC 控制动作（谁能上传/删除/管理），数据层标签控制可见性（谁能看哪些文档）。

---

## 1. 认证系统规约

### 1.1 认证策略

| 属性 | 值 |
|------|-----|
| 认证方式 | 本地用户名/密码 + JWT |
| 密码哈希 | bcrypt（passlib[bcrypt]，cost=12） |
| Token 签发 | python-jose，HS256 |
| SSO 预留 | `IdentityProvider` 抽象接口；`LocalAuthProvider` 当前实现，`OAuth2Provider` 为未来扩展点 |
| Access Token | 有效期 2h，载荷 `{user_id, username, roles[], exp}`，前端存 `localStorage` |
| Refresh Token | 有效期 30d，存 `localStorage`，无轮换（Demo 简化） |

**为什么是本地密码 + JWT 而不是 Session？**
- JWT 无状态，前端跨域/多端无障碍，适合分布式部署
- 配合 `IdentityProvider` 抽象层，未来加 SSO 不需要改业务代码——只换 Provider 实现
- Session 需要服务端状态，水平扩展需 Session 共享（Redis），Demo 阶段过重

**登录流程**：

```
POST /api/auth/login {username, password}
  → IdentityProvider.authenticate() (默认 LocalAuthProvider)
  → bcrypt 校验密码
  → 检查 user.status (disabled → 拒绝)
  → 检查 must_change_password (True → must_change_password=true)
  → 查 user_roles → roles → permissions → 聚合权限码列表
  → 签发 access_token(2h) + refresh_token(30d)
  → 写审计日志 auth.login
  → 返回 {access_token, refresh_token, user: {id, username, roles, team_id}, must_change_password}
```

```
POST /api/auth/refresh {refresh_token}
  → 验证 refresh_token 签名 + 有效期
  → 查 user.status（禁用则拒绝）
  → 签发新 access_token(2h)
  → 返回 {access_token}
```

```
POST /api/auth/change-password {old_password, new_password}
  → 校验 old_password
  → 校验 new_password 复杂度（≥6 字符）
  → bcrypt 哈希存库，must_change_password=0
  → 写审计日志 auth.change_password
```

```
POST /api/auth/logout
  → 前端清除 localStorage tokens（无服务端黑名单，无强制失效）
  → 写审计日志 auth.logout
```

### 1.2 数据库表结构（新增）

```sql
-- 用户表
CREATE TABLE users (
    id TEXT PRIMARY KEY,                    -- "user_<12hex>"
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,            -- bcrypt
    must_change_password INTEGER DEFAULT 0, -- 0/1
    status TEXT DEFAULT 'active',           -- active|disabled
    team_id TEXT,                           -- FK → teams.id
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_users_team ON users(team_id);
CREATE INDEX idx_users_status ON users(status);

-- 团队表（公司内不同团队）
CREATE TABLE teams (
    id TEXT PRIMARY KEY,                    -- "team_<12hex>"
    name TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

-- 角色表
CREATE TABLE roles (
    id TEXT PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    is_system INTEGER DEFAULT 0,            -- 系统角色不可删除
    created_at TEXT NOT NULL
);

-- 权限表（原子权限码）
CREATE TABLE permissions (
    id TEXT PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,              -- "doc:read:confidential"
    description TEXT DEFAULT '',
    category TEXT NOT NULL                  -- document|user|role|team|audit
);

-- 角色-权限关联表
CREATE TABLE role_permissions (
    role_id TEXT NOT NULL,
    permission_id TEXT NOT NULL,
    PRIMARY KEY (role_id, permission_id),
    FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE,
    FOREIGN KEY (permission_id) REFERENCES permissions(id)
);

-- 用户-角色关联表（用户可拥有多个角色）
CREATE TABLE user_roles (
    user_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    PRIMARY KEY (user_id, role_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE
);
```

**为什么 user_roles 是多对多？** 单角色过于僵硬。多角色让管理员可以灵活组合（如"研发 + 审计员"），且权限合并天然去重（UNIQUE permission.code）。

### 1.3 默认权限与角色

**权限清单**（`permissions` 表种子数据）：

| code | category | 说明 |
|------|----------|------|
| doc:read:public | document | 读取公开密级文档 |
| doc:read:internal | document | 读取内部密级文档 |
| doc:read:confidential | document | 读取机密密级文档 |
| doc:write | document | 上传文档 |
| doc:delete:own | document | 删除自己的文档 |
| doc:delete:any | document | 删除任意文档 |
| doc:permission:manage | document | 修改文档权限字段 |
| doc:publish | document | 发布 / 归档文档（状态变更） |
| user:manage | user | 创建 / 禁用 / 重置用户 |
| user:read:any | user | 查看所有用户对话（管理员支持） |
| role:manage | role | 管理角色与权限分配 |
| team:manage | team | 管理团队 |
| audit:read | audit | 查看审计日志 |
| task:read | task | 查看任务台与审批中心 |
| task:create | task | 创建任务 |
| action:approve | action | 审批动作 |
| action:execute | action | 执行动作（驱动任务运行器 / 巡检） |

⭐ **2026-10-30（批次 8-M）补记**：最后 4 个权限码是 Slice 6（数字员工）加的，
它们**曾经只存在于 `app/rbac.py` 的硬编码字典里**，没进 `permissions` 表
⇒ 权限矩阵 UI 的勾选列表（列表来自这张表）里根本没有它们
⇒ **自定义角色永远拿不到任务 / 审批类权限**（配了也没用：目录里勾不到）。
现在这 4 个码已进目录表。**任何新增权限码都必须同时进这张表**，
否则它对自定义角色就是不可授予的。

**系统角色**（`roles` 表种子数据，`is_system=1`）：

| 角色 | 权限 | 适用场景 |
|------|------|----------|
| admin | 全部 17 项 | 系统管理员 |
| editor | doc:read:public, doc:read:internal, doc:write, doc:delete:own, doc:publish, task:read, task:create, action:execute | 知识库编辑 |
| viewer | doc:read:public, task:read | 普通查阅者 |

⭐⭐ **两份真相源，各有各的适用范围**（2026-10-30 批次 8-M 重新定稿）：

| | 权限的真相源 | 可否在界面上改 | 改完何时生效 |
|---|---|---|---|
| **系统角色**（admin/editor/viewer） | **代码常量** `app/rbac.py::_SYSTEM_ROLE_PERMS` | **不可**（只读，后端 409） | —— |
| **自定义角色** | **`role_permissions` 关联表** | 可（且必须可） | **下一个请求即生效**（无需重登） |

**为什么这样分？**

- **系统角色不可改**：它们的权限是**安全属性**（editor 刻意不给 `action:approve` ——
  审批权与执行权分离是数字员工的核心承诺）。让管理员在界面上勾掉 `admin` 的
  `role:manage`，等于给了他一个**不可逆的自锁**路径（改完没人能改回来）。
  代码常量天然不可自锁。
- **自定义角色必须可改且立刻生效**：这正是本系统"权限矩阵"这个功能存在的意义。
  8-M 之前它是**假的** —— 自定义角色的 `role_id` 被原样传进字典查表，
  `.get(name, set())` 恒返回空集 ⇒ 该用户所有受保护端点 403、连 public 文档都
  检索不到；而界面照常显示"配了 N 个权限"。

⭐ **鉴权只有一个入口**：`app/rbac.py::resolve_user_permissions(role_refs)`。
- 输入可以是系统角色短名（`admin`）、系统角色 id（`role_admin`）或自定义角色 id；
- **每次现查表、不缓存** ⇒ "改矩阵 → 下一个请求生效"是**结构保证**，
  而不是靠"谁记得清缓存"维护的约定（失效逻辑漏一处 = 权限悄悄不更新，
  而且**没有任何东西会红**）；
- 系统角色的 id ↔ 短名映射表**全仓只有一份**（`SYSTEM_ROLE_ID_TO_NAME`），
  `deps.py` / `providers.py` / `tasks/runner.py` 都从那里取。

⭐ **界面不许许诺做不到的事**：`GET /api/admin/roles` 对系统角色返回的是
**代码常量**（= 实际生效的那份），不是 `role_permissions` 表里的历史行
⇒ 界面上的「权限数」永远等于用户真实能力。

### 1.4 密码策略与重置流程

| 属性 | 值 |
|------|-----|
| 最小长度 | 6 字符 |
| 复杂度 | 无要求 |
| 哈希算法 | bcrypt（cost=12） |
| 初始密码 | 系统生成 16 位随机字符串（字母+数字），有效期 24h |
| 首登改密 | `must_change_password=1`，登录后强制跳转改密页 |
| 重置流程 | 管理员 `POST /api/admin/users/{id}/reset-password` → 生成临时密码 → `must_change_password=1` |

**为什么密码只要求 6 位无复杂度？** Demo 简化。生产环境建议 8+ 字符 + 混合复杂度。SPEC 标注此为"可调整策略"，未来在配置项中加密码策略类即可升级。

**重置流程**：

```
Admin → POST /api/admin/users/{id}/reset-password
  → 生成 16 位随机临时密码
  → bcrypt 哈希存库，must_change_password=1
  → 返回 {initial_password}
  → 写审计日志 user.reset_password

用户用临时密码登录 → 返回 must_change_password=true
  → 前端强制跳转改密页
  → POST /api/auth/change-password
  → must_change_password=0
```

### 1.5 用户开通流程

```
Admin → POST /api/admin/users {username, role_ids[], team_id}
  → 校验 username 唯一
  → 生成 16 位随机初始密码
  → bcrypt 哈希存库
  → 写入 user_roles 关联
  → must_change_password=1
  → 返回 {user_id, initial_password}（仅此一次）
  → 写审计日志 user.create
```

**为什么不允许自注册？** 企业内部工具账号应由管理员开通，避免外部用户注册进入。`/api/auth/register` 端点不开放。

### 1.6 会话隔离

| 资源 | 隔离规则 |
|------|----------|
| conversations | `WHERE user_id = current_user`（管理员 `user:read:any` 可查所有） |
| messages | 通过 `conversation_id` 间接关联用户 |
| chat 检索 | GraphRAG 拿用户 `permitted_doc_ids` → 过滤 ChromaDB / Neo4j |
| 对话创建 | `POST /api/conversations` 自动写入 `user_id = current_user` |

**为什么对话按用户隔离？** 多用户系统下对话是隐私数据。用户 A 不应看到用户 B 的提问与回答。管理员支持场景下通过 `user:read:any` 权限控制。

**现有 `conversations` 表变更**：

```sql
ALTER TABLE conversations ADD COLUMN user_id TEXT;
CREATE INDEX idx_conv_user ON conversations(user_id);
```

迁移时所有历史对话默认归属 `user_id='admin'`。

---

## 2. 文档权限系统规约

### 2.1 权限字段定义

| 字段 | 类型 | 存储 | 说明 |
|------|------|------|------|
| `author_id` | TEXT | SQLite + ChromaDB + Neo4j | 上传者 user_id |
| `team_id` | TEXT | SQLite + ChromaDB + Neo4j | 所属团队 |
| `is_public` | BOOL | SQLite + ChromaDB + Neo4j | true=所有认证用户可见 |
| `status` | TEXT | SQLite + ChromaDB + Neo4j | draft / published / archived |
| `read_deny_user` | JSON | SQLite + Neo4j | 黑名单用户 ID 列表（最高优先级） |
| `security_level` | TEXT | SQLite + ChromaDB + Neo4j | public / internal / confidential |

**为什么三个存储都打相同标签？** 权限不是后置过滤，而是嵌入全链路元数据。如果只在 SQLite 打权限标签，ChromaDB 召回的 chunk / Neo4j 召回的实体仍可能泄露——必须三处同步。

**ChromaDB 元数据约束**：ChromaDB metadata 值仅支持 `str/int/float/bool`，不支持数组。因此 `read_deny_user` 无法存入 ChromaDB metadata。**策略**：业务层先查 SQLite 计算用户可访问的 `doc_id` 列表（`permitted_doc_ids`），再用 `{"doc_id": {"$in": permitted_doc_ids}}` 下推到 ChromaDB。

### 2.2 权限校验链（优先级从高到低）

```
用户请求访问文档 doc_id：
  ┌─ 1. 黑名单检查
  │     user_id ∈ doc.read_deny_user?
  │     → YES: REJECT (审计 permission.denied)
  │
  ├─ 2. 密级权限检查
  │     doc.security_level == 'confidential'?
  │       → 用户角色是否有 doc:read:confidential? NO → REJECT
  │     doc.security_level == 'internal'?
  │       → 用户角色是否有 doc:read:internal? NO → REJECT
  │     doc.security_level == 'public'?
  │       → 用户角色是否有 doc:read:public? NO → REJECT
  │
  ├─ 3. 文档状态检查
  │     doc.status == 'draft'?
  │       → user_id == doc.author_id 或 admin → 通过
  │       → 否则 REJECT
  │     doc.status == 'archived'?
  │       → admin → 通过
  │       → 否则 REJECT (不进检索结果)
  │
  ├─ 4. 可见性检查
  │     doc.is_public == true → ALLOW (通过以上检查的认证用户)
  │     doc.team_id == user.team_id → ALLOW (同团队)
  │     doc.author_id == user_id → ALLOW (自己的文档)
  │     有 doc:delete:any 权限 → ALLOW (管理员)
  │     → 否则 REJECT
  └─
```

**为什么是这个顺序？** 黑名单 > 密级 > 状态 > 可见性。
- **黑名单最高**：即使管理员被加入黑名单也拒绝（安全兜底，防 admin 越权）
- **密级在可见性之前**：一个公开文档如果是 confidential 密级，没有 confidential 权限的角色也看不到（保密优先于便利）
- **状态在可见性之前**：archived 文档即使公开也不应出现在检索结果（业务生命周期优先于访问范围）

### 2.3 检索召回链路（严格权限校验）

```
用户提问
  │
  ├─ 身份鉴权: 从 JWT 解析 user_id, roles[], team_id
  │
  ├─ 计算 permitted_doc_ids:
  │     SELECT id FROM documents
  │     WHERE status = 'published'
  │       AND (read_deny_user NOT LIKE '%"' || $user_id || '"%'  -- SQLite JSON 包含
  │            OR read_deny_user = '[]')
  │       AND security_level IN (
  │         SELECT CASE
  │           WHEN EXISTS(SELECT 1 FROM user_roles ur JOIN role_permissions rp ...)
  │             -- 用户有权限的密级
  │         END
  │       )
  │       AND (is_public = 1 OR team_id = $user_team OR author_id = $user_id)
  │
  ├─ 并行检索：
  │     ├── 向量检索 (ChromaDB documents collection):
  │     │     where = {"doc_id": {"$in": permitted_doc_ids}}
  │     │     → top_k chunks
  │     │
  │     └── 图谱检索 (Neo4j Cypher):
  │           MATCH (d:Document) WHERE d.doc_id IN $permitted_doc_ids
  │           MATCH (e:Entity {source_doc_ids: ...})
  │           → entities + relations
  │
  ├─ 二次兜底校验 (业务层, 防御引擎绕过):
  │     for each chunk / graph_node:
  │       调用 check_document_permission(doc_id, user)  ← 与 2.2 同一逻辑
  │       不通过 → 丢弃, 写审计 permission.denied
  │
  ├─ 合并去重 → 送入 LLM 上下文
  │
  └─ 写审计日志 doc.read (记录被召回的 doc_id 列表)
```

**为什么需要二次兜底校验？** 防御 ChromaDB / Neo4j 引擎绕过漏洞。即使向量库或图数据库的过滤条件有 bug，业务层再校验一遍，确保无权数据不进 LLM prompt——这是安全架构的"双保险"原则。

### 2.4 图谱权限继承方案

| 节点类型 | 权限标记方式 |
|----------|-------------|
| Document 节点 | 直接挂载全部权限字段（author_id, team_id, is_public, status, read_deny_user, security_level） |
| Entity 节点 | 属性 `source_doc_ids: ["doc_001", "doc_002"]`（从哪些文档抽取） |
| Relationship 边 | 同 Entity，绑定 `source_doc_ids` |

**图谱查询规则**（Cypher）：

```cypher
// 实体可见 = 至少一个来源文档用户有权访问
MATCH (e:Entity)-[r:REL]->(e2:Entity)
WHERE ANY(doc_id IN e.source_doc_ids
          WHERE doc_id IN $permitted_doc_ids)
  AND NOT $user_id IN e.read_deny_user
RETURN e, r, e2
```

- 全部来源文档无权访问 → 实体直接隐藏，不返回
- 部分文档有权 → 只返回有权文档对应的实体关系，屏蔽涉密来源子图
- ⚠️ **不要图谱查出实体后前端隐藏**：必须在 Cypher WHERE 中过滤，无权子图不加载

**为什么实体继承而非复制权限字段？** 同一实体可能来自多篇文档，若复制权限会出现"实体本身可见但来源冲突"的不一致。`source_doc_ids` 配合文档权限层是单一事实源。

### 2.5 权限变更联动

| 变更场景 | 联动操作 |
|----------|----------|
| 文档权限修改（PUT `/api/documents/{id}/permissions`） | 同步更新 ChromaDB chunk metadata + Neo4j Document 节点属性 + 关联 Entity 节点的 `source_doc_ids` 引用关系 |
| 用户角色变更 | 无需改文档；检索时动态读取用户当前角色，实时生效 |
| 团队成员变更 | 无需改文档；检索时动态读取用户 `team_id`，实时生效 |
| 用户禁用（status=disabled） | 所有现存 JWT 在校验时检查 `status` 字段，禁用用户的 token 立即失效（无需等过期） |

**权限传播的清理链扩展**：现有的 `delete_document` 清理链（SQLite → ChromaDB → Neo4j → BM25）已覆盖文档删除。新增 `update_document_permissions` 需扩展清理链：

```
update_document_permissions(doc_id, new_perm):
  1. SQLite UPDATE documents SET ...
  2. ChromaDB: UPDATE metadata of all chunks WHERE doc_id = doc_id
  3. Neo4j: MATCH (d:Document {doc_id: doc_id}) SET d = new_perm_props
  4. Neo4j: MATCH (e:Entity) WHERE doc_id IN e.source_doc_ids
            → 无需修改实体属性 (权限通过 source_doc_ids 动态计算)
```

> **实现状态（2026-12-05 评审修复）**：这条联动此前**只做了第 1 步**（只写 SQLite）。现在第 3 步
> 已接上（`ingest.sync_document_permission_stores`，失败不回滚但响应里 `neo4j_synced=false`）。
> **第 2 步（向量库 chunk metadata）仍未实现**：当前没有任何读取方消费分块上的权限标签（检索权限
> 全部由 SQLite → permitted_doc_ids 决定），旧值不会放宽访问；Milvus 的 upsert 语义未经真实验证，
> 实施前必须先在真实 Milvus 上验证。实体来源（`source_doc_ids`）的写入/回填/删除见
> `design/kg-schema.md` 的「实现状态」。

### 2.6 数据回填迁移

```python
# migrate_permissions.py
"""
现有无权限字段的文档升级为默认公开+管理员拥有
- 升级不中断：所有现有文档对所有认证用户可见
- 管理员后续可逐篇收紧权限
"""

# 1. SQLite: 添加字段（幂等 ALTER TABLE）
# 2. SQLite: UPDATE 默认值
# 3. SQLite: conversations 添加 user_id
# 4. ChromaDB: 遍历 documents collection 所有 chunk, 更新 metadata
# 5. Neo4j: MATCH (d:Document) SET 默认权限属性
# 6. 种子: 插入默认 teams/roles/permissions/role_permissions
# 7. 创建默认 admin 用户（如不存在）
```

**默认值**：

| 字段 | 默认值 |
|------|--------|
| author_id | `'admin'`（首次启动时自动创建的管理员 user_id） |
| team_id | `'default'` |
| is_public | `1` |
| status | `'published'` |
| read_deny_user | `'[]'` |
| security_level | `'public'` |

**为什么默认公开？** 升级不中断。私有化默认值会让现有文档对所有普通用户消失，体验差。管理员后续可在文档管理页逐篇调整。

### 2.7 删除文档清理链扩展

按 `AGENTS.md` 第 7 条关键约定，新增强制删除必须同步四存储。`delete_document` 现有清理链（SQLite → ChromaDB → Neo4j → BM25）保持不变；新增 `update_document_permissions` 时按 2.5 节同步三存储。

---

## 3. 审计日志规约

### 3.1 审计表结构

```sql
CREATE TABLE audit_log (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    action TEXT NOT NULL,          -- auth.login | doc.read | permission.denied | ...
    resource_type TEXT,            -- document | user | role | team
    resource_id TEXT,
    detail TEXT DEFAULT '{}',      -- JSON
    ip TEXT,
    suspicious INTEGER DEFAULT 0,  -- 标记可疑（连续拒绝）
    created_at TEXT NOT NULL
);
CREATE INDEX idx_audit_user ON audit_log(user_id);
CREATE INDEX idx_audit_action ON audit_log(action);
CREATE INDEX idx_audit_created ON audit_log(created_at);
```

### 3.2 记录事件

| action | 触发场景 | detail 示例 |
|--------|----------|------------|
| `auth.login` | 登录成功 | `{"username":"zhang"}` |
| `auth.login_failed` | 登录失败 | `{"username":"zhang","reason":"bad_password"}` |
| `auth.logout` | 登出 | `{}` |
| `auth.change_password` | 改密 | `{}` |
| `doc.read` | 文档被检索召回 | `{"doc_id":"doc_xxx","via":"chat"}` |
| `doc.upload` | 文档上传 | `{"doc_id":"doc_xxx","name":"..."}` |
| `doc.delete` | 文档删除 | `{"doc_id":"doc_xxx"}` |
| `doc.permission_change` | 权限字段修改 | `{"doc_id":"doc_xxx","changes":{...}}` |
| `permission.denied` | 权限拒绝 | `{"resource":"doc_xxx","reason":"security_level"}` |
| `security.confidential_access` | confidential 文档被访问 | `{"doc_id":"doc_xxx"}` |
| `user.create` | 用户创建 | `{"username":"li"}` |
| `user.disable` | 用户禁用 | `{"user_id":"user_xxx"}` |
| `user.reset_password` | 密码重置 | `{"user_id":"user_xxx"}` |

### 3.3 告警规则

| 规则 | 条件 | 动作 |
|------|------|------|
| 可疑探测 | 同一 user_id 连续 3 次 `permission.denied`（5 分钟内） | audit_log 标记 `suspicious=1`，存库不推送（Demo 简化） |
| 密级访问标记 | `security.confidential_access` 事件 | 记录 ip + user_id + doc_id，未来可对接实时告警推送 |

---

## 4. API 设计（新增端点）

详见 `design/api-design.md` 第五章。本 SPEC 仅列端点规约。

### 4.1 认证 API

| 方法 | 路径 | 说明 | 权限 |
|------|------|------|------|
| POST | `/api/auth/login` | 登录，返回 JWT | 公开 |
| POST | `/api/auth/refresh` | 刷新 access token | 公开（需 refresh_token） |
| POST | `/api/auth/change-password` | 修改密码 | 认证用户 |
| POST | `/api/auth/logout` | 登出（前端清 token） | 认证用户 |

### 4.2 用户管理 API（需 `user:manage`）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/admin/users` | 用户列表 |
| POST | `/api/admin/users` | 创建用户（返回初始密码） |
| PUT | `/api/admin/users/{id}` | 修改用户（角色 / 团队 / 状态） |
| DELETE | `/api/admin/users/{id}` | 禁用用户（status=disabled） |
| POST | `/api/admin/users/{id}/reset-password` | 重置密码 |

### 4.3 角色 / 权限管理 API（需 `role:manage`）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/admin/roles` | 角色列表（系统角色的 `permissions` 返回**生效**的那份） |
| POST | `/api/admin/roles` | 创建自定义角色 |
| PUT | `/api/admin/roles/{id}` | 修改角色权限（**系统角色改矩阵 → 409**） |
| DELETE | `/api/admin/roles/{id}` | 删除角色（系统角色不可删） |
| GET | `/api/admin/permissions` | 权限清单（= 可授予的权限码全集） |

⭐ **2026-10-30（批次 8-M）补记 —— 三条"不许谎报"的硬约束**：

1. **系统角色矩阵只读**：`PUT /api/admin/roles/{system_role_id}` 带
   `permission_ids` ⇒ **409**。
   界面（`RoleManager.tsx`）同时把勾选框禁用 ⇒ **两层都在**。
   只做前端那一层 = "靠藏按钮"，直调接口照样能改。
2. **悬空 id 一律拒**：`permission_ids` 里出现 `permissions` 表里不存在的 id ⇒
   **400**；`role_ids` 里出现 `roles` 表里不存在的 id ⇒ **400**。
   （关联表没有外键约束，不校验就能写进去 ⇒ 界面显示"配了"、鉴权查不到。）
3. **最后一个 admin 不可降级**：`PUT /api/admin/users/{id}` 若会让
   **持有 `role_admin` 的用户数变成 0** ⇒ **409**。
   降级后没人还有 `role:manage` / `user:manage` ⇒ 永远没人能改回来（永久锁死）。
   ⇒ 与"系统角色矩阵不可编辑"合起来，系统角色这条路上**没有自锁路径**。

### 4.4 团队管理 API（需 `team:manage`）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/admin/teams` | 团队列表 |
| POST | `/api/admin/teams` | 创建团队 |
| PUT | `/api/admin/teams/{id}` | 修改团队 |
| DELETE | `/api/admin/teams/{id}` | 删除团队 |

### 4.5 文档权限 API

| 方法 | 路径 | 说明 | 权限 |
|------|------|------|------|
| GET | `/api/documents/{id}/permissions` | 查看文档权限字段 | 认证用户（只能看自己有权限文档） |
| PUT | `/api/documents/{id}/permissions` | 修改权限字段 | 作者 或 `doc:permission:manage` 或 admin |

### 4.6 权限中间件

```python
# get_current_user: 从 JWT 解析用户，查 DB 获取 roles/team_id/status
async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    user = db.get_user(payload["user_id"])
    if user.status == "disabled":
        raise HTTPException(401, "User disabled")
    return user

# require_permission: 检查用户角色是否拥有指定权限
def require_permission(code: str):
    async def checker(user: User = Depends(get_current_user)):
        if not user.has_permission(code):
            raise HTTPException(403, f"Missing permission: {code}")
        return user
    return checker
```

**所有现有 API 端点（`/api/chat`, `/api/conversations/*`, `/api/documents/*`, `/api/graph/*`, `/api/feedback`）必须加 `Depends(get_current_user)`**。管理端点加 `Depends(require_permission("user:manage"))` 等具体权限检查。

### 4.7 CORS 收紧

```python
# main.py: allow_origins 从 ["*"] 收紧为指定前端地址
allow_origins=[
    "http://localhost:3100",   # Vite dev 默认端口
    "http://localhost:3100",
]
# 移除 allow_credentials=True（JWT 不依赖 cookie）
```

---

## 5. 前端设计

### 5.1 新增 / 修改组件

| 组件 | 说明 |
|------|------|
| `LoginPage.tsx` ⭐ 新增 | 登录表单（用户名 + 密码），首登强制改密页 |
| 路由守卫（`App.tsx`）⭐ 新增 | 启动时检查 localStorage token，无 token → 跳登录页 |
| `api/client.ts` ⭐ 新增 | 封装 fetch 拦截器：自动加 `Authorization: Bearer` header + 401 自动跳登录 |
| `TopBar.tsx` 扩展 | 显示当前用户名 + 角色 + 登出按钮 |
| `UserManager.tsx` ⭐ 新增 | 用户管理页（CRUD + 重置密码），需 `user:manage` |
| `RoleManager.tsx` ⭐ 新增 | 角色管理页（角色 CRUD + 权限分配矩阵），需 `role:manage` |
| `TeamManager.tsx` ⭐ 新增 | 团队管理页，需 `team:manage` |
| `DocumentManager.tsx` 扩展 | 文档列表加作者 / 密级 / 状态列；权限编辑面板（作者 + admin 可用） |
| `AuditLog.tsx` ⭐ 新增 | 审计日志查看页，需 `audit:read` |

### 5.2 Zustand store 新增

- `stores/auth.ts` — `currentUser`, `token`, `login()`, `logout()`, `changePassword()`
- `stores/admin.ts` — `users`, `roles`, `teams` CRUD state

---

## 6. CI 门禁验证要点

| 验证项 | 方法 | 门禁阈值 |
|--------|------|----------|
| 未认证请求拦截 | 所有 `/api/*` 端点（除 login/refresh）无 token → 401 | 100% |
| 权限校验覆盖 | 无权用户访问 confidential 文档 → 403 | 100% |
| 检索过滤验证 | 用户 A 的检索结果不含无权文档 chunk | 100% |
| 图谱权限验证 | 无权实体的 source_doc_ids 全不可达 → 不返回 | 100% |
| 黑名单优先级 | 黑名单用户即使 is_public=true 也被拒绝 | 100% |
| 密级隔离 | viewer 角色看不到 internal / confidential 文档 | 100% |
| 会话隔离 | 用户 A 看不到用户 B 的对话 | 100% |
| 首登改密 | `must_change_password=1` 时不改密不能访问其他端点 | 100% |
| 审计完整性 | 所有 auth / doc / permission 事件有审计记录 | 100% |

---

## 7. 关键约定（追加到 AGENTS.md）

按 SDD 规约惯例，本 SPEC 引入第 8 条关键约定：

> **8. 权限字段三处同步（改一处必须改三处）**
>
> 文档的权限元数据（author_id, team_id, is_public, status, read_deny_user, security_level）必须同步写入三处存储：SQLite `documents` 表 + ChromaDB chunk metadata + Neo4j Document 节点属性。任何权限字段变更（PUT `/api/documents/{id}/permissions`）必须同步三处，缺失任一存储会导致权限绕过漏洞。

---

## ⭐ 8. 未来扩展

以下特性不在当前 MVP 实现范围，但架构已预留扩展点，SPEC 中给出设计思路：

### 8.1 完整多租户（tenants）

**设计思路**：`tenants` 表 + `tenant_id` 全表 + ChromaDB 按租户分 collection + Neo4j 按租户分子图。当前 `team_id` 可升级为 `tenant_id`。

### 8.2 目录 / 文件夹层

**设计思路**：`documents` 表加 `parent_folder_id`，递归权限继承。文件夹可作为权限分配单位（团队管理员给整个文件夹授权）。当前 `doc_id` 层级不变，未来插入文件夹层即可。

### 8.3 文档白名单（`read_allow_user`）

**设计思路**：增加 `read_allow_user` JSON 字段，优先级在 deny 之后、密级之前。例如：某个 internal 文档允许 user_007 临时访问。校验链位置已预留。

### 8.4 过期授权（`expire_time`）

**设计思路**：增加 `expire_time` 字段（ISO datetime）。检索时 WHERE `expire_time IS NULL OR expire_time >= now`。可与 `read_allow_user` 配合做临时授权。

### 8.5 知识库分组（`group_id`）

**设计思路**：`group_id` JSON 字段（多分组归属），角色绑定可访问分组列表。比 `team_id` 更细粒度（一个团队可含多个知识库分组）。

### 8.6 行级安全（RLS）

**设计思路**：迁移到 PostgreSQL 后开启 RLS，数据库底层拦截越权查询。当前 SQLite 不支持 RLS，架构兼容（迁移成本可控）。

### 8.7 权限可视化面板

**设计思路**：管理 UI 展示 `用户 → 角色 → 团队 → 文档 → 图谱实体` 权限图谱，一键排查权限泄露风险。`audit_log` 已有全链路数据可支撑此面板。

### 8.8 SSO / OAuth2 实装

**设计思路**：`OAuth2Provider` 实现 `IdentityProvider` 接口，对接飞书 / GitHub / 企业 IdP。配置项 `OAUTH_CLIENT_ID`、`OAUTH_CLIENT_SECRET`、`OAUTH_REDIRECT_URI`、`OAUTH_PROVIDERS`。

### 8.9 IP / 设备指纹

**设计思路**：`audit_log` 加 `device_fingerprint` 字段（UA + IP hash），用于识别异常登录与跨设备访问。

### 8.10 实时告警推送

**设计思路**：后台分析任务 + WebSocket 推送 + 邮件 / 飞书通知渠道。`audit_log` 数据已采集，分析层可独立部署。

### 8.11 文档审核流程

**设计思路**：`status` 枚举扩展为 `draft → pending_review → published → archived`，新增 `rejected` 终态。需要 reviewer 角色 + 审核界面 + 审核通知。当前三态已支持平滑升级。

---

## 附录 A：与现有 SDD 文档的同步

按 `AGENTS.md` 关键约定，本 SPEC 同步更新：

| 文件 | 同步内容 |
|------|----------|
| `design/api-design.md` | 新增第 5 章：认证 / 用户 / 角色 / 团队 / 文档权限 API |
| `design/kg-schema.md` | Document / Entity 节点属性增加权限字段；Entity 新增 `source_doc_ids` |
| `AGENTS.md` | 新增第 8 条关键约定：权限字段三处同步 |

---

**SPEC 版本**: 1.0
**对应实现**: 待 TDD 实施（先写测试，再写实现）
**审阅周期**: 1 轮
