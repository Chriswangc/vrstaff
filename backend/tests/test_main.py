"""app/main.py 单元测试 — lifespan + health_check + route 注册."""
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _pin_runtime_dirs(ms, tmp_path) -> None:
    """把 lifespan 会 mkdir 的三个数据目录钉到 tmp。

    ⚠️ 根因修复 (2026-11-04 波次三): settings 被 MagicMock 顶替后,
      lifespan 的 `Path(settings.MODELS_DIR).mkdir()` 会被字符串化成
      "MagicMock/settings.MODELS_DIR" 一类的**字面量相对路径**, 在
      backend/ 下长出垃圾目录树 —— .gitignore 挡得住 git, 挡不住它
      在每个新环境复活。这里给出真实 tmp 路径, 让 mkdir 落在 tmp 里。
    """
    for attr in ("SQLITE_PATH", "UPLOAD_DIR", "MODELS_DIR"):
        setattr(ms, attr, str(Path(tmp_path) / f"settings.{attr}"))


def test_health_check_all_connected(tmp_path):
    from app.main import app
    driver = MagicMock()
    store = MagicMock()
    store.health_check.return_value = True
    with patch("app.kg.queries.get_neo4j_driver", return_value=driver), \
         patch("app.retrieval.chroma_store.get_chroma_store", return_value=store), \
         patch("app.main.settings") as ms:
        ms.DEEPSEEK_API_KEY = "sk-test"
        _pin_runtime_dirs(ms, tmp_path)
        with TestClient(app) as client:
            r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["neo4j"] == "connected"
    assert body["milvus"] == "connected"
    assert body["llm"] == "available"


def test_health_check_neo4j_error(tmp_path):
    from app.main import app
    store = MagicMock()
    store.health_check.return_value = True
    with patch("app.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
         patch("app.retrieval.chroma_store.get_chroma_store", return_value=store), \
         patch("app.main.settings") as ms:
        ms.DEEPSEEK_API_KEY = "sk-test"
        _pin_runtime_dirs(ms, tmp_path)
        with TestClient(app) as client:
            r = client.get("/api/health")
    # ⭐ 2026-10-22 (批次 7-G, E-9): 降级回 **503** ——
    #   health 的意义是"告诉别人我还能不能用", 降级时回 200 = 撒谎。
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["status"] == "degraded"
    assert body["neo4j"].startswith("error:")


def test_health_check_milvus_unreachable(tmp_path):
    from app.main import app
    driver = MagicMock()
    store = MagicMock()
    store.health_check.return_value = False
    with patch("app.kg.queries.get_neo4j_driver", return_value=driver), \
         patch("app.retrieval.chroma_store.get_chroma_store", return_value=store), \
         patch("app.main.settings") as ms:
        ms.DEEPSEEK_API_KEY = "sk-test"
        _pin_runtime_dirs(ms, tmp_path)
        with TestClient(app) as client:
            r = client.get("/api/health")
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["status"] == "degraded"
    assert body["milvus"] == "error: unreachable"


def test_health_check_milvus_throws(tmp_path):
    from app.main import app
    driver = MagicMock()
    with patch("app.kg.queries.get_neo4j_driver", return_value=driver), \
         patch("app.retrieval.chroma_store.get_chroma_store", side_effect=Exception("crash")), \
         patch("app.main.settings") as ms:
        ms.DEEPSEEK_API_KEY = ""
        _pin_runtime_dirs(ms, tmp_path)
        with TestClient(app) as client:
            r = client.get("/api/health")
    body = r.json()
    assert r.status_code == 503, r.text
    assert body["milvus"].startswith("error:")
    assert body["llm"] == "not_configured"
    assert body["status"] == "degraded"


def test_health_live_endpoint_always_200():
    """⭐ 存活探针 (liveness): 依赖全挂也必须 200。

    为什么必须有这个端点 (2026-10-22, 批次 7-G, E-9):
      "活着"与"能用"是两件事。若存活探针用"能用"来判, 依赖一降级
      容器就被标 unhealthy ⇒ 触发无谓的重建/重启风暴 ——
      而依赖降级通常不是容器自己的错。
      ⇒ compose 的 backend healthcheck 用 live, 不用 /api/health。
    """
    from app.main import app
    store = MagicMock()
    store.health_check.return_value = False
    with patch("app.kg.queries.get_neo4j_driver", side_effect=Exception("down")), \
         patch("app.retrieval.chroma_store.get_chroma_store", return_value=store):
        with TestClient(app) as client:
            r = client.get("/api/health/live")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "alive"


def test_app_routes_registered():
    from app.main import app
    # starlette 1.7 的 include_router 用 _IncludedRouter 包装(不再拍平),
    # 遍历 app.routes 拿不到嵌套 path → 用 OpenAPI schema(公共稳定 API)
    paths = list(app.openapi().get("paths", {}).keys())
    # 健康检查
    assert "/api/health" in paths
    # ⭐ 存活探针 (liveness) 必须与就绪探针分开 (批次 7-G, E-9)
    assert "/api/health/live" in paths
    # 至少 8 个 router 注册
    chat_paths = [p for p in paths if "/chat" in p or "/conversation" in p]
    doc_paths = [p for p in paths if "/documents" in p]
    ext_paths = [p for p in paths if "/extensions" in p]
    dash_paths = [p for p in paths if "/dashboard" in p]
    admin_paths = [p for p in paths if "/admin" in p]
    assert len(chat_paths) > 0
    assert len(doc_paths) > 0
    assert len(ext_paths) > 0
    assert len(dash_paths) > 0
    assert len(admin_paths) > 0


def test_app_metadata():
    from app.main import app
    assert app.title == "VRstaff — 企业智能客服 Agent 系统"
    assert app.version == "1.0.0"
