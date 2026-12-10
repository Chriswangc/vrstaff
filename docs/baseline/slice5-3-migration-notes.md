# 切片 5.3 迁移作业书（SQLite → PostgreSQL）

> 本文件是**迁移期的作业书**，不是永久文档。切片 5.5 收口后会把它归档到 `docs/archive/`。
> 它由切片 5.3 的实施者共用，**每个模块的迁移者都必须先读它**。

## 0. 一句话

业务模块的存储底座从 `sqlite3` 换成 PostgreSQL。**不是重写业务逻辑**，是把"怎么连库、怎么写占位符、异常怎么分类、行怎么取"这四件机械的事交给适配层 `app/storage/dbx.py`，让每个模块的改动只落在**真正有语义差异的地方**。

## 1. 适配层 API（`app/storage/dbx.py`）

```python
from app.storage import dbx

conn = dbx.connect()                       # 从池里取一条连接（原来的 sqlite3.connect(path)）
cur = conn.execute("SELECT id FROM users WHERE name = ?", (name,))
row = cur.fetchone()
row[0]        # 下标取法（业务代码里 int(row[0]) 很多）
row["name"]   # 列名取法
dict(row)     # 可转 dict（ingest.py / extensions.py 用过）
conn.commit(); conn.rollback(); conn.close()
```

异常类型（与 sqlite3 **同名同义**，所以 except 子句的语义不变）：

| sqlite3 | 适配层 |
|---|---|
| `sqlite3.Error` | `dbx.DBError` |
| `sqlite3.IntegrityError` | `dbx.IntegrityError` |
| `sqlite3.OperationalError` | `dbx.OperationalError` |
| `sqlite3.ProgrammingError` | `dbx.ProgrammingError` |

类型注解：`sqlite3.Connection` → `dbx.Connection`。

## 2. SQL 规则（**逐条对照**）

### 2.1 可以保留原样的（适配层会自动翻译）

- `?` 占位符 —— 自动变 `%s`。**注意**：SQL 里字面量中的 `%` 会被转义，调用点不用管。
- `INSERT OR IGNORE INTO ...` —— 自动变 `INSERT INTO ... ON CONFLICT DO NOTHING`。
- `datetime('now')` —— 自动变 `now()`。

### 2.2 必须手改的（适配层**会抛 `NotSupportedError`**，跑起来就炸）

| SQLite 写法 | PG 写法 |
|---|---|
| `INSERT OR REPLACE INTO t (a,b) VALUES (...)` | `INSERT INTO t (a,b) VALUES (...) ON CONFLICT (冲突列) DO UPDATE SET a=EXCLUDED.a, b=EXCLUDED.b` |
| `PRAGMA table_info(x)` | **删掉** —— schema 的真相源是 Alembic（`backend/alembic/versions/0001_baseline.py`） |
| `julianday(col)` | `EXTRACT(EPOCH FROM col)`（结果是秒数，不是天） |
| `strftime('%s', col)` | `EXTRACT(EPOCH FROM col)` |
| `ifnull(a,b)` | `COALESCE(a,b)` |
| `group_concat(x)` | `string_agg(x::text, ',')` |
| `sqlite_master` | 删掉 |
| `last_insert_rowid()` | `RETURNING id`（或 `cur.lastrowid` 兜底） |

### 2.3 语义差异（**最容易漏**）

1. **LIKE 的大小写**：SQLite 的 `LIKE` 对 ASCII **不区分大小写**，PG 的 `LIKE` **区分**。
   ⇒ 所有查用户名 / 角色名 / 权限码 / 包名的 `LIKE` 必须改成 **`ILIKE`**。
   （`ESCAPE '\'` 语法两边一致，可保留。）
2. **布尔列**：PG 基线里下列列是 `boolean`，而 SQLite 时代写侧写的是 `1/0`
   ⇒ 写侧必须改成 `True/False`：
   `workflows.active` / `roles.is_system` / `users.must_change_password` /
   `documents.is_public` / `conversations.pending_interrupt`。
   读侧 `bool(row[0])` 仍然可用（PG 读出来就是 Python bool）。
3. **时间列**：PG 是 `timestamptz`（统一 UTC）。
   ⇒ 写入用 `datetime.now(timezone.utc).isoformat()` 或 PG 的 `now()`；
   不要再写本地时间字符串。
   SQLite 的 `datetime('now','localtime')` 已被适配层改写为 `now()`（口径统一到 UTC）。
4. **DDL 归属**：模块里的 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ADD COLUMN`
   **全部删除**（Alembic 已是唯一真相源）。
   ⚠️ 但**幂等 seed 的 INSERT 必须保留**（系统角色 / 权限 / 团队这类"业务数据"），
   它们的 `INSERT OR IGNORE` 由适配层自动翻译。
5. **`conn.row_factory = sqlite3.Row`** —— 删掉（适配层自造的 `Row` 两种取法都支持）。
6. **`sqlite3.connect(settings.SQLITE_PATH)`** —— 改成 `dbx.connect()`（**不传路径**）。

## 3. 事务语义

- sqlite3 时代：`conn = connect()` → 若干 `execute` → `conn.commit()`。
- 适配层保留了同样的形状：`dbx.connect()` → `execute` → `conn.commit()`。
- ⚠️ **不要**把多个模块的写操作塞进一个连接；保持"一个函数一个连接"的原样。
- ⚠️ 连接**必须 `close()`**（sqlite3 时代靠 GC，适配层也靠 `__del__` 兜底，
  但显式 close 更可靠；池满时会阻塞）。

## 4. 纪律

- 中文注释写「**为什么**」，不要写「是什么」。
- `ruff check` 必须过（line-length 100）。
- **只改自己负责的文件**（并行迁移，别人的模块不要碰）。
- 改完跑**该模块相关的测试**；红了要分清是"迁移改错了"还是"测试的替身是 SQLite 形状"。
  后者 ⇒ **改测试的替身**（让它连真 PG，或换成新 API 形状的替身），
  **不许**为了让测试绿而把产品代码改回 SQLite 语义。
- ⛔ **不许** `git checkout` / `git reset` 还原（共享工作区）。

## 5. 真库连接

- 本机解释器：`backend\.venv\Scripts\python.exe`（系统 Python 3.12 没有依赖）。
- PG：`postgresql://vrstaff:vrstaff@localhost:15432/vrstaff`（容器 `vrstaff-postgres`）。
- 连接串来自 `backend/.env` 的 `PG_DSN`（**不要打印它的值**）。
- 表结构已经由 `alembic upgrade head` 建好（19 张业务表 + `chunks`）。
- ⭐ **列名/类型的真相源 = `backend/alembic/versions/0001_baseline.py`** ——
  动手前先读它，确认你要写的列**真的存在**、类型对不对
  （例：`workflows.active` 在 PG 里是 boolean，不是 integer）。
- ⛔ 不要在真库里删改业务表数据；测试要建表就建**带唯一名**的临时表并在 finally 里删掉。

---

## 6. ⭐ 收尾补记（切片 5.5 · 2026-12）

> 本节是**作业书执行完之后**补的：记录"作业书写得对的地方 / 漏的地方"，供下一次迁移照抄。

### 6.1 作业书写对了的

- **适配层先行**是对的：50+ 处调用点分批改，每个模块只落"真正有语义差异的地方"。
- **"没把握的写法抛 `NotSupportedError`"** 这条纪律救了几次 ——
  `INSERT OR REPLACE` / `PRAGMA` / `julianday` / `ifnull` / `group_concat` /
  `sqlite_master` / `last_insert_rowid` 全部显式拒绝 ⇒ 迁移期没有"悄悄翻译成
  一个语义相近但不一样的 PG 写法"。

### 6.2 作业书**漏了**的（下次必须先写进作业书）

1. ⭐⭐ **boolean 列**：PG 的 `boolean` 不收 `1/0` ⇒ 写侧必须改成 `True/False`。
   漏改的典型症状：`column "must_change_password" is of type boolean but
   expression is of type integer`。本轮踩了 4 处（`users.must_change_password` /
   `roles.is_system` / `conversations.pending_interrupt` / `documents.is_public`）。
   ⇒ **作业书里应该有一张"布尔列清单"**。
2. ⭐⭐ **时间列**：SQLite 侧存的是**本地时间字符串**，PG 侧是 `timestamptz` ⇒
   对账必须**按列口径**归一（只按 Python 类型归一会把"内容相同"判成"不同"）。
3. ⭐⭐ **真外键**：基线只保留 `messages → conversations` 一条 FK（`ON DELETE CASCADE`）
   ⇒ SQLite 时代"能插孤儿消息"的测试在 PG 侧会被拒 ⇒ 造数据前必须先造父行。
4. ⭐ **`INSERT ... VALUES (?, ?, ?, 0, ...)` 里的字面量布尔**不会经过适配层翻译
   （适配层只翻译 `?` 与 `INSERT OR IGNORE`）⇒ 字面量必须手改成 `TRUE/FALSE`。
5. ⭐ **`conn.close()` 不提交**：适配层的 `close()` 把连接还给池，池会**回滚**
   未提交的事务 ⇒ 忘记 `commit()` 的写**静默丢失**（不报错）。
   本轮这条以 `rolling back returned connection` 的 warning 形式出现过多次。

### 6.3 迁移期造出来、**必须留在仓库里**的东西

| 文件 | 作用 |
|---|---|
| `backend/app/storage/dbx.py` | 适配层（过渡层；不是永久架构） |
| `backend/app/storage/migrations.py` | 启动期 schema 就位检查（fail-closed） |
| `backend/tests/_pg_isolation.py` | 测试库派生 + 建库 + 迁移 |
| `backend/tests/_pg_truncation.py` | **每用例清业务表**（PG 时代没有"每用例一个库文件"） |
| `backend/scripts/migrate_sqlite_to_pg.py` | 一次性存量搬迁 + 逐表对账（19/19 表 OK） |
| `backend/scripts/dev/prepare_e2e_db.py` | 浏览器级 E2E 的隔离库备库 |

### 6.4 ⭐⭐ 收尾期实测踩到的两个**判据自身有缺陷**的坑（2026-12-10）

这两条不是"作业书漏了"，是**迁移期新造出来的东西**（适配层 + 判据）本身有洞。
它们的共同症状：**守卫按设计响亮，但判据扫错了地方 ⇒ 假红**，而且
上层 `except Exception` 会把假红吞成"查不到数据" ⇒ 最贵的错法。

#### 6.4.1 `_reject_unsupported` 扫全文 ⇒ 注释里的 SQLite 函数名被当成"用了 SQLite 语法"

- **症状**：`tracer._query_recent_traces` 的整条查询被抛 `NotSupportedError`
  ⇒ 被上层 `except Exception` 吞成"降级" ⇒ 观测面板永远显示"取不到"，
  而真因只是**注释里**写了一句 `strftime('%s', ...)`。
- **修法**：判据只扫**代码区**（复用同文件已有的 `_spans()` 分词），
  注释与字符串字面量里的函数名**不算**"用了 SQLite 语法"。
- **守卫**：`tests/test_storage_dbx_contract.py::test_sqlite_function_name_in_comment_is_not_rejected`
  + 探针变异 **R7**（判据改回扫全文 ⇒ 该用例必须红）。

#### 6.4.2 ⭐⭐⭐ psycopg **不认识 SQL 的注释与字面量** ⇒ 注释里的 `%s` 被数成占位符

- **症状**：`ProgrammingError: the query has 2 placeholders but 1 parameters were passed`
  ⇒ 又被 `except Exception` 吞成"降级" ⇒ 症状是"查不到数据"，
  真因在**一条注释**里 ⇒ 排查成本极高。
- **根因**：psycopg3 用**正则扫整条 SQL** 找 `%s` / `%b` / `%t` ⇒
  注释里的 `strftime('%s', ...)` 与字面量里的 `'%abc%'` 都会被当成占位符。
- **修法**（`app/storage/dbx.py`）：
  - 带参数时，注释与字面量里的 `%` 转义成 `%%`（psycopg 会还原成 `%`）；
  - **不带参数时原样保留**（psycopg 无参数时根本不解析占位符 ⇒
    这时再转义会把 `LIKE '%abc%'` 写成 `LIKE '%%abc%%'`，PG 收到两个百分号）；
  - `translate_sql(sql, *, with_params=...)` 把这个口径**显式化**，
    `Cursor.execute` 按"这次有没有传参"如实传 ⇒ 调用方不必自己判断。
- **守卫**：`tests/test_storage_dbx_contract.py` 里 4 条（注释转义 / 字面量转义 /
  无参数不转义 / **占位符个数必须等于参数个数**）
  + 探针变异 **R8**（注释不转义 ⇒ 必须红）。
- ⚠️ **下次迁移的作业书里应该有一句**：
  「适配层必须**知道**驱动有没有在解析占位符」——这不是 psycopg 特有的，
  是所有"用 `%` 做占位符的驱动"的共性坑（`%` 在 SQL 里还有别的含义：
  LIKE 通配符、模运算、printf 风格格式串）。

### 6.5 ⭐⭐⭐ `except dbx.IntegrityError` —— **except 子句的表达式是懒求值的**（2026-12-10）

- **症状**：`tests/actions/test_idempotency.py::test_insert_collision_does_not_raise_to_caller`
  红，报的是
  `AttributeError: module 'app.storage.dbx' has no attribute 'IntegrityError'`
  ⇒ 真正的原因（唯一键冲突，SQLSTATE 23505）被彻底盖掉。
- **根因**：`app/storage/errors.py` 定义了整套异常（DBError / IntegrityError /
  OperationalError / ProgrammingError / NotSupportedError），
  但 `dbx` **只重导出了其中两个** ⇒ 业务代码写的 `except dbx.IntegrityError:`
  在**异常真的发生并传播到该子句时**才求值 ⇒ 那时才 AttributeError。
  ⇒ **平时一条路都绿**，只在真出问题时炸，而且报的不是真因。
  受影响的点共 12 处（bus / queue / repo / admin×3 / conversation / ingest / rbac …）。
- **修法**：`dbx` 重导出整套异常（门面即业务侧唯一的异常入口）。
- **守卫**：
  - `tests/test_storage_dbx_contract.py::test_dbx_exports_every_attribute_used_by_app_code`
    —— AST 扫 `app/` 下所有 `dbx.<名字>` ⇒ **用到的每个名字都必须真的存在**
    （用 AST 而不是字符串扫描：注释里的 `dbx.IntegrityError` 不是使用点）；
  - `tests/test_storage_dbx_contract.py::test_dbx_exports_the_whole_error_family`；
  - 探针变异 **R9**（把 `IntegrityError` 从门面拿掉 ⇒ 必须红）。
- ⚠️ **作业书里应该有一句**：「适配层的门面必须**导出**业务代码按名字引用的每一个符号」——
  `except` 子句是懒求值的 ⇒ 缺一个名字，平时全绿，出事时炸，且炸得看不懂。

### 6.6 退役要覆盖三处：运行时 / 依赖清单 / 测试替身（2026-12-10）

- Milvus 退役时 `pymilvus` / `chromadb` 已从 requirements 拿掉，
  但 **SQLite 的两个包**（`langgraph-checkpoint-sqlite` / `aiosqlite`）还留着
  ⇒ 新机照单全装一个**没人调用的 SQLite saver 客户端**（checkpointer 已换
  `AsyncPostgresSaver`）⇒ 属"装得上、没人用"的残桩。
- 同时 `tests/conftest.py` 里还有 **chromadb 的假模块替身**（随 chromadb 一起变成死代码）。
- **修法**：
  - requirements 去掉那两行（文件必须**纯 ASCII** ⇒ 注释写英文）；
  - `tests/test_dependency_contract_guard.py` 的退休名单扩容到 4 个
    （`pymilvus` / `chromadb` / `langgraph-checkpoint-sqlite` / `aiosqlite`）；
  - 新增 `scripts/dev/probe_dependency_retired_red.py`（**5 条变异全红**：
    清单里复活 4 个 + 代码里复活 1 个 import）；
  - 删掉 conftest 里的 chromadb 替身。
- ⚠️ **判据的口径提醒**：`requirements.txt` 的**注释里可以随便提这些包名**
  （"pymilvus is retired"）⇒ 判"复活了"必须与守卫同口径（**只算声明行**），
  否则会误判"包本来就在清单里"。

### 6.7 ⭐ 退役的**测试替身**与**端口形状**也会跟着变（2026-12-10）

迁移期的失败不只来自产品代码，**测试侧的替身**同样会变成"指向已删对象"的残桩：

| 症状 | 真因 | 处置 |
|---|---|---|
| `ImportError: cannot import name 'chroma_store'` | 替身还挂在旧端口（`get_chroma_store`）上 | 接缝换成 `vector_store.get_vector_store`（**函数内 import ⇒ 打在模块属性上才有效**） |
| `ModuleNotFoundError: app.retrieval.chroma_store` | 同上（另一个文件） | 同上 |
| `ImportError: cannot import name '_ensure_probe_table'` | 业务模块里的**建表函数**随 DDL 归 Alembic 一起退休 | 守卫改成直接读 `information_schema.columns`（断言的性质不变：库里只有那几列） |
| `'types.SimpleNamespace' object has no attribute 'RERANK_ENABLED'` | 测试把 `settings` **整体替换**成 `SimpleNamespace` ⇒ 切片 5 之后向量路会读更多配置字段 ⇒ 那些字段**凭空消失** | 只改**一个**字段（`monkeypatch.setattr(settings, "BM25_INDEX_PATH", ...)`）⇒ 报错点回到"真的读了一个不存在的配置" |
| `TypeError: set_trace_context() got an unexpected keyword argument 'db_path'` | 测试还在用 SQLite 时代的 `db_path=` 形参 | 形参随 SQLite 退役一起删 ⇒ 调用点与夹具一起改 |

⚠️ **替身比生产更宽容 = 假绿**（本仓连栽三次的老教训）：
⇒ 端口形状从「双层列表」变成「**行式** `{"id","document","distance","metadata"}`」后，
   替身必须**只**实现生产真有的方法与形状，否则生产的 AttributeError 会被替身藏起来。

⭐ **行式契约的统一口径**（切片 5.2 起）：
向量端口一律**行式**（每行一个 dict），定位键是 **(pack_id, collection)** ——
不再有"集合名拼接"，也不再有 `output_fields` 点名。

### 6.8 ⭐ PG 的类型纪律：boolean 不收 1/0，timestamptz 不收 substr()（2026-12-10）

SQLite 的动态类型让"同一份 SQL 换个库也能跑"，PG 则会**当场拒**。本轮实测撞到两处：

| 症状 | 真因 | 修法 |
|---|---|---|
| `column "is_public" is of type boolean but expression is of type smallint` | `documents.is_public` 在 PG 里是 **boolean** 列，而 `api/documents.py` 还在写 `1 if req.is_public else 0` | 写**原生 bool**（`bool(req.is_public)`）⇒ 布尔列一律不写 0/1 |
| `function substr(timestamp with time zone, integer, integer) does not exist` | `api/dashboard.py` 用 SQLite 的 `substr(created_at, 1, 10)` 按字符串截日期；PG 的 `created_at` 是 **timestamptz**，`substr` 只认 text | 窗口判定用 `created_at::date >= ?::date`；分组键用 `to_char(created_at, 'YYYY-MM-DD')`（与 `fill_trend_gaps` 的键形一致） |

⚠️ **为什么这类错在切片 5 里特别容易漏**：
`substr` / `1` 这类写法**在 SQLite 上完全合法**，迁移后**只有走到那条 SQL 才炸** ⇒
「没被任何用例走到」= 不报错，不等于「写对了」。
⇒ 判据要从"能跑"升级到"**这一列/这个函数在 PG 里是什么类型**"。

### 6.9 ⭐ 连接池有**生命周期**，而 saver 持有池（2026-12-10）

- **症状**：`psycopg_pool.PoolClosed: the pool 'pool-2' is already closed`
  —— 出现在「应用 lifespan 退出 → 关了池 → 下一条用例还在用缓存里的 saver」。
- **两个独立成因**：
  1. **关池顺序**：`main.py` 的 lifespan 退出只关了池，**没放 saver** ⇒
     saver 变成"攥着已关的池"的僵尸 ⇒ 下一条用例一用就炸。
     ⇒ 修法：**先 `close_checkpointer()`，再关池**。
  2. **池与事件循环绑定**：`psycopg_pool` 的 `asyncio.Lock` / worker 任务绑在
     **建池时**的 running loop 上。测试里 `asyncio.run(...)` 每条用例一个新 loop ⇒
     跨用例复用同一个池 = 跨 loop 复用 ⇒ 要么 `is bound to a different event loop`，
     要么关池时 `Event loop is closed`。
     ⇒ 修法：`get_async_pool()` 做**可用性判定**（池是否已关 / 绑在别的 loop 上）
     ⇒ 不可用就**重建**；`get_pg_checkpointer()` 比对「当前池」与「saver 用的池」，
     不是同一个就重建 saver。
- ⚠️ 取"池绑在哪个 loop"的**可靠来源**是 `pool._workers[0].get_loop()`
  （池一 open 就建好），不是 `lock._loop`（可能还没绑上）。

### 6.10 ⭐ 编辑文件可能顺手引入 **CRLF** ⇒ 行锚点守卫静默失配（2026-12-10）

- **症状**：`tests/test_generator_line_ending_guard.py::test_repo_tracked_text_files_are_lf`
  报 17 个「行锚点目标」文件在工作区是 CRLF（`start.sh` / `docker/docker-compose.yml`）。
- **真因**：本切片改过这两个文件（加 postgres 服务 / 改就绪判据），
  编辑时写回了 CRLF ⇒ 变异注册表里那些 `^...$` / `$` 锚点**一条都命不中**
  ⇒ 变异被**静默跳过**（症状与"锚点写错了"完全一样）。
- **纪律**：改**行锚点目标文件**后，必须确认它仍是 **LF**；
  Windows 上写文件要显式 UTF-8 **无 BOM** 且不换行转换。

### 6.11 ⭐ 守卫里的「清单」随**被守护对象**增删（2026-12-10）

- `tests/test_extension_gate_guard.py` 的 `FILES_WITH_LOCAL_GATE`（会真起 MCP 子进程的文件）
  里还留着 `test_chat_retrieval_filter.py` / `test_graph_rag.py` / `test_graph_rag_extra.py`
  —— 这三个文件在切片 5 里被**改写成内核检索版**（不再起扩展源）⇒ 条目要移除。
- ⭐ 这条纪律是**文件自己写着的**：「清单随文件本身的增删而增删 ⇒ 只留当前真实存在、
  且仍会真起扩展源的文件」。留着已改写的文件 ⇒ **给一条不存在的风险发通行证**。
- 同源纪律还有一处：变异注册表里的条目，若它守护的对象已退休 ⇒ **删条目**，
  而不是把锚点改到别的地方去（改锚点 = 守一个**别的**性质）。

### 6.12 ⭐ PG 时代「换库」隔离的三个新坑（2026-12-10）

SQLite 时代「一个测试 = 一个临时文件」⇒ 隔离是**免费**的。迁到 PG 后隔离变成
「**换库**」，于是冒出三件在文件时代不存在的事：

1. **库是脏的 ⇒ admin 密码对不上 ⇒ 401（症状像"服务挂了"）**
   - 应用的 admin 种子是「**已存在就跳过**」（这是**生产**该有的行为 ——
     每次重启都重置管理员密码是安全倒退，**不能为了测试改它**）。
   - ⇒ E2E 库若是上一轮留下的，那个 admin 带着**上一轮的随机密码**
     ⇒ 本轮登录 401 ⇒ 后端 E2E 表现为「服务暂时不可用」。
   - ⇒ 修法：**每轮 E2E 先删再建**（`ensure_e2e_database(dsn, reset=True)`），
     而不是去改生产种子逻辑。
   - ⚠️ 删库只能由**跑 E2E 的那一层**显式要求：`build_server_env` 也会调它，
     而它被**单元守卫**调用 ⇒ 那时删库会打断正在跑的 E2E。
2. **两个后端进程共用一个库 ⇒ 种子互相覆盖**
   - E2E 里会起**两个**进程（默认包 A + 临时 HR 包 B）⇒ 同一个库 ⇒
     两边的 admin 种子密码不同 ⇒ 后 seed 的把密码改掉 ⇒ 先 seed 的那个登录 401。
   - ⇒ 每个进程**各占一个库**（`build_server_env(..., db_suffix="_e2e_hr")`）。
3. **删库要在「管理库」连接上做**
   - PG 不许「删掉自己正连着的那个库」⇒ `DROP DATABASE` 报
     `cannot drop the currently open database`
     ⇒ DROP 语句必须连 `postgres` 库执行（`FORCE` 踢掉残留连接）。

### 6.13 ⭐⭐ `settings` 是 **import 期快照** ⇒ 提前 import app.config 会让 env 改动失效

- 本仓的纪律一直是「**先设 env，再 import app**」。
- 切片 5.5 给离线评测档加了一句 `ensure_test_database(...)` ⇒ 它内部
  `from app.config import settings` ⇒ **app.config 被提前 import**
  ⇒ settings 快照里是 `.env` 里的**真供应商 base url** ⇒ 之后写的
  `os.environ["LLM_BASE_URL"]`（假 LLM）**不生效**
  ⇒ **离线档静默变成真模型档**（实测 401，还烧 token）。
- ⇒ 两条纪律：
  1. **凡是"先设 env 再 import app"的脚本**，任何 helper 的 import 链都不能碰到 app.config；
  2. **需要切事件循环策略的模块不能放在会拉进 config 的包里**
     ⇒ 为此把 `ensure_selector_loop_policy` 拆到 `app/loop_policy.py`
     （`app/__init__.py` 是空的 ⇒ import 它不会拉 config）。
- ⚠️ 同一族的第二个坑：Windows 上 psycopg3 的**异步**驱动不支持
  ProactorEventLoop ⇒ 异步池建不起来（`pool initialization incomplete after 30.0 sec`）
  ⇒ **每个**会跑内核/评估的入口（app / 评估 runner / 黄金集脚本 / 探针）
  都必须在建事件循环**之前**切 Selector 策略。



### 6.14 ⭐⭐ 迁 PG 之后**每条变异的成本翻了近 4 倍** ⇒ 承重墙 CI 必须从 2 片加到 3 片

- 切片 4 时代（SQLite）承重墙的实测口径是 **9.38 秒/条**；
  切片 5 迁到 PG 之后实测变成 **34.71 秒/条**（混合均值 3506.1s ÷ 101 条）。
- ⇒ **原因**：每条变异都要真跑一遍用例文件，而 PG 时代每条用例要
  **连真库建表 / 跑迁移**（SQLite 时代是一个临时文件 ⇒ 几乎免费）。
- ⇒ **后果**：2 片口径下最慢那片实测 **2743.5 秒** ⇒ ×保守系数 8
  = **366 分钟 > GitHub 单 job 上限 360 分钟**
  ⇒ **即便按实测口径也装不下** ⇒ 预算守卫会红（"必须加片"）。
- ⇒ 处置：`ci.yml` 的 `matrix.shard` **2 → 3 片**（34 / 34 / 33 条）
  + `@budget shards: 3`；3 片时**模型口径**最慢片 ≈ 183 分钟 ⇒ 装得下。
- ⚠️ **`shard_seconds`（每片实测秒数）随之作废**：2 片的实测**不能描述**
  3 片的归属 ⇒ 先移除 ⇒ 上限回落**模型口径**（仓库纪律：偏保守方向安全）
  ⇒ 3 片实跑回来后由 `ci_timeout_budget.py backfill` 回填。
- ⭐⭐ **沉淀（可以复用的一条）**：**存储层换实现 ⇒ 变异成本会变 ⇒ CI 分片数会变**。
  ⇒ 「变异矩阵的条数没变」不等于「CI 预算没变」；
  ⇒ 任何一次"把测试从文件态换成服务态"的迁移，都要**重新实测每条成本**，
    并检查 `max(模型, 实测) × 保守系数` 是否还塞得进平台单 job 上限。
