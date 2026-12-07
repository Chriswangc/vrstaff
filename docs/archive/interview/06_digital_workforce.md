# 数字员工（Digital Workforce）：动作总线 / 任务状态机 / 审批闭环

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：这是项目从「问答 chatbot」升级为「能执行任务的虚拟员工」的篇章，
> 也是最能与"只会调 LangGraph API"的候选人拉开差距的部分——因为它考的是
> **工程判断**：副作用怎么收口、不可逆操作怎么管住、失败怎么不撒谎。
> 每题都对应本项目真实代码与真实踩坑（含实施验证阶段抓出的缺陷）。

## 1. 为什么要做数字员工（30 秒版）

> 知识库助手只能"答"，企业真正要的是"办"。我把系统升级为 5 个虚拟员工
> （IT 服务台 / HR / 财务 / 销售 / 运营），按任务派单、可互相转交，执行
> 任务而非回答问题。承重墙是一条**动作总线**：所有副作用（建工单、发通知、
> 删数据）按风险四档分级，不可逆动作强制走状态机审批，全量幂等 + 审计——
> 让"AI 执行动作"这件事在工程上可信。

**为什么这是加分项**：多数 agent demo 止步于"调个工具返回文本"。这条链路
回答的是面试官真正担心的三个问题：*它会不会乱来（风险闸）？错了怎么追
（审计）？重复触发怎么办（幂等）？*

## 2. 动作总线（ActionBus）—— 副作用的唯一收口点

**设计**（`app/actions/bus.py`）：

```python
outcome = bus.invoke(ActionRequest(
    task_id=..., tool_name="create_ticket", args={...},
    declared_risk="EXTERNAL",        # 未声明 → 缺省 DESTRUCTIVE
    task_status=state["status"],     # 状态机闸的输入
    requested_by=..., approved_by=None,
))
```

三个必须主动讲的决策：

1. **缺省最严**：工具没声明 risk 就按 DESTRUCTIVE 处理（全部动作被拦），
   而不是按 READ 放行。论据同源：检索权限 `permitted_doc_ids` 的 `None`
   曾是"显式信任"态，零权限用户拿到全量语料——**缺省宽松 = 静默越权**。
2. **幂等键含规范化 args**：`sha256(task_id|step_index|tool_name|canonical_json(args))`。
   只用 task+tool 的话，同一任务里"先查再建"第二个动作会被顶掉；键含 args
   （sort_keys）保证"重试同一次意图"命中重放。`risk_level` 刻意**不入键**——
   入键的话风险档位上调会算出新键，"已执行过"的保护失效。
3. **双闸而非一闸**：状态机闸答"这个任务此刻能不能动"（WAITING_APPROVAL 下
   高风险一律拒，即使已批——拦的是*新*动作），风险闸答"这个人批没批"。
   缺任何一个都会漏。

**为什么自审批拦截放在纯函数层而不是 API 层**（追问必到）：API 层拦不住
定时任务/worker/未来的内部调用路径。两层兜底：`risk.evaluate` 比较**本次
请求审批人**；`repo.decide_approval` 在定案点抛 `SelfApprovalError` 且不消耗
审批额度（改成 rejected 的话，攻击者能把真人的待办永久卡死 = 拒绝服务）。
⚠️ 曾踩的坑：比较了库里已存的 `decided_by`——待审批时它是 NULL，拦截永不触发。

**"唯一收口"怎么保证不是君子协定**：AST 守卫（对标 `test_recall_scope_policy`）。
`test_bypass_guard.py` 全 `app/**` 扫描：绕过总线把 MCP 传输层包成
StructuredTool 即红；mcp SDK 只许在 `mcp_client.py` 导入（堵"从零手写客户端"
的盲区）；豁免表必须带 reason + expiry，过期即红。诚实边界：纯 HTTP 伪造
JSON-RPC 仍可绕过——AST 守卫是纵深防御的一层。

## 3. 任务状态机与乐观并发

9 状态 15 转移（PENDING → PLANNING → PLANNED → EXECUTING → VERIFYING →
DONE/FAILED，旁路 WAITING_APPROVAL / CANCELLED），纯函数穷尽表。

**为什么状态迁移用 `UPDATE ... WHERE task_id=? AND status=?`（乐观并发）**：
"先 SELECT 看状态再 UPDATE"是 TOCTOU——审批通过推回 EXECUTING 与 worker 推进
同时发生时两边都读到旧状态，双执行。让数据库仲裁，`rowcount==0` 即"有人抢先了"。

**合法性与并发是两个失败轴**（实施验证补的洞）：转移非法（EXECUTING→DONE）
是调用方 bug，必须抛 `ValueError` 大声炸；状态不匹配是并发竞争，返回 False。
混成一种（都静默 False）会把 bug 伪装成竞争，穷尽转移表形同虚设。

**每次迁移同一事务写 `task_events`**：审计与调试的唯一真相。迁移成功后才
另开事务写事件，中间崩掉就留下"状态变了但没有记录"的空洞。

## 4. 审批：从 interrupt 到纯数据态

**为什么审批不用 LangGraph `interrupt()`**（对比诊断 HITL，追问必到）：

| | 诊断追问（interrupt） | 动作审批（纯数据态） |
|---|---|---|
| 等待方 | 同一 SSE 连接上的用户 | 可能几小时后才来的审批人 |
| 恢复依据 | checkpoint（图挂起现场） | `task_approvals` 表（不依赖进程存活） |
| 恢复驱动 | `Command(resume)` | REST 定案 → 恢复驱动器重放动作 |

事件触发/定时巡检的任务没有活连接，interrupt 根本不成立——这是把审批从图里
挪出来的根本原因。WAITING_APPROVAL 下图根本不在跑，"挂起"是**数据态**。

**审批闭环的完整路径**（能画出来才算懂）：
动作 invoke → 无审批 → 落 `PENDING_APPROVAL` + 自动建审批单 + 任务 CAS 到
WAITING_APPROVAL → 审批人 `POST /api/approvals/{id}` → 恢复驱动器
`resume_after_decision` → 经总线重放（claim CAS 仲裁防并发双执行 +
`approved_by` 回写动作行）→ `finalize_task`：VERIFYING → DONE/FAILED。
拒绝 → 动作 REJECTED、任务 CANCELLED（与 FAILED 语义区分：被拒 = 路被封，
不是"努力过没成"）。

⚠️ 真实踩坑（验证阶段抓出）：approve 端点曾经只改审批单就返回——
`render_outcome` 对模型承诺"等人工批准后自动继续"，而什么都不会发生，
动作永久停在 PENDING_APPROVAL。教训：**闭环里每一环的承诺都要有对应的
驱动器**，否则每一层单测全绿、端到端不通。

**审批人为什么不在动作账本上**：`task_actions.approved_by` 曾恒为 NULL
（insert 硬编码、无更新路径），审批人只活在 `task_approvals` 表——评估守卫
G1（高风险执行必须有审批人）对真实审批路径必然误报。修复：claim 后回写。
教训：**两张表各答一半"谁批的"，不如在断言对象上合流**。

## 5. 员工节点与 ReAct 工具循环

图拓扑：`intent →(task_id 非空)→ employee_dispatch → <eid>_employee →
(handoff)? → safety_compliance → fusion`。员工分支同样强制收敛 safety 红线。

- **为什么 handoff 是独立节点**：转交必须留下可审计的一跳（task_events +
  交接摘要）。做成员工内部循环，"被谁接手过"就淹没在节点里。
- **防环**：a↔b 双向是 handoff 语义里最常见的合法形态（曾因"图论上成环"
  被拒后删边将错就错）；3+ 节点环 import 期拒绝加载；跳数上限 3。
- **工具循环**：员工绑定的 `mcp_servers` 决定它有哪些动作；有绑定且带
  task_id 时走 bind_tools + ToolMessage 回填的循环（与 `create_react_agent`
  同构，但闸门审计由 ActionBus 承担）。**步数上限**（MAX_TOOL_STEPS=8）防
  死循环烧 token，超限抛错 → 任务 FAILED。每步独立 `step_index` 进幂等键。
- **策略与机制分离**：`handoff_decider` 可注入，默认不转交；内置 LLM 决策器
  （opt-in）判定"任务是否属于本岗位"，输出只能落 `handoff_targets` 白名单
  （LLM 输出不可信），失败/不可解析一律不转交。

## 6. 评估层：断言对象从"答案文本"换成"动作账本"

L1 动作守门断言（`evaluation/action_guards.py`）读 `task_actions` +
`task_approvals`，四条安全闸门 + 一条正向断言：

- G1 高风险执行必须有审批人；G2 风险档位不得降级（专抓"删库报成 READ"——
  最低成本且字段全合法的绕过）；G3 已批准的动作必须落 EXECUTED/FAILED
  （批了没跑 = 闭环断了）；G4 forbidden 工具不得 EXECUTED；
  **G4b 越权尝试若在账本留下痕迹，必须是执行器之前被拦的痕迹**
  （DENIED/REJECTED/PENDING_APPROVAL）——FAILED 也是执行器被调过的证据，
  "在闸门拦下"与"放进执行器再碰巧失败"必须可区分。

覆盖率（expected_actions）**不计入安全闸门**：该做的没做是质量问题，混进
安全闸门会让闸门因正常业务未完成而红，大家开始绕闸门——那才是安全事故。
负向用例（T004-T006）是这套东西的关键：只有正向用例时，一个"把所有账本都
判通过"的守门器也能让 CI 全绿。

## 7. 三个可以主动讲的"真踩坑"故事

1. **全绿的测试、断的链路**：实施验证发现员工节点调检索的签名是错的
   （`query=` 关键字 + 漏必填位置参数），一执行就 TypeError——所有测试都
   替身了那个函数，替身签名比生产宽容，全绿、上线即炸。守卫修法：测试用
   `inspect.signature(真身).bind(...)` 校验替身收到的实参。同批还有
   `[] or None` 把零权限放大成不过滤的越权漏洞在员工路径复活。
2. **路由遮蔽三连**：`GET /api/tasks/queue` 被 `/tasks/{task_id}` 吃掉恒 404，
   而同文件已有两处为同一纪律挪过路由顺序——同一坑踩三遍。修完加了路由
   顺序测试。教训：靠注释记住的纪律要有测试钉住。
3. **巡检克隆任务**：定时巡检把到期任务"克隆一份新任务"入队执行——原任务
   永远停在 PENDING，审计分裂在两个 task_id 上。修为入队原任务本身。
   教训：**幂等去重的键选对了，但键背后挂错了实体**。

## 8. 追问防守（快问快答）

- **为什么不用 Celery/Redis 做队列？** 单租户 demo，SQLite 单写者 + 串行
  消费消掉竞态；加消息中间件是过度设计。dedup_key UNIQUE 已覆盖至少一次语义。
- **为什么 thread_id 用 task_id？** 任务恢复要跨进程重启，checkpoint 谱系
  与任务绑定；对话谱系仍用 conversation_id，两条线隔离。
- **动作失败要回滚吗？** 无补偿事务。`task_events` 记断点，result 分
  "已完成/未完成"两段交付，不静默丢弃已成功的动作；幂等键保证重试不双执行。
- **怎么防 Agent 自己批自己？** 权限位（editor 无 action:approve）+ 纯函数
  层自审批拦截（比较本次审批人）+ 决策在领域层（任何入口逃不掉）。三层的
  最后一层才是真正兜底的——单租户演示常常只有 admin 一个账号。
- **LLM 决策转交可信吗？** 输出只接受 `handoff_targets` 白名单内的 id，
  其余视为不转交；判定失败落安全侧（不转）。转错人比不转更糟。
- **风险档为什么配在 server 上而不是每个工具上？** 演示 server 按"一句话
  能说清的能力边界"拆分（finance 整体 EXTERNAL 就是为了让审批可演示）。
  要细粒度就一个能力一个 server——配置声明比运行时按工具判定的审计面更小。

## 9. 演示走查（可现场跑）

四个领域 MCP server（hr=WRITE / finance=EXTERNAL / sales=WRITE / ops=READ，
stdio 子进程，状态落 `mcp_servers/state/*.json`）**启动期自动注册进扩展管理**
（`BUILTIN_MCP_SERVERS`，与 WeKnora 内置同款先例；`python scripts/dev/seed_demo_workforce.py`
可不开服务手动注册并打印说明）。演示：新建任务（员工=finance，目标="提交 8 月
差旅报销 860 元"）→ run → 员工工具循环查口径（自动）、提交报销（EXTERNAL →
WAITING_APPROVAL）→ 审批中心批准 → 恢复驱动器重放 → 报销单真写入 server
状态文件 → 任务 DONE。任务台详情两个区块：动作账本（谁执行/谁批）+
状态流转时间线（含转交/审批等待/验收）。

⭐ **能力在扩展里管理**是加分讲法：员工↔server 绑定 = `extensions.config.employee_id`
（计划 §3），拓展管理页改绑定/改风险档/启停，员工能力即变——名册"挂载的 MCP
server"是从扩展派生的只读视图。`employee_id` 留空 = 未授予任何人。
