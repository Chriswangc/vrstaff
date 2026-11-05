# mypy CI 接线 + 待补测第三批 · 批次 8-AM（2026-11-06）

> 迭代批次。8-AL 评估齐备的两件事落地：mypy CI 接线（方案 §4）+ 待补测第三批
> （chief_consult 回环 5 条 + front_desk 1 条 + multihop 检查器 2 条）。

## 1. mypy CI 接线（ci.yml 新增独立 job）

- `mypy-typecheck` job：**jobs: 后第一位**，`timeout-minutes: 15`（实测全量
  7-9 分钟），步骤 = checkout + setup-python 3.11 + `pip install "mypy>=2.4"`
  （不装运行时依赖——`[tool.mypy]` 的 `ignore_missing_imports` 放行）+
  `python -m mypy`（cwd=backend）。**每次 push 都跑**（轻量、类型回归即时可见）。
- **无连带验证**：`test_ci_timeout_budget_guard`（只管**变异矩阵 job** 的
  条数/上限）+ `test_mutation_shard_guard` + `test_mutation_conclusion_guard`
  = **36 passed** ✓；ci.yml yaml.safe_load 语法 ✓；@budget 块未触碰。
- 运行时依赖不装的前提下 mypy 能分析全仓 = `[tool.mypy]`
  `ignore_missing_imports` 的既有设计——接线后它从"本地工具"变成"回归防线"。

## 2. 待补测第三批：8 条一对一变异（待补测 403 → **395**）

| 用例（chief_consult/multihop/front_desk） | 变异 | 红的原理 |
|---|---|---|
| test_consult_dispatch_carries_employee_question_await | consult 派单不带转述问题 | 员工不知道主管在问什么 |
| test_budget_exhausted_goes_to_fusion | 预算判断恒 True | 回环无硬顶 |
| test_budget_exhausted_strips_consult_tools | and 链塞 True（耗尽不摘工具） | 双闸的 supervisor 侧失效 |
| test_employee_clears_consult_question_after_answering | 消费不清空 | 跨轮残留（AGENTS §8 纪律） |
| test_replies_are_injected_into_prompt | reply_lines 摘空 | 员工答复不进综合作答 |
| test_handoff_back_to_front_desk_is_rejected | dst 校验摘除 | 转交链无效弹跳 |
| test_hop_budget_overrun_is_caught | rounds <= max_rounds 恒 True | 超轮不被抓 |
| test_missing_disclaimer_is_caught | ok_disc 恒 True | 缺声明不被抓 |

9/9 实跑 RED（含 8 条本批 + 无新增失败），证据入 `8AM` 快照（8 用例），
矩阵重建（130 文件/523 登记/419 豁免/**395 待补测**）。

**排障过程账（转义泥潭第 5-7 次，全部被 check-anchors 当场抓回）**：
① heredoc 的 `\\n` 被 bash 展开成真实换行截断 raw 字符串（§206 同族）；
② `\"` 在 raw 串里落盘成 `\"` 字面 → 语法错；③ `\\1` 多层转义导致
_mutate 的 indent 回填失效；④ 锚点缩进 4/8 空格写错 ×2。⇒ **结论固化**：
verify 脚本条目的 pattern/replacement 一律**只用 Edit 工具**写（读真实字节
后照抄），heredoc/脚本内嵌不再用于写注册表。

## 3. shard 0/6 抽样复核（③）

--shard 0/6 实跑：**在本机中止** —— 基线第 6/6 块（前端 vitest 用例）
因 react-dom 开发版 console error 崩溃（`基线就红, 变异验证无意义`），
全部条目按 fail-closed 跳过（无一误判）。这是**本机前端基线环境问题**
（非 8-AM 引入——本批未动前端运行时），如实记录不放行。
**全量复核由 CI 的 workflow_dispatch 手动档承担**——那正是该 job 的设计
用途（`重算预算 / 大改注册表后自证`），本批正是"大改注册表"（1075→1086）。
本批 12 条新增/更新变异的能红证明已由 --only 逐条完成（9+3 条全 RED）。

## 4. 账目

- 注册表 1078 → **1086**（+8），check-anchors 全部恰好命中 1 次
- 待补测：416 → 407（8-AJ）→ 403（8-AK）→ **395**（8-AM）
- ci.yml @budget **1078 → 1086** 回填 + 8-AM 诚实账目（主套件首跑 3 failed
  = 预算守卫抓条数漂移——8-AM 忘了回填，**预算守卫当场抓回**，机制在岗）
- mypy：**0**（全绿基线 + CI 接线防回潮）
- ci.yml：+1 job（不触碰 @budget 块）

## 5. 验证

预算/shard/conclusion 守卫 **36 passed** ✓ · yaml.safe_load ✓ ·
矩阵守卫 **23 passed** ✓ · 8/8 变异 RED ✓ · mypy 0 ✓ · ruff ✓ ·
主套件/evaluation/learn/multihop —— 见提交信息。
