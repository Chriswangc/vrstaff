"""
================================================================
模块名: test_health_semantics_guard.py
作用: 健康语义三处不许再撒谎（后端状态码 / start.sh 就绪判据 / compose 探针）
级别: L0 单元测试
对应 SPEC: 批次 7-G (E-9)「状态与健康都说真话」
================================================================

背景（2026-10-21 审计 E-9, 2026-10-22 实施）:

    审计原文列了三处:
      · compose 无资源上限; healthcheck 只验进程; /api/health 降级仍回 200
    复核源码时发现其中一条**已经过期**（审计结论也会过期, 见 §17 的教训）:
      · neo4j **本来就有** healthcheck（cypher-shell）—— 审计说"无 healthcheck"
        是漏看了;
      · etcd **没有独立服务**（ETCD_USE_EMBED=true, 与 Milvus 同容器）
        ⇒ "给 etcd 设 mem_limit"无处可设, 它共享 Milvus 容器的那份预算。
    ⇒ 实际落地: Milvus mem_limit 4g + backend/frontend 补 healthcheck。

    为什么这件事要紧（不是洁癖）:
      2026-10-20 那晚, Milvus 在会复位的 USB 外接盘上陷入无限重启循环
      （实测一晚 750 次），而 healthcheck **只认进程退出** ⇒ 容器永远
      不报 unhealthy ⇒ 用户只看到"健康检查超时", 看不到"依赖早就没了"。
      而 /api/health 在依赖降级时回 200 ⇒ 任何拿它当"能用"信号的东西
      都会被误导 —— 包括 start.sh 那个只��� curl 退出码的 wait_http
      （curl 不带 -f 时**任何状态码都返回 0**）。

    本守卫守的就是这条链上的四个接缝:
      ① 后端: 降级 ⇒ 503（不是 200）; 另有 /api/health/live 恒 200
      ② compose: backend 的**存活**探针必须用 live, 不得用 /api/health
         （否则依赖降级 ⇒ 容器被误判 unhealthy ⇒ 重建风暴）
      ③ compose: milvus 必须有 mem_limit; frontend 必须有 healthcheck
      ④ start.sh: 就绪判据必须是「200 且 body.status == healthy」,
         且不得再用"只看 curl 退出码"的 wait_http 判后端就绪
      ⑤ E2E: 就绪等待必须接受 503（否则依赖不在环时全套 E2E 假死）
"""

import ast
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

_BACKEND = Path(__file__).resolve().parents[1]
_REPO = _BACKEND.parent
_COMPOSE = _REPO / "docker" / "docker-compose.yml"
_START_SH = _REPO / "start.sh"
_E2E_CONFTEST = _BACKEND / "tests_e2e" / "conftest.py"


def _compose() -> dict:
    return yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))


def _start_sh_text() -> str:
    return _START_SH.read_text(encoding="utf-8")


# ============================================================
# ① 后端契约（行为）
# ============================================================


class TestBackendHealthContract:
    def test_degraded_returns_503_and_healthy_returns_200(self):
        """⭐ 核心: 降级回 503, 健康回 200 —— 状态码与 body 必须一致。

        两者打架就是"谎报"的另一种形态: body 说 degraded 而状态码说 200,
        监控按状态码判"活着", 人按 body 判"降级" ⇒ 没人说得清到底能不能用。
        """
        from app.main import app
        from fastapi.testclient import TestClient

        driver = MagicMock()
        store = MagicMock()

        # 健康: 两个存储都通
        store.health_check.return_value = True
        with patch("app.kg.queries.get_neo4j_driver", return_value=driver), \
             patch("app.retrieval.chroma_store.get_chroma_store", return_value=store):
            with TestClient(app) as client:
                ok_resp = client.get("/api/health")
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.json()["status"] == "healthy"

        # 降级: Milvus 不可达
        store.health_check.return_value = False
        with patch("app.kg.queries.get_neo4j_driver", return_value=driver), \
             patch("app.retrieval.chroma_store.get_chroma_store", return_value=store):
            with TestClient(app) as client:
                bad_resp = client.get("/api/health")
        assert bad_resp.status_code == 503, bad_resp.text
        assert bad_resp.json()["status"] == "degraded"

    def test_live_endpoint_is_always_200(self):
        """存活探针与就绪探针必须分开: 依赖全挂时 live 仍 200。"""
        from app.main import app
        from fastapi.testclient import TestClient

        store = MagicMock()
        store.health_check.return_value = False
        with patch("app.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
             patch("app.retrieval.chroma_store.get_chroma_store", return_value=store):
            with TestClient(app) as client:
                resp = client.get("/api/health/live")
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "alive"

    def test_health_body_shape_unchanged(self):
        """降级改了状态码, 但**body 结构不能变**（约定 #14: 必须吭声）。

        改成抛 HTTPException 的话 body 会变成 {"detail": ...} ⇒
        客户端拿不到"哪一路挂了"。
        """
        from app.main import app
        from fastapi.testclient import TestClient

        store = MagicMock()
        store.health_check.return_value = False
        with patch("app.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
             patch("app.retrieval.chroma_store.get_chroma_store", return_value=store):
            with TestClient(app) as client:
                resp = client.get("/api/health")
        body = resp.json()
        for key in ("status", "neo4j", "milvus", "llm"):
            assert key in body, f"健康报告缺字段 {key}: {body}"


# ============================================================
# ②③ compose
# ============================================================


class TestComposeHealthContract:
    def test_compose_parses_and_has_the_four_services(self):
        """防空转: 解析必须成功, 且四个服务都在（否则下面的断言会空转）。"""
        compose = _compose()
        services = compose.get("services") or {}
        for name in ("neo4j", "milvus", "backend", "frontend"):
            assert name in services, f"compose 里没有 {name} 服务: {sorted(services)}"

    def test_backend_healthcheck_uses_liveness_endpoint(self):
        """backend 的**存活**探针必须打 /api/health/live。

        若用 /api/health: 依赖一降级(503) ⇒ 容器被标 unhealthy ⇒
        重建/重启风暴 —— 而降级通常不是容器自己的错。
        """
        backend = _compose()["services"]["backend"]
        test = backend["healthcheck"]["test"]
        joined = " ".join(str(x) for x in test)
        assert "/api/health/live" in joined, (
            f"backend healthcheck 没用存活端点: {joined} —— "
            "依赖降级会导致容器被误判 unhealthy"
        )
        # ⚠️ 不能出现裸的 /api/health（那是就绪端点，降级回 503）
        assert "/api/health\"" not in joined, (
            f"backend healthcheck 用了就绪端点: {joined}"
        )

    def test_milvus_has_memory_limit(self):
        """Milvus 必须有内存上限（E-9）。"""
        milvus = _compose()["services"]["milvus"]
        assert milvus.get("mem_limit"), (
            "milvus 没有 mem_limit —— 宿主机内存吃紧时 OOM killer 会随机杀进程, "
            "被杀的就是 Milvus + 内嵌 etcd(同进程) ⇒ 数据面直接消失"
        )

    def test_frontend_has_healthcheck(self):
        """前端也要有存活探针（E-9）。"""
        frontend = _compose()["services"]["frontend"]
        assert frontend.get("healthcheck"), "frontend 没有 healthcheck"


# ============================================================
# ④ start.sh
# ============================================================


class TestStartScriptReadiness:
    def test_start_sh_parses_expected_helpers(self):
        """防空转: 脚本里必须真的出现这些标记。"""
        text = _start_sh_text()
        assert "wait_backend_ready()" in text, "start.sh 里没有 wait_backend_ready"
        assert "http_code()" in text, "start.sh 里没有 http_code"

    def test_readiness_requires_healthy_body(self):
        """就绪判据必须是「200 且 body.status == healthy」。"""
        text = _start_sh_text()
        assert '"status":"healthy"' in text, (
            "start.sh 的就绪判据里没有 body.status == healthy 的匹配 —— "
            "只判 HTTP 状态码会把'降级'当成'就绪'"
        )

    def test_degraded_is_warned_not_silent(self):
        """降级必须**打警告**（用户拍板: 打警告但继续启动）。"""
        text = _start_sh_text()
        assert "503" in text, "start.sh 没有处理 503（降级）分支"
        assert "依赖降级" in text, "start.sh 的降级分支没有告警文案"

    def test_backend_readiness_no_longer_uses_wait_http(self):
        """⛔ 后端就绪**不得**再用 wait_http。

        wait_http 只看 curl 退出码, 而 curl 不带 -f 时**任何状态码都返回 0**
        ⇒ 依赖全挂也判"就绪" ⇒ 谎报。
        """
        text = _start_sh_text()
        offending = [
            line.strip()
            for line in text.splitlines()
            if "wait_http" in line and "/api/health" in line
        ]
        assert not offending, (
            "后端就绪仍在用 wait_http（只看 curl 退出码）: " + " | ".join(offending)
        )

    def test_status_command_distinguishes_degraded(self):
        """status 子命令要能区分"依赖健康"与"依赖降级"。"""
        text = _start_sh_text()
        assert "运行中（依赖降级！）" in text, "status 没有把降级单独显示出来"


# ============================================================
# ⑤ E2E 就绪等待
# ============================================================


class TestE2EReadinessWait:
    def test_e2e_readiness_accepts_503(self):
        """E2E 的就绪等待必须接受 503。

        依赖不在环时 /api/health 回 503 ⇒ 若仍用 "==200" 判就绪,
        E2E 会**永远等不到** → 全套假死在启动等待(且没有任何失败断言)。
        """
        source = _E2E_CONFTEST.read_text(encoding="utf-8")
        tree = ast.parse(source)
        found = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            left = node.left
            if not (
                isinstance(left, ast.Attribute)
                and left.attr == "status_code"
            ):
                continue
            for comparator in node.comparators:
                # 两种写法都要认:
                #   status_code == 503          (直接常量)
                #   status_code in (200, 503)   (元组/列表/集合里的常量)
                if isinstance(comparator, ast.Constant) and comparator.value == 503:
                    found = True
                if isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
                    for elt in comparator.elts:
                        if isinstance(elt, ast.Constant) and elt.value == 503:
                            found = True
        assert found, (
            "tests_e2e/conftest.py 的就绪等待没有接受 503 —— "
            "依赖不在环时全套 E2E 会假死在启动等待"
        )


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
