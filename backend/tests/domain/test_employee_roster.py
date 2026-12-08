"""
================================================================
测试: **领域包派生**的名册完整性（切片 1 改写）
================================================================
切片 1 把"Python 岗位档案"整层删了：`app/domain/employees.py` +
`app/domain/employees_profiles/*`（7 份岗位档案）全部随旧编排退场。
名册现在只有一个真相源：**领域包**（`packs/<id>/pack.yaml` 的 `employees:` 段），
由 `app/packs/employees.py` 派生出只读视图 `EmployeeView`。

⭐ 本文件为什么不是"整文件删掉":
   原文件守的不变量分两类 ——
     · 「注册表里的 node 必须是图里真实存在的节点」「每个员工有独立 Agent 实例」
       「output_key 必须在 fusion_priority 里」 ⇒ **随旧编排一起没了**
       （内核没有员工节点、没有员工类、没有融合优先级）;
     · 「名册里的每个岗位都**有身份**（名字/头衔/简介/职责）」「转交目标存在」
       「名册顺序稳定」 ⇒ **仍然成立**，只是真相源换了地方 ⇒ 改指领域包。

本文件守的不变量（切片 1 之后）:
  P1  名册非空, 且与包声明的岗位集合**逐个对应**（不多不少）
  P2  每个岗位都有**非空**的 display_name / title / description / duties
      （没有它, 岗位答不出自己能干什么 —— 这正是被报上来的症状本身）
  P3  avatar 键 = employee_id（**包派生**, 不许"聪明地"回落成别的值）
  P4  转交目标必须是「包里的另一个岗位」或保留 id `chief`；**不得自指**
  P5  名册顺序 = **包声明顺序**（跨环境稳定, 不随模块发现序漂）
  P6  旧编排的两个字段（node / intent）**已退役** ⇒ 恒为空串
      （它们指向"员工图节点"与"意图", 那些概念已不存在）
================================================================
"""

from __future__ import annotations

#: 转交目标里的**保留 id**：表示"转回主管"，不要求它在 employees 里声明。
RESERVED_HANDOFF_TARGET = "chief"


def _pack():
    """当前激活的领域包（函数内取符号：conftest 每个用例前后会重载 app.*）。"""
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _roster():
    """包派生的名册视图。"""
    from app.packs.employees import load_employees

    return load_employees()


# ============================================================
# P1 —— 名册与包声明逐个对应
# ============================================================


class TestRosterMatchesPack:
    def test_roster_is_not_empty(self):
        """名册为空 ⇒ 名册页/办公室页都是空的，而**没有任何报错**。"""
        assert _roster(), "包派生名册不该是空的"

    def test_roster_keys_equal_pack_employee_ids(self):
        """名册的键 = 包声明的岗位 id（不多不少）。"""
        pack = _pack()
        assert set(_roster()) == set(pack.employee_ids), (
            f"名册与包声明不一致: 包 {sorted(pack.employee_ids)}, "
            f"名册 {sorted(_roster())}"
        )

    def test_employee_id_matches_its_own_key(self):
        """视图自报的 id 必须与它在名册里的键一致（派单会按 id 找岗位）。"""
        for eid, view in _roster().items():
            assert view.employee_id == eid, (
                f"名册键 {eid!r} 与视图自报的 {view.employee_id!r} 不一致"
            )


# ============================================================
# P2 —— 每个岗位都有身份
# ============================================================


class TestEveryEmployeeHasAnIdentity:
    def test_every_employee_has_display_name(self):
        missing = [eid for eid, v in _roster().items() if not v.display_name.strip()]
        assert not missing, f"这些岗位没有 display_name: {missing}"

    def test_every_employee_has_title(self):
        missing = [eid for eid, v in _roster().items() if not v.title.strip()]
        assert not missing, f"这些岗位没有 title: {missing}"

    def test_every_employee_has_description(self):
        missing = [eid for eid, v in _roster().items() if not v.description.strip()]
        assert not missing, f"这些岗位没有 description: {missing}"

    def test_every_employee_has_non_empty_duties(self):
        """⭐ 没有 duties, 岗位就答不出自己能干什么 —— 而这正是症状本身。"""
        missing = [eid for eid, v in _roster().items() if not v.duties]
        assert not missing, f"这些岗位没有 duties —— 它们答不出自己能干什么: {missing}"

    def test_no_duty_is_blank(self):
        """空白的职责项 = "有这一条, 但什么也没说"。"""
        blanks = [
            (eid, duty)
            for eid, v in _roster().items()
            for duty in v.duties
            if not duty.strip()
        ]
        assert not blanks, f"这些职责项是空白的: {blanks}"


# ============================================================
# P3 —— 头像键
# ============================================================


class TestAvatarKey:
    def test_avatar_key_is_the_employee_id(self):
        """⭐ 头像键必须**就是** employee_id。

        ⚠️ 为什么不能"聪明地回落": 前端把手绘头像按键映射到 SVG；
           若这里回落到别的值，前端就分不清"这个岗位**被声明**用这张头像"
           与"前端自己猜的" ⇒ 岗位改名时，旧头像会静默套到别人身上。
        """
        for eid, view in _roster().items():
            assert view.avatar == eid, (
                f"{eid} 的 avatar 键是 {view.avatar!r}, 应当就是 employee_id"
            )


# ============================================================
# P4 —— 转交目标
# ============================================================


class TestHandoffTargets:
    def test_handoff_targets_exist_in_the_pack(self):
        """转给"空气"等于把任务丢进黑洞 ⇒ 目标必须是包里的岗位（或 chief）。"""
        known = set(_pack().employee_ids) | {RESERVED_HANDOFF_TARGET}
        for eid, view in _roster().items():
            unknown = [t for t in view.handoff_targets if t not in known]
            assert not unknown, (
                f"{eid} 的转交目标未在包里声明: {unknown}（已声明: {sorted(known)}）"
            )

    def test_no_employee_hands_off_to_itself(self):
        """自环 = 转来转去回到自己。"""
        for eid, view in _roster().items():
            assert eid not in view.handoff_targets, f"{eid} 可以转交给自己"


# ============================================================
# P5 —— 顺序稳定
# ============================================================


class TestRosterOrderIsStable:
    def test_order_matches_pack_declaration_order(self):
        """⭐ 名册顺序 = **包清单里的声明顺序**。

        ⚠️ 为什么重要: 前端侧栏与名册卡都按这个顺序渲染；
           顺序漂了会让同一个人排在两处不同位置（"换了个包就重排了"）。
        """
        assert list(_roster()) == list(_pack().employee_ids), (
            f"名册顺序与包声明顺序不一致: 名册 {list(_roster())}, "
            f"包 {list(_pack().employee_ids)}"
        )


# ============================================================
# P6 —— 退役字段恒为空
# ============================================================


class TestRetiredFieldsAreEmpty:
    def test_node_and_intent_are_always_empty(self):
        """⭐ 旧编排的「员工图节点」与「确定性意图」**已退役** ⇒ 恒为空串。

        ⚠️ 为什么要钉住"恒空"而不是"不存在"：名册接口的**载荷形状**按固定字段读
           （前端按固定字段读），所以字段保留为空串，但**不许再被填上值** ——
           一旦有人把 node 填回去，说明旧编排的幽灵概念复活了。
        """
        for eid, view in _roster().items():
            assert view.node == "", f"{eid} 的 node 不是空串: {view.node!r}"
            assert view.intent == "", f"{eid} 的 intent 不是空串: {view.intent!r}"
