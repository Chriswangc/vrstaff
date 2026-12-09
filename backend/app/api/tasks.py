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

import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import UserContext, get_current_user, require_permission
from app.tasks import repo
from app.tasks.approval import SelfApprovalError

# ⭐ 切片 4：迁移期结束 ⇒ **停用闸门机制彻底摘除**（规约切片表：切片 4 = 清理与收尾）。
#   切片 1 的停用闸门（决策 71）曾把任务 / 审批 / 名册 / 办公室显式 503；
#   名册与办公室在切片 2 恢复、任务与审批在切片 3 恢复 ⇒ 清单已空 ⇒
#   闸门只剩一个**永不触发**的路由类 ⇒ 纯负担（每个请求多走一层包装）。
#   ⇒ 路由恢复默认的 `APIRoute`；「闸门不许复活」由守卫钉住
#   （backend/tests/test_migration_gate_retired_guard.py）。
router = APIRouter(prefix="/api", tags=["tasks"])


# ============================================================
# 请求/响应模型
# ============================================================


#: 任务文本字段的长度上限 (字符)。
#:
#: ⭐ 为什么必须限长 (2026-11-19 B-02 派单注入防护):
#:   title / goal / acceptance_criteria 会**原样**进派单 prompt ——
#:   `app/tasks/runner.py` 用 `user_message=task.get("goal") or task.get("title")`
#:   把它们当成本轮用户消息。而派单 prompt 是**整段**塞进上下文的:
#:   一条超长目标能吃光上下文窗口, 也给"用目标文本注入提示词"留了无限长的载体。
#:   ⇒ 入口收敛: 超长直接 422 (不进库、不进图), 而不是截断后悄悄改变语义。
#:
#: ⚠️ 上限是**加法**: 正常任务的标题/目标远低于这些数, 不影响既有调用方。
MAX_TASK_TITLE_CHARS = 200
MAX_TASK_GOAL_CHARS = 4000
MAX_TASK_CRITERIA_CHARS = 4000


class CreateTaskRequest(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=MAX_TASK_TITLE_CHARS,
        description="任务标题",
    )
    goal: str = Field(
        default="",
        max_length=MAX_TASK_GOAL_CHARS,
        description="目标: 做完什么算完成",
    )
    acceptance_criteria: str = Field(
        default="",
        max_length=MAX_TASK_CRITERIA_CHARS,
        description="验收标准(自然语言, 由验收器判定)",
    )
    employee_id: str = Field(description="受理员工 id")
    source: str = Field(default="manual", description="manual | event | schedule")
    parent_task_id: str | None = None
    conversation_id: str | None = None
    #: ⭐ 自定义工作流（可选）—— 给了就进「工作流模式」:
    #:   计划 = 建任务这一刻**冻结**的工作流步骤（跳过初始化器 LLM）。
    workflow_id: str | None = Field(default=None, description="自定义工作流 id（可选）")


class DecideApprovalRequest(BaseModel):
    approve: bool = Field(description="True=批准, False=拒绝")
    note: str = Field(default="", description="决定说明(会进审计)")


# ============================================================
# 任务
# ============================================================


def _attach_display_names(rows: list[dict], *keys: str) -> list[dict]:
    """给一批账本行补上 <key>_name 字段(原始值**保留**)。

    ⚠ 为什么原始值必须保留:
      名字是**给人看的**, id 是**给机器用的**。两者都要在 ——
      名字让读者知道"是谁", id 让审计/排障能定位到那个具体账号。
      界面把 id 放进 tooltip, 响应里两个字段都在。

    ⚠ 解析不出来的行, <key>_name 就是 None —— 前端据此回落到原始值,
      **不显示编出来的名字**(见 app/tasks/display.py 的模块注释)。
    """
    if not rows:
        return rows
    from app.tasks.display import resolve_actor_names

    refs: list[str] = []
    for r in rows:
        for k in keys:
            v = r.get(k)
            if v:
                refs.append(str(v))
    resolved = resolve_actor_names(refs)
    for r in rows:
        for k in keys:
            raw = r.get(k)
            r[f"{k}_name"] = resolved.get(str(raw)) if raw else None
    return rows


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
    workflow_id = (body.workflow_id or "").strip()
    workflow_version: int | None = None
    workflow_snapshot_json = ""
    if workflow_id:
        workflow_id, workflow_version, workflow_snapshot_json = _freeze_workflow(workflow_id)
    task_id = repo.create_task(
        title=body.title,
        goal=body.goal,
        acceptance_criteria=body.acceptance_criteria,
        employee_id=body.employee_id,
        source=body.source,
        created_by=user.id,
        parent_task_id=body.parent_task_id,
        conversation_id=body.conversation_id,
        workflow_id=workflow_id or None,
        workflow_version=workflow_version,
        workflow_snapshot_json=workflow_snapshot_json,
    )
    created = repo.get_task(task_id)
    assert created is not None, "刚建的任务不可能查不到 (除非被并发删除)"
    return created


def _freeze_workflow(workflow_id: str) -> tuple[str, int, str]:
    """工作流 → 建任务时**冻结**的快照（工作流模式的那一半）。

    ⭐ 三道闸（顺序固定）:
      ① **存在且属于当前激活包** ⇒ 否则 404（不泄露"别的包有没有这个 id"）;
      ② **启用中** ⇒ 否则 409（停用的工作流不该再被新任务选中）;
      ③ 步骤**合法** ⇒ 用定义自己的校验口径再确认一次（库里可能被手改坏）。
    ⭐ 冻结后, 工作流之后的编辑/停用/删除都**不影响**这个任务。
    """
    from app.packs.runtime import active_pack_id
    from app.tasks.workflow import defn_from_row, snapshot_of, validate_workflow

    row = repo.get_workflow(workflow_id)
    if row is None or (row.get("pack_id") or "") != active_pack_id():
        raise HTTPException(status_code=404, detail="工作流不存在")
    if not row.get("active"):
        raise HTTPException(status_code=409, detail="工作流已停用, 不能用于新建任务")
    defn = defn_from_row(row)
    checked, problems = validate_workflow(
        {
            "name": defn.name,
            "description": defn.description,
            "default_employee_id": defn.default_employee_id,
            "steps": defn.to_dict()["steps"],
        },
        pack_id=defn.pack_id,
        version=defn.version,
        active=defn.active,
    )
    if checked is None:
        raise HTTPException(
            status_code=422,
            detail={"message": "工作流定义不合法", "problems": problems},
        )
    snapshot = snapshot_of(checked)
    return workflow_id, checked.version, json.dumps(snapshot, ensure_ascii=False)


@router.get("/tasks")
def list_tasks(
    status_filter: str | None = None,
    employee_id: str | None = None,
    limit: int = 50,
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """
    任务列表 (最多 limit 条) + **符合同一条件的总条数**。

    ⭐ 为什么返回对象而不是裸 list (2026-10-30 批次 8-L):
      列表是**一页**, 而前端徽标写的是「任务台 (N)」—— 读者把那 N 读作
      "任务总数"。只有一页的 list 时, 前端只能拿 .length 猜 ⇒ 数据量
      超过 limit 时那个数**永久封顶** (探针实测: 真实 60 条 → 返回 50 条,
      徽标写 50, 而库里其实有 60)。

    ⚠️ total 必须按**与列表完全相同的过滤条件**算 (status / employee_id),
      否则两个数不是同一个集合 —— 那就是"两个口径互相顶替"。
    """
    repo.ensure_schema()
    rows = repo.list_tasks(status=status_filter, employee_id=employee_id, limit=limit)
    total = repo.count_tasks(status=status_filter, employee_id=employee_id)
    # ⭐ 非终态数也由后端算 (2026-10-30 批次 8-L): 员工工作台那句
    #   「共 N 个任务，其中 M 个进行中」把两个数并排, N 与 M 必须同源。
    active_total = repo.count_active_tasks(status=status_filter, employee_id=employee_id)
    return {"tasks": rows, "total": total, "active_total": active_total}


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
    """状态迁移审计(append-only)。

    ⭐ 每行带 actor_name (2026-10-30 批次 8-N): actor 字段是**原始标识**
      ("user:user_xxx" / "system" / "employee:hr"), 直接摆到时间线上
      等于让读者自己认 id。
    """
    repo.ensure_schema()
    events = repo.list_events(task_id)
    # ⭐⭐⭐ 8-X: 任务不存在 ⇒ **404**, 不是 200 + []。
    #   "这个任务不存在" 与 "这个任务还没有任何流转记录" 是**两件事**,
    #   而 200 + [] 会让前端把前者演成后者 —— 界面于是断言了一件假的事
    #   (「暂无流转记录」)。同款病在 8-T 已于「取不到 vs 没有」处修过一次,
    #   这里补的是**端点侧**: 让「不存在」有它自己的状态码。
    #   ⚠️ 只在**空结果**时才多查一次 ⇒ 有数据的正常路径不多付这次查询。
    if not events and repo.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return _attach_display_names(events, "actor")


@router.get("/tasks/{task_id}/actions")
def get_task_actions(
    task_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> list[dict]:
    """动作审计: 执行了什么、风险多高、谁批的、结果是什么。

    暴露它不是为了调试方便, 是为了让"所有副作用都有归属"这条不变量
    在**运行时**可查 —— 不可见的审计等于不存在。

    ⭐ 每行带 approved_by_name (2026-10-30 批次 8-N): 审批人是**谁**,
      不是一串 user_id。
    """
    repo.ensure_schema()
    actions = repo.list_actions(task_id)
    # ⭐⭐⭐ 8-X: 同上 —— 任务不存在 ⇒ 404, 不是 200 + []。
    #   否则前端会把"任务不存在"渲染成"这个任务还没有执行任何动作"。
    if not actions and repo.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return _attach_display_names(actions, "approved_by")


# ============================================================
# 审批
# ============================================================


@router.get("/approvals")
def list_approvals(
    status_filter: str = repo.APPROVAL_PENDING,
    limit: int = 50,
    user: UserContext = Depends(require_permission("action:approve")),
) -> dict:
    """待我批的东西。审批中心的主入口。

    ⭐ 返回 total (2026-10-30 批次 8-L): 审批中心的页签徽标与通知抽屉的
      「待我审批 N」都曾直接用 len(那一页) ⇒ 超过 limit 时封顶在 50,
      而真实待办更多 —— 用户以为只剩 50 个, 剩下的永远不被处理。
      total 按**与列表相同的 status 过滤**算。

    ⭐ 每行带 task_title / requested_by_name / decided_by_name
      (2026-10-30 批次 8-N): 审批人看到的是"谁、为了哪个任务",
      不是三串 id。原始字段仍在响应里(审计与排障要用)。
    """
    repo.ensure_schema()
    rows = repo.list_approvals(status=status_filter, limit=limit)
    total = repo.count_approvals(status=status_filter)
    _attach_display_names(rows, "requested_by", "decided_by")
    return {"approvals": rows, "total": total}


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
            approval_id,
            decided_by=user.id,
            approve=body.approve,
            note=body.note,
            # ⭐ 双口径: 库里的 requested_by 存量两种身份都落过 (username /
            #   user_id), 只传 user.id 时 "同一个人" 字符串不等 → 自审批
            #   被击穿 (2026-10-27 浏览器走查实测: admin 批了自己 10-07 发起
            #   的单子一路绿灯)。用户名全局唯一, 命中任一口径即同一人。
            decider_aliases=(user.username,),
        )
    except SelfApprovalError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    resume_summary: dict = {"resumed": [], "settled": [], "final": None}
    if row.get("status") in (repo.APPROVAL_APPROVED, repo.APPROVAL_REJECTED):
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
    """手动驱动任务执行（harness：规划 → 逐步执行 → 验收 → 收敛）。

    ⭐ 切片 3：执行路径换成 **harness**（`app/tasks/harness_run.py`）——
      初始化器出计划 → 每步在全新上下文里跑工具循环 → 每步一次验收 →
      全部通过才 DONE。旧的单步执行路径随切片 3 删除。

    ⭐ 用 `asyncio.to_thread`：harness 的 LLM 调用是**同步阻塞**的
      ⇒ 直接在事件循环里调会卡住整个服务。

    幂等：终态/等待态任务再调一次只会得到 skipped。
    """
    import asyncio

    from app.tasks.harness_run import run_task as harness_run_task

    repo.ensure_schema()
    try:
        return await asyncio.to_thread(harness_run_task, task_id, actor=f"user:{user.id}")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ============================================================
# 挂载自检
# ============================================================


class TriggerHookRequest(BaseModel):
    """事件触发载荷。

    ⚠️ 文本字段的长度上限与 `CreateTaskRequest` 同源 (2026-11-19 B-02):
      webhook 载荷是**外部系统**给的, 是本项目里最不受控的输入面 ——
      它的 title/goal 会原样进任务, 再原样进派单 prompt。
    """

    employee_id: str = Field(description="要派给哪个员工")
    title: str = Field(min_length=1, max_length=MAX_TASK_TITLE_CHARS)
    goal: str = Field(default="", max_length=MAX_TASK_GOAL_CHARS)
    acceptance_criteria: str = Field(default="", max_length=MAX_TASK_CRITERIA_CHARS)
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
    from app.tasks.harness_patrol import run_due_tasks

    return await run_due_tasks()


# ⭐ response_model=None: 返回类型是 dict | JSONResponse 的联合 ——
#   FastAPI 无法把联合当 response model 建校验字段(直接拒启动);
#   端点自己保证 dict 分支可 JSON 化、202 分支已是合法 Response。
@router.post("/tasks/hooks/{source}", response_model=None)
async def trigger_hook(
    source: str,
    request: Request,
    body: TriggerHookRequest,
    user: UserContext = Depends(require_permission("task:create")),
    x_signature: str | None = Header(default=None, alias="X-Signature"),
) -> dict | JSONResponse:  # 202 分支返回 JSONResponse, 其余返回 dict
    """事件触发(webhook)。规约决策 39：**入口只留一条**。

    ⭐ 口径(决策 39):
      **验签(缺密钥时如实标注未验签) + 事件去重 → 建任务**。
      LLM 二筛与 Trigger 收件箱随切片 3 删除 ⇒ 这里**没有**二筛、没有收件箱,
      任务**当场建好**(响应里带 task_id)。

    ⭐ 去重是这个端点存在的**全部理由**的一半: 上游 webhook 按"至少一次"
      语义重试, 没有 dedup_key 时一次重试就会多发一整轮动作(建工单/发通知)。
      ActionBus 的幂等键只覆盖"同一 task_id 内的同一动作", **救不了跨任务的重复**。

    没给 event_id 时照常建任务(人工/可信上游), 但响应里明确标出"未去重",
    让调用方知道重试会被放大。
    """
    from app.packs.employees import load_employees
    from app.tasks import queue as q
    from app.tasks.webhook import INVALID, verify_signature, webhook_secret

    known_employees = load_employees()
    if body.employee_id not in known_employees:
        raise HTTPException(
            status_code=400,
            detail=f"未注册的员工: {body.employee_id}",
        )

    # ---- 验签(决策 39: 缺密钥 ⇒ 如实标注未验签, 不拒绝) ----
    raw = await request.body()
    sig_status = verify_signature(
        secret=webhook_secret(source), body=raw, signature=x_signature
    )
    if sig_status == INVALID:
        raise HTTPException(status_code=401, detail="签名校验失败")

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
        "signature": sig_status,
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
    from app.packs.employees import load_employees
    from app.tasks import office as office_mod

    specs = load_employees()
    capabilities = _employee_capabilities()
    stats = _employee_task_stats()
    # ⭐ 工作态(精确口径, 8-U): 与办公室**同一个**判据 ⇒ 两处对同一个人
    #   给出同一个答案(此前名册只说 busy/idle, 把"等审批"算成"在忙")。
    work_states, work_states_available = _employee_work_states()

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
                # ⭐⭐ 精确工作态(8-U): running / awaiting_approval / queued /
                #   idle / unknown —— 与办公室页**同一个**判据(office.py)。
                #   ⚠️ 判据不可信时是 unknown(不是 idle): "算不出来"≠"算出来是空闲"。
                "work_state": (
                    work_states.get(s.employee_id, office_mod.WORK_STATE_IDLE)
                    if work_states_available
                    else office_mod.WORK_STATE_UNKNOWN
                ),
                "stats": stats.get(s.employee_id, _empty_employee_stats()),
            }
            for s in ordered
        ]
    }


def _employee_capabilities() -> dict[str, list[dict]]:
    """employee_id → 包里声明给它的领域 server（只读派生, 非真相源）。

    返回 server_id / name / risk 三元组: 前端要展示**人类可读的名称**与
    **风险档**, 裸 id 两者都给不出(名字在包声明里, 风险在传输配置里)。
    ⚠️ 风险档是 **server 级**的(决策 27), 不是工具级, 前端不得自行细分。

    ⭐ 真相源 = **领域包**（规约决策 49/65/80：拓展管理改只读 ⇒
    server 的绑定与风险档都随包走, 不再有一份数据库副本）。
    ⚠️ 绑定口径在 `app/packs/toolbinding.py::allowed_server_ids`
    （唯一定义处）—— 这里**不许**自己再算一遍。
    """
    import logging

    try:
        from app.packs.runtime import get_active_pack
        from app.packs.toolbinding import allowed_server_ids, server_binding

        pack = get_active_pack()
        out: dict[str, list[dict]] = {}
        for emp in pack.employees:
            for sid in allowed_server_ids(pack, emp.id):
                binding = server_binding(pack, sid)
                if binding is None or binding.error:
                    # 配置不成立（脚本缺失/声明不完整）⇒ 不算"这个岗位有的能力"
                    continue
                out.setdefault(emp.id, []).append(
                    {
                        "server_id": sid,
                        "name": binding.name or sid,
                        "risk": binding.risk,
                    }
                )
        return out
    except Exception as exc:  # noqa: BLE001 - 包不可用时名册仍要能出
        logging.getLogger(__name__).warning(
            "[employees] 读取 MCP 绑定失败, 名册能力视图降级为空: %s: %s",
            type(exc).__name__, exc,
        )
        return {}


def _empty_employee_stats() -> dict[str, int]:
    """名册里「这位员工没有任何任务统计」时的**完整**形状。

    ⭐⭐ 必须带 `window_days`(2026-10-30 批次 8-P): 前端按它渲染"N 日完成"。
       少了这个键, 前端要么不显示(那是对的 —— 窗口未知),
       要么回落成写死的 7(那是**第二份真相源**, 8-L 的同族病)。
    ⚠️ 兜底形状与 repo 下发的形状必须**逐字一致** ——
       否则同一个数在两个端点(名册 / 办公室)读到的字段集不同。
    """
    from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

    return {
        "active": 0,
        "done_7d": 0,
        "failed_7d": 0,
        "window_days": EMPLOYEE_STATS_WINDOW_DAYS,
    }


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


def _employee_work_states() -> tuple[dict[str, str], bool]:
    """employee_id → work_state, 以及"这份判据可不可信"。

    ⭐⭐⭐ 2026-10-31 批次 8-U: 名册与办公室必须对"这个人现在在干什么"
       给出**同一个答案**。

       8-U 实测的口径分裂:
         · 名册的 `status`(busy/idle) = "有没有**非终态**任务"
           ⇒ WAITING_APPROVAL 也满足 ⇒ 等审批的人被算成"在忙";
         · 办公室的 `work_state` 把等审批**单列**成一态(不是"在忙")。
       ⇒ 通知抽屉写「N 名员工正在执行任务」、办公室页写「等审批」——
         同一个人, 两处互相打架。

       ⇒ 这里复用办公室**同一个**纯函数(office.py::derive_work_state_from_counts),
         喂**同一个**聚合计数(repo.employee_status_counts) ⇒ 规则只写一处。

    ⚠️ 取不到时一律 **unknown**(不是 idle): "算不出来"与"算出来是空闲"
       必须可区分(与办公室同款纪律)。
    """
    import logging

    from app.tasks import office as office_mod

    try:
        counts = repo.employee_status_counts()
    except Exception as exc:  # noqa: BLE001 - 判据不可信时显式说"未知"
        logging.getLogger(__name__).warning(
            "[employees] 读取非终态任务计数失败, 名册工作态降级为 unknown: %s: %s",
            type(exc).__name__,
            exc,
        )
        return {}, False
    return (
        {emp: office_mod.derive_work_state_from_counts(c)[0] for emp, c in counts.items()},
        True,
    )


def _office_employee_payload(
    spec,
    *,
    active_tasks: list[dict],
    status_counts: dict[str, int],
    last_action: dict | None,
    stats: dict | None,
    capabilities: list[dict],
    stats_available: bool,
) -> dict:
    """把一名员工的办公室视图拼成一个 dict。

    ⚠️ stats_available=False 时 **work_state 一律是 "unknown"**,
       不是按 status_counts 算出来的 —— 因为"算出来的空闲"与"算不出来"
       必须可区分(见 _office_stats 的说明)。

    ⭐⭐ 2026-10-31 批次 8-U: 工作态改由 **status_counts**(聚合计数) 推导,
       不再由 active_tasks(任务行) 推导:
       · 理由一(同源): 名册与办公室讲的是**同一件事**, 必须共用同一个判据
         —— 名册原先用 `active>0`(含等审批), 办公室用 work_state(等审批单列)
         ⇒ 口径分裂 ⇒ 名册说"在忙"、办公室说"等审批"。
       · 理由二(不被封顶): active_tasks 受 limit 限制(概览 200 / 详情 50),
         超过就有人被截掉 ⇒ 他被判成"空闲"; 聚合计数**不受 limit 影响**。
       ⇒ active_tasks 现在只用于 `current_task`(挑"最近在动的那件事")。
    """
    from app.tasks import office as office_mod

    if stats_available:
        work_state, waiting = office_mod.derive_work_state_from_counts(status_counts)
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
        # ⭐ 真值 = 非终态任务**总条数**(聚合计数, 不受 limit 影响)。
        #   此前是 len(active_tasks) —— 被 limit 封顶, 于是抽屉里的
        #   「排队中 · 50 项任务待跑」在数据量超过上限后**永久停在 50**。
        "active_task_count": sum(status_counts.values()),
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

    from app.packs.employees import load_employees
    from app.tasks import office as office_mod

    specs = load_employees()
    capabilities = _employee_capabilities()
    stats_by_emp, stats_available = _office_stats()

    degraded = not stats_available
    active_by_emp: dict[str, list[dict]] = {}
    counts_by_emp: dict[str, dict[str, int]] = {}
    if stats_available:
        try:
            # ⭐ 工作态与计数走**聚合计数**(不受 limit 影响);
            #   任务行只用来挑 current_task。
            counts_by_emp = repo.employee_status_counts()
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
                status_counts=counts_by_emp.get(s.employee_id, {}),
                last_action=last_by_emp.get(s.employee_id),
                stats=stats_by_emp.get(
                    s.employee_id, _empty_employee_stats()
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

    from app.packs.employees import load_employees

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
    status_counts: dict[str, int] = {}
    task_total = 0
    if stats_available:
        try:
            active_tasks = repo.list_active_tasks(employee_id=employee_id, limit=50)
            recent_tasks = repo.list_tasks_by_employee(employee_id, limit=20)
            actions = repo.list_actions_by_employee(employee_id, limit=30)
            # ⭐ 工作态与计数走**聚合计数**(不受 limit 影响; 8-U)
            status_counts = repo.employee_status_counts().get(employee_id, {})
            # ⭐⭐ 任务**总数**(不受 limit 影响) —— 抽屉里那个「任务 (N)」的 N
            #   此前取的是 recent_tasks.length, 而 recent_tasks 只有 20 条 ⇒
            #   标题写「任务 (20)」, 实际这位员工有 137 条 ⇒ 一句关于现实的假话。
            task_total = repo.count_tasks(employee_id=employee_id)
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
        status_counts=status_counts,
        last_action=actions[0] if actions else None,
        stats=stats_by_emp.get(employee_id, _empty_employee_stats())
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
            # ⭐ 任务总数(权威值, 不受 recent_tasks 的 limit=20 影响)
            "task_total": task_total,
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
