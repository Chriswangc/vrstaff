# VRstaff — 企业级 Agent+RAG 学习路线与面试指南

> 面向 LangChain + LangGraph 技术栈 / 2026 企业生产场景 / 可写进简历的可落地项目

---

## 🎯 定位

**VRstaff 不是低代码 Demo,是一套企业级 Agent + RAG 全链路学习项目。**

- LangChain 负责 **RAG 链路、组件编排、工具封装**
- LangGraph 负责 **复杂 Agent 状态流转、多步骤决策、循环迭代、容错重试**
- 二者结合是企业生产级 Agent 系统的标准组合

适配岗位:AI 应用开发 / RAG 工程 / 智能体开发
适配场景:可落地 / 可面试 / 可写进简历

---

## 📚 五层渐进课程结构

```
L0 工业基线(已有)  →  L1 LangChain 筑基  →  L2 生产 RAG  →  L3 LangGraph 单 Agent  →  L4 高阶生产  →  L5 结构化判定
   20 节点图          LCEL + Runnable         多级切片 + 混合检索    ReAct + Plan-and-Solve       Agentic RAG + Multi-Agent     判定模型 + 置信门控
   (参考对照)            Pydantic + Loader        Rerank + Reorder       Checkpoint + 防护             缓存 + 限流 + 可观测          (概率判定接入生产)
```

| 级别 | 主题 | 状态 | demo 数 |
|------|------|------|---------|
| **L0** | 工业基线(已有 20 节点 LangGraph 系统(11 内核 + 7 员工 + dispatch + handoff)) | ✅ 已有 | — |
| **L1** | LangChain 核心筑基(LCEL/Runnable/Pydantic/Loader) | ✅ 已完成 | 6 |
| **L2** | 生产级 RAG 全链路 | ✅ 已完成 | 7 |
| **L3** | LangGraph 单智能体工程 | ✅ 已完成 | 8 |
| **L4** | Agentic RAG + Multi-Agent + 工程化 | ✅ 已完成 | 8 |
| **L5** | 结构化判定(System One 判定模型接入) | ✅ 已完成 | 5 |

**总计: 34 个 demos,全部按 TDD (Red → Green → Refactor, vertical slicing) 完成**

---

## 🚀 快速开始

### 学习路径

```bash
# 1. 启动项目基础设施(L0 工业基线)
cd VRstaff && ./start.sh

# 2. 进入 backend 目录,按层学习
cd backend

# L1 示例:运行 LCEL 链式 demo(需 DEEPSEEK_API_KEY)
python -m app.learn.l1_langchain_basics.l1_02_lcel_basics

# L2 示例:运行多级切片 demo
python -m app.learn.l2_rag_pipeline.l2_01_chunking_strategies

# L3 示例:运行 ReAct 智能体 demo
python -m app.learn.l3_single_agent.l3_02_react_agent

# L4 示例:运行 Agentic RAG demo
python -m app.learn.l4_advanced.l4_01_agentic_rag

# L5 示例:运行 Choice 闭集分类 demo(离线可跑, 无需 API Key)
python -m app.learn.l5_typed_judgment.l5_01_choice_intent
```

### 测试

```bash
cd backend

# 跑所有 L 层测试
pytest tests/learn_l1/ tests/learn_l2/ tests/learn_l3/ tests/learn_l4/ tests/learn_l5/ -v

# 单独跑某层
pytest tests/learn_l3/ -v

# 跑 L0 回归
pytest tests/ --ignore=tests/learn_l1 --ignore=tests/learn_l2 --ignore=tests/learn_l3 --ignore=tests/learn_l4 --ignore=tests/learn_l5 -q
```

---

## 📖 L1 LangChain 核心筑基(已实施)

| Demo | 主题 | 核心抽象 | 面试采分点 |
|------|------|----------|------------|
| **L1.01** | ChatModel + Prompt | `ChatOpenAI`、`ChatPromptTemplate.from_messages` | invoke/stream/batch 三种调用 |
| **L1.02** | LCEL 链式 | `prompt \| model \| parser` | 为何用 \| 而不是 SequentialChain;同步/异步/流式统一 |
| **L1.03** | Pydantic Parser | `PydanticOutputParser`、`with_retry` | 结构化输出避免格式混乱;解析失败兜底 |
| **L1.04** | RunnablePassthrough | `RunnablePassthrough.assign` | LCEL 中"插入数据"模式 |
| **L1.05** | RunnableBranch | `RunnableBranch` | 链内条件分支;何时用 RunnableBranch vs LangGraph |
| **L1.06** | 自定义 Document Loader | `BaseLoader`、`lazy_load`、`Document` | Document schema 设计;metadata 标准化 |

## 📖 L2 生产级 RAG 全链路(已实施)

| Demo | 主题 | 核心抽象 | 面试采分点 |
|------|------|----------|------------|
| **L2.01** | 多级切片 | `RecursiveCharacterTextSplitter`、`MarkdownHeaderTextSplitter`、`SemanticChunker` | 切片大小/重叠/边界选择;中文场景 |
| **L2.02** | MultiQueryRetriever | `MultiQueryRetriever` + LLM 改写 | 用 LLM 生成多 query 解决近义;成本/收益 |
| **L2.03** | 阈值过滤 | `similarity_score_threshold` | 拒绝低质量召回;TopK 动态调整 |
| **L2.04** | 上下文压缩 | `LLMChainExtractor` | 治冗余提密度;压缩率与精度平衡 |
| **L2.05** | Rerank 集成 | `ContextualCompressionRetriever(CrossEncoderReranker)` | bge-reranker 接入;两阶段架构 |
| **L2.06** | 混合检索 + RRF | `EnsembleRetriever` + RRF | 向量+BM25+图谱三路融合;RRF 算法 |
| **L2.07** | Lost in the Middle | `LongContextReorder` | LLM 注意力弱点;关键片段前置 |

## 📖 L3 LangGraph 单智能体工程(已实施)

| Demo | 主题 | 核心抽象 | 面试采分点 |
|------|------|----------|------------|
| **L3.01** | StateGraph 基础 | `StateGraph`、`add_node`、`add_edge`、`END` | 节点/边/状态机;区别于 Chain |
| **L3.02** | ReAct 智能体 | think + tool + should_continue | LLM 思考 / 工具调用 / 循环迭代 |
| **L3.03** | Plan-and-Solve | plan → execute → verify | 与 ReAct 区别(预先规划 vs 边走边想) |
| **L3.04** | Self-Reflect | generate → reflect → revise | 反思依据;max_revisions 控制 |
| **L3.05** | 工具工程化 | `@tool`、`StructuredTool`、`args_schema=Pydantic` | 参数校验 / 权限控制 / 执行日志 |
| **L3.06** | Checkpoint | `MemorySaver`、`SqliteSaver`、`thread_id` | 断点续跑原理;State 序列化 |
| **L3.07** | 死循环防护 | `RecursionLimit`、重复请求检测 | 死循环治理;should_continue 设计 |
| **L3.08** | 异步流式 | `astream_events(v2)`、`on_chat_model_stream` | 流式 vs 批量;前端 TTFT 优化 |

## 📖 L4 高阶生产(已实施)

| Demo | 主题 | 核心抽象 | 面试采分点 |
|------|------|----------|------------|
| **L4.01** | Agentic RAG | 状态机:decide→retrieve→grade→generate→reflect | 动态决策 RAG;多跳;反思校验 |
| **L4.02** | Multi-hop | `decompose_query` + 并行检索 + merge | 子问题拆解;并行 vs 串行 |
| **L4.03** | Multi-Agent Supervisor | Supervisor + SubAgent(subgraph) | 任务分发;状态隔离;失败兜底 |
| **L4.04** | 缓存层 | `InMemoryCache`、LRU + TTL | 缓存粒度;命中率;TTL 策略 |
| **L4.05** | 限流熔断 | `TokenBucket`、`CircuitBreaker`(CLOSED/OPEN/HALF_OPEN) | 状态机切换;半开探测;实现见 `app/utils/resilience.py` |
| **L4.06** | 可观测 | 节点耗时装饰器 + LangSmith | Metrics/Logs/Traces 三大支柱 |
| **L4.07** | 安全防御 | `<context>` 包裹 + 注入检测 + 权限隔离 | Prompt 注入类型;工具权限白名单 |
| **L4.08** | Deep Agents | `create_deep_agent` + `FilesystemMiddleware(tools=['read_file'])` | ⭐ 与生产不变量对齐(关闭 fs / 无 shell / 关内置 HITL);sub-agent 委派;SandboxBackendProtocol 与 execute 工具的关系 |

## 📖 L5 结构化判定(已实施)

判定层 = System One 决策模型(阿里云百炼 `decision-model-preview`)。一次前向返回
**分类 / 是非判断 / 评分 + 概率分布 + 置信度,不生成文本**,路由与阈值全在代码里。
L5 教的是**判定层**(阈值怎么设、路由顺序、置信门控),传输层见 L0
`app/utils/decision_client.py`。

| Demo | 主题 | 核心抽象 | 面试采分点 |
|------|------|----------|------------|
| **L5.01** | Choice 闭集分类 | `Choice` 原语 + `probabilities` + `confidence` | 生成式 JSON vs 带概率的判定;边界模糊为何可观测 |
| **L5.02** | Noul 段落门控 | 4 问 Noul 电池 + 顺序敏感路由 | ⭐ 路由顺序两个陷阱(注入最先、矛盾早于 include) |
| **L5.03** | Score 复合打分 | 4 维 Score + 代码内加权 | ⭐ 均分法的盲区:友好度满分把安全性拖过线 |
| **L5.04** | 工具调用调度 | Choice 选工具 + `stated` Noul 省略 | ⭐ 没有 stated 问,闭集参数只能瞎猜还猜得很自信 |
| **L5.05** | 置信门控与降级 | 双阈值 + 熔断 + 静默回落 | 概率化组件如何接进生产而不成为单点依赖 |

**L5 全部离线可跑**(零 key 零网络),构造数据里故意混入低置信项让门控逻辑可见:

```bash
cd backend
python -m app.learn.l5_typed_judgment.l5_01_choice_intent
python -m app.learn.l5_typed_judgment.l5_02_noul_rag_gate
python -m app.learn.l5_typed_judgment.l5_03_score_composite
python -m app.learn.l5_typed_judgment.l5_04_tool_dispatch
python -m app.learn.l5_typed_judgment.l5_05_confidence_gating
```

配好 `DASHSCOPE_API_KEY` 后,跑 A/B 基准决定 L0 哪些节点切换:

```bash
python -m app.evaluation.judgment_bench --replay            # 离线回放, 验 harness
python -m app.evaluation.judgment_bench --live --full       # 48 条金标全量
python -m app.evaluation.judgment_bench --live --repeat 3   # ⭐ 加跑几轮测模型噪声
```

**判定结论是三值的**:`Go` / `No-Go` / `噪声内`。唯一正确的对比是
**门控后整条系统** vs **纯基线** 的**配对自助 95% CI**。

三个容易踩的坑(本项目都真踩过):

1. **别拿"高置信子集准确率"去比"基线全量准确率"**。门控只接管部分流量, 其余回落基线,
   上线后跑的是混合体。拿子集比全量等于拿 64% 比 100%, 系统性高估判定侧。
   实测: 子集口径 `0.7742 vs 0.75` 看着赢 2.4pt, 换成系统口径是 `0.75 vs 0.7917` —— **其实是输的**
2. **点估计赢几个百分点不算赢**。48 条金标上那几个百分点完全落在抽样噪声里
3. **改了对照组就要重跑**。基线一度因 prompt 打死 tool-calling 而长期走降级路径
   (结构化成功率仅 3/6, 每题白烧一次 LLM)。修复后基线 0.75 → 0.7917、p50 1798ms → 1048ms。
   A/B 结论绑定的是**当时的基线实现** —— 跟一个坏掉的对照组比出来的结论不算结论

`--repeat` 的用途要说清: 它量的是**模型噪声**。本模型在 3 轮 48 条上逐题答案与打分
**完全一致** (一致率 1.0, 置信度漂移 0.0) —— 它对同一输入是确定性的。所以:
置信度作为门控信号**可信**; 但**重复跑基准不会让区间变窄**, 想缩小区间只能加金标条数。
`--replay` 是确定性回放, 稳定性数字无意义, 脚本会强制降回 1 轮。

报告里的**不一致对 (discordant pairs)** 是能力上限: 实测 48 条里只有 8 组不一致
(1 组判定赢 / 7 组基线赢), **最大可测差值 0.167**。这个数直接告诉你还差多少金标。

**当前实测结论 (2026-09-28)**: conf≥0.5/0.7/0.85 三档 CI 上界全部压着 0、点估计全为负,
判定层**不构成上线依据**, 总开关保持关闭。真优势在**延迟** (108ms vs 1048ms, 快 10 倍)。

---

## 🎓 面试高频考点对照

| 级别 | 核心考点 | 对应 demo |
|------|---------|-----------|
| L1 | LCEL vs SequentialChain / Runnable 接口 / 结构化输出 | L1.02 / L1.03 |
| L2 | Lost in the Middle / Rerank 集成 / 混合检索 / 切片策略 | L2.07 / L2.05 / L2.06 / L2.01 |
| L3 | ReAct / Plan-and-Solve / Self-Reflect / Checkpoint / 死循环防护 / 流式 | L3.02 / L3.03 / L3.04 / L3.06 / L3.07 / L3.08 |
| L4 | Agentic RAG / Multi-Agent / 限流熔断 / 可观测 / Prompt 注入 | L4.01 / L4.03 / L4.05 / L4.06 / L4.07 |
| L5 | 概率化判定接入生产 / 置信门控 / 闭集参数调度 / 顺序敏感路由 | L5.01 / L5.04 / L5.05 / L5.02 |

---

## 🔍 数据扩充(已完成)

- `data/mock/systems.json`: 30 个企业系统
- `data/mock/faqs.json`: 100 个 FAQ(覆盖权限/发布/值班/SLA 等高频场景)
- `data/mock/error_codes.json`: 30 个错误码(PAY/DB/AUTH/API/NETWORK/BIZ/MQ/CACHE 8 类)
- `data/mock/policies.json`: 20 个运维/安全/合规制度
- `data/mock/tools.json`: 8 个 L4 Multi-Agent 演示工具 ⭐
- `data/mock/scenarios.json`: 6 个 L3/L4 演示场景 ⭐
- `data/seed_data.py`: 重写为 JSON 加载 + 自动关系构建

---

## 🎨 前端 ThinkingProcess 5 模式

`frontend/src/components/ThinkingProcess.tsx` 扩展支持:

| 模式 | 触发场景 | 视觉特征 |
|------|---------|---------|
| `static` | L0 默认 | 时间线列表 |
| `react` | L3 ReAct | 嵌套折叠 + Iteration 标签 |
| `plan_solve` | L3 Plan-and-Solve | 左右分栏(Plan / Execute Log) |
| `self_reflect` | L3 Self-Reflect | 版本号 v1/v2/v3 |
| `agentic_rag` | L4 Agentic RAG | 横向步骤条 + 箭头连接 |
| `multi_agent` | L4 Multi-Agent | 树形结构(Supervisor → SubAgent) |

---

## 📝 注释规范(每个 L 层模块顶部 docstring)

1. 模块名 + 作用 + **级别**(L0/L1/L2/L3/L4)
2. **对应 SPEC 章节**(便于学习者对照)
3. **设计思路** 1/2/3(为什么这样设计)
4. **LangChain/LangGraph 抽象映射**
5. **运行方式**(`python -m app.learn.l1_xx_xx`)

---

## 🏗️ 项目结构

```
backend/app/learn/
├── __init__.py                    # 学习路线顶层入口
├── _common/                       # 共享 fixtures
├── l1_langchain_basics/           # L1: LCEL/Runnable/Pydantic/Loader (6 demos)
│   ├── __init__.py                # Seams 索引
│   ├── l1_01_chatmodel_and_prompt.py
│   ├── l1_02_lcel_basics.py
│   ├── l1_03_pydantic_parser.py
│   ├── l1_04_runnable_passthrough.py
│   ├── l1_05_runnable_branch.py
│   └── l1_06_custom_document_loader.py
├── l2_rag_pipeline/               # L2: 多级切片/Retriever/Rerank (7 demos)
├── l3_single_agent/               # L3: StateGraph + 三大范式 (8 demos)
├── l4_advanced/                   # L4: Agentic RAG + Multi-Agent + 工程化 (7 demos)
└── l5_typed_judgment/             # L5: 判定原语 + 段落门控 + 置信门控 (5 demos)

backend/tests/
├── learn_l1/                      # L1 测试 (conftest.py + 6 test files)
├── learn_l2/                      # L2 测试
├── learn_l3/                      # L3 测试
├── learn_l4/                      # L4 测试
└── learn_l5/                      # L5 测试 (离线, 零 key 零网络)

完整性门禁(CI 硬门禁):
  python scripts/list_learn_demos.py --check   # 33 个 demo ↔ 测试配对, 缺测试即失败
  python scripts/audit_learn_docs.py           # 每个模块 docstring 五要素
```

---

## ✅ 验收状态

- [x] L0 现有 60+ 测试全部通过(回归,只补注释)
- [x] L1 6 个模块 + 测试通过
- [x] L2 7 个模块 + 测试通过
- [x] L3 8 个模块 + 测试通过
- [x] L4 7 个模块 + 测试通过
- [x] `start.sh seed` 重建 BM25 索引成功(数据结构已就绪)
- [x] 前端 ThinkingProcess 5 模式组件完成
- [x] 数据 mock 扩充完成(80 → 200+),seed_data.py 可正常导入
- [x] 每个 Python 模块顶部 docstring 符合规范