# VRstaff 架构：Anthropic 五条原则 → 代码落点

> 这份文档回答一个问题：**为什么现在是这个架构**。
> 每个取舍都指向具体代码位置 —— 只看代码不知道为什么这么做，看这份才知道。
>
> - 接手指南（当前为真的架构 / 不变量 / 常用命令）→ `AGENTS.md`
> - 沉淀的判据与工艺 → `docs/lessons/`
> - v1 历史（已删除的旧编排）→ `docs/archive/`

---

## 一、五条原则与落点

| 原则 | 一句话 | 代码落点 |
|---|---|---|
| **简单优先；区分 workflow 与 agent** | agent 只有一个工具循环；合规层、ActionBus、状态机、审批是**代码写死的 workflow**，包在它外面 | `backend/app/kernel/graph.py`（3 节点：`agent` / `tools` / `safety`）、`backend/app/kernel/safety.py`、`backend/app/actions/bus.py`、`backend/app/tasks/state_machine.py`、`backend/app/tasks/approval.py` |
| **上下文工程** | 按需检索与读深、结果预算、对话历史压缩、任务笔记作为结构化交接 | `backend/app/kernel/knowledge.py`、`backend/app/kernel/history.py`、`backend/app/kernel/state.py`、`backend/app/tasks/harness.py`（步骤与笔记） |
| **工具设计** | 领域无关的 6 个内置工具、统一命名空间、描述规范、结果带来源编号 | `backend/app/kernel/tools.py`、`backend/app/packs/schema.json`（包的工具声明）、`backend/app/kernel/knowledge.py`（`[n]` 引用编号） |
| **长时运行 harness** | 初始化器出计划，工作者每步全新上下文，状态落库可续跑 | `backend/app/tasks/harness.py`、`backend/app/tasks/harness_llm.py`、`backend/app/tasks/harness_run.py`、`backend/app/tasks/repo.py` |
| **多智能体的成本账** | 不设子 agent；跨岗位靠**身份切换**；工具定义足迹进 trace | `backend/app/kernel/tools.py`（`transfer_to_employee`）、`backend/app/packs/employees.py`、`backend/app/observability/tracer.py` |

### 1. 简单优先；区分 workflow 与 agent

**agent 的部分**只有一个：内核图里的 `agent` 节点 —— 模型步，`bind_tools` 绑 6 个内置工具
（`knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` /
`transfer_to_employee`）。内核**不问「这是什么问题」**，只问「下一个工具要不要调」：
没有意图识别、没有实体抽取、没有派单、没有答案融合。

**workflow 的部分**全部是代码写死的，模型碰不到：合规层（`kernel/safety.py`，唯一出口）、
副作用收口（`actions/bus.py`）、任务状态机（`tasks/state_machine.py`）、审批（`tasks/approval.py`）。
⚠️ 判据落点**产出答案的那一层**，不是「哪条路径忘了绕过」。

### 2. 上下文工程

- **按需**：工具循环里模型自己决定检索什么、读多深；检索恒空时它会反复换词（实测打满 10 次工具步）。
- **压缩**：`kernel/history.py` 把长对话压成摘要；`kernel/state.py` 声明全部状态键
  （节点返回的键必须**先在状态里声明**，否则 LangGraph 静默丢弃）。
- **结构化交接**：任务跨步骤靠**笔记**（`tasks/harness.py`），不是靠塞一整段上文。

### 3. 工具设计

- 内置工具**领域无关**：换垂类不改内核工具表。
- 领域工具由**领域包声明**（`packs/<id>/pack.yaml` → `tools.mcp_servers[]` / `tools.builtin[]`），
  岗位用 `employees[].tools` 绑定 ⇒ **换垂类只改包**。
- 结果带来源编号（`[n]`），后端是引用编号的**唯一真相源**。
- ⚠️ 领域工具**全部经 ActionBus**；内核的 5 个只读工具例外（守卫 `tests/actions/test_bypass_guard.py`）。

### 4. 长时运行 harness

三个角色（`tasks/harness_llm.py`）：**初始化器**出计划 → **工作者**每步全新上下文执行 →
**验收**按验收标准判定。状态落库（`tasks/repo.py`，六表 + 乐观并发）⇒ 进程挂了可续跑。
预算三种触顶（步数 / 工具调用 / 墙钟）都在纯函数内核 `tasks/harness.py` 里，编排器只负责调用。

### 5. 多智能体的成本账

**不设子 agent**：每个子 agent 都是一份上下文预算 + 一份出错面。跨岗位改为**身份切换**
（`transfer_to_employee`，包里声明了岗位才绑；每轮最多 2 次转接）⇒ 同一份上下文换个身份继续。
工具定义的足迹进 trace（`observability/tracer.py`）⇒ 成本能归因到「哪次工具定义」。

---

## 二、当前真架构速览

```
前端 React(SSE 真流式)
  └─ API (FastAPI)  api/chat.py · api/tasks.py
       └─ 内核 LangGraph 3 节点  kernel/graph.py
            agent(模型步 + 6 内置工具) ⇄ tools(工具执行) → safety(唯一出口 · 随包合规层)
       └─ 领域包 packs/<id>/pack.yaml  ← 人设/知识/岗位/安规/工具/评测
       └─ 动作总线 actions/bus.py  ← 副作用唯一收口(风险四档 + 幂等 + 双闸 + 审计)
       └─ 任务 harness tasks/harness*.py  ← 初始化器/工作者/验收 + 审批重入
       └─ 数据 一个 PostgreSQL 17（业务表 + 向量表 pgvector + LangGraph checkpointer 同库同实例）
                 + BM25（进程内）+ Neo4j（按包 id 隔离）
```

⚠️ 三个「唯一出口」不许混淆：**答案**只从 `safety` 出；**副作用**只从 ActionBus 出；
**任务状态**只从纯函数状态机出。

### 2.1 本体（旁路部署的 NVIDIA Auto Ontology）

⭐ **旁路, 不是内建**: 本体的真相源在 AO 自己的 PostgreSQL 里。VRstaff **不落本体的库** ——
无新表、无 Alembic 迁移、不碰 `dbx`。VRstaff 只是「REST 代理 + 权限闸 + 生成前快照兜底」。
理由: AO 已经带完整的术语 / SQL 属性 / rules / tags / zones 模型与自己的迁移, 再抄一份进
VRstaff 必然漂 —— 而「两个真相源不一致」这种错**不会报错**。

```
前端 OntologyView / OntologyDetailBody（抽屉正文）
  └─ api/ontology.py   ← 权限两档 ontology:read / ontology:manage + 状态码映射（唯一口径 _translate）
       └─ ontology/service.py  ← 有副作用的那几件：生成单飞 / 重建三道闸 / 快照兜底
            ├─ ontology/client.py   ← 唯一出网点（stdlib urllib，可注入 transport ⇒ 自动化全打桩）
            └─ ontology/snapshots.py← 文件快照落 $VRSTAFF_DATA_DIR/ontology/snapshots
       └─ agent 侧：packs/it_support/tools/ontology_server.py（stdio MCP，READ 档，走 ActionBus）
```

三条不变量（守卫 `tests/test_ontology_guard.py` + 探针 `probe_ontology_red.py`）：

1. **不落库 / 不加内置工具** —— 本体是领域私有的 ⇒ 只能随包携带（server id `ao_semantic`，
   ⚠️ 刻意不叫 `ontology`：它会成为领域字面量，让 `app/api/ontology.py` 里的
   `tags=["ontology"]` 红）。
2. **生成前必先快照** —— ⚠️⚠️「重新编译是否覆盖人工编辑」至今**未核实**（AO 的
   `docs/architecture.md` 抓取超时）⇒ 触发生成是一个**可能毁掉人工编辑且没有任何报错**的动作。
   增量生成前自动落快照（失败即中止 ⇒ 502 `ontology_snapshot_failed`）；
   全量重建要二次确认 + 必须有**新鲜的**人工快照（`AO_REBUILD_SNAPSHOT_TTL_S`）。
3. **AO 拒的是我们的凭据, 不是用户** —— AO 的 401/403 一律翻成 **502**；
   透传成 403 会让前端把「凭据配错」演成「你没权限」。其余 4xx（400/404/409/422）**原样透传**。

⚠️ 已知的上游限制（**不在代码里假装解决**，首次人工验收必须专门验）：
AO 的 `/ingest` · `/ingest/delete` · `/semantic/reset` 全部非阻塞 ⇒ VRstaff 只能保证按顺序**发出**，
不能保证 AO 侧按顺序**执行**；`trigger_ingest` 只用 body 的 `database` 字段去已加载的 connector
里找 ⇒ 找不到时 AO 只打一条 error 日志并**静默跳过**，那时 `accepted: true` 是**假成功**。

---

## 三、存储层与运行时数据根（2026-10-20，**先读这一节再动数据目录/启动脚本**）

### 3.0 当前存储层（切片 5 起，**现状**）

- ⭐ **一个 PostgreSQL 17 实例**装下三样东西：**业务表**（对话 / traces / 任务域六表 / org_facts …）+
  **向量表**（`chunks`，`vector(1024)` + HNSW，pgvector 扩展）+ **LangGraph checkpointer**
  （`AsyncPostgresSaver`）。容器 `vrstaff-postgres`（pgvector 镜像），宿主端口 **15432**。
  ⇒ 落点：`backend/app/storage/dbx.py`（业务读写适配层，`dbx.connect()` ⇒ 行式 `Row`，
  `row[0]` 与 `row["col"]` 都支持）、`backend/app/retrieval/vector_store.py`（向量端口 `PgVectorStore`）、
  `backend/app/kernel/checkpointer.py`（会话记忆）。
- ⭐ **schema 的唯一真相源是 Alembic**（`backend/alembic/`）⇒ **业务模块里不许有 DDL**。
  新库与旧库升级都必须先跑 `python -m alembic upgrade head`（`./start.sh` 会自动跑）；
  没跑就起后端 ⇒ `relation does not exist`。
- ⭐ **按包隔离靠"键"，不靠"库"**：向量表定位键 = `(pack_id, collection)` 两列；
  checkpointer 靠 **thread_id 包前缀**（`{pack_id}:{conversation_id}`，`app/kernel/checkpointer.py::scope_thread_id`）
  ⇒ 切包读不到旧包会话。⚠️ **同步 saver 在 `astream_events`/`ainvoke` 下直接 NotImplementedError**
  ⇒ 生产入口一律 `await get_kernel_graph_async()`。
- ⭐ **测试连的是独立测试库** `vrstaff_test`：由 `backend/tests/_pg_isolation.py` 从生产 DSN 派生库名，
  自动建库 + 跑迁移 ⇒ **测试不会写脏生产库**。业务表由 Alembic 建，checkpointer 的表由 saver `setup()` 自建。
- ⚠️ **连接池必须跨 `app.*` 模块重置存活**（否则批量跑会打满 PG 的 `max_connections`）；
  向量路不可用时**只降级不报错**（判别特征：检索日志出现「重排服务不可用, 保持 RRF 顺序」）。
- ⚠️ `settings.SQLITE_PATH` / `settings.CHECKPOINT_DB_PATH` 是**退役中**的旧字段（切片 5.5 才物理删除），
  现阶段只剩"派生路径 / 测试隔离令牌"用途；**别再把它们当存储层真相**——存储层真相是 `settings.PG_DSN`。

### 3.1 历史复盘：2026-11-21 的 Milvus / 内嵌 etcd 事故（**已随向量库退役整体消失**）

> ⚠️ 本小节是**历史叙述**，保留是因为它解释了"为什么数据根必须是稳定的本地盘"这条至今有效的纪律。
> 事故本身发生在 **Milvus + 内嵌 etcd** 时代；切片 5 换成 PostgreSQL 之后，
> 这条故障链（内嵌 etcd 在坏盘上"起来就退 ⇒ ExitCode=0 ⇒ restart:unless-stopped 无限重启"）
> **在 PG 上整体不存在**（PG 的 WAL 刷盘失败会明确报错退出，不会静默正常收工）。
> ⇒ 下文里 **Milvus 专属的排障步骤**（etcd 卷属主、`fix_milvus_etcd_perm`、Milvus 健康检查）
> **已失效**（`start.sh` 里没有这些步骤了）；**仍然有效的只有一条**：
> **运行时数据根必须是稳定的本地盘**（会复位的 USB 外接盘会把任何数据库拖进重启循环）。

事故：`./start.sh` 报「Milvus 健康检查超时」，但 `docker logs vrstaff-milvus` 里 99% 是 etcd 的 raft 噪声
（`no leader at term N` 每秒几百行），看不出所以然。真实链条（四层，每层都有硬证据）：

1. **D: 是 USB 3.0 外接盘**（`Get-PhysicalDisk`：BusType=USB）。Windows 事件日志 8 小时内 **548 条
   `UASPStor` 129「Reset to device」**（每 16 秒一次），外加 `Ntfs` 140
   「failed to flush data to the transaction log, corruption may occur in VolumeId: D:」。
2. 盘一卡住，**读操作"永不返回"而不是抛异常** → Milvus 的 rocksdb 初始化阻塞在 cgo 调用里
   （goroutine dump 实测卡在 `gorocksdb.OpenDb`）。
3. **内嵌 etcd 与 Milvus 是同一个进程** → 同一个进程被阻塞，raft 选不出 leader →
   日志刷 `no leader at term N`。
4. Milvus 等 etcd 超时 → **以 `ExitCode=0` 退出**（它自己认为"正常收工"）→
   `restart: unless-stopped` 立刻拉起 → 再阻塞 → **无限重启循环**（实测一晚 **750 次**）。
   而 healthcheck **只认进程退出**，所以容器永远不报 unhealthy，用户只看到"健康检查超时"。

### 3.2 数据根不变量（**仍然有效** —— 与存储层换成什么无关）

- ⭐ **本机现状（2026-10-20）**：运行时数据已迁到 `C:/vrstaff-data`（写在 `backend/.env`
  的 `VRSTAFF_DATA_DIR`）。**D: 是 3.7TB USB 3.0 外接盘，每 16 秒复位一次，
  后续会换成健康盘或改成内置分区** —— 在那之前它不再承载任何运行时读写。
  仓库里保留 `D:/vrstaff-data` 作为**默认值**（换机器可移植），本机用 `.env` 覆盖。
  ⚠️ `D:/vrstaff-data` 里还留着迁移前的旧副本（**2026-10-23 实测 6.58GB** —— 其中 `models` 6.41GB、
  `milvus` 0.14GB，其余为零头；⚠️ **D: 上的枚举会挂住**：实测读 `D:\elasticsearch` 25s 无响应），
  等新盘就位、确认 C: 上的数据没问题后再删。
  ⭐ 另有**第三份模型副本**在**仓库工作区** `C:\codePlace\VRstaff\models`（6.41GB；`.gitignore` 的
  `models/` 已忽略它）—— 实测 `MODELS_DIR` 解析为 `C:/vrstaff-data/models`，**它不被配置使用**
  ⇒ 也是可删候选。两处合计约 **13GB**；删除属**人工操作**（D: 读会挂），别交给自动化。
- ⚠️ **运行时数据根必须是稳定的本地盘**，不能是会复位的 USB 外接盘。换盘只改一个变量：
  `VRSTAFF_DATA_DIR=C:/vrstaff-data`（compose 的 bind mount 与后端 6 个路径由它派生，两边同源）。
- ⚠️ **数据根是单一真相源**：`docker-compose.yml` 用 `${VRSTAFF_DATA_DIR:-D:/vrstaff-data}/...`，
  `backend/app/config.py::Settings._derive_runtime_paths` 派生 `MODELS_DIR` / `BM25_INDEX_PATH` /
  `SQLITE_PATH` / `CHECKPOINT_DB_PATH` / `UPLOAD_DIR` / `WORKSPACE_DIR`。
  守卫：`tests/test_data_root_single_source.py`
  - ⭐ **PostgreSQL 的数据卷也在数据根下**（compose bind mount `${VRSTAFF_DATA_DIR}/postgres`），
    但**连接串不派生**——走 `settings.PG_DSN`（`backend/.env`）⇒ 换盘改数据根，**换库改 `PG_DSN`**。
  - **根一旦显式设置就是整棵树的权威**（6 个路径全部重算）——否则"只改一半"就是**分裂脑**：
    容器写新盘、后端读旧盘，数据看似导入了、检索却恒空，且**没有任何报错**；
  - 根用默认值时，各字段保持"谁被显式设置谁赢"（`.env` 钉的路径照旧生效，**默认行为零变化**）。
  - ⭐ **测试/E2E 进程里别乱设根**：`VRSTAFF_DATA_DIR` 一旦显式，派生规则会**连显式给的
    `SQLITE_PATH` / `UPLOAD_DIR` / `CHECKPOINT_DB_PATH` / `BM25_INDEX_PATH` 一起覆盖** ——
    E2E 的数据隔离四件套（`tests_e2e/conftest.py` 显式注入的临时路径）会被废掉 → **直写生产库**。
    代价是 `MODELS_DIR` / `WORKSPACE_DIR` 会落到默认根 `D:/vrstaff-data`（D 盘不可访问），
    所以这两个要**单独显式**钉到可用的盘。
    ⚠️ **口径已被 2026-10-23 批次 7-I 改写**（见 §25）：E2E 现在**必须**显式设根 ——
    `tests_e2e/conftest.py` 把**根与 4 条子路径一起**指向同一个临时目录，派生重算后仍落在临时目录；
    只注入子路径反而会被根逐条覆盖。上面那句"E2E 四件套会被废掉"描述的是 7-I 之前那套
    "只注入子路径"的隔离；**单测至今仍是那套**（`tests/conftest.py` 只注入 `SQLITE_PATH` /
    `UPLOAD_DIR`、**不设根**，兜底靠 `_apply_isolation()` 直接改属性）。
  - ⚠️ **隔离副本（worktree）必须有等价的 `backend/.env`**：`tests/test_isolation_guard.py`
    的 `_prod_db_path()` **只读 `.env` 文件**（刻意**不**读 `settings.SQLITE_PATH` ——
    守卫生效时那个值已被指向 tmp_path，读了断言就永远成立 = 假绿）。
    副本没有 `.env` → 落到回落分支「返回 live settings.SQLITE_PATH」→ **prod 恰好等于 tmp**
    → 5 条核心防线一起红，而报错完全指不到真因（2026-10-22 实测）。
    补 `.env` 时**只写 `SQLITE_PATH`**（别写根，理由同上一条）。
    ⚠️ 2026-10-23 修正：`_prod_db_path()` 现在**先看根再看 `SQLITE_PATH`**
    （`tests/test_isolation_guard.py:71-79`）⇒ 补 `.env` 时**写根**（`VRSTAFF_DATA_DIR`）
    最省事（一条覆盖 6 条派生路径）；只写 `SQLITE_PATH` 也行 —— 但那样其余 5 条会落回
    默认根 `D:/vrstaff-data`（本机 D: 不可访问），必须再单独钉 `MODELS_DIR` / `WORKSPACE_DIR`。
    且**只写必要字段**（别把密钥复制进副本）。
- ⚠️ **`docker compose down -v` 之后必须修 etcd 卷属主**：named volume 新建时是 `root:root 755`，
  而 Milvus 以 uid=999 运行 → `InitEtcdServer` 失败 → `GetEtcdClient()` 解引用 nil →
  `panic: SIGSEGV` → **同样 `ExitCode=0` → 同样无限重启循环**（"换了存储层但忘了 chown"会伪装成
  和原来一模一样的症状）。修法在 `start.sh::fix_milvus_etcd_perm`（compose 注释里承诺过、此前**并不存在**）。
- ⚠️ **别把 etcd 的 named volume 当成"存储层已解决"**：它只保护 etcd 自己的 WAL，
  **保护不了 Milvus 的 rocksdb**（`rdb_data` 仍在数据根上）。盘一卡，etcd 与 Milvus 一起完蛋。
- ⚠️ **`ExitCode=0` + `restart: unless-stopped` = 静默的重启风暴**：每次重启都在同一块出问题的盘上重试。
  `start.sh` 现在会**识别重启风暴（RestartCount 增长 ≥3）→ 打印可执行诊断 → 停掉容器**
  （`docker stop` 后 `unless-stopped` 不会自动拉起），避免把偶发故障变成持续损坏。
  诊断内容：重启次数 / 退出码 / `no leader` 日志证据 / 数据根位置 + 两条可粘贴的
  `Get-WinEvent` 命令（查 `UASPStor` 与 `Ntfs`）。⚠️ 启动脚本里**不自己查磁盘健康**——
  盘坏时 WMI/CIM 查询本身就会挂住，在启动路径里挂住比报错更糟。

### 检索链路上被这个事故掩盖的另一个真 bug（已修）

`backend/data/seed_data.py::seed_retrieval` 里 `from app.retrieval.source_names import derive_source_name`
写在 FAQ 循环**之后** → Python 把整个函数作用域的同名名字判成**局部变量** → 循环里第一次调用就
`UnboundLocalError` → 异常发生在**写 Milvus 与建 BM25 之前** → **向量路与关键词路一起废掉**，
而外层只打印一句「retrieval 导入失败(不影响主链路)」，末行却是「Milvus:✗」。
守卫：`tests/test_seed_retrieval_import_order.py`（已验真：把导入还原回循环后守卫变红）。

## ⭐ 数字员工子系统（ActionBus / 任务域）——本次重构的承重墙

「企业智能员工」把 VRstaff 从问答 chatbot 升级为执行任务的虚拟员工。以下不变量**全部有守卫测试**，改这些区域前先读对应测试。

### A. 动作总线（`app/actions/`）—— 所有副作用的唯一收口点

- **四档风险分级**（`risk.py`）：`READ`（自动）/ `WRITE`（可逆写，自动+审计）/ `EXTERNAL`（外部副作用，需审批）/ `DESTRUCTIVE`（不可逆，需审批+确认）。⚠️ **未声明 risk 的工具一律按 `DESTRUCTIVE`**——`normalize_risk` 对 None/空串/未知名/unhashable 输入归最严档且**不抛异常**。缺省宽松 = 静默越权（与 §8.1 的 `permitted_doc_ids` 同源教训）。守卫：`tests/actions/test_risk_gate.py`
- **`ActionBus.invoke()` 是唯一执行入口**（`bus.py`）：幂等键 `sha256(task_id|step_index|tool_name|canonical_json(args))` + `task_actions.idempotency_key` UNIQUE；重放=读存储结果**不重跑**；双闸 = 状态机闸（`may_execute`）+ 风险闸（含**自审批拦截** `decided_by != requested_by`，在纯函数层，API/定时/测试都逃不掉）；每种结局（EXECUTED/FAILED/REJECTED/DENIED/PENDING_APPROVAL）必落一行 `task_actions`。守卫：`tests/actions/test_idempotency.py` + `test_risk_gate.py`
- **AST 守卫两件套**（改工具/MCP 接线前必读）：
  - `tests/actions/test_bypass_guard.py`：全 `app/**` 扫描，任何绕过 ActionBus 直接把 MCP 传输层包成 StructuredTool 的位置即红。⚠️ 词汇表封闭在 mcp_client 的函数名上——裸用 mcp SDK 的旁路抓不到，别绕开 StructuredTool 路线
  - `tests/actions/test_exit_point_guard.py`：`call_mcp_tool/list_mcp_tools` 只能出现在 mcp_client 的总线执行器闭包内；`action_scope` 必须绑在员工 `__call__` 里
- **执行器工厂唯一**：`mcp_client.make_server_executor(config)`——工具包装与审批恢复驱动共用，别复制执行语义
- **MCP 失败语义三件事**（每件都曾把失败变成"成功"）：① 传输层错误要抛（不吞成文本）② `is_error`/`isError` 标志要查（stdio 与 **SSE 两条路径都要**，MCP 失败是正常返回不是异常）③ 失败判定必须在 `render_outcome` **之前**（渲染成"[动作失败]…"文本交回 = Agent 以为成功）。守卫：`tests/actions/test_mcp_wiring.py` + `tests/retrieval/test_mcp_transport.py`

### A2. 员工文件/Shell 工具（2026-10-08 新增）⭐

让数字员工真正"动手"——两个内置 stdio server，绑 it_support 试点：

- **`workspace_server`**（`mcp_servers/workspace_server.py`，风险档 `WRITE`）：`read` / `write` / `edit` 三件套，路径严格落在 `WORKSPACE_DIR`（`config.py` 默认 `D:/vrstaff-data/workspace`，生产经环境变量覆盖）之内。校验用 `mcp_servers/_workspace.py::resolve_workspace_path` —— 拒绝绝对路径 / `..` / symlink 逃逸（code_search.py:224-242 同款三层防御，调用方**必须使用返回值**）。`read` 大于 256KB 截断+标注（防止 LLM 上下文被巨型日志撑爆），`edit` 非 `replace_all=True` 时 old_string 出现次数 ≠1 拒绝（防误替换）。
- **`shell_server`**（`mcp_servers/shell_server.py`，风险档 `DESTRUCTIVE`，每条必审批）：**白名单 + 参数数组**实现（不是任意 `bash`）。名字沿用 `bash` 因用户原始需求，实现是 `subprocess.run([cmd, *args], shell=False, cwd=WORKSPACE_DIR, timeout=60s)`，命令名硬白名单（POSIX: `ls/cat/find/grep/head/tail/wc/pwd/echo` 等安全可读子集；Windows: `findstr/where`，env `ALLOWED_SHELL_COMMANDS` 可追加），参数走数组**不展开 shell 元字符**——LLM 无法用 `$VAR` / glob / `;` `&&` `|` 注入。**安全闸=审批**：每条必停 PENDING_APPROVAL + 审批后 `resume_after_decision` 重放真执行 + 自审批拦截（`risk.py:140-148` + `repo.decide_approval` 纯函数层双闸）。
- ⭐ **白名单必须诚实**（2026-10-10 实测修正）：Windows 侧曾收录 `dir` / `type` / `cd` —— 它们是 **cmd.exe 内建、没有对应 exe**，而实现是 `shell=False` 的 `subprocess.run`，于是 100% `FileNotFoundError`，报成"命令 'dir' 不在 PATH 中"。**症状极具误导性**：白名单明明写着 dir，看到"不在 PATH"的人会去查 PATH 传递，而真因是这个能力从一开始就不存在。白名单是安全边界，**边界承诺做不到的能力比不做更糟**。守卫：`tests/actions/test_shell_server.py::test_windows_whitelist_has_no_shell_builtins`。加任何命令前先确认它在目标平台上**有真 exe**。
- **stdio MCP 子进程 + stdlib 净化环境的坑**：`mcp SDK` 启动 server 用净化 env，普通 `os.environ` 传不到子进程 —— 任何 workspace/shell 路径相关 env **必须**经 `extensions.config["env"]` 字段注入（`MCP_STATE_DIR` 同款先例）。新测试在 fixture 里就这么做。**`PYTHONPATH` 必须显式塞进 env**（子进程需要能找到 `_workspace.py` 模块），这是 mcp_servers/ 跨进程启动的隐藏成本。
- **沙箱不变量**（见 `mcp_servers/_workspace.py` 头注释）：
  1. workspace_server / shell_server 共享 `resolve_workspace_path`，任何文件操作必须使用其返回值（**校验与使用不同值 = 防护失效**，code_search.py:268-274 同款教训）
  2. tool 函数内不直接执行副作用，工具调用经 ActionBus → 走 `task_actions` 审计 + 幂等键（`sh256(task_id|step_index|tool_name|args)`）—— 所以同一个意图重试不会执行两次
  3. 失败必须以异常穿透（`mcp_client._render_or_raise`），不能渲染成"成功"文本
- 守卫：`tests/actions/test_workspace_server.py`（8 项）+ `tests/actions/test_shell_server.py`（8 项，含 DESTRUCTIVE 审批闭环实弹 + 自审批拦截）+ `tests/test_employees_roster_fields.py`（capability 形状漂移）+ `tests/test_extension_readonly_pack_guard.py`（切片 2d：写接口下线 / 风险档逐个声明 / 前端只读）
  ⭐ **切片 2 · 2d 起**：这两个 server 是**内核内置 server**（`app/packs/toolbinding.py::BUILTIN_SERVER_SCRIPTS`），**由包声明启用**（`tools.builtin: [workspace, shell]`）并绑定给岗位；**server id 就是包里声明的 id**（`workspace` / `shell`，不是旧库的 `workspace_server`）⇒ 动作行上的 `server_id` 必须按新 id 写，否则审批重放按 id 反查不到。
- ⚠️ 旧的两个 demo 脚本（demo_e2e_workspace.py / demo_e2e_mcp.py）已随**切片 2 · 2d**（数据库种子下线）删除。
- ⭐ **切片 2 · 2d 起，拓展管理页是**只读清单**（规约决策 49/65/80）：列表 = **包里声明的 server**，显示 server / **绑定岗位** / **风险档** / **探活结果**；新建·修改·删除**全部下线**（路由表里只剩 `GET /api/extensions`、`GET /api/extensions/status`、`POST /api/extensions/{id}/test`）⇒ **要改绑定，改包的清单一行再重启**（页面不再是配置入口）。
- ⚠️ **it_support 绑了这两个 server 后, 它不再走"无工具单趟作答"**——任何有 `task_id` 的图状态都会进 `_run_tool_loop`。`graph/test_employee_nodes.py::TestEmployeeBindsActionContext::test_context_is_bound_while_answering` 用 `task_id=""` 强制走单趟路径, 反映真实边界

### B. 任务域（`app/tasks/`）—— 任务是一等公民

- **状态机**（`state_machine.py`，纯函数）：9 状态 15 转移，穷尽表、终态不可迁出；`may_execute` 规定 WAITING_APPROVAL 下任何高风险动作不得执行（即使带审批标志）。⚠️ `repo.compare_and_set_status` 是**唯一写入口**且内置转移表校验（非法迁移抛 ValueError，合法但状态不匹配返回 False——两个失败轴不要混）；新代码禁止直写 `UPDATE tasks SET status`。守卫：`tests/tasks/test_state_machine.py` + `test_repo.py`
- **审批是独立资源**：`POST /api/approvals/{id}`（不是 `/tasks/{id}/approve`——审批中心是跨任务待办列表）；自审批 403 且**不消耗审批额度**；审批单由总线在落 PENDING_APPROVAL 时**自动**创建；动作停进 PENDING_APPROVAL 时总线同时把任务 CAS 到 WAITING_APPROVAL
- **审批定案后必须驱动恢复**（`actions/resume.py::resume_after_decision`）：批准→重放已批动作（claim 仲裁 + `approved_by` 回写动作行）→ **重入当前步骤**（`harness_run.reenter_after_approval`，全新上下文；已批动作的结果从动作账本读）；拒绝→动作 REJECTED、任务 CANCELLED。曾断在这里：approve 只改审批表，`render_outcome` 承诺"自动继续"但什么都不会发生
- ⭐ **harness（切片 3，规约决策 30-35）**：`harness.py` 是**纯函数**内核（计划结构 / 续跑点 / 三种预算触顶 / 验收重做 / 审批分叉 / 一步上下文，**不 import repo/LLM**）；`harness_llm.py` 是三个 LLM 侧角色（初始化器=一次调用出结构化计划、工作者=每步全新上下文的工具循环且**必须以 `finish_step` 收尾**、验收=每步一次调用判通过/不通过+理由）；`harness_run.py` 是编排器（PENDING→PLANNING→PLANNED→EXECUTING→VERIFYING→DONE/FAILED；审批挂起 ⇒ WAITING_APPROVAL；EXECUTING 的任务从库里**未完成的步骤**续跑）；`harness_patrol.py` 是巡检（到期入队→串行认领执行→过期审批/停滞动作清扫）。
  - ⭐ **`finish_step` 是任务层工具，不进内核内置工具表**（规约决策 24 的内核工具表是封闭的 6 个）⇒ 加第 7 个会破掉那份表。
  - ⭐ **三种预算触顶分别显式失败并写明原因**（步数 / 工具调用 / 时长）——「卡了」不是原因。
  - ⭐ **收尾那次工具调用也计入预算**（否则「第 16 次才收尾」的步绕过预算 ⇒ 预算成了一句空话）。
  - ⚠️ 守卫阈值必须用**字面量**，常量另有独立断言（阈值引用被测常量 ⇒ 空判据）。
  - 守卫：`tests/tasks/test_harness_{budget,llm,run,scope}_guard.py`（70 条）+ 探针 `scripts/dev/probe_harness_*_red.py`（28 条变异全部自证红）
- **任务执行入口**：`POST /api/tasks/{id}/run` 走 harness（同步 LLM 调用 ⇒ 端点用 `asyncio.to_thread` 包）；`POST /api/tasks/hooks/scan` = `harness_patrol.run_due_tasks`（到期入队 + **排空队列** + 过期审批清扫 + 看门狗）；`POST /api/chat` 带 `task_id` = 以任务身份对话（内核侧，状态取库里真实值）；`POST /api/tasks/hooks/{source}` = **事件入口只留一条**（规约决策 39）：验签（缺密钥时如实标注 `unverified`）+ 事件去重 → **建任务**（Trigger 收件箱与 LLM 二筛已删除）
- **队列**（`queue.py`）：dedup_key UNIQUE 承担跨任务幂等（webhook 至少一次语义 + 周期巡检都会重复投递）；任务终态必须 `release()` 释放 dedup_key，否则周期任务第二轮被永久去重；⚠️ `scan_due` 入队的必须是**原任务**，克隆新任务 = 审计分裂在两个 task_id 上
- **`GET /api/tasks/queue` 等字面量路由必须注册在 `/tasks/{task_id}` 之前**——FastAPI 按注册顺序匹配，遮蔽后 404 "Task not found: queue"（同一坑踩过三遍：hooks/scan、taskmeta/health、queue）
- **组织级事实记忆**（`memory/org_facts.py`）：只从 **DONE** 任务沉淀 SOP/制度类事实（不从对话抽取——防幻觉固化），每条带 `source_task_id` 可回溯可撤销，写入走总线 risk=WRITE
- ⭐ **读任务的函数必须自己保证表存在**（2026-10-20 修复）：`repo.employee_task_stats()` 曾假定"任务表已经被建好了"——而任务表要等**第一次建任务**才被 `ensure_schema()` 建出来。于是全新库上名册端点 `/api/employees` 每次轮询都抛 `no such table: tasks` → 被调用方 except 吞掉 → 静默降级成"全员 idle"。**"全员 idle"既可能是算出来的也可能是崩出来的，界面上完全一样**（实测一次 E2E 刷了 78 条 warning）。修法：repo 层函数自己先 `ensure_schema()`（幂等）——先例是 `queue.py` 的巡检入口注释："不该要求调用方先建表"。守卫：`tests/test_employees_roster_fields.py::TestFreshDatabaseRoster`

### C. 新表与新权限位

- 新表（内联 `CREATE TABLE IF NOT EXISTS`，无迁移框架）：`tasks` / `task_events`（append-only 审计）/ `task_actions`（幂等+审计）/ `task_approvals` / `org_facts` / `task_queue`
- RBAC 新权限位（`app/rbac.py`——注意在 app 根不在 auth/ 下）：`task:read` / `task:create` / `action:approve`（仅 admin）/ `action:execute`（admin+editor，驱动运行器与巡检）。**审批权与执行权分离**：editor 能发起能执行，不能批
- 前端员工体系（员工是一等对象）：
  `components/pages/`（`ChatRetrievalPage`（标准 RAG 知识库画布）/ `EmployeesPage`（名册卡阵画布）/
  `OrchestrationPage`（ActionBus 审计流水 + 任务台；DAG 画布已删）/ `ObservabilityPage`）、
  `components/SettingsPage.tsx`（设置页：文档与知识图谱 / 知识与检索 / 系统三组折叠承载；会话（对话管理）不在这里重复出现）/
  `shell/`（`ModuleRail.tsx`（左栏：知识库模块渲染「会话」分组（对话管理，内嵌 Sidebar）+ 全局设置入口；虚拟员工模块渲染自己的分组 + 全局设置入口；唯一名册轮询挂载点）/
  `ModuleSwitch.tsx`（知识库 / 虚拟员工双模块切换器）/
  `RailGroup.tsx` / `ConversationRailGroup.tsx` / `DocumentRailGroup.tsx` /
  `StationRailGroup.tsx` / `navigation.ts`（导航规则全局单主））、
  `TopNav.tsx`（细品牌条：品牌位 + 用户菜单）/ `MessageDock.tsx`（纯通知 FAB）/
  `AppDrawer.tsx`（全局抽屉外壳）+ `DocumentDetailPanel.tsx` / `GraphDrawer.tsx` /
  `RetrievalConfigDrawer.tsx` / `NotificationDrawer.tsx`、
  `DemoBadge.tsx`（演示档角标）/ `StatusDot.tsx`（状态点）/ `CodePane.tsx`（恒暗代码块）、
  `EmployeesRoster.tsx`（名册卡阵）/ `EmployeeWorkspace.tsx`（工作台三 tab）、
  `VirtualOffice.tsx`（虚拟办公室·卡通场景）+ `OfficeScene.tsx` / `OfficeRoom.tsx` /
  `OfficeDesk.tsx` / `OfficeDeskArt.tsx` / `OfficePerson.tsx` + `OfficeEmployeeDrawer.tsx`、
  `assets/office/{people,furniture,room}.tsx`（六名员工的坐姿像与房间家具·内联 SVG）、
  `EmployeeAvatar.tsx`（手绘 SVG + `employee_id` 确定性 identicon 兜底）、
  `EmployeeActivityBar.tsx`（对话流里的受理人 / 动作流水 / 等审批横幅）、
  `views.ts`（视图注册表·`Module` + 四槽位 `NavSlot` + `CANVAS_TAB_VIEWS` 深链表 + 侧栏宽度真相源）、
  `theme/antdTheme.ts`（`buildThemeConfig()` 常量工厂）+ `theme/tokens.gen.ts`（单表）、
  `styles/tokens.css`（中性灰单主题设计系统，唯一真相源）+ `styles/shell.css`（全局外壳样式层）+
  `styles/office.css`（虚拟办公室样式层）+ **`styles/views/*.css`（视图样式层·七份，含 `settings.css`）**、
  API 封装 `frontend/src/api/tasks.ts` + `frontend/src/api/office.ts`

### C2. 管理页（RBAC 操作面）的字段语义（2026-10-20 修复，**先读这一节再改 `app/api/admin.py`**）

事故：管理 → 用户管理 → 编辑用户 → 团队选择器上点叉清空 → 保存。
界面弹绿色「已更新」，**团队纹丝不动**。两层叠加，每层单独看都很合理：

1. 前端 `team_id: editForm.teamId || undefined` —— `JSON.stringify` 会把
   `undefined` 的键**整个丢掉**，请求体里根本没有 `team_id`。
2. 后端 `if req.team_id is not None:` —— Python 的 `None` 同时代表"没传"和
   "传了 null"，于是"清空"被当成"没传"**静默吞掉**；端点又固定回
   `{"ok": true}`，于是"什么也没改"和"改成功了"在响应上**完全一样**。

现在的**三条**不变量（守卫：`backend/tests/test_admin_user_update_semantics.py` 9 条 +
`frontend/e2e/admin.spec.ts` 9 条，**改前先读**）：

- ⭐ **"缺席"与"显式 null"必须可区分**：
  - 前端清空某字段一律发 **`null`**（`team_id: value || null`），**不发 `undefined`**；
  - 后端判据用 Pydantic v2 的 `model_fields_set`（**只含客户端实际发来的字段名**），
    即 `if "team_id" in req.model_fields_set:`，**不要**用 `is not None`。
  - FastAPI 构造 body model 时保留该语义（`{}` → `fields_set=[]`；
    `{"team_id": null}` → `fields_set=['team_id']`）。
- ⚠️ **同一个接口里两套清空约定**：`role_ids` 用 **`[]`** 表示清空
  （`[] is not None` 成立），`team_id` 用 **`null`**。历史包袱，但改它会波及
  更多调用方、收益为零 → 保持现状，**两套都要写进守卫**。
- ⭐ **给更新类端点写断言要断言"回读后的状态"，不要断言状态码**：
  `status_code in (200, 204)` 证明不了任何事（既有 `test_update_user` 就这么写的，
  后端完全忽略 `team_id` 它照样绿）。改完**再查一次**（GET 或查库），断言字段真的变了。
- ⭐ **操作一个可能不存在的对象要先确认存在并回 404**：
  `update_user` / `disable_user` / `reset_password` 曾对不存在的 `user_id`
  一律回 ok —— 其中重置密码会给一个**不存在的账号**生成并返回初始密码
  （给幽灵发凭证）。现统一 404 `User not found`。
- ⭐ **外键语义的字段要有引用完整性防线**（2026-10-20 补）：
  `users.team_id` 有外键语义，但库里**没有真的建外键约束**（Alembic 的 `users.team_id`
  只建了索引，没建 FK —— 切片 5 迁 PG 后同样如此）。没有约束 + 没有校验 → 就能写进一个不存在的 `team_id`
  → **悬空引用**成立：编辑弹窗的团队选择器显示裸 id，用户保存时还把它原样写回。
  两条防线（守卫：`backend/tests/test_admin_user_update_semantics.py` 7 条）：
  - **写之前校验**：`update_user` / `create_user` 写 `team_id` 前用 `_team_exists`
    确认目标团队存在，不存在回 **400**（注意是 400 不是 404：被操作的用户**存在**，
    有问题的是**请求体里引用的那个团队**不存在）。显式 `null`（清空）不校验 ——
    它是"解除引用"，不指向任何团队。
  - **删之前解引用**：`delete_team` 只挡 **active 成员**；已禁用成员不在挡的范围内，
    于是它们的 `team_id` 会指向一个**即将被删掉的团队**。现在删之前先把
    非 active 成员的 `team_id` 置空（同一事务），悬空状态就不会产生。
  - `delete_team` 对**不存在的团队**回 404（否则"删了个不存在的"与"删成功了"
    在响应上完全一样）。
