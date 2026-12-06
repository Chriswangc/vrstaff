"""
================================================================
模块名: test_graph_path_permissions.py
作用: 图谱召回路的权限过滤 —— 无权文档的实体不得进 prompt
级别: L0 单元测试
================================================================

为什么这条测试必须存在:

`hybrid_retrieve` 的五路召回里, 向量路与 BM25 路都有 permitted_doc_ids 过滤,
**图谱路原本没有**。而图谱路的节点富文本字段(description / answer /
solution ...) 会经 merged → context_text → **prompt**。

后果: 同一套权限下, 用户导入的机密文档, 其内容虽在向量路和 BM25 路被挡住,
却会通过图谱路的实体邻居泄漏给 LLM。权限形同虚设, 而界面上完全看不出异常
(答案看起来就是"更详细了一些")。

判定规则与 kg/queries.py::_visibility_clause 是同一张真值表 (Python 侧只有
entity_node_visible 这一份; 2026-12-05 评审修复前 get_node_detail 里还有第三份):
  · Document 节点                  → doc_id ∈ permitted 且不在黑名单
  · 不是导入建出的实体 (内置种子)   → 始终可见
  · 导入建出的实体 (ingest_created) → source_doc_ids 至少命中一个授权 doc
  · user_id ∈ read_deny_user        → 一律拒绝

⚠️ 2026-12-05 规则修订: 以前是"带 source_doc_ids 就按来源授权"。修订的原因是
   实体按 name+label 与种子合并 —— 种子节点被某份私密文档提到过之后不能对其他
   人消失, 所以改为先看**出身**。下面的用例凡是要表达"文档抽出来的实体", 都显式带
   ingest_created (导入侧 ON CREATE 一定会打; 存量由启动回填打)。
"""


from app.permissions.retrieval_filter import (
    entity_node_visible,
    filter_visible_nodes,
)


def _doc_entity(**extra):
    """文档抽取出的实体 (导入侧写法: 必带出身标记 + 来源)。"""
    return {"ingest_created": True, **extra}


class TestEntityNodeVisible:
    def test_no_filter_configured_passes(self):
        """permitted_doc_ids=None = 未启用权限过滤(内部调用/公开 FAQ)"""
        assert entity_node_visible(
            _doc_entity(name="支付网关", source_doc_ids=["secret-1"]), None
        ) is True

    def test_node_from_authorized_doc_is_visible(self):
        node = _doc_entity(name="支付网关", source_doc_ids=["doc-1"])
        assert entity_node_visible(node, ["doc-1", "doc-2"], "u1") is True

    def test_node_from_unauthorized_doc_is_hidden(self):
        """⭐ 核心断言: 机密文档的实体节点必须被挡掉"""
        node = _doc_entity(
            name="支付网关",
            description="内部限流阈值 5000 QPS, 含密钥轮换方案",
            source_doc_ids=["secret-doc"],
        )
        assert entity_node_visible(node, ["public-doc"], "u1") is False

    def test_seed_node_without_source_docs_always_visible(self):
        """内置种子数据(Product/Feature/ErrorCode)没有 source_doc_ids → 可见"""
        node = {"name": "订单中心", "description": "订单系统"}
        assert entity_node_visible(node, [], "u1") is True

    def test_empty_permitted_list_hides_doc_backed_nodes(self):
        """空白名单 = 对所有文档都无权; 只有种子数据还能出"""
        node = _doc_entity(name="网关", source_doc_ids=["d1"])
        assert entity_node_visible(node, [], "u1") is False

    def test_any_one_authorized_source_is_enough(self):
        """实体可能由多个文档共同贡献, 命中其一即视为有权"""
        node = _doc_entity(name="支付网关", source_doc_ids=["secret", "public"])
        assert entity_node_visible(node, ["public"], "u1") is True

    def test_deny_list_overrides_authorization(self):
        """黑名单优先: 即便 doc 授权, 用户被点名拒绝就看不到"""
        node = _doc_entity(name="网关", source_doc_ids=["d1"], read_deny_user=["u2"])
        assert entity_node_visible(node, ["d1"], "u2") is False
        assert entity_node_visible(node, ["d1"], "u3") is True


class TestOriginDecidesWhetherSourcesApply:
    """⭐ 2026-12-05 评审修复 (P0): 先看出身, 再看来源。

    实体按 name+label MERGE —— 文档里的"支付网关"和种子里的"支付网关"是同一个
    节点。若规则是"有来源就按来源授权", 一份私密文档提到过某个种子节点, 这个
    种子节点就会对所有无权读它的人消失 (而它的内容明明是公开的)。
    """

    def test_seed_node_mentioned_by_a_private_doc_stays_visible(self):
        """与种子同名合并: 带来源、但没有出身标记 ⇒ 种子内容照常公开。"""
        node = {"name": "支付网关", "status": "active", "source_doc_ids": ["secret-doc"]}
        assert entity_node_visible(node, [], "u1") is True, (
            "种子节点不能因为被一份私密文档提到过, 就对其他人消失"
        )

    def test_ingest_made_entity_with_emptied_sources_is_hidden_for_everyone(self):
        """⚠️ 空列表 ≠ 没有属性: 来源被摘空的导入实体对所有人隐藏。

        旧判定是 `if not source_docs: return True` —— [] 被当成内置种子放行。
        (正常流程里这种节点会被删除链清掉; 这里守的是"万一残留也不许可见"。)
        """
        node = _doc_entity(name="孤儿实体", source_doc_ids=[])
        assert entity_node_visible(node, [], "u1") is False
        assert entity_node_visible(node, ["anything"], "admin-1") is False

    def test_ingest_made_entity_without_sources_fails_closed(self):
        """有出身标记却没有来源属性 ⇒ 认不出就隐藏 (与 Cypher 侧 coalesce(..., []) 一致)。"""
        assert entity_node_visible({"name": "x", "ingest_created": True}, ["d1"], "u1") is False


class TestDocumentNeighbourIsNotMistakenForSeed:
    """⭐ 2026-12-05 评审修复 (P0): Document 节点没有 source_doc_ids ——
    旧规则把它当"内置种子"放行, 邻居查询沿 MENTIONS 边带回来的私密文档**文件名**
    就这样进了别人的 prompt。"""

    DOC = {"name": "2026 薪酬调整方案.pdf", "doc_id": "d-secret"}

    def test_private_document_neighbour_is_hidden(self):
        assert entity_node_visible(dict(self.DOC), [], "u1") is False
        assert entity_node_visible(dict(self.DOC), ["d-other"], "u1") is False

    def test_permitted_document_neighbour_is_visible(self):
        assert entity_node_visible(dict(self.DOC), ["d-secret"], "u1") is True

    def test_document_deny_list_is_honoured(self):
        doc = {**self.DOC, "read_deny_user": '["u9"]'}  # 图里存的是 JSON 字符串
        assert entity_node_visible(doc, ["d-secret"], "u9") is False
        assert entity_node_visible(doc, ["d-secret"], "u8") is True

    def test_labels_argument_wins_over_property_sniffing(self):
        """节点抽屉按 labels 认 Document: 没有 doc_id 属性的 Document 节点同样不放行。"""
        assert entity_node_visible({"name": "x"}, [], "u1", labels=["Document"]) is False
        assert entity_node_visible({"name": "x"}, [], "u1", labels=["Product"]) is True


class TestSourceDocIdsJsonString:
    """
    ⚠️ source_doc_ids 历史上可能是 **JSON 字符串**, 不是 list
    (read_deny_user 至今仍是: 写入方做了 json.dumps)。

    若不归一化, `any(d in permitted for d in src)` 会逐**字符**比对
    "['d1']" 与 permitted —— 几乎永远不命中, 于是所有用户导入文档的
    实体被静默隐藏: 权限没漏, 但图谱路整体失效且无任何报错。
    另一种更糟的写法是直接当 list 用, 同样得到字符列表。
    """

    def test_json_string_is_parsed(self):
        node = _doc_entity(name="网关", source_doc_ids='["d1", "d2"]')
        assert entity_node_visible(node, ["d1"], "u1") is True

    def test_json_string_unauthorized_is_hidden(self):
        node = _doc_entity(name="网关", source_doc_ids='["secret"]')
        assert entity_node_visible(node, ["d1"], "u1") is False

    def test_comma_separated_fallback(self):
        """非法 JSON 时按逗号分隔兜底, 而不是整个字段当无效 → 放行"""
        node = _doc_entity(name="网关", source_doc_ids="secret,other")
        assert entity_node_visible(node, ["other"], "u1") is True

    def test_deny_list_json_string(self):
        node = _doc_entity(name="网关", source_doc_ids='["d1"]', read_deny_user='["u2"]')
        assert entity_node_visible(node, ["d1"], "u2") is False


class TestFilterVisibleNodes:
    def test_filters_batch(self):
        nodes = [
            {"name": "种子节点"},
            _doc_entity(name="公开实体", source_doc_ids=["d1"]),
            _doc_entity(name="机密实体", source_doc_ids=["secret"]),
        ]
        got = filter_visible_nodes(nodes, ["d1"], "u1")
        names = {n["name"] for n in got}
        assert names == {"种子节点", "公开实体"}
        assert "机密实体" not in names

    def test_drops_private_document_neighbours(self):
        """图谱召回的二次校验: 私密文档的 Document 邻居不许漏进 prompt。"""
        nodes = [
            {"name": "公开文档.md", "doc_id": "d1", "description": "公开内容"},
            {"name": "机密文档.pdf", "doc_id": "d-secret", "description": "机密内容"},
            {"name": "支付网关", "status": "active"},
        ]
        got = filter_visible_nodes(nodes, ["d1"], "u1")
        assert [n["name"] for n in got] == ["公开文档.md", "支付网关"]

    def test_none_permitted_returns_all(self):
        nodes = [{"name": "a", "source_doc_ids": ["x"]}]
        assert len(filter_visible_nodes(nodes, None, "u1")) == 1

    def test_does_not_mutate_input(self):
        """⚠️ 不得原地修改入参: 调用方可能还持有同一份邻居列表"""
        nodes = [
            {"name": "a", "source_doc_ids": ["d1"]},
            {"name": "b", "source_doc_ids": ["secret"]},
        ]
        snapshot = [dict(n) for n in nodes]
        filter_visible_nodes(nodes, ["d1"], "u1")
        assert nodes == snapshot


class TestGraphRagAppliesTheFilter:
    """验证 graph_rag 真的调用了它 —— 源码 grep 守不住运行时接线"""

    def test_graph_rag_imports_and_calls_filter(self):
        """图谱路必须**真的调用**权限过滤, 且必须**先过滤再读内容**。

        ⚠️ 2026-12-06 (切片 1 台账 F): 这条守卫升级为 **AST 判据** ——
        原来它是字符串搜 `"filter_visible_nodes" in getsource(_recall_graph)`,
        而 `_recall_graph` 的**注释里就写着这个词**(说明"下面 filter_visible_nodes
        再校验一次") ⇒ **把调用删掉、只留注释**这种变异照样绿。
        实测: 探针把 `visible = filter_visible_nodes(...)` 整段换成
        `visible = list(raw_nodes)`, 本守卫仍然全绿 ⇒ 那时的它是装饰。
        （同款教训见桶 E 的 `test_judgment_thresholds.py`: 注释里写着常量名。）
        """
        import ast
        import inspect

        from app.retrieval import graph_rag

        src = inspect.getsource(graph_rag._recall_graph)
        tree = ast.parse(src)

        # ① 必须有**真实的调用**(注释不算)
        filter_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "filter_visible_nodes"
        ]
        assert filter_calls, (
            "图谱路必须调用权限过滤, 否则图谱路无权限边界"
        )

        # ② 过滤必须发生在**取内容之前**
        content_reads = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "node"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "description"
        ]
        assert content_reads, "图谱路没读节点内容? (判据本身失效了)"
        assert min(c.lineno for c in filter_calls) < min(content_reads), (
            "必须先裁掉无权节点再读它的内容, 顺序反了等于先读进内存再判断"
        )

    # ⚠️ 2026-12-06 (切片 1 台账 F): 原来的
    #   `test_permission_ordering_invariant_holds`(判定门控必须排在权限过滤之后)
    #   整条**删除**(R1), 理由:
    #     · 它守的是「判定门控 vs 权限过滤」的相对次序;
    #     · 判定层已随旧编排搬进**教学包** app/learn/l5_typed_judgment/_impl/,
    #       生产路径(app/retrieval/graph_rag.py)已无任何门控调用 ⇒
    #       被比较的两端少了一端, 不变量随功能同生共死;
    #     · 那条不变量里**还活着的一半**(权限过滤必须早于读节点内容)
    #       由同类的 `test_graph_rag_imports_and_calls_filter` 覆盖 ——
    #       它断言的正是 "filter_visible_nodes 出现在 node.get('description') 之前",
    #       比原来那条**更直接**（原来跨函数比模块源码顺序）。
    #   ⇒ 没有留下无人守的性质。


class TestPermissionRuleMatchesGraphApi:
    """
    ⭐ 规则只能有两份实现, 且各只有一处:
      · Python 侧 entity_node_visible —— 图谱召回的二次校验 + 节点抽屉
      · Cypher 侧 _visibility_clause  —— 图谱页 / 抽屉邻居 / 召回下推

    不一致的后果是"图谱页面看不到的东西, 检索却把它喂给了 LLM" ——
    用户以为权限生效了, 实际答案里就藏着它。

    ⚠️ 2026-12-05 评审修复前: get_node_detail 里内联着**第三份** Python 判定
      (空列表放行), Cypher 那份对实体恒真 —— 三份两种口径, 全是洞。
    """

    @staticmethod
    def _code_without_docstring(fn) -> str:
        """函数源码去掉 docstring 与注释: 只看**会执行**的行。"""
        import ast
        import inspect
        import textwrap

        module = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        func = module.body[0]
        if (func.body and isinstance(func.body[0], ast.Expr)
                and isinstance(func.body[0].value, ast.Constant)):
            func.body = func.body[1:]
        return ast.unparse(func)

    def test_node_detail_delegates_to_the_single_python_rule(self):
        from app.kg import queries as kgq

        code = self._code_without_docstring(kgq.get_node_detail)
        assert "entity_node_visible(" in code, "节点抽屉必须用唯一的 Python 判定"
        for inline in ("source_doc_ids", "read_deny_user", '"doc_id"'):
            assert inline not in code, (
                f"get_node_detail 又内联了一份权限判定 ({inline}) —— "
                "规则只许住在 entity_node_visible / _visibility_clause 里"
            )

    def test_every_cypher_entry_builds_on_the_shared_predicate(self):
        from app.kg import queries as kgq

        # 图谱页主查询 + 抽屉邻居: 都引用同一个谓词函数
        for fn in (kgq.get_graph_for_visualization, kgq.get_node_detail):
            code = self._code_without_docstring(fn)
            assert "_visibility_clause(" in code, f"{fn.__name__} 没有走统一的可见性谓词"

        clause = kgq._visibility_clause("n")
        assert "n.doc_id IN $permitted_doc_ids" in clause
        # ⭐ 实体按出身分流 (旧子句的第一项 `NOT 'Document' IN labels(n)` 对实体恒真,
        #   后面的权限分支永远走不到)
        assert "NOT coalesce(n.ingest_created, false)" in clause
        assert "ANY(doc_id IN coalesce(n.source_doc_ids, [])" in clause

    def test_deny_clause_survives_both_storage_forms_and_a_missing_user(self):
        """黑名单子句的三种形态都必须成立 (Neo4j 5.25 实测):

        · read_deny_user 是 JSON 字符串 ⇒ 按带引号的子串判
        · 是真列表                  ⇒ 走 IN
        · $user_id 为 NULL          ⇒ 必须放行; 否则 `'"' + null + '"'` 让整个
          谓词成 null, WHERE 会把带黑名单属性的行**全部**滤掉 (表现为图没了)
        · valueType() 返回 'STRING NOT NULL' ⇒ 只能用 STARTS WITH 判形态
        """
        from app.kg import queries as kgq

        deny = kgq._not_denied_clause("n")
        assert "$user_id IS NULL OR $user_id = ''" in deny
        assert "STARTS WITH 'STRING'" in deny, "valueType() 带 ' NOT NULL' 后缀, 等值比较恒不成立"
        assert "CONTAINS ('\"' + $user_id + '\"')" in deny
        assert "NOT $user_id IN n.read_deny_user" in deny
        assert kgq.visibility_params(["d1"], None) == {"permitted_doc_ids": ["d1"], "user_id": ""}


class _RecordingSession:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def run(self, query, **params):
        self.calls.append((query, params))
        return iter([])

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _RecordingDriver:
    def __init__(self):
        self.session_obj = _RecordingSession()

    def session(self):
        return self.session_obj


class TestRecallPushesThePredicateDown:
    """⭐ 2026-12-05 评审修复 (P0): 图谱召回的 Cypher 下推。

    二次校验 (filter_visible_nodes) 只作用在**邻居**上, 过滤不掉起点:
    起点若是从私密文档抽出的实体, "X 依赖哪些系统"这条关系本身就是泄露。
    """

    ENTITIES = [{"label": "Product", "canonical": "Project Falcon", "linked": True}]

    def test_both_ends_are_filtered_when_permissions_are_given(self):
        from app.kg import queries as kgq

        driver = _RecordingDriver()
        kgq.get_entity_neighbors_batch(
            driver, self.ENTITIES, permitted_doc_ids=[], user_id="u1",
        )

        (query, params), = driver.session_obj.calls
        for end in ("a", "b"):
            assert f"{end}.doc_id IN $permitted_doc_ids" in query, f"起点/邻居 {end} 没走可见性谓词"
            assert f"NOT coalesce({end}.ingest_created, false)" in query
        assert query.index(" WHERE ") < query.index(" RETURN "), "过滤必须发生在返回之前"
        assert params == {"names": ["Project Falcon"], "permitted_doc_ids": [], "user_id": "u1"}, (
            "可见性子句与它的参数必须成对出现 —— 少传一个是静默故障"
        )

    def test_query_is_unchanged_without_permissions(self):
        from app.kg import queries as kgq

        driver = _RecordingDriver()
        kgq.get_entity_neighbors_batch(driver, self.ENTITIES)

        (query, params), = driver.session_obj.calls
        assert "WHERE" not in query and "permitted_doc_ids" not in query
        assert params == {"names": ["Project Falcon"]}

    def test_recall_worker_passes_the_caller_s_permissions(self, monkeypatch):
        """接线: graph_rag._recall_graph 必须把 permitted / user_id 交给批量查询。"""
        from app.retrieval import graph_rag

        seen: dict = {}

        def _fake_batch(driver, entities, limit=10, **kwargs):
            seen.update(kwargs)
            return {}

        monkeypatch.setattr(graph_rag, "get_entity_neighbors_batch", _fake_batch)
        graph_rag._recall_graph(
            [{"label": "Product", "canonical": "Project Falcon", "linked": True}],
            set(), "u1",
        )

        assert seen.get("permitted_doc_ids") == [], "没把 permitted 传下去 = 起点不设防"
        assert seen.get("user_id") == "u1"
