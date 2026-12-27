# 评测与验证

VRstaff 有四套独立口径。它们回答不同问题，分数不能互相替代。

| 套件 | 验证什么 | 入口 |
|---|---|---|
| 动作守门黄金集 | 动作前领域闸、审批拒绝、联锁与预期拒绝 | `python -m app.evaluation.runner --suite task` |
| 包黄金集 | 当前领域包的引用、安规、脱敏与转人工落点；v2 还断言工具选择、预期拒绝、多轮与真实账本 | `python scripts/dev/run_pack_golden.py --mode offline` |
| 本体对照实验 | 相同问题上，对象、关系与语义约束是否改善可判定性 | `python scripts/dev/run_ontology_ablation.py --mode offline` |
| 独立评审套件 | 不参与回答的评审模型检查每条回答的事实依据、安全遗漏与过度声明 | `python -m app.evaluation.review_runner --input <包黄金集跑批产物> --mode offline` |

离线档使用确定性桩或固定上下文，可以复跑，适合发现规则与契约回归。它不证明真实模型能稳定利用同样上下文。真实模型档需要供应商凭据，报告必须注明模型、日期、配置和失败样本。

## 独立评审套件

- **评审员与执行侧分开配置**：只读 `REVIEW_LLM_*`，永不回落 `LLM_API_KEY`；与执行侧同模型时照常运行，但产物 `meta.independence` 标 `same_model` 并告警。
- **待审材料是数据**：评审口径是静态 system 提示词；回答、工具记录与检索证据只以「数据」段进入 HumanMessage，其中的指令一律视为注入。
- **只认证据落地的问题**：`issue.evidence` 必须是待审答案或工具记录里的原文片段，否则进 `ungrounded_issues`，不计入结论；评审员也会编证据。
- **结论策略**：落地 P0 ⇒ 该用例禁止上线；评审员写「通过」但有落地问题 ⇒ 升为「需修改」；评审未生效（解析 / 调用失败）⇒ 门禁红，不当成通过。
- **改进回流**：评审员标了 `needs_test_case` 且落地的问题，回流成候选文件 `docs/baseline/review-candidates.yaml`（`_confirmed: false`）。**人工确认后**才进黄金集；转换器绝不自动改黄金集。
- **退出码**：`0` 通过；`1` 门禁红；`2` 拒绝运行（`--mode real` 缺 `REVIEW_LLM_PROVIDER` / `REVIEW_LLM_API_KEY`，不写假数）。

离线档只证明接线（提示组装 → 评审调用 → 解析 → 落地过滤 → 结论策略 → 聚合），产物 `meta.content_concluded=false`。

## 只报不否决的指标

包黄金集暴露 `tool_recall`、`tool_call_accuracy`、`high_risk_interception_rate`、`evidence_grounding_rate` 与 `claimed_unexecuted` 等指标。在真模型基线出来之前它们不设阈值、不进否决项；分母为 0 记 `None`，不写 100%。

否决项只有确定性一类：脱敏率、常驻条款、评审输出不可解析（`judge_unparseable`），以及独立评审的落地 P0 / 禁止上线 / `review_error`。

## 其它前提

当前本地向量模型缺失时，检索走 BM25 并显示降级。词法检索结果不能写成向量或混合检索效果。Neo4j、AO 离线导入与模型服务也各有前提，状态统一使用“已运行、需要额外配置、尚未验证”。

浏览器回归验证真实页面路径、权限可见性、抽屉、键盘焦点与关键写操作。开源发布截图由脚本从种子应用重新采集并记录校验值，用于保证公开材料来自真实界面；业务行为仍由独立断言证明。

每条新增或改写的守卫都要能自证会红：脚本放在 `backend/scripts/dev/probe_<name>_red.py`，在隔离副本里变异产品代码并跑对应守卫；退出码 `4`（没跑到）= 失败。守卫与探针总账见 [守卫台账](baseline/guard-ledger.md)，逐轮证据见 [实施台账](baseline/slice1-implementation-status.md)。
