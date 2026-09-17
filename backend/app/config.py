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

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    应用配置类

    所有配置项自动从 .env 文件加载，支持类型转换和校验。
    在代码中使用: from app.config import settings; settings.DEEPSEEK_API_KEY
    """

    # pydantic-settings v2 的配置方式（替代已废弃的 class Config）
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # 忽略 .env 中多余的变量，避免启动报错
    )

    # ========== DeepSeek API ==========
    # 兼容 OpenAI SDK，所以用 OpenAI 兼容的配置方式
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # ========== Neo4j 图数据库 ==========
    NEO4J_URI: str = "bolt://localhost:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "password"

    # ========== ChromaDB 向量数据库 ==========
    CHROMA_PERSIST_DIR: str = "./data/chroma_db"

    # ========== 向量化生态服务（Infinity Docker）==========
    # 本地开发用 localhost，后端在 Docker 内用 http://infinity:7997
    EMBEDDING_API_URL: str = "http://localhost:7997"
    EMBEDDING_MODEL_NAME: str = "bge-m3"
    RERANK_API_URL: str = "http://localhost:7997"
    RERANK_MODEL_NAME: str = "bge-reranker"

    # ========== BM25 索引（进程内 rank_bm25 + jieba）==========
    BM25_INDEX_PATH: str = "./data/bm25_index.pkl"

    # ========== 代码仓路径（诊断 Agent 自动代码检索）==========
    # 默认指向 D:\kd-codeplace（本地 63 个仓库根目录）
    # 可通过环境变量 CODE_REPO_PATH 覆盖为其他路径
    CODE_REPO_PATH: str = "D:\\kd-codeplace"

    # ========== WeKnora 外部知识库（hybrid_search REST API）==========
    # WEKNORA_ENABLED=False 时不发起请求（关闭外部知识库）
    # WEKNORA_KB_IDS 逗号分隔多个 KB，每个都查一次
    WEKNORA_BASE_URL: str = "https://kb.kedongnet.com/api/v1"
    WEKNORA_API_KEY: str = "sk-WNAfIk40AogFcVNjSoX35Xq9iRNsAJCe2yZvdbFssyQ"
    WEKNORA_KB_IDS: str = "62005a7b-67d6-42d7-8a3d-b00cf2a12ccc,75af2507-4474-4c7c-a54a-81355f437d03,29d4229e-316e-4ee7-83f8-8790842d0756"
    WEKNORA_ENABLED: bool = True

    # ========== SQLite 对话历史 ==========
    SQLITE_PATH: str = "./data/conversations.db"

    # ========== 服务配置 ==========
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = True


# 全局单例 — 任何模块导入即可使用
settings = Settings()