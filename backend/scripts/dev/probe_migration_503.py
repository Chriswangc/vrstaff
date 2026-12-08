"""⭐ 探针：验证切片 1 停用闸门的两个前提（**只读，不改产品文件**）。

问两个问题：
  1. FastAPI 的「依赖返回一个 Response 对象」会不会**短路端点函数**？
     —— 决定停用闸门能不能写成路由依赖（而不是在端点体里写 if）。
  2. 中间件顺序：哪个中间件在外层？503 响应带不带 CORS 头？
     —— 决定 SliceMigrationMiddleware 该 add 在 CORS 之前还是之后。

用法：
    python scripts/dev/probe_migration_503.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import APIRouter, Depends, FastAPI  # noqa: E402

# ⚠️ 从 **fastapi** 取 CORS 中间件, 不从 starlette 取 ——
#   `tests/test_dependency_contract_guard.py` 扫的是「代码里直接 import 的
#   第三方模块有没有在 requirements.txt 里声明」⇒ 直接 import starlette
#   会让那条守卫红（starlette 是 fastapi 的传递依赖, 我们并没有直接依赖它）。
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

CALLED = {"endpoint": False, "dependency": False}


def _dependency() -> JSONResponse:
    CALLED["dependency"] = True
    return JSONResponse(status_code=503, content={"error": "migrating", "slice": 1})


def _endpoint() -> dict:
    CALLED["endpoint"] = True
    return {"ok": True}


def _build(order: str) -> FastAPI:
    """按给定顺序挂中间件（order='migration-last' / 'migration-first'）。"""
    app = FastAPI()
    router = APIRouter(prefix="/api")

    @router.get("/tasks", dependencies=[Depends(_dependency)])
    def tasks():
        return _endpoint()

    app.include_router(router)

    if order == "migration-last":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173"],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        app.add_middleware(_MigrationProbe)
    else:
        app.add_middleware(_MigrationProbe)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173"],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    return app


class _MigrationProbe:
    def __init__(self, app) -> None:  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope.get("type") == "http" and scope.get("path", "").startswith("/api/tasks"):
            await JSONResponse(
                status_code=503, content={"error": "migrating", "slice": 1}
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _probe_short_circuit() -> bool:
    # ⭐ **不挂任何中间件** —— 否则中间件会先拦掉请求，
    # 依赖根本没机会跑，测出来的是「中间件短路」而不是「依赖短路」。
    app = FastAPI()
    router = APIRouter(prefix="/api")

    @router.get("/tasks", dependencies=[Depends(_dependency)])
    def tasks():
        return _endpoint()

    app.include_router(router)
    client = TestClient(app)
    CALLED["endpoint"] = False
    CALLED["dependency"] = False
    resp = client.get("/api/tasks", headers={"Origin": "http://localhost:5173"})
    print(f"[短路] status={resp.status_code} body={resp.json()}")
    print(f"[短路] dependency 被调用={CALLED['dependency']} 端点被调用={CALLED['endpoint']}")
    return resp.status_code == 503 and not CALLED["endpoint"]


def _probe_cors_order() -> tuple[bool, bool]:
    results = {}
    for order in ("migration-last", "migration-first"):
        app = _build(order)
        client = TestClient(app)
        resp = client.get("/api/tasks", headers={"Origin": "http://localhost:5173"})
        has_cors = "access-control-allow-origin" in {k.lower() for k in resp.headers}
        results[order] = has_cors
        print(f"[CORS {order}] status={resp.status_code} 带 CORS 头={has_cors}")
    return results["migration-last"], results["migration-first"]


def main() -> int:
    ok_short = _probe_short_circuit()
    last, first = _probe_cors_order()
    print()
    print(f"依赖短路成立: {ok_short}")
    print(f"migration 后加(最外层) 带 CORS 头: {last}")
    print(f"migration 先加(最内层) 带 CORS 头: {first}")
    return 0 if ok_short and first else 1


if __name__ == "__main__":
    raise SystemExit(main())
