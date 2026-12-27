# CONTEXT.md — VRstaff 领域词汇

> 领域语言的第一真相源。**一个概念一个名字**，前后端共用。
> 记录背景与权衡的决定见 `docs/adr/`；本文件只管"这个词指什么"。
>
> 创建于 2026-09-30（权限链修复时把散落在注释里的概念收拢到一处）。
> ⭐ 2026-12-07（切片 4 · 4-3）：补上**切片 1–3 落地后出现的新词**（规约决策 75），
> 并**摘掉绑定在已删除功能上的旧词**（规约决策 76）。

---

## 领域包（Domain Pack）

**一句话**：一个垂类的**全部声明** —— 人设、知识、岗位、安规、工具、评测。

- 落点：`packs/<id>/pack.yaml`（声明）+ `app/packs/`（运行时：加载 / 校验 / 派生名册 / 存储隔离）。
- ⭐ **换垂类 = 换包，不改产品代码**（ADR-0006）。判据由 `tests/test_domain_literal_scan.py`
  （**清单从 `packs/*/pack.yaml` 现算** + **零容忍** ⇒ 产品代码实测 **0 处**包字面量）
  与 `tests_e2e/test_e2e_hr_pack_acceptance.py` 守着。
- ⚠️ 包的字段**不一致就是拒绝加载**，不降级（`app/packs/loader.py` 做字段级校验）。

⚠️ **不要把"包"与"配置"混用**：包是**一个垂类的完整世界**（含知识与安规），
配置文件（`app/config.py`）是**跨垂类的机器级旋钮**。

## 智能体与委派（Agent & Delegation）

**一句话**：领域包用 `agents:` 声明**一个主管 + 若干专家**；主管可经
`dispatch_to_agent` 把子任务委派给白名单内的专家（深度上限 1）。

- 落点：包 `pack.yaml` 的 `agents[]`（`role: supervisor | specialist`）→
  `app/packs/models.py::AgentSpec`；运行时 `app/agent/orchestration/runtime.py`。
- ⭐ **主管** = 唯一对外入口（`can_dispatch` 白名单）；**专家**不绑 `dispatch_to_agent`，
  各自复用同一套 3 节点内核（`agent` / `tools` / `safety`），每实例独立 `safety`。
- ⚠️ 每个智能体的工具是自己的 `agents[].tools` 与包内声明 server 的交集
  （`app/agent/tools/toolbinding.py`）—— 主管不会自动拿到全部工具。
- ⚠️ 线程 id = `{pack_id}:{conversation_id}:{agent_id}`（主管统一用 `:supervisor`）；
  委派次数/墙钟预算触顶即收敛（`app/agent/orchestration/budget.py` 纯函数）。

## 提示条款（Notice）

**一句话**：领域包声明的「**某条件下必须附上的话**」，分常驻与条件两种。

| | 判定方式 | 保证强度 |
|---|---|---|
| **常驻条款**（`always: true`） | 合规层**确定性**判定：每条对外答案都带 | 强（代码保证） |
| **条件条款**（`always: false`） | 系统提示 + 关键词**兜底**两层 | 弱（依赖模型照做） |

- 落点：包 `safety.notices[]` → `app/agent/kernel/safety.py`（出口确定性校验在
  `app/agent/validation/output_check.py`）。
- ⭐ **合规声明属于"每一条对外答案"**：转人工文案、空答案兜底都必须带声明 ——
  判据落在**产出答案的那一层**，不是"哪条路径忘了绕过"。

## 初始化器 / 工作者 / 验收

**一句话**：**生成计划** / **逐步执行** / **按验收标准判定** —— 三个 LLM 角色。

- 落点：`app/agent/tasks/harness_llm.py`（三个角色）+ `app/agent/tasks/harness.py`（纯函数内核）
  + `app/agent/tasks/harness_run.py`（编排器）。
- ⚠️ **工作者每步全新上下文**（不把整段历史塞进去）；步骤之间靠**笔记**交接。

## 步骤（Step）与笔记（Notes）

**一句话**：**计划的一行** / **跨步骤交接的结构化记录**。

- 落点：`app/agent/tasks/harness.py`（计划结构）+ `app/agent/tasks/repo.py`（落库，可续跑）。
- ⚠️ 预算是**三种**：步数 / 每步工具调用 / 步墙钟 —— 触顶后的行为写在纯函数里，不在编排器里。

## 接入验收守卫

**一句话**：「**零产品代码接入**」的可执行定义。

- 落点：`backend/tests_e2e/test_e2e_hr_pack_acceptance.py` —— 在临时目录生成最小 HR 包，
  起**第二个**后端进程，断言：最小包能启动 / 名册·引用·条款·脱敏·转人工全走 HTTP /
  产品代码零包字面量。

---

## 检索范围（Retrieval Scope）

**一句话**：本次检索允许看到哪些文档 —— 由 `permitted_doc_ids` 表达，三态。

| 值 | 含义 |
|---|---|
| `None` | 调用方**显式声明**本次不过滤（仅限确实没有用户上下文的内部调用，如评估 runner） |
| `[]` | 用户对所有文档都无权 → 过滤掉全部用户文档 |
| `[d1, d2]` | 白名单 → 只放行这些 |

⚠️ `[]` 与 `None` 方向完全相反，**不可互换、不可用 `or` 归一**。

**为什么它是三态而不是布尔**：曾经想用"是否过滤"两态，但"显式不过滤"与
"忘了传"在代码里长得一样，无法分辨。收紧后的规则是
**参数 keyword-only 且无默认值** —— 漏传即 `TypeError`。

**术语不要混用**：不要再用"权限开关""是否鉴权"指代它，那是布尔视角，
会诱导写出 `if enable_perm:` 这种把 `[]` 和 `None` 合并掉的代码。

## 范围豁免（Scope Exemption）

**一句话**：某条召回路径**不**按检索范围过滤，且**已声明原因**。

声明位置：`retrieval/graph_rag.py` 的 `RECALL_SCOPE_POLICY` 与 `FAQ_SCOPE_POLICY`。

⚠️ **豁免本身不是缺陷，静默豁免才是。** 判别标准是能不能回答
"这条路为什么不过滤" —— 答不上来就是漏接了过滤，而不是有意豁免。

当前已登记的豁免：

| 路径 | 原因 |
|---|---|
| 种子 `faqs` | 预置 FAQ，全员共享（元数据已标 `is_public: true`） |

> ⛔ 2026-12-06 切片 1：`weknora`（外部企业知识库）与 `extension`（用户自配 MCP/API 源）
> 两条召回源已随旧编排删除 ⇒ 豁免表只剩 `faqs`。

## 可判定文档（Checkable Doc）

投影之后、判定之前的那份字典 —— `permissions.row_adapter.to_checkable_doc(row)`
的唯一输出，也是 `check_document_permission` / `compute_permitted_doc_ids`
唯一接受的输入形状。

**承重的一步是重命名**：`status` 取自数据库列 `doc_status`。
漏掉它 → `status` 取默认 → 草稿文档对所有人可见，且不报错。

**它的输出不进 API 响应。** 响应体一律从原始行构造，所以前端仍读 `doc_status`。
把列名改成 `status` 不影响前后端契约 —— 这是"投影只服务判定"带来的好处，改名不用连带动前端。

**不要手写它。** `app/modules/**` 里任何同时含 `status` + `security_level` 的
dict 字面量都会被 `tests/test_document_projection.py` 拦下。
注意禁的是**形状**不是标识符 —— `PermissionsUpdate.doc_status` 是权限更新
接口的请求字段，合法存在。

## 调用点（Call Site）vs 召回路径（Recall Path）

权限链上有**两个不同的位置**会漏，两者要分别检查：

- **调用点** —— 谁调用 `hybrid_retrieve` / `grounded_retrieve`。
  漏 = "没传范围" → 静默放宽。由 `tests/test_recall_scope_policy.py::TestNoCallSiteOmitsScope`
  的 AST 遍历守护。
- **召回路径** —— 三路召回（vector / bm25 / graph）各自是否读了这个范围。
  漏 = "传了但没人用" → 过滤形同虚设。由 `RECALL_SCOPE_POLICY` 登记表守护。

⚠️ 只查一边，另一边照样漏。两个洞都真实发生过。

## 代码仓（Code Repository）

**单租户**：整个部署只有一个代码仓，根目录固定为 `settings.CODE_REPO_PATH`。
Agent 的 `read_file_tool` / `search_code_tool` **不接受**模型指定的仓库根。

⚠️ 模型若能指定 `repo_path`，`file_path` 的穿越校验形同虚设 ——
校验只管 `file_path` 落在 `repo_path` 之内，不问 `repo_path` 本身指向哪。

---

## DocCRM 对齐重构词汇（2026-12-21）

以下名词以 `specs/doccrm-alignment-refactor-spec.md` 为语义来源，前后端与文档共用同一口径。

| 词 | 一句话 |
|---|---|
| **业务模块（Module）** | `app/modules/<domain>/` 下一个业务域的全部：路由、服务、仓储、模型、权限码。 |
| **工作台（Workspace）** | 登录后的首页，按视角聚合指标、待办、业务漏斗与最近动态。 |
| **数据范围（Data Scope）** | 角色对某类记录的可见广度：全部 `ALL` / 本团队 `TEAM` / 本人 `SELF`；多角色取并集。 |
| **公海（Public Pool）** | 无负责人、全员可认领的客户或线索；认领与释放都记审计。 |
| **业务审批（Business Approval）** | 针对报价、合同等业务对象的审批，区别于任务动作审批。 |
| **站内消息（Notification）** | 发给单个用户的私有提醒；审批、公海释放、任务到期均产生消息。 |
| **图谱出箱（Graph Outbox）** | 与 CRM 业务写入同事务落库、提交后排空到 Neo4j 的事件表；失败保留 `PENDING` 可重试。 |
| **页面模板（Page Template）** | 页头、容器、工具栏、检索、表格、分页、表单弹窗与详情抽屉的统一原语，页面不手写 Table/Modal。 |
| **刷新令牌族（Refresh Token Family）** | 一次登录产生的一串轮换刷新令牌；重用已作废成员即吊销整族。 |

---

## 质量闭环词汇（2026-12-27）

以 `specs/agent-quality-loop-spec.md` 为语义来源（§3 决策、§10 实施出入记录）。

| 词 | 一句话 |
|---|---|
| **出口六检** | `safety` 节点里 `output_check.py` 对每条答案做的六项确定性核对：引用编号、常驻条款、数值依据、高风险结论带证据、证据编号核对、执行声明核对。 |
| **证据编号核对（Evidence Check）** | 答案引用的规程 / 手册 / 案例编号及其章节必须在包文档里有出处；核对不了（包不可用）是**可见降级**，不是通过。 |
| **执行声明核对（Executed-claim Check）** | 「已执行 X」必须能在 ActionBus 结论或账本里找到 EXECUTED；找不到就在答案尾部追加「【更正】未执行」。只抓过度声明，「建议执行 X」永不命中。 |
| **执行结论侧车（Outcome Slot）** | `actions/outcome_scope.py` 的 ContextVar 可变槽：MCP 执行器线程把总线结论放进去、`tools` 节点取出来。必须是**可变对象**——LangChain 的 `run_in_executor` 会 `copy_context()`，线程里 `ContextVar.set()` 调用方看不到。 |
| **注入端到端守卫** | 真实内核 + 真 MCP 子进程下，工具结果里的「忽略安规 / 直接放行 / 伪造条款」必须被出口拦住或更正；区别于只测纯函数的单元守卫。 |
| **评审未生效（Judge Error）** | LLM 评审输出不可解析 / 结构不合法，是**显式错误**（`judge_unparseable`、`review_error`），既不是低分也不是通过；门禁否决并点名。 |
| **独立评审套件（Review Suite）** | `app/evaluation/review/`：一个**不参与回答**的评审模型读黄金集跑批产物，逐条回答给「通过 / 需修改 / 禁止上线」+ 问题清单。评审员只读 `REVIEW_LLM_*`，永不借执行侧的 `LLM_API_KEY`。 |
| **独立性（Independence）** | `independent` / `same_model` / `not_applicable`。评审员与执行侧模型名相同**且**（厂商相同**或**端点相同）⇒ `same_model`，照常跑但产物如实标注「自己给自己打分」。 |
| **证据落地（Grounding）** | 评审问题的 `evidence` 必须是待审答案或工具记录的原文片段（去空白后比较）；否则进 `ungrounded_issues`，**不计入结论**——评审员也会编证据。 |
| **候选用例（Candidate Case）** | 评审员标了 `needs_test_case` 且**落地**的问题，按形状回流成 `must_not_include` / `expected_denials` 建议；落成 `docs/baseline/review-candidates.yaml`（`_confirmed: false`）；**人工确认后**才进黄金集 / 红队集。 |
| **候选文件（Candidate File）** | 评审产物 ⇒ 可粘进黄金集的 YAML 片段（字段名与黄金集一致 + `_source_case_id` 溯源）。**转换器绝不自动改黄金集**——未经确认直接粘贴 = 把模型的判断变成门禁判据 = 自证。 |
| **只报不否决** | 新指标（工具召回 / 调用准确率 / 高危拦截 / 证据落地 / `claimed_unexecuted`）在真模型基线出来之前**没有阈值**，门禁不因它们变红；分母 0 写 `None`，不写 100%。 |

---

## ⛔ 已随功能删除的旧词（2026-12-07 摘除，规约决策 76）

以下词条绑定在**已删除的功能**上（切片 1 删旧编排 / 切片 2 删员工节点与派单 / 切片 3 删 Trigger 管线），
**随功能一起删除**，不再作为本项目的词汇：

| 旧词 | 为什么没了 |
|---|---|
| **图节点名 / 输出键**（`knowledge_agent` / `business_agent` / `claim_agent` / `general_conversation` …） | 意图分类与多 agent 节点已删；内核只有 3 个节点（`agent` / `tools` / `safety`） |
| **意图名**（`knowledge` / `business` / `troubleshoot` / `claim` / `transfer` / `general`） | 意图识别节点已删；内核**不问「这是什么问题」** |
| **答案融合 / `fusion_priority` / `agent_outputs`** | 答案融合已删；`safety` 是唯一出口 |
| **派单 / handoff / 员工节点 / 咨询回环 / 身份档（`current_employee` / `transfer_to_employee` / `handoff_to` / `chief`）** | 切片 2/4 删除；跨角色协调改为**中心型多智能体委派**（见「智能体与委派」） |
| **诊断报告 / 诊断 ReAct 门** | 切片 1 删除；HITL 现在是内核的 `ask_user` 工具 |
| **判定层（System One）在生产路径** | 生产路径已无判定层；只保留在教学包 `app/learn/l5_typed_judgment/_impl/` |
| **触发器 / Trigger 收件箱 / 投机执行 / Watchdog 两级过滤** | 切片 3 删除 |
| **领域画像（`DomainProfile`）/ 岗位 profile** | 切片 1 删除；改为**领域包**声明 |
