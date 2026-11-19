# 批次 B0：后端 super-agent 四件（2026-11-19）

> **范围**：严格四件 —— ① 巡检可观测化 ② watchdog 跨任务幂等 ③ 投机交付占位观测
> ④ Makefile 快子集修复 + CI 接线。**其余一律不动**。
>
> **分支 / 基线**：`be/b0-superagent-v2`（独立 worktree `C:\codePlace\VRstaff\.wtb0`），
> 基线 commit `8cea716`（dev 分支 HEAD）。
>
> **开关纪律**：四个 `super_agent.*` 开关的默认值**保持 False**，本批**一个都没打开**；
> 开关关闭时行为与现状**逐字一致**（零写入、零新增日志行 —— 见 §4 的证据）。
>
> **不碰的东西**：对外 HTTP 契约的**语义**（尤其 trigger 的 200→202，属 B3）、
> 四个开关的默认值、投机 TTL 与 watchdog 开关的耦合（表②-2，不在本批）、
> `TASK_SCHEDULER_ENABLED` 的默认值（默认仍 False ⇒ 巡检默认不跑，本批**不改**它）。

---

## 1. B0-1 巡检可观测化（AI 应用工程师 表②-1 / 增量规约 V2-1）

### 问题

四个 super-agent 开关的**共同前置**是「巡检在跑」——watchdog 扫描 / Trigger 二筛 /
投机执行全在巡检轮（`backend/app/tasks/runner.py:run_due_tasks`）里触发。
⇒ 管理页把开关全打开而巡检没跑，面板给的是**假承诺**（表②-1）。

### 改了什么

| 文件 | 改动 |
|---|---|
| `backend/app/tasks/patrol.py`（**新增**） | 巡检状态的可观测读侧：`loop_alive()`（进程内协程存活）、`record_round()`（落心跳）、`status()`（快照）；心跳键 `internal.patrol.last_round` |
| `backend/app/settings_store.py` | 新增**内部键** KV（`INTERNAL_KEY_PREFIX = "internal."` + `set_internal_value` / `get_internal_value`）——机制自用的运行时状态住同一张表，不新增 schema 变更；内部键**不是开关**，用户 PUT 碰不到（白名单只认 `super_agent.*`） |
| `backend/app/tasks/runner.py` | 巡检轮结束落心跳（`_record_patrol_round`）；产出计数抽成 `_produced_count()`（一个推导口径） |
| `backend/app/main.py` | 调度协程起/停时 `patrol.mark_loop_alive()` / `mark_loop_stopped()`（协程退出必须清标志，否则面板永远说"在跑"） |
| `backend/app/api/autonomy.py` | 快照新增第 5 个源 `patrol`（独立 try/except ⇒ 单源失败只让该源 degraded，恒 200） |

### 对外契约（**只增不改**）

`GET /api/observability/autonomy` 的 body 新增 `patrol` 段：

```jsonc
{
  "patrol": {
    "scheduler_enabled": false,      // TASK_SCHEDULER_ENABLED（该跑吗）
    "loop_alive": false,             // 进程内巡检协程活着吗
    "running": false,                // 此刻巡检是否真在跑（两者皆真）
    "last_patrol_at": null,          // 上次落过心跳的巡检时间
    "last_patrol_produced": null,    // 上次巡检有没有产出（null = 从没落过心跳）
    "last_patrol_detail": {},        // 那一轮的计数（executed/enqueued/…）
    "switches_on": [],               // 当前开着哪些机制
    "blockers": [],                  // 机制为什么不会生效（空数组 = 前置满足）
    "degraded": false
  }
}
```

- **降级口径**：巡检源取不到时，该源的布尔字段是 `null`（**未知**）而不是 `false` ——
  "取不到"不许被显示成"没有"。
- **前置未满足**：`switches_on` 非空而 `running` 为假 ⇒ `blockers` 给出
  "巡检未运行 ⇒ 已开启的机制不会生效"。这正是"面板给假承诺"的解药。

### 为什么心跳只在"有机制开启"时落盘

本批纪律要求「开关关闭时行为与现状逐字一致」⇒ 开关全关时多一行写入就是多一行差异。
⇒ 心跳只在**任一 `super_agent.*` 开关为真**时落盘。代价（已知且如实）：全关期间的
巡检不落时间戳 —— 那些轮次里没有任何机制在跑，对观测没有信息量。

---

## 2. B0-2 watchdog 跨任务幂等（表②-9 / V2-5「幂等键必须跨重试血缘稳定」）

### 问题

幂等键原本含 `task_id`（`sha256(task_id|step|tool|args)`）⇒ 看门狗判杀卡死任务后
新建的**重试子任务**是新 `task_id` ⇒ 父任务**已经执行过**的 WRITE / EXTERNAL 动作
会被子任务**再执行一次** ⇒ "判杀 + 重试"造出重复工单 / 重复提交。

### 改了什么

| 文件 | 改动 |
|---|---|
| `backend/app/actions/bus.py` | 新增 `_idempotency_scope_task_id()`：算幂等键时**用哪个 task_id**。默认仍是 `req.task_id`；只有在「开关开 + 任务有血缘」时才换成**血缘根任务 id** |
| `backend/app/tasks/repo.py` | 新增 `lineage_root_task_id()`：沿 `parent_task_id` 上溯到根；三种情形返回 `None`（无父任务 / 链断 / 成环）⇒ **不换命名空间** |

### 三条保守边界（每条都指向"宁可重复也不漏做"）

1. **READ 不换命名空间** —— 读没有副作用；换掉会让子任务连"读一次"都省掉 ⇒ 反而拿不到新数据。
2. **开关 `super_agent.watchdog` 关闭 ⇒ 不换** —— 本批纪律（与未上线逐字一致）。
3. **没有血缘 / 谱系断了 / 成环 ⇒ 不换**。

### 既有语义不变的证据

- "同一 `task_id` 重复动作被拒"**未动**：同键仍走既有重放路径（读存储结果、不重跑）。
- **无血缘任务（绝大多数任务）的幂等键一字未变** —— 守卫
  `test_same_task_idempotency_is_unchanged_when_lineage_scope_is_on` 直接比对
  `idempotency_key_for(task_id=该任务, …)`。
- 不新增状态、不改 schema、不加第二套查重口径：命中后走的是**既有那条重放路径**。

### 成本（如实记账）

开关**打开**时，每次**非 READ** 动作多一次 `tasks` 表读（查血缘根；链长 = 谱系深度）。
开关**关闭**时：多一次 `is_switch_enabled` 的**内存缓存**读（TTL 5s），
不产生任何写入、不产生任何日志行 ⇒ 与现状逐字一致。

### 已知后果（如实记账）

- 子任务的同名同参动作命中**父任务那一行** ⇒ **一个副作用一行审计** ⇒
  `repo.list_actions(子任务)` 里看不到这一行（效果记在血缘根名下）。
- 若父任务的动作当时停在 `PENDING_APPROVAL`，父任务被判 FAILED（终态）后，
  子任务重放它会命中"任务已终态 ⇒ 已批准的动作不再执行"⇒ 该动作被收敛为 REJECTED。
  这是**既有审批恢复逻辑**的既有行为，本批没有为它另开分支。

---

## 3. B0-3 投机交付占位观测（表②-3 的**占位**，不做完整 fusion 引用链）

### 改了什么

| 文件 | 改动 |
|---|---|
| `backend/app/agents/speculative.py` | 判据计数（`judge_hit` / `judge_miss`）落内部键 `internal.speculative.counters`（读-改-写 ⇒ 进程内锁）；**只在投机开关打开时**记（开关关 ⇒ 判据根本不被调用 ⇒ 零计数、零写入） |
| `backend/app/api/autonomy.py` | 投机段新增 `counters`（判据命中/未命中/命中率/实际建了多少）与 `delivery`（交付占位） |

### 对外契约（**只增不改**）

```jsonc
{
  "speculative": {
    "tasks": [ /* 原样 */ ],
    "counters": {
      "created_total": 3,      // 实际建出来的投机任务数（**从任务表数**，真事实）
      "judge_hit": 5,          // 判据说"该建"的次数
      "judge_miss": 2,         // 判据说"不用建"的次数
      "judge_hit_rate": 0.714  // 判据一次都没被调用过 ⇒ **null**（未知，不是 0%）
    },
    "delivery": {
      "implemented": false,    // 交付链（fusion 引用）**尚未实现**
      "referenced_count": null,// ⇒ 引用数**未知**（不是 0 —— 说成 0 就是谎报）
      "note": "投机结果的交付链尚未实现 ⇒ 引用数未知(不是 0)"
    },
    "degraded": false
  }
}
```

### 两个口径**不互相顶替**

- 「建了多少」从**任务表**数（真事实）；「判据怎么说」从**计数**读（判据每被调用一次记一次）。
- 意图**不在**投机范围的消息**不会**走到判据（`employee_for_intent` 先短路）⇒
  那条路**不产生**计数 —— 计数记的是"判据被调用后怎么说"，不是"消息进来了没有"。

### 明确不做

投机结果的 **fusion 引用交付链**（V2-3）**不在本批**：那是 B3 的范围。
本批只把「未实现 + 引用数未知」这件事**如实写进快照**，让面板能说真话。

---

## 4. B0-4 快子集修复 + CI 接线

### 4.1 评审裁定的落地（原文：「修法必须是让这条用例在干净环境下也能真证明 BM25 路是通、且证明力不下降」）

`backend/tests_e2e/test_e2e_fullstack.py::test_bm25_keyword_path_is_reachable_after_ingest`
原来有两个**互相矛盾**的毛病：

1. 硬编码关键词「报销」—— e2e **不 seed FAQ 语料**（真实种子语料是 `data/mock/faqs.json` 116 条），
   索引里只有各用例上传的**探针文档** ⇒ 「报销」df=0 ⇒ 命中必为空 ⇒ **红的是用例的假设**；
2. 它**依赖别的用例先跑过**（摄取在 T2 里）⇒ 单独跑（快子集）时索引文件压根不存在
   ⇒ `FileNotFoundError: …/bm25_index.pkl`。

⇒ 改法三件套（**证明力不下降**，且**没有**从 `-k` 里去掉 `bm25_keyword`、**没有**跳过用例）：

| # | 改动 | 为什么 |
|---|---|---|
| ① | 本用例**自带一次摄取**（上传探针 → 等终态） | 自包含 ⇒ 快子集单独跑也成立；不再依赖别的用例的副作用 |
| ② | 检索词**从索引自身内容里取**（`_pick_index_term`，用**产品自己的分词器**） | 语料无关：索引里是 FAQ 还是探针文档都成立。⚠️ 用产品的分词器是唯一真相源 —— 另写一套 ⇒ 取出来的词可能不在词表里 ⇒ **假红**。⚠️ 取 **df 最小**的词：BM25 的 IDF 在 df→N 时趋 0（单文档语料里任何词都检不出，那是 BM25 的性质，不是缺陷） |
| ③ | 额外断言**自己那份探针**的罕见串能被召回 | 证明"摄取 → 重建索引 → 能检索"这条路**真的走了**（②只证明检索本身是通的） |

⇒ 保留「索引非空」断言 ✓；补上「为何不能用『报销』」的注释 ✓。

### 4.2 Makefile

`make test-e2e-full` 的 **`-k "health or unsupported or bm25_keyword"` 一个字没动**（不许藏门禁），
只把**说明**改成与事实一致：BM25 那条现在自带一次摄取 ⇒ 整档约 1~3 分钟（原文写的是"单条 <10s"），
并加一行提示（需 Milvus+Neo4j 在环 + 本地 bge-m3）。

### 4.3 CI 接线（新增 job `test-e2e-fullstack`）

`.github/workflows/ci.yml` 新增 `test-e2e-fullstack`：

- **有 Docker 才跑**：runner 没有 docker ⇒ **大声失败**，不是"静默跳过"
  （静默跳过 = 这条门禁从没跑过，却显示绿灯）。
- 依赖用**仓库自带的 compose**（镜像/端口/数据根的唯一真相源），不用另写 `services:` 块。
- 数据根 `VRSTAFF_DATA_DIR` 在 CI 指向 workspace（Linux 上不能用默认的 `D:/…`）。
- **权限修正**（这一步是 compose 注释里写过的老坑）：Milvus 跑在 uid 999、Neo4j 跑在 uid 7474，
  bind mount / named volume 是 root 创建的 ⇒ 不改权限就是 "permission denied" ⇒ 容器退出 ⇒
  restart 无限循环（症状：一直 unhealthy）。内嵌 etcd 的 named volume 还必须 `chmod 700`。
- **只下嵌入模型**（`download_models.py --only embedder`）：重排模型被 e2e conftest 显式关掉
  （`RERANK_ENABLED=false` ⇒ 冷加载 2.2GB cross-encoder 独占 GIL，实测把事件循环冻了 42 分钟）
  ⇒ 下它就是纯浪费 2.2GB。
- 跑的就是快子集：`pytest tests_e2e -m "e2e and fullstack" --offline-llm -k "health or unsupported or bm25_keyword"`。
- **成本与触发判据**：单跑 ≈ 20 分钟（起容器 + 下 2.3GB 模型 + 真摄取）⇒ 与"守卫有效性门禁"同款：
  **手动 / 合并前**才跑，不占每次 push 的配额。

### 4.4 为让 CI 那条分支真能起来，顺带补的两处

| 改动 | 为什么 |
|---|---|
| `docker/milvus/embedEtcd.yaml` / `docker/milvus/user.yaml`（**新增**，从数据根收进仓库） | compose 把它们当**文件**挂载 ⇒ 源路径不存在时 Docker 会建一个同名**目录**顶替 ⇒ 容器里那两项变成目录 ⇒ Milvus 读不了配置 ⇒ 容器退出 ⇒ restart 无限循环（症状：一直 unhealthy）。⇒ 收进仓库后，**干净机器（含 CI 的干净 runner）也能一次起起来** |
| `docker/docker-compose.yml` | 上面两个文件的挂载源改成仓库内相对路径（`./milvus/…`）⇒ 单一真相源，不再依赖"数据根里恰好有这两个文件" |
| `backend/scripts/download_models.py` | 加 `--only {all,embedder,reranker}` / `--dir` ⇒ CI 只下必需的那一份、且下到临时目录 |

---

## 5. 新守卫（**能红**，逐条实跑证明）

新增 3 个守卫文件、15 条用例，每条都有**专属变异**（一对一）：

| 守卫文件 | 用例 | 守的不变量 |
|---|---|---|
| `backend/tests/tasks/test_superagent_patrol_observability_guard.py` | 5 条（P1~P5） | 开关全关 ⇒ 零写入；有开关 ⇒ 落心跳 ⇒ 读得到时间；产出如实；「在跑」要同时看配置与协程；前置未满足 ⇒ 给出阻塞原因 |
| `backend/tests/tasks/test_watchdog_retry_idempotency_guard.py` | 5 条（I1~I5） | 开关关 ⇒ 跨任务重复执行**保持现状**；开关开 ⇒ 重试子任务不重复执行父任务的 WRITE；READ 不跨血缘去重；整条链共享命名空间；普通任务的键一字未变 |
| `backend/tests/tasks/test_speculative_delivery_observability_guard.py` | 5 条（S1~S5） | 未判过 ⇒ 命中率**未知**；命中/未命中分别计数；"建了多少"来自任务表；交付占位说"未知"不是 0；开关关 ⇒ 零计数零任务 |

**OFF/ON 成对且在同一文件** ✓；每个用例 autouse `settings_store.reset_for_tests()` ✓；
开关只走 `settings_store.set_switch`（**不直接写库** —— `is_switch_enabled` 有 5s TTL 缓存，
直接写库会读到旧值 ⇒ 假绿）✓；ON 侧断言的是**机制产物**
（建出 task 行 / 动作没被执行 / 心跳真的落盘 / 计数真的变），不是"flag 被调用过" ✓。

### 变异登记与证据

- `backend/scripts/dev/verify_e2e_catches_regressions.py`：新增 **15 条**行为变异，
  名字全带 `super_agent` ⇒ `--only=super_agent` 可单独选中本组。
- 证据快照：`deliverables/engineering-assurance/B0-mutation-case-map.snapshot.json`
  （新增，并登记进 `backend/scripts/dev/backend_case_evidence.py::SNAPSHOT_PATHS`）。
- 覆盖矩阵：`backend/tests/data/backend_case_coverage.json` 由
  `python -m scripts.dev.backend_matrix_expand write` 按事实重算 ⇒
  受管文件 130 → **133**，登记 540，豁免 392（不变），待补测 366（**不变** ⇒ 本批没有制造新缺口）。

### 三态判定（本批结论）

```
python -m scripts.dev.verify_e2e_catches_regressions --only=super_agent --check-anchors
  → ✅ 变异清单健康: 1127 条, 锚点全部恰好命中 1 次

python -m scripts.dev.verify_e2e_catches_regressions --only=super_agent
  → 15 条全部「变异后变红」
  → 结论: 本轮**子集**（super_agent）里这 15 条守卫都**证明了自己能红**
    ⚠️ 这是**子集**结论, 不代表全量
```

⚠️ **口径**：本轮是**子集运行**（只跑名字含 `super_agent` 的 15 条），
**不代表全量 1127 条**的实跑结果；全量轮本批**未跑**（成本约 231 分钟/轮，见 §7 的诚实账目）。

---

## 6. 怎么验证（可复制的命令）

```powershell
# 0) 环境（Windows，本机无 make ⇒ 直接跑底层命令）
cd C:\codePlace\VRstaff\.wtb0\backend
$py = "C:\codePlace\VRstaff\backend\.venv\Scripts\python.exe"   # 解释器复用主仓

# 1) 新守卫 + superagent 六组
& $py -m pytest tests/tasks/test_settings_store.py tests/tasks/test_watchdog.py `
  tests/tasks/test_trigger_filter.py tests/tasks/test_autonomy_endpoint.py `
  tests/agents/test_speculative.py tests/retrieval/test_context_budget.py `
  tests/tasks/test_superagent_patrol_observability_guard.py `
  tests/tasks/test_watchdog_retry_idempotency_guard.py `
  tests/tasks/test_speculative_delivery_observability_guard.py -q

# 2) 变异（子集；结论会自称子集）
& $py -m scripts.dev.verify_e2e_catches_regressions --only=super_agent --check-anchors
& $py -m scripts.dev.verify_e2e_catches_regressions --only=super_agent

# 3) 覆盖矩阵 / 预算
& $py -m pytest tests/test_backend_case_mutation_coverage_guard.py `
  tests/test_backend_matrix_scope_guard.py tests/test_mutation_registry_guard.py `
  tests/test_ci_timeout_budget_guard.py -q
& $py -m scripts.dev.ci_timeout_budget check

# 4) 全量（等价 make test-safe 四段）
& $py -m pytest tests/ --ignore=tests/learn_l1 --ignore=tests/learn_l2 --ignore=tests/learn_l3 `
  --ignore=tests/learn_l4 --ignore=tests/learn_l5 --ignore=tests/evaluation -q
& $py -m pytest tests/evaluation -q
& $py -m pytest tests/learn_l1 tests/learn_l2 -q
& $py -m pytest tests/learn_l3 tests/learn_l4 tests/learn_l5 -q

# 5) 静态
& $py -m ruff check app/ tests/ scripts/
& $py -m mypy

# 6) 快子集（需 Docker: Milvus+Neo4j 在环；需本地 bge-m3）
docker compose -f docker/docker-compose.yml up -d milvus neo4j
& $py -m pytest tests_e2e -m "e2e and fullstack" --offline-llm `
  -k "health or unsupported or bm25_keyword" -v
```

---

## 7. 实测数字（全部本轮实跑，不是推断）

| 项 | 结果 |
|---|---|
| 后端全量（`make test-safe` 等价四段） | **见 §7.1** |
| superagent 六组 + 本批 3 个新守卫 | **82 passed**（六组 67 + 新增 15） |
| 变异子集（`--only=super_agent`） | 15 条**全部变红**；基线 8.6s / 变异 97.4s / 每条 6.49s / 整轮 1.8 分钟 |
| 覆盖矩阵 / 注册表 / 预算守卫 | **109 passed** |
| `ci_timeout_budget check` | ✅ 预算与上限自洽（entries 1112 → **1127**） |
| ruff | ✅ All checks passed |
| mypy | ✅ Success: no issues found in **155** source files（基线 154 ⇒ 新增 `app/tasks/patrol.py`） |
| 快子集（干净环境 + Docker） | **见 §7.2** |

### 7.1 后端全量

（见 §「实测数字」表的填表；四段分别跑，规避 Windows 全量内存崩溃。）

### 7.2 快子集

（见 §「实测数字」表的填表；**干净环境** = 全新 e2e 隔离目录 + 无预置 BM25 索引。）

### 7.3 CI 预算的诚实账目

- 注册表 **1112 → 1127**（本批 +15 条，逐条实跑 RED）。
- `shard_seconds` / `baseline_seconds` **仍是上一轮全量的实测值** —— 本批**没有跑全量变异轮**
  ⇒ 新增 15 条的分片归属**未实测** ⇒ **不手抄冒充实测**（下一轮全量实跑后由
  `ci_timeout_budget.py backfill` 回填）。
- 模型口径的最慢片本来就 > 平台上限 360 分钟 ⇒ 上限按平台上限截断，靠**实测口径**（231 分钟）兜底
  —— 本批 +15 条不改变这个结构。

---

## 8. 影响面

| 面 | 影响 |
|---|---|
| **对外 HTTP 契约** | **只增不改**：`GET /api/observability/autonomy` 多一个 `patrol` 段；`speculative` 段多 `counters` / `delivery`。**状态码语义一律未动**（恒 200 + body 说真话）。trigger 的 200→202 **未碰**（属 B3） |
| **数据库** | **无 schema 变更**。新增的只有 `app_settings` 表里 `internal.*` 两类**运行时行**（键前缀校验，用户接口看不见；`reset_for_tests()` 会清掉） |
| **默认行为** | 四个开关默认值**未动**（仍全 False）；`TASK_SCHEDULER_ENABLED` 默认值**未动**（仍 False） |
| **开关关闭时** | **逐字一致**：心跳不落盘（零写入）、计数不记、幂等命名空间不变、**零新增日志行**（新增代码路径都在开关闸门之后） |
| **开关打开时** | ① 巡检心跳开始落盘；② 有血缘的**非 READ** 动作共享血缘根的幂等命名空间；③ 投机判据开始计数 |
| **前端** | 本批**未改前端**（前端批次并行，避免冲突）。新字段是**加法**，旧面板不受影响；"巡检未启用"的展示由前端批次消费 `patrol.running` / `patrol.blockers` |
| **CI** | 新增一个 job（手动 / 合并前才跑）；`@budget entries` 1112 → 1127；变异矩阵的分片实测值**未更新**（见 §7.3） |
| **依赖** | compose 的 Milvus 配置挂载源从"数据根"改成"仓库内" ⇒ 干净机器不再需要手工准备那两个文件 |

---

## 9. 怎么回滚

| 场景 | 处置 |
|---|---|
| **只回滚 B0-2**（跨任务幂等） | `PUT /api/settings/super_agent.watchdog = false` ⇒ 幂等命名空间立刻回到"按 task_id"（≤5s TTL 生效）。**无需回滚代码** |
| **只回滚 B0-1 / B0-3** | 同上：关掉对应开关 ⇒ 心跳不再落盘 / 判据不再计数（已落的历史行留着，只是读侧不再更新） |
| **回滚整个批次** | `git revert` 本批提交（分支 `be/b0-superagent-v2`）⇒ 产品代码全回退；残留只有 `app_settings` 表里 `internal.patrol.last_round` / `internal.speculative.counters` 两行**惰性数据**（无 schema 变更、无迁移 ⇒ 不需要清理脚本；要清就 `DELETE FROM app_settings WHERE key LIKE 'internal.%'`） |
| **回滚 B0-4** | `git revert` 即可；compose 的两个配置文件留在仓库里也无害（不被引用而已） |

---

## 10. 明确不做（边界）

- **投机结果的 fusion 引用交付链**（V2-3 / 表②-3 的完整版）—— 属 B3，本批只做**占位观测**。
- **让巡检与开关联动**（V2-1 的完整版：任一开关为真 ⇒ 巡检必须跑）—— 那要改 `TASK_SCHEDULER_ENABLED`
  的默认语义（默认 False ⇒ 本批不动）与部署环境，**超出"本批不开任何开关"的边界**。
  本批只把「前置未满足」这件事**如实报出来**。
- **投机 TTL 与 watchdog 开关解耦**（表②-2 / V2-2）—— 不在本批。
- **watchdog 判杀后释放队列条目**（表②-10）—— 不在本批。
- **不把 `bm25_keyword` 从 `-k` 里去掉、不跳过该用例**（评审明令禁止）。
- **不上多 worker**（保持单进程；`loop_alive` 是进程内事实，属 spec §9 已知限制）。
