"""
================================================================
tests_e2e/conftest.py — 端到端真实进程测试基础设施
================================================================

级别: E2E（独立于 backend/tests/ 主套件，marker=e2e）
对应 SPEC: deliverables/digital-workforce/implementation-verification-2026-10-01.md
          「每一层的单测全绿, 端到端闭环不通」

设计思路:
1. 真实进程, 不是 TestClient —— spawn 一个真实的 uvicorn 子进程
   (随机空闲端口), 用 httpx 打真实 HTTP。main.py 的 lifespan、CORS、
   路由注册顺序、SSE 真流式全部在环 —— 这些正是进程内测试永远验不到、
   而 2026-10-01 验证报告里连环断裂的那一层。
2. 数据绝对隔离 —— SQLITE_PATH/UPLOAD_DIR/CHECKPOINT_DB_PATH/
   BM25_INDEX_PATH 全部指向 pytest 临时目录。本项目曾发生测试写生产库
   的事故 (AGENTS.md §21/§23), E2E 起的是完整 app, 隔离必须比单元测试更严。
3. 降级开关全部显式关闭 —— WEKNORA_ENABLED=false (不碰外部知识库)、
   TASK_SCHEDULER_ENABLED=false (巡检由用例手动驱动, 时序确定)、
   VRSTAFF_DISABLE_MODEL_WARMUP=1 (不加载 4.5GB 本地模型, 启动秒级)。
   Neo4j/Milvus 不在环: /api/health 报 degraded 而非 5xx, 这本身就是一个
   被断言的降级行为 (约定 #14: 降级必须可观测)。
4. ⭐ **两个进程, 一套路径** —— E2E 同时跑着两个进程:
   被测进程(uvicorn 子进程, env 由本文件注入) 与 测试进程(pytest 本体,
   env 来自 .env / 调用方环境)。两者对"数据文件在哪"的认知**可能不同**。
   本目录已经因此踩过两次:
     · SQLite: 用例用自己进程的 settings.SQLITE_PATH 改库 → 改到**生产库**去
     · BM25:   用例用自己进程的 settings.BM25_INDEX_PATH 读索引 → 读到
       **生产索引**(假绿: 断言过了, 但验的根本不是被测进程写的那份),
       或读到不存在的路径(直接 FileNotFoundError 红)。
   ⇒ 规矩: **凡是要读写"被测进程写出的文件", 一律用 e2e_server fixture
   暴露出来的权威路径**(bm25_index_path / sqlite_path / ...),
   不许用自己进程的 settings.*。守卫:
   backend/tests/test_e2e_path_isolation_guard.py

⭐⭐ 数据隔离的**真正前提**(2026-10-22 批次 7-H 实测出来的):
   `config._derive_runtime_paths` 的契约是"根被显式设置 → 根是整棵树的权威,
   6 条派生路径一律按根重算, **不管它们自己有没有被单独设置过**"。
   而 `backend/.env` 里通常钉着根 ⇒ 子进程读到 .env 后根就是显式的
   ⇒ 光注入 SQLITE_PATH / BM25_INDEX_PATH 等**会被逐条覆盖**,
     E2E 直接写生产库 + 生产 BM25 索引。
   ⇒ 所以 env 里**必须**显式给 `VRSTAFF_DATA_DIR` = 本次运行的临时目录
     (环境变量优先级高于 .env, 能压过它), 并让 6 条派生路径的布局
     与 config 的派生规则逐字一致。
   守卫: backend/tests/test_e2e_path_isolation_guard.py

LangChain/LangGraph 抽象映射: 无 (纯 HTTP 层, 不 import app 任何模块 ——
这是有意的: 测试进程与被测进程零共享状态)。

运行方式:
    cd backend && pytest tests_e2e -m e2e -v          # 全量 (llm 用例需 key)
    cd backend && pytest tests_e2e -m "e2e and not llm" -v   # 跳过 LLM 用例
    make test-e2e / make test-e2e-fast
================================================================
"""

import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

# ------------------------------------------------------------
# 定位与常量
# ------------------------------------------------------------

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 与生产 main.py 行为一致: E2E 也加载 backend/.env (LLM key 检测用)。
#: 已存在的环境变量不会被覆盖。
from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_ROOT / ".env")

#: 测试桩凭据: 不在源码里写 fake-key-*/probe-pass 字面量, 一律从 env
#: 读, 缺省时用一次性 UUID 兜底 (见 _test_credentials.py docstring)。
from tests_e2e._test_credentials import fake_admin_pwd, fake_jwt_secret, fake_llm_key  # noqa: E402


#: LLM 可用性: 决定 @llm 用例是否 skip (conftest 钩子统一处理)。
#: ⚠️ CI 会给测试进程注入占位 key (如 'sk-test-dummy') —— 有占位等于没有,
#:    否则 llm 用例会拿假 key 打真端点, 401 假失败。
def _llm_key_present() -> bool:
    for name in ("LLM_API_KEY", "DEEPSEEK_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if not value:
            continue
        low = value.lower()
        if "dummy" in low or low.startswith(("sk-test", "test-", "ci-")):
            continue
        return True
    return False


HAS_LLM = _llm_key_present()

# ------------------------------------------------------------
# 凭据: 会话期动态生成, 不落源码 (硬编码凭据是安全扫描红线)。
# 种子 admin 密码由同一值注入子进程 env, 生命周期 = 本 pytest 进程。
# ------------------------------------------------------------

E2E_ADMIN_PASSWORD = fake_admin_pwd()
#: JWT_SECRET_KEY 缺失时 lifespan fail-fast 拒绝启动 (main.py P0-03,
#: 要求 ≥32 字节)
#:
#: ⚠️ 这两个值**必须**经 `tests_e2e/_test_credentials.py` 生成 ——
#:   那里同时负责「显式 env 优先 + 一次性 UUID 兜底」的口径, 且不在源码里
#:   写凭据字面量（安全扫描红线）。此前这里自己拼 `uuid4()`，既绕过了 env
#:   覆盖口径，也让 `_test_credentials` 的两个导出变成"导了不用"的死符号。
E2E_JWT_SECRET = fake_jwt_secret()

#: 启动超时: uvicorn 冷启动 import langchain 全家桶约 10-30s, 留足余量
SERVER_STARTUP_TIMEOUT = 180.0

#: 任务执行超时: LLM 多轮 (intent + supervisor + 员工作答/工具循环) 可达数分钟
TASK_TIMEOUT = 420.0

#: httpx 超时: POST /tasks/{id}/run 是同步执行 (await execute_task 后才返回),
#: 响应可能挂几分钟 —— 默认 5s 超时必炸
HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=60.0, pool=60.0)


# ------------------------------------------------------------
# marker 处理: 本目录全部测试自动带 e2e; 无 LLM key 时 llm 用例统一 skip
# ------------------------------------------------------------

#: 用 `--offline-llm` 打开: llm 用例改打**假 LLM**, 不需要真实 key,
#: 也不产生真实 token 花费, 断言变成完全确定性 (见 E2E_LLM_MODE)。
#: ⚠️ 值在 pytest_configure 里写入 —— addoption 阶段手上只有 Parser,
#:    拿不到选项值 (Parser 没有 getoption; 那是 Config 的方法)。
OFFLINE_LLM = False


def pytest_addoption(parser):
    """E2E 专属开关, 不进 pyproject 的共享配置。

    ⚠️ 为什么不在 pyproject 里加: 共享 ini 被 L0-L5 套件共用, 在那里塞一个
    只对 tests_e2e 有意义的选项, 等于让所有开发者都要知道 E2E 的内部开关。
    conftest 的 addoption 只在本目录的收集期生效。
    """
    parser.addoption(
        "--offline-llm",
        action="store_true",
        default=False,
        help="llm 用例改打 scripts/dev/fake_llm_server.py 的假 LLM "
        "(无需真实 key, 结果确定, 适合 CI)",
    )


def pytest_configure(config):
    """在这里(而非 addoption)读值: 此时拿到的才是 Config。"""
    global OFFLINE_LLM
    OFFLINE_LLM = bool(config.getoption("--offline-llm", default=False))


def llm_mode() -> str:
    """llm 用例当前跑在哪种 LLM 上。

    "real" = backend/.env 的真 key (默认, 忠实反映线上)
    "fake" = scripts/dev/fake_llm_server.py 的 OpenAI 兼容假服务

    ⭐ 做成**函数**而不是模块常量: 常量会在 addoption 之前被求值,
    于是它永远等于 "real" —— 用例里 `if llm_mode() == "fake"` 于是成了
    死分支, 看起来接好了, 实际从来没生效过。同类教训: "配置相关的量"
    一律延迟到真正读的时候再算。

    两种模式下**断言完全相同** —— 这是本设计的全部意义: 用例不因为
    换了 LLM 就换掉断言, 所以真 LLM 跑出来的绿是有意义的, 假 LLM 跑
    出来的绿同样覆盖同一条链路。
    """
    return "fake" if OFFLINE_LLM else "real"


def pytest_collection_modifyitems(config, items):
    for item in items:
        item.add_marker(pytest.mark.e2e)
    if HAS_LLM or OFFLINE_LLM:
        return
    skip = pytest.mark.skip(
        reason="需要真实 LLM key (backend/.env 的 LLM_API_KEY / DEEPSEEK_API_KEY), "
        "或加 --offline-llm 走假 LLM"
    )
    for item in items:
        if "llm" in item.keywords:
            item.add_marker(skip)


# ------------------------------------------------------------
# 子进程管理
# ------------------------------------------------------------


def _free_port() -> int:
    """向 OS 要一个空闲端口 (绑定后立即释放; 极小概率被抢, 可接受)。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stop_process_tree(proc: subprocess.Popen) -> None:
    """杀掉服务进程整棵树。

    Windows 用 taskkill /T: uvicorn 虽然跑在 python 进程内, 但保险起见
    按树杀 (与 start.sh 同款做法, 防止半杀留下占端口的僵尸)。
    """
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def fake_llm():
    """会话期假 LLM 服务。**仅在 `--offline-llm` 下真的起**。

    ⚠️ 这个 fixture 被 e2e_server 依赖, 所以它**绝不能无条件 skip**:
    skip 会沿依赖链把 e2e_server 一起废掉, 于是**真实 LLM 档的所有用例
    都会变成 skipped**(实测踩过: 5/5 skipped, 而 .env 里明明有 key)。
    正确写法是"不开就交还控制权"—— 假 LLM 只在需要时才起。
    """
    if not OFFLINE_LLM:
        # 真实 LLM 档: 不起假服务, 但也不能 skip (会连坐 e2e_server)
        yield None
        return
    sys.path.insert(0, str(BACKEND_ROOT))
    from scripts.dev.fake_llm_server import FakeLLMServer

    server = FakeLLMServer().start()
    try:
        yield server
    finally:
        server.stop()


def _link_real_models(target: Path) -> str | None:
    """把**真实**模型目录挂进隔离数据根 (只读链接), 返回挂载说明。

    与浏览器级 E2E (`frontend/e2e/globalSetup.ts::linkModels`) 同一套路:
    模型是 ~4.4GB 的**只读资产**, 复制一份要几分钟, 而链接是 O(1) 的。

    ⭐ 不 import app.config: E2E 的规矩是"测试进程与被测进程零共享状态",
      而且 config 的路径字段在**测试进程**里指向的常常是**生产** ——
      拿它来算模型目录, 就是在拿生产路径当真相。
      ⇒ 这里只认**环境变量**(conftest 顶部已 load_dotenv 过 backend/.env):
        E2E_MODELS_DIR > MODELS_DIR > <VRSTAFF_DATA_DIR>/models。
      都没有 ⇒ 返回 None(向量路降级), **绝不猜 config 的默认值** ——
      默认值指向 D: 的迁移前旧副本(那块盘每 16 秒复位一次), 读它会挂死。

    返回: "symlink -> <real>" / "junction -> <real>" / None
    """
    explicit = os.environ.get("E2E_MODELS_DIR") or os.environ.get("MODELS_DIR")
    if explicit:
        real = Path(explicit)
    else:
        root = os.environ.get("VRSTAFF_DATA_DIR")
        if not root:
            return None
        real = Path(root) / "models"
    if not real.is_dir():
        return None

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return None
    try:
        os.symlink(real, target, target_is_directory=True)
        return f"symlink -> {real}"
    except OSError:
        pass
    if os.name == "nt":
        # Windows: os.symlink 需要"开发者模式"或管理员; junction 不需要。
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(target), str(real)],
            capture_output=True,
            text=True,
            errors="replace",
        )
        if proc.returncode == 0:
            return f"junction -> {real}"
    return None


@pytest.fixture(scope="session")
def e2e_server(tmp_path_factory, fake_llm):
    """session 级: 起一个隔离配置的真实 uvicorn, 全部测试共用。

    返回 SimpleNamespace(base_url=..., log_path=..., proc=...)。
    """
    from types import SimpleNamespace

    tmp_dir = tmp_path_factory.mktemp("e2e_server")
    # ⚠️ 目录布局必须与 `config.Settings._derive_runtime_paths` 的派生规则**逐字一致**
    #   (数据根 → <root>/sqlite/... , <root>/uploads , <root>/workspace , <root>/models)。
    #   原因见下面 "数据根 = 临时目录" 那段: 根一旦显式设置, 这 6 条路径**全部**
    #   按根重算 —— 子进程里生效的是派生值, 不是我们注入的那几个。
    sqlite_dir = tmp_dir / "sqlite"
    sqlite_dir.mkdir()
    upload_dir = tmp_dir / "uploads"
    upload_dir.mkdir()
    workspace_dir = tmp_dir / "workspace"
    workspace_dir.mkdir()
    models_dir = tmp_dir / "models"
    log_path = tmp_dir / "uvicorn_e2e.log"
    port = _free_port()

    # ⭐ BM25 索引是**包拥有的**（它索引的是包内文档的切块）⇒ 路径按包分:
    #   <root>/packs/<pack_id>/bm25_index.pkl
    #   换包后旧索引留在旧位置 —— 否则"上一个包的词条进了新包的索引"，
    #   切包不串味就破了（规约决策 47）。
    # ⚠️ 这里的布局必须与 `config.Settings._derive_runtime_paths` **逐字一致**:
    #   根显式时 6 条派生路径全部按根重算 ⇒ 注入值会被覆盖，
    #   布局不一致 = 测试与被测进程指向不同的文件（下面那段注释讲的就是这个坑）。
    pack_dir = tmp_dir / "packs" / "it_support"
    pack_dir.mkdir(parents=True)

    # ⭐⭐ 四条隔离路径在这里**只算一次**, 子进程 env 与测试进程共用同一批值。
    #
    # 为什么必须是同一个值 —— E2E 是**两个进程**:
    #   · 被测进程(uvicorn 子进程): env 由 conftest 注入 → 写 BM25 索引到这里
    #   · 测试进程(pytest): 读 .env / 自己的环境变量 → **可能是另一条路径**
    # 两个进程两个环境, 于是"服务端写的文件"与"测试读的文件"可能不是同一个。
    # 这个坑在本目录**踩过两次**:
    #   · SQLite 版: 测试直接改 settings.SQLITE_PATH → 改的是**生产库**
    #     (见 test_e2e_fullstack.py 里那段注释)
    #   · BM25 版: 测试用 settings.BM25_INDEX_PATH 读索引 → 读到的可能是
    #     生产索引(假绿, 且违反"绝不碰生产数据"), 也可能是根本不存在的路径(红)
    # 所以**权威路径由本 fixture 产出并显式暴露**(bm25_index_path 等),
    # 测试一律从 server 命名空间取, 不再从自己进程的 settings 取。
    bm25_index = pack_dir / "bm25_index.pkl"
    sqlite_path = sqlite_dir / "conversations.db"
    checkpoint_db = sqlite_dir / "checkpoints.db"

    # ⭐ 把真实模型目录挂进隔离数据根(只读链接) —— 与浏览器级 E2E 同一套路。
    #   拿不到就退化成"向量路不可用"(快速降级), 绝不猜路径。
    models_link = _link_real_models(models_dir)

    # ⚠️ PYTHONUTF8=1: app 里大量中文 print, Windows 子进程默认走 GBK
    #    编码, 遇到 emoji/特殊字符会 UnicodeEncodeError 把 lifespan 打死
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        # ⭐⭐⭐ 数据根 = 本次运行的临时目录 (2026-10-22, 批次 7-H)。
        #
        #   为什么必须显式设根 —— 这是**实测**出来的, 不是推演:
        #     `config._derive_runtime_paths` 的契约是"根被显式设置 → 根是整棵树的权威,
        #     6 条派生路径一律按根重算, **不管它们自己有没有被单独设置过**"。
        #     而 `backend/.env` 里通常钉着根(本机: VRSTAFF_DATA_DIR=C:/vrstaff-data)
        #     ⇒ 子进程读到 .env 后根就是显式的 ⇒ 下面那 4 条**逐条被覆盖**!
        #     实测(往 os.environ 注入 tmp 路径后再读 settings):
        #       SQLITE_PATH = C:/vrstaff-data/sqlite/conversations.db   ← 生产库
        #     ⇒ "数据隔离四件套"在有 .env 的机器上**完全无效**,
        #       E2E 会写生产库 + 生产 BM25 索引。
        #   设了根之后: 6 条路径全部落在 tmp_dir ⇒ 彻底隔离, 且**压得过 .env**
        #     (pydantic-settings 的优先级: 环境变量 > .env)。
        "VRSTAFF_DATA_DIR": str(tmp_dir),
        # 数据隔离四件套 —— 绝不碰生产库(值来自上面统一算出的那批路径)
        "SQLITE_PATH": str(sqlite_path),
        "UPLOAD_DIR": str(upload_dir),
        "CHECKPOINT_DB_PATH": str(checkpoint_db),
        "BM25_INDEX_PATH": str(bm25_index),
        # ⭐ 这两条也是派生路径, 根显式时会被重算 —— 显式写出来是为了
        #   "派生规则变了能立刻看见"(而不是悄悄跑到别处)。
        "WORKSPACE_DIR": str(workspace_dir),
        "MODELS_DIR": str(models_dir),
        # 降级开关: 显式关闭, 行为确定
        "WEKNORA_ENABLED": "false",
        "TASK_SCHEDULER_ENABLED": "false",
        "VRSTAFF_DISABLE_MODEL_WARMUP": "1",
        # ⭐ 重排模型**不加载** (2026-10-22 批次 7-H):
        #   重排是进程内 ~2.2GB cross-encoder, 冷加载时 torch 反序列化
        #   **长时间独占 GIL** ⇒ 事件循环被饿死。实测 (2026-10-22 首跑):
        #   watchdog 的 120s 预算早就到期了, 但主线程**拿不到 GIL**,
        #   连那行"降级"日志都打不出来 —— 整个请求冻了 **42 分钟**,
        #   审批 POST 排队到 600s 读超时, 4 条用例失败。
        #   ⇒ E2E 本来就"不验精排"(见下方取舍说明), 那就**别加载**它:
        #     请求路径彻底不碰大模型, 也就没有 GIL 争抢。
        #   守卫: tests/test_model_local_load_guard.py::test_e2e_env_does_not_load_reranker
        "RERANK_ENABLED": "false",
        # ⭐ 允许"请求路径按需加载" (2026-10-23 批次 7-I):
        #   加载的唯一合法入口已收敛成"启动期预加载", 而 E2E **显式关掉了预热**
        #   (VRSTAFF_DISABLE_MODEL_WARMUP=1, 见上) ⇒ 若不放行按需加载,
        #   E2E 的向量路会**永远**不可用 —— 那不是 E2E 要验的东西, 只是
        #   把被测环境改成了另一种配置。
        #   ⇒ 这里显式开逃生舱, 让 E2E 的模型可用性与 7-H 之前**逐字一致**
        #     (重排仍然不加载 —— 那是 7-H 单独钉的口径)。
        #   守卫: tests/test_model_preload_gate_guard.py::test_e2e_env_allows_load_on_request
        "MODEL_LOAD_ON_REQUEST": "true",
        # ⭐ 启动期导入包内文档（规约决策 47）—— **只跑词法路**。
        #   词法路（BM25）直接由**包文件**建成，不需要 Milvus 也不需要嵌入模型
        #   ⇒ E2E 环境因此有**真语料**可检索（此前检索恒空，
        #     真模型冒烟只能反复换词再检索，打满工具步上限）。
        #   向量路不跑：E2E 显式关掉了预热且本地模型没下载（4.5GB），
        #     跑它只会拖慢启动并留下一条无意义的失败。
        #   守卫: tests/test_pack_import_wiring_guard.py
        "VRSTAFF_PACK_IMPORT_STAGES": "bm25",
        # 可复现凭据 (会话期生成, 见文件头)
        "JWT_SECRET_KEY": E2E_JWT_SECRET,
        "ADMIN_SEED_PASSWORD": E2E_ADMIN_PASSWORD,
        "PORT": str(port),
    }

    # ⚠️ 假 LLM 覆盖必须在 **.env 之后**: e2e_server 显式 env 优先于
    #    load_dotenv, 而 LLM_BASE_URL 在 backend/.env 里指向真供应商。
    #    顺序反了 → --offline-llm 静默打真端点(烧 token 且不确定),
    #    症状是"加了 --offline-llm 结果还是随机失败"。
    if OFFLINE_LLM:
        env.update(
            {
                "LLM_BASE_URL": fake_llm.base_url,
                "LLM_API_KEY": fake_llm_key(),
                "LLM_MODEL": "fake-llm-e2e",
                "LLM_PROVIDER": "openai",
                "LLM_PROTOCOL": "openai",
                # ⭐ 关掉 MiniMax 私有参数: provider 已是 openai,
                #    thinking/reasoning_split 只有 minimax 会带, 这里一并钉死,
                #    避免以后换默认 provider 时 stub 收到非标准字段。
                "LLM_THINKING": "off",
            }
        )

    # ⭐ 关于模型预热: 在环档**刻意不开**，这是一个用实测换来的结论，
#    不是还没做完 (2026-10-10 两条路都走过):
#
#    · 关预热(默认, 即上面 VRSTAFF_DISABLE_MODEL_WARMUP=1): 首次 embed
#      落在请求路径上同步加载 bge-m3, 本机 CPU 实测 >4 分钟 —— 慢, 但**能跑完**。
#    · 开预热: 更糟。warmup_models() **依次**加载 embed + reranker(~4.5GB),
#      实测 E2E 后端在加载 reranker(393 权重)时**进程直接崩掉**
#      (httpx: Server disconnected without sending a response)。
#
#    ⚠️ 日志证明崩溃点在 insert+flush **之后** —— 摄取其实已经完成,
#      Milvus 里也确实写进去了(documents row_count=4)。是预热把一个
#      已经可用的服务打死, 不是摄取有问题。
#
#    取舍: 在环档验「摄取 → 向量 → 检索 → 召回」这条主线, **不验精排**。
#    要验精排需要一台内存足够的机器(GPU 或大内存)。
#
#    ⭐ 2026-10-22 (批次 7-H): 这个取舍原先只是**注释里的约定**, 代码并不执行 ——
#    重排模型照样在请求路径上被懒加载, 于是 2026-10-22 首跑整整卡了 42 分钟。
#    现在由 RERANK_ENABLED=false **真正落地**这条约定 (见上面 env 里的说明)。

    # ⚠️ 让**测试进程自己**的 settings 也指向这份索引。
    #   它只是**第二道防线**: 测试用例一律从 e2e_server.bm25_index_path 取权威值,
    #   这里改的是"万一有人在测试进程里直接用 settings.BM25_INDEX_PATH"这种情况
    #   —— 那种用法在 pytest 进程里解析出的是 .env/环境变量里的路径(可能是生产),
    #   一旦读文件就会**碰生产数据**。
    #   ⚠️ 若 app.config 已被提前 import(单例已建), 改环境变量不生效 ——
    #      所以它只是防线, 不是机制。机制是上面暴露出来的 bm25_index_path。
    os.environ["BM25_INDEX_PATH"] = str(bm25_index)

    with open(log_path, "ab") as log_file:
        proc = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn",
                "app.main:app",
                "--host", "127.0.0.1",
                "--port", str(port),
            ],
            cwd=str(BACKEND_ROOT),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + SERVER_STARTUP_TIMEOUT
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                # 进程提前退出 = 启动失败, 把日志尾部甩出来
                tail = _read_log_tail(log_path)
                raise RuntimeError(
                    f"E2E 服务进程启动即退出 (exit={proc.returncode})。\n"
                    f"--- uvicorn 日志尾部 ---\n{tail}"
                )
            try:
                # ⚠️ 超时必须 > /api/health 在依赖降级时的响应时间:
                #   health 会真实探测 Milvus, Milvus 未启动时 pymilvus gRPC
                #   wait_for_channel_ready 要等 ~3.4s 才返回 (实测), 3.0s
                #   客户端超时会导致永远等不到 200 → 全套 E2E 假死在启动等待。
                #
                # ⭐ 2026-10-22 (批次 7-G, E-9): /api/health 在**依赖降级**时
                #   回 **503** (不再是 200) ⇒ 这里不能再用 "==200" 判就绪,
                #   否则 E2E 环境(本机没起 Docker)会永远等不到 200 → 假死。
                #   正确的判据是"**收到 HTTP 响应**" —— 进程起来了就算就绪;
                #   依赖是否可用由各用例自己断言 (test_e2e_health_auth 里
                #   显式断言 status 与状态码一致)。
                resp = httpx.get(f"{base_url}/api/health", timeout=10.0)
                if resp.status_code in (200, 503):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            _stop_process_tree(proc)
            tail = _read_log_tail(log_path)
            raise RuntimeError(
                f"E2E 服务 {SERVER_STARTUP_TIMEOUT}s 内未就绪。\n"
                f"--- uvicorn 日志尾部 ---\n{tail}"
            )
    except BaseException:
        _stop_process_tree(proc)
        raise

    server = SimpleNamespace(
        base_url=base_url,
        log_path=log_path,
        proc=proc,
        port=port,
        # ⭐ 权威路径: 被测进程实际写在哪, 测试就读哪。
        #   用例**必须**从这里取, 不许用自己进程的 settings.*(两个进程两个环境)。
        bm25_index_path=str(bm25_index),
        sqlite_path=str(sqlite_path),
        checkpoint_db_path=str(checkpoint_db),
        upload_dir=str(upload_dir),
        # ⭐ 数据根与模型挂载情况 —— 诊断"向量路为什么降级"时第一眼要看这两个。
        data_root=str(tmp_dir),
        workspace_dir=str(workspace_dir),
        models_dir=str(models_dir),
        models_link=models_link,
    )
    yield server

    _stop_process_tree(proc)


def _read_log_tail(log_path: Path, lines: int = 60) -> str:
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
        return "\n".join(content.splitlines()[-lines:])
    except OSError:
        return "(日志文件不可读)"


# ------------------------------------------------------------
# HTTP 客户端
# ------------------------------------------------------------


class E2eClient:
    """带认证态的 httpx 薄封装。一个登录身份 = 一个实例。"""

    def __init__(self, base_url: str, token: str | None = None):
        self.base_url = base_url
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.Client(
            base_url=base_url, headers=headers, timeout=HTTP_TIMEOUT
        )

    def get(self, path: str, **kw) -> httpx.Response:
        return self._client.get(path, **kw)

    def post(self, path: str, **kw) -> httpx.Response:
        return self._client.post(path, **kw)

    def put(self, path: str, **kw) -> httpx.Response:
        return self._client.put(path, **kw)

    def delete(self, path: str, **kw) -> httpx.Response:
        return self._client.delete(path, **kw)

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        """任意方法（`GET`/`POST`/`PUT`/...）—— 枚举型守卫要用。

        闸门守卫要按「路由注册了哪些方法」逐条打过去 ⇒ 需要一个能发
        **任意** HTTP 方法的入口（`get`/`post`/... 四个快捷方法不够用）。
        """
        return self._client.request(method, path, **kw)

    def sse(self, path: str, payload: dict) -> list[dict]:
        """POST 一个 SSE 端点, 阻塞收完全部事件, 返回事件 dict 列表。

        事件格式 (api/chat.py::_sse): 每条为 `data: {json}\\n\\n`。
        认证走 Authorization header (client 级 headers 已带, stream 调用继承)
        —— 2026-11-04 起 `?token=` query 通道已关闭(H4: token 进 URL 泄日志),
        这里曾拼的 query 参数一并移除。
        """
        events: list[dict] = []
        with self._client.stream(
            "POST",
            path,
            json=payload,
            headers={"Accept": "text/event-stream"},
            timeout=httpx.Timeout(connect=10.0, read=600.0, write=60.0, pool=60.0),
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                body = line[len("data:"):].strip()
                if not body:
                    continue
                try:
                    events.append(json.loads(body))
                except json.JSONDecodeError:
                    events.append({"type": "_unparsed", "raw": body})
        return events


@pytest.fixture(scope="session")
def admin_client(e2e_server) -> E2eClient:
    """种子 admin 的已登录客户端 (users 表为空时 lifespan 按注入密码 seed)。"""
    tokens = _login(e2e_server.base_url, "admin", E2E_ADMIN_PASSWORD)
    return E2eClient(e2e_server.base_url, tokens["access_token"])


@pytest.fixture(scope="session")
def admin_password() -> str:
    """种子 admin 密码 (会话期生成, 与注入子进程 env 的值一致)。"""
    return E2E_ADMIN_PASSWORD


def _login(base_url: str, username: str, password: str) -> dict:
    resp = httpx.post(
        f"{base_url}/api/auth/login",
        json={"username": username, "password": password},
        timeout=HTTP_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


# ------------------------------------------------------------
# 可复用操作 (以 fixture 工厂形式暴露给用例)
# ------------------------------------------------------------


@pytest.fixture(scope="session")
def make_user(admin_client):
    """经 admin API 建号并返回已登录客户端。

    建号响应直接返回 {user_id, initial_password} (admin.py::create_user),
    无需再调 reset-password。用户名带随机后缀: 跨文件/跨用例不冲突。
    """

    def _make(role_id: str = "role_editor") -> tuple[E2eClient, dict]:
        username = f"e2e_{role_id.replace('role_', '')}_{uuid.uuid4().hex[:8]}"
        resp = admin_client.post(
            "/api/admin/users",
            json={"username": username, "role_ids": [role_id]},
        )
        resp.raise_for_status()
        body = resp.json()
        user_id = body["user_id"]
        password = body["initial_password"]
        tokens = _login(admin_client.base_url, username, password)
        client = E2eClient(admin_client.base_url, tokens["access_token"])
        return client, {"id": user_id, "username": username, "password": password}

    return _make


@pytest.fixture(scope="session")
def make_task(admin_client):
    """建任务并返回任务 dict (断言 201 + PENDING 起步)。"""

    def _make(
        employee_id: str,
        goal: str,
        title: str | None = None,
        actor: E2eClient | None = None,
        **extra,
    ) -> dict:
        client = actor or admin_client
        resp = client.post(
            "/api/tasks",
            json={
                "title": title or goal[:30],
                "goal": goal,
                "employee_id": employee_id,
                **extra,
            },
        )
        assert resp.status_code == 201, f"建任务失败: {resp.status_code} {resp.text}"
        task = resp.json()
        assert task["status"] == "PENDING", task
        return task

    return _make


def run_task_to_completion(client: E2eClient, task_id: str) -> dict:
    """驱动任务到终态或 WAITING_APPROVAL, 返回 run 端点响应。

    run 是同步执行 (await execute_task), 响应即结果; 这里只做兜底轮询,
    处理"响应说 EXECUTING 但实际已收敛"的理论竞态。
    """
    resp = client.post(f"/api/tasks/{task_id}/run")
    resp.raise_for_status()
    result = resp.json()
    if result.get("status") in {"DONE", "FAILED", "CANCELLED", "WAITING_APPROVAL"}:
        _skip_on_llm_quota(result)
        return result
    deadline = time.monotonic() + TASK_TIMEOUT
    while time.monotonic() < deadline:
        current = client.get(f"/api/tasks/{task_id}").json()
        if current.get("status") in {
            "DONE", "FAILED", "CANCELLED", "WAITING_APPROVAL"
        }:
            _skip_on_llm_quota(current)
            return current
        time.sleep(1.0)
    raise TimeoutError(f"任务 {task_id} 在 {TASK_TIMEOUT}s 内未到终态/等待态: {result}")


#: LLM 供应商配额/限流的错误特征 —— 配额耗尽是环境容量问题, 不是被测
#: 行为的失败, 标 skip 而不是红 (key 缺失同理: 有 key 但额度打光了)。
_LLM_QUOTA_MARKERS = ("rate_limit", "429", "用量上限", "quota")


def _skip_on_llm_quota(result: dict) -> None:
    err = str(result.get("error") or "")
    if result.get("status") == "FAILED" and any(
        m in err.lower() for m in _LLM_QUOTA_MARKERS
    ):
        pytest.skip(f"LLM 配额耗尽/限流, 环境问题跳过: {err[:140]}")


@pytest.fixture(scope="session")
def run_to_completion():
    """暴露 run_task_to_completion 给用例。"""
    return run_task_to_completion


def wait_for_approval(client: E2eClient, task_id: str, timeout: float = 30.0) -> dict:
    """轮询审批列表, 找到指定任务的 pending 审批单并返回。

    审批单由总线在动作落 PENDING_APPROVAL 时自动创建 —— 这是被断言的
    行为本身 (曾断在"approve 只改审批表, 什么都不会发生"的接缝上)。
    ⭐ 8-L: GET /api/approvals 的响应体是 **对象** {approvals, total}
    (裸 list 时前端只能拿 len() 当待批总数, 超过 limit 会永久封顶)。
    旧写法(裸数组)一并兼容。
    """
    deadline = time.monotonic() + timeout
    last: list = []
    while time.monotonic() < deadline:
        resp = client.get("/api/approvals", params={"status_filter": "pending"})
        resp.raise_for_status()
        body = resp.json()
        last = body if isinstance(body, list) else body.get("approvals", [])
        for item in last:
            if item.get("task_id") == task_id:
                return item
        time.sleep(0.5)
    raise TimeoutError(
        f"任务 {task_id} 的审批单 {timeout}s 内未出现; pending 列表: {last}"
    )


@pytest.fixture(scope="session")
def wait_approval():
    return wait_for_approval
