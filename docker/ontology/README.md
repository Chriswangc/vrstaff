# 本体（旁路部署的 NVIDIA Auto Ontology）

> VRstaff **不落本体的库**。本体的真相源是 AO 自己的 PostgreSQL；
> VRstaff 侧只有一层 REST 代理 + 权限闸 + 生成前快照兜底。
> ⇒ 这里**没有** VRstaff 的表、**没有** Alembic 迁移、**没有** 向量集合。

## 为什么要旁路

AO 已经带了完整的术语 / SQL 属性 / rules / tags / zones 模型、自己的迁移、
自己的前端与自己的向量库。再抄一份进 VRstaff 必然漂 —— 而"两个真相源不一致"
这种错**不会报错**，只会让人不知道该信哪一边。

所以口径是：**AO 是本体，VRstaff 是它的使用者与守门人。**

⚠️ **「旁路」指的是服务旁路，不是代码在仓库外**：2026-12-11 起 AO 以**快照**形式
收编进 monorepo（`vendor/auto-ontology/`，Apache-2.0，上游 `NVIDIA/auto-ontology`
`main`，约 23 MB / 1512 个文件，**无上游 git 历史**）。

## 起停

```bash
./start.sh ontology        # 用仓库内 vendor/auto-ontology 起 docker compose
cd vendor/auto-ontology && docker compose down    # 停
# 想用外部副本：AO_DIR=/你的/auto-ontology ./start.sh ontology
```

⚠️ **刻意不进默认启动**：AO 全栈要拉 GB 级镜像、还要 NVIDIA nvapi key，
把它塞进 `./start.sh` 会让没配本体的人每次启动都多等几分钟、多占几个端口。

⚠️ **弱默认值闸门**：缺 `.env` 时 `./start.sh ontology` 仍会从 `.env.example`
复制一份，但**不会**带着上游公开的默认密钥/口令启动 —— 只要 `.env` 里还有
`AUTH_SECRET=myverylongsecret123` / `AUTO_ONTOLOGY_ADMIN_PASSWORD=autoontologypassword123` /
`POSTGRES_PASSWORD=change-me` / `PGADMIN_PASSWORD=change-me` / `*_API_KEY=nvapi-your-api-key-here` /
`CONNECTION_STRINGS=...://user:password@...` 中的任意一项（或关键键留空），
脚本会列出**键名**（不回显值）并 `exit 1`，**一次 docker compose 都不调用**。
逐项替换后再跑。守卫：`backend/tests/test_ontology_startup_gate_guard.py`
（8 条行为级；探针 `scripts/dev/probe_ontology_startup_gate_red.py` 4 条自证红）。

## 升级 AO（快照没有上游历史）

```bash
# 0) 在仓库根执行（以下命令在 Windows + Git Bash 实测过；本机没有 rsync）
# 1) 下 tarball（github.com 的 git 协议在本机被重置过，tarball 走 codeload 是通的）
curl -L -o ao.tar.gz https://codeload.github.com/NVIDIA/auto-ontology/tar.gz/refs/heads/main
# ⚠️ 先清掉上次残留的 auto-ontology-main/：tar 会**合并**进旧目录，
#    不清就会把上游已删除的旧文件带进新快照（2026-12-15 实测复现）
rm -rf auto-ontology-main && tar -xzf ao.tar.gz
# 2) 整目录替换（快照没有上游历史 ⇒ 只能整包换；**保留**你本地改过的 .env）
AO_ENV_BACKUP=""
if [ -f vendor/auto-ontology/.env ]; then
  AO_ENV_BACKUP="$(mktemp)"
  cp -p vendor/auto-ontology/.env "$AO_ENV_BACKUP"
fi
rm -rf vendor/auto-ontology              # ⚠️ 旧快照整个删掉 —— 本地改动会没（.env 除外）
mv auto-ontology-main vendor/auto-ontology
if [ -n "$AO_ENV_BACKUP" ]; then
  mv "$AO_ENV_BACKUP" vendor/auto-ontology/.env
fi
rm -f ao.tar.gz
# 3) ⚠️ 必做：复核 VRstaff 根 .gitignore 有没有又吃掉 AO 的源码目录
git status --porcelain --ignored=matching -- vendor | grep '^!!'
# 4) ⚠️ 必做：重跑仓库级凭据扫描（上游新增的夹具/示例值会变成新的命中）
cd backend && python scripts/dev/scan_secrets.py
```

✅ **已实测（2026-12-15，临时目录同构模拟）**：`rm -rf auto-ontology-main && tar -xzf`
后再替换 ⇒ 残留文件不混入、`.env` 保留、无 `.env` 时不会凭空造出空文件、
`vendor/.gitignore` 保留。⚠️ 未实测的只有第 1 步对真实 codeload 的**当次下载**
（下载地址沿用既有结论）。

⚠️ **别用 `rsync -a --delete`**：本机（Windows + Git Bash）**没有 rsync**（实测
`command -v rsync` 为空，只有 `tar`）⇒ 上面那套 `rsync` 写法在这台机器上**根本跑不通**。
`vendor/.gitignore` 在 `vendor/` 下、不在 `auto-ontology/` 里 ⇒ 整目录替换**不会**动它。

⚠️ **凭据扫描与 vendor 的关系**（2026-12-11 收编时定的口径）：仓库级扫描的范围是
「git 会提交的文件」，所以 AO 快照里的**上游测试夹具 / 示例默认值**会命中。
处理方式是 `backend/scripts/dev/scan_secrets.py` 里的**精确豁免清单**
（路径 × 形状 × 键名，**不是**整目录不扫），由 `tests/test_config_security.py` 钉住
「豁免只许在 `vendor/`」「每条豁免必须仍然需要」「非豁免路径照样要抓」。
升级后扫描器若报新的命中：先判断它是假值（加豁免 + 写理由）还是真凭据（**别提交**）。

⚠️⚠️ **收编时踩到的坑（必须记住）**：VRstaff **根** `.gitignore` 里按**目录名**匹配的
`evidence/`（第 65 行）与 `ENV/`（第 34 行，Windows 大小写不敏感）会**静默吃掉** AO 的
真实源码 —— `auto_ontology/retrieval/evidence/reference.py`（含测试）与
`frontend/app/api/connections/env/route.ts`（一个 API 路由）。直接 `git add` 会提交一个
**缺件的 AO**，**没有任何报错**。已用 `vendor/.gitignore` 的两条反忽略规则救回；
升级 AO 后若上游新增同名目录，**必须**再跑一次上面第 3 步复核。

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

⚠️ **`.env.example` 里的值是上游公开默认值，不是可用的配置**：
`./start.sh ontology` 的弱默认值闸门会拒绝带着它们启动（见「起停」一节）。
随机值可用 `openssl rand -hex 24` 生成；`DEFAULT_MODELS_API_KEY` 需要你自己的 NVIDIA nvapi key。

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
