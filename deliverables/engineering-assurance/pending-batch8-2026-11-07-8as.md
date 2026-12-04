# 待补测第八批（Edit 恢复收口）· 批次 8-AS（2026-11-07）

> 迭代批次。8-AR 的 Edit 恢复登记漏登的 3 条换强变异（last_action/active_task_count/degraded）
> + 8-AQ 设计的 6 条已有变异的证据快照合并入账。

## 1. 结果

| 指标 | 8-AR 末 | **8-AS 末** |
|---|---|---|
| 变异注册表 | 1105 | **1108**（+3 换强变异，check-anchors 全健康） |
| 待补测 | 388 | **370**（8AS 快照 48 用例清算） |
| 证据快照 | 8AG~8AR（8 份） | + **8AS**（9 变异/48 用例） = 9 份 |
| mypy | 0 | **0** ✓ |

## 2. 3 条换强变异（Edit 恢复登记，3/3 --only RED）

| 变异 | 用例 |
|---|---|
| office 的 last_action 恒返回字典 | TestHonestyAboutLiveness::test_last_action_is_null_when_never_acted |
| office 的 active_task_count 恒 0 | TestWorkStateMapping::test_active_task_count |
| office 的 degraded 判定摘除 | TestDegradationIsNotIdle::test_healthy_response_is_not_degraded |

加上 8-AR 已证的 6 条（排序/unknown 吞 idle/404/await_reply + 8-AO 排序键/空输入），
**office_endpoint 全部 15 条 + chief_consult 部分用例的实测证据已入合并视图**。

## 3. exempt 命中提示行加固（build_expansion 机制层）

`build_expansion` 命中 kind=pending 的 exempt 条目时打 ℹ️ 提示行——区分人工登记与
机器误标，实测输出 393 条提示行（每条正确标识来源文件与用例）。

## 4. 账目

- 注册表 1105 → **1108**（+3），check-anchors 全部恰好命中 1 次
- 待补测：388 → **370**（8AS 快照 48 用例清算）
- 矩阵：130 文件/526 登记/396 豁免/370 待补测
- ci.yml @budget **1108** 回填 + 8-AS 诚实账目

## 5. 验证

大域测试（health/actions/tasks/graph/retrieval/observability/evaluation/
main/dashboard/rrf）+ 主套件 + evaluation/learn + multihop —— 见提交信息。
mypy **0** ✓ ruff ✓ 矩阵/预算/exempt 守卫 ✓
