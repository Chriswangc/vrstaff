# RAG 全链路与可观测（Phase 4 实战记录）

> 面试定位：RAG 是 agent 落地最广的场景，检索链路每一步都能被追问；
> 可观测/FinOps 是 2026 年的新增考察维度。两块都配本项目实证。

## 1. 引用溯源（幻觉治理的产品化终点）

**为什么重要**：RAG 的核心承诺是"答案有出处"。用户/审核/回归测试都需要
"这句话来自哪个文档、可信度多少"——没有溯源的 RAG 在企业场景不可上线。

**本项目数据流**（Phase 4 新增）：
```
graph_rag 五路召回 → RRF 融合 → 重排 (merged 里自带 source/score)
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

> Q: 讲讲你的检索管线。 → A: 五路召回（向量/Milvus + BM25/jieba + 知识图谱
> 邻居扩展 + 外部知识库 WeKnora + MCP/API 扩展源）→ RRF 融合 k=60 →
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
| 五路召回 + RRF + 重排 | backend/app/retrieval/graph_rag.py:172-397 |
| sources 收集与 SSE 下发 | backend/app/api/chat.py:341-349, 415-422 |
| callback 采集器 | backend/app/observability/tracer.py:150-210 TraceCallbackHandler |
| span 入库（静默降级） | backend/app/observability/tracer.py:78-113 |
| run 聚合 / 全局聚合 | backend/app/observability/tracer.py:118-155 |
| trace 查询 API | backend/app/api/traces.py |
| CI 门禁 | backend/app/evaluation/runner.py run_ci_gate |
