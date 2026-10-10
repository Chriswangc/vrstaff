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

    # ========== LLM 供应商（通用层）==========
    # 换厂商只改这层, 业务代码一行不动。预设见 app/utils/llm.py 的 LLM_PROVIDERS。
    # LLM_PROTOCOL:
    #   openai    → 用 langchain_openai.ChatOpenAI (零新增依赖, bind_tools/
    #               with_structured_output/astream_events 全部原生可用)
    #   anthropic → 用 langchain_anthropic.ChatAnthropic (需额外 pip install)
    # ⚠️ MiniMax 国内站用 api.minimax.cn/v1, 国际站用 api.minimax.io/v1
    LLM_PROVIDER: str = "minimax"
    LLM_PROTOCOL: str = "openai"
    # 通用 key。留空时自动回落到 DEEPSEEK_* (兼容旧配置, 不会突然断线)
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""   # 留空 = 用 provider 预设的 base_url
    LLM_MODEL: str = ""      # 留空 = 用 provider 预设的 model
    # ⚠️ MiniMax 把 thinking token 计入 max_tokens 上限, 设小了会
    #    stop_reason=max_tokens 且无文本输出。2048 偏小, 默认给 8192。
    LLM_MAX_TOKENS: int = 8192
    LLM_TEMPERATURE: float = 0.1
    # 思考块处理 (MiniMax 特有):
    #   off    → 请求带 thinking:{type:disabled}, 模型不思考。更快更省, 且避开
    #            "多轮工具调用必须回带 reasoning_details" 的坑。
    #   split  → 请求带 reasoning_split=true, 思考内容分离到 reasoning_details,
    #            正文 content 保持干净。
    # ⚠️ 不管选哪个, 都不设 extra_body 的话 content 会以 "<think>..." 开头,
    #    而 langchain 的 with_structured_output 默认走 json_schema 严格模式,
    #    MiniMax 不支持 response_format → 必然解析失败。两个都要设。
    LLM_THINKING: str = "off"   # off | split
    # with_structured_output 的实现方式。MiniMax 只支持 function_calling。
    LLM_STRUCTURED_METHOD: str = "function_calling"

    # ========== DeepSeek API（保留: provider 预设 + 旧配置回落）==========
    # 兼容 OpenAI API，所以用 OpenAI 兼容的配置方式
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # ========== Neo4j 图数据库 ==========
    NEO4J_URI: str = "bolt://localhost:27687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "password"
    # ⚠️ 连接超时必须显式配置: 驱动默认无超时, Neo4j 不可达时每实体重试
    #    24~30s (entity_linker 实测), 3 实体最坏拖死请求路径 70~180s。
    #    connection_timeout = TCP 建连; acquisition_timeout = 从连接池取连接。
    NEO4J_CONNECTION_TIMEOUT: float = 3.0
    NEO4J_CONNECTION_ACQUISITION_TIMEOUT: float = 5.0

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

    # ========== 重排服务地址 ==========
    # ⚠️ 这个字段曾**根本不存在**, 而 retrieval/reranker.py 在读它 ——
    # 于是每次重排都抛 AttributeError, 被 graph_rag 的降级分支吞掉,
    # 结果是拿 RRF 原始顺序直接生成答案 (少了一层精排), 界面完全看不出异常。
    # 判别特征: 检索日志里出现 "重排服务不可用 ... 'Settings' object has no
    # attribute 'RERANK_API_URL'"。
    # 嵌入 (bge-m3) 已迁到进程内本地推理, 不再需要 EMBEDDING_API_URL。
    RERANK_API_URL: str = "http://localhost:7997"
    # ⭐ 重排候选上限 (2026-10-01): CPU cross-encoder 对 20 对打分典型 1-4s,
    #   全部发生在答案 LLM 开始之前 (计入 TTFT)。精排只对进入 prompt 的头部
    #   候选有意义, 尾部本来就会被 top_k 截掉 —— 收紧到 10, 黄金集回归观察质量。
    RERANK_TOP_N: int = 10

    # ========== BM25 索引（进程内 rank_bm25 + jieba）==========
    BM25_INDEX_PATH: str = "D:/vrstaff-data/sqlite/bm25_index.pkl"

    # ========== 领域配置 ==========
    # 启动期选定的 DomainProfile（见 app/domain/）。加载或校验失败 = 进程起不来,
    # **不降级**回落到硬编码默认值 —— 那等于泛化没做, 只是多包了一层。
    DOMAIN_PROFILE: str = "it_support"

    # ========== 数字员工任务域 ==========
    # 常驻调度器: 开启后 lifespan 起 asyncio 循环, 每 N 秒跑一轮
    # "到期任务入队 + 排空执行 + 过期审批清扫"(tasks/runner.run_due_tasks)。
    # ⚠️ 默认**关**: 测试与演示场景要确定性; 生产/无人值守演示置 True。
    #   关闭时等价能力 = 外部 cron 定期打 POST /api/tasks/hooks/scan。
    TASK_SCHEDULER_ENABLED: bool = False
    TASK_SCHEDULER_INTERVAL_SECONDS: int = 60
    # 转交时机策略(计划 §2.4 的"策略"半边): off = 不转交(机制默认);
    # llm = 员工作答后用一次 LLM 判定"本任务是否属于本岗位", 不属于则从
    # handoff_targets 里挑一个。判定失败/不确定一律不转交(安全侧)。
    EMPLOYEE_HANDOFF_STRATEGY: str = "off"  # off | llm

    # ========== 文本分块（可插拔策略，见 app/chunking/）==========
    # 默认值与重构前 chunker.py 的模块常量逐字一致, 保证换策略是纯重构
    CHUNK_STRATEGY: str = "sliding_window"
    CHUNK_SIZE: int = 500
    # ⭐ CHUNK_SIZE_UNIT 不可省: 现状是**字符级**。中文 500 字 ≈ 500-800
    #   bge-m3 token, 同一个数字在两种单位下产出的块大小差 ~1.5 倍。
    #   单位不声明 → 将来切 token 时"500"静默变成大 1.5 倍的块,
    #   表现为"换了嵌入模型以后召回质量下降", 且没有任何报错。
    CHUNK_SIZE_UNIT: str = "char"
    CHUNK_OVERLAP: int = 100
    # 边界搜索下界: 只在窗口末端的 30% 内找断点, 否则文档开头一个空行
    # 就会把第一块切得只剩几十字
    CHUNK_BOUNDARY_RATIO: float = 0.7
    # 边界优先级表: 前 n-1 项为段落/换行分隔符, 末项为句读字符集
    CHUNK_BOUNDARY_SEPARATORS: list[str] = ["\n\n", "\n", "。；;.!？?"]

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
    # 单 KB 请求超时 (秒)。WeKnora 是可降级的增强源, 不值得为其阻塞检索路
    # (旧默认 30s × 3 KB 串行 = 最坏 90s 全部计入 TTFT; 现已并发 + 缺省 8s)
    WEKNORA_TIMEOUT: float = 8.0

    # ========== 决策模型 System One (百炼 decision-model-preview)==========
    # 一次前向返回 分类/是非判断/评分 + 概率分布 + 置信度, 不生成文本。
    # JUDGMENT_ENABLED=False 时所有判定代码路径完全不进入, 生产行为与接入前一致。
    # ⚠️ 安全: API Key 必须从 .env 注入 (DASHSCOPE_API_KEY), 不在源码硬编码
    # ⚠️ 定价: 百炼该模型当前「限时免费」, 限额 (1200 RPM / 2M TPM) 才是真瓶颈
    JUDGMENT_ENABLED: bool = False
    DASHSCOPE_API_KEY: str = ""
    # ⚠️ 端点三段式: {WorkspaceId}.cn-beijing.maas.aliyuncs.com + /compatible-mode/v1/systemone
    #    只写到 /compatible-mode/v1 会 404 —— 那是 OpenAI 兼容基址, 不是 System One 端点。
    # ⚠️ WorkspaceId 形如 ws-xxxx (与 key 前缀 sk-ws- 对应), 不是纯数字。
    JUDGMENT_ENDPOINT: str = (
        "https://ws-h541hh4dj5xhyyr6.cn-beijing.maas.aliyuncs.com"
        "/compatible-mode/v1/systemone"
    )
    # ⚠️ 模型是 preview 别名, 无版本号可钉 — 换版本只改这里, 不改代码
    JUDGMENT_MODEL: str = "decision-model-preview"
    JUDGMENT_TIMEOUT: float = 10.0
    JUDGMENT_MAX_RETRIES: int = 2  # 仅针对 429 / 5xx; 400/422 视为代码 bug 不重试
    # 官方建议单请求问题数 <= 16 (延迟随问题数近线性增长)
    JUDGMENT_MAX_QUESTIONS_PER_CALL: int = 16
    # 无 key 时走 fixture 回放而非报错, 让 L5 教学层与单测离线可跑
    JUDGMENT_OFFLINE: bool = True
    # 录制模式: 有 key 时真实调用并把响应存档到 data/decision_fixtures/
    JUDGMENT_RECORD: bool = False

    # 各切入点独立开关 (总开关 JUDGMENT_ENABLED 关闭时它们一律无效)
    JUDGMENT_INTENT_ENABLED: bool = False
    JUDGMENT_RAG_GATE_ENABLED: bool = False
    JUDGMENT_GUARDRAIL_ENABLED: bool = False
    JUDGMENT_JUDGE_ENABLED: bool = False
    JUDGMENT_TOOL_DISPATCH_ENABLED: bool = False
    # 段落门控只对重排后前 N 段打分 — 8 段 = 8 次请求, 是 RPM 预算的主要消耗方
    JUDGMENT_RAG_GATE_TOP_N: int = 8

    # ========== SQLite 对话历史 ==========
    SQLITE_PATH: str = "D:/vrstaff-data/sqlite/conversations.db"

    # ========== LangGraph Checkpoint 持久化 (Phase 3) ==========
    # thread_id = conversation_id; 图状态 (含 messages) 跨请求持久化
    CHECKPOINT_DB_PATH: str = "D:/vrstaff-data/sqlite/checkpoints.db"

    # ========== 上传文档目录 ==========
    UPLOAD_DIR: str = "D:/vrstaff-data/uploads"

    # ========== 数字员工工作区根 (read/write/edit/bash 沙箱) ==========
    # workspace_server / shell_server 路径校验的根。任何文件操作必须落在此目录下
    # (拒绝绝对路径 / 含 .. / symlink 逃逸, 见 mcp_servers/_workspace.py)。
    # 演示期固定默认; 生产应经环境变量指向受控目录。
    WORKSPACE_DIR: str = "D:/vrstaff-data/workspace"

    # ========== 初始化管理员 ==========
    # ADMIN_SEED_PASSWORD 为空时, 首次启动生成随机密码并打印一次 (生产推荐)。
    # 本地开发可在此设为固定密码 —— 从 .env 注入, **不要写进源码**, 否则凭据会进 git。
    # ⚠️ 该密码只在 users 表为空时生效; 改它不会重置已存在的账号密码。
    #    要改已存在账号的密码, 走 PATCH /api/auth/me/password 或直接改库。
    ADMIN_SEED_PASSWORD: str = ""

    # ========== 服务配置 ==========
    HOST: str = "0.0.0.0"
    # ⚠️ 必须是 18000, 不能是 8000:
    #   - start.sh 的 BACKEND_PORT=18000 (8000 在 Windows/WSL2 上被 socket 权限锁)
    #   - frontend/vite.config.ts 的代理写死 http://localhost:18000
    #   写成 8000 会导致"后端起来了但前端连不上", 而直连 :8000 自测却完全正常,
    #   极易误判成"已修好"。本项目踩过: 修复打在一个前端根本不连的进程上。
    PORT: int = 18000
    DEBUG: bool = True
    # ========== 热重载 ==========
    # ⚠️ 必须与 DEBUG 分开, 不能用 `reload=settings.DEBUG`:
    #   本项目把 bge-m3 嵌入 + bge-reranker 两个 ~2GB 模型**进程内**加载,
    #   reload 每次改代码都要重载它们 → 内存峰值翻倍、启动要几十秒,
    #   内存紧张时还会把 Docker 里的 Neo4j 一起拖死 (实测容器被杀、
    #   FreeRAM 只剩 224MB, 检索全线报 "依赖不可达")。
    #   DEBUG 只该控制"额外调试信息", 是否热重载是独立决策。
    #   本机/生产默认关: 改完代码手动重启更稳; 纯前端改动用不上它。
    RELOAD: bool = False


# 全局单例 — 任何模块导入即可使用
settings = Settings()
