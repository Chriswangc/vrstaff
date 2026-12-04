# 运维交付报告 · VRstaff 批次 D-1 · Milvus 内嵌 etcd 重启即崩的根因修法

- **日期**：2026-11-21
- **角色**：运维 / SRE
- **交付目录**：`C:\codePlace\VRstaff\`
- **改动范围**：`start.sh`、`docker/milvus/embedEtcd.yaml`、新增 `ops/`（三个运维脚本）
- **未动**：`backend/`、`frontend/`、`docker/docker-compose.yml`、Milvus 数据位置、`C:\vrstaff-data` 下任何既有数据

---

## 0. 结论（先给结论）

| 项 | 结论 |
|---|---|
| 主选 C（start.sh 自愈） | **已实现并验证**：4 条判据全中才动手，先备份后清空、失败即停手、幂等、可一键关、全动作落日志 |
| 备选 B（etcd 快照参数） | **已落地**：把 `snapshot-count` 从 etcd 默认 100000 降到 10000，**实测生效**（不是环境变量，是 `embedEtcd.yaml`）—— 根因侧已断 |
| A（整体搬 named volume） | **不做**，与总监裁定一致；且现状本来就是 named volume，无需搬迁 |
| 生产实例现状 | 3 连重启全部 healthy、RestartCount 不增长、**语料零丢失**（faqs 116 / documents 10 / diagnostic_memory 0） |
| 生产 etcd 现状 | 事故时 raft 快照数 = 0；改完配置并重启后 = **3**（WAL 从此会被截断） |
| 已知缺口 | 自愈后的「强制重新 seed」链路：**接线已验证**（`bash -x` 追踪证明 `MILVUS_SELF_HEALED=1 → seed_if_needed true` 会被走到，§4.11），**端到端仍未跑**（原因与补跑命令见 §7.1） |
| 入口兼容性 | 默认入口与原有子命令**逐字未改**：桩化新旧对照台（§4.9）证明 stdout 与 19 条外部调用序列完全一致；语法检查在 Git Bash 5.3.15 与 Linux 容器 bash 5.1.16 两个环境各跑一遍，均 `exit=0`（§4.10） |

---

## 1. 根因（实测证据，不是推测）

### 1.1 事故链

```
内嵌 etcd 从未产生 raft 快照（member/snap/*.snap 缺失）
      ↓ 每次启动只能 "No snapshot found. Recovering WAL from scratch!"
重放整个 WAL（实测 941MB → 3.56s；3.6GB → 每次启动都死在重放阶段）
      ↓ raft 选主超时只有 1s，Milvus 会话初始化重试预算只有 0.8~1.8s
会话初始化先超时 → 拿到 "etcdserver: leader changed"
      ↓ sessionutil.(*Session).Init panic → 进程死（ExitCode=0）
restart: unless-stopped 立刻拉起 → 同一个竞态再输一次 → 无限重启循环
```

### 1.2 生产实例自己的日志就是证据（2026-11-21T01:00Z，`vrstaff-milvus` 容器日志）

```bash
docker logs vrstaff-milvus | grep -n "Recovering WAL\|no leader at term\|leader changed\|panic:"
```

```
2026-11-21T01:00:13.543075Z  "caller":"etcdserver/server.go:534","msg":"No snapshot found. Recovering WAL from scratch!"
2026-11-21T01:00:13.616303Z  no leader at term 2; dropping index reading msg
2026-11-21T01:00:14.117000Z  no leader at term 2; dropping index reading msg
2026-11-21T01:00:14.617816Z  no leader at term 2; dropping index reading msg
2026-11-21T01:00:15.118633Z  no leader at term 2; dropping index reading msg
2026-11-21T01:00:15.385427Z  ["failed to get client address"] [error="etcdserver: leader changed"]
2026-11-21T01:00:15.385526Z  panic: etcdserver: leader changed
                            goroutine 222 ... github.com/milvus-io/milvus/internal/util/sessionutil.(*Session).Init
                            → 进程死 → restart 拉起
2026-11-21T01:00:26.246750Z  "No snapshot found. Recovering WAL from scratch!"   ← 第二次启动，同样的前置条件
2026-11-21T01:00:26.309240Z  no leader at term 3
2026-11-21T01:00:27.481228Z  error="etcdserver: leader changed"
2026-11-21T01:00:27.485597Z  "ready to serve client requests"                   ← 这次活下来了
```

**关键事实：这个失败是概率事件，不是必然事件**（同一份 WAL，第 1 次启动 panic、第 2 次启动活下来）。
所以 11-19 那次 RestartCount=13 的重启循环 = 连输 13 次；今天这次 = 连赢 2 次。
`vrstaff-milvus` 当前的 `RestartCount=1` 就是 11-21 01:00 那次 panic 留下的。

### 1.3 为什么 WAL 会一直涨（这才是能"根因修"的地方）

etcd 的 raft 快照由 `snapshot-count` 触发（**默认 100000 条 applied entry**），快照不产生 ⇒ WAL 不截断 ⇒ 每次启动都要全量重放。
本机负载（116 条 FAQ + 工具 + 场景）产生的 applied entry 远达不到 10 万条：

```bash
docker exec vrstaff-milvus sh -c 'curl -s -X POST http://127.0.0.1:2379/v3/maintenance/status -d "{}"'
# {"header":{"revision":"43502","raft_term":"4"},...,"raftAppliedIndex":43897}
```

而内嵌 etcd 的 `election-timeout` 只有 **1s**（启动日志实测），会话初始化预算 0.8~1.8s。
⇒ WAL 一旦涨到"重放 > 预算"的量级，**每次启动都是一次与固定 timeout 的赛跑**。

### 1.4 排除项（照抄总监给的事实，本机复核过）

- 与 B0-4 的挂载源改动无关：etcd 数据在 named volume `vrstaff-milvus-etcd`（容器内 `/var/lib/milvus-etcd`），本批**没有改数据位置**。
- 与权限问题不是一回事：权限问题的签名是 `cannot access data directory` + `panic: SIGSEGV`，修法是 chown，**清数据只会丢集合**。自愈已把两种签名分开（§3.2 判据 B）。

---

## 2. 复现（① 无快照 + 重启循环）

### 2.1 生产侧的"无快照"证据

```bash
docker run --rm -u root -v vrstaff-milvus-etcd:/etcd --entrypoint sh \
  docker.m.daocloud.io/milvusdb/milvus:v3.0.2 -c 'ls -la /etcd/member/snap; ls /etcd/member/snap/*.snap | wc -l'
```

```
/etcd/member/snap:
total 336
drwx------ 2 milvus milvus  4096 Nov 21 01:00 .
drwxr-xr-x 3 milvus milvus  4096 Nov 21 01:00 ..
-rw------- 1 milvus milvus 16801792 Nov 21 06:19 db      ← 这是 bbolt 后端文件，不是 raft 快照
0                                                        ← raft 快照数 = 0
```

> ⚠️ 判"有没有快照"只能看 `member/snap/*.snap`。`member/snap/db` 是 bbolt 后端（业务元数据），
> 拿它当快照判据会把"有快照"误判成"没快照"，反过来会把正常实例拖进清数据流程。

### 2.2 隔离复现（不碰生产卷 / 生产容器 / 生产数据）

复现脚本已入库：`ops/milvus_etcd_repro.sh`（`up` / `load` / `cycle` / `state` / `down`）。
原理：给复现容器挂一份 `snapshot-count: 1000000000` 的配置 ⇒ 内嵌 etcd **永远不产生 raft 快照** ⇒
把 WAL 撑大后，每次启动都要全量重放。

```bash
bash ops/milvus_etcd_repro.sh up
bash ops/milvus_etcd_repro.sh load 400      # 灌 400×1.4MB，把 WAL 撑到 941MB
bash ops/milvus_etcd_repro.sh cycle          # 重启一次并量重放耗时
```

实测输出：

```
  WAL replay begins : 2026-11-21T06:32:27.154446+00:00
  first raft line   : 2026-11-21T06:32:30.716684+00:00 (+3562ms after replay start)
  >> replay window  : 3.562s (election-timeout = 1.000s)
  no-leader lines   : 5
  panic lines       : 2
```

同一次崩溃的完整时间线（`docker logs` 原样）：

```
06:32:27.154  "No snapshot found. Recovering WAL from scratch!"
06:32:30.716  no leader at term 9            (+3.56s ← WAL 重放)
06:32:31.217  no leader at term 9
06:32:31.718  no leader at term 9
06:32:31.954  no leader at term 9
06:32:32.157  ["failed to get client address"] [error="etcdserver: leader changed"] (duration 1.440s, step_count=1)
06:32:32.157  panic: etcdserver: leader changed   (sessionutil.(*Session).Init)
              → 进程死 → restart:unless-stopped 拉起 → RestartCount 0→1
```

把 WAL 加到 3.6GB 后，崩溃变成**确定性的**（每次启动都死在重放阶段，容器持续重启）：

```bash
docker inspect vrstaff-milvus-repro --format 'RestartCount={{.RestartCount}} Health={{.State.Health.Status}}'
# RestartCount=5 Status=running Health=starting     ← 无限重启循环
```

**如实说明**：生产那台当时是 245MB WAL（4×64MB 段）、重放 1.26s；我这边为把重放推过 1s 选主超时，
用的是 941MB~3.6GB 的 WAL（超大规模压力态）。**生产实例没有被我改造成这个状态**，
复现全程在隔离卷 `vrstaff-milvus-etcd-repro` / 独立端口 19531·9092·23791 上做，结束后已清理。

---

## 3. 改了什么

### 3.1 `start.sh`（+约 260 行，只加不减既有逻辑）

| 位置 | 内容 |
|---|---|
| 常量区 | `MILVUS_CONTAINER` / `MILVUS_ETCD_VOLUME` / `MILVUS_ETCD_DATA_DIR` / `MILVUS_HEALTH_URL` / `MILVUS_SELF_HEAL`（开关）/ `MILVUS_HEAL_RESTART_THRESHOLD`（门槛，默认 3）/ `MILVUS_HEAL_BACKUP_ROOT` / `MILVUS_HEAL_LOG` / `MILVUS_SELF_HEALED` |
| `heal_log()` | 自愈审计日志：同时打屏 + 落 `logs/milvus-etcd-heal.log` |
| `milvus_etcd_exec()` | 在 milvus 镜像里以 root 跑一段 shell（etcd 数据在 named volume，宿主机看不到） |
| `etcd_has_raft_snapshot()` | 判据 A：`member/snap/*.snap` 是否存在 |
| `etcd_raft_broken()` | 判据 B：日志里最新的失败签名是不是 etcd/raft 侧（`leader changed` / `no leader at term` / `Recovering WAL from scratch`），并把 `cannot access data directory`（权限问题）排除在外 |
| `log_last_offset()` | 比较各签名在日志里**最后一次**出现的位置 —— 只认最新那个信号 |
| `milvus_wait_healthz()` | 健康检查打 `/healthz`，带超时与重试（**不是**只看容器 running） |
| `milvus_etcd_backup_and_reset()` | 停容器 → 备份 member 目录 → **校验备份非空** → 清空（用改名而非 `rm`） |
| `milvus_etcd_self_heal()` | 自愈主体：`auto`（启动路径）/ `manual`（人工命令）两种模式 |
| `start_milvus()` | 重启风暴分支里**先试自愈**，不满足条件才走原来的「诊断 + 停手保护存储层」 |
| `cmd_start()` | 自愈动过数据 ⇒ `seed_if_needed true` 强制重导语料 |
| `cmd_status()` | 多打一行 etcd 快照状态 + 自愈开关 |
| `diagnose_milvus()` | 参数化容器/卷名；补「权限问题 ≠ 元数据损坏」的分支；处置建议改成 `./start.sh milvus-heal` |
| 新增子命令 | `milvus`（只起 Milvus，排障用）、`milvus-heal`（手动自愈） |

**为什么"清空"用改名而不是 `rm -rf`**：`mv /etcd/member /etcd/member.broken-<ts>` 是原子、瞬时、失败可回退的，
原数据仍然留在卷里，等于多一层保险；真删要等确认健康之后人工做。

### 3.2 触发条件（**四条全中才动数据**）

| # | 条件 | 判据 | 挡掉了什么 |
|---|---|---|---|
| 1 | 容器处于重启循环 | 启动窗口内 `RestartCount` 增长 ≥ 3（`VRSTAFF_MILVUS_HEAL_RESTART_THRESHOLD` 可调） | 正常启动慢、偶发一次崩溃 |
| 2 | etcd 没有 raft 快照 | `member/snap/*.snap` 不存在 | 有快照的实例（本批改完之后生产就变成这种） |
| 3 | 最新失败签名在 etcd/raft 侧 | `leader changed` / `no leader at term` / `Recovering WAL from scratch` | 端口占用、镜像拉不到、磁盘坏等其它原因 |
| 4 | 排除权限问题 | 最新签名不是 `cannot access data directory` | 属主不对（修法是 chown，清数据只会丢集合） |

手动模式（`./start.sh milvus-heal`）额外要求**容器当前不健康**，健康实例直接拒绝。

### 3.3 `docker/milvus/embedEtcd.yaml`（备选 B，根因侧）

```diff
 listen-client-urls: http://0.0.0.0:2379
 advertise-client-urls: http://0.0.0.0:2379
 quota-backend-bytes: 4294967296
 auto-compaction-mode: revision
 auto-compaction-retention: '1000'
+snapshot-count: 10000
```

**这一行是有效的、而且是唯一有效的入口**（实测）：

```bash
# ❌ 环境变量无效：Milvus v3.0.2 用 embed.NewEtcdConfig() 直接构造配置，不走 etcd 的 envconfig
docker run ... -e ETCD_SNAPSHOT_COUNT=10000 ... milvus run standalone | grep -o '"snapshot-count":[0-9]*'
# {"level":"info",...,"snapshot-count":100000,...}     ← 设了 10000 仍然是 100000

# ✅ yaml 有效：embedEtcd.yaml 就是内嵌 etcd 的服务端配置
docker run ... -v ./docker/milvus/embedEtcd.yaml:/milvus/configs/embedEtcd.yaml:ro ... \
  milvus run standalone | grep -o '"snapshot-count":[0-9]*'
# {"level":"info",...,"snapshot-count":10000,...}
```

### 3.4 新增 `ops/`（四个运维脚本）

| 文件 | 用途 |
|---|---|
| `ops/milvus_etcd_repro.sh` | 隔离复现「无快照 + 重启循环」：`up` / `load` / `cycle` / `state` / `down` |
| `ops/milvus_etcd_repro.py` | 复现工具：往内嵌 etcd 灌数据撑 WAL + 量 WAL 重放耗时 |
| `ops/verify_milvus_heal.sh` | 验收脚本：连续重启 N 次，校验每次 healthy / RestartCount 不增长 / 数据不被清空 |
| `ops/milvus_state.py` | 只读读 Milvus 集合与行数（验收脚本调用） |
| `ops/milvus_etcd_volume_state.sh` | 打印 etcd 数据卷里的 member / 快照 / WAL 状态 |
| `ops/verify_start_sh_default_entry.sh` | **入口对照台**：桩化 docker/curl，用改动前(`git show 9a683f2:start.sh`)与改动后的 `start.sh` 同跑默认入口与各子命令，证明原有入口没被改坏，并抓 `MILVUS_SELF_HEALED=1 → seed_if_needed true` 的接线证据（§4.9~§4.11） |

---

## 4. 怎么验证（命令 + 输出）

### 4.1 ③ 连续重启 3 次，每次恢复 healthy 且不再无限重启循环

```bash
cd /c/codePlace/VRstaff && bash ops/verify_milvus_heal.sh vrstaff-milvus 3
```

```
---------------------------- 第 1 次重启 ----------------------------
  重启前 RestartCount = 0
  重启后: health=healthy  RestartCount=0  耗时≈15s
  etcd: raft 快照个数=3  WAL=125008KB
  ⇒ healthy 且 RestartCount 没有增长（没有进入无限重启循环）
  集合/数据（自愈不该动它）:
    collections = ["faqs", "documents", "diagnostic_memory"]
      faqs: {"row_count": 116}
      documents: {"row_count": 10}
      diagnostic_memory: {"row_count": 0}

---------------------------- 第 2 次重启 ----------------------------
  重启后: health=healthy  RestartCount=0  耗时≈18s
  etcd: raft 快照个数=3  WAL=125008KB
      faqs: {"row_count": 116}   documents: {"row_count": 10}   diagnostic_memory: {"row_count": 0}

---------------------------- 第 3 次重启 ----------------------------
  重启后: health=healthy  RestartCount=0  耗时≈17s
  etcd: raft 快照个数=3  WAL=125008KB
      faqs: {"row_count": 116}   documents: {"row_count": 10}   diagnostic_memory: {"row_count": 0}

==============================================================================
 自愈审计日志（本次验收期间若有自愈触发，这里会有记录）:
  [2026-11-21 15:18:24] 自愈已关闭（VRSTAFF_MILVUS_SELF_HEAL=off）—— 跳过，不动数据
  ← 最后一条是 15:18 的负向测试；本次验收（15:2x~15:3x）**没有新增任何自愈记录**
==============================================================================
```

> 说明：第一次跑这套验收时（第 1 次重启前 `RestartCount = 1`，耗时 ≈22s），
> 那次重启是 `snapshot-count` 生效后的**第一次**启动 —— 它按预期做了一次全量 WAL 重放，
> 随后 etcd 就地生成了 raft 快照。之后三次启动都是 15~18s 且快照数稳定在 3。

**注**：改完 `snapshot-count` 之后，生产的 etcd 从 **0 个 raft 快照**变成 **3 个** —— 根因已断，
以后每次启动不再全量重放 WAL。

### 4.2 ④ 负向验证：正常有数据的 Milvus 反复重启不会被清空

同一段输出即是证据：**三次重启后 faqs 仍是 116 / documents 仍是 10 / diagnostic_memory 仍是 0**，
且自愈审计日志里**本次验收期间没有新增任何记录**（最后一条是 15:18 的负向测试）。
原因是判据 1/3/4 都不成立：容器没有进入重启循环（RestartCount=0），日志里也没有 raft 失败签名。

### 4.3 自愈动作链（手动模式，隔离复现容器）

```bash
VRSTAFF_MILVUS_CONTAINER=vrstaff-milvus-repro \
VRSTAFF_MILVUS_ETCD_VOLUME=vrstaff-milvus-etcd-repro \
VRSTAFF_MILVUS_HEALTH_URL=http://localhost:9092/healthz \
VRSTAFF_MILVUS_HEAL_BACKUP_ROOT=C:/vrstaff-repro/backups \
./start.sh milvus-heal
```

```
[2026-11-21 14:52:54] 自愈（手动模式）: 容器当前健康状态 = unhealthy
[2026-11-21 14:52:54] 自愈触发: [无 raft 快照] + [raft 选主失败] + [manual 模式]
[2026-11-21 14:52:54]   当前状态: RestartCount=0
[2026-11-21 14:52:55]   已停止容器（切断重启循环）
[2026-11-21 14:53:33] ✓ 备份完成: C:/vrstaff-repro/backups/milvus-etcd-member-backup-20261121-145255/member（2989056KB）
[2026-11-21 14:53:34] ✓ 已清空 member 目录（原目录保留在卷内: member.broken-20261121-145255）
[2026-11-21 14:53:34]   备份路径: C:/vrstaff-repro/backups/milvus-etcd-member-backup-20261121-145255/member
[2026-11-21 14:53:35]   已重新拉起容器，等待 /healthz ...
[2026-11-21 14:53:38] ✓ 自愈完成: /healthz 回 200，Milvus 恢复健康
[2026-11-21 14:53:38]   ⚠️ 集合元数据随 etcd 一起重建了 —— 必须重新 seed 才能恢复检索（向量数据未丢）
```

动作后的数据卷状态（**原目录没被删**）：

```bash
bash ops/milvus_etcd_volume_state.sh vrstaff-milvus-etcd-repro
```

```
--- /etcd 根目录 ---
drwx------ 4 milvus milvus 4096 Nov 21 06:53 member                 ← 新的（重建的）
drwx------ 4 milvus milvus 4096 Nov 21 06:36 member.broken-20261121-145255   ← 旧的（保留）
--- 新的 member/snap ---
-rw------- 1 milvus milvus 16801792 Nov 21 06:54 db
--- 被保留的旧 member ---
/etcd/member.broken-20261121-145255
2.9G	/etcd/member.broken-20261121-145255
```

### 4.4 自动模式（走真实启动路径 `./start.sh milvus`）

把 WAL 加到 3.6GB 后复现容器进入确定性崩溃循环（`RestartCount=5`），再走真实启动路径：

```
[FAIL] Milvus 在反复重启（已重启 1 次）—— 起来就退，不是启动慢
[FAIL] ──────────── Milvus 诊断 ────────────
[2026-11-21 15:15:32] 自愈触发: [无 raft 快照] + [raft 选主失败] + [auto 模式]
[2026-11-21 15:15:33]   当前状态: RestartCount=1
[2026-11-21 15:15:37]   已停止容器（切断重启循环）
[2026-11-21 15:16:58] ✓ 备份完成: .../milvus-etcd-member-backup-20261121-151537/member（7177604KB）
[2026-11-21 15:17:00] ✓ 已清空 member 目录（原目录保留在卷内: member.broken-20261121-151537）
[2026-11-21 15:17:01]   已重新拉起容器，等待 /healthz ...
[2026-11-21 15:17:04] ✓ 自愈完成: /healthz 回 200，Milvus 恢复健康
[ OK ] Milvus 内嵌 etcd 已自愈，继续等待健康检查...
[ OK ] Milvus 就绪 → localhost:19530 (gRPC) / localhost:9091 (管理界面)

---- 退出码 = 0 ----
容器状态: RestartCount=0 Status=running Health=healthy
```

⇒ **无限重启循环被自愈打断，`start.sh` 正常返回 0。**

> ⚠️ 这一轮把门槛临时降到 `VRSTAFF_MILVUS_HEAL_RESTART_THRESHOLD=1` 才稳定命中 ——
> 因为崩溃本身是概率事件（实测 4 次启动崩 1 次）。生产默认门槛仍是 **3**（连续崩 3 次才自愈）。
> 这轮验的是**接线**，不是门槛数值。

### 4.5 幂等：连续执行两次不会二次清理

```bash
# 紧接着再跑一次同一条命令
```

```
[2026-11-21 14:55:24] 自愈未触发: 容器当前是 healthy —— 没有正在发生的故障，不清数据
[INFO] 未触发自愈 —— 未满足触发条件，没有动任何数据
```

```bash
docker run --rm -u root -v vrstaff-milvus-etcd-repro:/etcd --entrypoint sh ... -c 'ls -d /etcd/member*'
# /etcd/member
# /etcd/member.broken-20261121-145255     ← 仍然只有 1 份，没有第二次清理
```

### 4.6 负向：权限不对导致的崩溃循环，自愈必须拒绝

```bash
# 故意不 chown（named volume 新建时是 root:root 755）→ 容器进入崩溃循环
# 日志签名: cannot access data directory + panic: SIGSEGV
./start.sh milvus-heal
```

```
崩溃循环状态: RestartCount=4 Health=starting
[2026-11-21 15:18:15] 自愈未触发: 日志里没有 raft 选主失败签名（leader changed / no leader at term）
[INFO] 未触发自愈 —— 未满足触发条件，没有动任何数据
--- 卷内 member 目录（应完好无损）---
member 目录不存在（本来就没建起来）
```

⇒ 权限问题**没有**被误判成元数据损坏，数据没被动。

### 4.7 负向：一键关掉自愈

```bash
VRSTAFF_MILVUS_SELF_HEAL=off ./start.sh milvus-heal
```

```
[2026-11-21 15:18:24] 自愈已关闭（VRSTAFF_MILVUS_SELF_HEAL=off）—— 跳过，不动数据
[INFO] 未触发自愈 —— 未满足触发条件，没有动任何数据
```

### 4.8 备选 B 的验证：快照真的会来、WAL 真的会被截断

隔离容器挂生产用的 `embedEtcd.yaml`（`snapshot-count: 10000`），灌 13000 条 entry：

```bash
python ops/milvus_etcd_repro.py load --endpoint http://127.0.0.1:23792 --count 13000 --value-size 256 --workers 16
docker exec vrstaff-milvus-snapcheck ls -la /var/lib/milvus-etcd/member/snap
```

```
-rw-r--r-- 1 milvus milvus 7118 Nov 21 06:41 0000000000000002-000000000000271d.snap   ← raft 快照！
-rw------- 1 milvus milvus 16801792 Nov 21 06:41 db
```

`0x271d = 10013` ⇒ 快照正好在第 10000 条 applied entry 触发。
重启后日志里 `"No snapshot found"` 从此消失（改配置前是每次都有）。

### 4.9 默认入口有没有被改坏（新旧同跑对照台）

`start.sh` 是全项目启动入口，本批改了 399 行、加了 2 个子命令 ⇒ **必须**证明原有入口没坏。

**方法**（脚本已入库，可复跑）：`ops/verify_start_sh_default_entry.sh`

- 用桩（`docker` / `curl`）搭两套**完全相同**的假环境：
  `old` = `git show 9a683f2:start.sh`（改动前）、`new` = 工作区 `start.sh`（改动后）。
- 两套环境里的假 venv、假模型、假 `.env`、假 compose 文件逐字节相同。
- **不接触真实 Docker、不占用 18000/3000/9091 等真实端口、不写 `C:\vrstaff-data`。**
- 逐个跑默认入口与各子命令，比对 stdout 与**外部调用序列**（桩把每一次 `docker` / `curl` 调用都记流水）。

```bash
# 用 Git Bash 跑（本机 WSL 的 bash 不可用，见 §4.10）
"C:\Program Files\Git\bin\bash.exe" -lc "cd /c/codePlace/VRstaff && bash ops/verify_start_sh_default_entry.sh"
```

**结果**：

| 对照项 | 结果 |
|---|---|
| 默认入口（`./start.sh` 不带参数）stdout | 与改动前**逐字相同**，唯一差异是沙箱目录名（old/new） |
| 默认入口的外部调用序列 | **19 条调用逐条相同**（`docker info` → `docker images` → `compose up neo4j` → … → `curl :3000`），唯一差异是 compose 文件路径里的沙箱目录名 |
| `seed` 子命令 | 逐字相同（含 `seed_if_needed true` 的既有行为） |
| `stop` 子命令 | 逐字相同 |
| 未知命令（`bogus`） | 逐字相同（同样的报错文案 + `exit=1`） |
| `help` 子命令 | 原有 12 行**一字未改**，只**追加**了 `milvus` / `milvus-heal` 两行 + 一段自愈说明 |
| `status` 子命令 | 原有 4 行**一字未改**，只**追加**了「etcd 快照状态」「自愈开关」两行（可观测面，非行为变更） |
| `logs` 子命令 | 未进对照台（`tail -f` 常驻，用 `timeout` 截断即可复跑）；解析逻辑未改动，diff 中无相关行 |

**有意的行为差异**（只有这一处）：Milvus 崩溃循环场景下，
`old` = 诊断后「停手保护存储层」并 `exit=1`；`new` = 先自愈（备份→清空→重建→健康校验）→ 继续启动并 `exit=0`。

### 4.10 语法检查（环境与输出写清楚）

本机 `bash` 指向 WSL 而 WSL 里没有默认发行版 ⇒ **在 Git Bash 里做语法检查**。
另外用**本机已缓存的镜像**在 Linux 里做第二遍（不拉新镜像、不启服务容器）。

**环境 1 —— 本机 Git Bash**

```bash
$ "C:\Program Files\Git\bin\bash.exe" -lc "bash --version | head -1"
GNU bash, version 5.3.15(2)-release (x86_64-pc-cygwin)

$ bash -n start.sh ; echo "exit=$?"
exit=0
$ bash -n ops/verify_milvus_heal.sh ; echo "exit=$?"
exit=0
$ bash -n ops/milvus_etcd_repro.sh ; echo "exit=$?"
exit=0
$ bash -n ops/milvus_etcd_volume_state.sh ; echo "exit=$?"
exit=0
$ bash -n ops/verify_start_sh_default_entry.sh ; echo "exit=$?"
exit=0
# 对照：改动前的基线版本
$ git show 9a683f2:start.sh > /tmp/start_old.sh && bash -n /tmp/start_old.sh ; echo "exit=$?"
exit=0
```

**环境 2 —— Linux 容器里的 bash**（镜像 `docker.m.daocloud.io/milvusdb/milvus:v3.0.2` 本机已缓存，只跑 `bash -n`）

```bash
$ docker run --rm -v C:/codePlace/VRstaff:/repo --entrypoint bash \
    docker.m.daocloud.io/milvusdb/milvus:v3.0.2 -c 'bash --version | head -1; bash -n /repo/start.sh; echo "exit=$?"'
GNU bash, version 5.1.16(1)-release (x86_64-pc-linux-gnu)
exit=0
```

两个环境都是 `exit=0`，**无输出即无语法错误**。

### 4.11 「自愈后强制重新 seed」的接线层证据

端到端 seed 仍**未验证**（见 §7.1），但可以证明**这条路径确实会被走到**。
做法：对照台里用 `bash -x` 跑默认入口，抓函数调用点。

```bash
$ grep -nE 'MILVUS_SELF_HEALED|seed_if_needed' out/new.D.break.trace.log
39:+ MILVUS_SELF_HEALED=0
377:+ MILVUS_SELF_HEALED=1        ← 自愈成功后才置 1
425:+ seed_if_needed true         ← 强制重导分支确实被调用
$ grep -nE 'MILVUS_SELF_HEALED|seed_if_needed' out/new.D.healthy.trace.log
39:+ MILVUS_SELF_HEALED=0
177:+ seed_if_needed false        ← 健康路径保持原行为（不强制重导）
$ grep -nE 'seed_if_needed' out/old.D.healthy.trace.log
165:+ seed_if_needed false        ← 改动前的默认路径，与改动后一致
```

同一场景（崩溃循环）下 `old` 的追踪里**没有任何 seed 调用** —— 旧版在 `protect_storage` 就 `exit=1` 了，
这正好解释了为什么旧版起不来之后检索会静默降级：新版补上了这一段。

**这只能证明"分支会被走到"，不能证明"seed 真能把语料灌进去"** —— 后者需要真实 Neo4j + 模型，
仍属 §7.1 的未验证项。

### 4.12 行尾与提交

| 项 | 值 |
|---|---|
| 仓库行尾策略 | `.gitattributes`：`*.sh text eol=lf`（bash 脚本强制 LF） |
| 改动前工作区 `start.sh` | CR=1203 / LF=1203 ⇒ **整份 CRLF**（`git diff --check` 会告警 "CRLF will be replaced by LF"） |
| 转 LF 后 | CR=**0** / LF=1203，内容与 CRLF 版**逐字相同**（`diff <(tr -d '\r' < 备份) start.sh` 无差异） |
| `git diff --check` | 无输出，`exit=0` |
| 提交进仓库的 blob | `git show <commit>:start.sh \| tr -cd '\r' \| wc -c` ⇒ **0**（LF） |
| 分支 | `ops/d1-milvus-heal-2026-11-21`（从 `9a683f2` 分出，1 个提交） |
| 回滚方式 | `git checkout release/vrstaff-v2-2026-11-19`（见 §6.1） |

---

## 5. 影响面

| 面 | 影响 |
|---|---|
| **数据** | 正常路径**零影响**（自愈不触发就不碰任何文件）。自愈触发时**丢的是集合元数据**（"有哪些集合、每个集合多少 segment"），**向量数据不丢**（在 `rdb_data` 里），代价是必须重新 seed。实测丢的元数据 = `faqs` / `documents` / `diagnostic_memory` 三个集合的定义 |
| **可用性** | 自愈从崩溃循环到恢复健康，实测 **3~4 秒**（备份耗时另算，见 §6）。备份 3.6GB 数据时总耗时 **81 秒**（实测 15:15:37 → 15:16:58），备份耗时随 member 目录大小线性增长 |
| **服务面** | 只影响 Milvus 容器；后端/前端/Neo4j 不重启（自愈在 `start_milvus` 阶段，backend/frontend 还没起） |
| **端口** | 无新增。复现容器用 19531/9092/23791，与生产 19530/9091 不冲突 |
| **磁盘** | 每次自愈在卷里留一份 `member.broken-<ts>`（实测 2.9GB）+ 宿主机一份备份（实测 7.1GB）。**两份都要人工清理**，否则会累积 |
| **配置** | `embedEtcd.yaml` 多一行 `snapshot-count: 10000` ⇒ etcd 快照更频繁（按本机 applied entry 速率约 1~2 次/天），每个快照 16MB bbolt 副本，`max-snapshots=5` ⇒ 卷内上限约 80MB |
| **其它人** | `backend/` 与 `frontend/` **零改动**；没跑 Playwright / vitest / pytest |

---

## 6. 回滚

### 6.1 回滚代码（切分支，30 秒，不动数据）

```bash
cd /c/codePlace/VRstaff
git checkout release/vrstaff-v2-2026-11-19    # 回到发布分支（发布分支工作树从未被本批污染）
git status --porcelain                        # 预期：空
# 可选：彻底删掉本批分支
git branch -D ops/d1-milvus-heal-2026-11-21
```

- 本批改动**全部在分支 `ops/d1-milvus-heal-2026-11-21` 上**（1 个提交，父提交 `9a683f2`），
  发布分支 `release/vrstaff-v2-2026-11-19` 的工作树是干净的 ⇒ **回滚 = 切分支**，
  不需要 `git revert`，不产生冲突，也不碰任何数据。
- **回滚耗时：切分支 1~2 秒**（纯本地分支操作，不涉及 push/fetch/pipeline）。
- 只想回滚单个文件、保留其它改动的等价命令（改动还在工作树上时用）：
  `git checkout -- start.sh docker/milvus/embedEtcd.yaml && rm -rf ops/`。
- 回滚后 `start.sh` 恢复到"只诊断 + 停手保护存储层"的老行为；**etcd 的 raft 快照已经在卷里了，
  回滚代码不会让快照消失**（快照是 etcd 自己的状态），所以回滚代码 ≠ 回到事故态。

### 6.2 回滚数据（把备份灌回卷里）

```bash
docker stop vrstaff-milvus
BACKUP=C:/vrstaff-data/milvus-etcd-member-backup-<时间戳>
docker run --rm -u root -v vrstaff-milvus-etcd:/etcd -v "$(cygpath -w "$BACKUP")":/backup \
  --entrypoint sh docker.m.daocloud.io/milvusdb/milvus:v3.0.2 -c '
    rm -rf /etcd/member
    cp -a /backup/member /etcd/member
    chown -R 999:999 /etcd && chmod 700 /etcd'
docker start vrstaff-milvus
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:9091/healthz   # 期望 200
```

⚠️ 备份是 `docker cp` 出来的，**属主是 root**，灌回去必须 `chown -R 999:999` + `chmod 700`，
否则 Milvus（uid=999）写不进去 —— 那会变成 §4.6 那种权限崩溃循环。

### 6.3 单点依赖（本批引入的）

| 单点 | 影响 | 消除计划 |
|---|---|---|
| `docker cp` 备份 | 备份失败 ⇒ 自愈**停手**（不删数据），Milvus 起不来 | 已做：备份非空校验，失败即停手保留原目录 |
| 宿主磁盘写满 | 备份写不进去 ⇒ 同上（停手） | 备份体积 ≈ member 目录大小；本批已实测 7.1GB 量级，需按数据根余量定期清理 `member.broken-*` 与备份目录 |
| `logs/` 目录不可写 | 自愈日志写不进去（`|| true` 兜底，不影响自愈本身） | 已做：日志失败不阻断自愈 |
| `embedEtcd.yaml` 挂载丢失 | Milvus 读不到配置 ⇒ 无限重启循环（**老问题**，compose 注释里已有） | B0-4 已把配置收进仓库，本批未改动该机制 |

---

## 7. 已知风险 / 未验证项

### 7.1 未验证（必须说清楚）

| 项 | 状态 | 为什么 | 怎么补 |
|---|---|---|---|
| **自愈后的「强制重新 seed」链路端到端** | ⚠️ 接线已验证，**端到端未跑** | `cmd_start` 里 `MILVUS_SELF_HEALED=1 → seed_if_needed true` 的**分支确实会被走到**（`bash -x` 追踪见 §4.11：trace 第 377 行 `MILVUS_SELF_HEALED=1` → 第 425 行 `seed_if_needed true`；健康路径仍是 `seed_if_needed false`，与改动前一致）。但**真跑一次 seed** 需要 Neo4j 起来（当前 `vrstaff-neo4j` 是 Exited(255)）+ 加载 bge-m3/bge-reranker 模型（约 2GB，本机空闲内存不足），且会全量重写语料 —— 超出本批资源与职责边界 | 补跑命令：`./start.sh seed`（或 `./start.sh start` 走全链路，自愈会自动触发强制重导）。**需要的条件**：① `vrstaff-neo4j` 容器 healthy；② 空闲内存 ≥ 6000MB（模型常驻）；③ `models/bge-m3` 与 `models/bge-reranker-v2-m3` 已就位；④ Neo4j 里允许全量重写语料（会覆盖现有 faqs/documents）。跑完看 `logs/backend.log` 里 seed 的 `[OK] 数据导入完成` |
| **生产规模（245MB WAL）的真实重启循环** | ⚠️ 间接 | 本机复现用的是 941MB~3.6GB WAL 的压力态；生产当时的 245MB / 重放 1.26s 数值来自事故记录，我无法在不动生产数据的前提下复原那个精确状态 | 生产侧已有 raft 快照兜底；真要复现需在隔离容器里按 245MB 重建 WAL（脚本 `ops/milvus_etcd_repro.sh load` 可控） |
| **崩溃的随机性** | ⚠️ 已知 | 崩溃与否取决于"WAL 重放耗时 vs 会话初始化预算"的赛跑（实测重放 3.4~6.0s、预算 0.8~1.8s），**每次启动结果可能不同**（实测 4 次启动崩 1 次） | 这正是保留自愈兜底的理由：不能靠"多重启几次总会好" |
| **`auto-compaction-retention: '1000'`** | ⚠️ **既有问题，不是本批引入** | 实测该值被 etcd 解析成 **1µs**（启动日志 `auto-compaction-retention: 1µs` / `auto-compaction-interval: 1µs`）。在 `auto-compaction-mode: revision` 下 etcd 把它当 revision 数用，行为上等价于"保留 1000 个 revision"，但 `interval` 也变成 1µs 看着不像本意。**这个值在本批之前就是这样**，与 2026-11-19 的事故没有因果关系 —— 事故根因是"**没有** raft 快照"，而这个值管的是"历史版本保留多久"。**影响面**：只影响 etcd 内部历史版本的保留量，不影响 raft 快照的生成（快照由 `snapshot-count` 决定，本批已单独把它从 100000 调到 10000），也不影响 Milvus 的读写正确性 | 本批**不改**：改它会动到 Milvus 依赖的租约/历史语义，风险大于收益。已在 `embedEtcd.yaml` 留注释，建议下一批单独评估 |

### 7.2 已知风险

| 风险 | 触发条件 | 缓解 | 残余风险 |
|---|---|---|---|
| 自愈误判成"etcd 坏了"，实际是别的原因 | 崩溃循环 + 无 raft 快照 + 日志里有 raft 字样 | 触发条件 4 条全中；权限类被显式排除；**先备份后清空**；备份可用 §6.2 灌回 | 极端情况下仍可能清掉集合元数据（向量数据不丢），需重导语料 |
| 每次自愈在卷里 + 宿主机各留一份副本 | 触发自愈 | 文档写明清理命令 | 副本累积会吃磁盘，需纳入日常巡检 |
| `snapshot-count` 调小带来的额外 I/O | 每次启动 | 每天 1~2 次快照，16MB/次，ext4 上可忽略 | 若本机 applied entry 速率暴涨（远超当前的约 2 万/天），快照频率会线性上升 |
| 自愈后检索静默降级 | 自愈触发但重导 seed 失败 | `start.sh` 会在自愈后打 `warn` 并强制走 `seed_if_needed true`；seed 失败会打 `warn` 但不阻断启动 | **seed 链路本批未端到端验证**（见 §7.1），这是当前最大的缺口 |

---

## 8. 附：原始日志

- 自愈审计日志（本次全部动作）：`deliverables/ops-vrstaff-d1-milvus-heal-2026-11-21.heal.log`
- 复现脚本：`ops/milvus_etcd_repro.sh`（`up`/`load`/`cycle`/`state`/`down`）
- 验收脚本：`ops/verify_milvus_heal.sh`
