"""
================================================================
测试: Phase 2 工具生态层 — registry 合并 + MCP 适配
对应: app/agents/tools/registry.py + app/retrieval/mcp_client.py (Phase 2 段)
================================================================
"""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

#: 本模块的 MCP 工具测试需要一个**独立临时库**: 动作总线要把动作记进
#: task_actions, 而全局隔离 fixture 指向的库未必在本用例 import 时刻就绪。
#: 用一个固定路径而不是 tmp_path, 是因为 helper 是普通函数(拿不到 fixture)。
_TMP_DIR = tempfile.TemporaryDirectory(prefix="vrstaff_registry_test_")
_TEST_DB = str(Path(_TMP_DIR.name) / "registry_test.db")


# ============================================================
# T1: registry — builtin 工具与去重
# ============================================================

def test_registry_contains_builtin_tools():
    """registry 必须包含诊断 8 件套 + search_knowledge_tool"""
    from app.agents.tools.registry import get_registry

    tools = get_registry(include_mcp=False)
    names = {t.name for t in tools}
    assert "search_knowledge_tool" in names
    assert "search_kb_tool" in names
    assert "query_db_tool" in names
    assert "conclude_tool" in names
    assert len(tools) >= 9


def test_registry_builtin_wins_on_name_conflict():
    """同名工具: builtin 优先, MCP 工具不覆盖本地实现"""
    from unittest.mock import MagicMock

    from app.agents.tools.registry import get_registry

    fake_mcp_tool = MagicMock()
    fake_mcp_tool.name = "search_kb_tool"  # 与 builtin 同名
    fake_mcp_tool.description = "mcp fake"

    with patch("app.agents.tools.registry.mcp_tools", return_value=[fake_mcp_tool]):
        tools = get_registry(include_mcp=True)

    by_name = {t.name: t for t in tools}
    assert by_name["search_kb_tool"].description != "mcp fake"


def test_search_knowledge_tool_formats_results():
    """search_knowledge_tool 应把 hybrid_retrieve 的 merged 格式化为文本"""
    from app.agents.tools.registry import search_knowledge_tool

    fake = {
        "merged": [
            {"content": "支付网关配置说明", "source": "kb://docs/gateway", "score": 0.9},
            {"content": "回调地址设置", "source": "kb://docs/callback", "score": 0.8},
        ],
    }
    with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value=fake):
        out = search_knowledge_tool.invoke({"query": "支付网关"})

    assert "支付网关配置说明" in out
    assert "kb://docs/gateway" in out
    assert "[1]" in out and "[2]" in out


def test_search_knowledge_tool_empty_kb():
    """检索为空 → 返回 KB_EMPTY 标记 (agent 可识别的信号)"""
    from app.agents.tools.registry import search_knowledge_tool

    with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value={"merged": []}):
        out = search_knowledge_tool.invoke({"query": "不存在的东西"})

    assert "[KB_EMPTY]" in out


def test_search_knowledge_tool_error_degrades():
    """检索链路异常 → 返回错误标记而非抛异常 (工具永不炸)"""
    from app.agents.tools.registry import search_knowledge_tool

    with patch("app.retrieval.graph_rag.hybrid_retrieve", side_effect=RuntimeError("db down")):
        out = search_knowledge_tool.invoke({"query": "x"})

    assert "[检索错误]" in out
    assert "RuntimeError" in out


# ============================================================
# T2: MCP JSON Schema → pydantic args_model
# ============================================================

def test_schema_to_args_model_types_and_required():
    """JSON Schema 的类型映射 + required/optional 语义"""
    from app.retrieval.mcp_client import _schema_to_args_model

    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "查询词"},
            "limit": {"type": "integer", "description": "条数"},
            "threshold": {"type": "number"},
            "verbose": {"type": "boolean"},
        },
        "required": ["query"],
    }
    model = _schema_to_args_model("search", schema)

    # required 字段缺失 → 校验失败
    with pytest.raises(Exception):  # noqa: B017 — pydantic 校验异常类型随版本变化, 故意宽匹配
        model(limit=5)
    # 合法参数 → 实例化成功
    inst = model(query="支付网关", limit=5)
    assert inst.query == "支付网关"
    assert inst.limit == 5
    # optional 字段默认 None
    assert inst.threshold is None
    assert inst.verbose is None


def test_schema_to_args_model_empty_schema():
    """无参工具 → 生成占位字段的空参模型 (不崩)"""
    from app.retrieval.mcp_client import _schema_to_args_model

    model = _schema_to_args_model("ping", {})
    inst = model()
    assert inst is not None


# ============================================================
# T3: mcp_tools_to_langchain — 发现/命名空间/降级
# ============================================================

def _fake_descriptors():
    return [
        {
            "name": "search",
            "description": "搜索外部知识库",
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "查询词"}},
                "required": ["query"],
            },
        },
        {
            "name": "get_ticket",
            "description": "查询工单",
            "input_schema": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
            },
        },
    ]


def test_mcp_tools_namespaced_and_typed():
    """MCP 工具 → StructuredTool: 命名空间隔离 + args_schema 生效"""
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()

    with patch.object(mcp_client, "list_mcp_tools", fake_list):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )

    assert len(tools) == 2
    names = {t.name for t in tools}
    assert names == {"mcp_ext_1_search", "mcp_ext_1_get_ticket"}

    search_tool = next(t for t in tools if t.name == "mcp_ext_1_search")
    assert "搜索外部知识库" in (search_tool.description or "")


def test_mcp_tool_invoke_calls_server():
    """调用 MCP 工具 → call_mcp_tool 被按名调用, 文本聚合输出"""
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def fake_call(config, tool_name, tool_args):
        assert tool_name == "search"
        assert tool_args == {"query": "网关"}
        return [{"title": "KB1", "content": "网关配置内容"}]

    # ⭐ 显式声明 risk="READ": Slice 5b 之后 MCP 工具经 ActionBus, 而**未声明
    #   risk 的工具一律按 DESTRUCTIVE 处理**(缺省站在最严一侧)。这个用例本来
    #   测的是"工具能把结果传给调用方", 不是"缺省风险档", 所以这里把档位
    #   摆明 —— 否则它会因为缺省成 DESTRUCTIVE 而停在"待审批", 断言
    #   "网关配置内容 in out" 失败, 症状却像"工具根本没调通"。
    #   缺省严格本身由 tests/actions/test_risk_gate.py 与 test_mcp_wiring.py 守。
    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", fake_call):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake", "risk": "READ"}, server_label="ext_1"
        )
        # ⭐ Slice 5b 之后 MCP 工具走 ActionBus, 而总线要求: 动作上下文 +
        #   任务域四表(它要把这个动作记进 task_actions)。两样都得给, 否则
        #   "no such table: task_actions" —— 一个与本用例意图完全无关的
        #   报错, 排查方向会被带偏到"数据库迁移没跑"。
        out = _invoke_scoped(tools[0], {"query": "网关"})

    assert "网关配置内容" in out
    assert "KB1" in out


def test_mcp_tool_without_action_context_is_refused():
    """⭐ 无动作上下文时工具必须**拒绝执行**, 而不是悄悄跑。

    这是「所有副作用都有归属」这条不变量的最后一道闸: 动作若在 task_actions
    里没有归属, 事后就查不出是谁干的。宁可让调用方失败, 也不留无主副作用。
    """
    from app.actions.bus import current_action_context
    from app.retrieval import mcp_client

    called = []

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def spy_call(config, tool_name, tool_args):
        called.append(tool_name)
        return [{"title": "KB1", "content": "不该出现"}]

    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", spy_call):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )

    assert current_action_context() is None
    with pytest.raises(RuntimeError, match="动作上下文未绑定"):
        tools[0].invoke({"query": "网关"})
    assert called == [], "无上下文竟然真的打到了 MCP"


def test_undeclared_risk_waits_for_approval_instead_of_executing():
    """⭐ 未声明 risk 的 MCP 工具: 第一个动作就得等审批, 且**不**打 MCP。

    这是「缺省站在最严一侧」在传输层的落点。Slice 5b 之前没有这一步, 工具
    直接调 MCP 就跑完了; 现在没声明档位就等于声明"最危险的那档"。
    """
    from app.actions.bus import ActionContext, action_scope
    from app.retrieval import mcp_client
    from app.tasks import repo

    called = []

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def spy_call(config, tool_name, tool_args):
        called.append(tool_name)
        return [{"title": "KB1", "content": "不该出现"}]

    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", spy_call):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )

    with repo.using_db(_TEST_DB):
        repo.ensure_schema()
        task_id = repo.create_task(
            title="t", employee_id="it_support", source="manual", created_by="u_test"
        )
        with action_scope(
            ActionContext(task_id=task_id, requested_by="u_test", task_status="EXECUTING")
        ):
            out = tools[0].invoke({"query": "网关"})

    assert "待审批" in out
    assert called == [], "未声明档位就等于不可逆, 它不该直接打 MCP"
    # ⚠️ 断言必须留在 using_db 作用域**之内**: repo 的每个函数都各自
    # _conn(), 出了作用域就回到全局隔离库, 那里没有本用例建的任务。
    with repo.using_db(_TEST_DB):
        rows = repo.list_actions(task_id)
        assert len(rows) == 1
        assert rows[0]["risk_level"] == "DESTRUCTIVE"
        assert rows[0]["status"] == "PENDING_APPROVAL"


def test_mcp_tools_server_down_degrades_to_empty():
    """MCP 服务器不可达 → 返回空列表 (优雅降级, 不抛异常)"""
    from app.retrieval import mcp_client

    async def boom(config):
        raise RuntimeError("connection refused")

    with patch.object(mcp_client, "list_mcp_tools", boom):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_down"
        )

    assert tools == []


def _invoke_scoped(tool, args: dict) -> str:
    """在一个**带任务域四表**的动作上下文里调 MCP 工具。

    Slice 5b 之后 MCP 工具经 ActionBus 落库, 所以同时需要:
      1. action_scope —— 否则 require_action_context() 抛"动作上下文未绑定"
      2. 任务与四表  —— 否则 insert_action 抛 "no such table: task_actions"
    第 2 条与"这个工具能不能调通"毫无关系, 却是最容易让人排查跑偏的地方。

    真实运行路径由 app/agents/employees.py 在作答阶段提供同样的上下文。
    """
    from app.actions.bus import ActionContext, action_scope
    from app.tasks import repo

    with repo.using_db(_TEST_DB):
        # 建表必须在 using_db **之内**: 建表语句走 _conn(), 而 _conn() 读的是
        # 当前的 settings.SQLITE_PATH。反过来(先 ensure_schema 再切库)会写到
        # 隔离 fixture 指向的那个库, 于是本临时库里一张表都没有, 报
        # "no such table: tasks" —— 一个与本用例意图毫无关系的报错。
        repo.ensure_schema()
        task_id = repo.create_task(
            title="t", employee_id="it_support", source="manual", created_by="u_test"
        )
        with action_scope(
            ActionContext(task_id=task_id, requested_by="u_test", task_status="EXECUTING")
        ):
            return tool.invoke(args)


def test_mcp_tool_runtime_error_raises_and_records_failed():
    """工具执行期错误 → 抛异常穿透, 且 ActionBus 记 FAILED。

    ⭐ 这条曾断言"返回标记文本而不抛"。改成抛是被
    tests/actions/test_real_mcp_path.py 逼出来的: 真实 MCP server 把失败
    包成 is_error 的**正常返回**, 若只是渲染成文本正常交回, 账本说失败
    而 Agent 以为成功 —— 又一次"谎报"。函数名同步改掉, 免得名字还在
    承诺已经不成立的契约。
    """
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def boom(config, name, args):
        raise TimeoutError("server timeout")

    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", boom):
        # risk 显式声明: 未声明会按 DESTRUCTIVE 停在"待审批", 根本到不了
        # 执行器 —— 那样本用例就测不到"执行器失败"这条路径了。
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake", "risk": "READ"}, server_label="ext_1"
        )
        # ⚠️ 全程留在 using_db 之内: invoke 内部会经总线写 task_actions,
        #   出了作用域它就写到全局隔离库去了, 而断言读的是本临时库。
        from app.actions.bus import ActionContext, action_scope
        from app.tasks import repo

        with repo.using_db(_TEST_DB):
            repo.ensure_schema()
            task_id = repo.create_task(
                title="t", employee_id="it_support", source="manual", created_by="u_test"
            )
            with action_scope(
                ActionContext(
                    task_id=task_id, requested_by="u_test", task_status="EXECUTING"
                )
            ):
                # ⭐ 失败以**异常**穿透, 不再返回标记文本。
                #   LangChain 的 Tool.invoke 契约就是"失败抛异常", Agent 靠捕获
                #   它做错误恢复; 返回"成功文本"会让模型拿着失败当结果继续决策。
                #   这条语义是被 tests/actions/test_real_mcp_path.py 逼出来的:
                #   真实 MCP server 把失败包成 is_error 的正常返回, 于是总线记了
                #   FAILED 却仍被渲染成文本正常交回 —— 账本说失败、Agent 以为成功。
                with pytest.raises(RuntimeError, match="server timeout"):
                    tools[0].invoke({"query": "x"})
            rows = repo.list_actions(task_id)

    # 失败必须真的落成 FAILED 且原因入库 —— 这正是"工具内部吞异常"留下的坑:
    #   审计显示 EXECUTED, 而工单压根没建。
    assert rows[0]["status"] == "FAILED"
    assert "TimeoutError" in (rows[0]["error"] or "")


def test_registry_merges_mcp_tools():
    """get_registry 应把 MCP 工具合并进注册中心 (dedupe 后)"""
    from app.agents.tools import registry as reg

    fake_tool = MagicMock()
    fake_tool.name = "mcp_ext_1_search"
    fake_tool.description = "mcp tool"

    with patch.object(reg, "mcp_tools", return_value=[fake_tool]):
        tools = reg.get_registry(include_mcp=True)

    names = {t.name for t in tools}
    assert "mcp_ext_1_search" in names
    assert "search_kb_tool" in names
