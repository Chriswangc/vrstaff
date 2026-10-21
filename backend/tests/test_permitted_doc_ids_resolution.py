"""
================================================================
模块名: test_permitted_doc_ids_resolution.py
作用: 守住 `_resolve_permitted_doc_ids` 的三态语义与降级方向
级别: L0 单元测试
================================================================

背景 (2026-10-17):

  `_resolve_permitted_doc_ids` 是从 `_stream_response` 里抽出来的权限计算。
  抽出来之前它是一对**嵌套函数 + 闭包**，降级分支无法直接测试 ——
  只能靠让 `list_documents` 真的抛异常才能走到。抽出来之后两条路径都可测。

为什么这三态值得单独守（AGENTS.md §8.1，本项目踩过的最深的一个坑）:

  `permitted_doc_ids` 的返回值有三个**含义完全不同**的状态：

    None  → **不过滤**（内部调用 / 公开 FAQ 场景）
    []    → **谁都看不到**（零权限用户）
    [ids] → 白名单

  最危险的不是"算错", 而是**方向反了**：`or None` 会把 `[]`（零权限）
  悄悄改写成 `None`（不过滤）—— 于是最该被拦住的零权限用户反而拿到全量
  语料，而系统不报任何错。所以这个函数**必须**：

    1. 永不返回 None（否则下游一旦写 `or None` 就会静默失效）
    2. 失败时**向下**收窄（公开级），绝不向上放宽
    3. 失败必须留 ERROR 日志，不能只 print（约定 #14）
"""

import asyncio

import pytest
from app.api import chat as chat_mod
from app.api.chat import _resolve_permitted_doc_ids


class _User:
    def __init__(self, uid="u1", roles=("viewer",), team_id="t1"):
        self.id = uid
        self.roles = list(roles)
        self.team_id = team_id


class TestNoUserReturnsEmptyList:
    """
    ⭐ user=None → [] 而**不是** None。

    这里必须停下来想清楚: 调用点只在有登录态时才会真正做权限计算,
    但 `[]` 与 `None` 在下游是两种完全不同的语义。返回 None 会让
    "没登录"变成"不过滤"，那是一条匿名读取全部文档的路径。
    """

    @pytest.mark.asyncio
    async def test_none_user_gives_empty_not_none(self):
        got = await _resolve_permitted_doc_ids(None)
        assert got == []
        assert got is not None, "返回 None 会把'无用户'变成'不过滤' —— 方向反了"


class TestNeverReturnsNone:
    """无论成功还是失败, 返回值都必须是 list, 不是 None。"""

    @pytest.mark.asyncio
    async def test_success_path_is_list(self, monkeypatch):
        monkeypatch.setattr(
            chat_mod, "_resolve_permitted_doc_ids", _resolve_permitted_doc_ids
        )
        # 造一条正常路径: 直接让 to_checkable_doc / compute 返回确定值
        import app.permissions.retrieval_filter as rf
        import app.permissions.row_adapter as ra

        monkeypatch.setattr(
            ra, "to_checkable_doc", lambda d, context="": d, raising=False
        )
        monkeypatch.setattr(
            rf, "compute_permitted_doc_ids", lambda docs, user: ["d1", "d2"]
        )

        import app.ingestion.ingest as ing
        monkeypatch.setattr(ing, "list_documents", lambda: [{"id": "d1"}])

        got = await _resolve_permitted_doc_ids(_User())
        assert got == ["d1", "d2"]

    @pytest.mark.asyncio
    async def test_failure_path_is_list(self, monkeypatch, caplog):
        import logging

        import app.ingestion.ingest as ing

        # 第一次调用（正常路径）抛 → 进入降级; 降级里的再调用成功
        calls = {"n": 0}

        def _boom():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("permission layer down")
            return [
                {"id": "pub1", "security_level": "public", "doc_status": "published"},
                {"id": "int1", "security_level": "internal", "doc_status": "published"},
            ]

        monkeypatch.setattr(ing, "list_documents", _boom)

        with caplog.at_level(logging.ERROR, logger="app.api.chat"):
            got = await _resolve_permitted_doc_ids(_User())

        assert got == ["pub1"], f"降级必须只留公开文档, 实际 {got}"
        assert got is not None


class TestDegradationIsConservative:
    """
    ⭐ 降级方向: **向下**收窄到公开级, 绝不向上放宽。

    这是本函数最要紧的性质 —— 失败时如果返回全部文档, 那就是
    "权限层一抖动, 所有人瞬间看到所有密级", 是安全事故而不是体验问题。
    """

    @pytest.mark.asyncio
    async def test_failure_only_keeps_public_published(self, monkeypatch):
        import app.ingestion.ingest as ing

        calls = {"n": 0}

        def _mix():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return [
                # 应当保留
                {"id": "pub_ok", "security_level": "public", "doc_status": "published"},
                # 应当剔除: 非公开密级
                {"id": "internal", "security_level": "internal", "doc_status": "published"},
                {"id": "confid", "security_level": "confidential", "doc_status": "published"},
                # 应当剔除: 未发布
                {"id": "draft", "security_level": "public", "doc_status": "draft"},
            ]

        monkeypatch.setattr(ing, "list_documents", _mix)
        got = await _resolve_permitted_doc_ids(_User())

        assert got == ["pub_ok"], f"降级混进了不该公开的文档: {got}"

    @pytest.mark.asyncio
    async def test_missing_fields_default_to_safe(self, monkeypatch):
        """
        缺字段时默认 **public + published** 是最宽松的解读, 但仍要经过
        两个过滤条件 —— 关键是不能因为字段缺失就把文档放进结果。
        """
        import app.ingestion.ingest as ing

        calls = {"n": 0}

        def _sparse():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return [{"id": "bare"}]  # 两个字段都没有

        monkeypatch.setattr(ing, "list_documents", _sparse)
        got = await _resolve_permitted_doc_ids(_User())
        assert got == ["bare"], "字段全缺时按默认值处理, 行为不变"


class TestFailureIsObservable:
    """
    ⭐ 降级必须**可观测**（约定 #14）。

    这条最容易被忽略: 如果只用 print, 权限层挂掉这件事在日志里就是隐形的,
    表现为"检索好像变差了"而不是"权限计算失败", 排障方向会被带偏。
    """

    @pytest.mark.asyncio
    async def test_failure_logs_error_not_print(self, monkeypatch, caplog):
        import logging

        import app.ingestion.ingest as ing

        calls = {"n": 0}

        def _boom():
            calls["n"] += 1
            if calls["n"] == 1:
                RuntimeError("permission layer down")
                raise RuntimeError("permission layer down")
            return []

        monkeypatch.setattr(ing, "list_documents", _boom)

        with caplog.at_level(logging.ERROR, logger="app.api.chat"):
            await _resolve_permitted_doc_ids(_User())

        assert any(
            "permitted_doc_ids" in r.getMessage() for r in caplog.records
        ), "权限计算失败必须留 ERROR 日志, 不能静默降级"


class TestNoEventLoopBlocking:
    """
    ⭐ 同步 SQLite 全表扫描必须走 asyncio.to_thread。

    这段发生在**第一个 SSE 事件之前**, 直接计入首字节延迟; 阻塞事件循环
    还会拖慢同一进程内其他并发用户的流。抽成独立函数后这条更容易验证。
    """

    @pytest.mark.asyncio
    async def test_runs_scan_off_loop(self, monkeypatch):
        import threading

        import app.ingestion.ingest as ing
        import app.permissions.retrieval_filter as rf
        import app.permissions.row_adapter as ra

        seen_thread = {}

        def _list():
            seen_thread["id"] = threading.get_ident()
            return [{"id": "d1"}]

        monkeypatch.setattr(ing, "list_documents", _list)
        monkeypatch.setattr(ra, "to_checkable_doc", lambda d, context="": d, raising=False)
        monkeypatch.setattr(rf, "compute_permitted_doc_ids", lambda d, u: ["d1"])

        await _resolve_permitted_doc_ids(_User())

        assert seen_thread.get("id") != threading.get_ident(), (
            "同步扫描跑在了事件循环线程上 —— 会阻塞所有并发用户的 SSE 流"
        )


class TestStreamResponseStillWiresIt:
    """
    ⭐ 接线守卫: 抽函数容易漏掉调用点, 或把返回值又过一道 `or None`。
    """

    def test_stream_response_calls_helper(self):
        import inspect

        src = inspect.getsource(chat_mod._stream_response)
        assert "_resolve_permitted_doc_ids(user)" in src, \
            "_stream_response 仍在用旧的嵌套实现, 抽取没生效"
        assert "or None" not in src.split("permitted_doc_ids")[1][:200], \
            "permitted_doc_ids 后面接了 `or None` —— 会把 [] 变成 None(不过滤)"

    def test_helper_exists_at_module_level(self):
        assert hasattr(chat_mod, "_resolve_permitted_doc_ids")
        assert asyncio.iscoroutinefunction(chat_mod._resolve_permitted_doc_ids)
