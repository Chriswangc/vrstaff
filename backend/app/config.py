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

# 判定层上线状态的唯一真相源 (阈值模块)。
# ⚠️ 为什么 config 反向依赖 utils: 能不能开判定层这件事, 由"阈值有没有回填"
#    决定, 而阈值全部集中在 app/utils/judgment_thresholds.py。
#    该模块不 import 任何 app.* 模块 → 无循环依赖。
from app.utils.judgment_thresholds import THRESHOLDS_BACKFILLED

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
    # with_structured_output 的实现方式。MiniMax 只支持 function_calling。
    LLM_STRUCTURED_METHOD: str = "function_calling"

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

    # ========== 诊断取证预算（2026-11-23）==========
    # ⭐ 为什么诊断要单独有墙钟预算（而不是靠 LLM_TIMEOUT）：
    #   LLM_TIMEOUT 管的是**一次** HTTP 调用（60s），而 SDK 还会重试 2 次
    #   ⇒ 单次挂死的模型调用最坏 180s —— 正好是前端 e2e 的等待窗口
    #   （frontend/e2e/*.spec.ts 的 180_000ms）⇒ 用户只能等超时，
    #   而 LangGraph 的节点超时策略**只支持 async 节点**，同步诊断用不上。
    #   所以这里另设两道闸：单轮 T 与整场总预算。
    #
    # T（单轮墙钟上限, 秒）= 30：
    #   · 真实 LLM 单轮实测 2.84~3.14s（中位 2.86s, n=5, 绑 8 工具 + 诊断 prompt）
    #   · 生产 agent_traces 的 llm span: p50 1.8s / p90 4.7s / p99 13.5s / max 61.5s
    #     ⇒ 30s ≈ 2.2× p99，合法慢轮不会误杀；而"单次挂死"从最坏 180s 压到 30s
    #   · search_kb 冷启（首次加载嵌入模型）实测 15.16s + 模型 3s ≈ 18s < 30s
    # 总预算（秒）= 75：
    #   · 合法最坏路径 ≈ 冷启 15s + 8 轮 × p90 4.7s ≈ 53s，留 ~40% 余量
    #   · 8 轮 × T(30s) = 240s ⇒ 必须有总预算兜底，否则会吃满前端窗口
    #   · 75 / 180 ≈ 42% ⇒ 距前端等待窗口还有 2.4 倍余量
    DIAGNOSTIC_ROUND_TIMEOUT: float = 30.0
    DIAGNOSTIC_TOTAL_TIMEOUT: float = 75.0

    # ========== 员工侧 ReAct 循环（deepagents 路径）墙钟预算 ==========
    # ⚠️ 为什么单独一份（而不是复用 DIAGNOSTIC_*）：诊断取证是"排障取证"
    #   （8 轮、工具重、单轮可能到 10s+），员工侧是"带 MCP 工具回答业务问题"
    #   （轮数更少、单轮更短）—— 同一把尺子量两件事会把合法的员工问答误杀。
    #
    # ⭐ 口径按实测定（2026-12-03 · QA 评审用生产 agent_traces 的 391 条 llm span 校准）:
    #   llm span 实测 p50 1.43s / p90 4.04s / p99 13.49s
    #   · 8 轮 × p90 ≈ 32s ⇒ **总预算 45s 会在第 7~8 轮把合法任务掐断** ⇒ 上调
    #   · 单轮 T = 30s（与诊断侧同一把尺子）：p99 模型(13.5s)下仍给工具留 ~16s
    #   · 单轮闸的真正职责: **掐断挂死的 MCP 工具**（其默认超时 300s，见
    #     app/retrieval/mcp_client.py）⇒ 30s 相当于把它提前 10 倍
    # ⭐ 总预算取 **60s**（QA 评审建议 75s，这里取更紧的一个，理由三条）:
    #   1) 8 轮 × p90(4.04s) ≈ 32s ⇒ 60s 仍有 ~1.9 倍余量，合法任务不会被掐断
    #      （45s 只有 1.4 倍 ⇒ 那就是 QA 指出的"第 7~8 轮误杀"）
    #   2) **必须窄于诊断侧的 DIAGNOSTIC_TOTAL_TIMEOUT(75s)** —— 否则"两条路径
    #      两把尺子"就名存实亡（75 == 75 ⇒ 等于同一把尺子）。
    #      守卫 tests/agents/test_qa_employee_loop_budget_review.py::N7 钉的就是这条
    #   3) 8 轮 × 30s = 240s ⇒ 60s 让总闸真正有牙（不是摆设）
    # ⚠️ 别再拿"前端等待窗口 180s"当依据（QA 评审纠正）: 180s 是 **Playwright 的
    #   断言超时**，生产前端**没有**答案超时（只有用户主动停止的 AbortController）⇒
    #   真正的约束是"单轮闸 < MCP 工具默认超时 300s"与"总预算 < 轮数×单轮"。
    # ⚠️ 工具侧耗时**目前零实测**（agent_traces 里 kind='tool' 行数 = 0）⇒
    #   30s/60s 里的工具那一半是**推断**，不是实测口径（待补工具 span 后再校准）。
    EMPLOYEE_AGENT_ROUND_TIMEOUT: float = 30.0
    EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 60.0

    # ========== 深度代理(deepagents)导入预热 ==========
    # ⭐ 为什么需要这个开关（2026-12-03 实测）:
    #   `build_deep_agent` 里是**惰性 import**（`from deepagents import
    #   create_deep_agent`）⇒ 首次调用要付 ≈3.2s（热调用 0.015s）；
    #   `app.agents.deep_employee` 自己也是惰性 import（约 2.9s）
    #   ⇒ 进程启动后的**第一个研究员问题**要等 ~6s 才轮到模型开口。
    #   ⇒ 启动后台线程预热掉（见 app/main.py::_start_deepagents_warmup）。
    # ⚠️ 这是**纯 CPU 的几秒导入**，不吃内存 ⇒ 与 MODEL_PRELOAD_ENABLED
    #   （本地大模型 ~4GB）是两件事，别绑在一起。
    DEEPAGENTS_PRELOAD_ENABLED: bool = True

    # ========== 普通员工路径（BaseEmployeeAgent._run_tool_loop）墙钟预算 ==========
    # ⭐ 为什么与 deepagents 路径**分开一份**（而不是复用 EMPLOYEE_AGENT_*）：
    #   两条路径的**工具副作用**不同 —— deepagents 路径今天没有绑定任何 MCP
    #   server（生产配置），普通员工路径则天天在跑**写工具**（HR 事务系统 /
    #   工作区文档 / 工作区 Shell 都是 WRITE / DESTRUCTIVE 档）。
    #   ⇒ 处置纪律也不同：普通路径**不在动作中间掐断**（掐断写工具 ≠ 取消 ——
    #     被放弃的调用仍会在 MCP 侧把动作做完，而模型下一步换了 step_index ⇒
    #     幂等键不同 ⇒ 真执行 ⇒ 重复工单/重复提交）。
    #     详见 app/agents/employees.py::_run_tool_loop 的注释。
    #
    # 单轮 T = 30s：与 deepagents 路径同一把尺子（30s，2026-12-03 C3 批次统一）；
    #   依据：生产 agent_traces 的 llm span p90=4.04s / p99=13.49s
    #     ⇒ 30s ≈ 2.2× p99，合法慢轮不会误杀；而"MCP 服务不可达"那种挂死
    #     会被 30s 掐断，而不是吃满客户端的 300s
    #     （app/retrieval/mcp_client.py:407 DEFAULT_ACTION_TIMEOUT）。
    # 总预算 = 60s：8 轮 × p90(4.04s) ≈ 32s ⇒ 仍有 ~1.9 倍余量；
    #   8 轮 × T(30s) = 240s ⇒ 必须有总预算兜底，否则会吃满整个等待窗口。
    #   ⚠️ 必须**窄于** DIAGNOSTIC_TOTAL_TIMEOUT=75s：员工路径是"带工具回答业务
    #     问题"，不是"排障取证" ⇒ 尺子不能比诊断侧宽（守卫钉住这条）。
    # ⚠️ 已知的残留风险（不在本批范围）：已经开始的那一个写工具若自己挂死，
    #   仍会吃满 MCP 客户端的 300s ⇒ 单次请求最坏 = 总预算 60s + 一个工具 300s。
    #   收口它需要先补工具侧耗时计量（另一批次 C2-b）。
    EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT: float = 30.0
    EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT: float = 60.0

    # ========== Supervisor 编排 ==========
    # 回环上限 (跳数)。1 = 单跳 = 与编排重构前行为逐字一致 —— 这是回滚开关。
    SUPERVISOR_MAX_HOPS: int = 2
    # 直连路由的最低置信度: 意图属于 direct_route 且置信度 ≥ 此值 →
    #   直接路由到该 agent 节点, 跳过 supervisor 的那次 LLM 往返。
    #   ⚠️ 只有 profile 显式声明 direct_route 的意图才适用 (领域判断归 profile),
    #   且 knowledge/business 这类边界重叠的意图永远不走直连。
    SUPERVISOR_DIRECT_MIN_CONFIDENCE: float = 0.8
    # ⭐ 直连路由总开关 (2026-10-21): False = 一律走 supervisor,
    #   行为与本轮重构前逐字一致 —— 这是直连这条优化的**回滚开关**。
    #   为什么要单独一个开关而不是只靠 direct_route 字段:
    #   领域判断 (哪些意图可直连) 与"要不要启用直连"是两件事 ——
    #   前者归 profile, 后者是**产品级决策**。两者混在一起时,
    #   想临时关掉直连就得改 5 个 profile 声明, 改完还得记得改回来。
    SUPERVISOR_DIRECT_ROUTE_ENABLED: bool = True

    # ========== 主管↔员工咨询回环 (2026-10-26) ==========
    # ⭐ supervisor 升级为「主管」persona 后, 可用 consult_<employee_id> 工具
    #   向虚拟员工发起咨询(委派 → 答复 → 追问/换人/综合作答)。
    #   每一次"等答复"的咨询 = 一整套员工节点执行(检索+LLM+可能的工具调用),
    #   所以回环必须有自己的硬预算 —— 与 SUPERVISOR_MAX_HOPS(约束 escalation
    #   升级路径)是两个**独立**的预算, 互不挤压:
    #     · SUPERVISOR_MAX_HOPS 管"业务 agent 最多承接几跳"
    #     · CHIEF_CONSULT_MAX_ROUNDS 管"主管最多向员工发起几次咨询"
    #   CHIEF_CONSULT_MAX_ROUNDS=0 = 关闭咨询回环(咨询一次后直接进融合,
    #   员工答复按"本跳产出优先"被选中) —— 这是本功能的回滚开关。
    CHIEF_CONSULT_ENABLED: bool = True
    CHIEF_CONSULT_MAX_ROUNDS: int = 2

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

    # ========== Milvus 向量数据库 (dev 分支新增) ==========
    # 容器/进程外独立运行的 Milvus standalone, gRPC 端口 19530
    MILVUS_HOST: str = "localhost"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION: str = "vrstaff_docs"
    # ⚠️ 单次向量检索(gRPC search)的软预算(秒)。与 NEO4J_QUERY_BUDGET 同款:
    #   它**不是** pymilvus 的配置项, 而是**应用层**看门狗预算, 由调用点显式使用。
    #   为什么要: pymilvus 的 search 调用**没有默认 deadline** ——
    #   Milvus "连得上但不返回"(外接盘坏态实测)时它会永远阻塞,
    #   于是五路召回的线程池 shutdown(wait=True) 跟着一起等 →
    #   整个检索请求挂死, 而所有 except 降级分支都成了死代码。
    MILVUS_QUERY_BUDGET: float = 10.0

    # ========== 运行时数据根 (单一真相源) ==========
    #: 下列运行时路径全部由它派生:
    #:   MODELS_DIR / BM25_INDEX_PATH / SQLITE_PATH / CHECKPOINT_DB_PATH
    #:   / UPLOAD_DIR / WORKSPACE_DIR
    #:
    #: ⚠️ 为什么要有这个: 这 6 个路径原先各自硬编码 "D:/vrstaff-data/...",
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
    #:     - Milvus 的 rocksdb 初始化阻塞 → **内嵌 etcd 与 Milvus 同进程**,
    #:       raft 选不出 leader → Milvus 以 ExitCode=0 退出 → restart 拉起
    #:       → 无限重启循环(实测 750 次)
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
    #: 降级分支永远不触发, 检索请求整个挂死 (五路召回的线程池 shutdown(wait=True)
    #: 会跟着一起等)。
    #: 这里给加载本身一个预算, 超时即判定"模型不可用", 让上层按既有契约降级:
    #: 向量路标记 failed, BM25/图谱/WeKnora 继续作答。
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
    # ⚠️ BM25 索引**加载**的软预算(秒)。与 MILVUS_QUERY_BUDGET / NEO4J_QUERY_BUDGET
    #   同款的应用层看门狗: 索引文件在 D: 上(外接盘), 链路复位时读它会
    #   **永不返回**而不是抛异常 → 检索请求整个挂死, except 降级分支成死代码。
    #   超时即按"索引不可用"降级(关键词路标记故障, 其余路继续作答)。
    BM25_INDEX_LOAD_BUDGET: float = 15.0

    # ========== MCP 扩展源 ==========
    # ⚠️ MCP 的 tools/list 软预算/缓存 TTL(秒)。
    #   stdio 模式下**每次** tools/list 都要**拉起一个子进程**(实测每个 server
    #   ~1.2s, 6 个内置 server ≈ 7s)。而"能力探测"(这个 server 到底有没有
    #   检索类工具)本身就需要 tools/list —— 不缓存的话, 探测花的时间和直接
    #   调用一样多, 探测就没有意义了。
    #   所以工具列表按**连接参数指纹**缓存 TTL 秒, 由"注册中心发现"与
    #   "第五路能力探测"**共享同一份** —— 一次发现, 两处用。
    #   拓展页的「测试」按钮走**不缓存**的探活(用户就是要看此刻的真实状态)。
    MCP_TOOL_DISCOVERY_TTL: float = 300.0

    # ========== 领域配置 ==========
    # ⭐ 规约决策 66: `DOMAIN_PROFILE`（Python 领域画像）改为 `VRSTAFF_DOMAIN_PACK`
    #   （声明式领域包目录）。加载或校验失败 = 进程起不来，**不降级**
    #   回落到硬编码默认值 —— 那等于泛化没做, 只是多包了一层。
    # ⚠️ 值是**相对仓库根的目录**（绝对路径也接受）。
    #   包 id = 目录名 —— `app/packs/loader.py` 会校验清单里的 `id` 与目录名一致,
    #   不一致就是字段级错误、拒绝加载（存储命名空间由 id 决定）。
    VRSTAFF_DOMAIN_PACK: str = "packs/it_support"

    # ========== 遗留：Python 领域画像选择器（切片 1.8 随画像一起删）==========
    # ⚠️⚠️ **不要**把它和 `VRSTAFF_DOMAIN_PACK` 合并成一个：
    #   两者**现在各自有主人** ——
    #     · `VRSTAFF_DOMAIN_PACK` → 声明式领域包（新内核）
    #     · `DOMAIN_PROFILE`      → 遗留的 Python 画像（旧编排链路，1.7 切换前仍在服务）
    #   1.3 把 `DOMAIN_PROFILE` 直接删掉 ⇒ 旧链路的画像选择**静默失效**
    #   （`app/domain/loader.py` 只能靠 `getattr(..., "it_support")` 兜底）
    #   ⇒ 症状是"改了配置但画像没换"，而且**没有任何报错**。
    #   ⇒ 切片 1.8 删除 Python 画像时，本字段与 `app/domain/` 一起删。
    DOMAIN_PROFILE: str = "it_support"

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
    # 转交时机策略(计划 §2.4 的"策略"半边): off = 不转交(机制默认);
    # llm = 员工作答后用一次 LLM 判定"本任务是否属于本岗位", 不属于则从
    # handoff_targets 里挑一个。判定失败/不确定一律不转交(安全侧)。
    EMPLOYEE_HANDOFF_STRATEGY: str = "off"  # off | llm

    # ========== Super-agent 架构对齐（specs/super-agent-alignment-spec.md）==========
    # 运行时开关: 存 app_settings KV 表（settings_store.py）, 页面可改, 不必重启。
    # ⭐ 键名白名单 = SUPER_AGENT_SWITCH_KEYS —— 不在表里的键 PUT 一律拒绝,
    #   否则"可写任意配置"就是一个隐藏的注入面。
    # ⭐ 逃生舱纪律: 任一开关关闭时对应机制行为与未上线**逐字一致**。
    SUPER_AGENT_SWITCH_KEYS: tuple[str, ...] = (
        "super_agent.watchdog",
        "super_agent.trigger",
        "super_agent.speculative",
        "super_agent.context_budget",
    )
    # 默认全关: 新机制默认不改变任何既有行为（与 TASK_SCHEDULER_ENABLED 同款理由）
    SUPER_AGENT_SWITCH_DEFAULTS: dict[str, bool] = {
        "super_agent.watchdog": False,
        "super_agent.trigger": False,
        "super_agent.speculative": False,
        "super_agent.context_budget": False,
    }
    # 开关读取的 TTL 内存缓存窗口(秒): 改开关不必重启, 最多延迟本窗口生效
    SETTINGS_CACHE_TTL_SECONDS: float = 5.0
    # Watchdog 阈值: EXECUTING 停滞判定(最新 task_events 距今秒数)与连续失败上限
    WATCHDOG_STALL_SECONDS: int = 900
    WATCHDOG_MAX_FAILURES: int = 3
    # Trigger LLM 二筛: 每轮心跳最多筛几条(防一次 webhook 洪峰把一轮巡检拖死)
    TRIGGER_LLM_MAX_PER_ROUND: int = 5
    # 投机任务超时(小时): 超时由 watchdog 扫描 CANCELLED, 防投机无限堆积
    SPECULATIVE_TTL_HOURS: int = 24
    # 上下文长度预算(字符): Inline&Spill 的 Inline 档上限; 开关关闭时无预算
    CONTEXT_CHAR_BUDGET: int = 6000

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
    #
    # ⭐⭐ 判定层未上线 —— 阈值仍是官方 cookbook 的示例占位值, 没有在本项目
    #    48 条中文金标上校准过 (基准结论 No-Go, 判定侧 -4.2pt)。
    #    所以这一组开关**默认全关**, 且**构造期硬拒绝**任何一项被打开:
    #    见下面的 _guard_judgment_not_backfilled。
    #    ⚠️ 不要用"默认关"当护栏 —— 默认关挡不住 .env 里的一行
    #       JUDGMENT_ENABLED=true, 而占位阈值一旦上线, 生产路由会被没校准的
    #       数字改写(意图判错/段落被误丢), 且全程**没有任何报错**。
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
    # ⚠️ 同样是「判定层未上线」状态: 默认全关, 且同样受构造期硬闸约束。
    #    5 个切入点与生产路径的对应关系 (4 处有消费方 + 1 处在评估侧):
    #      JUDGMENT_INTENT_ENABLED        → agents/intent.py     → SSE 判定来源
    #      JUDGMENT_RAG_GATE_ENABLED      → retrieval/graph_rag.py → SSE 判定段落门控
    #      JUDGMENT_GUARDRAIL_ENABLED     → agents/safety.py     → SSE 判定护栏
    #      JUDGMENT_TOOL_DISPATCH_ENABLED → graph/supervisor.py  → SSE 判定建议工具
    #                                        (⚠️ 每轮多 2 次 HTTP 且**不参与决策**,
    #                                         纯观测项 —— 审计原结论"没有消费方"
    #                                         经复核不成立: 前端 ThinkingProcess
    #                                         会展示它, 只是不参与路由)
    #      JUDGMENT_JUDGE_ENABLED         → evaluation/llm_judge.py (L4 评估侧,
    #                                         不在对话主链路上)
    JUDGMENT_INTENT_ENABLED: bool = False
    JUDGMENT_RAG_GATE_ENABLED: bool = False
    JUDGMENT_GUARDRAIL_ENABLED: bool = False
    JUDGMENT_JUDGE_ENABLED: bool = False
    JUDGMENT_TOOL_DISPATCH_ENABLED: bool = False
    # 段落门控只对重排后前 N 段打分 — 8 段 = 8 次请求, 是 RPM 预算的主要消耗方
    JUDGMENT_RAG_GATE_TOP_N: int = 8

    @model_validator(mode="after")
    def _guard_judgment_not_backfilled(self) -> "Settings":
        """占位阈值下不许开判定层 —— 构造期硬拒绝, 不是"默认关"。

        为什么必须是硬拒绝: "默认关"只挡默认值, 挡不住 .env 里的
        JUDGMENT_ENABLED=true。而阈值此刻全是官方示例值
        (见 utils/judgment_thresholds.py::THRESHOLDS_BACKFILLED),
        用没校准的数字改生产路由, 表现是意图判错/段落被误丢, 全程无报错。

        ⚠️ 采集数据不受这道闸影响: evaluation/judgment_bench.py 直接调
        DecisionClient.ask(), 那条路径**不看总开关**(见 decision_client.py:
        ask() 只看 offline/has_key/熔断/限流), 所以"先采数据 → 回填阈值
        → 再开判定层"的流程不会被堵死。
        """
        flags = {
            "JUDGMENT_ENABLED": self.JUDGMENT_ENABLED,
            "JUDGMENT_INTENT_ENABLED": self.JUDGMENT_INTENT_ENABLED,
            "JUDGMENT_RAG_GATE_ENABLED": self.JUDGMENT_RAG_GATE_ENABLED,
            "JUDGMENT_GUARDRAIL_ENABLED": self.JUDGMENT_GUARDRAIL_ENABLED,
            "JUDGMENT_JUDGE_ENABLED": self.JUDGMENT_JUDGE_ENABLED,
            "JUDGMENT_TOOL_DISPATCH_ENABLED": self.JUDGMENT_TOOL_DISPATCH_ENABLED,
        }
        on = sorted(name for name, value in flags.items() if value)
        if on and not THRESHOLDS_BACKFILLED:
            raise ValueError(
                "判定层未上线: 阈值仍是官方示例占位值 "
                "(app/utils/judgment_thresholds.py::THRESHOLDS_BACKFILLED=False), "
                f"不能打开 {', '.join(on)}。请先跑 "
                "python -m app.evaluation.judgment_bench 采集数据并回填阈值, "
                "再把 THRESHOLDS_BACKFILLED 置 True。"
            )
        return self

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

    @model_validator(mode="after")
    def _derive_runtime_paths(self) -> "Settings":
        """把运行时路径从 VRSTAFF_DATA_DIR 派生出来。

        ⭐ 两条规则, 按"根有没有被显式设置"分流:

        1. 根被显式设置(环境变量 / .env / 构造参数) → **根是整棵树的权威**,
           6 个派生路径一律按根重算, 不管它们自己有没有被单独设置过。
           为什么不是"谁被显式设置谁赢": .env 里常常已经钉死了其中几条
           (实测钉了 MODELS_DIR / BM25_INDEX_PATH / SQLITE_PATH / UPLOAD_DIR),
           若"单项优先", 那么"只改数据根"就只会搬走另外两条 ——
           容器写新盘、后端读旧盘, **分裂脑**: 数据看似导入了, 检索却恒空,
           而且没有任何报错。宁可"根一来就整棵搬走", 也不要静默搬一半。

        2. 根用默认值(没显式设置) → 各字段保持"谁被显式设置谁赢",
           也就是 .env 里钉的路径照旧生效。**这保证今天的默认行为一字不变。**
           (model_fields_set 只含客户端实际给过的字段名: 默认值不在、
            .env 在、os.environ 在、构造参数在 —— 已实测)

        想单独留一个路径在别的盘? 那就**别设根**, 直接在 .env 里钉那 6 个字段。

        ⭐⭐ 切片 1 追加: **包维度**（规约决策 47）
           存储按包 id 划命名空间 —— 换包后上一个包的数据不会被检索到。
           本文件只派生**包拥有的那一件**: BM25 索引
           （`{root}/packs/<pack_id>/bm25_index.pkl`）。
           其余三类命名空间不落在这里, 因为它们的"所有者"不是 config:
             · 向量集合名  → `app/packs/runtime.py::active_collection`
             · 图谱 pack_id → `app/packs/storage.py::pack_predicate`
             · 文档行       → documents 表的 pack_id 列（见 ingestion 层）
           而 SQLite 里的会话/用户/任务与 BM25 不同: 那些是**机器级**的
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
        pack_id = Path(self.VRSTAFF_DOMAIN_PACK.replace("\\", "/")).name or "it_support"
        object.__setattr__(self, "PACK_ID", pack_id)
        derived = {
            "MODELS_DIR": f"{root}/models",
            "BM25_INDEX_PATH": f"{root}/packs/{self.PACK_ID}/bm25_index.pkl",
            "SQLITE_PATH": f"{root}/sqlite/conversations.db",
            "CHECKPOINT_DB_PATH": f"{root}/sqlite/checkpoints.db",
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
