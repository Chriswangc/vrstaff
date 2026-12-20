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

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from app.agent.tasks import repo
from app.agent.tasks.approval import SelfApprovalError
from app.api.deps import UserContext, get_current_user, require_permission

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
#:   `app/agent/tasks/runner.py` 用 `user_message=task.get("goal") or task.get("title")`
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
    #: 受理智能体 id（`pack.agents[].id`）。兼容旧调用方的 `employee_id` 命名。
    employee_id: str = Field(default="", description="受理智能体 id")
    agent_id: str = Field(default="", description="受理智能体 id（与 employee_id 同义）")
    source: str = Field(default="manual", description="manual | event | schedule")
    parent_task_id: str | None = None
    conversation_id: str | None = None

    @model_validator(mode="after")
    def _resolve_agent_id(self) -> CreateTaskRequest:
        resolved = (self.employee_id or self.agent_id or "").strip()
        if not resolved:
            raise ValueError("必须提供 agent_id（或兼容字段 employee_id）")
        self.employee_id = resolved
        return self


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
      **不显示编出来的名字**(见 app/agent/tasks/display.py 的模块注释)。
    """
    if not rows:
        return rows
    from app.agent.tasks.display import resolve_actor_names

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
    created = repo.get_task(task_id)
    assert created is not None, "刚建的任务不可能查不到 (除非被并发删除)"
    return created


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
    from app.agent.tasks import queue as q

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
            from app.agent.actions.resume import resume_after_decision

            resume_summary = resume_after_decision(row["task_id"], actor=f"user:{user.id}")
        except Exception as exc:  # noqa: BLE001 - 恢复失败不回滚定案, 但必须可观测
            import logging

            logging.getLogger(__name__).error(
                "[approvals] 审批 %s 定案后恢复失败 task=%s: %s: %s",
                approval_id,
                row.get("task_id"),
                type(exc).__name__,
                exc,
            )
            resume_summary["error"] = f"{type(exc).__name__}: {exc}"

    return {**row, "resume": resume_summary}


@router.post("/tasks/{task_id}/run")
async def run_task(
    task_id: str,
    user: UserContext = Depends(require_permission("action:execute")),
) -> dict:
    """手动驱动任务执行（harness：规划 → 逐步执行 → 验收 → 收敛）。

    ⭐ 切片 3：执行路径换成 **harness**（`app/agent/tasks/harness_run.py`）——
      初始化器出计划 → 每步在全新上下文里跑工具循环 → 每步一次验收 →
      全部通过才 DONE。旧的单步执行路径随切片 3 删除。

    ⭐ 用 `asyncio.to_thread`：harness 的 LLM 调用是**同步阻塞**的
      ⇒ 直接在事件循环里调会卡住整个服务。

    幂等：终态/等待态任务再调一次只会得到 skipped。
    """
    import asyncio

    from app.agent.tasks.harness_run import run_task as harness_run_task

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
    from app.agent.tasks.harness_patrol import run_due_tasks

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
    from app.agent.tasks import queue as q
    from app.agent.tasks.webhook import INVALID, verify_signature, webhook_secret
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    if pack.agent(body.employee_id) is None:
        raise HTTPException(
            status_code=400,
            detail=f"未注册的智能体: {body.employee_id}",
        )

    # ---- 验签(决策 39: 缺密钥 ⇒ 如实标注未验签, 不拒绝) ----
    raw = await request.body()
    sig_status = verify_signature(secret=webhook_secret(source), body=raw, signature=x_signature)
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


@router.get("/agents")
def list_agents(
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """智能体名册（由领域包 `agents:` 派生）+ 能力视图 + 推导态忙闲。

    ⭐ 名册的**身份**来自当前激活包的 `agents:` 声明（静态数据），与动态的
       任务账本分开 —— 空库时也能看到有哪些智能体。
    ⭐ 能力（capabilities）= 该智能体绑定的随包 MCP server（只读派生；真相
       源在 `app/agent/tools/toolbinding.py::allowed_server_ids`，这里不重算）。
    ⭐ 忙闲与统计由任务账本推导（降级为空/空闲，不编造数据）。
    """
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    capabilities = _agent_capabilities(pack)
    stats = _agent_task_stats()
    agents = sorted(pack.agents, key=lambda a: a.id)
    return {
        "agents": [
            {
                "agent_id": a.id,
                "id": a.id,
                "name": a.name,
                "role": a.role,
                "title": a.title,
                "description": a.description,
                "duties": list(a.duties),
                "tools": list(a.tools),
                "can_dispatch": list(a.can_dispatch),
                "max_tool_steps": a.max_tool_steps,
                "capabilities": capabilities.get(a.id, []),
                "mcp_servers": [c["server_id"] for c in capabilities.get(a.id, [])],
                "status": "busy" if stats.get(a.id, {}).get("active", 0) else "idle",
                "stats": stats.get(a.id, _empty_agent_stats()),
            }
            for a in agents
        ],
        "supervisor": pack.supervisor_agent.id if pack.supervisor_agent else "",
    }


def _agent_capabilities(pack) -> dict[str, list[dict]]:
    """agent_id → 包里声明给它的领域 server（只读派生, 非真相源）。

    ⚠️ 绑定口径在 `app/agent/tools/toolbinding.py::allowed_server_ids`
       （唯一定义处）—— 这里不许自己再算一遍。
    """
    import logging

    try:
        from app.agent.tools.toolbinding import allowed_server_ids, server_binding

        out: dict[str, list[dict]] = {}
        for agent in pack.agents:
            for sid in allowed_server_ids(pack, agent.id):
                binding = server_binding(pack, sid)
                if binding is None or binding.error:
                    continue
                # 工具清单的真相源 = `binding.tool_specs`
                # （`toolbinding.tool_specs_for_server` 合并后的产物；
                #   ⚠️ 不再从 transport `config["tools"]` 取 ⇒ config 只装传输参数）。
                specs = getattr(binding, "tool_specs", None) or {}
                out.setdefault(agent.id, []).append(
                    {
                        "server_id": sid,
                        "name": binding.name or sid,
                        "risk": binding.risk,
                        "tools": [
                            {
                                "name": name,
                                "permission": str(spec.get("permission") or ""),
                                "action": str(spec.get("action") or ""),
                            }
                            for name, spec in specs.items()
                        ],
                    }
                )
        return out
    except Exception as exc:  # noqa: BLE001 - 包不可用时名册仍要能出
        logging.getLogger(__name__).warning(
            "[agents] 读取 MCP 绑定失败, 名册能力视图降级为空: %s: %s",
            type(exc).__name__,
            exc,
        )
        return {}


def _empty_agent_stats() -> dict[str, int]:
    """名册里「这位智能体没有任何任务统计」时的完整形状（与 repo 下发一致）。"""
    from app.agent.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

    return {
        "active": 0,
        "done_7d": 0,
        "failed_7d": 0,
        "window_days": EMPLOYEE_STATS_WINDOW_DAYS,
    }


def _agent_task_stats() -> dict[str, dict[str, int]]:
    """agent_id → {active, done_7d, failed_7d}（聚合查询归 repo 职责）。"""
    import logging

    try:
        from app.agent.tasks.repo import employee_task_stats

        return employee_task_stats()
    except Exception as exc:  # noqa: BLE001 - 任务表不可用时名册仍要能出
        logging.getLogger(__name__).warning(
            "[agents] 汇总任务统计失败, 名册忙闲降级为 idle: %s: %s",
            type(exc).__name__,
            exc,
        )
        return {}


@router.get("/tasks/{task_id}/verifications")
def get_task_verifications(
    task_id: str,
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """执行后复核事件（ops.verification_events，按 id 倒序）。

    ⭐ 与动作账本并列的审计面：每个写操作执行后对期望状态与实际状态做确定性
       比对，verdict ∈ ok / mismatch / unverified / skipped。
    """
    repo.ensure_schema()
    task = repo.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    from app.agent.validation.post_check import list_verifications

    rows = list_verifications(task_id=task_id)
    return {"verifications": rows, "total": len(rows)}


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
