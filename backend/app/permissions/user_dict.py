"""
================================================================
permissions 模块的 user dict 投影
对应规约: specs/auth-permissions-spec.md 第 2.2 / 4.6 节
================================================================
设计思路 (2026-10-30 批次 8-M):
本模块存在的唯一理由是**一个歧义**:

    `UserContext.permissions` 的默认值是**空集**, 而"空集"在这里有两义:
      (a) 这个用户真的一个权限都没有;
      (b) 这个对象压根没经过鉴权入口 —— 直接 new 出来的 UserContext、
          测试替身、后台任务拼出来的 dict, 都是 (b)。

    两种都传成"显式空集" ⇒ (b) 会被当成 (a)
    ⇒ **连 public 文档都看不到** (实测: 8-M 第一版就是这么红的,
      大盘「文档总数」直接变成 0)。

⭐ 判据只能是**键在不在**:
    · 键在   ⇒ 用它 (哪怕是空集 —— 那就是"确实没有权限");
    · 键不在 ⇒ 按 roles 现解析 (app.rbac.resolve_user_permissions)。

⚠️ 为什么不能"解析一次缓存起来"这种更聪明的做法:
    解析结果**可能合法地为空** (自定义角色一个权限都没配),
    那时"空"就是最终答案, 不能回头再解析一遍。
    ⇒ "空"与"没给"必须用**两种不同的表示**, 而不是同一个值。
"""

from typing import Any


def user_dict_for_permissions(user: Any) -> dict[str, Any]:
    """把 UserContext(或任何 user-like 对象)投影成 permissions 模块要的 user dict.

    ⭐ "permissions" 键**只在真的有权限集时才带上** —— 见模块头关于
      "空集 vs 没给"的说明。
    """
    out: dict[str, Any] = {
        "id": getattr(user, "id", None),
        "roles": list(getattr(user, "roles", []) or []),
        "team_id": getattr(user, "team_id", None),
    }
    perms = getattr(user, "permissions", None)
    if perms:
        out["permissions"] = set(perms)
    return out
