# CONTEXT.md — VRstaff 领域词汇

> 领域语言的第一真相源。**一个概念一个名字**，前后端共用。
> 记录背景与权衡的决定见 `docs/adr/`；本文件只管"这个词指什么"。
>
> 创建于 2026-09-30（权限链修复时把散落在注释里的概念收拢到一处）。

---

## 图节点名（Node Name）vs 输出键（Output Key）

**这是两套命名空间，不要混。**（ADR-0004）

| | 取值 | 谁在用 |
|---|---|---|
| **图节点名** | `knowledge_agent` `business_agent` `troubleshooting` `claim_agent` `general_conversation` | `add_node()`、`ANSWER_STREAM_NODES`、`_AGENT_BY_NODE` |
| **输出键** | `knowledge` `business` `troubleshoot` `claim` `general` `supervisor` `final` | agent 写 `agent_outputs`、`fusion_priority` 读 |

两套名字**故意不合并** —— 它们回答不同问题（"哪些节点产 token" vs
"融合时按什么顺序取答案"）。但必须**分别声明**：

- 节点→输出键的映射，由每个 agent 用 `output_key` 类属性自己声明。
  曾经靠 `name.replace("_agent", "")` 推导，5 个里错 2 个。
- 两张白名单的一致性由 `tests/test_agent_output_keys.py` 交叉校验。

⚠️ 把节点名当输出键用过一次（`agent_outputs["troubleshooting"]` 而非
`"troubleshoot"`），后果是 HITL 恢复轮的追问**永远不被 fusion 读到**，
用户只看到兜底文案。写 `agent_outputs` 之前先确认自己在写哪个命名空间。

另有一套独立的 **意图名**（`knowledge` / `business` / `troubleshoot` /
`claim` / `transfer` / `general`），与上面两套都不同 —— 前端的
`INTENT_COLOR` / `INTENT_LABEL_FALLBACK` 查的是它。别拿它当节点名用。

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
| `weknora` | 外部企业知识库，返回项没有本系统 `doc_id`，无从按范围过滤；单租户下视为全员可见 |
| `extension` | 用户在 UI 自行配置的 MCP/API 源，由配置者自己决定可见范围 |
| 种子 `faqs` | 预置 FAQ，全员共享（元数据已标 `is_public: true`） |

## 可判定文档（Checkable Doc）

投影之后、判定之前的那份字典 —— `permissions.row_adapter.to_checkable_doc(row)`
的唯一输出，也是 `check_document_permission` / `compute_permitted_doc_ids`
唯一接受的输入形状。

**承重的一步是重命名**：`status` 取自数据库列 `doc_status`。
漏掉它 → `status` 取默认 → 草稿文档对所有人可见，且不报错。

**它的输出不进 API 响应。** 响应体一律从原始行构造，所以前端仍读 `doc_status`
（`documents.py:136` / `:145`）。把列名改成 `status` 不影响前后端契约 ——
这是"投影只服务判定"带来的好处，改名不用连带动前端。

**不要手写它。** `app/api/**` 里任何同时含 `status` + `security_level` 的
dict 字面量都会被 `tests/test_document_projection.py` 拦下。
注意禁的是**形状**不是标识符 —— `PermissionsUpdate.doc_status` 是权限更新
接口的请求字段，合法存在。

## 调用点（Call Site）vs 召回路径（Recall Path）

权限链上有**两个不同的位置**会漏，两者要分别检查：

- **调用点** —— 谁调用了 `hybrid_retrieve` / `grounded_retrieve`。
  漏 = "没传范围" → 静默放宽。由 `tests/test_recall_scope_policy.py::TestNoCallSiteOmitsScope`
  的 AST 遍历守护。
- **召回路径** —— 五路召回各自是否读了这个范围。
  漏 = "传了但没人用" → 过滤形同虚设。由 `RECALL_SCOPE_POLICY` 登记表守护。

⚠️ 只查一边，另一边照样漏。两个洞都真实发生过。

## 诊断报告（Diagnostic Report）

`DiagnosticAgent` 产出的用户可见文本。会经过
`answer_fusion` 直接进入 SSE。

⚠️ 其中可能**逐字包含**检索命中的文档片段（KB 快速通道不经 LLM），
所以诊断路径的检索范围必须与普通问答一致 —— 它不是"内部流程"。

## 代码仓（Code Repository）

**单租户**：整个部署只有一个代码仓，根目录固定为 `settings.CODE_REPO_PATH`。
Agent 的 `read_file_tool` / `search_code_tool` **不接受**模型指定的仓库根。

⚠️ 模型若能指定 `repo_path`，`file_path` 的穿越校验形同虚设 ——
校验只管 `file_path` 落在 `repo_path` 之内，不问 `repo_path` 本身指向哪。
