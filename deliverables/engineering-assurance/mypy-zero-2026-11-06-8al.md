# mypy 全清零（143 → 0）· 批次 8-AL（2026-11-06）

> 迭代批次。8-AK 剩余 62 条长尾（含 8-AI/AJ 两轮编辑的自伤残留 6 条）一次清完，
> **154 个源文件 mypy 全绿**。mypy CI 接线完成评估（方案与实测耗时齐备）。

## 1. 结果

| 指标 | 8-AG 起步 | 8-AK 末 | **8-AL 末** |
|---|---|---|---|
| mypy 错误 | 143 | 62 | **0**（Success: no issues in 154 source files） |

消化节奏：8-AI 143→109（分组）→ 8-AJ 109→86 → 8-AK 86→62 → 8-AL 62→0。
全部为**真修**（标注诚实化/联合收窄/真 bug），无 `Any` 糊墙、无 ignore 糊墙
（仅存的 4 处 ignore 均带 why：langgraph/langchain 外部库签名演进 ×3、
llm max_tokens 透传 ×1）。

## 2. 本轮清单（62 → 0，62 条）

- **长尾大头**：`api/chat.py`（user=None 匿名态标注 + history/messages 收拢 +
  astream_events config/version）、`utils/llm.py`（`chat_invoke` 放宽
  `| Runnable`、`_without_usage` 同步放宽、model_copy isinstance 收窄、
  `max_tokens` call-arg ignore）、`mcp_client`（stdio command fail-loud ×2、
  `_JSON_TYPE_MAP` 键收拢、`_reraise_flattened -> NoReturn` 清 2 条
  Missing return）、`graph/supervisor`（`_AGENT_BY_NODE` Any、content 联合
  `message_text()` 收窄 ×3、dispatch_log list()、条件边映射
  `_routing_map()` + langgraph 泛型 ignore ×2、result 显式标注）
- **杂项**：`evaluation/runner`（cid str 收拢、handlers/graph_cfg 标注、
  scenes/levels）、`api/dashboard`（neo4j count single() None 防御）、
  `tasks/runner` 与 `actions/resume` 自检块 None 防御、`agents/entity`
  变量重绑定、`agents/safety` result 显式标注、`agents/deep_employee`
  （Literal 子集 vs 全集标注——D-1 设计，调用点 cast；自检桩去 staticmethod）、
  `evaluation/reference`（typing 导入 + 双分支标注一次）、`ingestion/ingest`、
  `evaluation/action_guards`（None 过滤）、`utils/logging_config`、
  `tasks/trigger_inbox`（lastrowid assert ×2）、`utils/code_search`（调用点
  `file_types or []`）。

## 3. 过程账（工具链在岗 + 纪律教训 ×3）

1. **多脚本覆盖吞修改**：同一文件被多个独立 read-modify-write 脚本先后处理，
   后脚本基于旧内存写回 ⇒ 前脚本修改被静默吞掉（supervisor 4 处重放才落）。
   ⇒ **同一文件的批量修改合进一个脚本**，或每次脚本后立即 grep 验证。
2. **typing 补进 docstring**：3 个文件的 `from typing import Any` 被插进
   模块 docstring 内部（`from __future__` 锚点在 docstring 前）⇒ 运行时
   NameError 炸弹。修法：docstring 结束标记之后插。
3. **双分支重复标注**：if/else 两个分支对同一变量各带标注 = mypy no-redef
   ⇒ 标注只放首分支。

## 4. mypy CI 接线评估（③，方案齐备待批）

- **现状**：mypy 全绿 + `make mypy` 目标在位；ci.yml 未接线（超时预算守卫
  `test_ci_timeout_budget_guard` 管的是**变异矩阵 job** 的预算，独立 job 不触发）。
- **实测耗时**：全量 mypy（154 文件）≈ **7-9 分钟**（本批多次后台实测）。
- **方案**：ci.yml 新增独立 job `mypy-typecheck`（`timeout-minutes: 15`，
  步骤 = 装 requirements + `python -m mypy`）；不触碰 @budget 块（变异条数
  不变）；`test_ci_timeout_budget_guard` 不覆盖非变异 job，无连带。
- **决策**：接线属 ci.yml 侵入（1659+ 行脆弱文件 + 变异结论守卫敏感区），
  按仓库纪律单独一批实施并跑变异守卫验证——**下一批首选**。

## 5. 待补测队列（顺延说明）

8-AL②（chief_consult 29 / multihop 14 / office 剩余挑 5-8 条一对一变异）
**顺延至下一批**——本批被 mypy 长尾（62 条）与自伤修复占满。当前账面：
待补测 403（wiring 9 + office 11 已清）；变异注册表 1078。

## 6. 锚点随动（[w3] 两条，8-AK 遗留当场抓回）

主套件首跑 2 失败 = `[w3] G4` 两条既有变异的锚点还钉在 action_guards 旧
comprehension 行（8-AK 的 walrus None 过滤改写打断了它们）——check-anchors
/shard 守卫当场抓回。锚点随新形态更新 + 两条实跑 RED，修正过程中又积累
两条微教训：**comprehension 过滤子句不能带冒号**（`if X:` 在 for 内非法）；
`_mutate` 的缩进回填依赖字面 `\1`（replacement 必须含它，否则顶格语法错）。

## 7. 验证

域测试（health/actions/tasks/graph/retrieval/observability/evaluation/
main/dashboard/rrf）**727 passed** ✓ · 主套件 **3176 passed / 0 failed** ✓ ·
evaluation/learn **321** ✓ · 守卫三件套（shard/conclusion/action_guards）
**52 passed** ✓ · mypy **0** ✓ · ruff ✓ · check-anchors **1078** ✓ ·
[w3] 两条更新后实跑 RED ✓
