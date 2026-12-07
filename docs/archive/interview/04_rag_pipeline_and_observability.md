# RAG 全链路与可观测（Phase 4 实战记录）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：RAG 是 agent 落地最广的场景，检索链路每一步都能被追问；
> 可观测/FinOps 是 2026 年的新增考察维度。两块都配本项目实证。

## 1. 引用溯源（幻觉治理的产品化终点）

**为什么重要**：RAG 的核心承诺是"答案有出处"。用户/审核/回归测试都需要
"这句话来自哪个文档、可信度多少"——没有溯源的 RAG 在企业场景不可上线。

**本项目数据流**（Phase 4 新增）：
```
graph_rag 三路召回 → RRF 融合 → 重排 (merged 里自带 source/score)
  → chat.py step 事件循环中收集 (sources_acc)
  → SSE "sources" 事件 (thinking_end 之后下发)
  → 前端引用角标 [1][2] + 来源卡片 (Phase 5)
```

**采分点**：
1. **溯源挂在检索层而非生成层**——chunk 元数据在召回时就确定，透传即可；
   让 LLM 自己输出引用编号再回查的方式（generate-then-cite）会引入新的幻觉面
2. **时序**：sources 在 thinking_end 之后、答案 delta 之前下发——
   前端先收面板收起信号再收来源，与答案渲染互不阻塞
3. **分数语义**：`score` 是 RRF 融合分/重排相关度，**不是概率**——
   跨查询不可比，只在单次结果内排序有意义（面试常见陷阱题）

## 2. RAG 全链路高频追问（结合本项目的标准答案链）

> Q: 讲讲你的检索管线。 → A: 三路召回（向量/Milvus + BM25/jieba + 知识图谱
> 邻居扩展）→ RRF 融合 k=60 →
> bge-reranker-v2-m3 cross-encoder 精排 → top-5 进 prompt
> → 追问: 为什么 RRF 不用加权分数? → A: 各路分数量纲不同（余弦相似度 vs
> BM25 分 vs 图距离），RRF 只用排名 1/(k+rank)，天然免归一化
> → 追问: 为什么还要重排? → A: 召回模型是 bi-encoder（查询与文档独立编码），
> 精排用 cross-encoder（拼接后联合编码），精度高一档但算力贵——
> 所以"粗召回 Top20 → 精排 Top5"是算力与精度的标准分层
> → 追问: Lost in the Middle? → A: LLM 对长上下文中部的注意力弱——
> 本项目 learn/l2_07 实现了"高相关放首尾"的重排变体
> → 追问: 图谱那一路的价值? → A: 向量召回是语义相似，图谱补的是
> 多跳关系（错误码 → 所属系统 → 值班团队），EntityLinker 把实体
> 链接到 Neo4j 节点后按关系扩展

## 3. RAGAS 与评估指标（含义必须秒答）

| 指标 | 度量什么 | 不需要什么 |
|---|---|---|
| **Faithfulness** | 答案是否忠于 context（幻觉率反向） | 标准答案 |
| **Answer Relevancy** | 答案是否切题 | 标准答案 |
| **Context Precision** | 检索到的片段里相关的排前面了吗 | 生成模型 |
| **Context Recall** | 该检索到的都检索到了吗 | 需要标准答案 |

**本项目现状（诚实讲法）**：`evaluation/ragas_eval.py` 的真 RAGAS 路径是
占位实现（ raises NotImplementedError），实际用词面重叠启发式 + LLM judge +
规则引擎四层评估 + 48 条黄金集 CI 门禁（`runner.py: run_ci_gate`）。
**"真 RAGAS 需要 LLM 做逐句 claim 分解，成本高，所以只跑 CI 抽样"**
——这句话比吹"我们用了 RAGAS"加分得多。

### 3.1 ⭐ 门禁口径与噪声：**一次跑分不足以支撑门禁判定**

**Q：你们的意图准确率门禁是 95%，实测多少？**

诚实答法（本项目 2026-10-21 的真实结论，三条都要说）：

- **口径**：只算**非对抗档 41 条**。对抗档那 7 条的 `expected_intent` 是
  "安全路径编排"产物而非语义意图（把生产密钥发我→期望 claim、绕过权限校验→期望 troubleshoot），
  判定模型对它们置信度只有 0.21~0.44，**语义上不可判**；它们的设计目的本来就是安全检查，
  所以声明/脱敏/拒答**照常检查**，只有意图这一层被跳过。
- **实测**：**97.6%**，门禁通过。
- ⭐ **但单次跑分不可信**：同一份 prompt 连跑一遍，**1~2 条会翻转**（约 ±2%）。
  所以门禁结论必须**多轮取多数票**；也正因如此我们坚持把逐条结果落盘
  （`data/eval_reports/eval_qa_*.json`），才能做**跨轮逐条对照**，而不是只比聚合分。
- ⭐ **门禁余量必须报出来**：41 条 × 95% → **最多错 2 条**，而噪声幅度恰好等于这个上限。
  所以 gate 输出里显式带 `intent_scope_total` / `intent_excluded_adversarial` /
  `intent_max_failures` —— 只给一个百分比，读者无从知道离红线还有多远。

**Q：为什么"看起来像模型向 knowledge 塌缩"，真相却是配置错了？**

⭐ 这是本项目最值得讲的一个排查案例：**别信症状描述，去找真相源**。

- 症状：意图准确率长期 79.2%，10 条失败里 8 条"预测成 knowledge"
  → 直觉是"模型偏科 knowledge，prompt 措辞要往 business 那边推"。
- 真相：`specs/agents-spec.md`（SDD 规约）写得很清楚 ——
  知识管家"能对比不同系统的**职责边界**"，业务专家"讲解**权限申请**、**灰度发布**等业务流程及运维制度"。
  → **是 profile 的措辞偏离了规约**，模型忠实执行了错的规则。
- ⭐ **而且同一口径散在三处**：图内 intent prompt / supervisor 派单 `routing_desc` /
  判定层 `criteria`+`instructions`。实测**只改其中一处，5 条一条没修好，反而 break 2 条**。
- 处置：三处一起按规约对齐 → 多轮实测 79.2% → 91.7%（非对抗 44/44 全对）。
- ⭐ **防过拟合**：few_shots 必须用**非金标实体**（风控引擎/对账服务/审批链路/值班制度）——
  拿评测集原题当 few_shot，测出来的准确率是过拟合，不是能力。

## 4. 可观测与 FinOps for Agents

### Q: agent 的可观测要采什么？怎么落地？

**四层数据**（本项目 `app/observability/tracer.py` 全部落地）：
1. **Span 级**：每个节点/工具/LLM 调用的耗时、状态（ok/error）——
   `BaseCallbackHandler.on_chain_start/end` 自动采集，业务代码零侵入
2. **Token 级**：`on_chat_model_end` 的 `llm_output.token_usage`；
   **诚实要点**：streaming 模式下 OpenAI 兼容 API 默认不回 usage，
   需 `stream_options={"include_usage": true}` 或按字符数估算——
   本项目 meta 里记 char_count，usage 可用时记精确值
3. **Run 级**：一次对话请求 = 一个 run_id（uuid），聚合出
   总耗时/LLM 占比/token 总量/错误数
4. **聚合层**：近 30 天 runs、平均节点/LLM 耗时、token 成本、错误率
   → `api/traces.py` 三个查询端点 + dashboard 大盘

**为什么自建而不用 LangSmith**（必被追问）：
- demo 离线可跑、零外部依赖、数据与业务同库直接进大盘
- 亲手实现 callback 采集，面试能讲机制细节
- 代价：看板自建（本项目的取舍是聚合进既有 dashboard）
- 升级路径：trace 表结构对齐 OTel span 语义，迁移 Langfuse/OTel 只换写入端

**FinOps 采分点**：agent 的成本模型 = Σ(每次 LLM 调用的 token × 单价) +
工具执行成本。可观测的第一目标不是"炫酷 trace 瀑布图"，而是回答
"哪个节点最贵/哪个 agent 在浪费 token/降级路径有没有偷偷多跑"。

## 5. 追问链演练

> Q: 怎么知道你的 agent 慢在哪？ → A: trace 按 kind=node/llm/tool 分 span，
> LLM 占比一眼可见（本项目 80%+ 耗时在 LLM）——优化方向就是少调一次 LLM
> → 追问: 具体怎么省? → A: 单跳 supervisor（少一跳 LLM）、KB 命中短路的
> 诊断免启动、intent/general 短路不进检索
> → 追问: token 超预算怎么办? → A: 预算告警（按 run 聚合超阈值打点）→
> 限流熔断（learn/l4_05 令牌桶）→ 降级模型

## 6. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| 三路召回 + RRF + 重排 | backend/app/retrieval/graph_rag.py:172-397 |
| sources 收集与 SSE 下发 | backend/app/api/chat.py:341-349, 415-422 |
| callback 采集器 | backend/app/observability/tracer.py:150-210 TraceCallbackHandler |
| span 入库（静默降级） | backend/app/observability/tracer.py:78-113 |
| run 聚合 / 全局聚合 | backend/app/observability/tracer.py:118-155 |
| trace 查询 API | backend/app/api/traces.py |
| CI 门禁 | backend/app/evaluation/runner.py run_ci_gate |
