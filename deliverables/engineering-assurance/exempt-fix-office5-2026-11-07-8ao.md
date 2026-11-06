# exempt 归属机制修复 + 待补测第五批 · 批次 8-AO（2026-11-07）

> 迭代批次。8-AN 遗留三件：exempt 归属机制根因、待补测分批、前端 vitest
> 基线崩溃排查。**附带产出：mypy 全量 0 维持**。

## 1. exempt 归属机制：根因 + 修复（数据层）

### 根因链（三层）

1. **8-AN 时序错位**：exempt1（zero_disables）文本追加后、case 加前缀**之前**
   跑过一次 expand write —— case 无前缀 → `exempt_by_key` 匹配失败 → 走
   "既没登记也没证明"分支 → **新生成 KIND_PENDING 条目覆盖**（渲染忠实写回
   kind=pending）。
2. **`setdefault` 永不纠正**：`item.setdefault("kind", KIND_IMPOSSIBLE)` 只填
   缺省——历史上被误标 pending 的条目在 case 形态修正后**永远 pending**
   （修正 key 匹配也救不回 kind 值）。
3. **渲染保留 kind**：exempt_out 的条目原样进文件（kind=pending 落盘）。

### 修复（数据层，最小侵入）

文件级把 2 条的 `"kind": "pending"` → `"impossible"`（文本级替换，锚含
case 名）→ expand write 重算 → **归位 exempt、待补测 395 → 393** ✓。

**机制加固（留给 8-AP）**：build_expansion 命中 exempt_by_key 且
`kind == KIND_PENDING` 时打 warning 提示人工复核（数据修复应显式，
不应被 setdefault 静默吞）。

### 过程账（exempt 登记通道）

- `json.dumps` 重写 coverage json 会破坏字节格式（变异锚锚 json 内容 ⇒
  [8-AF] 锚 0 命中）⇒ **json 只能文本级追加**；
- 追加后 case 名需带 `Class::func` 前缀（裸函数名匹配不上）；
- 手工登记后 **必须跑一次 expand write 让 kind 归位**（本批漏了这步
  导致误判"机制坏了"——实际只是时序）。

## 2. 待补测第五批：+5 变异（待补测 393，office 簇）

| 变异 | 用例 | 红的原理 |
|---|---|---|
| 终态分组被摘（`if group is None` 摘除） | TestDeriveWorkState::test_terminal_tasks_do_not_make_busy | 终态任务被算进工作态 |
| pick_current_task 忽略 updated_at | TestPickCurrentTask::test_picks_most_recently_updated | 取首个而非最近更新 |
| queued 档被摘 | TestDeriveWorkState::test_queued_statuses | 排队被算成别态 |
| bad 判定被摘→count_by_status 空键 | TestCountByStatus::test_missing_status_skipped | 空 status 混进计数 |
| idle 推导被摘（空输入算 running） | TestDeriveWorkState::test_no_tasks_is_idle | 空输入不再是 idle |

5/5 --only 实跑 RED。**排障账 ×3**（全部被 check-anchors 当场抓回）：
锚点凭空想象（`if latest is None or _ts(...)` —— 实现是 `max(key=sort_key)`）；
缩进 12/8 空格写错 ×2；锚点子串撞两个函数的同款行（跨行锚限定函数体解决）。

⚠️ **8-AK 的 office 5 变异有 1 条张冠李戴**（"bad 判定被摘"锚
_classify_status，但 pending 用例测的是 count_by_status）——本批换锚到
count_by_status 归位。
⚠️ **office degraded 变异 3 次登记失败**（多行 pattern 的 raw `
` 被
  heredoc 展开成真换行截断字符串；`_office_employee_payload` 函数体跨行锚
  又把 verify 脚本写坏到括号配对崩坏）——git 恢复后**放弃该条**，
  `test_healthy_response_is_not_degraded` 用例留 pending 账。
  **固化纪律升级**：verify 条目含 `
` 字面转义的 pattern/replacement
  **一律用单行锚**（多行锚=踩坑），且**只用 Edit 工具写**（heredoc/内嵌
  脚本第 11 次事故）。
⚠️ **8-AP 再修一处**：换锚后 "created_at 回退被摘" 首版锚
`if latest is None or _ts(...)` 也是**凭空想象**（实现是
`max(candidates, key=sort_key)`）—— 换成 `return candidates[0]`
（排序键摘除）后用例红。教训：**锚点必须从实现读出，不能从
用例名想象**（同 §"锚点凭空想象"族）。

## 3. 前端 vitest 基线崩溃排查（③）

- **复现**：shard 0/6 的基线第 6/6 块（前端 vitest 用例）react-dom
  开发版 console error 崩溃。
- **单跑对照**：`npx vitest run`（全量 853 tests）**全绿**；officeScene
  单文件 27 tests 全绿。
- **根因**：shard 0/6 跑时**与并行 pytest 后台任务抢资源**（8-AL 收尾
  全量同时跑）——非代码缺陷。
- **处置**：shard 抽样在无并行负载时跑或由 CI workflow_dispatch 承担
  （8-AM 已决定全量复核归 CI）。

## 4. 账目

- 注册表 1091 → **1096**（+5），check-anchors 全部恰好命中 1 次
- 待补测：395 → **393**（-2 exempt 归位）；豁免 419（含 2 条 impossible）
- ci.yml @budget **1091 → 1096** 回填 + 8-AO 诚实账目

## 5. 验证

主套件 / evaluation/learn / multihop —— 见提交信息。mypy **0** ✓ ruff ✓
矩阵/预算/exempt 守卫 ✓
