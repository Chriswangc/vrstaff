# VRstaff 编排深化与可观测重建 —— 实施与验证报告（批次 5）

> 日期: 2026-10-21 · 范围: 安全层作用域 / 回环归因 / 分层融合(D5) / 评估落盘与 trace 归因 / 扩展源脏数据
> 方法: 全部结论基于本仓库真实代码与**本轮实跑**数据（后端全量 pytest、黄金集 48 条、变异脚本、前端 vitest、ruff）。
> 方案全文: `artifacts/plan.md`（同会话目录）· 架构约定同步落点: `AGENTS.md` 第 7/8 节、`docs/interview/03_langgraph_supervisor_and_hitl.md` §1.6/§1.7

---

## 0. 一句话结论

黄金集合规声明覆盖率 **89.6% → 100%**，CI 门禁的唯一剩余否决项仍是**意图准确率 79.2% < 95%**（**历史遗留**：HEAD 基线 77.1%，本轮高于基线，未引入回归）；后端全量测试 **2471 passed / 5 skipped / 0 failed**；新增 36 条守卫全部**实测能变红**。

---

## 1. 本轮解决的真实缺陷（按根因链，不是按症状）

### 1.1 症状：5 条对外答案没有合规声明

黄金集第三轮复现：`G011 / G033 / G034 / G037 / G038` 五条 `disclaimer_ok=False`。
表面上"合规声明覆盖率偶发掉了 10 个点"，实际是一条四层因果链 —— **每一层单独看都合理**：

| 层 | 现象 | 机制 |
|----|------|------|
| 1 | D2 直连路径**没有 dispatch 记录** | `route_after_intent` 的直连分支绕过 supervisor，不写 `type="dispatch"` |
| 2 | `used_agents` 返回空集 | 该函数只认 dispatch 记录 → "已用 agent" = 空 |
| 3 | supervisor「摘除已用 agent」摘不掉任何工具 | 工具表里 claim_agent 还在 → LLM **重派同一个 agent** |
| 4 | 同一输出键被新答案覆盖 | 第 2 跳写进同一个 key，覆盖第 1 跳 |
| 5 | 安全层用**整轮次标志**判断要不要追加声明 | `safety_checks["disclaimer_added"]` 已是 True → **新答案跳过追加** |
| 6 | fusion 按 `fusion_priority` 选中的正是这条新答案 | → 对外答案**一条声明都没有** |

**关键证据**（复跑 G033 拿到的完整 state）：

```
produce claim_agent → "claim" (hop 1)      ← D2 直连，没有 dispatch 记录
escalation escalate=true (no_citation_with_evidence)
dispatch decision=claim_agent (hop 2)       ← 第二跳又派了同一个 agent
produce claim_agent → "claim" (hop 2)       ← 新答案覆盖同一个键
escalation hop_limit_reached
```

第 5 层是**真正的病灶**：安全层的规则作用域是「**这一轮**」，但回环让一轮里可能出现**多条答案**，而对外只会发出其中一条。

### 1.2 修法（3 处产品改动 + 31 条新守卫）

| # | 改动 | 文件 | 语义变化 |
|---|------|------|---------|
| 修 1 | 安全层 4 条规则改为**逐答案内容幂等** | `app/agents/safety.py` | `if DISCLAIMER not in answer:`（取代 `if not safety_checks.get("disclaimer_added")`）。标志**降级为观测字段**（`chat.py` 的 safety SSE 事件仍在用），不再决定追加 |
| 修 2 | `used_agents` 口径改为「**谁承接过问题**」 | `app/graph/dispatch_log.py` | 同时认 `type="dispatch"`（取 `decision`）与 `type="produce"`（取 `node`），按出现顺序去重 |
| 修 3 | 补齐方案 D5「分层融合 · 补充要点合并」 | `app/agents/fusion.py` | 见 §2 |

> 修 1 选「内容幂等」而不是「换标志位」：内容判定**同时**满足「同一条答案不重复追加声明」与「换了一条答案照常追加」两个方向，一处改动覆盖两个诉求。

### 1.3 顺带修掉的真回归（E9 引入的）

全量测试暴露：**E9（上游空答案不再整层跳过）**顺带把「连续未解决计数」清零了 ——
空答案的真实原因是「检索全空」这类**系统故障**，不是「问题解决了」，
后果是「连续 3 轮未解决 → 转人工」永远攒不起来。

修法（`app/agents/safety.py`）：上游**没有答案**时**不回传** `unresolved_count`
（state 更新按键覆盖，不回传 = 保留上一轮值）；有答案时必须回传。

### 1.4 两条「把旧缺陷当契约」的测试

全量测试同时暴露两条历史测试**守的是缺陷而不是语义**。区分标准：**产品行为是回退还是修正**。

| 测试 | 旧断言（缺陷） | 新断言（语义） |
|------|--------------|--------------|
| `tests/test_state_get_default_trap.py::test_safety_agent_survives_agent_outputs_none` | `safety_checks == {}`（E9 前的整层跳过契约） | `disclaimer_added is True` + `unresolved_count not in result` |
| `tests/test_diagnostic_tools.py::test_search_code_tool_handles_missing_repo_gracefully` | 返回 `json.dumps([])`（E8 前的伪装契约） | 含 `[ERROR]` 与「代码搜索失败」 |

另有 2 条守卫在变异验证中暴露**自身漏洞**（守的不是它声称的东西），已修：

| 守卫 | 漏洞 | 修法 |
|------|------|------|
| `tests/agents/test_safety_empty_answer_degradation.py::test_fallback_answer_is_produced` | 断言「某个值非空」—— 兜底文案被换成任何非空文本都绿 | 断言兜底正文 `no_result_text("knowledge")` **在答案里** |
| `tests/domain/test_diagnostic_profile_not_empty.py::test_diagnostic_enabled_with_empty_tools_is_rejected_at_load` | 断言 `"diagnostic.tools" in 报错` —— **子集校验**的报错也含这串字 → **恒命中** | 断言 `"diagnostic.tools 为空"` |

---

## 2. 方案 D5「分层融合」补齐（此前完全未实现）

方案 §3.2 第 8 步要求 `answer_fusion` 做**分层**融合：主答案按 `fusion_priority` 零 LLM 选中，
其余产出作为「补充要点」→ **一次小 LLM 合并**（temperature=0.1），失败降级为结构化拼接。
**这一项此前一条代码都没有** —— 而它是回环的**前提**：
回环第二跳由另一个 agent 产出答案，fusion 只取 `fusion_priority` 最靠前的那一条 →
**第二跳的贡献会被整个丢掉**，这一跳白跑（还多花一次 LLM）。

`app/agents/fusion.py` 新增：

- `select_primary` / `output_key_label`（从 profile intents 派生）/ `supplementary_items`（按 fusion_priority 排序）
- `split_notices` —— 把 4 段安全提示 + 转人工提示**原样摘出**
- `merge_answers` —— 一次小 LLM 合并（`MERGE_TEMPERATURE = 0.1`），异常 → 降级
- `structured_merge` —— 降级路径（结构化拼接）
- `DEGRADATION_MERGE_FAILED = "merge_llm_failed"` —— 降级必须被报出
- `AnswerFusionAgent.__call__`：单 agent 产出**逐字不变**（零 LLM）；≥2 个 agent 产出时合并正文后**逐字贴回提示段**

⭐ **最危险的一环：合规声明会被 LLM 改掉。** 合并是改写 —— 它不知道哪几段是「合规声明 / 工单时效 / 转人工提示」，
只会当成普通正文重写。症状极具误导性：`safety_checks.disclaimer_added` 仍然是 True，
但最终答案里一个合规关键词都没有。
处置：**提示段在合并前原样摘出、合并后逐字贴回**。

> 结构性决定：`build_transfer_hint` 的**构造**从 `safety.py` 搬到 `fusion.py`（下游模块）——
> safety 反向 import fusion 会**循环导入**。safety 侧改为 `from app.agents.fusion import build_transfer_hint, select_primary`，
> `app.agents.safety.build_transfer_hint` 仍可导入（兼容旧引用）。

---

## 3. 评估器改造：逐条落盘 + trace 归因

### 3.1 逐条落盘

`app/evaluation/runner.py::save_eval_report` 把每条用例的**原文**写进
`backend/data/eval_reports/eval_qa_<YYYYmmdd_HHMMSS>.json`：
meta（suite / generated_at / total / **model**）、gate、errors、`failing_disclaimer`、`failing_intent`，
以及逐条 cases（question / answer 原文 / expected+predicted_intent / intent_ok / disclaimer_ok+msg /
sensitive_ok+msg / composite / passed）。

**为什么必须逐条落盘**：之前只有聚合数字，"哪几条失败了、失败成什么样"要靠重新跑一遍才能知道 ——
而重跑一次 12 分钟且 LLM 有温度。落盘后**一次跑完即可复盘**，且能逐条做**跨轮对照**（见 §5.3）。

### 3.2 trace 归因

`run_case` 挂 `TraceCallbackHandler(thread_id=...)` + `graph_cfg["callbacks"]`，
配合 `set_trace_context` / `finally: reset_trace_context`。

**实测**：评估窗口内 173 条 llm span → **120 条归到 48 个 run**（每用例 1 个，次数分布 1~5）；
剩余 48 条是 `llm_judge`（L4 判定，发生在**图外** `run_single_evaluation`）——
它本来就不属于「某一次请求」，**保持独立 run 是正确的**。

---

## 4. 扩展源脏数据清理（已自动执行）

`scripts/dev/prune_extensions_dirty_rows.py --apply --disable-suspicious`：
**删除重复行 98 条、禁用残留行 3 条**，`idx_extensions_name` 唯一索引已建立。
清理后 extensions 表 11 行、7 个 enabled（全是合法源：WeKnora 内置 + 6 个 demo MCP server）。

清理前：同名扩展源重复登记 → 每次检索都去调那些**必然失败**的源 → 白白吃连接超时。

---

## 5. 验证结果（全部本轮实跑）

### 5.1 后端全量测试（4 进程分块，规避 Windows 内存崩溃）

```
core        2177 passed, 5 skipped   917.20s   exit=0
evaluation    75 passed                        exit=0
learn12       51 passed                6.79s   exit=0
learn345     168 passed               24.74s   exit=0
────────────────────────────────────────────────────
合计        2471 passed, 5 skipped,  0 failed
```

上一轮遗留的 3 条失败（E9 计数 / `test_state_get_default_trap` / `test_diagnostic_tools`）**全部修复**。

### 5.2 黄金集 48 条（清理后数据）

| 指标 | 第 3 轮 | 第 4 轮 | **第 5 轮（清理后）** |
|------|---------|---------|-------------------|
| 合规声明覆盖率 | 89.6% ❌ | 100% ✅ | **100% ✅** |
| 敏感信息脱敏率 | 100% | 100% | **100% ✅** |
| 意图准确率 | 79.2% | 79.2% | **79.2%**（门禁 95%，历史不达标） |
| 综合平均分 | 0.6513 | 0.6937 | **0.6885** |
| `errors` | — | [] | **[]** |
| `failing_disclaimer` | 5 条 | [] | **[]** |

归档：`backend/data/eval_reports/eval_qa_20261021_080724.json`（model=`minimax/MiniMax-M3`）

**逐条跨轮对照（第 4 轮 → 第 5 轮）**：
`disclaimer_ok` **零变化**、**零回归**；`sensitive_ok` **零变化**；`predicted_intent` **零变化**
（意图失败仍是同样 10 条：`G004 G010 G012 G013 G016 G017 G020 G032 G037 G040`）。
综合分 0.6937 → 0.6885 属 **LLM 温度噪声** —— 三项硬指标（声明 / 脱敏 / 意图）完全相同。

### 5.3 评估耗时（实测五轮，纠正一个错误判断）

| 轮次 | 起止 | 墙钟 |
|------|------|------|
| 1 | 05:41:31 → 05:53:47 | 12.3 min |
| 2 | 06:00:35 → 06:12:51 | 12.3 min |
| 3 | 06:21:22 → 06:33:11 | 11.8 min |
| 4 | 06:59:45 → 07:12:45 | 13.0 min |
| **5（清理后）** | **07:54:47 → 08:07:24** | **12.6 min** |

⚠️ **纠正**：此前"分层融合让单轮从 11 分钟涨到 45 分钟"的判断是**读数错误**。
五轮实测 **11.8–13.0 分钟**，与改动前**持平** —— 额外的合并 LLM 调用**没有带来可测的墙钟回归**。
（融合只对 ≥2 个 agent 产出时才调一次合并，多数用例不触发。）

### 5.4 其他验证

| 项 | 结果 |
|----|------|
| 多跳编排套件 | `python -m app.evaluation.runner --suite multihop` → **6/6 通过**，最大轮数=1，门禁通过 |
| 前端测试 | `npm --prefix frontend run test` → **36 文件 / 323 测试全绿** |
| ruff | `ruff check app tests scripts` → **All checks passed!** |
| 变异脚本 | `verify_e2e_catches_regressions.py` → **41 条行为变异**，新增 10 条全部正确变红 |
| 文档守卫 | `pytest tests/docs` → 16 passed（AGENTS.md 改动后仍绿） |

---

## 6. 新增守卫（36 条，**全部实测能变红**）

| 文件 | 条数 | 守什么 |
|------|------|--------|
| `tests/agents/test_safety_rules_per_answer.py` | 10 | 第 2 跳新答案必须带声明 / fusion 选中的那条必须带声明 / 同答案不重复追加 / 规则只作用于 fusion 选中的答案 / claim 工单时效 / 保密提示 / 转人工提示（两条触发分支各一条）+ 4 条结构守卫（源码里必须出现 `DISCLAIMER not in answer` 等判定） |
| `tests/graph/test_used_agents_counts_producers.py` | 6 | produce 计入 / escalation 不计入 / 去重 / **端到端**：直连后第二跳工具表真的摘掉了 claim_agent |
| `tests/agents/test_fusion_supplementary_merge.py` | 15 | 单 agent 逐字不变且零 LLM / 合并只调一次 LLM / temperature=0.1 / 主答案按 fusion_priority / 补充要点顺序确定 / 失败降级结构化拼接 / 失败标降级 / 不丢上游降级记录 / `split_notices` 摘出与贴回 / **合并后声明必须还在**（模拟 LLM 抹掉声明）/ 纯函数层 |
| `tests/observability/test_trace_run_attribution.py` | 5 | trace 按 run 归因 |

**变异脚本新增 10 条**（全部实测能变红）：4 条把安全层规则改回整轮次标志、
1 条 `used_agents` 不计生产者、2 条融合不贴回提示段 / 丢弃补充要点、
1 条融合失败不标降级、1 条空答案时结算连续未解决计数。

---

## 7. 需要人工决策 / 人工操作（**本轮不自动执行**）

### 7.1 意图准确率 79.2% < 95%（CI 门禁唯一否决项，**历史遗留**）

> ⭐ **本节已被后续修复，此处的诊断是错的 —— 见
> [intent-boundary-alignment-2026-10-21.md](./intent-boundary-alignment-2026-10-21.md)。**
> 下面写的"候选修法：收窄 `intent_boundary_section` 措辞"**实测无效**：
> 只改那一节，5 条一条没修好，反而 break 2 条。真正的病灶是**同一口径散在三处**，
> 且 profile 偏离了 `specs/agents-spec.md` 这份 SDD 规约。

- **不是本轮引入的**：HEAD 实测基线 **77.1%**，本轮 **79.2%** 反而更高。
- **失败分布**（10 条）：8 条是「expected = business/troubleshoot/claim，但 predicted = knowledge」，
  另 2 条是 knowledge→business、knowledge→general。
  ⚠️ **"分类向 knowledge 塌缩"这个描述是错的**：LLM 是**忠实执行了 profile 里写的边界规则**，
  而那条规则本身与规约相反。
- **候选修法**（❌ **实测无效，别照做**）：收窄 profile 的 `intent_boundary_section` 措辞。
  ⚠️ 方案 §9 未决第 6 条明确要求：**`profile.diagnostic.system_prompt` 与 `RoleSpec.criteria` /
  `prompt_description_line` 的双份措辞保持现状、不统一**（"刻意不同措辞、意图准确率对它敏感"）。
  → **需人工决策**：改不改、怎么改，以及是否接受随之而来的基线变动。
  → **后续已决策并落地**：三处口径按 SDD 规约一起改，门禁**首次通过**（意图 97.6%）。

### 7.2 WeKnora 三个知识库不可达

`[weknora] 全部 3 个知识库均检索失败, WeKnora 路已完全降级` ——
`ConnectError: [Errno 11001] getaddrinfo failed`（DNS 解析失败）。
清理脏数据后扩展源路不再报错，但 **WeKnora 本身需要网络 / 配置侧修复**（非代码问题）。

### 7.3 LLM 单价未配置

成本面板显示「未配置单价」而非 ¥0.00（**"没配价"与"真没花钱"在数据上一样**，必须区分）。
真实单价需用户在 `backend/.env` 填入两项单价。

### 7.4 磁盘清理（**禁止自动执行**）

- `models/`（6.4GB）与根目录 `data/*.db` 残留 —— 需人工确认后手删。
- `D:/vrstaff-data` 旧副本（约 18GB）—— **等新盘就位后删**。
  ⚠️ `D:` 是 USB 3.0 外接盘（每 16 秒复位一次），**本方案全程未触碰**。

### 7.5 方案内明确推迟（本轮不做）

| # | 项 | 状态 |
|---|-----|------|
| P9 | RRF 去重键用 id 取代内容前 100 字符 | 与本轮正交，**不做** |
| P3 | 外部源权限收敛 / 多租户 | **有意不做**（多租户生产前的硬前置） |
| E3 | 诊断文案完整搬进 profile | 降级为「删字段 + loader 校验」 |
| 交叉验证强制化 | 本轮只做**标注**（单源角标），不做"单源即拒答" | 会造成大量退化 |

### 7.6 已知遗留（本轮未修，不阻断 CI）

- **node span 计数被放大**：`TraceCallbackHandler.on_chain_start` 对每个带 `langgraph_node` 的
  嵌套 chain 都写一条 span（生产库同一节点一行内出现多次，如 `intent_recognition` ×11）。
  这解释了旧的"691 node span 配 1 llm span"结论，也使按 run 聚合的节点计数偏高。
- **变异脚本报告 2 个守卫未进清单**：`tests/test_admin_user_update_semantics.py`、
  `tests/test_driver_api_contract.py` —— 既有缺口，本轮未涉及。
  > ⭐ **2026-10-23 更正**：这一条**已闭环** —— 同日 13:56 的 `bcb78a1`（7-E）把两个守卫
  > 各自配了一条**破坏产品行为**的变异并登记进清单；**当前零个守卫未登记**。
  > 引用"未登记清单"前必须**当场核一次**（完整跑一轮的日志里没有那一段）。

---

## 8. 文档同步

| 文件 | 变更 |
|------|------|
| `AGENTS.md` §7 | 「安全层规则的作用域：**逐答案**，不是**逐轮次**」—— 含四层根因链与实测数字 |
| `AGENTS.md` §8 | 「评估结果**逐条落盘** + trace 归因」 |
| `docs/interview/03_langgraph_supervisor_and_hitl.md` §1.6 | 「回环带来的作用域陷阱」 |
| `docs/interview/03_langgraph_supervisor_and_hitl.md` §1.7 | 「分层融合」 |

---

## 9. 复现命令（Windows，本机无 make）

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONPATH='C:\codePlace\VRstaff\backend'
$B='C:\codePlace\VRstaff\backend'

# 后端全量（4 进程分块；pytest 日志 $env:TEMP\vrstaff_testsafe.txt）
& "$B\scripts\dev\run_tests_safe.ps1"

# 黄金集 48 条（~13 min）
& "$B\.venv\Scripts\python.exe" -m app.evaluation.runner

# 多跳套件（秒级）
& "$B\.venv\Scripts\python.exe" -m app.evaluation.runner --suite multihop

# 变异验证（~45 min，41 条行为变异）
& "$B\.venv\Scripts\python.exe" "$B\scripts\dev\verify_e2e_catches_regressions.py"

# ruff / 前端
& "$B\.venv\Scripts\python.exe" -m ruff check "$B\app" "$B\tests" "$B\scripts"
npm --prefix C:\codePlace\VRstaff\frontend run test
```
