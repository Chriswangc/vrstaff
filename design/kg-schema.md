# 知识图谱 Schema 设计（保险垂类）

## 设计理念

> **为什么用知识图谱而不是纯向量检索？**
>
> 向量检索只能理解"语义相似"（比如 "重疾" 和 "重大疾病"），但不理解结构化关系。
> 知识图谱可以回答"康宁重疾险保哪些病"、"错误码 ERR-C4001 对应哪个 FAQ"、"理赔部负责哪些 FAQ" 这类需要关系推理的问题。
> GraphRAG 的核心思想就是：向量检索 + 图谱扩展，两者互补。

---

## 节点类型（8 种）

### Product（保险产品）

保险公司的具体险种产品。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 产品名称（唯一） |
| category | str | 险种分类：critical_illness/medical/accident/life/annuity/universal |
| status | str | 状态：active/deprecated/coming_soon |
| description | str | 产品简介 |

**示例数据**：
- 康宁终身重大疾病保险 (critical_illness, active)
- 安心百万医疗险 (medical, active)
- 安行天下综合意外险 (accident, active)
- 福禄年金保险 (annuity, active)
- 万福万能型终身寿险 (universal, active)

---

### Feature（保障责任）

产品包含的保障责任/功能特性。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 保障责任名称 |
| module | str | 所属模块：critical_illness/medical/accident/life/annuity/universal |
| description | str | 责任说明 |
| tier | str | 适用险种：重疾险/医疗险/意外险/寿险/年金险/万能险 |

**示例数据**：
- 重大疾病保障 (critical_illness, 重疾险)：120 种重大疾病确诊即赔，按基本保额 100% 给付
- 住院医疗报销 (medical, 医疗险)：住院费用年度额度内报销，不限社保目录
- 意外身故伤残 (accident, 意外险)：意外身故/伤残按保额给付，伤残按等级比例赔付
- 养老年金领取 (annuity, 年金险)：约定年龄起每年领取年金，保证领取 20 年
- 万能账户复利 (universal, 万能险)：保费/年金转入万能账户按月复利增值，保底利率以上浮动

---

### FAQ（常见问题）

预定义的保险问题和答案。

| 属性 | 类型 | 说明 |
|------|------|------|
| question | str | 问题标题 |
| answer | str | 答案内容 |
| category | str | 分类：underwriting(投保)/claim(理赔)/policy(保单)/terms(条款) |
| tags | list[str] | 标签 |
| priority | int | 优先级 1-5 |

**示例数据**：
- "如何在线投保？" (underwriting, priority=5)
- "重疾理赔需要什么材料？" (claim, priority=5)
- "犹豫期内退保能退多少钱？" (terms, priority=4)
- "两年不可抗辩条款是什么？" (terms, priority=4)

---

### ErrorCode（错误码）

保险业务系统（投保 / 支付 / 保单查询 / 理赔）的错误码及含义。前缀分组：I=投保流程、P=支付、Q=保单查询、C=理赔、S=系统。

| 属性 | 类型 | 说明 |
|------|------|------|
| code | str | 错误码（唯一） |
| message | str | 错误信息 |
| severity | str | 严重程度：info/warning/error/critical |
| cause | str | 常见原因 |
| solution | str | 解决方案 |

**示例数据**：
- ERR-I1001: "实名认证失败" (error, "身份证号与姓名不匹配或公安部校验未通过")
- ERR-P2002: "支付失败" (error, "银行卡余额不足、卡片状态异常或银行风控拦截")
- ERR-C4002: "理赔材料格式不支持" (warning, "上传文件非 jpg/png/pdf 或超过 10MB")
- ERR-Q3003: "保单已失效" (error, "保单已退保、满期或断缴超 2 年未复效")

---

### Policy（保险条款）

保险合同条款、监管规定。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 条款名称（唯一） |
| category | str | 分类：cooling_off(犹豫期)/disclosure(健康告知)/claim_timeline(理赔时效)/exclusion(免责)/surrender(退保)/grace_period(宽限期)/incontestability(不可抗辩)/privacy/general_terms/risk_disclosure |
| content | str | 条款内容摘要 |
| effective_date | str | 生效日期 |
| source_url | str | 原文链接 |

**示例数据**：
- 犹豫期规定 (cooling_off, "长期险犹豫期 15 天，期内退保全额退款")
- 健康告知要求 (disclosure, "投保人须如实告知被保险人健康状况，否则可能影响理赔")
- 理赔时效规定 (claim_timeline, "30 日内核定，达成协议后 10 日内赔付")
- 免责条款 (exclusion, "故意行为、犯罪行为、酒驾等情形不承担给付责任")
- 投资风险提示 (risk_disclosure, "年金/万能/分红险不保证收益，过往业绩不代表未来")

---

### Department（部门）

负责处理特定保险业务的部门。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 部门名称 |
| responsibility | str | 职责范围 |
| contact | str | 联系方式 |

**示例数据**：
- 理赔部 (理赔案件审核、调查与赔付)
- 核保部 (健康告知审核、承保决定：标准/加费/除外/延期/拒保)
- 客服部 (咨询解答、投诉受理、保全服务预约)
- 法务部 (条款解释、理赔纠纷处理、法律诉讼)

---

### Restriction（投保限制）

产品投保/理赔的限制条件。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 限制名称 |
| value | str | 限制值 |
| unit | str | 单位 |
| description | str | 说明 |

**示例数据**：
- 投保年龄-成人重疾 (18-55, "周岁", "成人重疾险投保年龄限制")
- 等待期-重疾 (90, "天", "重疾险等待期，期内出险仅退保费")
- 免赔额-百万医疗 (10000, "元/年", "年度免赔额，社保报销超免赔额部分可报销")
- 犹豫期-长期险 (15, "天", "长期险犹豫期，期内退保全额退款")

---

### PricePlan（保费方案）

产品定价 / 保费测算信息。

| 属性 | 类型 | 说明 |
|------|------|------|
| name | str | 方案名称 |
| price | float | 价格 |
| currency | str | 货币 |
| billing_cycle | str | 计费周期：yearly/one_time |
| user_range | str | 适用人群/年龄 |

**示例数据**：
- 康宁重疾-30岁男50万30年缴 (12500, CNY, yearly, "30岁男")  → ¥12500/年
- 安心百万医疗-30岁有社保 (298, CNY, yearly, "30岁")  → ¥298/年
- 安行天下意外-100万 (308, CNY, yearly, "18-65岁")
- 福禄年金-年缴10万缴10年 (100000, CNY, yearly, "30-55岁")
- 万福万能-趸交5万起 (50000, CNY, one_time, "18-70岁")

---

## 关系类型（12 种）

| 关系 | 方向 | 说明 | 示例 |
|------|------|------|------|
| HAS_FEATURE | Product → Feature | 产品含保障责任 | 康宁终身重大疾病保险 → 重大疾病保障 |
| HAS_FAQ | Product → FAQ | 产品关联 FAQ | 康宁终身重大疾病保险 → 重疾理赔需要什么材料？ |
| HAS_RESTRICTION | Product → Restriction | 产品有投保限制 | 康宁终身重大疾病保险 → 投保年龄-成人重疾 |
| HAS_PLAN | Product → PricePlan | 产品有保费方案 | 康宁终身重大疾病保险 → 康宁重疾-30岁男50万30年缴 |
| CAUSES_ERROR | Feature → ErrorCode | 保障责任可能产生错误 | 住院医疗报销 → ERR-C4002 |
| RESOLVES | ErrorCode → FAQ | 错误码对应解决方案 | ERR-I1001 → 投保需要哪些材料？ |
| RELATES_TO | FAQ → FAQ | FAQ 间关联 | 犹豫期内退保能退多少钱？ → 如何办理退保？ |
| GOVERNS | Policy → Product | 条款适用于产品 | 犹豫期规定 → 康宁终身重大疾病保险 |
| APPLIES_TO | Policy → Feature | 条款适用于保障责任 | 健康告知要求 → 重大疾病保障 |
| HANDLES | Department → FAQ | 部门负责 FAQ | 理赔部 → 理赔需要准备哪些材料？ |
| RECOMMENDS | FAQ → Department | 建议联系部门 | 理赔金额和预期不符怎么办？ → 理赔部 |
| REQUIRES | Feature → Feature | 保障责任依赖 | 质子重离子医疗 → 住院医疗报销 |

---

## 图谱可视化（保险实体）

```
                    ┌──────────────┐
                    │  犹豫期规定   │ ← Policy（cooling_off）
                    └──────┬───────┘
                           │ GOVERNS
                    ┌──────▼────────────────┐
                    │ 康宁终身重大疾病保险    │ ← Product
                    └──┬───┬───┬───┬────────┘
          HAS_FEATURE │   │   │   │ HAS_PLAN
        ┌─────────────┘   │   │   └──────────┐
        ▼                 │   │              ▼
┌──────────────┐          │   │     ┌──────────────────────┐
│ 重大疾病保障  │← Feature │   │     │ 30岁男50万30年缴     │ ← PricePlan
└──────┬───────┘          │   │     │ ¥12500/年            │
       │ CAUSES_ERROR     │   │     └──────────────────────┘
       ▼                  │   │ HAS_RESTRICTION
┌──────────────┐          │   ▼
│  ERR-I1002   │  ┌──────────────────┐
│ 健康告知校验  │  │ 投保年龄-成人重疾 │ ← Restriction
└──────┬───────┘  │ 18-55 周岁       │
       │ RESOLVES  └──────────────────┘
       ▼                 │ HAS_FAQ
┌──────────────┐         ▼
│健康告知是    │  ┌──────────────────────┐         ┌──────────────┐
│什么？怎么填？│  │ 重疾理赔需要什么材料？│← FAQ    │  理赔部       │← Department
└──────────────┘  └──────────┬───────────┘        └──────┬───────┘
                             │ HANDLES                    │
                             └────────────────────────────┘
```

---

## Entity Linking 策略

**问题**：用户口语化表达（"康宁重疾"、"百万医疗"、"那个管大病的险"）与知识图谱中的规范实体（"康宁终身重大疾病保险"、"安心百万医疗险"）不匹配。

**解决方案**：Entity Linking，阈值 0.85

```python
# 用户说 "康宁重疾理赔需要啥材料"
# 1. LLM 抽取实体: {"value": "康宁重疾", "type": "product"}
# 2. 向量化 → ChromaDB 搜索 Product 节点（entities 集合）
# 3. 相似度最高: "康宁终身重大疾病保险" = 0.91
#    保险产品名多含通用词（康宁/重疾/终身），语义向量化对缩写有较好鲁棒性
# 4. 0.91 > 0.85 → 链接成功，canonical = "康宁终身重大疾病保险"
# 5. 如果最高相似度 < 0.85 → 宁漏勿错，不强行链接，交由业务 Agent 兜底拒答
```

**为什么阈值是 0.85？**
- 太低（0.7）：容易错误链接（"康宁终身寿险" 匹配到 "康宁终身重大疾病保险"——两款产品名前缀相同但险种不同）
- 太高（0.95）：很多有效链接被拒绝（"百万医疗" 与 "安心百万医疗险" 相似度约 0.87）
- 0.85 是经验值，平衡准确率和召回率

**保险场景的特殊处理**：
- 错误码正则化：用户输入"1001"应补全为"ERR-I1001"再匹配 ErrorCode 节点
- 险种泛化词：用户说"重疾险"应保留为泛化实体，用于多产品召回（康宁/康佑/安享无忧等多款重疾险）
