# 切片 0 结构基线（2026-12-05）

> **本表是产物，不是手抄的**。唯一真相源 = `backend/scripts/dev/measure_slice0_baseline.py`，
> 重新生成：`python backend/scripts/dev/measure_slice0_baseline.py`；
> 校验是否过期：`python backend/scripts/dev/measure_slice0_baseline.py --check`。
>
> ⭐ 为什么要"可重跑"：`docs/test-counts.json` 曾登记 3,583、实测 3,877（漂移 +294），
> 数字靠手抄就一定会漂 —— 而漂移的数字会让"基线"这件事失去意义。

---

## 1. 实测基线

| 维度 | 实测 |
|---|---|
| 后端单测 | 346 文件 / 84577 行 / **3877 用例** |
| 后端 E2E | 9 文件 / 2558 行 / **48 用例** |
| 前端单测 | 125 文件 / 25230 行 |
| 前端 E2E | 50 文件 / 13587 行 |
| 运行期图 | **20 业务节点**（加 `__start__`/`__end__` 共 22）/ 62 边 |
| 拓扑投影 (.mmd) | 22 节点 / 62 边 |
| 状态键 | **32** 个（`graph/state.py::AgentState`） |
| 领域字面量 | `it_support` **单词**命中：全文 49 次 / 20 文件；**AST 字符串常量**口径 40 次 / 18 文件。另见 §2.1 的**第三套口径** |
| 评测集 | 黄金集 48 + 动作守门 9 + 多跳 6 + 派单注入 4 |
| 判定层 | `judgment/` 1277 + `decision_client` 502 + `judgment_thresholds` 189 = **1968** 行 |
| 变异矩阵 | **1232** 条行为变异锚点 |
| 已登记数字 | `docs/test-counts.json` 登记 total=3877 （l0=3658 / learn=219）⇒ 实测漂移 **+0** |
| 同口径重算 | `readme_test_counts.compute_counts()` → total=3877 (l0=3658 / learn=219) ⇒ l0 漂移 **+0** |

> ⚠️ 上表两行的漂移是**本切片刷新之后**的值（+0）。刷新**之前**登记值是
> total=3583 / l0=3364 / frontend_static=962，对应漂移 **+294 / +294 / +187**（见 §3）。

## 2. 口径说明（每个数字怎么算的）

| 数字 | 口径 | 为什么这么定 |
|---|---|---|
| 后端用例数 | `pytest tests/ --collect-only -q` 的收集数 | 唯一能证明"用例真的存在"的口径 |
| 运行期图节点 | **构建真的图**后数 `graph.get_graph().nodes`，排除 `__start__`/`__end__` | AST 数 `add_node` 调用点只能数到 4（业务节点在循环里注册）⇒ 会低估 |
| 图边 | 同上，`get_graph().edges` | 投影文件里的手抄数字会漂 |
| 状态键 | AST 读 `AgentState` 的带注解赋值 | 规约写 31、实测 32（多 `e2e_retrieval_evidence`） |
| 领域字面量 | **两套口径并列**：全文命中 / **AST 字符串常量**命中 | 49 次里约 9 次在注释/docstring 里；扫注释会让守卫立刻误报 |
| 判定层行数 | `judgment/` + `decision_client` + `judgment_thresholds` | ADR-0005 记 1,968 —— **实测一致**，之前只数 `judgment/` 得 936 是口径不全 |
| 变异锚点 | AST 数 `BEHAVIOR_MUTATIONS` 列表元素 | 该列表定义在**函数体内**，只看模块级会数出 0 |
| `.mmd` 边 | 同时数 `-->`、`-.->`、`-. label .->` | 只数 `-->` 会把 62 条边数成 8 条 |

## 2.1 ⚠️ 三套字面量数字不是同一个口径（别混着引用）

| 口径 | 命中清单 | 实测 |
|---|---|---|
| ① `it_support` **单词**，全文 | 只有 `it_support` 这一个词 | 49 次 / 20 文件 |
| ② `it_support` **单词**，AST 字符串常量 | 同上，但不含注释与 docstring | 40 次 / 18 文件 |
| ③ **PACK_LITERALS 全集**，AST 字符串常量 | 领域 id + 6 个岗位 id + 6 个角色名（守卫 `tests/test_domain_literal_scan.py` 用的清单） | 全 app **53 处 / 19 文件**；其中落在**切片 1 范围内**的是 **11 处 / 4 文件** |

⇒ 「40 次」与「53 处」**不是同一口径的两个数**，是两套不同的清单。
⇒ 切片 1 的那条红守卫（`test_slice1_scope_has_no_pack_literals`）关心的是**口径 ③ 的切片 1 子集**（11 处 / 4 文件）；
   它的 xfail reason 里写的就是这个数。**别把它写成「53 处」** —— 那是全 app 的数，
   拿它当"切片 1 的现状"会让人以为切片 1 要清 53 处。

## 3. 本切片发现并修掉的漂移

| # | 漂移 | 处置 |
|---|---|---|
| 1 | `docs/test-counts.json` 记 total=3583，实测 3877（+294）；README 徽章与正文同步滞后 | 用仓库生成器 `python -m scripts.dev.readme_test_counts --write` 重算（登记与 README 同源） |
| 2 | `frontend_static` 登记 962 → 实测 1149 | 同上一并刷新 |
| 3 | 规约写"状态 31 键"，实测 32 | 回写规约对账小节（切片 0.9） |

## 4. 本切片新守卫的"红因"记录

纪律：新守卫必须先证明**自己能红**，且红因是"现状是 X、守卫要的是 Y"，不是"因为失败所以红"。

| 守卫 | 改代码前的红因 | 现在 |
|---|---|---|
| T7 环境模板凭据键 | 检测器没有 `env_credential` 这条规则（形状扫描认长度，认不出"这是个凭据键"） | 绿 |
| T8 短 key 盲区 | `HIGH_ENTROPY_RE` 阈值 `{30,}` 比多数真实 key 长 ⇒ `sk-`+24 字符的真 key 形状串扫出 **0 条 finding** | 绿（阈值降到 `{20,}` + 负向断言） |
| T9 模板实例标识 | 检测器没有 UUID 规则；`backend/.env.example` 确实躺着 3 个知识库 UUID | 绿（模板已清理） |
| T10 产品默认值实例标识 | `app/config.py` 的 `WEKNORA_KB_IDS` 写死 3 个真实 UUID | `xfail(strict=True)` —— 切片 1 删 WeKnora 后转绿 |

⚠️ 降阈值后**立刻炸出 3 类误报**（实测记录）：
① `LLM_MAX_TOKENS` 被当成凭据键（凭据词必须在键名**末尾**且非复数）；
② CSS 类名 `task-degradation` 里的 `sk-degradati…` 被当成 key（`sk-` 前必须不是标识符字符）；
③ 守卫自己的测试文件里写了连续的真 key 形状字面量（改为拼接，与既有 T6 同款纪律）。

## 5. 不在本次基线里的东西（以及为什么）

| 缺项 | 原因 |
|---|---|
| token / 时延 / 评审分 | Q3 决定本轮不跑真实 LLM 基线；且假 LLM 不回 `usage` ⇒ token 离线测不出来 |
| 意图准确率 | 口径在切片 1 换成「条款覆盖率 + 脱敏率 + 转人工落点」 |
| 前端用例数 | 前端用 vitest/playwright，收集口径与 pytest 不同；本表只登记文件数与行数 |

## 6. 人工确认项

- `docs/test-counts.json` 与 README 的数字由生成器刷新，**下次新增用例后必须重跑**
  `python -m scripts.dev.readme_test_counts --write`（守卫 `test_readme_frontend_truth_guard.py` 会拦）。
- WeKnora 的 3 个知识库 UUID 与主机名属于一家具体公司（项目自己的拓扑报告已记该域名 DNS 解析不了 ⇒ 失效实例）。
  模板侧已在切片 0 清理；`app/config.py` 默认值侧留到切片 1 随功能删除一并消失（T10 守卫盯着）。
