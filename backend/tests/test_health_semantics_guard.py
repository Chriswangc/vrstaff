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
      ③ compose: 数据面服务（PostgreSQL）必须有**自愈**配置
         （healthcheck + restart 策略）; 前端必须有 healthcheck
      ④ start.sh: 就绪判据必须是「200 且 body.status == healthy」,
         且不得再用"只看 curl 退出码"的 wait_http 判后端就绪
      ⑤ E2E: 就绪等待必须接受 503（否则依赖不在环时全套 E2E 假死）

⭐ 切片 5.5（Milvus 退役）改了什么:
      · /api/health 的 body key 由 "milvus" 正名为 **"postgres"**
        （它探的本来就是 pgvector）；响应**结构**不变。
      · compose 里的 milvus 服务没了 ⇒ 「milvus 必有 mem_limit」那条
        守卫随被守护对象一起退休（它是 Milvus 的 mem_limit，不是通用的）。
        同款理由换成 PostgreSQL 的自愈配置（healthcheck + restart）。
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
#: ⭐ 切片 2: 就绪等待的实现搬到了隔离模块
#:   （默认包那个进程与「临时 HR 包」那个进程共用同一份）
_E2E_ISOLATION = _BACKEND / "tests_e2e" / "_isolated_server.py"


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

        from tests._retrieval_doubles import FakeVectorStore

        driver = MagicMock()
        store = FakeVectorStore(health_ok=True)

        # 健康: 两个存储都通
        with patch("app.knowledge.kg.queries.get_neo4j_driver", return_value=driver), \
             patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store):
            with TestClient(app) as client:
                ok_resp = client.get("/api/health")
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.json()["status"] == "healthy"

        # 降级: 向量库（pgvector）不可达
        store.health_ok = False
        with patch("app.knowledge.kg.queries.get_neo4j_driver", return_value=driver), \
             patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store):
            with TestClient(app) as client:
                bad_resp = client.get("/api/health")
        assert bad_resp.status_code == 503, bad_resp.text
        assert bad_resp.json()["status"] == "degraded"

    def test_live_endpoint_is_always_200(self):
        """存活探针与就绪探针必须分开: 依赖全挂时 live 仍 200。"""
        from app.main import app
        from fastapi.testclient import TestClient

        from tests._retrieval_doubles import FakeVectorStore

        store = FakeVectorStore(health_ok=False)
        with patch("app.knowledge.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
             patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store):
            with TestClient(app) as client:
                resp = client.get("/api/health/live")
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "alive"

    def test_health_body_shape_unchanged(self):
        """降级改了状态码, 但**body 结构不能变**（约定 #14: 必须吭声）。

        改成抛 HTTPException 的话 body 会变成 {"detail": ...} ⇒
        客户端拿不到"哪一路挂了"。

        ⭐ 切片 5.5: key 名随实现正名 —— "milvus" 变成 "postgres"
          （探的是 pgvector）。**只改名字**，字段与取值一律不动。
        """
        from app.main import app
        from fastapi.testclient import TestClient

        from tests._retrieval_doubles import FakeVectorStore

        store = FakeVectorStore(health_ok=False)
        with patch("app.knowledge.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
             patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store):
            with TestClient(app) as client:
                resp = client.get("/api/health")
        body = resp.json()
        for key in ("status", "neo4j", "postgres", "llm"):
            assert key in body, f"健康报告缺字段 {key}: {body}"
        # ⭐ 旧名不许复活（它是 Milvus 时代的遗产，探的却是 pgvector）
        assert "milvus" not in body, (
            f"健康报告里还有 'milvus' 字段: {body} —— Milvus 已退役, "
            "字段名必须与实现一致, 否则看报告的人会被误导"
        )


# ============================================================
# ②③ compose
# ============================================================


class TestComposeHealthContract:
    def test_compose_parses_and_has_the_four_services(self):
        """防空转: 解析必须成功, 且四个服务都在（否则下面的断言会空转）。

        ⭐ 切片 5.5：Milvus 服务退役 ⇒ 第四个服务是 **postgres**
          （业务库 + 向量库 + checkpointer 同库）。
        """
        compose = _compose()
        services = compose.get("services") or {}
        for name in ("neo4j", "postgres", "backend", "frontend"):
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

    def test_data_plane_service_has_self_healing_config(self):
        """⭐ 数据面服务（PostgreSQL）必须有**自愈**配置。

        ⚠️ 这条**替换**掉了 Milvus 时代的「milvus 必有 mem_limit」：
          那条守的是一个已退役的服务（mem_limit 是它的专属配置），
          随 Milvus 一起退休。
        ⇒ 换成同款理由的当前版本：数据面挂掉必须能被拉回来
          （healthcheck 让 compose 知道它真坏了，restart 让它自己起来）。
        """
        postgres = _compose()["services"]["postgres"]
        assert postgres.get("healthcheck"), (
            "postgres 没有 healthcheck —— 数据面坏了 compose 不知道, "
            "backend 只会看到'连不上'而查不出原因"
        )
        assert postgres.get("restart"), (
            "postgres 没有 restart 策略 —— 数据面挂掉后不会自愈, "
            "整站（业务库 + 向量库 + checkpointer 同库）就永久不可用"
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
        source = _E2E_ISOLATION.read_text(encoding="utf-8")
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
            "tests_e2e/_isolated_server.py 的就绪等待没有接受 503 —— "
            "依赖不在环时全套 E2E 会假死在启动等待"
        )


# ============================================================
# ⑥ start.sh 的就绪判据 —— **行为级**（不是文本匹配）
# ============================================================


def _find_bash() -> str | None:
    """找一个能用的 bash。

    ⚠️ Windows 上 PATH 里的 `bash` 通常是 **WSL 启动器**
    (C:\\Windows\\System32\\bash.exe) —— 它跑的是 WSL 发行版,
    看不到 Windows 路径, 里面也未必有 curl ⇒ 必须优先找 **Git Bash**。
    """
    import os
    import shutil

    if os.name == "nt":
        for candidate in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
        ):
            if Path(candidate).exists():
                return candidate
        found = shutil.which("bash")
        if found and "system32" not in found.lower():
            return found
        return None
    return shutil.which("bash")


def _extract_bash_function(text: str, name: str) -> str:
    """从 shell 脚本里抽出某个顶层函数的原文（到顶格 `}` 为止）。"""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith(f"{name}() {{"):
            start = i
            break
    assert start is not None, f"start.sh 里找不到函数 {name}"
    for j in range(start + 1, len(lines)):
        if lines[j] == "}":
            return "\n".join(lines[start : j + 1])
    raise AssertionError(f"函数 {name} 没有找到结尾的顶格 `}}`")


class _StubServer:
    """一个只回固定 (status, body) 的极简 HTTP 服务。"""

    def __init__(self, status: int, body: str) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        payload = body.encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):  # 静音
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_StubServer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/api/health"


def _run_wait_backend_ready(url: str, timeout: int, tmp_path) -> int:
    """在 bash 里跑 start.sh 的 wait_backend_ready, 返回它的退出码。"""
    import subprocess

    bash = _find_bash()
    assert bash, "找不到可用的 bash (Windows 上需要 Git Bash)"

    text = _start_sh_text()
    script = "\n".join(
        [
            "CYAN='\\033[0;36m'; YELLOW='\\033[1;33m'; NC='\\033[0m'",
            _extract_bash_function(text, "warn"),
            _extract_bash_function(text, "http_code"),
            _extract_bash_function(text, "wait_backend_ready"),
            'wait_backend_ready "$1" "$2"',
            'echo "RC=$?"',
        ]
    )
    script_path = tmp_path / "probe_ready.sh"
    script_path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [bash, str(script_path), url, str(timeout)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout + 30,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RC="):
            return int(line.split("=", 1)[1])
    raise AssertionError(f"bash 没给出 RC: stdout={proc.stdout!r} stderr={proc.stderr!r}")


class TestStartScriptReadinessBehavior:
    """⭐ 行为级: 真起一个 HTTP 服务, 让 start.sh 的函数去判。

    文本匹配抓不到"case 分支永远不匹配"这类实现错误 ——
    而那正是最容易写错的地方(模式串里的引号/空格/JSON 排版)。
    """

    def test_healthy_backend_is_ready(self, tmp_path):
        with _StubServer(200, '{"status":"healthy","neo4j":"connected"}') as srv:
            rc = _run_wait_backend_ready(srv.url, 5, tmp_path)
        assert rc == 0, f"健康后端应判就绪, 实际 RC={rc}"

    def test_degraded_backend_is_warned_but_counted_as_started(self, tmp_path):
        with _StubServer(503, '{"status":"degraded","neo4j":"error: down"}') as srv:
            rc = _run_wait_backend_ready(srv.url, 5, tmp_path)
        assert rc == 2, f"降级后端应返回 2(警告但继续), 实际 RC={rc}"

    def test_healthy_http_but_degraded_body_is_not_called_ready(self, tmp_path):
        """200 但 body 说 degraded ⇒ 仍然不能算"就绪"。

        (老版本后端会这样; 现在的契约是 200 ⟺ healthy, 但防御性判据不能松)
        """
        with _StubServer(200, '{"status":"degraded","neo4j":"error: down"}') as srv:
            rc = _run_wait_backend_ready(srv.url, 5, tmp_path)
        assert rc == 2, f"body 说 degraded 时不该判就绪, 实际 RC={rc}"

    def test_unreachable_backend_times_out(self, tmp_path):
        """连不上 ⇒ 超时退出码 1(而不是把"死了"当成"降级"继续启动)。"""
        import socket

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free_port = s.getsockname()[1]
        rc = _run_wait_backend_ready(f"http://127.0.0.1:{free_port}/api/health", 2, tmp_path)
        assert rc == 1, f"连不上应超时退出(1), 实际 RC={rc}"


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
