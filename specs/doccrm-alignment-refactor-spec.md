# SDD 规约：DocCRM 对齐重构（后台式工作台 · CRM 客户经营 · 模块化后端）

状态：**规约已定，实施中**（2026-12-21 项目所有者批准并指示开始实施）。本规约是本轮重构的唯一规约。
决策记录见 `docs/adr/0008-doccrm-alignment.md`（切片 0 落盘）。
实施进度记在本规约 §十三（模块状态总表 + 逐轮进度记录），不另建台账文件。

来源：38 轮设计对谈（grilling），38 个决策点里 32 个按推荐落定、6 个未按推荐落定
（决策 1、8、11、18、35、38，后果写在各自条目里）。冲突时以本规约为准；
实施之后以代码为准，并把偏差回写到 §十四 的「对账」小节。

参考对象：[jitOffice/DocCRM](https://github.com/jitOffice/DocCRM)（`main` 分支，2026-12-19；GPL-3.0）。
**只学结构与模式，代码全部在 Python / React 里重写，不移植其源码。**
DocCRM 自己的两处短板不照搬：图渲染没用 G6（自写 canvas）、AI 工作台是 700ms 轮询；
VRstaff 现有的 G6 与 SSE 流式保留。

> 一句话：把「对话为中心的单模块工作台」换成
> 「后台式工作台（工作台为首页）+ CRM 客户经营域 + 按业务域分模块的后端」。
> L1–L4 内核、四个唯一出口、三处校验一行不动。

---

## 一、问题陈述（Problem Statement）

**一、前端是「一个对话页 + 若干工具页」，不是一个工作台。**

- 没有路由：当前视图是 `App.tsx` 里的一个 `useState`，刷新永远回到对话页，页面不可深链。
- 侧栏固定六组（会话 / 运行 / 资产 / 知识 / 语义 / 系统）共 14 个视图，被十来个契约测试钉死；
  对话是唯一主入口。
- 没有「今天要做什么」的地方：待办、待审批、业务指标散落在各页。

**二、产品只有半个业务。**

- 设备运维域能记录设备、报警、检修工单，却不知道设备属于哪个客户、谁在付钱、维保合同何时到期。
- `eam.equipment` 没有客户 / 负责人 / 站点字段；`work_order.work_orders` 的 `asset_no` 在种子里故意留空；
  设备域与「客户经营」之间没有任何键。

**三、后端没有可扩展的产品层。**

- 16 个路由、6237 行平铺在 `app/api/`；请求模型内联、SQL 写在路由里、返回临时 dict。
- 记录级数据范围只有文档有；团队是平铺的一层、只用于文档可见性；任务 / 设备 / 工单没有负责人字段。
- 没有操作审计表；管理端改动不留痕。
- 审批中心不可复用于业务：`task_approvals` 的语义是「允许执行某任务的某个工具动作」
  （`task_id`、`action_id` 均非空），没有审批对象与载荷。
- 认证：access 2h / refresh 30d，刷新令牌无状态、不轮换、不吊销，登出是空操作。

**四、接口面即将翻倍，类型靠手写。**

- 前端每个 `src/api/*.ts` 手写 interface，没有单一来源；CRM 接口上来后前后端漂移风险随之翻倍。

---

## 二、解决方案（Solution）

重构之后，从使用者的视角看：

- **销售**登录后落在工作台，看到自己的待跟进线索、进行中商机与待办；
  在「客户经营」里维护线索 → 客户 → 联系人 → 商机 → 跟进，公海里能认领客户；
  在「合同与回款」里出报价、签合同、登记回款，报价提交后进审批。
- **审批人**在「我的待审批」里一次处理任务动作审批与业务审批，审批详情是一张整页。
- **运维工程师**在「设备运维」里看台账、报警、检修工单；设备详情直接看到归属客户与服务历史。
- **客户成功**在「客户运营」里管理服务工单、交付项目与续约；从服务工单一键发起检修工单。
- **所有人**都能在 URL 上直达任何页面并刷新保持；详情是右侧抽屉，可以深链；
  界面观感与 DocCRM 一致（同一套设计 token），单主题浅色。
- **维护者**面对的是一个新顶层包 `app/modules/<domain>/`：每个业务域一份
  router / service / repository / schemas / permissions；数据范围、审计、错误与分页各只有一处实现；
  前后端类型由 OpenAPI 生成；存量接口的 URL 与响应形状零变更。

---

## 三、用户故事（User Stories）

**销售**

1. 作为销售，我想登录后直接看到与自己相关的指标和待办，这样不必逐页去找。
2. 作为销售，我想把线索转化为客户和商机，这样不用重复录入。
3. 作为销售，我想用看板看商机的阶段分布，这样知道该推进哪一单。
4. 作为销售，我想在公海里认领无人负责的客户，这样资源不浪费。
5. 作为销售，我想新建客户时被告知名称与已有客户重复，这样不会建出重复档案。
6. 作为销售，我想在客户详情里直接看到设备清单、合同、服务工单和跟进时间线，这样不用跨页拼信息。

**审批人**

7. 作为审批人，我想在一个列表里看到所有等我处理的审批（业务 + 任务动作），这样不漏单。
8. 作为审批人，我想在审批详情里看到业务快照与之前的处理记录，这样判断有依据。
9. 作为审批人，我不能批准自己提交的审批。

**运维工程师**

10. 作为运维工程师，我想按状态和严重度筛选报警并确认，这样处理有留痕。
11. 作为运维工程师，我想创建和关闭检修工单，这样工单状态与现场一致。

**客户成功**

12. 作为客户成功，我想从服务工单发起检修工单并回填关联，这样两边的记录对得上。
13. 作为客户成功，我想维护交付项目与续约计划，这样到期前能跟进。

**系统管理员**

14. 作为管理员，我想给角色配置数据范围（全部 / 本团队 / 本人），这样不用为范围问题新建角色。
15. 作为管理员，我想在操作审计页查到谁在何时改了什么，这样出问题能追。
16. 作为管理员，我想在图谱同步页看到失败事件并重试或重建，这样关系图谱不会悄悄过期。
17. 作为管理员，登出后我希望刷新令牌立即失效，令牌泄露后能被识别。

**维护者**

18. 作为维护者，我想新增一个业务域时只写一个 `app/modules/<domain>/` 目录，这样不必改产品代码其它部分。
19. 作为维护者，我想前后端类型来自同一份 OpenAPI，这样接口改了前端立刻报类型错。
20. 作为维护者，我想重构期间 CI 始终是绿的，这样每个切片都可交付。

**成功的定义（发布级）**

- 21 个模块全部「已合并」，CI 全绿。
- 登录落地 `/workspace`；8 组菜单全部可达、可刷新、可深链。
- 一条 e2e 证明设备 ↔ 客户 ↔ 合同在界面与数据上串联。
- 一条 e2e 跑通 CRM 主线：线索 → 转化 → 商机 → 报价 → 审批通过 → 合同 → 回款。
- 存量 `/api/` 路径与响应形状零变更：现有 431 处单测 + 119 处 e2e 的路径字面量不改即绿。
- L1–L3（`app/data`、`app/ontology`、`app/knowledge`）零改动；
  L4（`app/agent`）只允许为「人工界面路径调用 ActionBus」新增一个入口，且实施前先确认（§十五）。
- `AGENTS.md` 不超过 600 行，文档守卫全绿。

---

## 四、能力地图（Capability Map）

模块 id 用 kebab-case，一经确定不再改名；下游的计划、任务与 PR 标题都用 id 选用工作。
箭头单向、无环：`依赖` 列里的模块必须先于本模块完成。

| 模块 id | 职责 | 依赖 |
|---|---|---|
| `design-tokens` | 按 DocCRM 重写 tokens（颜色 / 字体 / 圆角 / 刻度 / 断点）并重钉设计守卫 | — |
| `api-contracts` | OpenAPI 导出 + TS 类型生成管线与同步守卫 | — |
| `module-skeleton` | `app/modules/<domain>/` 骨架、模块注册表、common（分页 / 错误模型 / 当前用户依赖） | — |
| `ui-templates` | 页面模板原语 + `useTableQuery` + 详情抽屉 URL 同步 | `design-tokens` |
| `app-shell` | 路由、外壳布局、菜单配置、通知铃铛、登录页换肤 | `design-tokens`、`ui-templates` |
| `data-scope` | 三档数据范围、角色范围表、公海判定 | `module-skeleton` |
| `audit` | 操作审计表 + 审计服务 + 审计页 | `module-skeleton` |
| `ops-equipment` | 设备台账 / 报警 / 检修工单的 REST 与页面（写操作走 ActionBus） | `module-skeleton`、`ui-templates` |
| `workspace` | 工作台聚合接口与页面（先设备与待办，后接 CRM 指标） | `app-shell`、`ops-equipment` |
| `knowledge-admin` | 知识与语义页重做、系统管理页重做（用户 / 团队 / 角色整页） | `app-shell`、`ui-templates` |
| `crm-core` | 线索 / 公海与去重 / 客户 / 联系人 / 跟进 / 商机 / 任务：表、模块、页面、种子 | `module-skeleton`、`data-scope`、`audit`、`api-contracts`、`ui-templates` |
| `notifications` | 站内消息表、铃铛数据源 | `module-skeleton`、`crm-core` |
| `approvals` | 通用业务审批表与模块、审批中心合并、审批详情整页 | `module-skeleton`、`notifications`、`ui-templates` |
| `finance` | 报价 / 合同 / 修订 / 设备清单 / 回款 | `crm-core`、`approvals` |
| `crm-ai` | 客户洞察、业务智能、生成跟进任务、文档绑定 | `crm-core` |
| `customer-ops` | 服务工单 / 交付 / 客户成功 | `crm-core`、`ops-equipment` |
| `graph-sync` | outbox + Neo4j 同步 + 图谱同步页 + 业务关系图谱 | `crm-core`、`finance`、`customer-ops` |
| `analytics` | 统一经营看板 + 工作台 CRM 指标与视角切换 | `crm-core`、`finance`、`data-scope` |
| `auth-hardening` | 刷新令牌轮换 / 吊销 / 重用检测、Argon2id、登录限流 | — |
| `legacy-migration` | 存量 `app/api/*` 迁入模块、摘门面、管理端审计接入 | `module-skeleton`、`audit`、`auth-hardening` |
| `finish` | design-taste 复跑、文档与生成产物 / 变异矩阵刷新 | 全部 |

**构建顺序**（已批准的依赖拓扑序）：
`design-tokens` → `api-contracts` → `module-skeleton` → `ui-templates` → `app-shell` → `data-scope` → `audit` →
`ops-equipment` → `workspace` → `knowledge-admin` → `crm-core` → `notifications` → `approvals` → `finance` →
`crm-ai` → `customer-ops` → `graph-sync` → `analytics` → `auth-hardening` → `legacy-migration` → `finish`

`api-contracts` 与 `module-skeleton` 没有前置，但在第一个依赖它们的模块出现之前没有消费者、无法验证，
所以实际落在首个需要它们的切片开头（见 §九）。

---

## 五、实现决策（Implementation Decisions）

编号全局递增、不再复用。`来源 Qn` 指向设计对谈的题号；**未按推荐**表示与我的推荐相反、由项目所有者裁定。

### A. 范围与产品定位

1. **加入 CRM 业务**（来源 Q1，**未按推荐**）：产品 = 工业设备运维 **+ CRM 客户经营**，
   不是只借 DocCRM 的结构。后果：范围从「换外壳 + 整理模块」扩大为新增一个业务域（新 schema、新模块、新页面）。
2. **CRM 范围四块全要**（来源 Q5）：客户经营主干 → 合同与回款 → 客户运营 → 经营分析，按此顺序分片上线。
   文档库、关系图谱、审批中心、系统管理复用现有模块扩展，不另起炉灶。
3. **两域数据打通**（来源 Q6）：客户拥有设备、工单是客户的服务记录、维保合同关联设备清单。
4. **关联表放 CRM 侧**（来源 Q23）：`crm.customer_assets(customer_id, asset_no)`（`asset_no` 唯一约束，
   一台设备同一时间只属一个客户）+ `crm.contract_items(contract_id, asset_no)`；
   `eam` / `work_order` / `scada` / `ops` 表零改动，只按约定键关联。
   理由：现有做法就是 schema 之间不建外键；换掉 CRM 模块时不在设备域留悬挂外键。
5. **基础设施不换**（来源 Q7）：沿用 PostgreSQL 17 + pgvector + Neo4j；CRM 表落新 schema `crm`，由 Alembic 迁移；
   不引入 MySQL / FalkorDB / Redis / Bull。
6. **CRM 的 AI 轻量内嵌**（来源 Q19）：客户摘要、跟进建议、业务智能问答直接调用现有 LLM 封装（`app.utils.llm`），
   证据是记录字段；客户资料绑定进现有文档库，问答走现有助手。不建第二个领域包、不动内核。
   理由：两包并行要给 36 处内核调用点穿参（23 个文件），与决策 25 冲突，另立项。
7. **不新增模型服务商配置页**（来源 Q27）：LLM 仍由 `backend/.env` 配置。在界面增删服务商、填密钥
   是新功能加新的安全面（密钥加密存储、脱敏、轮换），单独立项。
8. **全部页面按新模板重做**（来源 Q24，**未按推荐**）：包括工具型页面（本体契约 / 对齐复核 / 机理规则 /
   AO 初稿导入 / 审计与观测 / 设置）。后果：多出两个切片（`knowledge-admin`），钉着这些页面的守卫要重钉。
9. **CRM 业务规则照搬 DocCRM**（来源 Q33）：线索 5 态（`NEW / ASSIGNED / FOLLOWING / QUALIFIED / INVALID`）
   可转化为客户 + 商机；商机 5 阶段（`QUALIFICATION → PROPOSAL → NEGOTIATION → WON / LOST`）+ 列表/看板切换；
   公海释放 / 认领带原因，普通列表默认不含公海记录；按规范化名称去重；金额两位小数；
   币种 `CNY / USD / EUR`；风险等级低 / 中 / 高。
10. **通用业务审批**（来源 Q21）：新表 `approvals(subject_type, subject_id, payload, status, …)` +
    `approval_actions`，复用 `agent/tasks/approval.py` 的纯函数（状态词汇、CAS、自审批拦截、过期清扫）。
    v1 单级审批，按业务类型配置所需权限码；审批中心合并展示任务动作审批与业务审批。不照搬多级审批模板。
11. **CRM 关系图谱同步进 Neo4j**（来源 Q28，**未按推荐**）：经事务性 outbox 写入，节点带域隔离谓词；
    系统管理里有「图谱同步」页（失败重试 / 全量重建 / 一致性对账）。
    后果：比「从 PG 实时组装」多出 outbox 表、同步逻辑与对账页面。
12. **八组菜单**（来源 Q29）：工作台独立 + 客户经营 / 合同与回款 / 文档与智能 / 经营分析 / 客户运营 /
    设备运维 / 知识与语义 / 系统管理。完整路径与权限见 §6.1。
13. **详情形态**（来源 Q30）：右侧抽屉 880px 且与 URL 同步（`?detail=<id>`），可深链、刷新不丢；
    只有审批详情、角色详情用整页。抽屉保持 VRstaff 的非模态约定（开着抽屉左栏仍可点）。
14. **顶栏与外壳特性**（来源 Q31）：顶栏 = 折叠按钮 + 页面标题｜通知铃铛 + 用户菜单。
    不做多页签、面包屑、全局搜索、外观设置抽屉；品牌色固定 `#1769E0`，不做配色切换。
    右下角悬浮通知按钮由顶栏铃铛取代。
15. **工作台组件**（来源 Q34）：欢迎区 + 全部/团队/本人视角切换 + 4 张 KPI + 趋势面板 +
    漏斗 / 待办 / 最近动态 / 上下文四个面板 + 管理员可见的经营概览；另加一行「设备与工单」KPI
    （未处理报警、待处理工单、设备状态分布、待我审批）。
16. **工作台为首页**（来源 Q8）：`/` 重定向到 `/workspace`；现有对话页成为「AI 工作台」模块里的一个页面，
    会话列表移进该页内部（按日期分组），保留专家轨迹、人机协同（HITL）与审批联动。

### B. 前端技术与视觉

17. **保留 React + antd + Zustand，引入 URL 路由**（来源 Q2）：React 18 / Ant Design 5 / Zustand 不变；
    新增 `react-router-dom@^6.30`（history 模式、路由懒加载）。不换 Vue、不换 TDesign。
18. **视觉也向 DocCRM 靠拢**（来源 Q13，**未按推荐**）：不只借布局，颜色 / 字体 / 圆角也换。
    后果：`tokens.css` 重写，一批设计守卫（钉死旧主色、字体阶梯、圆角预算的那些）按决策 33 重钉，
    登录页跟着换肤，外壳完成后重跑一轮 design-taste。
19. **token 级对齐**（来源 Q16）：组件库仍是 antd，设计 token 的来源换成 DocCRM 实际用的那套（§6.8），
    经现有管线映射到 antd 组件；不做逐项像素复刻。
20. **刻度一并重钉**（来源 Q32）：断点 1350 / 900 / 768 / 480；圆角 5 / 9 / 16；字号 12 / 14 / 16 / 24 / 28；
    间距刻度补入 28 / 36 / 40 / 48 / 60 / 64。对应的设计守卫改钉新值。
21. **不做暗色**（来源 Q18）：维持单主题；现有「单主题」守卫（断言不存在 `data-theme`、主题 store）继续有效。
22. **重跑一轮 design-taste**（来源 Q17）：外壳与工作台完成后对新外壳审查并把记录入库。
23. **自建轻量模板**（来源 Q15）：基于纯 antd 封装页头容器 / 搜索表单 / 表格分页 / 详情抽屉 + `useTableQuery`；
    不引入 `@ant-design/pro-components`。
24. **接口类型由 OpenAPI 生成**（来源 Q14）：新增脚本从 FastAPI 导出 OpenAPI 并生成 `src/api/types.gen.ts`
    （生成产物不许手改 + 同步守卫，与 token 管线同款纪律）；新接口一律用生成类型，存量手写类型逐步切换；
    SSE 事件类型仍手写。

### C. 后端结构与横切

25. **保留 FastAPI，重组模块结构**（来源 Q3）：Python + FastAPI 不变；按业务域分模块
    （router / service / repository / schemas / permissions）+ 统一鉴权、数据范围、审计、错误与分页约定。
    L1–L4 内核不动。
26. **存量路由全部迁入，先新后旧**（来源 Q11）：新 CRM 模块直接按新结构写并验证模式；现有路由随后逐个搬迁，
    每搬一个同步换锚；对外 URL 与响应形状全程不变。
27. **数据范围三档 + 公海**（来源 Q20）：CRM 记录带负责人 `owner_user_id` 与 `team_id`；
    角色上声明范围（全部 / 本团队 / 本人）；服务层统一过滤；无负责人的记录进公海，全员可见可认领。
28. **多角色取并集**（来源 Q36）：任一角色授予的范围即可见，与现有功能权限的合成方式一致；
    不照搬 DocCRM 的取交集。
29. **三项横切能力全做**（来源 Q22）：认证对齐、操作审计、统一错误码与分页约定（学纪律、不套响应包络）。
    都排在 CRM 后端切片里落地，因为 CRM 模块一上来就要用。
30. **令牌传输不变，只补轮换与吊销**（来源 Q35）：维持 Bearer + localStorage；
    新增服务端刷新令牌表做轮换 + 吊销 + 重用检测；access 有效期 2h 缩到 30 分钟；
    登录限流用进程内令牌桶（`utils/resilience.py`）。不改 HttpOnly Cookie。

### D. 流程与规约

31. **分片推进，每片可交付**（来源 Q4）：每个切片结束时 CI 全绿；旧页面在对应新页面上线后才下线。
32. **先立外壳，再上 CRM**（来源 Q12）：先用存量页面验证列表 / 详情模板，CRM 各模块「后端 + 页面」一起上。
33. **契约随设计改，改完重新钉住**（来源 Q9）：被新结构作废的契约测试同步改写成新结构的契约；
    能保留的 testid 与硬约定继续保留；不删守卫、不放宽断言；
    变异锚点按仓库既有规则换锚重挂，或随功能退役并写明原因。不加豁免。
34. **新分支 + 每片 PR**（来源 Q10）：长生命周期分支 `refactor/doccrm-alignment`；每个切片合回 `master` 都走 PR
    （CI 里最重的两道门禁只在 PR 或手动触发时才跑）。
35. **CI 绿后直接合并**（来源 Q26，**未按推荐**）：实现方负责建分支、提交、推送、开 PR、保证 CI 全绿并自行合并，
    不逐片停下来等确认。后果：合并前的逐片人工确认由规约评审（本文件）与计划评审承担。
36. **AGENTS.md 更新先单独提交**（来源 Q25）：开重构分支之前，把 `/init` 对 `AGENTS.md` 的更新单独提交到 `master`。
37. **能力地图**（来源 Q37）：§四的 21 个模块、依赖方向与构建顺序。
38. **一份大规约，不拆分册**（来源 Q38，**未按推荐**）：文档只有一份，内部按模块 id 分章（§八），
    供任务清单用 `§M<nn>` 引用。后果：规约偏长，靠模块分章 + 决策编号 + 独立的台账章控制可读性。

### E. 显式假设（随规约一并审批，任何一条都可否决）

| 编号 | 假设 |
|---|---|
| A01 | 设备指令类操作（停机 / 复机 / 升负荷）不进界面，仍只经智能体 + ActionBus。 |
| A02 | 公海只做手动释放 / 认领，不做「N 天未跟进自动掉入」；去重只做提示与集中查看，不做合并。 |
| A03 | 角色数据范围只有全部 / 团队 / 本人三档，没有部门层级与按条共享授权。 |
| A04 | 系统角色预设：admin = 全部范围 + 全部新权限码；editor = 本团队范围 + CRM / 客户运营读写；viewer 不变。 |
| A05 | API 前缀继续是 `/api/<module>`，不引入 `/api/v1`；业务审批走 `/api/approvals/business/*`，与现有 `/api/approvals` 并存。 |
| A06 | 新接口的存储层错误映射只作用于新模块，存量接口的错误行为不改。 |
| A07 | 每片 PR 用 squash 合并；提交信息沿用 `CONTRIBUTING.md` 的 `<type>(<scope>): <subject>`。 |
| A08 | 业务智能页 = 选记录 → 指标快照 → 提问（一次性 LLM 调用）；AI 工作台保持流式。 |
| A09 | 图谱同步在业务事务提交后立即排空，不开后台调度循环；失败靠重试与手动重建兜底。 |
| A10 | 规约存放位置沿用仓库约定：根 `specs/` 平铺（已核实；与计划里拟定的子目录路径不同）。 |
| A11 | 评审门：规约一次（本文件）、计划与任务合并一次；实现期不再逐片评审（决策 35）。 |
| A12 | 仓库现有规约与设计文档不重写，只加一行指针。 |

---

## 六、横切契约（Cross-cutting Contracts）

### 6.1 URL 与 API 路径

**前端路由**（history 模式；`nginx.conf` 已有 `try_files $uri $uri/ /index.html`，深链可用）。
菜单与路由解耦：菜单在 `src/config/navigation.ts` 里声明，按权限过滤、空组自动隐藏；
路由 meta 只有 `title / requiresAuth / permission`。未登录 → `/login?redirect=`；无权限 → 回 `/workspace`。
切片 1 期间工作台尚未交付，`/` 暂时重定向到 `/ai`；切片 2 起改为 `/workspace`。

| 菜单组 | 菜单项 | 路径 | 进入所需权限 |
|---|---|---|---|
| （独立） | 工作台 | `/workspace` | 登录即可 |
| 客户经营 | 线索管理 | `/crm/leads` | `crm:lead:read` |
| | 公海与去重 | `/crm/lifecycle` | `crm:customer:pool:read` 或 `crm:lead:pool:read` |
| | 客户管理 | `/crm/customers` | `crm:customer:read` |
| | 联系人 | `/crm/contacts` | `crm:contact:read` |
| | 跟进记录 | `/crm/activities` | `crm:activity:read` |
| | 商机管理 | `/crm/opportunities` | `crm:opportunity:read` |
| | 任务管理 | `/crm/tasks` | `crm:task:read` |
| 合同与回款 | 报价管理 | `/finance/quotes` | `crm:quote:read` |
| | 合同管理 | `/finance/contracts` | `crm:contract:read` |
| | 回款管理 | `/finance/payments` | `crm:payment:read` |
| | 我的待审批 | `/approvals/inbox` | `approval:inbox:read` |
| | 我发起的 | `/approvals/initiated` | `approval:initiated:read` |
| | 我已处理的 | `/approvals/processed` | `approval:processed:read` |
| 文档与智能 | 文档资料库 | `/documents` | 沿用现有文档权限 |
| | AI 工作台 | `/ai` | 登录即可 |
| | 业务智能 | `/intelligence` | `crm:intelligence:use` |
| | 业务关系图谱 | `/graph` | `graph:read` |
| 经营分析 | 统一经营看板 | `/business-overview` | `bi:overview:read` |
| 客户运营 | 客户成功与续约 | `/customer-success` | `ops:success:read` |
| | 服务工单 | `/service/tickets` | `ops:ticket:read` |
| | 交付项目 | `/delivery` | `ops:delivery:read` |
| 设备运维 | 设备台账 | `/ops/devices` | `equipment:read` |
| | 报警管理 | `/ops/alarms` | `equipment:read`（确认需 `equipment:operate`） |
| | 检修工单 | `/ops/work-orders` | `equipment:read`（创建 / 关闭需 `equipment:operate`） |
| 知识与语义 | 本体契约 | `/ontology` | `ontology:read` |
| | 对齐复核 | `/ontology/alignments` | `ontology:read` |
| | 机理规则 | `/mechanism` | `equipment:read` |
| | AO 初稿导入 | `/ontology/draft-import` | `ontology:manage` |
| | 知识图谱 | `/knowledge-graph` | 沿用现有图谱接口权限 |
| 系统管理 | 团队管理 | `/admin/teams` | `team:manage` |
| | 用户管理 | `/admin/users` | `user:manage` |
| | 角色管理 | `/admin/roles`、`/admin/roles/:id` | `role:manage` |
| | 智能体任务 | `/system/agent-tasks` | `task:read` |
| | 审计与观测 | `/system/observability` | `audit:read` |
| | 图谱同步 | `/admin/graph` | `graph:manage` |
| | 操作审计 | `/admin/audit-logs` | `system:audit:read` |
| | 拓展 | `/admin/extensions` | 沿用现有拓展页权限码 |
| | 设置 | `/admin/settings` | 沿用现有设置权限 |

不在菜单里但可直达的路由：`/approvals/detail/:id`（审批详情整页）、`/login`、404 兜底。
详情抽屉用查询参数同步：`/crm/customers?detail=<id>`。

**新增 API**（前缀仍是 `/api`；存量接口路径不变）：

| 方法 | 路径 | 权限 | 模块 |
|---|---|---|---|
| GET | `/api/workspace?perspective=all\|team\|self` | 登录即可 | `workspace` |
| GET | `/api/alarms`、POST `/api/alarms/{id}/ack` | `equipment:read` / `equipment:operate` | `ops-equipment` |
| GET、POST | `/api/work-orders`；GET `/api/work-orders/{id}`；POST `/api/work-orders/{id}/close` | `equipment:read` / `equipment:operate` | `ops-equipment` |
| GET、POST | `/api/crm/{leads,customers,contacts,activities,opportunities,tasks}`；GET、PATCH、DELETE `/api/crm/<资源>/{id}` | `crm:<资源>:read/create/update/delete` | `crm-core` |
| POST | `/api/crm/leads/{id}/convert`、`/api/crm/opportunities/{id}/stage` | 对应 `update` | `crm-core` |
| GET | `/api/crm/lifecycle/duplicates`；POST `/api/crm/{customers,leads}/{id}/release`、`/claim` | 公海读 / 对应 `update` | `crm-core` |
| GET、POST、DELETE | `/api/crm/customers/{id}/assets` | `crm:customer:read` / `update` | `crm-core` |
| GET | `/api/notifications`、`/api/notifications/unread-count`；POST `/api/notifications/{id}/read`、`/api/notifications/read-all` | 仅本人 | `notifications` |
| GET | `/api/approvals/business?kind=inbox\|initiated\|processed`、`/api/approvals/business/{id}` | `approval:<kind>:read` | `approvals` |
| POST | `/api/approvals/business/{id}/decide`、`/withdraw` | 按业务类型配置的审批权限码 / 申请人 | `approvals` |
| GET、POST | `/api/finance/{quotes,contracts,payments}`；PATCH、DELETE `/{id}`；POST `/api/finance/{quotes,contracts}/{id}/submit` | `crm:<资源>:read/create/update/delete` | `finance` |
| GET、POST、DELETE | `/api/finance/contracts/{id}/items` | `crm:contract:read` / `update` | `finance` |
| POST | `/api/crm/insights/{subject_type}/{id}`、`/api/intelligence/ask` | `crm:intelligence:use` | `crm-ai` |
| GET、PUT | `/api/documents/{id}/bindings` | 文档写权限 | `crm-ai` |
| GET、POST | `/api/service/tickets`、`/api/deliveries`、`/api/customer-success` | `ops:<资源>:read/create` | `customer-ops` |
| POST | `/api/service/tickets/{id}/work-order` | `equipment:operate` | `customer-ops` |
| GET | `/api/graph/crm?center=<type:id>&depth=1..3` | `graph:read` | `graph-sync` |
| GET、POST | `/api/admin/graph/status`、`/retry`、`/rebuild`、`/reconcile` | `graph:manage` | `graph-sync` |
| GET | `/api/business-overview` | `bi:overview:read` | `analytics` |
| GET | `/api/admin/audit-logs`、`/api/admin/audit-logs/{id}` | `system:audit:read` | `audit` |
| GET、PUT | `/api/admin/roles/{id}/data-scopes` | `role:manage` | `data-scope` |
| POST | `/api/auth/refresh`、`/api/auth/logout`（行为变更，路径不变） | 持有效令牌 | `auth-hardening` |

### 6.2 权限码

- 新权限码一律三段式 `<domain>:<resource>:<action>`；存量权限码（`resource:action[:scope]`）不改。
- 端点用现有依赖 `require_permission(code)` 声明；菜单用 `permission` 或 `anyPermissions` 过滤。
- 系统角色预设写入 `app/rbac.py::_SYSTEM_ROLE_PERMS`：admin = 全部新权限码；editor = CRM、客户运营、
  业务智能的读与写（不含审批决定码、不含管理类）；viewer 的权限集合保持现状（现有测试精确钉死）。
- 审批决定码：`approval:quote:decide`、`approval:contract:decide`；持有者才会在「我的待审批」看到对应业务审批。

### 6.3 数据范围

- 范围类型：`ALL` / `TEAM` / `SELF`；声明在 `role_data_scopes(role_id, resource, action, scope_type)`，
  `action` 取 `read` 或 `write`。
- 解析：`resolve_scopes(user, resource, action)` 对用户的全部角色**取并集**；持有 admin 系统角色恒为 `{ALL}`。
- 过滤：列表与详情查询经 `apply_scope(...)` 在 SQL 层生效；单条写操作前调用 `assert_can_access(...)`，不通过返回 403。
- 公海：`owner_user_id IS NULL AND is_public_pool` 的记录不受三档限制（全员可读、可认领），
  但默认不出现在普通列表里（`include_pool=true` 才返回）。
- 适用资源：`crm` schema 下全部带 `owner_user_id` 的表。存量任务 / 设备 / 工单本轮不补负责人、不做记录级范围。

### 6.4 错误与分页（只作用于新接口）

- 成功响应仍是裸 JSON（不套 `{code, message, data}` 包络），与存量一致。
- 错误：`{"detail": {"code": "<domain.resource.reason>", "message": "<中文>", "hint": "<可选>"}}`，
  形状沿用 `app/api/ontology_contract.py::_err`；由 `app/modules/common/errors.py::ApiError` 抛出、
  全局异常处理器统一渲染。
- 状态码：校验失败 422；业务规则拒绝（非法状态迁移、自审批）422 / 403；唯一冲突 409；依赖不可用 503；
  登录限流 429。新模块仓储把 `storage.errors.IntegrityError` 映射为 409、`OperationalError` 映射为 503。
- 分页：查询参数 `page`（≥1，默认 1）与 `page_size`（1–100，默认 20）；
  响应 `{items, page, page_size, total, total_pages}`。
- 软删除：`deleted_at` 可空列；查询默认过滤 `deleted_at IS NULL`。

### 6.5 认证

- 传输不变：Bearer access token + localStorage；前端 `api/client.ts` 的 401 单飞刷新沿用。
- access 有效期 2h → 30 分钟（新增配置项 `JWT_ACCESS_TTL_SECONDS`）。
- 刷新令牌改为不透明随机值，服务端只存哈希：`auth_refresh_tokens(family_id, user_id, token_hash, expires_at,
  revoked_at, replaced_by_id, reuse_detected_at, created_at, last_used_at)`。
- 轮换：每次刷新签发新 refresh 并作废旧的（同一 `family_id`）。
- 重用检测：已作废的 refresh 再次出现 → 吊销整族，并写审计事件 `auth.refresh.reuse_detected`。
- 登出：吊销当前族。刷新令牌有效期维持 30 天。
- 密码：新密码用 Argon2id（`argon2-cffi`）；存量 bcrypt 哈希登录验证通过后透明重哈希。
- 登录限流：按「用户名 + 来源 IP」的进程内令牌桶，15 分钟 5 次；超限返回 429。

### 6.6 审计

- 表 `operation_logs(id, trace_id, actor_user_id, action, resource_type, resource_id, result, summary, metadata, created_at)`。
- 写入入口唯一：`app/modules/logging/audit.py::AuditService.record(...)`，由服务层显式调用
  （业务事务提交后写 `SUCCESS`，失败写 `FAILURE` 且不吞原异常）。
- 覆盖：CRM、财务、审批、客户运营、图谱同步的全部写操作；认证事件（登录成功 / 失败 / 重用检测）；
  用户 / 角色 / 团队 / 数据范围的写操作（随 `legacy-migration` 接入）。
- 查询：`/api/admin/audit-logs` 支持关键字、动作、结果、资源类型、日期范围过滤；只读、不可删。

### 6.7 图谱同步

- 写入：业务写入在同一事务里调用 `enqueue_graph_event(...)` 落 `crm.graph_outbox
  (aggregate_type, aggregate_id, op, status, attempts, last_error, created_at, processed_at)`。
- 排空：事务提交后立即 `drain_outbox(limit=200)`；失败则 `attempts + 1`、记录 `last_error`、留 `PENDING`；
  下次任何业务写入、打开同步页、或手动重试时再次排空。
- Neo4j：节点带属性 `domain = 'crm'`，标签按类型（`CrmCustomer`、`CrmContact`、`CrmLead`、`CrmOpportunity`、
  `CrmQuote`、`CrmContract`、`CrmPayment`、`CrmTicket`、`CrmDelivery`、`CrmSuccessPlan`、`CrmTask`、`CrmActivity`、
  `CrmDocument`、`CrmEquipment`）；**所有读写一律带 `n.domain = 'crm'` 谓词**，
  与知识图谱的 `pack_id` 谓词同构，两者互不可见。
- 数据范围：先在 SQL 算出用户可见的客户 id 集合，再作为 Cypher 参数；越权的中心节点返回空图。
- 对账与重建：按类型对比 PG 与 Neo4j 计数；全量重建先删 `domain = 'crm'` 再分批重放，带断点。
- Neo4j 不可达时：同步页与业务关系图谱页显示明确的不可用状态，不显示假绿或空图冒充「无数据」。

### 6.8 设计 token（来源 DocCRM，名称沿用现有命名）

| 项 | 值 |
|---|---|
| 主色 `--brand` | `#1769E0`（图形 hover `#168CE6`；动作面 hover / active **加深** `#1458C0` / `#104793`（`--brand-pressed`）；light `#EDF4FF`；链接文字 `#1458C0`） |
| 页面底 `--bg-app` | `#f3f7ff` |
| 容器 `--bg-canvas` | `#FFFFFF` |
| 次级容器 `--bg-subtle` | `#F7FAFF`（凹陷·悬停面 `--bg-hover` `#EDF2FA`；卡片面用 `--bg-canvas`，`--bg-subtle` 不是白色） |
| 正文 `--text-primary` / 次要 `--text-secondary` | `#1D2939` / `#5B6B82`（第三档 `#5E6E84`）。DocCRM 的 `#64748B` 在页面底 4.43:1、凹陷面 4.23:1，差 AA 一线 ⇒ 同色相加深一档，是本轮对 DocCRM 色值的唯一主动偏离 |
| 边框 `--border-default` | `#E8EEF8`（发丝边：卡片 / 表格线 / 分隔线）；控件描边另取 `--border-strong` `#C9D6E8` |
| 字体 | `'Noto Sans SC', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Microsoft YaHei', 'PingFang SC', sans-serif` |
| 字号阶梯 | 12 / 14 / 16 / 24 / 28 |
| 圆角 | 5（标签）/ 9（控件）/ 16（卡片、弹窗、抽屉） |
| 控件高度 | 36（中）/ 40（大） |
| 表格 | 表头 48 / 行高 60 |
| 外壳 | 侧栏 232 / 收起 64；顶栏 64；表单弹窗 720；详情抽屉 880；移动端导航 `min(280px, 88vw)` |
| 页面内边距 `--page-padding` | `24px 28px`（≤1350 取 24；≤900 取 16） |
| 间距刻度 | 4 / 8 / 12 / 16 / 20 / 24 / 28 / 36 / 40 / 48 / 60 / 64 |
| 断点 | 1350 / 900 / 768（移动端抽屉导航）/ 480 |
| 语义色 | TDesign 默认调色板（M01 已核对，来源 `tdesign-react@1.19.1` 的 `dist/tdesign.css`）：图形档 `-5` = `#2BA471` / `#E37318` / `#D54941`（白底 3.1–4.3:1），文字档 `-7` = `#006C45` / `#954500` / `#AD352F`（白底 6.3–6.7:1）；`--success/--warning/--danger` 取**文字档**（全仓 25 处直接作小字用）。DocCRM 自己覆盖成的 `#00B42A` / `#FF7D00` / `#F53F3F` 白底只有 2.6–3.7:1，不采用。`--agent-accent` `#635B99` 与检索青 `#379392` 不变 |

不变的纪律：改色只改 `tokens.css` 再 `npm run gen:tokens`；`tokens.css` 的 `:root` 内不许有媒体查询；
每个非 `tokens.css` 的样式文件至少含 768 与 480 两档查询；间距只取刻度值；类名必须有规则且必须被使用。

---

## 七、工程约定（Engineering Conventions）

### 7.1 命令

```bash
# 前端
cd frontend && npm run gen:tokens                 # tokens.css → theme/tokens.gen.ts
cd frontend && npm run dev                        # 3100 端口，/api 代理到 18000
cd frontend && npm run typecheck                  # 两套 tsconfig：src + e2e/tests
cd frontend && npm test                           # vitest 全量
cd frontend && npm run build                      # tsc + vite build
cd frontend && E2E_BACKEND_PORT=19005 E2E_FRONTEND_PORT=13205 npx playwright test --shard=1/3

# 接口类型（新增）
cd backend && .venv/bin/python scripts/dev/export_openapi.py     # 写 frontend/openapi.json
cd frontend && npm run gen:api-types                                # openapi.json → src/api/types.gen.ts

# 后端
cd backend && LLM_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=0 LLM_TIMEOUT=10 .venv/bin/python -m pytest tests/ -q
make test-e2e-offline                             # 真实进程 + 假 LLM
cd backend && .venv/bin/python scripts/seed_crm.py          # CRM 演示种子（幂等，新增）
cd backend && .venv/bin/python -m alembic upgrade head

# 守卫与生成产物（顺序不能换）
cd backend && ruff check app/ tests/ scripts/
cd backend && .venv/bin/python -m mypy --no-warn-unused-ignores
cd backend && .venv/bin/python scripts/dev/verify_e2e_catches_regressions.py --check-anchors
cd backend && .venv/bin/python -m scripts.dev.readme_test_counts --write
cd backend && .venv/bin/python -m scripts.dev.measure_slice4_final --write
cd backend && .venv/bin/python scripts/dev/ci_timeout_budget.py check
python backend/scripts/dev/scan_secrets.py                  # 在仓库根执行，CI 同款，只用标准库
```

### 7.2 目录结构（目标）

```
specs/doccrm-alignment-refactor-spec.md          # 本规约
docs/adr/0008-doccrm-alignment.md                # 决策记录（切片 0）

backend/app/module_registry.py                   # 模块路由注册表（main.py 遍历挂载）
backend/app/modules/<domain>/                    # 每个业务域一个目录
├── router.py        # 只做 HTTP：依赖注入、状态码、响应模型
├── service.py       # 业务规则、事务边界、数据范围、审计
├── repository.py    # SQL（dbx / tx），返回行或 dataclass
├── schemas.py       # pydantic 请求 / 响应模型
└── permissions.py   # 本域权限码
backend/app/modules/common/                      # 分页、ApiError、依赖再导出
backend/alembic/versions/0005_*.py               # crm schema + public 新表
backend/scripts/dev/export_openapi.py
backend/scripts/seed_crm.py
backend/app/api/                                  # 过渡期：re-export 门面，切片 9 摘除

frontend/openapi.json                             # 生成产物
frontend/src/api/types.gen.ts                     # 生成产物
frontend/src/config/navigation.ts                 # 菜单（与路由解耦）
frontend/src/router/{index,routes}.tsx            # 路由表与守卫
frontend/src/layouts/AppLayout.tsx                # 外壳
frontend/src/components/layout/                   # AppSidebar / AppHeader / NotificationBell / UserMenu
frontend/src/components/ui/                       # 页面模板原语
frontend/src/components/pages/<域>/               # 各域页面
frontend/src/styles/{tokens.css,app.css,modules/*.css}
frontend/tests/                                   # vitest（平铺，现状不变）
frontend/e2e/                                     # Playwright
```

### 7.3 代码风格

**后端**：行长 100、新代码必须带类型提示、中文 docstring、`ruff format`。
每个新模块顶部 docstring 写明 `对应 SPEC: specs/doccrm-alignment-refactor-spec.md · 决策 N`。
路由不写 SQL，服务不碰 `Request`：

```python
# backend/app/modules/crm/router.py
router = APIRouter(prefix="/api/crm", tags=["crm"])


@router.get("/customers")
def list_customers(
    query: Annotated[CustomerListQuery, Query()],
    user: Annotated[UserContext, Depends(get_current_user)],
    _guard: Annotated[None, Depends(require_permission(READ_CUSTOMER))],
    service: Annotated[CustomerService, Depends(get_customer_service)],
) -> Page[CustomerOut]:
    """客户列表。对应 SPEC: specs/doccrm-alignment-refactor-spec.md · 决策 27"""
    return service.list_customers(user, query)


# backend/app/modules/crm/service.py
def release_to_pool(self, user: UserContext, customer_id: str, reason: str) -> CustomerOut:
    with transaction() as conn:
        row = self.repo.get(conn, customer_id)
        assert_can_access(user, "crm.customer", "write", row)
        updated = self.repo.release(conn, customer_id, reason)
        enqueue_graph_event(conn, "customer", customer_id, "upsert")
    self.audit.record(user, "crm.customer.release", "customer", customer_id, "释放到公海")
    return CustomerOut.from_row(updated)
```

**前端**：函数组件 + Hooks、所有 props 有 `interface`、2 空格缩进、颜色与间距只取 token、
无 eslint（类型检查即 lint）。页面用模板原语拼装，不手写表格分页与工具栏：

```tsx
const { rows, page, total, phase, reload, params } = useTableQuery<CustomerRow>(api.crm.listCustomers)

return (
  <>
    <AppPageHeader title="客户管理" actions={<Button type="primary" onClick={openCreate}>新建客户</Button>} />
    <PageToolbar
      left={<><SearchInput placeholder="搜索客户名称" onSearch={params.setQuery} /><Select {...statusSelect} /></>}
      actions={<span>共 {total} 条</span>}
    />
    <DataTable rowKey="id" columns={columns} dataSource={rows} loading={phase === 'loading'} onRow={openDetail} />
    <Pagination page={page} pageSize={params.pageSize} total={total} onChange={params.setPage} />
    <DetailDrawer width={880} open={detailId != null} onClose={closeDetail} />
  </>
)
```

### 7.4 测试策略

| 层 | 工具与位置 | 管什么 |
|---|---|---|
| 前端单测 | vitest，`frontend/tests/`（平铺） | 模板原语、store、菜单过滤、路由配置、设计守卫 |
| 后端单测 | pytest，`backend/tests/`，连独立测试库 | 仓储 SQL、服务规则（状态机、范围过滤）、路由契约（状态码、错误形状）、守卫 |
| 进程内 e2e | `backend/tests_e2e/`，真实 uvicorn + 假 LLM | 新接口冒烟、审批闭环、令牌轮换、种子数据可读 |
| 浏览器级 | Playwright，`frontend/e2e/`，按 URL 直达 | 外壳与菜单、列表 → 详情抽屉深链、CRM 主线、公海、审批 |

- 不并发跑两个 pytest（同机）；后端测试一律带防阻塞环境变量。
- 新守卫必须登记进变异注册表（freshness 规则：文件名含 `guard / semantics / alignment / contract / bypass` 的测试）
  并配 `probe_*_red.py` 自证能红。
- 改产品代码后跑 `--check-anchors`：目标文件存在、锚点恰好命中一次。
- 生成产物按序刷新，不许手改。

---

## 八、模块章节（Module Specs）

每个模块五项：目标 / 范围 / 非目标 / 成功标准（可测）/ 依赖与切片。

### M01 `design-tokens`

- **目标**：把 `frontend/src/styles/tokens.css` 的来源换成 §6.8 的 token，并重钉设计守卫（决策 18–21）。
- **范围**：重写 `tokens.css` 的 `:root`；调整 `theme/antdTheme.ts` 的组件 token 映射；
  重钉 `themeTokens`、`tokenContrast`、`antdComponentTokens`、`fontLadder`、`breakpoints`、`uxv6SpacingGuard`、
  `deadTokenGuard`、`cssFileSemantics`、`uxv6StyleLiteralGuard`。
- **非目标**：暗色、品牌色切换、换组件库。
- **成功标准**：`npm run gen:tokens` 后 `tokens.gen.ts` 与 `tokens.css` 同步；
  新的正文 / 背景组合满足 WCAG AA（正文 4.5:1、大字 3:1）；
  `--brand` 为 `#1769E0` 且被守卫钉住；`tokens.css` 无媒体查询；间距只取登记刻度。
- **依赖与切片**：无前置；S1。

### M02 `api-contracts`

- **目标**：后端 pydantic 模型 ↔ 前端 TS 类型的单一来源（决策 24）。
- **范围**：`backend/scripts/dev/export_openapi.py`（导入 `app.main`，写 `frontend/openapi.json`）；
  `openapi-typescript@^7.13` 生成 `frontend/src/api/types.gen.ts`；
  守卫两条：前端 `tests/apiTypesGenSync.test.ts`（生成物与 `openapi.json` 一致）、
  后端 `tests/test_openapi_export_sync_guard.py`（`openapi.json` 与 `app.openapi()` 一致）。
- **非目标**：SSE 事件类型（仍手写在 `stores/chat.ts`）；运行时校验。
- **成功标准**：两条守卫绿；`src/api/crm*.ts`、`finance*.ts` 等新模块文件的响应类型全部引用 `types.gen.ts`
  （守卫：新文件不出现手写的响应 `interface`）。
- **依赖与切片**：无前置；S5 开头。

### M03 `module-skeleton`

- **目标**：`backend/app/modules/<domain>/` 骨架与 common（决策 25）。
- **范围**：目录约定 `{router,service,repository,schemas,permissions}.py`；
  `app/modules/common/`：`pagination.py`（`PaginationQuery`、`Page[T]`）、`errors.py`（`ApiError` 与全局异常处理注册）、
  `deps.py`（再导出 `get_current_user` / `require_permission` / `UserContext`）；
  `app/module_registry.py`（`main.py` 遍历挂载）。
- **非目标**：迁移存量路由（M20）；触碰 L1–L4。
- **成功标准**：分层依赖守卫绿（新包不在扫描集，L1–L3 不反向 import）；`--check-anchors` 绿；
  首个业务模块（M08）已在骨架上跑通；ruff 与 mypy 绿。
- **依赖与切片**：无前置；S3 开头。

### M04 `ui-templates`

- **目标**：页面模板原语（决策 13、23）。
- **范围**：`frontend/src/components/ui/`：`AppPageHeader`、`PageToolbar`、`SearchInput`、`DataTable`、`StatusTag`、
  `FormDialog`（居中 Modal，默认 720，上限 `calc(100vw - 24px)`，提交中禁止关闭）、
  `DetailDrawer`（`min(880px, 100vw)`，`mask={false}` + `autoFocus={false}` + `useDrawerEscape`，
  `?detail=<id>` 同步）、`Pagination`（20 / 50 / 100）；hook `useTableQuery`（分页、查询参数、
  `AbortController`、竞态序号）。
- **非目标**：`@ant-design/pro-components`；业务页面。
- **成功标准**：每个原语有 vitest；CSS 守卫全绿（断点、刻度、类名有规则且被使用、内联样式预算）；
  `drawerFamily` 守卫对新抽屉成立；`fetchState` 纪律适用（取不到显示错误态）。
- **依赖与切片**：M01；S1。

### M05 `app-shell`

- **目标**：路由 + 外壳 + 菜单 + 铃铛 + 登录页换肤（决策 12、14、16、17）。
- **范围**：`react-router-dom` history 模式与懒加载路由、守卫；`layouts/AppLayout.tsx`；
  `config/navigation.ts`；`components/layout/{AppSidebar,AppHeader,NotificationBell,UserMenu}`；
  铃铛先接现有待审批接口（S6 起接站内消息）；现有 14 个视图先原样挂到新路由（重做分散在后续切片）；
  删除 `ModuleRail / TopNav / ConversationRailGroup / DocumentRailGroup / MessageDock` 与旧 `shell.css`，
  `stores/navigation.ts` 的待跳转机制由路由取代。SSE 处理文件不动。
- **非目标**：页面重做；暗色；多页签；面包屑。
- **成功标准**：登录后落 `/ai`（S2 起为 `/workspace`）；每个菜单项可直达且刷新保持；
  无权限访问回落地页；侧栏 232 / 收起 64，顶栏 64；390px 宽度下为抽屉导航且选后自动收起；
  旧 testid（`rail-*`、`topnav-*`）在源码中清零；`shell.spec.ts` 按新菜单重写并通过。
- **依赖与切片**：M01、M04；S1。

### M06 `data-scope`

- **目标**：三档数据范围 + 公海判定 + 角色范围表（决策 27、28、A03、A04）。
- **范围**：Alembic 0005 建 `role_data_scopes`；`app/modules/rbac/data_scope.py`：
  `resolve_scopes`、`apply_scope`、`assert_can_access`、`is_public_pool`；
  接口 `GET/PUT /api/admin/roles/{id}/data-scopes`；`_SYSTEM_ROLE_PERMS` 预设；
  角色整页的「数据范围」页签可编辑。
- **非目标**：部门层级、共享授权；给存量任务 / 设备 / 工单补负责人。
- **成功标准**：单测覆盖并集、admin 恒为全部、本人、本团队、公海五类；越权读写返回 403 且错误形状符合 §6.4；
  viewer 的权限集合测试保持不变。
- **依赖与切片**：M03；S5。

### M07 `audit`

- **目标**：操作审计（决策 29，§6.6）。
- **范围**：Alembic 0005 建 `operation_logs`；`app/modules/logging/`（`AuditService.record` 与查询接口）；
  页面 `/admin/audit-logs`（筛选 + 表格 + 详情弹窗）。CRM 写操作从 M11 起全部接入。
- **非目标**：读操作审计；导出；存量管理端接入（M20）。
- **成功标准**：每次 CRM 写操作留下一条 `SUCCESS` 或 `FAILURE`；`trace_id` 与请求一致；
  非管理员访问 403；审计记录无删除接口。
- **依赖与切片**：M03；S5。

### M08 `ops-equipment`

- **目标**：设备台账 / 报警 / 检修工单的 REST 与列表 / 详情页面。
- **范围**：`app/modules/ops/`：新增 `/api/alarms`、`/api/work-orders`（§6.1），`GET /api/devices*` 保持不动；
  写操作经 ActionBus 调用与 MCP 工具相同的 action id（以 `packs/equipment_ops/pack.yaml` 的声明为准，
  如 `create_work_order`、`close_work_order`），人与智能体走同一道闸并进同一本动作账本；
  页面 `/ops/devices`（原设备页重做）、`/ops/alarms`、`/ops/work-orders`。
- **非目标**：设备指令类操作进界面（A01）；改 `eam` / `work_order` / `scada` 表。
- **成功标准**：报警确认后状态变化且出现在 `/api/audit/actions`；工单创建落库、关闭后 `closed_at` 非空；
  无 `equipment:operate` 的用户写操作返回 403；设备台账列表 + 详情抽屉深链的浏览器测试通过。
- **依赖与切片**：M03、M04；S3。
- **开工前置**：核实人工界面路径调用 ActionBus 的作用域（见 §十五）。

### M09 `workspace`

- **目标**：工作台页面与聚合接口（决策 15、16）。
- **范围**：`app/modules/workspace/`：`GET /api/workspace?perspective=`，聚合设备状态、报警计数、
  工单、我的任务、待我审批（S2 / S3），CRM KPI、漏斗、最近动态、管理员经营概览（S8）；
  页面：欢迎区 + 视角切换 + KPI + 趋势 + 四个面板。
- **非目标**：可自定义小组件。
- **成功标准**：`/` 重定向到 `/workspace`；任一数据源失败时对应面板显示错误态而不是 0；
  `perspective` 参数随请求发出；浏览器测试断言 KPI 卡与面板标题。
- **依赖与切片**：M05、M08；S2（第一版：现有数据），S3、S8 增量。

### M10 `knowledge-admin`

- **目标**：知识与语义 5 页 + 系统管理页按新模板重做（决策 8）。
- **范围**：`/ontology`、`/ontology/alignments`、`/mechanism`、`/ontology/draft-import`、`/knowledge-graph`；
  `/admin/users`、`/admin/teams`、`/admin/roles`、`/admin/roles/:id`（整页：权限矩阵 / 数据范围 / 成员 / 审计，
  后两个页签分别随 M06、M07 解锁）；`/system/agent-tasks`（原任务台与动作账本）、
  `/system/observability`（原审计与观测）、`/admin/extensions`、`/admin/settings`。后端接口不改。
- **非目标**：新增功能；改后端接口。
- **成功标准**：`GUARD_SNAPSHOT` / `GOLDEN_SNAPSHOT` 相关守卫重钉后绿；每页 URL 直达且刷新保持；
  现有 16 条浏览器测试的断言逐条迁移，无功能回退。
- **依赖与切片**：M05、M04；S4。

### M11 `crm-core`

- **目标**：客户经营主干七个资源（决策 2、4、9、27）。
- **范围**：Alembic 0005 建 `crm.customers`（含 `normalized_name` 与公海三列）、`contacts`、`leads`、
  `opportunities`、`activities`、`tasks`、`customer_assets`；主键 UUID（`text`）；
  `app/modules/crm/` 按资源分子域；接口见 §6.1；种子 `scripts/seed_crm.py`（幂等，关联种子设备
  `EQ-0001` 至 `EQ-0012`）；前端 7 页 + 商机看板 / 列表切换；客户详情抽屉页签：概览 / 跟进 / 商机 /
  任务 / 设备 / 时间线（文档页签随 M15）。
- **非目标**：AI（M15）；合同（M14）；部门范围。
- **成功标准**：线索状态机与商机阶段的非法迁移返回 422；数据范围三档过滤的单测与浏览器测试；
  公海释放 / 认领浏览器测试；重复名称返回 409 并带提示；金额以 `numeric(18,2)` 存储与展示；
  普通列表不含公海记录；种子数据出现在列表。
- **依赖与切片**：M03、M06、M07、M02、M04；S5（后端）+ S6（前端）。

### M12 `notifications`

- **目标**：站内消息与铃铛数据源。
- **范围**：`public.notifications`；`app/modules/notifications/`（§6.1）；
  事件源：M11 起（公海释放、任务到期）、M13 起（审批发起 / 通过 / 拒绝）；
  铃铛：未读数、最近条目、全部已读；工作台待办面板读同一数据源；前端 30 秒轮询。
- **非目标**：邮件 / 短信 / webhook 外发；服务端推送。
- **成功标准**：事件产生后未读数加一；已读后不再出现在未读列表；消息只对目标用户可见。
- **依赖与切片**：M03、M11；S6。

### M13 `approvals`

- **目标**：通用业务审批与审批中心合并（决策 10）。
- **范围**：`public.approvals` 与 `approval_actions`；`app/modules/approvals/`；
  业务模块调用 `ApprovalService.submit(...)` 发起；接口见 §6.1；
  v1 单级：按 `subject_type` 配置所需审批决定码，持有者进「我的待审批」；
  自审批拦截、决定不可逆、过期清扫复用现有纯函数；前端三页（我的待审批 / 我发起的 / 我已处理的，
  以来源页签合并任务动作审批与业务审批）+ `/approvals/detail/:id` 整页
  （摘要 / 业务快照 / 审批节点 / 操作时间线）。任务动作审批的现有接口与行为不变。
- **非目标**：多级审批模板、条件分支、会签。
- **成功标准**：报价提交 → 待审批人可见 → 通过后报价状态变化（浏览器测试）；自审批 403；
  拒绝与撤回状态正确；`approval_actions` 留痕；任务动作审批的现有浏览器测试不回退。
- **依赖与切片**：M03、M12、M04；S7。

### M14 `finance`

- **目标**：报价 / 合同 / 回款（决策 2、3、4）。
- **范围**：`crm.quotes` + `quote_revisions`、`contracts` + `contract_revisions` + `contract_items`、
  `payments`；接口见 §6.1；提交审批后进入 `approvals`；修订产生新版本、旧版本可查；
  回款是只追加的账本（作废不改原记录）；页面三页，详情抽屉含修订 / 设备清单 / 回款 / 审批记录。
- **非目标**：发票、税务、付款计划、合同在线编辑。
- **成功标准**：审批通过前不能登记回款（422）；`contract_items.asset_no` 不存在于 `eam.equipment` 时返回 422；
  修订历史可追溯；作废回款保留原记录。
- **依赖与切片**：M11、M13；S7。

### M15 `crm-ai`

- **目标**：轻量 AI（决策 6，A08）。
- **范围**：`app/modules/crm/insights.py`（客户摘要、跟进建议：输入记录快照与最近跟进，
  输出文本与引用的记录字段；调用 `app.utils.llm`）；`POST /api/crm/insights/{subject_type}/{id}`、
  `/api/intelligence/ask`；「生成跟进任务」走普通任务创建；`crm.document_bindings` +
  `GET/PUT /api/documents/{id}/bindings`；页面：客户详情「洞察」页签、`/intelligence`、
  文档资料库的「按业务对象」筛选。
- **非目标**：领域包、内核改动、流式、工具调用、自动执行动作。
- **成功标准**：无 LLM 密钥时接口返回 503 且页面显示明确的不可用状态；接假 LLM 的 e2e 中返回摘要，
  证据字段来自记录；每次调用有 trace span；提示词不包含未脱敏的手机号 / 邮箱（经 `utils/security.mask_sensitive`）。
- **依赖与切片**：M11；S7。

### M16 `customer-ops`

- **目标**：服务工单 / 交付项目 / 客户成功与续约。
- **范围**：`crm.service_tickets`（可关联客户、联系人、设备、检修工单）、`deliveries`、`success_plans`；
  接口见 §6.1；从服务工单发起检修工单 = 经 ActionBus `create_work_order` 并回填 `work_order_id`；页面三页。
- **非目标**：SLA 计时、附件上传。
- **成功标准**：服务工单 → 检修工单联动（e2e）；客户详情的服务历史同时显示两类工单。
- **依赖与切片**：M11、M08；S8。

### M17 `graph-sync`

- **目标**：CRM 关系图谱同步进 Neo4j（决策 11，§6.7）。
- **范围**：`crm.graph_outbox`；`app/modules/graph/`（`outbox.py`、`sync.py`、`reconcile.py`）；
  接口见 §6.1；页面 `/graph`（G6，三栏：检索 / 画布 / 节点详情）与 `/admin/graph`
  （三张状态卡 + 失败列表重试 + 重建 + 对账）。
- **非目标**：知识图谱（按包隔离）的任何改动；FalkorDB；后台调度循环。
- **成功标准**：写入客户 / 商机后 Neo4j 中对应节点存在；停掉 Neo4j 再写入，恢复后重试成功且无重复节点；
  对账计数一致；越权的中心节点返回空图；Neo4j 不可达时页面显示不可用。
- **依赖与切片**：M11、M14、M16；S8。

### M18 `analytics`

- **目标**：统一经营看板与工作台 CRM 指标。
- **范围**：`app/modules/analytics/`：`GET /api/business-overview`（按实体 KPI + 分布）；
  工作台增补 CRM KPI（客户资产、待跟进线索、进行中商机金额、已成交金额）、漏斗、最近动态、
  管理员经营概览；视角切换对 CRM 数据生效（请求范围超过用户最大范围时收窄并在界面标注）；
  页面 `/business-overview`（筛选卡 + 指标卡 + 下钻抽屉）。图表沿用现有 `@ant-design/charts` 依赖。
- **非目标**：自定义报表、导出。
- **成功标准**：看板数字与对应列表页计数一致（对账测试）；切换视角改变数字；无权限返回 403。
- **依赖与切片**：M11、M14、M06；S8。

### M19 `auth-hardening`

- **目标**：刷新令牌轮换 / 吊销 / 重用检测 + Argon2id + 登录限流（决策 30，§6.5）。
- **范围**：`public.auth_refresh_tokens`；`app/modules/auth/` 的令牌服务；
  `/api/auth/refresh`、`/api/auth/logout` 行为变更、路径不变；`argon2-cffi`；`config.py` 新增
  `JWT_ACCESS_TTL_SECONDS`；前端 `stores/auth.ts` 在刷新后保存新的 refresh token。
- **非目标**：HttpOnly Cookie、邮箱验证、注册邀请、设备指纹。
- **成功标准**：刷新后旧 refresh 失效；重用已作废 refresh 触发整族吊销；登出后 refresh 不可用；
  存量 bcrypt 用户可登录且登录后哈希升级；限流触发返回 429；浏览器测试的登录态注入流程仍可用。
- **依赖与切片**：无前置；S9。

### M20 `legacy-migration`

- **目标**：存量路由全部迁入模块并摘门面（决策 26）。
- **范围**：逐个把 `app/api/*.py` 迁到 `app/modules/<domain>/`：旧路径先留 re-export 门面吸收测试 import，
  迁完测试再摘；62 条锚在 `app/api/*` 的变异条目换锚；`docs/architecture.md` 里的反引号路径同步；
  用户 / 角色 / 团队写操作接入审计。
- **非目标**：改 URL 与响应形状；把 SSE 处理挪出 `stores/chat.ts`。
- **成功标准**：`app/api/` 下只剩 `deps.py`（或为空）；单测里 259 行 `app.api` import 指向新路径；
  `--check-anchors` 全部命中；431 + 119 处 `/api/` 路径字面量不改即绿。
- **依赖与切片**：M03、M07、M19；S9。

### M21 `finish`

- **目标**：design-taste 复跑与文档、生成产物收口（决策 22）。
- **范围**：design-taste（需 Chrome，由项目所有者在本机执行）；`AGENTS.md`（不超过 600 行）、
  `docs/architecture.md`、`CONTEXT.md` 新词、`README.md`、`CHANGELOG.md`；生成产物全量刷新；
  墙矩阵与 CI 预算；Makefile 里过时的 Infinity / Milvus 帮助文案清理；
  解除对 `frontend/.taste-skill/chrome-check/`（浏览器用户目录，约 46 MB）的跟踪并加 `.gitignore`。
- **成功标准**：CI 全绿；`AGENTS.md` 的数字与生成产物一致；design-taste 记录入库且不含浏览器 profile。
- **依赖与切片**：全部；S10。

---

## 九、交付切片（Delivery Slices）

每个切片的闭环固定：实现 → 守卫重钉 → 生成产物按序刷新 → CI 全绿 → squash 合并 → 回写台账 → 下一片。
分支 `refactor/doccrm-alignment`，每片一个 PR，PR 描述引用本规约的模块 id 与决策号。

| 切片 | 内容 | 模块 |
|---|---|---|
| S0 准备 | 单独提交 `AGENTS.md`；开分支；写 ADR-0008；刷新过期基线；启动 PG / Neo4j；§十三 开始记录 | — |
| S1 外壳与路由 | token 重写、模板原语、路由 + 外壳 + 菜单 + 铃铛、登录页换肤；存量视图原样挂新路由；旧外壳下线 | M01、M04、M05 |
| S2 工作台 | `/workspace` 第一版（现有数据）；落地路由改为 `/workspace` | M09 |
| S3 设备列表页 | 模块骨架；设备台账 / 报警 / 检修工单的 REST 与页面；工作台补工单 KPI | M03、M08 |
| S4 知识与系统管理 | 知识与语义 5 页、用户 / 团队 / 角色整页、智能体任务、审计与观测、拓展、设置 | M10 |
| S5 CRM 主干后端 | OpenAPI 管线；Alembic 0005；数据范围；审计；客户经营主干后端 + 种子 | M02、M06、M07、M11（后端） |
| S6 CRM 主干前端 | 7 个 CRM 页面 + 看板；站内消息与铃铛 | M11（前端）、M12 |
| S7 合同回款 + 业务审批 + CRM AI | 报价 / 合同 / 回款；通用审批与审批中心合并；客户洞察、业务智能、文档绑定 | M13、M14、M15 |
| S8 客户运营 + 图谱 + 经营分析 | 服务工单 / 交付 / 客户成功；图谱同步与业务关系图谱；统一经营看板；工作台 CRM KPI 与视角切换 | M16、M17、M18 |
| S9 存量迁移 + 认证对齐 | 刷新令牌轮换等；存量路由迁入模块并摘门面；管理端审计接入 | M19、M20 |
| S10 收尾 | design-taste、文档、生成产物、变异矩阵、清理 | M21 |

每片固定收尾清单：
1. `ruff check`、`mypy`、两套 `tsc`、`vitest`、`pytest`、`build` 全绿；改到页面或导航的片加 Playwright 分片。
2. `verify_e2e_catches_regressions.py --check-anchors` 全部命中；新守卫已登记并配红探针。
3. `readme_test_counts --write` → `measure_slice4_final --write` → `ci_timeout_budget.py check`。
4. 台账回写：模块状态、PR 号、实测数字、未验证项（未验证不等于通过）。

---

## 十、测试决策（Testing Decisions）

### 10.1 什么是好测试

沿用仓库的纪律：测行为不测实现；一条变异只破坏一个性质；守卫必须证明自己能红；
skip 不等于通过；数字必须是实测产物。

### 10.2 测试接缝

- **服务层**（后端）：`service` 接收 `UserContext` 与仓储，不碰 `Request`——规则测试不需要 HTTP。
- **数据范围函数**：`resolve_scopes` / `apply_scope` 是纯函数或只依赖传入参数——范围测试不需要起库。
- **页面模板原语**（前端）：只接收 props，不直接请求——渲染测试不需要网络。
- **假 LLM**：`scripts/dev/fake_llm_server.py` 已有，`crm-ai` 的 e2e 复用。

### 10.3 要测的模块与新增守卫

| 模块 | 新增测试 / 守卫 |
|---|---|
| M01 | 重钉的设计守卫；主色与对比度 |
| M02 | `apiTypesGenSync`、`test_openapi_export_sync_guard`、新 api 文件不手写响应类型 |
| M04 | 每个原语的渲染与交互；抽屉非模态与 URL 同步 |
| M05 | 菜单配置契约（组、顺序、权限）；路由守卫；旧 testid 清零守卫；`shell.spec.ts` 重写 |
| M06 | 并集 / admin / 三档 / 公海；越权 403 |
| M07 | 写操作留痕；trace 一致；只读 |
| M08 | ActionBus 写路径；权限 403；列表与详情 |
| M11 | 状态机与阶段；去重；金额精度；公海 |
| M13 | 自审批；决定不可逆；过期清扫；合并视图 |
| M14 | 审批前禁回款；修订；设备清单校验 |
| M15 | 无密钥 503；证据来自记录；脱敏 |
| M17 | outbox 重试无重复；隔离谓词；越权空图 |
| M19 | 轮换、重用检测、登出吊销、bcrypt 升级、限流 |

### 10.4 保留的守卫（承重墙，一行不动）

`test_layer_dependency_guard.py`、`test_domain_literal_scan.py`、`test_slice4_eval_truth_guard.py`、
动作守门黄金集（`--suite task`）、`test_sse_event_contract_guard.py`、`fetchState` 纪律、
`test_api_db_target_guard.py`、`test_e2e_path_isolation_guard.py`、`scan_secrets.py`。

### 10.5 改钉的守卫（按决策 33）

前端：`viewsRegistry`（→ 菜单配置契约）、`moduleRail`（→ 侧栏）、`appHooksOrder`、`moduleDeepLink`、
`brandLanding`、`themeToggle`、`navigationStore`、`drawerFamily`（新抽屉）、`fetchState` 路径登记、
`inlineStyleBudget` 行号钉死的例外、`observabilitySnapshot`（S4）；
设计类：`themeTokens`、`tokenContrast`、`antdComponentTokens`、`fontLadder`、`breakpoints`、
`uxv6SpacingGuard`、`deadTokenGuard`、`cssFileSemantics`、`uxv6StyleLiteralGuard`；
浏览器：`e2e/nav.ts`（改为按 URL 直达）、`e2e/shell.spec.ts`。
后端：变异注册表里目标被移动或文本被改写的条目（`app/api` 62 条、前端 227 条；
`app/agent` 仅在开放问题 1 获批新增入口时受影响）。

### 10.6 先例

`specs/anthropic-alignment-refactor-spec.md` 的切片 4·4-3（文档瘦身）与 4-4c（承重墙矩阵接回 CI）：
先例是「改契约的同时把新契约钉住，并重新证明能红」。

---

## 十一、边界（Boundaries）

**Always（总是做）**

- 提交前跑本片的测试集与守卫；按 §7.3 命名与风格；新接口的输入一律用 pydantic 模型校验。
- 改契约的同一改动里把新契约钉住；新守卫登记 + 红探针；生成产物按序刷新；回写台账。
- 域内副作用（工单、报警确认、设备指令）只经 ActionBus。

**Ask first（先问）**

- 登记范围之外的 schema 变更（`crm` schema 与 §6 列出的 public 新表之外）。
- 登记清单之外的新依赖（已登记：`react-router-dom`、`openapi-typescript`、`argon2-cffi`）。
- 改 CI 配置（超时、分片、触发条件）。
- 触碰 L1–L4 内核代码（`app/agent`、`app/knowledge`、`app/ontology`、`app/data`）或四个唯一出口。
- 改任何存量接口的 URL 或响应形状。
- 删除或放宽测试而不给等价替代。

**Never（绝不做）**

- 提交密钥；手改生成产物（`docs/test-counts.json`、`slice4-final-baseline.*`、`tokens.gen.ts`、`types.gen.ts`、`frontend/openapi.json`）。
- 逐行移植 DocCRM 源码（GPL-3.0）。
- 绕过 ActionBus 产生域内副作用；把领域包字面量写进产品代码。
- 给守卫加豁免来让 CI 变绿；同机并发跑两个 pytest；强推或改写历史。

---

## 十二、不在范围内（Out of Scope）

- 暗色主题、品牌色切换、多页签、面包屑、全局搜索、国际化。
- 部门层级与按条共享的数据范围；多级 / 条件审批模板；会签。
- 第二个领域包、统一跨域助手、内核多包改造。
- 模型服务商配置页、密钥入库；JitWord 在线编辑；Redis / Bull 队列；FalkorDB；MySQL。
- 邮件 / 短信 / webhook 外发通知；注册、邮箱验证、找回密码流程。
- 发票、税务、付款计划；合同在线编辑。
- 给存量任务 / 设备 / 工单补负责人字段。
- 自定义报表、导出、可自定义小组件。

---

## 十三、实施台账（Ledger）

进度直接记在本章（项目所有者 2026-12-21 指示），不另建台账文件。
§13.1 是模块状态总表，状态取值：未开始 / 实现中 / 已实现 / CI 绿 / 已合并；
在拿到 Gitee 访问令牌之前，「CI 绿」指本地跑完 §九 的收尾清单（见 §14.4 对账 #3）。
§13.2 是逐轮进度记录：每轮写做了什么、证据是什么、下一步是什么。

### 13.1 模块状态

| 模块 | 切片 | 状态 | PR |
|---|---|---|---|
| S0 准备 | S0 | CI 绿（本地等价） | 未开（缺令牌） |
| M01 `design-tokens` | S1 | 已实现（`63455f2`） | 随 S1 |
| M02 `api-contracts` | S5 | 已实现（OpenAPI 快照 + TS 生成 + 双守卫） | — |
| M03 `module-skeleton` | S3 | 已实现（骨架/注册表/common + 业务模块已跑通） | — |
| M04 `ui-templates` | S1 | 已实现（`c82fa2c`） | 随 S1 |
| M05 `app-shell` | S1 | 已实现（`8a7ca6c`） | 随 S1 |
| M06 `data-scope` | S5 | 已实现（规则/API/角色范围编辑 UI） | — |
| M07 `audit` | S5 | 已实现（CRM + 管理端用户/角色/团队写操作审计） | — |
| M08 `ops-equipment` | S3 | 已实现（REST/页面/人工 ActionBus 作用域/账本） | — |
| M09 `workspace` | S2 / S3 / S8 | 已实现（设备/任务/审批 + CRM KPI/漏斗/动态） | — |
| M10 `knowledge-admin` | S4 | 已实现（13 个路由模板化 + 角色整页四页签 + 手工/浏览器证据） | — |
| M11 `crm-core` | S5 / S6 | 已实现（CRUD/范围/公海/种子/详情/看板/浏览器闭环） | — |
| M12 `notifications` | S6 | 已实现（审批/公海/到期任务事件 + 抽屉/铃铛轮询） | — |
| M13 `approvals` | S7 | 已实现（任务+业务审批合并/自审批拦截/浏览器闭环） | — |
| M14 `finance` | S7 | 已实现（接口/列表详情/修订/设备清单/回款作废） | — |
| M15 `crm-ai` | S7 | 已实现（503/脱敏/证据/文档绑定 + 假 LLM 浏览器 e2e） | — |
| M16 `customer-ops` | S8 | 已实现（三资源页面 + 服务工单→ActionBus 检修工单联动） | — |
| M17 `graph-sync` | S8 | 已实现（事务 outbox/立即排空/重试/重建/对账） | — |
| M18 `analytics` | S8 | 已实现（统一看板/漏斗/视角收窄/CRM 指标） | — |
| M19 `auth-hardening` | S9 | 已实现（Argon2id/轮换/重用吊销/限流） | — |
| M20 `legacy-migration` | S9 | 已实现（15 个存量路由全部迁入业务模块，`app/api/` 仅余依赖出口） | — |
| M21 `finish` | S10 | 已实现（design-taste 重跑记录、文档/生成物刷新、全量本地证据；OPEN3 与远端 CI 令牌为显式未验证项） | — |
| 合并前评审修复 | S10 后 | 已实现（本地验证，见 §13.2 轮次 22；全量后端/Playwright 待用户本机复核后合并） | — |

### 13.2 逐轮进度

每条记录四项：做了什么 / 证据 / 未验证项 / 下一步。「未验证」不等于通过。

**轮次 0 · S0 准备（2026-12-21，已完成）**

- 做了什么：`AGENTS.md` 单独提交到本地 master（`e54f217`，未推送，随首个合并一起推）；
  开分支 `refactor/doccrm-alignment`；提交规约、ADR-0008 与三处指针（`8b56756`）；
  刷新过期基线（`65e02fa`：后端测试 3826 → 3828，CI 预算自洽）并推送分支；
  启动现有 PG 容器（`docker start vrstaff-postgres`，数据在 `.run/pgdata`，dev 库在 alembic `0004_equipment_ops`）；
  按 compose 新建 Neo4j 容器 `vrstaff-neo4j`（bolt 27687 / HTTP 27474，`cypher-shell` 可查）。
- 证据：带数据库钩子的正常 pytest 会话下 `test_slice4_final_baseline_guard` +
  `test_slice4_docs_guard` + `docs/test_docs_match_code` 共 34 条通过（之前预存的两条基线失败已消除）；
  `readme_test_counts --write` → `measure_slice4_final --write` → `ci_timeout_budget.py check` ✅。
- 环境事实：远端是 Gitee（仓库公开、PR 功能开启）；分支可推送（钥匙串凭据）；
  公共 API 可匿名读 PR 列表，但提交状态接口匿名返回 404 ⇒ **CI 状态读不到**；开 PR / 合并需个人访问令牌。
  开 PR 的直达链接：`https://gitee.com/chris-wanganta/vrstaff/pull/new/chris-wanganta:refactor/doccrm-alignment...chris-wanganta:master`。
- 未验证项：Gitee 侧 CI 是否在 PR 上实际运行、结果如何（读不到）。
- 下一步：S1（M01 → M04 → M05）。

**轮次 1 · S1 / M01 `design-tokens`（2026-12-21，已完成，提交 `63455f2`）**

- 做了什么：重写 `tokens.css` 的 `:root`（token 名全部沿用，124 个 token）；`antdTheme.ts` 映射跟进
  （动作按钮 hover / active 加深、字号档位重映射、控件高度 36、描边分两档）；迁移 12 个消费方文件
  （`--space-8` → 28、5 处字面量 `32px`、5 处把 `--bg-subtle` 当白卡面用的样式改指 `--bg-canvas`、
  字号 20 / 32 档归位、断点 1200 → 1350 并补 900 档）；卸载 Instrument Sans / Inter；
  重钉 6 个守卫；文档同步（README 设计系统小节 + 后端 README 守卫、`AGENTS.md`、`docs/architecture.md`、
  `ia-restyle-spec` 指针）。
- 落地时定下、已回写 §6.8 的四件事：① 语义色取 TDesign React 1.19.1 的默认调色板，不取 DocCRM 自己
  覆盖的亮色；② `--success/--warning/--danger` 取文字档；③ 次要文字比 DocCRM 深一档以过 AA 地板；
  ④ 动作按钮 hover / active 取 DocCRM 的 `--crm-brand-action-*`（加深），`--brand-hover` 只作图形。
- 证据：vitest 99 文件 / 779 条全绿；两套 `tsc` 与 `npm run build` 通过；`--check-anchors` 734 条全部命中；
  `readme_test_counts --write` → `measure_slice4_final --write` → `ci_timeout_budget.py check` ✅
  （前端静态计数 839 → 846）；`scan_secrets` ✅；后端 README / 文档 / 基线守卫 41 条通过。
  无头浏览器截图核对登录页（`.playwright-mcp/`，不入库）：淡蓝白页面底、白卡圆角 16、品牌蓝按钮白字、
  蓝色焦点环、Noto Sans SC 均生效。
- 守卫变化（只加强、不放宽）：`themeTokens` +3 条（动作按钮映射、字体栈、间距下标 × 4 = 像素值）、
  `tokenContrast` +4 条（动作面白字 ≥ 4.5、状态色作小字 ≥ 4.5、图形档 ≥ 3、文字档在各自浅底上 ≥ 4.5）；
  画布色判据由「HSL 饱和度 ≤ 0.4」改为「着色强度 ≤ 6%」——近白色调的相对饱和度恒为 100%，
  旧判据量不出淡浓，会把 DocCRM 的 `#f3f7ff` 误杀。
- 未验证项：登录后主界面在新 token 下的视觉（开发库管理员口令不在 `backend/.env`，不去改开发库凭据
  ⇒ 随 M05 用 e2e 隔离后端截图核对）；全量 pytest 与 Playwright 随 S1 收尾跑；Gitee CI 读不到（同轮次 0）。
- 下一步：M04 `ui-templates`（36 / 60 / 64 三档 token 在首个消费方出现时登记）。

**轮次 2 · S1 / M04 `ui-templates`（2026-12-21，已完成，提交 `c82fa2c`）**

- 做了什么：新建 `components/ui/*`（`PageContainer` / `AppPageHeader` / `Panel` / `PageToolbar` /
  `SearchInput` / `DataTable` / `StatusTag` + `statusTone` / `FormDialog` / `FormGrid` / `DetailDrawer` /
  `Pagination`）与 `hooks/useTableQuery.ts`，样式层 `styles/ui.css`；登记 `--brand-light` token、
  antd `Pagination` 映射、`DataTable` 进 fetchState 消费方、`DetailDrawer` 进抽屉族自证清单。
- 落地时定下的三件事（规约未细规定）：① 检索是**提交制**（回车 / 清空才检索，DocCRM 同款，不做输入防抖）；
  ② `DataTable` 自己按 `loading / error / count` 判相，取不到就整表换成错误态；
  ③ 详情抽屉的深链落地由页面裁决——`onDeepLink(id)` 回 `false`（记录不存在）抽屉才摘掉 `?detail=`；
  抽屉不许「关着就顺手摘掉」，否则那次异步导航会在页面加载完、抽屉打开之后才到，把刚打开的抽屉关掉。
- 证据：新增 53 条单测（`uiTemplates` 31 / `uiDetailDrawer` 11 / `useTableQuery` 11）；
  vitest 102 文件 832 条全绿；两套 `tsc` + `npm run build` 通过；`--check-anchors` 734 条全部命中；
  生成产物按序刷新（前端静态计数 846 → 899）；变异体系守卫 + 基线 / 文档守卫 69 条通过；`scan_secrets` ✅。
- 测试当场抓到的两个真缺陷（都已修）：`useTableQuery` 在筛选条件变化时先按旧页码多发一次请求
  （改为渲染期派生页码）；`DetailDrawer` 规则③在抽屉刚打开、URL 尚未写入的那一帧把自己关掉。
- 未验证项：模板在真实页面里的长相（本切片还没有页面用它们；随 M09 工作台与后续页面核对）；
  36 / 60 / 64 三档间距 token 仍无消费方，继续等首个用到它的模板。
- 下一步：M05 `app-shell`。

**轮次 3 · S1 / M05 `app-shell`（2026-12-21，已完成，提交 `8a7ca6c`）**

- 做了什么：`main.tsx` 接 `BrowserRouter`；新增 `router/{routes,PermissionRoute,guards}`，14 个存量页面各有 URL 并按 route 懒加载，
  未登录去 `/login?redirect=…`、登录后只回安全的站内路径、无权限回 `/ai`、404 兜底；新增
  `layouts/AppLayout`、`components/layout/{AppHeader,AppSidebar,NotificationBell,UserMenu}` 与
  `config/navigation.ts`。顶栏 64px（折叠钮 + 页面标题 + 通知铃铛 + 用户菜单），侧栏 232 / 收起 64px，
  窄屏（≤768px）改 Drawer 且选页后自动收起；铃铛接现有待审批总数并保留「取不到显示问号」。
  管理页三个页签各有 URL；`docs` / `graph` 从抽屉入口改为页面路由，`AppDrawer` 继续承载设备详情、通知、
  检索配置与引用文档；会话列表移回 AI 工作台内部。删除 `ModuleRail / TopNav / MessageDock /
  ConversationRailGroup / DocumentRailGroup / RailGroup / shell/navigation / stores/navigation /
  shell.css`，跨视图跳转改用 `useNavigate`，引用来源跳转规则收进 `documentTarget()`。
- 证据：`npm run typecheck`（src + tests）与 `npm run build` 通过，`DocumentManager` 独立懒加载块；
  vitest 101 文件 / 802 条全绿；Playwright `e2e/shell.spec.ts` 2 条通过（隔离端口 19005 / 13205，
  覆盖 14 个菜单直达、刷新保持、标题/选中项同步与旧 testid 清退）；后端关联守卫 120 条通过；
  新增 4 条 `[M05]` 变异逐条实跑变红；`verify_e2e_catches_regressions.py --check-anchors` 738 条
  全部恰好命中 1 次；生成产物按序刷新（前端静态计数 899 → 867）且 `ci_timeout_budget.py check` 自洽；
  `ruff check` 改动 Python 文件通过。
- 落地时核对：① S1 的登录落点仍为 `/ai`，S2 工作台交付后只改 `LANDING_VIEW`；② 详细内容抽屉继续非模态，
  窄屏主导航是有遮罩的模态 Drawer（导航用途，独立于详情抽屉族守卫）；③ 管理页共享 `admin` 权限码，
  三个页签靠 URL 区分，当前仍沿用 `role:manage`，M10 重做时再按新权限码拆分。
- 未验证项：S1 收尾的全量后端 `pytest tests/` 与全量 Playwright 尚未在 M05 后整体重跑；
  Gitee CI 仍读不到（缺个人访问令牌）；PR 未开（S1 收尾后随切片提交）。
- 下一步：S1 收尾验收（全量回归、生成产物与预算复核）→ S2 / M09 `workspace`。

**轮次 4 · S2–S9 批量推进（2026-12-21，进行中）**

- 做了什么：新增 Alembic `0005_doccrm_modules`（18 张业务/横切表）；`module_registry`、common 分页/错误、
  `GET /api/workspace`、三档数据范围与审计；CRM 六资源 CRUD、状态迁移、公海/认领/去重、客户设备；
  站内消息；通用业务审批与财务三类资源（提交审批、版本、合同设备清单、回款只追加作废）；客户运营三资源；
  ops 报警/工单 REST 与 ActionBus 执行；CRM 图谱 outbox/重建/对账；经营看板；CRM AI 与文档绑定；
  M19 的 Argon2id、bcrypt 透明升级、refresh 轮换/重用整族吊销、登出吊销与登录限流。前端补齐 35 个页面 URL、
  菜单分组和对应 API/列表/看板/审批/图谱页，`/workspace` 成为新落地页；铃铛接站内未读轮询。
- 证据：前端 `typecheck` + `build` 通过；vitest 102 文件 / 805 条全绿；Playwright 外壳 2 条通过；
  新增后端服务测试连同认证/RBAC 回归 79 条通过；`ruff check` + `ruff format` 改动 Python 文件通过；
  738 条变异锚点全部命中；生成产物与 CI 预算已刷新。
- 未完成：M02 OpenAPI 类型生成、M10 全量页面模板重做、CRM 详情页签/看板与种子、通知抽屉消息列表、
  财务详情抽屉与修订 UI、AI 假 LLM e2e、图谱 Neo4j 故障闭环、角色数据范围 UI、M20 存量路由搬迁、
  M21 design-taste/文档收口；全量后端 pytest 与全量 Playwright 尚未重跑。
- 下一步：按上列未完成项逐模块收口；当前状态一律以「实现中」为准，不能当切片已完成或 CI 绿。

**轮次 5 · M02 与部分收口项（2026-12-21）**

- 完成 M02：`scripts/dev/export_openapi.py` 导出 `frontend/openapi.json`；`openapi-typescript@7.13`
  生成 `src/api/types.gen.ts`；前后端两条同步守卫通过（后端验证导出快照 == `app.openapi()`，
  前端重新生成到临时目录逐字比较）。
- 补 CRM 幂等种子 `scripts/seed_crm.py`（4 客户 / 6 线索 / 6 商机 / 跟进 / 任务 / 报价合同回款 /
  EQ-0001..0012 客户设备关联；连续运行两次结果一致）；通知抽屉补站内消息列表与全部已读。
- 角色管理补「数据范围」编辑弹窗：读写分别配置 ALL/TEAM/SELF，接 M06 的 GET/PUT 接口；M06 可标已实现。
- 仍未完成：M10 模板重做、M11 详情页签/商机看板、M12 全事件源、M14 详情修订 UI、M15 假 LLM e2e、
  M17 Neo4j 故障闭环、M20 路由搬迁、M21 收口。

**轮次 6 · M06/M11 交互收口（2026-12-21）**

- CRM 客户详情抽屉补齐概览 / 跟进 / 商机 / 任务 / 设备 / 时间线六页签，支持 `?detail=<id>` 深链与设备关联；
  商机页增加列表 / 看板切换，按五阶段分栏。新增前端交互测试 `crmPages.test.tsx`。
- M11 仍为「实现中」：前后端主流程与种子已具备，但公海/审批浏览器级闭环与全量范围测试仍待补。

**轮次 7 · M14/M15/M17 与 M21 清理项（2026-12-21）**

- M14：财务详情抽屉补齐概览 / 修订历史 / 设备清单 / 回款；合同设备清单可添加/移除，修订快照可见；
  新增 `financePages.test.tsx`。连同既有的付款门槛、回款作废保留原记录测试，M14 标已实现。
- M15：新增 `test_crm_ai.py` 覆盖无密钥 503、记录摘要证据字段、手机号/邮箱脱敏后进入提示词、
  文档绑定 PUT/GET；真模型档仍不跑（无密钥），假 LLM 浏览器级 e2e 仍未登记。
- M17：新增 `test_crm_graph_sync.py` 覆盖 CRM 写入同事务 enqueue、Neo4j 不可达保持 PENDING、恢复重试执行 MERGE。
- M21：按规约执行 `git rm -r --cached frontend/.taste-skill/chrome-check` 并加入 `.gitignore`，本地目录保留。
  仍缺 design-taste 复跑（需 Chrome）、最终文档/生成物/矩阵收口与 CI 绿。

**轮次 8 · M09/M11/M12/M18 收口（2026-12-21）**

- M11 浏览器闭环实跑通过：新建客户 → 释放公海 → 公海认领，新增 `e2e/crm.spec.ts`；
  后台公海释放写站内消息，M11 标已实现。
- M12 补到期 CRM 任务懒扫描提醒（open 且 due_at 到期，按任务幂等只写一次），
  公开消息列表/未读数前自动扫描；连同审批提交/决定与公海释放，M12 标已实现。
- M09/M18 工作台增补 CRM KPI、商机漏斗、最近跟进；经营分析聚合按视角/范围计算，
  前端工作台新增 CRM 指标区、漏斗面板与动态合并；相关服务/页面测试通过。
- M03 模块骨架与 common/注册表已被多个业务模块实际使用，标已实现。

**轮次 9 · M08 执行器修复与 M17 真链路（2026-12-21）**

- M08：进程内包工具从环境变量取 `PG_DSN` 失败，现从唯一配置源注入；工具返回 `{"error": ...}`
  时执行器抛错，ActionBus 正确记 FAILED，不再误记 EXECUTED。真实验证报警确认 → acknowledged、
  工单关闭 → done/closed_at 非空，并产生动作账本行；M08 仍为「实现中」（创建工单审批闭环待续）。
- M17：CRM 写事务提交后立即尽力排空 outbox，Neo4j 失败保持 PENDING；真实 Neo4j 验证新建客户出现
  `CrmCustomer {domain:'crm'}` 节点；不可达→PENDING→恢复重试的测试通过，M17 标已实现。

**轮次 10 · M15 假 LLM 浏览器闭环（2026-12-21）**

- `e2e/crm.spec.ts` 新增业务智能用例：通过 API 造客户夹具 → `/intelligence` 页面选择对象与记录 ID →
  点击「生成洞察」→ 经隔离后端的假 LLM 返回摘要与证据，页面不出现不可用提示；隔离端口 19008 / 13208
  实跑 2/2 通过（含公海闭环）。M15 标已实现。

**轮次 11 · M13 浏览器审批闭环（2026-12-21）**

- 新增 `e2e/approvalBusiness.spec.ts`：管理员在财务页提交报价 → 「待审批」状态落库；创建第二个
  admin、在全新浏览器上下文登录后进入 `/approvals/inbox` → 看到该报价并点击通过 → 报价状态变为
  `approved`。隔离端口 19029 / 13229 实跑通过；M13 标已实现。

**轮次 12 · M08/M16 人工 ActionBus 作用域（2026-12-21）**

- 明确开放问题 1：允许人工界面复用 ActionBus；调用者先过 `equipment:operate` 权限闸，EXTERNAL 动作用
  `policy:manual_ui` 作为操作授权主体，仍执行状态/风险/权限/领域/联锁闸并落同一动作账本与复核。
- 真实执行验证：创建检修工单落库 `id=19`；报警确认→acknowledged、工单关闭→done/closed_at 非空；
  服务工单发起检修工单落库并回填 `work_order_id=20`；无 `equipment:operate` 的调用被权限闸拒绝。
  M08/M16 标已实现。

**轮次 13 · M07 管理端写操作审计（2026-12-21）**

- 管理端用户创建/更新/禁用/重置密码、角色创建/更新/删除、团队创建/更新/删除全部调用
  `AuditService.record`，动作名 `admin.<resource>.<verb>`；审计旁路失败不反噬已提交写入。
- `test_admin_audit_writes.py` 真库验证角色/团队创建留下 `admin.role.create` / `admin.team.create`；
  既有管理 API/RBAC 回归 58 条通过；M07 标已实现。

**轮次 14 · 全量后端回归清障（2026-12-21）**

- 全量 `pytest tests/` 首次完整跑完：3880 passed / 8 failed / 6 skipped（1747.75s）。8 项均定位并修复：
  argon2 发行名别名、M08 工具从包声明读取 server/脚本（去领域字面量）、Neo4j Result 改 `.data()`、
  OpenAPI 导出器改 `write_bytes`、变异矩阵冻结台账重生成、观测快照改用 35 页真实守卫标题。
- 8 项对应守卫 + M08 手动作用域共 39 条定向回归全绿；生成物、预算、738 条锚点均通过。
  修复后尚未再次整体重跑 3880+ 全量（避免把定向证据冒充全量复跑）。

**轮次 15 · M20 首批存量路由迁移（2026-12-21）**

- 已将 `settings / profile / feedback` 迁入 `modules/{settings,profile,feedback}/router.py`，
  `operations` 迁入 `modules/ops/legacy_router.py`，`traces` 迁入 `modules/traces/router.py`；
  `main.py` 不再 import/include 这五个旧 `app.api` 模块，统一由 `module_registry` 挂载。
- 相关测试 import 同步迁到新路径；settings/profile/operations/traces 与分层/OpenAPI 守卫定向回归通过。
  M20 仍为「实现中」：admin/auth/chat/conversation/dashboard/documents/extensions/graph/
  ontology_contract/tasks 十个旧模块尚待迁。

**轮次 16 · M20 auth 路由迁移（2026-12-21）**

- `app/api/auth.py` 迁入 `app/modules/auth/router.py`；`main.py` 不再直接挂载，改由 `module_registry`。
  所有测试/脚本 import 更新为 `app.modules.auth.router`。
- auth 三套回归 + 分层 / OpenAPI 同步 47 条通过。剩余旧 API：admin/chat/conversation/dashboard/
  documents/extensions/graph/ontology_contract/tasks 九个。

**轮次 17 · M20 再迁移四个模块（2026-12-21）**

- `ontology_contract → modules/ontology_contract/router.py`、`graph → modules/graph/legacy_router.py`、
  `extensions → modules/extensions/router.py`、`dashboard → modules/dashboard/router.py`；
  main 不再直接 import/include，测试与脚本引用同步迁移。
- 四组回归 + 分层 / OpenAPI 分别通过（ontology 28、graph 24、extensions 53、dashboard 32）。
  M20 已迁 10/15，仅剩 admin/chat/conversation/documents/tasks 五个大模块。

**轮次 18 · M20 documents/tasks 迁移（2026-12-21）**

- `documents → modules/documents/router.py`、`tasks → modules/tasks/router.py`，main 去除直接挂载，
  测试/脚本 patch 路径与 import 同步迁移。
- documents 相关回归 64 条通过；tasks/审批/诚实计数/分层/OpenAPI 相关回归 65 条通过。
  M20 已迁 12/15，仅剩 admin/chat/conversation 三个大模块。

**轮次 19 · M20 收尾：最后三个存量路由迁移（2026-12-21）**

- `admin → modules/admin/router.py`、`conversation → modules/conversation/router.py`、
  `chat → modules/chat/router.py`；`main.py` 已全部经 `module_registry` 挂载，
  原 `backend/app/api/` 仅保留 `__init__.py` 与 `deps.py`。三个模块的测试、脚本与补丁路径同步迁移。
- 全量刷新 OpenAPI、前端生成类型、测试计数、基线标尺、变异矩阵冻结台账与 CI 超时预算；
  738 条变异锚点全部恰好命中 1 次。admin / conversation / chat / 分层 / OpenAPI / 变异矩阵 /
  领域字面量 / 死代码 / 权限目录 / PG 连接守卫共 91 条定向回归通过。
- 未验证项：本轮迁移后尚未再次整体重跑后端全量；远端 CI 因缺 Gitee 令牌仍属流程例外（§14.4）。
  下一步：M10 知识与系统管理页面模板迁移。

**轮次 20 · M10 知识与系统管理页面模板迁移（2026-12-21）**

- 知识与语义 5 页、用户/团队/角色 4 路由、智能体任务、审计与观测、拓展、设置共 13 个路由
  全部使用 `PageContainer / AppPageHeader / Panel / PageToolbar / DataTable / Pagination /
  FormDialog / DetailDrawer` 等模板原语；移除这些页面内手写 antd Table/Modal。
- 新增 `/admin/roles/:id` 角色整页：权限矩阵（系统角色只读）、数据范围（M06）、成员（用户清单派生）、
  审计（M07 审计日志按角色检索）四页签；列表提供详情入口。任务台/动作账本、最近运行、LLM 成本表同步接入模板。
- 新增 `knowledgeAdminTemplates.test.ts`（18 条模板落地守卫）与 `roleDetailPage.test.tsx`（3 条行为回归）；
  新增 `knowledgeAdmin.spec.ts` 浏览器测试覆盖 13 路由直达/刷新与角色四页签。
- 证据：前端全量 vitest 107 文件 / 832 条通过；`tsc` 源与测试两套、`npm run build` 通过；
  设计 CSS/孤儿类名/抽屉/间距/UX-v7/`fetchState` 守卫通过；相关 Playwright 11 条（M10 2 条 + 既有 9 条）通过。
- 未验证项：本轮后尚未再次整体跑全量 Playwright 与后端全量；远端 CI 因缺 Gitee 令牌仍属流程例外（§14.4）。
  下一步：M21 design-taste、文档、生成产物与全量回归收口。

**轮次 21 · M21 收口（2026-12-21）**

- **design-taste 复跑**：本机 Chrome + `gate.mjs` 3 轮，终态 `GATE: OPEN 3`。已真实修复登录输入直接焦点环、
  状态播报 `role=status`、容器 `.wrap/.hero-text` 与登录页硬事实文案；保留 4 条有理由 waiver
  （AntD vendor focus reset ×2、SPA `#root` 挂载点、登录后 SPA 不装营销 moment）。3 条未解 open：
  登录页 `no-visual`、`empty-area`、h1 与容器左线差 77px；工作台内页仍不在检查器覆盖面。
  `chrome-check/` 已 `.gitignore` 且 `git ls-files` 为 0，记录与截图入库。
- **文档/命令**：`AGENTS.md`（<600 行）同步模块化后端、页面模板与真实验证状态；`architecture.md` 更新
  M01–M21 模块/前端模板/OpenAPI 管线；`CONTEXT.md` 增补 9 个 DocCRM 词汇；README、CHANGELOG 更新；
  Makefile 的 `start/docker-up/test-e2e-full` help 去除 Infinity/Milvus 旧口径。
- **生成物/锚点**：OpenAPI、`types.gen.ts`、测试计数、基线标尺、变异矩阵映射、前端待补测清单刷新；
  738 条锚点全部恰好命中。迁移使成本面板旧变异锚点失效，改挂“运行时表显式接管空态”新锚点；
  DataTable 空态文案变异已实跑变红。
- **本地验证**：前端 107 文件 / 832 条、两套 `tsc`、生产 build 全通过；全量 Playwright **21/21** 通过（1m）；
  干净 HEAD `78af43c` 的最终后端全量 **3899 passed / 6 skipped / 0 failed（29m23s）**。
  6 条 skip 为 Windows netsh/PS、Milvus 未运行、Anthropic 构造预期 skip、RAGAS 真 LLM 未配置 ×2；
  向量路 E2E 因低内存未挂模型按预检 skip，均不算通过。此前首轮暴露的 17 条旧路径/清单引用与
  4 条生成物过期均已修复，最终在刷新后的干净工作树上取得上述单一全绿全量日志。
- **流程例外/下一步**：Gitee API 无令牌，远端 PR/CI 无法自动创建与核验（§14.4）；
  登录页 3 条设计门禁需产品所有者决定是否做双栏产品视觉，或继续按 SPA 登录页口径接受。

**轮次 22 · 合并前代码评审与修复（2026-12-21）**

- **审查**：项目所有者指示 `/code-review` 审 `refactor/doccrm-alignment` 相对 master 的全部提交
  （e54f217..9adccb0，748 文件），再由 4 个并行代理分面（后端 / 前端 / 规约合规 / 安全纪律）复核。
  审出「严重」4 项、「高」5 项及一批中低问题后，所有者指示「修掉，重跑，再合并」。
- **修复（均带 ⭐ 2026-12-21 注释）**：
  - 严重：① `crm.router` 的 `resource[:-1]` 把 opportunities/activities 拼成
    `opportunitie:`/`activitie:`（端点全 403、范围资源名与审计动作名错）⇒ 改显式单数白名单，
    `crm.service._resource_name` 同步；② `finance.service` 单条写操作（update/delete/submit/
    增删设备清单/登记回款）全部补 `assert_can_access`，`get_record` 收口到共享断言（SELF 不再
    放宽成 TEAM）；③ `rbac/data_scope.resolve_scopes` 把系统角色短名映射回 `role_*` id 再查
    `role_data_scopes`（之前系统角色配的范围从不生效）；④ `api/client.ts` 补 401 刷新单飞
    （共享 Promise，配合后端轮换/重用检测，避免并发 401 把整族吊销）。
  - 高：leads 补 `normalized_name`（新迁移 `0006_crm_leads_normalized`：加列 + 回填 + 唯一索引）；
    `convert_lead` 走内部写路径回写 `converted_*`（不进 MUTABLE 白名单）；`update_record`/`create_record`
    接通状态机校验（PATCH 直跳 422、初始值只许 NEW/QUALIFICATION）；公海列表豁免三档范围；
    `fetchState` 8 条新页面豁免清零 ⇒ 8 个页面改走 `fetchPhase` + `FetchNotice` 并登记为消费点。
  - 中低：审批撤回补 `AND status='pending'` 并还原报价/合同为草稿；提交审批失败补偿还原；
    被拒记录修订后回草稿可重新提交；图谱 rebuild/reconcile/`_pg_row` 过滤软删行；`/api/graph/crm`
    按 §6.7 先算 SQL 可见集再作 Cypher 参数、越权中心返回空图；`/intelligence/ask` 无 subject 时
    客户快照按范围过滤；文档绑定补文档 ACL 与绑定对象存在性/范围校验；bcrypt 透明重哈希不再
    清 `must_change_password`；登录限流取 X-Real-IP / X-Forwarded-For 且桶表超限清扫；`rotate()`
    改条件更新原子占用（并发竞用按重用吊销整族）、`revoke` 校验令牌归属；CRM 去重结果按范围过滤、
    duplicates 接受两种 pool 读权限任一；服务工单→检修工单补写范围断言；经营看板视角收窄判断修正；
    `finance` 列表支持 `contract_id` 筛选（合同详情回款改为后端筛）。前端：结构化错误 detail 取
    `message`（不再 `[object Object]`）；`askIntelligence` 改发 `subject_type/subject_id`；
    `approval:inbox:read` 与 §6.1 对齐；管理页三页签按 `user/team/role:manage` 分判；
    `safeRedirect` 拒反斜杠/控制字符；`/approvals/detail/:id` 归入审批视图标题；CRUD 列表补
    分页、释放原因去 `window` 全局、审批详情决定后重拉保留时间线、通知抽屉失败态、CRM 源失败
    错误态、设备抽屉深链清理 `?detail` 并保留 router history state。
- **测试与产物**：新增 `backend/tests/test_doccrm_review_fixes.py`（15 条）与
  `frontend/tests/apiClientReview.test.ts`（3 条），改钉 `viewsRegistry`/`workspacePage`/`routerGuards`；
  4 条变异锚点换锚（738 条全部恰好命中）；生成物按序刷新：`export_openapi.py`（仅新增 contract_id
  query 参数）→ `gen:api` → `readme_test_counts`（后端 3905→3920、前端静态 879→885）→
  `measure_slice4_final --write/--check` → `ci_timeout_budget.py check` ✅。
- **证据**：前端 `tsc` 两套 + `build` 通过，vitest **108 文件 / 838 条全绿**；后端沙箱无 PostgreSQL，
  用 PGlite(wasm, 无 pgvector；临时注入 autocommit + 关预编译语句，仅测试副本，未入仓) + 手建
  schema 跑 **159 条**相关测试通过（新增 15 条 + doccrm 模块/流程 + auth_hardening + crm_ai +
  crm_graph_sync + admin 审计 + 权限可见性 + 基线/文档/分层/领域字面量/依赖/CI 预算矩阵等守卫）；
  改动 Python 文件 `ruff check` + `ruff format` 绿。
- **未验证项**：全量后端 `pytest tests/`（3920 条）与全量 Playwright 本轮未在真 PG/Neo4j/浏览器
  环境重跑；`mypy` 未跑；`test_openapi_export_is_in_sync` 与 `test_api_db_target_guard` 在沙箱
  因无真 PG/依赖版本差异（openapi 仅差 `format: binary` 一行）无法在本轮等价复现，需用户本机
  CI/全量复核；Gitee CI 仍读不到（§14.4 #3）；design-taste 未重跑。
- **其他**：新守卫 `test_openapi_export_sync_guard.py` / `apiTypesGenSync.test.ts` 仍未登记进
  变异清单（freshness 检查只报告不阻断，登记 + 红探针留待后续轮次）；新增页面仍未改用
  `components/ui/*` 模板原语（§7.3 风格欠账，功能不受影响）。
- **下一步**：用户本机 `git push origin master`（及分支）并跑全量回归；工作区另有 3 个未提交的
  登录页换肤改动（LoginPage.tsx / admin.css / app.css），未随本轮提交，由所有者决定去留。

**轮次 23 · 本机最终复核（2026-12-22）**

- **真实环境守卫**：`test_openapi_export_sync_guard.py`、`test_api_db_target_guard.py` 与新增
  `test_doccrm_review_fixes.py` 在本机真 PostgreSQL/Neo4j 下共 **22 passed**；OpenAPI 快照无需再改。
- **前端**：两套 `tsc`、生产 build 通过；vitest **108 文件 / 838 条全绿**。
- **类型检查**：收紧可空数据库行、动态模块/连接池、机制 AST、checkpointer `alist` 签名等类型边界，
  `mypy` 215 个源文件零问题，`mypy --no-warn-unused-ignores` 同样通过；类型修复不改变业务语义。
- **全量后端**：干净工作树最终 **3914 passed / 6 skipped / 0 failed**（总用例 3920，26m01s）。
  6 条 skip 仍为 Windows/Milvus/RAGAS 等环境或占位实现，不计作通过。
- **全量 Playwright**：修复评审改动漏掉的释放原因控件 id `#pool-reason` 回归，并把同名页面标题断言
  限定到 `main` 内容区；最终 **21 passed / 0 failed**（1.1m）。
- **工作区**：只保留所有者要求的登录页三文件未提交换肤改动；本轮类型修复、浏览器回归与台账另提交。

---

## 十四、补充说明（Further Notes）

### 14.1 新词（随切片落地时写进 `CONTEXT.md`）

| 词 | 一句话 |
|---|---|
| 业务模块（Module） | `app/modules/<domain>/` 下一个业务域的全部：路由、服务、仓储、模型、权限码。 |
| 工作台（Workspace） | 登录后的首页，按视角聚合指标与待办。 |
| 数据范围（Data Scope） | 角色对某类记录的可见广度：全部 / 本团队 / 本人；多角色取并集。 |
| 公海（Public Pool） | 无负责人、全员可认领的客户或线索。 |
| 业务审批（Business Approval） | 针对业务对象（报价、合同）的审批，区别于任务动作审批。 |
| 站内消息（Notification） | 发给单个用户的私有提醒。 |
| 图谱出箱（Graph Outbox） | 与业务写入同事务落库、提交后同步到 Neo4j 的事件表。 |
| 页面模板（Page Template） | 页头、工具栏、表格、分页、表单弹窗、详情抽屉的统一原语。 |
| 刷新令牌族（Refresh Token Family） | 一次登录产生的一串轮换刷新令牌；重用已作废成员即吊销整族。 |

### 14.2 风险

- **变异注册表 734 条**（2026-12-21 实测；62 条锚在 `app/api`、227 条在前端）：搬文件或改文本必须同步换锚，否则条目静默失效。
- **生成产物是精确相等**：每加测试都会过期，必须按序刷新。
- **本机 PG / Neo4j 已在 S0 启动**（容器 `vrstaff-postgres` / `vrstaff-neo4j`）：停了则后端测试一律挂起（同机不并发跑两个 pytest）。
- **浏览器级 e2e 在本机需分片、换端口**。
- **`AGENTS.md` 600 行上限**与 `docs/architecture.md` 的路径存在性守卫。
- **人工界面路径调用 ActionBus** 的作用域尚未核实（§十五）。

### 14.3 待确认的数字

| 项 | 现状 | 何时确认 |
|---|---|---|
| `argon2-cffi` 版本 | 未查到（pip 索引查询无输出） | M19 开工时 |
| `react-router-dom` | 登记为 `^6.30`（当前 6.30.6；7.x 不采用） | M05 开工时 |
| `openapi-typescript` | 登记为 `^7.13` | M02 开工时 |
| TDesign 语义色默认值 | 已核对（M01）：`tdesign-react@1.19.1` = `#2BA471` / `#E37318` / `#D54941`；DocCRM 覆盖为 `#00B42A` / `#FF7D00` / `#F53F3F`，未采用 | 已结 |
| 间距 36 / 60 / 64 三档的 token | 刻度与守卫已登记；M04 的模板没有用到，`tokens.css` 里仍无消费方（死 token 守卫要求有引用才登记） | M05 或后续页面 |
| 登录后主界面的视觉 | 仅核对了登录页；开发库管理员口令不在 `backend/.env` | M05（e2e 隔离后端截图） |
| 业务审批过期时长 | 未定（任务动作审批现为 72 小时） | M13 开工时 |
| CRM 演示种子规模 | 未定 | M11 开工时 |
| CI 超时与分片 | 随注册表条数变化 | 每片收尾 |

### 14.4 对账

| # | 规约原写法 | 实测 | 处置 |
|---|---|---|---|
| 1 | 详细台账放 `docs/baseline/doccrm-alignment-implementation-status.md` | 项目所有者要求进度直接写在 spec 里 | 台账并入本规约 §十三，不另建文件 |
| 2 | 规约批准后再做一次「计划 + 任务」评审（A11） | 项目所有者指示「开始实施」，未要求单独的计划评审 | 计划与任务以 §八 模块章节 + §九 切片为准，不另出文档；每片开工前在本规约对应模块下补任务级细节 |
| 3 | 每片 PR → CI 绿 → squash 合并（决策 34、35） | 远端是 Gitee；分支可推送，但开 PR / 读 CI / 合并都需要个人访问令牌，环境里没有 | 每片提交并推送到 `refactor/doccrm-alignment`，本地跑完 §九 收尾清单记入 §十三.2；PR 与合并待项目所有者提供令牌或手动操作 |
| 4 | §6.8 次要文字取 DocCRM 的 `#64748B` | 在页面底 `#f3f7ff` 上 4.43:1、凹陷面 4.23:1，低于 M01 成功标准的 4.5:1 | 同色相加深一档 `#5B6B82`（第三档 `#5E6E84`），§6.8 已更新 |
| 5 | 字号阶梯只写了五档，没规定现有 9 个字号 token 怎么对应 | DocCRM 只有 12 / 14 / 16 / 24 / 28；现有阶梯多出 20 与 32 两档 | `--text-lg` 20 → 24、`--text-xl` 24 → 28，`--text-2xl` 退役，`--text-stat` 作为 28 的角色别名保留；antd 的「大号」档落在 16 |
| 6 | 响应式留白（≤1350 取 24、≤900 取 16） | DocCRM 把媒体查询写在 `tokens.css` 的 `:root` 里；本仓库的 token 管线禁止（生成器会读到「最后一个值」） | 降档落在 `styles/views/app.css` 对 `body` 的变量覆盖上，`tokens.css` 保持零媒体查询 |

---

## 十五、开放问题（Open Questions）

1. ~~人工界面路径调用 ActionBus 的作用域~~（已在轮次 12 落地）：允许人工界面复用 ActionBus；
   L4 不新增绕行路径，由服务层构造手动作用域请求，并以 `policy:manual_ui` 表达已授权的界面操作，
   其余闸门、幂等、动作账本与复核完全复用。
2. **editor 角色的默认范围**：现为「本团队」（A04）。若销售团队跨团队协作普遍，可能需要「全部」。
3. **「任务台」改名「智能体任务」**：与 CRM 的「任务管理」区分；名称是否合适。
4. **`legacy-migration` 摘门面的时点**：全部迁完后立即删除旧路径，还是保留一个版本周期。
5. **业务审批过期时长**：沿用 72 小时还是按业务类型区分。
6. **CRM 演示种子规模**：客户 / 联系人 / 线索 / 商机 / 合同各多少条；是否进 e2e 的固定夹具。
7. **解除跟踪 `frontend/.taste-skill/chrome-check/`**：已在远端历史中；是否只解除跟踪并忽略后续，
   还是同时清理历史（需要强推，违反「绝不做」里的改写历史，须单独授权）。
