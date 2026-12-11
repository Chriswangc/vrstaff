# 本体（旁路部署的 NVIDIA Auto Ontology）

> VRstaff **不落本体的库**。本体的真相源是 AO 自己的 PostgreSQL；
> VRstaff 侧只有一层 REST 代理 + 权限闸 + 生成前快照兜底。
> ⇒ 这里**没有** VRstaff 的表、**没有** Alembic 迁移、**没有** 向量集合。

## 为什么要旁路

AO 已经带了完整的术语 / SQL 属性 / rules / tags / zones 模型、自己的迁移、
自己的前端与自己的向量库。再抄一份进 VRstaff 必然漂 —— 而"两个真相源不一致"
这种错**不会报错**，只会让人不知道该信哪一边。

所以口径是：**AO 是本体，VRstaff 是它的使用者与守门人。**

## 起停

```bash
./start.sh ontology        # clone 到仓库外（$AO_DIR，默认 ~/auto-ontology）+ docker compose up -d
docker compose -f ~/auto-ontology/docker-compose.yml down    # 停
```

⚠️ **刻意不进默认启动**：AO 全栈要拉 GB 级镜像、还要 NVIDIA nvapi key，
把它塞进 `./start.sh` 会让没配本体的人每次启动都多等几分钟、多占几个端口。

## 端口（与 VRstaff 的冲突面）

| 服务 | 端口 | 说明 |
|------|------|------|
| `auto-ontology-frontend` | 3000 | AO 自己的前端 |
| `auto-ontology` | 3001 | **API（带 `x-api-key`）** ⇒ `AO_BASE_URL` |
| `ingestion-service` | 3002 | **无鉴权** ⇒ `AO_INGESTION_URL`（留空会按 3001→3002 推导） |
| `postgres` | 5432 → **必须改** | VRstaff 的 PG 在 **15432** ⇒ AO 的 `POSTGRES_PORT` 设 **15433** |
| `pgadmin` | 5050 | 可选 |

## AO 的 `.env` 必填项

```
DEFAULT_MODELS_API_KEY=          # NVIDIA nvapi key（NVIDIA Build 平台）
AUTH_SECRET=                     # 随机长串
APP_URL=http://localhost:3000
POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB
POSTGRES_PORT=15433              # ⚠️ 避开 VRstaff 的 15432
CONNECTION_STRINGS=              # AO 启动时要加载的连接（json）
AUTO_ONTOLOGY_ADMIN_EMAIL=
AUTO_ONTOLOGY_ADMIN_PASSWORD=
AUTO_ONTOLOGY_MCP_PUBLIC_URL=
```

⚠️ **语义编译默认关闭** —— 不打开它，术语（Term）根本不会生成。
在 AO 的 Settings → Semantic Compilation 打开，或 `PUT /api/configurations/semantic-compilation`。

## VRstaff 侧要配的（`backend/.env`）

```
AO_BASE_URL=http://localhost:3001
AO_API_TOKEN=<AO 里建的服务账号 API token>
AO_USER_ID=<AO 用户 id>            # zones 那组端点要它；不配 ⇒ 503 ontology_user_id_not_configured
AO_INGESTION_URL=                  # 留空 = 按 3001→3002 推导
AO_TIMEOUT_S=30
AO_REBUILD_SNAPSHOT_TTL_S=3600     # 全量重建要求的快照新鲜度窗口
AO_SNAPSHOT_KEEP=20                # 本地快照保留份数
```

⚠️ **凭据只从 `.env` 注入**：
- `AO_API_TOKEN` 不写进 `pack.yaml`（loader 会校验 `${VAR}` 存在，缺则**拒绝加载整个包**）；
- 包自带的 `tools/ontology_server.py` 直接读进程环境（`toolbinding._base_env` 已透传）；
- 传输层日志走 `_redact`，异常信息里只有变量名。

## 只读角色建议

给 AO 用一个**只读**的 VRstaff 账号连业务库：

```sql
CREATE ROLE ao_reader LOGIN PASSWORD '<生成一个>';
GRANT CONNECT ON DATABASE vrstaff TO ao_reader;
GRANT USAGE ON SCHEMA public TO ao_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ao_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO ao_reader;
```

AO 的 ingest 只需要 introspection + 读数据；给它写权限等于把"旁路只读"这条口径作废。

## 快照（生成前的兜底）

- 快照落 `VRSTAFF_DATA_DIR/ontology/snapshots/`（**文件**，不落库）。
- **增量生成**前自动落一份；快照失败 ⇒ **中止生成**（502 `ontology_snapshot_failed`）。
- **全量重建**必须先由人导出快照（`snapshot_id`），且快照要在
  `AO_REBUILD_SNAPSHOT_TTL_S` 窗口内 ⇒ 否则 409 `rebuild_requires_snapshot` /
  `rebuild_snapshot_expired`。
- 保留 `AO_SNAPSHOT_KEEP` 份，超出从最旧删。

⚠️⚠️ **为什么快照是硬要求**：「重新编译是否会覆盖人工编辑」这一条**至今未核实**
（AO 的 `docs/architecture.md` 抓取超时）。在核实之前，触发生成是一个
**可能毁掉人工编辑且没有任何报错**的动作 —— 快照是唯一的兜底。
**首次人工验收必须专门验这一条。**

## 已知限制（不要在代码里假装解决）

1. AO 的 `POST /ingest` / `/ingest/delete` / `/semantic/reset` 全部**非阻塞**，
   VRstaff 只能保证**按顺序发出**，不能保证 AO 侧按顺序执行。
   `/semantic/reset` 自己做了「停 → 等停 → 删 → 重建」的严格排序，
   但 `ingest` 与 `reset` 之间**没有**互斥 ⇒ 首次验收要专门看这一段。
2. `GET /api/connections` **剥离凭据** ⇒ VRstaff 拿不回密码。
   `POST /ingest` 只用 body 的 `database` 字段去已加载的 connector 里找
   ⇒ 若连接不是 AO 启动时 `CONNECTION_STRINGS` 里加载的那批，
   AO 只会打一条 error 日志并**静默跳过** —— 那时 `accepted: true` 是**假成功**。
   **首次验收必须确认这一步真的跑了**（看 AO 的 ingestion 日志）。
3. `GET /api/sql-attributes` 是**全量列表、没有 term 过滤** ⇒ 按术语筛选在前端做。
4. 术语**没有 synonyms** 字段（AO 侧就没有）—— 不要在界面上加。
5. zones 那组要 AO 用户 id（`uid` / `created_by` / `admin_uid`）。
6. AO 的 MCP 要求**每用户 OAuth** ⇒ 后端 agent 用不了 ⇒ agent 侧走包自带的
   stdio MCP server（`packs/it_support/tools/ontology_server.py`，READ 档）。
