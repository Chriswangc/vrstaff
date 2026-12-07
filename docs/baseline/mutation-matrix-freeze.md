# 变异矩阵冻结台账（切片 0）

> 规约决策 70：旧的变异覆盖矩阵在切片 0 冻结，收尾时（切片 4）
> 按新架构为承重墙重建一份**小矩阵**。
>
> 生成方式：`python backend/scripts/dev/map_mutation_matrix_to_slices.py --write`

## 1. 总量与归属

| 归属 | 条数 | 含义 |
|---|---|---|
| 保留 | 806 | 锚点指向的文件不动 ⇒ 锚点继续有效 |
| 切片 1 | 16 | 锚点指向的文件在切片 1 被删/重写 ⇒ 锚点随文件一起作废 |
| 切片 2 | 43 | 员工与工具（岗位绑定随包迁移） |
| 切片 3 | 80 | 任务 harness |
| **合计** | **945** | 与 `BEHAVIOR_MUTATIONS` 的条目数一致 |

## 2. 为什么 PR 门禁里摘掉了这个 job

切片 1 起成批删除产品代码 ⇒ 指向被删文件的锚点必然“命中 0 次” ⇒
整轮大面积红。**红的原因与它宣称要守的东西无关** ⇒ 它不再是信号，是噪音。

- CI：`.github/workflows/ci.yml` 的 `test-guard-effectiveness` 只保留
  `workflow_dispatch`（手动跑），PR → master/dev 不再触发。
- 冻结期间靠**本地自证脚本**证明新守卫能红：
  `backend/scripts/dev/probe_slice0_red_guards.py`。
- 切片 4 重建小矩阵后，再把 PR 门禁接回去。

## 3. 切片 1 会作废的锚点（按目标文件）

| 目标文件 | 锚点数 |
|---|---|
| `app/config.py` | 6 |
| `app/retrieval/graph_rag.py` | 10 |

## 4. 冻结纪律

1. 切片 1–3 **不维护**旧矩阵：指向被删文件的锚点直接作废，不改锚点、
   不迁到新文件 —— 迁是给旧行为找新借口。
2. 切片 4 重建的**小矩阵**只覆盖承重墙（合规层 / ActionBus / 状态机与审批 /
   检索权限 / 内核工具循环），不追求条数。
3. 新矩阵的每条锚点都要能自证变红（沿用 `verify_e2e_catches_regressions.py`
   的 `--check-anchors` 机制）。
