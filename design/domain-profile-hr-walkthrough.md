# PR-5：HR 域纸面推演 —— 用第二个域检验 `DomainProfile` schema

> **验收标准**（计划 §5.3 第 4 条）：这份 notes **存在**且 schema 已据此复核。
> 不是"跑起来了"——本轮**不写 HR 域代码**，只推演。
>
> 依据：Q5 决策（schema 边界 = B + 纸面 A），Q5-B 的字段准入规则是「**≥2 处调用点**」。

---

## 0. 推演方法

取 4 个真实 HR 场景问题，逐个走一遍 `DomainProfile` 的字段，看哪些填得下、哪些表达不了、哪些是 IT 专属。

| # | HR 问题（用户会怎么问） | 期望意图 | 期望 Agent |
|---|---|---|---|
| Q1 | "年假怎么算，2024 年新入职的算几天？" | 政策/制度问答 | 制度专员 |
| Q2 | "入职材料还差一个，缺银行开户证明" | 流程/清单 | 流程专员 |
| Q3 | "产检津贴申请被驳回了，为什么？" | 异常/申诉 | 权益专员 |
| Q4 | "转人工" | 转人工 | 接线员 |

---

## 1. 逐字段推演结果

### 1.1 `IntentSpec` —— 基本够用，但缺一个关键维度

| 字段 | Q1 | Q2 | Q3 | Q4 | 结论 |
|---|---|---|---|---|---|
| `id` | `policy` | `onboarding` | `benefit` | `transfer` | ✅ |
| `role` | 制度专员 | 流程专员 | 权益专员 | 接线员 | ✅ 够用 |
| `node` | `policy_agent` | … | … | `None` | ⚠️ 见 §2.1 |
| `tool_name` | `ask_policy` | … | … | `None` | ✅ |
| `routing_desc` | 「适合劳动制度/福利政策/假期计算类问题」 | … | … | — | ✅ 够用 |
| `criteria` | 「假期与福利政策:年假/病假/产假规则、津贴标准、生效日期」 | … | … | — | ✅ |
| `few_shots` | 「"年假怎么算？" → 查制度 → policy」 | … | … | — | ✅ |
| `short_circuit` | `None` | `None` | `None` | `answer_fusion` | ✅ 机制完全复用 |
| `focus_entity_types` | — | — | — | — | ❌ 见 §2.2 |

**`instructions`（跨意图边界规则）的 HR 版本**可以自然写出：
「`policy` 回答『制度怎么规定的』；`onboarding` 回答『入职要做什么』。
涉及『要交什么材料』→ onboarding；涉及『为什么被驳回/是否符合条件』→ benefit。」
→ 证明它确实是**跨意图的领域知识**，放在 profile 顶层（而不是每个 intent 各写一份）是对的。

### 1.2 `RoleSpec` —— 够用

`name` / `badge` / `color` / `step_label` / `step_desc` / `no_result_text` / `agent_label`
七个字段 HR 域全部填得出来，且**不需要**新增字段。
`no_result_text` 尤其重要：HR 域的兜底话术与 IT 完全不同
（「没有找到相关制度条款，请联系 HRBP」）——这正是它必须进 profile 的原因。

### 1.3 `EntityTypeSpec` —— 够用，且证明「kg_label」这层抽象是对的

| type | kg_label | 说明 |
|---|---|---|
| `leave_type` | `LeaveType` | 年假/病假/产假/调休 |
| `policy_doc` | `PolicyDoc` | 制度文件 |
| `benefit_item` | `BenefitItem` | 津贴/补贴项 |
| `onboarding_step` | `OnboardingStep` | 入职材料清单项 |
| `department_hr` | `HRDept` | HRBP / 薪酬组 / 社保专员 |

→ 5 类实体、5 个图谱标签，与 IT 域的 6 类/9 标签结构完全同形。
**`kg_label` 独立于 `type` 是必要的**：HR 域的 `policy_doc` 与 IT 域的 `policy`
名字相近但语义不同，若复用同一标签集，两个域的图谱会互相污染。

### 1.4 `KGSpec` —— 够用

`node_labels`（标签→中文显示名）与 `relations`（13→自己的子集）直接照搬形状。

### 1.5 `TransferSpec` —— 够用，且验证了「按 intent 分流」的设计

```
groups = {
  "policy":     "薪酬绩效组（制度与薪酬）",
  "onboarding": "招聘组（入职与材料）",
  "benefit":    "员工关系组（社保与福利）",
  "general":    "HR 服务台",
  "transfer":   "HR 服务台",
}
hotline = "HR 服务台 8899"   ← 与 IT 的 6000 不同，正好证明单一真相源的价值
```
→ 热线、IT 受理工时、受理组**全部不同**。如果还留在 `safety.py` / `chat.py` /
`fusion.py` / 前端，就是 4 处要改的地方。

### 1.6 `SafetySpec` —— 够用，但**关键词部分需要重新设计**（重要发现）

- `disclaimer`：HR 域是「以最新制度文件与公司实际政策为准」，
  **不含** `REQUIRED_DISCLAIMER_KEYWORDS` 里的「技术文档」/「系统实际配置」/「联系运维」。
- `transfer_keywords`：HR 域该命中的是「未找到」「建议联系 HRBP」，
  **不该**有「联系运维」。
- `confidential_keywords`：HR 域高度敏感——
  「薪资」「绩效」「产检」「个人身份信息」「病历」「薪酬结构」。

→ **这是本次推演最重要的结论，见 §2.3。**

### 1.7 `DiagnosticSpec` —— 结构成立，HR 域填 `None`（未声明能力）

HR 域没有「日志/代码/指标」这类取证工具，`diagnostic = None`，
`diagnostic_gate` 直通。schema 支持，且 `loader._validate` 里
「声明了 `focus_entity_types` 却没开诊断 → 启动报错」这条正好能拦住误配。

### 1.8 `fusion_priority` / `steps` / `answer_stream_nodes` —— 全部填得出来

---

## 2. 推演暴露的 schema 缺口（**这是本 PR 的真正产出**）

### 2.1 ❌ 缺口一：`node` 白名单是**内核常量**，第二域无法新增 Agent 节点

`loader.GRAPH_NODES` 只有 11 个 IT 节点。HR 域要 4 个新 Agent 节点
（`policy_agent` / `onboarding_agent` / `benefit_agent` / …），
**当前 schema 表达不了** —— 校验会在启动期直接拒绝。

- 这不是 schema 的 bug，是 **Q1-A 决策（拓扑固定）的已知边界**：
  profile 只能声明"落到哪个**已注册**节点"，不能凭空发明节点。
- 计划里已预告升级路径（A→B 拓扑数据化）。**本轮不实现**，
  但必须把边界写清楚，否则下一个人会以为「换个 profile 就能加 Agent」。

> **结论**：第二域落地前，必须先做拓扑数据化（拓扑进 profile，
> 或引入「节点注册表 + profile 只声明引用」）。
> 当前 schema 支持**复用现有节点**（例如 HR 的 4 类问题都落到 `knowledge_agent`，
> 只靠 role 区分显示），**不支持新增节点**。

### 2.2 ⚠️ 缺口二：`focus_entity_types` 与「是否需要追问」耦合过紧

现状：`RoleSpec.focus_entity_types` 非空 **必须** `diagnostic.enabled=True`
（loader 强制校验）。但 HR 的 Q3「津贴申请被驳回」同样需要**追问**
（哪个项目？哪个月份？），而追问的实现载体目前**只有诊断门**。

- 也就是说：**「需要追问」这件事被绑死在了「有诊断工具链」上**。
- 一个域可能想追问、但没有诊断工具（只需要一个 `interrupt` 问一句）。

> **结论**：schema 少了一个正交维度。应把
> `needs_clarification`（是否追问 + 追问什么）与 `diagnostic`（取证能力）
> 拆开：前者是**交互形态**，后者是**工具能力**。
> 二者今天恰好同时需要，于是被合并成了一个字段——这是「按当前实现建模」
> 而不是「按概念建模」的典型痕迹。

### 2.3 ❌ 缺口三：合规关键词被**写死成 IT 措辞**（安全相关，最高优先级）

`REQUIRED_DISCLAIMER_KEYWORDS = ("以上信息仅供参考", "技术文档", "系统实际配置", "联系运维")`
定义在 `app/domain/spec.py`，是**模块级常量**，不是 profile 字段。

- HR 域的声明天然不含「技术文档」/「系统实际配置」/「联系运维」，
  于是**任何 HR profile 都会在启动期被 loader 拒绝**。
- 现在的形态是「IT 的关键词 + IT 的 profile 恰好通过」——
  **它测的不是一致性，是一个域恰好满足另一个域的要求**。

> **结论（需改）：** 关键词必须**下沉到 `SafetySpec`**，
> 变成 `SafetySpec.required_disclaimer_keywords`，由 loader 校验
> `profile.safety.disclaimer` 覆盖 `profile.safety.required_disclaimer_keywords`。
> IT profile 填 IT 的 4 个词（行为不变），HR profile 填 HR 的词。
> `evaluation/rules.py` 再改成从**被评估的那个 profile** 读取，
> 而不是 import 一个全局常量。
>
> 本轮**不实现**（会改动评估门禁的语义，需单独评审），但它是第二域的**硬阻塞**。

### 2.4 ❌ 缺口四：`SafetySpec` 缺少「脱敏规则」这一维

IT 域的脱敏靠 `utils/security.detect_sensitive` 的**固定正则**（手机号/身份证/银行卡）。
HR 域要脱敏的是**薪资数字、绩效等级、病历描述**——现有正则一个都覆盖不到。

- 更糟的是：`disclaimer`/`privacy_notice` 在 profile 里（可换），
  而**脱敏规则本身**是代码里的正则（不可换）。
- 也就是说「隐私提示文案会换，但脱敏行为不会换」——
  切到 HR 域后，系统会照样输出「已自动隐藏您的敏感信息」，
  而实际上一个薪资数字都没隐藏。**这是安全声明与实际行为不符**。

> **结论**：schema 需要 `SafetySpec.redaction_rules`（规则名 → 实现），
> 由 profile 声明启用哪一组。`detect_sensitive` 退化为其中一组 IT 规则。

### 2.5 ✅ 已验证**足够**的部分

- `RoleSpec` 七字段：HR 域零新增
- `IntentSpec` 九字段：HR 域零新增
- `EntityTypeSpec` / `KGSpec`：HR 域零新增
- `TransferSpec`（含按 intent 分流 + 热线 + 下一步）：HR 域零新增
- `DiagnosticSpec = None` + gate 直通：机制已验证
- `fusion_priority` / `steps` / `answer_stream_nodes`：零新增

---

## 3. 据此对 schema 的复核结论

| # | 结论 | 处置 | 阻塞第二域? |
|---|---|---|---|
| 1 | `node` 只能引用内核 11 节点 | 记录边界；拓扑数据化留待 A→B 升级 | **是**（若要新 Agent） |
| 2 | `focus_entity_types` 把「追问」绑死「诊断工具」 | 拆成 `needs_clarification` + `diagnostic` 两个正交维度 | 否（可先只复用诊断门） |
| 3 | 合规关键词写死 IT 措辞 | **下沉到 `SafetySpec`**，loader 校验 profile 自身 | **是**（启动期直接拒绝） |
| 4 | 脱敏规则在代码里，profile 换不掉 | `SafetySpec.redaction_rules` | **是**（安全声明与行为不符） |
| 5 | 其余字段 | 零新增 | 否 |

**一句话**：schema 的**角色/意图/实体/图谱/转人工/编排**六个面已被第二域验证足够；
缺口集中在**安全面**（3 条）与**拓扑面**（1 条）——
这与直觉相反（本以为「加 Agent 节点」是主要难点），但推演说明：
**安全文案与安全行为能否随域切换，才是多域落地的真正门槛。**

---

## 4. 下一步建议（不在本 PR 范围）

1. 先修 §2.3（合规关键词下沉）与 §2.4（脱敏规则进 profile）——
   这两条不改，HR profile 连启动都过不了。
2. 再修 §2.2（追问与诊断解耦）——影响 HITL 门的设计。
3. §2.1（拓扑数据化）是 A→B 升级，单独立项。
4. 补一个**故意残缺的 HR profile**（只声明 intents/entity_types/transfer，
   不声明 safety/diagnostic），跑 `loader._validate` 拿到**真实的报错清单**，
   再与本文件的纸面推演对照——纸面推演只能发现"表达不了"，
   对照才能发现"我以为够用、其实不够"。
