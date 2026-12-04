# ADR-0003：文档行的权限投影只有一个实现

- **状态**：已采纳（2026-09-30）
- **影响范围**：`app/permissions/row_adapter.py`（新增）、`app/permissions/checker.py`、`app/api/{chat,graph,documents}.py`
- **相关**：[ADR-0001](0001-retrieval-scope-must-be-explicit.md)、[ADR-0002](0002-diagnostic-tools-must-not-be-model-controlled.md)、AGENTS.md §8、`CONTEXT.md`
- **前置**：ADR-0001 修好了检索侧（"谁能**检索**什么"），本 ADR 修数据侧（"什么**算**公开"）

---

## 背景

`checker.check_document_permission` 读 `doc["status"]`，而 `documents` 表的列名是
`doc_status`。这层翻译曾由 5 个 API 调用点**逐字手写**：

```
chat.py:417 · graph.py:37 · documents.py:129 · documents.py:153 · documents.py:232
```

每一处都是同一个 7 键字面量，同样的 `d.get("doc_status", "published")`。
漏掉任一处的重命名 → `status` 取默认 `"published"` → **草稿文档对所有人可见**。

复制粘贴时代价为零，漏改时代价是越权 —— 这正是它危险的地方。
更麻烦的是读代码的人看到"5 处一模一样的字面量"，事实是**一个安全边界被复制了 5 遍**。

配套还有 5 份"解析 JSON list"的实现，且**语义不一致**：

| 位置 | 语义 |
|---|---|
| `chat.py:_safe_json_list` | 严格 JSON，非法 → `[]` |
| `graph.py:_safe_json_list` | 与上一份**逐字相同** |
| `documents.py:json_loads` | 与上两份**逐字相同** |
| `ingest.py:_parse_id_list` | 宽松：接受逗号分隔裸串 |
| `retrieval_filter.py:_as_id_list` | 宽松，且接受 list/tuple/set |

字段是 `read_deny_user` —— **黑名单**。解析失败返回 `[]` 意味着
"黑名单为空 = 所有人都能看到"，即失败方向落在**宽松**那一侧。
两种语义混在一起，意味着同一份数据在不同调用点可能得到不同解释。

## 为什么原来没被发现

`test_permissions_semantics.py` 只测"传下去的值有没有被改写"，
测不到"这个字面量是不是手写的"。§8.1 已经因为同类原因漏过两个洞（见 ADR-0001），
这是同一个失败模式的第三次出现。

---

## 决定

### 1. 新增 `permissions/row_adapter.py`

`to_checkable_doc(row, *, context="") -> dict` 成为投影的唯一实现。
`context` 只用于日志定位（非法 `read_deny_user` 时能指出是哪篇文档）。

interface 是 `row -> dict` 而不是 `rows -> permitted_ids`：
调用方不止一种用途，有的算检索白名单，有的只问"这个人能看这篇吗"。
把判定也塞进来会让 interface 变胖（还要 user 字典），而且表达不了
"我想拿投影结果做别的事"。判定留在 checker，投影归 adapter。

### 2. 读取侧解析严格；写入侧宽松留在原地

统一到 `parse_id_list`（严格 + 非法值记 warning）。
`ingest.py::_parse_id_list` 的宽松语义**保留在写入侧** ——
人工填写的值需要容错，但这个容错**不该顺着读进权限判定**。
写入宽松、读取严格本就是正确的不对称，合成一份反而把写入的容错带进了权限判定。

### 3. 缺 `status` 键 = 无权

`checker.py` 原来是 `doc.get("status", "published")`。
缺省站在宽松那一侧，与 ADR-0001 删掉的 `permitted_doc_ids=None` 是同一类味道。
adapter 保证该键存在；键缺失只可能来自绕过 adapter 的手写调用点，
那正是最该拦下的情况。（管理员也不绕过：缺字段是数据问题，不是权限问题。）

### 4. 两条守卫

- **形状守卫**：AST 扫 `app/api/**`，任何同时含 `"status"` 与 `"security_level"`
  的 dict 字面量即失败。禁**形状**而非标识符 —— `PermissionsUpdate.doc_status`
  是权限更新接口的请求字段，按标识符拦会直接打断该功能。
- **接线守卫**：5 处必须真的在调 `to_checkable_doc`（防"删了没换"和"换了没删"）。

> 守卫用 AST 而非字符串匹配：第一次写成搜子串，结果"解释为什么删掉它"的注释
> 自己把守卫弄红了 —— 守卫生效，但红的原因与它宣称要守的东西无关。

---

## 被否决的替代方案

- **让 `compute_permitted_doc_ids` 直接吃原始行**：会把投影和判定混进同一函数，
  interface 变胖，且 `documents.py` 有两处用途并非算白名单，表达不了。
- **只用接线守卫**：漏得更多 —— 它只能守住"已接上 checker 的调用点"，
  而手写字面量往往正是为了接 checker 才写的。
- **上 typed dict / pydantic 模型**：理论上更彻底（手写字面量在类型检查时不成立），
  但项目当前没跑类型门禁，加了也不生效，属于 §8.2 反对的"僵尸配置"。
  先用能真正变红的 AST 守卫。
- **把测试里的手写 7 键字典也迁到 adapter**：`test_chat_retrieval_filter.py` 等
  构造的是 **checker 的输入契约**，属于 checker 的单元测试，刻意与投影解耦是好的。
  守卫只扫 `app/api/**`，不影响它们。（这一点纠正了我最初"迁移测试"的判断 ——
  我担心的冲突并不存在，因为守卫范围本就不含 tests/。）

---

## 后果

- 5 处逐字字面量 → 1 个函数；5 份解析器 → 读取侧 1 份 + 写入侧 1 份（语义不同，各有其位）。
- **前端契约零影响**：响应体仍从原始行构造，前端仍读 `doc_status`。
  已由 `TestApiResponseContractUnchanged` 锁定这条。
- 新增文档权限字段时，投影只改 `row_adapter.py` 一处，
  且新调用点漏接会被守卫拦下 —— 复制粘贴的代价不再为零。
- `documents.py:json_loads` 删除后，4 个 import 它的测试改指 `row_adapter.parse_id_list`；
  断言全部保留，只改 import 路径。

## 尚未验证

- 没有端到端复现"漏掉重命名 → 草稿对非作者可见"。`to_checkable_doc` 有单测锁住
  `status` 取自 `doc_status`，但"这在生产确实是活跃漏洞"仍属读码推断 ——
  要证明需造一个 `doc_status='draft'` 的文档并用非作者账号请求。
- WeKnora 那条（ADR-0001）依旧未对真实 KB 复现。
