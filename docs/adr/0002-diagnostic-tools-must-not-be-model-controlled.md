# ADR-0002：工具的安全参数不可由模型控制

- **状态**：已采纳（2026-09-30）
- **影响范围**：`app/agents/diagnostic_tools.py`、`app/agents/diagnostic.py`
- **相关**：[ADR-0001](0001-retrieval-scope-must-be-explicit.md)、`CONTEXT.md`

---

## 背景

`read_file_tool` 与 `search_code_tool` 把 `repo_path` 暴露为工具参数。
`file_path` 有完整的穿越校验（拒绝绝对路径、拒绝 `..`、校验 symlink 解析结果），
但**校验的是"`file_path` 落在 `repo_path` 之内"，从不过问 `repo_path` 本身指向哪**。

于是 `repo_path="C:\Users\<user>\.aws"` + `file_path="credentials"`
通过全部校验，模型可读进程能读的任何文件。
这条路径与文档权限无关 —— **不需要绕过任何权限模型**。

同时 `search_kb_tool` 的检索范围也曾是模型的自由度（实际是"工具层拿不到 state
就不传"，结果等于不过滤，见 ADR-0001）。

---

## 决定

### 1. 仓库根不再是工具参数

`search_code_tool(query, repo_scope, max_results)`、
`read_file_tool(file_path, start_line, end_line)`。
仓库根固定为 `settings.CODE_REPO_PATH`。

**为什么不是"校验它是否在允许列表里"**：允许列表需要有人记得写，
而且每个新工具都要记得引用它。参数不存在则无需任何人记得 ——
安全性来自**结构**而不是**纪律**。

部署形态（单租户）由维护者确认：整个部署只有一个代码仓。
若将来改多租户，本 ADR 的结论不足以隔离，需要部署层隔离 ——
届时应重新评估，而不是放宽这个参数。

### 2. 检索范围在构造期闭包注入

`build_diagnostic_tools(permitted_doc_ids)` 构造工具集，
`search_kb_tool` 的 `args_schema` 只有 `query`。

实测（langchain 1.4.2）：

| 机制 | 结论 |
|---|---|
| `bind_tools(..., **kwargs)` | **无 partial 支持**，kwargs 进模型不进工具参数 |
| `functools.partial` + 收窄 `args_schema` | 可行：未知键**静默丢弃**、闭包值胜出，模型看不到也改不了 |
| `InjectedState` / `InjectedToolArg` | 可用但本处不适用（诊断路径不走工具节点，见下） |

选闭包而非 `InjectedState`：`DiagnosticAgent` 的 KB 快速通道直接
`tool.invoke()`，不经过 LangGraph 的 ToolNode，闭包在两条路径上都成立。
若将来把诊断改成纯 `ToolNode` 驱动，可换成 `InjectedState`。

### 3. 工具实现必须同步可调用

`search_kb_tool` 的实现保持**同步**。只给 `StructuredTool` 传 `coroutine=`
时，`tool.invoke()` 会抛 `NotImplementedError`（同步调用不支持）——
而 KB 快速通道正是同步调用，那条通道一崩整个故障排查都进不去。
`ReAct` 的 ToolNode 同样能调同步工具（在线程池里跑），同步实现两边通用。

> 这条是被测试抓到的：先写了 `coroutine=`，`test_model_cannot_override_a_bound_scope`
> 直接报 `NotImplementedError`。**替身与生产契约不一致 = 假绿**，AGENTS.md §14 已记同源教训。

---

## 后果

- `search_code_tool` / `read_file_tool` 的 schema 变小，模型可填字段更少 —— 这是收紧不是退化。
- 工具 docstring 不再描述 `repo_path`，`diagnostic_prompt.py` 里的工具清单同步更新
  （prompt 里留着旧签名会让模型去填一个不存在的参数）。
- 测试从"传 `repo_path` 指向临时仓库"改为"patch `settings.CODE_REPO_PATH`"——
  契约变了，测试必须跟着变，否则测试在守一个已经不存在的用法。

---

## 评审追加：`search_knowledge_tool` 也必须走闭包（2026-09-30 评审发现）

第一版实现给 `registry.py` 的 `search_knowledge_tool` 加了
`permitted_doc_ids: list[str] | None = None` —— 也就是**把它做成了一个可选参数**。
两轴评审都把它标为硬违规，三个理由：

1. **与本 ADR 自相矛盾**：`args_schema` 里出现 `permitted_doc_ids`，等于给模型一个
   "关掉过滤"的开关。`tool_dispatch.build_dispatcher` 用
   `getattr(t, "func", None) or getattr(t, "_run", None)` 取原始可调用对象做签名检查，
   所以**写在 `@tool` 签名里就是模型可见**。
2. **与 ADR-0001 矛盾**：那里写的是"新增**必填**参数"，而这个缺省值恰恰是宽松态。
3. **自我拆台**：同一函数的注释写着"想不过滤就必须写出来，漏传一眼可见"，
   而上面三行的签名恰好允许不写。

现在改成与诊断工具同一套做法：`build_search_knowledge_tool(scope)` 工厂 +
只暴露 `query` 的 `args_schema`；`builtin_tools()` 里那个无范围实例明确标注为
"仅用于列出工具名，**不要直接执行**"。

> 教训：把一个安全参数"加到签名上"看起来像是显式化了，但它同时把它交给了模型。
> 显式的正确形式是**闭包注入**，不是**多一个参数**。

`tests/test_recall_scope_policy.py::test_registry_retrieval_tools_hide_the_scope_from_the_model`
锁住这一点：registry 暴露的两个检索工具，schema 里都不得有 `permitted_doc_ids`。

## 评审追加：守卫的"自检"必须调用真实判定函数

本轮还发现两条**假绿**的守卫自检：它们把谓词在测试里**重写了一遍**，
而不是调用真实的守卫函数。真守卫坏掉（返回 `[]`）时它们照样绿 ——
守卫生效，却与它宣称要守的东西脱钩。已改为往真实 `app/api/` 投一个"金丝雀"文件，
让真实守卫去扫它。

同样的问题在 `test_hybrid_retrieve_reports_its_exempt_paths`：它断言的是
源码里出现过 `"scope_exempt_paths": scope_exempt_paths` 这串文本 ——
任何含该字符串的注释都能让它通过。已改为真跑一次 `hybrid_retrieve`（五路全 mock），
断言返回值里真的有这个键。

