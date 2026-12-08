# 切片 1 · 桶 B（测试分诊）处置记录

> 作业书：`slice1_triage_brief.md` · 清单：`slice1_triage_B.txt`（12 个文件）
> 分支：`refactor/slice1-kernel`
> 本文件只记**桶 B** 的处置。桶 B 的可写范围 = `backend/tests/`（自己的文件）、
> `backend/scripts/dev/probe_*.py`、`docs/baseline/slice1-triage-B.md`；
> `backend/app/**`、`frontend/**`、其它桶的测试文件**一律没动**。

---

## 0. 判定口径

| 规则 | 含义 | 本桶的落地约束 |
|---|---|---|
| **R1** | 随功能同生共死地删除 | 删掉的每条不变量都要在 §4 写清"它为什么随功能一起没了" |
| **R2** | 改写移植到新落点 | 新守卫必须**自己能红**（§3 有实测红因），不许改成"断言旧模块不存在" |
| **R3** | 保留原样 | 本桶为 0 |

三条自律（贯穿全桶）：

1. **不许弱化断言**。移植的守卫要么保住原不变量，要么**加强**（本桶 4 个新守卫
   里有 3 个比旧守卫更强，见 §2 的"比旧版强在哪"）。
2. **不许把守卫改成"断言旧模块不存在"**来糊弄。只有"旧东西不许复活"型的判据
   才允许那样写 —— 那一条由 `tests/test_graph_node_budget.py::test_legacy_orchestration_is_gone`
   守着（不在桶 B，本桶没动它）。
3. **不许静默删**。每个删掉的文件都在 §1 有"删的是哪条不变量 / 为什么随功能没了"。

---

## 1. 逐文件结论（12 → **R3 保留 0 · R1 整删 8 · R2 改写移植 4**）

| # | 旧文件 | 用例数 | 处置 | 删掉 / 迁移的不变量 | 新落点 |
|---|---|---|---|---|---|
| 1 | `tests/graph/test_chief_consult_loop_guard.py` | 29 | **R1 删** | 主管↔员工**咨询回环**（await_reply 回环预算 / 派单三件套落齐 / 消费即清 / 回环轮维度不混 / consult 工具表与员工注册表同源 / front_desk 注册完整性 / 预算用尽摘工具） | —（新架构无"咨询回环"概念：单 agent 内核只有一条消息流，身份档在**切片 2** 才引入） |
| 2 | `tests/graph/test_employee_nodes.py` | 23 | **R1 删** | 员工派单/转交**图节点**（`employee_dispatch` / `handoff` 节点、图节点白名单、output_key、动作上下文绑定、检索契约） | 节点形状由 `tests/kernel/test_kernel_graph_shape.py` 守（3 节点集合相等）；动作上下文绑定随 `app/tasks/` 与 `app/actions/` 侧另行守 |
| 3 | `tests/graph/test_employee_tools.py` | 11 | **R1 删** | `BaseEmployeeAgent` 工具循环 / MCP 工具绑定 / 幂等键 | 内核工具契约由 `tests/kernel/test_kernel_tools_contract.py` 守（5 个内置工具、不暴露安全参数） |
| 4 | `tests/graph/test_escalation_guard.py` | 23 | **R1 删** | 多跳**回环升级判据**（hop 预算 / 换人 / `dispatch_log` 侧车字段 / 引用校验器"未知引用升级"） | 多跳编排整体退役；**引用相关**的不变量迁到 `tests/kernel/test_kernel_knowledge_budget.py`（citations 与 entries 对齐 / unknown 引用不丢 / 无引用返回空） |
| 5 | `tests/graph/test_fusion_hop_alignment_guard.py` | 5 | **R1 删** | fusion 的"本跳产出优先"（`latest_produce_hop` 时序） | fusion 节点已删；新内核只有一条消息流，**不存在"取错答案"的可能**（见 `app/kernel/state.py` 文件头第 2 条） |
| 6 | `tests/graph/test_llm_cost_guard.py` | 11 | **R1 删** | intent 零 LLM / 直连路由三重前置 / `GRAPH_NODES` 白名单 | intent 概念在新架构**已退役**（`app/packs/employees.py` 明写 `node`/`intent` 已退役）；LLM 调用预算另由 `tests/test_llm_call_budget.py` 守 |
| 7 | `tests/graph/test_resume_node_whitelist.py` | 4 | **R1 删** | 恢复轮的 `resume_node` 白名单（非法节点回落并记账 / `dispatch_log` 在恢复轮存活） | 诊断 ReAct 链已删；**中断恢复**改由 `tests/kernel/test_kernel_interrupt_resume.py` 守（`ask_user` 挂起 / `Command(resume)` 恢复） |
| 8 | `tests/graph/test_router_cache_separation.py` | 4 | **R2 移植** | 同步/异步**图缓存隔离**（先同步后异步 / 先异步后同步 / 双缓存各自单例 / reset 清双份） | ⭐ `tests/kernel/test_kernel_router_cache_separation.py`（6 条，比旧版多 2 条） |
| 9 | `tests/graph/test_state_declared_keys_guard.py` | 9 | **R2 移植** | **规则 B**：节点入口返回的 state 键必须**全部**已声明（不设启发式豁免）+ 运行期节点集合与源码**集合相等** | ⭐ `tests/kernel/test_state_declared_keys_guard.py`（5 条，路径由 `app/kernel/state.py` 文件头点名） |
| 10 | `tests/graph/test_used_agents_counts_producers.py` | 6 | **R1 删** | `used_agents` 计数（派单/产出各计一次、升级不计、去重）+ 第二跳换人 | 多跳编排整体退役；新内核"答案只来自一条消息流"，没有"用了几个人"的概念 |
| 11 | `tests/test_graph_router.py` | 16 | **R2 迁移 1 条 + R1 删 15 条** | **迁**：`thread_id` 相同 ⇒ checkpoint 持久化 ⇒ **多轮记忆不静默失效**；**删**：旧 `route_after_intent` / `route_after_supervisor` / `SupervisorAgent` 工具选择与降级 / 诊断门 HITL / 整图构建 | ⭐ `tests/kernel/test_kernel_thread_memory.py`（3 条） |
| 12 | `tests/test_node_registry_guard.py` | 13 | **R2 迁移 3 条 + R1 删 10 条** | **迁**：① 节点清单**只有一份**（`add_node` 不得写死节点名 / 代码里不得再出现节点名字面量）② 常量集合 == 运行期节点集合 ③ 不一致必须**建图期**就炸（自检能红）；**删**：旧业务节点注册表的四方一致 / 红线收敛 / 启动期自检函数 | ⭐ `tests/kernel/test_kernel_node_registry_guard.py`（5 条）；**红线收敛**已由 `tests/kernel/test_kernel_graph_shape.py::test_safety_is_the_only_exit` 守（不在桶 B，未重复造） |

**净变化**：旧 154 条用例 → 新 19 条（4 个新文件）。删除的 135 条**不是"没人管了"**，
而是它们守的机制**在新架构里不存在了**（多跳编排 / fusion / intent / 诊断链 /
员工节点 / 咨询回环）或已被**别的守卫以更强的形式**接管（见 §2、§4）。

---

## 2. 移植出来的 4 个新守卫（比旧版强在哪）

| 新文件 | 用例 | 守的不变量 | 比旧版强在哪 |
|---|---|---|---|
| `tests/kernel/test_state_declared_keys_guard.py` | 5 | 规则 B：节点入口返回的键 ⊆ 已声明 | ① 旧版只扫 `return {...}` 的**字面量**键；新版同时扫**返回变量上的下标赋值**（`result["k"] = ...`）—— 新内核的节点正是这么写的（`history_summary` / `citations` / `messages`），旧口径是盲区<br>② 新增**运行期复核**（真跑一遍三个节点，看实际返回的键）⇒ AST 算不出的键也抓得到<br>③ 新增**反向**不变量：声明了却没人写的键 ⇒ 永远读到空值<br>④ 规则 A（全包扫描）**不重复造** —— 已由 `tests/kernel/test_kernel_state_keys.py` 覆盖 |
| `tests/kernel/test_kernel_router_cache_separation.py` | 6 | 同步/异步图缓存隔离（双方向）+ reset 清双份 + 双缓存各自单例 | ① 新增"生产图必须挂 **`AsyncSqliteSaver`**"（同步 saver 在 `ainvoke` 下直接 `NotImplementedError`）<br>② 新增"checkpoint 库**按包隔离**"（新架构更强的纪律：切包不该带走上一个包的会话状态）<br>③ 隔离口径跟着架构走：旧版钉 `settings.CHECKPOINT_DB_PATH`，新版钉**数据根**（`VRSTAFF_DATA_DIR`，包目录由它派生） |
| `tests/kernel/test_kernel_thread_memory.py` | 3 | 多轮记忆：同 `thread_id` 上一轮进上下文**且**进 checkpoint；不同 `thread_id` 互不可见；checkpoint 真的落盘 | 旧版只查"消息链里有没有第一轮"；新版追加①**模型上下文**里看得到第一轮（记忆是真的进了 prompt，不只是进了 state）②**不同会话不串味**（旧版没这条）③ checkpoint **落盘**校验（旧版用内存 saver，落盘失败会静默降级） |
| `tests/kernel/test_kernel_node_registry_guard.py` | 5 | 节点清单只有一份 + 常量⇔运行期集合相等 + 不一致建图期就炸 | 旧版守的是"业务节点注册表四方一致"（注册表/profile/白名单/图）；新架构**没有注册表这层** ⇒ 转写成"**唯一真相源**"口径：节点名只能来自 `NODE_*` 常量，`add_node` 不得写字面量，别的文件不得再出现这三个名字的字面量 |

---

## 3. 变异自证（每条守卫都**实测**红过一次）

探针：`backend/scripts/dev/probe_slice1_triage_b_red.py`（按字节读写产品文件，变异后立刻还原）。

⚠️ 两种模式：
* **就地变异**（默认）：改工作树，跑完立刻还原。⚠️ 会让**并行跑的 pytest** 短暂读到被改坏的产品代码。
* **`--isolated`（隔离副本）**：把 `app/` + `tests/` + 仓库根 `packs/` + 根 `pyproject.toml`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。

⭐ **两种模式都实测过**（隔离副本先跑，就地变异在确认"没有别的 pytest 在跑"之后跑），
红因一致。

| 守卫 | 变异点（产品文件） | 期望红因 | **实测红因** |
|---|---|---|---|
| `test_state_declared_keys_guard.py::test_node_entry_returns_only_declared_keys` | `app/kernel/graph.py`：`safety_node` 用**下标赋值**写了一个未声明的键 `result["probe_undeclared_key"] = 1` | 节点入口返回了未声明的 state 键（会被 LangGraph 静默丢弃） | `assert not ['节点 safety (app/kernel/graph.py::safety_node) 未声明键 probe_undeclared_key']` → **FAILED** |
| `test_state_declared_keys_guard.py::test_every_declared_key_is_initialized_or_produced` | `app/kernel/state.py`：`KernelState` 里加了一个谁都不写的键 `probe_orphan_key: str` | 声明了却既没被初始化也没被任何节点写 ⇒ 永远读到空值 | `assert not {'probe_orphan_key'}` → **FAILED** |
| `test_kernel_router_cache_separation.py::test_sync_first_async_still_gets_checkpointer` | `app/kernel/router.py`：异步路径改成 `get_kernel_graph()`（**共用同步裸图**） | 同步/异步不再是两张图（异步图没有 checkpointer ⇒ 多轮记忆静默失效） | `assert <CompiledStateGraph 0x…> is not <CompiledStateGraph 0x…>` → **FAILED** |
| `test_kernel_thread_memory.py::test_same_thread_remembers_the_previous_turn` | `app/kernel/router.py`：生产图改成 `build_kernel_graph()`（**不挂 checkpointer**） | 上一轮的消息既不在上下文里、也不在 checkpoint 里 | `assert '第一轮问题' in '## 身份 … 第二轮问题'` → **FAILED** |
| `test_kernel_node_registry_guard.py::test_add_node_references_the_constants_not_literals` | `app/kernel/graph.py`：`add_node(NODE_AGENT, ...)` 改成 `add_node("agent", ...)` | 节点名在 `add_node` 里被写死 ⇒ 长出第二份清单 | `assert not ['agent']` → **FAILED** |

### 3.1 ⭐ 探针第一次跑时，第 1 条**没有变红** —— 抓到的是**守卫自己的 bug**

第一次跑（隔离副本）时，第 1 条变异后守卫**仍然绿**。排查发现是守卫自己的实现问题：
`_state_update_keys()` 里处理 `ast.Assign`（dict 字面量）的分支末尾有一个 `continue`，
把同一节点上的**下标赋值**分支短路了 ⇒ `result["k"] = ...` 写法根本没被扫到。

⇒ 已修（去掉 `continue`，改成 `elif`），再跑即红（见上表）。

⭐ 这正是「守卫必须证明自己能红」的价值：**如果只跑一次绿就收工，
这条守卫会带着"下标赋值是盲区"的缺陷活下来**（而新内核的节点正是用下标赋值写键的）。


---

## 4. 删除的不变量清单（每条：删的是哪条 / 为什么随功能一起没了）

| 旧不变量 | 为什么随功能一起没了 |
|---|---|
| 咨询回环预算 / 派单三件套 / `consult_question` 消费即清 / 回环轮维度 / consult 工具表同源 / front_desk 注册 | 咨询回环是**旧 supervisor 编排**的机制（主管派单给员工、员工回话）。新内核是单 agent + 工具循环，**没有"主管↔员工"两方**；身份档（`current_employee` 的多身份语义）在**切片 2** 引入，届时会重新有对应守卫 |
| 员工派单/转交图节点 / 图节点白名单 / `output_key` / 动作上下文绑定 / 员工检索契约 | 旧 `app/agents/employees.py` + `app/graph/` 的节点层整体删除；新内核只有 `agent`/`tools`/`safety` 三个节点 |
| 员工工具循环 / MCP 工具绑定 / 幂等键 | `app/agents/employees.py` 已删；新内核的工具是**内置 5 个**（`app/kernel/tools.py`），契约由 `tests/kernel/test_kernel_tools_contract.py` 守 |
| 多跳回环升级判据 / hop 预算 / 换人 / `dispatch_log` 侧车 | 多跳编排（"主 agent → 升级 → 副 agent"）整体退役；新内核的"回环"是**工具循环**（agent→tools→agent），由 `tests/kernel/test_kernel_tool_loop.py` 守 |
| 引用校验器"未知引用升级" | 升级机制没了，但"未知引用**不丢**、只标 `known=False`"的不变量**仍在**，迁到 `tests/kernel/test_kernel_knowledge_budget.py`（已在切片 1 落地，未改动） |
| fusion 本跳产出优先 / `latest_produce_hop` | fusion 节点已删；新内核只有一条消息流 ⇒ 不存在"从多个产出里挑"这一步 |
| intent 零 LLM / 直连路由三重前置 / `GRAPH_NODES` | intent 概念在新架构**已退役**（`app/packs/employees.py`：`node`/`intent` 字段恒空串） |
| 恢复轮 `resume_node` 白名单 | 诊断 ReAct 链已删；中断恢复由 `ask_user` 工具承担（`tests/kernel/test_kernel_interrupt_resume.py`） |
| `used_agents` 计数 / 第二跳换人 | 同"多跳编排"退役 |
| 旧 `route_after_intent` / `route_after_supervisor` / `SupervisorAgent` 工具选择与静态降级 | 旧 supervisor 调度层已删；新内核由**单 agent + bind_tools 工具循环**取代（`tests/kernel/test_kernel_tool_loop.py`） |
| 旧诊断门 HITL（`interrupt` 载荷 / `Command(resume)`） | 诊断链已删；新内核的中断恢复路径见上（`ask_user`），由 `tests/kernel/test_kernel_interrupt_resume.py` 守（含 SSE 载荷） |
| 业务节点注册表四方一致（注册表/profile/白名单/图） | 新架构**没有业务节点注册表**这层；等价物是"唯一真相源常量"（`tests/kernel/test_kernel_node_registry_guard.py`） |
| 旧"每个业务节点都收敛到 safety" | 新内核由 `tests/kernel/test_kernel_graph_shape.py::test_safety_is_the_only_exit` 守（到 END 的边**只有一条**且来自 safety）—— **不重复造** |
| 旧启动期自检函数 `_assert_registry_consistent()` | 新内核没有自检函数，但**编译器本身**就是自检（条件边指向不存在的节点 ⇒ 建图期 `ValueError`），由 `tests/kernel/test_kernel_node_registry_guard.py::test_unknown_conditional_target_fails_at_build_time` 钉住 |

---

## 5. 需要**产品侧 / 主会话**接手（不在桶 B 可写范围）

| # | 事项 | 现象 | 建议 |
|---|---|---|---|
| 1 | `backend/scripts/dev/verify_e2e_catches_regressions.py` 的变异注册表仍引用**桶 B 旧文件名** | 该文件里有 ~30 处 `["tests/graph/test_xxx.py"]` / `["tests/test_node_registry_guard.py"]` 指向已删文件；`--check-anchors` 会报锚点失效 | 把这些变异**改挂**到新落点（`tests/kernel/test_*.py`）或随旧机制删除；**锚点失效比没有变异更危险**（变异被静默跳过，症状与"一切正常"完全一样） |
| 2 | `backend/tests/data/backend_case_coverage.json` 仍登记桶 B 旧文件名与旧用例 id | 覆盖矩阵与实际文件对不上（`tests/test_backend_case_coverage_guard.py` / `test_backend_matrix_scope_guard` 会红） | 按新文件与新用例 id 重生成/改写该矩阵 |
| 3 | `docs/baseline/guard-ledger.md` 仍把桶 B 旧文件登记为"在册守卫" | 台账与实际不符 | 更新台账（桶 B 无写权限） |
| 4 | `AGENTS.md` §"守卫：backend/tests/graph/…" 的 5 处引用指向已删文件 | 文档指向空路径 | 更新文档引用（桶 B 无写权限） |
| 5 | `deliverables/engineering-assurance/*-mutation-case-map.snapshot.json` 是**历史快照** | 快照里含旧文件名 | 属历史快照，不必改；若有"快照必须等于现状"的守卫则需主会话确认口径 |

---

## 6. 验证记录（本桶自跑，全部实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 桶 B 迁移守卫 | `pytest tests/kernel/test_state_declared_keys_guard.py tests/kernel/test_kernel_router_cache_separation.py tests/kernel/test_kernel_thread_memory.py tests/kernel/test_kernel_node_registry_guard.py -q` | ✅ **19 passed**（5 + 6 + 3 + 5） |
| 变异自证（隔离副本） | `python scripts/dev/probe_slice1_triage_b_red.py --isolated` | ✅ **5 条全部变红**（红因见 §3），工作树零改动 |
| 变异自证（就地变异） | `python scripts/dev/probe_slice1_triage_b_red.py` | ✅ **5 条全部变红**（红因同上，变异已按字节还原；`grep probe_` 自查无残留） |
| 静态检查 | `ruff check tests/kernel/<4 个新文件> scripts/dev/probe_slice1_triage_b_red.py` | ✅ All checks passed |

> ⚠️ 本桶**没有**跑全量 `pytest tests/`（主会话在跑）；也**没有**动 `backend/app/**`、
> `frontend/**`、其它桶的测试文件、`backend/tests/conftest.py`。
> ⚠️ 就地变异那一次是在确认**没有别的 pytest 在跑**之后才执行的（并行跑会造出假红/假绿）。

