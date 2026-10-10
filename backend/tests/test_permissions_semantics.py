"""
================================================================
test_permissions_semantics.py — S2: permitted_doc_ids 的三态语义
================================================================
缺陷 S2: 4 个业务 Agent 写的是 `state.get("permitted_doc_ids") or None`。
空列表 `[]` 是 falsy → 被 `or None` 改写成 `None` → hybrid_retrieve 收到
`None` → permitted_set = None → **完全不过滤**。

后果方向与直觉相反: 零权限用户(最该被拦住的)反而拿到**全量语料**。
「权限过滤没生效」表现为答案质量变高，不会报错、不会告警。

三态语义（本文件即其可执行定义）
----------------------------------------------------------------
| hybrid_retrieve 入参 | 含义                 | 期望行为 | 唯一合法来源                |
|---------------------|----------------------|----------|-----------------------------|
| None（缺省）        | 无权限上下文的内部调用 | 不过滤   | registry.py 的 search_knowledge_tool |
| []                  | 用户对所有文档都无权   | 全过滤   | chat 链路（用户无权限时）      |
| [d1, d2]            | 白名单                | 只放行这些 | chat 链路（用户有权限时）     |

⚠️ 不存在 admin 旁路: 管理员走的是"拿到包含全部 doc_id 的列表"这条 [..] 路径,
   根本不会传 None。所以 `None` 态只有一个来源 —— 无权限上下文的内部调用。
================================================================
"""

from unittest.mock import MagicMock, patch

import pytest

# 4 个转发 permitted_doc_ids 的业务 Agent（参数化覆盖，防止漏网）
AGENT_MODULES = [
    ("app.agents.knowledge", "_run_knowledge_sync"),
    ("app.agents.business", "BusinessAgent"),
    ("app.agents.claim", "ClaimAgent"),
    ("app.agents.troubleshoot", "TroubleshootingAgent"),
]


def _state(permitted_doc_ids):
    """构造一个最小可用的 AgentState"""
    return {
        "messages": [type("M", (), {"content": "ERP-5001 报错怎么办", "type": "human"})()],
        "permitted_doc_ids": permitted_doc_ids,
        "user_id": "u_zero",
        "user_roles": ["viewer"],
        "entities": [],
    }


def _run_agent(module_path, symbol, permitted_doc_ids):
    """跑指定 Agent，捕获它转发给 grounded_retrieve 的 permitted_doc_ids。

    ⚠️ 必须 patch **模块属性**：4 个 Agent 都在模块级 import grounded_retrieve，
    函数体内按全局名查找。patch 参数不生效（会打到真实检索链路）。
    """
    import importlib

    mod = importlib.import_module(module_path)
    # knowledge 的核心逻辑在模块级函数里，其余是类的 __call__
    if symbol.startswith("_"):
        fn = getattr(mod, symbol)
    else:
        agent = getattr(mod, symbol)()
        fn = agent.__call__

    captured = {}

    def _spy(**kwargs):
        captured.update(kwargs)
        return {
            "is_high_risk": True,   # 短路：不调 LLM，本文件只测参数转发
            "context_text": "",
            "merged": [],
            "doc_results": [],
        }

    with (
        patch.object(mod, "grounded_retrieve", _spy),
        patch.object(mod, "get_llm", MagicMock()),
    ):
        fn(_state(permitted_doc_ids))

    assert "permitted_doc_ids" in captured, (
        f"{module_path} 没有调用 grounded_retrieve —— 测试打在错误的符号上"
    )
    return captured["permitted_doc_ids"]


# ============================================================
# T1: 零权限用户必须转发 []，绝不能变成 None
# ============================================================

@pytest.mark.parametrize("module_path,symbol", AGENT_MODULES)
def test_empty_permitted_list_is_not_coerced_to_none(module_path, symbol):
    """S2 核心断言：permitted_doc_ids=[] 必须原样转发成 []。

    修复前转发的是 None → 检索层完全不过滤 → 零权限用户拿到全量语料。
    """
    forwarded = _run_agent(module_path, symbol, [])

    assert forwarded == [], (
        f"{module_path} 把空权限列表改写成了 {forwarded!r}。"
        "None 在 hybrid_retrieve 里表示「不启用权限过滤」，"
        "等于给零权限用户打开了全库检索。"
    )
    assert forwarded is not None, f"{module_path} 仍然传了 None（= 关闭权限过滤）"


# ============================================================
# T2: 白名单必须原样转发（防修复过头）
# ============================================================

@pytest.mark.parametrize("module_path,symbol", AGENT_MODULES)
def test_whitelist_is_forwarded_unchanged(module_path, symbol):
    """有权限的用户：白名单原样到达，不得被扩大成 None 或全量"""
    forwarded = _run_agent(module_path, symbol, ["d1", "d2"])

    assert forwarded == ["d1", "d2"], (
        f"{module_path} 篡改了白名单: {forwarded!r} —— "
        "放行范围只应来自 compute_permitted_doc_ids"
    )


# ============================================================
# T2b: 新增 Agent 必须登记进这份清单（防"第五个漏网"）
# ============================================================

def test_every_agent_forwarding_permitted_doc_ids_is_registered():
    """⭐ 守卫最容易的漏网方式: **清单本身过期**。

    上面两个用例只验"清单里的 4 个 Agent 是对的"。但如果将来新增第 5 个
    Agent、它也把 `state.get("permitted_doc_ids") or None` 传给检索 ——
    它**不在 AGENT_MODULES 里**, 于是所有用例照样全绿, 而越权漏洞已经
    存在。这是本项目反复出现的形态: **清单/白名单过期 = 守卫静默失效**。

    所以这里做**反向覆盖**: 全量扫 app/agents/, 找出所有转发
    permitted_doc_ids 的模块, 逐个断言它在清单里。
    新增 Agent 而忘了登记 → 这里立刻红, 且指名道姓。
    """
    import ast
    from pathlib import Path

    agents_dir = Path(__file__).resolve().parent.parent / "app" / "agents"
    declared = {m for m, _ in AGENT_MODULES}
    # ⭐ 已单独验过三态、只是**结构不同**(闭包注入/无 state)的两处:
    #   见 T2c。它们不在 AGENT_MODULES 是因为 `_run_agent` 套不上,
    #   不代表没被守住 —— 把它们列进"已覆盖"以免误报。
    covered_elsewhere = {"app.agents.diagnostic_tools", "app.agents.employees"}

    unregistered = []
    for path in sorted(agents_dir.glob("*.py")):
        raw = path.read_text(encoding="utf-8")
        if "permitted_doc_ids" not in raw:
            continue
        try:
            tree = ast.parse(raw)
        except SyntaxError:
            continue
        # 只看"真的把它传给检索"的位置: 调用函数的实参里出现该变量
        forwards = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            arg_src = ast.get_source_segment(raw, node) or ""
            if "permitted_doc_ids" in arg_src and (
                "grounded_retrieve" in arg_src or "hybrid_retrieve" in arg_src
                or "rag_" in arg_src
            ):
                forwards = True
                break
        if not forwards:
            continue
        module_path = f"app.agents.{path.stem}"
        if module_path not in declared and module_path not in covered_elsewhere:
            unregistered.append(module_path)

    assert not unregistered, (
        "这些模块把 permitted_doc_ids 转发给了检索, 但**不在 AGENT_MODULES "
        "清单里** → 上面两个三态用例验不到它们, 等于新增了一条越权通道:\n  "
        + "\n  ".join(unregistered)
        + "\n请把它加进 AGENT_MODULES 并补跑三态断言。"
    )


# ============================================================
# T2c: 闭包/工具层转发者（结构不同, 单独验）
# ============================================================

def test_diagnostic_tools_forwards_scope_without_coercion():
    """`diagnostic_tools._kb_search` 的 permitted_doc_ids 由**闭包注入**, 不是参数。

    它与上面 4 个 Agent 结构不同(工具层拿不到 state, 靠 registry 闭包传 scope),
    所以不能套用 `_run_agent`。但三态纪律**同样适用**, 而且这里更关键 ——
    模块注释写着"漏传曾经真的发生过: 零权限用户因此拿到全量语料, 且结果被
    逐字拼进用户可见答案(不经 LLM)"。即绕过 LLM 的直出通道。

    ⚠️ 必须 patch **`app.retrieval.graph_rag.hybrid_retrieve`** 而不是
       模块自己的属性: `_kb_search` 是在**函数体内** import 的
       (`from app.retrieval.graph_rag import hybrid_retrieve`), 调用时从
       源头取。patch `dt.hybrid_retrieve` 根本不存在这个属性, patch 到了也
       打不到 —— 实测症状是"没走检索层" + 日志里冒出真实的
       `Tool 'search' failed: Unknown tool`(真链路被跑起来了)。
    """
    from unittest.mock import patch

    from app.agents import diagnostic_tools as dt
    from app.retrieval import graph_rag

    captured = {}

    def _spy(*args, **kwargs):
        captured.update(kwargs)
        return {"merged": []}

    with patch.object(graph_rag, "hybrid_retrieve", _spy):
        out = dt._kb_search("ERP-5001 报错怎么办", [])

    assert "permitted_doc_ids" in captured, (
        f"_kb_search 没把 permitted_doc_ids 传给检索层(输出: {out!r})"
    )
    assert captured["permitted_doc_ids"] == [], (
        f"diagnostic_tools 把零权限空列表改写成了 "
        f"{captured['permitted_doc_ids']!r} —— 等于给零权限用户开全库检索"
    )


def test_employees_forwards_scope_without_coercion():
    """`employees` 的 BaseEmployeeAgent 用 `state.get("permitted_doc_ids")` ——
    注意是 `.get()` 而**不是** `or None`, 所以 `[]` 会原样传下去。

    这正是 S2 缺陷的原始形态(`or None` 会把 `[]` 改写成 None = 关闭过滤)。
    员工节点是 2026-10-03 之后新增的路径, 必须单独守住。
    """
    from app.agents import employees as emp

    src = (emp.__file__ or "")
    with open(src, encoding="utf-8") as f:
        code = f.read()

    # 直接查源码形态: 出现 `permitted_doc_ids=state.get(...) or None` 就是缺陷
    offending = [
        line.strip()
        for line in code.splitlines()
        if "permitted_doc_ids" in line and " or None" in line
    ]
    assert not offending, (
        "employees.py 里 permitted_doc_ids 又被 `or None` 改写了(会关掉权限过滤):\n  "
        + "\n  ".join(offending)
    )


class _FakeNoToolLLM:
    """永不请求工具的假 LLM —— 员工节点带 task_id 会进工具循环直接打真供应商,
    而本用例只关心"参数有没有被 `or None` 改写", 不该依赖付费配额。"""

    class _Resp:
        content = "（替身）"
        tool_calls: list = []

    def bind_tools(self, tools):  # noqa: ARG002
        return self

    def invoke(self, messages):  # noqa: ARG002
        return self._Resp()


def test_employees_behaviorally_forwards_empty_scope():
    """行为验证: 真跑一次员工节点, 确认 `[]` **原样**到达检索层。

    与上面那条源码形态检查互补: 那条抓"就这么写", 这条抓"实际传了什么"。
    少任何一条都会留盲区 —— 前者对写法变形敏感, 后者对重构敏感。
    """
    import importlib
    import uuid as _uuid
    from unittest.mock import patch

    mod = importlib.import_module("app.agents.employees")
    captured: dict = {}

    def _spy(*args, **kwargs):
        captured.update(kwargs)
        return {"is_high_risk": True, "context_text": "", "merged": [], "doc_results": []}

    with (
        patch.object(mod, "grounded_retrieve", _spy),
        patch("app.utils.llm.get_llm", lambda *a, **k: _FakeNoToolLLM()),
    ):
        agent = mod.ItSupportEmployee()
        agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]
        agent({
            "messages": [],
            "task_id": f"task_{_uuid.uuid4().hex[:8]}",
            "current_employee": "it_support",
            "permitted_doc_ids": [],
            "user_id": "u_zero",
            "user_roles": ["viewer"],
        })

    assert "permitted_doc_ids" in captured, "员工节点没调用检索层 —— 测试没打在真实路径上"
    assert captured["permitted_doc_ids"] == [], (
        f"employees 把零权限空列表改写成了 {captured['permitted_doc_ids']!r} —— "
        f"等于给零权限用户打开全库检索"
    )


# ============================================================
# T3/T4: 三态在检索层的**实际行为**（证明这个区分是有后果的）
# ============================================================

def _hybrid_with_capture(permitted_doc_ids):
    """跑一次 hybrid_retrieve，返回它向 faqs/documents 两个集合发起检索的参数"""
    from app.retrieval import graph_rag

    store = MagicMock()
    # 空命中即可：本文件只关心"搜没搜 documents 集合、带什么 where"
    store.search.return_value = {"ids": [[]], "documents": [[]], "distances": [[]],
                                 "metadatas": [[]]}

    bm25 = MagicMock()
    bm25.ids = ["faq-1"]          # 非空，避免触发"索引为空"的错误分支
    bm25.search.return_value = []

    with (
        patch.object(graph_rag, "get_chroma_store", return_value=store),
        patch.object(graph_rag, "get_bm25", return_value=bm25),
        patch.object(graph_rag, "get_entity_neighbors_batch", return_value={}),
        patch.object(graph_rag, "search_weknora", return_value=[]),
        patch.object(graph_rag, "get_neo4j_driver", MagicMock()),
        patch.object(graph_rag.reranker, "rerank", side_effect=RuntimeError("no rerank")),
    ):
        graph_rag.hybrid_retrieve(
            question="ERP-5001",
            linked_entities=[],
            top_k=5,
            permitted_doc_ids=permitted_doc_ids,
        )

    calls = {
        c.kwargs["collection_name"]: c.kwargs.get("where")
        for c in store.search.call_args_list
    }
    return calls


def test_empty_permitted_list_searches_no_documents_at_all():
    """三态之 []：零权限用户连 documents 集合都不该查（更不该召回任何块）

    graph_rag 在 permitted_set 为空时 `continue` 掉整个 documents 集合，
    而不是查完再过滤 —— 空集查询既慢又可能命中缓存。
    """
    calls = _hybrid_with_capture([])

    assert "faqs" in calls, "内置 FAQ 集合应当照常检索（种子数据对所有人可见）"
    assert "documents" not in calls, (
        "零权限用户仍然检索了 documents 集合 —— "
        "where 下推没生效，越权数据可能进入后续融合"
    )


def test_none_permitted_list_searches_documents_unfiltered():
    """三态之 None：无权限上下文的内部调用，不过滤（registry 的 KB 工具走这条）"""
    calls = _hybrid_with_capture(None)

    assert "documents" in calls, "None 态表示不启用过滤，documents 应当照常检索"
    assert calls["documents"] is None, (
        f"None 态不应带 where 过滤，实际: {calls['documents']!r}"
    )


def test_whitelist_pushes_where_filter_into_documents_search():
    """三态之 [d1,d2]：where 下推到向量库（减少无权召回，不是事后过滤）

    ⚠️ 断言必须按**集合**比较：graph_rag 内部 permitted_set 是 set，
    `list(permitted_set)` 的顺序不保证稳定 —— 顺序敏感断言会变成偶发红灯。
    """
    calls = _hybrid_with_capture(["d1", "d2"])

    where = calls["documents"]
    assert where is not None, "白名单必须下推 where 过滤，不能查完再过滤"
    assert set(where.keys()) == {"doc_id"}
    assert set(where["doc_id"].keys()) == {"$in"}
    assert set(where["doc_id"]["$in"]) == {"d1", "d2"}
