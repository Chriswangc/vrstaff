# 权限链修复 — 共享理解（**已实施**）

> 状态：已实施并验证（2026-09-30）。租户形态经维护者确认为**单租户**，P0 按白名单钉死方案落地。
> 来源：`improve-codebase-architecture` 候选 A → `grilling` 七轮决策。
> 正式决定见 [ADR-0001](0001-retrieval-scope-must-be-explicit.md) 与 [ADR-0002](0002-diagnostic-tools-must-not-be-model-controlled.md)；本文保留决策过程与"为什么"，ADR 是结论。

---

## 1. 一句话

一条权限链上有三个洞，分属三个不同的严重度等级。修它们的同时把"漏传参数就会静默放宽"这个**缺陷类别**消掉，并把不变量写成可执行检查。

---

## 2. 三个洞（按严重度）

### P0 — `repo_path` 任意文件读（最高，与检索无关）

`read_file_tool` 校验了 `file_path`（拒绝绝对路径与 `..`），但 `repo_path` 本身就是 LLM 提供的参数，**从未校验**：

- `utils/code_search.py:55-60` — `repo_root = Path(repo_path)` 只做存在性检查
- `code_search.py:270` — 随后从该 root 读取文件

工具调用 `repo_path="C:\Users\<user>\.aws"` + `file_path="credentials"` 可通过全部检查。
`search_code_tool` 有同样问题。`diagnostic_tools.py` 只 import `json/re/langchain_core.tools/app.utils.code_search` —— **完全没 import 任何权限模块**。

**这条不需要绕过任何文档权限就能触发，因此不在候选 A 的范围内。**

### P1 — 检索范围可被静默放宽

**P1a（覆盖面更广）**：`permitted_set` 只出现在 `graph_rag.py:226-370`。WeKnora（`:337`）与扩展源（`:414-447`）**在任何状态下都不参考它** —— 包括一次权限完全正确的 chat 调用。`config.py:151` 默认 `WEKNORA_ENABLED=True`，指向真实外部 KB。

**P1b（触发条件更窄）**：`diagnostic_tools.py:96` 不传 `permitted_doc_ids` → 默认 `None` = 不过滤。

后果比最初判断的更严重 —— **不是进 prompt，是直接进用户可见答案**：

```
diagnostic.py:110-114   kb_result = self._search_kb_first(user_message)
                        if kb_result and "[KB_EMPTY]" not in kb_result:
                            return f"## 知识库匹配\n\n{kb_result}"   ← 逐字拼接，无 LLM
```

`diagnostic_tools.py:101-105` 取 `item["content"][:300]`，经 `answer_fusion` 直达 SSE。`safety.py` 是规则引擎，只脱敏手机号/身份证/银行卡，**不处理文档正文**。

### P2 — 种子 FAQ 在 `[]` 下存活

`graph_rag.py:233-237` 仅在 `source_tag == "doc"` 时过滤；`seed_data.py:245-250` 写 faqs 元数据只有 `{question, category, tags, priority}` —— **无 `doc_id` / `security_level` / `is_public`**。

所以 faqs 在零权限下存活是**代码显式豁免的结果，不是"已声明为公开"**。§8.1 说 `[]` = 过滤全部，这句话今天已经是假的。

---

## 3. 七轮决策

| # | 决策 | 结论 |
|---|---|---|
| Q1 | 范围划到多大 | **两个检索洞一起修**，一个改动；内部按 P1a → P1b 排序（外部路径影响面更广且更易修，中途停下也该先落它） |
| Q2 | 是否保留"无限制"层 | **不保留**。每次检索都必须带 scope，无例外 |
| Q3 | 守卫测试 | **仓库级 AST 遍历 + 每条路径的过滤行为测试**（两者覆盖两种不同失败模式） |
| Q4 | 文档 | **更正 §8.1 + 新建 `CONTEXT.md` + ADR**（ADR 记两条独立不变量） |
| Q5 | `repo_path` 归哪 | **P0 单独一个改动，先做**。不同严重度等级，不混进重构 |
| Q6 | 种子 FAQ | **声明为公开**：`is_public: true` 写进元数据，保留豁免，写进 §8.1 |
| Q7 | scope 注入方式 | **`InjectedState`（工具侧）+ 显式 scope 参数经 `DiagnosticAgent.run()`（管线侧）** |

### Q2 与 Q7 的实测依据

`bind_tools` 在 langchain 1.4.2 **无 partial 支持**（`kwargs` 进模型不进工具参数）。
已实测两条可行机制：

- `functools.partial` 闭包 + 只暴露模型可填字段的 `args_schema` → 模型可见 schema 仅 `['query']`；**未知键被静默丢弃，闭包值胜出**，模型看不到也改不了 scope。
- `InjectedState` / `InjectedToolArg` 在 `langgraph.prebuilt` / `langchain_core.tools` 均可用，**当前 `app/` 完全没用过**。

** HITL 约束**：`chat.py:502-503` 用 `Command(resume=message)`，**不重新提供 scope**，scope 来自 checkpoint。所以工具必须能从图状态读 scope，纯靠调用时传参会在恢复轮失效 —— 这是选 `InjectedState` 的原因。

**能力核实**：supervisor 可注入（`supervisor.py:204` 的 `bind_tools` 位于 `SupervisorAgent.__call__(self, state)` 内，`:166`，`state` 在作用域内）；诊断路径今天不能（`troubleshoot.py:137` 只传 message，`create_react_agent` 缓存了无 state 的 agent，`diagnostic.py:77,88`）。

---

## 4. 实施顺序

| 序 | 内容 | 依赖 |
|---|---|---|
| 1 | **P0** `repo_path` 收敛到 `settings.CODE_REPO_PATH` | 需先定多租户问题（见 §6） |
| 2 | **P1a** WeKnora + 扩展源在 scope 存在时纳入过滤 | — |
| 3 | **P1b** `hybrid_retrieve` / `grounded_retrieve` 的 scope 改为必填；scope 经 `troubleshoot.py:111-139` → `DiagnosticAgent` → `InjectedState` 进入工具 | 依赖 1 完成（同一工具层） |
| 4 | **P2** 种子 FAQ 写 `is_public: true` | — |
| 5 | **测试** 两个（见 §5） | 依赖 3 |
| 6 | **文档** §8.1 更正 / `CONTEXT.md` / ADR | — |

**影响面已核实**：省略 scope 的调用点全仓仅 2 处 —— `diagnostic_tools.py:96` 与文档化的 `registry.py:57`。4 个业务 agent 干净（`knowledge.py:102` / `business.py:60` / `claim.py:58` / `troubleshoot.py:74`）。改签名只碰 2 个文件。

---

## 5. 两个测试

**测试 1 — 调用点守卫**（覆盖"漏传"这一类）
遍历 `app/**`（排除 `learn/`）AST，找出所有 `hybrid_retrieve` / `grounded_retrieve` 调用，任一未带 scope 参数即失败。

**测试 2 — 每条路径的过滤行为**（覆盖 WeKnora 这一类，这是更大的洞且从未被任何现有测试捕获）
当 scope 存在时，断言五条召回路径没有一条绕过 `permitted_set`。

**为什么现有测试没抓到**：`test_permissions_semantics.py:30-35` 只参数化 4 个业务 agent 模块，无法发现不在列表里的调用点；`test_diagnostic_memory_integration.py:84-101` 把 `hybrid_retrieve` 整体 mock 掉（`:88-93`），对集合接线零断言。`tests/test_diagnostic*.py` 中 `permitted_doc_ids` 零命中。

---

## 6. 需要你决策 / 需要人工操作的部分

**代码改完也验证不了的**：

1. **WeKnora 泄露是否真在生产复现** —— 需要真实凭据跑一次会话。我是读码确认"不参考 `permitted_set`"，没有对着 `kb.kedongnet.com` 实跑。这是我唯一没验证的关键断言。
2. **`CODE_REPO_PATH` 是单租户还是多租户** —— 我无法从仓库判断。若单租户，正确修法是白名单钉到 `settings.CODE_REPO_PATH`；若多租户，这不只是代码问题，是部署隔离问题。**P0 在你回答这个之前不该动。**
3. **P2 的产品判断** —— 种子 FAQ 是否永远对所有人公开？若将来要塞团队专属内容，Q6(a) 就是错的、该走 (b)。

**已排除的担忧**（不需要行动，记录以免重复排查）：

- **泄露不是跨用户的**。`diagnostic_memory` 集合**无任何生产读方** —— `hybrid_retrieve` 只遍历 `(("faqs","vector"), ("documents","doc"))`（`graph_rag.py:231`），BM25 重建也只读这两者（`ingest.py:297-302`）。全仓 grep 确认无 reader。
- **但有潜在风险要记一笔**：`diagnostic_memory` 写入时无 `user_id`/`team_id`，Neo4j Document 节点也缺 `ingest.py:634-649` 写的权限属性；`retrieval_filter.py:151-154` 规则 3 让**没有 `source_doc_ids` 的节点恒可见**。今天没人读，所以无害；一旦有人加 reader 就变成越权。

---

## 7. 两条要写进 ADR 的独立不变量

§8.1 目前把这两件事混成一条，这是 WeKnora 从来没进过测试范围的原因：

1. **每个调用点都必须传 scope**（防止静默放宽）
2. **每条召回路径都必须读 scope**（防止传了但没用）

只守 1 漏掉 WeKnora；只守 2 漏掉诊断工具。测试 1 和测试 2 分别对应。

---

## 8. 文档更正清单

- **AGENTS.md §8.1** — 表格"唯一合法来源 = registry.py"今天是错的；`[]` = "过滤全部"今天也是错的（种子 FAQ 豁免）。两条都要改。
- **AGENTS.md §14.1** — WeKnora 是"写进去了不等于读得出来"之外的变种：链路每步都成功，而其中两路**从未查过**过滤器。适合并入该节。
- **新建 `CONTEXT.md`** — 含"检索范围"术语（前后端共用一个名字）。
- **新建 `docs/adr/`** — 记录 §7 两条不变量 + 为何删除宽松缺省。

---

## 9. 实施结果

| 项 | 状态 | 落点 |
|---|---|---|
| P0 `repo_path` | ✅ 已修 | `diagnostic_tools.py` 两工具不再接受 `repo_path`；`code_search.read_file_lines` 修掉"校验后丢弃返回值"（原本校验 resolve 后的路径、读取时重新拼未解析路径，symlink 场景下两者不是同一文件） |
| P1a 召回路径 | ✅ 已声明 | `graph_rag.RECALL_SCOPE_POLICY`（每路 `scoped`/`exempt` + 理由）、`FAQ_SCOPE_POLICY`、返回值 `scope_exempt_paths` |
| P1b 调用点 | ✅ 已收紧 | `hybrid_retrieve`/`grounded_retrieve` 的 `permitted_doc_ids` 改 keyword-only 必填；诊断工具经 `build_diagnostic_tools(scope)` 闭包注入 |
| P2 种子 FAQ | ✅ 已声明 | `seed_data.py` 写 `is_public: True` / `security_level: "public"` |
| 测试 | ✅ 新增 | `tests/test_recall_scope_policy.py`（16 条） |
| 文档 | ✅ | AGENTS.md §8.1 / §8.1.1 / §8.1.2 / §14.1.1、`CONTEXT.md`、ADR-0001/0002 |

**实施中发现的、与计划不同的两件事**：

1. `StructuredTool` 只传 `coroutine=` 时**同步 `invoke()` 会抛 `NotImplementedError`**，
   而 `DiagnosticAgent._search_kb_first` 正是同步调用 —— KB 快速通道会直接崩。
   是新写的测试抓到的。已改为传 `func=`（同步实现，ReAct 的 ToolNode 同样能调）。
2. `troubleshoot.py` 现在带参构造 `DiagnosticAgent`，把一处测试替身
   （`lambda: mock_diag`）打成了 `TypeError`，又被 `except Exception` 吞成
   "诊断模式启动失败" —— 表现为"`run()` 从未被调用"，归因极难。
   已修替身，并补 `test_diagnosis_scope_is_forwarded_to_the_agent`：
   替身能接受新参数**不等于**生产真的传了，这条必须显式断言。
