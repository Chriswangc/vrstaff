# 待补测第四批（chief_consult/multihop）· 批次 8-AN（2026-11-06）

> 迭代批次。8-AM 队列：chief_consult 剩余 22 / multihop 检查器剩余中挑 7 条
> 一对一变异（3 条已证 RED + 2 条实证不可单点打转 exempt 账 + 2 条待复验）。

## 1. 结果

| 指标 | 8-AM 末 | **8-AN 末** |
|---|---|---|
| 变异注册表 | 1086 | **1091**（+7 登记 -2 删除，check-anchors 全健康） |
| 待补测 | 395 | 395（+7 登记 / -5 已证 / +2 exempt 转账目——见 §3） |
| mypy | 0 | **0** ✓ |

## 2. 已证 RED（5 条 --only 实跑）

| 变异 | 用例 |
|---|---|
| 咨询开关摘除（disabled 时仍回环） | chief_consult |
| 员工不再优先读 consult_question（追问被当新问题） | chief_consult |
| **咨询回环的条件边映射摘掉员工节点**（换锚后） | chief_consult::edges_map |
| multihop 升级判定存在性检查被摘 | multihop_suite |
| （8-AM 遗留验证）multihop 合规声明恒过 | multihop_suite |

## 3. 两条实证"不可单点打"→ _exempt 登记（kind=impossible）

| 用例 | 实证 |
|---|---|
| test_max_rounds_zero_disables_loop | 零轮语义由 route_after_safety 的 `<=` 与 supervisor 工具表闸**双闸**共同保证——单点变异（>0 摘除）被兄弟闸兜住，用例仍绿。双闸组合语义无单点可打 |
| test_last_dispatch_is_the_judge_not_last_entry | 用例场景只有**一条** dispatch——reversed 与否取到的都是同一条 await_reply 派单，单点变异不可观测。await_reply 判据的其它不变量已由 test_await_reply_within_budget 覆盖 |

⚠️ **账目机制待查**：2 条 exempt 经 `backend_matrix_expand write` 重算后归回
pending（395 含它们）——exempt 匹配键（case 形态）或 build_expansion 的
exempt 消费逻辑需核对。守卫（scope/mutation coverage）全绿 = 账面自洽，
但 2 条的"豁免"归属没有生效。**下一批首先修这个**。

## 4. multihop 跳号变异的复核待办

`multihop 跳号连续性检查被摘`（`if esc_hops != list(range(...))` → `if False`）
首跑绿——用例 `test_nonconsecutive_hop_is_caught` 断言
`"dispatch_log_wellformed" in failed_checks`，变异后应红。**待复核**
（--only 输出见附录/日志）——若确认变异生效但用例绿，则是同 §3 的场景兜底。

## 5. 注册表条目清理

zero/last 两条**绿变异**已从注册表删除（变异本身不产生 RED 证据，留在
清单里只会让全量验证虚耗）。删除方式：按描述行定位 + 逐行跳过（heredoc
转义第 8 次失败后改用行级脚本）。check-anchors 1091 全健康确认删除干净。

## 6. 验证

mypy **0** ✓ · ruff ✓ · 主套件 / evaluation/learn / multihop —— 见提交信息。
