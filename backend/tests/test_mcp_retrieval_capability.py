"""
================================================================
模块名: test_mcp_retrieval_capability.py
作用: 第五路召回的**能力探测** —— "这个 MCP server 到底是不是检索源?"
级别: L0 单元测试 (+ 真实 stdio 子进程)
================================================================

事故背景 (2026-10-20 浏览器级回归实测):
    第五路(扩展源)召回对**每个** MCP server 都按 `tool_name='search'` 去调。
    而内置的 6 个业务型 server 提供的是 `query_employee_profile` /
    `submit_reimbursement` / `bash` 这类**行动**工具, 根本没有 `search`:
      · 每次检索白跑 6 个子进程(实测每个 ~1.2s, 合计 ~7s)
      · 成功率恒 0, 每次都返回 "Unknown tool: search"
      · ⭐ 更糟: 异常被上层当成"扩展源故障" → **第五路每次都被标记为故障**,
        降级汇总会说"扩展源挂了" —— 可它不是挂了, 是**它本来就不是检索源**。

⭐ 成本认知(实测, 别猜): tools/list ≈ 1.2s/server, 直接调不存在的工具
    ≈ 1.2s/server —— **两者几乎一样**。所以成本全在"拉起子进程"这一层。
    于是"在同一个 session 里先 list 再 call"**省不了时间**,
    只有**缓存**能省 → 工具列表必须缓存, 且要被"注册中心发现"与
    "第五路能力探测"**共享同一份**。

本文件守的不变量:
  1. 判据是**通用**的: 将来新加 server 不用改代码
  2. 内置的 6 个 demo server **一个都不是**检索源(用真实 server 的真实 schema 验)
  3. "名字带 query" ≠ 检索工具 —— 必须还接受一段**自由文本查询**
  4. 跳过非检索源**不是故障**: 不抛异常、不把第五路标记为 failed
  5. 工具列表有缓存: 第二次不再拉子进程
"""

import asyncio
import inspect
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.actions.test_demo_mcp_servers import EXPECTED_TOOLS  # noqa: E402

# ⭐ 本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」。
#   判据: 这个文件测的就是 MCP server 本体 / 真实通路 / 工具发现。
#   ⚠️ 豁免名单由 tests/test_mcp_spawn_guard.py 与实际用法对账 ——
#   贴个标签就能绕过后门, 所以名单必须是唯一真相源。
pytestmark = pytest.mark.real_mcp

# ============================================================
# 纯函数层: 判定规则本身的边界
# ============================================================

def _d(name: str, description: str = "", props: dict | None = None,
       required: list | None = None) -> dict:
    """构造一个 tools/list 描述符(形状与 MCP 协议一致)。"""
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "input_schema": schema}


class TestRetrievalToolPredicate:
    """is_retrieval_tool 的判定规则。"""

    def test_real_search_tool_is_a_retrieval_tool(self):
        from app.retrieval.mcp_client import is_retrieval_tool

        assert is_retrieval_tool(
            _d("search", "搜索知识库", {"query": {"type": "string"}}, ["query"])
        )

    def test_name_with_query_but_business_param_is_not(self):
        """⭐ 名字带 query ≠ 检索工具。

        `query_employee_profile(name)` 要的是一个**姓名**, 不是一段自然语言
        问题。把它当检索工具, 第五路就会拿 {"query": "支付网关怎么配置"} 去调
        它 —— 参数不匹配, 制造出**新的**失败。
        """
        from app.retrieval.mcp_client import is_retrieval_tool

        assert not is_retrieval_tool(
            _d("query_employee_profile", "查询员工档案", {"name": {"type": "string"}}, ["name"])
        )

    def test_no_param_tool_is_not_a_retrieval_tool(self):
        """无参工具(如 list_report_drafts)不是检索源。

        它不接受查询, 第五路的 {"query": ...} 传进去会直接参数不匹配。
        """
        from app.retrieval.mcp_client import is_retrieval_tool

        assert not is_retrieval_tool(_d("list_report_drafts", "列出现有报表草稿"))

    def test_shell_tool_is_not_a_retrieval_tool(self):
        from app.retrieval.mcp_client import is_retrieval_tool

        assert not is_retrieval_tool(
            _d("bash", "执行白名单命令", {"command_name": {"type": "string"}})
        )

    def test_chinese_description_counts(self):
        from app.retrieval.mcp_client import is_retrieval_tool

        assert is_retrieval_tool(
            _d("kb", "在企业知识库里搜索文档", {"query": {"type": "string"}})
        )

    def test_empty_descriptor_is_not_a_retrieval_tool(self):
        from app.retrieval.mcp_client import is_retrieval_tool

        assert not is_retrieval_tool({})
        assert not is_retrieval_tool({"name": "", "description": "", "input_schema": {}})


class TestPickRetrievalTool:
    """挑工具的规则: 只管**自动识别**。"""

    def test_auto_picks_the_first_matching(self):
        from app.retrieval.mcp_client import pick_retrieval_tool

        tools = [_d("submit_reimbursement", "提交报销单", {"amount": {"type": "number"}}),
                 _d("search", "搜索", {"query": {"type": "string"}})]
        assert pick_retrieval_tool(tools) == "search"

    def test_no_match_returns_none(self):
        from app.retrieval.mcp_client import pick_retrieval_tool

        tools = [_d("submit_reimbursement", "提交报销单", {"amount": {"type": "number"}})]
        assert pick_retrieval_tool(tools) is None

    def test_empty_tool_list_returns_none(self):
        from app.retrieval.mcp_client import pick_retrieval_tool

        assert pick_retrieval_tool([]) is None


class TestResolveRetrievalToolPolicy:
    """⭐ 策略层: 能力探测**决定要不要走第五路**, 不负责"验证配置对不对"。"""

    def test_explicit_tool_name_is_taken_as_declared(self, monkeypatch):
        """显式配了 tool_name → 直接采用, **不做探测**。

        配错了怎么办? 由**真正的调用**去报(服务器回 "Unknown tool: xxx"),
        第五路标成故障, 操作者看得见。

        ⚠️ 反过来(在策略层就把配错的工具悄悄降级成"不是检索源")才是**藏错误**:
        操作者只会看到"搜不到", 而配置为什么没生效, 没有任何一处会说。
        """
        from app.api import extensions as ext_mod
        from app.retrieval import mcp_client

        async def _boom(config):  # pragma: no cover - 不该被调用
            raise AssertionError("显式配置时不该做能力探测")

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _boom)

        tool, reason = asyncio.run(
            ext_mod._resolve_retrieval_tool(
                _ext("kb", "mcp", {"transport": "stdio", "command": "x", "tool_name": "kb_search"})
            )
        )
        assert tool == "kb_search"
        assert reason == ""

    def test_without_config_the_capability_probe_decides(self, monkeypatch):
        from app.api import extensions as ext_mod
        from app.retrieval import mcp_client

        async def _fake_tools(config):
            return [_d("query_employee_profile", "查询员工档案",
                       {"name": {"type": "string"}}, ["name"])]

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _fake_tools)

        tool, reason = asyncio.run(
            ext_mod._resolve_retrieval_tool(
                _ext("hr_server", "mcp", {"transport": "stdio", "command": "x"})
            )
        )
        assert tool is None
        assert "没有检索类工具" in reason

    def test_discovery_failure_is_a_real_fault(self, monkeypatch):
        """发现失败 = 真故障(要报出来), 不能悄悄当成"不是检索源"。

        反过来同样糟: 一个真的检索源临时挂了, 却被当成"它不提供检索能力"
        静默跳过 → 第五路报"无命中"而不是"故障" —— 那是**谎报**
        (与 §14.1.2 "召回到了 ≠ 拿到了正文" 同族)。
        """
        from app.api import extensions as ext_mod
        from app.retrieval import mcp_client

        async def _boom(config):
            raise RuntimeError("server 不可达")

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _boom)

        with pytest.raises(RuntimeError, match="工具发现失败"):
            asyncio.run(
                ext_mod._resolve_retrieval_tool(
                    _ext("kb", "mcp", {"transport": "stdio", "command": "x"})
                )
            )


# ============================================================
# 真实 server 层: 内置的 6 个 demo server 一个都不是检索源
# ============================================================

@pytest.fixture(scope="module")
def real_builtin_descriptors() -> dict:
    """跑**真实** stdio 子进程, 拿 6 个内置 server 的真实工具描述符。

    ⭐ 为什么不用 EXPECTED_TOOLS 的名字 + 手写 schema:
      那样等于**自己编了一份生产数据**, 判定规则一旦对真实 schema 不成立,
      守卫照样绿。真实 server 的 input_schema 才是被测对象。
    """
    import sys as _sys

    from app.api.extensions import _MCP_SERVER_DIR, BUILTIN_MCP_SERVERS
    from app.retrieval.mcp_client import list_mcp_tools

    out: dict = {}
    for s in BUILTIN_MCP_SERVERS:
        cfg = {
            "transport": "stdio",
            "command": _sys.executable,
            "args": [str(_MCP_SERVER_DIR / s["script"])],
        }
        try:
            out[s["id"]] = asyncio.run(list_mcp_tools(cfg))
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"真实 MCP server {s['id']} 不可用(环境问题, 非产品缺陷): {exc}")
    return out


class TestBuiltinServersAreNotRetrievalSources:
    def test_every_builtin_server_exposes_the_expected_tools(self, real_builtin_descriptors):
        """前置: 真实 server 的工具名与注册表一致(漂了就先修注册表)。"""
        for ext_id, expected in EXPECTED_TOOLS.items():
            got = {t["name"] for t in real_builtin_descriptors[ext_id]}
            missing = set(expected) - got
            assert not missing, f"{ext_id} 缺工具 {missing}: {got}"

    def test_no_builtin_server_is_a_retrieval_source(self, real_builtin_descriptors):
        """⭐ 核心: 6 个内置 demo server **一个都不是**检索源。

        这正是第五路白跑 6 个子进程的根因 —— 它们是**行动**型 server
        (建工单/提报销/跑命令), 不是知识检索源。
        """
        from app.retrieval.mcp_client import pick_retrieval_tool

        for ext_id, descriptors in real_builtin_descriptors.items():
            assert pick_retrieval_tool(descriptors) is None, (
                f"{ext_id} 被判成了检索源 —— 第五路会去调它, 而它的工具是"
                f"行动型的: {[d['name'] for d in descriptors]}"
            )

    def test_builtin_servers_have_no_retrieval_tool_at_all(self, real_builtin_descriptors):
        """连"某个工具像检索"都不该有(避免只靠 pick 的兜底)。"""
        from app.retrieval.mcp_client import is_retrieval_tool

        for ext_id, descriptors in real_builtin_descriptors.items():
            for d in descriptors:
                assert not is_retrieval_tool(d), (
                    f"{ext_id} 的工具 {d['name']!r} 被判成检索工具"
                )


# ============================================================
# 第五路行为层: 跳过 ≠ 故障
# ============================================================

def _ext(ext_id: str, ext_type: str, config: dict) -> dict:
    return {"id": ext_id, "type": ext_type, "name": ext_id, "config": config}


class TestDispatchSkipsNonRetrievalServers:
    def test_non_retrieval_mcp_server_returns_empty_without_raising(self, monkeypatch):
        """行动型 server → 返回 [] 且**不抛异常**。

        抛异常会被上层记成"扩展源故障" —— 那是**谎报**: 它不是挂了,
        它本来就不是检索源。
        """
        from app.api import extensions as ext_mod
        from app.retrieval import mcp_client

        async def _fake_tools(config):
            return [_d("query_employee_profile", "查询员工档案",
                       {"name": {"type": "string"}}, ["name"])]

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _fake_tools)

        called = {"n": 0}

        async def _bomb(query, config):  # pragma: no cover - 不该被调用
            called["n"] += 1
            raise AssertionError("非检索源不该被调用")

        monkeypatch.setattr(mcp_client, "search_mcp", _bomb)

        out = asyncio.run(
            ext_mod.dispatch_query(
                _ext("hr_server", "mcp", {"transport": "stdio", "command": "x"}),
                "支付网关怎么配置",
            )
        )
        assert out == [], "非检索源应返回空结果"
        assert called["n"] == 0, "非检索源根本不该被调用"

    def test_real_retrieval_server_is_dispatched(self, monkeypatch):
        """真有检索工具的 server → 照常调用, 且用的是探测出来的工具名。"""
        from app.api import extensions as ext_mod
        from app.retrieval import mcp_client

        async def _fake_tools(config):
            return [_d("search", "搜索", {"query": {"type": "string"}}, ["query"])]

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _fake_tools)

        seen = {}

        async def _fake_search(query, config):
            seen.update(config)
            return [{"id": "mcp_0", "content": "命中内容", "title": "T", "score": 1.0}]

        monkeypatch.setattr(mcp_client, "search_mcp", _fake_search)

        out = asyncio.run(
            ext_mod.dispatch_query(
                _ext("kb_server", "mcp", {"transport": "stdio", "command": "x"}),
                "支付网关怎么配置",
            )
        )
        assert len(out) == 1 and out[0]["content"] == "命中内容"
        assert seen.get("tool_name") == "search", (
            f"必须用探测出来的工具名, 实际 {seen.get('tool_name')!r}"
        )

    def test_skipped_server_does_not_mark_the_fifth_path_failed(self, monkeypatch):
        """⭐ "跳过"不是"故障" —— 第五路的 failed 标志必须还是 False。

        这条直接对应用户可见的症状: 降级汇总里第五路恒被列为"故障"。
        """
        from app.retrieval import graph_rag as gr
        from app.retrieval import mcp_client

        async def _fake_tools(config):
            return [_d("bash", "执行白名单命令", {"command_name": {"type": "string"}})]

        monkeypatch.setattr(mcp_client, "list_mcp_tools_cached", _fake_tools)

        async def _fake_search(query, config):  # pragma: no cover - 不该被调用
            raise AssertionError("非检索源不该被调用")

        monkeypatch.setattr(mcp_client, "search_mcp", _fake_search)

        import app.api.extensions as ext_mod
        monkeypatch.setattr(
            ext_mod, "list_enabled",
            lambda: [_ext("shell_server", "mcp", {"transport": "stdio", "command": "x"})],
        )

        out = gr._recall_extensions("支付网关怎么配置")
        assert out["results"] == []
        assert out["failed"] is False, (
            "非检索源被跳过不是故障 —— failed=True 会让降级汇总谎报"
            "'扩展源挂了'"
        )

    def test_weknora_is_not_queried_twice(self, monkeypatch):
        """⭐ WeKnora 有专属的第 3 路, 第 5 路不该再查一遍。

        实测: 扩展表里那条内置 weknora 行是 enabled=1 → 路径 5 会再查一次,
        同一份网络请求打两遍(日志里每轮两次"weknora 路已完全降级")。
        """
        import app.api.extensions as ext_mod
        from app.retrieval import graph_rag as gr

        monkeypatch.setattr(
            ext_mod, "list_enabled",
            lambda: [
                _ext("ext_weknora_builtin", "weknora", {}),
                _ext("kb_server", "mcp", {"transport": "stdio", "command": "x"}),
            ],
        )

        called = []

        async def _fake_dispatch(ext, query):
            called.append(ext["id"])
            return []

        monkeypatch.setattr(ext_mod, "dispatch_query", _fake_dispatch)

        gr._recall_extensions("q")
        assert "ext_weknora_builtin" not in called, (
            f"WeKnora 被第 5 路重复查询了: {called}"
        )


# ============================================================
# 缓存层: 探测本身不能比直接调用还贵
# ============================================================

class TestToolListCache:
    def test_second_call_does_not_hit_the_transport(self, monkeypatch):
        """⭐ 连续两次只拉一次子进程。

        没有缓存的话, "探测"和"直接调"花的时间一样多(实测都是 ~1.2s) ——
        探测就没有意义了。缓存是这套方案成立的前提。
        """
        from app.retrieval import mcp_client

        calls = {"n": 0}

        async def _fake_list(config):
            calls["n"] += 1
            return [_d("search", "搜索", {"query": {"type": "string"}})]

        monkeypatch.setattr(mcp_client, "list_mcp_tools", _fake_list)
        mcp_client.clear_tool_list_cache()

        cfg = {"transport": "stdio", "command": "fake-cmd", "args": ["x"]}
        a = asyncio.run(mcp_client.list_mcp_tools_cached(cfg))
        b = asyncio.run(mcp_client.list_mcp_tools_cached(cfg))

        assert calls["n"] == 1, f"缓存没生效, 底层被调了 {calls['n']} 次"
        assert a == b

    def test_clear_cache_forces_rediscovery(self, monkeypatch):
        from app.retrieval import mcp_client

        calls = {"n": 0}

        async def _fake_list(config):
            calls["n"] += 1
            return []

        monkeypatch.setattr(mcp_client, "list_mcp_tools", _fake_list)
        mcp_client.clear_tool_list_cache()

        cfg = {"transport": "stdio", "command": "fake-cmd-2", "args": ["y"]}
        asyncio.run(mcp_client.list_mcp_tools_cached(cfg))
        mcp_client.clear_tool_list_cache()
        asyncio.run(mcp_client.list_mcp_tools_cached(cfg))
        assert calls["n"] == 2, "清缓存后必须重新发现"

    def test_registry_and_capability_probe_share_one_discovery(self, monkeypatch):
        """⭐ "注册中心发现"与"能力探测"必须**共享**同一份缓存。

        不共享的话: 每一轮对话拉 6 个子进程(注册中心) + 第五路再拉 6 个
        (能力探测) = 12 次, 比改之前还多。
        """
        from app.retrieval import mcp_client

        calls = {"n": 0}

        async def _fake_list(config):
            calls["n"] += 1
            return [_d("search", "搜索", {"query": {"type": "string"}})]

        monkeypatch.setattr(mcp_client, "list_mcp_tools", _fake_list)
        mcp_client.clear_tool_list_cache()

        cfg = {"transport": "stdio", "command": "fake-shared", "args": ["z"]}
        asyncio.run(mcp_client.list_mcp_tools_cached(cfg))
        mcp_client.mcp_tools_to_langchain(cfg, server_label="kb")
        assert calls["n"] == 1, (
            f"注册中心与能力探测没有共享缓存, 底层被调了 {calls['n']} 次"
        )


# ============================================================
# 结构守卫: 第五路不许绕过能力探测
# ============================================================

def test_dispatch_query_must_go_through_capability_resolution():
    """源码级守卫: dispatch_query 的 mcp 分支必须先做能力判定。

    为什么用源码断言: 行为上"没做探测"与"做了探测但 server 恰好有检索工具"
    很难区分 —— 替身可以让任何实现都通过。
    """
    from app.api import extensions as ext_mod

    src = inspect.getsource(ext_mod.dispatch_query)
    assert "_resolve_retrieval_tool" in src, (
        "dispatch_query 的 mcp 分支必须先做能力探测 —— 否则行动型 server "
        "会被当成检索源白跑子进程, 且第五路会被误标为故障"
    )
    # ⚠️ 比的是**调用点**而不是 import 行 —— import 在函数顶部, 永远在前,
    #   拿它比会把"顺序正确"的实现判成错。
    assert src.index("_resolve_retrieval_tool(") < src.index("await search_mcp("), (
        "能力探测必须**发生在** search_mcp 调用之前"
    )


def test_extensions_config_stays_json_serializable():
    """探测结果不得污染 extensions.config(它是 JSON 字符串列)。"""
    from app.api.extensions import _row_to_ext

    ext = _row_to_ext(
        ("id", "name", "desc", "mcp", json.dumps({"transport": "stdio"}), 1,
         "unknown", "t0", "t1", None, "")
    )
    assert isinstance(ext.config, dict)
