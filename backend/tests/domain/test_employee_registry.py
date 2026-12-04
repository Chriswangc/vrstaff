"""
================================================================
测试: 员工注册表 + handoff 路由与防环 (P0-C1)
================================================================
「多员工 + 互相转交」是 Q5/Q9 的核心叙事, 而 handoff 带来一个 Q&A 形态
根本没有的风险: **转交成环**。单员工时不存在这个问题, 一旦允许 A 转 B、
B 转 C, 配错一条边就是 A→B→A, 任务在几个员工之间无限弹跳。

而环一旦形成, 症状极具迷惑性: 每个节点都在正常执行、每步都有日志、任务
状态也在推进 —— 只是**永远完不成**, 而且日志越刷越多。所以它必须在**加载期**
被拒绝, 而不是运行时兜底。这延续了 loader.py 的 fail-fast 纪律。

本文件守的不变量:
  E1  registry 以 employee_id 为键, 重复即失败
  E2  handoff 目标必须存在 —— 转给"空气"等于把任务丢进黑洞
  E3  不允许自环(自己转给自己)
  E4  **不允许成环**: A→B→A / A→B→C→A 一律在加载期被拒
  E5  can_handoff 只认**直接边**, 不做传递闭包
     (A→B→C 存在不代表 A 能直接转 C —— 绕一跳就得走一次 handoff, 好让
      交接摘要和事件被记录下来)
  E6  risk_overrides 只能**收紧**不能放宽
  E7  未知员工查询返回 None, 不抛
  E8  脏 spec(缺字段) 明确报错
  E9  加载器扫描 profiles 目录, 每个 profile 都要能声明员工身份
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


_UNSET = object()


def _spec(eid, handoffs=(), node=_UNSET, risk_overrides=None, intent=_UNSET):
    from app.domain.employees import EmployeeSpec

    # ⚠️ node 用哨兵而不是 `node or 默认值`: 后者会把"显式传空串"与"没传"
    # 混成同一个结果, 于是 test_node_must_be_declared 永远测不到东西 ——
    # 测试自己把待测的输入消掉了。
    # ⚠️ intent 同样用哨兵: 它是**必填**字段(员工路径不跑 intent 的 LLM,
    #   意图只能从这里来), 而"显式传空串"正是要测的那一档。
    return EmployeeSpec(
        employee_id=eid,
        display_name=eid,
        title="t",
        node=(f"{eid}_node" if node is _UNSET else node),
        handoff_targets=tuple(handoffs),
        risk_overrides=risk_overrides or {},
        intent=("business" if intent is _UNSET else intent),
    )


def _registry(*specs):
    from app.domain.employees import build_registry

    return build_registry(list(specs))


# ============================================================
# E1 —— 键与重复
# ============================================================

class TestRegistryKeys:
    def test_lookup_by_id(self):
        reg = _registry(_spec("it_support"), _spec("hr_assistant"))
        assert set(reg) == {"it_support", "hr_assistant"}
        assert reg["hr_assistant"].display_name == "hr_assistant"

    def test_duplicate_ids_raise(self):
        from app.domain.employees import EmployeeRegistryError

        with pytest.raises(EmployeeRegistryError, match="重复"):
            _registry(_spec("it_support"), _spec("it_support"))

    def test_unknown_id_returns_none(self):
        """E7: 查询未知员工返回 None —— 越权/拼错都不该把调用方带崩。"""
        reg = _registry(_spec("it_support"))
        assert reg.get("nobody") is None

    def test_empty_registry_is_fine(self):
        assert _registry() == {}


# ============================================================
# E2 / E3 / E4 —— 目标存在性 / 自环 / 成环
# ============================================================

class TestHandoffTargetsMustExist:
    def test_unknown_target_raises(self):
        from app.domain.employees import EmployeeRegistryError

        with pytest.raises(EmployeeRegistryError, match="不存在"):
            _registry(_spec("it_support", handoffs=["hr_assistant"]))  # hr 未注册

    def test_self_loop_raises(self):
        """E3"""
        from app.domain.employees import EmployeeRegistryError

        with pytest.raises(EmployeeRegistryError, match="自环"):
            _registry(_spec("it_support", handoffs=["it_support"]))

    def test_two_node_round_trip_is_allowed(self):
        """E4: a↔b 互相转办是**合法且最常见**的形态, 不是环。

        图论上 a→b→a 是长度 2 的环, 但 handoff 语义完全不同: 两个岗位互相
        转办是现实需求(问 IT「我能休几天假」→ IT 发现自己不对 → 转回 HR)。
        真正要拦的是"转来转去回不到起点"的有向回路 A→B→C→A。

        曾经不区分两者, 后果是: 唯一符合直觉的 handoff 配置在加载期直接起不来,
        于是被迫把出边删掉、"IT 也能转 HR"这个能力消失, 而报错只说"成环",
        完全指不出真正的问题(判定模型用错了)。
        """
        reg = _registry(
            _spec("it_support", handoffs=["hr_assistant"]),
            _spec("hr_assistant", handoffs=["it_support"]),
        )
        assert len(reg) == 2

    def test_three_node_cycle_raises(self):
        """A→B→C→A 才是真要拦的有向回路。"""
        from app.domain.employees import EmployeeRegistryError

        with pytest.raises(EmployeeRegistryError, match="环"):
            _registry(
                _spec("a", handoffs=["b"]),
                _spec("b", handoffs=["c"]),
                _spec("c", handoffs=["a"]),
            )

    def test_three_node_dag_with_round_trip_is_allowed(self):
        """A↔B 且 B→C、C→A 无 —— 菱形带往返不是环。"""
        reg = _registry(
            _spec("a", handoffs=["b"]),
            _spec("b", handoffs=["a", "c"]),
            _spec("c", handoffs=["b"]),
        )
        assert len(reg) == 3

    def test_longer_cycle_raises(self):
        from app.domain.employees import EmployeeRegistryError

        with pytest.raises(EmployeeRegistryError, match="环"):
            _registry(
                _spec("a", handoffs=["b"]),
                _spec("b", handoffs=["c"]),
                _spec("c", handoffs=["d"]),
                _spec("d", handoffs=["e"]),
                _spec("e", handoffs=["b"]),
            )

    def test_acyclic_dag_is_accepted(self):
        """菱形(有汇合但无环)是合法的 —— 汇合不等于环。"""
        reg = _registry(
            _spec("a", handoffs=["b", "c"]),
            _spec("b", handoffs=["d"]),
            _spec("c", handoffs=["d"]),
            _spec("d"),
        )
        assert len(reg) == 4

    def test_no_handoff_at_all_is_accepted(self):
        assert len(_registry(_spec("a"), _spec("b"))) == 2

    def test_cycle_error_message_names_the_cycle(self):
        """错误信息必须指出是哪条环, 否则只能自己二分排查。

        用**三节点**回路而不是 a↔b: 后者是合法形态(见上面的往返用例),
        用它测报错会得到"没抛异常"而不是可读的错误信息。
        """
        from app.domain.employees import EmployeeRegistryError, build_registry

        with pytest.raises(EmployeeRegistryError) as ei:
            build_registry(
                [
                    _spec("a", handoffs=["b"]),
                    _spec("b", handoffs=["c"]),
                    _spec("c", handoffs=["a"]),
                ]
            )
        msg = str(ei.value)
        for node in ("a", "b", "c"):
            assert node in msg, f"错误信息没提到 {node}: {msg}"


# ============================================================
# E5 —— can_handoff 只认直接边
# ============================================================

class TestCanHandoff:
    def test_direct_edge_allowed(self):
        reg = _registry(_spec("a", handoffs=["b"]), _spec("b"))
        from app.domain.employees import can_handoff

        assert can_handoff(reg, "a", "b") is True

    def test_transitive_is_not_a_direct_edge(self):
        """A→B→C 存在不代表 A 能直接转 C。

        绕一跳就得走一次 handoff, 好让交接摘要与 task_events 被记录 ——
        直接跳过会让"这个任务被谁接手过"查不出来。
        """
        reg = _registry(
            _spec("a", handoffs=["b"]), _spec("b", handoffs=["c"]), _spec("c")
        )
        from app.domain.employees import can_handoff

        assert can_handoff(reg, "a", "b") is True
        assert can_handoff(reg, "a", "c") is False

    def test_reverse_edge_not_implied(self):
        reg = _registry(_spec("a", handoffs=["b"]), _spec("b"))
        from app.domain.employees import can_handoff

        assert can_handoff(reg, "b", "a") is False

    def test_unknown_employees_are_not_handoffable(self):
        reg = _registry(_spec("a", handoffs=["b"]), _spec("b"))
        from app.domain.employees import can_handoff

        assert can_handoff(reg, "nobody", "b") is False
        assert can_handoff(reg, "a", "nobody") is False

    def test_self_handoff_is_not_allowed_even_if_registry_built(self):
        """注册表构建时会拒自环, 但判定函数自己也要站得住(防御纵深)。"""
        reg = _registry(_spec("a"))
        from app.domain.employees import can_handoff

        assert can_handoff(reg, "a", "a") is False


# ============================================================
# E6 —— risk_overrides 只能收紧
# ============================================================

class TestRiskOverridesOnlyTighten:
    def test_loosening_is_rejected(self):
        """把 DESTRUCTIVE 报成 READ = 绕开审批, 绝不能被某员工"配置"出来。"""
        from app.domain.employees import EmployeeRegistryError, build_registry

        with pytest.raises(EmployeeRegistryError, match="放宽"):
            build_registry(
                [
                    _spec(
                        "a",
                        risk_overrides={"delete_record": "READ"},
                    )
                ],
                baseline_risks={"delete_record": "DESTRUCTIVE"},
            )

    def test_tightening_is_allowed(self):
        from app.domain.employees import build_registry

        reg = build_registry(
            [_spec("a", risk_overrides={"notify": "DESTRUCTIVE"})],
            baseline_risks={"notify": "EXTERNAL"},
        )
        assert reg["a"].risk_overrides["notify"] == "DESTRUCTIVE"

    def test_same_level_is_allowed(self):
        from app.domain.employees import build_registry

        reg = build_registry(
            [_spec("a", risk_overrides={"notify": "EXTERNAL"})],
            baseline_risks={"notify": "EXTERNAL"},
        )
        assert reg["a"].risk_overrides["notify"] == "EXTERNAL"

    def test_garbage_override_is_rejected(self):
        from app.domain.employees import EmployeeRegistryError, build_registry

        with pytest.raises(EmployeeRegistryError):
            build_registry(
                [_spec("a", risk_overrides={"notify": "SUPER_SAFE"})],
                baseline_risks={"notify": "EXTERNAL"},
            )


# ============================================================
# E8 / E9 —— 脏 spec 与加载器
# ============================================================

class TestDirtySpecs:
    def test_missing_employee_id_raises(self):
        from app.domain.employees import EmployeeRegistryError, build_registry

        bad = _spec("a")
        object.__setattr__(bad, "employee_id", "")
        with pytest.raises(EmployeeRegistryError, match="employee_id"):
            build_registry([bad])

    def test_node_must_be_declared(self):
        from app.domain.employees import EmployeeRegistryError, build_registry

        bad = _spec("a", node="")
        with pytest.raises(EmployeeRegistryError, match="node"):
            build_registry([bad])


class TestLoader:
    def test_it_support_is_registered_as_an_employee(self):
        """E9: 现有 profile 必须能被当作员工注册 —— 否则等于把已有资产扔了。"""
        from app.domain.employees import load_employees

        reg = load_employees()
        assert "it_support" in reg, f"注册表里没有 it_support, 实际: {sorted(reg)}"

    def test_loaded_registry_is_acyclic_by_construction(self):
        from app.domain.employees import load_employees

        # 构建成功本身就是"无环"的证明 —— 有环会在构建时抛
        load_employees()

    def test_loaded_specs_expose_node_and_display_name(self):
        from app.domain.employees import load_employees

        spec = load_employees()["it_support"]
        assert spec.node, "员工必须声明落到哪个已注册节点"
        assert spec.display_name
