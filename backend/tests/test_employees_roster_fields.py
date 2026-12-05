"""
================================================================
模块名: test_employees_roster_fields.py
作用: 员工**声明 → 注册表**这一段的守卫（切片 1 摘掉了 API 段）
级别: L0 单元测试
对应计划: 前端重构 P2 (GET /api/employees 扩展)
================================================================

⭐ 这个文件存在的唯一理由, 是守住一个已经真实发生过的陷阱:

   `_spec_from_declared` 用 `declared.get()` **逐键**从 EMPLOYEE 字面量取值,
   没有任何 schema 校验。给 EmployeeSpec 加了字段却忘了在那里读,
   那个字段就永远是默认值 —— **而且不报任何错**。profile 里明明写着值,
   API 却返回空串, 前端名册卡上显示"职责尚未在名册中声明"。

   与"全绿的测试不等于链路是通的"是同一族教训: 单测全绿而接缝是断的。

⭐⭐ 切片 1 的改写（2026-12-06）
------------------------------
名册端点 `/api/employees` 已被**停用闸门**关掉（恒 503 + 迁移标记,
见 app/api/migration.py）⇒ 本文件里"注册表 → API 响应"那一段
（`TestRosterResponse` / `TestDerivedBusy` / 全新库 HTTP 用例）
**随被停用的功能一起下线** —— 切片 2 恢复名册时会随新实现重写。

**保留下来的是两段活着的守卫**：
  ① 「声明 → EmployeeSpec」逐键读取（纯注册表层, 与端点无关）;
  ② 「repo 层自己保证表存在」（纯数据层, 与端点无关）——
     这条守的是"全员 idle 既可能是算出来的, 也可能是崩出来的"。

⚠️ 为什么不是整文件删掉: 本文件**混着两类断言**（纯函数守卫 + HTTP 形状守卫）,
   按文件删会误伤 —— 仓库纪律是「按**用例**粒度删, 不是按文件删」。
"""

from __future__ import annotations

import pytest
from app.domain.employees import (
    EmployeeRegistryError,
    EmployeeSpec,
    _spec_from_declared,
    build_registry,
    load_employees,
)

# 六个已注册员工 (与 app/domain/employees_profiles/ + profiles/it_support.py 对齐)
# ⚠️ 2026-10-22 修正: 这里原来只有 5 位, 漏掉 researcher —— 而后端注册表
#   早就是 6 位 (权威断言见 tests/domain/test_employee_roster.py::
#   TestRegistryHasAllEmployees::test_all_registered)。
#   那不是"少写一个"的无害遗漏: 这份名单是**这些断言的覆盖范围**,
#   漏掉 researcher 就等于 researcher 的 avatar/description 从来没被检查过。
#   症状是"守卫绿着, 但有一个员工没人在管"。
KNOWN_EMPLOYEE_IDS = (
    "it_support",
    "hr_assistant",
    "finance",
    "sales",
    "ops",
    "researcher",
    # 2026-10-26: 虚拟前台(入口分流型第 7 岗位), 主管编排升级
    "front_desk",
)


# =================================================================
# 一、声明 → EmployeeSpec: 逐键读取不能漏
# =================================================================


class TestSpecFieldsSurviveDeclaration:
    """⭐ 本文件的核心守卫。"""

    def test_every_registered_employee_has_avatar(self):
        specs = load_employees()
        missing = [eid for eid in KNOWN_EMPLOYEE_IDS if not specs[eid].avatar]
        assert not missing, f"这些员工没声明 avatar: {missing}"

    def test_every_registered_employee_has_description(self):
        specs = load_employees()
        missing = [eid for eid in KNOWN_EMPLOYEE_IDS if not specs[eid].description]
        assert not missing, f"这些员工没声明 description: {missing}"

    def test_declared_value_reaches_spec_verbatim(self):
        """声明什么, 就原样取到什么 —— 不截断、不改写、不丢。"""
        declared = {
            "employee_id": "probe",
            "display_name": "探针",
            "title": "探针岗",
            "node": "probe_employee",
            "avatar": "probe",
            "description": "专门用来验证字段有没有被读到",
        }
        spec = _spec_from_declared(declared, "probe")
        assert spec.avatar == "probe"
        assert spec.description == "专门用来验证字段有没有被读到"

    def test_missing_keys_fall_back_to_empty_not_crash(self):
        """未声明时是空串, 不是异常 —— 展示字段允许为空, 与风险档"缺省最严"相反。"""
        spec = _spec_from_declared({"employee_id": "bare", "node": "bare_employee"}, "bare")
        assert spec.avatar == ""
        assert spec.description == ""

    def test_spec_defaults_do_not_invent_avatar(self):
        """⭐ 缺省必须是空串, 不能"聪明地"回落到 employee_id。

        理由: 后端不知道前端有哪些手绘头像。若这里默认填 employee_id,
        前端就分不清"这个员工**被声明**用这张头像"与"前端自己猜的",
        万一 employee_id 改名, 旧头像会静默套到别人身上。
        """
        spec = EmployeeSpec(employee_id="x", display_name="X", node="x_employee")
        assert spec.avatar == ""
        assert spec.description == ""

    def test_registry_keeps_new_fields(self):
        """build_registry 之后字段仍在 —— 它不是只做校验就丢对象的。"""
        spec = _spec_from_declared(
            {
                "employee_id": "x",
                "display_name": "X",
                "node": "x_employee",
                "avatar": "x",
                "description": "描述",
                # ⭐ intent 是**必填**字段(员工路径不跑 intent 的 LLM),
                #   少它 build_registry 会在加载期就拒 —— 那正是要守的行为。
                "intent": "business",
            },
            "x",
        )
        registry = build_registry([spec])
        assert registry["x"].avatar == "x"
        assert registry["x"].description == "描述"
        assert registry["x"].intent == "business"

    def test_missing_intent_is_rejected_at_load_time(self):
        """⭐ 缺 intent 必须在**加载期**报错, 不能靠运行期兜底。

        症状方向: 员工路径不跑 intent 的 LLM, 缺 intent → safety 层按
        "general" 把转人工交给通用客服 → 用户"转了还是找不到人",
        而**全程不报错**。这类静默降级必须在加载期拦下。
        """
        # ⚠️ EmployeeRegistryError 必须在**模块级**导入: conftest 每个测试
        #   前后都会清掉 sys.modules 里的 app.*, 于是函数内 import 拿到的是
        #   **另一个模块实例**里的类 —— 与 build_registry 抛的那个不是同一个
        #   类对象 → pytest.raises 接不住, 异常直接穿透, 报成"用例失败"
        #   而不是"断言不成立"。症状极具误导性。
        spec = _spec_from_declared(
            {"employee_id": "x", "display_name": "X", "node": "x_employee"},
            "x",
        )
        with pytest.raises(EmployeeRegistryError, match="intent"):
            build_registry([spec])


# =================================================================
# 二、全新库: 读任务的函数必须自己保证表存在
# =================================================================
#
# ⭐ 名册在**全新库**上必须自己保证任务表存在, 而不是靠"第一次建任务"顺带建好。
#
# 事故 (2026-10-20 浏览器级回归第 6 轮实测): 名册端点 `/api/employees`
# 是**读**接口, 它不建任何东西; 而任务表要等"第一次建任务"才被
# `ensure_schema()` 建出来。于是全新库上:
#
#     employee_task_stats() → OperationalError: no such table: tasks
#     → 调用方 except → 静默降级成"全员 idle"
#
# 后果: ①每次名册轮询刷一条 warning(实测一次 E2E 刷了 **78** 条);
#      ②"全员 idle"既可能是**算出来的**也可能是**崩出来的**, 界面上
#      完全一样 —— 又一次"降级把故障伪装成正常"。
#
# ⚠️ 切片 1: 这条守卫改成**直接打数据层**(repo.employee_task_stats),
#    不再经过已被停用的名册端点 —— 语义("表必须自建")一条没少。


class TestFreshDatabaseRoster:
    """⭐ 读任务的函数必须自己保证表存在 —— 调用方不该被要求先建表。"""

    def test_employee_task_stats_creates_its_own_schema(self, tmp_db_path):
        """repo 层直接调用也必须自建表 —— 调用方不该被要求先建表。

        先例: `queue.py` 的巡检入口带同一句注释
        ("独立可调用: 巡检常被调度器直接调, 不该要求调用方先建表")。
        """
        from app.tasks import repo

        out = repo.employee_task_stats()
        assert out == {}, f"空库应返回空统计, 实际 {out}"
