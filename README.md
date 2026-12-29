<div align="center">

<img src="site/assets/brand-mark.svg" width="56" height="56" alt="VRstaff">

# VRstaff

**企业运营智能体平台** · 工业设备运维与客户经营共用一套可核验的执行底座

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB.svg)](https://www.python.org/)
[![React 18](https://img.shields.io/badge/React-18-149ECA.svg)](https://react.dev/)
[![License MIT](https://img.shields.io/badge/license-MIT-2F6F4E.svg)](LICENSE)
[![Backend Tests](https://img.shields.io/badge/backend-4202%20passed-2F6F4E.svg)](backend/tests)
[![Frontend Tests](https://img.shields.io/badge/frontend-885%20passed-2F6F4E.svg)](frontend/tests)

[源码与议题](https://gitee.com/chris-wanganta/vrstaff) · [English](README.en.md) · [产品概览](#产品概览) · [快速开始](#快速开始) · [验证边界](#验证与边界) · [架构](#架构)

</div>

![VRstaff 统一概览：设备运行、客户经营与待处理事项](site/assets/screens/overview.png)

## 产品概览

VRstaff 面向需要把判断落实到业务动作的团队。设备运维与客户经营是两个并列的业务域，共享身份、权限、任务、审批和审计；业务结论可以引用规则、文档或实时数据，写操作要经过领域规则、安全联锁、审批和执行后复核。

| 业务域 | 已有工作台 | 关键闭环 |
|---|---|---|
| 工业设备运维 | 设备台账、实时报警、检修工单、本体契约、机理规则 | 现场信号 → 机理与规则依据 → 动作前校验 → 审批 → 执行 → 复核 |
| 客户经营 | 客户、联系人、线索、商机、跟进、合同回款、交付与服务 | 客户记录 → AI 工作台检索与建议 → 审批 → 业务动作 → 审计 |

平台层保持领域无关。设备对象、约束、机理、知识和工具由声明式领域包提供；当前包是 [equipment_ops](packs/equipment_ops/)，领域字面量由测试禁止写入产品代码。

## 一次动作如何保持可核验

| 阶段 | 负责的部分 | 留下的记录 |
|---|---|---|
| 读取现场 | L1 工业数据与数据目录 | 数据来源、时间、缺失状态 |
| 给出依据 | L3 机理规则、混合检索、知识图谱 | 规则编号、引用与证据 |
| 检查约束 | L2 本体规则、L1 安全联锁 | DENIED / INTERLOCKED 与原因 |
| 放行副作用 | ActionBus、风险档、幂等键、审批 | 权限、审批与动作审计 |
| 执行工具 | 随包 MCP 工具与领域动作 | 参数、调用结果、任务动作 |
| 核对结果 | 执行后确定性校验 | ops.verification_events |

模型负责理解与提出下一步。答案只从 safety 出口返回，副作用只从 ActionBus 进入业务系统，任务状态只由状态机推进，安全联锁独立于契约和审批。

答案离开 safety 前做六项确定性核对：引用编号、常驻条款、数值依据、高风险结论带证据、**证据编号出处**（引用的规程编号与章节必须在包文档里找得到）与**执行声明**（「建议」不得说成「已执行」）。离线评测之外，独立评审套件让另一个模型逐条复核跑批产物，只采纳「证据落地」的问题，并把 `needs_test_case` 的问题回流成待人工确认的候选用例。

## 快速开始

前置要求：Python 3.11+、Node.js 20+、Docker。完整本地演示还需要 PostgreSQL 17 + pgvector；Neo4j 用于图谱查询，AO 仅用于离线导入初稿，不随默认服务启动。

~~~bash
git clone https://gitee.com/chris-wanganta/vrstaff.git
cd vrstaff
cp backend/.env.example backend/.env
# 至少设置 JWT_SECRET_KEY；真实模型对话需要 LLM_API_KEY
bash start.sh
~~~

启动完成后访问：

- 工作台：<http://localhost:3100>
- API 文档：<http://localhost:18000/docs>

已有数据库上可单独刷新两条主线的合成演示数据：

~~~bash
cd backend
python scripts/seed_demo.py
~~~

演示脚本幂等，只用于本地或隔离测试环境。首次启动会创建管理员；生产环境应显式配置初始密码并及时修改。

## 验证与边界

能力状态使用三个口径：**已运行**、**需要额外配置**、**尚未验证**。

| 能力 | 当前状态 | 如何核对 |
|---|---|---|
| 确定性动作守门、审批拒绝、联锁与执行后复核 | 已运行 | cd backend && python -m app.evaluation.runner --suite task |
| 包黄金集离线档、机理与本体离线评测 | 已运行 | cd backend && python scripts/dev/run_pack_golden.py --mode offline |
| 独立评审套件离线档（证据落地 / 结论策略 / 门禁） | 已运行 | cd backend && python -m app.evaluation.review_runner --input ../docs/baseline/slice1-pack-golden-offline.json --mode offline |
| 前后端单元、守卫与浏览器回归 | 已运行 | make test-safe、cd frontend && npm test、make test-browser-e2e-safe |
| 真实模型黄金集与本体对照 | 需要额外配置 | 配置 LLM_API_KEY 后运行真实模型档脚本 |
| 独立评审真模型档 | 需要额外配置 | 配置 REVIEW_LLM_PROVIDER 与 REVIEW_LLM_API_KEY 后运行 --mode real（评审员永不借用执行侧密钥） |
| 向量检索与重排 | 需要额外配置 | 下载约 4.5GB 的 BGE-M3 与 reranker 模型；缺失时保留 BM25 并显式降级 |
| 模型相关指标在真实供应商上的效果 | 尚未验证 | 不以离线桩分数代替模型能力结论；以实际运行报告为准 |

详细入口见 [评测与验证](docs/README.md) 和 [实施台账](docs/baseline/slice1-implementation-status.md)。测试数是生成快照：后端 4202 条（L0 工业基线 3983 + L1~L5 教学 219），前端 885 条。精确值由 scripts.dev.readme_test_counts --write 刷新，不手改。

## 架构

~~~text
前端 React 工作台
  └─ API（FastAPI 模块化路由）
       └─ L4 app/agent         内核 3 节点 · 多智能体编排 · ActionBus · 任务 · 三处校验
       └─ L3 app/knowledge     BM25 + pgvector + 图谱 · 机理求值 · 本体语义增强
       └─ L2 app/ontology      契约 · 规则 · 对齐 · 快照 · AO 离线初稿导入
       └─ L1 app/data          设备 / 报警 / 工单 / 状态 · 数据目录 · 安全联锁
            PostgreSQL 17 + pgvector · Neo4j（可选图谱查询）
~~~

依赖方向只向下，由 [层级依赖守卫](backend/tests/test_layer_dependency_guard.py) 校验。完整设计见 [架构说明](docs/architecture.md) 与 [设计决策](docs/adr/)。

### 前端设计系统

- 单一浅色工作台：画布 #F4F6F8、内容面 #FFFFFF、凹陷与悬停面 #EEF2F6、发丝边 #DCE3EA。
- 品牌蓝 #1F5FCC、动作加深档 #194EA8；绿色、琥珀色与红色只表达状态，Agent 与检索使用青色强调。
- 页面留白 24px 28px；圆角 4px / 6px / 8px / 12px；字号 12px / 14px / 16px / 24px / 28px，--text-stat 是 28px 指标数字的角色别名。
- 动效刻度 150ms / 200ms / 250ms；代码、日志与轨迹使用深色阅读面。语义 token 的唯一来源是 [tokens.css](frontend/src/styles/tokens.css)，Ant Design、图表与图谱主题由生成管线消费。
- 侧栏入口是统一概览、设备运维、客户经营、合同与回款、知识与自动化、治理与系统六个业务域，具体页面由 [navigation.ts](frontend/src/config/navigation.ts) 声明并继续按权限码过滤。

### 项目结构

~~~text
backend/
  app/                   四层平台、业务模块、可观测、评估与教学
  alembic/               数据库 schema 唯一真相源
  scripts/seed_demo.py   两条主线的幂等合成演示数据
  tests/                 # 4202 tests(L0 3983 + learn_l1..l5 219)
frontend/
  src/                   React 工作台、统一页面模板与设计 token
  tests/                 Vitest 单测与样式/权限守卫
  e2e/                   Playwright 浏览器回归
packs/equipment_ops/     本体、机理、知识、图谱、评测与 MCP 工具
site/                    独立开源站点与真实产品截图
docs/                    架构、ADRs、评测、实施台账与设计记录
~~~

## 参与项目

- 开发环境、命令与提交要求见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 漏洞与敏感信息请按 [SECURITY.md](SECURITY.md) 私下报告。
- 使用问题、环境差异和功能建议见 [SUPPORT.md](SUPPORT.md)。
- 所有参与者遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 项目以 [MIT License](LICENSE) 发布；第三方依赖和字体保留各自许可。
