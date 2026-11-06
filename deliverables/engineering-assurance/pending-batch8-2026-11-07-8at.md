# 批次 8-AT：exempt 提示行行为测试 + 4 条一对一变异（2026-11-07）

## 1. 结果

| 指标 | 8-AS 末 | **8-AT 末** |
|---|---|---|
| 变异注册表 | 1108 | **1112**（+4，check-anchors 全健康） |
| 待补测 | 370 | **366**（4 条一对一清算） |
| 豁免 | 396 | **392**（4 条 pending-kind 退休） |
| 证据快照 | 8AG~8AS（9 份） | + **8AT**（6 变异/13 去重用例） = 10 份 |
| mypy | 0 | **0** ✓ |

## 2. ① exempt 命中提示行的行为级测试（3 条，全绿）

新增 `backend/tests/test_expand_pending_info_line.py`——经**公共 API**
`build_expansion` 驱动 tmp 环境（不读真清单，与生产数据解耦）：

| 用例 | 断言 |
|---|---|
| test_pending_kind_exempt_hits_info_line | kind=pending 命中 → stdout 含 ℹ️ 提示行 |
| test_impossible_kind_exempt_no_info_line | kind=impossible 命中 → 不含（两种可区分） |
| test_info_line_contains_file_and_case | 行内含来源文件与用例名（可追溯） |

⭐ **顺带修正 8-AS 的一个过时判断**：CHANGELOG 曾写「单元测试不适用：
build_expansion 是内部实现细节」——但 `exempt` 参数本就是为测试注入设计的
公共接缝（7-AH 教训的产物），行为级测试成立。8-AT 推翻并回填。

## 3. ② 4 条一对一变异（4/4 --only 实跑 RED）

| 变异 | 目标用例 | 变异后连带打红 |
|---|---|---|
| trace 窗口 clamp 的 min→max | TestTraceWindowHonesty::test_window_never_exceeds_request | is_capped / data_older |
| trace 窗口保留期开关分支摘除 | test_window_equals_request_when_retention_disabled | — |
| 用户名解析只认 username 口径 | TestUserDisplayNameResolution::test_n1_resolves_by_user_id | n3_user_prefixed_actor / n5×3 |
| 用户名解析空输入给占位符 | test_n2_empty_input_returns_empty_map | — |

两条 trace 变异 + 两条解析变异分别挂在 `app/observability/tracer.py` /
`app/auth/user_repo.py`，全部单行锚（或含 `\n` 时替换串用**非 raw**——§206 纪律），
check-anchors 1112 条全部恰好命中 1 次。连带复证既有 [8-L]/[8-N] 各 1 条。

## 4. ⭐ 机制层发现：矩阵登记区「首次挂载定格」语义（本轮实测确认）

`build_expansion` ① 的受管补齐只对**尚未进 manifest 的文件**生效
（`if rel in new_manifest: continue`）——已在 manifest 里的文件的登记区**定格**，
新变异的证据走 ② 的「proven ⇒ 退休」路径：目标用例从待补测清单消失
（进 proven-but-unregistered 稳态），**不新增登记行**；连带打红的
pending-kind 豁免条目同批退休（不留垃圾账）。

- **这不是 bug**：登记区是「文件首次挂载时的专属变异映射」，活的账目在
  证据快照（合并视图）里，待补测清单是唯一的工作队列。
- 账目自洽：登记 526 不变 + 豁免 396→392 + 待补测 370→366，
  差额 = 4 条目标用例 + 4 条连带用例全部进 proven 稳态。

## 5. 账目

- 注册表 1108 → **1112**（+4），check-anchors 全部恰好命中 1 次
- 待补测：370 → **366**；豁免：396 → **392**
- 矩阵：130 文件/526 登记/392 豁免/366 待补测
- ci.yml @budget **1112** 回填 + 8-AT 诚实账目块
- SNAPSHOT_PATHS 追加 8AT（合并视图 874 → 878 标签）

## 6. 验证

- 新测试 3/3 绿；矩阵/覆盖/预算守卫 79 + 11 全绿；
- 目标域（test_count_semantics + test_display_names）全绿（变异还原后）；
- multihop 套件见提交信息（真 LLM）。
- 变异工作区纪律：跑前/跑后 git status 各留底，跑后复核产品文件
  无「变异」残留（tracer.py / user_repo.py 干净）。
