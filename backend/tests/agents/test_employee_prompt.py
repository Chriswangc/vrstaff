"""
================================================================
测试: 内核身份提示（app/kernel/prompt.py::render_identity）
================================================================
事故（2026-10，岗位人设丢失）:
  用户在员工名册点开「财务专员」问"你能干什么"，收到的却是
  "我是企业内部知识库助手…" —— 名册卡上明明写着「报销/发票/结算/预算口径」。

病因是**身份有第二份真相源**: 岗位类各写一段硬编码 system_prompt，
写完与注册表脱节。切片 1 之后这件事从根上没了 ——
岗位声明只在**领域包**里，身份段由 `app/kernel/prompt.py::render_identity`
按包渲染 ⇒ **身份只有一个出处**。

本文件守的不变量:
  I1 身份段**逐字**包含岗位的名字 / 头衔 / 简介 / 职责
     （名册上是什么, 它自称就是什么）
  I2 能力必须**逐条**进身份段, 不能只写一句"我什么都能干"
  I3 ⭐ 反向断言: 身份段不得带旧编排的通用人设（"企业内部知识库助手"…）
     —— 一段话可以既说自己是财务专员, 又说自己是通用知识助手
  I4 ⭐ 不同岗位的身份段**不得雷同**（"人人都是同一个知识助手"的回归守卫）
  I5 主管（employee=None）取**包级人设**, 不自称任何岗位

⚠️ 被删掉的部分（随功能删除, 见 docs/baseline/slice1-triage-C.md）:
  · `is_self_intro` / `render_self_intro`（自述判定与自述渲染）——
    旧编排的"用户问'你能干什么'"分支随旧图退场, 新内核没有对应入口。
  · `route_after_intent` / `create_initial_state`（旧图路由）——
    内核没有意图识别与员工分支（规约决策 10: 意图与角色不再是概念）。
  · "prompt 里必须出现转交对象的人名"——
    ⚠️ 这条**没有新家**：内核切片 1 不绑定 `transfer_to_employee` 工具，
    身份段也不渲染 `handoff_to` ⇒ 已列入产品侧缺口清单。
================================================================
"""

from __future__ import annotations

#: 旧编排里那几段硬编码通用人设的**事故原句**。
#: ⭐ 只要它出现在任何一个岗位的身份段里, 就是"岗位人设又丢了"的回归。
BANNED_GENERIC_IDENTITIES = (
    "企业内部知识库助手",
    "企业内部知识助手",
    "我是企业内部数字员工",
)


def _pack():
    """当前激活的领域包（函数内取符号：conftest 每个用例前后会重载 app.*）。"""
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _identity(employee=None):
    """渲染身份段。"""
    from app.kernel.prompt import render_identity

    pack = _pack()
    return render_identity(pack, employee)


def _employee(employee_id: str):
    """按 id 取包里的岗位。"""
    from app.kernel.prompt import find_employee

    pack = _pack()
    emp = find_employee(pack, employee_id)
    assert emp is not None, f"包里没有岗位 {employee_id!r}"
    return emp


# ============================================================
# I1 / I2 —— 身份只有一个出处
# ============================================================


class TestIdentityComesFromThePack:
    def test_identity_carries_name_title_and_description(self):
        """身份段必须**逐字**包含岗位的名字 / 头衔 / 简介。"""
        for emp in _pack().employees:
            text = _identity(emp)
            assert emp.name in text, f"{emp.id} 的身份段里没有自己的名字"
            if emp.title:
                assert emp.title in text, f"{emp.id} 的身份段里没有自己的头衔"
            if emp.description:
                assert emp.description in text, f"{emp.id} 的身份段里没有自己的简介"

    def test_identity_lists_every_duty_verbatim(self):
        """能力必须**逐条**进身份段, 不能只写一句"我什么都能干"。"""
        for emp in _pack().employees:
            text = _identity(emp)
            for duty in emp.duties:
                assert duty in text, f"{emp.id} 漏掉了职责项: {duty!r}"

    def test_identity_never_claims_generic_persona(self):
        """⭐ 反向断言: 事故原句不得出现在任何岗位的身份段里。"""
        for emp in _pack().employees:
            text = _identity(emp)
            for banned in BANNED_GENERIC_IDENTITIES:
                assert banned not in text, (
                    f"{emp.id} 的身份段仍带通用人设: {banned}"
                )


# ============================================================
# I4 —— 不同岗位的身份必须可区分
# ============================================================


class TestIdentitiesAreVisiblyDifferent:
    def test_two_employees_never_render_the_same_identity(self):
        """⭐ 核心回归: 不同岗位的身份段不得雷同。

        事故形态是"人人都是同一个知识助手"。这条把"不同岗位的身份必须
        可区分"变成可断言的不变量: 取任意两位岗位, 身份文本不能相同。
        """
        rendered = {emp.id: _identity(emp) for emp in _pack().employees}
        assert len(set(rendered.values())) == len(rendered), (
            f"有岗位的身份段重复了: {rendered}"
        )

    def test_identity_mentions_the_own_name(self):
        """身份段必须能认出自己是谁（没有名字的身份段 = 通用人设）。"""
        for emp in _pack().employees:
            assert emp.name in _identity(emp), f"{emp.id} 的身份段认不出自己"


# ============================================================
# I5 —— 主管身份
# ============================================================


class TestChiefIdentity:
    def test_chief_takes_the_pack_persona(self):
        """主管（employee=None）取**包级人设**。"""
        pack = _pack()
        text = _identity(None)
        assert pack.persona.strip(), "包的人设不能为空"
        assert pack.persona.strip() in text, "主管身份段没有带包级人设"

    def test_chief_does_not_claim_to_be_a_roster_employee(self):
        """主管不该自称成名册里的某个岗位。"""
        text = _identity(None)
        for emp in _pack().employees:
            assert f"你现在是 **{emp.name}**" not in text, (
                f"主管身份段自称成了岗位 {emp.id}"
            )
