# VRstaff Agent 现代化改造：工具生态 + Supervisor + 面试导向

## 双目标学习主线（你选定的方向）

1. **架构升级**：把 9-Agent 静态路由图升级为 **LLM Supervisor 动态调度 subagent + MCP 工具生态** 的 2026 主流架构，配套真流式、checkpoint、结构化输出、自建 trace、引用溯源。
2. **面试导向（贯穿全程）**：每个阶段完成后，我在交付总结里**着重讲解该阶段的高频面试考点**（为什么这么设计、面试官会怎么追问、常见错误答案），并沉淀为 `docs/interview/` 中文文档，代码处全部带 `file:line` 对照——面试时能直接指着真实代码讲。最终产出《面试作战手册》。

每阶段按项目既有 SDD/TDD 纪律执行（seams → RED → GREEN → REFACTOR，每阶段至少一个 commit）。

## 面试考点地图（每阶段聚焦讲透）

| 阶段 | 高频面试考点（着重讲解） |
|---|---|
| P1 真流式+结构化输出 | SSE vs WebSocket、TTFT 优化、astream_events v2 事件模型、with_structured_output vs json.loads 的容错对比 |
| P2 工具生态 | function calling 原理、@tool/StructuredTool 工程、MCP 协议（为什么存在/tools-resources-prompts/stdio vs SSE/安全）、工具注册与权限 |
| P3 Supervisor | LangGraph 编排全家桶：StateGraph/条件边/reducer、checkpoint 短期 vs 长期记忆、thread_id、interrupt 真 human-in-the-loop、subgraph 状态隔离、Supervisor vs Swarm vs 分层多智能体的选型 |
| P4 引用溯源+trace | RAG 全链路（分块/混合检索/RRF 融合/重排/Lost in the Middle）、幻觉治理与引用溯源、RAGAS 指标含义（faithfulness/context precision）、可观测与 token 成本治理（FinOps） |
| P5 前端 | 流式渲染、Agent 过程透明化如何做产品化 |
| P6 手册 | 项目自述话术（3 分钟版/深挖版）、每个技术决策的"备选方案对比"追问链 |

## 目标架构（Phase 3 完成后）

```
entry: entity_extraction（保留，图谱链接需要）
   ↓
supervisor（LLM + bind_tools）：
  ├─ ask_knowledge / ask_business / start_troubleshoot / file_claim / chat_general（subagent 工具）
  ├─ 内置工具：search_kb / search_code / read_file / query_db（registry 提供）
  ├─ MCP 工具：extensions 配置的 MCP 服务器动态发现
  └─ 直接作答（general 短路）
   ↓ supervisor 循环（限步数）
safety_compliance（强制收敛，不可绕过）→ answer_fusion → END
```

红线不动：safety 收敛、权限四元组注入 state、检索五路降级。

## Phase 0 — 依赖与地基（小）

1. `requirements.txt`：langgraph `>=0.2,<0.3` → 1.x 生态（含新拆分的 `langgraph-checkpoint-sqlite`），补 `mcp` 包（当前 mcp_client.py 惰性导入会 raise）
2. 全量 pytest 修复升级破坏点
3. 前端删遗留死代码：`WeknoraManager.tsx` + `stores/weknora.ts`（已被 ExtensionManager 取代）；`ThinkingProcess.tsx` **保留**（Phase 5 接入）
4. 📝 面试文档：《LangGraph 版本演进与生态拆分》——面试常考"你用的什么版本、为什么"

## Phase 1 — 真流式 + 结构化输出（l3_08/l1_03 回移）

1. `api/chat.py`：token 事件从"1字符切块伪装"改为 `graph.astream_events(version="v2")` 的 `on_chat_model_stream` 真 token；step 事件格式不变
2. `intent.py`/`entity.py`：`json.loads` → `with_structured_output(Pydantic)` + 降级保留
3. 前端 `client.ts`/`chat.ts`：AbortController 停止生成管道
4. 测试：结构化输出降级、SSE 事件序列契约
5. 📝 面试文档：《流式与结构化输出》

## Phase 2 — 工具生态层（主线核心）

1. 新建 `app/agents/tools/registry.py`：统一工具注册中心 — diagnostic_tools 8 个 @tool + 新增 search_knowledge（五路检索包装为工具）+ MCP 动态工具；SQL 写拦截保留
2. `mcp_client.py` 升级：`list_tools()` 发现 + MCP schema → LangChain StructuredTool 适配器；extensions 的 MCP 配置变为 agent 工具源（保留检索源双身份）
3. 测试：registry 合并、MCP 适配（mock server）
4. 📝 面试文档：《MCP 与工具工程》

## Phase 3 — Supervisor 多智能体重构（最大项）

1. 新建 `app/graph/supervisor.py`：真 LLM supervisor（bind_tools 决策，超越 l4_03 启发式版）；4 个业务 agent 改造为 subgraph subagent（内部获得 registry 工具子集）
2. DiagnosticAgent 收编：troubleshoot subagent 内用 LangGraph `interrupt()` 实现真 human-in-the-loop（原字符串标记暂停废弃），`Command(resume=...)` 恢复
3. Checkpoint 生产化（l3_06 回移）：`compile(checkpointer=SqliteSaver)`，thread_id=conversation_id；后端自回灌历史，前端传 history 改为可选
4. 同步三处角色名 + `chat.py` STEP_INFO + supervisor 轨迹入 state；旧 `router.py` 移除（git 留档）；`specs/`+`design/`+`LEARN.md`+`AGENTS.md` 同步
5. 测试：supervisor 决策（mock LLM）、interrupt 暂停/恢复、checkpoint 多轮续聊
6. 📝 面试文档：《LangGraph 编排与多智能体》（本项目的面试核心弹药库）

## Phase 4 — 引用溯源 + 自建 trace（后端）

1. state 增加 `sources[]`（doc_name/doc_id/source_type/score）；SSE 新增 `sources` 事件
2. 自建轻量 trace（你选定）：`app/observability/` + SQLite `agent_traces` 表（节点/工具耗时、token 用量、检索命中、降级路径）；`api/traces.py` + `dashboard.py` 聚合
3. 测试：sources 透出、trace 写入聚合
4. 📝 面试文档：《RAG 全链路与可观测》

## Phase 5 — 前端大改（四项全做 + 品牌化）

1. **引用溯源**：引用角标 [1][2] + 来源卡片（名称/分数/类型/跳转）
2. **过程透明化**：接入 ThinkingProcess 六模式 + supervisor 轨迹 + 工具调用卡片 + token 统计
3. **可控性**：停止生成、截断式重新生成（修复追加污染 bug）、消息编辑重发
4. **性能**：消息列表 memo + 虚拟滚动、可控钉底
5. **品牌化高级化**：基于"极简墨黑"token 体系升级 — logo/wordmark、克制渐变与玻璃拟态、微交互、空态/加载态精修、图表主题统一；暗色模式同步
6. 📝 面试文档：《Agent 产品前端设计》

## Phase 6 — 回归 + 面试作战手册

1. 48 条黄金集 runner 全量回归 + CI 门禁
2. 全部文档同步（AGENTS.md/LEARN.md/specs/design）+ CHANGELOG
3. 📘 **《面试作战手册》**（`docs/interview/`）：项目自述话术（3 分钟版 + 深挖版）、高频追问链清单（如"为什么 Supervisor 不用 Swarm→追问状态隔离→追问 checkpoint 实现"）、每个技术决策的备选方案对比表、本项目独有亮点讲法（真 HITL、MCP 双身份、自建 FinOps trace）

## 执行顺序与风险

- 硬依赖链 P0→1→2→3；P4 可与 P3 并行；P5 依赖 P1+P4；P6 收尾。每阶段结束均为可演示状态，随时可停
- **langgraph 0.2→1.x** 是最大不确定项：P0 单独升级全量测试兜底
- **DeepSeek function calling 稳定性**：supervisor 决策解析失败时降级回静态路由简化版
- 中途想砍范围：砍 P5.4/5.5 和 P4.2 不伤主线；面试文档不砍（成本极低、收益最高）