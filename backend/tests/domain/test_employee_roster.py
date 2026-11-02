"""
================================================================
测试: 五个员工的注册表完整性 (P1-3)
================================================================
计划 §2.4 要求 5 个员工: {it_support, hr_assistant, finance, sales, ops}。

⭐ 本文件的主要价值不是"三个新员工存在", 而是**防一种不报错的失败**:
  profile 声明了员工, 但图里没注册对应节点 → 派单时路由到一个不存在的
  节点, LangGraph 在**运行期**才抛 "Unknown node"。到那时注册表已经加载
  成功、所有单测都绿, 而线上只要派单到那个岗位就崩。
  所以这里把"注册表里的每个员工"与"图里实际注册的节点"**交叉校验**。

本文件守的不变量:
  R1  五个员工全部注册, 且 id 与计划一致
  R2  每个员工的 node 都在图里**真实存在**(不只是白名单里)
  R3  每个员工都有独立的 Agent 实例(不与他人共享)
  R4  handoff 图仍然无有向环(补三个员工后重新验证)
  R5  每个员工的 output_key 都在 fusion_priority 里(答案能选中)
  R6  新员工不得共享同一个图节点(否则 handoff 会指向自己)
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

EXPECTED_EMPLOYEES = {
    "it_support", "hr_assistant", "finance", "sales", "ops", "researcher",
    # 2026-10-26: 虚拟前台(入口分流型第 7 岗位), 主管编排升级
    "front_desk",
}


# ============================================================
# R1 / R2 —— 注册与图节点一致
# ============================================================

class TestRegistryHasAllEmployees:
    def test_all_registered(self):
        """R1

        ⚠️ 2026-10-22 改名: 类名/用例名原来写的是 "FiveEmployees" /
           "test_all_five_registered", 但 EXPECTED_EMPLOYEES 里**一直**是 6 位
           (含 researcher)。名字与断言不一致时, 读的人会以名字为准 ——
           以为"少一个是预期的", 于是那个员工就永远没人管。
           断言本身一直是对的, 错的只是名字。
        """
        from app.domain.employees import load_employees

        assert set(load_employees()) == EXPECTED_EMPLOYEES, (
            f"注册表与计划 §2.4 不符: 期望 {sorted(EXPECTED_EMPLOYEES)}, "
            f"实际 {sorted(load_employees())}"
        )

    def test_every_employee_has_a_node_in_the_graph(self):
        """R2 ⭐ 最关键的一条: 注册表里的 node 必须是图里**真实存在**的节点。

        只校验"在 GRAPH_NODES 白名单里"不够 —— 白名单是**声明**,
        图里的实际节点才是事实。两者脱节时, 派单会路由到不存在的节点,
        LangGraph 运行期才炸, 而那时所有加载期校验都已经通过了。
        """
        from app.domain.employees import load_employees
        from app.graph.supervisor import build_supervisor_graph

        graph_nodes = set(build_supervisor_graph().get_graph().nodes)
        for eid, spec in load_employees().items():
            assert spec.node in graph_nodes, (
                f"员工 {eid} 声明的节点 {spec.node!r} 不在图里 —— "
                f"派单到该岗位会在运行期抛 Unknown node。"
                f"图里的员工节点: {sorted(n for n in graph_nodes if n.endswith('_employee'))}"
            )

    def test_no_two_employees_share_a_node(self):
        """R6: 共享节点等于 handoff 会指向自己。"""
        from app.domain.employees import load_employees

        nodes = [s.node for s in load_employees().values()]
        assert len(nodes) == len(set(nodes)), f"有员工共用同一个图节点: {nodes}"


# ============================================================
# R3 / R5 —— 实例与输出键
# ============================================================

class TestEmployeeInstances:
    def test_each_employee_has_its_own_instance(self):
        """R3: 共享实例意味着所有岗位其实是同一个员工换 prompt。"""
        from app.agents.employees import _EMPLOYEE_INSTANCES

        insts = list(_EMPLOYEE_INSTANCES.values())
        assert len({id(i) for i in insts}) == len(insts), "多个员工共用同一个实例"
        assert set(_EMPLOYEE_INSTANCES) == EXPECTED_EMPLOYEES, (
            f"实例集合与注册表不一致: {sorted(_EMPLOYEE_INSTANCES)}"
        )

    def test_instance_employee_id_matches_registry(self):
        from app.agents.employees import _EMPLOYEE_INSTANCES
        from app.domain.employees import load_employees

        reg = load_employees()
        for eid, inst in _EMPLOYEE_INSTANCES.items():
            assert inst.employee_id == eid, (
                f"实例自报 {inst.employee_id!r} 但注册在 {eid!r} 下 —— "
                "派单会派给错误的员工"
            )
            assert reg[eid].node == inst.name, (
                f"员工 {eid} 的实例 name={inst.name!r} 与注册表 node={reg[eid].node!r} 不一致"
            )

    def test_output_keys_are_registered_in_fusion_priority(self):
        """R5: 不登记的话答案永远选不中, 前端只看到兜底文案。"""
        from app.agents.employees import _EMPLOYEE_INSTANCES
        from app.domain.loader import get_profile

        priority = get_profile().fusion_priority
        for eid, inst in _EMPLOYEE_INSTANCES.items():
            assert inst.output_key, f"{eid} 没声明 output_key"
            assert inst.output_key in priority, (
                f"{eid} 的 output_key={inst.output_key!r} 不在 fusion_priority={priority} —— "
                "它的答案永远选不中"
            )


# ============================================================
# R4 —— 补三个员工后 handoff 仍无环
# ============================================================

class TestHandoffGraphStillAcyclic:
    def test_no_directed_cycle(self):
        """R4: 五个员工后重新验证, 防"加员工时顺手加出一条环"。"""
        from app.domain.employees import find_cycle, load_employees

        graph = {k: v.handoff_targets for k, v in load_employees().items()}
        assert find_cycle(graph) is None, f"handoff 有环: {find_cycle(graph)}"

    def test_handoff_is_not_reflexive(self):
        from app.domain.employees import load_employees

        for eid, spec in load_employees().items():
            assert eid not in spec.handoff_targets, f"{eid} 可以转交给自己"

    def test_handoff_targets_all_exist(self):
        from app.domain.employees import load_employees

        reg = load_employees()
        for eid, spec in reg.items():
            for t in spec.handoff_targets:
                assert t in reg, f"{eid} 的 handoff 目标 {t!r} 未注册"
