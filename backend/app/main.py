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
    # 启动
    data_dir = Path("./data")
    data_dir.mkdir(exist_ok=True)
    
    chroma_dir = Path(settings.CHROMA_PERSIST_DIR)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"[VRstaff] 服务启动 -> http://{settings.HOST}:{settings.PORT}")
    print(f"[VRstaff] Neo4j -> {settings.NEO4J_URI}")
    print(f"[VRstaff] ChromaDB -> {settings.CHROMA_PERSIST_DIR}")
    print(f"[VRstaff] SQLite -> {settings.SQLITE_PATH}")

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
        # 复用 ChromaStore 单例：直接 PersistentClient 会因 Settings 不同
        # 与 chroma_store 冲突（"already exists with different settings"）
        from app.retrieval.chroma_store import get_chroma_store
        get_chroma_store().client.heartbeat()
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
        "chromadb": chroma_status,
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