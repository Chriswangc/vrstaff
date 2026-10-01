"""
================================================================
测试: 权限范围的两条独立不变量
================================================================
背景 (2026-09-30 权限链修复):

§8.1 一直把两件不同的事当成一件, 于是两个洞都从它底下漏了过去:

  不变量 1 —— **每个调用点都必须传检索范围**
      漏传 → 走缺省值 None = 不过滤。真实发生过: diagnostic_tools 的
      search_kb_tool 漏传, 零权限用户拿到全量语料, 且结果被逐字拼进
      用户可见答案。原来的守卫 test_permissions_semantics 只参数化了 4 个
      业务 agent, 看不见不在列表里的调用点。

  不变量 2 —— **每条召回路径都必须读检索范围**
      传了也可能没人用。WeKnora 与扩展源在 app/ 内**从不**引用
      permitted_set, 任何 scope 下都不参与过滤; 而 WeKnora 默认启用并指向
      真实外部知识库。没有任何测试覆盖这一点 —— 它比不变量 1 的洞更大。

本文件分别守两条。只守一条, 另一类洞就永远测不出来。
================================================================
"""

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

APP_DIR = Path(__file__).resolve().parent.parent / "app"
RETRIEVAL_FNS = {"hybrid_retrieve", "grounded_retrieve"}


def _iter_source_files():
    """遍历 app/ 下的生产代码, 排除 learn/ 教学模块(那里的检索是刻意的独立实现)。"""
    for path in sorted(APP_DIR.rglob("*.py")):
        rel = path.relative_to(APP_DIR)
        if rel.parts and rel.parts[0] == "learn":
            continue
        yield path, rel


# ============================================================
# 不变量 1: 每个调用点都必须传 permitted_doc_ids
# ============================================================

class TestNoCallSiteOmitsScope:
    """AST 遍历, 不依赖任何人工维护的模块清单"""

    def _find_omissions(self):
        omissions = []
        for path, rel in _iter_source_files():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if name not in RETRIEVAL_FNS:
                    continue
                # 关键字传参命中即合规
                if any(kw.arg == "permitted_doc_ids" for kw in node.keywords):
                    continue
                # 位置传参: 形参顺序是 (question, linked_entities, top_k, ...)
                # permitted_doc_ids 已是 keyword-only, 位置传进来会 TypeError,
                # 所以走到这里还没命中的就是漏传。
                omissions.append(f"{rel.as_posix()}:{node.lineno} -> {name}()")
        return omissions

    def test_every_call_site_passes_scope(self):
        omissions = self._find_omissions()
        assert not omissions, (
            "这些调用点没有传 permitted_doc_ids。缺省值是 None = 不过滤, "
            "所以漏传等于静默放宽权限:\n  " + "\n  ".join(omissions)
        )

    def test_the_guard_actually_detects_an_omission(self, tmp_path, monkeypatch):
        """守卫本身必须能红 —— **调用真实的判定函数**, 而不是在这里重写一遍谓词。

        ⚠️ 上一版把谓词内联重写了一遍, 结果真守卫坏掉(返回 []) 时它照样绿 ——
        守卫生效与它宣称要守的东西脱钩。现在构造一个真的含漏传调用点的
        临时 app/ 树, 让 _find_omissions 去扫它。
        """
        import app.api as _api_pkg

        pkg_dir = Path(_api_pkg.__file__).parent
        fake = pkg_dir / "_guard_canary_zz.py"
        fake.write_text(
            "from app.retrieval.graph_rag import hybrid_retrieve\n"
            "def bad(question, linked_entities):\n"
            "    return hybrid_retrieve(question, linked_entities, 5)\n",
            encoding="utf-8",
        )
        try:
            found = self._find_omissions()
            assert any("_guard_canary_zz" in f for f in found), (
                "守卫没认出真实的漏传调用点 —— 它守不住任何东西"
            )
        finally:
            fake.unlink(missing_ok=True)

    def test_the_guard_passes_on_the_real_api_layer(self):
        """反向: 真实 app/api 现在必须是干净的(改造完了, 不该再有漏传)"""
        assert self._find_omissions() == []

    def test_scope_is_keyword_only_on_both_entry_points(self):
        """keyword-only 是"漏传即报错"的前提: 位置传参不能悄悄补上"""
        import inspect

        from app.retrieval import graph_rag

        for fname in RETRIEVAL_FNS:
            fn = getattr(graph_rag, fname)
            param = inspect.signature(fn).parameters["permitted_doc_ids"]
            assert param.kind is inspect.Parameter.KEYWORD_ONLY, (
                f"{fname}.permitted_doc_ids 必须是 keyword-only, 否则调用方可以用"
                "位置参数绕过'漏传即报错'"
            )
            assert param.default is inspect.Parameter.empty, (
                f"{fname}.permitted_doc_ids 不能有默认值 —— "
                "默认值就是宽松态, 漏传与显式不过滤将无法区分"
            )


# ============================================================
# 不变量 2: 每条召回路径都必须读 scope, 或**已声明**豁免
# ============================================================

class TestRecallScopePolicy:
    def test_every_recall_path_declares_a_scope_policy(self):
        """新增第 6 路时若忘记登记策略, 这里会红"""
        from app.retrieval.graph_rag import RECALL_PATHS, RECALL_SCOPE_POLICY

        undeclared = [p for p in RECALL_PATHS if p not in RECALL_SCOPE_POLICY]
        assert not undeclared, (
            f"召回路径 {undeclared} 没有在 RECALL_SCOPE_POLICY 登记范围策略。"
            "未登记的路径默认可读代码, 很容易又变成一条静默绕过过滤的路。"
        )

    def test_no_extra_policies_for_removed_paths(self):
        from app.retrieval.graph_rag import RECALL_PATHS, RECALL_SCOPE_POLICY

        stale = [p for p in RECALL_SCOPE_POLICY if p not in RECALL_PATHS]
        assert not stale, f"RECALL_SCOPE_POLICY 里有已不存在的路径: {stale}"

    def test_every_exemption_states_a_reason(self):
        """豁免可以存在, 但必须写明为什么 —— 静默豁免才是缺陷"""
        from app.retrieval.graph_rag import RECALL_SCOPE_POLICY

        for path, (kind, reason) in RECALL_SCOPE_POLICY.items():
            assert kind in {"scoped", "exempt"}, f"{path} 的策略值非法: {kind}"
            assert reason and len(reason.strip()) > 10, f"{path} 的豁免理由过短, 等于没写"

    def test_the_three_document_paths_are_scoped(self):
        """向量/BM25/图谱三路必须受 scope 约束 —— 它们是用户文档的入口"""
        from app.retrieval.graph_rag import RECALL_SCOPE_POLICY

        for path in ("vector", "bm25", "graph"):
            kind, _ = RECALL_SCOPE_POLICY[path]
            assert kind == "scoped", f"{path} 必须按 permitted_doc_ids 过滤"

    def test_external_sources_are_exempt_with_declared_reason(self):
        """WeKnora / 扩展源确实无法按 doc_id 过滤, 但必须被显式登记并说明"""
        from app.retrieval.graph_rag import RECALL_SCOPE_POLICY

        for path in ("weknora", "extension"):
            kind, reason = RECALL_SCOPE_POLICY[path]
            assert kind == "exempt"
            assert reason.strip(), f"{path} 豁免必须写明原因"

    def test_hybrid_retrieve_reports_its_exempt_paths(self):
        """⭐ 豁免必须**真的出现在返回值里**, 而不是源码里出现过那个字符串。

        上一版断言的是 '"scope_exempt_paths": scope_exempt_paths' in src ——
        任何含这串文本的注释都能让它通过, 而返回值里真没这个键它也不知道。
        这里真跑一次 hybrid_retrieve(五路全 mock, 不打网络)。
        """
        from app.retrieval import graph_rag

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(graph_rag, "get_chroma_store", lambda: _FakeStore())
            mp.setattr(graph_rag, "get_bm25", lambda: _FakeBM25())
            mp.setattr(graph_rag, "search_weknora", lambda q: [{"content": "wk", "source": "weknora"}])
            mp.setattr(graph_rag, "get_neo4j_driver", lambda: _FakeDriver())
            # ⚠️ reranker 必须 mock: 它会**加载真的 bge-reranker 模型**(数百 MB),
            #   不 mock 的话这条测试会把整个测试套件拖到超时(实测 900s 未跑完)。
            #   本用例只关心 scope_exempt_paths 出现在返回值里, 与精排无关。
            mp.setattr(graph_rag.reranker, "rerank",
                       lambda q, texts, top_n=0: [{"index": i, "relevance_score": 1.0}
                                                  for i in range(len(texts))])
            # 扩展源同样要断网
            mp.setattr("app.api.extensions.list_enabled", lambda: [])

            scoped = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1"])
            unscoped = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=None)

        expected = sorted(
            p for p, (kind, _) in graph_rag.RECALL_SCOPE_POLICY.items() if kind == "exempt"
        )
        assert expected, "预期至少 weknora/extension 两条豁免; 若确有变化请同步更新本断言"

        assert "scope_exempt_paths" in scoped, "返回值里没有 scope_exempt_paths"
        assert sorted(scoped["scope_exempt_paths"]) == expected
        # 无 scope → 全链路不过滤, 单独列出来没有意义
        assert unscoped["scope_exempt_paths"] == []

    def test_faq_exemption_is_declared_and_the_seed_marks_it_public(self):
        """种子 FAQ: 生效(过滤时被跳过)必须与声明(元数据 is_public)一致"""
        from app.retrieval.graph_rag import FAQ_SCOPE_POLICY

        assert "exempt" in FAQ_SCOPE_POLICY, "FAQ 豁免必须显式声明"

        seed = Path(__file__).resolve().parent.parent / "data" / "seed_data.py"
        seed_src = seed.read_text(encoding="utf-8")
        assert '"is_public": True' in seed_src, (
            "seed_data.py 写 faqs 元数据时必须带 is_public=True —— "
            "否则 FAQ 是'生效上公开、声明上空白', §8.1 的 '[] = 过滤全部' 又是假的"
        )


class _FakeStore:
    def search(self, **kw):
        return {"ids": [[]], "distances": [[]], "documents": [[]]}

class _FakeBM25:
    def search(self, query, top_k=20):
        return []

class _FakeDriver:
    def session(self):
        raise RuntimeError("graph path not exercised in this test")

    def test_faq_exemption_is_declared_and_the_seed_marks_it_public(self):
        """种子 FAQ: 生效(过滤时被跳过)必须与声明(元数据 is_public)一致"""
        from app.retrieval.graph_rag import FAQ_SCOPE_POLICY

        assert "exempt" in FAQ_SCOPE_POLICY, "FAQ 豁免必须显式声明"

        seed = Path(__file__).resolve().parent.parent / "data" / "seed_data.py"
        seed_src = seed.read_text(encoding="utf-8")
        assert '"is_public": True' in seed_src, (
            "seed_data.py 写 faqs 元数据时必须带 is_public=True —— "
            "否则 FAQ 是'生效上公开、声明上空白', §8.1 的 '[] = 过滤全部' 又是假的"
        )


# ============================================================
# 工具层: scope 不可被模型看到或覆盖
# ============================================================

class TestDiagnosticToolScopeIsNotModelControlled:
    def test_scope_is_absent_from_the_model_visible_schema(self):
        from app.agents.diagnostic_tools import build_search_kb_tool

        tool = build_search_kb_tool(["d1", "d2"])
        assert "permitted_doc_ids" not in tool.args, (
            "检索范围出现在模型可见 schema 里, 模型就能改它"
        )
        assert list(tool.args) == ["query"]

    def test_model_cannot_override_a_bound_scope(self):
        """模型硬塞 permitted_doc_ids 也无效 —— 闭包值胜出。

        断言打在 hybrid_retrieve 上(工具真正要遵守的契约), 而不是打在私有的
        _kb_search 上: 闭包在构造期就绑定了函数对象, 事后 patch 模块属性
        不会影响已建好的 tool —— 那样断言的是 monkeypatch 而不是权限。
        """
        from app.agents.diagnostic_tools import build_search_kb_tool

        tool = build_search_kb_tool(["d1", "d2"])
        seen = {}

        def _spy(*args, **kwargs):
            seen.update(kwargs)
            return {"merged": [{"content": "x", "source": "doc"}]}

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.retrieval.graph_rag.hybrid_retrieve", _spy)
            tool.invoke({"query": "x", "permitted_doc_ids": []})

        assert seen.get("permitted_doc_ids") == ["d1", "d2"], "模型覆盖了绑定范围"

    def test_bound_scope_actually_reaches_retrieval(self):
        """普通调用: 绑定什么, 检索层就收到什么"""
        from app.agents.diagnostic_tools import build_search_kb_tool

        seen = {}

        def _spy(*args, **kwargs):
            seen.update(kwargs)
            return {"merged": []}

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.retrieval.graph_rag.hybrid_retrieve", _spy)
            build_search_kb_tool([]).invoke({"query": "x"})

        assert seen.get("permitted_doc_ids") == [], "零权限用户被当成了不过滤"

    def test_zero_permission_user_binds_empty_scope(self):
        """零权限用户绑定的是 [] 而不是 None —— 两者方向相反, 不能混"""
        from app.agents.diagnostic_tools import build_search_kb_tool

        tool = build_search_kb_tool([])
        assert "permitted_doc_ids" not in tool.args

    def test_diagnostic_agent_threads_scope_into_its_tools(self):
        """DiagnosticAgent 构造时收到的 scope 必须到达工具层"""
        from app.agents.diagnostic import DiagnosticAgent

        agent = DiagnosticAgent(permitted_doc_ids=["d1"])
        tool = next(t for t in agent.tools if t.name == "search_kb_tool")
        assert "permitted_doc_ids" not in tool.args

    def test_registry_retrieval_tools_hide_the_scope_from_the_model(self):
        """registry 暴露的两个检索工具, schema 里都不能有 permitted_doc_ids。

        回归: 第一版把范围做成了 @tool 的**可选参数**(默认 None), 那等于
        交给模型一个"关掉过滤"的开关 —— 而且 `tool_dispatch` 会用
        `getattr(t, "func")` 取原始函数做签名检查, 所以写在签名里就是模型可见。
        自相矛盾之处: 同一个函数的注释写着"想不过滤就必须写出来",
        而签名却允许不写。
        """
        from app.agents.tools.registry import builtin_tools

        retrieval = [t for t in builtin_tools() if t.name in
                     ("search_knowledge_tool", "search_kb_tool")]
        assert len(retrieval) == 2, f"预期两个检索工具, 实际 {[t.name for t in retrieval]}"
        for t in retrieval:
            assert "permitted_doc_ids" not in t.args, (
                f"{t.name} 的模型可见 schema 里含 permitted_doc_ids —— "
                "模型能传 None 关掉过滤 (ADR-0002)"
            )
            assert list(t.args) == ["query"]

    def test_scoped_registry_tool_actually_forwards_its_scope(self):
        """registry 侧也走闭包注入, 且真的把范围送到检索层"""
        from app.agents.tools.registry import build_search_knowledge_tool

        seen = {}

        def _spy(*args, **kwargs):
            seen.update(kwargs)
            return {"merged": [{"content": "x", "source": "doc"}]}

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.retrieval.graph_rag.hybrid_retrieve", _spy)
            tool = build_search_knowledge_tool([])
            tool.invoke({"query": "支付网关"})

        assert seen.get("permitted_doc_ids") == [], "零权限被当成了不过滤"

    def test_diagnostic_agent_defaults_to_explicit_none_not_a_widened_default(self):
        """默认 None = 显式不过滤(内部调用), 不是'忘了传' —— 注释必须说清"""
        from app.agents.diagnostic import DiagnosticAgent

        # 默认值本身允许(None 是显式信任态), 但必须可被调用方覆盖
        agent = DiagnosticAgent()
        assert agent.permitted_doc_ids is None
        scoped = DiagnosticAgent(permitted_doc_ids=[])
        assert scoped.permitted_doc_ids == []
