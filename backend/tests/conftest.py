"""
================================================================
conftest.py — 全局 stubs (供所有 test_* 共享)
================================================================
许多模块 (documents/graph/chat) 间接 import langchain/neo4j/pymilvus/jieba 等重依赖.
本 conftest 优先使用真实依赖 (find_spec 探测, 不执行模块代码);
仅当真实依赖缺失时才安装 fake 模块, 保证裸环境也能跑测试.
================================================================
"""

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
    if not _available("chromadb"):
        m = types.ModuleType("chromadb")
        m.PersistentClient = lambda *a, **kw: None
        m.EphemeralClient = lambda *a, **kw: None
        sys.modules["chromadb"] = m
        sub = types.ModuleType("chromadb.config")
        sub.Settings = type("Settings", (), {})
        sys.modules["chromadb.config"] = sub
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
_REAL_APP_MODULES = [
    "app.graph.state", "app.agents.diagnostic", "app.agents.knowledge",
    "app.agents.troubleshoot", "app.agents.business", "app.agents.claim",
    "app.agents.diagnostic_tools",
]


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
    """
    for name in list(sys.modules):
        if name == "app" or name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]
    # 重装 stubs (因 app.* 被清了, 依赖它们的 stub 也需重新生成)
    _install()
    yield
    for name in list(sys.modules):
        if name == "app" or name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]


_install()
