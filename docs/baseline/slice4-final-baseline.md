# 切片 4 终测标尺（2026-12-07）

> ⭐ 本表是**终点**：回答「切片 1–4 的重构把起点改成了什么样」。
> 起点（切片 0 的对照起点）是**冻结的历史快照** ⇒ `docs/baseline/slice0-baseline.md`。
>
> ⭐ **本表是生成产物**（`backend/scripts/dev/measure_slice4_final.py`）：
> `python -m scripts.dev.measure_slice4_final --write` 刷新，`--check` 查它过期。
> ⇒ 数字**不手抄** ⇒ 也就不会「悄悄漂」。
>
> ⚠️ **未跑 ≠ 通过**：本表末尾另有「未跑 / 不作结论」一节
> （守卫强制它必须在场 —— 少写一行就红）。

## 1. 起点 → 终点

| 维度 | 切片 0 起点（冻结） | 终测（实测） | 口径 |
|---|---|---|---|
| 后端单测 | 352 文件 / 85202 行 / 3890 用例 | 337 文件 / 78750 行 / **3524 用例** | `pytest tests/ --collect-only -q`（用例数取自 `docs/test-counts.json`） |
| 后端 E2E | 9 文件 / 2558 行 / 48 用例 | 12 文件 / 4266 行 / **75 用例** | `pytest tests_e2e/ --collect-only -q` |
| 前端单测 | 125 文件 / 25230 行 | 122 文件 / 24934 行（静态 1133 条） | `frontend/tests/**` 的 `it(`/`test(` 静态计数（保守下界） |
| 前端 E2E | 50 文件 / 13587 行 | 49 文件 / 13226 行 | `frontend/e2e/**` 文件与行数 |
| 运行期图 | 20 业务节点 / 62 边 | **3 业务节点** / 5 边 | 构建真的图后数 `get_graph()`（排除 `__start__`/`__end__`） |
| 状态键 | 32 | **21** | AST 读 `KernelState` 的带注解赋值 |
| 领域字面量（包声明清单全集） | 53 处 / 19 文件 | **0 处 / 0 文件** | 复用 `tests/test_domain_literal_scan.py` 的清单与扫描器（清单**从包现算**） |
| 评测集 | 黄金集 48 + 动作守门 9 + 多跳 6 + 派单注入 4 | 答案文本 **48**（包）+ 动作守门 **9**（仓库级） | 读 `packs/*/eval/golden.yaml` 与 `specs/task-action-golden-set.json` |
| 判定层（产品侧） | 1968 行 | **0 行**（教学包自足副本 2344 行） | `judgment/` + `decision_client` + `judgment_thresholds` 的行数 |
| 变异矩阵 | 1232 条 | **970 条**（承重墙 **117 条** = CI 必跑那一档） | AST 数 `BEHAVIOR_MUTATIONS` + 承重墙名单（`wall_scopes`） |

> ⚠️ **口径变更（切片 4 · 4-6）——「领域字面量」那一行的两列不是同一份清单**：
> 起点 **53 处 / 19 文件** 是**旧那份硬编码清单**（`PACK_LITERALS`）量的 ——
> 它含 6 个**随旧画像删掉**的角色名 + 4 个**从未在任何包里出现**的岗位 id；
> 终点 **0 处 / 0 文件** 是**清单从 `packs/*/pack.yaml` 现算**后的实测值。
> ⇒ 可比的是「**产品代码里还剩多少包字面量**」这件事本身（53 ⇒ **0**），
> **不是**同一份清单下的前后对比 ⇒ 引用这一行时**必须带上这句口径说明**。


## 2. 架构不变量（由守卫钉住，不靠这张表）

| 不变量 | 目标 | 守卫 |
|---|---|---|
| 图的业务节点 | **恰好 3**（agent / tools / safety，集合相等） | `tests/kernel/test_kernel_graph_shape.py` |
| agent 是唯一入口 / safety 是唯一出口 | 每条对外答案必过合规层 | `tests/kernel/test_kernel_graph_shape.py` |
| 领域包字面量 | 产品代码**零命中**（清单从 `packs/*/pack.yaml` 现算） | `tests/test_domain_literal_scan.py` |
| LLM 调用预算 | 剧本恰好一次检索 ⇒ 总调用 **2** | `tests/test_llm_call_budget.py`（真模型档未重跑，见 §3） |
| 合规层逐答案规则 | 每条对外答案都过合规层 | `tests/kernel/test_kernel_compliance.py` |

## 3. 未跑 / 不作结论（这一节**不许**被删小）

| 项 | 为什么不作结论 |
|---|---|
| 真模型档 48 条 | 被 MiniMax 配额 429 挡住 ⇒ 未重跑；`docs/baseline/slice1-pack-golden-real.json` 里的 L3 数字对应**旧分词实现** ⇒ 不能当现状引用 |
| 浏览器级 e2e（Playwright） | 本机未跑完整栈 ⇒ 4 份审批相关 spec 仍 **skip** ⇒ **skip ≠ 通过** |
| 向量路（bge-m3 / reranker，约 4.5GB） | 本机未下载 ⇒ 检索侧数字只是**词法路（BM25）**口径 |
| 包图谱种子进真 Neo4j | 本机无 Neo4j ⇒ 图谱路数字未取 |
| CI 上的 `--suite wall` | 未在真实 CI 跑过 ⇒ 只在本机两片实测通过 |

## 4. 已知残留（**实测到**的；清零了就写「无残留」，不许留旧措辞）

> ✅ **无残留** —— 产品代码里**一处**包字面量都没有 ⇒
> 「**换一个垂类不改产品代码**」这条不变量**成立**
> （清单 = **从 `packs/*/pack.yaml` 现算**的包声明标识符，判据 = `backend/tests/test_domain_literal_scan.py` 的**零容忍**）。

> ⚠️ 口径说明：`VRSTAFF_DOMAIN_PACK` 的**默认值** `packs/it_support` 是**部署默认**（规约决策 42 / ADR-0006：默认是 IT 运维包）——
> 换垂类靠**环境变量**，不改产品代码 ⇒ 它不是「垂类耦合」，不在本表口径内。

## 5. 怎么重跑

```bash
cd backend
python -m scripts.dev.measure_slice4_final --write   # 刷新本表 + json
python -m scripts.dev.measure_slice4_final --check   # 表是否已过期
```

> ⚠️ 本脚本**只依赖还存在的东西**（包黄金集 / 仓库级动作守门集 / 变异注册表 /
> 内核图 / 教学包副本）—— 切片 0 那个测量脚本退役的教训正是：
> **输入没了 ⇒ 「可重跑」就是装饰** ⇒ 表也没法再校验过期。

> ⚠️ **这张表会数到它自己的守卫文件**（`backend/tests/**` 的文件数与行数）
> ⇒ **改动任何测试文件** ⇒ 本表过期 ⇒ 跑一次 `--write` 刷新。
> ⇒ 这是**故意的**：表若不算测试规模，就没人能看出「这轮到底加了多少守卫」。

> ⭐ 口径与**切片 0 表逐项同源**（比对过已退役的切片 0 测量脚本
> measure_slice0_baseline.py —— **它已删除**，从 git 历史里读出来对过：
> `frontend/tests` + `frontend/e2e` 的 `.ts`/`.tsx`、`tests/` + `tests_e2e/` 的 `.py`，
> 排除 `node_modules`，行数 = `splitlines()` 之和）⇒ **两表可比**。
