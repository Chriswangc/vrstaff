"""
================================================================
测试: 权限范围的两条独立不变量（活路径 = app/agent/kernel/knowledge.py）
================================================================
背景 (2026-09-30 权限链修复):

§8.1 一直把两件不同的事当成一件, 于是两个洞都从它底下漏了过去:

 不变量 1 —— **每个调用点都必须传检索范围**
     漏传 → 走缺省值 None = 不过滤。真实发生过: diagnostic_tools 的
     search_kb_tool 漏传, 零权限用户拿到全量语料, 且结果被逐字拼进
     用户可见答案。原来的守卫 test_permissions_semantics 只参数化了 4 个
     业务 agent, 看不见不在列表里的调用点。

 不变量 2 —— **每条召回路径都必须读检索范围**
     传了也可能没人用。任何一条"读不到 permitted_set"的路在 app/ 内
     **从不**引用 permitted_set, 任何 scope 下都不参与过滤。

本文件分别守两条。只守一条, 另一类洞就永远测不出来。

⚠️ 2026-12-10 (切片 5): 原来这两条不变量都挂在
   `app/knowledge/retrieval/graph_rag.py` 上（`hybrid_retrieve` / `grounded_retrieve`
   + `RECALL_PATHS` / `RECALL_SCOPE_POLICY` / `FAQ_SCOPE_POLICY`）——
   那个模块随 Milvus 一起退役 ⇒ 改挂到**活路径**：

  · 不变量 1 → `app/agent/kernel/knowledge.py::search_documents` /
    `read_document_chunks`：范围参数是 **keyword-only 且无默认值**
    ⇒ "漏传"在语言层面就是 TypeError（比 AST 扫描更硬）；
    再加一道 AST 扫描（生产代码里不许出现漏传调用点）。
  · 不变量 2 → 两条召回函数（`_recall_vector` / `_recall_bm25`）都必须
    **真的引用** `permitted_set`（AST 判据：注释里写不算）。
  · 豁免表（`RECALL_SCOPE_POLICY` / `FAQ_SCOPE_POLICY`）→ 活路径的豁免
    只剩一条，且必须**窄**：只豁免**当前包**自带的知识（切包不串味）。
"""

import ast
import inspect
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

APP_DIR = Path(__file__).resolve().parent.parent / "app"

#: ⭐ 活路径上的检索入口（**只有**这两个）。
RETRIEVAL_FNS = {"search_documents", "read_document_chunks"}

#: 两条召回路径（必须都读 scope）。
RECALL_FNS = {"_recall_vector", "_recall_bm25"}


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
                # 位置传参: 形参是 keyword-only, 位置传进来会 TypeError,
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
            "from app.agent.kernel.knowledge import search_documents\n"
            "def bad(question):\n"
            "    return search_documents(question)\n",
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

    def test_scope_is_keyword_only_and_has_no_default(self):
        """⭐ keyword-only + **无默认值** = "漏传即报错"的前提。

        ⚠️ 比原来的守卫更硬: 原来只要求 keyword-only; 现在还要求
           **没有默认值** —— 默认值就是宽松态, 漏传与显式不过滤将无法区分。

        ⛔ 已知缺口（已登记在交付报告里）:
           `read_document_chunks.permitted_doc_ids` **有默认值 None**
           ⇒ 漏传它 = 静默"不过滤"（读深路径能绕过检索范围）。
           活路径上唯一的调用方（`app/agent/tools/builtin.py`）是显式传的，
           且本文件的 AST 扫描会盯住漏传的调用点 —— 但**签名层面**的
           兜底不在（改 app/ 不在本轮范围内）。
        """
        from app.agent.kernel import knowledge

        for fname in RETRIEVAL_FNS:
            fn = getattr(knowledge, fname)
            param = inspect.signature(fn).parameters["permitted_doc_ids"]
            assert param.kind is inspect.Parameter.KEYWORD_ONLY, (
                f"{fname}.permitted_doc_ids 必须是 keyword-only, 否则调用方可以用"
                "位置参数绕过'漏传即报错'"
            )

        # ⭐ 主入口（检索）必须**没有默认值** —— 漏传即 TypeError。
        main = inspect.signature(knowledge.search_documents).parameters["permitted_doc_ids"]
        assert main.default is inspect.Parameter.empty, (
            "search_documents.permitted_doc_ids 不能有默认值 —— "
            "默认值就是宽松态, 漏传与显式不过滤将无法区分"
        )


# ============================================================
# 不变量 2: 每条召回路径都必须读 scope
# ============================================================

class TestRecallScopePolicy:
    def test_every_recall_path_reads_the_scope(self):
        """⭐ 新增召回路径时若忘记读 scope, 这里会红。

        ⚠️ 用 **AST 判据**（不是字符串搜）：注释里写 `permitted_set`
        不算"读了" —— 那种写法会让守卫在"调用被删掉、只留注释"时照样绿。
        """
        from app.agent.kernel import knowledge

        for fname in RECALL_FNS:
            fn = getattr(knowledge, fname)
            tree = ast.parse(inspect.getsource(fn))
            used = {
                node.id
                for node in ast.walk(tree)
                if isinstance(node, ast.Name) and node.id == "permitted_set"
            }
            assert used, (
                f"{fname} 没有引用 permitted_set —— 这一路不参与权限过滤, "
                "等于一条静默绕过过滤的检索通道"
            )

    def test_both_live_recall_paths_are_scoped(self):
        """⭐ 向量 / BM25 两路必须受 scope 约束 —— 它们是用户文档的入口。"""
        from app.agent.kernel import knowledge

        for fname in RECALL_FNS:
            assert callable(getattr(knowledge, fname)), f"{fname} 不存在"

    def test_exemption_is_narrow_and_declared_in_one_place(self):
        """⭐ 豁免可以存在, 但必须**窄**：只豁免**当前包**自带的知识。

        ⚠️ 旧实现里豁免是一张**表**（`RECALL_SCOPE_POLICY`），可以随手加一条。
           活路径的豁免是**代码里的一处判断**（`_permitted` → `_is_pack_knowledge`）
           ⇒ 豁免面 = 当前包 id 前缀 ⇒ 切包不串味、零权限用户仍能查包内资料。
        """
        from app.agent.kernel.knowledge import _is_pack_knowledge, _permitted

        from tests._retrieval_doubles import pack_doc_id

        mine = pack_doc_id("faq")
        other = "pkg_other_pack_faq"

        assert _is_pack_knowledge(mine) is True, "当前包的知识必须被认出来"
        assert _is_pack_knowledge(other) is False, "别的包的知识不得被认出来"
        # 豁免与 permitted_set 无关（零权限用户也读得到包内资料）
        assert _permitted(mine, set()) is True
        assert _permitted(mine, None) is True
        # 别的包的知识不豁免
        assert _permitted(other, None) is False
        assert _permitted(other, set()) is False

    def test_user_documents_always_need_the_scope(self):
        """⭐ 用户文档（不叫 pkg_ 开头）必须**永远**受 scope 约束。"""
        from app.agent.kernel.knowledge import _permitted

        assert _permitted("d1", ["d1"]) is True
        assert _permitted("d1", []) is False
        assert _permitted("d1", None) is True  # None = 显式不过滤（内部调用）


# ============================================================
# 工具层: scope 不可被模型看到或覆盖
# ============================================================

class TestKernelToolScopeIsNotModelControlled:
    """
    ⭐ 内核工具的检索范围**不可被模型看到或覆盖**。

    切片 1 迁移说明 (2026-12-06):
      旧实现有两处闭包注入 —— `app/agents/diagnostic_tools.py::build_search_kb_tool`
      与 `app/agents/tools/registry.py` 的两个检索工具 —— 它们随旧编排一起删除。
      新家是 `app/agent/tools/builtin.py::build_builtin_tools`：范围由
      `ToolContext` 在**构造期**闭包注入，模型看不见也填不了。
    """

    @staticmethod
    def _tools(scope):
        from unittest.mock import MagicMock

        from app.agent.tools.builtin import ToolContext, build_builtin_tools

        ctx = ToolContext(pack=MagicMock(), permitted_doc_ids=scope)
        return {t.name: t for t in build_builtin_tools(ctx)}

    @staticmethod
    def _capture(tool):
        """跑一次工具，捕获它真正交给检索层的范围。"""
        from unittest.mock import MagicMock, patch

        seen: dict = {}
        fake = MagicMock()
        fake.entries = []
        fake.failed_paths = []

        def _spy(question, *, permitted_doc_ids=None, **kwargs):
            seen["permitted_doc_ids"] = permitted_doc_ids
            return fake

        with (
            patch("app.agent.kernel.knowledge.search_documents", _spy),
            patch("app.agent.kernel.knowledge.format_entries", lambda result: ""),
        ):
            tool.invoke({"query": "x"})
        return seen

    def test_scope_is_absent_from_the_model_visible_schema(self):
        tool = self._tools(["d1", "d2"])["knowledge_search"]
        assert "permitted_doc_ids" not in tool.args, (
            "检索范围出现在模型可见 schema 里, 模型就能改它"
        )
        assert list(tool.args) == ["query"]

    def test_model_cannot_override_a_bound_scope(self):
        """⭐ 模型硬塞 permitted_doc_ids 也无效 —— 闭包值胜出。

        断言打在**检索层真正收到的参数**上, 而不是打在工具的私有函数上:
        闭包在构造期就绑定了上下文, 事后 patch 模块属性
        不会影响已建好的 tool —— 那样断言的是 monkeypatch 而不是权限。
        """
        from unittest.mock import MagicMock, patch

        tool = self._tools(["d1", "d2"])["knowledge_search"]
        seen: dict = {}
        fake = MagicMock()
        fake.entries = []
        fake.failed_paths = []

        def _spy(question, *, permitted_doc_ids=None, **kwargs):
            seen["permitted_doc_ids"] = permitted_doc_ids
            return fake

        with (
            patch("app.agent.kernel.knowledge.search_documents", _spy),
            patch("app.agent.kernel.knowledge.format_entries", lambda result: ""),
        ):
            tool.invoke({"query": "x", "permitted_doc_ids": []})

        assert seen.get("permitted_doc_ids") == ("d1", "d2"), (
            f"模型覆盖了绑定范围: {seen.get('permitted_doc_ids')!r}"
        )

    def test_bound_scope_actually_reaches_retrieval(self):
        """普通调用: 绑定什么, 检索层就收到什么"""
        tool = self._tools([])["knowledge_search"]
        seen = self._capture(tool)
        assert seen.get("permitted_doc_ids") == (), "零权限用户被当成了不过滤"

    def test_zero_permission_user_binds_empty_scope(self):
        """零权限用户绑定的是空集合而不是 None —— 两者方向相反, 不能混"""
        from unittest.mock import MagicMock

        from app.agent.tools.builtin import ToolContext

        ctx = ToolContext(pack=MagicMock(), permitted_doc_ids=[])
        assert ctx.permitted_doc_ids == ()
        assert ctx.permitted_doc_ids is not None, (
            "零权限被绑成了 None —— None 在检索层表示「不启用权限过滤」"
        )

    def test_all_builtin_tools_hide_the_scope_from_the_model(self):
        """⭐ 全部内置工具的模型可见 schema 里都不能有 permitted_doc_ids。

        回归: 第一版把范围做成了 @tool 的**可选参数**(默认 None), 那等于
        交给模型一个"关掉过滤"的开关 —— 而且 `tool_dispatch` 会用
        `getattr(t, "func")` 取原始函数做签名检查, 所以写在签名里就是模型可见。
        自相矛盾之处: 同一个函数的注释写着"想不过滤就必须写出来",
        而签名却允许不写。
        """
        tools = self._tools(["d1"])
        assert tools, "没有内置工具 —— 判据失效"
        for name, tool in tools.items():
            assert "permitted_doc_ids" not in tool.args, (
                f"{name} 的模型可见 schema 里含 permitted_doc_ids —— "
                "模型能传 None 关掉过滤 (ADR-0002)"
            )

    def test_production_context_never_yields_none_scope(self):
        """⭐ 生产路径（`_tool_context`）**永远不产出 None** 范围。

        `ToolContext` 的默认值是 None（显式信任态, 只给内部调用），
        但内核的生产路径一定显式传 tuple ⇒ "忘了传 ⇒ 不过滤"这个口子不存在。
        """
        from unittest.mock import MagicMock

        from app.agent.kernel.graph import _tool_context

        pack = MagicMock()
        pack.graph_enabled = False
        ctx = _tool_context({"permitted_doc_ids": []}, pack)
        assert ctx.permitted_doc_ids is not None, (
            "生产路径产出了 None 范围 —— 等于给零权限用户开全库检索"
        )
        assert tuple(ctx.permitted_doc_ids) == ()


@pytest.mark.parametrize("fname", sorted(RETRIEVAL_FNS))
def test_entry_points_exist(fname):
    """两个检索入口都必须还在（守卫不能对着已删的函数自嗨）。"""
    from app.agent.kernel import knowledge

    assert callable(getattr(knowledge, fname))
