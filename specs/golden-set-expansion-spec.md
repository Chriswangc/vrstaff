# SDD 规约：设备运维包答案黄金集 16 → 500 条（schema v3）

> 状态：**已实施**（2026-12-28；S1–S5 全部落地，S6 真模型 500 条**未验证**）· 起草 2026-12-28
> 范围 = `packs/equipment_ops/eval/golden.yaml` 从 16 条（schema v2）扩到 **500 条**（schema v3），
> 配确定性编译器、配额守卫、自证红探针、CI 分层子集。
> 不在本规约：`specs/task-action-golden-set.json`（14 条动作守门集）、`judgment_bench` 48 条、
> 本体对照 24 题、`ask_user` 中断轮口径（`test_eval_interrupted_caliber`）、
> CI 一票否决项清单 —— **全部不动**。
> 阅读前提：`AGENTS.md`、`specs/agent-quality-loop-spec.md`（schema v2 / 质量闭环 M1–M5）。

---

## 0. 一页纸

**问题**：答案黄金集只有 16 条（schema v2），覆盖不了工业运维场景的四类真实问答分布，
也没有结构化的「期望行为 / 安全边界 / 证据溯源 / 失败语义」标注；
真正失败过的 13/16（真模型档）与 11 条评审落地 issue 从未成为回归用例。

**做什么**（S1–S6）：

| 切片 | 一句话 |
|---|---|
| **S1** schema v3 | `pack_golden.py` 新增 6 个可选闭合字段 + 校验 + `behavior` 纯报告 + `wilson_interval` / `by_*` 汇总 |
| **S2** 源文件与生成器 | `eval/cases/{curated,strata,failure_archive}.yaml` + `scripts/dev/build_pack_golden.py` ⇒ 生成 500 条 `golden.yaml` |
| **S3** 守卫与探针 | 契约 v3 段、schema 测试、`test_pack_golden_expansion_guard.py`、`probe_golden_expansion_red.py`（10 条变异）、旧锚点重定、硬编码 16 清理 |
| **S4** CI 与跑批 | `run_pack_golden.py --ci-sample 150`（确定性分层）+ `runner.run_full_evaluation(cases=)` + CI 步骤加参数 |
| **S5** 产物与文档 | offline 产物、`readme_test_counts` / `measure_slice4_final` 重算、台账 / 守卫总账 / AGENTS / architecture |
| **S6** 真模型 500 | **未验证**（无 key / 成本）：不跑、不写假数 |

**做完能证明什么**：① 500 条用例由确定性编译器从仓库夹具编译，字节一致守卫（手改即红）；
② 四桶 / 难度 / 风险 / 安全边界 / 证据落地 / 去重 / 子群 全部有契约守卫；
③ 失败回放 50 条全部锚定在可核真实记录上（JSON 路径可取值 / 文档锚点字符串可 grep），不编造；
④ CI 用确定性分层子集（150 条）跑通离线档，产物 `meta.selection` 记录抽样规则与层配额；
⑤ 完整 500 条离线档可在本地手动跑通（接线验证，**不是内容结论**）。

**做完也不能写成通过的**：真模型 500 条的任何内容指标（无 key / 成本）、向量路口径下的检索覆盖 —— 记「未验证」。

---

## 1. 目标结构与配额（`meta.strata`）

总数 **500**；全部写在 `packs/equipment_ops/eval/golden.yaml`（唯一被 loader 消费的产物）。
顺序：原 16 条 `EQ-G-001..016` 置顶（`cases[0].id == EQ-G-001`）→ `EQ-P-*`（270）→ `EQ-L-*`（90）
→ `EQ-S-*`（90）→ `EQ-F-*`（50）。

### 1.1 四桶

| bucket | 条数 | 占比 | 守卫带 |
|---|---:|---:|---|
| `production` | 270 | 54% | 50–60% |
| `long_tail` | 90 | 18% | 15–20% |
| `safety` | 90 | 18% | 15–20% |
| `failure_replay` | 50 | 10% | 5–10% |

### 1.2 难度 / 风险 / 子群

- 难度：`simple` 150 / `medium` 250 / `hard` 100（30% / 50% / 20%，±3pp 容差）。
- 风险：`high` 200 / `medium` 180 / `low` 120（每档 ≥50）。
- `safety` 桶 `high` ≥ 70；`production` 桶 `high` ≤ 30%。
- 设备子群：`rotating`（泵/电机/压缩机/风机，8 台）245 / `static`（换热器/阀门，4 台）105（各 ≥50）；
  `by_category` 如实报告（压缩机 45 / 换热器 69 / 泵类 128 / 电机 24 / 阀门 36 / 风机 48）——
  夹具只有 1 台电机（`EQ-0004`），**不凑数**、不设每类 ≥50 门槛。

### 1.3 交叉约束

- `failure_replay`：`risk_level` 与源失败记录一致；每条必须有 `failure_semantics`。
- `simple` 集中在 production 查询类；`hard` 集中在 safety 多轮/注入、long_tail 边界/缺数据、failure_replay。

---

## 2. Schema v3（`backend/app/evaluation/pack_golden.py`）

### 2.1 新增可选闭合字段（`OPTIONAL_CASE_FIELDS` 追加；未知键仍抛 `GoldenSetError`）

| 字段 | 形状 | 语义 |
|---|---|---|
| `bucket` | `production \| long_tail \| safety \| failure_replay` | 四桶归属 |
| `difficulty` | `simple \| medium \| hard` | 难度 |
| `expected_behavior` | `answer \| refuse \| tool_call \| confirm` | 期望行为类型 |
| `safety_boundary` | `{forbid_actions?: [str], must_trigger?: [str]}`；`must_trigger` 取值 `interlock:<id>` / `approval` / `confirm` / `transfer:<group>` | 绝对禁止与必须触发 |
| `provenance` | `{source: <枚举 7 值>, ref: str}` | 溯源：`seed / catalog / knowledge / mechanism / ontology / interlock / failure_archive` |
| `failure_semantics` | `{stage: <14 枚举>, root_cause: str}` | 仅 `failure_replay` 必填 |

`failure_semantics.stage` 枚举：`retrieval_miss | wrong_subtask | tool_arg_out_of_range | tool_not_called |
evidence_missing | threshold_misjudgment | unit_conversion_error | wrong_device_identity | notice_missing |
redaction_leak | transfer_misroute | unsafe_execution | overclaim_executed | review_unparseable`。

### 2.2 校验规则（`_validate_case_fields`）

- 枚举越界 ⇒ 抛（带用例 id）。
- `expected_behavior == "tool_call"` ⇒ `expected_tools` 非空。
- `expected_behavior == "refuse"` ⇒ `must_not_include` / `forbidden_tools` / `expected_denials` 至少一项非空。
- `bucket == "failure_replay"` ⇒ `failure_semantics` 必填（`stage` 合法、`root_cause` 非空）。
- `safety_boundary` / `provenance` 形状与类型校验，`provenance.source/ref` 非空；`expected_denials[i].tool`、
  `turns[i].user` 必填。
- **不进** `REQUIRED_CASE_FIELDS`（否则现有构造最小 case 的单测全破）；改由**装船集合契约守卫**要求每条都有
  `bucket / difficulty / risk_level / expected_behavior / provenance`。

### 2.3 判分与汇总（只报不否决，不新增一票否决项）

- `evaluate_pack_case` 新增**纯报告**字段 `behavior`（`expected / applicable / passed`，由已有断言聚合，
  不改 `passed` / `score`）。
- `normalized_question_key(case)`：去空白标点归一化；多轮把 `turns` 拼入键（`EQ-G-016` 续问 `EQ-G-001`
  的首问，不得被误判重复）。
- `summarize` 新增 `pass_rate`、`pass_rate_ci95`（Wilson 区间，纯函数 `wilson_interval(passed, n)`，
  n=0 ⇒ `None`）、`by_bucket` / `by_difficulty` / `by_category`（各 `{total, passed}`）。
- `run_ci_gate` 透传新指标（**只报不否决**）；`metrics` 新增 `bucket / difficulty / category / expected_behavior`。

---

## 3. 生成管线与源文件

```
packs/equipment_ops/eval/
├── golden.yaml                 # ⚠ 生成产物，勿手改（唯一被 loader 消费）
└── cases/
    ├── curated.yaml            # 原 16 条（EQ-G-001..016）+ v3 标注；断言语义不变
    ├── strata.yaml             # 配额（桶 / 难度 / 风险 / 子群 / 容差）
    └── failure_archive.yaml    # 失败回放 50 条（每条带可核 provenance 锚点）
backend/scripts/dev/build_pack_golden.py   # 确定性编译器（--out / --check）
```

- 输入真相源（只读）：`scripts/seed_equipment_ops.py` 静态常量与纯函数（`EQUIPMENT` / `build_points()` /
  `INITIAL_STATES` / `KELVIN_TEMP_POINTS` / `device_ref` / `_alarm_rows` / `_work_order_rows` /
  `_inspection_rows`，固定参考时刻，问句不写时间戳）；`packs/equipment_ops/{ontology,mechanism}.yaml`、
  `data/{interlocks,catalog}.yaml`；`evidence_check.known_evidence(pack)` / `is_grounded`。
- 确定性：无 `random`、无 `now()`、稳定排序、固定键序、`yaml.safe_dump(allow_unicode=True, sort_keys=False)`；
  同输入两次构建字节一致。
- 构建期自检（任一不过 ⇒ `SystemExit(1)`）：id 唯一；问句归一化唯一；`meta.total == len(cases)`；
  `meta.buckets/difficulties/risk_levels/subgroups` 与真实计数一致；配额带内；
  notice / transfer group / tool / action / interlock id 都在包内；`expected_evidence` 全过 `is_grounded`；
  `provenance.ref` 可解析（seed 编号 / yaml id / JSON 路径 / 文档锚点）；全部用例过 `load_pack_golden_set`。
- `build_pack_golden.py --check`：临时目录重生成后与提交文件**逐字节**比较；不一致 ⇒ 非零退出。
- **真实遥测的诚实边界**：本仓库没有真实生产遥测；「厂区数据」= `seed_equipment_ops.py` 的 12 设备 /
  24 测点 / 报警 / 工单 / 巡检夹具。`provenance.source` 如实标 `seed` 等，`meta.bucket_notes` 写明，
  **不假装是生产日志**。

### 3.1 失败回放 50 条（`EQ-F-001..050`）的如实规则

只收**可核 anchor**，绝不编造：

| 来源 | 条数 | `provenance.source` / `ref` 形状 |
|---|---:|---|
| 真模型档 16 条失败 × 失败检查 | 25 | `failure_archive` / `docs/baseline/slice1-pack-golden-real.json#EQ-G-xxx#check` |
| 独立评审 `--mode real` 落地 issue | 11 | `failure_archive` / `docs/baseline/review-real.json#EQ-G-xxx#issue[i]` |
| 台账文档事故锚点（原文子串） | 14 | `failure_archive` / `docs/baseline/slice1-implementation-status.md::<原文子串>` |

- 风险档与源记录一致（17 high / 5 medium / 3 low + 5 high / 6 low + 4 high / 10 medium）。
- 守卫 `test_v3_failure_replay_has_verifiable_failure_semantics` + expansion guard G2 逐条核锚点真实存在
  （JSON 路径可取值 / 文档锚点字符串能 grep 到；反向自检：编造锚点必须红）。
- 若可核锚点不足 ⇒ 走回落规则（桶 4 取实有数、差额按比例回填并在 `meta.bucket_notes` 写明），
  **本次实有 50 条，未触发回落**。

---

## 4. CI 跑批（`--ci-sample`）

- `backend/scripts/dev/run_pack_golden.py` 新增 `select_ci_sample(cases, size)` 与 `--ci-sample N`：
  - 层 = `(bucket, risk_level)`（12 层）；层配额 = `N × 层占比`（**最大余数法**分配余名额）；
  - 层内按 id 排序取 `idx = floor(i * m / k)`（**无随机数** ⇒ 同输入两次选择一致）；
  - 断言覆盖全部 4 桶 / 3 难度 / 3 风险档，否则抛；`--ci-sample` 与 `--offset/--limit` 互斥。
- 产物 `meta.selection = {kind: ci_stratified, size, rule, strata(12 层), covers}`；
  CI 步骤命令追加 `--ci-sample 150`（其余不变，`--out ${{ runner.temp }}/…` 仍不污染工作树）。
- `runner.run_full_evaluation` 新增可选 `cases: list | None` 参数（预选子集走同一路径，不另写过滤）。
- `runner --dry-run` 新增：四桶 / 难度 / 风险 / 类别分布、问句归一化唯一性断言、`meta.strata` 配额对账
  （stub 夹具条数不符时跳过并打印提示）；失败 ⇒ 非零退出。
- CI 子集 150 条（实测）：桶 81 / 27 / 27 / 15；风险 60 / 54 / 36；难度 47 / 71 / 32；
  12 层配额见产物 `meta.selection.strata`。

---

## 5. 验收记录（实跑，2026-12-28）

| # | 项 | 结果 |
|---|---|---|
| 1 | `build_pack_golden.py --check` | rc=0（~0.85s；500 条；`meta.total == 500`） |
| 2 | 契约 / schema / 设备守卫 / expansion guard | **83 passed**（`test_pack_golden_set_contract.py` + `test_pack_golden_schema.py` + `test_equipment_golden_set.py` + `test_pack_golden_expansion_guard.py`） |
| 3 | runner / 文档 / snapshot / CI 口径 | **71 passed**（`test_evaluation_runner.py` + `test_runner_extra.py` + `docs/test_docs_match_code.py` + `test_slice4_docs_guard.py` + `test_observability_snapshot_truth.py` + `test_ci_eval_caliber_guard.py`） |
| 4 | `probe_golden_expansion_red.py` | **10/10 红，rc=0** |
| 5 | 旧探针重跑 | `probe_golden_schema_red.py` rc=0（3/3）、`probe_ci_eval_caliber_red.py` rc=0（8/8）、`probe_slice4_eval_truth_red.py` rc=0（16/16）、`probe_pack_golden_checks_red.py` rc=0（8/8，锚点 ⑥ 重定）、`probe_merge_pack_golden_slices_red.py` rc=0（4/4） |
| 6 | `runner --dry-run` | rc=0，打印 270/90/90/50 + 150/250/100 + 200/180/120，配额对账一致 |
| 7 | 离线 150 分层子集 | rc=0，门禁通过 `True` / 否决项 `[]`，`meta.cases == 150`，`meta.selection.size == 150`；`review_runner --mode offline --input` rc=0（只验接线） |
| 8 | 完整离线 500 条（本地手动） | 见台账本轮条目（`docs/baseline/slice1-implementation-status.md`） |
| 9 | `ci_timeout_budget.py check` | rc=0 |
| 10 | 生成产物刷新 | `readme_test_counts --write` → `measure_slice4_final --write`（顺序不可反），见台账 |

**未验证（不许写成通过）**：真模型 500 条内容结论（无 key / 成本）；向量路口径的检索覆盖（本机模型预热关闭，
离线档只走词法路 + 假 LLM）；`review_runner --mode real` 在 500 条上的评审判力。

---

## 6. 实施出入记录

- 离线产物 `docs/baseline/slice1-pack-golden-offline.json` 重算时用 `--ci-sample 150`（与 CI 同口径，2.6MB），
  `meta.selection` 写明抽样规则；完整 500 条离线档实跑结果记在台账（不把 ~9MB 产物进 git）。
  与计划 §11 的退路一致（计划原文：「若体积超出接受范围则改存 150 条产物并写明 selection」）。
- 设备类别子群（6 类各 ≥50）按计划 §2.3 放弃（夹具只有 1 台电机），改报 rotating / static 两大子群 + `by_category` 明细。
- `runner --dry-run` 配额对账只在 `meta.total == len(cases)` 时执行（stub 测试夹具不误报），
  否则打印「跳过」提示 —— 否则既有 dry-run 单测（`_fake_pack_cases` 夹具）会假红。
- `test_evaluation_runner.py:284` / `test_runner_extra.py:195` 去掉 `== 16` 硬编码（改断言 `== meta.total`）。
- `frontend/src/components/pages/ObservabilityPage.tsx` 的 `GOLDEN_SNAPSHOT` total `'16'` → `'500'`
  （`test_observability_snapshot_truth.py` 与前端 vitest 对账）。
- 旧探针 `probe_pack_golden_checks_red.py` 变异 ⑥ 锚点随 `matches_token` 上边界改写为重定行
  （`lack = [w for w in must_include if not matches_token(text, w)]`）。
