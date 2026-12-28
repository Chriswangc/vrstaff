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
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env 以 backend/ 目录为锚点(绝对路径), 不受启动 CWD 影响
_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"

# 定向注入: 仅把 JWT_SECRET_KEY 补进 os.environ (缺失时)。
# pydantic-settings 只喂自己的字段, 不写回 os.environ — 而 jwt_handler
# 直读 os.getenv("JWT_SECRET_KEY"), 不补这一步生产启动会失败。
# ⚠️ 不能全量 load_dotenv: 会把 .env 的 SQLITE_PATH 等写进 os.environ,
#    破坏测试通过 monkeypatch/settings 属性做的路径隔离 (真实踩坑)
_ENV_KV = dotenv_values(_ENV_PATH) if _ENV_PATH.exists() else {}
_jwt_from_env = _ENV_KV.get("JWT_SECRET_KEY")
if _jwt_from_env and not os.getenv("JWT_SECRET_KEY"):
    os.environ["JWT_SECRET_KEY"] = _jwt_from_env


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
    # OpenAI 兼容端点的推理强度（如 "none" / "low" / "medium" / "high"）。
    # 留空 = 请求里不带该字段（走端点默认）。
    # ⚠️ 部分推理模型 / 兼容代理不显式传 reasoning_effort="none" 时只吐思考内容、
    #    流式正文 content 为空（实测 qwen3.5 代理）⇒ 这类端点把它设为 none。
    #    它不是 MiniMax 私有参数，任何 OpenAI 兼容端点都认这个标准字段。
    LLM_REASONING_EFFORT: str = ""
    # with_structured_output 的实现方式。MiniMax 只支持 function_calling。
    LLM_STRUCTURED_METHOD: str = "function_calling"

    # ========== 独立评审套件（质量闭环 M4，决策 D5）==========
    # 评审员与执行侧**分别配置**：REVIEW_LLM_PROVIDER 留空 ⇒ 评审套件不可用
    # （显式报错，不偷偷拿执行侧模型给自己打分）。
    # REVIEW_LLM_PROVIDER 命中 LLM_PROVIDERS 预设时取其 protocol/base_url/model，
    # 下面几项**逐项覆盖**。
    # ⚠️ 密钥只认 REVIEW_LLM_API_KEY，**永不回落 LLM_API_KEY**：回落会让「独立评审」
    #    在没人察觉的情况下退化成「同一个模型给自己打分」，而产物上还写着"已评审"。
    REVIEW_LLM_PROVIDER: str = ""
    REVIEW_LLM_MODEL: str = ""         # 留空 = 用 provider 预设的 model
    REVIEW_LLM_API_KEY: str = ""
    REVIEW_LLM_BASE_URL: str = ""      # 留空 = 用 provider 预设的 base_url
    REVIEW_LLM_TEMPERATURE: float = 0.0

    # ========== LLM 韧性（主模型出口）==========
    # ⚠️ 此前 utils/resilience.py 的限流/熔断/超时**只接在判定模型**上
    #   (decision_client.py), 主 LLM 出口 (utils/llm.py::_build_openai)
    #   不传 timeout/max_retries → 走 OpenAI SDK 默认值 (超时 ~600s、2 次重试),
    #   且没有任何熔断。上游挂死时能把一个请求拖到分钟级, 而且没有"快速失败"的闸。
    #   这三项让主出口与判定模型同款纪律 (同一份 utils/resilience.py 实现)。
    LLM_TIMEOUT: float = 60.0
    # ⚠️ 重试用 SDK 自带的 max_retries, **不要手写重试**: 手写重试会在
    #   "已经吐过 token 之后"重放 → 答案重复。SDK 的重试发生在 HTTP 层、
    #   尚未开始流式之前, 语义正确。
    LLM_MAX_RETRIES: int = 2
    # 熔断: 连续失败达阈值 → OPEN (快速失败); 等恢复窗口 → HALF_OPEN 放一次探测
    LLM_CIRCUIT_FAILURE_THRESHOLD: int = 5
    LLM_CIRCUIT_RECOVERY_TIMEOUT: float = 30.0
    # 限流 (0 = 不限流)。⚠️ 与判定模型的配额**完全独立** —— 判定模型是百炼
    #   1200 RPM 的独立配额, 两者混用会互相误伤 (一方打满把另一方也掐掉)。
    LLM_RATE_LIMIT_RPM: int = 0
    # token 口径: 流式下 OpenAI 兼容端点默认不回 usage → 只能按字符数估算。
    #   True = 请求 include_usage 拿精确值; 端点不支持时**自动回退**到估算,
    #   并在 span 的 meta.token_source 里标注口径 (估算值不许冒充精确值)。
    LLM_INCLUDE_USAGE: bool = True
    # 单价 (每百万 token)。0 = 未配置 → 前端显示"未配置单价", **不编造金额**。
    LLM_INPUT_PRICE_PER_MILLION: float = 0.0
    LLM_OUTPUT_PRICE_PER_MILLION: float = 0.0
    # 计价币种 (只影响前端显示符号, 不做汇率换算)。
    LLM_PRICE_CURRENCY: str = "CNY"

    # ⚠️ 2026-12-07 切片 2 · 2e（删除清单）：**Supervisor 编排三件套**
    #   （`SUPERVISOR_MAX_HOPS` / `SUPERVISOR_DIRECT_MIN_CONFIDENCE` /
    #   `SUPERVISOR_DIRECT_ROUTE_ENABLED`）与**主管↔员工咨询回环两件套**
    #   （`CHIEF_CONSULT_ENABLED` / `CHIEF_CONSULT_MAX_ROUNDS`）**已删除**：
    #   它们服务的旧编排（`app/graph/` + `app/agents/`）已整体退役 ⇒ 这些旋钮
    #   在 `app/` 下**零读者**（规约决策 70：随功能同生共死）。
    #   ⭐ 委派专家的**现行**口径 = 包的 `agents[].can_dispatch`（主管可委派白名单）
    #     + 内核 `dispatch_to_agent` 工具（见 `app/agent/tools/builtin.py`）——
    #     它不读任何 config 旋钮。
    #
    # ⚠️ `DIAGNOSTIC_ROUND_TIMEOUT` / `DIAGNOSTIC_TOTAL_TIMEOUT`
    #   （诊断取证的两道墙钟闸）已随旧诊断 ReAct 链删除：无消费者
    #   （规约决策 70：随功能同生共死）。内核的工具步预算用的是
    #   `AGENT_MAX_TOOL_STEPS` + `HARNESS_MAX_TOOL_CALLS_PER_STEP`。

    # ========== 旧员工侧 ReAct 循环（deepagents 路径）墙钟预算 ==========
    # ⚠️ 消费口径（现状）：旧 ReAct 路径已随四层重构删除；这四个值目前仅被
    #   `app/observability/tool_span.py` 当作「单轮预算阈值」计量口径读取
    #   （`budget_exceeded` 判定），`tests/observability/test_tool_span_metering.py`
    #   与 `tests/test_mcp_stdio_timeout.py` 仍钉着它们的数值约定。
    # ⚠️ 为什么单独一份：排障取证是"取证"（工具重、单轮可能到 10s+），
    #   员工侧是"带 MCP 工具回答业务问题"（轮数更少、单轮更短）——
    #   同一把尺子量两件事会把合法的员工问答误杀。
    #
    # ⭐ 口径按实测定（2026-12-03 · QA 评审用生产 agent_traces 的 391 条 llm span 校准）:
    #   llm span 实测 p50 1.43s / p90 4.04s / p99 13.49s
    #   · 8 轮 × p90 ≈ 32s ⇒ **总预算 45s 会在第 7~8 轮把合法任务掐断** ⇒ 上调
    #   · 单轮 T = 30s（与诊断侧同一把尺子）：p99 模型(13.5s)下仍给工具留 ~16s
    #   · 单轮闸的真正职责: **掐断挂死的 MCP 工具**（其默认超时 300s，见
    #     app/agent/tools/mcp_client.py）⇒ 30s 相当于把它提前 10 倍
    # ⭐ 总预算取 **60s**（QA 评审建议 75s，这里取更紧的一个，理由三条）:
    #   1) 8 轮 × p90(4.04s) ≈ 32s ⇒ 60s 仍有 ~1.9 倍余量，合法任务不会被掐断
    #      （45s 只有 1.4 倍 ⇒ 那就是 QA 指出的"第 7~8 轮误杀"）
    #   2) 8 轮 × 30s = 240s ⇒ 60s 让总闸真正有牙（不是摆设）
    # ⚠️ 别再拿"前端等待窗口 180s"当依据（QA 评审纠正）: 180s 是 **Playwright 的
    #   断言超时**，生产前端**没有**答案超时（只有用户主动停止的 AbortController）⇒
    #   真正的约束是"单轮闸 < MCP 工具默认超时 300s"与"总预算 < 轮数×单轮"。
    # ⚠️ 工具侧耗时**目前零实测**（agent_traces 里 kind='tool' 行数 = 0）⇒
    #   30s/60s 里的工具那一半是**推断**，不是实测口径（待补工具 span 后再校准）。
    EMPLOYEE_AGENT_ROUND_TIMEOUT: float = 30.0
    EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 60.0

    # ⚠️ `DEEPAGENTS_PRELOAD_ENABLED`（深度代理导入预热开关）**已随旧编排删除**：
    #   它服务的 `app/agents/deep_employee.py` 与 `app/main.py::_start_deepagents_warmup`
    #   都不在了 ⇒ 留下这个开关就是一个**假旋钮**（改了没有任何效果）。

    # ========== 旧普通员工路径（BaseEmployeeAgent._run_tool_loop）墙钟预算 ==========
    # ⚠️ 消费口径（现状）：旧 ReAct 路径已随四层重构删除；这两个值目前仅被
    #   `app/observability/tool_span.py` 读取（单轮预算计量阈值），与
    #   `EMPLOYEE_AGENT_*` 一起写进 tool span 的 meta 字段。
    EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT: float = 30.0
    EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT: float = 60.0


    # ⭐ 连续未解决转人工阈值(轮) (SPEC orchestration-review-fix-spec S4 · B6):
    #   safety 的"连续 N 轮未解决 → 追加转人工提示"原来是裸字面量 `>= 3`。
    #   它是产品可调的体验阈值(调低更早移交人工, 调高更晚), 所以进 config
    #   唯一可调面; 观测口径类的数字(引用率 0.5 等)则留在模块常量 ——
    #   全塞 config 会把可调面撑成第二真相源。
    UNRESOLVED_TRANSFER_THRESHOLD: int = 3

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
    # ⚠️ 单次 Cypher **执行**的软预算(秒)。2026-10-19 浏览器级回归加的:
    #   overview 大盘实测在骨架屏上停了很久, 而 health 报 neo4j=connected
    #   (verify_connectivity 只验握手, 不代表查询跑得动)。
    #   ⚠️ 它**不是** neo4j 驱动的配置项 —— 本项目装的 5.28.6 上
    #   `max_transaction_execution_time` 会抛 `ConfigurationError: Unexpected
    #   config keys`, 整个驱动都建不起来(实测)。所以这里只作为
    #   **应用层**的看门狗预算, 由调用点显式使用, 不传给驱动。
    NEO4J_QUERY_BUDGET: float = 10.0

    # ========== PostgreSQL（业务库 + 向量库 + checkpointer）==========
    # ⭐ 切片 5：SQLite → PostgreSQL、Milvus → pgvector。
    #   向量表（chunks，带 vector 列）与 19 张业务表在**同一个库**里，
    #   checkpointer 也用同一个库（LangGraph 自带 checkpoints 系列表）。
    # ⇒ 三者同生共死：pg 不可用 = 整体不可用（不再是"向量路单独降级"）。
    #
    # ⚠️ DSN 里带凭据 —— 生产必须用环境变量注入，**不要**写进仓库。
    #   compose 里的容器内 DSN 用服务名 `postgres`；本机开发用 localhost:15432。
    PG_DSN: str = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"
    #: 同步业务池 / 异步 checkpointer 池的连接数上下限
    PG_POOL_MIN: int = 1
    PG_POOL_MAX: int = 8
    #: 单次数据库操作的软预算(秒)。与 NEO4J_QUERY_BUDGET / MILVUS_QUERY_BUDGET
    #   同款：**应用层**看门狗，不是驱动配置项。
    #:   为什么需要: PG 不可达时 psycopg 的连接/查询超时可能很长,
    #:   没有这道闸 ⇒ 请求路径整个挂死, 而所有 except 降级分支都成了死代码。
    PG_QUERY_BUDGET: float = 10.0

    # ========== 运行时数据根 (单一真相源) ==========
    #: 下列运行时路径全部由它派生:
    #:   MODELS_DIR / BM25_INDEX_PATH / UPLOAD_DIR / WORKSPACE_DIR
    #:
    #: ⚠️ 为什么要有这个: 这 4 个路径原先各自硬编码 "D:/vrstaff-data/...",
    #:   而 docker-compose.yml 里的 bind mount 也各写一份 D: —— 两份真相源。
    #:   改存储位置时**只改一半**的后果是分裂脑: 容器写 C:、后端读 D:,
    #:   症状是"数据导入了但检索恒空"(本项目已有同族事故: BM25 索引写 A 读 B,
    #:   seed 打印"已保存"但检索 0 条)。
    #:
    #: ⚠️ 派生只在对应字段**未被显式设置**时生效: 显式设置(环境变量 / .env /
    #:   构造参数)优先, 单个字段仍可单独覆盖。
    #:
    #: ⚠️ 这个盘必须是**稳定的本地盘**。实测(2026-10-20): 数据目录放在会复位的
    #:   USB 外接盘上时, 读操作"永不返回"而不是抛异常, 于是:
    #:     - 后端读模型权重 / BM25 索引同样挂死, except 降级分支全成死代码
    #:   换盘只改这一个变量: VRSTAFF_DATA_DIR=C:/vrstaff-data
    VRSTAFF_DATA_DIR: str = "D:/vrstaff-data"

    # ========== 本地嵌入/重排模型 (sentence-transformers + FlagEmbedding 直调) ==========
    # 模型从 MODELS_DIR 加载, 不再走 HTTP 嵌入服务
    MODELS_DIR: str = "D:/vrstaff-data/models"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-m3"
    RERANK_MODEL_NAME: str = "BAAI/bge-reranker-v2-m3"
    # 无 CUDA 时强制 CPU, 否则默认 cuda
    EMBEDDING_DEVICE: str = "cpu"

    # ========== 模型加载时间预算 (2026-10-19 外接盘故障实测) ==========
    #: 嵌入/重排是 2GB 级本地权重, 冷加载实测 ~20s。
    #: 预算的意义不是"快", 而是**到点就放弃**: 模型目录可能在不稳定的介质上
    #: (实测: 外接 USB 盘链路复位时, 读 16MB 权重要 16.8 分钟)。那种情况下
    #: "加载不出来"表现为**永不返回**而不是抛异常 —— 于是调用方的 except
    #: 降级分支永远不触发, 检索请求整个挂死 (三路召回的线程池 shutdown(wait=True)
    #: 会跟着一起等)。
    #: 这里给加载本身一个预算, 超时即判定"模型不可用", 让上层按既有契约降级:
    #: 向量路标记 failed, BM25/图谱继续作答。
    MODEL_LOAD_BUDGET_SECONDS: float = 120.0
    #: 加载失败后的重试冷却: 失败一次就再起一个线程去读 2GB 权重, 而卡死的
    #: 线程不会被回收 (它卡在内核 I/O 里, 连进程都杀不掉) —— 每个泄漏线程
    #: 约占 1GB 内存。冷却期内直接快速失败, 不再重复起线程。
    MODEL_LOAD_RETRY_COOLDOWN_SECONDS: float = 300.0

    # ========== 模型加载闸门 (2026-10-23, 批次 7-I) ==========
    #: ⭐ 加载**只有一条路径**: 启动期预加载(warmup_models)。
    #:   请求路径**不再加载模型** —— 它只取预加载的结果。
    #:
    #: 为什么: 懒加载的代价不是"慢一点", 而是"**在坏介质上永不返回**":
    #:   模型目录在一条会复位的 USB 盘上时, 读 2GB 权重的表现是**永不返回**
    #:   而不是抛异常 ⇒ 调用方的 except 降级分支成了死代码 ⇒ 整个请求挂死
    #:   (2026-10-19 实测; 2026-10-22 E2E 那一轮更是冻了 42 分钟)。
    #:   把加载收敛到启动期(有预算、有冷却、失败即粘住), 请求路径就只剩
    #:   "拿一个已经就绪的模型" —— 降级路径重新变成活代码。
    #:
    #: 关掉它 = 启动期不预加载(只剩"按需加载"这一条路, 见下)。
    MODEL_PRELOAD_ENABLED: bool = True
    #: 逃生舱: 请求路径是否被允许**按需加载**模型。
    #: ⚠️ 默认**关** —— 打开它等于把"请求路径会加载模型"这件事重新引回来。
    #:   它的用途是三类明确场景:
    #:     · 单元测试(要单独验证"加载预算/冷却"这两个机制)
    #:     · E2E(显式关预热, 但向量路仍需可用)
    #:     · 诊断脚本(不想等整个服务启动)
    #:   两个开关都关 ⇒ **没有任何路径能加载模型** ⇒ 向量检索永久不可用
    #:   ⇒ 启动期 fail-fast(见 app/main.py 的模型闸门硬闸)。
    MODEL_LOAD_ON_REQUEST: bool = False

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

    # ⭐ 重排能力开关 (2026-10-22, 批次 7-H): 关闭后重排模型**完全不被加载**
    #   (连线程都不起), 检索走 RRF 原始顺序保序降级。默认 True = 零行为变化。
    #
    #   为什么需要它 (E2E 隔离环境实测):
    #     重排是进程内加载的 ~2.2GB cross-encoder, 冷加载时 torch 反序列化
    #     会**长时间独占 GIL** ⇒ 事件循环被饿死。实测: watchdog 的 120s 预算
    #     早就到期了, 但主线程**拿不到 GIL** 连那行"降级"日志都打不出来,
    #     整个请求冻了 **42 分钟**, 审批 POST 排队到 600s 读超时。
    #     ⇒ 在内存受限的隔离环境(E2E)里, "不加载"是唯一可靠的降级;
    #     watchdog 的时间预算对**GIL 被霸占**的重活**无效**(它只放弃等待,
    #     不中断阻塞, 而放弃之后连降级逻辑都要排队等 GIL)。
    #
    #   ⚠️ 关掉它 = 整层精排缺失(检索质量降级), 但这是**显式**的降级:
    #     graph_rag 会打 "重排服务不可用, 保持 RRF 顺序", 不会静默假装排过。
    RERANK_ENABLED: bool = True

    # ========== BM25 索引（进程内 rank_bm25 + jieba）==========
    BM25_INDEX_PATH: str = "D:/vrstaff-data/sqlite/bm25_index.pkl"
    # ⚠️ BM25 索引**加载**的软预算(秒)。与 NEO4J_QUERY_BUDGET / PG_QUERY_BUDGET
    #   同款的应用层看门狗: 索引文件在 D: 上(外接盘), 链路复位时读它会
    #   **永不返回**而不是抛异常 → 检索请求整个挂死, except 降级分支成死代码。
    #   超时即按"索引不可用"降级(关键词路标记故障, 其余路继续作答)。
    BM25_INDEX_LOAD_BUDGET: float = 15.0

    # ========== MCP 工具源 ==========
    # ⚠️ MCP 的 tools/list 软预算/缓存 TTL(秒)。
    #   stdio 模式下**每次** tools/list 都要**拉起一个子进程**(实测每个 server
    #   ~1.2s, 6 个内置 server ≈ 7s) —— 不缓存的话, 每次发现都要付这份钱。
    #   所以工具列表按**连接参数指纹**缓存 TTL 秒, 供"注册中心发现"与
    #   "工具调用前的 tools/list"**共享同一份** —— 一次发现, 两处用。
    #   拓展页的「测试」按钮走**不缓存**的探活(用户就是要看此刻的真实状态)。
    MCP_TOOL_DISCOVERY_TTL: float = 300.0

    # ========== 领域配置 ==========
    # ⭐ 规约决策 66: `DOMAIN_PROFILE`（Python 领域画像）改为 `VRSTAFF_DOMAIN_PACK`
    #   （声明式领域包目录）。加载或校验失败 = 进程起不来，**不降级**
    #   回落到硬编码默认值 —— 那等于泛化没做, 只是多包了一层。
    # ⚠️ 值是**相对仓库根的目录**（绝对路径也接受）。
    #   包 id = 目录名 —— `app/packs/loader.py` 会校验清单里的 `id` 与目录名一致,
    #   不一致就是字段级错误、拒绝加载（存储命名空间由 id 决定）。
    VRSTAFF_DOMAIN_PACK: str = "packs/equipment_ops"

    # ========== 激活包 id（派生）==========
    # ⚠️ **派生字段, 不接受外部设置** —— 它是 `VRSTAFF_DOMAIN_PACK` 的目录名。
    #   由 `_derive_runtime_paths` 一起算出（同一个 validator, 免得两处各算一次）。
    #   存储命名空间（向量集合名 / BM25 索引路径）由它决定 ⇒ 它错了,
    #   就会"两个包写进同一个集合", 那种错**不会报错**。
    PACK_ID: str = ""

    # ========== 单 agent 内核预算（规约决策 8 / 17 / 18）==========
    #: 每轮最多几次工具调用。触顶时注入「预算用尽，请立即作答」，
    #: **不报错、不静默截断** —— 静默截断会让模型以为自己的答案已经完整。
    AGENT_MAX_TOOL_STEPS: int = 12
    #: 每轮最多转接几次（切包/转岗位共用）。超限后工具返回错误，agent 必须作答。
    AGENT_MAX_TRANSFERS: int = 2
    #: 历史压缩：保留原文的最近轮数（更早的压成摘要）。
    HISTORY_MAX_TURNS: int = 10
    #: 累计字符超过这个数才触发压缩（一次 LLM 调用生成摘要）。
    HISTORY_CHAR_BUDGET: int = 12000
    #: 摘要长度上限（字）。
    HISTORY_SUMMARY_MAX_CHARS: int = 500
    #: 关掉即纯截断（只保留最近 N 轮，不做摘要）。这是**廉价可切换**的行为，
    #: 所以留运行时开关；其余机制（内核拓扑等）不留开关（决策 69/71）。
    HISTORY_COMPACTION_ENABLED: bool = True
    # ========== 长时运行 harness 预算（规约决策 67）==========
    # ⚠️ 这三个键的默认值与 `app/agent/tasks/harness.py` 的常量**必须一致**：
    #    harness 层是纯函数（不 import config ⇒ 不被配置污染），
    #    配置层是运维可调的那一份 ⇒ 两份数字之间由**守卫**钉住
    #    （tests/tasks/test_harness_budget_guard.py 同时断言两边 = 字面量）。
    #: 每个计划的步数上限（决策 32）。
    HARNESS_MAX_STEPS: int = 10
    #: 每步的工具调用上限（决策 33）。
    HARNESS_MAX_TOOL_CALLS_PER_STEP: int = 15
    #: 每步的墙钟上限（秒）（决策 33）。
    HARNESS_STEP_TIMEOUT_SECONDS: int = 600
    # ========== 数字员工任务域 ==========
    # 常驻调度器: 开启后 lifespan 起 asyncio 循环, 每 N 秒跑一轮
    # "到期任务入队 + 排空执行 + 过期审批清扫"(tasks/runner.run_due_tasks)。
    # ⚠️ 默认**关**: 测试与演示场景要确定性; 生产/无人值守演示置 True。
    #   关闭时等价能力 = 外部 cron 定期打 POST /api/tasks/hooks/scan。
    TASK_SCHEDULER_ENABLED: bool = False
    TASK_SCHEDULER_INTERVAL_SECONDS: int = 60
    # ⭐ EXECUTING 停滞动作行判定阈值(秒) (SPEC orchestration-review-fix-spec S2 · C2):
    #   claim_pending_action 置 EXECUTING 后进程崩溃 → 动作行永久卡 EXECUTING
    #   (幂等键让重试只回显, watchdog 只看 tasks 表不看 task_actions)。
    #   run_due_tasks 巡检把停留超过本阈值的 EXECUTING 行收敛为 FAILED。
    #   正常"认领→执行→落终态"窗口是毫秒级, 30 分钟足够宽容;
    #   **调到极大值即等效关闭**(回滚语义), 与 TASK_SCHEDULER 同款逃生舱。
    EXECUTING_STUCK_THRESHOLD_SECONDS: int = 1800

    # ⚠️ 2026-12-07 切片 2 · 2e：`EMPLOYEE_HANDOFF_STRATEGY`（"转交时机策略"）
    #   **已删除** —— 它服务的是旧编排里「用 LLM 判定本任务属于哪个岗位、
    #   再按 handoff_targets 转交」的那条**策略半边**；旧编排退役后
    #   `app/` 下零读者（现行转接口径见上面的 `handoff_to` 说明）。
    #
    # ========== Super-agent 架构对齐（specs/super-agent-alignment-spec.md）==========
    # 运行时开关: 存 app_settings KV 表（settings_store.py）, 页面可改, 不必重启。
    # ⭐ 键名白名单 = SUPER_AGENT_SWITCH_KEYS —— 不在表里的键 PUT 一律拒绝,
    #   否则"可写任意配置"就是一个隐藏的注入面。
    # ⭐ 逃生舱纪律: 任一开关关闭时对应机制行为与未上线**逐字一致**。
    # ⚠️⚠️ 2026-12-06 切片 1: `super_agent.speculative` **已摘除** ——
    #   投机执行（对话中后台预跑只读任务）随旧编排退役，机制已不存在，
    #   只剩一个**能开、什么都不做**的旋钮 ⇒ 摘掉它（假旋钮比不展示更误导）。
    #   watchdog 里那段「扫超时投机任务」的清理逻辑保留（无投机任务时是空转）。
    # ⚠️⚠️ 2026-12-07 切片 3: `super_agent.trigger` **也摘除** ——
    #   规约决策 39「事件入口只留一条：webhook 验签 + 事件去重 → 建任务；
    #   LLM 二筛与投机执行删除」⇒ 收件箱与二筛整族退场 ⇒ 这个开关**零读者**
    #   （`app/` 下除自身外没有任何 `is_switch_enabled("super_agent.trigger")`）
    #   ⇒ 留着就是一个「能开、什么都不做」的旋钮（同 `speculative` 的病）。
    SUPER_AGENT_SWITCH_KEYS: tuple[str, ...] = (
        "super_agent.watchdog",
        "super_agent.context_budget",
    )
    # 默认全关: 新机制默认不改变任何既有行为（与 TASK_SCHEDULER_ENABLED 同款理由）
    SUPER_AGENT_SWITCH_DEFAULTS: dict[str, bool] = {
        "super_agent.watchdog": False,
        "super_agent.context_budget": False,
    }
    # 开关读取的 TTL 内存缓存窗口(秒): 改开关不必重启, 最多延迟本窗口生效
    SETTINGS_CACHE_TTL_SECONDS: float = 5.0
    # Watchdog 阈值: EXECUTING 停滞判定(最新 task_events 距今秒数)与连续失败上限
    WATCHDOG_STALL_SECONDS: int = 900
    WATCHDOG_MAX_FAILURES: int = 3
    # ⚠️ 2026-12-07 切片 3: `TRIGGER_LLM_MAX_PER_ROUND` **已摘除** ——
    #   它的唯一读者是 Trigger 收件箱的二筛轮（`trigger_inbox` 已随决策 39 删除）
    #   ⇒ `app/` 下零读者 ⇒ 死旋钮（同 2e-1 的六个）。
    # 投机任务超时(小时): 超时由 watchdog 扫描 CANCELLED, 防投机无限堆积
    SPECULATIVE_TTL_HOURS: int = 24
    # 上下文长度预算(字符): Inline&Spill 的 Inline 档上限; 开关关闭时无预算
    CONTEXT_CHAR_BUDGET: int = 6000

    # ========== 文本分块（可插拔策略，见 app/knowledge/chunking/）==========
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

# ⭐ 切片 1.8-c：**判定层配置整段退役**。
#   判定层的唯一归属地是教学包 `app/learn/l5_typed_judgment/_impl/`
#   （规约：判定层留在产品里 ⇒ 不在范围内）。产品侧不再有任何判定开关、
#   判定端点与判定阈值 —— 「能不能开判定层」这件事随产品里的判定层一起没了。
#   ⚠️ 阈值与传输层在教学包里有**自足副本**（`_impl/thresholds.py` /
#      `_impl/decision_client.py`），教学演示照旧可用。

    # ⛔ 切片 5.5：SQLite 已**整体退役** —— 业务表 / 向量表 / checkpointer
    #   现在**同在 PostgreSQL**（`PG_DSN`）⇒ 原 `SQLITE_PATH` /
    #   `CHECKPOINT_DB_PATH` 两个字段**物理删除**。
    #   ⭐ 为什么必须删干净而不是留成"没用但无害":
    #     → 留着 = 部署时仍可能有人把 PG_DSN 配错、而这两个字段"看起来还在用"
    #       ⇒ 静默分叉（库在 PG，数据在 SQLite 文件）。
    #     → 更硬的一条: D: 是 USB 外接盘，读它会挂住 ⇒ 任何回落到这两个字段
    #       的代码路径都会**挂死**而不是报错。

    # ========== 本体（NVIDIA Auto Ontology 旁路部署）==========
    # ⭐ 架构口径：**旁路部署**。本体真相源在 AO 自己的 PostgreSQL 里，
    #   VRstaff **不落库、无新表、无 Alembic 迁移** —— VRstaff 只是一层
    #   REST 代理 + 权限闸 + 快照兜底。理由：AO 已经带完整的术语/属性/rules/
    #   tags/zones 模型与自己的迁移，再抄一份进 VRstaff 必然漂。
    #
    # ⚠️ 这三个字段**一个都不能写进仓库**（`AO_API_TOKEN` 是服务账号凭据）：
    #   只从 `backend/.env` / 进程环境注入；`app/ontology/client.py` 读到的值
    #   **不进日志、不进异常信息、不进前端回显**。
    AO_BASE_URL: str = ""
    #: AO 的 ingestion 服务（:3002，**无鉴权**）。留空 = 用 `AO_BASE_URL` 的
    #: 同主机 + 3002 端口推导（见 `app/ontology/client.py::ingestion_base`）。
    AO_INGESTION_URL: str = ""
    AO_API_TOKEN: str = ""
    #: AO 用户 id —— zones 的 `uid` / `created_by` / `admin_uid` 都要它。
    #: ⚠️ 未配置时 zones 那组端点**明确报错**（503 + hint），不静默失败。
    AO_USER_ID: str = ""
    #: 单次 AO 调用的墙钟预算（秒）。AO 不可达时**到点就放弃** ——
    #: 没有这道闸，一个挂死的上游能把请求线程拖到分钟级。
    AO_TIMEOUT_S: float = 30.0
    #: 全量重建要求「先导出的快照」的新鲜度窗口（秒）。
    #: 超过窗口的快照不足以兜底「重新编译可能覆盖人工编辑」这个未核实的风险
    #: ⇒ 409 `rebuild_requires_snapshot`。
    AO_REBUILD_SNAPSHOT_TTL_S: float = 3600.0
    #: 快照保留份数（超出后从最旧开始删）。快照是文件不是库表 ⇒ 不占 PG。
    AO_SNAPSHOT_KEEP: int = 20

    # ========== 上传文档目录 ==========
    UPLOAD_DIR: str = "D:/vrstaff-data/uploads"

    # ========== 数字员工工作区根 (read/write/edit/bash 沙箱) ==========
    # workspace_server / shell_server 路径校验的根。任何文件操作必须落在此目录下
    # (拒绝绝对路径 / 含 .. / symlink 逃逸, 见 mcp_servers/_workspace.py)。
    # 演示期固定默认; 生产应经环境变量指向受控目录。
    WORKSPACE_DIR: str = "D:/vrstaff-data/workspace"

    @model_validator(mode="after")
    def _derive_runtime_paths(self) -> "Settings":
        """把运行时路径从 VRSTAFF_DATA_DIR 派生出来。

        ⭐ 两条规则, 按"根有没有被显式设置"分流:

        1. 根被显式设置(环境变量 / .env / 构造参数) → **根是整棵树的权威**,
           4 个派生路径一律按根重算, 不管它们自己有没有被单独设置过。
           为什么不是"谁被显式设置谁赢": .env 里常常已经钉死了其中几条
           (实测钉了 MODELS_DIR / BM25_INDEX_PATH / UPLOAD_DIR),
           若"单项优先", 那么"只改数据根"就只会搬走另外两条 ——
           容器写新盘、后端读旧盘, **分裂脑**: 数据看似导入了, 检索却恒空,
           而且没有任何报错。宁可"根一来就整棵搬走", 也不要静默搬一半。

        2. 根用默认值(没显式设置) → 各字段保持"谁被显式设置谁赢",
           也就是 .env 里钉的路径照旧生效。**这保证今天的默认行为一字不变。**
           (model_fields_set 只含客户端实际给过的字段名: 默认值不在、
            .env 在、os.environ 在、构造参数在 —— 已实测)

        想单独留一个路径在别的盘? 那就**别设根**, 直接在 .env 里钉那 4 个字段。

        ⭐⭐ 切片 1 追加: **包维度**（规约决策 47）
           存储按包 id 划命名空间 —— 换包后上一个包的数据不会被检索到。
           本文件只派生**包拥有的那一件**: BM25 索引
           （`{root}/packs/<pack_id>/bm25_index.pkl`）。
           其余三类命名空间不落在这里, 因为它们的"所有者"不是 config:
             · 向量集合名  → `app/packs/runtime.py::active_collection`
             · 图谱 pack_id → `app/packs/storage.py::pack_predicate`
             · 文档行       → documents 表的 pack_id 列（见 ingestion 层）
           而 PG 里的会话/用户/任务与 BM25 不同: 那些是**机器级**的
           （一次部署一个包, 换包要重启 —— 切包不该把用户的登录态一起清掉）。
           MODELS_DIR / WORKSPACE_DIR 同样是机器级: 模型权重（4.5GB）
           与沙箱工作区跟垂类无关, 按包复制既慢又没意义。

           ⚠️ 包 id 取 **包目录名**（不是清单里的 `id` 字段）:
             `app/packs/loader.py` 强制两者一致（不一致 = 字段级错误、拒绝加载）,
             所以目录名是包 id 的可靠投影 —— 而 config 处在 import 期,
             那时**还不该**去读 YAML（读盘失败会让 config 变成 IO 依赖）。
        """
        root = self.VRSTAFF_DATA_DIR.rstrip("/\\")
        # 包 id = 包目录名（loader 强制两者一致，见 VRSTAFF_DOMAIN_PACK 的说明）
        #
        # ⭐ 4-6：这里原先是 `... or "it_support"` —— 那是**旧画像的字面量**
        #   兜底（切包机制的尾巴）。它有两个毛病：
        #   ① 它是**产品代码里的一处垂类名** ⇒ 「换一个垂类不改产品代码」破了；
        #   ② 它是**静默兜底** —— 环境变量指了个没有目录名的路径时，
        #      进程会**假装**用的是 IT 包 ⇒ 存储命名空间（向量集合 / BM25 路径）
        #      会写到**别的包**那个空间里 ⇒ 那种错**不会报错**。
        #   ⇒ 改成 **fail-closed**：目录名取不到 ⇒ 直接起不来
        #     （与决策 66「加载失败 = 进程起不来，不降级」同一条纪律）。
        pack_id = Path(self.VRSTAFF_DOMAIN_PACK.replace("\\", "/")).name
        if not pack_id:
            raise ValueError(
                "VRSTAFF_DOMAIN_PACK 必须指向一个**包目录**（目录名 = 包 id）—— "
                f"当前值 {self.VRSTAFF_DOMAIN_PACK!r} 取不到目录名"
            )
        object.__setattr__(self, "PACK_ID", pack_id)
        derived = {
            "MODELS_DIR": f"{root}/models",
            "BM25_INDEX_PATH": f"{root}/packs/{self.PACK_ID}/bm25_index.pkl",
            "UPLOAD_DIR": f"{root}/uploads",
            "WORKSPACE_DIR": f"{root}/workspace",
        }
        root_is_explicit = "VRSTAFF_DATA_DIR" in self.model_fields_set
        for field, value in derived.items():
            if root_is_explicit or field not in self.model_fields_set:
                object.__setattr__(self, field, value)
        return self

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
    # ========== 热重载 ==========
    # ⚠️ 必须是独立开关, 不与任何"调试模式"联动 (`reload=<调试开关>`这种写法
    #   曾让两者语义搅在一起):
    #   本项目把 bge-m3 嵌入 + bge-reranker 两个 ~2GB 模型**进程内**加载,
    #   reload 每次改代码都要重载它们 → 内存峰值翻倍、启动要几十秒,
    #   内存紧张时还会把 Docker 里的 Neo4j 一起拖死 (实测容器被杀、
    #   FreeRAM 只剩 224MB, 检索全线报 "依赖不可达")。
    #   本机/生产默认关: 改完代码手动重启更稳; 纯前端改动用不上它。
    RELOAD: bool = False

    # ========== 结构化日志 ==========
    # ⭐ 2026-10-22 (B-1): setup_logging 之前**全仓无人调用** →
    #   业务代码 39 处 stdlib `logging.getLogger` 的日志一条都不输出
    #   (root logger 没有 handler → INFO 直接消失)。
    #   LOG_LEVEL = stdlib root logger 的级别 (DEBUG/INFO/WARNING/ERROR);
    #   LOG_JSON = False 换成纯文本行 (开发时更好读)。
    #   注意: root logger 的级别是**进程级**的, 一旦提到 INFO, 第三方库的
    #   INFO 也会冒出来 —— 吵闹的那几个由 logging_config.NOISY_LOGGERS 压掉。
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    # ============================================================
    # trace 保留期 (2026-10-22, B-4)
    # ============================================================
    # ⭐ 为什么**独立于 TASK_SCHEDULER_ENABLED**:
    #   那个开关默认**关**(演示/测试要确定性), 挂上去等于保留期形同虚设 ——
    #   数据库照旧无限增长, 而配置看上去"已经配过了"。
    #   保留期是**运维需求**(磁盘不被观测数据撑爆), 不是业务功能,
    #   所以默认开, 并且有自己的开关与独立的循环。
    TRACE_RETENTION_ENABLED: bool = True
    # 保留天数: 7 天足够覆盖"上周那次出问题的对话还能不能查"。
    TRACE_RETENTION_DAYS: int = 7
    # 清理周期 (秒): 小时级足够 —— 保留期的精度要求是"天", 不是"分钟"。
    TRACE_RETENTION_INTERVAL_SECONDS: int = 3600


# 全局单例 — 任何模块导入即可使用
settings = Settings()
