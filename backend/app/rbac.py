"""
================================================================
RBAC 角色 → 权限聚合
对应规约: specs/auth-permissions-spec.md 第 1.3 节
================================================================
设计思路 (2026-10-30 批次 8-M 重构):
1. **两份真相源, 各有各的适用范围** —— 这条必须写在最前面, 因为 8-M
   之前这里是**一份**硬编码字典 + 一张从不参与鉴权的 role_permissions 表:
     · 系统角色 (admin/editor/viewer) → **代码常量** (_SYSTEM_ROLE_PERMS)。
       不可编辑 ⇒ 也就不可能因为"改矩阵"把自己锁在门外。
     · 自定义角色 → **role_permissions 表**。可编辑, 且**改完下一请求即生效**。
   8-M 之前二者都没接上: 自定义角色的 role_id 被原样传进字典查表,
   `.get(name, set())` 恒返回空集 ⇒ 该用户所有受保护端点 403、连 public
   文档都检索不到; 而管理界面里的权限矩阵"存了、显示变了、鉴权不认"
   ⇒ 写了不生效。
2. 多角色取并集 (set union), 自动去重。
3. ⭐ **没有缓存**: 解析 = 一次 DB 读。因此"改矩阵 → 下一请求生效"是
   **结构保证**, 不是靠失效逻辑维护的约定 (失效逻辑漏一处 = 权限悄悄
   不更新, 而且没有任何东西会红)。
4. ⭐ 角色 id → 短名的映射表只有这一份 (SYSTEM_ROLE_ID_TO_NAME);
   deps.py / providers.py / tasks/runner.py 全部从这里取 —— 复制一份就会在
   角色种子改名时静默分叉 (之前 deps.py 与 providers.py 各有一份)。
================================================================
"""

from app.storage import dbx

# 系统角色权限矩阵 (SPEC 1.3 节种子数据 + Slice 6 的数字员工权限位)
_SYSTEM_ROLE_PERMS: dict = {
    "admin": {
        # 文档密级权限全部
        "doc:read:public",
        "doc:read:internal",
        "doc:read:confidential",
        # 文档操作权限全部
        "doc:write",
        "doc:delete:own",
        "doc:delete:any",
        "doc:permission:manage",
        "doc:publish",
        # 用户/角色/团队/审计
        "user:manage",
        "user:read:any",
        "role:manage",
        "team:manage",
        "audit:read",
        # 数字员工任务域 (Slice 6)
        "task:read",
        "task:create",
        "action:approve",
        # 动作执行权: 驱动任务运行器 / 巡检排空队列。与 action:approve
        # 分离 —— 计划 §3 的第四个权限位, 补齐于实施验证(此前只定义了三个)。
        "action:execute",
        # ⭐ 设备运维域（L1 设备台账 / 工单工具与写操作）两档：
        #   equipment:read  = 只读设备/测点/报警/工单查询；
        #   equipment:operate = 检修工单/报警确认/停机复机等写操作（仍受领域闸与审批闸约束）。
        "equipment:read",
        "equipment:operate",
        # ⭐ L2 本体契约的读/写两档（对象/关系/约束/动作/状态/对齐复核）。
        #   本体编辑是**内容维护**，不是审批 ⇒ 与 admin 同口径给 editor。
        "ontology:read",
        "ontology:manage",
    },
    "editor": {
        "doc:read:public",
        "doc:read:internal",
        "doc:write",
        "doc:delete:own",
        "doc:publish",
        # ⚠️ 刻意**不给** action:approve: 审批权与执行权分离是数字员工的
        #   核心安全属性。editor 能发起任务、能执行低风险动作, 但不能批。
        #   只有 admin 能批 —— 即使演示场景只有一个人用, 也要让它在权限层
        #   就**不可能**自批, 而不是靠前端藏按钮。
        "task:read",
        "task:create",
        "action:execute",
        # ⭐ 设备运维域两档（与 admin 同口径；写操作仍受领域闸与审批闸约束，
        #   ⚠️ 刻意**不给** action:approve —— 审批权与执行权分离不变）。
        "equipment:read",
        "equipment:operate",
        # ⭐ 本体两档（与 admin 同口径, 见上面 admin 段的说明）:
        #   本体编辑是**内容维护**不是审批 ⇒ editor 能读也能改。
        "ontology:read",
        "ontology:manage",
    },
    "viewer": {
        "doc:read:public",
        "task:read",
        # ⚠️ 刻意**不给** ontology:read —— 既有守卫
        #   `tests/test_role_permission_effectiveness.py` 把 viewer 权限集**精确钉死**
        #   为 {doc:read:public, task:read}; 本体术语是从业务库 schema 推出来的语义层,
        #   最小权限下不该进只读角色的视野（要放开就改这里 + 同步那条守卫与文档）。
    },
}

# DocCRM 新权限码（A04）：editor 拿 CRM/客户运营/业务智能读写，admin 另拿审批与管理类。
_CRM_RESOURCES = ("lead", "customer", "contact", "activity", "opportunity", "task")
_CRM_EDITOR_PERMS = {
    *(
        f"crm:{resource}:{action}"
        for resource in _CRM_RESOURCES
        for action in ("read", "create", "update", "delete")
    ),
    "crm:customer:pool:read",
    "crm:lead:pool:read",
    *(
        f"crm:{resource}:{action}"
        for resource in ("quote", "contract", "payment")
        for action in ("read", "create", "update", "delete")
    ),
    "crm:intelligence:use",
    *(
        f"ops:{resource}:{action}"
        for resource in ("ticket", "delivery", "success")
        for action in ("read", "create")
    ),
}
_ADMIN_ONLY_NEW_PERMS = {
    "approval:inbox:read",
    "approval:initiated:read",
    "approval:processed:read",
    "approval:quote:decide",
    "approval:contract:decide",
    "graph:read",
    "graph:manage",
    "bi:overview:read",
    "system:audit:read",
}
_SYSTEM_ROLE_PERMS["admin"].update(_CRM_EDITOR_PERMS | _ADMIN_ONLY_NEW_PERMS)
_SYSTEM_ROLE_PERMS["editor"].update(_CRM_EDITOR_PERMS)

#: 系统角色短名集合 (= _SYSTEM_ROLE_PERMS 的键)
SYSTEM_ROLE_NAMES = frozenset(_SYSTEM_ROLE_PERMS.keys())

#: ⭐ 角色 id → RBAC 短名。**全仓唯一一份** —— deps.py / providers.py /
#: tasks/runner.py 都从这里取, 不再各自抄一份。
SYSTEM_ROLE_ID_TO_NAME = {
    "role_admin": "admin",
    "role_editor": "editor",
    "role_viewer": "viewer",
}


def get_user_permissions(user_roles: list[str]) -> set[str]:
    """聚合用户所有角色的权限码, 返回 set (并集).

    ⚠️ **纯函数**: 只认系统角色短名 (admin/editor/viewer), 不查 DB。
    需要识别自定义角色的调用方请用 `resolve_user_permissions`。
    """
    perms: set[str] = set()
    for role in user_roles or []:
        perms.update(_SYSTEM_ROLE_PERMS.get(role, set()))
    return perms


def has_permission(user_roles: list[str], code: str) -> bool:
    """检查用户角色是否包含指定权限码."""
    return code in get_user_permissions(user_roles)


def system_role_permissions(name: str) -> set[str]:
    """系统角色名 → 权限码集合 (未知角色返回空集).

    供管理端**展示**用: 系统角色的生效权限就是这份常量, 界面显示的
    必须等于实际生效的那份, 否则又是一次"界面说一套、后端做一套"。
    """
    return set(_SYSTEM_ROLE_PERMS.get(name, set()))


def _db_role_permissions(role_ref: str) -> set[str] | None:
    """自定义角色 → role_permissions 表里的权限码集合.

    返回 None 表示"这个角色在库里查不到 / 表不可用" —— 调用方据此走兜底。
    ⭐ 系统角色在库里也会被查到 (is_system=TRUE), 此时返回**代码常量**,
    与系统角色的真相源保持一致 (表里的历史行不参与鉴权)。
    """
    try:
        conn = dbx.connect()
    except dbx.DBError:
        # ⭐ 库不可用 ⇒ 走兜底(空权限), 不把请求打成 500。
        return None
    try:
        row = conn.execute(
            "SELECT id, name, is_system FROM roles WHERE id = ? OR name = ?",
            (role_ref, role_ref),
        ).fetchone()
        if row is None:
            return None
        role_id, role_name, is_system = row
        # ⚠️ PG 里 is_system 是 boolean ⇒ 读出来就是 True/False（SQLite 时代是 1/0，
        #   两者在真值判断上等价 ⇒ 语义不变）。
        if is_system:
            return system_role_permissions(role_name)
        rows = conn.execute(
            "SELECT p.code FROM role_permissions rp "
            "JOIN permissions p ON p.id = rp.permission_id "
            "WHERE rp.role_id = ?",
            (role_id,),
        ).fetchall()
        return {r[0] for r in rows}
    except dbx.DBError:
        # ⭐ 表不存在 / 库不可达 ⇒ 同样走兜底, 不抛给请求层。
        return None
    finally:
        conn.close()


def resolve_user_permissions(role_refs: list[str]) -> set[str]:
    """角色引用 → 权限码集合 (DB 感知, 鉴权的**唯一入口**).

    role_refs 里的每一项可以是:
      · 系统角色短名 "admin"/"editor"/"viewer" → 代码常量
      · 系统角色 id "role_admin" 等            → 代码常量 (DB 不可用时的兜底)
      · 自定义角色 id / name                   → role_permissions 表
        (没有任何关联行 ⇒ 空集 —— 管理员没给它任何权限, 就该是空集)

    ⭐ 自定义角色**每次都现查表**, 没有缓存 ⇒ 管理员改完矩阵, 被改用户的
    下一个请求就是新权限, 不需要重新登录, 也不需要谁去记得清缓存。
    """
    perms: set[str] = set()
    for ref in role_refs or []:
        if not ref:
            continue
        # 系统角色短名 / id: 走常量, **不碰 DB** (最常见路径, 零查询)
        if ref in _SYSTEM_ROLE_PERMS:
            perms.update(_SYSTEM_ROLE_PERMS[ref])
            continue
        if ref in SYSTEM_ROLE_ID_TO_NAME:
            perms.update(_SYSTEM_ROLE_PERMS[SYSTEM_ROLE_ID_TO_NAME[ref]])
            continue
        db_perms = _db_role_permissions(ref)
        if db_perms:
            perms.update(db_perms)
    return perms
