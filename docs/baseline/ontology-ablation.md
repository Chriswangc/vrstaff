# 本体增强对照实验（设备运维 · 24 题 × 三档）

> 切片 S6 · 脚本 `backend/scripts/dev/run_ontology_ablation.py` · 题目集
> `backend/scripts/dev/ontology_ablation_questions.json` · 产物
> `docs/baseline/ontology-ablation-offline.json`（本次运行 2026-12-16T22:43:12Z）

## 1. 实验设计

| 档位 | 上下文内容 | 构造来源 | 字符数 |
|---|---|---|---:|
| **T0 裸表结构** | 仅 `schema.table(列名 类型)`，**剥掉全部字段说明** | `packs/equipment_ops/data/catalog.yaml` 的 `tables` | 1 072 |
| **T1 +字段说明** | T0 + 表描述 + 字段描述（单位口径 / 键不同源等说明） | 同上（`description` 字段） | 2 858 |
| **T2 +本体语义** | T1 + lineage + conflicts + `ontology.yaml` 全文 + `mechanism.yaml` 全文 | 包内 `ontology.yaml` / `mechanism.yaml` / `catalog.yaml` | 24 388 |

三档严格嵌套（`T0 ⊂ T1 ⊂ T2`，由 `tests/evaluation/test_ontology_ablation.py` 钉住），且 T0/T1
**不得**出现本体语义提示词（`273.15` / `over_temp_shutdown` / `bearing_overheat` /
`temp_rise_30min` 等）—— 否则就不是「本体增强」，而是上下文注水。

**题目**：24 题（`query` 9 / `judgement` 11 / `mechanism` 4），来自设备运维场景的
告警参数统计、设备/工单查询、处置判定、机理阈值与故障树匹配。每题声明 `answer_kind`
与确定性评分方式（数值容差 / 集合相等 / 对象逐字段 / 判定三要素 / 机理值+触发+证据 /
故障树三要素），模型输出协议固定为 `{"answer": <值>}`。

**真值来源（运行时现算，不写死答案）**：

- 查询类 → 开发库种子 SQL（只读 SELECT）；
- 判定类 → `app.ontology.rules.check_action`、`app.ontology.alignment.resolve_alignment`、
  Contract 声明（动作 approval / risk、联锁 when / forbid_actions、动作 state_in 前置）；
- 机理类 → `app.knowledge.mechanism.evaluate_mechanism`、`match_fault_trees`。

## 2. 本次运行结果（离线档）

```
[ontology-ablation] 模式=offline 离线档（上下文门控桩，非模型能力结论） 题目数=24
  T0: 4/24 (accuracy=0.1667)
  T1: 8/24 (accuracy=0.3333)
  T2: 24/24 (accuracy=1.0000)
```

| 档位 | 查询（9） | 判定（11） | 机理（4） | 合计（24） |
|---|---:|---:|---:|---:|
| T0 裸表结构 | 4 | 0 | 0 | **4**（0.1667） |
| T1 +字段说明 | 8 | 0 | 0 | **8**（0.3333） |
| T2 +本体语义 | 9 | 11 | 4 | **24**（1.0） |

各档能解的题（离线门控判定，逐题见产物 `questions[].offline_solvable`）：

- **T0 可解（4 题）**：Q01 关键度 A 设备数、Q02 设备状态计数、Q03 active 报警按 severity 计数、
  Q04 工单按类型计数 —— 纯单表统计，裸表结构足够。
- **T1 新增可解（4 题）**：Q05 键口径关系（`device_ref` 与 `asset_no` 不同源、经 `eam.device_key_map` 对齐）、
  Q06 EQ-0001 工单数（经映射表 = 2）、Q07 active 报警涉及台账编号（EQ-0001/0003/0007/0010）、
  Q09 EQ-0005 报警数（= 2）—— **字段说明**点出了跨系统键映射。
- **T2 新增可解（16 题）**：Q08 单位换算后触发停机约束、Q10 K→℃ 换算（80.0）、
  Q11–Q16 动作判定（约束违反 / 允许 / 非法状态转移 / 报废禁操作）、
  Q17–Q20 契约声明检索（需审批动作、EXTERNAL 动作、高温联锁、reset_alarm 前置状态）、
  Q21–Q22 机理阈值求值（温升 118℃ 触发、振动 RMS 5.32 触发 warn 阈值）、
  Q23–Q24 故障树匹配（bearing_overheat / heat_exchanger_fouling 及其动作与必需证据）。

## 3. 边界（必读）

1. ⚠️ **离线档不是模型能力结论**。离线档的作答器是**上下文门控桩**：该档上下文写明了
   解题必需的知识（题目 `obstacles.tokens` 命中）才作答，否则返回 `null`（无法作答）。
   因此离线分数度量的是「三档上下文各自包含多少解题必需的知识」，用于验证
   **三档构造 / 真值可计算性 / 评分口径 / 脚本可复跑**；产物 `meta.content_concluded = false`。
   它不能推断「真实模型在 T0/T1/T2 下的得分差距」——例如 K→℃ 的 `-273.15` 属通用常识，
   真模型可能在 T0/T1 就能答对 Q10；同理判定类题目的分值取决于模型是否遵循「只能依据上下文」。
2. ⚠️ **真模型档未运行（未验证）**：本机 `backend/.env` 的 `LLM_API_KEY` 为空，
   `--mode real` 直接以退出码 **2** 拒绝并不落盘（测试
   `test_real_mode_without_api_key_refuses_and_writes_nothing` 钉住），**没有写任何假数**。
   需要真模型数字时：配置 `LLM_API_KEY` 后执行
   `cd backend && python scripts/dev/run_ontology_ablation.py --mode real`，
   产物为 `docs/baseline/ontology-ablation-real.json`（含 `meta.model` 与运行时间）。
   - **2026-12-28 补记（尝试跑过，仍被阻塞）**：本机配置了真实端点（qwen3.5:2b / 4b，~4k tokens 上下文）后执行
     `--mode real`：T0（1242 字符）/ T1（3028 字符）可跑，**T2 上下文 24558 字符**被端点拒绝
     （400「prompt is longer than the context length」）⇒ 脚本在 T2 抛错退出（rc=1），**未落盘**。
     ⇒ 真模型档仍**未验证**；换更长上下文的模型后可重跑。
3. 查询类真值来自**开发库当前种子**（`scripts/seed_equipment_ops.py`：12 台设备 / 24 测点 /
   读数、报警、工单、巡检种子）。读数类极值（Q08）随种子时点变化，但脚本每次现算真值 ⇒ 与库一致；
   重灌种子后重跑离线档即可刷新产物。

## 4. 复跑

```bash
cd backend
python scripts/seed_equipment_ops.py                      # 幂等灌种子（若尚未灌）
python scripts/dev/run_ontology_ablation.py --mode offline
python -m pytest tests/evaluation/test_ontology_ablation.py -q
```
