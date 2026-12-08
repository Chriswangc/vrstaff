# 切片 0 实施状态与验收记录（2026-12-05）

> 本文件是**实施侧的实施状态账**。规约本身的对账在
> `specs/anthropic-alignment-refactor-spec.md` 的「对账」小节；
> 结构数字的真相源是 `backend/scripts/dev/measure_slice0_baseline.py`。
>
> ⚠️ **2026-12-07 更新（切片 4 · 4-4a）**：上面那个真相源脚本**已退役** ——
> 它依赖的三份遗留评估集在同批次被删除 ⇒ 脚本无法重跑。
> ⇒ `docs/baseline/slice0-baseline.md` 现在是**冻结的历史快照**，
>   **现状**数字看 `docs/test-counts.json` 与
>   `docs/baseline/slice1-implementation-status.md`。
>
> ⚠️ 为什么另立一个文件：规约说"实施与规约不一致时回写规约"，
> 但**实施进度**不是规约的内容 —— 混进去会让规约随每个切片一直膨胀。
> 两者分工：规约记"最终是什么样"，本文件记"做到哪了、还欠什么"。

---

## 1. 步骤状态

| 步骤 | 状态 | 证据 |
|---|---|---|
| 0.1 规约/ADR 单独提交 | ✅ 完成 | 分支 `refactor/slice0-baseline`；提交 `6a7c707`；`master` 未被改动、未推送远端 |
| 0.2/0.3 安全项 | ✅ 完成 | 提交 `2f964c0`。**事实核实已更正**：4 枚 `sk-…` 是占位符 ⇒ 无凭据需吊销；真问题两项 = 公司实例标识 + 扫描器长度盲区 |
| 0.4/0.5 基线表 + 数字漂移 | ✅ 完成 | 提交 `ff2be21`。`measure_slice0_baseline.py`（可重跑 + `--check` 校验过期）、`slice0-baseline.md`；`docs/test-counts.json` 3583→3877 刷新（**验收收尾时二次刷新到 3890**，因为切片 0 自己新增了 6 个守卫文件 ⇒ +13 条用例）。⚠️ **2026-12-07（切片 4 · 4-4a）**：脚本已退役（依赖的遗留评估集被删），基线表转为**冻结快照** |
| 0.6 红守卫 | ✅ 完成 | 提交 `0ee896e`。4 条真红 + 2 条 `xfail(strict=True, slice=1)`；红因证据 `probe_slice0_red_guards.py` |
| 0.7 守卫台账 | ✅ 完成 | 提交 `ac36c21`。`guard-ledger.md` |
| 0.8 变异矩阵冻结 + CI 摘门禁 | ✅ 完成 | 提交 `ac36c21`。1232 = 保留 871 / 切片 1: 225 / 切片 2: 48 / 切片 3: 88；`ci.yml` 只留 `workflow_dispatch` |
| 0.9 规约对账回写 | ✅ 完成 | 提交 `a593254`。规约「对账」小节新增 8 条偏差表 + 2 件核实事实；顺带改正决策 27 / 71 / 77 |
| 0.10 假 LLM 剧本能力核实 | ✅ 完成 | 提交 `a593254`。`probe_fake_llm_scripting.py`（只读探针） |
| 0 验收 | ✅ 完成 | `make lint` 绿（ruff 全绿，含 3 处本切片引入的 lint 债已清）；新增守卫子集 25 passed / 8 xfailed；前端 `numberTruth.test.tsx` 17 passed；**全量 `make test-safe` 绿**（详见 §5） |

## 2. 切片 1 开工前置项（不要漏）

| # | 前置项 | 为什么必须先做 |
|---|---|---|
| 1 | **假 LLM 补剧本**：`DEFAULT_SCRIPTS` 加上 `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` | 现有剧本里**没有**这 5 个名字 ⇒ 匹配不上会**静默回落纯文本**，症状是"派单没发生"，与产品缺陷难以区分。实测证据见 §4 |
| 2 | **同步 4 处数字守卫**：改图后 `tests/test_docs_interview_numbers_guard.py`（用 `build_graph().get_graph().nodes` 钉住**面试文档里的节点数**）、`backend/tests/docs/test_docs_match_code.py:446`、`frontend/tests/numberTruth.test.tsx`、`tests/test_observability_snapshot_truth.py:183` 会一起红 | 数字会漂，但**只能改对一处真相源**（`docs/interview/README.md` 与 `docs/learning/glossary.md`），不是四处各改一次 |
| 3 | **四条承重墙一行不动**：合规层逐答案、ActionBus 唯一出口、任务状态机与审批恢复、检索权限过滤 | 规约决策 1；台账见 `guard-ledger.md` §1 |
| 4 | **切片 1 结束时机：员工对话/任务执行/名册/办公室/审批全部显式停用**（503 + `{error:"migrating", slice:1, restore_in:...}` + 前端迁移态） | 切片 2/3 才恢复；期间**不能假装还能用** |

## 3. 验收结果

| 检查 | 结果 |
|---|---|
| `ruff check app/ scripts/ tests/` | ✅ 全绿（顺带清掉本切片引入的 3 处 lint 债：`zip(strict=)` ×2、import 排序 ×1、未用导入 ×1） |
| 新增守卫子集（8 个文件） | ✅ 25 passed / 8 xfailed（xfail 全部带 `slice=1` 的 reason，无一是"因为失败所以红"） |
| **承重墙守卫子集**（14 个文件） | ✅ **198 passed** —— 合规层 3 条 + ActionBus 5 条 + 任务状态机/审批 2 条 + 检索权限 2 条 + state 键声明 + 图缓存。四条承重墙**一行未动**，全绿 |
| 前端数字真相守卫 | ✅ `frontend/tests/numberTruth.test.tsx` 17 passed；后端 `test_readme_frontend_truth_guard.py` 7 passed |
| `make test-safe`（4 进程全量） | ✅ **全绿**：收集 3890 条 = **3877 passed** / 5 skipped / 8 xfailed / **0 failed**（1282.9s + 27.0s + 9.7s + 25.9s）。8 个 xfailed 全部是切片 1 待转绿的新守卫，无一是意外 xfail。日志留档 `docs/baseline/slice0-testsafe-20261205.log` |
| `scan_secrets.py` | ✅ exit 0 |
| `measure_slice0_baseline.py --check` | ✅ 不过期（**切片 0 当时的结论**）。⚠️ 2026-12-07（切片 4 · 4-4a）脚本已退役 ⇒ 该项**不可再跑**；基线表转为冻结快照 |
| `probe_slice0_red_guards.py` | ✅ 红因证据齐 |
| `probe_fake_llm_scripting.py` | ✅ exit 0（核心形态可表达） |
| e2e 离线档（`tests_e2e -m e2e --offline-llm`） | ✅ **48 passed**（128.78s）—— 真实 uvicorn 子进程 + 假 LLM |

## 4. 假 LLM 剧本能力核实结论（切片 0.10）

**问题**：切片 1 的离线 E2E 档全靠假 LLM 驱动。它能不能表达「一次 `knowledge_search` → 收尾作答」？

**结论：能，且不需要扩展假 LLM。**

| 形态 | 机制 | 实测 |
|---|---|---|
| 一次 `knowledge_search` → 收尾作答 | 「工具名匹配」出 tool_call + `_already_called` 检测到历史里已有该调用 ⇒ 回落纯文本 | ✅ 两轮都符合预期，收尾正文非空 |
| 连着调两个工具（`knowledge_search` → `graph_query`） | `advance_when_called=True` 让剧本**继续往后找**而不是就此收尾 | ✅ 第二个工具被正确命中 |

**但有一个缺口**：`DEFAULT_SCRIPTS` 现有的工具名是
`IntentResult` / `ask_knowledge` / `ask_troubleshoot` / `mcp_finance_server_*`，
**没有**切片 1 的 5 个内核工具名 ⇒ 见 §2 前置项 1。

探针：`backend/scripts/dev/probe_fake_llm_scripting.py`（只读，不启动服务）。

## 5. 全量测试结果

`backend/scripts/dev/run_tests_safe.ps1`（4 进程分片）：

| 分片 | 结果 | 耗时 |
|---|---|---|
| core（`tests/` 去掉 learn 与 evaluation） | 3547 passed / 5 skipped / 8 xfailed | 1282.90s |
| evaluation | 111 passed | 27.01s |
| learn12 | 51 passed | 9.74s |
| learn345 | 168 passed | 25.85s |
| **合计** | 收集 **3890** 条 = **3877 passed** / 5 skipped / 8 xfailed / **0 failed** | ≈ 22.5 分钟 |

- 「3547 + 111 + 51 + 168 = 3877」是**通过数**；加上 5 skipped 与 8 xfailed 才是**收集数 3890**
  —— 两者差 13 条，正好是 `docs/test-counts.json` 在验收收尾时二次刷新的那 13 条
  （切片 0 新增的 6 个守卫文件带来的用例）。**别把通过数当收集数**。

- 8 个 xfailed 全部是切片 0 新写的、**等切片 1 转绿**的守卫
  （节点数 ≤3 / LLM 预算 / 领域字面量 / 工具结果注入 / 切包隔离 / 包校验 ×2 / T10 凭据实例标识）。
  ⇒ 切片 0 **没有一条意外 xfail**，也没有一条被 skip 掩盖的红。
- 日志留档：`docs/baseline/slice0-testsafe-20261205.log`（避免"跑过了"变成无法复核的口头结论）。

## 6. 人工确认项（代码改完 ≠ 完成）

| # | 事项 | 状态 |
|---|---|---|
| 1 | **凭据吊销/轮换** | ✅ **不需要** —— 4 枚 `sk-…` 经核实是占位符（`sk-your-…-api-key-here` 形式，无数字、无大小写混合，命中项目自己的 `is_placeholder`，仓库扫描器 0 findings） |
| 2 | **WeKnora 的 3 个知识库 UUID 与主机名**是否在供应商后台已撤下 | ⏳ **需人工确认**。模板侧（`backend/.env.example`）已清理；产品默认值侧（`app/config.py`）留到切片 1 随 WeKnora 功能删除一并消失，T10 守卫（`xfail(strict=True)`）盯着 |
| 3 | **切片 1 的 10 条真实模型冒烟**需要本地 Milvus / Neo4j / 模型在位 | ⏳ **需人工确认**。`backend/.env` 已有可用 key（未读取其值）；`start.sh` 负责拉起依赖 |
