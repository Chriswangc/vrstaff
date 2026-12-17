# 切片 1 测试分诊 · 桶 C

> 作业书：`specs/anthropic-alignment-refactor-spec.md`（决策 5/6/9/10/11/38/39/42/48/66/67/68/69/70/71/77/78/79/80/81/82/83）+ `docs/adr/0005..0007`
> 分诊口径：规约决策 70「**守卫随功能同生共死**：删掉的功能连同它的守卫和变异锚点一起删」
> 本桶清单：14 个文件（`tests/domain/` 2 · `tests/agents/` 7 · `tests/tasks/` 2 · `tests/` 3）

**结论速览**：删 7 · 改写 7 · 保留不动 0。桶 C 保留文件 **77 项用例全绿**，ruff 全绿，
5 个变异探针共 **15 处变异全部实测打红**。

---

## 逐文件结论

| 文件 | 处置 | 理由（不变量去留） |
|---|---|---|
| `tests/domain/test_employee_registry.py` | **R1 删** | 守的是「Python 岗位注册表」：`EmployeeSpec` / `build_registry` / `can_handoff` / `find_cycle` / `risk_overrides` 随 `app/domain/**` 整层删除。**E1/E2/E3/E4（id 唯一、转交目标存在、自环、≥3 有向回路）在新架构里仍然成立，但落到了包加载器**（`app/packs/loader.py:252-301`），且已被 `tests/test_pack_loading.py`（`:115-118` 目标不存在/自环、`:153-190` 长度 2 往返合法 / 有向回路被拒）覆盖 ⇒ 不再重复守。E5（只认直接边）、E6（risk_overrides 只能收紧）、E7（未知员工返回 None）、E8（脏 spec 报错）、E9（扫描 profiles 目录）**在新架构里无处可守**（内核没有岗位间转交判定、没有员工级风险覆盖、没有 profiles 目录）⇒ 随功能一起没了。 |
| `tests/domain/test_employee_roster.py` | **R2 改写** | 原文件混两类断言：①「注册表 ↔ 图节点 ↔ 员工实例 ↔ fusion_priority 登记」⇒ **随旧编排删除**（内核 3 节点，没有员工节点 / 员工类 / 融合优先级）；②「名册里的每个岗位都有身份、转交目标存在、handoff 无环」⇒ **仍然成立**，真相源换成**领域包** ⇒ 改指 `app/packs/employees.py` + `app/packs/runtime.py`（P1~P6，见文件头）。 |
| `tests/agents/test_employee_prompt.py` | **R2 改写** | 身份提示的**新家**是 `app/kernel/prompt.py::render_identity`（岗位声明只在包里）⇒ 「prompt 必须逐字带名字/头衔/简介/职责」「不得退回通用人设」「不同岗位的身份不得雷同」仍然成立，改指内核（I1~I5）。**随功能删除**：`is_self_intro` / `render_self_intro`（自述判定与渲染，旧编排专属入口）、`route_after_intent` / `create_initial_state`（旧图路由；内核没有意图识别与员工分支）。**无新家**：「prompt 里必须出现转交对象的人名」——切片 1 不绑定 `transfer_to_employee`，身份段也不渲染 `handoff_to` ⇒ 已列入产品侧缺口清单。 |
| `tests/agents/test_employee_prompt_single_source_guard.py` | **R2 改写** | 旧契约 `TOOL_CALL_CONTRACT` 的新家是 `app/kernel/prompt.py::TOOL_GUIDE`（领域无关的工具指引）⇒ 「同一段工具规则只能有一份出处」「装配后只出现一次」仍然成立，改指内核（G1~G4）。**随功能删除**：旧契约措辞「不许只口头说已经办好了」是否消失（判据属于已删除的旧员工提示模块，由 G1 承担同类职责）、「没有工具时不得出现契约」（内核工具集恒定，不存在无工具分支）。 |
| `tests/agents/test_deep_employee.py` | **R1 删** | 整个 `DeepAgentEmployee`（deepagents 接入）随 `app/agents/deep_employee.py` 删除。D-1（禁 fs/shell 工具）、D-2（无 shell）、D-3（不经 ActionBus 旁路调 MCP）、D-4（不启用 deepagents 自带 HITL）、以及 `_run_turn` 分流与降级路径，**全部指向已删除的模块/类** ⇒ 随功能同生共死。 |
| `tests/agents/test_employee_retrieval_results_guard.py` | **R2 改写** | 「检索结果必须回传，引用溯源不能失效」这条不变量**仍然成立**，只是路径换了：旧家是员工节点（已删），新家是 `app/kernel/graph.py::tools_node`（工具 → `ToolContext.last_search` → state 的 `retrieval_results`）⇒ 改指内核（K1~K4）。原文件里的「与业务 agent 同形（`merged` / `vector_results` / … 键）」一段**随旧检索装配删除**（内核检索结果形状是 `entries`）。 |
| `tests/agents/test_employee_tool_loop_budget_guard.py` | **R1 删** | 守的是 `app/agents/employees.py::_run_tool_loop` 的**墙钟预算护栏**（步数用满不抛异常 / 预算耗尽不再启动新动作 / 在途写动作不被掐断 / 单轮闸掐断挂死模型 / 额度取自 settings 不许在调用点做算术 / 前端码表覆盖降级码）—— 该函数随旧编排删除。新架构的对应不变式是**内核的软刹车**（规约决策 8）：预算触顶 ⇒ **不再给模型绑工具** + 提示里写明「请立即作答」，由 `tests/kernel/test_kernel_tool_loop.py::test_tool_budget_exhaustion_stops_binding_tools` 覆盖 ⇒ 不重复守。 |
| `tests/agents/test_qa_employee_loop_budget_review.py` | **R1 删** | QA 对 deepagents 路径的**效果级**复验（模型一直要工具 / 模型挂死 / 工具挂死 / 工具侧登记的超限在图正常收尾时也要如实降级）—— 全部跑在 `app/agents/deep_employee.py` 上 ⇒ 随功能删除。 |
| `tests/agents/test_qa_employee_tool_loop_budget_guard.py` | **R1 删** | QA 对普通员工 ReAct 循环的效果级复验（预算内核探测、幂等键不变、动作之间查预算）—— 跑在 `app/agents/employees.py` 上 ⇒ 随功能删除。 |
| `tests/tasks/test_handoff.py` | **R1 删** | `app/tasks/handoff.py`（`plan_handoff` / `DEFAULT_MAX_HOPS`）随旧编排删除。H1~H8（目标合法性、跳数上限、审计记录、与注册表判断一致）守的是**运行时岗位转交决策**——新架构里岗位转交工具要到切片 2 才绑定、任务 harness 要到切片 3 ⇒ 该决策核整体随功能删除（不是"改指别处"）。包层的静态校验（自环/目标存在/成环）由 `tests/test_pack_loading.py` 承担。 |
| `tests/tasks/test_display_names.py` | **R2 改写（最小改动）** | N1/N2/N3（用户名两套口径、解析不出来不进映射、actor 三形态）、N4（审批列表带 task_title）、N6（图谱总数口径）、N7（前端文案表覆盖后端取值）**全部仍然成立** ⇒ 保留。只把 N3 里员工名册的取名来源从 `app/domain/employees.py` 改指 `app/packs/employees.py`（名册唯一真相源已换成领域包）。N5（API 层三处 `*_name`）已在切片 1 前随停用端点下线（文件头已注明，由 `tests/test_slice1_migration_gate.py` 接管 503 断言）。 |
| `tests/test_employees_roster_fields.py` | **R2 改写** | 核心守卫「**逐键读取不能漏**（声明里有值、派生层忘了读 ⇒ 永远是默认值且不报错）」**仍然成立**，链条换成 `manifest(YAML) → loader.load_pack → Employee → app/packs/employees → EmployeeView` ⇒ 沿链重钉（F1~F4）。**随功能删除**：`_spec_from_declared` / `EmployeeSpec` / `intent` 必填项（Python 岗位档案的专属概念；新架构里岗位 id 由 JSON Schema 必填校验）。「注册表 → API 响应」那一段随停用的名册端点下线（503 由 `tests/test_slice1_migration_gate.py` 接管）。**保留**：repo 层 `employee_task_stats()` 自己保证表存在（全新库 ⇒ 不能静默降级成"全员 idle"）。 |
| `tests/test_office_endpoint.py` | **R2 改写（最小改动）** | 文件已在切片 1 被改写成**纯函数层**守卫（四态映射 / 降级≠空闲 / payload 计数口径 / 诚实性 / 四态锚点一致性）——这些语义**全部仍然成立**（办公室降级语义在承重墙清单里）⇒ 保留。只把 `_spec()` 的名册来源从 `app/domain/employees.py` 改指 `app/packs/employees.py`。端点的 503 断言由 `tests/test_slice1_migration_gate.py` 统一接管，本文件不重复写。 |
| `tests/test_reexport_guard.py` | **R1 删** | 守的具体判据是「`app/graph/router.py` 仍然再导出 `route_after_intent` / `route_after_supervisor`」⇒ 被测模块 `app/graph/router.py` 整层删除。新架构**没有再导出模块**（`app/kernel/router.py` 只 import `build_kernel_graph` 自己用；全仓 `app/**` 里唯一的 `# noqa: F401` 在 `app/evaluation/ragas_eval.py`，是 import 副作用而非再导出）⇒ 这条不变量**无处可守** ⇒ 删（而不是把守卫改写成"断言旧模块不存在"）。 |

---

## 移植守卫的变异锚点

变异方式统一为「**临时改坏产品行为 → 跑守卫 → 统计红因 → 立刻还原**」，
脚本放在 `backend/scripts/dev/probe_<name>_red.py`（还原带重试 + 还原后校验，
避免 Windows 上偶发 `OSError: [Errno 22]` 把产品文件留在变异态）。

| 守卫 | 变异点（产品文件） | 期望红因 | 实测 |
|---|---|---|---|
| `tests/domain/test_employee_roster.py` + `tests/test_employees_roster_fields.py` | `app/packs/employees.py`：`duties=tuple(emp.duties)` → `duties=()` | 岗位没有 duties ⇒ 答不出自己能干什么 | ✅ **2 failed, 22 passed** |
| 同上 | `app/packs/employees.py`：`avatar=emp.id` → `avatar=""` | 头像键不再等于 employee_id ⇒ 前端分不清"声明"与"猜测" | ✅ **2 failed, 22 passed** |
| 同上 | `app/packs/employees.py`：`display_name=emp.name or emp.id` → `display_name=""` | 名册卡上显示不出是谁 | ✅ **3 failed, 21 passed** |
| 同上 | `app/packs/employees.py`：`handoff_targets=tuple(emp.handoff_to)` → `("ghost",)` | 转交目标指向不存在的岗位（转交会指向空气） | ✅ **2 failed, 22 passed** |
| `tests/tasks/test_display_names.py`（N3） | `app/tasks/display.py`：`spec.display_name` → `spec.employee_id` | employee actor 显示成裸 id，与名册对不上 | ✅ **1 failed, 18 passed** |
| 同上 | `app/tasks/display.py`：名册映射 → `return {}` | employee actor 从映射里消失 | ✅ **1 failed, 18 passed** |
| `tests/agents/test_employee_prompt.py` | `app/kernel/prompt.py`：删掉 `if employee.duties:` 渲染块 | 岗位职责不进身份段 | ✅ **1 failed, 6 passed** |
| 同上 | `app/kernel/prompt.py`：身份行 → `"我是企业内部知识库助手。"` | 退回旧编排的通用人设（岗位人设又丢了） | ✅ **3 failed, 4 passed** |
| 同上 | `app/kernel/prompt.py`：身份行 → `"你现在是某位专员。"` | 身份段认不出自己 | ✅ **2 failed, 5 passed** |
| `tests/agents/test_employee_prompt_single_source_guard.py` | `app/kernel/prompt.py`：把 `TOOL_GUIDE` 整段字面量复制成第二个常量 | 同一段工具规则出现**两份出处** | ✅ **1 failed, 6 passed** |
| 同上 | `app/kernel/prompt.py`：`blocks.append(TOOL_GUIDE)` → 拼两遍 | 模型收到重复指令 | ✅ **1 failed, 6 passed** |
| 同上 | `app/kernel/prompt.py`：整段不进提示 | 工具指引缺失（主管/岗位两条路径同时中招） | ✅ **3 failed, 4 passed** |
| 同上 | `app/kernel/prompt.py`：指引里去掉「受理组」 | 转人工不再要求说明受理组（承重墙口径被改掉） | ✅ **1 failed, 6 passed** |
| `tests/agents/test_employee_retrieval_results_guard.py` | `app/kernel/graph.py`：删掉 `result["retrieval_results"] = ctx_last` | 检索结果不回填 ⇒ 引用溯源与来源面板整体失效 | ✅ **3 failed, 1 passed** |
| 同上 | `app/kernel/graph.py`：回填成 `{}` | 「没跑」与「跑了是 0」变得不可区分 | ✅ **2 failed, 2 passed** |

**探针脚本**（新增）：

- `backend/scripts/dev/probe_pack_roster_red.py`（4 变异）
- `backend/scripts/dev/probe_display_actor_source_red.py`（2 变异）
- `backend/scripts/dev/probe_kernel_identity_red.py`（3 变异）
- `backend/scripts/dev/probe_tool_guide_single_source_red.py`（4 变异）
- `backend/scripts/dev/probe_kernel_retrieval_results_red.py`（2 变异）

> **2026-12-17 探针清账**：上表 5 个探针里 `probe_pack_roster_red.py` /
> `probe_kernel_identity_red.py` / `probe_tool_guide_single_source_red.py`
> 对应的守卫已随 S4 中心型多智能体删除（`tests/agents/test_employee_prompt*.py`、
> `test_kernel_identity*.py` 等）⇒ 三个探针**已退役删除**（死锚点不得留）；
> `probe_display_actor_source_red.py` 的锚点改到 S4 当前实现
> `app/agent/tasks/display.py::_agent_display_names`（2/2 自证红）。

**随守卫一起删除的变异锚点**（规约决策 70）：
`scripts/dev/probe_employee_tool_loop_budget_guard_red.py`、
`scripts/dev/probe_qa_employee_tool_loop_budget_guard_red.py`、
`scripts/dev/probe_qa_employee_loop_budget_guard_red.py`
—— 三个脚本的唯一被测对象就是本桶删掉的三份守卫（且它们 import 的
`app/agents/diagnostic_budget.py` / `app/agents/employee_prompt.py` 也已删除）⇒ 留着就是坏脚本。

### 保留但**没有**新增变异自证的守卫（及原因）

- `tests/tasks/test_display_names.py` / `tests/test_office_endpoint.py`：
  本次只改了**数据来源**（`app.domain.employees` → `app.packs.employees`），
  语义断言一条没动 ⇒ 沿用既有变异证据集；其中 display_names 的 N3 仍做了变异自证（见上表）。
- `tests/test_employees_roster_fields.py` 的 repo 层用例
  （`employee_task_stats` 自建表）：随包派生那条链的变异一起被 M1~M4 覆盖。

---

## 需要产品侧配合的点（我没有权限改的）

### A. 悬挂引用（我删了守卫，别人还在引用 ⇒ 别人的东西会红）

| 引用方 | 位置 | 指向 |
|---|---|---|
| `backend/tests/data/backend_case_coverage.json` | R1 矩阵 `:80` `:146` `:147` `:1737`；变异锚点 `:2057-2069` `:2207-2273` `:4741-4751` `:4866-4921` | `tests/agents/test_employee_tool_loop_budget_guard.py`、`tests/agents/test_qa_employee_loop_budget_review.py`、`tests/agents/test_qa_employee_tool_loop_budget_guard.py`、`tests/test_reexport_guard.py` |
| `backend/scripts/dev/verify_e2e_catches_regressions.py` | `:1002` `:3678-3783` `:7738-7754` | `tests/test_reexport_guard.py`、三份已删的预算守卫 |
| `backend/app/config.py` | `:145`（注释） | 提到已删的 `test_qa_employee_loop_budget_review.py::N7` |
| `backend/scripts/dev/backend_case_evidence.py` | `:116` `:125-126`（注释） | 提到已删的三份预算守卫 |

⇒ `tests/test_backend_case_mutation_coverage_guard.py` 会因"矩阵里的文件不存在"而红
（该守卫在我接手前**已经**因 evaluation 三份文件被删而红，需一并处理）。
`verify_e2e_catches_regressions.py` 里指向已删文件的变异项会**跑不起来**（不是断言失败，是 pytest 报 file not found）。

### A2. 跨桶影响（我改写后**顺手补上**的，避免别人的守卫因我而红）

- `tests/test_extension_gate_guard.py::FILES_WITH_LOCAL_GATE` 里列着
  `agents/test_employee_retrieval_results_guard.py`（实测起过 MCP 子进程的文件，
  要求它自带 `def _no_extension_sources(` + `no_extensions()` 的**模块级**闸门）。
  我改写该文件时曾把这个闸门删掉 ⇒ **已补回**（闸门在文件里而不在 conftest 里，
  因为 conftest 的 `_reset_app_modules` 会让 app.* 上的补丁活不过一个用例）。
  ⇒ 该守卫对**我的文件**仍然成立，不需要别人改白名单。
- ⚠️ 但该守卫**当前仍然红**，原因是**别的桶**删了
  `tests/graph/test_employee_nodes.py`（同一名单里的上一项）⇒
  扫描时 `read_text` 抛 `FileNotFoundError`（不是断言失败）。
- `tests/test_no_real_llm_calls_in_tests_guard.py` 有 2 条**自检**用例红
  （`test_detects_llm_agent_call_without_stub` / `test_docstring_mentioning_fake_llm_is_not_a_gate`）：
  它们造的假测试文件 import `app.agents.knowledge.KnowledgeAgent`，
  而 `app/agents/**` 已整层删除 ⇒ 判据索引不到东西 ⇒ 报不出 offender。
  **与桶 C 无关**（属旧编排退场的连带影响）。

### B. 产品侧缺口（守卫无处可守 ⇒ 只能等切片 2/3）
1. **岗位转交边界没有进提示**：包的 `Employee.handoff_to`（含保留 id `chief`）目前**只**被
   `app/packs/employees.py` 派生成名册字段，`app/kernel/prompt.py::render_identity` **不渲染它**
   ⇒ 模型不知道自己可以把活转给谁。旧守卫「prompt 里必须出现转交对象的人名」因此无处可守。
   （切片 2 绑定 `transfer_to_employee` 时需要补上，并恢复该守卫。）
2. **岗位级风险覆盖无处落地**：`EmployeeView.risk_overrides` 恒为空，包模型里也没有该字段
   ⇒ 旧守卫「risk_overrides 只能收紧不能放宽」在切片 1 没有任何读者
   （旧口径：不允许把 DESTRUCTIVE 放宽成 READ）。切片 2 接动作闸门时需要把这条补回来。
3. **员工对话（`employee_id`）被停用闸门 503**（`app/api/migration.py` 的 `SliceChatIdentityRoute`）：
   名册端点 `/api/employees` 同为 slice-2 ⇒ 切片 2 之前，前端名册/办公室/员工对话都是迁移态。
4. **`append_degradation` 无调用方**：`app/kernel/state.py::append_degradation` 目前没有任何生产调用点
   ⇒ 内核的降级**只**进 `safety_checks`/日志，没有结构化降级侧车
   （旧的 `employee_tool_loop_*` 三码、前端 `DEGRADATION_REASON_LABELS` 的对应项在切片 1 已无产生方）。
   前端 `frontend/src/degradations.ts` 里那批码表条目是否清理由主会话决定（前端我不可改）。

---

## 自检记录

```
$ python -m pytest tests/domain/test_employee_roster.py tests/agents/test_employee_prompt.py \
    tests/agents/test_employee_prompt_single_source_guard.py \
    tests/agents/test_employee_retrieval_results_guard.py \
    tests/tasks/test_display_names.py tests/test_employees_roster_fields.py \
    tests/test_office_endpoint.py -q --no-header -p no:cacheprovider
77 passed in 18.54s

$ python -m ruff check <桶 C 的 7 份测试 + 5 个探针脚本>
All checks passed!
```

变异执行时确认无并发 pytest（`Get-Process python` 只看到开发用的 uvicorn 进程），
每次变异结束都断言产品文件已还原（`git status --short -- backend/app` 只剩主会话自己的改动）。

跨桶守卫连带检查（跑这三份时观察到的**非桶 C** 失败）：

```
$ python -m pytest tests/agents/test_employee_retrieval_results_guard.py \
    tests/test_extension_gate_guard.py tests/test_no_real_llm_calls_in_tests_guard.py -q
3 failed, 13 passed
  · test_extension_gate_guard.py::test_unexpected_spawn_files_have_local_gate
      → FileNotFoundError: tests/graph/test_employee_nodes.py（**别的桶**删的）
  · test_no_real_llm_calls_in_tests_guard.py::test_detects_llm_agent_call_without_stub
  · test_no_real_llm_calls_in_tests_guard.py::test_docstring_mentioning_fake_llm_is_not_a_gate
      → 假测试文件 import 已删除的 app.agents.knowledge.KnowledgeAgent
⇒ 三条都不是桶 C 造成的（桶 C 只影响其中一条的名单内容，已用局部闸门补平）。
```
