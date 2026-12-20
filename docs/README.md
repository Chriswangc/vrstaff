# VRstaff 文档索引

> 本目录是 VRstaff 项目的**文档总入口**。所有规范、设计、教程、学习路线都从这里开始。

---

## 📂 文档结构

```
docs/                                  # 本目录(文档索引)
├── README.md                          # 你正在看
├── architecture.md                    # ⭐ 五条原则 → 代码落点(当前架构)
├── lessons/                           # ⭐ 沉淀的判据与工艺
│   ├── engineering-discipline.md       #   工程约定(健康语义/state 键守卫/协作纪律)
│   └── guard-and-mutation-craft.md     #   守卫与变异工艺判据
├── archive/                           # ⭐ v1 历史(只作留档, 不许照着改代码)
│   ├── legacy-orchestration.md         #   v1 编排架构(supervisor/派单/判定层)
│   ├── browser-walkthrough-batches.md  #   v1 界面走查批次
│   ├── super-agent-alignment.md        #   v1 Super-agent 运行时
│   └── interview/                     #   旧面试作战手册(README + 00~07)
├── learning/                          # 学习路线补充材料
│   ├── interview-qa.md                # 面试采分点速查
│   └── glossary.md                    # 术语表(LangChain/LangGraph)
├── baseline/                          # ⭐ 切片实施台账 + 守卫台账
└── CHANGELOG.md → ../CHANGELOG.md     # 顶层变更日志

specs/                                 # 需求/规约(保持原路径)
├── requirements.md                    # 需求规约
├── agents-spec.md                     # Agent 设计规约
├── safety-spec.md                     # 安全合规规约
├── auth-permissions-spec.md           # 权限规约
├── doccrm-alignment-refactor-spec.md  # ⭐ DocCRM 对齐重构规约(后台式工作台 / CRM 客户经营 / 模块化后端)
├── antd-x-migration-spec.md           # 前端迁移规约
├── evaluation-golden-set.json / evaluation-multihop-set.json /
│   dispatch-injection-golden-set.json → 已随切片 4 · 4-4a 删除
│   （答案文本黄金集在包里 / 多跳与派单注入套件随旧编排退役）
└── task-action-golden-set.json       # 动作守门套件(9 cases, 仓库级)

design/                                # 设计文档(保持原路径)
├── architecture.md                    # 系统架构设计
├── api-design.md                      # API 接口设计
└── kg-schema.md                       # 知识图谱 Schema 设计

LEARN.md                               # L1-L5 学习路线总入口(顶层)
AGENTS.md                              # Agent 架构规约(顶层)
README.md                              # 项目自述(顶层)
```

> **路径策略**:物理路径保持原状(`specs/` `design/` 在仓库根),仅用本目录的 README 提供索引与导航。如果你想把所有规范集中到 `docs/specs/`,可以在 IDE 里设置虚拟路径或在 CI 中自动同步。

---

## 🚀 快速导航(按学习路径)

### 1. 新人入门
- [README.md](../README.md) — 项目自述与快速开始
- [LEARN.md](../LEARN.md) — L1-L5 学习路线总入口
- [AGENTS.md](../AGENTS.md) — Agent 架构规约

### 2. 了解项目
- ⭐ [specs/doccrm-alignment-refactor-spec.md](../specs/doccrm-alignment-refactor-spec.md) — DocCRM 对齐重构规约（后台式工作台 + CRM 客户经营 + 模块化后端；能力地图、21 个模块、横切契约）
- [specs/requirements.md](../specs/requirements.md) — 用户故事与验收标准
- [specs/task-action-spec.md](../specs/task-action-spec.md) — 数字员工执行层(风险闸 / 幂等 / 任务机 / 审批)
- [design/architecture.md](../design/architecture.md) — 系统架构(L0)
- [design/api-design.md](../design/api-design.md) — API 接口契约

### 3. 学习 L1-L5 课程
- [LEARN.md](../LEARN.md) — 每层 demo 详情表 + 面试考点对照
- L1 入门:[LCEL 链式 / Pydantic Parser / 自定义 Loader](../backend/app/learn/l1_langchain_basics/)
- L2 进阶:[多级切片 / 混合检索 / Rerank](../backend/app/learn/l2_rag_pipeline/)
- L3 高级:[ReAct / Plan-and-Solve / Self-Reflect](../backend/app/learn/l3_single_agent/)
- L4 高阶:[Agentic RAG / Multi-Agent / 工程化](../backend/app/learn/l4_advanced/)
- L5 判定:[System One 判定模型接入 / 置信门控](../backend/app/learn/l5_typed_judgment/)

### 4. 面试准备
- [learning/interview-qa.md](./learning/interview-qa.md) — 各 demo 对应的面试题速查
- [learning/glossary.md](./learning/glossary.md) — LangChain / LangGraph 术语表
- ⭐ [architecture.md](./architecture.md) — 当前架构的取舍理由（**先读这个**）
- ⚠️ [archive/interview/README.md](./archive/interview/README.md) — 面试作战手册（**描述 v1 架构，已归档**）
  ⚠️ 旧手册讲的是 20 节点 supervisor 编排那套 —— 已被切片 1–3 删除，**只作历史留档**

### 5. 贡献 / 二次开发
- [CONTRIBUTING.md](../CONTRIBUTING.md) — 贡献流程与代码规范
- [CHANGELOG.md](../CHANGELOG.md) — 变更历史
- [Makefile](../Makefile) — 常用命令(`make help` 查看)

---

## 📚 文档维护约定

1. **新增规约** → `specs/`(根目录),如:`specs/l4-agentic-rag-spec.md`
2. **新增设计** → `design/`(根目录),如:`design/l4-multi-agent-design.md`
3. **教程补充材料** → `docs/learning/`
4. **架构图更新** → [`design/architecture.md`](../design/architecture.md)
5. **变更记录** → `CHANGELOG.md`(顶层)

文档变更后,需要更新本 README 的索引。