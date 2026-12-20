"""
================================================================
守卫: **权限目录 ⇄ rbac 常量** 的同源
================================================================
守什么
------
  `app/rbac.py::_SYSTEM_ROLE_PERMS` 决定**实际生效**的权限;
  `app/modules/admin/router.py::_ensure_tables` 的 `perms` 列表决定**权限矩阵 UI 能勾什么**、
  以及 `role_permissions` 表里能不能落行。

  ⚠️ 两者漂了的后果（**全部不会自己报错**）:
    · 常量里有、目录里没有 ⇒ 自定义角色在界面上**勾不到**那个码 ⇒ 配了也没用;
    · 更硬的一条: 系统角色的 seed 会拿 `perm_id_by_code.get(code)` 去插
      `role_permissions`, 缺码时那行是 `NULL` ⇒ PG 直接拒
      ⇒ **整个 `_ensure_tables` 抛** ⇒ 凡是调它的端点全部 500。

⭐ 这条守卫的由来（2026-12-11，本体模块实施时撞出来的真 bug）:
  `_ensure_tables` 里那道「目录缺码就吭声」的闸写成了 `if pid is None` ——
  `pid` 是**上面权限目录那个 for 的残留变量**（永远非 None）⇒ **闸从来没生效过**。
  本体新增 `ontology:read` / `ontology:manage` 时第一次撞上它,
  症状是 `null value in column "permission_id"`。

探针: `scripts/dev/probe_ontology_red.py`（把目录里的码摘掉 ⇒ 必须红）。
"""

from __future__ import annotations


def _catalog_codes() -> set[str]:
    """跑一次 seed, 然后从库里读出权限目录实际有哪些码。"""
    from app.modules.admin import router as admin_api
    from app.storage import dbx

    admin_api._ensure_tables()
    conn = dbx.connect()
    try:
        rows = conn.execute("SELECT code FROM permissions").fetchall()
    finally:
        conn.close()
    return {row[0] for row in rows}


def _constant_codes() -> set[str]:
    from app.rbac import _SYSTEM_ROLE_PERMS

    codes: set[str] = set()
    for perms in _SYSTEM_ROLE_PERMS.values():
        codes.update(perms)
    return codes


def test_every_system_permission_code_exists_in_the_catalog() -> None:
    """rbac 常量里的**每个**权限码都必须真的在 `permissions` 表里。

    ⚠️ 判据是**行为级**的（真 seed + 真查库）, 不是「两个列表文本相等」——
      文本比较查不出「seed 根本没跑成」这种坏法。
    """
    have = _catalog_codes()
    want = _constant_codes()
    assert want, "rbac 常量算出来是空的 ⇒ 判据扫错了对象（假绿）"
    missing = want - have
    assert not missing, (
        "这些权限码在 rbac 常量里生效、却不在权限目录里 ⇒ 权限矩阵 UI 勾不到, "
        f"且系统角色 seed 会插 NULL: {sorted(missing)}"
    )


def test_seed_does_not_crash_when_a_code_is_missing() -> None:
    """⭐ 反向自检: 目录缺码时 seed 必须**吭声并跳过**, 不许抛。

    这条守的是 `if role_pid is None` 那道闸 —— 它曾经判错变量（`pid`）而**从不生效**。
    这里往常量里塞一个目录里绝不存在的码, 缺码路径必须被走到、不抛、且留下日志。
    """
    from app.modules.admin import router as admin_api
    from app.rbac import _SYSTEM_ROLE_PERMS

    marker = "probe:definitely-not-in-catalog"

    class _Recorder:
        """替掉 structlog logger（它不是 stdlib Handler, 装不上 addHandler）。"""

        def __init__(self) -> None:
            self.errors: list[str] = []

        def error(self, message: str, *args: object, **_kwargs: object) -> None:
            self.errors.append(message % args if args else message)

        def __getattr__(self, _name: str):  # noqa: ANN202 - 其余级别一律吞掉
            return lambda *a, **k: None

    recorder = _Recorder()
    original_perms = set(_SYSTEM_ROLE_PERMS["admin"])
    original_logger = admin_api.logger
    _SYSTEM_ROLE_PERMS["admin"] = original_perms | {marker}
    admin_api.logger = recorder
    try:
        admin_api._ensure_tables()  # ⚠️ 缺码时**不许**抛
    finally:
        admin_api.logger = original_logger
        _SYSTEM_ROLE_PERMS["admin"] = original_perms

    assert any(marker in message for message in recorder.errors), (
        "目录缺码时 seed **没有吭声** ⇒ 那道闸被摘掉了（或又判错了变量）"
    )
