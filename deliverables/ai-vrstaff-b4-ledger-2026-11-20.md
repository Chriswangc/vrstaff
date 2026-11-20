# VRstaff B-04 交付报告 · 「没做 / 有意不做」记账 + 规约↔实现对账

> 交付人：AI 应用工程师　派单人：技术总监　日期：2026-11-20
> 分支：`ai/b4-ledger-2026-11-20`（从 `release/vrstaff-v2-2026-11-19` @ `f7bf1bb` 开，未合并任何分支）
> 本批**不改后端运行行为**：未动 `backend/app/**` 代码路径、未动接口、未动开关默认值、未引入新依赖。

---

## 0. 结论

1. **B-04-a**：新增 `docs/interview/07_super_agent_alignment_status.md` —— 「Super-agent 对齐现状」逐条对账表：
   DeepSeek 机制 → 本项目映射 → 状态（已实现 / 有意不做 / 未做），**每条带 file:line**。
   映射表 10 行：**已实现 7 · 有意不做 3 · 未做 0**；另 4 条 Non-goal 全部有意不做。
2. **B-04-b**：官方原文**未取得**，声明已写进新文档 §0 与规约 §10。
3. **B-04-c**：规约两处偏差**以实现为准**改正（改规约，不改实现），理由记在规约 §10；
   PRD 里的旧行号已漂移，漂移后的真实行号列在本文 §4。
4. 另发现**第三处规约↔实现漂移**（§8 守卫清单的测试文件路径不存在），**本批未改**，列入待裁定。

---

## 1. 改了什么

| # | 文件 | 动作 | 行数 |
|---|---|---|---|
| 1 | `specs/super-agent-alignment-spec.md` | 改（两处偏差 + 追加 §10 对账记录） | +32 / -3 |
| 2 | `docs/interview/07_super_agent_alignment_status.md` | **新增**（对账表 + 锚点 JSON 真相源） | +194 |
| 3 | `deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py` | **新增**（锚点自检脚本，纯静态、不跑 pytest） | +90 |
| 4 | `deliverables/ai-vrstaff-b4-ledger-2026-11-20.md` | **新增**（本报告） | +303 |
| 5 | `README.md` | 改（面试备战表加 1 行索引） | +1 |
| 6 | `docs/interview/README.md` | 改（配套文档列表加 07） | +1 |

`git diff --cached --stat`（提交前实测）：

```
 README.md                                          |   1 +
 ...ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py |  90 ++++++
 deliverables/ai-vrstaff-b4-ledger-2026-11-20.md    | 303 +++++++++++++++++++++
 docs/interview/07_super_agent_alignment_status.md  | 194 +++++++++++++
 docs/interview/README.md                           |   1 +
 specs/super-agent-alignment-spec.md                |  32 ++-
 6 files changed, 618 insertions(+), 3 deletions(-)
```

⇒ `backend/` 下**零改动**，`frontend/` 下**零改动**，无依赖文件改动。

### 1.1 规约的两处修正（`specs/super-agent-alignment-spec.md`）

**① 端点名**（§4，第 75 行）：

```diff
-  （`api/tasks.py::hook_endpoint`）验签后同步预筛，结果落箱，**立即 202 返回**
+  （`api/tasks.py::trigger_hook`，**实现为准**）验签后同步预筛，结果落箱，**立即 202 返回**
```

**② secret 存储位置**（§4，第 77-78 行）：

```diff
- - **验签**：HMAC-SHA256，`X-Signature` 头；secret 按 source 存
-   `extensions.config["env"]["TRIGGER_SECRET_{SOURCE}"]`。
+ - **验签**：HMAC-SHA256，`X-Signature` 头；secret 按 source 存**环境变量**
+   `TRIGGER_SECRET_{SOURCE}`（读 `os.environ`，**实现为准**）。
```

**③ 追加 §10「规约 ↔ 实现对账（2026-11-20）」**（文件末尾，第 143-167 行）——
记录两处偏差的对照表、**"以实现为准"的三条理由**、以及第三处漂移（待裁定）。

> 改法上的一个刻意选择：两处修正**行数中性**（未增删行），
> 所以 §1 映射表仍在 `:15-29`、§7 仍在 `:113-114` ——
> `deliverables/be-vrstaff-b3-funnel-2026-11-19.md:410` 里那个指向
> `specs/super-agent-alignment-spec.md:114` 的引用**仍然有效**，不必去改别人的交付物。

---

## 2. 怎么验证（命令 + 实测输出）

### 2.1 锚点自检：逐条核对对账表里的 `file:line`

```bash
cd C:\codePlace\VRstaff\.wtb4ai
python deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py
```

实测输出（尾段，完整 56 行全部 `OK`）：

```
OK  [Router] backend/app/graph/supervisor.py:392
OK  [Router] backend/app/main.py:394
...
OK  [守卫] backend/tests/tasks/test_autonomy_endpoint.py:5
OK  [守卫] frontend/tests/autonomyPanel.test.tsx:4
------------------------------------------------------------
锚点核对: 56/56 命中
全部命中 —— 对账表与代码一致
```

退出码 `0`。任一条失真 ⇒ 脚本红、退出码非 0（脚本自带"锚点块缺失即报错"的反向自检，
不会退化成永远绿）。

### 2.2 「有意不做」两条的缺席证据（命中 0 才算成立）

```bash
rg -in "slack|wechat|weixin|dingtalk|feishu|lark|smtp|github|gitlab|jenkins" backend/app/api backend/app/tasks
# 实测：无输出，退出码 1（无命中）⇒ 除通用 webhook 外没有任何 IM/邮件/GitHub 接入面

rg -in "tenant" backend/app --glob '!**/learn/**'
# 实测：无输出，退出码 1（无命中）⇒ 无多租户模型
```

### 2.3 两处偏差的真实行号（漂移后）

```bash
rg -n "os\.environ|TRIGGER_SECRET" backend/app/tasks/trigger_filter.py
# 50:    """source 对应的 HMAC secret。约定: 环境变量 TRIGGER_SECRET_{SOURCE 大写}。
# 55:    return os.environ.get(f"TRIGGER_SECRET_{source.upper()}")

rg -n "trigger_hook|hook_endpoint" backend/app/api/tasks.py
# 409:async def trigger_hook(
```

全仓 `hook_endpoint` 检索：

```bash
rg -n "hook_endpoint" .
# 仅 1 处命中：.\specs\super-agent-alignment-spec.md:75   ← 本批已改正
```

⇒ 改正后，`hook_endpoint` 在代码里**零命中**（规约里那一处也已被替换）。

### 2.4 规约行号未漂移的证明

```bash
python - <<'PY'
import pathlib
p = pathlib.Path("specs/super-agent-alignment-spec.md")
lines = p.read_text(encoding="utf-8").splitlines()
print("total lines:", len(lines))
print("L15 is mapping-table header:", lines[14].startswith("| "))
print("L29 ends with period:", lines[28].rstrip().endswith("\u3002"))
print("L75 has trigger_hook:", "trigger_hook" in lines[74])
print("L78 has os.environ:", "os.environ" in lines[77])
print("L143 is section 10 heading:", lines[142].startswith("## 10."))
print("L114 still about trigger funnel:", "prefilter_passed" in lines[113])
PY
```

实测输出：

```
total lines: 167
L15 is mapping-table header: True
L29 ends with period: True
L75 has trigger_hook: True
L78 has os.environ: True
L143 is section 10 heading: True
L114 still about trigger funnel: True
```

⇒ 映射表仍在 `:15-29`、§10 起于 `:143`、`:114` 那行内容未变（B3 报告的引用仍有效）。

### 2.5 官方原文查证（复现派单结论，含边界）

抓取 `https://api-docs.deepseek.com/`（以及 `/guides/`、`/quick_start/`、`/harness/` 三个路径），
返回的导航目录实测为：

```
Quick Start / API Guides / API Reference / News / Change Log / Models & Pricing /
Token & Token Usage / Rate Limit & Isolation / Error Codes / Agent Integrations
  └ DeepSeek Harness · Claude Code · Codex · OpenCode · OpenClaw · Hermes ·
    Reasonix · WorkBuddy/CodeBuddy · Qoder · Contribute Your Agent Integrations
```

⇒ **目录与首页都没有《Super-agent 设计探索》条目**，与派单 B-04-b 的结论一致。
`https://harness.deepseek.com/` 返回 **404**。

⚠️ **本次复核的边界（如实登记）**：该文档站是前端路由的 SPA，四个路径返回同一页内容，
**无法枚举子页面清单**；本环境的网页搜索工具返回 `Web search cancelled`，
未能用搜索交叉验证 ⇒ 结论只能写成"目录与首页未见该条目"，
**不能**写成"该文不存在"。

### 2.6 本批**未跑**的验证（及原因）

- **未跑 pytest 全量 / Playwright 全量** —— 派单资源纪律明确禁止，且本机当时正在跑后端全量；
  仓库 README 亦记载「切勿并发跑两个 pytest」。
- **未跑那 6 个守卫文件** —— 同上原因（并发跑 pytest 会互相阻塞）。**因此"守卫能红"本批未重新验证**，
  只验证了守卫文件**存在**且锚点行号指向规约引用（见 §5 未核实清单）。

---

## 3. 逐条状态表（机制 → 映射 → 状态 → file:line）

完整版见 `docs/interview/07_super_agent_alignment_status.md` §1-§2；此处为摘要。

| # | 文章机制 | 本项目对应 | 状态 | file:line | 备注 / 理由 |
|---|---|---|---|---|---|
| 1 | Router（常驻全局协调节点） | supervisor（per-request）+ 巡检循环 | **已实现** | `backend/app/graph/supervisor.py:392`；`backend/app/main.py:394`、`:408`；`backend/app/tasks/patrol.py:53` | 复用巡检当 Router 心跳，不新增进程 |
| 2 | Worker（隔离会话并发执行） | 数字员工（任务域 + 图隔离 thread_id） | **已实现** | `backend/app/tasks/runner.py:300`；`backend/app/agents/deep_employee.py:269`；`backend/app/tasks/queue.py:151` | 已有，不动 |
| 3 | 事件驱动 Trigger + 两级过滤 | webhook + 同步预筛 + 异步 LLM 二筛 | **已实现** | `backend/app/api/tasks.py:408`、`:409`、`:487`；`backend/app/tasks/trigger_filter.py:49`、`:55`、`:58`、`:84`；`backend/app/tasks/trigger_inbox.py:149`、`:295`、`:325`；`backend/app/tasks/runner.py:446` | 开关默认 off |
| 4 | 投机执行 | 受限版（纯函数判据 + READ 白名单） | **已实现** | `backend/app/agents/speculative.py:144`、`:165`、`:362`、`:410`；`backend/app/api/chat.py:1251`；`backend/app/actions/bus.py:373` | 闸在 ActionBus 收口点 |
| 5 | 异步 ReAct Loop | 单趟 runner + 队列 | **有意不做** | `backend/app/tasks/runner.py:303`、`:266` | 理由：现有语义已覆盖，改造收益不抵风险 |
| 6 | Watchdog | 任务看门狗 | **已实现** | `backend/app/tasks/watchdog.py:73`、`:164`、`:234`、`:262`；`backend/app/tasks/runner.py:444` | 开关默认 off |
| 7 | Inline & Spill | 上下文长度预算 | **已实现** | `backend/app/retrieval/context_index.py:88`、`:113`、`:138` | 开关默认 off |
| 8 | 计算与状态及环境分离 | 后端 SQLite / MCP server | **已实现** | `backend/app/tasks/repo.py:57`；`backend/app/retrieval/mcp_client.py:29`、`:48` | 已有，不动 |
| 9 | 多渠道接入（IM/邮件/GitHub） | 仅通用 webhook | **有意不做** | 唯一接入面 `backend/app/api/tasks.py:408`；缺席核验见 §2.2 | 理由：本地 demo 无真实事件源，做出来是假功能 |
| 10 | Worker 直接订阅 Thread | 任务级 webhook + dedup_key | **有意不做** | `backend/app/api/tasks.py:505`；`backend/app/tasks/queue.py:165`；`backend/app/tasks/trigger_inbox.py:373` | 理由：现有 dedup 已够用 |
| NG-1 | 常驻 Router 独立进程 | — | **有意不做** | `backend/app/main.py:394`（全仓只有一个常驻协程） | 复用巡检 |
| NG-2 | LLM 投机判定 | — | **有意不做** | `backend/app/agents/speculative.py:144`（纯函数，无 LLM 调用） | 与「判据纯函数不调 LLM」既有决策相悖 |
| NG-3 | 消息中间件 | — | **有意不做** | `backend/app/graph/state.py:77`（进程内 `add_messages` reducer） | 不引外部 MQ |
| NG-4 | 多租户 | — | **有意不做** | `backend/app/tasks/repo.py:57` 起任务域表无 tenant 列；缺席核验见 §2.2 | 单机 demo 无租户模型 |

**计数**：已实现 7 · 有意不做 3（+4 条 Non-goal）· 未做 0。

⚠️ **四个 `super_agent.*` 开关默认全关**（`backend/app/config.py:341-346`）⇒
"已实现"在默认部署下表现为"代码在、机制关"，不是"在跑"。

---

## 4. 规约 ↔ 实现：两处偏差（以实现为准）+ 漂移后的真实行号

| # | 规约原写 | 实现实际 | 漂移后的真实行号 | 处置 |
|---|---|---|---|---|
| 1 | secret 存 `extensions.config["env"]["TRIGGER_SECRET_{SOURCE}"]` | 读**环境变量** `os.environ` | `backend/app/tasks/trigger_filter.py:55`（`return os.environ.get(f"TRIGGER_SECRET_{source.upper()}")`；同文件 `:52-53` 注释本身就写着「生产可改为从 extensions.config["env"] 读取」） | 规约已改，理由记在 §10 |
| 2 | 端点名 `api/tasks.py::hook_endpoint` | 端点函数名 `trigger_hook`，路由 `POST /tasks/hooks/{source}` | `backend/app/api/tasks.py:409`（函数）、`:408`（路由装饰器） | 规约已改，理由记在 §10 |

**PRD 里记的行号（`:377` / `:49-55`）已漂移** —— B2 / B3 批次改过这两个文件。
上表即漂移后的真实行号。

**第三处漂移（本批未改，待裁定）**：规约 §8 守卫清单写的
`backend/tests/api/test_autonomy_endpoint.py` **在仓库里不存在**，
实际文件是 `backend/tests/tasks/test_autonomy_endpoint.py`。
本批只改派单点名的两处 ⇒ 这一处**未动**（改法：把 §8 表格该行路径改成
`backend/tests/tasks/test_autonomy_endpoint.py`），请技术总监确认后处理。

---

## 5. 未核实清单 + 需要什么才能核实

| 条目 | 现在能说什么 | 需要什么才能核实 |
|---|---|---|
| 6 条守卫的「能红」 | 守卫文件存在、锚点指向规约引用；**本批未跑** | 空闲机器上 `cd backend && pytest tests/tasks/test_watchdog.py tests/tasks/test_trigger_filter.py tests/agents/test_speculative.py tests/retrieval/test_context_budget.py tests/tasks/test_settings_store.py tests/tasks/test_autonomy_endpoint.py -q`（约 1 分钟）。本批未跑：机器上正在跑全量，仓库纪律禁止并发两个 pytest |
| 开关打开后的端到端行为 | 代码路径完整；**未实测** | 起后端 → `PUT /api/settings/super_agent.trigger=true` → 打一发 HMAC 签名 webhook → 看是否 202 且收件箱落 `PENDING_LLM`；需要 `DEEPSEEK_API_KEY`（二筛要真模型） |
| Trigger 二筛判定质量 | 结构化契约在（`{accept, reason}`）；**未评测** | 一份带标准答案的二筛标注集 + 跑 `backend/app/evaluation/`；**目前没有这份集** ⇒ 报"未评测"，不编准确率 |
| 投机任务「永不主动外发」 | 代码里结果只落任务域；**未实测** | 起后端 + 触发一次投机 + 确认无外发通道被调用；需要真模型 |
| 前端「自主运行」面板 | 组件 + 守卫文件都在；**本批未跑 vitest** | `cd frontend && npx vitest run tests/autonomyPanel.test.tsx` |
| 官方原文与二手描述 | **未取得**（本批复核：官网目录与首页无该条目、`harness.deepseek.com` 404；网页搜索工具不可用） | 拿到官方原文后逐条核对机制名与边界；在此之前**以项目内规约为准** |

---

## 6. 影响面

- **运行行为：无。** 本批未动 `backend/app/**`、未动接口、未动开关默认值、未引入新依赖、未改 `requirements.txt`。
- **后端测试：无影响**（只改 markdown + 新增一个 `deliverables/` 下的独立脚本；
  该脚本不被应用导入，不在 `backend/` 内，不参与 `pytest tests/` 收集）。
- **前端测试：无影响**（只加了 1 行 README 表格）。
- **可能被守卫扫到的文档**：
  - `backend/tests/test_readme_frontend_truth_guard.py` 扫根 README —— 新增行不含
    「N 条后端/前端测试」「图(N 节点)」等受管表述，且不含被禁旧值；
  - `backend/tests/test_docs_interview_numbers_guard.py` 扫 `docs/interview/README.md` ——
    新增行不含受管数字表述；
  - `backend/tests/docs/test_docs_match_code.py` 扫 AGENTS.md / LEARN.md / design / glossary —— **未改这些文件**。
- **引用了规约行号的地方**：全仓只有 `deliverables/be-vrstaff-b3-funnel-2026-11-19.md:410`
  引用 `specs/super-agent-alignment-spec.md:114` —— 因本次修正**行数中性**，该引用**仍然有效**，
  未去改别人的交付物。
- **新增文档的可见性**：根 README「面试备战」表 + `docs/interview/README.md` 配套文档列表各加 1 行索引。

---

## 7. 回滚方式

本批只有一个提交，回滚有三种粒度：

```bash
# a) 只回滚整个提交（推荐）
git -C C:\codePlace\VRstaff revert <commit>          # 保留历史

# b) 丢掉这个分支（未合并，不影响任何 release 线）
git -C C:\codePlace\VRstaff branch -D ai/b4-ledger-2026-11-20
git -C C:\codePlace\VRstaff worktree remove C:\codePlace\VRstaff\.wtb4ai

# c) 只回滚规约的两处修正（若只想撤 §10 与 §4 的改动）
git -C C:\codePlace\VRstaff checkout f7bf1bb -- specs/super-agent-alignment-spec.md
```

回滚**不需要**重启任何服务、不需要数据迁移 —— 因为没有一行运行代码被改过。

---

## 8. 已知风险

1. **对账表本身也会腐化** —— 行号是快照。缓解手段：锚点 JSON + 自检脚本（§2.1），
   但**只有有人去跑它**才有意义；建议把
   `python deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py`
   挂进 CI（**本批未做**：挂 CI 会改 CI 配置，超出「不改后端运行行为/不改其它规约文件」的授权范围，等技术总监定）。
2. **第三处漂移仍在规约里**（§8 守卫清单的测试路径）—— 已登记未改，需裁定后处理。
3. **"已实现"≠"在跑"** —— 四个开关默认 off。若有人拿这张表当"功能已上线"的证据，
   会误判；新文档 §3 已把开关现状单列一节，但**口头转述时仍可能丢这一层**。
4. **本批无运行时验证** —— 所有结论来自静态读码 + 守卫文件存在性。
   任何"跑起来是什么样"的说法目前都属未验证（§5 列了需要的条件）。
5. **官方原文未取得** —— 机制名与边界来自项目内规约的二手转述，
   若官方原文对"六件套"的界定不同，本表的分组需要重排（**状态结论本身不受影响**，因为状态判据是"本项目代码里有没有"）。

---

## 9. 红线对照

| 红线 | 自查 |
|---|---|
| 不改后端运行行为（不动 `backend/app/**` 路径 / 接口 / 开关默认值） | ✅ `git diff --stat` 只含 3 个 markdown + 3 个新文件；`backend/` 下零改动 |
| 不引入新依赖 | ✅ 未改 `requirements.txt` / `pyproject.toml`；新脚本只用标准库（`json`/`re`/`pathlib`） |
| 不改 `specs/` 以外的规约文件；AI 规约 v3.1 其它内容保持原样 | ✅ 只改 `specs/super-agent-alignment-spec.md`；该文件里除 §4 两处 + 末尾追加 §10，其余**逐行未动**（行数中性） |
| 每条状态结论有 file:line 佐证；核不到写「未验证」+ 怎么才能核 | ✅ 56 条锚点全部机器核对命中（§2.1）；未核实项集中列在 §5 |
| 不写「应该已实现」「基本对齐」 | ✅ 状态只有三种；每条附证据与理由 |
| 不重写 B-03 规约（`dev-team/ai-vrstaff-superagent-v3-2026-11-19.md`） | ✅ 未触碰该文件；本批是在规约**之上**做对账 |
| 不跑 pytest 全量 / Playwright 全量 | ✅ 未跑任何 pytest / vitest（原因与后果见 §2.6、§5） |
| 提交到 `ai/b4-ledger-2026-11-20`，从 `release/vrstaff-v2-2026-11-19` @ `f7bf1bb` 开，**不合并任何分支** | ✅ 分支从 `f7bf1bb` 开；**未执行任何 merge**；未推送 |
| 回执给 commit 号 | ✅ 见回执（本报告随该提交入库） |

---

## 10. 附：本批提交涉及的文件清单

```
specs/super-agent-alignment-spec.md                      （改：两处偏差 + 新增 §10）
docs/interview/07_super_agent_alignment_status.md        （新增：对账表 + 锚点 JSON）
deliverables/ai-vrstaff-b4-ledger-2026-11-20.md          （新增：本报告）
deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py（新增：锚点自检脚本）
README.md                                                 （改：+1 行索引）
docs/interview/README.md                                  （改：+1 行索引）
```
