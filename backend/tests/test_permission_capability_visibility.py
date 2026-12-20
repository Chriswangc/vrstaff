"""
================================================================
8-O 守卫: 界面显示的权限 == 后端实际生效的权限
================================================================
本批 (2026-10-30) 修的核心缺陷 —— 三个症状, **一个根因**:

  前端按「角色名」判断能力, 后端按「权限码」判断 ⇒ 两套口径。
  角色的形态有两种: 系统角色是短名(admin/editor/viewer),
  自定义角色是 role id(role_<hex12>) ⇒ 按角色名判时,
  **自定义角色一个能力都判不出来**, 而后端是放行的。

  · G-29 前端判据换成权限码 (登录响应与 /api/auth/me 下发 permissions)
  · G-30 角色快照永不刷新 (前端把 user 冻在 localStorage, 后端每次现查)
  · G-31 角色徽标显示裸 role_<hex12> (自定义角色在界面上"隐形")
  · G-32 通知抽屉把「没权限看」演成「没有待办」(8-F 的性质在第三个渲染点复发)
  · G-33 通知抽屉摊裸 task_id / requested_by / 英文枚举
  · G-34 任务台状态流转显示裸 actor (8-N 修了 2/3 个渲染点, 漏了这个)

⭐ 本文件的判据一律**打效果**:
  · "这个用户到底能不能用这个功能" —— 断言受保护端点返不返 403,
    不是断言"某个函数被调用过" (后者对"机制在、效果错"的缺陷全绿);
  · "前端下发的那个权限码, 与后端实际生效的那份是不是同一份" ——
    断言**两端同一口径**, 不是断言"前端有某个字段"。

⭐ 最后两组是**跨源 / 跨文件**的不变量:
  · 前端用到的每个权限码必须真实存在于后端权限目录 (打错字 ⇒ 界面静默失效);
  · 每个消费审批/任务事件的组件都必须被某个测试文件**真的 import 并渲染**
    —— 8-N 漏掉第三个渲染点、8-F 漏掉通知抽屉, 都是因为
    「同一份数据有多个渲染点, 而守卫只钉住了其中一个」。

每条用例都必须能变红 —— 见 backend/scripts/dev/verify_e2e_catches_regressions.py
的 [8-O] 条目。
================================================================
"""

import io
import os
import re
import sys
import tokenize
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests import render_points as rp  # noqa: E402

REPO_DIR = Path(__file__).resolve().parents[2]
FRONTEND_SRC = REPO_DIR / "frontend" / "src"
FRONTEND_TESTS = REPO_DIR / "frontend" / "tests"


# ============================================================
# 夹具
# ============================================================

@pytest.fixture
def app_client(tmp_db_path):
    """挂载 auth + admin + tasks 三个 router 的子应用。

    ⚠️ 必须挂 tasks router: "权限有没有生效"只能在**受保护的端点**上看 ——
      只测 rbac 函数的返回值 = 测机制, 效果层坏了照样绿。
    """
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api
    from app.modules.tasks import router as tasks_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(tasks_api.router)
    with TestClient(app) as client:
        yield client, admin_api


@pytest.fixture
def admin_headers(app_client):
    client, admin_api = app_client
    pwd = admin_api.seed_initial_admin()
    assert pwd, "seed_initial_admin 没返回初始密码"
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_role(client, headers, name, permission_ids) -> str:
    r = client.post(
        "/api/admin/roles",
        headers=headers,
        json={"name": name, "description": "8-O 测试角色", "permission_ids": permission_ids},
    )
    assert r.status_code == 201, r.text
    return r.json()["role_id"]


def _create_user(client, headers, username, role_ids) -> str:
    r = client.post(
        "/api/admin/users",
        headers=headers,
        json={
            "username": username,
            "role_ids": role_ids,
            "must_change_password": False,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["initial_password"]


def _login(client, username, password) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _backend_permission_codes() -> set[str]:
    """后端权限码目录 (真值: permissions 表 —— 管理台的勾选列表就来自它)。

    ⚠️ 切片 5.3: 存储底座是 PostgreSQL ⇒ 这里走 dbx 适配层,
       不再直连 sqlite 文件（user_repo 里已没有 sqlite3 了）。
    """
    from app.modules.admin import router as admin_api
    from app.storage import dbx

    admin_api._ensure_tables()
    conn = dbx.connect()
    try:
        rows = conn.execute("SELECT code FROM permissions").fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows}


# ============================================================
# T1 登录响应下发权限码与角色显示名
# ============================================================

class TestLoginPayloadCarriesCapabilities:
    def test_t1_login_response_carries_permissions(self, app_client, admin_headers):
        """⭐⭐ 登录响应必须带**权限码** —— 前端的能力判断全靠它。

        没有它, 前端只能按角色名猜 ⇒ 自定义角色一个能力都判不出来。
        """
        client, _ = app_client
        role_id = _create_role(client, admin_headers, "8o_reader", ["perm_task_read"])
        pwd = _create_user(client, admin_headers, "8o_reader_user", [role_id])

        r = client.post("/api/auth/login", json={"username": "8o_reader_user", "password": pwd})
        assert r.status_code == 200, r.text
        user = r.json()["user"]

        assert "permissions" in user, "登录响应没有 permissions 字段 ⇒ 前端只能按角色名猜"
        assert "task:read" in user["permissions"], (
            f"自定义角色勾的 task:read 没下发到前端: {user['permissions']}"
        )

    def test_t1_login_response_carries_role_labels(self, app_client, admin_headers):
        """⭐⭐ 登录响应必须带**角色显示名** —— 否则自定义角色在界面上是裸 id。"""
        client, _ = app_client
        role_id = _create_role(client, admin_headers, "8o_labeled", ["perm_task_read"])
        pwd = _create_user(client, admin_headers, "8o_labeled_user", [role_id])

        r = client.post("/api/auth/login", json={"username": "8o_labeled_user", "password": pwd})
        assert r.status_code == 200, r.text
        user = r.json()["user"]

        assert "role_labels" in user, "登录响应没有 role_labels 字段"
        # ⭐ 键与 roles 数组逐字一致 —— 前端要拿同一个字符串查两次
        for ref in user["roles"]:
            assert ref in user["role_labels"], (
                f"role_labels 缺少 roles 里的 {ref!r} ⇒ 前端查不到显示名, 只能显示原值"
            )
        assert user["role_labels"][role_id] == "8o_labeled", (
            f"自定义角色的显示名应是它自己的名字, 实际: {user['role_labels']}"
        )
        assert role_id not in user["role_labels"].values(), "显示名不该是内部 id"


# ============================================================
# T2 /api/auth/me —— 角色改了, 刷新页面就够 (不必重新登录)
# ============================================================

class TestMeEndpointIsLive:
    def test_t2_me_returns_current_user_capabilities(self, app_client, admin_headers):
        """⭐⭐ GET /api/auth/me 必须能独立取到权限码与角色显示名。"""
        client, _ = app_client
        role_id = _create_role(client, admin_headers, "8o_me", ["perm_task_read"])
        pwd = _create_user(client, admin_headers, "8o_me_user", [role_id])
        headers = _login(client, "8o_me_user", pwd)

        r = client.get("/api/auth/me", headers=headers)
        assert r.status_code == 200, r.text
        me = r.json()
        assert "task:read" in me["permissions"], f"me 没带权限码: {me}"
        assert me["role_labels"].get(role_id) == "8o_me", f"me 没带角色显示名: {me}"

    def test_t2_me_reflects_role_change_without_relogin(self, app_client, admin_headers):
        """⭐⭐⭐ 核心: 管理员改了角色 ⇒ **同一个 token** 的 /me 立刻反映新角色。

        这是 G-30 的正面: 后端每次现查 user_roles, /me 只是把它读出来。
        前端靠它刷新快照 ⇒ "刷新页面"就足以看到最新权限, 不必重新登录。
        """
        client, _ = app_client
        role_id = _create_role(client, admin_headers, "8o_switch", ["perm_task_read"])
        pwd = _create_user(client, admin_headers, "8o_switch_user", [role_id])
        headers = _login(client, "8o_switch_user", pwd)

        before = client.get("/api/auth/me", headers=headers).json()
        assert "task:create" not in before["permissions"]

        # 管理员把角色换成另一个
        other_id = _create_role(client, admin_headers, "8o_switch2", ["perm_task_create"])
        r = client.put(
            f"/api/admin/users/{before['id']}",
            headers=admin_headers,
            json={"role_ids": [other_id]},
        )
        assert r.status_code == 200, r.text

        # ⭐ 不重新登录 —— 同一个 token
        after = client.get("/api/auth/me", headers=headers).json()
        assert "task:create" in after["permissions"], (
            f"改了角色但 /me 还是旧权限 ⇒ 前端刷新也拿不到新角色: {after}"
        )
        assert role_id not in after["roles"], f"旧角色还在: {after['roles']}"

    def test_t2_me_requires_authentication(self, app_client):
        """没有 token ⇒ 401 (这个端点会泄露权限信息, 不能匿名读)。"""
        client, _ = app_client
        r = client.get("/api/auth/me")
        assert r.status_code == 401, f"未登录也能读 /me: {r.status_code} {r.text}"


# ============================================================
# T3 效果层: 前端拿到的权限码 == 后端实际放行的
# ============================================================

class TestCapabilitiesMatchBackendEffect:
    def test_t3_custom_role_with_permission_can_really_use_the_feature(
        self, app_client, admin_headers
    ):
        """⭐⭐⭐ 自定义角色勾了权限码 ⇒ 该用户**真的能用**那个功能(201, 不是 403)。

        这是 G-29 的根: 后端放行、前端(按角色名)判不出来 ⇒
        界面上的入口不出现, 而用户明明有这个能力。

        ⚠️ 切片 1: 任务端点(`/api/tasks`)已被**停用闸门**关掉(恒 503)
           ⇒ 探针端点换成**仍然活着**的受保护端点
           (`POST /api/admin/users`, 需 user:manage) ——
           判据形态不变: 勾了 ⇒ 真的放行, 没勾 ⇒ 真的 403。
        """
        client, _ = app_client
        role_id = _create_role(client, admin_headers, "8o_creator", ["perm_user_manage"])
        pwd = _create_user(client, admin_headers, "8o_creator_user", [role_id])
        headers = _login(client, "8o_creator_user", pwd)

        me = client.get("/api/auth/me", headers=headers).json()
        assert "user:manage" in me["permissions"], (
            f"后端放行的能力没出现在下发的权限码里 ⇒ 前端不会显示入口: {me}"
        )

        r = client.post(
            "/api/admin/users",
            headers=headers,
            json={"username": "8o_created_user", "role_ids": [], "must_change_password": False},
        )
        assert r.status_code == 201, (
            f"配了 user:manage 仍然用不了那个功能: {r.status_code} {r.text}"
        )

    def test_t3_role_labels_fall_back_to_reference_when_unknown(
        self, app_client, admin_headers
    ):
        """⭐ 解析不出来时回落到引用本身 —— **难看但为真**, 不编名字。

        同 8-N 的规矩: 显示裸 id 是"难看但为真"; 显示编出来的名字是"好读但撒谎"。
        """
        from app.auth.user_repo import get_role_labels

        labels = get_role_labels(["role_not_in_db"])
        assert labels["role_not_in_db"] == "role_not_in_db", (
            f"查不到的角色不该被编一个名字: {labels}"
        )


# ============================================================
# T4 跨源: 前端用到的权限码必须真实存在于后端目录
# ============================================================

#: 前端**做能力判断**的文件清单。
#:
#: ⭐ 这份清单的作用是"漏了会红": 守卫会扫 frontend/src 下所有权限码字面量,
#:   出现在**清单之外**的文件里 ⇒ 红 ⇒ 新增门控点时必须登记。
#:   (8-N 的教训: 同一个数据有多个渲染点, 而守卫只钉住其中一个。)
#:
#: ⭐⭐ 2026-10-31 批次 8-Q: 清单已**收编**到共享模块 tests/render_points.py
#:   (⇒ 渲染点/门控点清单只住一处, 不会抄 N 份各自漂移);
#:   推导侧 (permission_code_files) 也一并搬过去了。
PERMISSION_GATE_FILES = rp.GATE_FILES["permission"]

#: 权限码的"域"白名单 —— 取自后端权限目录的域前缀, 避免把普通字符串误判成权限码。
_PERM_CODE_RE = rp.PERMISSION_CODE_RE

#: ⭐⭐ 2026-10-31 批次 8-Q: 剥注释与权限码扫描**已收编**到共享模块
#:   tests/render_points.py ⇒ 规则只写一处(不会两边漂移)。
_strip_js_comments = rp.strip_js_comments


def _strip_py_comments(src: str) -> str:
    """剥掉 Python 注释 —— 同上, 否则注释里的字面量会造成假红。"""
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                continue
            out.append(tok.string)
    except tokenize.TokenError:  # pragma: no cover - 源码不完整时的兜底
        return src
    return " ".join(out)


def _frontend_permission_codes() -> dict[str, set[str]]:
    """扫描 frontend/src, 返回 {相对路径: {权限码, ...}} (实现收编在共享模块)。"""
    return rp.permission_code_files()


class TestFrontendPermissionCodesAreReal:
    def test_t4_every_frontend_permission_code_exists_in_backend_catalog(self):
        """⭐⭐ 前端用到的每个权限码都必须真实存在于后端权限目录。

        打错一个字母 ⇒ 前端永远匹配不上 ⇒ 那个能力**静默**不出现
        (没有报错、没有告警、界面就是少一个东西)。
        """
        backend_codes = _backend_permission_codes()
        assert backend_codes, "后端权限目录读不出来"

        frontend_codes = _frontend_permission_codes()
        assert frontend_codes, "前端一个权限码都没扫到 —— 扫描规则失效了(守卫会假绿)"

        for rel, codes in sorted(frontend_codes.items()):
            for code in sorted(codes):
                assert code in backend_codes, (
                    f"前端 {rel} 用了权限码 {code!r}, 但后端目录里没有它 ⇒ "
                    f"那个能力永远不生效。后端目录: {sorted(backend_codes)}"
                )

    def test_t4_permission_gate_file_list_is_complete(self):
        """⭐⭐ 「门控文件清单」不许漏 —— 新增能力门控点必须登记。

        漏登记的后果: 那个文件里的权限码**不在**任何守卫的覆盖范围内,
        于是"改错了也没人红" —— 与 8-N 漏掉第三个渲染点同族。
        """
        found = _frontend_permission_codes()
        listed = set(PERMISSION_GATE_FILES)

        for rel in sorted(found):
            assert rel in listed, (
                f"前端文件 {rel} 里出现了权限码 {sorted(found[rel])}, 但它不在 "
                f"PERMISSION_GATE_FILES 里 ⇒ 它的门控逻辑不在任何守卫的覆盖范围内。"
                f"请把它登记进去并补对应断言。已登记: {sorted(listed)}"
            )

        for rel in sorted(listed):
            assert (FRONTEND_SRC / rel).exists(), f"清单里的 {rel} 不存在了"

    def test_t4_every_permission_gate_file_has_a_covering_guard(self):
        """⭐⭐ 登记了门控点 ⇒ 必须**真的**有守卫盯着它 ——「清单 ≠ 覆盖」。

        `test_t4_permission_gate_file_list_is_complete` 只保证「**没漏登记**」,
        保证不了「登记了的那几个**真的有人管**」——
        一个门控点可以**登记在案、零条断言**, 而清单照样是齐的
        (与 8-Q 那条「清单式守卫改成推导式」的教训同族)。

        ⇒ 这里补上另一半: 每个登记的门控点都必须被至少一个守卫文件
        **在代码里**点名(注释不算; 判据所在的文件自己也不算 —— 不许断言自己)。

        ⚠️ 这是**覆盖度信号**, 不是「证明有守卫」:
        它只说明「某个守卫文件提到了这个文件」, 不说明那里的断言真的有效
        ⇒ 它与效果级判据**互补**, 不能互相顶替。
        """
        refs = rp.permission_gate_guard_refs()
        assert refs, "覆盖度推导返回空 ⇒ 扫描规则失效了(守卫会假绿)"
        for rel, guards in sorted(refs.items()):
            assert guards, (
                f"门控点 {rel} 登记在案, 却**没有任何守卫文件**在代码里提到它 ⇒ "
                f"它的门控逻辑其实没人管(清单齐了, 覆盖是空的)。"
            )

    def test_t4_view_registry_permission_gates_are_real_codes(self):
        """⭐ 视图注册表里的 requiresPermission 必须是真权限码。"""
        backend_codes = _backend_permission_codes()
        src = _strip_js_comments((FRONTEND_SRC / "views.ts").read_text(encoding="utf-8"))
        gates = re.findall(r"requiresPermission:\s*'([^']+)'", src)
        assert gates, "视图注册表里一个 requiresPermission 都没有 —— 扫描失效了"
        for g in gates:
            assert g in backend_codes, f"视图门控用了不存在的权限码 {g!r}"


# ============================================================
# T5 跨源: 前端审批状态中文表覆盖后端取值全集
# ============================================================

def _frontend_label_keys(block_name: str, rel_path: str) -> set[str]:
    src = _strip_js_comments((FRONTEND_SRC / rel_path).read_text(encoding="utf-8"))
    m = re.search(
        rf"export const {block_name}[^=]*=\s*\{{(.*?)\n\}}", src, re.S
    )
    assert m, f"前端源码里找不到 {block_name} 表"
    return set(re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:", m.group(1), re.M))


class TestFrontendApprovalLabelsCoverBackendVocabulary:
    def test_t5_approval_labels_cover_every_backend_approval_status(self):
        """⭐⭐ 前端审批状态中文表必须覆盖后端 app/agent/tasks/repo.py::APPROVAL_STATUSES。

        少一个, 那个状态就会以**英文原文**漏到界面上(通知抽屉的「状态」列)。
        """
        from app.agent.tasks import repo

        backend_statuses = set(repo.APPROVAL_STATUSES)
        assert backend_statuses, "后端审批状态常量不该是空的"

        frontend_keys = _frontend_label_keys(
            "APPROVAL_LABELS", "stores/workforce.ts"
        )
        missing = backend_statuses - frontend_keys
        assert not missing, (
            f"前端 APPROVAL_LABELS 缺 {sorted(missing)} ⇒ 这些状态会以英文原样漏到界面上。"
            f"前端有: {sorted(frontend_keys)}"
        )

    def test_t5_backend_approval_statuses_match_what_repo_writes(self):
        """⭐ 后端常量必须与仓库真正会写进去的状态一致。

        否则跨源守卫读到的"全集"本身就是假的 —— 前端按假全集配表,
        真多出来的那个状态照样漏英文。

        ⭐ 用 **AST** 判定, 不用正则: 正则分不清「常量定义里的字面量」
        与「散落在业务代码里的字面量」—— 前者本来就该是那个值。
        """
        import ast

        from app.agent.tasks import repo

        assert set(repo.APPROVAL_STATUSES) == {
            repo.APPROVAL_PENDING,
            repo.APPROVAL_APPROVED,
            repo.APPROVAL_REJECTED,
            repo.APPROVAL_EXPIRED,
        }

        src = (Path(repo.__file__)).read_text(encoding="utf-8")
        tree = ast.parse(src)

        # 常量定义所在的行 —— 这些行里的字面量是**定义**, 不是"散落的字面量"
        const_lines: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                if any(n.startswith("APPROVAL_") for n in names):
                    const_lines.add(node.lineno)

        statuses = set(repo.APPROVAL_STATUSES)
        scattered: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value in statuses
                and node.lineno not in const_lines
            ):
                scattered.append((node.lineno, node.value))

        assert not scattered, (
            f"repo.py 里还有散落的审批状态字面量 {scattered} ⇒ "
            f"常量会与实际写入脱节(跨源守卫读到的全集是假的)"
        )


# ============================================================
# T6 渲染点清单: 每个消费审批/任务事件的组件都必须被某个测试真的渲染过
# ============================================================
#
#: ⭐⭐ 2026-10-31 批次 8-Q: 渲染点清单与推导**已收编**到共享模块
#:   tests/render_points.py ⇒「同一规则的 N 个消费点 ⇒ 规则只写一处」。
#:   本节保留**覆盖度**信号(被某个测试 import 过);
#:   **效果级**信号(该渲染点有没有走该族的真相源)在
#:   tests/test_render_point_consistency.py。
#:
#: ⚠️ 两个口径**互补, 不能互相顶替**:
#:   · 覆盖度(本节): 这个渲染点有没有被任何测试碰过
#:   · 效果级(8-Q 新守卫): 这个渲染点有没有走该族的真相源
#:   ⭐ 8-Q 查出的活缺陷(编排页摊裸英文状态)恰恰**既在清单里、又被 import 过**
#:     ⇒ 只靠覆盖度永远抓不到它 ⇒ 这就是 8-Q 为什么要加效果级那一层。

#: 消费「审批」这份数据的组件(渲染点) —— 收编在共享模块。
APPROVAL_CONSUMERS = set(rp.FAMILIES["approvals"].declared)

#: 消费「任务事件」这份数据的组件(渲染点) —— 收编在共享模块。
TASK_EVENT_CONSUMERS = set(rp.FAMILIES["selected_events"].declared)


class TestRenderPointInventory:
    def test_t6_approval_reader_names_are_derived_not_hardcoded(self):
        """⭐⭐ 推导本身必须有效 —— 否则清单会**静默**变空（假绿）。

        背景: 8-P 把 `MessageDock` 改成读纯函数 `pendingApprovalCount`
        ⇒ 旧正则扫不到它 ⇒ 渲染点清单漂移 ⇒ 改成从 store **推导**纯函数名。
        ⇒ 这条守住"推导没坏"：推导逻辑悄悄失效时清单会变成**空的**，
        而空清单是**全绿**的（最危险的假绿形态）。
        """
        assert rp.APPROVAL_READER_NAMES, (
            "推导出来的「读审批数据的纯函数」是空的 ⇒ 渲染点扫描会漏掉所有"
            "通过纯函数读数据的组件 ⇒ 清单失效"
        )
        assert "pendingApprovalCount" in rp.APPROVAL_READER_NAMES, (
            "推导没认出 pendingApprovalCount ⇒ 渲染点扫描漏掉通过它读数的组件"
        )

    def test_t6_approval_consumers_are_all_covered_by_a_test(self):
        """⭐⭐⭐ 凡是消费审批数据的组件, 必须被某个测试文件**真的 import 并渲染**。

        背景: 8-F 把「我没权限看 ≠ 没有待办」在**审批中心**钉住了,
        但通知抽屉是同一份数据的**第三个渲染点** ⇒ 那个性质在那里失效。
        8-N 修了任务台/员工工作台/编排页三处的 actor, 漏了通知抽屉。

        ⇒ 这条守卫扫出所有消费方, 要求每一个都被某个测试 import。
        ⚠️ 诚实说明: "被 import"证明的是"**这个组件被渲染过**",
        不是"它的每一处行为都被断言了" ——
        后者由 8-Q 的**效果级**族性质负责(它在"走没走真相源"上打)。
        """
        consumers = rp.derived_consumers(rp.FAMILIES["approvals"])
        assert consumers, "一个消费审批数据的组件都没扫到 —— 扫描规则失效(会假绿)"

        for rel in sorted(consumers):
            importers = rp.test_files_importing(rel)
            assert importers, (
                f"组件 {rel} 消费审批数据, 但**没有任何测试文件 import 它** ⇒ "
                f"它的行为不在任何守卫的覆盖范围内。"
            )

    def test_t6_task_event_consumers_are_all_covered_by_a_test(self):
        """⭐⭐⭐ 凡是消费任务事件的组件, 必须被某个测试文件真的 import 并渲染。

        8-N 修了 2/3 个 actor 渲染点就收工, 漏的那个至今没被任何守卫覆盖。
        """
        consumers = rp.derived_consumers(rp.FAMILIES["selected_events"])
        assert consumers, "一个消费任务事件的组件都没扫到 —— 扫描规则失效(会假绿)"

        for rel in sorted(consumers):
            importers = rp.test_files_importing(rel)
            assert importers, (
                f"组件 {rel} 消费任务事件, 但**没有任何测试文件 import 它** ⇒ "
                f"它的行为不在任何守卫的覆盖范围内。"
            )

    def test_t6_declared_consumer_lists_are_not_stale(self):
        """⭐ 声明的清单不许有幽灵(文件已不存在) —— 否则清单会变成摆设。

        ⭐ 8-Q: 「清单里的每个组件都**真的**在消费那份数据」这条已上收为
        族性质的对账(声明 == 推导)⇒ 见 test_render_point_consistency.py。
        """
        for rel in sorted(APPROVAL_CONSUMERS | TASK_EVENT_CONSUMERS):
            assert (FRONTEND_SRC / rel).exists(), f"清单里的 {rel} 不存在了"
