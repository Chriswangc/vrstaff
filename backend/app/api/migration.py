"""
=============================================================
模块名: app/api/migration.py
作用: **切片 1 的迁移闸门** —— 被停用的功能显式 503
=============================================================

设计思路
  1. ⭐ 决策 71：「迁移期一刀切」：切片 1 起对话接口**全部**走新内核，
     不做新旧并存 ⇒ 被停用的功能**必须显式 503**，而不是「悄悄 404」
     或「继续用旧逻辑服务」：
       · 悄悄 404 ⇒ 用户以为功能坏了，运维以为是部署问题；
       · 继续服务旧逻辑 ⇒ 切片 1 的「新旧一刀切」名存实亡。

  2. ⭐ 载荷里带**迁移标记**（`error/slice/restore_in`）⇒ 前端据此进
     **迁移态**（明确告诉用户「这个功能正在升级」），而不是弹一个错误框。

  3. ⭐ **停用清单是唯一真相源**（`DISABLED_PATHS`）—— 前端守卫、后端守卫、
     文档都从这一份读 ⇒ 不会出现「文档说停用了、接口还在」。

停用的功能（规约决策 71 列举）与**逐切片的恢复进度**

  | 功能 | 端点前缀 | 状态 |
  |---|---|---|
  | 任务执行 | `/api/tasks` | ✅ **切片 3 已恢复**（harness：初始化器/工作者/验收） |
  | 审批 | `/api/approvals` | ✅ **切片 3 已恢复**（批准⇒重入当前步骤；拒绝⇒CANCELLED） |
  | 名册 | `/api/employees` | ✅ **切片 2 已恢复**（数据源 = 领域包） |
  | 办公室 | `/api/office` | ✅ **切片 2 已恢复**（数据源 = 领域包） |
  | 员工对话 | `/api/chat`（带 `employee_id`） | ✅ **切片 2 已恢复**（身份档 + 转接工具） |
  | 任务身份对话 | `/api/chat`（带 `task_id`） | ✅ **切片 3 已恢复** |

⭐ 切片 3 之后**清单为空** ⇒ 迁移期结束。
  闸门机制本身（路由类 + 503 载荷）**暂留**：前端仍按载荷进迁移态，
  而「迁移期彻底结束 ⇒ 前后端一起摘掉这套机制」属切片 4 的清理范围
  （规约切片表：切片 4 = 清理与收尾）。
  ⇒ 守卫**两头都守**：清单为空（没有东西被停用）**且**已恢复的端点不许再 503。

⚠️ 为什么**不**用「FastAPI 依赖返回一个 Response」当闸门
  （2026-12-06 实测，探针 `scripts/dev/probe_migration_503.py`）：
  FastAPI 0.141 的 `solve_dependencies` **不再**把「依赖返回的 Response」
  当成最终响应 —— 实测依赖跑了、端点也跑了、最终返回 **200**。
  ⇒ 「停用」在依赖式写法下**根本不会发生**，而且是**静默失效**的
  （没有报错，只是功能照常服务）⇒ 比不写更糟。
  ⇒ 改用**自定义路由类**（`SliceDisabledRoute` / `SliceChatIdentityRoute`）：
  闸门长在路由的 handler 包装里，随 router 一起被挂载 ⇒ 任何挂载方式都一致。

⚠️ 为什么**不**把闸门做成 app 级中间件
  测试常用**最小 FastAPI 应用**（只挂需要的 router）⇒ 挂在
  `app.main` 上的中间件在这些测试里**不生效** ⇒ 「停用」在测试里
  看不到、在生产里生效 ⇒ 两套行为。
  ⇒ 闸门必须**长在路由上**。
  ⇒ 「将来新增路由忘了归类」这个洞由**枚举守卫**兜
  （tests/test_slice1_migration_gate.py 遍历全量路由逐条断言 503）：
  守卫比运行时兜底更强 —— 它让 CI 变红，而中间件只是默默放过。

⭐⭐ **停用一个新功能要改两处，不是一处**（2026-12-06 桶 H 实测踩到）：
  `DISABLED_PATHS` **不是**「加个前缀就生效」的开关 —— 闸门长在**路由类**上
  ⇒ 只有**用 `route_class=SliceDisabledRoute` 建的 router** 才会被拦住。
  ⇒ 只往 `DISABLED_PATHS` 里加 `/api/admin`，**什么都不会发生**：
    `admin.py` / `documents.py` 用的是默认 `APIRoute` ⇒ 它们的路由**不带闸门**
    ⇒ 停用**静默失效**（没有报错，功能照常服务）。
  ⇒ 正确做法**两处都要**：
     ① `DISABLED_PATHS` 加前缀（决定「哪些路径该停」）；
     ② 该功能的 router 建的时候 `route_class=SliceDisabledRoute`
        （决定「闸门真的长在它身上」）。
  ⇒ 这也是**枚举守卫**存在的理由：它扫**全量路由**逐条断言 503 ⇒
    「只加了前缀、忘了改路由类」这种半吊子状态会**立刻变红**
    （而不是等到用户发现「功能其实还开着」）。
"""

from __future__ import annotations

import json

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

#: 当前切片号（载荷里的 `slice` 字段）
SLICE = 3

#: 被停用的端点前缀 → 恢复它的切片（**唯一真相源**）
#:
#: ⭐ **切片 3 之后清单为空** —— 名册 / 办公室 / 员工对话（切片 2）与
#:   任务执行 / 审批 / 任务身份对话（切片 3）**全部恢复**。
#:   ⇒ 迁移期结束；闸门机制暂留（前端仍按载荷进迁移态），
#:     彻底摘除属切片 4 的清理范围。
#:
#: ⭐ 清单**留空也要钉住**：将来若再停用某个功能，必须同时
#:   ① 往这里加前缀（决定「哪些路径该停」），
#:   ② 那个 router 用 `route_class=SliceDisabledRoute` 建（决定「闸门真的长在它身上」）
#:   —— 只做 ① 而不做 ② ⇒ 停用**静默失效**（功能照常服务，且不报错）。
DISABLED_PATHS: tuple[tuple[str, str], ...] = ()

#: 载荷的字段顺序（前端与测试都按这个顺序断言 ⇒ 载荷形状稳定）
MIGRATION_BODY_KEYS: tuple[str, ...] = ("error", "slice", "restore_in")


def migration_body(restore_in: str) -> dict:
    """503 的响应体（**唯一**的构造点）。"""
    return {"error": "migrating", "slice": SLICE, "restore_in": restore_in}


def disabled_restore_in(path: str) -> str:
    """这个路径属于被停用的功能吗？返回恢复切片（空串 = 没停用）。

    ⚠️ 用**前缀**匹配（不是精确匹配）⇒ `/api/tasks/queue` 也停用。
    ⚠️ `/api/taskmeta/health`（就绪探针，决策 82）**不在**清单里 ⇒ 不受影响。
    """
    for prefix, restore_in in DISABLED_PATHS:
        if path == prefix or path.startswith(prefix + "/"):
            return restore_in
    return ""


def migration_response(restore_in: str) -> JSONResponse:
    """503 响应（**唯一**的构造点）。

    ⭐ 用 `JSONResponse` 而不是 `HTTPException`：
      `HTTPException` 的 body 是 `{"detail": {...}}` ⇒ 前端要多剥一层，
      而迁移载荷的形状是**对外契约**（前端据此进迁移态）⇒ 必须是扁平的。
    """
    return JSONResponse(status_code=503, content=migration_body(restore_in))


class SliceDisabledRoute(APIRoute):
    """⭐ **路由级**停用闸门：命中停用清单就回 503，端点函数**根本不会被调用**。

    为什么长在路由上（而不是 app 级中间件、也不是 FastAPI 依赖）：
      · app 级中间件 ⇒ 最小测试应用里不生效 ⇒ 测试与生产两套行为；
      · FastAPI 依赖返回 Response ⇒ 0.141 已不支持（实测，见模块头）。
      ⇒ 自定义路由类是唯一「随 router 走、任何挂载方式都一致」的位置。

    ⚠️ **闸门先于鉴权**：被停用的端点一律 503，不再逐条走
    `require_permission(...)` —— 「停用」是**部署事实**，与调用方权限无关；
    且停用期间不该再产生鉴权副作用（用户表查询、失败日志…）。
    ⭐ 这条口径对**所有**停用闸门一致（路径闸门与身份闸门都是先于鉴权）。

    ⚠️ **不接管 `matches`**：FastAPI 0.141 的 `APIRoute.handle` 会用
      「effective route context」重算方法并先抛 405 ⇒ 靠 `matches`
      抢匹配会让**正确的路由**被 405 顶掉（实测：改 `matches` 后
      `GET /api/tasks` 从 503 变成 405）。
      ⇒ 闸门只对**已注册的 (路径, 方法)** 生效；方法不匹配仍是 405
      （那是 HTTP 语义，与停用无关）。
      ⇒ 「有没有漏网的路由」由**枚举守卫**兜（tests/test_slice1_migration_gate.py
      遍历全量路由，逐条断言 503）—— 比运行时兜底更强：它让 CI 变红。
    """

    def get_route_handler(self):  # noqa: ANN201 - FastAPI 的路由钩子
        original_handler = super().get_route_handler()

        async def slice_disabled_handler(request: Request) -> Response:
            restore_in = disabled_restore_in(request.url.path)
            if restore_in:
                return migration_response(restore_in)
            return await original_handler(request)

        return slice_disabled_handler


class SliceChatIdentityRoute(APIRoute):
    """⭐ **请求体身份**闸门：`employee_id` / `task_id` 的对话一律 503。

    ⚠️ 为什么单独一类：对话接口**整体**是活的（普通对话照常服务），
    停用的只是「**带身份**的那几种对话」（员工对话 / 任务身份对话）——
    判据在**请求体**里，不在路径上 ⇒ 路径闸门看不见它。

    ⚠️ 闸门先于鉴权，与路径闸门口径一致（见 `SliceDisabledRoute` 的说明）。
    普通对话（无 `employee_id` / `task_id`）不受影响 ⇒ 鉴权照旧，
    不会把「登录过期」错报成「功能升级中」。
    """

    def get_route_handler(self):  # noqa: ANN201 - FastAPI 的路由钩子
        original_handler = super().get_route_handler()

        async def slice_chat_identity_handler(request: Request) -> Response:
            restore_in = await chat_identity_restore_in(request)
            if restore_in:
                return migration_response(restore_in)
            return await original_handler(request)

        return slice_chat_identity_handler


async def chat_identity_restore_in(request: Request) -> str:
    """这个请求是不是「带身份的对话」？是的话返回恢复切片（空串 = 不是）。

    ⚠️ **读 body 要安全**：解析失败（不是 JSON / 空 body）**不是**停用理由
    ⇒ 一律当作「不是带身份的对话」，交回原处理器去正常报错。
    """
    try:
        raw = await request.body()
    except Exception:  # noqa: BLE001 - 读不到 body 不该把请求打成停用
        return ""
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    if payload.get("employee_id"):
        # ⭐ 切片 2 起**不再停用**：员工身份对话由内核的身份档处理
        #   （`current_employee` + `transfer_to_employee`，规约决策 6/7）。
        return ""
    if payload.get("task_id"):
        # ⭐ 切片 3 起**不再停用**：任务身份对话随任务 harness 一起恢复。
        return ""
    return ""
