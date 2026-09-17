"""
================================================================
conftest.py — 全局 stubs (供所有 test_* 共享)
================================================================
许多模块 (documents/graph/chat) 间接 import langchain/neo4j/chromadb/jieba 等重依赖.
本 conftest 在所有测试前安装 fake 模块, 避免导入失败.
真实业务功能测试 (需要这些依赖) 应在 Docker 环境中跑, 本地以 mock 为主.
================================================================
"""

import sys
import types
import pytest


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
    if "neo4j" not in sys.modules:
        m = types.ModuleType("neo4j")
        m.GraphDatabase = lambda *a, **kw: None
        m.Driver = object
        sys.modules["neo4j"] = m
    if "chromadb" not in sys.modules:
        m = types.ModuleType("chromadb")
        m.PersistentClient = lambda *a, **kw: None
        m.EphemeralClient = lambda *a, **kw: None
        sys.modules["chromadb"] = m
        sub = types.ModuleType("chromadb.config")
        sub.Settings = type("Settings", (), {})
        sys.modules["chromadb.config"] = sub
    if "rank_bm25" not in sys.modules:
        m = types.ModuleType("rank_bm25")
        m.BM25Okapi = _FakeBM25
        m._FakeBM25 = _FakeBM25
        m._unpickle_fake_bm25 = _unpickle_fake_bm25
        sys.modules["rank_bm25"] = m
    if "jieba" not in sys.modules:
        m = types.ModuleType("jieba")
        # jieba.lcut stub: 简单按字符切分 (够测试用)
        m.lcut = lambda text: list(text)
        m.suggest_freq = lambda *a, **kw: None
        m.add_word = lambda *a, **kw: None
        m.load_userdict = lambda *a, **kw: None
        sys.modules["jieba"] = m
    if "pypdf" not in sys.modules:
        m = types.ModuleType("pypdf")
        m.PdfReader = lambda *a, **kw: None
        sys.modules["pypdf"] = m
    if "docx" not in sys.modules:
        m = types.ModuleType("docx")
        m.Document = lambda *a, **kw: None
        sys.modules["docx"] = m
    if "langchain" not in sys.modules:
        m = types.ModuleType("langchain")
        m.agents = types.ModuleType("langchain.agents")
        m.agents.create_tool_calling_agent = lambda *a, **kw: None
        m.agents.AgentExecutor = type("AgentExecutor", (), {})
        m.agents.create_react_agent = lambda *a, **kw: None
        sys.modules["langchain"] = m
        sys.modules["langchain.agents"] = m.agents
    if "langchain_core" not in sys.modules:
        m = types.ModuleType("langchain_core")
        mm = types.ModuleType("langchain_core.messages")
        # kwargs-accepting message stubs (real langchain uses keyword-only args)
        def _make_msg(**kw):
            return type("M", (), kw)()
        mm.HumanMessage = _make_msg
        mm.SystemMessage = _make_msg
        mm.AIMessage = _make_msg
        mm.BaseMessage = _make_msg
        mm.ToolMessage = _make_msg
        mp = types.ModuleType("langchain_core.prompts")
        mp.ChatPromptTemplate = type("ChatPromptTemplate", (), {})
        mt = types.ModuleType("langchain_core.tools")
        mt.tool = lambda f: f  # pass-through decorator
        m.messages = mm
        m.prompts = mp
        m.tools = mt
        sys.modules["langchain_core"] = m
        sys.modules["langchain_core.messages"] = mm
        sys.modules["langchain_core.prompts"] = mp
        sys.modules["langchain_core.tools"] = mt
    if "langchain_openai" not in sys.modules:
        def _fake_chat_openai(*a, **kw):
            return type("LLM", (), {"invoke": lambda self, x: type("R", (), {"content": "stub"})()})()
        m = types.ModuleType("langchain_openai")
        m.ChatOpenAI = _fake_chat_openai
        sys.modules["langchain_openai"] = m
    if "langgraph" not in sys.modules:
        m = types.ModuleType("langgraph")
        m.graph = types.ModuleType("langgraph.graph")
        sm = types.ModuleType("langgraph.graph.message")
        sm.add_messages = lambda: lambda x: x
        m.graph.message = sm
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
    state 污染其他测试."""
    for name in list(sys.modules):
        if name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]
    # 重装 stubs (因 app.* 被清了, 依赖它们的 stub 也需重新生成)
    _install()
    yield
    for name in list(sys.modules):
        if name in _REAL_APP_MODULES or name.startswith("app."):
            del sys.modules[name]


_install()
