# ADR-0001：检索范围必须显式传，且每条召回路径都必须读

- **状态**：已采纳（2026-09-30）
- **影响范围**：`app/retrieval/graph_rag.py`、`app/agents/diagnostic*.py`、`app/agents/troubleshoot.py`、`app/agents/tools/registry.py`、`data/seed_data.py`
- **相关**：[ADR-0002](0002-diagnostic-tools-must-not-be-model-controlled.md)、AGENTS.md §8.1 / §14.1.1
- **术语**：见 `CONTEXT.md`

---

## 背景

一次架构巡查（候选 A：把浅 module 变深）在核对 `permitted_doc_ids` 时，
发现同一条权限链上有三个洞，分属三个不同的严重度等级。

**P0 · 任意文件读（与检索无关）**
`read_file_tool` 校验了 `file_path`（拒绝绝对路径与 `..`），
但 `repo_path` 本身是 LLM 可填的工具参数且**从未校验** ——
`code_search.py:55-60` 只对 `repo_root` 做存在性检查，`:270` 随后从中读取。
`repo_path="C:\Users\<user>\.aws"` + `file_path="credentials"` 通过全部检查。
这条路径**不需要绕过任何文档权限**。

**P1a · 召回路径从未读过范围**
`permitted_set` 只出现在 `graph_rag.py` 的向量/BM25/图谱三路。
WeKnora（`:337`）与扩展源（`:414-447`）在任何 scope 下都不引用它，
而 `WEKNORA_ENABLED` 默认 `True` 且指向真实外部知识库。
影响面比 P1b 大：**每一次权限完全正确的调用**都会带上未过滤的外部内容。

**P1b · 调用点漏传范围**
`diagnostic_tools.py:96` 不传 `permitted_doc_ids`，取缺省 `None` = 不过滤。
后果比"进 prompt"更严重：`diagnostic.py:110-114` 把结果**逐字拼进
用户可见答案**，全程不经过 LLM，`safety.py` 也不处理文档正文。

**P2 · 种子 FAQ 生效公开、声明空白**
faqs 在 `[]` 下照常返回，因为过滤代码只处理 `source_tag == "doc"`；
而 `seed_data.py` 给 faqs 写的元数据里**没有任何权限字段**。

---

## 为什么之前没被发现

§8.1 把两件不同的事混成一条"三态语义"规则，于是两个洞都从它底下漏过去：

1. **每个调用点都必须传范围**（漏 = 静默放宽）
2. **每条召回路径都必须读范围**（传了但没人用）

只守 1 漏掉 WeKnora；只守 2 漏掉诊断工具。
原有的 `test_permissions_semantics.py` 只参数化了 4 个业务 agent 模块 ——
它能验证"传的值有没有被改写"，却看不见**不在它列表里的调用点**。

更讽刺的是：§8.1 写着"`None` 的唯一合法来源是 `registry.py` 的
`search_knowledge_tool`"，而该函数在 `app/` 内**零调用方** ——
被当作唯一守卫的规则，守的是一条从不执行的代码路径；
真正会执行的诊断工具反而在漏传，且无人记录。

---

## 决定

### 1. `permitted_doc_ids` 改为 keyword-only 必填，无默认值

它的缺省值恰好是**宽松**的那一态，于是"忘了传"与"显式要全量"在代码里
完全同形。现在漏传是 `TypeError`，两者在 diff 里一眼可辨。

### 2. 不保留"无限制"层

`None` 仍然是合法值（确实没有用户上下文的内部调用需要），
但必须由每个调用点**显式写出**。没有例外需要登记，也就没有例外会被忘记。

### 3. 工具层的范围在构造期闭包注入

诊断工具由 `build_diagnostic_tools(permitted_doc_ids)` 构造，
`search_kb_tool` 的 `args_schema` 只暴露 `query`。
范围在闭包里，模型**看不到也改不了**（实测 langchain 1.4.2：
未知键被静默丢弃、闭包值胜出）。
选闭包而非 `InjectedState` 的原因：诊断路径目前不走 LangGraph 工具节点，
而是 `create_react_agent` + 直接 `.invoke()`，闭包两条路径都成立。

### 4. 豁免必须声明且可观测

新增 `RECALL_SCOPE_POLICY`：每条召回路径登记 `scoped` 或 `exempt`，
`exempt` 必须写明理由。有 scope 时，豁免路径经返回值 `scope_exempt_paths`
暴露。**豁免本身不是缺陷，静默豁免才是。**

### 5. 种子 FAQ 声明为公开

`seed_data.py` 写 `is_public: true` / `security_level: "public"`，
豁免理由记在 `FAQ_SCOPE_POLICY`。生效与声明终于一致。

### 6. 仓库根不可由模型指定

单租户下仓库只有一个，改为固定 `settings.CODE_REPO_PATH`。
**让模型无法指定，比校验它是否在允许列表里更不容易漏** ——
允许列表需要有人记得写，参数不存在则无需任何人记得。

### 7. 两条不变量各有守卫

- `tests/test_recall_scope_policy.py::TestNoCallSiteOmitsScope` ——
  AST 遍历 `app/**`，任一调用点漏传即失败
- `TestRecallScopePolicy` —— 新增召回路径未登记策略即失败

---

## 被否决的替代方案

- **保留"无限制"层并修好两个调用点**：更小的 diff，但"工具层没有权限上下文"
  这个理由经查**对整个系统都成立**（WeKnora 完全不看 scope），
  说明那不是例外而是现状。保留它等于保留一个宽松缺省，三个调用点已经各找出一个理由用它。
- **把范围做成值对象 `RetrievalScope`**：比必填参数更深（删除测试：删掉后
  "哪个 `None` 合法"会重新散落到 N 个调用点）。但工作区有近 200 项未提交改动，
  不适合在检索签名上再引入一个新类型。**留作后续。**
- **把 P0 混进这次重构**：不同严重度等级、不同审阅重点。分开做。
- **给 faqs 建权限模型**：预置知识对所有人相同，凭空造一套权限是过度设计。
  但已写明：若将来要承载团队专属内容，必须同时给 `doc_id` + 权限字段并去掉豁免。

---

## 后果

- 签名变更只影响 2 个文件（`diagnostic_tools.py`、`registry.py`）；
  4 个业务 agent 本来就合规。
- `search_knowledge_tool` 新增必填参数。它在 `app/` 内无调用方，
  但被 `tools/registry.py` 与测试使用，参数显式化让"想不过滤就必须写出来"成立。
- HITL 恢复轮（`Command(resume=...)`）不重新提供 scope，scope 来自 checkpoint。
  诊断 agent 每轮由 `troubleshoot` 节点新建，闭包绑定的是该轮的 state，
  恢复轮同样正确。

## 尚未验证 / 需人工确认

- **WeKnora 泄露未对真实 KB 复现**：本项目只读码确认"不引用 `permitted_set`"，
  没有带凭据跑 `kb.kedongnet.com`。修复后需实测外部内容确已纳入预期策略。
- **P0 修复只验证了工具层**：`read_file_tool` / `search_code_tool` 已用探针证明
  模型提供的 `repo_path` 不再生效（被忽略）且正常读取与穿越拦截均正常。
  若将来改为多租户，`CODE_REPO_PATH` 白名单不足以隔离，需要部署层隔离。
- **诊断记忆的潜在风险已记录未修**：`diagnostic_memory` 集合写入时无
  `user_id`/`team_id`，Neo4j Document 节点也缺权限属性，而
  `retrieval_filter.py:151-154` 让缺 `source_doc_ids` 的节点恒可见。
  **今天没有任何生产代码读这个集合**，所以无害；
  一旦有人加 reader 就会变成跨用户越权。
