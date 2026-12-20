"""
================================================================
test_number_truth_source.py — 界面上的数字必须是真的 (批次 8-U / S4 改写)
================================================================
对应实现:
  - app/agent/tasks/repo.py::employee_task_stats / employee_status_counts / count_tasks
  - app/api/tasks.py::list_agents（`/api/agents` 名册 + 统计）
  - app/knowledge/kg/queries.py::get_node_detail

⭐⭐⭐ 本文件守的是什么:
   **界面上的每个数字都必须指向一个后端算出来的真值**, 而不是
   "这一页有几条" 拿来当总数。

   S4（多智能体重构）改写说明:
     · 虚拟办公室 / 旧 `/api/employees` 已删除（决策 13）⇒ 原「名册 ↔ 办公室
       对账」与 `office.derive_work_state` 相关用例随端点一起退场；
     · 名册由领域包的 `agents:` 派生（`/api/agents`）⇒ 员工 id 必须从包里取；
     · 「真总数 vs 页长」「聚合计数不受 limit 封顶」这两条语义原样保留，
       断言对象改为 `list_agents` / `repo.employee_task_stats`。

⭐ 断言纪律:
   · 断言**效果**("这个数等于后端算出的真值"), 不是"源码里出现了某个字面量"。
   · 计数类断言必须**造得够多**才能顶穿 limit: 造 60 条。
   · **正对照必须有**: 没有任务的 agent 必须落在 idle(而不是永久 busy)。
================================================================
"""

from unittest.mock import MagicMock, patch

import pytest

# ============================================================
# 夹具
# ============================================================


def _repo():
    """⚠️ **每次调用都重新 import** —— conftest 每个测试前后清 sys.modules,
    顶层 import 会拿到**收集期**那个实例 ⇒ 测试数据可能写进生产库。"""
    from app.agent.tasks import repo

    return repo


@pytest.fixture
def db(tmp_db_path):
    """只要隔离库就位(不挂 HTTP 客户端)。"""
    return tmp_db_path


def _make_task(employee_id: str, title: str = "任务") -> str:
    repo = _repo()
    repo.ensure_schema()
    return repo.create_task(
        title=title,
        goal="",
        acceptance_criteria="",
        employee_id=employee_id,
        source="manual",
        created_by="u1",
    )


def _advance(task_id: str, *path: str) -> None:
    """沿**合法**路径推进状态(非法迁移会抛 ValueError —— 那正是我们要的纪律)。"""
    repo = _repo()
    current = "PENDING"
    for nxt in path:
        assert repo.compare_and_set_status(task_id, from_status=current, to_status=nxt)
        current = nxt


#: 推进到目标状态的合法路径(状态机穷尽转移表)。
_PATHS = {
    "PENDING": (),
    "PLANNING": ("PLANNING",),
    "PLANNED": ("PLANNING", "PLANNED"),
    "EXECUTING": ("PLANNING", "PLANNED", "EXECUTING"),
    "WAITING_APPROVAL": ("PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL"),
    "DONE": ("PLANNING", "PLANNED", "EXECUTING", "VERIFYING", "DONE"),
}


def _make_task_in_state(employee_id: str, status: str) -> str:
    tid = _make_task(employee_id, title=f"任务-{status}")
    _advance(tid, *_PATHS[status])
    return tid


def _pack_agent_ids() -> list[str]:
    """当前**领域包**声明的智能体 id（名册由包派生 ⇒ 真相源是包）。

    ⚠️ 至少要两个: 这批守卫要表达「一个在忙 / 一个空闲」这种**对照**。
    """
    from app.packs.runtime import get_active_pack

    ids = sorted(a.id for a in get_active_pack().agents)
    assert len(ids) >= 2, (
        f"当前领域包只声明了 {len(ids)} 个智能体 {ids} ⇒ 造不出"
        "「一个在忙、一个空闲」的对照 ⇒ 这批守卫的前提不成立"
    )
    return ids


def _agents_map() -> dict[str, dict]:
    """`/api/agents` 名册视图 —— 直接调端点函数(不走 HTTP)。"""
    from app.modules.tasks.router import list_agents

    body = list_agents(user=None)
    return {a["agent_id"]: a for a in body["agents"]}


# ============================================================
# 一、真总数 vs 页长 (P1: 数字不许被 limit 封顶)
# ============================================================


def test_agent_stats_active_is_the_true_total_not_the_page_length(db):
    """⭐⭐⭐ 名册里的 active 必须是**真总数**, 不是"这一页有几条"。

    ⇒ 造 60 条 ⇒ 聚合真值 60；列表页(limit=20)=20 ⇒ 两个数必须**分开说**。
    """
    a, _ = _pack_agent_ids()[:2]

    for i in range(60):
        _make_task(a, title=f"批量任务-{i}")

    agents = _agents_map()
    assert agents[a]["stats"]["active"] == 60, (
        f"active 必须是真总数 60, 实际 {agents[a]['stats'].get('active')!r}"
        " ⇒ 它取的是这一页的长度, 不是真值"
    )

    repo = _repo()
    assert repo.count_tasks(employee_id=a) == 60
    assert len(repo.list_tasks_by_employee(a, limit=20)) == 20, (
        "这一页应该是 20 条 ⇒ 夹具/limit 变了"
    )


def test_active_task_count_is_aggregate_not_page_length(db):
    """⭐⭐⭐ 聚合计数不受 limit=50 影响（60 条非终态任务时仍是 60）。"""
    a, _ = _pack_agent_ids()[:2]

    for i in range(60):
        _make_task(a, title=f"批量任务-{i}")

    repo = _repo()
    bucket = repo.employee_status_counts().get(a, {})
    assert sum(bucket.values()) == 60, (
        f"聚合真值必须 60, 实际 {sum(bucket.values())} ⇒ 被 limit 截顶了"
    )
    assert len(repo.list_active_tasks(employee_id=a, limit=50)) == 50, (
        "这一页应该是 50 条 ⇒ 夹具/limit 变了"
    )


def test_agents_endpoint_stats_matches_repo_aggregate(db):
    """⭐⭐ 名册端点与数据层聚合对**同一个 agent** 必须给出同一个 active。"""
    _, b = _pack_agent_ids()[:2]

    for i in range(60):
        _make_task(b, title=f"批量任务-{i}")

    agents = _agents_map()
    repo = _repo()
    assert agents[b]["stats"]["active"] == 60
    assert agents[b]["stats"]["active"] == repo.employee_task_stats()[b]["active"]


def test_employee_status_counts_excludes_terminal_and_is_not_capped():
    """⭐⭐⭐ 聚合真值本身: 只含**非终态**, 且**不被 limit 封顶**。"""
    repo = _repo()
    repo.ensure_schema()

    a, _ = _pack_agent_ids()[:2]

    for i in range(60):
        _make_task(a, title=f"待跑-{i}")

    _make_task_in_state(a, "DONE")

    counts = repo.employee_status_counts()
    bucket = counts.get(a, {})

    assert bucket.get("PENDING") == 60, (
        f"60 条待跑任务必须被数到, 实际 {bucket.get('PENDING')!r} ⇒ 聚合计数被封顶了"
    )
    assert "DONE" not in bucket, f"终态不得参与忙闲判定, 实际 bucket={bucket!r}"
    assert sum(bucket.values()) == 60, f"聚合里混进了别的东西: {bucket!r}"

    # 统计口径同样排除终态，并把完成数单列。
    stats = repo.employee_task_stats()[a]
    assert stats["active"] == 60
    assert stats["done_7d"] == 1


def test_agent_with_no_tasks_is_idle_and_has_zero_stats(db):
    """⭐ 正对照: 没有任务的 agent ⇒ idle + 全 0（不是永久 busy）。"""
    a, b = _pack_agent_ids()[:2]
    _make_task_in_state(a, "WAITING_APPROVAL")

    agents = _agents_map()
    assert agents[a]["status"] == "busy"
    assert agents[b]["status"] == "idle", (
        f"没任务的 {b} 被说成 {agents[b]['status']!r} ⇒ 正对照不成立"
    )
    assert agents[b]["stats"]["active"] == 0
    assert agents[b]["stats"]["done_7d"] == 0


# ============================================================
# 二、图谱: 关联节点的真总数 + 可见性口径必须与主图谱一致
# ============================================================


def _mock_neo4j(queries, *, neighbors, total):
    """把 get_node_detail 的三次 session.run 依次喂好。"""
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess

    node_run = MagicMock()
    node_run.single.return_value = {
        "n": {"name": "支付网关"},
        "labels": ["Product"],
        "doc_id": None,
        "source_doc_ids": None,
        "read_deny_user": None,
    }
    nb_run = MagicMock()
    nb_run.__iter__.side_effect = lambda: iter(neighbors)
    cnt_run = MagicMock()
    cnt_run.single.return_value = {"total": total}

    sess.run.side_effect = [node_run, nb_run, cnt_run]
    return mock_driver, sess


def test_graph_node_detail_neighbors_total_is_true_count_not_list_length():
    """⭐⭐⭐ 「关联节点 (N)」的 N 必须是**真总数**, 不是"这一页有几条"。

    8-U 实测: 邻居列表有 LIMIT 50, 而界面把 len(neighbors) 当总数
    ⇒ 关联超过 50 条时, 那个数是**一句假话**。

    ⇒ 造 2 条邻居但总数 7 ⇒ 断言 neighbors_total == 7(而不是 2)。
    """
    from app.knowledge.kg import queries

    neighbors = [
        {"name": f"节点-{i}", "labels": ["Feature"], "rel": "RELATED_TO", "direction": "out"}
        for i in range(2)
    ]
    mock_driver, _ = _mock_neo4j(queries, neighbors=neighbors, total=7)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("eid-1", permitted_doc_ids=["d1"], user_id="u1")

    assert out is not None
    assert len(out["neighbors"]) == 2
    assert out.get("neighbors_total") == 7, (
        f"neighbors_total 必须是真总数 7, 实际 {out.get('neighbors_total')!r} "
        "⇒ 它取的是这一页的长度"
    )


def test_graph_neighbor_and_count_queries_share_the_same_visibility_predicate():
    """⭐⭐⭐ 邻居列表与邻居计数必须走**同一个**可见性谓词。

    8-U 修掉的两条:
      ① 抽屉的邻居查询此前是 Python 里另写的一套(而且**没管 read_deny_user**)
         ⇒ 抽屉能看到主图谱里已被拉黑的文档;
      ② 计数查询若不过滤, "共 N 条"会把用户看不见的节点算进去。

    ⇒ 断言: 两条 Cypher 的 WHERE 片段**逐字相同**, 且都含 read_deny_user。
    """
    from app.knowledge.kg import queries

    mock_driver, sess = _mock_neo4j(queries, neighbors=[], total=0)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        queries.get_node_detail("eid-1", permitted_doc_ids=["d1"], user_id="u1")

    cypher_calls = [c.args[0] for c in sess.run.call_args_list if c.args]
    assert len(cypher_calls) == 3, f"期望 3 次查询, 实际 {len(cypher_calls)} ⇒ 实现变了"

    neighbor_cypher = cypher_calls[1]
    count_cypher = cypher_calls[2]

    # ⭐⭐ 两条查询的 WHERE 片段必须逐字相同
    marker = "WHERE elementId(n) = $eid"
    assert marker in neighbor_cypher, f"邻居查询形状变了: {neighbor_cypher!r}"
    assert marker in count_cypher, f"计数查询形状变了: {count_cypher!r}"
    # ⚠️ 只比 WHERE 谓词部分 —— 后面的 RETURN 子句本来就该不同
    #   (一个投影邻居字段, 一个 count)。
    n_where = neighbor_cypher.split(marker, 1)[1].split("RETURN", 1)[0]
    c_where = count_cypher.split(marker, 1)[1].split("RETURN", 1)[0]
    assert n_where == c_where, (
        "邻居列表与邻居计数用了**不同的**可见性谓词 ⇒ "
        f"『共 N 条』与列表不是同一个集合\n列表: {n_where!r}\n计数: {c_where!r}"
    )

    # ⭐⭐⭐ 而且谓词必须含 read_deny_user —— 8-U 之前这里是缺的
    assert "read_deny_user" in n_where, (
        f"邻居可见性谓词没管 read_deny_user ⇒ 抽屉能看到已被拉黑的文档: {n_where!r}"
    )


def test_graph_node_detail_without_permission_filter_reports_unfiltered_total():
    """⭐ 正对照: permitted_doc_ids=None (admin) ⇒ 不过滤, 计数就是全部。

    防止"永远加过滤"这种改动把 admin 的图谱也一起削掉 —— 那是把修复做过头。
    """
    from app.knowledge.kg import queries

    mock_driver, sess = _mock_neo4j(queries, neighbors=[], total=5)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("eid-1", permitted_doc_ids=None, user_id=None)

    assert out is not None
    assert out.get("neighbors_total") == 5
    cypher_calls = [c.args[0] for c in sess.run.call_args_list if c.args]
    assert "permitted_doc_ids" not in cypher_calls[1], (
        "admin 路径不该带权限谓词 ⇒ 会被削掉自己可见的节点"
    )
