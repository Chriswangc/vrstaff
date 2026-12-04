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

----------------------------------------------------------------
⭐⭐ 本文件必须**密闭**: 不得在测试期真连外部依赖 (2026-10-24, 批次 7-AB)
----------------------------------------------------------------
实测(修复前): 本文件整跑 **61.65s**, 其中 ~55s 花在**拉起 4 个 MCP stdio
子进程**上 —— 每次检索都走第五路(扩展源), 而第五路会把「已启用的扩展源」
逐个真跑一遍(内置 4 个 demo MCP server 都被 enabled=1 播种进 extensions 表)
⇒ 每个 server 一次子进程(实测每个 ~2.5s)。同一个文件还顺手连了开发者
**正在跑的** Milvus / Neo4j 容器。

症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿 ⇒ 缺的是闸门。

本文件的三道闸:
  1. ⭐ 假检索**抓到参数就抛异常**(`_RetrievalObserved`) ⇒ agent **停在检索
     接缝处**, 绝不继续往下走(往下走就会碰到外部依赖)。
  2. ⭐ 第五路(扩展源)清单被替身成"没有启用的扩展源" ⇒ 不拉 MCP 子进程。
  3. ⭐ `hermetic(...)` 探针: 在外部接缝上装记账式探针, 用例结束断言
     「一次外部访问都没发生」⇒ 回归时**立刻**变红(毫秒级), 而不是
     悄悄慢 11 秒。

⚠️ 探针为什么住在 `tests/_hermetic.py` 而不是本文件:
   变异注册表里有直接改本文件的变异 ⇒ 探针与被测对象同生共死,
   变异顺手删掉探针 ⇒ 变异变成 no-op(打偏)。探针的"本身有效"由
   `tests/test_no_external_calls_in_tests_guard.py` 的自检用例负责。
================================================================
"""

from unittest.mock import MagicMock, patch

import pytest

from tests._hermetic import (
    SEAM_DIAGNOSTIC_LLM,
    SEAM_DIAGNOSTIC_RETRIEVAL,
    SEAM_EXTENSION_LIST,
    SEAM_HTTP_SEND,
    SEAM_MCP_STDIO,
    hermetic,
    no_extensions,
)


class _RetrievalObserved(Exception):
    """假检索抓到参数后抛出 —— 让 agent **停在检索接缝处**。

    ⭐ 为什么用异常, 而不是让假检索返回一份结果字典:
      返回字典 ⇒ agent 会**继续往下走**(取分支 → 调 LLM / 进诊断模式),
      而"往下走"会碰到外部依赖:
        · troubleshoot 的 `is_high_risk=True` 分支 = 「KB 未命中」= **诊断模式**
          ⇒ 会真跑 DiagnosticAgent → 真检索(真 Milvus/Neo4j/MCP) + 真 LLM;
        · 员工节点会进工具循环 → 真检索。
      ⭐ 此前这个文件里的假检索返回 `is_high_risk=True`, 注释写着
      「短路：不调 LLM」—— 那句话对 knowledge/business/claim 成立,
      对 troubleshoot **恰好相反**(它是全仓唯一"无结果 = 进诊断模式"的 agent)。
      ⇒ 注释与行为不一致 ⇒ 测试悄悄跑了整条诊断链。

      本文件断言的是「**转发参数**」, 检索之后发生什么与它无关
      ⇒ 停在接缝处最诚实, 也最省。
    """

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

    ⭐ 假检索**抓到参数就抛异常** ⇒ agent 停在检索接缝处(理由见
      `_RetrievalObserved`)。探针覆盖诊断分支的两个外部读
      (诊断用检索 / 诊断用 LLM) ⇒ 万一有人把哨兵删了, 用例会**立刻**变红。
    """
    with hermetic(
        f"agent:{module_path}",
        seams=(SEAM_DIAGNOSTIC_RETRIEVAL, SEAM_DIAGNOSTIC_LLM, SEAM_HTTP_SEND),
    ) as report:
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
            raise _RetrievalObserved

        with (
            patch.object(mod, "grounded_retrieve", _spy),
            patch.object(mod, "get_llm", MagicMock()),
        ):
            with pytest.raises(_RetrievalObserved):
                fn(_state(permitted_doc_ids))

    assert not report.attempts, report.summary()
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

def test_retrieval_forwarding_has_exactly_one_source():
    """⭐ 2026-10-22(批次 7-F) 重写：转发点从"每个 agent 各一份"变成"内核一份"。

    **旧判据**(本文件上一版)是: 扫描 app/agents/, 找出所有转发
    permitted_doc_ids 的模块, 断言它们都在 AGENT_MODULES 清单里。

    ⚠️⚠️ 检索装配集中到 `app/agents/retrieval_args.py` 之后, agent 模块里
    **不再有转发点** ⇒ 旧判据会扫到**零个**模块 ⇒ "没有未登记的"恒成立
    ⇒ **守卫静默失效**。这正是本文件上一版自己警告过的形态:
    "清单/白名单过期 = 守卫静默失效" —— 只不过这次过期的是**判据本身**。

    ⇒ **新判据(更强)**: 全仓 app/agents/ 下, 把 permitted_doc_ids 转发给检索的
      模块**必须恰好是** {内核} ∪ {已单独验过的闭包注入者}。
      · 多一个 ⇒ 新增了一条**绕过内核**的越权通道(内核是唯一有守卫的点)
      · 少一个 ⇒ 内核自己没转发, 三态语义无处落地
    """
    import ast
    from pathlib import Path

    agents_dir = Path(__file__).resolve().parent.parent / "app" / "agents"
    #: 检索装配的唯一真相源(2026-10-22, 批次 7-F 新增)
    single_source = "app.agents.retrieval_args"
    #: 已单独验过的转发者: 工具层拿不到 state, 靠 registry 闭包传 scope
    #: (见 T2c 的 test_diagnostic_tools_forwards_scope_without_coercion)
    covered_elsewhere = {"app.agents.diagnostic_tools"}

    #: 会被认成"把权限范围交给检索"的被调名
    retrieval_callees = {"grounded_retrieve", "hybrid_retrieve", "retrieve"}

    def _callee(node: ast.Call) -> str:
        fn = node.func
        if isinstance(fn, ast.Name):
            return fn.id
        if isinstance(fn, ast.Attribute):
            return fn.attr
        return ""

    forwarding: set[str] = set()
    for path in sorted(agents_dir.glob("*.py")):
        raw = path.read_text(encoding="utf-8")
        if "permitted_doc_ids" not in raw:
            continue
        try:
            tree = ast.parse(raw)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = _callee(node)
            if callee not in retrieval_callees and not callee.startswith("rag_"):
                continue
            arg_src = ast.get_source_segment(raw, node) or ""
            if "permitted_doc_ids" in arg_src:
                forwarding.add(f"app.agents.{path.stem}")
                break

    expected = {single_source} | covered_elsewhere
    assert forwarding == expected, (
        "把 permitted_doc_ids 转发给检索的模块集合与预期不符:\n"
        f"  实际: {sorted(forwarding)}\n"
        f"  预期: {sorted(expected)}\n"
        "· 多出来的 = 绕过内核的**新越权通道**(内核是唯一被三态守卫盯住的点)\n"
        "· 少掉的 = 内核自己没转发, 三态语义无处落地\n"
        "· 新增 Agent / 新增检索调用点时, 请走 app/agents/retrieval_args.py\n"
        "  (那里有唯一一份三态语义注释与可执行定义)"
    )


def test_the_single_source_actually_forwards():
    """⭐ 内核自己**必须**真的转发 —— 否则上面那条"集合恰好等于"可能靠
    "内核里写错了名字"蒙混过关(集合仍等于预期, 但转发根本没发生)。

    这与"集合相等"是**两件事**: 前者管"没有第二个出口", 后者管"这个出口通"。
    """
    import ast
    from pathlib import Path

    kernel = (
        Path(__file__).resolve().parent.parent / "app" / "agents" / "retrieval_args.py"
    )
    raw = kernel.read_text(encoding="utf-8")
    tree = ast.parse(raw)

    forwarded = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        arg_src = ast.get_source_segment(raw, node) or ""
        if "permitted_doc_ids" in arg_src and "state.get" in arg_src:
            forwarded = True
            break

    assert forwarded, (
        "app/agents/retrieval_args.py 里没有把 state 的 permitted_doc_ids "
        "转发给检索 —— 三态语义无处落地"
    )
    # ⚠️ 三态的关键: 必须是**原样透传**, 任何 `or None` 都会把"零权限"
    #   改写成"不过滤"(方向与直觉相反: 最该被拦的用户拿到全量语料)。
    assert 'state.get("permitted_doc_ids") or None' not in raw, (
        "内核把 permitted_doc_ids 写成了 `or None` —— "
        "零权限([])会被改写成不过滤(None), 这是活跃越权漏洞"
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
    """永不请求工具的假 LLM —— 员工节点带 task_id 会进工具循环直接打真供应商。

    ⭐ 哨兵生效时本类**用不上**(agent 停在检索接缝处)。留着是**兜底**:
    万一有人把哨兵删了, 这一行仍保证不会去真打付费供应商
    —— 否则「删哨兵」这个改动会顺手变成"真花钱"的改动。
    """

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

    ⭐ 与 7-AB 之前相比, 这里不再让员工节点**跑完整条链**:
      员工节点带 task_id 会进工具循环, 工具循环里的 KB 工具会去真检索
      ⇒ 真 Milvus / 真 Neo4j / 真 MCP 子进程(实测该用例 6.6s, 其中 4.0s
      是拉起 MCP 子进程)。本用例断言的是"转发了什么", 于是让节点
      **停在检索接缝处** —— 断言更准, 成本归零, 且外部依赖一个都不碰。
    """
    import importlib
    import uuid as _uuid
    from unittest.mock import patch

    with hermetic(
        "employee:it_support",
        seams=(SEAM_EXTENSION_LIST, SEAM_DIAGNOSTIC_RETRIEVAL, SEAM_HTTP_SEND),
    ) as report:
        mod = importlib.import_module("app.agents.employees")
        captured: dict = {}

        def _spy(*args, **kwargs):
            captured.update(kwargs)
            raise _RetrievalObserved

        with (
            patch.object(mod, "grounded_retrieve", _spy),
            patch("app.utils.llm.get_llm", lambda *a, **k: _FakeNoToolLLM()),
        ):
            agent = mod.ItSupportEmployee()
            agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]
            with pytest.raises(_RetrievalObserved):
                agent({
                    "messages": [],
                    "task_id": f"task_{_uuid.uuid4().hex[:8]}",
                    "current_employee": "it_support",
                    "permitted_doc_ids": [],
                    "user_id": "u_zero",
                    "user_roles": ["viewer"],
                })

    assert not report.attempts, report.summary()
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

    with hermetic(
        f"hybrid:permitted={permitted_doc_ids!r}",
        seams=(SEAM_EXTENSION_LIST, SEAM_MCP_STDIO, SEAM_HTTP_SEND),
    ) as report:
        with (
            patch.object(graph_rag, "get_chroma_store", return_value=store),
            patch.object(graph_rag, "get_bm25", return_value=bm25),
            patch.object(graph_rag, "get_entity_neighbors_batch", return_value={}),
            patch.object(graph_rag, "search_weknora", return_value=[]),
            patch.object(graph_rag, "get_neo4j_driver", MagicMock()),
            patch.object(graph_rag.reranker, "rerank", side_effect=RuntimeError("no rerank")),
            # ⭐⭐ 第五路(扩展源)必须**一个启用的扩展源都没有**:
            #   list_enabled() 读到的是 extensions 表, 而该表被播种了 4 个
            #   enabled=1 的内置 demo MCP server ⇒ 每次检索都会逐个真跑一遍
            #   ⇒ 每个拉起一个 **stdio 子进程**(实测每个 ~1.7s, 一次检索 ~7s)。
            #   本用例不测第五路 ⇒ 清单为空, 语义上就是"没配扩展源"。
            no_extensions(),
        ):
            graph_rag.hybrid_retrieve(
                question="ERP-5001",
                linked_entities=[],
                top_k=5,
                permitted_doc_ids=permitted_doc_ids,
            )

    assert not report.attempts, report.summary()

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
