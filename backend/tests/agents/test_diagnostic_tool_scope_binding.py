"""
================================================================
模块名: tests/agents/test_diagnostic_tool_scope_binding.py
作用: 检索范围（**权限边界**）在内核里的绑定契约
================================================================
⚠ 切片 1 改写说明（2026-12-06）:
    本文件原守的是**诊断工具集**（`app/agents/diagnostic_tools.py`）的 scope 绑定：
      · 工具集必须能被 LangGraph 的 `ToolNode` 接受；
      · scope 真的进了检索调用；
      · scope 是**构造那一刻的快照**；
      · `[]` 与 `None` 语义不同（`[]` = 全无权，`None` = 不过滤）。

    诊断链随旧编排删除 ⇒ 落点迁到 **app/agent/kernel/knowledge.py**（权限判定）
    与 **app/agent/kernel/state.py**（范围从哪来）。

    ⚠ 逐条对照（哪些随功能没了、哪些还在）:
      · 「能被 ToolNode 接受」⇒ **随旧编排没了**：内核不再用 LangGraph 的
        `ToolNode`，而是自己写的 `tools` 节点（`app/agent/kernel/graph.py`）⇒
        这条不再有承重墙，随之删除（不是被弱化）。
      · 「scope 真的进了检索调用」⇒ **仍成立**，改指内核的闭包注入。
      · 「scope 是快照」⇒ **口径变了**：内核的 `ToolContext` 是**活引用**
        （闭包持有 ctx），不是快照。当前**没有**调用方在构造后改写 ctx，
        但契约不再由代码保证 ⇒ 记为产品侧待确认项（见记录文件）。
      · 「`[]` ≠ `None`」⇒ **仍然成立，而且更承重**：它就是权限旁路的那道门。

守的不变量:
    S1  ⭐ `create_kernel_state` 的 `permitted_doc_ids` **恒为 list**：
        拿不到范围（None）⇒ 落成 `[]`（**无权**那一侧，fail-closed），
        **不是** None（= 不过滤）。
        ⚠ 若它落成 None，零权限用户会拿到全量语料 ⇒ **权限旁路**。
    S2  `[]` 与 `["d1"]` **原样**透传（不被改写成别的意思）。
    S3  ⭐ 知识层的判定函数 `_permitted`：
        零权限（set()）⇒ 用户文档**一条都不许通过**；
        不过滤（None）⇒ 通过；白名单 ⇒ 只有白名单里的通过。
    S4  ⭐ `document_read` 与检索**同一条**边界：
        零权限读不到用户文档；白名单里的文档读得到。

变异锚点: scripts/dev/probe_kernel_scope_boundary_red.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ============================================================
# S1/S2: 范围从 state 出发，语义不得被改写
# ============================================================


class TestScopeComesFromStateUnchanged:
    def test_missing_scope_fails_closed_to_empty_list(self):
        """⭐ 拿不到范围 ⇒ 落成 `[]`（无权），**不是** None（不过滤）。"""
        from app.agent.kernel.state import create_kernel_state

        state = create_kernel_state("问题", permitted_doc_ids=None)

        assert state["permitted_doc_ids"] == [], (
            f"范围缺失时被落成了 {state['permitted_doc_ids']!r} —— "
            "None(=不过滤)会让零权限用户拿到全量语料 ⇒ 权限旁路"
        )

    def test_empty_scope_stays_empty(self):
        from app.agent.kernel.state import create_kernel_state

        state = create_kernel_state("问题", permitted_doc_ids=[])

        assert state["permitted_doc_ids"] == []

    def test_whitelist_is_passed_through_verbatim(self):
        from app.agent.kernel.state import create_kernel_state

        state = create_kernel_state("问题", permitted_doc_ids=["d1", "d2"])

        assert state["permitted_doc_ids"] == ["d1", "d2"], (
            f"白名单被改写了: {state['permitted_doc_ids']!r}"
        )

    def test_scope_is_always_a_list_never_none(self):
        """口径只有一条：**state 里不存在 None**。"""
        from app.agent.kernel.state import create_kernel_state

        for given in (None, [], ["d1"]):
            state = create_kernel_state("问题", permitted_doc_ids=given)
            assert isinstance(state["permitted_doc_ids"], list)
            assert state["permitted_doc_ids"] is not None


# ============================================================
# S3: 知识层的权限判定（纯函数）
# ============================================================


class TestPermittedDecision:
    """`_permitted` 是权限判定的**唯一**落点 ⇒ 直接钉它。"""

    def test_zero_permission_rejects_user_documents(self):
        """⭐ 零权限（`[]`）⇒ 用户文档一条都不许通过。

        ⚠ 这就是「`[]` 被当成 None ⇒ 权限旁路」那道门。
        """
        from app.agent.kernel.knowledge import _permitted

        assert _permitted("doc-a", set()) is False, (
            "零权限放行了用户文档 ⇒ 权限旁路"
        )

    def test_none_means_no_filtering(self):
        """`None` = 不过滤（只允许出现在无用户上下文的内部边界）。"""
        from app.agent.kernel.knowledge import _permitted

        assert _permitted("doc-a", None) is True

    def test_whitelist_allows_only_listed_documents(self):
        from app.agent.kernel.knowledge import _permitted

        assert _permitted("doc-a", {"doc-a"}) is True
        assert _permitted("doc-b", {"doc-a"}) is False

    def test_empty_set_is_not_treated_as_none(self):
        """⭐ 回归锚点：`[]` 与 `None` 在判定层必须**分道扬镳**。"""
        from app.agent.kernel.knowledge import _permitted

        assert _permitted("doc-a", set()) is not _permitted("doc-a", None)


# ============================================================
# S4: 读深与检索同一条边界
# ============================================================


class TestDocumentReadSharesTheSameBoundary:
    def test_zero_permission_cannot_read_user_documents(self):
        """⭐ 零权限读不到用户文档（连存储都不碰）。"""
        from app.agent.kernel.knowledge import read_document_chunks

        out = read_document_chunks("doc-a", permitted_doc_ids=[])

        assert out == [], f"零权限读到了用户文档: {out!r}"

    def test_whitelisted_document_is_readable(self, monkeypatch):
        """白名单里的文档读得到 —— 反向证据（收紧不能把正常路径也堵死）。"""
        from app.agent.kernel import knowledge

        from tests._retrieval_doubles import FakeVectorStore, make_row

        store = FakeVectorStore(
            rows=[make_row("doc-a_chunk_0", document="这里是正文", doc_id="doc-a")]
        )

        monkeypatch.setattr(
            "app.knowledge.retrieval.vector_store.get_vector_store", lambda: store
        )
        monkeypatch.setattr(
            "app.packs.runtime.active_collection", lambda base: f"demo__{base}"
        )

        out = knowledge.read_document_chunks(
            "doc-a", permitted_doc_ids=["doc-a"], limit=2
        )

        assert len(out) == 1, f"白名单里的文档没读到: {out!r}"
        assert "这里是正文" in out[0]["text"]
