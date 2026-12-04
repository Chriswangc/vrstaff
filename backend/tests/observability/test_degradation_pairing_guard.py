"""
============================================================
test_degradation_pairing_guard.py — 降级摘要的**配对**不变量
  (2026-10-23, 批次 7-M · 补 P7 的最后一环)
============================================================

⭐ 为什么守这个:

  批次 7-J/7-L 把降级写进了 span meta, 但当时 meta 里只有两个**扁平数组**:
  ``degradation_stages`` 与 ``degradation_reasons`` —— 且两者是**各自独立**
  append 出来的。

  ⇒ 一旦某条降级记录**只有 reason 没有 stage**(或反之), 两个数组的**长度
  就会不同** ⇒ 下游按下标配对(reasons[i] ↔ stages[i])就是**张冠李戴**:
  报出来的是"派单降级", 实际发生的是"检索降级" —— 排查者会被**带偏**。

  ⇒ 修法: 先建**配对**记录, 再由它派生两个扁平数组 ⇒ 结构上不可能错位;
  并且额外下发 ``degradation_entries`` 供前端显示"阶段 + 原因"。

  本文件守的就是这条: **配对不许错位**。
"""

from __future__ import annotations

import pytest


@pytest.fixture
def meta_fn():
    """现取活模块 (不模块级 import): conftest 每测试会清 sys.modules['app.*'],
    模块级 import 拿到的会是**过期对象** ⇒ monkeypatch 打空 (批次 7-J 踩过)。"""
    from app.observability import tracer

    return tracer._degradation_meta


class TestPairing:
    """配对不许错位。"""

    def test_entries_are_paired(self, meta_fn):
        """配对记录形如 [{stage, reason}]。"""
        meta = meta_fn(
            {
                "degradations": [
                    {"stage": "tool_loop", "reason": "bind_tools_failed"},
                    {"stage": "supervisor", "reason": "llm_failed"},
                ]
            }
        )
        assert meta is not None
        assert meta["degradation_entries"] == [
            {"stage": "tool_loop", "reason": "bind_tools_failed"},
            {"stage": "supervisor", "reason": "llm_failed"},
        ]

    def test_flat_arrays_derived_from_entries(self, meta_fn):
        """扁平数组必须**由配对记录派生** ⇒ 与配对记录一致。

        ⚠️ 这条**不是**"两者长度相等"的保证: 一条只有 reason 的记录
        会让 reasons 比 stages 长 1 ⇒ **两个扁平数组本来就不能用来配对**
        ⇒ 下游要"阶段 + 原因"只能用 ``degradation_entries``。
        """
        meta = meta_fn(
            {
                "degradations": [
                    {"stage": "tool_loop", "reason": "bind_tools_failed"},
                    {"stage": "supervisor", "reason": "llm_failed"},
                ]
            }
        )
        entries = meta["degradation_entries"]
        assert meta["degradation_stages"] == [e["stage"] for e in entries if e["stage"]]
        assert meta["degradation_reasons"] == [e["reason"] for e in entries if e["reason"]]

    def test_reason_without_stage_does_not_misalign(self, meta_fn):
        """⭐⭐ 核心用例: 一条**只有 reason** 的记录不许被挂到别人的 stage 上。

        若 ``degradation_entries`` 是拿两个扁平数组 ``zip`` 出来的,
        这条记录会跟"下一条"配成对 ⇒ 得到
        ``{"stage": "tool_loop", "reason": "orphan_reason"}``
        ⇒ 报出来的是"工具循环降级", 实际是"一条没标阶段的降级"
        ⇒ **张冠李戴**, 排查者会被带偏。

        ⇒ 正确形态: 孤儿记录的 stage 必须是**空字符串**, 且它**排在前面**。
        """
        meta = meta_fn(
            {
                "degradations": [
                    {"stage": "", "reason": "orphan_reason"},
                    {"stage": "tool_loop", "reason": "bind_tools_failed"},
                ]
            }
        )
        entries = meta["degradation_entries"]
        assert len(entries) == 2, "两条记录都该在"
        # ⭐ 孤儿记录的 stage 必须是空 —— 被 zip 上 "tool_loop" 就是张冠李戴
        assert entries[0] == {"stage": "", "reason": "orphan_reason"}
        assert entries[1] == {"stage": "tool_loop", "reason": "bind_tools_failed"}

    def test_entries_are_not_zipped_from_flat_arrays(self, meta_fn):
        """⭐⭐ 配对记录必须**逐条**来自原始记录, 不许由扁平数组 zip 出来。

        这是上面那条的**结构性**版本: 只要实现是
        ``[{"stage": s, "reason": r} for s, r in zip(stages, reasons)]``,
        错配就一定会发生(长度不等时 zip 会**截断**或**错位**)。
        """
        meta = meta_fn(
            {
                "degradations": [
                    {"stage": "supervisor", "reason": "llm_failed"},
                    {"stage": "", "reason": "orphan_reason"},
                ]
            }
        )
        entries = meta["degradation_entries"]
        assert entries == [
            {"stage": "supervisor", "reason": "llm_failed"},
            {"stage": "", "reason": "orphan_reason"},
        ]
        # zip 写法会把第二条变成 {"stage": "", ...} 但长度只剩 1 ⇒ 这里断言长度
        assert len(entries) == 2

    def test_count_counts_records_not_stages(self, meta_fn):
        """count 数的是**记录条数** —— "有几件事没走正常路径"。"""
        meta = meta_fn(
            {
                "degradations": [
                    {"stage": "", "reason": "orphan_reason"},
                    {"stage": "tool_loop", "reason": "bind_tools_failed"},
                ]
            }
        )
        assert meta["degradation_count"] == 2
        # 旧口径(len(stages))在这里会算成 1 ⇒ 少报一次降级
        assert meta["degradation_count"] != len(meta["degradation_stages"])


class TestNoDegradation:
    """没有降级时**不许**出现降级字段 (与 citation/dispatch 同款语义)。"""

    def test_absent_returns_none(self, meta_fn):
        assert meta_fn({}) is None
        assert meta_fn({"degradations": []}) is None
        assert meta_fn({"degradations": [{"stage": "", "reason": ""}]}) is None

    def test_non_dict_output_returns_none(self, meta_fn):
        assert meta_fn(None) is None
        assert meta_fn("not a dict") is None
