# 切片 1 测试分诊 · 桶 H（E2E 层）

> 分诊人：桶 H 执行者　|　日期：2026-12-06　|　作业书：主会话桶 H 作业书
> 范围：`backend/tests_e2e/` 里 **9 条**因「切片 1 停用闸门」而失效的 E2E 守卫
> （`test_e2e_health_auth.py` 认证 2 条 + RBAC 5 条、`test_e2e_migration_gate.py` 子路径 2 条）。
> ⚠️ 本桶**只动** `backend/tests_e2e/`、新增 `backend/scripts/dev/probe_slice1_e2e_red.py`、本记录文件。
> 未动 `backend/app/**`、`backend/tests/**`、`backend/tests/data/**`、`frontend/**`、`docs/baseline/mutation-matrix-freeze.md`。

---

## 一、结论速览

| 处置 | 数量 | 说明 |
|---|---|---|
| **R2 改写（换探针）** | 9 | 被守的不变量**一条不弱化**，只把探针端点换成**仍然活着**的受保护端点 |
| **R3 新增（补口径）** | 4 | ①「停用端点对无 token 是 503 不是 401」②「停用端点对任何角色一律 503」③「每个**真实注册**的停用端点都被停了」（枚举守卫）④「活着的管理端点不许被闸门误伤」 |
| **合计** | 9 改写 + 4 新增 | 两个文件 ⇒ **42 passed**；全量 `tests_e2e` ⇒ **54 passed / 23 xfailed**（xfail 全部是切片 1 停用导致的既有标记，未动） |

**关键判断**：⚠️ 这 9 条**没有一条**是「守卫本身错了」。
RBAC 这套**机制还活着**（`app/rbac.py` 的矩阵 + `require_permission` + `app/api/admin.py` / `app/api/documents.py`
都还在用），只是它**当前唯一被停用的消费者**是任务/审批端点 ⇒ HTTP 层打不到 RBAC 了。
⇒ 处置口径是「**换探针**」，不是「断言 503 就完事」，也不是 `pytest.skip`。
（把 RBAC 用例改成 `skip` 或「断言 503」= 把守卫掏空 —— 那会让"权限层还在不在"从此无人证明。）

---

## 二、根因（实测）

### 2.1 停用闸门先于鉴权 ⇒ 停用端点一律 503

`app/api/migration.py` 的 `SliceDisabledRoute` 是**路由类**级闸门（决策 71），
第 107-110 行写明口径：「**闸门先于鉴权**：被停用的端点一律 503，不再逐条走 `require_permission(...)`
—— 停用是**部署事实**，与调用方权限无关」。

⇒ 原来打在 `/api/employees`（无 token 期望 401）、`/api/tasks`（期望 403/201/200）、
`/api/approvals/...`（期望 403/404）上的断言，实测拿到的是 **503**：

| 请求 | 实测返回码 | 实测 body |
|---|---|---|
| `GET /api/employees`（无 token） | **503** | `{"error":"migrating","slice":1,"restore_in":"slice-2"}` |
| `GET /api/tasks`（无 token） | **503** | `{"error":"migrating","slice":1,"restore_in":"slice-3"}` |
| `POST /api/tasks`（admin token） | **503** | 同上（`restore_in":"slice-3"`） |
| `POST /api/approvals/999999999`（admin token） | **503** | 同上 |
| `GET /api/tasks`（viewer token） | **503** | 同上 |
| `GET /api/tasks`（editor token） | **503** | 同上 |
| `GET /api/tasks`（admin token） | **503** | 同上 |

### 2.2 闸门只对**已注册的 (路径, 方法)** 生效 ⇒ 虚构路径拿不到 503

`migration.py` 第 112-119 行：「**不接管 `matches`**……闸门只对**已注册的 (路径, 方法)** 生效；
方法不匹配仍是 405（那是 HTTP 语义，与停用无关）」。

原用例打的 `/api/{prefix}/some-sub-path` 是**根本没注册**的路径 ⇒ Starlette 在
**路由匹配阶段**就返回 404/405，**根本走不到闸门**。实测（真实进程）：

| 请求 | 实测返回码 | 原因 |
|---|---|---|
| `GET /api/employees/some-sub-path` | **404** | `/api/employees` 只有精确一条路由，没有 `{id}` 子路由 ⇒ 路径未注册 |
| `GET /api/approvals/some-sub-path` | **405** | `/api/approvals/{approval_id}` **只注册了 POST** ⇒ 方法不匹配（HTTP 语义，与停用无关） |
| `GET /api/tasks/some-sub-path` | **503** | 命中 `/api/tasks/{task_id}`（GET 已注册）⇒ 闸门生效 |
| `GET /api/office/some-sub-path` | **503** | 命中 `/api/office/{employee_id}` ⇒ 闸门生效 |
| `POST /api/approvals/some-sub-path` | **503** | 命中 `/api/approvals/{approval_id}`（POST 已注册）⇒ 闸门生效 |

⭐ **这不是闸门的洞**，是**探针选错了路径**。但它值得记录：**「前缀匹配 ⇒ 子路径也停用」这句话
只在「子路径确实注册过」时成立**。原用例把一个**虚构路径**当停用断言 ⇒ 守的是空气。
（记录口径见第四节「发现的缺口」。）

---

## 三、逐条处置（9 条改写 + 4 条新增）

> 每条都标了**实测返回码**（2026-12-06，真实 uvicorn 子进程 + 真实 HTTP，离线假 LLM 档）。
> 「活着的受保护端点」候选：`GET /api/documents`（`Depends(get_current_user)`）、
> `GET /api/admin/users`（`Depends(require_permission("user:manage"))`）、
> `POST /api/documents/upload`（`Depends(require_permission("doc:write"))`）、
> `GET /api/observability/autonomy`（`Depends(require_permission("task:read"))`）、
> `POST /api/admin/users/{id}/reset-password`（`Depends(require_permission("user:manage"))`）。

### 3.1 `test_e2e_health_auth.py::TestAuthFlow`（2 条改写 + 1 条新增）

| 用例 | 原探针 / 实测 | 处置 | 新探针 / 实测 |
|---|---|---|---|
| `test_protected_endpoint_without_token_401` | `GET /api/employees` 无 token → **503**（期望 401） | **R2 换探针**：不变量「未认证 ⇒ 401」没变，只是探针端点被停用了 ⇒ 改打 `GET /api/documents` | `GET /api/documents` 无 token → **401** `{"detail":"Missing authentication token"}` |
| `test_garbage_token_401` | `GET /api/employees` + 垃圾 token → **503**（期望 401） | **R2 换探针**：同上 | `GET /api/documents` + `Bearer not-a-jwt` → **401** `{"detail":"Invalid or expired token"}` |
| `test_permission_protected_endpoint_without_token_401` | （新增） | **R3 新增**：需要权限码的端点，无 token 是 **401** 不是 403（"你是谁我不知道" vs "知道但你没权限"） | `GET /api/admin/users` 无 token → **401** |
| `test_disabled_endpoint_returns_503_not_401` | （新增） | **R3 新增**：钉住决策 71 的口径「**闸门先于鉴权**」⇒「功能升级中」不会被错报成「你没权限/请登录」⇒ 前端能进迁移态 | `GET /api/employees` 无 token → **503** + 完整迁移载荷（`error`/`slice`/`restore_in` 三字段） |

### 3.2 `test_e2e_health_auth.py::TestRbac`（5 条改写 + 2 条新增）

被守的四条不变量**一条不许弱化**：① 权限模型不是一律拒绝；② 缺权限的角色被**权限层**拦住（不是被资源不存在拦）；
③ **权限检查先于资源存在性**；④ viewer 至少有只读权限位。

| 原用例（实测） | 处置 | 新用例 | 实测返回码 |
|---|---|---|---|
| `test_viewer_cannot_create_task`：`POST /api/tasks`（viewer）→ **503**（期望 403） | **R2 换探针**（守 ②） | `test_viewer_cannot_manage_users`：`GET /api/admin/users`（viewer） | **403** `{"detail":"Missing permission: user:manage"}` ⇒ 拦它的是**权限层**（detail 点名缺哪个权限码），不是"资源不存在" |
| `test_editor_can_create_task`：`POST /api/tasks`（editor）→ **503**（期望 201） | **R2 换探针**（守 ①） | `test_permission_model_is_not_blanket_deny`：`GET /api/admin/users`（admin） | **200** `{"users":[...]}` ⇒ 鉴权不是"一律拒绝"也不是"一律放行" |
| `test_editor_cannot_approve`：`POST /api/approvals/999999999`（editor）→ **503**（期望 403） | **R2 换探针**（守 ② + 审批/管理权与执行权分离） | `test_editor_cannot_manage_users`：`GET /api/admin/users`（editor） | **403** `Missing permission: user:manage` ⇒ editor 能建任务/能执行，但**不能**管用户 |
| `test_admin_approve_nonexistent_404`：`POST /api/approvals/999999999`（admin）→ **503**（期望 404） | **R2 换探针**（守 ③） | `test_permission_check_precedes_resource_existence`：`POST /api/admin/users/999999999/reset-password`（editor → **403** / admin → **404**） | editor **403** `Missing permission: user:manage`；admin **404** `{"detail":"User not found"}` ⇒ **同一条不存在的路径、两个角色、两种结局** ⇒ 权限检查**先于**资源存在性（顺序反了 editor 会拿到 404，"越权"会被伪装成"资源没找到"） |
| `test_task_read_requires_permission`：`GET /api/tasks`（viewer）→ **503**（期望 200） | **R2 换探针**（守 ④） | `test_viewer_has_read_only_permission_bit`：`GET /api/observability/autonomy`（viewer） | **200** ⇒ viewer 持 `task:read`，只读权限位对它生效（不是零权限账号） |
| （新增） | **R3 新增** | `test_editor_write_permission_passes_while_viewer_is_blocked`：`POST /api/documents/upload`（`doc:write`） | editor **400** `不支持的文件类型`（**过了权限层**，只是文件类型不合法）；viewer **403** `Missing permission: doc:write`；viewer 不带文件上传也是 **403**（不是 422）⇒ 权限层**先于 body 校验**。⚠️ 特意用**不被支持的文件类型**当探针：权限层放行后才走到文件类型校验 ⇒ 不触发真的摄取流水线（那会起后台线程 + 调模型，与权限断言无关且很慢） |
| （新增） | **R3 新增** | `test_role_permission_matrix_is_visible_over_http`：`GET /api/auth/me` 三角色并排 | viewer `["doc:read:public","task:read"]`（无 `task:create`/`user:manage`）；editor 含 `task:create`/`action:execute`、**无** `action:approve`（审批权与执行权分离）；admin 含 `action:approve`/`user:manage` ⇒ 运行时生效的权限与 `app/rbac.py` 的常量矩阵**对账** |

### 3.3 `test_e2e_migration_gate.py`（2 条改写 + 2 条新增）

| 原用例（实测） | 处置 | 新用例 | 实测返回码 |
|---|---|---|---|
| `test_sub_path_is_also_503[/api/approvals]`：`GET /api/approvals/some-sub-path` → **405**（期望 503） | **R2 改写**：探针路径**没注册** ⇒ 路由匹配阶段就 405 ⇒ 走不到闸门（HTTP 语义，与停用无关） | `test_registered_sub_path_is_also_503`：改打**确实注册过**的子路径 | `GET /api/tasks/queue` / `/api/tasks/t-1` / `/api/tasks/t-1/events` / `/api/tasks/t-1/actions` / `GET /api/office/it_support` / `POST /api/tasks/t-1/run` / `POST /api/tasks/hooks/scan` / `POST /api/tasks/hooks/it_ticket` / `POST /api/approvals/999999999` ⇒ 全部 **503** + 完整迁移载荷 |
| `test_sub_path_is_also_503[/api/employees]`：`GET /api/employees/some-sub-path` → **404**（期望 503） | **R2 改写**：同上（`/api/employees` 没有 `{id}` 子路由 ⇒ 路径未注册 ⇒ 404） | 同上（并由下面的**枚举守卫**全覆盖） | 同上 |
| （新增） | **R3 新增**（任务书指定） | `test_every_registered_disabled_route_returns_503`：**枚举**停用前缀下**每一条已注册路由** | 枚举源是**被测进程自己的 OpenAPI schema**（`GET /openapi.json`，实测 200），不是测试进程 import 路由表（E2E 的规矩是「测试进程与被测进程零共享状态」）⇒ 逐条打过去才是真的在问"这个部署里注册了什么"。实测枚举到 **≥12 条**（`/api/tasks` GET+POST、`/api/tasks/queue`、`/api/tasks/{task_id}`、`/api/tasks/{task_id}/events`、`/api/tasks/{task_id}/actions`、`/api/tasks/{task_id}/run` POST、`/api/tasks/hooks/scan` POST、`/api/tasks/hooks/{source}` POST、`/api/approvals` GET、`/api/approvals/{approval_id}` POST、`/api/employees` GET、`/api/office` GET、`/api/office/{employee_id}` GET）⇒ 逐条 **503** + 迁移载荷。⚠️ 先断言「枚举到了东西」（`>= 12`）⇒ 否则循环空转、守卫**假绿** |
| （新增） | **R3 新增**（任务书指定） | `test_admin_gets_503_not_403` / `test_non_admin_roles_also_get_503` | 停用端点对 **admin / editor / viewer** 一律 **503** ⇒ 决策 71 的直接后果（「停用」是部署事实，与调用方权限无关） |
| （新增） | **R3 新增** | `test_admin_users_is_not_503` | `GET /api/admin/users`（admin）**≠ 503** ⇒ 闸门不许把**活着的** RBAC 消费者一起关掉（迁移期一刀切 ≠ 全站一刀切） |

---

## 四、发现的缺口 / 值得记录的点（我判断为「不是洞，但值得记录」）

1. ⭐ **「前缀匹配 ⇒ 子路径也停用」只在「子路径确实注册过」时成立。**
   闸门长在**路由类**上 ⇒ Starlette 的**路由匹配**先于 handler 执行 ⇒
   - 路径**没注册** ⇒ **404**（`/api/employees/some-sub-path`）
   - 路径注册了但**方法没注册** ⇒ **405**（`GET /api/approvals/some-sub-path`）
   - (路径, 方法) 都注册了 ⇒ **503**（闸门生效）

   ⇒ **这不是漏洞**：404/405 的路径本来就没有任何功能在提供，不存在"绕过闸门拿到数据"的可能。
   ⇒ 但**任何拿"虚构路径"当停用断言的守卫都是假守卫**（它守的是空气）⇒
   本桶已把它换成「枚举真实注册路由逐条断言 503」，这条才是真守卫。
   ⇒ 📌 建议：`app/api/migration.py` 第 112-119 行的注释可以考虑补一句
   「未注册的路径是 404/405，不是 503 —— 那是 HTTP 语义」，让下一个读代码的人不再困惑。
   （**未改**：`app/**` 不在本桶可动范围。）

2. ⭐ **`DISABLED_PATHS` 不是"加个前缀就能停用"的开关 —— 它只对**已经挂上闸门路由类**的 router 生效。**
   （本轮**实测**发现，见第五节末尾的变异 #14/#15。）
   闸门长在 `SliceDisabledRoute`（路由类）上 ⇒
   `app/api/admin.py` 与 `app/api/documents.py` 用的是**默认** `APIRoute`
   ⇒ **把 `/api/admin` 或 `/api/documents` 加进 `DISABLED_PATHS` 是完全无效的**
   （那两组端点仍然照常服务，**无任何症状** —— 最坏的一类失效：以为停了，其实没停）。
   ⇒ 真正的「停用一个新功能」必须**两件事一起做**：① 前缀进 `DISABLED_PATHS`
   ② 那个功能的 router 改成 `route_class=SliceDisabledRoute`。
   ⇒ 建议把这条写进 `app/api/migration.py` 的模块头（**未改**：`app/**` 不在本桶可动范围）。
   （进程内守卫 `tests/test_slice1_migration_gate.py::test_no_other_router_registers_disabled_prefixes`
   从另一个角度守了同一件事：停用前缀下**不许有第二个 router** 的路由。）

3. ⭐ **`GET /api/employees` 在停用期是 503 ⇒ 前端名册入口会拿到"迁移中"而不是"名册为空"。**
   这是决策 71 的**预期**行为（前端据此进迁移态），不是缺口。记录在此以免将来被误报成 bug。

4. **RBAC 的「当前唯一被停用的消费者是任务/审批端点」** ——
   `app/rbac.py` 的矩阵 + `require_permission` + `app/api/admin.py` + `app/api/documents.py` 都还活着，
   所以 RBAC 机制本身**不需要**重写，只需要**换探针**。已按此处置。

5. ⚠️ **`backend/tests_e2e/conftest.py` 有 3 条既有 ruff 红**（`I001` + 2 × `F401`：
   `fake_admin_pwd` / `fake_jwt_secret` 导入了却没用 —— 文件自己拼 `uuid4()`）。
   交付标准是 `ruff check tests_e2e` ⇒ **All checks passed** ⇒ 已修：
   改为**真的用**这两个 helper 生成会话期凭据（`_test_credentials.py` 本来就是"env 优先 + 一次性 UUID 兜底"的
   唯一口径，文件里也写着"一律从 env 读"）⇒ 既消掉红，也让两个导出不再是"导了不用"的死符号。
   ⚠️ 副作用（已实测）：admin 种子密码的**字面前缀**从 `E2e-` 变成 `e2e-`（helper 的兜底格式），
   **长度与字符集不变**（36 字符，≥ 密码下限 6）⇒ 现有用例（`admin_password` fixture）不受影响。

---

## 五、自证红探针（每条守卫都必须能证明自己会红）

脚本：`backend/scripts/dev/probe_slice1_e2e_red.py`（**新增**）
运行：`python backend/scripts/dev/probe_slice1_e2e_red.py`（支持 `--only 0,1,2` 单条复测）

⚠️ **只提供隔离副本模式**：把 `backend/` + 仓库根 `packs/` + 根 `pyproject.toml` 复制到临时目录，
在**副本**里变异 ⇒ **工作树一个字节都不动** ⇒ 不与并行跑的 pytest 互相干扰
（E2E 与进程内测试不同：它会起真实后端子进程、改产品代码 ⇒ 就地模式危险）。

| # | 变异点（产品文件） | 期望红因 | 实测打红的守卫 | 实测 |
|---|---|---|---|---|
| 0 | `app/api/deps.py`：缺 token 的 401 → 403 | 未认证不再 401 | `TestAuthFlow::test_protected_endpoint_without_token_401` | ✅ 1 failed（实测 403） |
| 1 | `app/api/deps.py`：坏 token 的 401 → 403 | 坏 token 不再 401 | `TestAuthFlow::test_garbage_token_401` | ✅ 1 failed（实测 403） |
| 2 | `app/api/migration.py`：`if restore_in:` → `if False:` | 停用闸门完全失效 ⇒ 停用端点不再 503 | `TestAuthFlow::test_disabled_endpoint_returns_503_not_401` | ✅ 1 failed（实测 401 —— 闸门没了就落到鉴权） |
| 3 | `app/api/deps.py`：`if not user.has_permission(code):` → `if True:` | 权限层变"一律拒绝" | `TestRbac::test_permission_model_is_not_blanket_deny` | ✅ 1 failed（实测 403） |
| 4 | `app/api/deps.py`：`if not user.has_permission(code):` → `if False:` | 权限层变"一律放行" | `TestRbac::test_viewer_cannot_manage_users` | ✅ 1 failed（实测 200） |
| 5 | `app/rbac.py`：viewer 加 `user:manage` | 缺权限的角色不再被拦 | `TestRbac::test_viewer_cannot_manage_users` | ✅ 1 failed（实测 200） |
| 6 | `app/rbac.py`：editor 加 `user:manage` | 审批/管理权与执行权不再分离 | `TestRbac::test_editor_cannot_manage_users` | ✅ 1 failed（实测 200） |
| 7 | `app/api/deps.py`：`require_permission` 的 403 → 404 | 越权被伪装成"资源不存在" | `TestRbac::test_permission_check_precedes_resource_existence` | ✅ 1 failed（实测 404） |
| 8 | `app/rbac.py`：viewer 加 `doc:write` | 写权限位不再只给 editor/admin | `TestRbac::test_editor_write_permission_passes_while_viewer_is_blocked` | ✅ 1 failed（实测 400 —— viewer 过了权限层） |
| 9 | `app/rbac.py`：viewer 去掉 `task:read` | 只读权限位被摘掉 | `TestRbac::test_viewer_has_read_only_permission_bit` | ✅ 1 failed（实测 403） |
| 10 | `app/api/auth.py`：`permissions=sorted(user.permissions)` → `[]` | 矩阵对账无从谈起 | `TestRbac::test_role_permission_matrix_is_visible_over_http` | ✅ 1 failed（`assert 'task:read' in set()`） |
| 11 | `app/api/migration.py`：前缀匹配 → 精确匹配 | 子路径漏网 | `TestDisabledPathsReturn503::test_registered_sub_path_is_also_503` | ✅ 9 failed（9 条参数化全红） |
| 12 | `app/api/migration.py`：`if restore_in:` → `if False:` | 闸门完全失效 ⇒ 枚举守卫失守 | `TestEveryRegisteredDisabledRouteIs503::test_every_registered_disabled_route_returns_503` | ✅ 1 failed（实测 200） |
| 13 | `app/api/migration.py`：闸门改成「有 Authorization 头就不拦」 | 闸门改成"先鉴权后停用" ⇒ admin 拿到真实端点 | `TestDisabledPathsIgnoreRole::test_admin_gets_503_not_403` | ✅ 4 failed |
| 14 | `app/api/migration.py` + `app/api/admin.py`：停用清单加 `/api/admin` **且** admin router 挂上闸门路由类 | 闸门越界 ⇒ 活着的管理端点被误伤 | `TestLivePathsKeepWorking::test_admin_users_is_not_503` | ✅ 1 failed（实测 503） |
| 15 | `app/api/migration.py` + `app/api/documents.py`：停用清单加 `/api/documents` **且** documents router 挂上闸门路由类 | 闸门越界 ⇒ 活着的文档端点被误伤 | `TestLivePathsKeepWorking::test_documents_is_not_503` | ✅ 1 failed（实测 503） |
| 16 | `app/api/migration.py`：载荷改成嵌套 `{"detail": {...}}` | 前端要多剥一层 | `TestDisabledPathsReturn503::test_path_is_503_with_migration_payload` | ✅ 4 failed |
| 17 | `app/api/migration.py`：identity 判据 `if payload.get("employee_id"):` → `if True:` | 普通对话被误伤 | `TestLivePathsKeepWorking::test_plain_chat_is_not_503` | ✅ 1 failed（实测 503） |
| 18 | `app/api/migration.py`：identity 判据 `if payload.get("employee_id"):` → `if False:` | 员工对话不再被停用 | `TestIdentityChatGate::test_employee_chat_is_503` | ✅ 1 failed（实测 200） |
| 19 | `app/api/migration.py`：identity 判据 `if payload.get("task_id"):` → `if False:` | 任务身份对话不再被停用 | `TestIdentityChatGate::test_task_chat_is_503` | ✅ 1 failed（实测 404） |

⚠️ 变异全部用 **bytes 读写**（`read_bytes`/`write_bytes`）⇒ Windows 下不会把 `\n` 翻译成 `\r\n` 污染 diff。
⚠️ 变异按**字节精确替换**，还原后逐字节一致 ⇒ 工作树零污染（已用 `git status --porcelain` 核对
被变异的 6 个产品文件 `app/api/{migration,deps,admin,documents,auth}.py` + `app/rbac.py`：**无任何改动**）。

⭐ **首轮 19 处里有 3 处没打红 —— 这正是"守卫必须能红"的价值**（都已在第二轮修好）：
1. **#5「viewer 被授予 user:manage」打错了守卫**（原挂到 `test_editor_cannot_manage_users`）⇒
   改挂到 `test_viewer_cannot_manage_users`（同一处变异，观众角色被提权正是它该抓的）。
2. **#7「权限层一律放行」与 #4 撞了同一条守卫** ⇒ 换成一条**更贴"权限检查先于资源存在性"**的变异：
   把 `require_permission` 的 403 改成 404（越权被伪装成"资源不存在"）⇒ 精确打红那条守卫。
3. **#14/#15「停用清单加 `/api/admin` / `/api/documents`」打不动** ⇒ ⭐ **实测发现的事实**：
   闸门长在**路由类**（`SliceDisabledRoute`）上 ⇒ 只对**挂了那个路由类的 router** 生效。
   `app/api/admin.py` 与 `app/api/documents.py` 用的是**默认** `APIRoute` ⇒
   **光把前缀加进 `DISABLED_PATHS` 是完全无效的**（那两条端点仍然照常服务）。
   ⇒ 真实的「闸门越界」场景必须**两个文件同时改**（清单 + 让那个 router 挂上闸门路由类）⇒
   探针改成支持**跨文件变异**（#14/#15 各改两个文件）⇒ 立刻打红。
   ⭐ 这条实测本身就是一个**有价值的发现**：`DISABLED_PATHS` 不是一个"加前缀就能停用"的开关，
   它只对**已经挂上闸门路由类**的 router 生效 —— 将来有人以为"加个前缀就行"，会得到一个
   **静默无效**的停用（端点照常服务，无任何症状）。建议记进 `app/api/migration.py` 的模块头
   （**未改**：`app/**` 不在本桶可动范围）。

---

## 六、验收自测

| 项 | 结果 |
|---|---|
| 本桶两个文件 | `pytest tests_e2e/test_e2e_health_auth.py tests_e2e/test_e2e_migration_gate.py -m e2e --offline-llm -q --no-header -p no:cacheprovider` ⇒ **42 passed**（约 49s） |
| 全量 `tests_e2e` | `pytest tests_e2e -m e2e --offline-llm -q --no-header -p no:cacheprovider` ⇒ **54 passed / 23 xfailed / 0 failed**（约 129s）。23 条 xfail **全部**是切片 1 停用导致的既有标记（`test_e2e_approval_loop` / `test_e2e_chat_sse` / `test_e2e_employees` / `test_e2e_queue_scan` / `test_e2e_task_lifecycle`）⇒ **本桶未动任何 xfail** |
| ruff | `ruff check tests_e2e` ⇒ **All checks passed**；`ruff check scripts/dev/probe_slice1_e2e_red.py` ⇒ **All checks passed** |
| 变异自证 | `probe_slice1_e2e_red.py` ⇒ **20 处变异全部实测打红**（脚本末行 `✅ 20 条桶 H E2E 迁移守卫全部成功变红过一次`，退出码 0）。⚠️ **首轮 19 处里 3 处没打红**（1 处挂错守卫 + 2 处变异打不动）⇒ 已修（详见第五节末尾）⇒ **第 2 轮 20 处全红** |
| 工作树污染 | 探针只在**隔离副本**里变异 ⇒ **工作树一个字节都没动**（`git status --porcelain` 核对被变异的 6 个产品文件 `app/api/{migration,deps,admin,documents,auth}.py` + `app/rbac.py`：**无任何改动**） |
| 与其它桶的关系 | 本桶**未动** `backend/tests/**`、`backend/app/**`、`backend/tests/data/**`、前端、`docs/baseline/mutation-matrix-freeze.md` |

---

## 七、切片 2/3 恢复时要回滚的东西

| 项 | 恢复时怎么办 |
|---|---|
| `tests_e2e/test_e2e_health_auth.py::TestRbac` 的活端点探针 | **不必回滚** —— 它们守的是 RBAC 机制本身，与任务/审批是否停用无关 ⇒ 切片 3 恢复后它们继续有效（且仍然有效：那些端点仍受 `user:manage` / `doc:write` / `task:read` 保护） |
| `tests_e2e/test_e2e_health_auth.py::TestAuthFlow` 的 `/api/documents` 探针 | **不必回滚** —— `/api/documents` 切片 1/2/3 都不停用 |
| `tests_e2e/test_e2e_migration_gate.py::TestDisabledPathsReturn503::test_registered_sub_path_is_also_503` 与 `TestEveryRegisteredDisabledRouteIs503` | **切片 2/3 恢复时整块删除或改写**（那时这些端点该是 200/201，不是 503）⇒ 与其它桶"停用期 xfail"的处置一致 |
| `tests_e2e/test_e2e_migration_gate.py::TestDisabledPathsIgnoreRole` | 同上（切片 2/3 恢复时删除） |
| `tests_e2e/test_e2e_health_auth.py::TestAuthFlow::test_disabled_endpoint_returns_503_not_401` | 切片 2 名册恢复时改指别的停用端点（或删除） |
