"""
================================================================
conftest.py — 全局 stubs (供所有 test_* 共享)
================================================================
许多模块 (documents/graph/chat) 间接 import langchain/neo4j/jieba 等重依赖.
本 conftest 优先使用真实依赖 (find_spec 探测, 不执行模块代码);
仅当真实依赖缺失时才安装 fake 模块, 保证裸环境也能跑测试.
================================================================
"""

import os
import sys
import types
from importlib.util import find_spec
from pathlib import Path

import pytest

# 与生产 main.py 行为一致: 测试进程也加载 backend/.env
# (JWT_SECRET_KEY / DEEPSEEK_API_KEY 等; 已存在的环境变量不会被覆盖)
from dotenv import load_dotenv

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(_BACKEND_ROOT / ".env")

# ============================================================
# ⭐ 切片 5.3：测试连**独立的测试库**，不碰生产库
# ------------------------------------------------------------
# 为什么必须在**任何 app.* import 之前**做:
#   → app/config.py 在 import 期就实例化 settings（settings.PG_DSN 读环境变量），
#     而 tests/conftest.py 的 `_reset_app_modules` 会在每个测试前后清空
#     sys.modules 里的 app.* ⇒ 之后重建的 settings 会**重新读环境变量**。
#     ⇒ 环境变量必须在**这里**（最早）设成测试库, 否则新 settings 会拿回生产库。
# 为什么必须有这一步（详见 tests/_pg_isolation.py 的模块 docstring）:
#   → SQLite 时代测试靠 tmp_path 里的临时文件天然隔离;
#     迁到 PG 后如果还连同一个库, 测试写的 users/tasks 行会**留在生产库**,
#     并且用例之间会互相踩唯一键。
# ============================================================
from tests._pg_isolation import ensure_test_database, test_dsn_for  # noqa: E402

_PRODUCTION_PG_DSN = os.environ.get("PG_DSN") or (
    "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"
)
_TEST_PG_DSN = test_dsn_for(_PRODUCTION_PG_DSN)
os.environ["PG_DSN"] = _TEST_PG_DSN

# ⭐ 切片 5.1：Windows 上把事件循环策略切到 Selector。
#   psycopg3 的异步驱动不支持 ProactorEventLoop（Windows 默认策略），
#   而 PG 相关的异步测试（连接池 / checkpointer）会在事件循环里建连接
#   ⇒ 不切策略 ⇒ 池建不起来（实测: pool initialization incomplete after 30s）。
#   详见 app/storage/loop.py。
from app.storage.loop import ensure_selector_loop_policy  # noqa: E402

ensure_selector_loop_policy()


def _available(name: str) -> bool:
    """真实依赖已安装返回 True。find_spec 只定位不导入, 无副作用。"""
    try:
        return find_spec(name) is not None
    except (ImportError, ValueError):
        return False


# ============================================================
# Picklable BM25 stub (module-level, not nested in function)
# ============================================================

class _FakeBM25:
    """Picklable stub for rank_bm25.BM25Okapi."""
    def __init__(self, corpus):
        self.corpus = corpus
    def get_scores(self, query_tokens):
        # Return decreasing scores; 0 if corpus empty
        if not self.corpus:
            return []
        return [1.0 / (i + 1) for i in range(len(self.corpus))]
    def __reduce__(self):
        return (_unpickle_fake_bm25, (self.corpus,))


def _unpickle_fake_bm25(corpus):
    return _FakeBM25(corpus)


def _install():
    if not _available("neo4j"):
        m = types.ModuleType("neo4j")
        m.GraphDatabase = lambda *a, **kw: None
        m.Driver = object
        sys.modules["neo4j"] = m
    if not _available("rank_bm25"):
        m = types.ModuleType("rank_bm25")
        m.BM25Okapi = _FakeBM25
        m._FakeBM25 = _FakeBM25
        m._unpickle_fake_bm25 = _unpickle_fake_bm25
        sys.modules["rank_bm25"] = m
    if not _available("jieba"):
        m = types.ModuleType("jieba")
        # jieba.lcut stub: 简单按字符切分 (够测试用)
        m.lcut = lambda text: list(text)
        m.suggest_freq = lambda *a, **kw: None
        m.add_word = lambda *a, **kw: None
        m.load_userdict = lambda *a, **kw: None
        sys.modules["jieba"] = m
    if not _available("pypdf"):
        m = types.ModuleType("pypdf")
        m.PdfReader = lambda *a, **kw: None
        sys.modules["pypdf"] = m
    if not _available("docx"):
        m = types.ModuleType("docx")
        m.Document = lambda *a, **kw: None
        sys.modules["docx"] = m
    if not _available("langchain"):
        m = types.ModuleType("langchain")
        m.agents = types.ModuleType("langchain.agents")
        m.agents.create_tool_calling_agent = lambda *a, **kw: None
        m.agents.AgentExecutor = type("AgentExecutor", (), {})
        m.agents.create_react_agent = lambda *a, **kw: None
        sys.modules["langchain"] = m
        sys.modules["langchain.agents"] = m.agents
    if not _available("langchain_core"):
        m = types.ModuleType("langchain_core")
        mm = types.ModuleType("langchain_core.messages")
        # kwargs-accepting message stubs (real langchain uses keyword-only args)
        # 真正的 class (支持 isinstance 检查), 接受任何 kwargs
        def _make_msg(**kw):
            class _Msg:
                def __init__(self, **kw):
                    for k, v in kw.items():
                        setattr(self, k, v)
            return _Msg(**kw)
        class _MsgBase:
            """Dummy message class supporting isinstance() + any kwargs."""
            def __init__(self, **kw):
                for k, v in kw.items():
                    setattr(self, k, v)
            def __call__(self, **kw):
                return _MsgBase(**kw)
        mm.HumanMessage = _MsgBase
        mm.SystemMessage = _MsgBase
        mm.AIMessage = _MsgBase
        mm.BaseMessage = _MsgBase
        mm.ToolMessage = _MsgBase
        mp = types.ModuleType("langchain_core.prompts")
        mp.ChatPromptTemplate = type("ChatPromptTemplate", (), {})
        mt = types.ModuleType("langchain_core.tools")
        # 真正的 LangChain tool stub: 装饰器返回 BaseTool 子类
        def _stub_tool(func=None, **dec_kwargs):
            def _wrap(f):
                class _Tool:
                    name = getattr(f, "__name__", "tool")
                    description = (getattr(f, "__doc__", "") or "").strip()
                    def invoke(self, input_dict):
                        if isinstance(input_dict, dict):
                            return f(**input_dict)
                        return f(input_dict)
                    def run(self, *args, **kwargs):
                        return f(*args, **kwargs)
                    def __call__(self, *args, **kwargs):
                        return f(*args, **kwargs)
                return _Tool()
            if func is not None and callable(func):
                return _wrap(func)
            return _wrap
        mt.tool = _stub_tool
        m.messages = mm
        m.prompts = mp
        m.tools = mt
        sys.modules["langchain_core"] = m
        ml = types.ModuleType("langchain_core.language_models")
        class _BaseChatModel:
            """Stub for langchain_core.language_models.BaseChatModel — used by text2cypher."""
            def invoke(self, *args, **kwargs):
                raise NotImplementedError
        ml.BaseChatModel = _BaseChatModel
        m.language_models = ml
        sys.modules["langchain_core.language_models"] = ml
        sys.modules["langchain_core.messages"] = mm
        sys.modules["langchain_core.prompts"] = mp
        sys.modules["langchain_core.tools"] = mt
    if not _available("langchain_openai"):
        def _fake_chat_openai(*a, **kw):
            return type("LLM", (), {"invoke": lambda self, x: type("R", (), {"content": "stub"})()})()
        m = types.ModuleType("langchain_openai")
        m.ChatOpenAI = _fake_chat_openai
        sys.modules["langchain_openai"] = m
    if not _available("langgraph"):
        m = types.ModuleType("langgraph")
        m.graph = types.ModuleType("langgraph.graph")
        sm = types.ModuleType("langgraph.graph.message")
        sm.add_messages = lambda: lambda x: x
        m.graph.message = sm
        # 暴露 StateGraph / END 等符号，否则 app.graph.router 导入失败
        m.graph.StateGraph = type("StateGraph", (), {})
        m.graph.END = "__end__"
        m.graph.START = "__start__"
        sys.modules["langgraph"] = m
        sys.modules["langgraph.graph"] = m.graph
        sys.modules["langgraph.graph.message"] = sm




# 真实 modules 路径 (供 test_chat_retrieval_filter 用, 必须每次 reset)
#: ⭐ 切片 1 之后旧编排 (app.graph / app.agents / app.domain) 已整体删除,
#: 这里登记**内核**模块 —— 清 sys.modules 的条件是 `name.startswith("app."")`,
#: 本表只是把"必须每次重建的模块"显式列出来给人看。
_REAL_APP_MODULES = [
    "app.agent.kernel.state", "app.agent.kernel.graph", "app.agent.tools.builtin",
    "app.agent.kernel.knowledge", "app.agent.kernel.safety",
]

#: ⭐ 当前生效的隔离目标 (由 _isolate_runtime_paths 填写)。
#:
#: ⭐ 切片 5.5：数据库隔离**不再靠路径** —— SQLite 已整体退役，业务表 /
#:   向量表 / checkpointer 同在 PostgreSQL ⇒ 隔离靠**换库**
#:   （`os.environ["PG_DSN"]` 指向 `<生产库名>_test`，见文件头的
#:   "测试连独立的测试库" 那段）。**环境变量**才是跨实例生效的注入点
#:   （pydantic-settings: env 优先于 .env），而 settings 对象上的补丁
#:   会随 `_reset_app_modules` 清掉 app.* 一起消失。
#:
#: ⇒ 这里剩下的隔离目标只有**文件系统**那侧（上传目录）：上传端点会把
#:   原件写进 UPLOAD_DIR/{doc_id}{ext}，不隔离的话每个用例的原件都会落到
#:   真实数据目录（与 2026-09-28 生产库污染同类的根因，只是换了介质），
#:   而且这些文件永远不会被清（测试不会走真实删除链）⇒ 持续堆积。
#:
#: ⚠️ 为什么不改 config 的派生规则 (根是权威): 那条规则有守卫测试
#:   (tests/test_data_root_single_source.py), 而且它的本意正是
#:   "只改数据根就整棵搬走, 不分裂脑"。这里要的是**测试期**的隔离,
#:   不该动生产期的语义。
_ISOLATION: dict | None = None


def _apply_isolation() -> None:
    """把隔离目标应用到**当前**这一批 app.* 实例上 (可重复调用)。"""
    if not _ISOLATION:
        return
    from app import config as _config

    _config.settings.UPLOAD_DIR = _ISOLATION["uploads"]

    try:
        from app.modules.conversation import router as _conv
    except Exception:
        return
    # PG 时代没有"库文件路径"要记 ⇒ 连接管理器只剩一个初始化标志要复位
    _conv._db_initialized = False
    _conn_mgr = getattr(_conv, "_conn_mgr", None)
    if _conn_mgr is not None and hasattr(_conn_mgr, "reset_for_tests"):
        _conn_mgr.reset_for_tests()


@pytest.fixture(scope="session", autouse=True)
def _ensure_test_pg_database():
    """保证**测试库**存在且 schema 最新（切片 5.3）。

    ⭐ 为什么要有这个 fixture:
       → 测试库可能压根没建过（首次跑 / CI 的干净环境），
         而业务表的 schema 归 Alembic 管 ⇒ 得有人先把库建出来、把迁移跑上去。
    ⚠️ 失败**不抛**:
       → PG 不可达时，套件里绝大多数用例（纯逻辑）仍应能跑；
         真正需要库的用例会自己红，并把原因说清楚。
    """
    ensure_test_database(_TEST_PG_DSN)


@pytest.fixture(autouse=True)
def _reset_app_modules():
    """每个测试前清掉 app.* 的 cached modules, 防止 test_chat_sse_auth 的 fake
    state 污染其他测试.

    ⚠️ 必须连裸 `app` 包一起清（`name == "app"`）: 只清 `app.*` 时, 包对象因被
    其他引用持有而存活, 其 __dict__ 里仍挂着上一个测试的子模块实例 —
    `from app import config` 会经 getattr 命中旧实例而不触发重新 import,
    sys.modules 里却没有它。结果: 测试 fixture 把 DB 路径补丁打在旧实例上,
    而 import 链重新 import 出第二个 app.config（读 .env → 生产库路径）,
    测试数据静默写进生产库, 且 test_list_documents_empty 的 `DELETE FROM
    documents` 会整表清空生产数据 (2026-09-28 实踩)。
    守卫: tests/test_documents_api.py::test_sqlite_isolation_module_identity

    ⭐ 清完之后**必须重新应用隔离** (见 _ISOLATION 的说明): 否则新 import
    出来的 app.config 读 .env 拿回生产路径, 隔离形同虚设。
    """
    for name in list(sys.modules):
        if name == "app" or name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]
    # 重装 stubs (因 app.* 被清了, 依赖它们的 stub 也需重新生成)
    _install()
    # ⭐ 重新应用隔离 —— 清掉 app.* 之后的**新实例**必须也指向临时库
    _apply_isolation()
    yield
    for name in list(sys.modules):
        if name == "app" or name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]


# ============================================================
# ⭐⭐ 全局**文件系统**隔离守卫 (上传目录)
# ============================================================
#
# ⭐ 切片 5.5：数据库侧的隔离已经**换库**（`PG_DSN` → `<生产库名>_test`，
#   见文件头）⇒ 这里不再有任何"临时库文件"，也没有"路径记忆"要清。
#
# 但**上传目录**仍必须隔离：上传端点把原件写进 UPLOAD_DIR/{doc_id}{ext}。
#   只隔离数据库时, 每个测试的原件都会落到真实数据目录 ——
#   与 2026-09-28 生产库污染同类的根因 (测试写生产路径), 只是换了介质。
#   而且这些文件永远不会被清 (测试不会走真实删除链), 会持续堆积。
#
# ⚠️ 必须 monkeypatch.setenv, 而不只是改 settings 对象 ——
#   新 import 的 app.config 走 load_dotenv, 环境变量优先级高于 .env
#   ⇒ 打在 settings 对象上的补丁会随旧模块实例一起被丢弃。
@pytest.fixture(autouse=True)
def _isolate_runtime_paths(tmp_path, monkeypatch):
    """强制所有测试使用临时上传目录, 杜绝写生产文件。"""
    global _ISOLATION
    uploads = tmp_path / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    # setenv 压过 .env —— 这是"重新 import 的 config 也安全"的关键
    monkeypatch.setenv("UPLOAD_DIR", str(uploads))
    # ⭐ 登记隔离目标: _reset_app_modules 清掉 app.* 之后要靠它重新应用
    #   (不登记的话新 import 的实例会读 .env 拿回生产路径, 隔离形同虚设)。
    _ISOLATION = {"uploads": str(uploads)}

    def _apply() -> None:
        """把临时路径应用到**当前**这一批 app.* 实例上。

        ⚠️ 这里改的是 sys.modules 里**此刻已存在**的实例。测试体里
        `from app.api import conversation` 会命中同一个对象, 所以路径生效。
        若测试体 import 的是尚未加载的模块, 它会走 load_dotenv 读到 .env
        的生产路径 —— 那时靠 setenv 兜底(见下方 _patch_future_imports)。
        """
        _apply_isolation()

    def _patch_future_imports() -> None:
        """给"之后才被 import"的 app 模块打上临时路径。

        setenv 只挡得住 config; 若某个模块在 import 期就把路径读进自己
        的常量, 仍可能落到生产目录。
        这里在测试**结束后**再扫一遍 sys.modules 兜底, 把漏网的实例拉回来。
        """
        for name, mod in list(sys.modules.items()):
            if not name.startswith("app.") or mod is None:
                continue
            settings_obj = getattr(mod, "settings", None)
            if settings_obj is None:
                continue
            # ⚠️ 只剩上传目录一个字段: 数据库侧已改成"换库"(环境变量注入),
            #   不再有需要回补的路径字段。
            for field, value in (("UPLOAD_DIR", str(uploads)),):
                if hasattr(settings_obj, field):
                    try:
                        setattr(settings_obj, field, value)
                    except Exception:
                        pass

    _apply()
    yield uploads
    # 复位: 避免下一个测试在清 sys.modules 前用到生产路径
    _apply()
    _patch_future_imports()
    _ISOLATION = None


# ⚠️ 这里**曾经**尝试给隔离库统一种一个 admin 用户, 以修复 5 条 weknora 端点测试
#   (401 User not found: token 里的 username 要能在库中查到)。
#   已撤销 —— 它与 test_admin_api.py 的前提直接冲突:
#     · weknora 测试需要 admin **已存在**
#     · test_admin_api.admin_token 断言 seed_initial_admin() 返回密码,
#       即断言 admin **不存在**
#   两者不可能同时满足, 全局种子导致该文件 16 条 ERROR。
#   改为在需要用户的测试内部自行建号(见 test_profile_endpoint.auth_headers),
#   与本 fixture "只管隔离、不管业务数据" 的职责一致。


# ============================================================
# 给测试文件用的公共入口: 取代各自为战的 temp_db fixture
# ============================================================
# 2026-09-29 之前有 8 个测试文件各写一份临时库 fixture, 全部依赖
# "改 config.settings.SQLITE_PATH" 这个易碎姿势 —— 而 conftest 会删 sys.modules,
# 于是 patch 落在会被丢弃的旧实例上, 测试数据静默写进生产库。
#
# ⭐ 切片 5.5：SQLite 整体退役 ⇒ "临时库文件"这个概念没有了 ⇒
#   隔离改成**换库**（PG_DSN 指向 `<生产库名>_test`，见文件头）。
#   这个 fixture 的**名字**是历史遗留（几十个测试文件按它取参数），
#   但它现在给的是**测试库的 DSN** —— 语义上仍然是"我这次写的是哪个库"。
#
# 保留 tmp_db_path 这个 fixture 名, 是为了让既有测试签名不用改。

@pytest.fixture
def tmp_db_path() -> str:
    """当前这次测试用的**库标识**（PG 时代 = 测试库 DSN）。

    ⚠️ 不要再在测试里改 settings.PG_DSN —— 全局守卫（文件头那段）
    已经把环境变量指到测试库了, 而且各改各的正是生产库污染的根因。
    """
    from app import config
    return config.settings.PG_DSN


# ============================================================
# ⭐⭐⭐ 用例级**数据**隔离（切片 5.5）
# ============================================================
#
# 为什么必须有这一步（SQLite 时代它是白送的）:
#   → SQLite 时代每个用例有一份自己的 .db 文件 ⇒ "库里恰好 N 条"这类
#     计数断言天然成立。
#   → PG 时代测试连的是**同一个测试库** ⇒ 用例之间会互相看见对方的行
#     ⇒ 计数断言被污染（实测: tests/memory/test_org_facts.py 断言 8 == 1）。
#
# 为什么是「清业务表」而不是「换库」:
#   → 换库 = 每个用例建一次 schema（Alembic 迁移）⇒ 慢几十倍；
#     而测试库本来就是"参考数据 + 空数据表"，清数据行就等于回到初始态。
#   → 参考数据表（roles / permissions / role_permissions / teams）**不清**：
#     它们是 `_ensure_tables()` 幂等写进去的种子，清掉会让"读权限目录"的
#     用例在没 seed 的路径上红 —— 那是把 fixture 依赖写进了产品逻辑。
#
# ⭐ 为什么 `users` **要**清:
#   → `seed_initial_admin()` 的语义是"users 表为空时才建 admin 并返回初始密码"，
#     而十几个用例断言"它返回了密码" ⇒ users 必须为空，否则互相踩。
#
# ⚠️ 失败不抛: PG 不可达时绝大多数用例（纯逻辑）仍应能跑；
#   真正需要库的用例会自己红并把原因说清楚。
@pytest.fixture(autouse=True)
def _reset_pg_data():
    """每个用例前清空**业务数据表**（PG 时代的用例隔离）。"""
    from tests._pg_truncation import truncate_data_tables

    truncate_data_tables()
    yield


# ============================================================
# ⭐ trace 账本的用例隔离（切片 5.5）
# ============================================================
#
# 为什么要有它:
#   → 旧形态：每个用例在 `tmp_path` 里造一个**独立的 .db 文件**，
#     tracer 的 `db_path=` 形参把写库指过去 ⇒ 用例之间天然隔离。
#   → 新形态：trace 账本在 **PostgreSQL**（表 `agent_traces`）⇒
#     "每个用例一个库文件"这个前提没了 ⇒ 隔离必须换成
#     **每次用例前后清空这一张表**。
#
# 为什么用清表而不是换库:
#   → 换库要每个用例建一次 schema（Alembic 迁移）⇒ 慢几十倍；
#     而 trace 表是**纯写入**的账本，清掉即可。
#
# ⚠️ 清表只针对 `agent_traces` 这一张表 ⇒ 不会误删别的用例写的业务数据。
# ⚠️ 放在**根 conftest**（不是 tests/observability/conftest.py）：
#   `tests/test_observability.py` 在根目录下，同样要这份隔离 ⇒
#   夹具必须**根级可见**（pytest 的 conftest 只对本目录及子目录生效）。
@pytest.fixture
def trace_db():
    """trace 账本已清空 ⇒ 返回一个**占位值**（调用点不必改形状）。

    ⚠️ 返回值本身没有意义（PG 时代没有"库路径"这回事），
       保留它只是为了不改一屏调用点的签名。
    """
    from app.storage import dbx

    def _truncate() -> None:
        conn = dbx.connect()
        try:
            conn.execute("TRUNCATE TABLE agent_traces")
            conn.commit()
        finally:
            conn.close()

    _truncate()
    yield "pg://test/agent_traces"
    # ⭐ 收尾再清一次: 不把行留给下一个用例（否则"空库"那种断言会假红）
    _truncate()


# ============================================================
# ⭐⭐ 测试期「MCP stdio 子进程记账闸门」（2026-10-24，批次 7-AD）
# ============================================================
#
# 事故形态（7-AB 全量审计实测）:
#   第五路(扩展源召回) 与 agent 工具注册中心 都靠「扩展源清单」决定
#   "要不要真跑扩展源"。
#   ⚠️ 这段是**历史**: 第五路随切片 1 下线, extensions 表与它的种子随
#     切片 2 · 2d 下线 ⇒ 清单的真身换成了**领域包**
#     （`app.agent.tools.toolbinding.server_configs(pack)`）
#     ⇒ 局部闸门的名字也跟着换（`no_extensions` → `no_domain_servers`）。
#   但**症状不变**: 清单非空 ⇒ 逐个真跑 ⇒ 每个拉起一个 **stdio 子进程**。
#
#   全量实测: 整个 `backend/tests` 共拉起 **108 次**子进程 ——
#   其中 **70 次是「意外」**（6 个文件 / 17 条测试）,
#   38 次是合法的（6 个"就是测 MCP"的文件）。
#   症状只有"测试变慢" —— 不报错、不告警、测试照样全绿。
#
# 处置分两层（**为什么不是"全局 autouse 闸门"** —— 实测打脸过）:
#
#   ① **预防（局部）**: 6 个"意外"文件各加一个**模块级** autouse 闸门,
#      把 server 清单替身成空（`tests/_hermetic.py::no_domain_servers`）。
#      放在**文件里**而不是 conftest 里, 是因为:
#      - conftest 级 autouse 的补丁活不过 `_reset_app_modules`
#        （实测: [GATE] 补丁装上了 → [RESET] 清 sys.modules → 补丁随
#          **旧模块对象**一起被丢弃 ⇒ 闸门形同虚设);
#      - 文件级 fixture 晚于 conftest 的 `_reset_app_modules` ⇒ 补丁打在
#        **活着的**模块对象上（实测: 清单读取返回空）。
#
#   ② **检测（全局，fail-closed）**: 会话级在**第三方包**
#      `mcp.client.stdio.stdio_client` 上装「记账 + 放行」探针,
#      逐用例裁决: 起了子进程且没豁免 ⇒ **该用例失败**。
#      打在第三方包上 ⇒ 不在 `_reset_app_modules` 的清理范围 ⇒ 装一次活全程。
#
# ⭐ 豁免是**显式动作**（`@pytest.mark.real_mcp`）:
#   漏写 marker 的测试会**当场红**（fail-closed），而不是"安静地变慢"。
#   白名单由 tests/test_extension_gate_guard.py 与实际用法对账。
#
# ⚠️ 探针的**逻辑**住在 `tests/_mcp_guard.py`（独立模块）——
#   变异注册表里会有直接改测试文件的变异 ⇒ 探针与被测对象同生共死,
#   变异一旦顺手删掉它, 变异就变成 no-op（7-X 实测踩过的坑）。
#   这里只做**接线**。
try:
    from tests import _mcp_guard
except ImportError:  # pragma: no cover —— 极早期 import 失败时不让整个套件挂掉
    _mcp_guard = None

# ============================================================
# ⭐ LLM HTTP 探针（2026-12-06 切片 1 验收期新增）
# ============================================================
# 目标: 测试**不得**真的向 LLM 供应商发请求。
#
# 起因: `tests/agents/test_hitl_observability_guard.py` 单独跑绿、全量跑红
#       （额度用尽 ⇒ 429）⇒ **门禁的结论由额度决定, 不由代码决定**。
#
# 为什么必须**运行时**兜底: 静态判据只能回答「结构上可能连」,
#   回答不了「这次连没连」—— 同一个 agent 类, 不同分支结论相反
#   (纯规则分支 / 早退分支不连 LLM, 生成答案分支连)。
#
# 与 `_mcp_guard` 同款分层: **逻辑住独立模块**（`tests/_llm_http_guard.py`）,
#   变异注册表里会有直接改测试文件的变异 ⇒ 探针与被测对象同生共死,
#   变异一旦顺手删掉它, 变异就变成 no-op。这里只做**接线**。
try:
    from tests import _llm_http_guard
except ImportError:  # pragma: no cover
    _llm_http_guard = None


def pytest_configure(config):  # noqa: ARG001
    """会话开始时装探针。

    ⚠️ 必须在**任何 app 模块被 import 之前**装:
      `app/agent/tools/mcp_client.py` 的三处 `from mcp.client.stdio import
      stdio_client` 都在**函数体内** ⇒ 调用时才解析 ⇒ 只要装得够早就拦得住。
    """
    if _mcp_guard is not None:
        _mcp_guard.install()
    if _llm_http_guard is not None:
        _llm_http_guard.install()


def pytest_runtest_setup(item):
    """开一个新用例的账。

    ⚠️ conftest 的钩子**先于** runner 建 fixture ⇒ 基线早于一切 ⇒
      setup 阶段就起的子进程也算在这个用例头上。
    """
    if _mcp_guard is not None:
        _mcp_guard.begin(item.nodeid)
    if _llm_http_guard is not None:
        _llm_http_guard.begin(item.nodeid)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """用例跑完后裁决:
      ① 起了子进程且没豁免 ⇒ 让这条用例**失败**（MCP 探针）
      ② 真的向 LLM 供应商发了请求 ⇒ 让这条用例**失败**（LLM HTTP 探针）

    ⭐ 为什么在**用例阶段**抛（而不是全局统计）:
      全局统计只能告诉你"这个套件起过 N 次", 不能告诉你**是谁**。
      抛在用例阶段 ⇒ 报错点直接指到元凶那条用例。
    """
    outcome = yield
    # 测试体本来就失败 ⇒ 不掩盖它的报错
    if outcome.excinfo is not None:
        return
    if _mcp_guard is not None:
        exempt = item.get_closest_marker(_mcp_guard.EXEMPT_MARKER) is not None
        msg = _mcp_guard.check(item.nodeid, exempt)
        if msg:
            raise AssertionError(msg)
    if _llm_http_guard is not None:
        llm_exempt = item.get_closest_marker(_llm_http_guard.EXEMPT_MARKER) is not None
        llm_msg = _llm_http_guard.check(item.nodeid, llm_exempt)
        if llm_msg:
            raise AssertionError(llm_msg)


_install()
