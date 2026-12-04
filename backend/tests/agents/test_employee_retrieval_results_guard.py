"""
================================================================
模块名: test_employee_retrieval_results_guard.py
作用: 员工分支必须回传 retrieval_results —— 引用溯源在员工路径不能失效
级别: L0 单元测试
对应 SPEC: AGENTS.md §「数字员工子系统」+ 答案契约(引用 [n] 溯源)
================================================================

缺陷（2026-10-21 审计发现，已复核到源码行）:

    agents/employees.py 的员工节点**调了** grounded_retrieve, 却把结果丢掉,
    返回值里只有 agent_outputs / intent / requested_employee。

    后果是三重失效, 而且**症状与"检索全空"完全同形**:
      · safety 的 _retrieval_context 读到 context_text = "" → has_evidence
        恒 False → citations 侧车恒空 → 引用合规率在员工路径恒 0
        ("没跑"与"跑出来是 0"在数据上不可区分)
      · SSE 的 sources 事件只从 retrieval_results 取 → 用户看不到来源
      · 答案里不会出现 [n] 引用
    而员工恰是产品门面与最新分支。

⭐ 这条守卫的意义不��"多回一个字段", 而是**让"没跑"与"跑了是 0"可区分**:
    引用率指标恒为 0 时, 至少要能确定"是真的没有可引用的证据",
    而不是"这条路径根本没把证据传上来"。
"""

import pytest

from tests._hermetic import no_extensions


# ⭐ 测试期「没配扩展源」闸门（批次 7-AD）—— 本文件实测会拉起 MCP stdio
#   子进程: 员工节点建工具时逐个真跑内置 demo MCP server
#   ⇒ 每个拉起一个 stdio 子进程(2026-10-24 全量审计: 整个 backend/tests
#   共 108 次, 其中 70 次是「意外」)。
#   本文件测的不是扩展源 ⇒ 清单置空(语义 = "没配扩展源")。
#   ⭐ 为什么闸门在**文件里**不在 conftest 里: conftest 的
#   `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
#   ⇒ conftest 级 autouse 装在 app.* 上的补丁**活不过一个用例**
#   (实测: 补丁装上了, 下一个用例模块对象被换掉, 补丁随旧对象被丢弃)。
#   文件级 fixture 晚于它 ⇒ 补丁打在**活着的**模块对象上。
#   详见 tests/test_mcp_spawn_guard.py。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 工具注册中心不起 MCP 子进程。"""
    with no_extensions():
        yield


def _fake_grounded(question, linked_entities=None, top_k=None, *,
                   permitted_doc_ids=None, user_id=None, user_roles=None):
    """替身签名与真身一致（约定 #21: 替身比生产宽容 = 假绿）。

    ⚠️ 2026-10-22(批次 7-F): 补上 `top_k` —— 真身
    `grounded_retrieve(question, linked_entities, top_k=5, *, ...)` 本来就有
    这个参数, 而本替身此前**比生产更窄**(少一个关键字参数)。
    员工路径此前不传 top_k 所以没暴露; 检索装配统一到
    app/agents/retrieval_args.py 之后**显式**传了它 ⇒ 替身立刻 TypeError。
    ⇒ 这正是"替身比生产宽容"的**反面**: 替身比生产**更窄**同样会炸,
    只是炸在测试里(好过炸在生产)。
    """
    return {
        "merged": [
            {"content": "报销制度条文", "source": "policy", "doc_id": "d1", "score": 0.9},
        ],
        "context_text": "报销制度条文",
        "has_results": True,
        "is_high_risk": False,
        "vector_results": [],
        "bm25_results": [],
        "graph_results": [],
        "weknora_results": [],
        "reranked": False,
    }


@pytest.fixture
def employee_call(monkeypatch, tmp_db_path):
    """跑一次员工节点, 返回它的返回值。"""
    from app.agents import employees as emp

    monkeypatch.setattr(emp, "grounded_retrieve", _fake_grounded)
    agent = emp.ItSupportEmployee()
    agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]

    def _call(**overrides):
        state = {
            "messages": [],
            "task_id": "",
            "current_employee": "it_support",
            "user_id": "u1",
            "status": "EXECUTING",
            "permitted_doc_ids": ["d1"],
            "entities": [],
        }
        state.update(overrides)
        return agent(state)

    return _call


def test_employee_node_returns_retrieval_results(employee_call):
    """员工节点必须把检索结果回传给图。"""
    out = employee_call()

    assert "retrieval_results" in out, (
        "员工节点没有回传 retrieval_results —— 引用溯源/来源面板在员工路径整体失效"
    )
    retrieval = out["retrieval_results"] or {}
    assert retrieval.get("context_text") == "报销制度条文", (
        f"retrieval_results 的 context_text 不对: {retrieval.get('context_text')!r}"
    )


def test_employee_retrieval_shape_matches_business_agents(employee_call):
    """形状必须与业务 agent 一致 —— 否则下游按不同契约读, 一边有一边没有。

    业务 agent 写的是整个 retrieval 字典(knowledge.py/business.py/claim.py/
    troubleshoot.py 一致), 员工必须同形。
    """
    out = employee_call()
    retrieval = out["retrieval_results"] or {}

    for key in ("merged", "context_text", "vector_results", "bm25_results",
                "graph_results", "weknora_results", "reranked"):
        assert key in retrieval, f"retrieval_results 缺业务 agent 都有的键: {key}"


def test_employee_context_is_visible_to_safety(employee_call):
    """⭐ 端到端关键点: safety 必须能从员工产出的 state 里拿到证据上下文。

    拿不到 → has_evidence 恒 False → citations 侧车恒空 → 引用合规率恒 0。
    """
    from app.agents.safety import _retrieval_context

    out = employee_call()
    context_text, retrieval = _retrieval_context(out)

    assert context_text == "报销制度条文", (
        f"safety 看不到员工路径的证据上下文, 实际: {context_text!r}"
    )
    assert retrieval.get("merged"), "safety 侧车拿不到 merged"


def test_employee_sources_are_collectable(employee_call):
    """SSE 的 sources 收集路径必须能从员工节点产出里取到条目。

    chat.py 的收集口径: retrieval_results.merged 前 5 条里 content 非空的。
    这里照抄那**同一段口径**, 避免"守卫自己编了一套过滤规则"。
    """
    out = employee_call()
    retrieval = (out or {}).get("retrieval_results") or {}
    merged_items = [
        it for it in (retrieval.get("merged") or [])[:5]
        if (it or {}).get("content")
    ]

    assert merged_items, "员工路径的来源面板会是空的 —— 用户看不到任何来源"
