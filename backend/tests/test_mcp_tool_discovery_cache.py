"""
================================================================
模块名: test_mcp_tool_discovery_cache.py
作用: MCP **工具发现**的缓存不变量(切片 1 之后)
级别: L0 单元测试
================================================================

历史背景 (2026-10-20 浏览器级回归实测):
    第五路(扩展源)召回对**每个** MCP server 都按 `tool_name='search'` 去调,
    白跑 6 个 stdio 子进程(实测每个 ~1.2s, 合计 ~7s)。

⭐ 成本认知(实测, 别猜): tools/list ≈ 1.2s/server, 直接调不存在的工具
    ≈ 1.2s/server —— **两者几乎一样**。所以成本全在"拉起子进程"这一层。
    唯一能省的就是**缓存**。

⚠️ 切片 1 之后的变化:
    "MCP 当检索源"这条身份已被删除(规约切片 1 删除表:
    "WeKnora 与 API 扩展源、MCP 的检索源身份"),
    于是"这个 server 是不是检索源"的能力探测(`is_retrieval_tool` /
    `pick_retrieval_tool`)与"第五路 dispatch"一并下线。

    **但 MCP 作为「工具源」的身份仍在**(归切片 2: 包内 MCP 经 ActionBus),
    而工具发现的缓存机制正是那条身份的成本底线 —— 删掉它, 每轮对话
    都会重拉一遍子进程。

本文件因此只守一件事: **工具列表按连接参数指纹缓存, 且注册中心发现与
工具调用共享同一份**。
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _d(name: str, description: str = "", props: dict | None = None,
       required: list | None = None) -> dict:
    """构造一个 tools/list 描述符(形状与 MCP 协议一致)。"""
    schema: dict = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "input_schema": schema}


# ============================================================
# 缓存层: 发现本身不能比直接调用还贵
# ============================================================

class TestToolListCache:
    def test_second_call_does_not_hit_the_transport(self, monkeypatch):
        """⭐ 连续两次只拉一次子进程。

        没有缓存的话, 每次"发现"花的时间和直接调一样多(实测都是 ~1.2s) ——
        工具发现就没有意义了。缓存是这套方案成立的前提。
        """
        from app.agent.tools import mcp_client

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
        from app.agent.tools import mcp_client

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

    def test_registry_and_tool_call_share_one_discovery(self, monkeypatch):
        """⭐ "注册中心发现"与"工具调用前的 tools/list"必须**共享**同一份缓存。

        不共享的话: 每一轮对话注册中心拉一遍子进程, 工具调用前再拉一遍
        = 次数翻倍, 比改之前还多。
        """
        from app.agent.tools import mcp_client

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
            f"注册中心与工具调用没有共享缓存, 底层被调了 {calls['n']} 次"
        )


# ============================================================
# 结构守卫: 发现结果不得变成**第二份 server 定义**
# ============================================================

def test_probe_table_stores_only_the_conclusion():
    """⭐ tools/list 的发现结果**不得**被当成 server 定义持久化。

    ⭐ 切片 2 · 2d: server 定义在**包里**（只读、单一真相源）⇒ 库里只允许
      留**探活结论**（server_id / status / status_detail / probed_at）。
    ⚠️ 为什么重要：一旦库里也存一份 server 定义（配置 / 工具清单），
      就会出现**两份真相** ⇒ 迟早漂 ⇒ 界面显示的和实际跑的不是同一个 server。

    ⭐ 切片 5.5：schema 归 **Alembic** 唯一管 ⇒ 产品代码里不再有
      `_ensure_probe_table()`（建表函数）⇒ 这条守卫改成**直接读真库的列**，
      断言的仍然是"库里只有结论那几列"这条性质。
    """
    from app.modules.extensions.router import _conn

    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'extension_probes'"
        ).fetchall()
    finally:
        conn.close()
    cols = {str(r[0]) for r in rows}
    assert cols, "extension_probes 表不存在 —— 测试库没跑 Alembic 迁移"
    assert set(cols) == {"server_id", "status", "status_detail", "probed_at"}, cols


def test_pack_rows_carry_no_discovery_results():
    """⭐ 发现结果**不得**混进**列表行**（server 定义仍是包里那一份）。

    ⚠️ 为什么这条不许丢: 旧实现守的是「tools/list 的结果**不得**写回
      `extensions.config`」—— 断言 config 仍是个 dict（没被塞进工具清单）。
      2d 之后 config 的载体从**表的一列**换成了**包的声明** ⇒ 断言的**对象**
      换了，但「发现结果不得变成第二份 server 定义」这条性质**没换**
      ⇒ 性质照旧断言，只是读的地方换了。

    ⭐ 判据落在**外部行为**（列表行里有什么）而不是实现细节：
      · config 仍是**传输配置**（dict），不是 tools/list 的描述符列表;
      · 行里**没有**工具清单字段 ⇒ 前端拿到的就是「server + 绑定 + 风险档
        + 探活结论」四件事（决策 49），不是一份会漂的第二份定义。
    """
    from app.modules.extensions.router import pack_server_rows
    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import server_configs

    rows = pack_server_rows()
    assert rows, "包里至少声明了一个 server 才谈得上这条性质"

    declared = {b.server_id: b for b in server_configs(get_active_pack())}
    for row in rows:
        assert isinstance(row["config"], dict), (
            f"{row['id']}: config 不是 dict —— 发现结果被塞进 server 定义了"
        )
        # 传输配置里**不该**出现 tools/list 的产物（工具名清单 / 描述符）
        assert "tools" not in row["config"], (
            f"{row['id']}: config 里出现了 tools —— 那是发现结果, 不是传输配置"
        )
        # 行里的 config 必须与**包里那一份**一致（不是另算的一份）
        assert row["config"] == declared[row["id"]].config, (
            f"{row['id']}: 列表里的 config 与包的声明漂了"
        )
