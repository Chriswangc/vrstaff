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
    """
    repo.ensure_schema()
    try:
        return repo.decide_approval(
            approval_id, decided_by=user.id, approve=body.approve, note=body.note
        )
    except SelfApprovalError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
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
def trigger_scan(
    user: UserContext = Depends(require_permission("task:create")),
) -> dict:
    """手动触发一次定时巡检(便于验证与演示)。

    ⚠️ **必须注册在 /tasks/hooks/{source} 之前**: FastAPI 按注册顺序匹配,
       放在后面的话 source="scan" 会被通配路由吃掉, 变成"一个叫 scan 的
       事件源", 而演示时看到的是 422 参数错误 —— 与真实故障毫无关系。
       同理 /tasks/{task_id} 系列也不能含有字面量子路径。

    生产上应由调度器周期调用; 暴露成端点是为了让"定时巡检到底做了什么"
    在演示时可被观察, 而不是只能等。
    """
    from app.tasks import queue as q

    q.ensure_schema()
    created = q.scan_due()
    return {"created": created}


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


@router.get("/tasks/queue")
def list_queue(
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    from app.tasks import queue as q

    q.ensure_schema()
    return q.list_queued()
@router.get("/employees")
def list_employees(
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """员工名册(静态注册表)。

    ⭐ 名册是**启动期从 profile 派生**的静态数据, 与动态的任务账本分开。
       前端的审批下拉框与名册页都要求"还没建过任务就能看到有哪些员工" ——
       若名册从任务里聚合, 空库时整个审批中心是空的, 却看不出是"没人"
       还是"没数据"。
    """
    from app.domain.employees import load_employees

    return {
        "employees": [
            {
                "employee_id": s.employee_id,
                "display_name": s.display_name,
                "title": s.title,
                "node": s.node,
                "handoff_targets": list(s.handoff_targets),
                "mcp_servers": list(s.mcp_servers),
            }
            for s in load_employees().values()
        ]
    }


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
