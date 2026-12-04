# 待补测第七批（Edit 登记恢复）· 批次 8-AR（2026-11-07）

> 迭代批次。8-AQ 的 6 条变异设计因 heredoc 转义第 10 次吞坏 verify 脚本而
> git 回滚——本批用 **Edit 工具逐条**重新登记（固化纪律的第一次实战），
> 其中 2 条在实跑后发现没打中要害，换强变异后再证 RED。

## 1. 结果

| 指标 | 8-AQ 末（回滚后） | **8-AR 末** |
|---|---|---|
| 变异注册表 | 1101 | **1107**（+6，check-anchors 全健康） |
| 待补测 | 388 | 383（8AP 快照 19 用例清算） |
| mypy | 0 | **0** ✓ |

## 2. 6 条变异（4 条首跑 RED + 2 条换强变异后 RED）

| 变异 | 用例 |
|---|---|
| office 概览的 employee_id 排序被摘 | TestOfficeEndpointShape::test_sorted_by_employee_id |
| office 的 unknown 态被吞（端点层） | TestWorkStateMapping::test_terminal_task_is_idle |
| office 详情的 404 被摘 | TestOfficeDetail::test_unknown_employee_is_404 |
| consult 派单的 await_reply 标记被摘 | TestConsultLoopBudget::test_await_reply_within_budget |
| office 的 active_task_count 恒 0 | TestWorkStateMapping::test_active_task_count |
| office 概览的 last_action 恒返回字典 | TestHonestyAboutLiveness::test_last_action_is_null_when_never_acted |

**换强变异 ×2**（首版变异在用例构造下不可观测）：
- `active_task_count 回退 len(active_tasks)` —— 用例只造 1 条任务 ⇒
  len == sum 恒成立 ⇒ 改**恒 0**（聚合计数被吞）。
- `伪造 inflight 键` —— 用例断言的是 last_action 语义 ⇒ 换
  `last_action 恒返回字典`（从未行动也谎报行动过）。

## 3. 过程账

- **Edit 登记一次成功**：6 条 --only 全部正常执行（无一转义事故）——
  8-AQ 的 heredoc 灾难对比印证纪律价值。
- 2 条绿变异换强变异后再证 RED——"变异在用例构造下不可观测"的
  处置模板：**换强变异或 _exempt**（本轮 2 条均可换强，未用 _exempt）。
- 证据快照 `8AP`（19 用例）入合并视图；矩阵 130 文件/523 登记/409 豁免/
  **383 待补测**。
- @budget 1101 → **1107** 回填 + 8-AR 诚实账目。

## 4. 验证

主套件 / evaluation/learn / multihop —— 见提交信息。
mypy **0** ✓ ruff ✓ 矩阵/预算/exempt 守卫 ✓
