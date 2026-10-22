"""
================================================================
模块名: app/api/tasks.py
作用: 数字员工任务域的 REST 面 —— 建任务 / 查任务 / 查审计 / 审批
级别: 数字员工重构 Slice 6
对应 SPEC: 重构计划 §3 数据模型 / §2.2 审批语义
对应测试: tests/tasks/test_approval.py (领域层) + 本文末尾自检

设计思路:
  1. 为什么审批是**独立资源**(/api/approvals)而不是任务的一个子端点?
     → 审批中心的使用方式是"给我所有等人批的", 与某个任务无关。若挂在
       /api/tasks/{id}/approve 下, 审批人就必须先知道任务 id 才能看到
       待办列表 —— 而他恰恰不知道。审批是一等资源, 不是任务的属性。
  2. 为什么自审批返回 **403** 而不是 400?
     → 它不是"参数错了", 是"你没这个权限做这件事"。403 让前端与监控
       都能把它识别成权限事件, 而 400 会被当成调用方的 bug。
  3. 为什么 list_actions / list_events 要**对外暴露**?
     → "所有副作用都有归属"这条不变量, 必须有人能在**运行时**查, 否则
       它只是一条写在测试里的断言。审计不可见 = 审计不存在。
  4. 为什么这里**不**接受调用方传 risk?
     → 风险档位由 MCP server 配置决定, 由动作总线在执行点读。
       若让 API 调用方能指定 risk, 等于开了一个"把 DESTRUCTIVE 报成
       READ 就绕过审批"的参数。

LangChain/LangGraph 抽象映射:
  - 本层无状态, 纯 CRUD + 授权; 执行由 ActionBus 在任务运行期完成

运行方式:
  uvicorn app.main:app  (main.py 里 include 本 router)
================================================================
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import UserContext, get_current_user, require_permission
from app.tasks import repo
from app.tasks.approval import SelfApprovalError

router = APIRouter(prefix="/api", tags=["tasks"])


# ============================================================
# 请求/响应模型
# ============================================================


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1, description="任务标题")
    goal: str = Field(default="", description="目标: 做完什么算完成")
    acceptance_criteria: str = Field(default="", description="验收标准(自然语言, 由验收器判定)")
    employee_id: str = Field(description="受理员工 id")
    source: str = Field(default="manual", description="manual | event | schedule")
    parent_task_id: str | None = None
    conversation_id: str | None = None


class DecideApprovalRequest(BaseModel):
    approve: bool = Field(description="True=批准, False=拒绝")
    note: str = Field(default="", description="决定说明(会进审计)")


# ============================================================
# 任务
# ============================================================


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
def create_task(
    body: CreateTaskRequest,
    user: UserContext = Depends(require_permission("task:create")),
) -> dict:
    """建任务。

    ⚠️ 调用方**不能**指定 status: 新任务恒从 PENDING 起步, 由状态机推进。
       允许外部指定就等于允许外部跳过"先规划再执行"。
    """
    repo.ensure_schema()
    task_id = repo.create_task(
        title=body.title,
        goal=body.goal,
        acceptance_criteria=body.acceptance_criteria,
        employee_id=body.employee_id,
        source=body.source,
        created_by=user.id,
        parent_task_id=body.parent_task_id,
        conversation_id=body.conversation_id,
    )
    return repo.get_task(task_id)


@router.get("/tasks")
def list_tasks(
    status_filter: str | None = None,
    employee_id: str | None = None,
    limit: int = 50,
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    repo.ensure_schema()
    return repo.list_tasks(status=status_filter, employee_id=employee_id, limit=limit)


@router.get("/tasks/queue")
def list_queue(
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    """队列视图。

    ⚠️ **必须注册在 /tasks/{task_id} 之前**: FastAPI 按注册顺序匹配,
       放在后面的话 "queue" 会被 {task_id} 先吃掉, 恒返回 404 "Task not
       found: queue"。同文件 hooks/scan 与 taskmeta/health 都为这条纪律
       挪过位置 —— 本端点曾漏网, 属于"同一坑踩三遍"。
    """
    from app.tasks import queue as q

    q.ensure_schema()
    return q.list_queued()


@router.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    repo.ensure_schema()
    task = repo.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return task


@router.get("/tasks/{task_id}/events")
def get_task_events(
    task_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    """状态迁移审计(append-only)。"""
    repo.ensure_schema()
    return repo.list_events(task_id)


@router.get("/tasks/{task_id}/actions")
def get_task_actions(
    task_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    """动作审计: 执行了什么、风险多高、谁批的、结果是什么。

    暴露它不是为了调试方便, 是为了让"所有副作用都有归属"这条不变量
    在**运行时**可查 —— 不可见的审计等于不存在。
    """
    repo.ensure_schema()
    return repo.list_actions(task_id)


# ============================================================
# 审批
# ============================================================


@router.get("/approvals")
def list_approvals(
    status_filter: str = "pending",
    limit: int = 50,
    user: UserContext = Depends(require_permission("action:approve")),
) -> list[dict]:
    """待我批的东西。审批中心的主入口。"""
    repo.ensure_schema()
    return repo.list_approvals(status=status_filter, limit=limit)


@router.post("/approvals/{approval_id}")
def decide_approval(
    approval_id: int,
    body: DecideApprovalRequest,
    user: UserContext = Depends(require_permission("action:approve")),
) -> dict:
    """批准或拒绝。

    ⚠️ 自审批返回 403 且**不改变审批状态** —— 拦住的同时不消耗额度,
       别人仍可正常批。若这里改成 rejected, 攻击者就能把一个本该被真人
       批准的动作永久卡死, 那是拒绝服务。

    ⭐ 定案后**必须**驱动恢复: 曾经只改审批单就返回 —— render_outcome
       对模型承诺"等人工批准后自动继续", 而现实中什么都不会发生, 任务
       永远停在等待态。批准 → 重放已批动作; 拒绝 → 动作落 REJECTED。
       恢复失败不回滚审批定案(定案是事实), 错误进日志与任务审计。
    """
    repo.ensure_schema()
    try:
        row = repo.decide_approval(
            approval_id, decided_by=user.id, approve=body.approve, note=body.note
        )
    except SelfApprovalError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    resume_summary: dict = {"resumed": [], "settled": [], "final": None}
    if row.get("status") in ("approved", "rejected"):
        try:
            from app.actions.resume import resume_after_decision

            resume_summary = resume_after_decision(row["task_id"], actor=f"user:{user.id}")
        except Exception as exc:  # noqa: BLE001 - 恢复失败不回滚定案, 但必须可观测
            import logging

            logging.getLogger(__name__).error(
                "[approvals] 审批 %s 定案后恢复失败 task=%s: %s: %s",
                approval_id, row.get("task_id"), type(exc).__name__, exc,
            )
            resume_summary["error"] = f"{type(exc).__name__}: {exc}"

    return {**row, "resume": resume_summary}


@router.post("/tasks/{task_id}/run")
async def run_task(
    task_id: str,
    user: UserContext = Depends(require_permission("action:execute")),
) -> dict:
    """手动驱动任务执行(P0 人工派单的落地路径)。

    任务从 PENDING 一路推进到终态或 WAITING_APPROVAL; 图执行经
    get_graph_async(生产入口), thread_id=task_id。幂等: 终态/等待态任务
    再调一次只会得到 skipped, 不会重复执行动作(动作层另有总线幂等键)。
    """
    from app.tasks.runner import execute_task

    repo.ensure_schema()
    try:
        return await execute_task(task_id, actor=f"user:{user.id}")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ============================================================
# 挂载自检
# ============================================================


class TriggerHookRequest(BaseModel):
    """事件触发载荷。"""

    employee_id: str = Field(description="要派给哪个员工")
    title: str = Field(min_length=1)
    goal: str = ""
    acceptance_criteria: str = ""
    #: ⭐ 上游事件 id。**必填** —— 没有它就无法去重, 而重复投递会被上游
    #: 的"至少一次"重试放大成多个任务, 每个都真的发动作。
    event_id: str | None = Field(
        default=None,
        description="上游事件 id, 用于去重。强烈建议提供。",
    )


@router.post("/tasks/hooks/scan")
async def trigger_scan(
    user: UserContext = Depends(require_permission("action:execute")),
) -> dict:
    """手动触发一轮完整巡检: 到期任务入队 + 串行执行(便于验证与演示)。

    ⚠️ **必须注册在 /tasks/hooks/{source} 之前**: FastAPI 按注册顺序匹配,
       放在后面的话 source="scan" 会被通配路由吃掉, 变成"一个叫 scan 的
       事件源", 而演示时看到的是 422 参数错误 —— 与真实故障毫无关系。

    ⭐ 排空队列是巡检的**另一半**: 只 scan_due 不认领执行的话, "事件/定时
       触发的任务无人值守完成"(P2 出口)永远差最后一公里 —— 任务躺在队列
       里, 没有任何消费者。需要 action:execute 权限: 巡检会真的跑动作。
    """
    from app.tasks.runner import run_due_tasks

    return await run_due_tasks()


@router.post("/tasks/hooks/{source}")
def trigger_hook(
    source: str,
    body: TriggerHookRequest,
    user: UserContext = Depends(require_permission("task:create")),
) -> dict:
    """事件触发(webhook)。P2。

    ⭐ 去重是这个端点存在的**全部理由**的一半: 上游 webhook 按"至少一次"
    语义重试, 没有 dedup_key 时一次重试就会多发一整轮动作(建工单/发通知)。
    ActionBus 的幂等键只覆盖"同一 task_id 内的同一动作", **救不了跨任务的重复**。

    没给 event_id 时照常入队(人工/可信上游), 但响应里明确标出"未去重",
    让调用方知道重试会被放大。
    """
    from app.domain.employees import load_employees
    from app.tasks import queue as q

    if body.employee_id not in load_employees():
        raise HTTPException(
            status_code=400,
            detail=f"未注册的员工: {body.employee_id}",
        )

    dedup_key = f"hook:{source}:{body.event_id}" if body.event_id else None
    try:
        res = q.enqueue(
            title=body.title,
            goal=body.goal,
            acceptance_criteria=body.acceptance_criteria,
            employee_id=body.employee_id,
            source="event",
            created_by=user.id,
            dedup_key=dedup_key,
        )
    except q.QueueConflict as exc:
        # ⭐ 载荷冲突**要说出来**。静默返回旧任务会让上游以为投递成功,
        #   而系统里跑的是另一个意图 —— 两边都绿灯, 属于最难查的一类谎报。
        #   409 + 显式 dedup_conflict, 上游能据此告警而不是默默跑偏。
        return {
            "task_id": None,
            "deduped": True,
            "dedup_conflict": True,
            "detail": str(exc),
        }

    task = repo.get_task(res.task_id)
    return {
        "task_id": res.task_id,
        "deduped": res.deduped,
        "dedup_conflict": False,
        "deduplicated": bool(res.deduped),
        "untrusted_retry": dedup_key is None,
        "task": task,
    }


@router.get("/employees")
def list_employees(
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """员工名册(静态注册表) + 从 extensions 派生的能力视图 + 推导态忙闲。

    ⭐ 名册的**身份**是启动期从 profile 派生的静态数据, 与动态的任务账本分开。
       前端的审批下拉框与名册页都要求"还没建过任务就能看到有哪些员工" ——
       若名册从任务里聚合, 空库时整个审批中心是空的, 却看不出是"没人"
       还是"没数据"。
    ⭐ 名册的**能力**(capabilities)是从 extensions 派生的只读视图 —— 绑定
       唯一真相在 extensions.config 的 employee_id 字段(计划 §3), 拓展管理
       里改绑定/启停, 名册刷新即变。这里失败降级为空列表 + 日志(§14)。
       ⚠️ 绝不要把 capabilities 回写进 EmployeeSpec: 那会让"谁绑了哪个 server"
          有两个真相源, 而两处声明必然漂移 —— 上一轮重构已经踩过这个坑。
    ⭐ 忙闲是**推导**的, 不是存储的: busy = 存在非终态任务。零 schema 变更,
       真相唯一, 进程重启无残留。代价是表达不出"已排队未开工"与"真闲着"的
       区别 —— 但任务一创建即 PENDING 立刻可跑, 这个区分没有实际价值。
    """
    from app.domain.employees import load_employees

    specs = load_employees()
    capabilities = _employee_capabilities()
    stats = _employee_task_stats()

    # ⚠️ 排序: load_employees() 的顺序来自 pkgutil 的模块发现序, 跨环境
    #   不保证稳定。前端侧栏与名册卡都按这个顺序渲染, 不排序的话用户
    #   会看到员工在两处排列不一致。
    ordered = sorted(specs.values(), key=lambda s: s.employee_id)

    return {
        "employees": [
            {
                "employee_id": s.employee_id,
                "display_name": s.display_name,
                "title": s.title,
                "description": s.description,
                "avatar": s.avatar or s.employee_id,
                "node": s.node,
                "handoff_targets": list(s.handoff_targets),
                "mcp_servers": [
                    c["server_id"] for c in capabilities.get(s.employee_id, [])
                ],
                "capabilities": capabilities.get(s.employee_id, []),
                # ⭐ 岗位职责(EmployeeSpec.duties) —— 与上面的 capabilities
                #   **不是一回事**: capabilities 是"绑了哪些 MCP server"
                #   (extensions 派生的只读视图), duties 是"这个人负责办什么"
                #   (profile 声明的静态文案)。名字分开是刻意的, 见
                #   EmployeeSpec.duties 的注释。
                #
                #   前端拿它做什么: 员工工作台的空态必须用**这位员工**的职责
                #   当欢迎语与推荐词。此前它渲染的是 DomainProfile 的 IT 域
                #   文案 —— 于是打开"财务专员"的对话框, 欢迎语写着
                #   "知识查询 · 业务流程 · 故障排查", 推荐词是
                #   "支付网关有哪些核心功能?"。与用户报的事故同一个形态:
                #   通用人设盖住了岗位身份。
                "duties": list(s.duties),
                "status": "busy" if stats.get(s.employee_id, {}).get("active", 0) else "idle",
                "stats": stats.get(s.employee_id, {"active": 0, "done_7d": 0, "failed_7d": 0}),
            }
            for s in ordered
        ]
    }


def _employee_capabilities() -> dict[str, list[dict]]:
    """employee_id → 绑定的启用扩展源(只读派生, 非真相源)。

    返回 server_id / name / risk 三元组: 前端要展示**人类可读的名称**与
    **风险档**, 裸 id 两者都给不出(名字在 extensions.name, 风险在 config.risk)。
    ⚠️ 风险档是 **server 级**的(计划 §7.3), 不是工具级, 前端不得自行细分。
    """
    import logging

    try:
        from app.api.extensions import list_enabled

        out: dict[str, list[dict]] = {}
        for e in list_enabled():
            if getattr(e, "type", "") != "mcp":
                continue
            cfg = e.config if isinstance(e.config, dict) else {}
            bound_to = (cfg.get("employee_id") or "").strip()
            if not bound_to:
                # 缺省无能力 —— 与总线"缺省最严"同向: 没显式授予就不显示
                continue
            out.setdefault(bound_to, []).append(
                {
                    "server_id": e.id,
                    "name": e.name,
                    "risk": (cfg.get("risk") or "").strip().upper() or "DESTRUCTIVE",
                }
            )
        return out
    except Exception as exc:  # noqa: BLE001 - 扩展表不可用时名册仍要能出
        logging.getLogger(__name__).warning(
            "[employees] 读取 MCP 绑定失败, 名册能力视图降级为空: %s: %s",
            type(exc).__name__, exc,
        )
        return {}


def _employee_task_stats() -> dict[str, dict[str, int]]:
    """employee_id → {active, done_7d, failed_7d}。

    ⚠️ 这里**不含任何 SQL**。任务表是任务域的数据, 聚合查询属于 repo 的职责
       (AGENTS.md §B); 在 API 层手写 `SELECT ... FROM tasks` 等于给表的契约
       造了第二份副本, 改列名时这里会静默失效。
    ⚠️ 失败降级为空: 任务表不可用时名册仍要能出(与能力视图同一纪律)。
    """
    import logging

    try:
        from app.tasks.repo import employee_task_stats

        return employee_task_stats()
    except Exception as exc:  # noqa: BLE001 - 任务表不可用时名册仍要能出
        logging.getLogger(__name__).warning(
            "[employees] 汇总任务统计失败, 名册忙闲降级为 idle: %s: %s",
            type(exc).__name__, exc,
        )
        return {}


# ============================================================
# 虚拟办公室 (Virtual Office) —— 全局态势页的数据源
# ============================================================
#
# ⭐ 为什么另起 `/api/office` 而不是给 `/api/employees` 加字段:
#   名册的 docstring 明说它是"静态注册表 + 推导态忙闲"的**轻量快照**,
#   而办公室要的是**活动详情**。把两者塞进一个响应会让名册变重、
#   让它的既有守卫(test_employees_roster_fields.py::TestRosterResponse)
#   变成一份"什么都断言"的基线 —— 而基线越宽, 越没人看。
#   另起命名空间 = 各自有各自的契约与守卫。
#
# ⚠️ 办公室**不假装实时**: in-flight 的工具调用根本不落库
#   (app/actions/bus.py 只在执行完成后 _record()), 所以这里能给的
#   只有"已经持久化的事实": 任务状态 + 已完成的动作流水。


def _office_stats() -> tuple[dict[str, dict[str, int]], bool]:
    """员工任务统计 → (stats_by_employee, available)

    ⭐ 为什么**不复用** _employee_task_stats():
       名册那个降级成 {} —— 但"空表"与"查询失败"在它眼里**一样**,
       于是名册会显示"全员 idle"。这对名册勉强能接受(它本来就是个概览),
       对办公室**不行**: 办公室是**状态页**, 一次数据库故障显示成
       "六个人都没在干活"正是本仓库反复警告的"降级把故障伪装成正常"。
       所以这里自己 try/except, 把"降级了"这件事**显式带出去**。
    """
    import logging

    try:
        from app.tasks.repo import employee_task_stats

        return employee_task_stats(), True
    except Exception as exc:  # noqa: BLE001 - 统计不可用时办公室要显式降级
        logging.getLogger(__name__).warning(
            "[office] 汇总任务统计失败, 办公室降级为'状态未知'(不报 idle): %s: %s",
            type(exc).__name__,
            exc,
        )
        return {}, False


def _office_employee_payload(
    spec,
    *,
    active_tasks: list[dict],
    last_action: dict | None,
    stats: dict | None,
    capabilities: list[dict],
    stats_available: bool,
) -> dict:
    """把一名员工的办公室视图拼成一个 dict。

    ⚠️ stats_available=False 时 **work_state 一律是 "unknown"**,
       不是按 active_tasks 算出来的 —— 因为"算出来的空闲"与"算不出来"
       必须可区分(见 _office_stats 的说明)。
    """
    from app.tasks import office as office_mod

    if stats_available:
        work_state, waiting = office_mod.derive_work_state(active_tasks)
    else:
        work_state, waiting = office_mod.WORK_STATE_UNKNOWN, 0

    current = office_mod.pick_current_task(active_tasks)
    return {
        "employee_id": spec.employee_id,
        "display_name": spec.display_name,
        "title": spec.title,
        "description": spec.description,
        "avatar": spec.avatar or spec.employee_id,
        "work_state": work_state,
        "waiting_approval_count": waiting,
        "active_task_count": len(active_tasks),
        "stats": stats,
        "current_task": current,
        "last_action": last_action,
        "capabilities": capabilities,
        "handoff_targets": list(spec.handoff_targets),
    }


@router.get("/office")
def list_office(
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """虚拟办公室概览: 全员 + 各自的工作态。**一次请求拿全员**。

    ⭐ 权限沿用 `task:read`(admin/editor/viewer 都有) —— 办公室只读,
       不引入新权限位(rbac.py 的权限位是给人看的标签, 不是安全边界;
       安全边界在"办公室不提供任何写操作"这件事本身)。

    ⚠️ 降级语义(前端据此渲染"状态未知"而不是"空闲"):
       - `degraded=True`  → 统计或非终态任务查询失败, 全员 work_state="unknown"
       - `last_action_available=False` → 最近动作取不到, last_action 一律 null
    """
    import logging

    from app.domain.employees import load_employees
    from app.tasks import office as office_mod

    specs = load_employees()
    capabilities = _employee_capabilities()
    stats_by_emp, stats_available = _office_stats()

    degraded = not stats_available
    active_by_emp: dict[str, list[dict]] = {}
    if stats_available:
        try:
            for t in repo.list_active_tasks(limit=200):
                active_by_emp.setdefault(t["employee_id"], []).append(t)
        except Exception as exc:  # noqa: BLE001 - 取不到就显式降级, 不假装空闲
            logging.getLogger(__name__).warning(
                "[office] 读取非终态任务失败, 办公室降级为'状态未知': %s: %s",
                type(exc).__name__,
                exc,
            )
            degraded = True

    last_action_available = True
    last_by_emp: dict[str, dict] = {}
    try:
        for a in repo.list_last_actions_for_employees():
            last_by_emp[a["employee_id"]] = a
    except Exception as exc:  # noqa: BLE001 - 辅助字段, 降级不影响主状态
        logging.getLogger(__name__).warning(
            "[office] 读取最近动作失败, 该字段降级为空: %s: %s",
            type(exc).__name__,
            exc,
        )
        last_action_available = False

    ordered = sorted(specs.values(), key=lambda s: s.employee_id)
    return {
        "employees": [
            _office_employee_payload(
                s,
                active_tasks=active_by_emp.get(s.employee_id, []),
                last_action=last_by_emp.get(s.employee_id),
                stats=stats_by_emp.get(
                    s.employee_id, {"active": 0, "done_7d": 0, "failed_7d": 0}
                )
                if stats_available
                else None,
                capabilities=capabilities.get(s.employee_id, []),
                stats_available=stats_available and not degraded,
            )
            for s in ordered
        ],
        "degraded": degraded,
        "last_action_available": last_action_available,
        "work_states": list(office_mod.WORK_STATE_PRIORITY)
        + [office_mod.WORK_STATE_IDLE, office_mod.WORK_STATE_UNKNOWN],
    }


@router.get("/office/{employee_id}")
def office_employee_detail(
    employee_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """单个员工的办公室详情(抽屉用)。点开时才拉, 不进概览轮询。

    ⚠️ 路由**必须**注册在 `/office` 之后 —— FastAPI 按注册顺序匹配,
       `/office/{employee_id}` 不会吃掉 `/office`(字面量段不同, 两条路径
       不会互相遮蔽), 但保持"字面量在前"的既有惯例(/taskmeta/health 的
       注释就是讲这个)。
    """
    import logging

    from app.domain.employees import load_employees

    specs = load_employees()
    spec = specs.get(employee_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Employee not found: {employee_id}")

    capabilities = _employee_capabilities()
    stats_by_emp, stats_available = _office_stats()

    degraded = not stats_available
    active_tasks: list[dict] = []
    recent_tasks: list[dict] = []
    actions: list[dict] = []
    if stats_available:
        try:
            active_tasks = repo.list_active_tasks(employee_id=employee_id, limit=50)
            recent_tasks = repo.list_tasks_by_employee(employee_id, limit=20)
            actions = repo.list_actions_by_employee(employee_id, limit=30)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "[office] 读取员工 %s 的任务明细失败, 降级为'状态未知': %s: %s",
                employee_id,
                type(exc).__name__,
                exc,
            )
            degraded = True

    payload = _office_employee_payload(
        spec,
        active_tasks=active_tasks,
        last_action=actions[0] if actions else None,
        stats=stats_by_emp.get(employee_id, {"active": 0, "done_7d": 0, "failed_7d": 0})
        if stats_available
        else None,
        capabilities=capabilities.get(employee_id, []),
        stats_available=stats_available and not degraded,
    )
    payload.update(
        {
            "duties": list(spec.duties),
            "active_tasks": active_tasks,
            "recent_tasks": recent_tasks,
            "actions": actions,
            "degraded": degraded,
        }
    )
    return payload


@router.get("/taskmeta/health")
def tasks_health(
    user: UserContext = Depends(get_current_user),
) -> dict:
    """路由已挂载 + 四表可建。只证明接线通, 不证明业务正确。

    ⚠️ 刻意**不**放在 /api/tasks/{id} 系列下: FastAPI 按注册顺序匹配,
       `{task_id}` 会先吃掉任何字面量路径, 出现"健康检查返回 404 Task
       not found"这种极难排查的现象。
    """
    repo.ensure_schema()
    return {
        "ok": True,
        "tables": ["tasks", "task_events", "task_actions", "task_approvals"],
    }
