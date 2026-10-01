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

判定规则与 kg/queries.py::get_graph / get_node_detail 的既有口径一致:
  · 带 source_doc_ids(用户导入文档) → 至少命中一个授权 doc
  · 不带 source_doc_ids(内置种子数据) → 始终可见
  · user_id ∈ read_deny_user → 一律拒绝
"""


from app.permissions.retrieval_filter import (
    entity_node_visible,
    filter_visible_nodes,
)


class TestEntityNodeVisible:
    def test_no_filter_configured_passes(self):
        """permitted_doc_ids=None = 未启用权限过滤(内部调用/公开 FAQ)"""
        assert entity_node_visible(
            {"name": "支付网关", "source_doc_ids": ["secret-1"]}, None
        ) is True

    def test_node_from_authorized_doc_is_visible(self):
        node = {"name": "支付网关", "source_doc_ids": ["doc-1"]}
        assert entity_node_visible(node, ["doc-1", "doc-2"], "u1") is True

    def test_node_from_unauthorized_doc_is_hidden(self):
        """⭐ 核心断言: 机密文档的实体节点必须被挡掉"""
        node = {
            "name": "支付网关",
            "description": "内部限流阈值 5000 QPS, 含密钥轮换方案",
            "source_doc_ids": ["secret-doc"],
        }
        assert entity_node_visible(node, ["public-doc"], "u1") is False

    def test_seed_node_without_source_docs_always_visible(self):
        """内置种子数据(Product/Feature/ErrorCode)没有 source_doc_ids → 可见"""
        node = {"name": "订单中心", "description": "订单系统"}
        assert entity_node_visible(node, [], "u1") is True

    def test_empty_permitted_list_hides_doc_backed_nodes(self):
        """空白名单 = 对所有文档都无权; 只有种子数据还能出"""
        node = {"name": "网关", "source_doc_ids": ["d1"]}
        assert entity_node_visible(node, [], "u1") is False

    def test_any_one_authorized_source_is_enough(self):
        """实体可能由多个文档共同贡献, 命中其一即视为有权"""
        node = {"name": "支付网关", "source_doc_ids": ["secret", "public"]}
        assert entity_node_visible(node, ["public"], "u1") is True

    def test_deny_list_overrides_authorization(self):
        """黑名单优先: 即便 doc 授权, 用户被点名拒绝就看不到"""
        node = {"name": "网关", "source_doc_ids": ["d1"], "read_deny_user": ["u2"]}
        assert entity_node_visible(node, ["d1"], "u2") is False
        assert entity_node_visible(node, ["d1"], "u3") is True


class TestSourceDocIdsJsonString:
    """
    ⚠️ source_doc_ids 在 Neo4j 里是 **JSON 字符串**, 不是 list
    (属性只存标量, 写入方做了 json.dumps)。

    若不归一化, `any(d in permitted for d in src)` 会逐**字符**比对
    "['d1']" 与 permitted —— 几乎永远不命中, 于是所有用户导入文档的
    实体被静默隐藏: 权限没漏, 但图谱路整体失效且无任何报错。
    另一种更糟的写法是直接当 list 用, 同样得到字符列表。
    """

    def test_json_string_is_parsed(self):
        node = {"name": "网关", "source_doc_ids": '["d1", "d2"]'}
        assert entity_node_visible(node, ["d1"], "u1") is True

    def test_json_string_unauthorized_is_hidden(self):
        node = {"name": "网关", "source_doc_ids": '["secret"]'}
        assert entity_node_visible(node, ["d1"], "u1") is False

    def test_comma_separated_fallback(self):
        """非法 JSON 时按逗号分隔兜底, 而不是整个字段当无效 → 放行"""
        node = {"name": "网关", "source_doc_ids": "secret,other"}
        assert entity_node_visible(node, ["other"], "u1") is True

    def test_deny_list_json_string(self):
        node = {"name": "网关", "source_doc_ids": '["d1"]', "read_deny_user": '["u2"]'}
        assert entity_node_visible(node, ["d1"], "u2") is False


class TestFilterVisibleNodes:
    def test_filters_batch(self):
        nodes = [
            {"name": "种子节点"},
            {"name": "公开实体", "source_doc_ids": ["d1"]},
            {"name": "机密实体", "source_doc_ids": ["secret"]},
        ]
        got = filter_visible_nodes(nodes, ["d1"], "u1")
        names = {n["name"] for n in got}
        assert names == {"种子节点", "公开实体"}
        assert "机密实体" not in names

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
        from app.retrieval import graph_rag

        # ⭐ 并发化后图谱路逻辑在 _recall_graph worker 里 (2026-10-01)
        src = __import__("inspect").getsource(graph_rag._recall_graph)
        assert "filter_visible_nodes" in src, \
            "图谱路必须调用权限过滤, 否则图谱路无权限边界"
        # 过滤必须发生在**取内容之前**
        assert src.index("filter_visible_nodes") < src.index(
            'node.get("description")'
        ), "必须先裁掉无权节点再读它的内容, 顺序反了等于先读进内存再判断"

    def test_permission_ordering_invariant_holds(self):
        """
        ⭐ AGENTS.md 不变量: 判定门控必须排在权限过滤之后。
        门控在权限过滤之前 = 给越权数据开一条进 prompt 的通道。

        ⭐ 并发化后过滤在 _recall_graph worker、门控在 hybrid_retrieve 融合段
        —— 二者分处两个函数, 以**模块级源码顺序**守这条不变量
        (worker 定义在先且必在门控段落之前被 await 汇合)。
        """
        import inspect

        from app.retrieval import graph_rag

        src = inspect.getsource(graph_rag)
        assert src.index("filter_visible_nodes") < src.index(
            "judgment_gate.gate_passages"
        ), "门控必须排在图谱权限过滤之后"


class TestPermissionRuleMatchesGraphApi:
    """
    ⭐ 三处口径必须一致: 检索层(这里) / kg.get_graph / kg.get_node_detail。

    不一致的后果是"图谱页面看不到的东西, 检索却把它喂给了 LLM" ——
    用户以为权限生效了, 实际答案里就藏着它。
    """

    def test_matches_visualization_and_node_detail_semantics(self):
        from app.kg import queries as kgq

        # 图谱 API 的两条入口(见 queries.py 里的 where_clauses 注释):
        #   doc_id IN permitted / ANY(source_doc_ids IN permitted) / 种子节点可见
        for fn in (kgq.get_graph_for_visualization, kgq.get_node_detail):
            src = __import__("inspect").getsource(fn)
            assert "source_doc_ids" in src, f"{fn.__name__} 缺少 source_doc_ids 权限口径"
            assert "permitted_doc_ids" in src, f"{fn.__name__} 缺少 permitted_doc_ids 口径"

        # 同样的输入, 检索层与图谱 API 必须给出同样的可见性判断
        node = {"name": "x", "source_doc_ids": '["d1"]'}
        assert entity_node_visible(node, ["d1"], "u1") is True
        assert entity_node_visible(node, ["d2"], "u1") is False
