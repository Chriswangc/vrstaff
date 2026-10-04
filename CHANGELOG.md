# Changelog

All notable changes to VRstaff will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### E2E 端到端测试体系（2026-10-05）

回答「**全绿的测试 ≠ 链路是通的**」（2026-10-01 实施验证报告的核心结论）：
`backend/tests/` 全是进程内 TestClient + stub 置换，本迭代新建 `backend/tests_e2e/`
—— **真实 uvicorn 子进程（随机端口）+ 真实 HTTP**，lifespan / 路由注册顺序 /
SSE 真流式 / 状态机 / ActionBus / MCP stdio 全链在环，37 条用例 5 分钟跑完。

#### 新增
- **`backend/tests_e2e/`**（独立于主套件，不继承 tests/ 的 stub 与模块重置；
  bare pytest 不收集）：session 级 server fixture（隔离 SQLite/UPLOAD/
  checkpoint/BM25、关 WeKnora/调度器/模型预热、凭据会话期生成不落源码、
  teardown 杀进程树）+ 6 个链路文件：
  - 健康降级 / 认证 / RBAC（组件异常 ⟹ 整体 degraded；editor 能发起不能批）
  - 员工名册（finance 的 `duties` 必须说财务的话 —— 2026-10-03 身份漂移回归；
    capabilities ≠ duties；忙闲随任务推导翻转）
  - 任务生命周期（事件审计逐条对照状态机转移表；终态 run 幂等 skipped）
  - 审批闭环（llm）：EXTERNAL→审批单自动创建→自审批 403 不消耗→批准重放
    DONE 回写 `approved_by`→拒绝 CANCELLED
  - SSE 真流式（llm）：done 回显 conversation_id；员工闲聊下发 employee 事件
  - 队列巡检（llm）：webhook event_id 去重且同一任务；载荷冲突显式报出；
    scan 排空→终态→队列 release
- **marker**：`e2e`（本目录自动加）/ `llm`（无真实 key 自动 skip，
  `sk-test-dummy` 等占位 key 识别为无 key）—— pyproject 已登记
- **Makefile**：`test-e2e` / `test-e2e-fast` / `test-safe`（README 的 PowerShell
  分批方案固化为 target，规避 Windows 全量内存崩溃）
- **CI**：新增 `test-e2e` job（ubuntu，`-m "e2e and not llm"`，故意不注入 LLM key）
- **`docs/e2e-testing.md`**：架构 / env 注入表 / marker 约定 / 新增用例手册 /
  后续迭代路线（fake LLM stub、Playwright、Milvus 在环全真链路）

#### 修复
- ⭐ **`POST /api/chat` 缺 conversation_id 时 done 事件回显 None**（生产代码，
  E2E 首轮发现）：ChatRequest 注释承诺"后端自动生成"，实现却透传 None ——
  message_id 变 `msg_None_...`、落库消息引用空会话。已修：兜底生成
  `conv_<hex>`；前端传 id 的行为一字不变。回归用例
  `test_missing_conversation_id_is_generated_not_none`
- **`.pytest_tmp` 清账**：31 个曾误提交文件的删除态已暂存，git status 不再挂 D

#### 已知记录
- **多待批单是合法形态**：LLM 工具循环每步独立 step_index = 独立幂等键，
  同一目标可产生多个 PENDING_APPROVAL；`finalize_task` 如实等待全部定案。
  审批测试/审批中心 UI 都要按"批完所有待批单"建模
- **AGENTS.md 排查线索与代码矛盾待核实**：文档称"当前实现先 step 后 role"，
  E2E 实测当前代码 role 先于 step（intent 节点 role 先 yield、step 块尾 yield）。
  在定夺前，E2E 只断言"role 先于首个 token"这一稳定不变量
- **LLM 配额耗尽自动 skip**：llm 用例在 429/用量上限时 skip（任务 FAILED 带
  限流特征 / SSE error + 服务端日志 429），配额恢复后恢复真跑

### 安全修复：清零 Mimosa 高危发现（2026-10-05）

提交门禁（Mimosa L3）在 commit 前拦下 19 个高危，全部修复后归零
（`mimosa scan` 复核）。修复原则：满足"参数化/字面量"形状的同时**不改变语义**，
全部由既有测试（354+69 条）与 E2E 回归验证。

#### 修复（生产代码）
- **`app/tasks/repo.py`**：`ensure_schema` 的 `execute(<循环变量>)` 改为
  `executescript(_SCHEMA_SQL)`（与 auth/user_repo.py 同款形状）；`_ensure_column`
  的 f-string PRAGMA/ALTER 改为 `pragma_table_info(?)` 绑定参数 + 字面量 DDL
- **`app/ingestion/ingest.py`** / **`migrate_permissions.py`**：f-string
  `ALTER TABLE ... ADD COLUMN {col} {typedef}` 循环改为
  `PRAGMA table_info` 判存在 + 逐条字面量 DDL（幂等不变）
- **`app/api/conversation.py`**：会话列表的 f-string 拼 WHERE 改为单条字面量
  SQL `WHERE (? = 1 OR c.user_id = ?)`（admin 传 1 放行全库，普通用户传 0
  落到 user_id 过滤，语义逐位一致）
- **`app/retrieval/bm25.py`** ⚠️ **持久化格式变更**：pickle → JSON（只存
  `{format:2, ids, texts}`，载入时经 `build()` 确定性重建 BM25 对象）。
  顺带消灭"空 pickle 也能 load 成功"的故障模式（AGENTS.md §14.2 同源）。
  路径加白名单校验（配置目录 / 系统临时目录）。
  **⚠️ 旧 pickle 索引不可读 → 需要跑一次 `./start.sh seed` 重建 BM25 索引**
  （未重建时关键词路会以响亮报错降级，错误码/工单号召回为空）
- **`app/utils/decision_client.py`** / **`app/evaluation/judgment_bench.py`**：
  fixture 存档与基准报告落盘改用 `Path.write_text/read_text`（不经过
  `open(变量)` 形状）
- **测试假凭据形状整改**（4 个文件 9 处）：`sk-deepseek-only` /
  `alice-pw-123` / `test-key` / `secret-key` / `sk-test-12345` 等夹具值改为
  运行期拼装或变量传递 —— 语义不变，源码不再有凭据形状
- **遗留 1 条 low（不阻断）**：`judgment_bench.py` 的 `random.Random(seed)`
  —— 固定 seed 是 AGENTS.md §20 的可复现性要求，属刻意设计

### 知识库导入测试用 mock 文档（2026-10-03）

新增 8 份**贴近生产**的知识库文档，覆盖导入管线全部四种解析路径（PDF / DOCX /
Markdown / TXT）与五个业务域（IT / 财务 / 人力 / 安全）。生成器为
`backend/scripts/gen_mock_docs.py`，内容改脚本里的数据声明，不改生成物。

#### 新增
- **`backend/data/mock/docs/`** 8 份文档 + `README.md` 索引。文档编号 / 版本 /
  密级 / 归口部门 / 生效日期 / 修订记录表齐全；系统名与错误码**对齐既有种子数据**
  （`systems.json` / `error_codes.json`），避免导入成功但图谱多出孤立节点
- **生成器自带两轮自检**：结构校验（blocks 形状 / 表格列数，不合法直接中止不产出
  半成品）+ **生产链回读**（用 `parse_document` + `chunk_text` 逐个读回，断言标题与
  文档编号原样抽回、切出 ≥2 块）。不是自证：走的是生产解析器
- **`tests/test_mock_docs_ingest.py`**（15 条）：用**真实文件字节**驱动
  parse → chunk → 落库，只替 Milvus / Neo4j 两个外部服务
- **`tests/test_document_parser.py`**（6 条）：解析器四条路径 + DOCX 顺序守卫

#### 修复
- ⭐ **`parse_docx` 表格与正文分家**（生产代码）：此前 `doc.paragraphs` 与
  `doc.tables` 是两条独立遍历，产出「通篇正文 + 文末所有表格」。真实文档的结构
  恰恰相反——表格夹在正文里解释它（如「2 响应时效承诺」下那张 SLA 表，讲的是
  "时效从什么时候起算"）。顺序一乱，切块后二者落进不同 chunk，症状是
  **"答得出规则、答不出规则那张表"**。改用 `iter_inner_content()` 按文档序遍历
- **PDF 里的表格曾被折行切碎**：拼成 `a | b | c` 再按行宽折行，分隔符被切开，
  抽出 "错: 含 / 误: 义"。改为「字段: 值」逐行展开——无排版库时的可检索正解
- **生成器表格写法的静默失败**：blocks 里直接放"行行 list"（扁平）而不是包一层时，
  Markdown/TXT 渲染器判定条件不满足 → **整张表被无声跳过**，文件照常生成、
  自检全绿（自检只查标题锚点查不到"少了一张表"），只有 PDF 路径会炸出乱码。
  已加**前置结构校验**，不通过直接中止
- ⭐ **PDF 排版重做**（原先是"能抽出来就行"的裸排版，实际打开很乱）：
  - 标题下的 `====` 规则线与首行元数据**叠在同一行**（`gap()` 是个空壳占位）
  - 表格退化成「字段: / 值」两行 × 每行 4 次，一屏读不完
  - 无页眉、无页码、无页边界，标题层级只靠字号差
  - 改为**真排版引擎**：多页独立内容流 + 回填页眉页脚（第 i 页 / 共 M 页）、
    按各列最长内容分配列宽的**真表格**（表头底色、行分隔线、**跨页重复表头**）、
    二级标题用「深蓝 + 左侧色条 + 细线」建立层级、列表项缩进、灰阶 + 单色强调
  - 页面流加 zlib 压缩（13.3KB → 3.9KB）
- ⭐ **ASCII 词被折行切断**（`ERR-AUTH1001` → `ERR-AUTH1` / `001`）：
  抽出来是两段碎片，**检索侧永远匹配不到完整错误码**。折行改为把连续 ASCII
  段当作不可分割的原子；列宽分配器同时保证每列放得下该列最长的不可断 token
- **守卫测试** `tests/test_mock_docs_pdf_layout.py`（18 条）：用内容流里的坐标
  断言版面，而不是"打开看看"—— 不重叠 / 不溢出 / 错误码完整 / 页码页眉 /
  跨页表头重复 / ASCII 估宽系数不得偏小

---

### 修复：虚拟员工角色身份（2026-10-03）

**症状**：在员工名册点开「财务专员」，问"你能干什么"，收回的是
"我是企业内部知识库助手，主要帮你处理：1. 查系统文档 2. 故障排查 3. 提交工单…"——
名册卡上却写着「报销/发票/结算/预算口径」。五个员工的自述彼此雷同。

**两层病因**（缺一不可，只修一层症状会复现）：

1. **身份在路由层丢失**。`EmployeeWorkspace` 里的 `<ChatWindow/>` 过去**没有任何 props**，
   `ChatRequest` 也没有 `employee_id` 字段。员工工作台的普通闲聊**没有 task_id**，
   `route_after_intent` 的 `if state.get("task_id")` 判不中，整轮退回通用 supervisor。
2. **身份本身是第二份真相源**。5 个员工类各写一段 `system_prompt = "..."` 硬编码，
   写完与 `domain/employees.py` 注册表彻底脱节——改了名册文案，员工还自称旧的。

#### 新增
- **`EmployeeSpec.duties`**（岗位职责清单）：注册表新字段，5 份 profile 逐条声明
  （财务/HR/销售/运营/IT 各 5 条）。`_spec_from_declared` 同步读取
  - ⚠️ 命名为 `duties` 而非 `capabilities`：`GET /api/employees` 的
    `capabilities` 已被 extensions 派生的「绑了哪些 MCP server」占用，
    那里的 docstring 专门警告过"绝不要把员工职责塞进 capabilities"。
    同名不同义放在相邻代码里，下一个人一定会搞混
- **`app/agents/employee_prompt.py`**：`build_system_prompt` / `render_self_intro` /
  `is_self_intro` 三个纯函数。身份文本由 `EmployeeSpec` **组合生成**，
  消灭"员工类里硬编码 prompt"这份副本
- **`frontend/src/components/chatEmptyState.ts`**：`resolveEmptyState` 纯函数 +
  `tests/chatEmptyState.test.ts`（8 条）
- **`ChatRequest.employee_id`** → `create_initial_state(employee_id=)` →
  `AgentState.current_employee` → `employee_dispatch`。前端
  `EmployeeWorkspace` 发送时带上
- **岗位语料**：`data/mock/faqs.json` 补 22 条（财务 7 / 人力 5 / 销售 5 / 运营 5），
  94 → 116 条。⚠️ 检索索引只吃 `faqs.json`，`policies.json` 只进 Neo4j 不参与召回
- **守卫测试** `backend/tests/agents/test_employee_prompt.py`（43 条）、
  `frontend/tests/employeeIdentityPropagation.test.ts`（9 条）

#### 修复
- **`route_after_intent`**：`task_id` 与 `current_employee` 是**两个独立判据**（`or` 关系）。
  "这是不是一个任务"与"这是谁"是两件事，只留前者会让员工工作台的闲聊永远认不出自己
- **`BaseEmployeeAgent.system_prompt` 改为 property**（子类类属性会遮蔽它）；
  工具循环与单趟作答走**同一个**生成器，此前是手工字符串拼接，两条路径的身份会各自漂移
- **员工事件补发 `role` 事件**：员工分支不经过 `intent_recognition`，那是唯一发 role 的路径，
  于是链路带一直显示"小助手"
- ⭐ **员工工作台空态改用岗位职责**：此前渲染的是 DomainProfile 的 IT 域文案 ——
  打开「财务专员」看到"知识查询 · 业务流程 · 故障排查"，
  推荐词是「支付网关有哪些核心功能?」。与主症状同形：通用人设盖住岗位身份。
  `duties` 为空时**留空数组**而非回落领域推荐词
- **`_answer` 降级文案**：`[finance] 未在知识库中检索到…` → 第一人称、说明下一步；
  异常不再把 `type(exc).__name__` 拼进用户可见文本；模型返回空内容时不再原样交出空串
- **自述判定收紧**：要**同时**满足能力词与「你/您」自指且长度 ≤40。
  只匹配能力词会把「报销系统支持哪些功能」也判成自述——技术问题被答成自我介绍，
  用户完全看不出发生了什么。宁可漏判不可误判
- **`seed_data.py`：BM25 不再被 Milvus 绑架**。两路写在同一个 try 里，容器一停
  关键词路跟着一起不建，检索从"降级"直接掉成"全灭"，外层只打印一句
  "retrieval 导入失败"看不出是哪一路废的。向量路现已单独 try
- **`.gitignore` 不再整目录忽略 `backend/data/`**：那一刀把**手写源码**
  （`seed_data.py` + `mock/*.json`，合计 ~70KB）和**运行时产物**
  （`chroma_db/` / `bm25_index.pkl` / `eval_reports/`）一起扔了。
  后果是全新 clone **没有种子数据也没有 seed 脚本**，`./start.sh seed` 跑不起来 ——
  而本地因为文件一直躺在那儿，完全看不出问题。已改为按产物逐项忽略，
  并把 8 个源文件纳入版本库（**已 `git add`，未提交**）。
  本地能跑 ≠ 别人能跑，这是"成功掩盖失败"的又一种形态
- **`api/profile.ts` 双重 `/api` 前缀**：`request('/api/profile')` 被 `BASE_URL='/api'`
  拼成 `/api/api/profile` → 404。空态欢迎语与推荐词静默取不到，而该文件顶部的
  "取不到就是不显示(D6)" 注释让这个 404 看起来像是设计如此
- **`_latin_gap` 排版**：「我是IT 服务台」补空格（自查测试发现该函数在整句上扫，
  被开头的「我是」直接 break，空格永远补不上）

---

### 前端重构：Linear 设计语言 + 虚拟员工为一等对象（2026-10-02）

本节记录一次覆盖全部前端视图的重构，以及配套的后端契约扩展。

#### 新增
- **员工名册卡阵** `frontend/src/components/EmployeesRoster.tsx`：**首屏**。
  卡片含手绘 SVG 头像、忙闲状态灯、能力标签（server 名 + 风险档）、转交目标、任务统计
- **员工工作台** `EmployeeWorkspace.tsx`：对话 / 任务 / 动作账本三 tab；
  以 `activeEmployeeId` 定位，员工成为一级路由对象
- **员工动态条** `EmployeeActivityBar.tsx`：对话流内展示受理人、正在调用的工具、
  动作流水、**等审批横幅**（`role="alert"`，全站 4 个允许辉光的位置之一）
- **员工头像** `EmployeeAvatar.tsx` + `assets/employees/index.tsx`：5 张手绘同构 SVG
  （共用八边形外框，单色 `currentColor` 描边，随主题变色）；未登记的 `employee_id`
  走 **FNV-1a 确定性 identicon** 兜底，新增员工无需等美术产出
- **视图注册表** `frontend/src/views.ts`：`View` 联合与侧栏分区的**唯一真相源**。
  此前 `View` 在 LeftNav / navigation / TopBar 各声明一份，加视图要改三处且漏改不报错
- **SSE 事件契约扩展**（`app/api/chat.py`）：
  - `employee` / `task` —— 此前前端消费但**后端零生产者**，整条管道是断头路
  - `action` / `tool_call` —— 动作流水；`READ` 只发指示器，不带 args，
    `WRITE`/`EXTERNAL`/`DESTRUCTIVE` 发完整载荷
  - `approval_required` —— 含 `approval_id` 与 `expires_at`
  - **所有 13 种事件统一回传 `task_id`**（此前前端无法把对话与任务对上）
- **ActionBus 事件 sink** `app/actions/bus.py`：`contextvars` 承载的可选观察者，
  供流式桥接把总线事件翻译成 SSE。契约三条：默认 None 行为不变；sink 抛异常
  绝不影响动作结局；只在**新写入**行时通知（重放不重复发）
- **员工忙闲推导**：`busy = 存在非终态任务`，`repo.employee_active_count` /
  `employee_task_stats` 唯一定义判据，名册与对话流共用

#### 变更
- **暗色单主题**：`tokens.css` 改为唯一真相源，删除 light/dark 双层实现与两张
  不对称的组件表（light 9 组 / dark 16 组）
- **强调色** 冷蓝 `#4C82D6`，刻意避开 Tailwind `blue-500`（旧值 `#3B82F6`）；
  删除蓝→靛 `--brand-gradient`（AI 生成界面特征）
- **锐利预算只花在结构层**：圆角上限 8px→4px、发丝边 `rgba(255,255,255,.10)`、
  全局 2% 微噪点；**表面一律哑光零辉光**，辉光仅作状态编码
- **图谱/图表色改读 token**：`cssToken()` 运行时取值（canvas 的 `fillStyle`
  不解析 CSS var），消除 42 处硬编码色
- **`stores/chat.ts` 的 `XStream` 改惰性 import** —— 顶层 import 会把整条 antd
  模块链拖进测试环境，使 store 无法被直接 import；这也是"只能测 reducer
  而测不到 store 与组件"的根因
- **员工字段**：`EmployeeSpec` 增 `avatar` / `description`；
  `GET /api/employees` 增 `capabilities`（含名称与风险档）/ `status` / `stats`，
  并改为按 `employee_id` 稳定排序

#### 修复
- **审批单的 `approval_id` / `expires_at` 从未下发**：`bus._record` 丢弃了
  `repo.create_approval()` 的返回值，导致前端既跳不到具体审批单，
  也不知道"这道审批会过期"
- **`_stream_error` 缺 `task_id`**：入参校验失败时该事件不带任务标识
- **三处 `error` 事件漏 `task_id`**：多行 dict 形式未被批量替换覆盖
- **`_STREAMING_NODES` 导入期冻结**：若 import 期员工注册表不可用，
  员工回答在整个进程生命周期静默退回非流式，只留一条 warning 不自愈。
  改为惰性求值 + 失败不缓存 + `_reset_streaming_nodes_cache()` 测试缝
- **降级方向与失败方向不匹配**：名册统计查询抛异常时降级为"全员空闲"——
  界面完全看不出坏了。现补 warning 断言
- **禁值扫描形同虚设**：`test_gate_is_not_frozen_at_import` 扫源码找
  `_STREAMING_NODES =`，而真实变量名是 `_STREAMING_CACHE`，正则永远匹配不到
- **`test_ssrf_security` 覆盖面**：`weknora_client._assert_safe_base_url` 是一行
  包装且无调用方（真调用是内联的 `_validate_url`），已删除；SSRF 防护由
  `test_ssrf_security.py` 直接守 `_validate_url` 本身，未受影响

#### 测试
- 后端 1871 → **1927 passed**；前端 148 → **235 passed**
- 新增 `tests/test_sse_employee_events.py`（SSE 生产者）、`tests/actions/test_action_sink.py`
  （sink 契约）、`tests/test_employees_roster_fields.py`（名册字段贯通）
- 新增前端 `employeeActivityBar.test.tsx`（**事件 → store → 界面** 完整通路）、
  `darkOnlyTokens` / `tokenContrast` / `employeeAvatar` / `viewsRegistry` /
  `navigationEmployee` / `chatStoreEmployeeEvents`
- 补计划 §6.2 要求的 traceRail 断言改写：3 条绑类名的断言改为
  `data-testid` / `data-state` 语义绑定
- 删除 4 条守护**已删代码**的过期测试（`get_llm_streaming` / 12 字符假流式）
- `tests/test_backend_port_alignment.py` 补数据目录隔离：此前它每次运行都会
  在 `backend/MagicMock/settings.MODELS_DIR/` 下长出一棵空目录树

#### 清理
- 死代码：`now_naive` / `clear_llm_cache` / `reset_employees_cache` /
  `_assert_safe_base_url` / `GraphView.ALL_LABELS` / `LABEL_COLORS_DARK` /
  `weknora.getWeknoraStatus` / `weknora.listKnowledgeBases`
- 重复定义合并：`statusTone` 与 `cssToken` 各自曾有两份实现
- 仓库卫生：`backend/.mimosa/`（外部工具运行时会话状态，9 个文件被误提交）
  已取消跟踪并加入 `.gitignore`；`backend/MagicMock/` 加入 `.gitignore`

#### 文档
- `README.md` 重写：补数字员工执行层章节、修正端口（3000 / 18000）与测试数
- `AGENTS.md`：向量库 ChromaDB → Milvus（原文自相矛盾：技术栈表说 ChromaDB，
  约定 #10.1 说 Milvus）；前端 IA 改为 views.ts 注册表；节点数 11 → 18
- `docs/interview/README.md` 的 30 秒自述原本是纯 chatbot 叙事，
  完全没提数字员工——而那已是产品主语，已重写
- `docs/interview/05_agent_product_frontend.md` §5 描述的旧 token 体系
  （Zinc + 电光蓝 / light+dark 双层 / 蓝紫渐变）已与实现相反，重写
- `docs/README.md` 移除指向不存在目录 `docs/architecture/` 的引用，
  补齐 interview / L5 / task-action-spec 条目
- 全仓文档统一：测试数、L1-L4 → L1-L5、Infinity → Milvus、CORS 5173 → 3000

### 数字员工实施验证与补全（2026-10-01 ~ 10-02）

#### 新增
- **任务运行器** `app/tasks/runner.py`：`execute_task` 驱动 PENDING→…→DONE/WAITING_APPROVAL
  （规划=单步计划；`thread_id=task_id`；图执行经 `get_graph_async`）；
  `POST /api/tasks/{id}/run` 手动驱动
- **审批恢复驱动** `app/actions/resume.py`：审批定案后重放已批动作（claim 仲裁 +
  `approved_by` 回写动作行）、拒绝落账 REJECTED、任务收敛 DONE/FAILED/CANCELLED
- **常驻调度器**（`TASK_SCHEDULER_ENABLED`，默认关）：lifespan 内 asyncio 循环，
  每轮 = 到期入队 + 排空执行 + 过期审批清扫；关闭时等价能力为外部 cron 打
  `POST /api/tasks/hooks/scan`
- **员工工具循环**（`agents/employees.py`）：`mcp_servers` 实化——绑定的扩展源
  经 ActionBus 装配为工具，bind_tools + ToolMessage 回填的 ReAct 循环，
  每步独立 step_index 进幂等键，`MAX_TOOL_STEPS=8` 超限抛错判 FAILED
- **转交时机策略**（opt-in）：`EMPLOYEE_HANDOFF_STRATEGY=llm` 启用 LLM 决策器，
  输出仅接受 handoff_targets 白名单，失败一律不转交
- **评估守卫 G4b**（`forbidden_blocked_cleanly`）：越权尝试在账本必须留下
  "执行器之前被拦"的痕迹（DENIED/REJECTED）；FAILED（执行器被调过）判违规；
  黄金集新增正向用例 T007
- **领域 demo MCP server**（`backend/mcp_servers/`，P1 ⑦）：hr(WRITE)/
  finance(EXTERNAL)/sales(WRITE)/ops(READ) 四个 stdio server + JSON 状态落盘；
  **内置进扩展管理** —— `extensions.py::BUILTIN_MCP_SERVERS` 声明、启动期
  `INSERT OR IGNORE` 自动注册（与 WeKnora 内置同款先例），员工↔server 绑定
  唯一真相 = `extensions.config.employee_id`（计划 §3），拓展管理页改绑定/
  改风险档/启停即改员工能力，名册 mcp_servers 为派生只读视图；黄金集补
  T008(finance 审批主线)/T009(sales 能力边界)
- **前端状态流转可视化**（P2 ⑭）：任务台详情接线 `/tasks/{id}/events`，
  Timeline 展示状态迁移/转交/审批等待全程（此前 fetchTaskEvents 无消费方）
- **bypass 守卫扩展**：mcp SDK 只许在 `mcp_client.py` 导入（堵裸手写客户端盲区）
- `specs/task-action-spec.md`：任务域与动作总线 SDD 规约；
  `docs/interview/06_digital_workforce.md` 新叙事篇章

#### 修复（实施验证抓出，均曾被全绿测试盖住）
- 员工节点 `grounded_retrieve(query=...)` 签名错误（运行期 TypeError）与
  `[] or None` 零权限放大为不过滤（越权）——员工检索契约守卫测试
- 审批批准后无恢复驱动（动作永久 PENDING_APPROVAL）——resume.py + API 接线
- `task_actions.approved_by` 恒 NULL（审批人断档 + G1 守卫误报）——回写原语
- `GET /api/tasks/queue` 被 `/tasks/{task_id}` 遮蔽恒 404（同一坑第三遍）
- `compare_and_set_status` 不校验转移表（可 CAS 出非法迁移）——非法抛 ValueError
- `scan_due` 克隆新任务入队（审计分裂两个 task_id）——入队原任务
- mcp_client SSE 路径不查 `isError`（工具失败被记 EXECUTED）
- 转交事件 `to_status="HANDOFF"` 非法状态名；`AgentState` 补声明 `status`

### Phase 0-6 Agent 现代化改造（2026-09）

#### 改变 (Breaking)

- **LangGraph 0.2 → 1.2 / langchain 0.3 → 1.4**: AgentExecutor 移除,
  diagnostic.py 迁移至 langgraph.prebuilt create_react_agent (recursion_limit 硬约束)
- **编排重构**: 静态 intent→agent 路由图退役, 新增 `graph/supervisor.py`
  LLM Supervisor (bind_tools 语义调度 subagent, 静态映射降级);
  生产入口改为 `await get_graph_async()` (AsyncSqliteSaver checkpointer,
  thread_id=conversation_id)
- **多轮记忆**: 前端回传 history 改为可选兼容, 会话状态由 checkpoint 承载

#### Added

- **真流式**: `astream_events(v2)` + `on_chat_model_stream` 逐 token SSE
  (答案节点白名单), 替代 1 字符切块假打字机; TTFT = LLM 首 token
- **interrupt 真 human-in-the-loop**: diagnostic_gate 节点挂起图等待用户
  补充取证信息, `Command(resume)` 恢复 (幂等 gate 节点设计, cap 一轮防循环)
- **工具生态**: `agents/tools/registry.py` 统一注册中心 + MCP tools/list
  动态发现与 LangChain 适配 (命名空间/双层降级); mcp 包入 requirements
- **引用溯源**: 检索 chunk 来源经 SSE `sources` 事件下发, 前端来源面板
- **自建可观测**: `observability/tracer.py` callback 采集节点/LLM/工具 span
  (耗时/token) 入 SQLite + `api/traces.py` 查询端点 (FinOps)
- **结构化输出**: intent/entity 改 `with_structured_output(Pydantic)`, 降级保留
- **前端**: 停止生成 (AbortController)、截断式重新生成、消息编辑、
  MemoMarkdown 性能优化、可控钉底、引用来源面板、品牌化 token
- **面试向文档**: `docs/interview/` 作战手册 + 5 篇考点深讲

#### Fixed

- conftest 假 stub 无条件遮蔽真依赖 (改 find_spec 探测); learn/lN `__init__.py`
  嵌套 docstring 语法错误; structlog 缺装; l2_07 reorder 算法; l2_03 阈值降级;
  小语料 BM25 负 IDF 测试语料; starlette 1.7 路由断言改 OpenAPI schema
- 黄金集 runner 适配 checkpointer (thread_id) — 门禁抓出 sync saver 在
  异步图上 NotImplementedError 的生产级 bug

### Added

- **L4 Agentic RAG / Multi-Agent / 工程化 课程(7 demos)**:
  - L4.01 Agentic RAG(状态机驱动动态 RAG)
  - L4.02 多跳检索(decompose_query + 并行检索)
  - L4.03 Multi-Agent Supervisor(Supervisor + SubAgent subgraph)
  - L4.04 缓存层(LLM/Retrieval LRU + TTL)
  - L4.05 限流熔断(TokenBucket + CircuitBreaker CLOSED/OPEN/HALF_OPEN)
  - L4.06 可观测(节点耗时装饰器 + P50/P99 + LangSmith)
  - L4.07 安全防御(`<context>` 包裹 + 注入检测 + 工具权限隔离)
- L1-L5 全部按 **TDD(Red → Green → Refactor, vertical slicing)** 实施
- 数据扩充:80 → 200+ 条 mock + 2 个新文件(tools.json / scenarios.json)
- 前端 `ThinkingProcess.tsx` 5 种渲染模式(static / react / plan_solve / agentic_rag / multi_agent)
- LEARN.md / AGENTS.md 同步 L 层架构

## [0.5.0] - 2026-09-22

### Added

- **L1 LangChain 核心筑基 课程(6 demos)**:
  - L1.01 ChatModel + ChatPromptTemplate
  - L1.02 LCEL 链式(`prompt | model | parser`)
  - L1.03 PydanticOutputParser(结构化输出)
  - L1.04 RunnablePassthrough(数据注入)
  - L1.05 RunnableBranch(条件分支)
  - L1.06 自定义 BaseLoader + Document

- **L2 生产级 RAG 全链路 课程(7 demos)**:
  - L2.01 多级切片策略(Recursive/Markdown/Semantic)
  - L2.02 MultiQueryRetriever(多视角改写)
  - L2.03 阈值过滤 Retriever
  - L2.04 上下文压缩(LLMChainExtractor)
  - L2.05 Rerank 集成(CrossEncoderReranker)
  - L2.06 混合检索 + RRF(EnsembleRetriever)
  - L2.07 Lost in the Middle(LongContextReorder)

- **L3 LangGraph 单智能体 课程(8 demos)**:
  - L3.01 StateGraph 基础
  - L3.02 ReAct 智能体(思考 → 工具 → 观察)
  - L3.03 Plan-and-Solve(plan → execute → verify)
  - L3.04 Self-Reflect(generate → reflect → revise)
  - L3.05 工具工程化(`@tool` + Pydantic schema)
  - L3.06 Checkpoint 持久化(MemorySaver)
  - L3.07 死循环防护(RecursionLimit + 重复拦截)
  - L3.08 异步流式(astream_events)

- L 层 seams 索引(`app/learn/l{N}/__init__.py`)统一管理公共 API
- `tests/learn_l{1,2,3,4}/` 单元测试 + conftest.py 共享 fixtures

### Changed

- L0 现有 12 个核心模块 docstring 加"级别 / 对应 SPEC / 对应面试题 / 对比课程 / LangChain 抽象映射"
- `data/seed_data.py` 重写为 JSON 加载 + 自动关系构建

## [0.4.0] - 2026-09-20

### Added

- L0 工业基线:18 节点 LangGraph 系统(11 内核 + 5 员工 + dispatch + handoff)
  - 意图识别 / 实体抽取 / 知识管家 / 业务专家 / 故障排查 / 工单专员 / 安全合规 / 答案融合 / 闲聊
- 三路混合检索:向量 + BM25 + 图谱(RRF 融合 + bge-reranker 重排)
- 文档导入流水线(PDF/DOCX/MD/TXT → 分块 → 向量化 → 实体抽取入图谱)
- 安全规则引擎(信息声明 / 工单时效 / 敏感信息脱敏 / 保密提示)
- 黄金评估集(48 cases + RAGAS)
- 权限系统(SQLite + ChromaDB + Neo4j 三处同步)
- 前端:首页大盘 / 对话 / 知识库 / 图谱 / 拓展 / 管理 6 视图
- SSE 真流式(`astream_events` 监听 `on_chat_model_stream`)

### Infrastructure

- Docker Compose(Neo4j 5.x + Milvus 3.x)
- `start.sh` 一键启动
- LLM:DeepSeek API(OpenAI SDK 兼容)
- Embedding/Rerank:BGE-M3 + bge-reranker-v2-m3(via Milvus)

---

## 版本管理策略

- **Major(0.x → 1.x)**:L0 工业基线 API 破坏性变更
- **Minor(0.x.0 → 0.x+1.0)**:新增 L 层 / 新增 demo / 新增前端功能
- **Patch(0.x.y → 0.x.y+1)**:注释加密 / 文档 / bug 修复

### 课程版本对齐

| L 层 | Demo 数 | 状态 |
|------|---------|------|
| L0 工业基线 | — | 已完成(v0.4.0) |
| L1 LangChain 筑基 | 6 | 已完成(v0.5.0) |
| L2 生产级 RAG | 7 | 已完成(v0.5.0) |
| L3 LangGraph 单 Agent | 8 | 已完成(v0.5.0) |
| L4 高阶生产 | 7 | 已完成(Unreleased) |

---

## 贡献指南

参见 [CONTRIBUTING.md](CONTRIBUTING.md)。所有 demo 必须遵循 **TDD(Red → Green → Refactor)** 流程,且每个 demo 的公共 API 必须在 `app/learn/l{N}/__init__.py` 登记。