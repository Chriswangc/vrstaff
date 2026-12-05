"""
================================================================
test_e2e_migration_gate.py — 迁移闸门在**真实进程**里生效
================================================================

级别: E2E (marker=e2e)

⭐ 为什么进程内已有守卫（`tests/test_slice1_migration_gate.py`）还要这一份:
  进程内守卫用的是**最小 FastAPI 应用**（只挂需要的 router）⇒ 它守的是
  「路由类本身带闸门」。而这一份守的是**真实部署**里的三件事:
    ① 闸门在**完整 app**（全部 router 挂齐、中间件齐全）里也生效;
    ② 闸门**先于鉴权** ⇒ 停用的端点不因「权限不足」报错（那会把
       「功能升级中」错报成「你没权限」⇒ 前端进不了迁移态);
    ③ **普通对话不受影响** ⇒ 闸门没有把活着的功能一起关掉。

判据（唯一真相源在 `backend/app/api/migration.py`）:
  · 被停用的前缀 ⇒ 503 + 扁平载荷 {"error":"migrating","slice":1,"restore_in":...}
  · 未被停用的前缀 ⇒ 不许是 503
================================================================
"""

import pytest

pytestmark = [pytest.mark.e2e]

#: 被停用的端点前缀 → 恢复它的切片（与 backend/app/api/migration.py 同口径）
DISABLED_PATHS: tuple[tuple[str, str], ...] = (
    ("/api/tasks", "slice-3"),
    ("/api/approvals", "slice-3"),
    ("/api/employees", "slice-2"),
    ("/api/office", "slice-2"),
)


class TestDisabledPathsReturn503:
    """被停用的端点一律 503 + 迁移载荷。"""

    @pytest.mark.parametrize("path,restore_in", DISABLED_PATHS)
    def test_path_is_503_with_migration_payload(self, admin_client, path, restore_in):
        resp = admin_client.get(path)
        assert resp.status_code == 503, (
            f"{path} 在切片 1 是停用功能 ⇒ 必须 503（决策 71），实际 {resp.status_code}"
        )
        body = resp.json()
        assert body == {"error": "migrating", "slice": 1, "restore_in": restore_in}, body

    @pytest.mark.parametrize("path,restore_in", DISABLED_PATHS)
    def test_sub_path_is_also_503(self, admin_client, path, restore_in):
        """⭐ 前缀匹配 ⇒ 子路径也停用（`/api/tasks/queue` 不是漏网之鱼）。"""
        resp = admin_client.get(f"{path}/some-sub-path")
        assert resp.status_code == 503, f"{path}/some-sub-path 未被停用: {resp.status_code}"
        assert resp.json()["restore_in"] == restore_in


class TestLivePathsKeepWorking:
    """⭐ 闸门不许把活着的功能一起关掉（迁移期一刀切 ≠ 全站一刀切）。"""

    def test_health_is_not_503(self, admin_client):
        resp = admin_client.get("/api/health")
        assert resp.status_code != 503, "就绪探针被闸门误伤"

    def test_documents_is_not_503(self, admin_client):
        resp = admin_client.get("/api/documents")
        assert resp.status_code != 503, "文档接口被闸门误伤"

    def test_plain_chat_is_not_503(self, admin_client):
        """普通对话（不带 employee_id / task_id）照常服务。"""
        resp = admin_client.post(
            "/api/chat",
            json={"message": "支付网关有哪些核心功能？", "conversation_id": "e2e-migration-1"},
        )
        assert resp.status_code != 503, (
            f"普通对话被闸门误伤（闸门只该管带身份的对话）: {resp.status_code}"
        )


class TestIdentityChatGate:
    """带 employee_id / task_id 的对话走**请求体**闸门（路径闸门看不见它）。"""

    def test_employee_chat_is_503(self, admin_client):
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "employee_id": "finance"},
        )
        assert resp.status_code == 503, resp.text
        assert resp.json()["restore_in"] == "slice-2"

    def test_task_chat_is_503(self, admin_client):
        resp = admin_client.post(
            "/api/chat",
            json={"message": "你好", "task_id": "some-task"},
        )
        assert resp.status_code == 503, resp.text
        assert resp.json()["restore_in"] == "slice-3"
