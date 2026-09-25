"""
================================================================
模块名: main.py
作用: FastAPI 应用入口 — 挂载所有路由 + 中间件 + 启动事件

设计思路:
  1. 为什么用 lifespan 而不是 @app.on_event？
     → lifespan 是 FastAPI 推荐的异步生命周期管理方式，支持 async/await
  2. 为什么单进程托管 API + 前端？
     → Demo 简化部署，不需要 nginx 反向代理
================================================================
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings


# ============================================================
# 应用生命周期管理
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用启动/关闭时的回调
    
    启动时:
      - 确保数据目录存在
      - 连接 Neo4j（延迟到首次使用，避免阻塞启动）
      - 初始化 ChromaDB
    关闭时:
      - 清理资源（连接池等）
    """
    # 启动 (dev 分支: 所有数据目录改 D 盘, 业务代码在项目里, 数据在 D 盘)
    for d in (
        Path(settings.SQLITE_PATH).parent,
        Path(settings.UPLOAD_DIR),
        Path(settings.MODELS_DIR),
    ):
        d.mkdir(parents=True, exist_ok=True)

    # ⚠️ 安全 (P0-03): JWT Secret Key 启动时强制校验 (fail-fast)
    #   - 防止生产环境用默认 dev 密钥 → 攻击者可伪造任意 admin token
    try:
        from app.auth.jwt_handler import _get_secret_key
        secret = _get_secret_key()
        print(f"[VRstaff] JWT SECRET_KEY 校验通过 (长度={len(secret)})")
    except RuntimeError as e:
        print(f"[VRstaff] [FAIL] JWT_SECRET_KEY 校验失败: {e}")
        raise  # 启动失败, 拒绝服务

    print(f"[VRstaff] 服务启动 -> http://{settings.HOST}:{settings.PORT}")
    print(f"[VRstaff] Neo4j -> {settings.NEO4J_URI}")
    print(f"[VRstaff] Milvus -> {settings.MILVUS_HOST}:{settings.MILVUS_PORT}  collection={settings.MILVUS_COLLECTION}")
    print(f"[VRstaff] 模型目录 -> {settings.MODELS_DIR}")
    print(f"[VRstaff] SQLite -> {settings.SQLITE_PATH}")
    print(f"[VRstaff] 上传目录 -> {settings.UPLOAD_DIR}")

    # ⭐ 启动时自动初始化角色/权限/管理员账号
    try:
        from app.api.admin import seed_initial_admin
        initial_pwd = seed_initial_admin()
        if initial_pwd:
            print(f"[VRstaff] 默认 admin 已创建, 初始密码: {initial_pwd}")
        else:
            print("[VRstaff] admin 已存在, 跳过 seed")
    except Exception as e:
        print(f"[VRstaff] seed_initial_admin 失败 (非致命): {e}")

    # 启动时确保 documents 表存在，避免 dashboard/stats 在空库时 500
    try:
        from app.ingestion.ingest import _ensure_documents_table
        _ensure_documents_table()
        print("[VRstaff] documents 表已就绪")
    except Exception as e:
        print(f"[VRstaff] documents 表初始化失败 (非致命): {e}")

    yield
    
    # 关闭
    print("[VRstaff] 服务关闭")


# ============================================================
# FastAPI 应用实例
# ============================================================

app = FastAPI(
    title="VRstaff — 企业智能客服 Agent 系统",
    description="基于 LangGraph 的 9 Agent 智能客服系统",
    version="1.0.0",
    lifespan=lifespan,
)

# ============================================================
# CORS 中间件 — 允许前端跨域访问
# ============================================================

app.add_middleware(
    CORSMiddleware,
    # SPEC 4.7: 从 ["*"] 收紧为白名单, 避免任何来源都能调 API
    # 生产环境按前端部署域名配置 (环境变量 CORS_ALLOWED_ORIGINS, 逗号分隔)
    allow_origins=[
        "http://localhost:5173",   # Vite dev 默认端口
        "http://localhost:3000",   # 备用端口
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=False,        # JWT 走 Authorization header, 无需 cookie
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# 路由注册
# ============================================================

# 健康检查
@app.get("/api/health")
async def health_check():
    """
    健康检查端点

    真实探测各组件连通性（而不是返回写死的 "connected"）：
      - Neo4j: verify_connectivity() 做一次轻量握手
      - ChromaDB: heartbeat() 确认客户端可用
      - LLM: 检查 API Key 是否已配置
    任一存储组件异常 → 整体状态 degraded
    """
    neo4j_status = "connected"
    try:
        from app.kg.queries import get_neo4j_driver
        get_neo4j_driver().verify_connectivity()
    except Exception as e:
        neo4j_status = f"error: {type(e).__name__}"

    chroma_status = "connected"
    try:
        # dev 分支: ChromaStore 实际是 MilvusStore, 用 health_check() 探测
        from app.retrieval.chroma_store import get_chroma_store
        if not get_chroma_store().health_check():
            chroma_status = "error: unreachable"
    except Exception as e:
        chroma_status = f"error: {type(e).__name__}"

    llm_status = "available" if settings.DEEPSEEK_API_KEY else "not_configured"

    overall = (
        "healthy"
        if neo4j_status == "connected" and chroma_status == "connected"
        else "degraded"
    )

    return {
        "status": overall,
        "neo4j": neo4j_status,
        "milvus": chroma_status,
        "llm": llm_status,
    }


# 对话 API（延迟导入，避免循环依赖）
from app.api import chat, conversation, feedback
from app.api import documents, graph
from app.api import weknora
from app.api import auth as auth_api
from app.api import admin as admin_api
from app.api import extensions as extensions_api
from app.api import dashboard as dashboard_api
from app.api import traces as traces_api
app.include_router(chat.router)
app.include_router(conversation.router)
app.include_router(feedback.router)
app.include_router(documents.router)
app.include_router(graph.router)
app.include_router(weknora.router)
app.include_router(auth_api.router)
app.include_router(admin_api.router)
app.include_router(extensions_api.router)
app.include_router(dashboard_api.router)
app.include_router(traces_api.router)


# ============================================================
# 直接运行入口
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
    )