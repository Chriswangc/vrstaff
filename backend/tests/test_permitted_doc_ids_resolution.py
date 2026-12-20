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
from app.modules.chat import router as chat_mod
from app.modules.chat.router import _resolve_permitted_doc_ids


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

        import app.knowledge.ingestion.ingest as ing
        monkeypatch.setattr(ing, "list_documents", lambda: [{"id": "d1"}])

        got = await _resolve_permitted_doc_ids(_User())
        assert got == ["d1", "d2"]

    @pytest.mark.asyncio
    async def test_failure_path_is_list(self, monkeypatch, caplog):
        import logging

        import app.knowledge.ingestion.ingest as ing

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

        with caplog.at_level(logging.ERROR, logger="app.modules.chat.router"):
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
        import app.knowledge.ingestion.ingest as ing

        calls = {"n": 0}

        def _mix():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return [
                # 应当保留: 对所有人可读
                {"id": "pub_ok", "security_level": "public", "doc_status": "published"},
                # 应当剔除: 非公开密级
                {"id": "internal", "security_level": "internal", "doc_status": "published"},
                {"id": "confid", "security_level": "confidential", "doc_status": "published"},
                # 应当剔除: 未发布
                {"id": "draft", "security_level": "public", "doc_status": "draft"},
                # ⭐ 2026-12-05 评审修复 (P1): 以下三类此前在降级期间**全部放行** ——
                #   旧兜底只看密级与状态, 不看 is_public / read_deny_user。
                # 应当剔除: 仅团队可见 (密级是 public, 但不是对所有人公开;
                #   哪怕当前用户恰好在同一个团队 —— 兜底里没有「当前用户」)
                {"id": "team_only", "security_level": "public", "doc_status": "published",
                 "is_public": 0, "team_id": "t1"},
                # 应当剔除: 私有文档
                {"id": "private", "security_level": "public", "doc_status": "published",
                 "is_public": False, "author_id": "someone"},
                # 应当剔除: 拉黑了具体的人 (兜底无从比对是谁, 只能从严)
                {"id": "deny_listed", "security_level": "public", "doc_status": "published",
                 "read_deny_user": '["u9"]'},
            ]

        monkeypatch.setattr(ing, "list_documents", _mix)
        got = await _resolve_permitted_doc_ids(_User())

        assert got == ["pub_ok"], f"降级混进了不该公开的文档: {got}"

    @pytest.mark.asyncio
    async def test_missing_fields_fail_closed(self, monkeypatch):
        """⚠️ 语义反转 (2026-12-05 评审修复, P1): 字段全缺的文档**不放行**。

        旧断言是「字段全缺时按默认值 (public + published) 处理, 行为不变」——
        那是缺省站在宽松那一侧: 一行读不出状态的文档, 恰在权限层出故障的时候
        被当成「已发布的公开文档」。兜底的承诺是向下收窄, 不是替脏数据做善意解读。
        """
        import app.knowledge.ingestion.ingest as ing

        calls = {"n": 0}

        def _sparse():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return [{"id": "bare"}]  # 状态/密级/可见性都没有

        monkeypatch.setattr(ing, "list_documents", _sparse)
        got = await _resolve_permitted_doc_ids(_User())
        assert got == [], f"读不出状态的文档在降级期间被放行了: {got}"


class TestFailureIsObservable:
    """
    ⭐ 降级必须**可观测**（约定 #14）。

    这条最容易被忽略: 如果只用 print, 权限层挂掉这件事在日志里就是隐形的,
    表现为"检索好像变差了"而不是"权限计算失败", 排障方向会被带偏。
    """

    @pytest.mark.asyncio
    async def test_failure_logs_error_not_print(self, monkeypatch, caplog):
        import logging

        import app.knowledge.ingestion.ingest as ing

        calls = {"n": 0}

        def _boom():
            calls["n"] += 1
            if calls["n"] == 1:
                RuntimeError("permission layer down")
                raise RuntimeError("permission layer down")
            return []

        monkeypatch.setattr(ing, "list_documents", _boom)

        with caplog.at_level(logging.ERROR, logger="app.modules.chat.router"):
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

        import app.knowledge.ingestion.ingest as ing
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


class TestFallbackRuleIsSharedAndConservative:
    """⭐ 2026-12-05 评审修复 (P1): 降级兜底只有一份规则, 且不放宽。

    此前 api/chat.py 与 tasks/runner.py 各内联一份兜底, 两份都只看密级与状态:
    不看 is_public ⇒ 仅团队可见 / 私有文档在降级期间全员可见; 不看 read_deny_user
    ⇒ 被点名拉黑的人照样能读; 字段缺失默认 public / published。
    现在两处都调 retrieval_filter.public_fallback_doc_ids —— 它站在「权限最少的
    读者」视角, 过**同一条** check_document_permission 校验链。
    """

    @staticmethod
    def _rows():
        return [
            {"id": "pub", "security_level": "public", "doc_status": "published"},
            {"id": "team", "security_level": "public", "doc_status": "published",
             "is_public": 0, "team_id": "t1"},
            {"id": "deny", "security_level": "public", "doc_status": "published",
             "read_deny_user": '["u9"]'},
            {"id": "archived", "security_level": "public", "doc_status": "archived"},
            {"id": "draft", "security_level": "public", "doc_status": "draft", "author_id": "u1"},
        ]

    def test_pure_rule_keeps_only_what_anonymous_reader_may_read(self):
        from app.permissions.retrieval_filter import public_fallback_doc_ids

        assert public_fallback_doc_ids(self._rows()) == ["pub"]

    def test_fallback_is_never_wider_than_the_real_rule(self):
        """与主规则对表: 一个只有 doc:read:public、不属于任何团队的普通用户, 在主规则
        下能读到的集合一定 ⊇ 兜底放行的集合 (兜底只会更窄)。"""
        from app.permissions.retrieval_filter import (
            compute_permitted_doc_ids,
            public_fallback_doc_ids,
        )
        from app.permissions.row_adapter import to_checkable_doc

        docs = [to_checkable_doc(r) for r in self._rows()]
        stranger = {"id": "stranger", "roles": [], "team_id": None,
                    "permissions": {"doc:read:public"}}

        fallback = set(public_fallback_doc_ids(self._rows()))
        real = set(compute_permitted_doc_ids(docs, stranger))
        assert fallback <= real, f"兜底比主规则还宽: 多出 {fallback - real}"
        assert fallback, "兜底什么都不放行 = 这条对表是空断言"

    def test_task_path_uses_the_same_fallback(self, monkeypatch):
        """接线: 无人值守任务路径的兜底与对话路径同源。

        ⭐ 切片 3：这条路径的落点从 `tasks/runner.py`（已随删除清单退场）
        搬到 **`tasks/task_context.py::permitted_doc_ids_for`** ——
        harness 的工作者、审批恢复都从那里取检索范围。
        """
        import app.knowledge.ingestion.ingest as ing
        from app.agent.tasks import task_context

        calls = {"n": 0}

        def _boom_then_rows():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("permission layer down")
            return self._rows()

        monkeypatch.setattr(ing, "list_documents", _boom_then_rows)

        got = task_context.permitted_doc_ids_for("u1", ["viewer"], "t1")

        assert got == ["pub"], f"任务路径的降级放宽了: {got}"

    def test_neither_caller_keeps_an_inline_fallback(self):
        """两处调用方都不许再留内联的宽松判据 (字段的宽松默认值是它的指纹)。"""
        import inspect

        from app.agent.tasks import task_context

        for fn in (
            chat_mod._resolve_permitted_doc_ids,
            task_context.permitted_doc_ids_for,
        ):
            src = inspect.getsource(fn)
            assert "public_fallback_doc_ids" in src, f"{fn.__name__} 没走统一的兜底"
            for lenient_default in ('"doc_status", "published"', '"security_level", "public"'):
                assert lenient_default not in src, (
                    f"{fn.__name__} 又内联了一份带宽松默认值的兜底 ({lenient_default})"
                )
