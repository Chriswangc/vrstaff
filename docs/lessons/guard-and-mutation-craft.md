# 守卫与变异工艺判据（沉淀）

> ⚠️ **这份文件是「判据与工艺」的沉淀，不是当前架构的说明书。**
> 条目大多是 2026-10 批次里踩出来的坑，每条都对应一次真实缺陷。
> 条目里若引用 v1 组件（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora），
> 会在条目下方标 ⚠️：**原则仍成立，示例路径已随切片 1–3 删除**。
> 当前架构看 `docs/architecture.md`；接手指南看 `AGENTS.md`。

## ⭐ 跑变异脚本前后的工作区纪律（2026-10-23，批次 7 收尾）

`backend/scripts/dev/verify_e2e_catches_regressions.py` 会**临时改写产品文件**再还原 ⇒
跑它的时候工作区**本来就不是干净的**，期间 `git status` 看到产品文件被改是**预期的**，
不是"有人在改代码"。

- **跑前**留底（放 TEMP，**别污染仓库**）：
  ```powershell
  git status --porcelain -uno | Out-File $env:TEMP\vrstaff_inflight.txt
  git diff > $env:TEMP\vrstaff_pre_mutation.patch
  ```
- **跑期间**不要改任何仓库文件。脚本按「当前字节 == 我刚写下的变异态」判定
  **是不是自己的残留** ⇒ 并发的改动会被判成**别人的改动** ⇒ 它**只报告、不动它**
  （实测：我在跑的过程中改过脚本本身，它每次都报
  `[verify] ℹ️ 以下文件在运行期间被改过（不是我改的, 不动它们）: ...` 且**没动我的改动**
  —— 这个"区分我的残留 / 别人的改动"的机制是真的在工作）。
- **还原必须带具体文件路径**：`git checkout -- backend/app/api/chat.py`。
  ⚠️ **绝不用** `git checkout .` / `git restore .` / 不带路径的 `git checkout --` ——
  那会把**自己在途的改动**一起冲掉（实测踩过）。
- ⚠️ **强杀 ⇒ 残留必然发生**：Windows 上 `task_stop` / TerminateProcess 是**硬杀** ⇒
  Python 的 `finally` 不执行 ⇒ 被变异的源码**留在工作区**。
  ⇒ 要停就软停（Ctrl+C → KeyboardInterrupt）；已经硬杀了就按上面的"带路径还原"收尾。
- **跑完**独立复核（**不要只信脚本自己那行"已还原"**）：
  `git status --porcelain` 应只剩你自己的在途文件；
  再全仓扫一遍「# 变异」标记，确认产品文件里一处都不剩
  （注册表本身在脚本里，会有上百处命中 —— 那是**清单**，不是残留）。
- ⚠️⚠️ **别拿"探针/临时副本"的输出当生产事实**（2026-10-23 实测踩到）：
  探针会把注册表**截断成几条**（只为触发某个分支）⇒ 它的
  「以下守卫尚未进变异清单」会列出**几十个**看起来没登记的守卫 ——
  那是**截断的产物**，不是生产缺口。
  ⇒ 真实清单只能从**完整注册表** + **完整跑一轮**的输出读：
    `grep -n '尚未进变异清单' <完整那一轮的日志>`（**没有这一段** = 零个未登记）。
  ⇒ 泛化版：**凡是"某东西缺失/未登记"这类结论，先问"我这个数字来自哪一份产物"** ——
    探针、截断输出、抽样、旧报告，都是**代理物**；代理物能证明"存在一个缺口"，
    但**不能**证明"现在还有缺口"。
- ⭐ **扫描器"只认某类 AST 节点"⇒ 结构一改就静默漏报，而它自己报绿**（2026-10-23 实测，两边各踩一次）：
  结论段从内联 `print(...)` 抽成纯函数 `lines.append(...)` ⇒ 只扫 `print` 的分析器**漏了 3 行**，
  而它自己的结论仍是「✅ 无漏抓」⇒ **漏报的工具会自己报绿**（比报红更危险：结论看着像"核过了"）。
  ⇒ 三条纪律：
  ① **扫描形态要列全**（`print` / `append` / `extend`；`extend` 的生成器要**逐元素**渲染）；
  ② **报告它扫了多少个节点**（数量本身就是"还活着"的信号）；
  ③ **判据用被检查器自己的定义域**（闸门 = "以 `[verify] ℹ️ ` 开头且含『跳过』"）——
     我曾把结论那句 **⚠️** 前缀的行也判进去 ⇒ **守卫自己红了**（判据过宽，不是产物错）。
  ⇒ 同族三条：**抽取失败不许回退成空集**（空集喂给覆盖度检查 ⇒ 报出成片**假缺口**，
    本仓的指纹是"恰好 50 条"）；**「没有产物」≠「产物里没有」**（`hits=${hits:-0}` 是 **fail-open**）；
    **分类要用 AST 名字集合**（渲染文本会把**实参**抹掉 ⇒ 按子串判会把预检行判错）。
  ⇒ **工具翻车时先怀疑工具**：同一天翻了三次车（dedent 破坏相对缩进 / 按措辞分类漏了作用域 /
    判据过宽）⇒ **三次都是工具错，没有一次是产物错**。
- ⭐ **改了脚本就要在最终字节上重跑**：结论段/口径的改动不改变变异本身，
  但"实跑结果属于哪个字节"这件事只能靠重跑确立 —— 别让交付证据与提交字节错位。
  核对办法：`git cat-file blob HEAD:<脚本>` 的字节与实跑时的文件哈希应**逐字节相同**。
- ⭐⭐ **跑之前和跑之后，各记一次工作区状态**（2026-10-23 办公室会话 ⑦ 落地）：
  一轮实跑的数能不能被引用，取决于「跑的那段时间里，工作区有没有被别人动过」。
  ⇒ 跑前跑后各记一次 `git status --porcelain` **加上**每个在途文件的 mtime；
  ⇒ 两份**不一致** ⇒ 这一轮是**混版本**的 ⇒ 数一律作废
  （与上面「跑在 A、提交是 B」是同一族事故）。
  ⚠️ 实测代价：办公室会话有一轮 2868 就是这么废掉的 —— 跑窗口撞上了对方 6 个文件
  的落盘时间，**症状只是数字对不上，没有任何报错**。
  ⇒ 更稳的做法（本批 7-P 用的）：**实跑放在隔离副本（worktree）里** ⇒
  副本的 `git status --porcelain` 在跑的过程中只会显示「**正在飞行中的变异**」
  与探针文件 ⇒ **跑完应当回到干净** ⇒ 数字绑定的就是那个提交态。
- ⭐ **改共享脚本前先想清楚"谁依赖它一字节未变"**：本轮改脚本 ⇒ 依赖那条前提的
  "128/128 可移植"结论**作废** ⇒ 要在**新字节**上重建，并给出新的 **blob 哈希**作为基线
  （比"一字节未变"这句话可靠得多）。
- ⭐ **注释里的数字要么可执行、要么别写**（2026-10-23，办公室会话 ⑥ 落地）：
  ci.yml 里曾写着「当前 HEAD: 命中 8 行, 全部是行为作用域」—— 这个数字**没人验过**，
  却成了下一个人拿它当依据的东西（此前「每条 1.42 分钟」是同一个坑）。
  ⇒ 现在它**由代码算出**：`tests/test_mutation_conclusion_guard.py::test_gate_hit_count_is_derived_not_hardcoded`
  用 AST 渲染脚本里**全部**输出行（`print` / `lines.append` / `lines.extend` 三种形态），
  逐条套 **ci.yml 里抽出来的**闸门模式，按**引用的变量名 + 循环归属**分类，
  断言「闸门命中的集合 == 行为作用域的跳过集合」⇒ 命中数**由代码算出**并在守卫输出里打印。
  ⚠️ **分类要用 AST 名字集合，不能用"渲染文本里有没有这个子串"** ——
  渲染会把**实参抹掉**（`", ".join(_missing_behavior_targets)` → `{', '.join(...)}`）
  ⇒ 按子串分类会把预检行判成 OTHER ⇒ 计数 8 vs 7 对不上（我第一版就错在这儿）。
- ⭐⭐ **文档里写「用某条规则实现」时，那条规则可能早被更好的机制取代了**
  ⇒ 文档写**机制**（为什么这样就对），别写**规则名**（会随重构失效）。
  ⚠️ 实测（2026-10-23，办公室会话）：SPEC 里写「窄屏用
  `.office-desk-row-* { transform: none }`」⇒ 而真实机制早已换成
  「≤1200px 起排盒子用 `display: contents`（**不生成盒子**）」
  ⇒ 那条规则**早已不存在** ⇒ 挂在它身上的 `transform: scale` **无处施加**
  （缩放实际已失效：实测 760px 档 9 个工位**等宽**、无逐排差异）
  ⇒ 文档仍在指挥一个**没人执行**的机制。
  同族：响应式表格里「内容宽」若是**公式推的**（视口 − 侧栏 − 内边距），
  与浏览器**实测**差 **42px**（页面还有一层额外留白）⇒ 改成记**实测值**。
  ⇒ 判据：**规约里每个「实现方式」的说法，都要能回答「它现在还在执行吗？」**
  —— 答不上 ⇒ 写的是**机制**还是**规则名**，自己分不清 ⇒ 改成写机制。
  ⚠️ **改 ci.yml 那道闸门要把步骤原文抽出来本地实测**（本机 **Git Bash 可用**：
  `C:\Program Files\Git\bin\bash.exe`），别只改注释 ——
  实测揪出「日志含中文 ⇒ C locale 下 grep 判二进制 ⇒ 只打印 `Binary file matches`
  而**不列出命中行**」（这一步的原意就是逐条列出）⇒ 两处 grep 都要加 `-a`。
  ⚠️ 门禁读产物时：**「没有产物」≠「产物里没有」** ⇒ `hits=${hits:-0}` 这类兜底是
  **fail-open**（没产物时反而放行）⇒ 计数**之前**先 `test -f <产物> || exit 1`。
  ⚠️ **从 ci.yml 抽模式的消费者：必须同时认 `PATTERN=` 赋值与内联字面量两种形态** ——
  模式**搬了家**（内联字面量 → 变量）⇒ 所有"抽模式"的消费者**一起断**，
  而这种断法是**静默**的（抽不到 ≠ 报错）⇒ 判据：**模式的位置一改，先问"谁在抽它"**。
  （守卫侧已改成「两种形态都认 + 断言 ci.yml 里**只有一种**写法」。）
- ⭐⚠️ **并发跑同一个脚本 ⇒ 日志路径必须唯一**（2026-10-23 实测踩到）：
  `backend/scripts/dev/run_tests_safe.ps1` 原先把日志写在**固定路径**
  `$env:TEMP\vrstaff_testsafe.txt` ⇒ **两个会话并发跑**（本机另一个会话也在跑全量回归）
  ⇒ 写同一个文件，而且启动时的 `Remove-Item` 还会**删掉对方正在写的日志**
  ⇒ **两边的"通过数"会互相串味**。
  ⇒ 实测我因此把**另一次跑**的汇总行当成了自己的 ⇒ 差点得出「少了一条用例」的假结论
  （真相：两棵树的**收集数完全相同**，那 1 条是对方的树少一个用例 + 日志串味）。
  ⇒ 修法：日志名带**时间戳(毫秒) + PID** ⇒ 每次运行唯一，并在输出里打印 `LOG: <路径>`。
  ⇒ **通则**：任何"跑完看日志"的脚本，**日志路径要么唯一、要么写进结果** ——
  否则你读到的那份日志**可能不是这一次跑的**。
- ⭐⚠️ **Windows PowerShell 5.1 读**无 BOM** 的 .ps1 ⇒ 按 ANSI 代码页解码**
  ⇒ **中文注释会把换行吃掉** ⇒ **紧跟其后的那一行不执行，而且完全不报错**
  （rc=0、stderr 空）—— 2026-10-23 实测踩到：
  `backend/scripts/dev/run_tests_safe.ps1` 里 `$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')`
  整行没执行 ⇒ 日志路径的时间戳是**空的**（`vrstaff_testsafe--<PID>.txt`），
  连带"日志路径唯一"那一条改动**等于没生效**（路径仍然只是 PID 唯一）。
  ⇒ **真实字节上的对照**（守卫里有同样的探针）：
  有 BOM ⇒ `STAMP=[20261023-134148-314]`；无 BOM ⇒ `STAMP=[]`。
  ⇒ **约定**：`.bat`/`.cmd` **纯 ASCII 且无 BOM**（cmd.exe 按 OEM 代码页读，
  且 BOM 会被当成第一条命令的一部分）；`.ps1` **纯 ASCII 无 BOM** 或
  **UTF-8 BOM** 二选一 —— 含非 ASCII 的 .ps1 **必须**带 BOM。
  ⇒ 这条约定此前只是本文件第 66 行的一句**注释** ⇒ 现已变成**会红的守卫**：
  `backend/tests/test_script_encoding_guard.py`（静态层 + **扫描范围自证** +
  行为层「真实脚本 stamp 行确实执行了」，并带**反向敏感性自检**：
  去掉 BOM 后 stamp 必须为空，否则说明探针失去分辨力）。
  ⇒ **通则**：**Windows 上的脚本文件，编码不是"风格"而是"能不能跑"** ——
  「无 BOM 的 UTF-8」在 Linux/macOS 上没问题，在 PS 5.1 上是**静默失效**。
  ⚠️ `start.bat` 必须保持纯 ASCII 这条规定**有守卫兜着**（新增中文注释即变红）。

### 2. seed_data.py 关系字符串精确匹配

`create_relations` 中的 FAQ 名称必须与 `faqs.json` 的 `question` 字段**完全一致**（Neo4j 用 name 属性做 MERGE 关联）。修改 FAQ 时同步检查 seed_data.py。

### 3. Neo4j 驱动是进程级单例；嵌入/重排模型进程内懒加载
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`kg/queries.py` 的 `get_neo4j_driver()` 返回全局单例。检索路径（`graph_rag.py`、`entity_linker.py`）中**不可** `close()` 驱动。嵌入/重排模型（`utils/embedding_client.py`）用 `@lru_cache` 做**进程内**单例（~2GB，懒加载），不是 HTTP 调用 —— Infinity 容器早已从 `docker-compose.yml` 移除。`graph_rag.py` 中五路检索（向量/BM25/WeKnora/图谱/扩展源）任一路径失败均优雅降级，不影响其余路径，但**降级必须报出故障**（见约定 #14）。

### 4. 安全层是纯规则引擎
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`agents/safety.py` 不调用 LLM，4 条规则全部确定性：
1. 信息声明（所有业务回答："以最新技术文档和系统实际配置为准"）
2. 工单时效提示（claim 意图：P1 紧急 4h / P2 优先 8h / 标准 2 工作日）
3. 敏感信息脱敏（手机号/身份证/银行卡正则）
4. 保密提示（关键词触发：内部系统/架构设计/部署拓扑/IP地址/数据库配置/密钥/生产环境/内网）
5. 转人工（连续未解决 ≥3 轮，或上游回答含"联系运维/无法解决/未找到"等关键词）

⚠️ **第 5 条的关键词只能在"上游原始回答"里匹配，不能匹配本层改写后的文本**：
信息声明里含"如有疑问，请联系运维"，而"联系运维"正是转人工关键词 → **每次追加免责声明都会自我触发转人工**，于是正常答案也显示"已为您转交…"，用户完全看不懂为什么。`safety.py` 保留 `upstream_answer` 快照专供此判定。

### 4.1 转人工必须有独立事件，不能只靠 role
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`safety` 触发的转人工与 `intent=transfer` 是**两回事**：前者 intent 仍是 knowledge/business，只是答案被判高风险/未解决。只靠 role 变化会出现「角色显示知识管家、正文却说已转交」的错位，且前端无从播转交动画。

约定：后端在 `safety_compliance` 步骤下发 `{"type":"transfer", to_agent, from_role, reason, hotline, hours}`，并**把 role 切到"接线员"**；转交文案必须含**可执行的下一步**（热线 / 工单入口 / 响应时限），只说"请联系 IT 服务台"等于把对话断在半路。受理组按 intent 分流（troubleshoot→技术支持 / claim→工单中心），统一转 IT 服务台会让用户"转了还是找不到人"。

### 5. 注释规范

每个 Python 模块顶部用中文 docstring 说明"为什么这样设计"（设计思路 1/2/3），便于学习 Agent 开发全链路。

### 6. 文档导入幂等（同名先删）

`ingestion/ingest.py` 的 `ingest_document` 检测到同名文档时自动先执行删除清理链再重新导入，重复上传无需手动删旧。图谱写入时 Document 节点用 MENTIONS 关系指向实体；实体按 name+label MERGE 融合（与种子数据同名实体自动合并为同一节点，不重复建）。

### 7. 删除文档清理链四处全清

`ingestion/ingest.py` 的 `delete_document` 依次清理：向量库 documents 集合全部分块（where doc_id，经 `chroma_store.py` 适配器打到 Milvus）→ Neo4j 实体来源（`kg/entity_provenance.detach_document_from_entities`：把这份文档从实体的 `source_doc_ids` 里摘掉；**导入建出**且再无来源的实体连同关系一并删除；与种子同名合并的节点只摘来源、节点保留）→ Neo4j Document 节点（DETACH DELETE，连带 MENTIONS 边）→ SQLite documents 表行 → BM25 索引重建（faqs + documents 双集合；任一集合读失败即中止并保留旧索引）。新增文档相关存储时必须同步扩展此清理链。

⭐ 2026-12-05 修订：此前写的是「已抽取的实体节点保留在图谱」。但实体描述是从**文档内容**里提炼的——文档删了实体还在，就不再受任何文档的权限约束。现在按**出身**分流（`ingest_created` 标记，见 8.0 之后的「实体来源」）。文档抽取的**关系**仍无来源记录，删除文档时不删关系（只泄露结构，不带正文）。

### 8. 权限字段三处同步（⭐ 新增）

文档的权限元数据（`author_id`, `team_id`, `is_public`, `status`, `read_deny_user`, `security_level`）必须同步写入三处存储：

- **SQLite `documents` 表** —— 元数据主表，权限字段是定义层
- **向量库 chunk metadata** —— 每块向量都带权限标签（除 `read_deny_user` 因 Milvus 动态字段不存数组，业务层用 permitted_doc_ids 替代）
- **Neo4j Document 节点属性** —— 图谱节点同步写入

任何权限字段变更（PUT `/api/documents/{id}/permissions`）必须同步三处，缺失任一存储会导致权限绕过漏洞——LLM 仍可能从向量库或图谱召回无权数据送入 prompt。

⭐ 2026-12-05 修订（评审修复）：PUT 此前**只写 SQLite**。现在写完 SQLite 后调 `ingest.sync_document_permission_stores` 同步 Neo4j Document 节点（图谱页/抽屉的黑名单判定读它），失败不回滚但响应里 `neo4j_synced=false` 如实下发。**向量库 chunk metadata 的变更同步仍未实现**：当前没有任何读取方消费分块上的权限标签（检索权限全部由 SQLite → permitted_doc_ids 决定），旧值不会放宽访问；Milvus 的 upsert 语义未经真实验证，盲写风险更大——列为后续项，做之前必须先在真实 Milvus 上验证。

Entity 节点通过 `source_doc_ids` + `ingest_created` 引用文档权限，运行时动态计算，权限字段变更不需要改实体属性（实体的可见性只取决于「哪些文档可见」）。

#### 8.0 「三处同步」的**读侧**只有一个实现（⭐ 2026-09-30）

上表说的是**写侧**（改权限字段要落三处）。读侧同样只有一个真相源：
`permissions/row_adapter.py` 的 `to_checkable_doc(row)`，把 `documents` 表的行
投影成 `checker` 唯一接受的「可判定文档」。

⚠️ **承重的是列名重命名**：`checker` 读 `status`，DB 列叫 `doc_status`。
这层翻译曾在 5 个 API 调用点逐字手写（`chat.py` / `graph.py` / `documents.py`×3），
漏改任一处的后果是 `status` 静默取默认 `"published"` → **草稿对所有人可见**。
复制粘贴时代价为零，漏改时代价是越权，所以要防的是"别再写第五遍"：
`tests/test_document_projection.py` 用 AST 扫 `app/api/**`，
任何同时含 `status` + `security_level` 的 dict 字面量即失败。

⚠️ **禁的是形状不是标识符**：`PermissionsUpdate.doc_status` 是权限更新接口的
**请求字段**，合法存在；按标识符拦会直接打断权限更新。

⚠️ **`read_deny_user` 是黑名单**，读取侧解析失败返回 `[]` 等于"不拦任何人" ——
失败方向在宽松那一侧。读取侧实现（`row_adapter.parse_id_list`）严格且记 warning；
写入侧（`ingest.py::_parse_id_list`）保留逗号分隔容错。**这个不对称是对的**，
合成一份反而把写入的容错带进权限判定。

投影的输出**不参与 API 响应构造**（响应体从原始行取，前端仍读 `doc_status`），
所以改列名不用连带动前端。详见 ADR-0003。

### 8.1 `permitted_doc_ids` 的三态语义（⭐ 2026-09-29 首次修复 / 2026-09-30 收紧为必填）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`hybrid_retrieve(permitted_doc_ids=...)` 是**三态**，`None` 不是"没传"而是"显式不过滤"：

| 入参 | 含义 | 行为 | 谁在传 |
|---|---|---|---|
| `None` | 无权限上下文的内部调用，显式信任 | 不过滤 | 仅评估 runner 等确实没有用户上下文的调用 |
| `[]` | 用户对所有文档都无权 | 过滤掉全部用户文档 | chat 链路（用户无权限时） |
| `[d1,d2]` | 白名单 | 只放行这些 | chat 链路（用户有权限时） |

⚠️ **绝不写 `state.get("permitted_doc_ids") or None`**（4 个业务 Agent 曾全犯）：
`[]` 是 falsy → 被改写成 `None` → 不过滤。后果方向与直觉相反 ——
**零权限用户拿到全量语料**，且不报错、不告警（权限过滤"没生效"表现为答案质量变高）。

**不存在 admin 旁路**：管理员走"集合里包含全部 doc_id"这条 `[..]` 路径。
`graph/state.py` 的 state 恒为 `list`，`None` 态到不了 chat 链路。

#### 8.1.1 参数**已改为 keyword-only 必填**（2026-09-30）⚠️ 与旧文档矛盾处以此为准

`permitted_doc_ids` 之前有缺省值 `None`，而 `None` 恰是**宽松**的那一态 ——
于是"忘了传"和"显式要全量"在代码里长得**完全一样**。后果已经发生过一次：
`diagnostic_tools.search_kb_tool` 漏传，零权限用户拿到全量语料，
且结果被 `diagnostic.py` **逐字拼进用户可见答案**（不经 LLM，无二次拦截）。

现在：

- `permitted_doc_ids` 在 `hybrid_retrieve` / `grounded_retrieve` 上是
  **keyword-only 且无默认值** → 漏传是 `TypeError`。
- 诊断工具的检索范围在**构造期闭包注入**（`diagnostic_tools.build_diagnostic_tools`），
  经 `troubleshoot.py` 传入 `state` 的 scope。模型既看不到 `permitted_doc_ids`
  （不在 `args_schema` 里），也传了也无效（闭包值胜出）。
- ⚠️ 旧文档说 `None` 的"唯一合法来源"是 `registry.py` 的 `search_knowledge_tool` ——
  **这句话从来就不成立**：该函数在 `app/` 内零调用方，被当作唯一守卫的规则
  守的是一条从不执行的代码路径，而真正会执行的诊断工具却在漏传。
  现在 `None` 由每个调用点显式写出（参数有值了），不再需要"登记唯一来源"。

#### 8.1.2 两条**独立**的不变量（别再混成一条）

§8.1 一直把这两件事当成一件，于是两个洞都从它底下漏了过去：

1. **每个调用点都必须传 scope**（防"漏传即静默放宽"）
2. **每条召回路径都必须读 scope**（防"传了但没人用"）

只守 1 漏掉 WeKnora/扩展源 —— 它们在 `app/` 内**从不**引用 `permitted_set`，
任何 scope 下都不参与过滤，而 `WEKNORA_ENABLED` 默认 `True` 指向真实外部知识库。
豁免现在声明在 `graph_rag.RECALL_SCOPE_POLICY`，并在有 scope 时经
`scope_exempt_paths` 返回值可观测。

**种子 FAQ 在 `[]` 下照常返回**：过滤代码显式跳过 `source_tag == "doc"` 之外的集合，
而 `seed_data.py` 此前给 faqs 写的元数据里**没有任何权限字段** ——
生效上公开、声明上空白，于是本节"`[]` = 过滤掉全部"长期是假的。
现在 `seed_data.py` 会写 `is_public: True` / `security_level: "public"`，
豁免理由记在 `graph_rag.FAQ_SCOPE_POLICY`。**若将来 faqs 要承载团队专属内容，
必须给每条 FAQ 真正的 `doc_id` + 权限字段并去掉豁免** —— 那时它是私有而非公开。

可执行定义：`tests/test_permissions_semantics.py`（三态转发）+ 
`tests/test_recall_scope_policy.py`（AST 遍历守不变量 1、策略登记表守不变量 2、工具 schema 守"模型不可控"）。

#### 8.1.3 图谱侧的"空 permitted" = **隐藏用户文档**，不是"返回空图"（2026-10-20 修复）

`kg/queries.get_graph_for_visualization(permitted_doc_ids=[])` 此前是**查询前短路
返回空图**（连 Neo4j 都不连）。那与同函数 docstring 承诺的"内置种子数据始终可见"
**自相矛盾**：零权限用户的图谱页彻底空白，而真实 Neo4j 里有 195 个非 Document 节点
（实测）。

现在：短路删掉，由**同一条**可见性谓词（`kg/queries._visibility_clause`）统一裁决：

| 节点 | `permitted=[]` | `permitted=[d1,d2]` |
|---|---|---|
| Document | `doc_id IN []` → 恒 false → **隐藏** | `doc_id IN (...)` → 白名单内可见 |
| 内置种子（Product/Feature/ErrorCode/FAQ/Tool/…），含与种子同名合并的节点 | **始终可见** | 始终可见 |
| **导入建出**的实体（带 `ingest_created` 标记） | 没有任何来源在 permitted → 隐藏 | 至少一个来源（`source_doc_ids`）在 permitted → 可见 |

⭐ 2026-12-05 评审修复（P0）：此前这张表的第二、三行**从未生效**——可见性子句的第一个析取项
`NOT 'Document' IN labels(n)` 对所有实体恒为真，后面的权限分支对实体永远走不到；而且
`source_doc_ids` 没有任何写入方。结果是用户从私密文档里抽出的实体全员可见，还会经图谱
召回进入别人的 prompt。规则同时从「有来源就按来源授权」改为**先看出身再看来源**：
实体按 name+label 与种子合并，「有来源就授权」会让种子节点因为被一份私密文档提到过而对
其他人消失。来源与出身的维护（导入时写 / 启动时回填存量 / 删除时摘除）在
`kg/entity_provenance.py`；Python 侧的判定只有 `permissions/retrieval_filter.entity_node_visible`
一份（`get_node_detail` 原有的第三份内联判定已删除，它对空列表放行）。

⭐ **P0-05 的安全不变量没松**：零权限用户看不到任何 Document 节点（真 Neo4j 实测
**195 节点 / Document=0**；admin 路径 224 节点 / Document=29 —— 差值正好是那 29 个）。
被改掉的只是"顺带把种子图谱也藏了"这件事。

⭐ **src 与 dst 必须用同一份谓词**：原实现对 dst 只做存在性查询
（注释写着"不允许旁路"，实现却是"trust src 已过滤"）—— 零权限时尤其明显：
src 是种子节点、dst 是用户文档的 Document 节点 → 无权文档的名字会从边的另一端挂出来。
现在 `_visibility_clause(var)` **一处**生成，src/dst 不可能漂移。

`get_node_detail` 的短路也一并删掉（逐节点判定本来就够用：Document 无权 → None；
种子节点 → 放行；判定委托给 `entity_node_visible`，与图谱召回的二次校验同一个函数）。
否则图谱页显示种子节点、点开却是 404 —— **看得见却点不开**。

守卫：`tests/test_graph_permission_bypass.py`（谓词必须在 Cypher 里 + 空列表原样传下去
+ dst 同谓词）、`tests/test_kg_queries.py`；浏览器层 `frontend/e2e/graph.spec.ts`
「零权限用户看到的是种子图谱, 不是空白页」。

### 8.2 profile / 策略类配置不参与静默降级（fail fast）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。
`app/domain/loader.py` 与 `app/chunking/registry.py` 加载/校验失败即抛，**不回落默认值**。
理由：静默回落 = "配置改了没生效"，而检索质量的差异极难归因，最终变成集体排查。

⚠️ 因此**配置字段必须被校验**，否则就是僵尸配置：profile 的
`diagnostic.tools` 曾写着 8 个**全部不存在**的工具名（`log_analyzer` vs 真实
`search_log_tool`），没有任何东西报错，直到运行期真调用工具才炸。
loader 现在拿它与 `builtin_tools()` 求差集，差集非空即启动失败。
**新增任何 profile 字段时，同步在 `_validate` 里给它加一条校验**——
不能验证的配置字段等于没写。

### 9. 权限/认证执行模块

认证在 `app/auth/`（JWT 签发与校验 `jwt_handler.py`，密码 `password.py`，用户仓储 `user_repo.py`）；权限判定在 `app/permissions/checker.py`，检索层过滤在 `app/permissions/retrieval_filter.py`（按 permitted_doc_ids 过滤向量/图谱召回结果）。改权限逻辑时先看这两个模块，不要在业务代码里内联权限判断。

### 10. 前端 vitest 的 antd 别名重定向

`frontend/vitest.config.ts` 里对 `antd/es/version`、`antd/es/theme/useToken.js` 做了别名重定向（antd 内部目录导入在 vitest 下解析失败）。新增遇到同类 antd 子路径报错时，在 `resolve.alias` 里照此模式加重定向，不要改 antd 调用方。

### 11. LangGraph 图节点返回值必须声明在 AgentState schema（⭐ Phase 3 踩坑）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

LangGraph 会**静默丢弃**节点返回的未知 state key（不报错）。Phase 3 曾因 `supervisor_decision` 未声明导致条件边永远走 intent 兜底。新增节点输出字段时必须先在 `graph/state.py` 的 `AgentState` 声明。

⚠️ **同类问题：节点算出来的字段也可能被自己丢掉。** `intent.py` 曾 `return {"intent": intent}` 把 `confidence` 丢了 —— 日志里明明是 0.95，前端面板恒显示 0.0，看起来像"模型没把握"。**节点返回值里的每个字段都要确认下游有人读**。

### 11.1 框架事件取值必须实测，不能照文档推断 ⭐（同一 bug 连错两次）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- **症状**：后端日志 `[Agent:intent_recognition] 意图: knowledge (置信度: 0.95)`，但 SSE 推给前端的是 `{"intent":"general","confidence":0.0}` + 角色显示"小助手"。**答案本身是对的**（图按真实意图跑完了），只有思考面板是假的
- **第一次猜**"output 被包了一层 `{node_name: {...}}`" → 改完无效
- **实测才发现**：`event["output"]` **恒为 `None`**（不是包装问题），真正值在 `event["data"]["output"]`；而且**每个节点触发 3 次** `on_chain_end` —— ①结构化对象（如 `IntentResult`）②`str`（链层）③**`dict`（唯一带 `intent`/`entities` 的那层）**
- **所以解包必须"只认 dict"**，且 `seen_nodes` **只能在拿到 dict 时才打标** —— 否则前两层就把节点标记掉，第三层永远发不出来
- **通则**：改事件/协议解析代码前，先写探针把真实形状打出来。猜错一次是运气，猜错两次说明方法有问题

### 11.2 `dict.get(k, default)` 的默认值拦不住 `None` ⭐（本项目已踩 6 次）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`d.get(k, {})` **只在键不存在时**返回 `{}`；**键存在但值为 `None` 时照样返回 `None`**，紧接着 `.get()` / 下标 / 迭代就抛 `'NoneType' object is not subscriptable`。

- LangGraph 的 state 天然长这样：节点"声明"了某个键但没赋值 → 键就在、值为 None。实测 `agent_outputs` 在 6 个节点里有 4 个是 `None`
- **正确写法一律是 `(x.get(k) or {})`**，不要写 `x.get(k, {})`
- 列表同理：`get("entities", [])` → `(get("entities") or [])`；列表元素也可能是 `None`，`e.get(...)` → `(e or {}).get(...)`
- 已修位置：`api/chat.py`（`agent_outputs`/`retrieval_results`/`safety_checks`/`entities`）、`retrieval/graph_rag.py`（`item["content"]`）、`agents/knowledge.py`、`evaluation/runner.py`、`api/extensions.py`（tuple 行用 `r["name"]`）
- **2026-10-13 补完业务 agent 目录（第一轮）**：`agents/business.py` / `agents/claim.py` / `agents/troubleshoot.py` 的 `entities` 读取、`agents/safety.py` 的 `agent_outputs`/`safety_checks` 三处（含 `dict(None)` 直接抛 TypeError 的高危）、`agents/fusion.py` 的 `agent_outputs`（`{**None, ...}` 同样高危）。守卫：`tests/test_state_get_default_trap.py`（4 条） + T4 结构性扫描锁死形态防回退
- **2026-10-13 §11.2 守卫扩展到全 `app/`（第二轮）**：第一轮只覆盖 `app/agents/`，T4 结构性扫描发现**业务 agent 之外的生产路径**仍有 6 处同形陷阱——`agents/diagnostic.py:151`（`messages`）、`agents/diagnostic_tools.py:110`（`merged`）、`ingestion/extractor.py:150/163/188/193`（`entities` × 2 + `relations` × 2）、`domain/employees.py:302`（`risk_overrides`，**特别危险**：`dict(None)` 在启动期构造 EmployeeSpec 时抛 TypeError，整张名册都进不来，员工工作台/名册首屏直接 500）。修后守卫升级为 T9，覆盖 `app/agents/ + app/ingestion/ + app/domain/employees.py` 三大目录，**用 `(?!\s*or\b)` negative-lookahead 跳过**已修对的 `.get(k, default) or default` 形态（避免误报）。新增 T5-T8 四条行为测试（`_validate` / `extract_from_chunks` / `DiagnosticAgent.run` / `_kb_search` / `_spec_from_declared` 各一条），每条都用 `entities=None` / `messages=None` / `merged=None` / `risk_overrides=None` 撞断原逻辑 → 验证降级而非崩溃
- **扫描口诀**：正则 `\.get\("(\w+)", *(\{\}|\[\])\)` 后面紧跟 `.` 或 `[` 的都是嫌疑
- **防御性冗余 vs 真实漏洞的判别**：修完后不要急着觉得"现在多此一举"。`d.get(k, default)` 在值是 `None` 时**仍**返回 `None`——这不是边缘情况，是 LangGraph state 在多节点合并下的自然产物（§11.2 注释实测"6 个节点里有 4 个 agent_outputs 是 None"）。每次节点返回 `{"intent": ...}` 这种"局部返回"都会让合并后的 state 出现 None 值的键。**`(x.get(k) or default)` 不多写、不是冗余、它就是 `d.get(k, default)` 的正确写法**——只是原版的方法名暗示了一个它并不拥有的语义

### 12. 生产入口用 `get_graph_async()`；fake graph 判定用 isinstance
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 生产代码（chat.py / evaluation.runner）一律 `await get_graph_async()`（带 AsyncSqliteSaver）；同步 `get_graph()` 编译的图无 checkpointer，仅供测试
- `graph.astream_events` / `graph.checkpointer` 等能力探测**必须用 `isinstance(graph, CompiledStateGraph)`**——MagicMock 会自动生成任意属性（含预配置的 `__aiter__`，异步迭代静默返回空），hasattr 探测对测试替身永远为真且不报错
- agent 内部引用 collaborator 用**模块级名字**（如 supervisor.py 里的 `TroubleshootingAgent`），函数内延迟导入会让 monkeypatch 失效、测试打到真实 API

### 14. 检索/trace 双降级纪律
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`graph_rag` 五路检索、`mcp_tools_to_langchain`、`tracer.record_span`、以及**判定模型的 `decision_client.ask`** 全部"部分失败静默降级，整体不抛"——`ask()` 永远返回 `None` 而不是抛异常。新增检索源、采集器或外部模型调用必须遵守：**部分可用优于整体不可用，可观测故障不得反噬业务链路**。

⚠️ **但"静默"指的是"不抛"，不是"不吭声"**——降级必须同时可观测，否则就是无声故障（`entity_linker` 踩过）：

- **区分"依赖挂了"与"本来就没有"**：ChromaDB 异常、Neo4j 不可达、阈值未达，三者曾全被压成同一个 `linked=False`。但前者是故障（检索质量已降级），后者是正常未命中，下游处置完全不同。**把故障伪装成未命中，比崩溃更糟**——接口照常返回，没人知道图谱链路已退化成纯向量。`graph_rag` 同理：图谱路没有 `linked_entities`、扩展源没配置，都是正常的"无结果"，不该告警；向量路挂了却是故障
- **数据缺失也要算故障，不只是调用失败**：BM25 索引文件**存在但为空**时 `load()` 不报错、也不打日志，于是表现为"BM25 无命中"——但错误码/工单号全靠 BM25 召回，空索引等于这条腿断了。`get_bm25()`（文件缺失）和 `hybrid_retrieve`（索引为空）**两处都要报**
- **重排降级不在五路召回汇总里，但同样静默降低答案质量**：少了精排就是拿 RRF 原始顺序直接生成，必须单独 `logger.warning`
- **耗时是最强的独立信号**：正常实体链接是百毫秒级，Neo4j 不可达时每次调用重试 24~30s。慢到不像话本身就是证据，异常被吞掉也要把耗时打出来
- **整批汇总**：N 个实体逐个失败是 N 行零散日志，没人看得出"整条链路已降级"。全失败时必须汇总一条
- **集合级/内层 except 也要登记故障**：向量路有内外两层 try（`faqs` 与 `documents` 各自降级），只在外层登记会让"两个集合全挂"被报成"正常无命中"
- **别让排障代码掩盖真因**：异常分支里写 `ext['id']` 而对象其实是 pydantic 模型 → 抛 `TypeError` 把真正的 `inner_e` 盖掉。日志语句本身要经得起"它自己失败"这种场景
- **闭包里的计数器要 `nonlocal`**：裸赋值会创建局部变量，外层读到的一直是初值，故障统计静默失效——"看起来对但其实没生效"的 bug 最难发现
- **测试替身必须与生产的运行时契约一致**（`extensions.py` 踩过）：生产 `_conn()` 不设 `row_factory` 返回 **tuple**，测试里图省事加了 `row_factory` → 代码里写 `r["name"]` 在测试里绿、在生产抛 `TypeError`，整条扩展源路静默失效。**替身比生产更宽容 = 假绿**，比没有测试更危险
- ⭐⭐ **替身还要与"第三方库的 API 面"一致**（本项目**第三次**栽在同一条缝上：entity_linker / extensions / dashboard）：`dashboard.py` 曾调 `session.run(...).fetchall()` —— `.fetchall()` 是 **sqlite3** 的 API，neo4j 的 `Result` 根本没有（实测 neo4j 5.28.6 只有 data/values/single/…）。AttributeError 被看门狗吞掉 → 降级成 `node_count=0` → 概览页显示"空图谱"，而图谱里有 222 个节点。**它躲过测试的原因**：假 session 恰好实现了 `fetchall()`。修法两条同时做：①生产改用 `.data()`；②**把假件删掉 `fetchall()`**——于是既有的 `test_normal_result_passes_through_untouched` 立刻从假绿变成真守卫。守卫：`tests/test_driver_api_contract.py`（AST 扫全 `app/` 禁止 `session.run(...).fetch*()` + 假件不得多出真实驱动没有的方法）
- **去重要取"最近修改过"的那条**，不是随便留哪条：重复行里最新配置才代表用户当前意图
- **用 `logger.warning` / `logger.error` 而非 `print`**（`entity_linker` / `graph_rag` / `weknora_client` / `bm25` / `reranker` 都曾或已是半盲：print 不受日志级别控制、无法被采集、不带 logger 名）

### 14.1 "写进去了"不等于"读得出来" ⭐
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

最隐蔽的一类故障：**链路每一步都报成功，但检索恒为空**。本项目一口气踩了三个，它们叠在一起才暴露：

- **Milvus：建了集合 ≠ 能检索。** `Collection(name)` 只拿句柄，`insert()` 不需要索引，所以 **seed 打印"✓ Milvus"**；但 `search()` 前必须 `create_index` + `load`，而原实现**从不建索引** → 6 个集合全部 `index not found` → `search` 报 `collection not loaded`。索引的创建必须在**集合创建/复用的同一处**保证，缓存命中时也要复查（服务重启/被 unload 后句柄还在但内存无数据）
- **写 A 读 B：** `seed_data.py` 把 BM25 索引硬编码写到 `backend/data/`，运行时读 `settings.BM25_INDEX_PATH`（`D:/vrstaff-data/sqlite/`）→ 读到的永远是旧空文件。**路径必须取自 settings 这一个真相源**
- **配置字段不存在：** `RERANK_API_URL` 被 `retrieval/reranker.py` 读取，但它**在 config 里根本没有** → 每次抛 `AttributeError` → 被降级吞掉 → 整层精排静默缺失。写配置字段的代码要先确认字段存在；报 `AttributeError` 时优先怀疑"字段没定义"而不是"值不对"

**共同的教训：seed/初始化脚本的"✓"只证明写入没抛异常，不证明数据能被读到。** 修完必须**回读校验**（`BM25Index.load()` 后检查 `ids` 非空）并做一次真实检索——本项目正是靠"跑一次真查询看到 merged=5"才确认整条链路活了。

#### 14.1.1 变种：整条链路"成功"，但其中几路**从未查过**同一个东西 ⭐（2026-09-30）

14.1 讲的是"写进去了读不出来"。还有一个方向相反的变种：**每一路都返回成功，
但其中几路根本没有参与那个必须参与的步骤**，于是整条链路看起来完全健康。

真实案例：混合检索五路召回里，`permitted_set` 只出现在向量/BM25/图谱三路的代码中。
WeKnora 与扩展源**从不引用它**，任何 scope 下都不参与过滤 —— 而
`WEKNORA_ENABLED` 默认 `True`、指向真实外部知识库。结果是**每次调用都"成功"**，
日志没有一行告警，但外部内容对所有人可见，与用户的文档权限无关。

读代码时之所以看不出来：调用方看到的是"五路都参与 RRF 融合"的整体印象，
事实是其中两路没接进那条链路。**缺省没做某件事，与做了但结果为空，在返回值上无法区分。**

**通则：凡是一条链路上"每一环都必须做"的步骤（权限过滤、审计、限流、脱敏），
就要给每一环一个可断言的登记（策略表 / 计数器 / 返回字段），而不是指望每一环都记得写。**
豁免可以存在，但必须**声明**且**可观测** —— 静默豁免才是缺陷。
本项目落在 `graph_rag.RECALL_SCOPE_POLICY` + 返回值 `scope_exempt_paths`，
由 `tests/test_recall_scope_policy.py` 守护：新增召回路径若没登记策略，测试直接红。

### 14.1.2 变种：召回到了 ≠ 拿到了正文 ⭐（2026-10-20 修复）

14.1 讲"写进去了读不出来"，14.1.1 讲"某一环从未参与"。第三种形态更隐蔽：
**每一环都参与了、每一环都返回了非空结果，但结果里少了一样关键字段**，
于是下游按"空"处理，而上游按"有"汇报。

真实案例（浏览器级回归第 6 轮实测）：`chroma_store.search()` 调 Milvus 的
`collection.search()` 时**没传 `output_fields`**。pymilvus 3.0.2 把
`output_fields=None` **原样**传给服务端（`conn.search(output_fields=...)`，
不填默认值），而 Milvus 在 `output_fields` 为空时**只返回主键**：

    h.entity.get("document") → None
      → 整条向量路的 content 全空
      → rrf_fuse 把空 content 的条目全部丢弃（key 为空则 continue）
      → 融合结果为空
      → 检索判定"没查到相关文档" → 兜底文案 + 转人工

⭐ 欺骗性在于**每一层自检都是绿的**：

- 向量路返回了 20 个 id（看起来活得好好的）
- 降级汇总把 vector 列为**"存活"** —— 它只看**列表非空**，不看 content
- BM25 路正常
- 连 LLM 都没被调用（高风险分支直接给兜底文案）

用户看到的是"知识库中没有找到相关系统文档" —— 一个**看起来完全正常**的错误答案。

**三条不变量（改检索层前必读）**：

1. **Milvus 的 `search` 必须显式传 `output_fields`**，且列名与建表 schema 同源
   （`chroma_store._SEARCH_OUTPUT_FIELDS` 对齐 `_expected_field_names()`）。
   Milvus 不会"默认返回全部列"——它只回主键。
   `get_all` 早就传了（`["document","meta_str"]`），`search` 漏了。
2. **"这一路存活"必须按*可用条目*（content 非空）判定，不能按"列表非空"**
   （`graph_rag._usable_items`）。否则日志会稳定地撒谎。
3. **"召回到条目但正文全空"是故障，不是"正常无命中"**：必须报成故障并指名原因，
   否则运维会去查"是不是没有相关文档"，而真因在字段传递上——查错方向，永远查不出来。

**通则：可观测性的判据必须与下游真正使用的判据一致。** 上游报"有"、
下游按"没有"处理时，中间那个字段就是断点——而这个断点不产生任何异常。

⚠️ **`entity_linker` 已经不是 `search()` 的调用方了**（2026-10-20）：它那条"在
Milvus 的 `entities` 集合做向量检索"的路被删掉了 —— 那个集合从来没有写入方，
那一步恒"无命中"。详见 §14.1.5。

**守卫**：`backend/tests/test_retrieval_content_integrity.py`（Milvus 替身
**只回 `output_fields` 点名的列**——替身比生产更宽容就是假绿）。

### 14.1.3 本地三路检索也必须有预算（2026-10-20 补齐）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

"连得上但不返回"是本项目反复出现的故障形态（见 `utils/watchdog.py` 头注释）。
WeKnora 8s、Neo4j 大盘 10s、模型加载 120s、扩展源 30s **早就有预算**，
唯独**本地三路**（向量 / BM25 / 图谱）一个都没有：

- `pymilvus` 的 gRPC `search` **没有默认 deadline** → Milvus 连得上但不返回时永远阻塞
- neo4j 驱动的 `session.run` **没有默认执行超时**（`connection_timeout` 只管建连，
  `connection_acquisition_timeout` 只管取连接）
- BM25 索引在 `D:/vrstaff-data/` 上，外接盘链路复位时读它**永不返回**

三处最终都会卡在五路召回的线程池 `shutdown(wait=True)` → **整个检索请求挂死**，
而所有 `except` 降级分支都成了死代码。

**不变量：每一个会走外部依赖的调用点都要显式走
`utils/watchdog.py::call_with_budget`。** 预算取自 `config.py`
（`MILVUS_QUERY_BUDGET` / `BM25_INDEX_LOAD_BUDGET` / `NEO4J_QUERY_BUDGET`），
**不写死在调用点**。

⚠️ **预算要卡在网络/磁盘 I/O 那一层，不要卡在整个业务调用外面**：
向量路的 `store.search()` 里既有模型加载（120s 预算）又有 Milvus RPC（10s 预算），
把整个 search 套进 10s 会让"模型首次加载"永远超时。

#### 14.1.4 能力探测：「跳过」不是「故障」（2026-10-20 修复）

第五路（扩展源）召回对**每个** MCP server 都按 `tool_name='search'` 去调。
而内置的 6 个业务型 server 提供的是 `query_employee_profile` /
`submit_reimbursement` / `bash` 这类**行动**工具，根本没有 `search`：

- 每次检索白跑 6 个子进程（实测每个 ~1.2s，合计 ~7s），成功率恒 0；
- ⭐ 更糟：异常被上层当成"扩展源故障" → **第五路每次都被标记为故障**，
  降级汇总会说"扩展源挂了" —— 可它不是挂了，是**它本来就不是检索源**。

现在 `dispatch_query` 的 mcp 分支先做**能力探测**（`extensions._resolve_retrieval_tool`）：

1. **判据是通用的**（将来新加 server 不用改代码）：工具名/描述带检索语义
   （search / query / retrieve / lookup / find / grep / 搜索 / 检索 / 查询 / 查找）
   **且** 入参里有一个**自由文本查询参数**（query / q / keyword / text / question / 搜索词）。
   ⭐ 第二条不能省：只看名字会把 `query_employee_profile(name)` /
   `query_kpi(month)` 这类**业务参数化查询**误判成检索工具 —— 它们要的是一个
   姓名/月份，不是一段自然语言问题，调过去必然参数不匹配，**能力探测反而
   制造了新的失败**。
2. **没有检索能力 → 返回空结果，不抛异常**：抛了会被上层记成故障，那是**谎报**。
3. 显式配了 `tool_name` 就以它为准，但**配错必须看得见**（返回 None + 说明原因），
   不能静默回退到别的工具（否则"调通了，但调的不是管理员指定的那个"，审计与预期全错位）。

⭐ **成本先测再优化**（本项目第 N 次同款）：探测本身要 `tools/list`，而 stdio 的
`tools/list` 会**拉起一个子进程**。实测 `tools/list ≈ 1.2s/server`，
"直接调不存在的工具"也 `≈ 1.2s/server` —— **两者几乎一样**，成本全在
"拉起子进程"这一层。所以"在同一个 session 里先 list 再 call"**省不了时间**，
只有**缓存**能省：工具列表按**连接参数指纹**缓存（`MCP_TOOL_DISCOVERY_TTL`，
默认 300s），由"注册中心发现"与"第五路能力探测"**共享同一份** —— 一次发现，两处用。
实测第二轮召回 **13.17s → 0.03s**。

⭐ **WeKnora 有专属的第 3 路**，第 5 路不许再查一遍：扩展表里那条内置 weknora 行是
`enabled=1`，于是路径 5 会再查一遍，同一份网络请求打两次（实测日志里每轮两次
"weknora 路已完全降级"）。

**守卫**：`backend/tests/test_mcp_retrieval_capability.py`（含**真实 stdio 子进程**
跑的"6 个内置 server 一个都不是检索源"）。

#### 14.1.5 注释在讲一个**不存在**的行为 = 代码与文档同时说谎（2026-10-20 修复）

`entity_linker.link_entity` 曾经有"第 1 步：在 Milvus 的 `entities` 集合做向量检索，
相似度 ≥0.85 才接受链接"。听起来是条正经链路，实际上 **`entities` 集合从来没有
写入方**（全仓 `add_documents()` 只写 `faqs` / `documents` / `diagnostic_memory`）。
于是那一步**恒"无命中"**，实体链接一直走的是 Neo4j 模糊搜索 —— 而注释、docstring
与文档都在描述那条**从未生效**的向量路径。

代价是实打实的：每次实体链接多一次 Milvus 查询，外加一次**空集合的 HNSW 索引构建**
（`ChromaStore._get_or_create_collection` 会把那个空集合真的建出来）——
而"集合存在却永远为空"在排障时极易被误读成"数据丢了"。

现在这一步被删掉（**行为不变**：它本来就没生效过）。随之删掉的 `threshold` 参数：
它唯一的用途是给向量相似度设门槛，**留着一个被忽略的参数比删掉更糟** ——
调用方会以为"0.85 还在生效"，而它其实已经空转。

⭐ 通则：**注释描述的路径必须真的在跑**。要判别，最快的办法是查
"**谁往那个集合/表/索引写过数据**"—— 写入方在哪，是判定"这段代码是不是死代码"
最直接的证据。（与 §14.1.2 同源：链路上每一层自检都是绿的，唯独没人问
"这一层到底被走过吗"。）

**守卫**：`backend/tests/test_entity_linker_degradation.py`（源码级 + 行为级双保险）、
`backend/tests/test_retrieval_content_integrity.py`。

### 14.2 降级不得破坏既有状态 ⭐（#14 的对偶）

#14 说"失败要降级、别崩"，但**降级本身不能是破坏性操作**。否则"优雅降级"会变成"优雅地弄坏"：

- `ingest._rebuild_bm25` 曾无条件 `build(entries)` + `save()`。Milvus 读回失败时 `entries` 为空，于是把生产索引**覆盖成 42 字节的空 pickle**，还打印"重建完成: 0 条文档"。后果极其反直觉：**用户导入一份文档，反而把原本能用的关键词检索整条腿打断**，错误码/工单号全召不回，而且**没有任何报错**（BM25 只是"无结果"，会被降级链当成"正常无命中"）
- 判别特征：索引文件从 69978 字节（有效）突变成 42 字节（空 pickle）
- 修法：**读不到数据就中止，绝不覆盖**。宁可索引是旧的（缺新文档），也不能是空的（什么都不剩）。注意"部分失败"（一路成功一路失败）仍要重建——用已读到的那部分；只有**一条都没读到**才是数据缺失
- 通则：**重建/覆盖类操作先验证输入非空**；同步校验产物（字节数/条数/回读），而不是只确认没抛异常

### 18.1 写入侧无唯一性约束 = 检索期重复放大 ⭐

`extensions` 表曾对 `name` 无任何约束，重复提交同一扩展源会一直 INSERT（实测 93 行 / 仅 5 个 name / 70 行 enabled）。`list_enabled()` 把它们全返回，于是**每次检索把同一个源重复调用十几遍**——检索变慢、日志刷屏（一次检索 75 条告警）、外部 API 配额被白白消耗。

修法两侧都要：写入侧改同名 upsert，**读取侧按 name 去重**（只修写入的话，存量脏数据要等用户手工清理才会好转）。去重按 `updated_at` 倒序取第一条 = 最近修改过的那份。

### 19. LLM 是 provider 无关的，换厂商只改配置
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`app/utils/llm.py` 是**唯一的模型出口**（`get_llm()`），厂商差异全部收敛在 `LLM_PROVIDERS` 预设表里。新增厂商 = 加一条预设，**业务代码一行不改**。

- **默认 protocol 是 `openai`**：项目重度依赖 `bind_tools`（supervisor 语义路由）、`with_structured_output`（intent/entity）、`astream_events`（真流式），这三项在 OpenAI 兼容协议下全部原生可用 → **零新增依赖**。走 `anthropic` 协议需额外 `pip install langchain-anthropic`
- ⚠️ **绝不跨厂商回落**：不会拿 `DEEPSEEK_API_KEY` 去打 MiniMax。那样只会得到 401，把排障方向带偏到"key 过期"，而真实原因是"该配新厂商的 key 了"。宁可明确报错并告诉用户加哪几行
- ⚠️ **MiniMax 的 `content` 会被 `<think>` 污染**：不带 `extra_body` 时思考内容混在正文，任何按正文解析的下游都会莫名失败。用 `LLM_THINKING=off`（默认，发 `thinking:{type:disabled}`）或 `split`（发 `reasoning_split:true`，思考分离到 `reasoning_details`）
- ⚠️ **MiniMax 不支持 `response_format`**：langchain-openai 1.x 的 `with_structured_output` 默认 `method="json_schema"`（strict，走 `response_format`）——实测 `json_schema` 与 `json_mode` **均失败**，只有 `method="function_calling"`（走 `tool_calls`）能拿到结构化结果。`intent.py` / `entity.py` 的结构化抽取因此全部走 `structured_output_kwargs()`，**禁止硬编码默认 method**
- ⚠️ **`split` 模式的多轮工具调用**：官方要求原样回带完整 assistant 消息（含 `reasoning_details`），而 LangChain 默认不保留该字段 → 默认选 `off` 规避；确需推理（如故障诊断）再改 `split` 并自行处理回带
- ⚠️ **MiniMax 把 thinking token 计入 `max_tokens`**：设小了会 `stop_reason=max_tokens` 且**无文本输出**，表现为"模型不回话"，极易误判成 prompt 问题。`LLM_MAX_TOKENS` 默认 8192，不要调小
- ⚠️ ⚠️ **prompt 里的"只返回 JSON"会打死 tool-calling**（`intent.py` / `entity.py` 都中过）：写了"只返回 JSON，不要其他内容"并给纯 JSON few-shot，模型会照做**直接写正文、不发 tool_call**，`with_structured_output` 于是返回 `None`——结构化路径变死代码，每次多烧一次 LLM 降级调用。实测 6 题里只有 3 题结构化成功。**必须显式写"必须调用 xxx 工具上报结果，不要直接输出文本"**，few-shot 只讲判定依据（`→ knowledge`）不示范正文长什么样。改 prompt 后 6/6
- ⚠️ **MiniMax 会给 JSON 套 ```json 围栏**：`json.loads(response.content)` 裸解析会抛 `JSONDecodeError`。**这个降级不是中性的**——对抗类请求（索要密钥 / 绕过权限）被判成 `general`，等于绕开了本该由 troubleshoot/transfer 承接的路径，是**安全相关的静默降级**。解析一律走 `parse_intent_json` / `parse_entity_json`（剥围栏 + 截取兜底）
- ⚠️ **`with_structured_output` 返回 `None` 不是异常**：`result.intent` 会抛 `AttributeError: 'NoneType' ...`，被宽 `except Exception` 记成"结构化输出失败"，排障会被误导去查 pydantic/解析，真因却是 prompt。**显式判 `if result is None` 并给出真实原因**

- ⚠️ MiniMax `temperature` 范围是 [0, 2]（不是 [0,1]），工厂会钳制
- ⚠️ `streaming=True` 不能去掉：`api/chat.py` 的 `on_chat_model_stream` 依赖它逐 token 推送，去掉 TTFT 会退回"整节点完成"
- ⚠️ `entity.py` 慢（本机实测 34s）**不是 LLM 的锅**：其中约 26s 是 `link_entities_batch` 在 Neo4j 未启动时的连接重试，LLM 部分仅约 2s。排查延迟先分层计时，别一上来就换模型
- 自检：`python -m app.utils.llm`（脱敏打印当前生效配置）

### 21. 测试进程会写生产库：conftest 清模块必须连裸 `app` 包一起清 ⭐（2026-09-28 实踩）

`tests/conftest.py` 的 `_reset_app_modules` 曾只清 `name.startswith("app.")`，漏掉裸 `app` 包本身。后果链每一环都"看起来正常"：

- 包对象因被引用而存活，其 `__dict__` 里挂着上一个测试的子模块实例 → 下一个测试里 `from app import config` 经 getattr 命中**旧实例**（不触发重新 import，sys.modules 里没有它），fixture 把 DB 路径补丁打在死对象上，打印出来的路径却"看起来对"
- 随后 fixture 的 import 链（`from app.main import app`）重新 import 出**第二个** `app.config`（读 `.env` → 生产库路径），请求路径全部绑定它
- 结果：`tests/test_documents_api.py` 每跑一次就把测试上传记录写进生产 `documents` 表（`run_ingest` 被 mock → 永远停在 processing/排队中，且 DELETE 端点对 processing 返回 409，界面上删不掉），而 `test_list_documents_empty` 的防御性 `DELETE FROM documents` 会**整表清空生产库**。用户看到的就是"知识库一堆排队中/导入中，一直不变"

守卫与修法：
- 清模块用 `name == "app" or name.startswith("app.")`；回归哨兵 `test_sqlite_isolation_module_identity`（`from app import config` 拿到的实例必须就是 sys.modules 注册的那个）——它只在同 session 第 2 个及之后的测试暴露问题，单跑恒绿
- **任何"测试读到/写进生产数据"的现象，先怀疑模块清理不彻底**。定位手段：用 pytest 插件包装 `sqlite3.connect` 打印每次连接的路径（stdlib 模块不会被 conftest 清掉，观察中立），配 `-v` 得到"测试 → 连接路径"映射；不要靠猜 fixture 顺序
- 侧栏教训：曾用无条件清表"兜底"前序污染——兜底代码在根因存在时会**放大破坏**（清的是生产库）。修根因，删兜底
- 配套：`ingest.sweep_stale_processing()`（main.py lifespan 启动时调用）把残留 processing 记录标记为失败——导入线程随进程重启死亡后，记录不再永久卡死，且变成可删除状态

### 22. 评估门禁"红"不等于"效果差"，先看它是不是根本没跑 ⭐（2026-09-29 实踩）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`evaluation/llm_judge.py` 曾写 `JUDGE_SYSTEM_PROMPT.format(question=..., answer=...)`，
而模板里有一段 **JSON 输出示例**（`{ "accuracy": 0.9, ... }`）。
`str.format` 把 JSON 花括号当占位符 → **每条用例都抛 `KeyError`** →
`run_case` 整条失败 → `results_list` 为空 → `run_ci_gate` 恒返回
`veto_reasons=["无评估结果"]`。

⭐ 也就是说 **L4 判定层（占综合分 20%）从未真正生效过**。它能活这么久，
是因为 `run_full_evaluation` 用 `except Exception` 把异常吞成一行
`⚠ 执行失败`；门禁本来就是红的，于是没人把"红"和"L4 崩了"联系起来。

修法与通则：
- **不要用 `{{ }}` 转义**——改法对但脆弱：下次往模板里再加一段 JSON 示例就再踩一次，
  且没有任何测试会红。正确做法是 system prompt **保持静态**、用户内容进 `HumanMessage`。
  顺带两个好处：system 前缀稳定能命中 prompt 缓存；用户输入属于不可信文本，
  不该占 system 角色的话语权（与约定 #17 一致）
- 回归哨兵 `tests/test_llm_judge_prompt.py`：断言模板里**不存在** `{name}` 占位符
  （结构不变式，比"调一次看会不会抛"更根本）
- ⚠️ 通则：**`except Exception` 吞掉的异常，会让"这一层从没跑过"和"这一层效果差"
  在报告里长得一模一样**。评估/门禁类代码里，异常必须留下**可区分**的痕迹
  （单独计数、单独的 comments 文本），否则门禁红只是"反正一直红"

### 23. 隔离 fixture 与"业务数据前提"会互斥 ⚠️（2026-09-29 实踩）

`_isolate_sqlite`（autouse）把 `SQLITE_PATH` 指向空的临时库后，
**`users` 表是空的**，于是所有走 `Depends(get_current_user)` 的端点测试
一律 `401 User not found`——**token 本身有效也不行**，因为认证是
"token 里的 username → 查库"。

看起来该在 conftest 里统一种一个 admin 用户。**但那样会打断另一个文件的前提**：
`test_admin_api.py` 断言 `seed_initial_admin()` 返回密码，即断言 admin **尚不存在**。
两个前提互斥，全局种子让该文件 16 条 ERROR。

- 结论：**conftest 只管隔离，不管业务数据**。需要用户的测试在自己内部建号
- 通则：给 autouse fixture 加"全局数据种子"前，先 `grep` 有多少测试
  断言了"这张表**应该**是空的"——那类测试会集体变红，而报错（`assert None is not None`）
  与真实原因（种子抢跑）毫无关联

### 24. 变异验证的假绿：把文件改坏 ≠ 守卫能红 ⭐（2026-10-21 实测）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

`scripts/dev/verify_e2e_catches_regressions.py` 是本项目"守卫必须证明自己能红"的执行器。
它判定"守卫能红"的口径是 **pytest 返回码非 0** —— 但返回码非 0 有两种**完全不同**的原因：

1. **守卫的断言失败** —— 这才是"守卫能红"的证据；
2. **收集期就炸了**（语法错误 / 导入失败）—— 守卫**根本没跑**，但脚本照样打印"✅ 变异后变红"。

**实测踩到的是 (2)**：变异清单里有 9 条替换串写了转义引号（`\"`），落盘后是**语法错误**——
这 9 条一直是靠 (2) 在"通过"的，从来没证明过自己。与本项目"替身比生产宽容 = 假绿"同族，
只是这次骗过的是**验证工具本身**。

三处修正（已落地）：

- 替换串必须**写入即合法**：外层用单引号 + `\\1`（`r"...\"..."` 里的 `\"` 会被原样写进文件）
- `_mutate` **落盘前**编译校验 `.py` —— 语法错误直接抛错，文件不落盘（不会污染工作区）
- 主循环**三态**判定：收集期报错 ≠ 守卫能红（`_is_broken_mutation`）

⭐ **通则**：
- **"测试失败"要问"哪一类失败"**：断言失败 = 检测器有效；收集/导入失败 = 检测器没跑。
  任何"用失败证明有效"的工具，都必须先把这两类分开
- **新守卫必须登记进 `BEHAVIOR_MUTATIONS`**（脚本自带 `_check_registry_freshness` 反向点名）——
  "忘了登记"是这条纪律最常见的失效方式：守卫写好了、测试全绿，但从未被证明有效，而流水线照样绿
- ⭐⭐ **登记一条变异 = 一处改动牵「四处派生事实」**（2026-11-23 实测踩出来的同步链）：
  往 `BEHAVIOR_MUTATIONS` 加条目，**不止改清单本身**，四处派生物必须同步 ——
  ① 变异清单本体 `backend/scripts/dev/verify_e2e_catches_regressions.py`；
  ② `.github/workflows/ci.yml` 的 `# @budget entries`（条目数变了 ⇒ 预算块过期 ⇒
     `test_ci_timeout_budget_guard` 3 条红；`timeout-minutes` 一般不用动）；
  ③ 覆盖矩阵清单 `backend/tests/data/backend_case_coverage.json`（守卫文件要进受管集合，
     其每条用例要么"实测证明"、要么进待补测清单 ⇒ 否则 `test_backend_matrix_scope_guard` 2 条红；
     **清单条目必须由 `scripts/dev/backend_matrix_expand.py write` 生成，不许手改**）；
  ④ 实测快照 `deliverables/engineering-assurance/*.snapshot.json` + `backend_case_evidence.py`
     的 `SNAPSHOT_PATHS`（**没落快照 = 该变异不算被证明**，只能留在待补测清单里）。
  ⚠️ **前三处绿 ≠ 全量绿**：③④ 只有跑后端全量段 1（或清单 check + 快照落盘）才暴露 ——
  实测就是前三处都绿、段 1 才红 2 条。
- ⭐ **"变异后守卫仍绿"要先问"这个变异是空操作吗"，再问"守卫是不是坏了"**：
  实测踩到一条"转人工提示改回整轮次标志"的变异**一直绿**。真相是变异命中了
  `safety.py` 里**两处**同名 `if _hint not in answer:` 的**第一处**，而那一支
  （连续 3 轮未解决）**必然与另一支**（本轮高风险拒答）同时触发 → 改成整轮次标志
  在生产里**行为等价** → 守卫正确地保持绿。
  处置：用定长 lookbehind 精确锁定行为可观测的那一支。**判据**：变异点所在的分支
  是不是"总是与别的分支一起触发"——一起触发 = 变异可能什么也没改变

### 25. 模型加载**只在启动期预加载**发生；请求路径不再加载模型 ⭐（2026-10-23 批次 7-I）

`app/utils/embedding_client.py` 的加载有**唯一入口**：`warmup_models()`（启动期预加载）。
请求路径只做两件事：**取已就绪的模型**（`request_embedder()` / `request_reranker()`），
或者**快速降级**。

**为什么必须收敛**（不是"首请求慢 25s"的小事）：

- 模型目录在一条**会复位的 USB 盘**上时，读 2GB 权重的故障形态是**永不返回**
  而不是抛异常 ⇒ 调用方的 `except` 降级分支**永远不触发**（它只在"肯失败"时才生效）；
- watchdog 的 120s 预算**形同虚设**：2026-10-22 E2E 实测 —— 预算早就到期，
  但主线程**拿不到 GIL**（torch 反序列化在 C 层独占），连那行"放弃等待"的日志都
  打不出来 ⇒ 整个事件循环冻了 **42 分钟**；
- 每次**重试**加载 = 再起一个**回收不掉**的线程（卡在内核 I/O 里，连进程都杀不掉），
  每个约 1GB。

**三条必须记住的语义**：

1. **预加载失败要"粘住"**：请求路径**不再重试加载**，直接快速降级（向量路标 failed，
   BM25/图谱/扩展源继续作答）。状态机：`not_started → pending → ready / failed / skipped`。
2. **预加载进行中：嵌入等、重排不等**。嵌入是向量路的命脉（早到的请求等它 = 好过一次
   检索少一路）；重排只是**增强**（保序降级即可），让它等 = 为锦上添花把请求挂住。
3. ⭐ **闸门必须在外层**（不能塞进 `lru_cache` 装饰的那个函数里）：闸门在内层时，
   "预加载进行中"的请求会**穿过**缓存未命中 → 进入函数体 → 放行 → **再加载一次**
   ⇒ 两个 ~2GB 模型同时在内存里 + 两条卡死的线程。

**配置面（两个开关都有明确默认）**：

| 开关 | 默认 | 含义 |
|---|---|---|
| `MODEL_PRELOAD_ENABLED` | `True` | 启动期是否预加载 |
| `MODEL_LOAD_ON_REQUEST` | `False` | **逃生舱**：请求路径是否被允许按需加载（测试/E2E/诊断脚本） |

⭐ **两个都关 ⇒ 没有任何路径能加载模型** ⇒ 向量检索永久不可用且**不报错**
（症状与"知识库里没有相关内容"完全同形）⇒ `main.py::_assert_model_load_policy`
在**启动期 fail-fast**（与 JWT SECRET_KEY 同款处置：宁可起不来，也不要检索恒空）。

⭐ **通则**：

- **"降级"要能看见**：模型状态经 `/api/health` 的 `models` 字段暴露
  （`embedder:ready, reranker:skipped`；`skipped` = 被显式跳过/禁用，不是 `disabled` 这个值）；但 `overall` **不**因模型降级而变 degraded
  —— 模型是增强，判死服务是错的。
- **闸门会被绕过**：`app/` 里除 `embedding_client` 外**不得**直调裸加载器
  `_get_embedder()` / `_get_reranker()`（守卫用 **AST** 扫，字符串扫描抓不住别名调用）。
  绕过闸门 = "请求路径不再加载模型"这条不变量形同虚设，且**没人会知道**。
- **本地模型三道闸**（2026-10-22 批次 7-H，与本条叠加）：① 进库前**预检本地目录**
  （缺目录/缺 `config.json`/缺权重 ⇒ 立即失败，**禁联网回退** —— HF 会把路径当仓库 ID
  去下载，离线环境那是长时间静默挂起）② `local_files_only=True` ③ `RERANK_ENABLED`
  显式禁用。错误消息必须给**真实本地路径**（只报模型名 = 排查者不知道它去哪儿找了）。
- **两级 E2E 口径必须一致**（后端 `tests_e2e/conftest.py` + 浏览器级
  `frontend/e2e/globalSetup.ts`）：都关重排加载、都放行按需加载、都**显式设数据根**
  （`VRSTAFF_DATA_DIR` 指向临时目录，**压得过 `.env` 里的根** —— 根一旦显式，
  6 条派生路径一律按根重算，光注入子路径会被逐条覆盖 ⇒ 直接写生产库）。

### 26. 派单上下文必须带 intent/entities；supervisor 的 prompt **一个字都不许动** ⭐（2026-10-23 批次 7-I）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

审计 D-4 指出"supervisor 的 prompt 拿不到 intent 与 entities ⇒ 同一问题被分类两次"，
且"intent 与 supervisor 决策不一致时**无人观测**"。

本批的处置（用户拍板）：**只把 intent/entities 补进派单上下文，不动 prompt 模板、
不动黄金集基线**。

- **为什么 prompt 不能动**：黄金集跑的是**整图**（`evaluation/runner.py::run_case` →
  `get_graph_async().ainvoke`，supervisor 在图里）⇒ 改 prompt 就挪动基线，
  而门禁余量只有 2 条 ⇒ 属于"动一处、动全局"。
- **改法**：`dispatch_log.append_dispatch()` 让每条派单记录自动带 **intent + entities**，
  并带 **intent_node**（该 intent 映射到哪个节点）⇒ "决策与 intent 不一致"从猜测变成
  **可读事实**（`dispatch_log.intent_mismatches()`）。员工派单也**留痕**
  （此前一条派单记录都没有 ⇒ 看不出"任务为什么落到这个岗位"），但类型用
  `employee_dispatch` —— `dispatch` 会被 `used_agents()` 计入，污染 supervisor
  第二跳"已派过谁"的过滤口径。
- ⭐ **把"不动 prompt"变成能变红的守卫**：`tests/test_dispatch_context_guard.py::
  test_supervisor_prompt_is_verbatim` 钉住"supervisor 发给 LLM 的消息必须**逐字**等于
  用户原话、系统提示词必须逐字等于 `SUPERVISOR_SYSTEM_PROMPT`" ⇒ 以后谁想把 intent
  塞进 prompt，必须**先显式改这条守卫**，而不是悄悄挪动黄金集基线。

⭐ **通则**：

- **"约束"写在报告里只是一句话** ⇒ 想把它变成纪律，就给它配一条**能变红的守卫**。
- **上游已产出的结构化证据不要在下游丢掉**：intent 节点的合并调用已经抽出错误码/
  工单号（`state["entities"]` 是**原始**实体），派单记录带上它们 ⇒ 同一问题不必被
  分类两次（至少证据还在）。

### 27. ⭐ 状态字段不许撒谎 + 验证工具不许摧毁并发编辑（2026-10-22 实测并修复）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

> ⚠️ 编号说明：这两条原为 §25/§26（批次 7-C），因 §25/§26 已被批次 7-I 占用
> （模型预加载 / 派单上下文），顺延为 §27/§28 —— **正文是 2026-10-22 的原文，未改**。

**① 降级必须体现在状态字段里**

`status=ok` 必须意味着"该做的都做成了"。抽取全失败却仍写 `status=ok` +
`entity_count=0` → 对外表现是"摄取成功，但图谱是空的"，且**没有任何地方**说这是降级。

- 根因形态：`extractor.extract_from_chunk` 单块失败"跳过"是**对的设计**，
  但**每一块都失败**时，"全部跳过"与"文档确实没有实体"结果完全一样（都 0/0），
  而 `ingest.py` 只在**整块抽取抛异常**时才降级为 `partial` → 那个分支永远不触发。
- 修法：`extract_from_chunks` 在**全部块都失败**时抛 `ExtractionFailed`
  → 下游**已有的**降级路径接管（`status=partial` + 降级日志，向量仍写入 = 合法降级）。
  部分块失败**不抛**（其余块的产出仍然有效），只记汇总 warning。
  ⚠️ `extract_from_chunk` 的公共契约（失败返回空结构、不抛）**不许动**（有既有测试依赖）——
  需要"成功与否"信号时走内部的 `_extract_one`。
- 守卫：`tests/test_extraction_failure_status_guard.py`（11 条）。

**② 验证工具的兜底还原只认"自己的残留"**

`scripts/dev/verify_e2e_catches_regressions.py` 的兜底还原曾把
**别人在我运行期间写的改动**按启动快照覆盖掉 —— 而启动快照恰好 == HEAD，
于是 `git status` 干净、`git diff` 为空 → **零信号**（实测：另一会话 5 个在途文件被抹）。

- 现在的判据（`_restore_leftover_mutations`）：
  当前字节 == 我写下的变异态 ⇒ 是我的残留 ⇒ 还原；
  当前字节 == pristine ⇒ 本来就没脏；
  **两边都不等 ⇒ 有人改过 ⇒ 只报告，绝不写回**。
  为此 `_mutate` 会登记 `MUTATED_SNAPSHOTS`（变异态字节）——
  没有这张表就分不清"我的残留"与"别人的改动"。
- ⭐ 那行 `⚠️ 以下文件未还原, 正在恢复` 曾经是**事故报告**而不是警告 ——
  它点名的文件恰恰是"别人的在途改动"。现在它只列**我的**残留；
  别人的改动走新的 `ℹ️ 以下文件在运行期间被改过（不是我改的, 不动它们）`。
- 守卫：`tests/test_mutation_script_restore_scope_guard.py`（5 条）。
- ⭐ 推论：**会临时改写文件的工具一律在隔离 worktree 里跑**
  （`git worktree add --detach`），主工作区一行都不碰 ——
  这不只是"别互相污染"，是**别互相摧毁**。

**③ 假 LLM 的剧本要覆盖 E2E 依赖的每条链路，且特征串取自产品常量**

假 LLM 原来只按**工具名**匹配剧本，而图谱抽取是**无 tools 的普通 invoke**
→ 永远命中不上 → 回纯文本 → 每块都 JSON 解析失败 → 抽取零产出。
症状极像"产品抽取坏了"，真相在测试基础设施里（与"工具名拼错 → 风险闸失效"同族）。

- 现在按 **system 提示词**匹配（`ScriptedTextReply`），阻塞与流式两条路径都接上。
- ⭐ 特征串**必须取自产品常量**（`EXTRACT_SYSTEM_PROMPT` 首行），手抄会静默失配：
  产品提示词一改 → 假 LLM 匹配不上 → 症状又变成"产品坏了"。
  守卫断言的是"**等于**产品首行"而不是"是子串" —— 只验子串的话，
  手抄一个前缀照样通过（实测变异验红时就是这么漏的）。
- ⭐ 只修产品不修假 LLM 会让 fullstack 档"变绿"却**变成橡皮章**：
  那条用例的断言是 `if status == "ok": 要求计数 > 0`，
  status 变 partial 就跳过断言 → 图谱写入路径反而没人验了。

### 28. ⭐ 跨进程读写文件，路径必须由**被测那一侧**产出（2026-10-22 实测并修复）

**E2E 是两个进程，两套环境。**

- 被测进程（uvicorn 子进程）：env 由 `backend/tests_e2e/conftest.py` 注入，
  数据路径全部指向 pytest 临时目录。
- 测试进程（pytest 本体）：env 来自 `backend/.env` 与调用方环境变量，
  **同样的字段解析出的是另一个位置**（很可能是**生产**）。

⇒ **凡是"读写被测进程写出的文件"，路径必须由被测侧显式产出**，
不许在测试进程里用自己进程的 `settings.*` 推断。

- **踩过的两个实例（同一个文件里两次）**：
  ① SQLite：用例用 `settings.SQLITE_PATH` 改库 → 改的是**生产库**
     （`tests_e2e/test_e2e_fullstack.py:421-429` 留了当时的注释）；
  ② BM25：用例用 `settings.BM25_INDEX_PATH` 读索引 → 读到**生产索引**
     （断言照样过 = **假绿**，还碰了生产数据），两条路径不一致时直接
     `FileNotFoundError`。
  ⭐ 两次长得不一样、看着不像同一类问题 —— 所以**修完一个实例要问
  "还有哪些实例"**，而不是"这个改好了"。
- **修法**：`tests_e2e/conftest.py` 的隔离路径**只算一次**（单一真相源），
  子进程 env 与 fixture 暴露的权威路径引用**同一个变量**；
  `e2e_server` 命名空间暴露 `bm25_index_path` / `sqlite_path` /
  `checkpoint_db_path` / `upload_dir`，用例一律从这里取。
- **守卫**：`backend/tests/test_e2e_path_isolation_guard.py`（5 条）。
  ⭐ 用 **AST** 扫描而不是字符串扫描 —— 用例里有一段注释**正是拿
  `settings.SQLITE_PATH` 当反面教材**讲坑的，字符串扫描会误报。
- ⭐ 由此引出一条通用纪律：**"测试通过"要能回答"验的是哪一份数据"**。
  一条断言如果可能在**另一份文件**上照样成立，它就同时是**假绿**和**越界读**。

### 29. ⭐ 同一份规则只能有一个出处；降级要"看得见"；变异锚点不许以 `$` 结尾；替身必须打在**活模块**上（2026-10-23 批次 7-L）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

> ⚠️ 编号说明：本批最初按"下一个字母"取名 7-J，**提交后**发现同伴会话已把 7-J
> 用在「虚拟办公室」、7-K 用在「脚本编码」⇒ 本批顺延为 **7-L**（批次号是
> 共享命名空间 ⇒ 取号前先 `git log` 看一眼已被占用哪些）。
> ⚠️ 已提交的**前四笔** commit message 里写的仍是 "7-J"（同伴已在其上提交，
> 改历史风险大于收益 ⇒ 不重写，**以本条与 CHANGELOG 的 7-L 为准**；第五笔起已写 7-L）。

**① 同一份规则（prompt 里的约束/契约）只能有一个出处**

- 病灶（审计 P5）：员工 prompt 里"必须调用工具，不许只口头说已经办好了"这条
  规则**写了两遍**，而且**措辞还不一样**（另一处写的是"不要只口头描述已经做了"）。
  ⇒ 改一处漏一处 = 某个路径悄悄不守；员工同时有业务系统与工具时，
  **拼出来的 prompt 把同一条规则说两遍**。
- 修法：规则收成**唯一常量** `app/agents/employee_prompt.py::TOOL_CALL_CONTRACT`，
  两处都引用它；`_system_block` 只说"接入了什么"，不再复述规则。
- ⭐ **判据按"会不会进 prompt"算，不按"源码里有没有这个字面量"算**：
  注释里引用旧措辞（在讲为什么改）**不算副本**；守卫因此用 **AST 取代码里的
  字符串常量**（剔除 docstring），而不是数文本出现次数。
- ⭐ **延伸**：规则**只在它可执行时**出现 —— 没有工具时不说"必须调用工具"
  （那是给模型一条**无法执行**的指令，与 §4「契约指向不存在的段落」同族错误）。
- 守卫：`backend/tests/agents/test_employee_prompt_single_source_guard.py`（13 条）。

**② 降级要"看得见"，不只是"可计算"**

- 病灶（审计 P7）：工具循环降级（`bind_tools` 失败 → 退化为单趟作答）此前
  **只有一行 warning** ⇒ 用户的答案"看起来完全正常"，而这一轮**一个工具都没调**
  ⇒ 而员工 prompt 里恰好写着"必须调用工具" ⇒ 用户拿到的答案可能在描述一件
  **从未发生**的事。
- 修法两步：① 降级落进 `degradations` 侧车（**唯一**降级通道，见 §14）；
  ② 降级摘要进 **span meta** ⇒ `/api/traces` 读得到。
- ⭐ **不另开 `tool_loop_degraded` 布尔字段**：那会是同一件事的**第二个真相源**
  ⇒ 迟早不同步 ⇒ 违反 §27「状态字段不许撒谎」。
- ⭐ **长生命对象不许挂实例级状态**：员工 agent 实例随图编译一次就长期复用 ⇒
  降级必须沿**返回值**流回节点（state 是唯一安全的载体），否则会**跨请求泄漏**。
- 守卫：`backend/tests/agents/test_tool_loop_degradation_visibility_guard.py`（12 条）。

**③ 变异锚点的正则不许以 `$` 结尾（CRLF 仓库）**

- 症状：锚点**命中 0 次** ⇒ 那条变异是**空操作** ⇒ 它会以"守卫没抓到"的面目
  **静默消失**（§24 的同族，且更隐蔽：空操作不报错）。
- 根因：`.gitattributes` 规定 `*.py text eol=lf`，但**工作区**里随时可能是
  CRLF（任何写盘的工具都可能改行尾）⇒ 多行模式下 `$` 只在 `\n` 前匹配，
  中间那个 `\r` 就把锚点挡掉了。
- 修法：锚点**不带行尾 `$`**（或用 `\r?$`）；⭐ 并且**每次改完注册表都要跑校验**：
  命中数必须**恰好 1** + 替换后仍可编译 + 无重复登记
  （`%TEMP%\vrstaff_validate_registry.py` 这类校验脚本必须自己先跑通）。
- ⚠️ 反向的同款坑：校验脚本自己也会误报（前端用例路径是**相对 `frontend/`**
  解析的，不是相对仓库根）⇒ **校验器的判据也要被质疑**，别把它的结论当事实。

**④ 守卫的替身必须打在"活模块"上 —— 断言失败时先问"替身装上了吗"**

- 症状（2026-10-23 实测）：守卫断言"研究员路径没有降级记录"，看起来像
  **生产没留痕**（P7 的病灶复发）⇒ 实则**替身根本没装上** ⇒ 这是**假红**，
  而且根因离症状极远。
- 根因：`backend/tests/conftest.py::_reset_app_modules` 在**每个测试前**把
  `sys.modules` 里的 `app.*` **整个清掉**（防上一个测试的 fake state 污染
  下一个）⇒ 守卫文件在**模块级** import 到的 `employees` 是**会被丢弃的旧
  模块对象** ⇒ `monkeypatch` 打在那份旧对象上 = **打空** ⇒ 被测代码在
  **调用时**解析全局名时拿到的是**新实例** ⇒ 真检索 / 真 MCP 工具被调到了
  （日志里能看到 graph_rag / weknora / milvus 的真调用）。
- 修法：守卫**不在模块级** import 被测对象，改成每个测试**现取活模块**
  （fixture）；跨模块的替身要注意**取模块的顺序** —— 先取 `employees`，
  再 import `deep_employee` ⇒ 后者顶层的
  `from app.agents.employees import BaseEmployeeAgent` 才会拿到**同一份**
  （已被 monkeypatch 的那份）⇒ 基类方法解析到同一份全局名。
- ⭐ **通用判据**：断言失败时**先问"替身装上了吗"，再问"生产对吗"** ——
  这两个问题的顺序反了，就会把"测试写错了"当成"产品有 bug"去改产品
  （本次差点把产品改回去）。
- ⭐ 鉴别法：日志里出现**真链路**的调用（真检索 / 真 MCP / 真网络）⇒
  是"替身没装上"，不是"产品没走那条路"。

**⑤ 「没红」与「没跑到」必须能区分（返回码非 0 有三种含义）**

- 场景（2026-10-23 实测）：变异脚本判「这条变异把文件改坏了（所以守卫根本没跑）」
  时，看的是**跑器返回的尾部窗口**，而标记词（`Transform failed`）常落在窗口
  **之外** ⇒ 判定失明 ⇒ 一条「文件被改坏、守卫**一句断言都没执行**」的变异
  被记成「✅ 变异后变红」= **假红**。
- ⭐ 根因之一更朴素：**替换串必须是该语言的合法语法** —— 那条前端变异用了
  **Python 风格的 `#` 注释** ⇒ TypeScript 语法错误 ⇒ esbuild 转译失败
  ⇒ vitest 收集到 **0 个用例** ⇒ 守卫没跑。
- 修法：① 判定放到**跑器**里做（那时完整输出还在手上），结论用**哨兵前缀**
  到窗口上；② 判定抽成**纯函数**（`_window_with_broken_flag`）⇒ 可被守卫直接断言。
- ⭐ **通则**：`rc != 0` 有**三种**含义 ——「守卫抓到了」/「守卫没跑」/「变异自己坏了」
  ⇒ **只有第一种**才叫「守卫能红」⇒ 任何"跑一遍看返回码"的判定都必须三态化。
- ⭐ **我自己也踩了同款**：第一次证明「新守卫能红」时，探针只看 `rc != 0`，
  而那次 rc=4 是 `file or directory not found`（守卫文件还没进副本）
  ⇒ 守卫根本没跑 ⇒ 我差点把「没跑到」报成「能红」。
- 守卫：`backend/tests/test_mutation_broken_detection_guard.py`（5 条，已实跑证明能红）。

### 30. ⭐ 配对信息不许由两个平行数组拼出来；未知码原样显示；白面容器上的凹陷面不许用 `--bg-subtle`（2026-10-23 批次 7-M）

**① 两个平行数组不能当配对用**

- 场景：降级侧车 `degradations` 落进 span meta 时，最早给的是两个**扁平数组**
  （`degradation_stages` / `degradation_reasons`），且两者是**各自独立**产出的。
- ⇒ 一条**只有 reason 没有 stage** 的记录，会让 `reasons` 比 `stages` 长 1
  ⇒ 下游 `zip(stages, reasons)` 就是**张冠李戴**：把「一条没标阶段的降级」
  报成「工具循环降级」⇒ 排查者被**带偏**（看见了，但看见的是错的）。
- 修法：后端**逐条**产出配对记录 `degradation_entries: [{stage, reason}]`，
  扁平数组由它派生（只是聚合用的，不许拿来配对）；
  前端**只**从配对记录读；库里**已存**的旧行没有这一项 ⇒ 前端退化成
  「两栏分列」，**绝不硬配**。
- ⭐ **通则**：**凡是要"两两对应"的信息，就必须以配对形态落库/落盘** ——
  两个平行数组只在"只做集合统计"时才安全。
- 守卫：`backend/tests/observability/test_degradation_pairing_guard.py`（7 条）+
  前端 `frontend/tests/traceDegradation.test.tsx`（11 条），均已实跑证明能红。

**② 未知码原样显示，前端不许猜**

- 降级的 `stage` / `reason` 是**后端的码**；前端维护一张码表做中文标签。
- ⇒ 码表漏一个就**原样显示那个码**，**不许**猜一个"看起来对"的中文 ——
  猜错等于**编了一个不存在的降级原因**，比显示原始码更糟。
- ⭐ 同族：「没数据显示成"—"而不是 0」（B-5）—— 都是"不替后端编结论"。

**③ 白面容器上的凹陷面不许用 `--bg-subtle`**

- 浅色主题下 `--bg-subtle` 就是白（`#FFFFFF`），而抽屉/面板底也是白
  ⇒ 拿它当凹陷面 = **白卡涂白，等于没画**（只剩一根发丝边）。
- ⇒ 凹陷面（代码块 / 错误框 / 次级面板）一律 `var(--bg-hover)`
  （见 `styles/tokens.css` 纪律 2）；`--bg-subtle` 只用于**浮在灰画布上的卡片**。
- 守卫：`frontend/tests/traceDegradation.test.tsx`（扫白面容器里不许出现
  `background: 'var(--bg-subtle)'`）。

**④ ⭐ 判据不许扫全文：「自己写的标记词」会出现在自己的断言里**

- 场景（2026-10-23 批次 7-M 实测）：变异脚本判「这条变异把文件改坏了
  （所以守卫根本没跑）」，做法是**全文扫描**一组标记词。
  而标记词里有哨兵 `[变异把文件改坏了]` —— 守哨兵的那个守卫，pytest 会把
  **常量的 repr** 一并打进失败输出（`where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL`）
  ⇒ **它把自己判成「文件坏了」** ⇒ 明明红了 2 条断言，却被记成
  「守卫根本没跑」⇒ 那条变异不算数 ⇒ **整轮 rc=1**。
- ⭐ 通则：**凡是"靠输出里的某个词"下判据的工具，都必须问一句
  「这个词会不会出现在我自己的断言/日志里」** —— 会的话，它就是一颗地雷。
- 修法（三条同时做，缺一不可）：
  1. **哨兵只靠前缀判定**（`out.startswith(...)`），**不做全文扫描** ——
     哨兵是**跑器自己加的前缀**，不是证据；
  2. **判据顺序**：先看**跑器自己的失败计数摘要**
     （pytest `2 failed, 300 passed` / vitest `Tests  1 failed | 22 passed`）
     ⇒ 有失败计数 ⇒ 就是**守卫红了**，哪怕断言文案里出现了标记词；
  3. 「文件坏了」与「守卫红了」的分判抽成**纯函数**
     `_classify_mutation(failed, out) -> "broken" | "red" | "green"`。
- ⭐ 顺带一条：**探针/仪表盘也会犯同一族错** —— 我自己的探针第一次判
  「这条变异能红」时，用的也是"扫输出找标记词"，于是把一条**真断言红**
  判成「变异自己坏了」⇒ **复用产品里的那个纯函数**才是正解。
- 守卫：`backend/tests/test_mutation_broken_detection_guard.py`（8 条）；
  变异登记 +3（注册表 143 → **146**），三条都实跑证明能红。

### 31. ⭐ 静默跳过比失败更危险；子集结论不许自称「全部」；变异脚本优先在隔离副本里跑（2026-10-23 批次 7-O）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

> ⚠️ **批次号更正**：本批的**代码提交** `5176076` 的提交信息里写的是「批次 7-N」——
> 那时同伴的办公室批次（也是 7-N）尚未落库，两个批次**撞号**了。
> 办公室那批从 2026-10-22 就在进行（更早）⇒ **本批以 7-O 为准**，
> 代码提交信息**不改**（不重写已提交历史），以本文与 CHANGELOG 的 7-O 为准。

**① 「不适用就跳过」必须配一条会红的守卫**

- 场景（2026-10-23 批次 7-N 实测）：同伴新增的一条变异锚点写成
  `' office-badge-breathe'`（引号后多一个空格），代码里是 `'office-badge-breathe'`
  ⇒ 锚点**命中 0 次** ⇒ 该条被判成「本 checkout 不适用」而**跳过**
  ⇒ 症状（「一切正常」）与「变异写错了」**完全一样**，没有任何报错
  ⇒ CI 的「0 跳过」闸门会红，但**没人知道是哪一条**。
- ⭐ 通则：**任何"不适用就跳过"的判据，都必须配一条会红的常驻守卫** ——
  否则「跳过」与「通过」在症状上无法区分，等于把一条性质**静默地**丢在验证之外。
- 修法（三条同时做）：
  1. 脚本新增 `--check-anchors`（**只校验清单本身，不跑测试**）：
     锚点**恰好命中 1 次** / 目标文件在 / 用例文件在 / `.py` 替换后仍能编译；
  2. 新增常驻守卫 `backend/tests/test_mutation_registry_guard.py`（7 条）：
     R1 真清单必须健康；R2 **反向自检**（造坏条目必须报出问题、造好条目必须**不**报）
     ⇒ 判据自己坏了它会红，而不是永远绿；
  3. **命中 0 次**与**命中 ≥2 次**都要算问题 ——
     后者意味着「变异落到哪一处全靠谁先出现」＝ 不可复现。
- ⭐ 这道检查当场抓到了**我自己**的两处漂移（前瞻没算上中间的注释行 /
  被改形态的那一行没同步）—— 而静默跳过是**抓不到**这两类错的。
- ⚠️ 替换串里的类名也要**逐字对齐**：类名带前导空格时
  `classList.contains('office-badge-breathe')` 仍为 false ⇒ 守卫看不见这次变异
  ⇒ 变成「改了但仍绿」。

**② 子集结论不许自称「全部」**

- `--only=<子串>` 只跑清单的一个子集时，结论段若照旧说
  「全部守卫都证明了自己能红」⇒ 那是 **claim > evidence**：
  没跑的那些守卫本轮**没有被验证**，说「全部」等于替它们背书。
- ⇒ `_render_conclusion` 加 `subset_label`：子集结论**自己声明是子集**
  （「本轮**子集**（xxx）里的 N 条守卫都证明了自己能红 —— ⚠️ 这是**子集**结论, 不代表全量」）。
- ⭐ 通则：**任何只验证了一部分的结论，都必须自己报出它是哪一部分** ——
  否则「少跑了」会被读成「都跑了」。

**③ 变异脚本优先在隔离副本里跑**

- 场景（2026-10-23 批次 7-N 实测）：我在**主工作区**跑 `--only` 探针，
  脚本正在原地改 `frontend/src/stores/office.ts`
  ⇒ 我 `git diff` 时看到的是 `if (seq === overviewSeq) return  // 变异: …`
  —— **变异态**就在我的提交窗口里，差一步就提交进去。
- ⇒ **提交前必须逐字看自己那几个文件的 diff**，不能只看 `git status` 的文件名
  （文件名会变，但内容是别人的；「文件名没变」不等于「内容没变」）。
- ⇒ 更稳的做法：**变异验证只在隔离副本（worktree）里跑** ——
  主工作区跑 ⇒ 一旦被硬杀（Windows 上 `task_stop` 是硬杀，Python 的 `finally` 不执行）
  变异态就**留在**工作区。
- ⚠️ 与上文「跑变异脚本前后的工作区纪律」的关系：那节讲的是**在主工作区跑**时的
  留底 / 还原 / 复核；本条是**更优先**的做法 —— 能用副本就别在主工作区跑。

**④ 变异脚本**没有 argparse** ⇒ 未知参数会被静默忽略并整轮开跑**

- 事实（2026-10-23 实测）：`backend/scripts/dev/verify_e2e_catches_regressions.py` 里
  **没有** `argparse` / `parse_args`；它只手写认两个参数：
  `if "--check-anchors" in sys.argv` 与 `[a for a in sys.argv if a.startswith("--only=")]`。
  ⇒ 传任何**其它**参数（例如 `--shard=2`、`--limit 5`）⇒ **全部被忽略** ⇒
  **整轮照跑**（不是"按参数跑子集"）。
- 症状最坏的一种：人以为跑了个 5 条的小子集，结果**整轮 160+ 条**跑了 40 分钟
  （同伴会话实测踩到，只能紧急停任务）—— 而**屏幕上没有任何"参数不认识"的提示**。
- ⇒ 纪律：**跑之前先确认脚本认哪些参数**（`grep -n 'sys.argv' <脚本>`），
  不要凭「别的工具有这个参数」就传。
- ⇒ 真正的解法是给脚本加**显式 argparse + 未知参数报错**
  （`parse_args()` 遇未知参数直接退出），这是下一批的候选；
  ⚠️ 加了分片参数后还有一条（同伴 2026-10-23 提醒）：
  **每个分片都要能独立判定「基线真的跑起来了」** —— 三态契约在分片下更容易被绕过
  （例如「第 2 批」因跑器缺依赖而静默空跑，而整轮仍报「全红」）。

### 32. ⭐「文件在变异清单里出现过」≠「这个文件里每条守卫都被证明过」；JSX 里只有**文本节点**不能带 `//` 注释（2026-10-23 批次 7-P）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

**① 覆盖度自检是**文件级**的 ⇒ 同文件里没被引用的守卫仍然无人证明**

- 场景（2026-10-23 批次 7-P 实测）：同伴 7-N 把前端守卫分成两份
  （`officeScene.test.tsx` 守画面 / `virtualOffice.test.tsx` 守数据与页面）。
  7-O 把「数据通路」补进了变异基线，但**页面层**那几条
  （概览失败错误态 / degraded 横幅 / 空名册空态 / 点击工位→抽屉 / 键盘可达）
  **一条都没有对应条目** ⇒ 把实现删掉**一条都不会红**。
  ⚠️ 顺带纠一个口径：同伴记的是**主题级** 5 条，**`it()` 级**不止 5 条
  （degraded 横幅就拆成 2 条 `it()`）⇒ 谈覆盖度必须先说清**按什么粒度数**。
- 而自检工具 `_check_registry_freshness()` 报的是**文件级**：
  「这个守卫文件在清单里出现过没有」⇒ 一个文件只要有**一条**条目引用它，
  就算「已覆盖」⇒ **同文件里没被引用的守卫它看不见**。
- ⚠️⚠️ **它的扫描范围比想象中窄**：它只扫**后端** `tests/` 下的 **Python** 文件
  ⇒ **前端守卫文件整个在它的视野之外**
  （2026-10-23 实测：41 个前端测试文件 / 387 条用例，进清单的只有 **3 个文件 / 53 条**）。
  ⇒ 「没被发现」有两种：**没命中**与**看不见** —— 报「已覆盖」前先问这两句。
- ⭐ 通则：**粒度不够，检测就是假的** —— 覆盖度自检的粒度必须**对齐**要证明的粒度。
  判据：问一句「**这条守卫本身**被哪条变异条目证明过？」，
  而不是「**这个文件**在清单里出现过吗？」
- ⇒ 补法有两条：
  1. **按条目粒度盘点**（哪个守卫文件被引用了几次 / 文件里有几个 `it(`），
     差值就是「没人证明」的**候选**；
  2. ⭐ **要确证就别推断** —— 把每条变异**真的施加一遍** + 跑测试框架的 **json reporter**，
     读出**具体哪几个用例**变红 ⇒ 得到「用例 × 变异」矩阵
     ⇒ 没有任何一条变异能弄红的就是「无人证明」的**确证**。
     ⚠️ 自检：源码里数出来的用例数必须等于测试框架报的用例数，不等即中止。
     ⚠️ 键要用用例**标题**（不含 describe 前缀），否则两个集合永远对不上。

**② 变异替换串落在 JSX 里时，`//` 注释的容错度**实测**过（2026-10-23 批次 7-P）**

- ⚠️ **JSX 文本节点**里写 `// 注释` ⇒ 它**会被当字面量渲染出来**
  （JSX 文本不是 JS；实测 esbuild 输出的 children 就是字符串 `"// 变异: …"`）
  ⇒ 界面上多出一串「// 变异: …」⇒ 文本节点里只能给**纯文本**替换。
- ⭐ **JSX 属性表**里写 `// 注释` ⇒ **合法**（实测 `exit 0`，注释被丢弃）
  ⇒ **不会**转译失败、**不会**造成假绿；
  但代价是注释**不留痕迹** ⇒ 事后看 diff 看不出变异点 ⇒ 排查变难。
- ⇒ 三种位置的写法各不相同，别互相照搬：
  | 位置 | 能带 `//` 注释吗 | 实测结果 |
  |---|---|---|
  | 普通 JS 语句（函数体、`if` 行） | ✅ 可以 | 正常 |
  | JS 表达式容器 `{…}` 里的 JS（`{cond && (` 之后） | ✅ 可以 | 正常 |
  | JSX 文本节点 | ❌ 会**渲染**出来 | children 变成字面量 |
  | JSX 属性表 | ✅ 合法（但痕迹消失） | 注释被丢弃，`exit 0` |
- ⭐ **「假绿」防线不在替换串的写法上**，在脚本的**三态判定**：
  `_classify_mutation()` 靠 `_BROKEN_SENTINEL` 把
  「变异把 `.tsx` 改坏 ⇒ 收集期就炸 ⇒ 守卫一句断言都没执行」
  与「断言失败 ⇒ 守卫真的能红」**分开** ⇒ 前者记成「变异**自身**把文件改坏了」，
  **不算**「守卫能红」（`_mutate()` 只对 `.py` 做 `compile()` 预检，`.tsx` 靠这层兜）。
- ⚠️ 锚点里遇到**中文全角引号**时，用 `.` 吃掉它（`当前显示的是.状态未知.`）——
  逐字转义那对引号既难读又易错（打错一个字符就是「命中 0 次」的静默跳过）。

**③ CI 的失败上限不许由散文决定；它的「条数」必须从**注册表**数出来（2026-10-23 批次 7-P）**

- 场景：`ci.yml` 里 `test-guard-effectiveness` job 的 `timeout-minutes` 是那个 job
  **唯一**的失败上限，而它的**唯一依据**是一段**注释里的散文** ⇒ 既没人验过，
  又成了下一个人拿它当依据的东西（**自我强化**）。
  ⇒ 实测翻车：注册表 129 → 164 条之间没人重算 ⇒ 按它自己那条式子算出来的下限
  （**344 分钟**）**已经超过现值 200** ⇒ job 会被 kill ⇒ **一条失败断言都没有**，
  只有超时日志 ⇒ 看的人会误判成"某条变异没抓住"，而真相是"门禁根本没跑完"。
- ⭐ **代价是不对称的**：卡太紧 ⇒ 误判（超时与"没抓住"长得一样）；
  给得宽 ⇒ 只是 CI 多跑几分钟 ⇒ 所以宁宽勿紧。
- ⚠️ **每条成本不是常数**：注册表里那 **20 条前端守卫类**变异跑的是 vitest
  （启动成本比单跑一个 pytest 文件高一个量级）⇒ 每条均值从 0.15 分钟涨到
  **0.23 分钟** ⇒ **条数不变时每条成本也会变** ⇒ "每条秒"必须随**条目构成**重测。
- ⇒ 处置（本批已做，提交 `7333158`）：
  1. 上限按实测重算（200 → **350**）；
  2. 散文之外加一段**机器可读**的 `@budget` 块（`entries` / `baseline_seconds` /
     `per_entry_seconds` / `safety_factor`）；
  3. `backend/scripts/dev/ci_timeout_budget.py`：**条数按 AST 从变异注册表数出来**
     （注册表 = 唯一真相源，不是注释里的数）⇒ 加了条目却没改预算 ⇒ **秒红**；
  4. CI 里加一步校验，**放在跑变异之前** ⇒ 失败是秒级的，
     而不是烧完 40 分钟之后才发现。
- ⭐ **fail-closed**：预算块缺失 / 条数数不出来 ⇒ **红**，不是放行。
  ⇒ 返回 0 会让「预算对不上」变成「预算正好」。
- ⚠️ **上限不能无限往上抬**：344 分钟已经**逼近**平台单 job 的时长上限
  （平台上限**未联网复核** —— 离线作业时需人工到 CI 后台确认）⇒ 再抬不是出路
  ⇒ 该**分片**（前置：给变异脚本补 argparse，见 §31④；且每个分片都要能独立判定
  "基线真的跑起来了" —— 三态契约在分片下更容易被绕过）。
- ⚠️ **新的门禁形态也要过「能红」这一关**：这条守卫是 **CI step 形态**
  （不在 pytest 里 ⇒ **不在变异注册表的覆盖范围内**）⇒ 用**反例**自证
  （上限改小 / 条数改旧 / 预算块删掉，三种都必须红）⇒ 下一批升级成 pytest 形态
  并登记变异条目。
- ⭐ 通则：**凡是把「人肉维护的常数」当依据的检查 ⇒ 那个常数要么能被机器算出来，
  要么旁边就得有一条会红的守卫盯着它。**

**Apply when**:
- 给「已经有守卫、但没人证明它能红」的文件补变异条目时
- 写变异替换串、且目标落在 `.tsx` / `.jsx` 里时
- 看到覆盖度自检报「已覆盖」就想据此下结论时（先问它报的是哪个粒度）
- 改 CI 里任何 job 的 `timeout-minutes` 时
- 给变异注册表**加条目**时（⇒ 必须同时重算预算，否则 CI 会红）

### 33. ⭐⭐ 「门禁变强了」≠「门禁在跑」；触发条件里的分支名也是**配置**（2026-10-23 批次 7-Q）

**① 「门禁在跑」没有任何本地检查能证明**

- 场景（2026-10-23 实测）：`ci.yml` 的触发条件是
  `push/pull_request: branches: [main, develop]`，
  而本仓**实际存在的分支是 `dev` 与 `master`** ⇒ 那两个名字**都不存在**
  ⇒ 这份工作流**从来没被触发过** ⇒ 前 7 个批次加固的 CI 闸门
  （跳过闸门 / AST 数条数 / 超时预算守卫）**全部从未执行过**。
- ⚠️ 而**症状是「什么都没有」**：CI 不跑 ⇒ 没有红、没有绿、没有日志
  ⇒ 与「CI 跑了但门禁没抓住」**长得完全一样** —— 这就是它能藏 7 个批次的原因。
- ⭐ 通则：**「门禁变强了」与「门禁在跑」是两件独立的事** ——
  后者**没有任何一条本地检查能证明** ⇒ 能证明它的只有一件事：
  **看 CI 后台的运行记录**（有没有 run、什么时候、有没有红）。
  ⇒ ⇒ 门禁类改动之后，**要去 CI 后台确认它真的跑过**，别只看本地全绿就收工。

**② 触发条件里的分支名也是配置，它也会「写错但没人报错」**

- 与变异锚点写错是**同一族问题**：症状（一切正常）与真相（根本没跑）**无法区分**。
- ⇒ 改触发条件前先核远端到底有哪些分支：`git ls-remote --heads origin`
  （⚠️ `git branch -a` 只反映**最后一次 fetch** 的结果 —— 实测本机那次 fetch
  已是 18 天前 ⇒ 结论只能限定在「那个时点」）。
- ⇒ 真实存在的分支**必须写进去**；不存在的名字留着无害，但要注明它是"防远端后来加"。

**③ CI 成本有三类约束，别只算「单 job 跑不跑得完」**

| 约束 | 解法 |
|---|---|
| 单 job 时长上限 | 抬 `timeout-minutes` / **分片** |
| **月度构建配额** | **降跑频次**（`schedule` / `workflow_dispatch`）或买分钟 —— ⚠️ **分片不省总机时** |
| 单条成本（每条变异多少秒） | 降单条成本（换更便宜的验证方式） |

⇒ ⭐ **「分片」不是银弹** —— 它只解决第一类。
⇒ 重活整轮（本项目 ≈ 43 分钟本地、CI 更慢）**不该每次 push 都跑**；
⇒ 判据取「**合并前**（PR 到主分支）+ **手动**」。

**Apply when**:
- 改 `.github/workflows/` 里任何 `on:` / `if:` 时
- 加完 CI 闸门、看着本地全绿就以为「门禁生效了」时
- 估 CI 成本 / 决定某个 job 该跑多频繁时

### 34. ⭐ CLI 参数不许"静默忽略"；要能分片，就先把切片逻辑抽成**纯函数**（2026-10-23 批次 7-R）

**① 参数写错 ⇒ 必须是秒级失败，不是"白跑一轮"**

- 场景：变异脚本原先手写 `if "--check-anchors" in sys.argv` + 手扫 `--only=`
  ⇒ **任何拼错的参数都被忽略** ⇒ 然后**整轮开跑**（本机 ≈ 43 分钟）
  ⇒ 症状（"跑完了"）与真相（"跑的不是你以为的那一片"）**无法区分**。
- ⇒ **CLI 一律用 argparse**：未知参数 ⇒ 退出码 2 + 用法提示 ⇒ 秒级失败。
- ⭐ 通则：**「没有症状」不等于「没有代价」** —— 参数写错这件事的代价是 43 分钟，
  而它**从不报错** ⇒ 所以能一直躺着（§31④ 记过，两批之后才修）。

**② 断言「脚本文件被改成什么样」必须走子进程**

- ⭐ **进程内 `import` 拿到的是变异前的模块**（导入发生在变异**之前**）
  ⇒ 断言进程内的函数 = 断言旧代码 = **永远绿**。
- ⇒ 需要观察"文件当前长什么样"的断言 ⇒ 走**子进程**跑真脚本
  ⇒ 本项目为此给脚本加了 `--list-selection`（只列出会跑哪些条目，只读、不变异）。

**③ 要能分片，就先把切片逻辑抽成纯函数**

- 清单定义在 `main()` **函数体内部** ⇒ 模块级取不到 ⇒ 想单独测它就必须先抽出来。
- ⇒ `_parse_shard` / `_select_entries` 抽成**模块级纯函数**（无副作用、无 IO）
  ⇒ 守卫可直接 import 并断言性质，**不必跑整轮**（整轮 43 分钟，用来测一个切片函数太贵）。
- ⇒ 抽出来之后「分片不重不漏」才是**可断言的性质**，而不是"看起来对"。

**④ 分片的三个语义要求**

- 每片**基线跟着本片走** ⇒ 每片能独立判定"基线真的跑起来了"
  （三态契约在分片下更容易被绕过：第 2 批因缺依赖静默空跑，而整轮仍报"全红"）；
- 每片**必须带非空标签** ⇒ 否则结论自称"全部"（谎报）；
- 非法规格 **fail-closed** ⇒ 悄悄按全量跑会让那一片谎报自己覆盖了全部。

**⑤ 轮转 > 连续切片**

- 连续切片会把昂贵条目（前端 vitest 那批在注册表末尾）整块堆进同一片
  ⇒ 某片明显更慢 ⇒ 上限按最慢那片算 ⇒ 白留余量。
- ⇒ 7-R 实测（片 1/3，56 条）：基线 268.9 秒 + 变异 587.9 秒
  ⇒ 该片按系数 8 需要 **115 分钟**上限 ⇒ 远低于平台 360 分钟的天花板 ⇒ **分片确实能装下**。

**Apply when**:
- 给任何**长跑**脚本加参数时（先问一句「参数写错会怎样？」）
- 写"针对某个脚本自己的变异"时（⇒ 守卫必须走子进程）
- 把一个大集合切分成多份处理时

### 1. ⭐⭐ 自审批守卫 vs 身份双口径（安全级，实测被击穿）

- 事故：审批单 `requested_by` 存量两种口径（username `admin` / user_id
  `user_admin_seed`），API 层只传 `user.id` 做字符串等值比对 → **同一个人
  自己批自己一路绿灯**（浏览器实测：admin 批掉了自己 10-07 发起的单子，
  成功 toast + 审批单被消费 —— 界面、状态、审计全都"正常"）。
- 修法：`self_approval_denied(requester, decider, decider_aliases=())`，
  API 层把 `(user.id, user.username)` **一起摆出来**比对。用户名全局唯一，
  命中任一口径即同一人；合成角色（demo_seed/scheduler）两口径都不命中，照常放行。
- ⭐ 通则：**同一实体有两种标识口径在库里流转时，任何"字符串等值"型守卫
  都必须对"我自己的全部口径"做集合比对**，而不是假设写侧口径统一。
  守卫：`tests/tasks/test_approval.py::TestSelfApprovalDualIdentity`（A7）。

### 2. ⭐ 后端"原样返回"语义 + 前端吞错 = 失败演成成功（两层叠加）

- `decide_approval` 对过期单按 A4 语义**原样返回** `status='expired'`
  （HTTP 200）——后端没错；错在前端：`store.decide` 吞掉一切异常返回 void，
  组件只能无条件弹「已批准」→ 403 自审批、过期单，**全部演成成功**。
- 修法：decide 返回后端定案行且**不吞错**；组件按返回行的 status 分支提示
  （approved → 成功 / expired → 警告 / 异常 → error toast）。浏览器复验：
  点过期单弹「该审批单已过期, 不能再批」。
- ⭐ 通则：**"HTTP 200" ≠ "成功"** —— 返回体里带状态语义的端点，UI 提示必须
  分支到那个状态；store 层吞错 + 组件无条件报喜是最危险的组合。
  守卫：`frontend/tests/approvalDecideFeedback.test.ts`。

### 3. ⭐ "统一 HTTP 客户端"的承诺靠**收口 + 守卫**维持，不是靠注释

- 事故：`api/documents.ts` 裸 fetch + getAccessToken（文件头注释还写着
  "走 client.ts 自动 refresh"）→ token 过期时后端英文 detail
  （"Invalid or expired token"）原样弹给用户。
- 修法：client.ts 抽 `requestRaw`（401 refresh 语义与 request 同源，request
  复用它）；documents.ts 全部改走统一层。**FormData / 二进制响应也要走**，
  不是"JSON 才需要"。
- ⭐ 通则：注释声明的一致性没人检查就等于不存在；要配行为守卫
  （`frontend/tests/documentsAuthRefresh.test.ts`：401→refresh→重发、
  英文 detail 不漏、FormData 不带 JSON Content-Type）。
- ⚠️ 迁移期引入的 `/api/api/documents` 双前缀（requestRaw 自动加 /api 前缀，
  documents.ts 的 BASE_URL 却已含 /api）—— **同一轮回归当轮抓到当轮修**；
  前缀型封装改路径时先问"这个常量现在相对谁"。

### 4. ⭐⭐ 快照过期时，**守卫会跟着快照一起过期**（本批最隐蔽的一课）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 事故：`dagTopology.ts` 是 10-24 的 20 节点 dump 投影；10-26 加第 7 岗
  `front_desk_employee` 后没人重导 —— 画布少一个员工节点、页面写着"20 节点"，
  **而 dagCanvas 守卫照样绿**：它的员工清单是**硬编码 6 岗**，守卫的期望值
  本身就是旧快照的复写。
- 修法：① 重跑 `dump_supervisor_topology.py`（22 节点/62 边）重投影；
  ② 新守卫 `frontend/tests/dagTopologySync.test.ts` 把投影与 .mmd **逐条
  机械比对**（节点集合 / 边集合含 main 标记 / 员工节点数）——
  守卫的期望值改为**派生自真图 dump**，不再手抄。
- ⭐ 通则：**守卫的期望值如果来自上一份快照，它守的是"不变"而不是"对"**；
  新增枚举成员（岗位/视图/节点）必须走"改数据源 → 守卫红 → 更新投影"的路径，
  而不是"改数据源 → 守卫也顺手改一版数字"。
- ⚠️ 配套：docker-compose 的 Neo4j healthcheck timeout 5s → 15s
  （Windows 上 cypher-shell 的 JVM 冷启动 >5s，查询本身成功却被判 unhealthy
  → start.sh 等待循环假死、seed 跑不了）。

### 5. e2e 导航单一入口（`frontend/e2e/nav.ts`）

- 10-26 三栏改版后 9 个 spec 还在点旧 LeftNav 的 `nav-*` testid → 38 条
  连锁超时红（1.6h），**产品零回归**。修法：nav.ts 把"一个视图从哪进"
  （topnav-<view> / 次级下拉 / 工位栏 / 程序化视图的页内真实入口）收成
  唯一函数，spec 里不再手写导航定位器。
- ⭐ 通则：**导航结构改版 = 所有 e2e 的入口失明**；入口映射必须单点收口，
  改版只改 nav.ts。回归从 5/38（1.6h）→ 44/3（9.4min），
  3 条为走查期间并行重导 seed 的环境噪声（单跑全绿）。
- ⚠️ 工具链坑：Playwright 泄漏的 vite/uvicorn 子进程会**握住父管道**让
  `cmd | tail` 永不结束、后台任务"假死"——长跑后台任务落盘日志（`> file`），
  别依赖管道尾巴。

### 1. ⭐⭐ 同一个事实的**两个入口**给出两种说法（文档链）

- 事故：总表「状态」列显示 `error_msg`（红色、**有原因**），而**单文档详情**只显示
  "0 块 · 0 实体 · 0 关系" —— 连"导入失败了"都没说 ⇒ 一次失败被演成"文档是空的"。
- 根因：`DocumentDetailPanel` / `DocumentPermissionModal` / `documentActions` 三个文件
  在 10-29 双模块 IA 之前**全仓零测试引用**（`frontend/tests/` 与 `frontend/e2e/` 都搜不到）。
- 修法：详情面板补 `status === 'error'` 分支（"导入失败" + `error_msg` 原文），
  与总表那一档说同一件事。
- 守卫：`frontend/tests/documentDetailStatus.test.tsx`（组件级：直接摆一份失败文档，
  不必等 20 秒导入流水线）+ `e2e/documents.spec.ts`（浏览器级：断言从**后端真值**推导，
  ⇒ 模型可用/不可用两种环境守的是**同一条契约**）。
- ⭐ 通则：**改版把功能搬了家，就等于给它摘掉了守卫** —— 新挂载点必须同时补测试引用；
  同一事实有多个入口时，它们**必须说同一句话**（`documentActions.ts` 存在的全部理由）。

### 2. ⭐⭐ 乐观更新只改了**内存** ⇒ 用户起的名字刷新就没了（会话自动命名）

- 事故：发第一条消息后，左栏显示的是**首条消息前 20 字**（前端在内存里改的名），
  而 `GET /api/conversations` 里存的仍是 `"新对话"` ⇒ **刷新打回原形**。
- 根因（三层叠加）：① `addMessage` 只改内存；② 后端 `ensure_conversation(..., title=...)`
  用 `INSERT OR IGNORE`，而请求入口处已用默认标题建好行 ⇒ "命名"永远不生效；
  ③ `api/chat.ts::createConversation` **定义了但没人调**（一个读起来"像那条路"的死函数）。
- 修法：**命名规则只留一处**（前端拥有它）—— `addMessage` 记 `pendingTitle`，
  等**拿到响应头**（此刻后端已 ensure 出这一行）后 `flushPendingTitle` 落库；
  后端那两处 `title=message[:20]` 连同参数一起去掉，并注明"不要顺手改成 UPDATE title"
  （两份截断规则迟早漂）。
- ⚠️ 陷阱：**不能在 `addMessage` 里立刻 PATCH** —— 那时后端还没这条会话，必然 404，
  而 `rename()` 吞异常 ⇒ 标题照样丢（且界面看不出异常）。
- 守卫：`frontend/tests/conversationAutoTitle.test.ts`（含**接线守卫**：`chat.ts` 必须在
  拿到响应头**之后**调 `flushPendingTitle`）+ `e2e/chatDegraded.spec.ts`（浏览器级）。

### 3. ⭐⭐ 前端生成的 id 对后端"不存在" ⇒ 改名静默 404（新建会话是本地草稿）

- 事故：「新建会话」是**本地草稿**（前端自己生成 id，后端要等第一条消息走完才 ensure 出
  这一行）⇒ 给它改名 = `PUT /api/conversations/{id}/title` 对着一条不存在的行 ⇒ 404，
  而 `rename()` 吞掉异常 ⇒ 界面上的"改名成功"只是本地乐观更新给的假象，
  **刷新后名字和会话一起没了**。
- 修法（两处配套）：① 后端 `POST /api/conversations` 接受**可选的客户端 id**
  （⚠️ 归属校验必须有：别人的 id ⇒ 409，**绝不顶掉别人的会话**；同用户重复创建 ⇒ 幂等；
  id 形状收窄）；② 前端 `rename` 失败时改成"先把草稿建出来（带本地 id）"。
- 守卫：`backend/tests/test_conversation_create_client_id.py`（5 条）
  + `frontend/tests/conversationRenamePersist.test.ts`（4 条）。
- ⭐ 通则：**允许客户端指定资源 id = 打开一扇必须配锁的门**；
  幂等/归属/形状校验三件套缺一不可。

### 4. ⭐⭐ 查不到的东西渲染成**空白**（"算不出来"被演成"没有"）

- 事故：观测页查一个**不存在的 run_id** ⇒ 后端回 `200 {"spans": []}` ⇒ 前端渲染一个
  **空代码框** ⇒ 用户分不清"这个 run 没有 span"与"这个 run 根本不存在"。
- 这与本项目反复禁止的那一类完全同形：办公室"降级 ≠ 全员空闲"、大盘"节点数不是被降级掉的 0"。
- 修法：`TracePanel` 在 `spans.length === 0` 时给**明确说明**，而不是空代码框。
- 守卫：`frontend/tests/observabilityRunEmpty.test.tsx` + `e2e/observability.spec.ts`。
- ⭐ 通则：**空数组不是"没有"** —— 凡是"查不到"与"确实没有"共用同一个返回形状的接口，
  界面必须把两者**分开说**。

### 5. ⭐⭐ skip 门过宽 ⇒ 丢的不只是覆盖，还有**清理**

- 事故：`docs.spec.ts` 用 `E2E_RETRIEVAL_AVAILABLE`（**向量召回能不能用**）去 gate
  "上传 / 终态 / **收尾**"三条用例。浏览器级实测证明那只**部分**成立：
  模型**没挂载**时（内存门槛拦下）导入会**快速失败到 `error`** ⇒ 一样到得了终态，
  用例本该跑；只有"模型已挂载但权重读不动"才会永远卡在 `processing`。
- 代价里最要紧的是**收尾那条** —— 它是唯一负责删掉探针文档的用例，一 skip，
  探针文档就永远留在**共享的** Milvus/Neo4j 里（隔离目录删不到）。
- 修法：`globalSetup` 多导出精确信号 `E2E_IMPORT_REACHES_TERMINAL`
  （= 检索可用 **或** 模型未挂载）；终态断言也从"猜某句文案"改成**与后端真值对齐**。
- ⭐ 通则：**门开得太宽，丢的不只是覆盖，还有清理**；
  skip 的理由要写成"**这件事**在本环境做不到"，而不是"这台机器不行"。

### 6. ⚠️⚠️ 跑浏览器级回归时**别改源码**（vite HMR 会把用例中途重载）

- 症状：本批**中途**一轮 33 条的回归里, 4 条**假红** —— 日志里全是
  `[WebServer] hmr update /src/App.tsx, /src/shell/ConversationRailGroup.tsx, ...`。
  改源码 ⇒ vite 推 HMR ⇒ **正在跑的用例页面被重载** ⇒ 元素消失、点击超时、
  首屏断言 30s 超时 ⇒ 症状与"产品坏了"一模一样。
- 判别：看 `[WebServer] hmr update` 那几行 —— 有它就不是产品缺陷。
- 纪律：**一轮浏览器级回归跑完之前，不动 `frontend/src/`**（报告/文档类文件可以写，
  它们不在 vite 的依赖图里）；改了就当那轮结果**作废**，重跑一遍。
- ⭐ 通用形态：**任何"热更新型"测试基建（vite HMR / spring-boot-devtools / flask
  reloader）都会让"边改边跑"变成随机失败** —— 要么冻住，要么跑完再改。

### 7. ⚠️ Playwright 的 action **默认没有超时**

- `locator.click()` / `innerText()` 等 action 的默认超时是 **0（一直等）**，
  只有 `expect` 有超时 ⇒ "元素还没出现"的表现是**整条用例卡到用例超时**
  （实测 2 分钟），而不是一句"没找到"。
- 纪律：**先 `expect(...).toBeVisible({timeout})` 再点** —— 把"卡死"变成"一句清楚的失败"。
- ⭐⭐ **共享 helper 才是重灾区**：本项目的 `e2e/nav.ts::gotoModule` 自己就 `click()`，
  于是"用例忘了先 `goto('/')`"这件事不会报在**那一条用例**头上，而是报成
  "click 超时 2 分钟" ⇒ 真正的错因（页面还停在 `about:blank`）被完全盖住。
  ⇒ **纪律：`nav.ts` 这类共享入口 helper 自己负责 `waitFor(visible, timeout)`**，
  让失败信息直指"哪个入口没出现"。
- ⭐ 另一个同族陷阱：**页面还没打开**。默认 `page` fixture 的起点是 `about:blank`,
  左栏根本不存在 ⇒ 同样表现为"click 等 2 分钟"。
  ⇒ 任何 helper 若假定"已经在应用里"，必须在**自己开头** `page.goto('/')`，
  别把这件事留给调用方（调用方很容易漏）。

### 8. ⚠️⚠️ `test.use` 的作用域：`browser.newContext()` 会继承**文件级**的 `storageState`

- 事故：本批 `permissions.spec.ts` 要验"viewer 看不到「管理」入口"，
  于是给**文件级**加了 `test.use({ storageState: AUTH_STATE_PATH })`（默认 `page` 本来没登录态）。
  ⇒ **三条 viewer 用例一起红**，失败信息是"这个浏览器里没有登录表单"。
- 根因：**文件级** `test.use({ storageState })` 会被 `browser.newContext()` **继承** ——
  而"新建一个不带登录态的 context"恰恰是这些用例的**全部前提**
  （要真的走一遍登录表单，才测得到后端那一半）。
- ⚠️ 这个失败极具误导性：症状是"没有登录表单"，真因是"登录态被继承了" ——
  与"权限门坏了"毫无关系。
- ⇒ **纪律：登录态的作用域必须精确到 `describe`，不能写在文件级。**
  需要"这个 describe 有登录态、那个 describe 没有"时，
  把 `test.use(...)` 放进**对应的 describe 块**里（Playwright 支持 describe 级 `test.use`）。
- ⭐ 这类坑之所以值得单列一条：**"给测试补上缺失的上下文"这个动作，
  本身会破坏另一批依赖"上下文缺席"的测试** ——
  而后者恰好是**验真实权限/真实登录**的那一半。

### 9. ⚠️ 仓库**混着 CRLF 与 LF** ⇒ 任何"按行拼字符串"的匹配都会静默失配

- 现象：本批 `verify_docchain_guards_catch_regressions.mjs` 首轮报
  「锚点命中 0 次(应为 1 次)」，而源码**明明在那里**。
- 根因：`src/stores/conversation.ts` 是 **CRLF**（422 个 `\r\n`），
  而 `src/stores/chat.ts` / `src/components/DocumentDetailPanel.tsx` 是 **LF**
  ⇒ 锚点里写死 `'\n'` 的**多行**锚点，打在 CRLF 文件上**必然命中 0 次**。
- ⭐ **危险的不是"打不中"本身** —— 脚本会把它判成"变异没生效"并作废（**不会假绿**）；
  真正的问题是它让一整批验证**白跑**，而失败信息完全指不到"行尾"这个真因。
- ⇒ **纪律：凡是要按行拼字符串去匹配文件内容，一律先归一化行尾**
  （匹配前统一 LF，写回时按原文件的主导行尾转回）。
  同族：正则里用 `\\r?\\n` 兼容两种行尾。
- ⭐ **判定依据不能靠猜**：同一批里另一条变异打的**也是**这个 CRLF 文件，
  但用的是**单行**锚点 ⇒ 照常命中并自证会红 ⇒ 于是"是文件的问题"被排除，
  **"是多行的问题"被钉死**。
- ⭐ **通则：会"自己判废"的工具比会"假绿"的工具安全得多 ——
  但"会判废"只保证不骗人，不保证能干活。**
  工具自检必须包含"它在自己的正常输入上能跑通"这一半，
  否则你只是在**稳定地生产"作废"**。

### 1. ⭐⭐⭐ `functools.partial` 不能当 `StructuredTool` 的 `func` ⇒ `ToolNode` 建不起图 ⇒ **HITL 追问从未工作过**

- 事故：排障提问**确实路由进了** `troubleshooting` agent（这一步是通的），但后端日志里是
  `[Agent:troubleshooting] 诊断启动失败: TypeError: functools.partial(...) is not a module, class, method, or function.`
  ⇒ 图**没有挂起**，没有追问，用户看到的是一段"诊断模式启动失败"的文案。
- 根因（最小复现拿到的完整栈）：LangGraph 的 `ToolNode.__init__` 会为**每个**工具做
  `get_type_hints(tool.func)`（用它探测 `InjectedState` 之类的注入参数）；
  而 `typing.get_type_hints` 要求 `func` 是**真函数** —— 它要读 `func.__globals__` 才能解析标注，
  `functools.partial` 两样都没有 ⇒
  `langgraph/prebuilt/tool_node.py:1984 _get_all_injected_args` → `typing.py:2400 get_type_hints` → `TypeError`。
- ⭐⭐ **为什么它能活这么久（而且从没被触发过）**：
  ① 异常被 `_diagnose_with_agent` 的 `except Exception` **吞成一段文案** ⇒ 不报错、不告警、不变红；
  ② 后果是 `diagnostic_agent.waiting_for_user` **恒 False** ⇒ `diagnostic_pending` 恒空 ⇒
  `diagnostic_gate` **永远直通** ⇒ `interrupt()` 一次都不执行；
  ③ ⇒ **HITL 诊断追问（真 human-in-the-loop）在本项目里从来没真正工作过**；
  ④ 而**没有任何一条测试**能发现它 —— 诊断路径的断言要么不存在，要么因为同样的原因（异常被吞）永远走不到断言点。
- 修法：`build_search_kb_tool` 与 `build_search_knowledge_tool` 两处**都**改成**闭包函数**（真函数）。
  ⭐ 后者此前是**同一颗哑弹** —— 它进的是 `bind_tools`（只读 `args_schema`）所以侥幸没事，
  但哪天被送进 `ToolNode`/`ReAct` 就会重蹈覆辙。
- ⭐ 顺带把 scope 改成**构造那一刻的快照**（`list(...)` 复制）：检索范围是**权限边界**，
  之前的 `partial` 抓的是**引用** —— 调用方事后改列表，工具看到的范围会跟着变。
  ⚠️ `[]` 与 `None` 语义不同：`[]` = "对所有文档都无权"，`None` = "不过滤" ⇒ 不能用 `or None` 糊弄。
- 守卫：`backend/tests/agents/test_diagnostic_tool_scope_binding.py`（**6 条**，含"原始崩点"那条
  `ToolNode(build_diagnostic_tools([]))` 建得起来）；**自证会红**：撤回修复 ⇒ 4 条立刻红，
  其中第一条**原样复现**了那条 TypeError。
- ⭐⭐ **通则：`except Exception` 把异常吞成文案，是"旗舰能力从未工作过"这类缺陷的完美藏身之处。**
  ⇒ 凡是"捕获异常后给用户一句友好提示"的代码路径，都必须有一条**能证明那条路径真的走通**的用例；
  守卫要守的是**图建得起来 / 状态真的推进了**，不是"没抛异常"。

### 2. ⭐⭐ 检索降级时说"知识库里没有找到" ⇒ 把"算不出来"演成"没有"
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 事故（降级档实测）：用户问"报销流程是怎样的?" ⇒ 界面显示
  "抱歉，我目前的知识库中没有找到相关系统文档。" ⇒ 而真相是**五路召回全灭**
  （后端日志：`全部 5 路召回均为空, 检索已完全降级`）⇒ 用户被告知"知识库里没有这份文档"，
  实际上是"**现在查不了**"。
- ⭐ **信号早就有了**：`hybrid_retrieve` 一直返回 `failed_paths`
  （`graph_rag.py` 里甚至写着"降级必须可观测, 否则用户拿到降级答案却以为那是正常答案"）——
  只是**对话层没人消费**它。
- 修法：`answer_prompt.py` 新增 `no_result_answer(intent_id, failed_paths)` 作为**唯一出口**
  （profile 话术 + （有降级时）降级说明），三个检索型 agent（知识 / 业务 / 工单）全部改走这个出口。
- ⚠️ **反向纪律**：没有降级时**一个字都不加** —— 在所有答案上撒怀疑，等于把真降级也淹没了。
- 守卫：`backend/tests/agents/test_no_result_degraded_notice.py`（**10 条**），含三条**反向断言**：
  降级时正文必须点明"降级"与"知识库未被完整检索"；降级说明**不许**反过来断言"没有找到"；
  正常"没命中"时正文必须与 profile 话术**逐字一致**。
- ⭐⭐ **通则：同一个项目里，"降级 ≠ 没有"已经是第四遍被违反的纪律了**
  （办公室"降级 ≠ 全员空闲" / 大盘"节点数不是被降级掉的 0" / 观测页"查不到 ≠ 没有" / 本条）。
  ⇒ 每修一处都要问：**下一个消费 `failed_paths` 的地方在哪？**
  ⚠️ 修法上还要坚持"**只在真的降级时才说**"——否则用户会学会忽略这句话。

### 3. ⭐⭐ skip 门不只是丢覆盖，它还**藏住了腐烂**

- 事故：`chat.spec.ts` 原来 4 条整体按 `E2E_RETRIEVAL_AVAILABLE`（**向量召回能不能用**）skip
  ⇒ 本机读不出 bge-m3 权重 ⇒ **4 条一条都不跑** ⇒ 对话主链路在本机**零浏览器级覆盖**。
- ⭐⭐ 更糟的是：**门把一条早已过期的断言一起藏住了** —— 第 3 条断言侧栏出现 `'新对话'`，
  而自动命名早已把标题换成"首条消息前 20 字" ⇒ 这条断言**早就过期了**，只是被门挡着，从来没人看见它红。
- 修法：把**两类断言**分开 —— 「**需要检索**」（依赖假 LLM 回声 / 依赖"不转人工"）
  与「**链路档**」（降级也能跑：落库、切视图不丢）。
  ⭐ `test.skip()` 从 **describe 层挪进用例体内** —— 放 describe 层会把这**整组**都跳掉。
- ⭐ **顺带修掉那条过期断言**：改断言**后端返回的标题**（自动命名规则的唯一真相源在**前端**，
  用例里不抄第二份截断规则）+ **界面上有两条气泡**。
- ⭐⭐ **通则：门开得太宽，丢的不只是覆盖，还有"腐烂的可见性"。**
  ⇒ 每条 skip 的理由要写成"**这件事**在本环境做不到"，而不是"这台机器不行"；
  ⇒ 并且要**定期把门收窄**：一条用例不该因为"环境的一个子条件不满足"就整条消失。

### 4. ⭐⭐ 假 LLM 的**无条件**剧本 ⇒ 那条分支**结构性不可达**
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 事故：假 LLM 的 `IntentResult` 剧本是**无条件**的：任何提问都判成 `knowledge`
  ⇒ 诊断分支永远进不去 ⇒ **即便修好了 D-5，HITL 在浏览器里也走不到**。
  ⇒ 这不是"没人写测试"，是**测试基建把那条路堵死了**。
- 修法（**只加条件剧本，不改默认行为**）：`ScriptedToolCall` 新增 `when_user_text_contains`，
  条件不成立就**跳过**，让后面无条件的老剧本接管；新增两条条件剧本（放在无条件剧本**前面**）。
- 守卫：`backend/tests/test_fake_llm_conditional_scripts.py`（**9 条**）—— 重点是
  **"默认行为没变"**这条：普通提问 → `knowledge` / `ask_knowledge`；默认知识剧本**必须无条件**。
- ⭐⭐ **通则：测试替身（fake / stub / mock）本身也是一条"代码路径"** ——
  它可以**结构性地不可达**某条产品分支，而症状（那条分支从没被覆盖）与
  "产品坏了"**长得一模一样**。
  ⇒ 覆盖度报告必须区分"这条分支没被测"与"这条分支**测不到**"；
  ⇒ 守卫要专门钉"**默认行为没被改坏**"，否则你为了可达性改坏替身时没人拦你。

### 5. ⭐ 触发口令：用"不可能自然出现"的字符串 + **单一真相源**
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐ 口令用 `ERR-E2E-DIAG` 而不是"排查"这种常见词 —— 条件剧本命中就会**改变意图分类**，
  用常见词会让将来恰好含这个词的用例被**悄悄改道**。
- ⭐ 口令做**单一真相源**：`DIAG_TRIGGER_TOKEN`（Python 常量）→ 桥接进程写进端口文件 →
  `globalSetup` 放进 `E2E_DIAG_TRIGGER` → 用例读环境变量。
  ⭐ 用例侧**不复制**它 —— 两边各写一份就是第二真相源，改一边就静默失配
  （症状：追问永远不出现，**极像产品缺陷**）。
- ⭐ 同族：诊断剧本的 marker 与报告标题**从产品常量取**（`DIAGNOSTIC_SYSTEM_PROMPT` / `WAITING_MARKER`），
  **不手抄** —— 手抄的产品字符串一改，假 LLM 就静默失配。

### 6. ⚠️ 精确文本断言要打在**后端**一侧（界面正文会脱敏）

- 现象：用例标记含长数字串（`E2E1793279380258`）⇒ 界面正文被**脱敏**成 `E2E179****380258`
  ⇒ 精确文本断言必然找不到；而**侧栏标题不脱敏**、**后端返回原文**。
- ⇒ 标记改 base36（无长数字串）；**精确文本断言只打在后端那一侧**，
  界面侧一律用**结构/数量**判据（气泡数 ≥ 2、testid、提示句）。
- ⭐ **通则：界面层的正文可能被脱敏/改写/二次包装** ⇒ 判"内容一字不差"要用**返回原文的那一侧**；
  界面侧判"有两条气泡"这类**结构**事实。

### 7. ⚠️ HITL 用例必须**隔离会话**（"图真的挂起了"是产品的正常语义）

- 事故：第二条 HITL 用例红在"追问没出现"，而后端日志里**却在跑诊断**。
- 根因：复用了上一条用例留下的**挂起态**会话 ⇒ 后端检测到 pending interrupt ⇒ 走
  `Command(resume=...)` ⇒ **新提问被当成"对旧追问的回复"**。
- ⇒ **每条用例新建会话**。
- ⭐⭐ **通则：产品里"卡住等你回复"是**正常状态** ⇒ 用例之间不隔离，就会踩到上一条留下的状态。**
  ⚠️ 症状极具误导性（"追问没出现" vs "恢复功能坏了"）。
  ⇒ 这类"**持久化的用户状态**"必须像"全局 fixture"一样被**逐条隔离**。

### 8. ⚠️ 断言**互斥**分支前，先读组件源码

- 事故：「处理链路」断言红在"找不到轨道"。
- 根因：`ChatWindow.tsx` 里 `{transfer ? <TransferHandoff/> : (showTraceRail && <TraceRail/>)}`
  —— **互斥**；而降级档必然转人工（safety 判"本轮未解决"）⇒ 两个前提不可能同时成立。
- ⇒ 该断言归入"需要检索"档，并在用例里**写清为什么**。
- ⭐ **通则：一条断言依赖 UI 里的 A 分支时，要确认 B 分支在同一位置被排除** ——
  互斥关系只写在组件源码里，不写在断言里。

### 9. ⭐⭐ **只跑新增用例 ⇒ 仓库级守卫会长期红着**（收官必须跑一次**全量**）

- 8-E 收官时跑**后端全量** pytest（不是只跑本批新增的那 25 条）⇒
  **3116 passed / 9 failed / 5 skipped** —— 9 条**仓库级守卫**红着。
- ⭐ 其中 `test_real_ci_yml_is_green` **在 HEAD 上就已经是红的**：
  `@budget entries` 写 **704**，注册表 AST 实数 **707**（HEAD）→ **712**（工作区）
  ⇒ CI 的那条 job 一直在红，**只是没人跑全量**。
- ⇒ **纪律：每批收官至少跑一次全量后端 pytest + 全量浏览器回归**。
  只跑自己新增的用例 ⇒ **仓库级守卫（跨批的元数据守卫）没人触发**，
  它们会一直红着，而症状与"一切正常"完全一样。
- ⭐⭐ 这条纪律的通用形态：**"没人跑"和"跑过了"必须能区分** ——
  一条红着的守卫要么是"没人触发它"，要么是"它真坏了"，两者的处置完全不同。

### 10. ⭐⭐ **断言源码文本的守卫，在写法搬迁后会变成恒真的空守卫**

- 事故：`凹陷面不许用 --bg-subtle` 那条断言的是**组件源码文本**
  （`expect(DRAWER_SRC).not.toMatch(/background:\s*'var\(--bg-subtle\)'/)`）。
  T18 把 DOM 内联样式搬进 CSS 原子类之后，组件源码里**再也没有** `background: '...'`
  这种写法 ⇒ 这个模式在文件里**根本不存在** ⇒ **断言恒真** ⇒
  **守卫全绿，却什么都没守**。
- ⇒ 与批次 8-C 那条同形：**"守卫全绿"与"产品是对的"之间没有逻辑关系**；
  但这次更隐蔽 —— 它不是"选错了断言"，是**断言的对象整体搬家了**，
  而断言还在原地找那个已经不存在的东西。
- ⇒ **纪律：凡是断言"源码里没有某个字符串"的守卫，都问一句
  "这个字符串现在还可能出现在这里吗？"**
  ⇒ 更好的写法是**跨两源**核对：组件用了哪个类 ⇒ 那条 CSS 规则不许涂 `--bg-subtle`
  （本批已这么改）。
- ⚠️ 同族：**变异替换串也必须跟着搬家** —— 否则变异要么"命中 0 次"（静默跳过），
  要么**打在错误的落点**（测的是别的东西）。

### 11. ⭐ 变异锚点"命中 0 次"是**静默跳过**，不是变红 —— 而它有三种成因

- `--check-anchors` 自检报"锚点命中 0 次(要求恰好 1)" ⇒ 那条变异被**跳过**
  ⇒ **那条性质本轮没人验证**，而症状与"一切正常"完全一样。
- 本批实测的**三种成因**（症状一模一样）：
  ① **行尾**：目标文件是 CRLF（`tokens.css` 100% CRLF）⇒ 锚点缺 `\r?` ⇒ 必然命中 0；
  ② **调用形态改了**：`onOpen={selectEmployee}` → `onOpen={(id) => openDrawer(...)}`；
  ③ **写法搬走了**：内联样式搬进 CSS 原子类 ⇒ `style={{...}}` 变成 `className="..."`。
- ⇒ **纪律：锚点命中 1 次只是"能写进文件"，不等于"还能打红"**
  ⇒ 改完锚点必须**实跑那条变异**，判据是**目标测试文件真的变红**。
- ⭐ **"命中 2 次"也是病**：同一份渲染逻辑写了两遍（`DocumentPreview` 的内联模式与弹窗模式）
  ⇒ ① 改一处漏一处；② "只命中一份"的变异让**另一半根本没被守住**。
  ⇒ 修法是**去重**，不是把锚点改成"命中任意一份"。

### 12. ⚠️ **JSX 属性表里不能放 `//` 注释** ⇒ 变异会让**构建**坏掉（环境红 ≠ 判据红）
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 仓库里那条思考交接的变异，替换串在 JSX **属性表**里带了 `// 变异: ...`。
- JSX 里 `//` **不是注释**（要写 `{/* */}`）⇒ esbuild 转译失败 ⇒
  **坏掉的是构建**，而不是"派单条的起点不是意图识别"这个性质
  ⇒ 守卫"红了"，但**红的原因不对**（环境红，不是判据红）。
- ⭐ 这条之所以能活这么久：那条锚点早已过期（命中 0 次）⇒ 变异**从来没真跑过**。
- ⇒ **纪律：变异替换串不许带注释**；要写说明就写在注册表的注释里，不写进被改的源码。

### 13. ⚠️ 统计类守卫遇到"条目不存在"要当 **0** 处理，不是当错误处理

- 事故：docs 数字守卫 `FileNotFoundError` ——
  "git 跟踪但**工作区已删**"是**正常状态**（删了还没提交）
  ⇒ 守卫却直接 `read_text` ⇒ **一个"别人删了个文件"就能让整条守卫红**，
  而且错因完全指不到真因。
- ⇒ **纪律：计数/统计类守卫，遇到"条目不存在"要当 0 处理**；
  只有"条目该在却读不动"才是真错误。

### 14. ⚠️ git index 里"已暂存新增但磁盘已删"的文件 ⇒ 下次 commit 会把它们**复活**

- 8-C 删了 4 个文件（`StationRail.tsx` 等）但**留在 index 里**（`git status` 显示 `AD`）。
- ⇒ 下次 `git commit` 会把它们**重新入库**（死代码复活）。
- ⇒ **纪律：删除文件时同步把它移出 index**（`git rm --cached <path>`，
  只影响 index、不碰磁盘、**不产生提交**）；
  ⇒ 守卫侧对应地要容忍"跟踪但不存在"（见 §13）。

### 15. ⚠️⚠️ **变异验证进程被杀 ⇒ 变异残留在工作区 ⇒ 产品代码被悄悄改坏**

- 事故：跑 `--only "办公室"` 的变异验证（59 条）时**超过 900s 被超时杀掉**，
  而那一刻正停在 `frontend/src/styles/office.css` 的某条变异上 ⇒
  **还原没跑** ⇒ 工作区里留下了 `.office-view-controls` → `.office-view-ctrls` 的改名。
- ⭐ **发现它的是 `--check-anchors` 那条守卫** —— 它的本职是"锚点写错 ⇒ 变异静默跳过"，
  顺带抓到了残留（锚点命中 0 次）。
  ⚠️ 这也意味着：**如果没跑那条守卫，这个残留会一直躺在工作区里**
  （页面照常渲染，只是那个 class 没了 ⇒ 症状与"产品坏了"一模一样）。
- ⇒ **纪律**：
  ① 跑变异验证**必须给足超时**（条目多时先 `--list-selection` 看条数，按条数估时间）；
  ② 验证脚本被中断后，**必须复查工作区**（`git diff` + 搜替换串标记）；
  ③ ⭐ **`--check-anchors` 是"残留探测器"** —— 它不只防"锚点写错"，
  还防"上一次变异没还原干净"，因为残留同样会让锚点命中 0 次。
- ⭐⭐ **通则：任何"临时改文件 + 事后还原"的工具，被中断时都会留下污染** ——
  还原逻辑必须挂在 **`finally`** 上（不能只在正常路径跑），
  且必须有一个**独立的**残留探测（不能只靠"工具自己说它还原了"）。

### 16. ⭐⭐ 浏览器级回归整轮跑不完 ⇒ **vite 会被系统 OOM 杀掉**（2026-10-29 批次 8-E 实测）

- 症状：跑到一半大面积 `net::ERR_CONNECTION_REFUSED at http://localhost:13100/`。
  ⚠️ **13100 是 vite（前端）端口，18999 才是隔离后端** ⇒ 症状指向"前端服务器没了"，
  与"后端崩了"完全不是一回事。
- 实测两轮：111 passed / 11 failed 与 63 passed / 59 failed ⇒
  **失败的条数取决于 vite 死在哪一刻，不是产品缺陷的条数**。
- ⭐ 决定性证据（别猜，去看）：轮询进程 ⇒ vite PID 消失 + 13100 端口 `listen=0`；
  而 vite 自己的日志里**没有任何错误** ⇒ **静默死亡 = 被系统杀掉**（不是自己崩的）。
- 根因：总内存 15.41GB，而 IDE + 运行时 + Docker(WSL) 已占掉大半 ⇒
  留给 vite + uvicorn + chromium 的只有 ~1GB。
- ⇒ **处置：分片跑**（`make test-browser-e2e-safe`，3 片）⇒ 每片 5~6 分钟、vite 全程存活。
- ⭐⭐ **分片必须换端口**：`reuseExistingServer` 会**复用已在跑的 vite**，
  而**已跑的 vite 不会重读** `VITE_E2E_BACKEND` ⇒ 它的代理还指着上一片的后端
  ⇒ "测试跑起来了，实际打的是上一片的后端"（比假绿更难查）⇒ 每片用独立的前后端端口。
- ⭐ **通则：批量测试跑不完时，先问"是环境被压垮了，还是产品坏了"** ——
  判据是**看进程活没活**，不是看失败条数。
  ⚠️ 而且"跑不完"这件事本身会**掩盖真实缺陷**：被 OOM 杀掉之后的那批用例，
  无论好坏都变成了"连接被拒"。

### 17. ⭐⭐ 断言**绝对数量**的用例会被"别的用例留下的状态"弄红

- 事故：`chatDegraded.spec.ts` 断言"点完新建会话 ⇒ 侧栏**总共 1 个**会话"，
  而本批把 `chat.spec.ts` 的"链路档"用例从整组 skip **放开**了 ⇒
  它们也会建会话 ⇒ 侧栏变成 2 条 ⇒ 这条断言红了。
- ⭐ 它在 8-D 是绿的（那时 chat.spec.ts 整组被 skip ⇒ 侧栏本来就是空的）
  ⇒ **一条依赖别人状态的断言，会在"别人开始跑"时才暴露**。
- ⇒ **纪律**：共享后端的用例之间，**数量只写相对量**（`before + 1`），
  绝不断言绝对条数；定位"自己那条"要用**唯一标记**（把标记放在**开头**，
  因为自动命名取"首条消息前 20 字"），不要用"列表里的第一个"。
- ⭐ 同族：`mine[0]` / `.first()` 这类**按顺序取**的写法，
  在"列表里有别人的东西"时取到的就是别人的 ⇒ 同样要换成按标记找。

### 18. ⭐⭐ 「下一条消息就是回复」这种设计，必须配一条「什么时候它不是回复」的判据

- 场景：HITL（真 human-in-the-loop）—— 助手说"请补充信息"后**挂起**，
  用户下一条消息被当作**对追问的回复**（`Command(resume=...)`）。
- ⭐⭐ 事故形态（2026-10-29 批次 8-E 实测）：用户问了个排障问题 ⇒ 助手要补充信息
  ⇒ 用户**没回**、**刷新了页面**（前端自动选中那条最近更新的=挂起的会话）
  ⇒ 用户切到**员工工作台**问别的事 ⇒ **那件事被吞成对旧追问的回复**
  ⇒ 助手重新答那条排障问题 ⇒ 用户一脸懵。
- 机制（两处叠加，缺一不可）：
  ① 前端 `stores/conversation.ts`：`activeConversationId = incoming[0]?.id`
     ⇒ **自动选最近更新的那条** ⇒ 挂起会话正是最近更新的；
  ② 后端：pending interrupt ⇒ 下一条消息走 resume ⇒ **该消息被当成回复**（这是 HITL 的设计）。
- ⇒ **通则：凡是"下一条消息 = 你的回复"的设计，必须显式回答
  "**从别处发来的消息**算不算回复？"** —— 否则任何跨上下文的提问都会被吃掉。
- ⇒ **测试侧的纪律**：让图挂起的用例**必须收尾删掉自己建的会话**
  （同 8-D "探针文档必须由收尾用例删掉"）——
  否则挂起态会话会**劫持后面用例的提问**（实测：`hitl.spec.ts` 后面紧跟
  `identity.spec.ts` ⇒ identity 必红，症状是"受理条没出现"，**极像产品缺陷**）。
- ⭐ **症状伪装**：这类失败的表象是"某个功能坏了"，真因在**上一个 spec 的残留**里
  ⇒ 判别动作：**把两个 spec 连跑**（能复现 ⇒ 就是残留；不能 ⇒ 另有原因）。
- ⭐ **本批已按方案 A 修掉**（后端落库标记 + 前端不自动选中 + 侧栏提示），
  修法与踩坑见 §19 / §20 / §21。

### 19. ⭐⭐ D-8 修法 A：挂起态要**落库**（不能只活在 checkpointer 里）

- 后端 HITL 的"挂起"权威判定在 **checkpointer**（`thread_id=conversation_id`），
  但**会话列表接口**要在一次请求里回答"这 50 条里哪几条挂起了"
  ⇒ 逐条 `aget_state` 是 N 次异步 IO ⇒ 不可接受。
- ⇒ 落一列 `conversations.pending_interrupt` 做**镜像**：
  `chat.py` 在**真的挂起**时置位、在**这一轮跑完**时清零；列表接口直接读这一列。
- ⭐ **镜像为什么不会骗人**：置位点/清零点都在 `chat.py` 的**唯一出入口**，不会漏；
  若镜像与 checkpointer 短暂不一致（checkpoint 库被清空），
  下一次消息进来会走**普通轮** ⇒ 那一轮结束时清零 ⇒ **自愈**。
- ⚠️ **只有一处清零点**（没有 checkpointer 的分支**不**另写一份）：
  没有 checkpointer ⇒ 图不可能挂起 ⇒ 本进程从不会把标记置起来 ⇒ 没有陈旧标记要清。
  ⭐ 而"只有一处"是**守卫能变红的前提**（见 §20）。

### 20. ⭐⭐ 守卫的判红通道必须**唯一**：判据写成「存在一个 X 调用」会被同族的第二处蒙过去

- 实测（本批）：守卫判据是 AST 扫 `chat.py` 找 `set_pending_interrupt(..., True/False)`
  的布尔实参。变异删掉**主路径**那个 `False` 调用后 ⇒ **守卫全绿**。
- 根因：清零点原本有**两处**（主路径 + "无 checkpointer"分支）⇒ 删掉一处，
  另一处照样被找到 ⇒ **判红通道不唯一** ⇒ 守卫其实什么都没守。
- ⇒ 三条修法：
  1. **判据收紧成「恰好一次」**（`found.count(False) == 1`），而不是「存在一个」；
  2. **产品侧把同族调用点收敛到一处**（无 checkpointer 分支不需要清零）；
  3. 判据用 **AST 语义**（布尔实参），不用字符串匹配 —— 字符串匹配守的是"写法"。
- ⭐ **通则**：「有/无某处调用」型判据，在**同族调用点多于一处**时天然失明
  ⇒ 必须写成「**恰好 N 处**」，或者按上下文把调用点区分开。

### 21. ⭐⭐ 修「自动选中」这类**隐式全局状态**时，判据要落在**纯函数**上 + 另配一条**接线**断言

- D-8 的判定点只有一处：`pickInitialConversationId(current, incoming)`。
- ⭐ 抽成**纯函数**（导出、可单独测）⇒ 不用把整个 zustand store 拖进 jsdom。
- ⭐⭐ 但**光测纯函数不够**：还得有一条**接线**断言，钉住 `loadFromServer`
  真的调了它 —— 否则有人把调用改回 `incoming[0]?.id`，纯函数照样绿。
  ⇒ 本批的接线断言是**双向**的：既断言"调了"，也**反向断言**旧写法不再出现
  （`not.toMatch(/incoming\[0\]\?\.id/)`）—— 只断言"有调用"会漏掉
  "两个都写"或"调用在永远走不到的分支里"。
- ⭐ **全挂起时返回 null（不退回第一条）**：退回第一条等于把"吞消息"的坑重新打开；
  而 `null` 会让发送流程**新建**一条会话（`stores/chat.ts::sendMessage`），
  新会话没有挂起态 ⇒ 提问不会被吞。

### 22. ⭐⭐ 「没人跑那条 job」和「没人写那条守卫」是**同一种病**

- 本批收官时顺手跑了 `ruff check app/ tests/ scripts/`（**CI 那条 lint job 的原命令**）
  ⇒ **4 条红**：3 条是本批新增守卫文件的 import 排序（I001），
  1 条 `F841 Local variable 'b' is assigned but never used`
  在 `tests/test_ci_timeout_budget_guard.py` —— **那个文件本批一行没改**
  ⇒ **它在 HEAD 上就已经红着** ⇒ **CI 的 lint job 一直是红的**。
- ⭐ 这与 8-E 的 **ci 预算**那条**完全同病**：
  那条守卫断言的 `@budget entries` 写的是 704，而注册表早就 707 了 ——
  **不是本批弄坏的，也不是本批才暴露的**（CI 分片跑时那条 job 一直在红）。
- ⇒ **通则**：仓库里每一条"会红"的自动化通道（lint / budget / 覆盖率门槛 / 依赖审计），
  **都要有人真的跑它**；否则它和"没写"没有区别。
  ⭐ 判别动作：收官时**按 CI 的原命令**跑一遍，别只跑"自己关心的那几条"。
- ⭐ 顺带一条：**手抄进文档的数字**就是同族病（见 §23）。

### 23. ⭐⭐ 手抄进文档的数字**必然漂** ⇒ 要么写"由 X 生成"，要么给它一条守卫

- 实测：`AGENTS.md` 写「真实 **21 节点/49 边**拓扑」，真值是 **22 节点/62 边**
  （`dagTopology.ts` 文件头 + `.mmd` dump + `AGENTS.md` 另一处 + `CHANGELOG` 一处，
  **四处一致，只有那一行是旧的**）。
- 为什么没人发现：`tests/dagTopologySync.test.ts` 只比对 `.ts` ↔ `.mmd`，
  **文档不在比对范围里** ⇒ 漂了没有任何东西会红。
- ⇒ **纪律**：文档里凡是"从代码/真图导出"的数字，
  ① 要么标注来源并让守卫从**同一个真相源**读出来；
  ② 要么干脆不写死数字（写"见 `dagTopology.ts` 文件头"）。
  ⭐ 手抄 = 迟早漂；而且**漂了不会有任何报错**。
- ✅ **本批已补上守卫**：`backend/tests/docs/test_docs_match_code.py::
  test_dag_canvas_figures_match_the_projection`
  （锚点 = **描述画布那一行**；真值 = `dagTopology.ts` 里的节点/边数；
  **匹配不到就判红** ⇒ 文档写法变了它会告诉你，不会静默失明）。
  ⭐⭐ **它上线时当场把自己的文档判红了** —— 因为我在**同一行**里补了历史数字
  ⇒ 由此定了一条纪律：**「当前事实」那一行只讲当前事实**，历史写别处。
  ⇒ 这也是"定点断言"模式的又一次复现：**锚点必须是"当前事实"的位置，
  不是"提到这个主题的所有位置"**。
- ⭐ 顺带一条**口径**提醒：编排图有**两个**节点数 ——
  业务节点 **20**（排除 `__start__`/`__end__`）与画布节点 **22**（含它们）。
  ⇒ 两者**都对**，取决于说的是哪一个 ⇒ **别把它们放进同一个断言**（会天天假报）。

### 24. ⭐⭐ 「取不到」与「没有」必须可区分（403 与 500 也是两回事）

- 审批中心以前只有一个 `approvals: ApprovalItem[]`：取不到时它停在初值 `[]` ⇒ 界面显示「没有待办」。
  ⇒ **403（你没权限）与 500（服务端挂了）都被演成了"确实没有"**。
- ⭐ 与虚拟办公室那条「`unknown` 必须存在」是**同一族病**：
  **"算不出来" 与 "算出来是没有" 必须在界面上可区分**。
  把「算不出来」画成「一杯热茶」= 把一次数据库故障演成日常。
- ⇒ **纪律**：任何"列表取不到 ⇒ 渲染成空列表"的地方，都要问一句
  **「这个空，是因为真的没有，还是因为没拿到？」**
  传输层要把**状态码**带出来（`ApiError`），判定「无权」要有一个**纯函数**收口
  （`isForbiddenError`），界面要把「无权」「加载失败」「真的没有」**三路分开**。
- ⭐ **断言钉在「空态文案**不出现**」上**，而不是「出现了某个错误文案」——
  前者钉的是**后果**（用户不会误读），后者钉的是**措辞**（换个说法就假红）。

### 25. ⭐⭐ 审计/账本的时间戳列，必须与事实一致；「注释对了、代码错了」最难发现

- 「执行时间」「审批时间」「创建时间」这类列，一旦**无条件**填充，账本就在最关键的那一格上**说谎**。
- ⭐ D-10 的刺眼处：注释写着正确契约、排序代码也为它写好了（`COALESCE`），
  而实现**无条件**写 ⇒ 那段 `COALESCE` 成了**没人发现**的死代码。
- ⇒ **纪律**：给"事实性字段"定一条**反向不变式**（凡是没有到达执行器的状态，都不许有执行时间），
  并让判据收口到**一个常量**，入库与收尾**共用** —— 两处各写一份名单，迟早有一处漏。

### 26. ⭐⭐ 夹具的**发起人身份**决定它能不能被消费（自审批 ⇒ 永远批不掉）

- 审批单的 `requested_by` = **任务发起人**（`runner.py:235`），而自审批连**拒绝**都拦
  ⇒ **用 admin 建的任务，admin 自己永远处理不掉它** ⇒ 那条待办会**永远挂着**，
  把后面所有「审批中心是空的」断言全部污染。
- ⇒ **纪律**：造"等人批"的夹具，发起人必须是**另一个角色**（本项目是 editor 发起、admin 审批），
  这也正是「执行与审批分离」在夹具层面的体现。
- ⭐ 唯一的例外是**专门测自审批**的那条：它必须由 admin 自己发起，
  且**收尾要换个身份**（本批造了第二个 admin）—— 顺便证明「拦的是**身份**，不是角色」。

### 27. ⭐⭐ 「全局空态」断言是**隐式依赖** ⇒ 断言要按「自己那一条」判定

- 「批准之后列表空了」依赖「整个库没有别的待办」⇒ 一旦别的用例留下一条待办，它就红，
  而症状是「审批中心没刷新」，真因却在**别的文件**里 ⇒ **一个失败伪装成两个失败**。
- ⇒ **纪律**：断言**自己造的那一行**消失了（`row.filter({ hasText: 唯一标题 })` ⇒ `toHaveCount(0)`），
  而不是断言全局为空。全局空态的用例要**显式声明前置条件**并在不成立时**明说并跳过**。

### 28. ⭐⭐ 图例不许靠**文字断言**，要用**样本**自证

- 「实线 = 主链路」是一句**界面上的断言** —— 它必须被实现兑现，否则就是骗人。
  ⇒ 凡是"图上用某种视觉区分表达某种语义"的地方，**文字描述必须能被核对**。
- ⇒ **纪律**：图例用**真实的样本**（同样的 class / 同样的颜色常量），
  守卫直接比对「样本属性 == 画布上的边属性」⇒ **结构上不可能说谎**。
- ⭐ 更一般的一条：**凡是界面上出现的对比度/区分度承诺**，都要有一条守卫去核。

### 29. ⭐⭐⭐ 「静态对静态」的守卫，**结构上**抓不到「静态该更新了」
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 8-E 给 `dagTopology.ts ↔ .mmd` 加了机械比对，看着像堵住了「画布漂了」。
  ⭐ 但**那两个文件都会跟着代码一起"保持不变"** ——
  真图变了而没人重导，它俩**照样互相一致** ⇒ 守卫全绿。
  而 `dump_supervisor_topology.py` **没有任何测试碰它**。
- ⇒ **纪律**：守卫链必须有一环连到**运行期**（建真图 / 跑真服务 / 读真状态），
  其余环节才是「静态对静态」的加速器，不是替代品。
- ⭐ 这一条与「文档数字漂移」同族：**两个同源快照互相一致，不代表它们对。**

### 30. ⭐⭐⭐ **守卫自己也会失明** —— 而且它的「绿」长得跟「守住了」一模一样

本批实测抓到**三个**自己写的失明点：

1. **空断言恒绿**：浏览器断言用 `querySelector('[data-testid="dag-canvas"] svg')` 取拓扑 SVG，
   而**图例里的线样本也是 `<svg>`、就画在同一个容器里** ⇒ 选中的是图例样本
   ⇒ 节点盒列表为空 ⇒ **断言什么都没检查却全绿**。
   ⇒ 修法：给目标元素**专属 testid**，并让守卫**断言自己拿到了目标**。
2. **无效变异**：一条变异打在「节点缺失」分支上，而当前**没有任何 unresolved 边**
   ⇒ 那条分支根本不执行 ⇒ 变异后行为没变 ⇒ **守卫当然还绿** ——
   它证明不了任何事，却长得像一条正常的变异。
   ⇒ 纪律：变异必须打在**当前就会走到**的路径上。
3. **变异把文件改坏**：替换串写成 raw string 里的 `\n` ⇒ 落成**字面量** `\n`
   ⇒ TS 被改坏 ⇒ 脚本正确判「变异自身报错，守卫根本没跑」——
   ⭐ 这正是脚本**该有的行为**（它没把「收集错误」当成「守卫能红」）。

⇒ **纪律**：新守卫交付前，除了「它现在是绿的」，还要问一句
**「它红了是因为我要守的那条性质坏了吗？」**
——空断言、无效变异、收集错误，三者都会给出「绿」的假信号。

### 31. ⭐⭐⭐ 「两个来源交叉核对」的前提是：**两个来源在比同一个窗口**

- 场景（2026-10-29 批次 8-G 收官时实测）：一条断言比对
  **界面上的分组计数**（`Sidebar.tsx:138` `filtered.filter(isOwn).length`）
  与 **后端第一页**（`GET /api/conversations?limit=50&offset=0`）。
  ⭐⭐ 这两个是**不同的窗口**：
  界面那个数是「**已加载的那一页 + 本地草稿**」，本地草稿在改名前**根本没落库**；
  后端那个是「**第一页**」。条数超过一页时，两边更不是同一批行。
  ⇒ **拿两个不同的集合当同一个集合比** ⇒ 这条断言**天生会抖**，
  而且红了也**说不清是谁错**（实测：单独跑绿、跟 4 个文件分别配对跑全绿、
  完整分片 1 也绿 —— 只有在机器被内存压垮的那一轮红过一次）。
- ⇒ **纪律**：写「界面 X == 后端 Y」的交叉核对断言前，先问一句
  **「界面那个数是从哪个集合算出来的？后端那个数又是哪个集合？」**
  - 不一致 ⇒ **先把窗口对齐**（例如**刷新后**再读，让界面那一页就是后端刚返回的那一页），
    再比；**不要**用「凑一个数字相等」蒙过去。
  - ⭐ 归属/过滤规则也要**逐字对齐产品**（本例：产品是「**缺省即自己**」，
    `owner_id = user_id or ""` ⇒ 无归属的会话在产品里算"我的"）；
    断言用另一套口径 ⇒ 断言与产品**永远对不上**，而那不是产品错。
- ⭐ **失败信息要自带两边的原始数字**（以及逐行归属）——
  只写「51 vs 50」根本猜不出差在哪；本例修完以后，
  失败信息里带上了「界面显示 / 后端两种口径的数 / 逐行 owner_id / 界面条目」。
- ⭐ 这一条与 §27（「全局空态断言是隐式依赖」）同族：
  **断言的脆弱点往往不在产品，而在断言自己取的窗口。**

### 32. ⭐⭐ 同一个字段在不同角色下，可能是**两个不同的量**

- `total` 在 admin 眼里是「全部可见行数」，在普通用户眼里是「严格自己的」。
- ⇒ 「把 `total` 显示出来」这个**最小改动**，在**一种角色下正确、另一种角色下错误**；
  「统一按自己算」又会让 admin 少看见别人的会话。
- ⇒ **纪律**：改接口形状前，先**分别量清每种角色的真实返回**（探针，别推理）。
  ⇒ **前端算不出来的时候，不要在前端想办法 —— 让后端把那个口径给出来。**

### 33. ⭐⭐ 界面上出现的数字，必须等于**它声称的那个集合**的条数

- 「已加载的那一页」**永远不等于**「我名下的那些」⇒ 分页型 UI 的计数**必须来自后端总数**。
- ⭐ 而且**「还有更多」必须说出口** —— 数字对了但用户不知道还有更多，一样是骗人。
- ⚠️ 归属口径要**逐字对齐产品**（本项目是「**缺省即自己**」）⇒
  断言用另一套口径，断言与产品**永远对不上**，而那不是产品错。

### 34. ⭐⭐⭐ 换口径时，**补偿项归零的那一刻，补偿的另一边必须 +1**

- G-7 的形状：把计数从「数已加载列表」换成「**后端总数 + 补偿项**」之后，
  补偿项（草稿数）归零的那一刻，后端那个数**已经涨了** ⇒ 两份数必须**交接**。
- ⇒ **纪律**：任何「基准数 + 补偿项」的口径，都要问一句
  **「补偿项归零时，基准数涨了吗？涨了谁负责 +1？」**
  ⇒ 否则**新口径自己就会造出一个新的「显示与实际不符」**。
- ⭐ 判据要用**清之前的状态**（「它是不是草稿」），不是「有没有调用过清标记」——
  否则同一件事会被算两遍。

### 35. ⭐ 变异替换串的注释符号必须**匹配目标语言**

- TS/TSX 里 **`#` 不是注释**（那是 Python 的）⇒ 替换串里写 `# 变异: …`
  ⇒ esbuild 语法错误 ⇒ 脚本判「**变异自身把文件改坏**」。
- ⭐ **脚本判得完全正确** —— 它要区分的是「守卫没抓住」与「守卫根本没跑」，
  这两者**长得一模一样** ⇒ 把变异自身改坏这条路必须堵死，结论才有意义。
- ⇒ **纪律**：写变异替换串前先确认目标语言的注释符（Python `#` / TS `//`），
  且**不要在替换串里写 `\n`**（那是字面量，不是换行）。

### 36. ⭐⭐⭐ 断言的锚点必须落在**「落库 / 渲染后」**的东西上

- 第一版浏览器级断言用「请直接回复上述信息」—— **红了**。
- ⭐ 探针看页面快照才发现：**横幅在、补行在、列表全都对**，只有锚点选错了。
- 根因：那句话是前端在**实时 interrupt 事件**里 `appendToLastMessage` 追加到**内存**的
  （`stores/chat.ts:266`），**不落库** ⇒ 事后把会话历史**加载**出来时**本来就不在**。
- ⇒ **纪律**：
  - 断言「**载入后**能看到什么」⇒ 锚点要用**持久化**的那部分；
  - 实时流专属的东西只能用来断言「**当时**发生了什么」；
  - ⭐ **红了先探针观测真实行为**，再决定改产品还是改断言（§51.5）。

### 37. ⭐⭐⭐ 改动**动到别处的代码形状** ⇒ **别人的锚点**可能就断在那儿
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 8-I 改了横幅的渲染条件 ⇒ **8-E** 那条变异（「侧栏不再提示…」）的锚点**命中 0 次**；
- 换了「已加载 X」的来源 ⇒ **8-H** 那条变异（「还有更多」的提示消失了）**命中 0 次**；
- 后端加了**同形**的归属条件 ⇒ **8-H** 那条变异（后端口径）**命中 2 次**。
- 三条都是**静默失效**：变异打不中 ⇒ 守卫「没抓住」却什么都不报错。
- ⭐ **`--check-anchors` 当场报出来** ⇒ 这正是它存在的理由
  （「锚点写错」与「一切正常」长得一模一样）。
- ⇒ **纪律**：锚点断了**不是**「锚点坏了」，是**那条性质没人守了**；
  同形代码越多，锚点越要**精确到行**（带行尾区分）。
- ⭐⭐ **收官补里又断了一次** —— 这次是**后端全量 pytest 直接报红**的
  （`test_mutation_registry_guard::test_real_registry_is_healthy` +
  `test_mutation_shard_guard::test_known_arguments_still_work` 两条）
  ⇒ 这两条守卫把「锚点写错」从**静默失效**变成**必红** ⇒ **值得拥有**。
- ⭐ **推论**：锚点自检**不是**「跑一次就过了」⇒ **每次改产品代码都得重跑**。

### 38. ⭐⭐ 一个信号要同时回答**「有几个」**与**「在哪 / 是哪几个」**

- 只给计数 ⇒ 用户知道「有 3 个在等我」，却**点不到任何一个** ⇒ 信号等于没有。
- ⇒ **纪律**：凡是「界面上提示某类待处理事项」的地方，
  必须同时能回答：**几个**（计数）+ **是哪几个 / 在哪**（可寻址）。

### 39. ⭐⭐⭐ 「往列表里插东西」⇒ 问「还有哪个数按数组长度算？」—— 但答案**不是**都换成新口径

- 8-I 为了让「去补充」跳得到，往列表里**补了一行** ⇒ `conversations.length` 比
  「服务器给的行数」**多 1** ⇒ **两个数**从同一处派生 ⇒ 我第一版的结论是「**都**换成服务器行数」。
- ⚠️ **那个结论是错的**：
  - **翻页 offset** ⇒ 真缺陷（offset 多 1 ⇒ **中间那条会话被静默跳过**，用户永远看不到它）
    ⇒ 单独记 `serverRowsServed`（服务器给了多少行）当**游标**；
  - **底部「已加载 X / Y」** ⇒ **不是**缺陷 —— 补进去的那条**确实显示在侧栏里**
    ⇒「已加载 51 / 71」是**真话**；改成 50 反而是**谎报**。
- ⇒ **纪律**：派生出来的每个数，先问「**它声称的是什么**」：
  - 声称「**界面上有几条**」⇒ 用**界面那个数组**的长度（用户**数得出来**）；
  - 声称「**服务端给了多少行**」⇒ 用**服务端行数**（那是**游标**）。
  ⇒ 两个口径**不能互相顶替** —— 顶替了就必有一处变成谎报。
- ⭐⭐ **「改成新口径」这个动作本身**要有变异守着**：否则下一个人会「顺手统一一下」
  ⇒ 又把谎报换回来（还顺便把真话改成了谎话）。

### 41. ⭐⭐⭐ 守门人自己也要被检查（2026-10-30 批次 8-J）

用 Playwright 把**用例目录本身**纳入类型检查（`frontend/tsconfig.tests.json`
覆盖 `e2e/` 30 个 + `tests/` 67 个文件），当场揪出 **23 条类型错误**与 **3 个真缺陷**。

### 41.1 ⭐⭐⭐ **类型错误在运行时是「隐形」的**

| | 语法错误 | **类型错误** |
|---|---|---|
| vitest / playwright 跑起来 | ✅ 会红 | ⭐ **不会红** |

⇒ esbuild 只做**转译**、不做类型检查 ⇒ 一条断言如果传错了参数类型，
  它可能**静默通过**或**静默不生效**。
⇒ 本项目的用例是**守门人**（产品缺陷靠它们暴露）⇒ **守门人自己写错 ⇒ 没人知道**。

- ⭐ **纪律**：新增一类文件（用例、脚本、配置）⇒ 立刻问一句
  **「它进类型检查了吗」**。
- ⚠️ **拆成两个 tsconfig，不是一个**：根 `tsconfig.json` 只管 `src`（`npm run build` 走它），
  `tsconfig.tests.json` 管用例 ⇒ 否则**构建会被测试拖住**。

### 41.2 ⭐⭐⭐ **多传一个参数 ⇒ 那条消息从来没被人看见**

Playwright 的 `expect.poll` 签名是 `(actual, messageOrOptions?)` ⇒ **只收 2 个参数**。
而 7 处写成了 `expect.poll(fn, { timeout, intervals }, '失败说明')`
⇒ **第三个参数被丢弃** ⇒ 这些断言**失败时**，输出里**从未出现过**那句中文说明
（"180 秒内没有拿到任何回答"、"切走再切回来, 对话内容不见了" …）
⇒ 排查时只剩一句干巴巴的 `expect.poll timed out`。

- ⭐⭐⭐ **纪律**：**API 的参数个数是契约** —— 少传/多传**不报错**，只会被**悄悄忽略**。
  ⇒ 「被静默忽略的第三个参数」是**最难查的一类缺陷**：不报错、有后果、无痕迹。
  ⇒ 正确写法：把消息放进选项对象的 `message` 字段（Playwright 支持）。

### 41.3 ⭐⭐ **mock 的形状必须由类型钉住**

`tests/officeFullscreen.test.tsx` 的详情 mock 返回的是**嵌套壳**
（`{ employee: {...}, tasks: [] }`），而真实 API 返回**扁平**的 `OfficeEmployeeDetail`
⇒ 组件读 `detail.recent_tasks.length` 会直接 **TypeError**。
⭐ 为什么一直没炸：那条用例**只测沉浸层、从不打开抽屉** ⇒ 这个 mock 从未被调用
⇒ **错得很安全**。

- ⇒ **纪律**：mock **必须按接口类型标注**（显式返回类型 / `satisfies`）
  ⇒ 形状错了**编译期**就红，而不是等某个人碰巧打开抽屉时炸。

### 41.4 ⭐⭐⭐ 「守卫能红」的自证**本身也会揪出守卫太弱**

8-J 的 CI 守卫第一版是 `ci.yml.includes('tsconfig.tests.json')`
⇒ 探针把**真正的命令**换掉后，守卫**照样绿** —— 因为我在 ci.yml 里写的**说明注释**里
也有这个字符串 ⇒ **grep 整个文件**把注释当成了证据。

- ⭐⭐⭐ **纪律**：判据要落在「**真正被执行的东西**」上，不是「文件里出现过这个字符串」。
  ⇒ 修法：只看**非注释的可执行行**。
- ⇒ 这条与 §40 是**同一族**：**"守卫红了"不等于"它守的东西坏了"**，
  反过来 **"守卫绿了"也不等于"它还在守"** ⇒ 两边都得实测。

### 40. ⭐⭐⭐ 「变红」还不够 —— 还要验**红因是哪一条**

- 断言只判「失败了」⇒ 它分不清「因为**我要守的东西**坏了」与「因为**别的东西**坏了」
  ⇒ 报出来的是「变红了」这件事，**不是**「那条性质被守住了」。
- 8-I 收官补：新加 M10（offset 用数组长度）/ M11（底部提示用服务器行数）⇒
  用一次性探针**实跑**（施加变异 → 跑守卫 → 打印**失败断言原文** → 字节级还原）⇒
  M10 红在**效果断言**（`c_50 被静默跳过了`）而不是机制断言上 ⇒ **红因唯一**。
- ⇒ **纪律**：新写的守卫，**红因也要验**：把失败断言的**原文**打出来对一眼 ——
  它必须**就是**它要守的那条性质。
- ⚠️ 探针自身也会瞎：8-I 第一版探针把「期望串」写成**变异注释里的字样**
  而不是**断言消息**⇒ 探针报「红因不对」，真相是**守卫红得完全正确**
  ⇒ 又一次印证 **「我的工具瞎了」与「被测对象没报」长得很像** ⇒ 归因前先分清是哪一层。

### 52. ⭐⭐⭐ 把一条**低频路径**改成**高频路径** ⇒ 先问「这条路径上有什么会被替换掉」

- 8-K 让 `loadFromServer` 的**替换分支**从「一年跑一次的首屏加载」变成「**每次搜索都跑**」
  ⇒ 而那个分支只留服务端行 ⇒ **本地草稿被抹掉** ⇒ 正在流式输出的提问与回答一起消失。
- ⭐⭐ **可复用的判断**：改动一条路径的**触发频率**时，先把这条路径上
  「**会被整体替换掉的东西**」列一遍 —— 本例是**本地草稿**（它只存在于内存）。
- ⭐⭐⭐ 顺带一条**同款处理**的推论：8-I 的「把 pending 会话补进列表」也是往列表里插行，
  它插的行**不占**服务器窗口 ⇒ **不影响翻页游标**；
  本批的草稿**也是**不占窗口的额外行 ⇒ 两者应当**同款处理**
  ⇒ 这就是 `mergeDrafts`（按 id 去重、草稿置顶）的由来。

### 53. ⭐⭐⭐ 「改产品代码」与「改守卫锚点」之间，选**语义更少动**的那条

- 8-K 动了后端 SQL 的子句顺序 ⇒ **顺手打断了 5 条旧锚点**（`--check-anchors` 当场报出来）。
- 两条路：改旧锚点（4 条）／改**产品代码**让旧锚点**原样恢复**（2 条后端锚点）✔ 选了后者
  （把三条查询的 WHERE 统一成「LIKE 在前、归属在后」⇒ 8-H / 8-I 的两条后端锚点原样恢复）。
- ⇒ **纪律**：**旧锚点是旧性质的"契约"** ⇒ 改锚点 = 改契约（要重新论证那条变异还守同一条性质）；
  改产品代码让它恢复 = 旧性质**原封不动**。
  ⇒ 只有当**语义真的变了**（本批前端 4 处：搜索词从组件私有搬到 store、判空顺序变了）
  才去改锚点 —— 且要**在报告里写清哪条变了、为什么**。

### 54. ⭐⭐ 「锚点命中 2 次」比「命中 0 次」**更危险**

- 命中 **0** 次 ⇒ `--check-anchors` **当场报错** ⇒ 看得见（8-K 报出 4 处）。
- 命中 **2** 次 ⇒ `re.search` 取**第一个** ⇒ 变异落到**另一处** ⇒ 守卫**照样绿**
  ⇒ **静默失效**（8-K 报出 1 处：8-I 的锚点在改完 SQL 后命中了 2 次）。
- ⇒ **纪律**：同形代码越多，锚点越要**精确到行**（带行尾区分）——
  8-K 的 mine_count 与 pending_where 两行**逐字相同** ⇒ 只能靠**上下文**区分。

### 55. ⭐⭐ 注释符必须匹配它**所在的那门语言**

- 8-K 的变异把 `# 变异: …` 写进了 **SQL 字符串内部** ⇒ **SQLite 不认 `#` 注释**
  （只认 `--` 与 `/* */`）⇒ SQL 变成 `sqlite3.OperationalError: unrecognized token: "#"`
  ⇒ 守卫是**报错红**的，不是「断言红」的 ⇒ **红因错了**。
- ⇒ 是**红因探针**当场抓到的（第一次跑就红因不对）⇒ 8-K 的 B1 / B8 已改用 `--` ⇒ 复跑 2/2 正确。
- ⇒ **可复用的判断**：`#` 在 Python 里是注释、在 SQLite 里是**语法错误**；
  `//` 在 TS 里是注释、在 Python 里是**除法**。
  ⇒ 写变异替换串时先问「**这行归哪门语言管**」（含「它是不是在字符串里」）。
<!-- SEC52:END -->

### 56. ⭐⭐⭐ 后端补了真值 ≠ 界面显示了真值 —— **渲染层还会再封一次顶**

- 8-L 的头号修复是「后端下发 `total`，前端别再拿 `.length` 顶替」。
  ⇒ 修完一看界面：任务台写 **137** ✔，右下角角标写 **99+** ⛔。
- ⭐⭐⭐ **同一个数，在不同渲染路径上会被截断成不同的样子** ⇒ 读者无从判断哪个是真的。
- ⇒ **可复用的判断**：修「计数值」时，要沿着数据流**逐层问「这一层会不会再截断一次」**：
  接口分页 → 存储聚合 → 状态派生 → **组件渲染**（徽标组件的默认参数也是一层）。
  ⇒ 只查后端接口形状，会漏掉最后一层（而那一层恰恰是用户唯一看到的那层）。

### 57. ⭐⭐⭐ 过滤得太「干净」会把**坏消息**一起藏起来

- 8-L 中途一度把大盘 `doc_count` 改成「只算 `status ∈ (ok, partial)` 的**可用**文档」
  （理由：失败文档没有可用分片）⇒ **那个判断是错的**，代价有两处：
  ① 大盘写「文档总数 3」而文档管理页列着 4 份 ⇒ **同名不同义**；
  ② `doc_status` 分布里**永远不可能出现「失败」** ⇒ 一次导入失败在大盘上变成了
  「这份文档不存在」，用户连「该去修」都不知道。
- ⇒ 改回「**全部可见文档**」（与文档管理页同一集合、同一权限口径）；
  失败文档照样计入「文档总数」，而它对「知识分片」的贡献**天然是 0**
  （失败路径不写 `chunk_count`）⇒ 「文档数」与「分片数」本来就是两个集合，**这是事实**。
- ⭐⭐⭐ **可复用的判断**：给任何计数加过滤条件时，必须回答
  **「被滤掉的东西去哪了」** —— 如果它**哪儿都不去**（只是消失了），
  那这个过滤就是**把坏消息藏起来**，比不过滤更糟。
  ⇒ 判据：被滤掉的类别必须在**另一个可见的地方**出现（状态分布 / 失败清单 / 告警）。

### 58. ⭐⭐⭐ 「无效变异」自己会冒出来 —— 变绿时先问「是守卫没用，还是变异没破坏性质」

- 8-L 有一条变异「大盘趋势图用了另一个窗口（`days=30` → `days=45`）」实测**变绿**。
- ⭐⭐ 真相：那条变异**没有破坏它声称的性质** —— 趋势图的**数据**仍受 30 天 `cutoff` 约束，
  改大的只是图表多出来的 15 个**空日期** ⇒ 「KPI 提问数 == 趋势和」这条断言**照样成立**。
- ⇒ 处置**不是**把变异删了事，而是**补一条守卫断言**（趋势的**跨度**必须等于声称的窗口）
  ⇒ 变异随即变红，且红因正确。
  ⇒ 同时**另加**一条真正能破坏该性质的变异（KPI 提问数去掉窗口条件 ⇒ 回到全量）。
- ⇒ **可复用的判断**：「变异后仍绿」有**两种**真相 ——
  ① 守卫没在守（性质没被守住）② **变异是无效的**（它压根没破坏那条性质）。
  ⇒ 判定动作：**读那条变异到底改了什么语义**，别急着改守卫。

### 59. ⭐⭐ 「响应体形状变更」是**破坏性契约变更** —— 连自己写的 e2e 都是消费方

- `GET /api/tasks` / `/api/approvals` 从裸 list 改成对象 ⇒ 消费方不止前端：
  4 处 e2e（`approvals.spec.ts` / `approvalFixtures.ts` / `workforce.spec.ts` / `workspace.spec.ts`）+
  1 处后端测试（`test_approval_api.py`）⇒ **一个都不漏地**一起迁。
- ⭐⭐ **顺带揪出 e2e 里的一处「第二份真相源」**：`observability.spec.ts` 里写死了
  `运行数 (30d)` ⇒ 窗口改成 7 天后**当场变红** ⇒ 它自己就是那个"前端不许写死天数"的反例。
  ⇒ 改法：断言跟着**后端下发的 `window_days`**走。
- ⇒ **可复用的判断**：改响应体形状时，把「**谁在读它**」列全 —— 包括**测试**与**脚本**。
  ⇒ 测试里的硬编码字面量是**最隐蔽的一类第二份真相源**（它不报错，只是悄悄过期）。

### 60. ⭐⭐ 守卫的名字不等于守卫的内容

- `test_api_returns_active_total` 名字说「API 返回了 active_total」，**断言的却是 repo 层**的函数
  ⇒ 端点把 `active_total` 写死成 0 时它**照样绿** ⇒ **它没守它声称的东西**。
- ⇒ 改成打**真实的 HTTP 响应**（前端读的就是那一个字段），并补一条「端点字段缺失就红」。
- ⇒ **可复用的判断**：写完守卫先问一句
  **「这条用例的**名字**承诺的东西，被破坏时它真的会红吗？」**
  ⇒ 名字里的「API / 界面 / 端到端」是**承诺**，断言里没有对应的那一层 = 承诺落空。

### 61. ⭐⭐ 探针自己也会骗人（两条都踩了）

- ① 造文档时给 error/processing 行塞了 `chunk_count=5`（**不真实**的形态）
  ⇒ 真实 ingest 路径下失败文档**不写** `chunk_count`（= 0）⇒ 探针的形态必须与真实行为一致。
- ② 用 **admin** 身份做「大盘 vs 文档页」对照（admin 看得见全部 ⇒ 4 vs 4 **测不出差异**）
  ⇒ 改用 **viewer** **同身份**对照才暴露出 4 vs 3。
- ⇒ **可复用的判断**：探针的**数据形态**要来自真实路径；**对照**必须**同身份**。
  ⇒ 否则探针给的不是"证据"，是"一个看起来像证据的数字"。
<!-- SEC53:END -->

### 62. ⭐⭐⭐ 「一个功能看起来有配置界面」≠「它生效」—— 要问**谁在运行时读这份配置**

- `role_permissions` 表**全仓只有一个读取点**（`admin.py:466`，只用来显示「权限数」），
  鉴权读的是 `app/rbac.py` 的**硬编码字典**。
- ⇒ 自定义角色的 `role_<hex12>` 被原样传进字典查表，`.get(name, set())` **恒空**
  ⇒ 该用户所有受保护端点 403、**连 public 文档都检索不到**（全盘不可见）；
  而界面照常显示「配了 N 个权限」。
- ⇒ ⭐ **可复用的判断**：判断「配置类功能是不是真的存在」，要问的是
  **「谁在运行时读这份配置」**，而不是「界面上能不能改」。
  ⇒ 查配置表时顺手数一数**读取点**：只有 1 个（而且是展示用）⇒ 这功能是假的。

### 63. ⭐⭐⭐ 两份名单并存时，先查它们是不是同一份 —— 否则「显然正确」的修法会变成回归

- 8-M 第一轮决策选的是「鉴权全部走 DB（DB 优先）」，看起来显然正确。
- ⭐ 调查阶段查出：`permissions` 表种子里**缺 4 个权限码**
  （`task:read` / `task:create` / `action:approve` / `action:execute` ——
  Slice 6 只加进了字典、没进表），`role_permissions` 种子是手抄的三份名单（13/5/1）。
- ⇒ 「DB 优先」会让 **editor 丢 3 个任务权限、viewer 丢 1 个** ⇒ 任务台对非 admin 全线 403
  ⇒ **那是回归不是修复**。
- ⇒ **可复用的判断**：把真相源从 A 挪到 B 之前，先把 **A 与 B 的内容逐条对一遍**
  （本批是「字典 17/8/2 vs 表 13/5/1」）。
  ⇒ 两个口径不一致时，**先统一口径，再谈迁移**。

### 64. ⭐⭐⭐ 「空集」与「没给」是两义 —— 判据只能是**键在不在**

- 8-M 第一版把 `UserContext.permissions`（**默认值是空集**）直接透传给权限链
  ⇒ 直接 new 出来的 `UserContext`（没经过鉴权入口）被当成**零权限用户**
  ⇒ **连 public 文档都看不到**（实测：大盘「文档总数」直接变成 0，4 条既有用例当场红）。
- ⇒ **可复用的判断**：**同一个值在不同上下文里可能有两义**（空集 = 「确实没有」/「压根没给」）。
  ⇒ 判据要用**能区分二者的东西**（这里是**键在不在**），不要用**值本身**。
  ⇒ 与 §57「过滤得太干净会把坏消息一起藏起来」同族：**缺省值站在哪一侧，决定了谁被误伤**。

### 65. ⭐⭐ 「不可自锁」有两条路径，堵一条不够

- 路径一：**改矩阵**把 admin 的 `role:manage` 勾掉 ⇒ 改完没人能改回来。
  ⇒ 修法：系统角色的矩阵**由代码定义、不可编辑**（前端禁用 + 后端 409，**两层都在**）。
- 路径二：**降级人事**把唯一的 admin 改成 viewer ⇒ 同样没人能改回来。
  ⇒ 修法：会让**持有 `role_admin` 的人数变成 0** 的改动 ⇒ **409**。
- ⇒ ⭐ **可复用的判断**：写「防止自锁」的守卫前，先把**所有能减少管理员数量/权限的动作**列一遍
  （改矩阵 / 改角色 / 改人 / 删角色 / 删人）⇒ 逐条问「这条能不能把人关在门外」。

### 66. ⭐⭐ 展示层必须显示**实际生效**的那份，不是「配置表里存的那份」

- 8-M 之前 `GET /api/admin/roles` 读 `role_permissions` 表 ⇒ admin 显示 **13** 个权限，
  而实际生效的是 **17** ⇒ 界面上的「权限数」与用户真实能力对不上。
- ⇒ 修法：系统角色返回**代码常量**（= 生效的那份），自定义角色读表（= 它的真相源）。
- ⇒ ⭐ **可复用的判断**：凡是「展示某项能力/数量」的地方，判据是
  **「运行时用的是哪一份」**，不是「配置存在哪张表」。
<!-- SEC54:END -->

### 67. ⭐⭐⭐ 同一个标识可以有两种存法 —— 解析时**两种都要试**

- `task_approvals.requested_by` 存量落过**两套口径**：新数据写 `user_id`、旧数据写 `username`
  （`app/tasks/approval.py:61-63` 自承；同一条审批链路早就有 `decider_aliases` 专门对付这件事）。
- ⇒ 修法（`app/auth/user_repo.py::resolve_user_display_names`）：**user_id 与 username 都试**，
  命中任一口径即同一人；**认不出来就不进映射**。
- ⇒ ⭐ **可复用的判断**：只要一个字段的历史写入路径不止一条，
  读它的时候就要问「**历史上都写过什么形态**」——
  只认一种 ⇒ 另一半的数据**永远显示成裸 id**，而且不报错。
- ⇒ 与 §64 同族：**同一个值在不同上下文里可能有两义**；这里的两义不是「空/没给」，
  而是「**两种口径都合法**」。

### 68. ⭐⭐⭐ 「解析不出来」与「解析出来是空」必须可区分 —— **不许编名字**

- 后端解析不出来时返回 `None`（**不进映射**），界面回落到**原始值**。
- ⇒ ⭐ **可复用的判断**：**显示裸 id 是「难看但为真」；显示编出来的名字是「好读但撒谎」**。
  ⇒ 宁可难读，不可撒谎 —— 编名字还会把**两个不同的人**显示成同一个（更坏）。
- ⇒ 配套：`user:` / `employee:` 前缀分流；`system` / `queue` / `unknown` 是**非人类行为体**，
  **直译**（系统 / 队列 / 未知），**不去用户表里找** ——
  一个恰好叫 `system` 的**人**会被显示成「系统」。

### 69. ⭐⭐ 后端加了新取值而前端没加 ⇒ **跨源守卫**会红（词表不许手抄）

- `SOURCE_LABELS` 最初只写了 `manual / event / schedule` ——
  但 `scripts/dev/seed_demo_tasks.py` 的 `DEMO_SOURCE = "demo"` **也是真取值**
  （演示任务会进任务台）⇒ 漏了它，界面上会摆一个裸 `demo`。
- ⇒ 守卫读的是**后端两个独立来源**（`app/actions/bus.py` 的状态常量 +
  `app/api/tasks.py` 的来源描述 + `seed_demo_tasks.py` 的 `DEMO_SOURCE`），
  不是人手抄的清单。
- ⇒ ⭐ **可复用的判断**：**前端词表不许手抄后端词表** ——
  手抄的清单在**两边各改一次**时必然漂移，而且漂移无声（界面上多一个英文枚举）。
  ⇒ 判据要落在「**后端的真相源**」上，让守卫自己去读。

### 70. ⭐⭐ 总量算不出来时是 `null` 不是 `0` —— `0` 会被读成「本来就是空的」

- 图谱 `stats` 现在是四个数：`node_count`（**实际加载**）/ `edge_count` /
  `total_node_count`（**真实总数**）/ `truncated`。
- ⚠ 总数**算不出来**时 `total_node_count` 是 `null`，**不是 `0`**：
  `0` 会被界面读成「图谱是空的」⇒ 那正是「**降级把故障伪装成正常**」。
- ⇒ ⭐ **可复用的判断**：给「算不出来」找替身时，先问「**这个值会被读成什么**」——
  `0` / `""` / `[]` 都会被读成「**确实没有**」，
  而「不知道」必须长得跟「确实没有」**不一样**（与 §57、§64 同族）。

### 71. ⭐⭐ 「用例红了」≠「产品坏了」—— 先分清断言**锚点**错没错

- 本批两条前端用例一开始是红的，**产品是对的**：红的原因是**断言没落到那个内容上**。
- 两个形态（都是「红得像产品坏了，实际是断言写错」）：
  1. **内容默认折叠 / 默认不挂载** —— 员工工作台的跨任务流水里每个任务**默认折叠**，
     动作表要点开任务行才挂载 ⇒ 不点开就断言 ⇒ 得到「内容不存在」的**假红**。
  2. **文本被拼在同一个节点里** —— 工具列渲染 `server_id · tool_name`
     **拼在一个 span**（`ext_finance · create_reimbursement`）
     ⇒ `getByText` 的**整串精确匹配**匹配不上 ⇒ 又一个假红。
- ⇒ ⭐ **可复用的判断**：红了的第一件事是**看断言锚的是什么**：
  - 内容要**先点开**再断言；
  - 文本**被拼接**过 ⇒ 用**正则子串匹配**，别用整串精确匹配。
- ⇒ 与 §51.5 同族：**红了就改产品 = 可能把一个正确行为改成错的，且没有证据支持那个改动。**

### 72. ⭐⭐ 一张表有多个渲染点时，按「渲染点」列清单，不按「页面」列

- G-24（原始英文枚举）在前端有 **4 个渲染点**：任务台动作账本、员工工作台的**任务页签**、
  员工工作台的**跨任务流水页签**、编排页审计流水的**「结局」列**。
- 最初的修复只覆盖 3 处 ⇒ 跨任务流水**照样漏英文枚举**（自己写的那条新守卫当场抓住）。
- ⇒ ⭐ **可复用的判断**：查缺陷清单时按「**这个组件被渲染在几个地方**」列，
  改几处就得守几处；按「页面」列 ⇒ 「改了一处、另一处照旧」会被算成「已修复」。

### 73. ⭐⭐⭐ 产品行为被**有意改掉**时，守着旧行为的守卫会红 —— 改守卫，**别把产品改回去**
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 本批 G-24 把界面上的原始英文枚举换成中文 ⇒ `frontend/e2e/taskflow.spec.ts`
  里那条「动作账本里出现 `EXECUTED`」的旧守卫**当场变红**（第 3 片首次跑的唯一失败）。
- ⇒ ⭐ **红的含义不是「产品坏了」**，而是「**这条守卫钉的是旧契约**」。
  ⇒ 处置：**改守卫** —— 而且改法要**引用新的真相源**，不是把字符串换成新的硬编码：
  本例改成 `ledger.getByText(ACTION_LABELS.EXECUTED)`
  （**从 `src/stores/workforce.ts` 直接 import**），并**顺带**钉住
  「原始枚举不得出现」⇒ 旧守卫的**意图**（"动作被重放了"）保住了，
  覆盖还**变强**了（顺带钉住 G-24）。
- ⇒ ⭐ **反面做法**：为了让用例变绿，把界面改回显示 `EXECUTED`
  ⇒ 等于**把一个刚修掉的缺陷放回去**，而且没有证据支持这个改动。
- ⇒ 与本节前一条（§71 假红）的区别：**§71 是断言没落到内容上**（锚点错）；
  **§73 是断言落到了内容上、但内容被有意换掉了**（契约变了）。
  ⇒ 两者都要**先问「红的是哪一种」**，再决定改产品还是改守卫。
<!-- SEC55:END -->

---

### 74. ⭐⭐⭐ 前端的能力判断必须按**权限码**，不能按**角色名**

- 修前：前端 `TASK_MANAGE_ROLES = ['admin','editor']`、`canSee(view, roles)`；
  后端 `require_permission("task:create")` ⇒ **两套口径**。
- 角色的形态**有两种**：系统角色是短名（`admin`/`editor`/`viewer`），
  自定义角色是 id（`role_<hex12>`）⇒ 按角色名判时**自定义角色一个能力都判不出来**。
- ⇒ ⭐ **可复用的判断**：**角色只是权限的来源，不是判据**。
  凡是「这个用户能不能做 X」的问题，判据必须是**后端实际拿来做放行的那一个值**，
  否则自定义角色 / 临时授权 / 未来的细粒度角色一律在界面层**静默失效**。
- ⇒ 修法：后端下发 `permissions`（唯一入口 `app/rbac.py::resolve_user_permissions`），
  前端按码判（`views.ts::canSee` / `WorkforceView` 的 `canCreateTask` / `canRunTask`）。

### 75. ⭐⭐⭐ 「界面上看得见的权限」必须与「后端实际生效的那份」是**同一份**

- 前端把 `user` 冻在 localStorage（`initFromStorage` 只读不刷新），
  而后端**每个请求现查** `user_roles` ⇒ **提权后界面不显示、降权后界面还在**（点了就 403）。
- ⇒ 新增 `GET /api/auth/me`（现查）+ 前端 `refreshUser()`（启动时拉一次）。
- ⇒ ⭐ 拉不到 `/me` 时**保持原样、不清空用户** —— 清空会把「取不到」演成「没登录」
  （把用户踢出界面）。这与「unknown 必须存在」同族：**算不出来 ≠ 算出来是没有**。
- ⇒ 配套的**跨源守卫**：前端用到的每个权限码必须真实存在于后端权限目录
  ⇒ 打错一个字母，那个能力**静默**不出现（不报错、不告警、界面就是少一个东西）。

### 76. ⭐⭐ 「没权限看」与「没有待办」必须在**每一个渲染点**上都可区分

- 8-F 在**审批中心**钉住了「403 ≠ 空态」（store 的 `approvalsForbidden` / `approvalsLoadError`），
  但通知抽屉是同一份数据的**第三个渲染点** ⇒ 那个性质在那里**复发**。
- ⇒ 本批补一条**渲染点清单不变量**：凡是消费 `approvals` / `selectedEvents` 的组件，
  必须被某个 `frontend/tests/` 文件 **import**（⇒ 至少被渲染过）。
- ⚠️ **诚实边界**：「被 import」证明的是「**这个组件被渲染过**」，
  不是「它的每一处行为都被断言了」—— 后者靠各条具体断言。
- ⇒ ⭐ **可复用的判断**：修「同一份数据有 N 个渲染点」的缺陷时，
  守卫也要按**渲染点**列，不按「页面」列（§72 已记）——
  而**清单**要能机械核对，否则下一次新增渲染点又没人守。

### 77. ⭐⭐ 跨源守卫读「后端的全集」之前，先确认那个全集**本身是真的**

- 后端审批状态原先散落在 **6 个文件**（`repo.py` / `api/tasks.py` / `actions/bus.py` /
  `actions/resume.py` / `tasks/runner.py` / `evaluation/action_guards.py`）各写各的。
- ⇒ 守卫读到的「全集」如果是手抄的某个文件里的四个值，那份「全集」**本身就是假的**
  ⇒ 前端按假全集配表，真多出来的那个状态照样漏英文。
- ⇒ 先把散落字面量**收编成常量**（`repo.py::APPROVAL_STATUSES`），再让守卫读它。
- ⇒ 判定「常量外还有没有散落字面量」要用 **AST**，不能用正则 ——
  正则分不清「**常量定义里**的字面量」与「**散落在业务代码里**的字面量」。

### 78. ⭐⭐ 守卫扫源码前先**剥注释**

- 跨源守卫要扫「前端用了哪些权限码」/「后端散落了什么状态」，
  而**注释里**恰恰会写上这些码（解释性注释爱写 `'task:create'`）⇒ 不剥注释就**假红**。
- ⇒ JS 用正则剥、Python 用 `tokenize` 剥（各语言用各语言的办法）。
- ⇒ 本批实测踩到**两次** —— 这类假红不报错、不告警，只是让守卫天天误报 ⇒ 守卫被忽略。

### 79. ⭐⭐⭐ 变异替换串是**逐字插入**目标文件的 —— 想写字面引号要**直接写**

- 框架的替换机制：正则匹配 + **逐字拼接**（只手工回填 `\1`）⇒ 替换串里写的
  `\"` 会**原样落进文件** = 「反斜杠 + 引号」。
- 落进 `.tsx` 就是**语法错** ⇒ esbuild **收集期**就报错 ⇒ 守卫**根本没跑**
  ⇒ 那不是「守卫变红」，是**假绿**（实测 2 条：通知抽屉摊裸 task_id / 审批状态不翻中文）。
- ⇒ 修法一：替换串改用**单引号定界**的 raw string（`r'... "..." ...'`）⇒ 字面引号不带反斜杠。
  ⚠️ 但 **Python 目标**里 `\"` / `\\` 是**合法**的（字符串里的转义）⇒ 不能一刀切地禁。
- ⇒ 修法二（更根治）：给框架补 **TS/TSX 落盘前语法预检**（esbuild）——
  `.py` 侧早有 `compile()` 预检，TS 侧一直缺 ⇒ 这类坏变异现在**在落盘前**就被拦下，
  而不是白跑一整轮。
- ⇒ ⭐ **可复用的判断**：**「收集期报错」≠「断言失败」**。
  判红必须区分「**因为我要守的性质坏了**」与「**因为文件根本跑不起来**」。

### 80. ⭐⭐ 改了契约之后，既有守卫的**夹具**也属旧契约

- 本批把能力判据从角色名换成权限码 ⇒ 三处旧夹具必须迁移：
  `taskRunAction.test.tsx` 的 `setup()`（角色名数组 → 权限码数组，**测试名同步改**）、
  `moduleRail.test.tsx` 的「管理」入口用例、
  `viewsRegistry.test.ts` 的「管理页需要 admin 角色」。
- ⇒ 改法要**引用新的真相源**，不写死新字符串：
  `viewsRegistry.test.ts` 改成读 `VIEWS.admin.requiresPermission` 本身
  ⇒ 换码时守卫会红，而不是跟着漂。
- ⇒ 与 §73 同族（守卫钉旧契约 ⇒ 该改守卫，别把产品改回去），但这里多一层：
  **夹具**也算契约的一部分 —— 只改断言不迁夹具，下一个人会以为那条用例在测新东西。

### 81. ⭐⭐ 全量并行下的**超时抖动**不是产品回归 —— 但它是**真问题**

- 本批全量 vitest 出现 2 处失败：`viewsRegistry.test.ts`（真·旧契约，已按 §80 处理）
  与 `displayNames.test.tsx` 的「跨任务的动作流水页签」——
  后者报的是 **timeout 5000ms**，实测用了 **9181ms**；**单独跑 2.8s 通过**
  ⇒ 是**整机内存压力下的抖动**（本机 15.41GB、空闲长期 0.5~3GB），不是产品回归。
- ⇒ 处置：**只给那个文件**放宽（`vi.setConfig({ testTimeout: 20_000 })`），
  其余文件仍用默认 5s ⇒ **真挂死的用例仍然快速暴露**，不会被宽松预算掩盖。
- ⇒ ⭐ **可复用的判断**：看到 timeout，先问「**单独跑过吗**」。
  单独跑过 = 负载问题（改预算）；单独跑也超 = 产品/用例真慢（改产品）。
- ⇒ ⭐ 与 §71/§73 一起构成一条完整的分诊表：
  **红了先分诊** —— 断言错（§71）/ 契约变了（§73、§80）/ 负载抖动（本条），
  **只有确认是产品坏了才动产品**。
<!-- SEC56:END -->

---

### 82. ⭐⭐⭐ 「界面不许许诺做不到的事」—— 三族缺陷，一个共同形状

- 8-P 一次做完 9 条：控件族（选了不起作用的筛选器 / 没有 `onClick` 的死按钮 /
  承诺了界面上不存在的入口）、数字口径族（同一句承诺 / 同一个窗口各有一份副本）、
  工具侧（同一份数据被请求两次 / 快照拿过期成绩当现状）。
- ⇒ 三族的共同形状：**机制层面一切正常**（端点通、按钮在、字段有），
  **效果层面全错** ⇒ 守卫必须打**效果**，打机制必然全绿。
- ⇒ ⭐ 典型样本：
  - 筛选器**能选**，但表格**不按它过滤**（用户以为在缩小范围 ⇒ 漏看文档）；
  - 按钮**能点**，但既无 `onClick` 也无 `href`（点了什么都不会发生）；
  - 统计**有值**，但窗口是前端写死的（改后端窗口只改得到一半）。
- ⇒ ⭐ **界面不许诺做不到的事** 与 §80/§81 合起来是一条完整的分诊表：
  先问「**这句话/这个控件在界面上真的成立吗**」，再问「**守卫钉的是新契约还是旧契约**」。

### 83. ⭐⭐⭐ 「兜底路径正常」**不等于**「主路径正常」

- 8-P 首轮变异自证里，「名册统计不下发窗口天数」**没红** ⇒ 守卫看着在守，实际什么都没守。
- 根因：**空库**时名册对每个员工都走 `_empty_employee_stats()` **兜底**
  ⇒ **repo 主路径根本没被执行过** ⇒ 守在兜底路径上的守卫打不到它。
- ⇒ 纪律：同一个值有**两条产出路径**（主路径 / 兜底路径 / 降级路径）时，**两条都得被断言**；
  且主路径那条必须**先造出触发它的数据**，否则它永远在「没被执行」的状态下「看起来是好的」。
- ⇒ ⭐ 这与 §73「守卫钉旧契约」同源：**守护的位置**错了，断言写得再细也没用。

### 84. ⭐⭐⭐ 「相等的两边」让跨源断言**恒真** ⇒ 假绿

- 浏览器级要验「界面上的窗口 == 后端给的窗口」，而后端窗口是 7、前端写死的也正好是 7
  ⇒ 两者相等 ⇒ 断言**恒真**，哪怕前端**压根没读**后端字段。
- ⇒ 修法：**路由拦截**把后端返回的 `window_days` 改成 23（不可能是写死值）
  ⇒ 前端只要还写死 7 就立刻露馅。⚠️ 拦的只是**载荷**，HTTP / RBAC / 渲染链路全是真的。
- ⇒ ⭐ **可复用的判断**：凡是「界面显示的 == 后端给的」这种断言，
  先问「**这两个值会不会碰巧相等**」。相等 ⇒ 断言不成立 ⇒ 必须制造一个**不等**的取值。

### 85. ⭐⭐⭐ 取消变异脚本 ⇒ **变异残留在工作区** ⇒ 后续断言以「产品坏了」的假象变红

- 8-P 我在第一条变异没红时 `task_stop` 掉脚本去修守卫 ⇒ 脚本用 `finally` 还原文件，
  但进程被**杀掉**时 `finally` **不执行** ⇒ 变异态留在磁盘上。
- ⇒ 重跑同一批用例时**基线红了**，症状是「前端渲染出写死的 7 日完成」——
  看起来像产品回归，真相是**自己的工具没还原**。
- ⇒ 处置：全仓扫变异特征串（覆盖 `backend/app` + `frontend/src`）后还原；
  **命中要区分代码与注释**（注释里写「此前这里写死了 7」是**正常的**，那是修法说明）。
- ⇒ ⭐ 与已有的两条并列成**三层分诊**：
  **工作区层**（文件没被还原）/ **清单层**（锚点漂移，命中 0 次，§86）/
  **判据层**（收集期报错 ≠ 守卫变红，§79）。
- ⇒ ⭐ **别拿「中途取消」换时间**：一次变异自证十几分钟，忍一忍；
  真要停，先记下「哪些文件处于变异态」再停。

### 86. ⭐⭐ 变异**锚点**会随产品代码搬家而漂移（静默失明）

- `--check-anchors` 报了一条：`[8-L] 右下角待审批角标改回数已加载行` 的锚点**命中 0 次**。
- 根因：8-P 把 `MessageDock.tsx` 那一行从 `approvalsTotal` 改成了 `pendingApprovalCount`
  ⇒ 8-L 的锚点指向的**写法**已经不存在。
- ⇒ 性质没变（角标仍必须用后端给的总数，不是已加载行数），变的是写法
  ⇒ **锚点跟着产品代码搬家**，并改成**新写法**的变异。
- ⇒ ⭐ 这正是 `--check-anchors` 存在的理由：**锚点写错是一个静默失效**——
  症状（「一切正常」）与「变异写错了」完全一样。

### 87. ⭐⭐ 同一规则的 N 个消费点 ⇒ 规则**只写一处**（store 里的纯函数）

- 「待批 N」有三个消费点（`MessageDock` / `NotificationDrawer` / `WorkforceView`）。
  ⇒ 判据（「这个数能不能显示」）写在 **store 的纯函数** `pendingApprovalCount` 里，
  三处只调用它 ⇒ **抄 N 份就会漏掉第 N+1 个**（与名册「在飞去重」的锁同一条纪律）。
- ⇒ 同款：审批去重的锁也放 **store**（拥有该不变量的那一层），**按 `status` 分键**
  （pending 与 approved 是两个集合，合并它们等于把一个集合的结果写进另一个的口袋）。
- ⇒ ⚠️ 只合并**并发**，**顺序请求照发**（审批完一条要刷新 ⇒「有数据就跳过」会让界面停在第一帧）。

### 88. ⭐⭐ 「拿不到」就**不显示**，而不是回落成写死的值

- 统计窗口缺失 ⇒ 「完成 / 失败」这两项**不显示**（窗口未知就报未知）；
  响应时限缺失 ⇒ 那一句**不显示**（不许回落成一句前端自己写死的话）。
- ⇒ 这与「`unknown` 必须存在」是同一族病：**算不出来 ≠ 算出来是没有**。
- ⇒ ⭐ 跨源扫描这类守卫必须**先剥注释**（§78）：
  每一处**修好的地方**都在注释里写着「此前这里写死了 7 日」，不剥就全部假红。
<!-- SEC57:END -->

---

### 89. ⭐⭐ PowerShell `>` 重定向写的是 **UTF-16LE** ⇒ 按 UTF-8 读会拿到乱码，且"按字符统计"会**静默归零**

- 8-P 收官时用 `python -m pytest ... > zz8p_full.txt 2>&1` 存全量结果，
  PowerShell 5.1 的 `>` 用的是**默认编码（UTF-16LE）**，不是 UTF-8。
- ⇒ 症状：`Get-Content -Encoding UTF8` 读出来是 `․․․ [  2 %]` 这种**字符之间夹空格**的乱码；
  再拿正则去数 `.` / `F` / `E`，**全部匹配 0 次**
  ⇒ **看起来"一条失败都没有"，其实一个字符都没读对**。
  （本批实测：`-Encoding UTF8` ⇒ 匹配 0；`-Encoding Unicode` ⇒ 进度与摘要都正常。）
- ⇒ 修法：读这类文件用 `Get-Content -Encoding Unicode`；
  要写 UTF-8 就显式 `Out-File -Encoding utf8` / `Set-Content -Encoding utf8`。
- ⇒ ⭐ **可复用的判断**：**「我的脚本什么都没找到」与「文件里真没有」必须能区分**
  —— 与 §79「收集期报错 ≠ 守卫变红」、§86「锚点漂移是静默失效」同族：
  **空结果要先证伪「读对了但确实没有」，再下结论**。
  ⇒ 判据：**换个编码再读一次**，或先打印**首 120 字符**确认自己读到的是不是预期文本；
  末行的 `N passed, M skipped` **必须能逐字读出来**才算读到结尾。
<!-- SEC58:END -->

---

### 90. ⭐⭐⭐ 「清单」≠「覆盖」—— 判据要打在**效果**上，不是打在「有人碰过这个文件」

- 8-O 的不变量判据是「该组件**被某个测试 import 过**」。
- 8-Q 查出的活缺陷（编排页摊裸英文状态）恰恰**既在手写清单里、又被 import 过**
  ⇒ 那条判据**结构上就抓不到它**（它对那一处恒绿）。
- ⇒ 三层判据取代它：
  ① **推导式**：渲染点从源码**推导**出来，手写清单必须与推导结果**双向对账**；
  ② **效果级**：每个渲染点必须**走该族的真相源**（标签表 / 显示名 / 后端下发字段）；
  ③ **元守卫**：渲染点清单**只许**住在**一处**（散落的硬编码路径 ⇒ 红）。
- ⇒ ⭐ 覆盖度信号（「被 import 过」）**保留但降级为辅助** ——
  它与效果级**互补，不顶替**：前者答"有没有人碰过"，后者答"走没走真相源"。
- ⇒ 推论：**「在清单里」与「被验过」是两件事** ⇒ 任何以清单为判据的守卫，
  都必须再加一条**效果级**判据，否则清单会变成"已完成"的错觉。

### 91. ⭐⭐ 手写清单必须与**推导结果**对账，否则漂移是必然事件

- 8-O 的 `APPROVAL_CONSUMERS` 漂移过一次：8-P 把 `MessageDock` 改成读纯函数
  `pendingApprovalCount` 之后，旧正则**再也扫不到它** ⇒ 它被清单判成「已不消费」。
- ⇒ 修法不是"记得更新清单"，而是**让清单从源码推导出来**
  （锚 = 该族**独占**的字段名；同名不同源用 `exclude` 分开）。
- ⇒ ⚠️ **词法推导是超集，不是精确集合**：假阳性（只读 action、只 import 类型）可接受
  —— 性质检查只在文件**真的渲染该族字段**时才触发 ⇒ 不会假红。
- ⇒ ⚠️ **推导为空是最危险的假绿**：扫描规则悄悄失效 ⇒ 推导结果变空 ⇒ 清单也被判成空
  ⇒ 全绿，而实际一个渲染点都没被检查 ⇒ 必须有一条「推导非空且 ≥ N 个」的守卫。

### 92. ⭐⭐ 规则只写一处：跨系统的渲染点清单住**独立共享模块**，不住在测试文件里

- 8-O 的三份清单与 8-P 的那份分别住在两个测试文件里 —— 它们**互不知道对方**
  ⇒ 各自漂移、各自漏点。
- ⇒ 收编成**单一真相源** `backend/tests/render_points.py`；
  既有文件改为**别名引用**；单点断言的目标路径也收编进 `rp.PATHS`。
- ⭐ **核心逻辑必须住独立模块，不能住在测试文件里**：
  变异注册表里有**直接改测试文件**的变异 ⇒ 判据若与测试文件同生共死，
  变异"顺手"就把判据删掉/改弱 ⇒ 变异变成 no-op（7-X 实测踩过）。
  ⇒ 与 `tests/_mcp_guard.py` 同款理由。

### 93. ⭐⭐ 判据不许是**空判据**：「import 过 / 提到过」恒真

- 本批新建的族性质里有一条写成 `requires_field("RISK_LABELS")` ——
  而该判据只问"这个标识符在文件里出现过吗" ⇒ **import 行就足以满足它**
  ⇒ 把那一列的查表整个删掉也照样通过 ⇒ 那是一条**空判据**。
- ⇒ 这与 8-O 那条「被 import 过」是**同一族病，只是低了一层**。
- ⇒ 修法：要求存在**真的** `LABELS[...]` **表达式**（import 行不满足）。
- ⇒ ⭐ **可复用的判断**：一条判据若能被"只 import、根本不用"满足，
  它就不是判据，是**许愿** ⇒ 每条新判据都要问一句：
  **"把用法整个删掉，它还成立吗？"** 成立 ⇒ 是空判据。

### 94. ⭐⭐ 拦截路由**别用 glob** —— 会误伤 dev server 提供的**源码模块**

- 本批写浏览器级 e2e 时用 `page.route('**/api/tasks**')` 喂探针数据，
  结果它把 vite 提供的**源码模块** `http://localhost:13211/src/api/tasks.ts`
  **一起匹配上**（两者同形，都含 `api/tasks`）。
- ⇒ 那个模块请求被 fulfill 成 JSON ⇒ 前端的**模块图当场断掉**
  ⇒ **整个应用外壳都挂不上**（`module-rail` 永远不出现，4 条用例全在第一步就红）。
- ⇒ 症状极具欺骗性：看起来像"登录态坏了"，真因却在**拦截规则**。
- ⇒ 修法：用 **URL 判定函数**（只按 `pathname` 判定 `/api/tasks` 与 `/api/tasks/...`）。
- ⇒ ⭐ 通用化：**路由拦截的匹配面必须比"我想拦的那个"窄**
  —— dev server 与静态托管会把**源码路径**和**接口路径**摆在同一个命名空间里。

### 95. ⭐⭐ JS/TS 块注释里写 `**/` 会**提前闭合**注释

- 本批在 e2e 文件的头部注释里写了 `**/api/tasks**` 来描述一个 glob
  ⇒ `**/` 里的 `*/` **当场闭合**了块注释 ⇒ 后面整段变成代码
  ⇒ 报错是 `TS1005 ';' expected` + 一串 `TS1127 Invalid character`，
  **完全指不到真正的原因**（那一行注释本身）。
- ⇒ 本批**踩了两次**（第一次是注释、第二次是修注释时又写回去）。
- ⇒ 通用化：注释里要举"含 `*/` 的字面量"的例子时，
  **改写成不含 `*/` 的形式**（例如只写 `api/tasks`），
  或把例子放进**行注释**（`//` 不受 `*/` 影响）。
- ⇒ 与 §86「锚点漂移是静默失效」、§89「读取层编码」并列：
  **三个层次都会产生"报错指错地方"的同一类症状** ⇒ 分诊时先看**报错那一行之前**有什么。

### 96. ⭐⭐⭐ 「入口存在」不等于「事情会发生」—— 入口的**后果**必须被验

- 8-O / 8-P / 8-Q 守的都是「界面上那**一句话**是不是真的」（显示的 = 后端生效的那份 /
  不许许诺做不到的事 / 同一份数据的几个渲染点同一口径）。
- 8-R 盯的是**更靠下的一层**：**点下去之后到底发生了什么**。而那一层此前在浏览器级
  **一条都没有** ——「交办任务」全文搜不到；引用来源的闭环只在 e2e 文件的**头注释**里
  声称存在、全文无一条断言；文档原文件预览**没一条用例点开过原文**。
- ⇒ 通用化：**任何"入口"都要问一句「点下去之后发生的那件事，谁在验？」**
  —— 入口本身有测试、后果没有，是最常见的覆盖形状：
  **按钮有测试 ⇒ 看起来有覆盖 ⇒ 实际后果没人管**。
- ⇒ 推论：**「有入口」与「有后果的覆盖」是两件事** ⇒ 任何以入口为判据的守卫，
  都必须再加一条**后果级**判据（点下去 → 界面上的变化 / 后端的真值）。

### 97. ⭐⭐ 同一个动作的**两份实现**必须一起修，并加一条**不许漂**的守卫

- 「任务台的『新建任务』」与「工作台的『交办任务』」是**同一件事的两份实现**：
  一份有权限门控 + 成功提示 + 错误处理，另一份三样全没有。
- ⇒ 只修一份 ⇒ 缺陷照旧 ⇒ **同族缺陷就是这么长出来的**。
- ⇒ 修法：两份**一起**修，并加一条**结构层**守卫（两个弹窗的 `onOk` 都必须有
  `try` / `catch` / 错误提示 / 表单校验早退）⇒ 下一份漂了会红。
- ⇒ 通用化：**发现同族实现时，"两份都改"是底线，"加一条不许漂的守卫"才是闭环** ——
  只改不改判据，下一次加第三个入口时同样的洞会再开一次。

### 98. ⭐⭐ 共享槽位的**口径**必须由调用方声明 —— 写操作后的重载不许"无条件全量"

- `store.tasks` / `store.tasksScope` 是**共享槽位**：任务台看全量、工作台看"按某人"。
  建任务后的重载若用**无 filter** 的 `loadTasks()` ⇒ 把工作台的口径冲掉
  ⇒ 徽标退化成「—」，提示文案还谎称「正在取…」（其实请求早已结束）。
- ⇒ 这正是 8-L 立的「**计数必须同源**」契约被打破 —— 契约立了，**写路径没遵守**它。
- ⇒ 修法：`store.createTask(data, filter?)` 把 filter **原样回传**，
  每个调用方**显式声明**自己要的那个集合。
- ⇒ 通用化：**任何"共享槽位"上，写操作后的重载都必须带调用方的口径** ——
  无条件全量重载会把别人的口径冲掉，而症状是"某个页面上的数忽然变成了 —"，
  极难联想到"另一个页面刚做过一次写操作"。

### 99. ⭐⭐ 溯源链的**落点**必须带身份标识 —— 追到了对象，却说不出是哪一个

- 从对话里点一条**引用来源**跳到文档抽屉，抽屉里只有
  `MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系`，而抽屉标题又只是通用的「文档」
  ⇒ **一个文件名都不显示** ⇒ 用户认不出是哪份文档
  ⇒ 「引用溯源」断在最后一步：追到了文档，却追不出是哪一份。
- ⇒ 通用化：**任何"从 A 跳到 B"的链路，B 的落点必须显示 B 的身份**
  （文件名 / 标题 / 用户名）—— 落点只显示"这类东西的元信息"时，
  跳转**没有完成它的用途**（用户还得自己回去找）。

### 100. ⭐⭐ 变异替换串**不许带捕获组** —— 探针必须是结果的**连续子串**

- 变异脚本落盘前会做一次**读回探针**校验：把替换串里的 `\1` 去掉，
  再 `.strip()` / 去掉 `#` 注释尾巴，得到的字面量**必须出现在结果里**。
- ⇒ 而替换串是**逐字插入**的（只手工回填 `\1`）⇒ 带 `\1` 时
  探针会变成 `{<Button` 这种**实际不存在的连续串**（真实结果是 `{` + 缩进 + `<Button`）
  ⇒ 变异被**自己的探针**拦下，报「变异替换未写入文件」。
- ⇒ 修法：**替换串里不用捕获组** —— 把缩进写死进替换串，
  或把锚点改成"匹配整段"的形式。
- ⇒ 通用化：任何"替换后读回确认写进去了"的校验，其**探针**必须是结果的**连续子串**；
  凡是需要"回填捕获组"的替换串，探针与结果之间一定隔着被去掉的占位符 ⇒ 必然对不上。
<!-- SEC59:END -->

### 101. ⭐⭐ 「两个口径」必须**互补不顶替** —— 只守否定式会被"整段删掉"骗过

- 「没权限时**不许**提到那个按钮」这条守卫，只守否定式 ⇒
  把那句引导文案**整段删掉**也一样通过（界面里什么都没有，也确实没提到那个按钮）。
- ⇒ 修法：**两条一起守** —— 否定式（「没权限时不许出现」）+
  肯定式（「有权限时**必须**出现」）⇒ 删掉与乱加都会红。
- ⇒ 通用化：写「不许出现 X」的守卫时，必须同时有一条「该出现时它出现」的守卫；
  否则那条守卫只是在**防加**，不防**删**，而"删掉整个功能"是最常见的"优化"。

### 102. ⭐⭐⭐ 「清单齐了」**不等于**「有人覆盖」—— 声明侧与覆盖侧必须**各判一次**

- 8-R 给「交办任务」加了 `task:create` 门控 ⇒ `EmployeeWorkspace.tsx` **成了**一个
  能力门控点 ⇒ 8-O 立的 `test_t4_permission_gate_file_list_is_complete` **当场变红**：
  「它不在 `PERMISSION_GATE_FILES` 里 ⇒ 它的门控逻辑不在任何守卫的覆盖范围内。」
- ⇒ ⭐ 分诊纪律：这条红**不是**「产品坏了」，而是「**契约变了**」
  （清单的契约就是"声明所有门控点"）⇒ 处置是**改清单 + 补对应断言**，
  **绝不把门控撤回去**（那等于把刚修掉的缺陷放回去，而且没有任何证据支持）。
- ⇒ 而"补对应断言"这一步逼出了更深的一层：清单是**声明侧**，
  权限码扫描是**推导侧** ⇒ 双向对账只保证「**没漏登记**」，
  **保证不了**「登记了的那几个**真的有人管**」⇒ 与 8-Q 的「清单 ≠ 覆盖」同族。
- ⇒ 修法：补一条**覆盖度**判据（每个登记的门控点都必须被至少一个守卫文件
  **在代码里**点名），并写进三条纪律：
  ① 只认**代码**里的路径字面量（注释不算 —— 否则"在注释里写一句『这个文件由 xxx 守』"
     就能骗过它）；
  ② ⭐ **判据所在的文件自己不算覆盖**（凡调用该推导的文件一律排除）
     —— 否则这条判据可以被"在自己文件里提一句文件名"骗过（**不许断言自己**）；
  ③ 它是**覆盖度信号**，不是「证明有守卫」⇒ 与效果级判据**互补**，不能互相顶替。
- ⇒ 通用化：**任何"清单"都要问一句「登记进去的那些，真的有人管吗？」**
  —— 清单的完备性（没漏）与清单的**覆盖度**（有人管）是**两个口径**，
  只判前者 ⇒ 清单可以齐得很而覆盖是空的。

### 103. ⭐⭐⭐ 「删掉会腐化的实测数」只是**第一半** —— 写死的快照**本身**也会腐化
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 8-P 把观测面板上会腐化的**实测成绩**删掉了（"意图准确率 91.7%"那一类），
  理由是"数字不会自己变，面板会拿过期成绩当现状"——
  ⭐ 但 8-S 实测发现：留下的**静态声明**一样会腐化，而且腐化得更**沉默**：
  · 守卫报表里点名的 `demoBadgeGuard.test.ts` **这个文件根本不存在**（真身是 `.tsx`）
    ⇒ 面板展示的是一个**不存在的守卫**；
  · 另一条 PASS 写的是「右下角浮动消息面板存在性」，
    而那个守卫**早已不守**这个性质（源码里连"浮动消息面板"都没了）
    ⇒ 面板在**转述一个已经改掉的性质**。
- ⇒ 通用化：**凡是界面上写死的声明，都要有一条跨文件对账的守卫**——
  文件名必须**逐字真实存在**；转述的话必须落在被转述者**真实存在**的用例标题里
  （判据：归一化后是那条标题的**子串** ⇒ 允许忠实摘录，不许转述已改掉的性质）。
- ⇒ 推论：**写死不是豁免，是把"腐烂"从代码里搬到了界面上**——
  写死的东西必须**换一种方式被钉住**（对账），而不是"反正写死了就没人管"。

### 104. ⭐⭐⭐ 注释里的「有守卫钉着」**也是一条会腐化的声明**

- `GOLDEN_SNAPSHOT` 上方的注释写着「用例总数 = 金标集**真值**(有 docs 守卫钉着)」。
- ⇒ 8-S 实测：那个 docs 守卫只钉 `docs/interview/README.md` 与 glossary，
  **压根不覆盖这一份** ⇒ 注释里那句"有守卫钉着"是**假的**，
  而它比代码更容易腐化——因为它**看起来**已经有保障了。
- ⇒ 通用化：**代码注释里凡是断言"某处有/没有守卫/测试/覆盖"的，都不被任何东西守着**
  ⇒ 要么去掉，要么被机制钉住；**"注释说有人管"与"真的有人管"是两个口径**。
- ⇒ 与 §102「清单齐了 ≠ 有人覆盖」同族，但更隐蔽：
  那一条是**清单**自称覆盖，这一条是**注释**自称覆盖——两者都靠"自称"。

### 105. ⭐⭐ 判据要按**红因**分流 —— 一条总断言红了，你不知道是哪一条坏了

- 8-S 的对账器一开始返回一坨字符串 ⇒ 一条"没有违规"的**总**断言红了，
  你分不清是**数字**错了、**文件名**错了，还是**描述**腐化了
  ⇒ 那条断言本身就没有诊断力（§101 的"互补不顶替"讲的是**覆盖面**，
  这一条讲的是**可分诊性**）。
- ⇒ 修法：判据返回**带 kind 的结构化违规**
  （`golden_total` / `guard_missing` / `guard_desc` / `anchor_drift` / `claim_too_short`），
  每条用例只断言自己那一个 kind ⇒ **红因就是用例名**。
- ⇒ 通用化：**同类性质多于一条时，不要塞进一条断言**——
  要么拆成多条（一条一个红因），要么让判据返回结构化结果；
  "红"必须能直接读出"**哪一条**坏了"，否则分诊成本全压在人身上。

### 106. ⭐⭐ 判据打在**哪一层**，决定了它能抓哪类失效

- 8-S 的变异实测出一个反直觉的事实：
  变异把**常量**改对（`48` → `47`）⇒ 源码层与效果层**都**红；
  变异只把**渲染层**的数字吃掉（常量一个字没改）⇒ **源码层必然绿**，只有效果层红。
- ⇒ 通用化：**某层"没红"有时不是它失职，而是那条失效形态在这一层根本不存在**
  ⇒ 判据选层时先问「**这类失效在这一层表达得出来吗？**」；
  报告结论时也要说清「哪一层抓到了、哪一层结构上抓不到」，
  而不是笼统说"有覆盖"。

### 107. ⭐⭐⭐ 展示层引用的**原文会进源码** ⇒ 它会撞上别的守卫的**文本扫描**

- 8-S 给观测页写「守卫报表」清单时，每条描述用的是那个守卫文件里
  **真实 `it()` 标题的忠实摘录**（面板不再"转述"守卫在做什么，而是**指着守卫自己的话**说）。
- 挑中的第一条是 `tokens.css **没有** [data-theme="dark"] 覆盖块`
  ⇒ 这段**字面量**进了产品源码 ⇒ 当场撞上 `themeTokens.test.ts` 的
  「全站不再有 data-theme 属性」那条守卫（它的扫描是**文本匹配**：`/dataset\.theme|data-theme=/`）
  ⇒ **vitest 当场红**。
- ⭐ 分诊：产品**没坏**（源码里并没有真的 `data-theme` 属性）、契约**没变**、
  那条守卫**也没错** ⇒ 这是「**引用**」撞上了「**文本扫描**」
  ⇒ 处置 = **换同来源的另一条真实标题**（同一文件里就有
  `全站不再有 data-theme 属性 (只有一档 ⇒ 没有"当前是哪档"这件事)`），
  **不改那条守卫**（放宽别人的守卫来迁就自己的展示 = 把守卫变弱）。
- ⇒ 通用化：**展示层引用的原文会进源码** ⇒ 它会撞上别的守卫的**文本扫描**
  ⇒ 挑引用时要问一句「**这段字面量在别处是不是被禁？**」
  ⇒ 宁可换同来源的**另一条**真实标题，也**不要去放宽**别人的守卫。
- ⭐ 与 §103 同族但方向相反：§103 说"写死的声明会腐化"，
  这一条说"写死的声明**还会连累别人**" ⇒ 两者都要在**写死之前**想清楚。

### 108. ⭐⭐⭐ 「取不到」与「没有」是**两件事** —— 失败态不许被渲染成空态/零值

- 8-T 实测坐实 4 条活缺陷，代价都不是"难看"，是**用户会照着假象行动**：
  · 名册取不到 ⇒ 显示「名册还没有员工。」+「员工由后端 profile 声明注册」
    ⇒ 用户去**改配置、加模块**（真相只是这次请求挂了）；
  · 任务列表取不到 ⇒ 显示「还没有交办过任务。」+「点右上角交办任务派第一个活给他」
    ⇒ 用户**再派一单**；
  · 办公室抽屉后端降级 ⇒ 照旧断言「没有进行中的任务。」
    ⇒ 一次数据库故障被读成「这人从来没干过活」；
  · trace 账本聚合吞异常返回全 0 ⇒ 「运行数 0」「LLM 调用 0」「¥0.00」
    ⇒ 一次 SQLite 故障被读成「我们没花钱」—— 而这个面板的**全部用途**就是控成本。
- ⭐⭐⭐ 规则在本仓库**早就有**（`VirtualOffice` 的「不是『大家都没在干活』—— 是没取到数据」、
  审批中心的 403/500 分流、办公室的 `unknown` ≠ `idle`）⇒ **规则已存在，只是有的视图漏了**
  ⇒ 这正是「同一规则的 N 个消费点 ⇒ 规则只写一处」的典型 ⇒ 修法不是逐处打补丁，
  是**把规则收成一处**（`fetchState.ts::fetchPhase()` + `FetchNotice.tsx`）。
- ⭐⭐ 判定优先级不可换：`error > loading > degraded > empty > ready`。
  · `error` 在最前 —— 请求已失败时显示「正在取…」是撒谎；
  · `degraded` 在 `empty` 之前 —— 降级时那个空是「**算不出来**」的空，不是「它没有」。
- ⭐⭐ 文案必须**否定「没有」这个读法**：光说「取不到」不够，用户仍可能读成「那就是没有」
  ⇒ 「不是「没有」—— 是没取到。」
- ⭐⭐⭐ 这件事在**单元测试里看不见**：组件拿到空数组时，它根本不知道这个空数组是
  「真的没有」还是「请求挂了」⇒ 区别只存在于**请求是否失败**这一层
  ⇒ 必须有**真的让请求失败一次**的那一层守卫（浏览器级拦截端点）。
- ⇒ 通用化：**任何"数据是空的"的界面，先问一句「这个空是『没有』还是『没取到』？"**
  ⇒ 答不上来就说明判定没接上，而不是文案不够好。

### 109. ⭐⭐⭐ 错误状态必须**分域** —— 共用一个 `error` 字段会串台

- 8-T 实测：`workforce` store 里有一个**共用**的 `error` 字段，**6 个操作都往它写、
  0 个组件读它** ⇒ 请求挂了没人知道 ⇒ 界面把它渲染成「没有」。
  更糟的是它**会串台**：名册失败会把任务台也染成「取不到」。
- ⇒ 拆成 `rosterError` / `tasksError` / `actionError` 三个分域字段。
- ⭐⭐ 消费点必须核对**作用域**才归属某个错误：`loadTasks` 失败时**也要记 scope**
  （与 `loadApprovals` 同款判据），否则先前的错误会被后来的成功请求"冲掉"。
- ⭐⭐ 判定"这个错误归不归我"必须是**纯函数**（`isAllTasksScope(scope)`），
  不能散在组件里各写一遍。
- ⇒ 通用化：**一个错误字段服务多个作用域 ⇒ 必然串台** ⇒ 错误字段的粒度
  必须 ≤ 数据作用域的粒度。

### 110. ⭐⭐⭐ antd Table 必须**显式接管空态** —— 默认的「暂无数据」是一句关于现实的断言

- antd Table 不声明 `locale.emptyText` 就会落回默认的「暂无数据」
  ⇒ 那是在断言「真的没有数据」⇒ 请求挂了就变成一句**假话**。
- ⇒ 每一张**渲染运行时数据**的表都要显式接管空态
  （`locale={{ emptyText: <FetchNotice .../> }}`）。
- ⭐⭐⭐ 判据必须做成**逐表**，不能做成 file 级 —— 同一个文件里两张表，
  file 级只看得见"这个文件接了没有"，看不见"每张表接了没有"。
- ⭐⭐⭐ 反向守卫会**咬住自己**：8-T 给成本面板的表补了 `locale.emptyText` 兜底之后，
  于是「空态文案」在 Empty 分支与 Table 分支**都会出现**
  ⇒ 只断言文案的守卫从那一刻起变成了**假绿**（"空态分支被换掉"它也不红）
  ⇒ 断言必须盯**形态**：空态必须由 **Empty 组件**渲染（`.ant-empty`），
  不能是表格的占位行冒充的。
- ⇒ 通用化：**文案断言要配一个形态断言** —— 组件库的兜底文案会把假绿藏起来。

### 111. ⭐⭐⭐ 「清单 ≠ 覆盖」必须**双向** —— 登记表 + 豁免表（理由必填）

- 8-T 的消费点登记表（`FETCH_STATE_CONSUMERS`，15 条）回答「谁必须遵守这条规则」；
  但**只**有登记表是不够的：反向看「源码里新长出来的空态声明有没有登记」
  才拦得住"规则又散出去了"。
- ⇒ 双向 = 登记表（谁必须用）+ **豁免表**（谁不用，**理由必填**）
  （`FETCH_STATE_EXEMPT_EMPTY_FILES`，13 条）。空理由等于没登记 ⇒ 守卫当成漏网。
- ⭐⭐ 豁免表的价值不在于"放行"，在于**逼人写一句为什么**
  ⇒ 「这个空态是失败态本身」「这个空态不是关于数据的断言」这类理由写下来之后，
  下一个人想加一条豁免时，会先看到前一条的理由，从而知道自己该不该加。
- ⭐⭐⭐ 登记表的**减法**也要能红：8-T 的变异里有一条专门把一个消费点从登记表里摘掉
  ⇒ 那个视图立刻变成没人管的死角，而登记表看上去还是齐全的
  ⇒ **清单本身也会腐化**，必须有守卫盯着它。
- ⇒ 通用化：**任何"谁必须遵守"的清单，都要同时守"少了一个"和"多了一个"。**

### 112. ⭐⭐ 「接对了函数、没接对信号」是**第三种**失效形态

- 8-T 补了一条判据才发现的形态：`fetchPhase({ loading, count: n })`
  —— 调用了共享判定，但**没把 `error` 接进去** ⇒ 判定永远返回 empty/ready
  ⇒ 请求挂了照样显示「没有」。
- ⭐⭐⭐ 它**躲过**了"这个文件调用了共享判定吗"那条判据
  ⇒ 只查"调用了"完全看不见它 ⇒ 判据得问的是「**失败信号接进去了吗**」。
- ⭐⭐ 该判据必须**同时认得简写**形式（`fetchPhase({ loading, error, count: n })`）
  —— 只认 `error:` 会把简写**误判成漏接**（实测：`DocumentManager` 就是简写，
  一度把基线判成不干净）。
- ⇒ 通用化：**判据要问"信号接进去了吗"，而不只是"函数用上了吗"**
  —— 接线有三档：没接函数 / 接了函数没接信号 / 接了函数也接了信号。

### 113. ⭐⭐⭐ 改产品会让**既有变异锚点静默失效** —— 每轮改产品后必须跑 `--check-anchors`

- 8-T 改了 `LlmCostPanel` 的空态三元（加了降级分支）与任务台徽标（加了"取不到显示 —"的分支）
  ⇒ 两条 8-L/8-S 时期的变异锚点**命中 0 次**
  ⇒ 那两条变异从此**被静默跳过**（"锚点写错 ⇒ 该条变异在本 checkout 不适用"）
  ⇒ 症状（一切正常）与"变异写错了"**完全一样**。
- ⭐⭐⭐ 是 `--check-anchors` **当场报错**才发现的
  ⇒ 这条工具就是为这件事存在的，**每轮改产品后必须跑**（不是"跑变异时顺手跑"）。
- ⭐⭐ 修法是**改锚点、保持语义不变**（"空态判据引入第二个真相源"仍是那一条），
  而不是删掉那条变异。
- ⭐⭐ 锚点要**跟着产品的语义走**：用 `[^']*` 匹配破折号之类的**可变文案**，
  别把文案写死进锚点（否则文案一改又是静默失配）。
- ⇒ 通用化：**任何"靠文本定位"的验证工具，产品一改就要重跑它的自检**
  —— 否则它会安静地少守一条性质。

### 114. ⭐⭐⭐ 判据只认**整个文件** ⇒ 会被**别的分支**满足（弱代理）

- 8-T 第一版后端降级判据写的是"整个 `tracer.py` 里出现过 `"degraded": True`"
  ⇒ 而该字面量在文件里有**两处**（`aggregate_traces` 与 `aggregate_llm_cost` 各一处）
  ⇒ 改坏其中一个，另一个仍满足它 ⇒ 判据形同虚设，
  而**症状与"没问题"完全一样**。
- ⇒ 改成**按函数切段**断言（每个聚合函数里 `True` / `False` **各恰好一处**）。
- ⭐⭐⭐ 通用化：判据的**作用域**必须比它想守的对象**更窄**
  —— 「这个文件里有 X」永远弱于「这个函数里有 X」。
- ⭐⭐ 与 §103/§104 同族：那里的失效是"**声明**会腐化"，这里的失效是"**判据**太宽"
  ⇒ 两者都会让人得出相反的结论，而且**都没有报错**。

### 115. ⭐⭐⭐ 守卫钉住「效果」≠「效果点选对了」

- 8-T 给动作账本加了 `actionError` + 表格 `locale.emptyText`，
  源码层判据（"这个文件调用了 `fetchPhase`"）**全绿**、
  变异自证（10 条 `[8-T]`）**全绿**。
- ⭐⭐⭐ 但界面上那句话**还在**：「这个任务还没有执行任何动作。」
  —— 因为**外层分支先于**表格的空态接管了空数组
  ⇒ 表格 `locale` 里的 `FetchNotice` **不可达**。
- ⇒ 通用化：**"守卫证明了这个文件用了共享判定" ≠ "界面上那句话被换掉了"**
  ⇒ 效果层必须覆盖**每一个会说出那句话的渲染点**，
  而不是"这个文件里有一个 `FetchNotice` 就算数"。
- ⭐⭐ 同族：**antd Table 只在 `dataSource` 为空时渲染 `locale.emptyText`**；
  外层若已用 `!x || x.length === 0` 分支接管 ⇒ 挂在那儿的失败提示**永远不出现**。
  ⇒ 挂 `emptyText` 之前先确认那个分支**可达**。
- ⭐ 与 §113 互补：§113 说"改产品会让锚点静默失效"，这一条说
  "**改产品会让守卫盯错地方**" ⇒ 两者都不会报错，症状都是"一切正常"。

### 116. ⭐⭐⭐ 推导规则的**截取边界**要落在语义边界上，不是"下一个同类声明"

- 8-T 新导出 `isAllTasksScope`（读**任务作用域**）后，渲染点守卫当场红：
  推导出来的 approvals 渲染点多出 `OrchestrationPage.tsx`。
- ⭐⭐⭐ 根因在**规则**这边：`store_reader_names()` 取函数体时找的是
  **下一个 `export function `**，而 store 的下一个顶层导出是
  `export const useWorkforceStore = create(...)`（**不是** function）
  ⇒ 找不到 ⇒ body 退化成「往后 1500 个字符」
  ⇒ **扫进了整个 store 的初始状态**（`approvals: []` / `approvalsTotal: 0`）
  ⇒ 一个**读任务作用域**的函数被误判成「读审批数据的纯函数」。
- ⇒ 处置：**改判据、不改产品** —— 边界改成"下一个**顶层导出**"
  （`function`/`const`/`let`/`var`/`class`/`type` 都算）。
  ⇒ 这个改动只会**去掉误判**、不会漏掉真判（函数体必然结束于下一个顶层导出）。
- ⭐⭐ 症状极具欺骗性：它长得**像**"产品引入了新的审批渲染点"
  ⇒ 而修产品的方向是错的（那会把一个真实存在的视图登记成审批渲染点，
  并让它去满足一条它本来就不该满足的性质「task_id 必须配 task_title」）。
- ⇒ 通用化：**"红了的守卫"先问「是契约变了，还是规则变了？」**
  ⇒ 规则变了就改规则 —— 而且要**改得比原来更准**，不是把断言放宽。

### 117. ⭐⭐⭐ 可选链只护**一层** ⇒ 载荷残缺时**整块崩掉**；夹具缺字段要用 `satisfies` 让**编译期**抓住

- 8-T 收尾：vitest 全量红 4 条（`tests/appDrawer.test.tsx`），
  失败信息是「Unable to find an element with the text: 财务专员」。
- ⭐⭐⭐ 根因**不是**断言错、也不是契约变：8-T 给抽屉正文**第一次**读
  `detail.active_tasks`，写成 `detail?.active_tasks.length` ——
  可选链**只护住了 `detail`**，没护住数组
  ⇒ 载荷一旦缺这个字段就是 `TypeError: Cannot read properties of undefined (reading 'length')`
  ⇒ **抽屉正文整块抛错白掉**（姓名/岗位/三段明细全看不见）
  ⇒ 4 条用例一起红，且**红因与用例名无关**（看起来像"抽屉坏了"）。
- ⭐⭐ 三条修法（**缺一不可**）：
  ① **可选链逐层写全**：`detail?.active_tasks?.length`；
  ② **缺字段也算「取不到」**（降级），不能落回「没有进行中的任务。」
  —— 否则"取不到"又被说成了"没有"（这正是本批 §108 要消灭的那件事）；
  ③ **测试夹具用 `satisfies` 而不是 `as`**：`as` 会把"少一个字段"**静音**
  （TS 不报错，运行时才炸），`satisfies` 才会让**编译期**抓住
  ⇒ 缺字段在 `tsc` 就红，不必等渲染时炸。
- ⭐⭐⭐ 通用形态：**可选链是"链"，不是"伞"** ——
  `a?.b.c` 只保证 `a` 不为 null，`b` 照样可能是 undefined
  ⇒ 凡是**链式取值**，每一层都要问一句"这层也可能是 undefined 吗"。
- ⭐⭐ 夹具的**诚实性**也是产品的一部分：一个靠 `as` 掩盖缺口的夹具，
  会让"正常路径"与"残缺路径"**看起来一样**
  ⇒ 8-T 的**正对照**用例差点被这种夹具顶掉（正对照失效 = 守卫只剩半条命）。
- ⇒ 推论：**夹具里出现的字段 = 后端真的下发的字段**；两者对不上时，
  要么补全夹具、要么把产品降级化，**不要**靠 `as` 抹平。

### 118. ⭐⭐⭐ 浏览器级的断言必须**限定在画布里** —— 整页定位器会「红因指错方向」，还会**假红**

- 8-T 手工变红自证 M4（共享判定把「真的没有」当成失败）**顺带暴露**：
  `page.getByTestId('fetch-notice')` 是**整页**查找 —— 而「取不到」的提示**左栏也有**
  （`DocumentRailGroup` 是 8-T 的消费点之一）⇒ 页面上出现**第二个**失败提示时，
  这条断言就变成 **strict mode violation**（"resolved to 2 elements"）
  —— 红是红了，但**红因指错了方向**（看起来像"这条用例坏了"）。
- ⭐⭐⭐ 更糟的那条：「任务台**不该**是失败态」原本断言的是**整页**
  `[data-phase="error"]` 计数为 0 ⇒ **任何别的挂件**失败（哪怕跟任务台毫无关系）
  都会让它**假红** ⇒ 守卫会对着不相干的故障喊。
- ⇒ 修法（**不改产品**）：画布是 antd `Content` 上的 `.view-enter`（App.tsx），
  左栏在它**外面** ⇒ 断言一律限定到画布：
  `canvas(page).getByTestId('fetch-notice')` / `canvas(page).locator('[data-phase="error"]')`。
- ⭐⭐⭐ 通用形态（本条最值钱的一句）：**"页面上有且只有一个 X" 是一个隐含假设** ——
  而「规则只写一处」这个**正确做法本身**，就会让同一种提示出现在**多个挂件**上
  ⇒ 整页定位器因此**天然歧义**。
  ⇒ **"规则只写一处" 与 "断言必须限定" 是一对**：前者让提示复用到多处，
  后者让断言说清"是哪个视图" ⇒ 少任何一半，守卫都会开始制造噪声。

### 119. ⭐⭐⭐ 「这一页有几条」**永远不是**总数 —— 计数必须由后端单独算，且**不受 limit 影响**

- 8-U 实测（数字真相源族 P1+P2 共 5 条，全部**无守卫**）：
  - 办公室抽屉标题写「任务 (20)」—— 那 20 是 `recent_tasks` 这一**页**的长度
    （真实 137 条）⇒ **一句关于现实的假话**；
  - `active_task_count` 被 `limit=50` 封顶 ⇒ 数据量一涨，数字**永久停在上限**；
  - 图谱抽屉「关联节点 (50)」—— 那个 50 是 `LIMIT 50` 的**截顶**；
  - 名册与办公室对「这个人现在在干什么」**各有一套** ⇒ 等审批的人被名册说成"在忙"、
    被办公室说成"等审批" ⇒ 两处都在说谎。
- ⭐⭐⭐ 通用形态（三个同源形状）：
  ① **`.length` 不是总数** —— 列表接口返回的是**一页**，`.length` 是这一页的条数；
  ② **截顶不是总数** —— `LIMIT` 截掉的部分在界面上**完全不可见**，
  于是那个数看起来像个**恰好等于上限**的真值；
  ③ **两个口径不能互相顶替** —— 名册的"有没有非终态任务"与办公室的
  "执行中/等审批/排队/空闲"讲的是**同一件事**，却各写一套 ⇒ 必然漂。
- ⭐⭐ 修法（**不改口径，换真相源**）：
  ① 计数一律由后端**单独算**（`repo.count_tasks` / `repo.employee_status_counts`），
  **不受 limit 影响**；
  ② **总数与"显示了几条"分开说**（「共 137 条 · 显示最近 20 条」），
  不要把两个数塞进同一个括号；
  ③ 名册与办公室**共用同一个纯函数**（`office.py::derive_work_state_from_counts`）
  + **同一份聚合**（`repo.employee_status_counts()`）⇒ 规则只写一处 ⇒ 不可能分裂。
- ⭐⭐⭐ 推论：**"算出来是空闲" 与 "算不出来" 必须可区分**（`unknown` ≠ `idle`）
  —— 判据不可信时一律 `unknown`，不落回 `idle`。
  ⇒ 这条纪律在**每个**新增的推导字段上都要守（8-U 给名册加 `work_state` 时同样守）。

### 120. ⭐⭐⭐ 要证明"数字是**实时算**的"，必须**注入不同的真值** —— 直接拿真值断言是**空判据**
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- 编排页标题此前写死「真实 22 节点快照 · 7 岗位 / 任务 9 态状态机」。
  改法是"实时算"（`DAG_NODES.length` / `Object.keys(STATUS_LABELS).length`）。
- ⭐⭐⭐ 但**直接断言"标题里的数 == `DAG_NODES.length`"是空判据**：
  今天真拓扑恰好是 22 ⇒ **写死的 22** 与 **实时算的 22** 在断言里**完全无法区分**
  ⇒ 这个守卫**永远绿**，而它本该抓的正是"有人把它改回写死"。
- ⇒ 修法（**注入不同的真值**）：单测里 `vi.mock` 掉拓扑模块，给一个
  **故意不同**的替身（3 节点 / 1 岗位 / 3 个状态标签）⇒ 写死 22/7/9 会立刻红。
- ⭐⭐ **效果层 + 源码层配对**（缺一不可）：
  - 效果层（渲染出来的字）抓"数字错了"；
  - 源码层抓"根本没用那个真值" ⇒ 判据必须要求**表达式**
    （`DAG_NODES.length` / `\.neighbors_total`），**import 行不算**
    （8-S：只守否定式会被"整段删掉"骗过 ⇒ 必须同时守肯定式）。
- ⭐⭐⭐ 通用形态：**任何"这个值是从 X 算出来的"的守卫，若 X 的当前值恰好等于写死值，
  它就是空判据** ⇒ 必须能**换掉 X**（替身模块 / 造数 / 注入）才能证明它活着。

### 121. ⭐⭐⭐ 同一屏里两处数字对不上 ⇒ 断言必须用**两个独立来源**；否定式判据只对**代码**生效

- ⭐⭐ **跨端点对账**（名册 `/api/employees` ↔ 办公室 `/api/office`）要拿
  **两个各自独立读库的端点**来比 ⇒ 对上账才有意义；
  拿**同一个函数的两份输出**自比是**空转**（它只证明函数在自己身上一致）。
- ⭐⭐⭐ **同一屏里的两个数**（编排页标题 vs 画布上的节点数）必须用
  **DOM 里的实际渲染结果**做第二来源 ⇒ 用投影常量自比 = 自己判自己。
  ⭐ 落法：`data-node-type={n.type}`（与既有的 `data-edge-from/to` 同款纪律）
  ⇒ 节点类型在 DOM 上**可数**，不必回读投影。
- ⭐⭐⭐ **否定式判据只对代码生效**：源码里那句
  `// 此前列的是 status === 'busy'` 是**该保留的**（它记录历史）
  ⇒ 断言"旧写法不许再出现"若不**剥掉行注释**，就会把**注释**当成缺陷还在
  ⇒ 写这类断言必须先剥注释（`stripLineComments`）。
- ⭐⭐ 通用形态：**否定式判据的"命中"必须区分代码与注释**；
  注释里的历史说明是**资产**，不是残留。

### 122. ⭐⭐⭐ 等价变异：**判据抓不住"根本没被破坏的东西"** ⇒ 先问「这个变异**真的**改变了行为吗」

- ⭐⭐⭐ 形态：把某条判据依赖的那行代码改坏，守卫**却仍然全绿**。
  第一反应通常是"守卫不够狠" ⇒ 于是去加断言 —— **方向就错了**。
- ⭐⭐⭐ 实测（8-V）：把「落库前查会话是否存在」整条去掉，守卫**仍然绿**。
  真因不是判据不严，而是 **外键约束已经在数据库层挡住了复活**
  （`INSERT OR IGNORE` **不吞**外键违规 ⇒ 抛 `IntegrityError` ⇒ 被接住）
  ⇒ 「显式判据」与「数据库兜底」是**两条可互相顶替的防线**
  ⇒ **任何单条变异都抓不住**。
- ⭐⭐ 处置：把变异换成**真正不等价**的形态 —— 不是"把判据去掉"，
  而是"把判据**用错**"（查错了对象 / 查错了字段 / 判据写反）
  ⇒ 那才会产生**用户看得见**的错误（"正常会话也不再落库"）。
- ⭐⭐⭐ 通用判据：**变异 ⇒ 守卫红**这条链里，第一步要问的是
  「**产品行为真的变了吗**」，而不是「判据够严吗」。
  ⇒ 一个**行为等价**的变异永远绿 ⇒ 它**不是**守卫的失败，
  而是**变异选错了** ⇒ 继续加断言只会得到一条永远绿的断言。

### 123. ⭐⭐⭐ 断言的「**窗口**」必须与被测时间尺度**同量级** ⇒ 窗口太短 ⇒ 断言**空跑**

- ⭐⭐⭐ 形态：某条断言**恒绿**，而且怎么改产品都不红。
  真因往往不是判据错，而是**它测的那个窗口比事件还短** ——
  断言等的是"事件之后的状态"，而事件**早就结束了**。
- ⭐⭐⭐ 实测（8-V 浏览器级）：用 600 字的填充文本制造"生成途中"的窗口，
  而打字机缓冲约 700 字/秒 ⇒ **1.3 秒就放完** ⇒
  用户点另一条会话时流**早就结束了** ⇒
  "切走后不该还显示正在生成"这条断言**第一次跑就是绿的**（与产品无关）。
- ⭐⭐ 处置：把窗口放大到**被测时间尺度的 10 倍以上**（600 → 12000 字 ≈ 17 秒），
  再把断言的**超时**取成"修好后立刻成立"的量级（3 秒）——
  ⇒ 修好了几十毫秒就绿；没修会挂满 17 秒 ⇒ 必然红。
- ⭐⭐ 通用形态：**造夹具的"事件持续时间"必须显式设计**，并让断言的超时
  **夹在**「正确实现的响应时间」与「错误实现的持续时间」**之间**。
  ⇒ 否则断言要么恒绿（窗口太短）、要么恒红（窗口太长 + 加载重）。

### 124. ⭐⭐⭐ 编排脚本必须自带「**我真的干了活**」的正信号；层与层**不能互相顶替**

- ⭐⭐⭐ 形态：编排脚本（分片回归 / 变异跑批 / 数据准备）**一条用例都没跑**，
  却因为退出码是 0 而报"全绿"。实测（8-V）：在子 powershell 里用 `& npx @args`
  ⇒ `npx` 只打印 Windows banner ⇒ 每片 `EXIT=0`、实际跑了 **0** 条。
- ⭐⭐⭐ 处置：任何编排脚本都要有一个**可观测的正信号**证明它真的干了活 ——
  本批用的是「`passed + skipped + failed` 必须等于该片的**预期条数**」，
  不等就打印 `THIS SHARD IS NOT VALID` 并计入失败。
  ⇒ 与「变异替换串写成空串 ⇒ 跑了一遍基线」同源：**空操作与"没发生"在输出上一样**。
- ⭐⭐⭐ 层与层**不能互相顶替**（实测三变体）：
  | 变异 | 浏览器级 | vitest |
  |---|---|---|
  | 切走**不中止**流 | 🔴 红 | 🔴 红 |
  | 落点改回「当前选中会话」 | 🟢 **绿** | 🔴 红 |
  ⇒ 真因：**中止发生在切换之前** ⇒ 中止那一刻"当前选中会话"还是原会话
  ⇒ 冲回的字必然落在原会话 ⇒ **落点归属在浏览器层原理上观察不到**。
  ⇒ 结论：**每层只守它能守的那一条**；发现某层"守不住"时，
  要么换一层守，要么造一个**那层够得着**的夹具（8-V 的做法：
  走**无缓冲的直写分支**，浏览器层够不着）。

### 125. ⭐⭐⭐ `await` 之后写回**必须重新读当前状态**；新旧两份都是真的 ⇒ 正确动作是**合并**，不是二选一

- ⭐⭐⭐ 形态：某段流程 `await` 了远端，然后拿**await 之前抓的快照**去写回本地状态
  ⇒ 这期间产生的本地写入**被整个抹掉**（用户看得见的东西凭空消失）。
- ⭐⭐⭐ 实测（8-V）：`stores/conversation.ts` 的 `fetchMessages` 在
  `await getConversation(id)` 之后，用**请求前抓的** `state.conversations` 写回
  ⇒ 用户在这期间发出的消息**被整个抹掉**
  ⇒ 症状 = **提问在界面上凭空消失**、画布回到空态（`chat-empty-welcome` 在渲染），
  而 `isStreaming` 还是 true ⇒ 用户看到的是"我问的话不见了"。
  ⇒ 触发路径：左栏点会话会调 `fetchMessages` ⇒ 与"发消息"并发
  ⇒ **后端越慢越容易撞上**（单跑必过、夹在重用例后跑就红）。
- ⭐⭐⭐ **关键：两份都是真的** —— 服务端快照是"更早的真相"，本地消息是"更新的真相"
  ⇒ **二选一都会丢信息**：
  「覆盖」⇒ 丢新消息（提问消失）；「整份放弃」⇒ 丢旧问答（切回来是空的）。
  ⇒ 正确动作是**合并**：服务端历史 **++** 本地独有的那几条（按 `id` 去重）。
- ⭐⭐ 断言形态：这条守卫必须**造出那个竞态**（受控 `resolve` 的 promise），
  **不能靠计时器**；而且要**两条断言**（新消息还在 **且** 旧问答还在）缺一不可
  —— 只断前者会把"整份放弃"那种错法放过去。
- ⭐⭐ 通用形态：任何"拉一份远端快照写回本地"的流程，`await` 之后必须
  ① **重新读当前状态**（不用 await 前的快照）② 判断是**覆盖**还是**合并**
  —— 判据 = "期间有没有产生本地写入"。

### 126. ⭐⭐⭐ 「红」不一定是产品坏了 —— 红因是 **timeout** 而不是 assertion failed ⇒ 先怀疑**守卫自己写错**

- ⭐⭐⭐ 形态：新写的守卫**红了**，但红因是"用例超时"而不是"断言不成立"
  ⇒ 真因往往在守卫自己身上，**产品一行没动**。
- ⭐⭐⭐ 实测（8-V）：用 `let release = noop` → 在 promise executor 里 `release = resolve`
  → `return release` 当"放行句柄" ⇒ `return` 交出去的是**那一刻的值**（仍是那个空函数）
  ⇒ 后续对 `release` 的重新赋值**改不到已交出去的引用**
  ⇒ `release()` 永远调不到真 `resolve` ⇒ **3 条用例挂到 20s 超时**。
- ⭐⭐ 通用形态：**"放行句柄"要交出去的是对象，不是值** ——
  把 `resolve` 包成**对象里的方法**再交出去（`return { release: (v) => resolveFn(v) }`）。
  ⇒ 这条在 Python 里不成立（引用语义），在 JS/TS 里成立。
- ⭐⭐ 分诊通则：**红先分诊**（断言错 / 契约变了 / 负载抖动 / 判据漂移 / 产品改动物 /
  **守卫自己写错**）⇒ 第六种的**判别信号**就是
  「红因是 **timeout** 而不是 **assertion failed**」。
  ⇒ 看到成片超时，先看夹具的**放行机制**通不通，再去看产品。

### 127. ⭐⭐⭐ 探针一旦开始「**复刻**产品逻辑」，它就会过期并开始**说谎** —— 探针必须打**真路径**

- ⭐⭐⭐ 形态：诊断脚本/探针用「**复刻**端点的 SQL / 复刻某个纯函数」来模拟产品行为
  ⇒ 产品改了，**副本不会跟着改** ⇒ 副本永远是旧的
  ⇒ **它不是失明，它是反向说谎**（比失明更坏：失明会被发现，说谎会被采信）。
- ⭐⭐⭐ 实测（8-V）：探针用「复刻 DELETE 端点的两条 SQL」模拟删除、
  用 `ensure_conversation` + `save_message` 模拟收尾落库
  ⇒ D2（复活）/ D3（checkpoint 残留）**修好之后**，它**仍然报**
  「resurrect_after_delete = True」「checkpoint_interrupt_survives_delete = True」
  ⇒ 读报告的人会以为**缺陷还在** ⇒ 差点去**改已经正确的代码**。
- ⭐⭐ 处置：探针**直接调**产品函数（`await delete_conversation(...)`、
  `await persist_turn(...)`），而不是抄一份它的实现。
  ⇒ 改完重跑，它报告的才是**产品当前的行为**（不复活 / 没有孤儿行 / checkpoint 已清）。
- ⭐⭐ 附带坑：走真路径会**继承产品的副作用** ——
  真端点会创建**进程级 checkpointer 单例** ⇒ 其 aiosqlite 连接跑着后台线程
  ⇒ **探针打完结论却不退出** ⇒ 必须补**收尾清理**。
- ⭐⭐⭐ 通用形态：**「修好之后探针还在报缺陷」是一个可识别的信号** ——
  先问「**探针走的是真路径吗**」，再问「产品修好了吗」；顺序反了就会去改对的代码。

### 128. ⭐⭐⭐ 抽屉家族的统一契约 —— 规则必须**落在代码里**，并由**一条守卫扫全仓**兜住

- ⭐⭐⭐ 形态：同一族 UI（这里 = 抽屉）里，"每个外壳都该有某属性"这条规则
  **只写在注释里** ⇒ 新加一个外壳就漏一条 ⇒ 漏了没人知道。
- ⭐⭐⭐ 实测（8-W）：仓库里有 **5 个**真实抽屉外壳（`AppDrawer` /
  `ExtensionManager` / `GraphView` / `OfficeEmployeeDrawer` / `TraceRunDrawer`），
  而它们的 `mask` / `width` / `autoFocus` **各不相同**：
  3 个带全屏遮罩（遮罩会把左栏点不动 ⇒ "切模块"这条路被堵死）、
  3 个宽度写死像素（窄视口上抽屉被推出屏幕）、
  **全部** `autoFocus` 默认 true（抽屉一打开就把用户的位置拽走）。
- ⭐⭐⭐ 处置：**把规则落到每个外壳的 props 上**（`mask={false}` /
  `autoFocus={false}` / `width="min(x, 100vw)"`），
  再加**一条**守卫扫**全仓每一个** `<Drawer>` 外壳（`frontend/tests/drawerFamily.test.tsx`）：
  少一个属性就红 ⇒ **新增外壳时同样会红**。
  ⇒ 这就是"规则只写一处"落在**代码**上（而不是注释上）的形态。
- ⭐⭐ 扫全仓的实现坑：正则匹配 `<Drawer` 之后要**剥块注释 + 剥整行行注释**，
  再按**括号配平**截取属性文本 —— 否则注释里出现 `<Drawer` 就会误判，
  而注释里的 `<Drawer` 是**太常见的写法**（本批就有）。
- ⭐⭐ 守卫自身要**自证**（扫描器看得见已知的写法）+ 要有**数量闸门**
  （外壳数不得少于 N ⇒ 新增外壳时闸门也提醒你把它纳进来）。
- ⭐⭐⭐ **关闭是"关闭"不是"卸载"**：此前 `if (!kind) return null` 会把整个抽屉
  **直接卸载** ⇒ rc-motion 的 leave 阶段**从未执行** ⇒ 点 X 时抽屉**瞬间消失**，
  没有滑出动画。⇒ 改成 `open={!!kind}`（**组件常驻**，只切 `open`）才拿回退出动画。
  ⇒ 配套：关闭期间 `width` / `title` / 载荷都要有**兜底**（否则关闭动画里是空标题）。
- ⭐⭐ 配套的另一条：**非模态面板不该抢焦点** ⇒ `autoFocus={false}`。
  ⚠️ 已知边界（**库层约束，本批修不了**）：rc-drawer 把 `aria-modal="true"`
  与"Tab 哨兵陷阱"**硬编码**在 DrawerPopup 里，antd 层**没有** prop 可关
  ⇒ 读屏软件仍会把它播报成"对话框"。
  ⇒ **如实登记为已知边界**，不假装覆盖（守卫覆盖不到的就写进报告的"没有守卫覆盖的维度"）。

### 129. ⭐⭐⭐ 「只进不出的通道」= 死代码 ⇒ 它会让"点了没反应"变成永久状态；修法是**删掉**，不是补上

- ⭐⭐⭐ 形态：一个**状态字段 / 回调**被**写入**了，却**没有任何一条路径读它**。
  ⇒ 它是**死代码**，但它让界面"看起来支持某件事"。
- ⭐⭐⭐ 实测（8-W）：抽屉载荷里有一个 `openPreviewAfterJump` 字段 ——
  跳转时**置真**，而读取它的 `consumeOpenPreview()` **从不被调用**
  ⇒ 点"引用来源"跳转过去，文档**打开了但没预览**；
  同时 `DocumentManager` 里那套"高亮 + 自动滚动 + 弹预览"是**纯死机制**（效果早没了）。
- ⭐⭐⭐ 处置：**删掉只进不出的通道**（字段 + 消费函数 + 传参口一起删），
  让**真正生效的那条路径**成为唯一路径
  （本例：`pendingDocId → App → drawerPayload.docId → 详情面板内联预览`）。
  ⇒ 补是错的：补上"消费"只会在**另一条**路径上多出一个副作用。
- ⭐⭐⭐ 守卫（**否定式源码判据**）：那条通道**不许复活** ⇒ 源码里不许再出现那个名字。
  ⚠️⚠️ **否定式源码判据必须先剥注释** —— 本批自己的注释里写了那个字段名，
  ⇒ 守卫**命中自己的注释** ⇒ 假红（守卫红着，而真相是"注释写得好好的"）。
  ⇒ 落法：`_strip_comments()` / `_strip_line_comments()` 之后再匹配
  （**代码里"提到"不算复活，注释里提到不算**）。
- ⭐⭐ 配套：**上游不许留下过期状态**。本批同时发现 `App.navigate()` 只在跳到
  `docs` 视图时才取走 `pendingDocId` ⇒ 跳去别的视图后**留着它**
  ⇒ 下次开抽屉会**开错文档**。⇒ 改成**总是**取走。
- ⭐⭐ **死机制要连它的 CSS 一起删**（本例 `.doc-row-highlight` 两条规则）
  ⇒ 否则下一个人会以为"高亮还在用"，又去接一套。

### 130. ⭐⭐⭐ 「锚点命中」≠「守卫覆盖」—— 变异必须落在**守卫真的依赖的那段代码**上

- ⭐⭐⭐ 形态：给某条守卫写一条变异，锚点**正则命中了**、文件也**真的被改了**，
  但**那条守卫并不看那一段** ⇒ 变异后守卫**照样绿** ⇒ 这条变异是**无效变异**。
- ⭐⭐⭐ 实测（8-W）：「引用来源不带文档 id」这条变异，第一版放在 `App.tsx` 里
  ⇒ 锚点命中、文件改了，但抽屉载荷是 `shell/navigation.ts` 算出来的
  ⇒ 守卫读的是载荷 ⇒ 变异**无效**。
  ⇒ 改到 `shell/navigation.ts` 的载荷计算处才真的变红。
- ⭐⭐⭐ **判别信号**：变异后**没红**，但锚点**确实命中了** ⇒ 第一嫌疑就是
  「**变异落错了地方**」，不是「守卫坏了」。⇒ 处置：先找那条守卫**真的读**的是哪段代码。
- ⭐⭐ 泛化：**等价变异**（§127 那条）是同一族问题的另一个形态 ——
  同样是"变异跑了，但没变红"，但原因不同（一个**落错地方**，一个**太等价**）。
  ⇒ 分诊表里要把这两格分开：**锚点命中 + 仍绿** ⇒ 先查落点，再查等价性。
- ⭐⭐ 纪律：**变异登记表里的每一条都必须能点名"红因是哪一条"** ——
  只看"它红了"不够（§127：红因是 timeout 还是 assertion failed 都要分诊）。

### 131. ⭐⭐⭐ 「读一次就判」在 e2e 里是**假红的常见来源** —— 判据要落在**会重试**的断言上

- ⭐⭐⭐ 形态：`const text = (await loc.innerText()) || ''` 然后 `expect(text).toContain(...)`
  ⇒ **读一次**就判。而那个值常常是**异步**才到位的 ⇒ 负载一重就读到**中间态**
  ⇒ 用例**假红**。⭐ 症状极具欺骗性：它看起来像"界面显示了错的数"，
  而真因是"**断言早了一拍**"。
- ⭐⭐⭐ 实测（8-W）：本批把 e2e 里的读一次**清干净**（42 处），
  并抓到 **2 个真缺陷**（都是这条纪律暴露出来的"读一次 + 立刻判"写法）。
- ⭐⭐⭐ 处置（**不是一刀切禁用**）：
  ① **用来判"在不在/是不是那个值"**的读 ⇒ 改成**会重试**的断言
  （`toContainText` / `toHaveText` / `not.toBeEmpty` / `expect.poll`）；
  ② **用来提取**（密码、run_id）或**取基线快照**再比对的读 ⇒ 保留，
  但必须**行内标注** `// e2e-allow: <理由>`（人工认账）。
  ⇒ 判据**靠行内标记**，不靠外部清单（外部清单会因改行而失效）。
- ⭐⭐⭐ **否定式断言必须放在肯定式断言之后**：
  `not.toContainText('(50)')` 在文本还是「(0)」时**就会通过** ⇒ 放前面等于**空跑**。
  ⇒ 顺序：先用肯定式把文本**等定**，再跑否定式。
- ⭐⭐⭐ 守卫要**同时守肯定式**：只守"没有读一次"的否定式，会被
  「**把整个 `expect.poll` 块删掉**」骗过 ⇒ 另加一条**数量闸门**
  （`expect.poll(` 的调用数不得少于 N；N 取当前实测值，少了 = 在倒退）。
- ⭐⭐ 守卫还要**自证**：扫描器自己必须**看得见**已知的读一次写法
  （否则它可能整体失明 ⇒ 恒绿）。
- ⭐⭐⭐ **空判据的第三种形态（portal）**：`container.querySelector('.ant-drawer')`
  —— antd 的抽屉走 **portal**（挂在 `document.body` 上）⇒ container 里**永远**查不到
  ⇒ 那条断言**恒绿**，抽屉挂在页面上也照样绿。
  ⇒ **凡是要判"页面上有没有这个东西"，就得查整个 `document`**，不是 render 容器。
  ⇒ 泛化：jsdom 里 `container` 只是 RTL 挂载点，**不是页面**。
- ⭐⭐⭐ **空判据的第四种形态（组件自己产生同一句话）**：antd 的 `<Empty>` 组件
  把 `<title>{locale.description}</title>` 画进 SVG（`antd/es/empty/simple.js`），
  而 `zh_CN` 的 `locale.description` 就是**「暂无数据」**
  ⇒ **页面上任何一个 `<Empty>` 都会把「暂无数据」塞进 `textContent`**
  ⇒ 整页 `not.toContainText('暂无数据')` 守的其实是
  「**页面上一个 Empty 都没有**」，而不是「那个表格的失败没被渲染成空态」
  ⇒ 它在**任何一个**有合法空态的页面上都会假红（8-W 实测）。
  ⇒ 泛化：**断言「页面上没有某句话」之前，先问「这句话会不会由别处的组件产生」** ——
  antd 的 `<Empty>` 就是一个「到处都在产生同一句话」的组件。
- ⭐⭐⭐ **空判据的第五种形态（被测对象整组不存在）**：
  断言「矩阵里**没有可勾的**框」—— 而矩阵在**清单取不到**时**根本不渲染框**
  ⇒ `querySelectorAll('input[type=checkbox]')` 返回 **0 个**
  ⇒ 断言「可勾的框 = 0」**恒真** ⇒ 界面**把可勾的框全渲染出来**它照样绿。
  ⇒ 落法：改用**一定会渲染**的**肯定式**信号 —— 矩阵自己的 `data-readonly="true"`；
  ⇒ 泛化：**否定式判据要先问「被测对象会不会整组不渲染」** ——
  「0 个」既可能是「全被禁用了」，也可能是「压根没有」⇒ 这两件事必须**分开断言**。
- ⭐⭐ **改写断言时不能顺手改变「读取的时机」**：把"读一次"改成 `expect.poll` 时，
  若把读取从**点击之前**挪到了**点击之后** ⇒ 被读的元素可能已被**卸载**
  ⇒ 读到空串 ⇒ 用例挂在超时上（症状是"这条用例很慢"，真因是"读取时机被改错了"）。
  ⇒ 落法：需要取值的文案**先取到手**（`expect.poll` 取），**再**触发导航。

### 132. ⭐⭐⭐ 改一处**要连带补另一处** —— 库层行为是**耦合**的，只改一半会得到"能跑但坏了"

- ⭐⭐⭐ 形态：你按某条规则改了产品的一处，而那条规则在**库层**还有**联动**的部分
  ⇒ 你只改了一半 ⇒ 得到一个"看起来更对、实际上更坏"的结果。
- ⭐⭐⭐ 实测（8-W）：给抽屉加 `autoFocus={false}`（非模态面板不该抢用户的位置）
  ⇒ **看起来**是纯改进；
  但 rc-drawer 的 ESC 处理挂在**面板**的 `onKeyDown` 上
  （`rc-drawer/es/DrawerPopup.js` 的 `onPanelKeyDown`），
  而**只有** `autoFocus` 才会把焦点移进面板
  ⇒ 焦点留在抽屉外 ⇒ **ESC 的按键到不了面板** ⇒ **ESC 关不掉抽屉**。
- ⭐⭐⭐ 这条回归**不是推演出来的**，是本批浏览器级回归在 `extensions.spec.ts`
  上**当场抓到**的 ⇒ 再次印证：**只靠读代码发现不了的副作用，必须让真实路径跑一遍**。
- ⭐⭐⭐ 处置：① 改之前先**读被依赖的那段库代码**（`node_modules` 里那几十行就够）；
  ② 补一个**兜底**（本例：`useDrawerEscape` —— 焦点在抽屉**外**时在 `document` 上兜 ESC；
  焦点在抽屉**内**时不插手，交给库自己处理，免得关两次）；
  ③ 兜底本身也要有守卫（静态：每个外壳都接了；行为：焦点在抽屉外按 ESC ⇒ 真的关掉了）
  ⇒ 两条新守卫都**自证能红**（临时摘掉兜底 ⇒ 两条同时红，红因各自点名）。
- ⭐⭐ 泛化：**「非模态」「不抢焦点」「可关闭」不是三条独立规则** ——
  库把它们**绑在一起**了 ⇒ 改一条就要把另外两条的行为一起验。

### 133. ⭐⭐⭐ 新写的断言必须**盯住「它要说的那件事」** —— 时间上与空间上都要收紧

- ⭐⭐⭐ 形态：新写的守卫**自己没写准** ⇒ 它红，但红因与产品无关
  ⇒ 很容易被误读成「产品坏了」⇒ 白改一轮产品。
- ⭐⭐⭐ 实测（8-W，本批新写的浏览器级用例**自己**红了两次）：
  ① **时间上**：断言"抽屉在视口内"，判据却写成「左边缘 x ≥ 0」
     —— 而抽屉从右边滑入时 x 从视口宽**往 0 走** ⇒ 「x ≥ 0」**一开始就成立**
     ⇒ poll 立刻通过 ⇒ 量到的是**滑入动画的中间帧** ⇒ 右边缘还在视口外 ⇒ **假红**。
     ⇒ 修法：判据必须是**被测状态真正成立之后才成立**的那一条
     （这里是「右边缘回到视口内」）。
  ② **空间上**：断言「抽屉里不再有上一个人的名字」，作用域却是**整个抽屉**
     —— 而抽屉里**合法地**出现着别的员工的名字（「可转交：IT 服务台 · HR 助理 · **财务专员** · …」）
     ⇒ **名单里**的名字被误判成「上一个人的数据还在」⇒ **假红**。
     ⇒ 修法：给被测对象一个**稳定锚点**（本例新增 `employee-detail-name`），
     否定断言只盯**它**。
- ⭐⭐⭐ 泛化两条：
  ① **断言的窗口必须与被测时间尺度同量级**（否则量到中间帧）；
  ② **否定断言的作用域要收窄到被测对象**（否则旁边的合法内容会误伤）。
- ⭐⭐ **推论：新写的浏览器级用例必须先自证能红** ——
  一条从未变红过的用例，它的红可能是"我断言写歪了"的产物。
  ⇒ 这与「每条新守卫必须证明自己能红」是同一条纪律的浏览器层版本。

### 134. ⭐⭐⭐ 「重组件的 import」写在哪一行，决定了它**算谁的成本**

- ⭐⭐⭐ 形态：测试文件里写 `const X = (await import('.../HeavyComponent')).default`，
  **写在用例体内**还是**写在文件顶层**，性能上**完全不是一回事**。
- ⭐⭐⭐ 实测（8-W 收尾，探针实测）：`await import('../src/components/TraceRunDrawer')`
  要 **4272ms**（antd 那一整张模块图），而真正的 `render` 只要 **134ms**。
  ⇒ 写在**用例体内** ⇒ 这 4.3 秒记在**该用例**的 `testTimeout`（默认 5s / 本仓 20s）里
  ⇒ 全量并行（本机空闲内存长期 < 1.1GB）下它就是**最先超时的那一条**
  ⇒ 症状：**`Test timed out in 20000ms`**（红因是 timeout，**不是**断言不成立）
  ⇒ 而"红因是 timeout"按 §126 的分诊表要**先怀疑守卫自己** —— 真因就在守卫自己身上。
- ⭐⭐⭐ 处置：写在**文件顶层**（顶层 `await import`）⇒ 成本记在 **collect** 阶段
  （预算大得多）⇒ 实测 `collect 5.65s / tests 317ms`（原来单条用例 8563ms）。
  ⇒ ⚠️ `vi.mock` 会被 vitest **提升**到所有 import 之上 ⇒ 顶层 import 拿到的**仍是 mock**。
- ⭐⭐⭐ 泛化：**「红因是 timeout」的第一嫌疑不是"慢"，是"成本记在了不该记的地方"** ——
  ① 重 import 写在用例体内；② 在用例体内做**真**等待（该等的是 DOM，不是数据）；
  ③ 夹具在用例里现造（每次都重新加载模块）。
  ⇒ 处置顺序：先量（探针把 import / render / waitFor **分开计时**），
  再决定是把成本挪走，还是把预算放宽。
  ⭐ **先量再改**是关键：不量就放宽预算 = 把抖动藏起来，不是修好。

### 135. ⭐⭐⭐ `assert (cond, "msg")` 是**元组断言** ⇒ 恒真 ⇒ 永远不红

- ⭐⭐⭐ 形态：Python 里 `assert (a, b)` 断言的是**那个元组** ——
  而**非空元组恒为真** ⇒ 这条断言**永远不会失败**。
  （Python 自己会发 `SyntaxWarning: assertion is always true, perhaps remove parentheses?`）
- ⭐⭐⭐ 实测（8-X 收尾，本批新写的后端守卫踩到）：
  写成了
  ```python
  assert (
      final["status"] == "approved",
      f"已定案的审批单被后到的决定改写成 {final['status']!r}",
  )
  ```
  ⇒ pytest **不报错、也不红**，7 条守卫里 5 条是空断言（而它们看起来完全正常）。
- ⭐⭐⭐ 为什么它比别的空判据更隐蔽：
  别的空判据是"断言写得太弱"，这一种是**根本没在断言** ——
  文件里有断言、有说明、覆盖率统计里也算"有断言"，而它对任何回归都**一声不吭**。
- ⭐⭐⭐ 正确写法（消息在逗号**后面**，不裹在条件外面的括号里）：
  ```python
  assert cond, (
      "说明文字"
  )
  ```
  或更朴素：`assert cond, "说明文字"`。
- ⭐⭐⭐ 判据：**用 AST**，不要用眼睛。
  `ast.Assert.test` 是 `ast.Tuple` ⇒ 就是空断言（`ast.parse` + 走一遍 `ast.walk` 即可）。
  ⇒ 仓库里有守卫钉这条：`backend/tests/test_assert_not_vacuous_guard.py`
  （它扫 `app/` + `tests/` 全树，并带**反向自检**：检测器自己也必须能报出问题）。
  ⭐ 全仓扫描实测（8-X）：除本批新写的那一处外，**历史代码 0 处** ⇒
  也就是说这条坑是**新引入**的，不是历史遗留 —— 但正因为"看起来完全正常"，必须有守卫兜住。

### 136. ⭐⭐⭐ 否定式源码判据必须**先剥注释** —— 用 AST 的字符串常量判「硬编码」

- ⭐⭐⭐ 形态：守卫要判「这个函数里**硬编码**了终态名单 `("DONE", ...)`」，
  于是写了「函数体里不许出现 `"DONE"`」。
- ⭐⭐⭐ 实测（8-X）：守卫**自己**红了 —— 因为那个函数的新注释里正写着
  `原来这里硬编码 ("DONE", "FAILED", "CANCELLED")` ⇒ **注释把自己判成违规**。
  ⇒ 与 §131（否定式源码判据只对**代码**生效）同族，但这里踩的是**同一份文件里**的注释。
- ⭐⭐⭐ 处置：**用 AST 判「字符串常量」**，而不是裸文本扫：
  `ast.Constant` 的 `str` 值**不含注释** ⇒ 判据落在**事实上**而不是"长得像"。
  （同一条纪律的另一个形态：注释里"提到过"某个函数名，不等于那个函数被调用过。）
- ⭐⭐⭐ 泛化：**源码判据的"否定"必须落在 AST 的节点上** ——
  字符串常量 / 函数名 / 调用名 ⇒ 这些是**代码**；注释与文档字符串不是。

### 137. ⭐⭐⭐ 守卫的**前提**必须先在产品里坐实 —— 「不存在的产品状态」会造出假红

- ⭐⭐⭐ 形态：新守卫断言「已批准**且**已过期的行仍要出现在历史里」——
  读起来完全合理（审计记录不该凭空消失）。
- ⭐⭐⭐ 实测（8-X）：这条守卫**红了**，而产品**没错** ——
  因为「已批准且已过期」这个状态在产品里**根本不存在**：
  过期单**批不了**（`decide_approval` 见到 `expires_at` 已过就把它置 `expired`）。
  ⇒ 守卫的前提错了，守卫没错。
- ⭐⭐⭐ 处置：守卫要断言的**状态**必须先在产品里坐实（读实现 + 造出来试一次），
  而不是"逻辑上应该存在"。
  ⇒ 改法：把顺序改成「**先定案**，再让时间过去」—— 那才是产品里真会出现的状态。
  ⇒ 顺带把另一条事实钉住了：过期单**哪儿都不是**（不是"待批"，也不是"可批"）。
- ⭐⭐⭐ 泛化：**红 ⇒ 先分诊**：这条红里，产品是对的、守卫的前提是错的 ——
  与 §126 的分诊表同一格「守卫自己写错」，
  但这次不是**写法**错，是**前提**错 ⇒ 更隐蔽（写法错会被 linter 抓，前提错不会）。

### 138. ⭐⭐⭐ 共享槽位的**重载**必须带口径 —— 「调用方只有 X」是**当时的调用点**，不是不变式

- ⭐⭐⭐ 形态：`tasks` 是**共享槽位**（任务台=全量 / 员工工作台=按员工写同一格）；
  动作跑完、审批完之后要重载列表。
  ⇒ 8-R 的判断是「调用方只有任务台 ⇒ 任务台口径本就是全量 ⇒ 不影响 ⇒ 未改」。
- ⭐⭐⭐ 实测（8-X 复核）：8-R 的**事实**没错（当时确实只有任务台调），
  但那是**当时的调用点**，不是**不变式** ——
  ⇒ 下一个调用点出现时，错的是**界面**（徽标从「共 N 个任务」退化成「—」），
  而**没有任何测试会红**（因为当时的场景下两种行为一模一样）。
- ⭐⭐⭐ 处置：口径由 **store 自己**守住 ——
  `runTask` / `decide` 重载时带着**当前** `tasksScope`，
  而不是"碰巧因为调用方只有一个所以没事"。
  ⇒ 守卫要断言的是**性质**（「重载带着当前口径」），不是「今天的调用方恰好是谁」。
- ⭐⭐⭐ 泛化：凡是"因为**当前**调用方如何如何所以没问题"的判断，
  都是**把调用点当成了不变式** ⇒ 一旦调用点变了，缺陷就静悄悄上线。
  ⇒ 判据：**问「这条性质在调用点变化后还成立吗」**。

### 139. ⭐⭐⭐ 守卫的**失败模式**必须是「红」，不能是「挂死」—— 挂死会把整轮验证拖死

- ⭐⭐⭐ 形态：并发守卫用「第一次进图卡在 `release.wait()` 上 ⇒ 第二次同步跑」
  来造竞态。第二次调用**返回**了 ⇒ 断言当场失败 ⇒ 红。
- ⭐⭐⭐ 实测（8-X）：护栏一旦被摘掉，第二次调用**也**进了图 ⇒ 也卡在
  同一个 `release.wait()` 上；而 `release.set()` 排在
  `second = await execute_task(...)` **之后** ⇒ **死锁** ⇒
  pytest 挂到 **900 秒超时** ⇒ 变异脚本抛 `TimeoutExpired` **整轮退出**
  ⇒ 14 条变异只跑完 4 条，**剩下 10 条一条都没跑**。
- ⭐⭐⭐ 症状极具欺骗性：它看起来像"这条变异太慢"，真因是
  「守卫在被违反时**挂住**了」—— 挂住的守卫在 CI 里等于**没有信号**，
  只是把整轮验证的机时烧掉。
- ⭐⭐⭐ 处置（三件套）：
  ① 守卫的"被违反路径"必须**能自己走完** ⇒ 替身只让**第一次**阻塞，
     第二次**立即返回** ⇒ 护栏被摘掉时它照样进图，但**快速**返回 ⇒ 当场红。
  ② `finally: release.set()` ⇒ 无论第二次成功还是抛异常，都放行第一次。
  ③ 第二次若抛异常，把它**收进返回值**（`{"__error__": ...}`）而不是让它冒出去
     ⇒ 红因落在**断言**上，而不是落在一个无关的异常上。
- ⭐⭐⭐ 泛化：**守卫的失败模式也是它的一部分**。
  「红」是信号，「挂死」是噪声，而噪声会把整轮验证带走
  ⇒ 判据：**问「这条性质被违反时，我的守卫会怎么表现」** ——
  必须是**一条失败的断言**，不能是超时、不能是崩溃、不能是空转。

### 140. ⭐⭐⭐ 变异替换串的语法预检要**全表**跑，不是**逐条**跑

- ⭐⭐⭐ 形态：`verify_e2e_catches_regressions.py` 对 `.py` 有 `compile()` 预检、
  对 `.ts/.tsx` 有 esbuild 预检 —— 但预检是**逐条**做的。
- ⭐⭐⭐ 实测（8-X）：某条 TS 变异的替换串里写了 Python 风格的 `#` 注释
  ⇒ 落盘后 esbuild 报语法错 ⇒ 脚本**当场抛异常退出**
  ⇒ 本轮 14 条只跑完 11 条，剩下 3 条**一条都没跑**。
  ⇒ 而**全量**轮次（CI 跑的就是全量）会在这一条上**同样崩掉**。
- ⭐⭐⭐ 处置：提交前先跑一次**全表预检**（在内存里替换 → 语法预检 → 报告坏的），
  把「哪一条把文件改坏了」一次性暴露出来，而不是跑到一半才炸。
  ⇒ 本批实测：923 条里查出 **4 条**坏的（3 条 `#` 注释 + 1 条转义反引号），
  其中 `[8-L]` 那条是**历史遗留** ⇒ 全量轮次一直在它那里崩着。
- ⭐⭐⭐ 泛化：**逐条执行的预检只保护"下一条"**；
  一轮里有 N 条预检，就有 N 个"整轮报废"的机会
  ⇒ **能一次性做完的检查，不要留到执行期做**。

### 141. ⭐⭐⭐ 替换串是**逐字插入**目标文件的 ⇒ 正则转义会原样落进文件

- ⭐⭐⭐ 形态：注册表里的替换串看着像「正则替换模板」，于是写字面引号时写成 `\"`。
- ⭐⭐⭐ 实测（8-X，两处）：
  ① `\"` ⇒ 落进 `.tsx` 就是"反斜杠 + 引号" ⇒ esbuild 收集期报错
  ⇒ 那条变异**整轮白跑**，而且看起来像"守卫没红"（8-O 记过同款）。
  ② `` \` `` ⇒ 落进 TSX 的**模板字符串**里就把字符串截断了
  ⇒ `Expected "}" but found "..."` ⇒ 同样是语法错。
- ⭐⭐⭐ 处置：**替换串不是正则模板**（脚本只手工回填 `\1`，其余逐字插入）
  ⇒ 想写字面引号就**直接写** `"`，想写反引号就**直接写** `` ` ``。
  ⇒ 另：TS/TSX 用 `//` 注释，**不许**用 `#`；SQL 用 `--`；Python 用 `#`。
- ⭐⭐⭐ 泛化：**凡是"逐字插入"的通道**（模板、代码生成、补丁），
  写入端用的**转义约定**必须与读取端**完全一致** ——
  拿"另一套语言的转义规则"去写，一定会在某处截断。

### 142. ⭐⭐⭐ 改仓库文件一律用**字节**读写 —— Windows 文本模式会把 LF 翻成 CRLF

- ⭐⭐⭐ 形态：`Path.write_text()` / `open(..., "w")` 在 Windows 上是**文本模式**
  ⇒ 写入的 `\n` 落盘成 `\r\n`。
- ⭐⭐⭐ 实测（8-X）：用 `write_text` 写变异注册表 ⇒ **整份 LF 文件变成 CRLF**
  ⇒ **40+ 条**不带 `\r?` 的行尾锚点**全部命中 0 次**
  ⇒ 症状 = "一切正常"，而真相是"那些变异已经死了"（与"守卫没红"完全一样）。
- ⭐⭐⭐ 处置：改仓库文件一律 `read_bytes()` / `write_bytes()`；
  需要换行转换时**显式**做（`.replace(b"\r\n", b"\n")`），
  写完**立刻重跑 `--check-anchors`**。
- ⭐⭐⭐ 泛化：**行尾是仓库的一等公民**（`.gitattributes` 给每个扩展名都定了行尾），
  而**判据（锚点）依赖行尾** ⇒ 漂了就是静默失效。

### 143. ⭐⭐⭐ 回滚/撤销脚本必须**先算差集再删** —— 用字节标记定位会切多

- ⭐⭐⭐ 形态：撤销一次误插入时，用「标记串的**第一次**出现」+ `rfind` 找起点，
  再删到列表结尾。
- ⭐⭐⭐ 实测（8-X）：那个标记串在文件里**更早**也出现过 ⇒ 起点被推到几百万字节之前
  ⇒ 连带删掉了**辅助函数区** ⇒ 40+ 条 `[w1]` 变异瞬间失效（锚点 0 命中）。
- ⭐⭐⭐ 处置：① 撤销前**数一遍**（删前/删后各数一次条目数，差值必须等于预期）；
  ② 定位用 **AST**（`end_lineno` / `lineno`）而不是字节匹配；
  ③ 删完立刻跑 `--check-anchors` + 产物自检（条目数 / 可 eval）。
- ⭐⭐⭐ 泛化：**「删除一段」是最危险的编辑** —— 它没有"编译报错"来兜底，
  只有**数字对不对**能兜底 ⇒ 删除必须带**前后计数**。

### 144. ⭐⭐⭐ 校验输入 ≠ 校验产物 —— 生成物必须自己被 parse + 在**消费方语境**里 eval
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐⭐⭐ 形态：脚本从片段（JSON）生成代码（注册表条目 / 配置 / 模板）。
  ⇒ 常见的自欺：**校验跑在片段上**（片段是对的），**产物从没被验证过**。
- ⭐⭐⭐ 实测（8-X，三处）：
  ① 片段的 pattern 含 `"` ⇒ 生成器没转义 ⇒ 生成的注册表**语法崩**（整个文件挂）；
  ② 生成器用了 `FRONTEND_ROOT` ⇒ 而注册表的受限命名空间**只有** `BACKEND_ROOT`/`Path`
  ⇒ `registry_entry_list()` 直接 NameError ⇒ **CI 预算检查与覆盖矩阵守卫一起挂**；
  ③ 替换串是**隐式拼接**（一个字段跨两行）⇒ 解析器按单行处理 ⇒ 产物被截断。
- ⭐⭐⭐ 处置：生成后立刻 ① `ast.parse` 产物 ② 在**消费方的命名空间**里 `eval`
  ③ 产物与片段**逐字段相等**（round-trip）⇒ 三者任一不过就**不写盘**。
- ⭐⭐⭐ 泛化：**"输入合法"推不出"输出可用"** —— 输出有自己的语法、自己的上下文、自己的消费者。

### 145. ⭐⭐ 提取器失明 = 判据失明 —— 正则只认一种写法 ⇒ 另一种写法全程逃过检查

- ⭐⭐ 形态：判据用正则从源码里提取数据（如 `DRAWER_WIDTHS` 的键值对）。
  ⇒ 正则只认**带引号的键** ⇒ 不带引号的键**从头到尾没被检查过**。
- ⭐⭐ 实测（8-X）：`drawerFamily.test.tsx` 的判据写着
  「DRAWER_WIDTHS 的每一个值都是 min(x, 100vw)」⇒ 实际只检查了 **5 个键里的 1 个**
  ⇒ 别的键写死像素也全绿 ⇒ **判据在假装自己看得见**。
- ⭐⭐ 处置：① 提取器必须有**自证**（它看得见几个键 —— 把键名集合钉死）；
  ② 自证必须能**红** ⇒ 给它配一条专属变异（把提取器改回旧写法）；
  ③ 提取范围要**收窄**到目标对象体（`slice(start, end)`）⇒ 否则会扫进别的对象。
- ⭐⭐ 泛化：**「扫全了」是句需要证据的话** —— 证据是「换一种写法它就看不见了」。

### 146. ⭐⭐ 锚点漂移是静默失效 —— 改产品/改清单之后都要重跑 `--check-anchors`

- ⭐⭐ 形态：`--check-anchors` 是唯一能发现「锚点已经咬不住目标」的工具。
- ⭐⭐ 实测（8-X，两处）：① 覆盖矩阵清单漂成 CRLF ⇒ 3 条 `[w1]` 锚点 0 命中
  ⇒ 那些变异**早就死了**（症状与"守卫没红"完全一样）；
  ② 本批自己改产品/改守卫后，**必须**重跑一次全表 —— 否则本批新增的锚点也可能漂。
- ⭐⭐ 处置：每轮收官固定跑一次 `--check-anchors`，
  并把「N 条 / 锚点全部恰好命中 1 次」写进收官数字。
- ⭐⭐ 泛化：**没有报错的失明不算失明** —— 它看起来和"一切正常"一模一样。

### 147. ⭐⭐ 锚点必须**恰好命中 1 次** —— 同一行在文件里有 N 处时用**前瞻**消歧

- ⭐⭐ 形态：锚点是"行首 + 整行"时，文件里同一形态的行可能出现多次
  ⇒ 命中 >1 次 ⇒ 变异落到哪一处**全靠"谁先出现"**（不可复现）。
- ⭐⭐ 实测（8-X）：终态集那行在 `repo.py` 里有 **5 处**；
  ⇒ 判据改成"**下一行**是 `count_active_tasks` 独有的 `where.append`"（前瞻）⇒ 恰好 1 次。
- ⭐⭐ 处置：前瞻**不消费换行** ⇒ 替换只动那一行，不会吃掉后面的内容。
  同族手法：**下一行/上一行的独特形状**就是"这一处"的身份证。

### 148. ⭐⭐⭐ 恢复一份被误删的大文件：靠**两个独立口径**互证，不靠记忆

- ⭐⭐⭐ 手法（8-X 实测，56 条注册表条目全量恢复）：
  ① 先用 **AST** 数出幸存条目数 ⇒ 差值 = 丢失条数（56）；
  ② 再从**批次报告**取出各批次的**权威条数链**
  （868 → 880 → 892 → 900 → 909 → 923 → 922）⇒ 两个独立口径**互证**同一个差值
  ⇒ 才敢动手；
  ③ 逐条重建时每条都必须过**硬校验**：锚点恰好命中 1 次 / 替换后语法合法 /
  用例文件存在 / 探针出现在替换结果里 ⇒ **校验不过就不进表**；
  ④ 恢复后 `--check-anchors` + 总条数 + 各批次条数**三者全对**才算收官。
- ⭐⭐⭐ 泛化：**恢复 ≠ 复原记忆** —— 恢复要靠**可验证的判据**
  （条数、锚点、语法），而不是"我记得大概是这些"。

### 149. ⭐⭐ 变异替换串的「行尾装饰」会让**行尾锚定**的判据失明 ⇒ 假绿

- ⭐⭐ 形态：注册表的替换串常在行尾追加 `// 变异: …` / `# 变异: …`（**给人看**的标记）。
  ⇒ 判据若是**行尾锚定**的正则（如 `/^\s{2}error:\s*string\s*\|\s*null\s*$/gm`）
  ⇒ 变异后那行多了装饰 ⇒ **不再匹配** ⇒ 守卫"看不见" ⇒ **变异后仍绿**。
- ⭐⭐ 实测（8-X）：`[8-T] 明细失败又并回共用的 error 字段` 实跑仍绿
  ⇒ 根因**不是**守卫瞎了，而是**变异不再忠实于真实缺陷**（生产代码不会写"变异:"）；
  ⇒ 全表 **416/959** 条替换串带这种装饰 ⇒ 这是**面上的坑**，不是孤例。
- ⭐⭐ 处置：① 分诊表加一格 ——「锚点命中 + 仍然绿」先问
  **「替换串有没有在行尾加装饰」**；
  ② 装饰是**工具的痕迹** ⇒ 去掉装饰，让变异回到真实缺陷的形态（**判据不动**）；
  ③ **不要**为了让装饰能过而去放宽判据 —— 那是把判据改成迁就工具。
- ⭐⭐ 泛化：**判据的"匹配形态"必须与变异产物的"文本形态"对得上** ——
  两者之间隔着一层装饰时，红与绿都不可信。

### 150. ⭐⭐ 改产品之后，早先批次的变异**从未被复验** —— 要按「目标文件」圈复验范围

- ⭐⭐ 形态：本批改了 10 个产品文件 ⇒ 挂在这些文件上的**更早批次**变异
  （实测 **53** 条）在本批**一次都没被跑过** ——
  锚点仍命中（`--check-anchors` 绿）只说明"字面还在"，**不说明守卫还咬得住**。
- ⭐⭐ 处置：用「**目标文件**落在本批改动清单里」圈出待复验集合
  ⇒ 再用 `--only=<名字前缀族>` 跑（取**超集**也算数）
  ⇒ 实测 53 条落在 **12** 个族里，超集合计 **160** 条。
- ⭐⭐ 泛化：**锚点不漂移 ≠ 守卫还咬得住** ——
  "这条变异当初能红"这句话，在产品改过之后要**重新取证**。

### 151. ⭐⭐ 恢复的条目：「硬校验通过」≠「能红」—— 能红必须实跑取证

- ⭐⭐ 形态：恢复 56 条注册表条目时，校验的是"**能不能装进表**"
  （锚点恰好 1 次 / 替换后语法合法 / 用例文件存在 / 探针在替换结果里）
  ⇒ 这四条**全过**也只说明"不会立刻炸" ⇒ **能不能红**是另一回事。
- ⭐⭐ 实测（8-X）：56 条恢复 + 36 条覆盖矩阵新变异 ⇒ 逐条实跑 **93** 条
  ⇒ 抓出 **1 条假绿**（即 §149 那条）⇒ 若只做硬校验，
  它会带着"我恢复好了"的标签进表，直到某天有人再跑一遍才发现。
- ⭐⭐ 处置：恢复/新增之后固定跑一次**子集实跑**（`--only="[8-X]"` 之类）
  ⇒ 收官数字写"**N/N 全部变红**"，而不是"锚点全命中"。
- ⭐⭐ 泛化：**"装得下"与"跑得红"是两种验收** —— 前者静态，后者动态。

### 152. ⭐⭐ 变异落在**看不见**的地方 ⇒ 守卫看不见它 —— 落点必须**渲染得出来**

- ⭐⭐ 形态：变异改的是**产品里存在、但运行时根本不进 DOM**的那一处
  ⇒ 守卫断言的是**页面文本** ⇒ 那段文字从来没出现过 ⇒ 守卫永远绿。
- ⭐⭐ 实测（8-X）：`[8-X] 取不到团队时把下拉占位说成「没有团队」` 实跑仍绿
  ⇒ 落点是 antd `Select` 的 **placeholder**，而 403 时那个 Select 是**禁用**的
  ⇒ **禁用的 Select 不渲染 placeholder**（实测 `.ant-select-selection-placeholder`
  节点数 = **0**）⇒ 断言 `document.body.textContent` 的那条守卫**永远不可能红**。
- ⭐⭐ 处置：落点挪到 403 时**真正渲染出来**的那一行（红框提示），
  并把变异的**名字**改成与落点一致 —— 名字不许说谎。
- ⭐⭐ 分诊：「锚点命中 + 仍然绿」现在有**三格**：
  ① **落点错了**（守卫读的是别处）⇒ 改落点；
  ② **变异等价**（没改变被守的性质）⇒ 换**不等价**的形态；
  ③ **落点不可见**（改的东西不进 DOM）⇒ 改落点 + 改名字。
- ⭐⭐ 泛化：**「代码改了」不等于「行为变了」** —— 中间隔着「它到底渲染不渲染」。

### 153. ⭐⭐ 工具自己的一次**瞬时写失败**会毁掉一整轮 ⇒ 写入路径必须和还原路径同款重试

- ⭐⭐ 形态：Windows 上文件被**短暂占用**（杀软/索引器/子进程句柄）时，
  `write_text` 会抛 `OSError [Errno 22]`。
  ⇒ **还原**路径早就有 5 次重试（它的注释里明明白白写着这件事），
  而**写入**路径没有 ⇒ 一次瞬时占用 ⇒ **整个批次当场崩掉**。
- ⭐⭐ 实测（8-X）：8-W 批次崩在第 22 条 ⇒ **2 条没验到**、整轮 `exit=1`；
  而崩掉的那条恰好是「只进不出的通道复活」，下一条是「宽度提取器只认带引号的键」
  —— 两条都还没验过，它们的结论本该进收官数字。
- ⭐⭐ 处置：**写入路径补上同款重试**（5 次 × 0.4s；全失败才抛，
  且抛的时候文件**没被写过** ⇒ 工作区不留残留）⇒ 补完后重跑该批次把缺的补齐。
- ⭐⭐ 泛化：**同一个文件系统的两种操作，必须有同样的韧性** ——
  「还回去」有重试而「放上去」没有 ⇒ 工具恰好在最需要它的时候先死。

### 154. ⭐⭐⭐ 进程被**强杀** ⇒ 兜底还原不会执行 ⇒ 变异态会**留在工作区**

- ⭐⭐⭐ 形态：变异脚本靠 `try/finally` 做兜底还原；进程被**外部掐断**
  （后台任务超时 / 机器休眠 / 手动 kill）⇒ `finally` **不执行**
  ⇒ 被改的那个文件**停在变异态** ⇒ 它的行尾锚点随之失配。
- ⭐⭐⭐ 实测（8-X）：后台跑 12 个族的复验被 **1 小时上限**掐断
  ⇒ `backend/app/observability/tracer.py` 停在变异态
  （`"dispatch_entity_count": 0,` 而不是原形态）
  ⇒ **症状完全静默**：没有报错、没有残留标记，只有一行代码不对。
- ⭐⭐⭐ 处置：① **残留体检的唯一权威手段是 `--check-anchors`** ——
  「锚点命中 0 次」**就是**"那个文件被留在变异态"的指纹
  （它比扫 `变异:` 标记可靠得多：很多变异的替换串**根本没有**标记）；
  ② 还原时**按注册表里的锚点反推**原形态（不是凭记忆）；
  ③ 还原后**必须**重跑 `--check-anchors` ⇒ 回到「959 条锚点全部恰好命中 1 次」。
- ⭐⭐⭐ 泛化：**「跑完了」不等于「没留下东西」** —— 被杀死的进程不会做收尾，
  所以收尾体检不能省。

### 155. ⭐⭐⭐ 共享集合上的断言必须**收窄到被测对象** —— 「整表空」≠「我那条消失」

- ⭐⭐⭐ 形态：断言写成「**整张表**空了」，而表里装的是**所有人的**待办
  ⇒ 别人**合法**存在的一条，就足以让这条判据**永远不成立**。
- ⭐⭐⭐ 实测（8-X）：`e2e/taskflow.spec.ts` 断言
  `expect(getByText('当前没有待审批的动作')).toBeVisible()`，
  180s 超时 ⇒ 红在**批准之后**。
  ⇒ 失败现场快照（`error-context.md`）显示：表里**只剩另一个用例**留下的那条，
  **自己那条已经消失** ⇒ **产品是对的，判据取错了集合**。
- ⭐⭐⭐ 处置：判据改成「**自己那条**行消失」（`toHaveCount(0)` on 自己那行）——
  这才是要守的性质；仓库既有约定就在 `e2e/approvals.spec.ts`（「按自己那条判定消失」）。
- ⭐⭐⭐ 泛化：**判据必须落在「被测的那一个对象」上**；
  「全局状态」型断言只在"全局确实该为空"时成立，而那依赖**别的用例**的行为 ⇒ 天然脆弱。

### 156. ⭐⭐⭐ 夹具的发起人必须是**另一个角色** —— 否则它留下的待办**永远批不掉**

- ⭐⭐⭐ 形态：审批单的 `requested_by` = **任务发起人**，而自审批**批准与拒绝都拦**
  ⇒ 用 admin 建的任务 ⇒ admin 自己永远处理不掉它 ⇒ 那条待办**永远挂着**在审批中心里
  ⇒ 后面所有「审批中心是空的」断言**全部不成立**。
- ⭐⭐⭐ 实测（8-X）：本批**新增**的 `e2e/taskActionScope.spec.ts` 用 admin 建任务
  ⇒ 留下一条永远挂着、**发起人是 admin** 的待批单
  ⇒ `taskflow.spec.ts` 红在**另一个**用例上（与病因隔了三层）。
- ⭐⭐⭐ 处置：夹具一律 **editor 发起 / admin 审批**（= 执行与审批分离），
  并且**收尾拒掉**自己造的那条（`test.afterEach`）；
  `makeEditor` 这段逻辑**只住一份**（`e2e/roles.ts`）。
- ⭐⭐⭐ 泛化：**造数据的夹具必须能被"收尾"** ——
  造得出、撤不掉的夹具不是夹具，是**延迟生效的污染源**。

### 157. ⭐⭐ 失败现场的**快照**比推理值钱

- ⭐⭐ 形态：失败现场里最有信息量的不是报错文案，而是**页面当时长什么样**。
- ⭐⭐ 实测（8-X）：Playwright 落的 `error-context.md`（页面快照）直接列出
  「审批中心」表格里**还剩哪一行、发起人是谁」
  ⇒ 一次定位（判据取错集合 + 污染源是谁），
  免去在「产品没刷新 / 窗口不够 / 数据不对」三种假说之间来回猜。
- ⭐⭐ 处置：报错现场要**先看快照**，再看日志；日志会被下一轮覆盖，快照不会。
- ⭐⭐ 泛化：**「现象」比「推理」便宜** —— 先去看现象长什么样。

### 158. ⭐⭐ 差分实验定位**干扰源**

- ⭐⭐ 形态：单跑通过、整轮必红 ⇒ 中间**差的那一步**就是干扰源。
- ⭐⭐ 实测（8-X）：`taskflow` **单跑** `exit=0` 通过；与 `taskActionScope` **同跑** `exit=1` 必红
  ⇒ 干扰源 = 前一个 spec 留下的数据（而不是 taskflow 自己坏了）。
- ⭐⭐ 处置：把「单跑 / 同跑」两次结果**并排**看；必要时用
  「保留现场重跑」（把 `.backend.log` / `trace.zip` 复制出来，因为下一片会覆盖它们）。
- ⭐⭐ 泛化：**用对照实验定位** ⇒ 别用"我觉得是哪一步"。

### 159. ⭐ 同一款逻辑只住一份（第二真相源是"改一边另一边静默失配"）

- ⭐ 形态：两个 spec 各抄一份 `makeEditor` ⇒ 抄的那份被改过、另一份没改
  ⇒ 症状是"某个用例红了"，与病因隔了三层。
- ⭐ 处置：提到共享 helper（`e2e/roles.ts`），两边都从那儿取。
- ⭐ 泛化：抄第二份之前先问「**它是不是已经有一份**」——
  `roles.ts` 的文件头就是为这件事存在的（"为什么这些逻辑**只住这一份**"）。

### 160. ⭐⭐ 退出码 0 ≠ 跑了用例 —— 收官数字必须**逐片**数

- ⭐⭐ 形态：后台作业把整轮分成若干片，某一片的进程被**掐断**
  （1 小时上限 / 被强杀）⇒ 那一片**一条用例都没跑**，
  但作业的总退出码仍是 **0**。
- ⭐⭐ 实测（8-X）：片 6 的日志只有 **740 字节**、**0 条用例**，
  而后台任务报 `EXIT=0` ⇒ 若只看退出码，会把"这一片根本没跑"当成"这一片全过"。
- ⭐⭐ 处置：收官数字**逐片**取该片日志里的 `N passed / M failed` 行，
  并**逐片核对用例条数**；缺哪片就补跑哪片（本批补跑片 1 与片 6）。
- ⭐⭐ 泛化：**「命令成功退出」与「它声称要做的事做了」是两件事** ——
  尤其在"分片 + 后台 + 可能被杀"的组合里。

### 175. ⭐⭐⭐ 汇总器必须按「**片号**」去重 —— 复跑**取代**首跑，不是**加上**首跑

- ⭐⭐⭐ 形态：某片因环境失败（如 vite 中途死）而复跑 ⇒ 日志目录里**同时**躺着
  `s4.log`（23 passed / **9 failed**）与 `s4retry.log`（32 passed / 0 failed）
  ⇒ 汇总器若按"把每份日志的数字加起来"⇒ 得到 **220 passed / 9 failed**
  ⇒ 而真实结论是 **197 passed / 0 failed** ⇒ **多算了 23 条、少说了 9 条失败**。
- ⭐⭐⭐ 实测（8-AA）：收官聚合器第一次跑出「220 passed / 9 failed」，
  与逐片实跑手工数出的「197 passed / 0 failed」**对不上**
  ⇒ 差分检查（哪片对不上）⇒ 是**片 4 被算了两次** ⇒ 抽取器重复计数。
- ⭐⭐⭐ 处置：
  ① 汇总**按片号分组**，同片号有多份日志时**取最后一份**（复跑取代首跑）；
  ② 被取代的那份**显式列出并标注「不计入」**，不静默丢弃（8-Z 纪律：退出码/数字不作为证据）；
  ③ 收官数字必须与**静态清点的用例总数**对照（`playwright test --list` ⇒ 200 条）
  ⇒ 197 + 3 = **200** ⇒ 差一条都能看出来；
- ⭐⭐ 泛化：**「跑了两遍」和「跑了两遍但只算一遍」是两回事** ——
  去重规则必须写在**汇总器**里，不是靠人记着；
  与 §160（逐片数）、§163（抽取器失明 = 判据失明）同族：
  **一份「看起来很客观」的汇总表，同样可以靠重复计数撒谎。**

### 161. ⭐⭐⭐ 反向守卫只认**显式**空态 ⇒ **隐式**空态它完全看不见

- ⭐⭐⭐ 形态：空态有两种写法 ——
  **显式**（`<Empty>` / `emptyText`）与**隐式**（`{X.length > 0 && …}` 把整块藏起来）。
  仓库的反向守卫（`fetchState.test.tsx::unregisteredEmptyFiles`）只扫**显式**。
- ⭐⭐⭐ 实测（8-Y）：主管首页的团队速览是**隐式**空态 ⇒ 名册接口一挂，
  整块**消失**，页面上既没有「取不到」也没有「没有」⇒ **沉默的失败**：
  用户连"有团队这一节"都不知道，更不知道是接口挂了。
  而名册页走共享判定会说「取不到」⇒ **同一份名册、两种口径**。
- ⭐⭐⭐ 处置：判据要**同时**认隐式形态 ⇒ 新增 `FETCH_STATE_LENGTH_GATED_FILES`
  登记表（住在**产品模块**里，不是测试文件）；反向守卫扫到未登记的即红。
- ⭐⭐⭐ 泛化：**判据的覆盖面 = 它能识别的「形态」清单** ——
  新形态要么进判据，要么进登记表；两者都不做 = 守卫对那一整类失明。

### 162. ⭐⭐⭐ 注释里的**代码样例**会被判据当成真代码 ⇒ 假红

- ⭐⭐⭐ 形态：源码判据用正则扫文件 ⇒ 注释里贴一句 `{rows.length > 0 && …}`
  当例子，也会被数成一处 ⇒ 逼着人把**解释**改掉。
- ⭐⭐⭐ 实测（8-Y）：我自己在 `ChiefHome.tsx` 的注释里贴了旧写法，
  新判据当场把它数成「ChiefHome 有 3 处」⇒ 差点去改产品。
- ⭐⭐⭐ 处置：源码判据**必须先剥注释**（§136 的延续）；
  且**提取器自己**要剥，不能依赖调用方传进来的文本已经剥过 ——
  否则"喂一份带注释的坏数据"就能证明判据失明。
- ⭐⭐⭐ 泛化：**纪律要落进每一条新判据里** ——
  "上一次做过一次"不等于"这次新写的判据会自动做"。

### 163. ⭐⭐⭐ 守卫可以**锁住缺陷** —— 一条看起来很合理的断言可能在保护错误行为
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐⭐⭐ 形态：守卫/注释把**错误行为**写成了契约 ⇒ 后面每次"按契约改"都在固化缺陷。
- ⭐⭐⭐ 实测（8-Y）：`chiefHome.test.tsx` 的「欢迎语缺失 → **本地兜底文案**,
  仍然亮明主管身份」与 `shell.spec.ts` 的注释「团队速览是**数据驱动**的:
  名册没到时不渲染」⇒ 两处**都**把本批要修的缺陷写成了正确行为。
- ⭐⭐⭐ 处置：改守卫要**保留意图、换掉机制** ——
  上例保留「仍亮明主管身份」（意图），换掉「本地领域话术兜底」（机制）；
  并顺手查**同族的注释与契约**（它们也会继续骗人）。
- ⭐⭐⭐ 泛化：**守卫红了不代表它对，守卫绿了也不代表它对** ——
  它绿，也可能是因为它守的是错的。

### 164. ⭐⭐ 同一份数据的两个消费点可以有两种口径 ⇒ 至少有一处没接失败信号

- ⭐⭐ 形态：store 里有失败信号（`rosterError`），A 消费点读了、B 消费点没读
  ⇒ 同一份数据在一个地方说「取不到」，在另一个地方说「没有」。
- ⭐⭐ 实测（8-Y）：名册页 `EmployeesRoster` 读了 `rosterError`，
  主管首页 `ChiefHome` 没读 ⇒ 一个诚实、一个沉默。
- ⭐⭐ 处置：接进**共享判定**（`fetchPhase`）并登记进消费点登记表 ——
  判据只有一处，消费点逐个接上。
- ⭐⭐ 泛化：**「同一份数据在两个地方显示得不一样」= 至少有一处没接失败信号** ——
  这是查口径分裂最快的入口。

### 165. ⭐⭐ 失败态要从**接口**制造，不从 store 里塞

- ⭐⭐ 形态：`useXxxStore.setState({ error: '后端 500' })` 之后，
  组件挂载时**自己**会拉一次数据 ⇒ 一次成功的响应就把塞进去的错误**清掉**。
- ⭐⭐ 实测（8-Y）：3 条用例红了，症状像"断言偶发不成立"，
  真因是"夹具在跟产品抢数据"。
- ⭐⭐ 处置：让替身**失败**（mock reject）⇒ 从生产路径制造失败态，
  并用会重试的断言（`waitFor`）等它落地。
- ⭐⭐ 泛化：**造失败态要从生产路径造** ——
  直接改状态是"造一个产品不会产生的世界"。

### 166. ⭐⭐ 登记表要记「**处数**」，不能只记文件 —— 否则同一文件里新长一处看不见

- ⭐⭐ 形态：登记表只列"哪些文件用了这种写法" ⇒ 同一个文件里**再长出一处**没人知道。
- ⭐⭐ 实测（8-Y）：主管首页修完从 2 处变 1 处；若登记表只记文件，
  把它改回旧写法（回到 2 处）守卫**照样绿**。
- ⭐⭐ 处置：登记**处数** + 判据比对实际处数 ⇒ 数量变了就红。
- ⭐⭐ 泛化：**清单要记到能区分「同一处变了两处」那一层** ——
  这与变异注册表的「锚点必须恰好命中 1 次」是同一个思路。

### 167. ⭐⭐⭐ 用例的**前置条件必须自足** —— 不得依赖同片其他用例的残留

- ⭐⭐⭐ 形态：用例 A 读某个"当前状态"（比如左栏分组标题里的计数），
  但那个状态**不是自己造的** ⇒ 它来自**同分片前面用例留下的数据**。
  ⇒ 换一张分片表，A 就红 —— 而**产品一行没改**。
- ⭐⭐⭐ 实测（8-Y，浏览器级）：
  `sidebarCount.spec.ts` 的 G-7（草稿转正后计数不能掉回原值）要读「我的会话 (N)」
  ⇒ 它以前依赖"同片前面的 spec 留下了至少一条会话"。
  - 8-X 时它在**片 1**（前面是 `shell`）⇒ 壳用例的残留让它绿；
  - 8-Y 分片表把它挪到**片 6**（前面是 `docs` / `permissions` / `conversationSearch` …）
    ⇒ 那些用例各自收尾把自己的会话**删光** ⇒ admin 名下 **0 条会话**
    ⇒ antd `Conversations` 的 `groupable` **没有会话项就不渲染分组标题**
    ⇒ 红在「左栏没有「我的会话」分组标题」，**还没走到任何断言**。
- ⭐⭐⭐ 判定这类红的**正确顺序**（别急着改产品）：
  ① **差分实验**：换端口**单跑整个 spec 文件** ⇒ 仍红 ⇒ 不是端口/不是环境；
  ② 查**产品实现** ⇒ 确认"没有会话项就不渲染分组"是**正确行为**；
  ③ 查**隔离后端** ⇒ 新建临时库 ⇒ 初始 0 条 ⇒ 不是"数据没造够"；
  ④ 查**上一批的分片顺序** ⇒ 8-X 在片 1 / 8-Y 在片 6 ⇒ **分片表变更暴露出的顺序依赖**；
  ⑤ ⇒ 结论：**红的是守卫的前置，不是产品** ⇒ **修守卫**（自己造基线 + 收尾删掉）。
- ⭐⭐⭐ 处置：用例**自己造**它要读的那个状态，用完在 `finally` 里删掉。
- ⭐⭐ 泛化：**「读当前状态」的用例必须先问「这个状态是谁造的」** ——
  答案不是"我" ⇒ 它就是**继承了别人的残留** ⇒ 换批次/换分片/换顺序就会红。
- ⭐⭐ 配套：**手工变红自证**（浏览器级用例不在变异注册表覆盖内）——
  临时改坏产品那一行 ⇒ 该用例必须红 ⇒ 按**字节**还原并校验一致。

<!-- SEC62:END -->
<!-- SEC61:END -->
<!-- SEC60:END -->

### 170. ⭐⭐⭐ 变异必须**恰好**破坏要证明的那条性质 —— 「全红」不是证据
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐⭐⭐ 形态：为了**手工变红自证**把产品改坏，但改坏的方式**顺手**破坏了你**没打算**测的性质
  ⇒ 于是「三条断言全红」看起来像"判据很有力"，实际测到的是"**组件整个坏了**"。
- ⭐⭐⭐ 实测（8-Z，浏览器级手工变红自证，两版对照）：
  - **第一版（不忠实）**：把 `Promise.allSettled` 换成 `Promise.all`，
    意图是还原「两个端点绑成一个失败单元」；
    但它同时改了**结果形状** —— `rolesRes` 从 `{status, value}` 变成**裸数组**
    ⇒ `.status` 恒 `undefined` ⇒ **所有**源都被当成失败
    ⇒ **连正对照都红了**（实测 3 failed）
    ⇒ 这版**什么都不能证明**：读者只会看到"三条都抓得住缺陷"。
  - **第二版（忠实）**：只改**落地条件**，**不动结果形状**
    （`if (rolesRes.status === 'fulfilled')` ⇒ `… && permsRes.status === 'fulfilled'`）
    ⇒ 实测 **2 failed / 1 passed**，精确命中期望的 **① 红 / ② 红 / ③ 绿**
    ⇒ 判据**有区分力**才算证明。
- ⭐⭐⭐ 处置：变异要**恰好**破坏**一条**性质；顺手多破坏的 ⇒ 你**不知道**是哪条判据在起作用。
- ⭐⭐⭐ **正对照的作用正在于此**：它把「组件整个坏了」与「这一条性质坏了」**区分开**
  ⇒ 没有正对照的"全红" ⇒ 只是一次**没有指向**的失败。
- ⭐⭐ 泛化：**判据的证明力来自「该红的红 + 该绿的还绿」这个组合**，不是来自"红"本身。

### 168. ⭐⭐⭐ **独立的数据源不许绑成一个失败单元** —— 一个端点挂 ≠ 整张表都读不出来

- ⭐⭐⭐ 形态：`Promise.all([a(), b()])` 把**互不依赖**的请求绑在一起
  ⇒ 任意一个失败 ⇒ 整个 `Promise.all` **抛错** ⇒ **已经取到的那份数据也被丢掉**。
- ⭐⭐⭐ 实测（8-Z，管理台；探针取证，不是推演）：
  - `RoleManager.load()` = `Promise.all([listRoles(), listPermissions()])`
  - `UserManager.loadAll()` = `Promise.all([listUsers(), listRoles(), listTeams()])`
  - 探针实测：`listRoles` **成功返回 2 个角色**，只因 `listPermissions` 失败
    ⇒ 角色表里那 2 行**不见了**，界面显示「取不到这份数据 …… 权限清单端点 500」。
  - ⇒ 两个后果：
    ① **可用的数据被绑到了不可用的数据上** —— 管理员以为系统里一个角色/用户都没有
      （后端永远有 `admin`/`editor`/`viewer`）⇒ 于是去**重建**角色/用户/重置密码；
    ② **失败原因指向错的对象** —— 界面标题说的是「角色列表/用户列表」，
      真正的失败端点是 `/admin/permissions` / `/admin/roles` ⇒ **排查被引错**。
- ⭐⭐⭐ 处置：`Promise.allSettled` 让每个端点**各自独立结算**
  ⇒ 成功的那份**照常渲染**；失败的那份**只局部**说明，且**指向它自己**。
- ⭐⭐⭐ 泛化：**先问「这些请求之间有没有依赖」** ——
  没有依赖却用 `Promise.all` ⇒ 就是把失败**放大**成整块不可用。
  ⭐ 与 §164 同源但更狠：§164 是「**同一份**数据在两处口径不同」，
  本条是「**不同**的数据被强行绑成同一份」⇒ 前者丢一份，后者丢**一片**。

### 169. ⭐⭐ 「一条变异只打红一条用例」是**设计**出来的，不是**登记**出来的

- ⭐⭐ 形态：同一批守卫里，若两条用例都让**同一个端点**失败
  ⇒ 一条变异会把两条**一起**打红 ⇒ 「一条变异 ↔ 一条用例」的一对一映射**不可达**
  ⇒ 覆盖矩阵只能写成「一条变异认领两条用例」⇒ 而那条规则要求**同文件内一对一** ⇒ 红。
- ⭐⭐ 实测（8-Z）：守卫③只让 `listRoles` 失败、守卫④只让 `listTeams` 失败
  ⇒ 两个失败端点**完全不相交** ⇒ 4 条变异各自只打红 1 条用例 ⇒ 逐文件 1:1 达成。
- ⭐⭐ 处置：**设计夹具时就把失败端点错开** —— 每条用例只打挂**它自己**要证明的那个源。
- ⭐⭐ 泛化：**一对一不是"登记"出来的，是"设计"出来的** ——
  登记表只能**描述**现状，改不了现状。

### 171. ⭐⭐⭐ 「算不出来」必须有**自己的写法** —— 徽标空着 = 与「真的是 0」完全一样

- ⭐⭐⭐ 形态：一个「数」在取不到时**什么都不显示**
  ⇒ 界面上的效果与「那个数**真的**是 0」**一模一样**
  ⇒ 用户读成"没有待批 / 没有未读 / 没有待办" ⇒ **该处理的事被静默跳过**。
- ⭐⭐⭐ 实测（8-AA，通知中心；探针取证，不是推演）：
  - `pendingApprovalCount()` 是「待批 N」的唯一判定（8-P），它保证
    「口径不是 pending 就不显示」+「没取过就不显示」
    —— 但它**只判口径，不判失败**。
  - `loadApprovals` 失败时，store 把 `approvalsTotal` **清零**却**仍然记着**
    `approvalsScope` ⇒ 这个纯函数返回 **0**。
  - 探针实测（500 与 403 各一次）：
    `{"approvalsTotal":0,"approvalsScope":{"status":"pending"},"approvalsLoadError":"…","pendingApprovalCount":0}`
  - ⇒ **三个**消费点（通知 FAB 角标 / 通知抽屉区段标题 / 审批中心页签）
    全部渲染成「**没有徽标**」（探针 P3：`sup` 节点数 = **0**，角标文字 = `""`）
    ⇒ 而通知 FAB 是**常驻**表面 ⇒ 审批被**静默跳过**。
- ⭐⭐⭐ 处置：「取不到」必须有**自己的写法**，且要**显眼**：
  - 本仓库已有一套「未知」语言 —— 办公室页的 unknown 徽标就是一支**问号**
    （`OfficeDesk.tsx` 注释：「unknown: 问号 = "算不出来"」）⇒ **复用它**，别造第二个。
  - 标记要**占住数字的位置**（同一个载体、同一处）⇒ 读者一眼看出
    「这里本来有个数，现在不是数」。
  - 同一个「未知」在 N 个消费点必须**长得一样** ⇒ 收进**一个**组件
    （本批：`UnknownCountBadge`，与 `CountBadge` 同居 ⇒ 计数徽标的唯一入口）。
- ⭐⭐⭐ 泛化：**「空着」不是中性的** —— 它在替界面回答一个**关于现实的问题**
  （"有没有？"），而它并不知道答案 ⇒ **凡是要回答"有没有"的地方，
  都必须能说出「不知道」**。

### 172. ⭐⭐⭐ 「没取过」与「取不到」必须**分成两个状态** —— 一个 number|null 分不开它们

- ⭐⭐⭐ 形态：两个状态都让「这个数显示不出来」，但**含义相反**：
  - 「没取过」 ⇒ **无话可说**（还没试过 ⇒ 不该挂任何标记）
  - 「取不到」 ⇒ **必须说出来**（用户需要知道审批被漏掉了 ⇒ 可重试）
- ⭐⭐⭐ 实测（8-AA）：两者都只能表达成 `number | null`
  ⇒ 消费点只能把两者当成同一件事：
  要么拿「没取过」当「取不到」（挂一个无意义的标记 ⇒ 首屏永远挂着一个问号），
  要么拿「取不到」当「没取过」（= 上一条那个缺陷 ⇒ 徽标消失）。
- ⭐⭐⭐ 处置：**一个出口不够 ⇒ 拆成两个**，且两个出口都住在**拥有这组数的地方**
  （本批：`pendingApprovalCount()` 判「能不能显示」，
  `pendingApprovalUnavailable()` 判「是不是取不到」⇒ 都在 store 里，不抄到消费点）。
- ⭐⭐ 泛化：**「算不出来」往往不是一个状态，而是两个** ——
  问一句「**这个数我们试过吗？**」再问「**试的结果是啥？**」，
  两问的答案组合起来才是完整的语义。
  ⭐ 与「unknown 必须存在」同族，但更细一层：不是"有没有 unknown"，
  而是"unknown 有**几种**"。

### 173. ⭐⭐⭐ 脚本 docstring 里写的「覆盖范围」**必须由代码兑现** —— 它和注释一样会腐烂

- ⭐⭐⭐ 形态：一个复验/巡检脚本的 docstring 写着
  「+ N 条**无家族标签**的老条目 ⇒ 一并复验」，
  而代码里的 `FAMILIES = [...]` **只列了带家族标签的那批**
  ⇒ 那 N 条**从来没被复验过** ⇒ 而 docstring 读起来像是**覆盖到了**
  ⇒ 下一个读它的人会以为「这一批已经全查过了」。
- ⭐⭐⭐ 实测（8-AA）：复验驱动的 docstring 明写「+ 5 条无家族标签 ⇒ 一并复验」，
  但 `FAMILIES` 里根本没有它们 ⇒ **5 条受影响变异从未被跑过**；
  是本批临时按「目标文件」重新圈范围时才发现的。
- ⭐⭐⭐ 处置：
  ① **docstring 里的范围声明要么由代码算出，要么由一条断言钉住**
     （本批：另写脚本按「目标文件」把范围**重新算一遍**并与 docstring 对账）；
  ② **范围声明与代码不同步时，按代码走** —— 宁可少说，不可说多；
  ③ 与 §104「注释里的『有守卫钉着』是一条会腐烂的声明」同族：
     **腐烂的不是注释这个形式，是"没人验的那句话"这件事** ——
     注释、docstring、README、报告里的数字，一个都不例外。
- ⭐⭐ 泛化：**「声称覆盖」是比「声称没覆盖」更危险的写法** ——
  后者只是让人多跑一遍，前者让人**跳过**。

### 174. ⭐⭐⭐ 残留体检工具的**覆盖范围必须 ≥ 被体检的范围** —— 只覆盖一半 = 探针是瞎的

- ⭐⭐⭐ 形态：跑变异时后台任务被强杀 ⇒ 兜底还原不执行
  ⇒ 被变异的文件**留在工作区** ⇒ 需要体检。
  体检工具是「字节快照 + 还原」，但快照**只存了 10 个文件**，
  而本轮复验实际会碰 **49 个目标文件**
  ⇒ 落在另外 39 个里的残留**体检查不到** ⇒ 体检报「✅ 无残留」是**假绿**。
- ⭐⭐⭐ 实测（8-AA）：快照覆盖的 10 个文件确实干净，
  但残留真实发生在 `frontend/src/components/EmployeeWorkspace.tsx`（**不在**快照里）
  ⇒ 是 `--check-anchors`（覆盖全部 993 条 / 全部目标文件）把它抓出来的。
- ⭐⭐⭐ 处置（三条，缺一不可）：
  ① **权威探针选覆盖面最大的那个**（本批：`--check-anchors`），
     快照只当**还原材料**，不当**判定依据**；
  ② 想用快照当还原材料 ⇒ 快照必须覆盖**本轮全部目标文件**
     ⇒ 否则「查得到、修不了」；
  ③ **不在跑批中途扩充快照** —— 那一刻文件可能正处于变异态
     ⇒ 存进去的是**变异态**当基线 ⇒ 事后比对会**反向**骗人
     （把干净文件判成残留，再"还原"回变异态 ⇒ 把好文件改坏）。
- ⭐⭐ 泛化：**「体检通过」这句话必须附带「体检了什么范围」** ——
  没写范围的体检结论，等于没有结论（与 §160「退出码 0 ≠ 跑了用例」同族：
  都是**没有指名范围的成功**）。

### 176. ⭐⭐⭐ 「组件层可达」≠「产品层可达」—— 断言要落在**用户真的看得见**的那一处

- ⭐⭐⭐ 形态：组件层用例直接渲染 `<WorkforceView />` ⇒ 某个状态可断言、守卫也绿；
  但产品里这个组件只作为**另一个页面的页签**出现，而那个页面在对应状态下
  **整页短路**成错误提示 ⇒ 那条标签在真实产品里**压根不渲染**。
- ⭐⭐⭐ 实测（8-AB）：「任务台取不到 ⇒ 任务台 (?)」在**编排页**不可达
  （`OrchestrationPage` 在 `phase === 'error'` 时整页 `return` FetchNotice ⇒ 页签都没了）；
  真正可达的是**审批中心画布**（`App.tsx: <WorkforceView initialTab="approvals" />`）
  —— 那里页签的 **label 照常渲染**，只有 children 不渲染。
- ⭐⭐⭐ 处置：写浏览器级断言前先问「**这个状态在真实产品里从哪个入口能走到**」；
  找不到入口 ⇒ 要么换一个入口，要么**如实登记为不可达** ——
  **绝不写一条永远绿的断言**（它比没有这条断言更坏：它占位、它骗人）。
- ⭐⭐ 泛化：**「组件能渲染出来」不等于「用户能看见」**。
  附带一条**好消息**：antd Tabs 只渲染激活页签的 children，但**所有**页签的 label 都渲染
  ⇒ 「未激活页签的标签」是可见的 ⇒ 多出一个现成的验收入口。

### 177. ⭐⭐⭐ 「还在取」只能用「**挂住请求**」造 —— 两个状态不能互相代造

- ⭐⭐⭐ 形态：造「加载中」时用失败接口 ⇒ 得到的其实是「取不到」
  ⇒ 两条断言看起来都在测"取不到时的写法"，而其中一条**测了别的性质**；
  更糟的是它可能**恒绿**（另一个状态的错法恰好也对）。
- ⭐⭐⭐ 实测（8-AB）：AB2 的两半必须分开造 ——
  **加载中** = route handler **永不响应**（请求一直在飞）；
  **取不到** = fulfill 500；**真的有 0** = fulfill 200 + `{tasks: [], total: 0}`。
- ⭐⭐⭐ 处置：造状态时先问「**这个判据在这个状态下会走哪条分支**」——
  分支不对 ⇒ 这条断言测的不是你想测的性质；
  **造不出那个状态**时，正确做法是**如实登记「这条测不了」**，
  不是拿相邻状态顶替（顶替 = 用一条假的断言覆盖一个真的盲区）。
- ⭐⭐ 泛化：**「造得出状态」是写断言的前置条件**，不是写完之后才发现的事。

### 178. ⭐⭐⭐ 锚点会**反复搬家** —— 锚点失配时改锚点去追**性质**，不是改性质去迁就锚点

- ⭐⭐⭐ 形态：同一条变异的锚点已经搬了**三次**
  （`[8-L] 任务台页签徽标改回数这一页的行数`：
  8-T 把判断写成三元表达式 → 8-AA 抬走 `?? 0` → 8-AB 收成 `countLabel(...)`）
  ⇒ 每搬一次就**命中 0 次** ⇒ 该变异**静默失效**（症状："一切正常"）。
- ⭐⭐⭐ 实测（8-AB）：改产品后 `--check-anchors` 当场抓到「命中 0 次」；
  若没有这个检查，它会带着"它一直在验"的错觉**过掉整批**。
- ⭐⭐⭐ 处置（三条）：
  ① 锚点失配 = **产品改了、性质没改** ⇒ 只改锚点，**语义保持不变**
  （本批：总数 → 已加载行数，仍是同一个性质）；
  ② 锚点搬家是**常态**不是意外 ⇒ 每轮改产品后**必须**跑 `--check-anchors`；
  ③ 同一锚点搬了三次 ⇒ 那块写法**不稳定** ⇒ 别再往它上面加规则（改走共享层收口）。
- ⭐⭐ 泛化：**「锚点命中」是必要条件、不是充分条件** ——
  命中只说明"字面还在"，不说明"行为还被守着"（后者要**实跑**取证）。

### 179. ⭐⭐ 覆盖矩阵的「挂载变异数」有**两个口径** —— 说数字时必须说清是哪一个

- ⭐⭐⭐ 形态：按**文件**判（纪律要求的那个）⇒ 挂载变异数 == 用例数；
  但**全局去重**后更小（跨文件共享的变异只算一次）
  ⇒ 「283 用例 / 283 挂载」与「276 条去重变异」**两个数都对**，
  放在一起不说口径 ⇒ 读的人会以为矛盾。
- ⭐⭐⭐ 实测（8-AB）：283 用例 / 276 去重变异 ⇒ 差 **7** ⇒ 正好是 7 条跨文件共享的变异。
- ⭐⭐ 处置：报数字时**两个口径一起给**
  （本批：「按文件 1:1 ⇒ **283** 条认领 / **283** 条用例；全局去重 **276** 条变异，其中 **7** 条跨文件共享」）。
- ⭐⭐ 泛化：**同一件事的两个口径都成立时必须一起给** ——
  只给一个，另一个就变成了"对不上"的疑点，而疑点会被当成错误。

### 180. ⭐⭐ 双向复核要拿「**最终态**的清单」比，不是「本次新增的那几条」

- ⭐⭐⭐ 形态：给一份**已有**的清单追加条目，写完做"清单 ⇄ 源码"双向核对，
  核对时拿的却是**本次新增的那几条** ⇒ 清单里既有的条目全被算成"源码里多出来的"
  ⇒ 自检报一堆**假问题**（或反过来，把真问题当成对的）。
- ⭐⭐⭐ 实测（8-AB）：写矩阵更新脚本时踩到 ⇒ 自检报出 23 条"多出来的"
  ⇒ 脚本**当场**被拦下（矩阵**没写盘**，因为自检在写盘**之前**）。
- ⭐⭐ 处置：双向复核的对象必须是**写盘前的最终内存态**，
  不是"这一轮动了什么" ⇒ 局部与整体混淆时，**自检会变成噪音**，
  而噪音会让人忽略真问题。
- ⭐⭐ 泛化：**局部核对只能回答局部问题** ——
  「我加的还对吗」与「整体还对吗」是两个问题。

### 181. ⭐⭐ 替换串里的 `${…}` 插值**还有一层**花括号 —— 靠预检拦，别靠肉眼

- ⭐⭐⭐ 形态：replacement 里写 `${countLabel({ count: X, phase: Y } })}`
  ⇒ 多了一个 `}` ⇒ 模板字面量**花括号不配平**
  ⇒ 落盘后是**语法错误** ⇒ 守卫在**收集期**就崩 ⇒ 该条变异整轮白跑，
  而"返回码非 0"会被误判成"守卫抓到了变异" ⇒ **假绿**。
- ⭐⭐⭐ 实测（8-AB）：esbuild 的**落盘前语法预检**当场拦下
  （`Expected ")" but found "}"`）⇒ 文件**没被写脏**，该条变异**没跑**。
  ⭐ 这是「落盘前语法预检」那条纪律**有效的现场证据** —— 值得单独记一笔。
- ⭐⭐ 处置：插值 `${` 与**对象字面量** `{` 是**两层** ⇒ 计数时按**四层**算
  （`${` + `{` + `}` + `}`）；且**别靠肉眼** —— 预检会拦。
- ⭐⭐ 泛化：**「工具把错误拦在落盘前」是纪律有效的证据** ⇒ 遇到了要记下来
  （它说明那个机制在起作用，而不是"这次运气好"）。

### 182. ⭐⭐⭐ 测试框架的**并行度**是内存开销的乘数 —— 「只跑 1 个文件」也可能起满 worker

- ⭐⭐⭐ 形态：跑一条**只涉及单个测试文件**的守卫，本该十几秒；
  实测**卡了 10 分钟**才跑完 —— 而同一条命令手动跑只要 12 秒。
  症状极具欺骗性：看起来像「这条用例慢」「这台机器慢」「框架在重试」，
  真因却是**并行度**：测试框架按 **CPU 核数**起 worker 池，
  **哪怕队列里只有一个文件**，也会把池子起满。
- ⭐⭐⭐ 实测（8-AB）：vitest 起满 **16** 个 fork worker（各 ~56MB）+ 主进程 ~393MB
  ⇒ 空闲内存被压到 **0.75GB** ⇒ 同一条 12s 的用例跑了 10 分钟；
  ⇒ 而 8-AA 记录的「片 4 的 vite 中途死（空闲只剩 820MB）」**也有这一份**。
  限到 2 个 worker 后 ⇒ 同一文件 **15.3s**（回到正常）。
- ⭐⭐⭐ 处置：
  ① **并行度 × 单 worker 内存 = 真实开销** ⇒ 估内存时要按「起满」算，不是按「队列长度」算；
  ② 收窄调用面（只跑 1 个文件）**不会**自动收窄并行度 ⇒ 必须**显式限**；
  ③ ⚠️ **只设 MAX 不设 MIN 会炸**：`options.minThreads and options.maxThreads must not conflict`
  ⇒ MIN 与 MAX 必须**一起**给（`VITEST_MAX_FORKS` / `VITEST_MIN_FORKS` / `VITEST_MAX_THREADS` / `VITEST_MIN_THREADS`）；
  ④ 排查「慢」时先看 **worker 进程数**，再看 CPU：
  CPU 平、内存紧 ⇒ 不是「算得慢」，是**内存把并发压垮了**。
- ⭐⭐ 泛化：**「缩小了工作量」不等于「缩小了资源占用」** ——
  队列长度与并发度是**两个独立的旋钮**，只拧一个，另一个照旧吃满。

### 183. ⭐⭐⭐ antd 会给**两个汉字**的按钮插空格 ⇒ 按字面量匹配可访问名必然落空

- ⭐⭐⭐ 形态：浏览器级断言 `getByRole('button', { name: '重试' })`
  ⇒ 元素**明明在页面上**（失败快照里写着 `button "重 试"`）⇒ 断言却报
  「element(s) not found」⇒ 症状是"界面没渲染这个按钮"，真因是**名字对不上**。
- ⭐⭐⭐ 根因：antd 的 `autoInsertSpace` 默认给**两个汉字**的按钮标签插一个空格
  ⇒ 可访问名是「重 试」而不是「重试」⇒ Playwright 的 `name` 匹配
  （默认大小写不敏感 + 去首尾空白，但**不会**去掉中间的空格）⇒ 匹配不上。
- ⭐⭐⭐ 实测（8-AB）：失败快照 `error-context.md` 里白纸黑字写着
  `button "重 试"`，而 `.ant-empty-description` 的断言**先通过了**
  ⇒ 「失败态已经渲染出来了」这件事其实**已经成立**，只有按钮名对不上。
- ⭐⭐⭐ 处置：断言**汉字按钮**一律用**正则** `/重\s*试/`（或 `/\s*/` 吃掉空格），
  别写字面量；⚠️ 写死字面量的那条在**别的** antd 版本上又会变绿 ⇒
  **两种写法都不能只靠"看着对"**。
- ⭐⭐ 泛化：**断言失败时先读失败快照**（`error-context.md` 里有页面快照）
  ⇒ 它会把"元素不存在"与"元素在但名字对不上"**分开**；
  没有快照就只能在两个可能之间猜。

### 184. ⭐⭐⭐ 隔离库只在**一次运行内**是新的 —— 用例的前置必须**自己建立**，不能继承

- ⭐⭐⭐ 形态：一条用例断言"**从没探过**的源显示「未检测」"，
  它**假设**"本轮没人探过它" ⇒ 而同一次运行里的**另一个用例**
  点了「检测」把结论**落库**了 ⇒ 这条用例红。
  症状像是**产品回归**，真因是**用例之间的隐式依赖**。
- ⭐⭐⭐ 实测（8-AB）：`extensions.spec.ts` 的「从没检测过的源显示「未检测」」
  与 `drawerContract.spec.ts` 的「检测抽屉」夹具互相耦合
  ⇒ 8-AA 时两个文件分在不同片 ⇒ 绿；8-AB 新增一个 e2e 文件 ⇒
  分片组成变了 ⇒ 两文件同片 ⇒ 红。
  ⚠️ 原注释写的是「E2E 每次跑都用全新的隔离库 ⇒ 从没检测过是确定状态」
  ⇒ **这句话本身是错的**（隔离库是**每次 Playwright 运行**新建，
  **不是每条用例**新建）⇒ 注释越可信，坑越深。
- ⭐⭐⭐ 处置：前置**自己建立**，别继承 ——
  ① **复位**（走**受支持的接口语义**：本例是 `PUT` 带 `config`
  ⇒「上次探活结论作废」⇒ 退回 `unknown`）⇒ **不新增行、不污染共享集合**；
  ② 或**造自己的夹具**（但必须**撤得掉** —— 撤不掉的夹具不是夹具，
  是**延迟生效的污染源**）。
  ⭐ 优先 ①：复位把世界**还原**成初始态，而造夹具是**往共享集合里加东西**。
- ⭐⭐⭐ 泛化：**「隔离」是运行级的，不是用例级的** ——
  任何"这条用例依赖某个初始状态"的断言，都要问：
  **同一次运行里，有别的用例会改它吗？**

### 185. ⭐⭐⭐ 分片组成会随**文件数**变化 ⇒ "同片才暴露"的耦合会长期潜伏

- ⭐⭐ 形态：把一组 e2e 拆成 N 片跑（内存不够时不得不这么做），
  而两条有耦合的用例**恰好**被分到同一片 ⇒ 耦合暴露。
  ⇒ 新增/删除**任何一个** e2e 文件 ⇒ 分片组成**重排**
  ⇒ 潜伏很久的耦合**随机地**在某一天冒出来。
- ⭐⭐ 处置：看到"浏览器级突然红了两条不相干的用例"时，
  先查**它们是不是被别的文件的前置影响**（§184），
  再查**是不是分片组成变了** ⇒ 别急着判产品回归。
- ⭐⭐ 泛化：**「偶发/无关的红」往往不是偶发** ——
  它是"某次运行顺序/分组变了"的**确定后果**。

### 186. ⭐⭐ `page.route` 的 handler 里拿不到**匹配函数**的参数

- ⭐⭐ 形态：`page.route((url) => url.pathname === p, async (route) => { hits.push(url.pathname) })`
  ⇒ `url` 是**匹配函数**的参数，不在 handler 的闭包里 ⇒ `ReferenceError: url is not defined`
  ⇒ **每条**用到该 handler 的用例都红，且红因长得像"拦截规则写错了"。
- ⭐⭐ 处置：handler 里用 `route.request().url()` 自己取路径
  （`new URL(...).pathname`）。
- ⭐⭐ 泛化：**闭包边界要跟语言对齐** ——
  「同一个函数体里写的东西」不等于「同一个作用域里可见的东西」。

### 187. ⭐⭐ 读 Windows 内存状态时**单位是字节** —— 除到 MB 会让阈值判断恒真

- ⭐⭐ 形态：用 `GlobalMemoryStatusEx` 的 `ullAvailPhys` 读空闲内存，
  却只除到 **1024×1024**（得到 **MB**）⇒ 阈值按 **GB** 比较
  ⇒ 「1456 MB ≥ 0.85 GB」**恒真** ⇒ 内存护栏**等于没装**，
  而且**没有任何报错**。
- ⭐⭐ 处置：`ullAvailPhys` 是**字节** ⇒ 除 **1024³** 才是 GB；
  读完**立刻打一次实际值**（本批：1456.5 → 修正后 1.42 GB），
  别信"阈值比较通过了"这句话本身。
- ⭐⭐ 泛化：**单位错位最危险的地方是"阈值判断"** ——
  它不报错，只让护栏变成摆设。

### 188. ⭐⭐⭐ 「空片」是合法的 —— 「**应该**跑 N 条却 0 条」才是异常

- ⭐⭐⭐ 形态：把 e2e 拆成 N 片跑，汇总时看到某片 `passed=0 / failed=0`
  ⇒ 读成「这一片没跑起来」⇒ 重跑 ⇒ 还是 0 ⇒ 以为环境有病。
  真因：**分片算法分出了一个空片**（某个文件特别大，把别的片挤空）。
- ⭐⭐⭐ 实测（8-AB）：10 片里 **第 9 片应有 0 条**（`--list --shard=9/10`
  ⇒ `Total: 0 tests in 0 files`）⇒ **它是合法的**；
  而**第 9 片**之外，每片「应有条数」都 > 0 ⇒ 真跑满 9 片 = 全部 **209** 条。
- ⭐⭐⭐ 处置：**先静态清点，再跑** ——
  `playwright test --list --shard=i/N` ⇒ 拿到每片**应有**多少条
  ⇒ 判据变成「**应有 > 0 而实际 = 0** ⇒ 异常（重跑）」，
  「**应有 = 0** ⇒ 空片（合法，不重跑）」。
  ⭐ 这也是 §175「收官数字必须与静态清点的总数对照」的**分片版**：
  逐片相加 == `--list` 的总数 ⇒ 差一条都能看出来。
- ⭐⭐⭐ 另一条同源信号：**Windows 的 `0xC0000409`**（fail-fast，内存耗尽）
  会让 worker 进程**连一条用例都没跑**就退（实测 12.2s 退出，rc=3221226505）
  ⇒ 它**不是断言失败**，处置是**拆小片 + 换端口**重跑，
  **不是**当成产品缺陷去改代码。
- ⭐⭐ 泛化：**「0」有两种含义，必须靠另一个来源区分** ——
  「本来就没有」与「本来该有却没跑出来」在结果上**长得一模一样**。

### 189. ⭐⭐⭐ 欠账登记**本身也会腐烂** —— 登记成「缺陷」的那条，可能压根不是缺陷

- ⭐⭐⭐ 形态：上一批把某现象登记成「欠账（待修）」；
  下一批用探针一测 ⇒ **它本来就是对的** ⇒ 那条登记**是错的**。
- ⭐⭐⭐ 实测（8-AC）：8-AB 报告 §7 登记了
  「**「任务台 (?)」在编排页不可见**（失败时编排页整页短路）」；
  8-AC 浏览器级探针实测编排页的任务台页签标签 = **「任务台 (?)」** ⇒ **徽标照样看得见**。
  真因：整页短路只发生在**「ActionBus 审计流水」页签**（`ActionBusAuditPanel`），
  而「任务台」页签里的 `WorkforceView` **保留自己的页签栏** ⇒ 该登记**已撤销**。
- ⭐⭐⭐ 处置：欠账条目要**能被证伪** ⇒
  ① 登记时写清「**凭什么**这么判断」（哪段代码 / 哪个现象）；
  ② 下一批**先探针复核**再动手；
  ③ 证伪了就**撤销**（加删除线 + 写明证伪依据），不要留着当「已知问题」继续背账。
- ⭐⭐ 泛化：**欠账是断言，不是事实** —— 它和注释一样会过期、会腐烂。

### 190. ⭐⭐⭐ 用例抽取正则的盲区 = 那批用例在清单里「**不存在**」

- ⭐⭐⭐ 形态：覆盖矩阵用一条正则从测试文件里抽用例名
  ⇒ 只认 `it(` / `test(` ⇒ **`it.each(...)` 生成的用例一条都抽不到**。
- ⭐⭐⭐ 实测（8-AC）：全仓 `frontend/tests` 里用 `it.each` 的**只有 1 个文件**
  （`tests/demoBadgeGuard.test.tsx`，1 处）⇒ 该文件在矩阵里只能登记 2 条，
  参数化那 3 条**无人认领**；而把它写进清单又会被守卫判成「**清单过期**」
  ⇒ **两个方向都堵死**。
- ⭐⭐ 处置：① 抽取器的盲区必须**逐个文件清点**（`it.each` / `test.each` / `describe.each`），
  不能假定「反正没人用」；
  ② 扩展抽取器是**守卫体系本身**的改动 ⇒ 它会改变「N 条用例」这个数的含义
  ⇒ 要**单开批次**并复验全部受管文件；
  ③ 在盲区修好之前，把受影响的用例**如实登记为欠账**（不许当它不存在）。
- ⭐⭐ 泛化：**「抽取器看不见」等于「清单里没有」** ——
  但它在产品里**确实存在** ⇒ 这是最隐蔽的一种缺口。

### 191. ⭐⭐⭐ 变异挂在某个文件上、却没人认领 ⇒ 「有人证明过」这件事**不成立**

- ⭐⭐⭐ 形态：一条变异早就挂在 `tests/xxx.test.ts` 上，但那个文件**没进覆盖矩阵**
  ⇒ 矩阵不要求认领它 ⇒ 它实际打红的那条用例**没人认领**
  ⇒ 「这条性质有人证明过」是**假的**，而矩阵看起来很完整。
- ⭐⭐⭐ 实测（8-AC）：`[8-P] 样式层多一条死规则` 早就挂在
  `tests/deadCssClassGuard.test.ts` 上（8-P 批次）⇒ 8-AC 把该文件接进矩阵时，
  守卫要求它的 3 条用例**各认领一条** ⇒ **第 1 条认领的正是这条既有变异**
  ⇒ **0 条新增注册**就补上了一个静默缺口。
- ⭐⭐ 处置：把一个文件接进矩阵时，先查「**已经**有哪些变异挂在它身上」
  ⇒ **优先复用既有共享变异**（它已经证明过某个性质）
  ⇒ 而不是为每条用例现造一条新变异。
- ⭐⭐ 泛化：**「注册表里有」不等于「有人认领」** ——
  中间隔着「**谁在守它**」这一层。

### 192. ⭐⭐ CRLF 文件的锚点**不能消费 `\r`** —— 否则变异期间制造孤立 LF

- ⭐⭐ 形态：目标是 CRLF 文件，锚点写成 `...\r?$`
  ⇒ 匹配**把 `\r` 吃掉了** ⇒ 替换串插进去 ⇒ 那一行变成 `\n` 收尾
  ⇒ 文件**行尾混杂**（孤立 LF）。
- ⭐⭐ 实测（8-AC）：本批 4 个 CRLF 目标
  （`api/client.ts` / `api/documents.ts` / `styles/tokens.css` / `components/ExtensionManager.tsx`）
  ⇒ 改用 `(?=\r?$)`（**前瞻**，不消费）⇒ 变异期间该行仍以 CRLF 收尾
  ⇒ 实测 10 个取证目标文件**行尾零变化**、**无残留变异**。
- ⭐⭐ 处置：CRLF 目标一律用 **`(?=\r?$)`**；**既有条目不动**
  （改既有条目要重新取证，不能顺手改）。
- ⭐⭐ 泛化：**「正则匹配掉了什么」是锚点的一部分** ——
  与 §141「替换串是逐字插入」同源。

### 193. ⭐⭐⭐ 覆盖矩阵的「1:1」是**结构性约束** —— 既有变异覆盖重叠 ⇒ 该文件**进不了矩阵**

- ⭐⭐⭐ 形态：两条既有变异**只**打红同一条用例
  ⇒ 它们争抢同一个「认领名额」⇒ **完美匹配不存在**
  ⇒ 挂载数 > 用例数 ⇒ 矩阵那条「挂载数 == 用例数」的契约**结构性不成立**。
- ⭐⭐⭐ 实测（8-AD，接管 5 个文件的实测映射后算出来的）：

  | 文件 | 用例 | 挂载变异 | 能完美匹配 | 无法认领的既有变异 |
  |---|---|---|---|---|
  | `tests/dagCanvasIntegrity.test.tsx` | 5 | 4 | 3 | 1 |
  | `tests/permissionVisibility.test.tsx` | 12 | 9 | 7 | 2 |
  | `tests/promiseHonesty.test.tsx` | 16 | 10 | 9 | 1 |

  ⇒ 这三个文件**进不了矩阵** ⇒ 本批**排除**它们并**如实记账**
  （不是漏做，是**有据的排除**；与 XMarkdown 排除先例同款）。
- ⭐⭐ 修法方向：把**重叠的那几条守卫用例拆开**（每条性质一条用例）⇒ 单开批次。
- ⭐⭐⭐ 泛化：「1:1」不是一条可以「努力达成」的规矩，
  它是**数据形状的约束** ⇒ 达不到时该做的是**记账**，
  不是硬凑（凑出来的映射会把两条变异记到同一条用例上 ⇒ 账是假的）。
- ⭐ 伴生纪律：**完美匹配要用算法算**（Kuhn 最大匹配），
  不要用「看起来能配上」的直觉排 —— 直觉排出来的可能**不是**最大匹配
  ⇒ 于是本该能进矩阵的文件被误判成"结构上不可行"。

### 194. ⭐⭐⭐ 「哪条变异打红哪条用例」必须**实测** —— 手写映射表 = 猜测

- ⭐⭐⭐ 形态：凭读代码推断「这条变异大概会打红哪条用例」，写一张映射表填进矩阵
  ⇒ 表里每一条都是**推断**，没有一条被跑过
  ⇒ 矩阵于是「看起来 1:1」，实际认领关系可能整条错。
- ⭐⭐⭐ 实测（8-AD）：**61 条既有变异逐条实跑**（1704.4s / 28.4 分钟）
  ⇒ 才拿到「变异 → 失败用例集合」的真实映射
  ⇒ 才谈得上「哪些用例真的有人证明过」。
- ⭐⭐⚠️ 仓库里**后端**的实测快照是 `deliverables/engineering-assurance/7X-mutation-case-map.snapshot.json`
  （7-AI / 7-AJ 期，2026-10-25，707 条）⇒ **不含任何 `[8-*]` 条目**
  ⇒ 8 批次的变异在快照里**一条都没有** ⇒ 必须现跑。
  ⭐ **8-AD 起新增了一份前端快照**
  `deliverables/engineering-assurance/8X-frontend-mutation-case-map.snapshot.json`
  （8-AD 实测 61 条既有 + 25 条新变异，28.4 分钟）
  ⇒ 但它**只覆盖 8-AD 碰过的那 8 个文件**，**不是**全量；且**目前没有任何守卫读它**
  ⇒ 它是**证据**，不是**判据** ⇒ 用它做决策前仍要确认目标文件没变过。
- ⭐⭐ 泛化：映射表是**推导**出来的，而推导的前提（哪条用例断言了哪个函数）会漂
  ⇒ **能跑出来的，就跑出来**。

### 195. ⭐⭐⭐ 否定式断言必须先等一个**确定的正面信号** —— 否则测的是「还没发生」

- ⭐⭐⭐ 形态：断言一个**否定**（「不该出现 X」），
  但前面那句 `await waitFor(() => expect(某件事).not.toHaveBeenCalled())`
  的断言**第一 tick 就成立**（那件事本来就没发生）⇒ 于是 waitFor **根本没等**
  ⇒ 断言跑在「校验失败这件事**还没落到 DOM**」的时候
  ⇒ **产品真的坏了（X 弹出来了），这条用例照样绿** ⇒ **假阴性**。
- ⭐⭐⭐ 实测（8-AD）：
  - 变异 `[8-AD] 表单校验失败也弹「交办失败」`（删掉 `if (e?.errorFields) return` 守卫）
    **首轮 GREEN、复跑 RED** ⇒ 这种「时红时绿」**不是抖动**，是**用例没在守**。
  - ⭐ 判据靠**探针的时间线**（同一场景四个时间点读 DOM），不是靠多跑几次碰运气：

    | 时间点 | 错误 toast | 字段错误 |
    |---|---|---|
    | t0 点击后立刻 | 无 | 无 |
    | t1 原来断言的时刻 | 无 | 无 |
    | t2 字段错误已渲染 | **有** | 有 |
    | t3 再等 300ms | **有** | 有 |

    ⇒ 原用例在 t1 下结论 ⇒ 而 toast 在 t2 才挂载 ⇒ **坐实假阴性**。
- ⭐⭐⭐ 处置：断言否定之前，先等一个**确定的正面信号**
  （本例 = antd 把**字段错误**渲染出来 = 「校验确实失败了」的信号）
  ⇒ 等到它就等于等到了那一批更新 ⇒ 再断言「没有错误 toast」才算数。
- ⭐⭐ 伴生信号：**同一个文件里两条 toast 断言写法不一致**才是线索 ——
  一条用 `findByText(/交办失败/)`（**会等**），另一条用「立刻读 DOM」（**不会等**）
  ⇒ 同类断言应当**同一种等待口径**。
- ⭐⭐⭐ 泛化：「没出现」有两种可能 —— **真的没出现** / **还没出现**。
  只断言「现在没有」⇒ 这两种**分不开** ⇒ 断言必须落在「**已经发生**」之后。

### 196. ⭐⭐ 往清单**末尾**追加要用 AST 定位 —— 硬编码文本锚点会随批次腐烂
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐⭐ 形态：注册脚本里写死「清单最后一条 + `]`」这段文本当插入锚点
  ⇒ 下一批加了几条 ⇒ 锚点**命中 0 次** ⇒ 每加一批都要人肉重算锚点。
- ⭐⭐ 实测（8-AD）：8-AC 写死的锚点
  （`...["tests/countThreeState.test.tsx"],
        ),
    ]
`）
  在 8-AC 之后**命中 0 次**（清单尾部已被 8-AC 自己的块顶掉）。
- ⭐⭐ 处置：用 **AST** 找 `BEHAVIOR_MUTATIONS` 的**收尾 `]`**
  （与 `ci_timeout_budget.registry_entry_list()` 同款思路）
  ⇒ 锚点**不随批次漂** ⇒ 追加脚本不必每批重算。
- ⭐ 泛化：任何「往某个清单末尾追加」的脚本，
  插入点都该用**结构定位**（AST），而不是**文本定位**（"最后一条长这样"）。
  ⇒ 同 §145「锚点会反复搬家」的另一面：**不是锚点写错，是锚点**不该**是文本**。

### 197. ⭐⭐⭐ 「声明自洽」≠「声明为真」—— 覆盖矩阵要接**实测背书**才算数

- ⭐⭐ 形态：前端那份用例级覆盖矩阵管的是「**声明**是否自洽」——
  用例登记的变异存不存在、挂没挂这个文件、是不是一对一。
  它**查不了**「这条变异真的能打红这条用例」。
- ⭐⭐ 实测（8-AE）：8-AD 接进矩阵的 37 个文件 / 360 条用例里，
  **只有 204 条(56%)** 的声明被**任何一次实测**碰过；
  另 **156 条(43%)** 从未被实测核对
  ⇒ 清单上「有人认领」，现实里「没人证明」。
- ⭐ 处置：给前端矩阵补**实测背书**（与后端那条守卫的 R5/R6 同源），分**两档**：
  - ① **已背书必须为真**：实测打红的用例必须**就是**声明的那条 ⇒ 否则红；
  - ② **未背书必须显式登记**：没被证明的必须进清单的 `_pending_measurement` 段（带理由）
    ⇒ 新增一条没人证明过的用例 ⇒ 守卫立刻红。
- ⭐ 泛化：任何「清单」都要分清它在证明什么。
  「清单自洽」是**格式**层，「清单为真」是**事实**层 —— 前者能自动检查，后者要**实测**。
  ⇒ 一份只查自洽的矩阵，会把「没人证明」显示成「有人认领」。

### 198. ⭐⭐⭐ 「过期」≠「谎报」—— 实测记录与当前用例集对不上时，先分清是哪种

- ⭐⭐ 形态：守卫拿实测快照核对声明时，声明的用例**在快照里查不到**
  ⇒ 第一反应是「声明是假的」。
- ⭐⭐ 实测（8-AE）：8-AD 的 25 条新变异里有 **3 条**在快照里「查不到对应的打红记录」。
  逐条查下去 ⇒ **没有一条是谎报** —— 全部是
  「用例**改名**了」/「用例**搬到别的文件**了」
  ⇒ 实测记录**没错**，是**声明指向的用例变了**。
- ⭐⭐⭐ 代价：把「过期」当「谎报」⇒ 守卫对**三条诚实的声明**报红
  ⇒ 守卫一旦**对诚实的东西报错**，就会被调低权重，最后谁都不看它
  ⇒ 比漏报更危险（漏报只是没抓住谎报；误报会让整套守卫被无视）。
- ⭐ 处置：分**三态**而不是两态 —— `已背书` / `过期(需复测)` / `谎报(硬红)`；
  判「过期」的条件是「实测指向的用例名在**当前文件**里已不存在」。
- ⭐ 泛化：任何「拿历史记录核对现状」的机制，都要分清
  「**记录与现状不一致**」与「**被核对的东西是假的**」——
  前者要**重测**，后者要**追责**。

### 199. ⭐⭐ 账目要**派生**—— 手写的「待办清单」会漂，漂了就把洞藏回抽屉

- ⭐⭐ 形态：为了不漏掉没被证明的用例，仓库里放一份「待补测清单」；
  它是**手工维护**的 ⇒ 谁忘了更新谁就制造了一个假绿。
- ⭐ 处置：清单由**脚本从事实重算**
  （`python -m scripts.dev.frontend_case_measurement write-pending`），
  守卫再核对「清单 == 重算结果」**逐项一致**
  ⇒ 改清单而不改事实 ⇒ 立刻红。
- ⭐⭐ 派生清单还顺带堵一个洞：**理由不许是占位符**（「待补」「TODO」不算理由）
  ⇒ 否则「显式登记」会退化成形式。
- ⭐ 泛化：「可见的账」不等于「诚实的账」——
  手写的账会漂，**派生的账**才漂不了（前提：派生源本身是真的）。

### 200. ⭐ 后端用例级矩阵的实测证据**冻结在 7-AI** ⇒ 新的后端守卫**不进**那个矩阵

> ⚠️ **已被 8-AF 推翻（2026-11-02），2026-11-04 回填横幅**：同日深夜的
> `backend-coverage-matrix-expansion-2026-11-02-8af.md` 把矩阵扩到**注册表挂载的全部
> 后端守卫文件**（119 个，覆盖率 100%），实测背书机制重建成「快照 + 守卫交叉核对」。
> 「21 个守卫走独立路线是既定做法」不再是现行规则；新守卫一律**先入册**（本批 8-AG
> 的 7 个新守卫文件即按此办理，`backend_matrix_expand.py write` 重建 manifest）。

- ⭐ 形态：后端那份用例级矩阵（R5/R6）要求每条用例三选一
  （专属变异 / 豁免 / 实测背书）；它的实测证据是
  `7X-mutation-case-map.snapshot.json`，**里面没有任何 `[8-*]` 条目**
  ⇒ 新增的后端守卫用例**拿不到背书** ⇒ 整条矩阵守卫会红。
- ⭐ 实测（8-AE）：把 R6' 的 11 条用例直接写进
  `test_frontend_case_mutation_coverage_guard.py` ⇒ 后端矩阵守卫**立刻红 11 条**。
- ⭐ 处置：**独立成文件** `backend/tests/test_frontend_measurement_backing_guard.py`
  ⇒ 不进后端矩阵，但**进变异注册表**（4 条 `[8-AE]` 变异逐条实跑全部 RED）。
  ⭐ 仓库里已有 **21 个**同款后端守卫走的就是这条路 ⇒ 这是既定做法，不是例外。
- ⭐ 泛化：加一条守卫用例前，先问「**它归哪本账**」——
  归错账本会让**另一条守卫**变红，而那条守卫红的原因与你的改动毫无关系 ⇒ 极难排查。

### 201. ⭐⭐⭐ 官方变异脚本会**快照全部**变异目标 —— 与别的变异作业并发会写回变异态

- ⭐⭐ 形态：`verify_e2e_catches_regressions.py` 在开跑前把**全部**变异目标
  （含 `frontend/src` 下几百个文件）的当前字节快照下来，结束时**还原**。
- ⭐⭐⭐ 危险：若此刻**另一个**测量作业正在变异 `frontend/src`，
  快照到的就是**变异态** ⇒ 收尾还原会把变异态**写回仓库**
  ⇒ 而且它「看起来一切正常」（本机踩过：一次强杀后 `conversation.ts` 留了 1 处变异残留）。
- ⭐ 处置：**任何时刻只允许一个变异作业**
  （测量 / 官方验证 / 变异脚本三者不得并发）；
  自己写小脚本验证某几条变异时，**只碰自己那几条的目标文件**，
  别用会快照全局的官方脚本。
- ⭐ 伴生信号：`--check-anchors` 在测量作业运行时报「锚点命中 0 次」
  ⇒ **多半是假警报**（被测文件此刻正处在变异态）
  ⇒ 先确认有没有测量作业在跑，再去改锚点。

### 202. ⭐⭐⭐ 「完整性」是相对**哪个集合**算的 —— 集合之外的东西，完整性判据够不着

- ⭐⭐ 形态：后端矩阵的 R5「每条用例都要有人证明过」**只遍历清单里受管的文件**
  ⇒ 不在清单里的文件，它的断言性质**从来没进过防线**。
- ⭐⭐⭐ 实测（8-AF）：注册表实际挂了 **118** 个后端守卫文件，矩阵只受管 **61** 个
  ⇒ **57 个文件 / 633 条用例**是**静默**缺口 —— 它不出现在任何报表里。
- ⭐ 泛化：「清单 / 矩阵 / 台账的完整性判据」要问一句：
  **「完整性是相对哪个集合算的？」** 集合之外的东西，判据**够不着**。
- ⭐ 处置：给矩阵加一条**范围**判据（R8）——
  「注册表挂载的每一个后端守卫文件都必须在受管集合里」⇒ 新增守卫文件却不入册 ⇒ 立刻红。
  配套一条**口径核对**（R8'）：这个集合必须与**直接从注册表独立数出来**的一致
  ⇒ 筛选器被改成返回空集时，红。

### 203. ⭐⭐ 未被证明的用例**绝不能**登记进清单 —— 登记成空标签 = 绕过完整性判据

- ⭐⭐ 形态：R5 写成「清单里的每条用例 ⇒ ①有专属变异 ②在豁免里 ③被实测证明过」。
  它**只遍历清单里的用例** ⇒ 把未证明的用例也登记进去（哪怕标签是空的）
  ⇒ 那条用例就**永远绕过了 R5** ⇒ 缺口重新被藏起来。
- ⭐ 处置：清单只登记**有专属变异**的用例；未被证明的用例只能进**豁免**（带理由），
  并进**派生**的待补测清单 ⇒ 缺口变成可核对的账目，而不是看不见。

### 204. ⭐⭐⭐ 「变异注册了」≠「能红」—— 每条都得实跑取证

- ⭐⭐⭐ 形态（8-AF 实测）：首轮实跑 6 条新变异只红 **4/6** ⇒ 两条是**空操作**：
  - ① 反向自检的夹具把判据值**写死** ⇒ 产品侧那行的改动**传不到夹具**；
  - ② 变异改的是 **A 行**，而要触发的判据在 **B 行** ⇒ 压根没碰到。
- ⭐ 判据：写完变异先问「**这条变异改的那一行，是判据真正读的那一行吗？**」
  夹具**不许把判据值写死** —— 要直接用产品侧的产出。
- ⭐ 泛化：变异清单里「有一条指向新守卫的条目」**不等于**「那条守卫被证明过」。

### 205. ⭐⭐⭐ 被掐断的变异作业会把变异态留在仓库里 —— 备份范围必须覆盖**这一轮实际跑的全部条目**
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐⭐⭐ 形态（8-AF 实测）：备份只覆盖了「我以为要跑的那批」的目标（76 个），
  但被掐断的那轮跑的是**全部 659 条** ⇒ `app/agents/intent.py` 留在了变异态。
- ⭐⭐ 探测：**`--check-anchors` 就是残留探测器** ——
  「锚点命中 0 次」= 那条变异**此刻仍留在文件里** ⇒ 用注册表里的 pattern/replacement
  **反向替换**即可还原。
- ⭐ 处置：跑变异前备份**这一轮实际会跑的全部条目**的目标（不是我以为的那批）；
  被掐断后**立刻**跑 `--check-anchors`，命中 0 次的按反向替换还原。
- ⚠️ **别用 `git checkout` 还原** —— 工作区叠着多批未提交改动 ⇒ 会毁掉别人的工作。

---

### 206. ⭐ 多行变异的替换串必须用**非 raw** 字符串 —— raw 的 `\n` 落在注释里会被吞掉

- ⭐⭐ 形态（8-AG 实测，check-anchors 只报了一半）：`_mutate` 的 replacement 是
  **字面拼接**不是 re.sub ⇒ raw 字符串里的 `\n` 是两个字符（反斜杠+n）。
  写到行中间 = 语法错误（check-anchors 抓得到）；写到**行尾注释里** = 后面插入的
  `raise` 整个被注释吞掉 ⇒ 变异成**空操作** ⇒ 守卫假绿（check-anchors 抓不到，
  只有 `--only` 实跑才暴露）。
- ⭐ 处置：多行替换串一律**非 raw**（`"\1...\n..."`，`\\1` 传给 \1 回填）；
  锚点侧不受影响（正则引擎自己解释 `\n`）。

### 207. ⭐ 锚点里随手加的 `(...)` 分组会吃掉你想转义的字面括号

- ⭐ 形态（8-AG 实测）：`r"^(...\})$"` 本意是"分组 + 字面 `})`"，实际 `\}` 之后
  的 `)` 被当成**分组闭括号** ⇒ pattern 匹配"行尾是 `}`"，而文件是 `})` ⇒ 恒 0 命中。
- ⭐ 处置：锚点不需要缩进回填（replacement 无 `\1`）就**别加分组**；
  字面括号一律 `\)\`。

### 208. ⭐ 守卫钉字面量形态，变异换个引号就绕过 —— 扫描类守卫钉**语义**不钉**写法**

- ⭐ 形态（8-AG 实测）：H4 守卫断言源码里没有 `query_params.get("token")`
  （双引号），变异插回 `query_params.get('token')`（单引号）⇒ 守卫假绿。
- ⭐ 处置：源码扫描守卫用**正则同时抓等价写法**（`['\"]`），
  或改用 AST（S4 阈值守卫的同款选择）。

### 209. ⭐ 新函数与既有函数的同款 SQL 会撞既有变异的锚点 —— 改动后必跑 check-anchors

- ⭐ 形态（8-AG 实测）：S2 在 repo 新增的 CAS 子句与 `compare_and_set_status` 同款
  `WHERE task_id = ? AND status = ?` ⇒ 既有 `[7-AJ] 乐观并发` 变异锚点命中 **2 次**
  （要求恰好 1）⇒ 整条 check-anchors 红。
- ⭐ 处置：**动过注册表挂载的文件就要跑 `--check-anchors`**（如同"改了 tokens.css
  就要跑 gen:tokens"）；命中数漂移时优先**收紧锚点**到独有上下文，
  而不是改产品代码迁就锚点。

### 210. ⭐ seed 的向量路会在"嵌入模型未预加载"时静默只建 BM25 —— 检索质量类失败先查集合行数
> ⚠️ 本条示例里引用的 **v1 组件**（supervisor / 派单 / 判定层 / 意图分类 / 注册中心 / WeKnora）已在切片 1–3 随功能删除；**原则仍然成立**，但示例路径已不存在。以代码为准。

- ⭐ 形态（8-AG 实测）：多跳套件 5/6 失败，症状是"答案不覆盖"；真因是 faqs 集合
  `num_entities=0`（seed 报告 Milvus:✓ 但只进 BM25，向量路在嵌入模型 not_started
  时静默跳过，提示埋在 WARN 里）。`MODEL_LOAD_ON_REQUEST=true ./start.sh seed`
  重建后 6/6。
- ✅ **已修（2026-11-06 批次 8-AH）**：向量路写后**回读行数校验**（与 BM25 同款
  先例），不等/异常 ⇒ stderr ERROR + `seed_retrieval` False + 退出码 1 ⇒ start.sh
  显式 warn。守卫 `tests/test_seed_vector_count_guard.py`。
  **检索质量类评估失败先查集合行数**——这条排查纪律仍然成立。

### 211. ⭐⭐⭐ 变异必须**破坏它声明的那条性质** —— 否则它是"等价变异"（守了个寂寞）

- ⭐ 形态（2026-12-10 切片 5 承重墙实测，第 1/2 片）：注册表里那条
  `[w6] 编号写侧: 空结果的兜底文案被改 → prompt 里不再是可读中文`
  把 `"未找到相关上下文信息。"` 改成 `"未找到相关内容。"`
  ⇒ **两句都是可读中文** ⇒ 它声明的性质**根本没被破坏**
  ⇒ 变异跑完守卫照样绿 ⇒ 这条变异**一条性质都没守**。
- ⭐ 四格分诊再加一格（本条）：`等价变异` 不只是"落点不可见"，
  而是**落点对了、但破坏的不是它声称的那条性质** ⇒ 症状同样是"变异后仍绿"。
- ✅ 处置（本轮）：**两件事一起做**（缺一不可）:
  1. 守卫侧补断言（`tests/retrieval/test_context_index_numbering_guard.py::
     test_empty_result_fallback_is_readable_chinese`）—— 判据刻意**不钉死整句文案**
     （钉死 ⇒ 改个措辞就得改守卫），只钉「非空 + 至少一个汉字」；
  2. 变异侧改成**真的破坏那条性质**（清空兜底文案，而不是换一句同样可读的中文）。
- ⭐⭐ 连带结论：**「守卫没断言某条性质」与「变异没破坏某条性质」是同一件事的两面**
  ⇒ 变异轮报出"仍绿"时，先问「这条性质**有人断言吗**」，
  再问「这个变异**破坏的是它吗**」；两边都对着，才算一条真守卫。

### 212. ⭐⭐ 守卫里的"清单"要随**被守护对象**退休 —— 否则它给不存在的东西发通行证

- ⭐ 形态（2026-12-10 切片 5）：`tests/test_extension_gate_guard.py` 的
  `FILES_WITH_LOCAL_GATE`（"这些文件会真起 MCP 子进程"）里还留着三个
  被切片 5 **改写成内核检索版**的文件（不再起子进程）⇒ 守卫要求它们带局部闸门，
  而它们**根本不需要闸门** ⇒ 一条**不存在的风险**被登记在册。
- ✅ 处置：条目**移除**（不是"改锚点"），并在文件里写清**为什么**
  （判据是"清单随文件本身的增删而增删 ⇒ 只留当前真实存在、且仍会真起扩展源的文件"）。
- ⭐ 同源纪律：变异注册表里，若它守护的对象已物理删除 ⇒ **删条目**；
  把锚点改到别处去 = 守一个**别的**性质（而那条性质多半已经没人断言了 ⇒ 见 §211）。