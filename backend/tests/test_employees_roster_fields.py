"""
================================================================
模块名: test_employees_roster_fields.py
作用: 岗位**声明 → 名册视图**这一段的守卫（切片 1 改写：Python 岗位档案 → 领域包）
级别: L0 单元测试
================================================================
⭐ 这个文件存在的唯一理由, 是守住一个已经真实发生过的陷阱:

   旧实现用 `declared.get()` **逐键**从 EMPLOYEE 字面量取值,
   没有任何 schema 校验。给 EmployeeSpec 加了字段却忘了在那里读,
   那个字段就永远是默认值 —— **而且不报任何错**。profile 里明明写着值,
   API 却返回空串, 前端名册卡上显示"职责尚未在名册中声明"。

   与"全绿的测试不等于链路是通的"是同一族教训: 单测全绿而接缝是断的。

⭐⭐ 切片 1 的改写（2026-12-06 · 桶 C 分诊）
------------------------------
名册端点 `/api/employees` 已被**停用闸门**关掉（恒 503 + 迁移标记,
见 app/api/migration.py）⇒「注册表 → API 响应」那一段
**随被停用的功能一起下线** —— 切片 2 恢复名册时会随新实现重写。
（⭐ 切片 4 起停用闸门机制已彻底摘除 ⇒ 端点一律先走鉴权；
「闸门不许复活」由 `tests/test_migration_gate_retired_guard.py` 守。）

岗位声明的真相源也换了: 旧的 Python 岗位档案
（`app/domain/employees.py` + `employees_profiles/*`）整层删除 ⇒
现在只有**领域包**（`packs/<id>/pack.yaml` 的 `employees:` 段），
经两级派生落地:
    manifest(YAML) ──loader.load_pack──▶ Employee ──packs/employees──▶ EmployeeView
⇒ 本文件把「逐键读取不能漏」这条守卫**沿着这条链**重新钉一遍。

保留下来的是三段活着的守卫:
  ① 「声明 → Employee」逐键读取（loader 层）;
  ② 「Employee → EmployeeView」逐键派生（名册视图层）;
  ③ 「repo 层自己保证表存在」（纯数据层, 与端点无关）——
     这条守的是"全员 idle 既可能是算出来的, 也可能是崩出来的"。
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

#: 领域包的**最小合法**清单（测"只有某处坏了"时只改一处）。
_MINIMAL_MANIFEST: dict[str, Any] = {
    "id": "it_support",
    "name": "IT 运维助手",
    "welcome": {"title": "有 IT 问题，问我", "description": "系统知识 · 故障排查"},
    "safety": {
        "notices": [{"id": "disclaimer", "always": True, "text": "以上信息仅供参考。"}],
        "transfer": {"handoff_text": "正在为您转接 IT 服务台。"},
    },
}


def _write_pack(tmp_path: Path, manifest: dict, dirname: str = "it_support") -> Path:
    """在临时目录里造一个包（**不改任何产品文件**）。"""
    root = tmp_path / dirname
    root.mkdir(parents=True, exist_ok=True)
    (root / "pack.yaml").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return root


def _manifest_with_employee(**overrides: Any) -> dict:
    """一份带一个岗位的清单（岗位字段可被覆盖）。"""
    manifest = json.loads(json.dumps(_MINIMAL_MANIFEST))
    employee = {
        "id": "probe",
        "name": "探针",
        "title": "探针岗",
        "description": "专门用来验证字段有没有被读到",
        "duties": ["验证一", "验证二"],
        "instructions": "按包里的说明办。",
        "handoff_to": ["chief"],
    }
    employee.update(overrides)
    manifest["employees"] = [employee]
    return manifest


def _loaded_pack(tmp_path: Path, manifest: dict):
    """加载一个临时包，返回 (loader, models, pack)。"""
    from app.packs import loader, models

    result = loader.load_pack(_write_pack(tmp_path, manifest))
    assert isinstance(result, models.Pack), f"包加载失败: {result}"
    return loader, models, result


# =================================================================
# 一、声明 → Employee: 逐键读取不能漏
# =================================================================


class TestDeclaredFieldsReachTheEmployee:
    """⭐ 本文件的核心守卫（loader 层）。"""

    def test_every_declared_field_is_read_verbatim(self, tmp_path: Path):
        """声明什么, 就原样取到什么 —— 不截断、不改写、不丢。"""
        _, _, pack = _loaded_pack(tmp_path, _manifest_with_employee())
        emp = pack.employees[0]

        assert emp.id == "probe"
        assert emp.name == "探针"
        assert emp.title == "探针岗"
        assert emp.description == "专门用来验证字段有没有被读到"
        assert emp.duties == ("验证一", "验证二")
        assert emp.instructions == "按包里的说明办。"
        assert emp.handoff_to == ("chief",)

    def test_missing_keys_fall_back_to_empty_not_crash(self, tmp_path: Path):
        """未声明时是空值, 不是异常 —— 展示字段允许为空, 与风险档"缺省最严"相反。"""
        manifest = _manifest_with_employee()
        bare = {"id": "bare", "name": "裸岗位"}
        manifest["employees"] = [bare]

        _, _, pack = _loaded_pack(tmp_path, manifest)
        emp = pack.employees[0]

        assert emp.title == ""
        assert emp.description == ""
        assert emp.duties == ()
        assert emp.instructions == ""
        assert emp.handoff_to == ()

    def test_missing_employee_id_is_rejected_at_load_time(self, tmp_path: Path):
        """⭐ 缺 id 必须在**加载期**报错, 不能靠运行期兜底。

        ⚠️ 缺 id 的岗位在名册里会变成一个空键 ⇒ 派单/办公室两处都认不出它,
        而**全程不报错** —— 这类静默降级必须在加载期拦下。
        """
        from app.packs import models

        manifest = _manifest_with_employee()
        manifest["employees"] = [{"name": "没 id 的岗位"}]

        from app.packs import loader

        result = loader.load_pack(_write_pack(tmp_path, manifest))
        assert isinstance(result, models.PackErrors), "缺 id 的岗位竟然加载成功了"
        assert any("employees" in e.field for e in result.field_errors), (
            f"报错没落到岗位字段上: {[e.field for e in result.field_errors]}"
        )


# =================================================================
# 二、Employee → EmployeeView: 逐键派生不能漏
# =================================================================


class TestEmployeeViewDerivation:
    """名册视图层：视图的每个字段都必须**从包里拿到**。"""

    def _view(self, monkeypatch, **overrides: Any):
        """用一份合成包驱动名册派生，返回 EmployeeView。"""
        from app.packs import employees as employees_mod
        from app.packs import models

        emp = models.Employee(
            id=overrides.get("id", "probe"),
            name=overrides.get("name", "探针"),
            title=overrides.get("title", "探针岗"),
            description=overrides.get("description", "职责说明"),
            duties=tuple(overrides.get("duties", ("验证一",))),
            instructions=overrides.get("instructions", "按包里的说明办。"),
            handoff_to=tuple(overrides.get("handoff_to", ("chief",))),
        )
        pack = models.Pack(id="it_support", name="IT 运维助手", employees=(emp,))
        monkeypatch.setattr(employees_mod, "get_active_pack", lambda: pack)
        return employees_mod.load_employees()["probe"]

    def test_view_carries_every_declared_field(self, monkeypatch):
        """⭐ 派生层不许漏字段（漏了 ⇒ 名册卡上显示空，且**不报错**）。"""
        view = self._view(monkeypatch)

        assert view.employee_id == "probe"
        assert view.display_name == "探针"
        assert view.title == "探针岗"
        assert view.description == "职责说明"
        assert view.duties == ("验证一",)
        assert view.handoff_targets == ("chief",)

    def test_view_never_invents_an_avatar(self, monkeypatch):
        """⭐ 缺省必须是 employee_id, 不能"聪明地"回落到别的东西。

        理由: 前端把手绘头像按键映射到 SVG。若这里填了别的值,
        前端就分不清"这个岗位**被声明**用这张头像"与"前端自己猜的",
        万一岗位 id 改名, 旧头像会静默套到别人身上。
        """
        view = self._view(monkeypatch)
        assert view.avatar == "probe", f"头像键不是 employee_id: {view.avatar!r}"

    def test_view_never_invents_a_title(self, monkeypatch):
        """⚠️ title 缺省必须是空串 —— 不能回落成 display_name。

        理由同上: 回落 = 编造"这个岗位的头衔"⇒ 名册卡上会出现一个
        并未声明的头衔, 而用户会当成事实。
        """
        view = self._view(monkeypatch, title="")
        assert view.title == "", f"title 缺省回落成了 {view.title!r}"

    def test_view_keeps_retired_fields_empty(self, monkeypatch):
        """旧编排的「员工图节点」与「确定性意图」**已退役** ⇒ 恒为空串。

        字段保留只为不破坏名册接口的**载荷形状**（前端按固定字段读）,
        但**不许再被填上值** —— 填回去说明旧编排的幽灵概念复活了。
        """
        view = self._view(monkeypatch)
        assert view.node == "", f"node 不是空串: {view.node!r}"
        assert view.intent == "", f"intent 不是空串: {view.intent!r}"

    def test_missing_name_falls_back_to_the_id(self, monkeypatch):
        """岗位没写名字时用 id 顶上（**有名字可显示**，不是空串）。

        ⚠️ 与 title/avatar 的纪律不同: 名字是"这个岗位是谁"的**唯一**标识,
           空串会让名册卡上出现一个没有标题的行。
        """
        view = self._view(monkeypatch, name="")
        assert view.display_name == "probe"


# =================================================================
# 三、全新库: 读任务的函数必须自己保证表存在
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
# ⚠️ 切片 1: 这条守卫**直接打数据层**(repo.employee_task_stats),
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


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("title", "探针岗"),
        ("description", "专门用来验证字段有没有被读到"),
    ],
)
def test_declared_text_fields_are_not_truncated(
    tmp_path: Path, field: str, expected: str
):
    """长文本字段不许被截断（截断了名册卡上就是半句话, 且不报错）。"""
    _, _, pack = _loaded_pack(tmp_path, _manifest_with_employee(**{field: expected}))
    assert getattr(pack.employees[0], field) == expected
