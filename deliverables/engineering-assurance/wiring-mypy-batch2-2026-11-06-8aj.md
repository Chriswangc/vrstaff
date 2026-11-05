# wiring 待补测清算 + mypy 二批消化 · 批次 8-AJ（2026-11-06）

> 迭代批次。8-AI 留下的两条队列：wiring 浮出的 9 条待补测（同文件同 fixture）+
> mypy 剩余 109（arg-type 50 / assignment 28）。

## 1. wiring 9 条一对一清算（待补测 416 → 407）

每条待补测用例配一条**专属变异**（一对一，不与既有变异打红同一条），
9/9 --only 实跑 RED，证据入 `8AJ-mutation-case-map.snapshot.json`：

| 用例 | 变异 | 红的原理 |
|---|---|---|
| test_mcp_exception_marks_the_action_failed | 渲染先行（FAILED 判定后置） | 失败被吞成成功文本——历史真缺陷形态 |
| test_context_is_restored_after_scope | scope 退出不复原 contextvar | 污染调用方后续判断 |
| test_missing_context_raises | 无上下文放行（if False） | 动作失去归属，审计无从查起 |
| test_approved_high_risk_reaches_mcp | 审批通过也拒 | 审批闸误伤合法执行 |
| test_external_declared_risk_waits | requires_approval 恒 False | EXTERNAL 绕闸 |
| test_self_approval_is_blocked_at_the_tool_layer | 自审批不拦 | 发起人自批 |
| test_undeclared_risk_waits_and_never_calls_mcp | 未声明降 READ | **缺省宽松=静默越权**（历史真缺陷形态） |
| test_action_row_is_written | 审计行 server_id 丢成空串 | 归属错位 |
| test_second_identical_call_replays | 幂等查表摘除 | 同键重复执行 |

**过程账**：①两条变异首登时锚点错位（`if ctx is None` 缩进 4 空格非 8；
§206 raw `\n` 又犯一次）——check-anchors 当场抓回；②"未声明降 READ"是
8-AG 之前记录过的历史真缺陷形态，变异证明守卫在岗。

## 2. mypy 二批：109 → **86**（累计 143 → 86，-57）

| 文件 | 修法 |
|---|---|
| `actions/bus.py`（10→0） | `_resume_after_approval` 的 action_id assert 收拢（动作行必有主键，8 条 arg-type 一处清）；自检 base dict 显式 `dict[str, Any]`（**base 展开的 object 面） |
| `graph/escalation.py`（5→0） | 自检 cases 显式 `list[tuple[str, dict[str, Any]]]`（**kwargs 展开面）+ `_unused_agents` 元组收拢 |
| `api/chat.py`（10→0） | **语义澄清**：两个流式辅助函数的 `user: UserContext = None` 是设计内合法态（体内各用点早有 `if user else` 防御，None=匿名态）→ 标注 `UserContext \| None`；唯一裸用点 `ensure_conversation(user_id=user.id)` 补同款防御；`history` 同款 |
| `actions/resume.py`（7→0） | 自检块 get_task/find_pending/get_action 的 None 防御（assert 收拢） |
| `retrieval/mcp_client.py`（6→0，8-AI 起） | 显式 qn 导入族/`Missing return`（stub 分支补 return）等 |
| `evaluation/runner.py`、`utils/code_search.py`、`agents/entity.py` 等 | 同族标注修正 |

⚠️ 途中两次自伤被工具当场抓回：`Any` 漏导入（ruff F821）×1；
`user` 必传化破坏测试 2 参调用（语义澄清回退为可选+防御）——
**工具链在岗的证据，也是"每清一组就验证"纪律的价值**。

## 3. 账目

- 注册表：1066 → **1075**（+9），check-anchors 全部恰好命中 1 次
- 待补测：416 → **407**（-9）；矩阵 130 文件/523 登记/431 豁免
- mypy：109 → **86**（剩余：arg-type ~37 / assignment ~24 / index 8 …——下一批继续）

## 4. 验证

域测试（health/actions/tasks/graph/retrieval/main/observability/rrf）
+ 主套件全量 + evaluation/learn + multihop 闸 —— 见提交信息（最终数字）。
mypy CI 接线仍留待超时预算批次。
