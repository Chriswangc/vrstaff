# 编排评审修复实施 + 缺陷修复迭代（S1-S5 · 波次二/三）· 批次 8-AG

> 日期：2026-11-04（提交前 code-review 双轴审查 + 修复：2026-11-05）· 分支 dev · 基线 = 工作区字节（全程无并发写入者）
> 主题：实施 `specs/orchestration-review-fix-spec.md`（S1-S5，2026-10-30 落盘未实施）
> 并把「项目全面体检」产出的高/中优缺陷修复掉。三路侦察（已知未修盘点 /
> 后端新鲜眼 / 前端测试运维）共 45+ 条候选，按用户定调
> 「全面均衡 / 报告先行修 Top N / 大胆迭代 / 子集+收尾全量」执行。

## 0. 结论速览

| 验证面 | 结果 |
|---|---|
| 全量后端主套件（test-safe 第 1 段口径） | ✅ **3161 passed / 5 skipped**（首跑 4 失败 = ci 预算条数漂移 ×3 + requirements ASCII ×1，均为本批改动撞上的守卫，已修并复跑 14 passed 验证） |
| test-safe 其余段（evaluation / learn L1-L5） | ✅ 102 + 219 passed |
| 黄金集冒烟（--limit 5） | ✅ 门禁通过（合规 100% / 脱敏 100% / 意图 100%） |
| 多跳套件（--suite multihop） | ✅ **6/6 通过**（M006 走 3 轮咨询合法收敛） |
| E2E offline（tests_e2e -m e2e --offline-llm） | ✅ **48/48**（含修复的 1 条 HEAD 既有红） |
| 前端 vitest 全量 | ✅ **853 passed（90 文件）** |
| 新守卫能红（--only 逐条实跑） | ✅ **9/9 全部 RED**（登记进官方注册表） |
| 变异注册表 --check-anchors | ✅ 1061 条锚点全部恰好命中 1 次 |
| 矩阵守卫（scope + mutation coverage） | ✅ 23 passed（manifest 重建 127 文件/522 登记） |
| ruff（app/ tests/） | ✅ All checks passed（--fix 修 6 处 import 排序） |
| mypy non-strict 基线 | ⚠️ **143 errors / 48 files**（154 检查）—— 记账，不清 |
| 前端 tsc --noEmit ×2 | ✅ 退出码 0 |

## 1. 波次一：SPEC S1-S5 实施

按 SPEC §四 逐批执行；**实施期发现与偏差记入 SPEC §九**（watchdog 正交分工 /
C2 收敛语义从"重放"改"收敛 FAILED"及理由 / C1 落点为 repo 新函数 /
S4 快照漂移 600 已是常量 / A2 error 条目必须随返回值回传）。摘要：

| 批 | 修复 | 新守卫（能红） |
|---|---|---|
| S1 | `graph/router.py` 共享 `_graph` 拆 `_graph_sync`/`_graph_async`（P0：同步先跑 → 生产异步拿到裸图 → 多轮记忆静默失效）；`reset_graph_cache()` 升级为唯一公共复位面，两处戳内部变量的测试改走公共 API | `tests/graph/test_router_cache_separation.py`（4 断言，双方向） |
| S2 | `repo.create_approval_and_suspend_task`（建审批单 + 任务挂起 + 审计事件**同一事务**）替换总线两步两事务；`invoke` 恢复「永不抛异常」契约（失败收敛 FAILED outcome）；`runner.sweep_stuck_executing_actions` 收敛 EXECUTING 停滞动作行（阈值 `EXECUTING_STUCK_THRESHOLD_SECONDS=1800` 进 config，调大即等效关闭） | `tests/actions/test_executing_recovery.py`（6 断言） |
| S3 | `business.py`/`claim.py` 高风险早退补回传 `retrieval_results`（citations 侧车不再恒空，对齐 knowledge）；`DiagnosticGateAgent` resume_node 白名单 + 兜底（消灭全图唯一无兜底 KeyError 路径），error 条目随两条返回路径回传 | `tests/agents/test_highrisk_retrieval_return.py` + `tests/graph/test_resume_node_whitelist.py` |
| S4 | 未解决阈值 → `config.UNRESOLVED_TRANSFER_THRESHOLD`；引用率 0.5 → `citation._LOW_CITATION_RATIO`；`duties[:2]` → `supervisor._ROSTER_DUTIES_MAX`（⚠️ 必须定义在 import 期调用点之前）；`resume.py` 终态元组 → `state_machine.TERMINAL_STATES` | 并入 `tests/test_judgment_thresholds.py`（AST 扫描裸 `>= 3`） |
| S5 | docstring 漂移批处理：supervisor "4 subagent"→现拓扑、employees "5 个"→7/三条→四条、state 侧车不写死数量、safety 规则 5 对齐 docstring/重复注释合并/日志文案与触发条件一致、troubleshoot 无出处 "22.9%" 删除、queue 死表达式删除、`_empty_verdict` 死代码删除（全仓零调用已证实） | 无（纯文本批；`test_queue.py` 等既有守卫全绿） |

**S3 后实跑**：黄金集冒烟 ✅ → 多跳 6/6 ✅（B1 改变 safety 可见证据后，回环判据
无误触发；多跳首跑 5 条 `answer_covers` 失败是**环境问题**：faqs 集合 num_entities=0
+ BM25 近空，`MODEL_LOAD_ON_REQUEST=true ./start.sh seed` 重建后全过——已写入 §6）。

## 2. 波次二：部署与传输安全

| 项 | 修复 | 守卫（能红） |
|---|---|---|
| H3 | 新建 `backend/.dockerignore`：`.env`（真实密钥）/tests/htmlcov/MagicMock/logs/data/models 等不再进镜像层 | 人工核（Dockerfile `COPY . .` 语义） |
| H4 | SSE token 弃 `?token=` query：前端 `fetchStream` 改 Authorization header（旧注释"EventSource 无法带 header"依据不成立——用的是 fetch）；后端 `deps._extract_bearer` 移除 query fallback；`tests_e2e/conftest.py::sse` 改走 client 级 header | `test_chat_sse_auth.py`（T3 语义反转为 401 + 源码扫描 `query_params.get("token")` 正则双引号单引号都抓） |
| M3 | `extensions.dispatch_query` 的 weknora/api 两个同步 httpx 分支包 `asyncio.to_thread`（单次最长 8s 曾冻结整个事件循环，并发 SSE 全停） | `tests/test_extension_offloop_guard.py`（替身断言"没跑在主线程"） |
| M4 | Neo4j 字面密码（compose 三处）→ `${NEO4J_PASSWORD}` 插值；真实值抽取进 gitignored 的 `docker/.env` + `backend/.env`（迁移脚本全程不打印明文）；`docker/.env.example` 模板；start.sh 两处过时提示 `(neo4j/password)` 修正（实测该提示与真实密码**不一致**） | `tests/test_compose_no_literal_secrets.py`（三处插值 + example 存在） |

## 3. 波次三：低成本清扫

| 项 | 修复 |
|---|---|
| L-jose | `python-jose>=3.4.0`（3.3.0 带 CVE-2024-33663/33664；decode 已钉 HS256 规避主攻击面，但下限不该钉带洞版本） |
| L-debug | 删 `DEBUG: bool = True` 僵尸配置（全仓无人读）+ `.env.example` 同步 |
| L-feedback | `POST /api/feedback` 挂 `get_current_user`（原为全站唯一无鉴权端点，匿名可刷日志）+ 非法 rating 回 **422**（原 200+received:False 模糊信号）；日志带 username |
| L-shell | `shell_server`：`env` 移出白名单（Git Bash 有真 env.exe，可转储含密钥的环境）；`timeout_sec` 参数化兑现"上限 120"docstring 承诺（原硬编码 60 无参数）|
| L-diagnostic | `diagnostic.py` 诊断主循环 `except Exception: pass` → `logger.warning`（降级不崩但必须吭声，约定 #14） |
| M-mock | `MagicMock/` 垃圾树**根因修复**：真凶是 `test_main.py` 四个用例 MagicMock 顶替 `app.main.settings` + `TestClient` 进 lifespan → mkdir 字符串化路径。新增 `_pin_runtime_dirs(ms, tmp_path)` 钉真实 tmp；垃圾树已删、`.gitignore` 条目撤除（根因修了就不该挡症状） |
| L-warn | `client.ts withAuth` 对 auth-free 请求（login/refresh）跳过 console.warn（登录必告警 = 每次登录都喊"token 丢了"） |
| L-curl | `start.sh curl_quiet` 复用 `http_code()` 的平台分支（Linux 上 `-o NUL` 真落垃圾文件；同文件早写对了另一半） |
| M6 | **mypy 起步**：`pyproject [tool.mypy]` non-strict（`check_untyped_defs`，exclude learn/）；`make mypy` 目标；基线 **143 errors / 48 files** 记账不清。⚠️ CI 未接线（超时预算守卫连带，刻意留给后续批次） |

**顺手修的 HEAD 既有红**：`tests_e2e/test_e2e_task_lifecycle.py::test_task_visible_in_list_and_detail`
按裸 list 迭代，而 8-L（2026-10-30）起 `GET /api/tasks` 返回 `{"tasks": [...], "total": N}`
—— HEAD 上恒 TypeError。E2E offline 实测抓出，已按新形状改写。

**评估后接受**：`bash(args: list[str] = [])` 可变默认参数保留——改 `| None` 会动 MCP
inputSchema（nullable），风险大于收益；ruff 未启用 B006。

## 4. 变异注册表新增 9 条（全部实跑 RED）

S1 router 缓存分叉回潮 / S2 审批建单异常穿透 / S2 EXECUTING 清扫被摘 /
S3 business 回传被摘 / S3 resume_node 白名单被摘 / S4 阈值回硬编码 /
H4 query fallback 回潮 / M4 compose 字面密码回潮 / M3 to_thread 被摘。

**过程中的三笔工具债**（check-anchors 抓出，都是**工具错不是产物错**）：
① 多行替换串用了 raw 字符串，`\n` 是字面反斜杠 → 写进文件成语法错误/被行尾注释吞掉
（router/bus 两条），替换串必须用**非 raw** 真换行；② business 锚点里 `^(...\})` 的
`(` 把想转义的字面 `)` 吃成分组闭括号 → 恒 0 命中，去分组+转义 `\)\`；
③ H4 守卫只钉双引号字面量，变异换单引号即绕过 → 守卫改正则双单引号都抓。
**既有条目被本批改动打坏 2 条，已修**：`[w11] router 再导出`锚点 `_graph = None` →
`_graph_async = None`（S1 拆缓存）；`[7-AJ] 乐观并发`锚点从裸 WHERE 收紧到
compare_and_set_status 独有的 SET 前缀（S2 新函数有同款 WHERE，命中 2 次）。

## 5. 出方案不实施（本轮已评估，均不排期）

P6 supervisor prompt 注入防护（3 轮多数票 A/B，门禁余量 2 条）/ P9 RRF 去重键
（文档明示另起一批，需多跳套件当闸）/ worker 进程拆分（E-6）/ 迁移框架（E-7）/
MCP 连接池化 / learn/ 拆仓（5800 行 + 44 测试文件）/ 判定层阈值校准 / RAGAS 真实现 /
前端 ESLint / 登录限速与失败锁定 / token 吊销与 refresh rotation / CI 瘦身 /
requirements lockfile / mypy CI 接线与存量消化（143 条）/ 前端守卫 CI 硬门禁。

**明确不碰**（文档声明"别当成缺陷改"）：`/api/office` 降级 200+degraded；SPEC §3.2
非目标（超长函数拆分 / output_key 复用 / C7 C8 C12 等）；变异 CI"只跑目标用例"阶段二。

## 6. 环境侧记录（非代码缺陷，留给人工）

1. **WeKnora 三个知识库 DNS 不可达**（getaddrinfo failed）——已知环境项，检索第五路降级。
2. **faqs 向量集合曾为 0**：`./start.sh seed` 的向量路在嵌入模型未预加载时**静默只建 BM25**
   （seed 报告 Milvus:✓ 但集合空）——已在多跳验证中用 `MODEL_LOAD_ON_REQUEST=true`
   重建（116 条）。⭐ 建议后续给 seed 加"集合行数=0 ⇒ 显式报错"的出口，本轮不排期。
3. **D: 旧数据副本 / 第三份模型副本**：AGENTS.md 存储层节既定人工项，不动。

## 7. 文档一致性回填（本批完成）

- AGENTS.md：「前端守卫暂不进变异清单」段加**已失效横幅**（8-AD/8-AE 已建前端注册表）；
  §200 加**已被 8-AF 推翻横幅**（119 文件全覆盖 + 实测背书重建，新守卫一律先入册）。
- `optimization-audit-2026-10-21.md` E-8 节加**已修横幅**（7-E + WAL 守卫在册）。
- `intent-boundary-alignment-2026-10-21.md` "on_chain_start 仍未修"加**已过时横幅**
  （7-B §12.1 已修，meta.span_version=2）。
- `orchestration-review-fix-spec.md` §九回填 5 条实施期发现与偏差（见 §1）。
- 状态看板守卫（P1-P9 对账）不受本批影响，全绿。

## 8. 本批改动清单（按目录）

- `backend/app/graph/`：router.py（S1）、supervisor.py（S3/S4/S5）、state.py（S5）
- `backend/app/agents/`：business.py、claim.py（S3）、safety.py（S4/S5）、
  citation.py（S4）、troubleshoot.py、employees.py（S5）、diagnostic.py（波次三）
- `backend/app/actions/`：bus.py（S2）、resume.py（S4）
- `backend/app/tasks/`：repo.py（S2 两函数）、runner.py（S2 巡检）、queue.py（S5）
- `backend/app/api/`：deps.py（H4）、chat.py（H4 docstring）、extensions.py（M3）、
  feedback.py（波次三）
- `backend/app/config.py`：UNRESOLVED_TRANSFER_THRESHOLD、EXECUTING_STUCK_THRESHOLD_SECONDS、删 DEBUG
- `backend/mcp_servers/shell_server.py`：env 白名单 + timeout 参数（波次三）
- `backend/tests/`：新增 test_router_cache_separation / test_executing_recovery /
  test_highrisk_retrieval_return / test_resume_node_whitelist /
  test_compose_no_literal_secrets / test_extension_offloop_guard；改写
  test_graph_router / test_employee_nodes / test_judgment_thresholds /
  test_chat_sse_auth / test_main / test_safety_rules_per_answer（docstring）/
  tests_e2e/conftest.py / test_e2e_task_lifecycle.py
- `backend/scripts/dev/verify_e2e_catches_regressions.py`：+9 变异、修 2 既有锚点
- `backend/tests/data/backend_case_coverage.json`：矩阵重建（127/522/442/418）
- `backend/requirements.txt`（jose）、`pyproject.toml`（[tool.mypy]）、`Makefile`（mypy 目标）
- `backend/.dockerignore`（新）、`docker/docker-compose.yml`、`docker/.env.example`（新）、
  `backend/.env.example`（DEBUG 删）、`start.sh`（curl_quiet + Neo4j 提示 ×2）
- `frontend/src/api/client.ts`、`frontend/src/stores/chat.ts`（H4 + withAuth warn）
- 文档：CHANGELOG.md、本报告、SPEC §九、AGENTS.md、两份历史报告横幅

## 9. 提交前 code-review 双轴审查（2026-11-05）与处置

Standards / Spec 两个独立代理并行审查工作区 diff，7 条实锤全部修复：

| # | 发现 | 处置 |
|---|---|---|
| 1 | **dispatch_log 覆盖（真 bug）**：恢复轮返回值 `**resume_extra` 放最后，把恢复 agent 自带的 dispatch_log（with_producer 的 produce 条目在内的超集）反转成覆盖 ⇒ 归属丢失 | 优先取 agent 返回的 log；守卫补 `test_agent_returned_dispatch_log_survives_resume_extra`；SPEC §九 #6 |
| 2 | **直写任务状态违反「CAS 唯一写入口」纪律**：`create_approval_and_suspend_task` 内联 UPDATE | 提炼 `_cas_status_in_conn` 共享原语，两个公共入口都走它 —— 纪律由代码兑现；CAS 落空不回滚（审批单照常提交，旧 best-effort 语义，测试钉着）；SPEC §九 #7 |
| 3 | **矩阵账目打架**：8 个新守卫文件在 manifest 里 0 专属变异，而注册表有 9 条 | 用官方跑器逐条 --only 实跑（9/9 RED，14 条打红用例）生成 `8AG-mutation-case-map.snapshot.json`，接进 `backend_case_evidence.SNAPSHOT_PATHS`，矩阵重建（待补测 418→405） |
| 4 | **C8 反模式复制**：find_stuck 用 ISO 字典序比较 | 改 `julianday()`（混格式鲁棒）+ docstring 写明「无审批单的 EXECUTING 不会被扫」边界；SPEC §九 #11 |
| 5 | **curl_quiet 平台分支复制第二份**（注释自称只写一处） | curl_quiet **委托** http_code；http_code 保持**自包含**（行为级守卫只抽取它进探针脚本 —— 第一次提炼成共享 helper 被该守卫 3 条红打回，这正是守卫在守的设计约束）；runner 的 FAILED 字面量改 `bus.STATUS_FAILED` |
| 6 | **mypy 不在 requirements**：换环境 `make mypy` 即断 | `mypy>=2.4` 入 requirements（ASCII 注释） |
| 7 | **悬空引用与未登记偏差**：config.py RELOAD 注释仍指 DEBUG；S5 "→5" 字面偏差、e2e lifecycle 顺手修、历史报告横幅范围未入 §九 | 注释改写；SPEC §九补 #8/#10 |

**判断题接受**：router.py 缓存理由的模块头/变量块双份注释保留（模块契约 vs 变量级两
个高度，函数 docstring 已是指针）。

**复验（修复后）**：check-anchors 1061 ✓ · ruff 全过 ✓ · actions+tasks+graph 473 passed ✓ ·
健康语义守卫 17 passed ✓ · 矩阵守卫 32 passed ✓ · 9/9 变异 RED（14 用例）✓ · mypy 复跑
一度 144（to_thread 调用把 `econfig: Any \| None` 的 arg-type 翻出来），`dict(econfig or {})`
收紧后**回到 143 基线** ✓（client 全走 config.get，空 dict 等价 None）。快照生成器与旧账
对照的教训：**9 条 --only 子集 RED ≠ 全量轮**，边界写在快照 `_note` 与本报告——引用时先读边界。
