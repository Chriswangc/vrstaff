"""
================================================================
test_extension_readonly_pack_guard.py — 拓展管理**只读 + 包驱动**的守卫
================================================================

切片 2 · 2d（规约决策 49 / 65 / 80）落地后的**承重守卫**。
这份文件守的是「**假开关**」那一类缺陷 —— 它们**不会报错**，只会让
「拓展页是只读的」「server 的真相在包里」变成一句空话：

  ① 写接口**挂回来了**（新建 / 修改 / 删除）⇒ 页面看着能配，配了没用
     （改的是页面上的一份假状态，真实通路读的是包）。
  ② **数据库里又出现第二份 server 定义** ⇒ 两份真相源，迟早漂。
  ③ **启动期又播种** server ⇒ 库里有了包之外的东西 ⇒ 列表不再是包驱动。
  ④ 列表里出现**包里没有**的 server（或反之）⇒ 清单与包不一致。
  ⑤ **风险档出现第二份**（界面上显示一份、ActionBus 读另一份）⇒
     写操作可能被当成只读放行。
  ⑥ **绑定岗位不是包里的声明** ⇒ 用户看到的绑定与实际能调用的不是一回事。
  ⑦ 前端**又出现写入口** ⇒ 后端接口没了、页面还在 ⇒ 点一下就报错。

⚠️ 这些判据都落在**外部行为**上（路由表 / 库里的表 / 返回的行 /
  前端源码），不是实现细节 —— 实现怎么改都行，**行为**不许漂。
================================================================
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


# ============================================================
# 1. 写接口下线（决策 80）
# ============================================================


def test_only_list_and_probe_routes_exist():
    """⭐ 拓展路由**只**允许「列表 + 探活」两个读面 + 一个探活动作。

    ⚠️ 判据落在**路由表**（不是函数是否还存在）：留着函数但没挂路由 =
      用户调不到，但代码里还留着一份"看起来能用"的实现；
      反过来挂回路由 = 用户点了没反应或报错。
    """
    from app.modules.extensions.router import router

    actual: set[tuple[str, str]] = set()
    for route in router.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/extensions"):
            continue
        for method in getattr(route, "methods", set()) or set():
            actual.add((path, method))

    expected = {
        ("/api/extensions", "GET"),
        ("/api/extensions/status", "GET"),
        ("/api/extensions/{server_id}/test", "POST"),
    }
    assert actual == expected, (
        f"拓展路由与「只保留列表与探活」不符:\n  多出来: {sorted(actual - expected)}\n"
        f"  少了: {sorted(expected - actual)}"
    )


# ============================================================
# 2. 没有第二份 server 定义
# ============================================================


def test_product_code_never_writes_the_extensions_table():
    """⭐ 产品代码里**不许**再出现 `extensions` 表的读写。

    ⚠️ 为什么重要：server 的真相在**包里**（只读）⇒ 库里一旦又有了
      一份定义（seed / upsert / 改配置），就会出现**两份真相** ⇒
      界面显示的和实际跑的不是同一个 server，而且没人会发现。
    """
    offenders: list[str] = []
    pattern = re.compile(
        r"(FROM\s+extensions\b|INTO\s+extensions\b|UPDATE\s+extensions\b"
        r"|CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?extensions\b)",
        re.IGNORECASE,
    )
    for path in sorted(APP_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        for i, line in enumerate(_read(path).splitlines(), 1):
            if pattern.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{i}: {line.strip()}")
    assert not offenders, (
        "产品代码里又出现了 extensions 表的读写 —— server 的真相必须只在包里:\n  "
        + "\n  ".join(offenders)
    )


def test_startup_does_not_seed_any_server():
    """⭐ 启动期**不许**再播种 server（决策 80：删除数据库种子）。

    ⚠️ 判据落在**启动路径**（`app/main.py` 的 lifespan）：播种一旦回来，
      库里就有了包之外的东西 ⇒ 列表不再是"包里声明的那些"。
    """
    src = _read(APP_DIR / "main.py")
    for token in (
        "ensure_builtin_mcp_servers",
        "BUILTIN_MCP_SERVERS",
        "INSERT OR IGNORE INTO extensions",
    ):
        assert token not in src, (
            f"app/main.py 里又出现了 {token} —— 启动期不许播种 server"
        )


# ============================================================
# 3. 列表 = 包驱动
# ============================================================


def test_every_row_comes_from_the_pack():
    """⭐ 列表里的每一行都必须是**包里声明的** server（不多不少）。"""
    from app.modules.extensions.router import pack_server_rows
    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import server_configs

    pack = get_active_pack()
    declared = {b.server_id for b in server_configs(pack)}
    rows = pack_server_rows()
    listed = {r["id"] for r in rows}
    assert listed == declared, (
        f"列表与包的声明不一致:\n  列表多出: {sorted(listed - declared)}\n"
        f"  列表少了: {sorted(declared - listed)}"
    )


def test_risk_has_exactly_one_source():
    """⭐ 风险档**只有一份**：列表行 / 绑定信息 / 传输配置，三处必须一致。

    ⚠️ 决策 27：ActionBus 读的是 `config["risk"]` ⇒ 界面显示的若是另一份，
      用户会以为"这个只读"而它其实会写业务数据。
    """
    from app.modules.extensions.router import pack_server_rows
    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import server_configs

    pack = get_active_pack()
    bindings = {b.server_id: b for b in server_configs(pack)}
    for row in pack_server_rows():
        binding = bindings[row["id"]]
        assert row["risk"] == binding.risk, (
            f"{row['id']}: 列表的风险档与绑定信息漂了: {row['risk']} != {binding.risk}"
        )
        assert str(row["risk"]) == str(binding.config.get("risk") or row["risk"]), (
            f"{row['id']}: 列表的风险档与传输配置里的那一份漂了"
        )


def test_bound_roles_come_from_the_pack_declaration():
    """⭐ 「绑定岗位」= 包里 `employees[].tools` 的声明（决策 44）。"""
    from app.modules.extensions.router import pack_server_rows
    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import bound_roles

    pack = get_active_pack()
    expected = bound_roles(pack)
    for row in pack_server_rows():
        assert row["bound_roles"] == expected.get(row["id"], []), (
            f"{row['id']}: 绑定岗位与包的声明不一致: {row['bound_roles']}"
        )


def test_bound_roles_are_real_employees():
    """⭐ 绑定的岗位 id 必须是**包里真实存在**的岗位。"""
    from app.modules.extensions.router import pack_server_rows
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    # ⭐ S4：名册属性从 employee_ids 改为 agent_ids
    known = set(pack.agent_ids)
    for row in pack_server_rows():
        for role in row["bound_roles"]:
            assert role in known, (
                f"{row['id']}: 绑定了包里不存在的岗位 {role}（已知岗位: {sorted(known)}）"
            )


# ============================================================
# 4. 前端：只读清单（决策 65）
# ============================================================


def test_frontend_api_has_no_write_calls():
    """⭐ 前端 API 层**不许**有写扩展的调用（写接口已下线）。"""
    src = _read(FRONTEND_SRC / "api" / "extensions.ts")
    for token in ("createExtension", "updateExtension", "deleteExtension"):
        assert token not in src, (
            f"frontend/src/api/extensions.ts 里还有 {token} —— 写接口已下线"
        )


def test_frontend_page_has_no_write_entry_points():
    """⭐ 页面上**不许**有「添加 / 编辑 / 删除」入口。

    ⚠️ 判据落在**按钮文案**上：留着一个「添加」按钮而后端接口没了 ⇒
      用户点一下就报错；留着「编辑」更糟 —— 它让人以为这里能改绑定。
    """
    src = _read(FRONTEND_SRC / "components" / "ExtensionManager.tsx")
    for token in ("添加扩展源", "添加拓展", "编辑扩展源", "删除扩展源"):
        assert token not in src, f"拓展页还有写入口: {token}"
    assert "openCreate" not in src, "拓展页还留着创建入口（openCreate）"
    assert "handleDelete" not in src, "拓展页还留着删除入口（handleDelete）"


def test_frontend_status_vocabulary_has_no_inactive():
    """⭐ 前端状态词汇表**不许**有 `inactive`（没有启停开关能产生它）。"""
    src = _read(FRONTEND_SRC / "api" / "extensions.ts")
    assert not re.search(r"inactive\s*:", src), "前端状态词汇表里还有 inactive"
