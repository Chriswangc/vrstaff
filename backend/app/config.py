"""
================================================================
模块名: config.py
作用: 全局配置管理 — 从 .env 文件加载所有配置项

设计思路:
  1. 为什么用 pydantic-settings？
     → 类型安全 + 自动从 .env 加载 + 校验，比 os.getenv() 更可靠
  2. 为什么把配置集中在一个类？
     → 单一真相源，任何模块 import config 即可获取配置
  3. 为什么用 model_config 而不是 class Config？
     → pydantic-settings v2 中 class Config 已废弃，
       SettingsConfigDict 是官方推荐写法（有 IDE 补全和类型检查）
================================================================
"""

import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env 以 backend/ 目录为锚点(绝对路径), 不受启动 CWD 影响
_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"

# 定向注入: 仅把 JWT_SECRET_KEY 补进 os.environ (缺失时)。
# pydantic-settings 只喂自己的字段, 不写回 os.environ — 而 jwt_handler
# 直读 os.getenv("JWT_SECRET_KEY"), 不补这一步生产启动会失败。
# ⚠️ 不能全量 load_dotenv: 会把 .env 的 SQLITE_PATH 等写进 os.environ,
#    破坏测试通过 monkeypatch/settings 属性做的路径隔离 (真实踩坑)
_ENV_KV = dotenv_values(_ENV_PATH) if _ENV_PATH.exists() else {}
if _ENV_KV.get("JWT_SECRET_KEY") and not os.getenv("JWT_SECRET_KEY"):
    os.environ["JWT_SECRET_KEY"] = _ENV_KV["JWT_SECRET_KEY"]


class Settings(BaseSettings):
    """
    应用配置类

    所有配置项自动从 .env 文件加载，支持类型转换和校验。
    在代码中使用: from app.config import settings; settings.DEEPSEEK_API_KEY
    """

    # pydantic-settings v2 的配置方式（替代已废弃的 class Config）
    model_config = SettingsConfigDict(
        env_file=str(_ENV_PATH),
        env_file_encoding="utf-8",
        extra="ignore",  # 忽略 .env 中多余的变量，避免启动报错
    )

    # ========== DeepSeek API ==========
    # 兼容 OpenAI SDK，所以用 OpenAI 兼容的配置方式
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # ========== Neo4j 图数据库 ==========
    NEO4J_URI: str = "bolt://localhost:27687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "password"

    # ========== Milvus 向量数据库 (dev 分支新增) ==========
    # 容器/进程外独立运行的 Milvus standalone, gRPC 端口 19530
    MILVUS_HOST: str = "localhost"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION: str = "vrstaff_docs"

    # ========== 本地嵌入/重排模型 (sentence-transformers + FlagEmbedding 直调) ==========
    # 模型从 MODELS_DIR 加载, 不再走 HTTP 嵌入服务
    MODELS_DIR: str = "D:/vrstaff-data/models"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-m3"
    RERANK_MODEL_NAME: str = "BAAI/bge-reranker-v2-m3"
    # 无 CUDA 时强制 CPU, 否则默认 cuda
    EMBEDDING_DEVICE: str = "cpu"

    # ========== BM25 索引（进程内 rank_bm25 + jieba）==========
    BM25_INDEX_PATH: str = "D:/vrstaff-data/sqlite/bm25_index.pkl"

    # ========== 代码仓路径（诊断 Agent 自动代码检索）==========
    # 默认指向 D:\kd-codeplace（本地 63 个仓库根目录）
    # 可通过环境变量 CODE_REPO_PATH 覆盖为其他路径
    CODE_REPO_PATH: str = "D:\\kd-codeplace"

    # ========== WeKnora 外部知识库（hybrid_search REST API）==========
    # WEKNORA_ENABLED=False 时不发起请求（关闭外部知识库）
    # WEKNORA_KB_IDS 逗号分隔多个 KB，每个都查一次
    # ⚠️ 安全: API Key 必须从 .env 注入 (WEKNORA_API_KEY), 不在源码硬编码
    #    weknora_client.search_weknora() 会在 WEKNORA_ENABLED=True 时校验 Key 非空
    WEKNORA_BASE_URL: str = "https://kb.kedongnet.com/api/v1"
    WEKNORA_API_KEY: str = ""  # 必须从 .env 注入；weknora_client 启用时校验非空
    WEKNORA_KB_IDS: str = "62005a7b-67d6-42d7-8a3d-b00cf2a12ccc,75af2507-4474-4c7c-a54a-81355f437d03,29d4229e-316e-4ee7-83f8-8790842d0756"
    WEKNORA_ENABLED: bool = True

    # ========== SQLite 对话历史 ==========
    SQLITE_PATH: str = "D:/vrstaff-data/sqlite/conversations.db"

    # ========== LangGraph Checkpoint 持久化 (Phase 3) ==========
    # thread_id = conversation_id; 图状态 (含 messages) 跨请求持久化
    CHECKPOINT_DB_PATH: str = "D:/vrstaff-data/sqlite/checkpoints.db"

    # ========== 上传文档目录 ==========
    UPLOAD_DIR: str = "D:/vrstaff-data/uploads"

    # ========== 服务配置 ==========
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = True


# 全局单例 — 任何模块导入即可使用
settings = Settings()