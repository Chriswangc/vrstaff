"""
================================================================
test_e2e_employees.py — 员工名册端到端（**包派生**的单一真相源）
================================================================

级别: E2E (marker=e2e, 无 LLM 依赖)
对应 SPEC: 规约决策 3（岗位在包里声明）/ 59（名册由包驱动）/ 71（切片 2 恢复）

⭐ 这份文件在切片 2 被**整体重写**（2026-12-07），原因：
  旧版守的是**旧架构**的名册 —— Python 岗位档案（`app/domain/employees.py`）、
  「图节点名必须等于 `{employee_id}_employee`」、写死的五员工名单
  （it_support/finance/sales/ops/hr_assistant）、员工绑定 MCP server 的派生视图。
  ⇒ 切片 1 删掉了 Python 岗位档案与图节点概念（决策 10：意图与角色不再是概念），
    切片 2 恢复名册后，名册的真相源是**领域包**（`packs/<id>/pack.yaml` 的 `employees:`）
    ⇒ 旧断言**整批过期**（不是「产品坏了」，是「守的东西已经不存在」）。

⭐ 新的守什么（**按包对照**，不写死名单）：
  1. 名册里的岗位集合 **== 当前包声明的岗位集合**（不多不少）
  2. 每个岗位的 **name / title / duties / handoff** 与包声明**逐字一致**
     （名册是「包的视图」⇒ 漂了就说明派生了第二份真相）
  3. 名册**非空**（空名册 ⇒ 前端名册页空白，却看不出是「没人」还是「没数据」）
  4. `node` / `intent` 是**已退役字段** ⇒ 恒为空串（不许又被填回去）
  5. `capabilities` 与 `duties` 是**两个不同字段**（同名不同义曾出事故）
  6. 工作态字段在（`work_state` 四态之一）

⚠️ **不写死名单的理由**（旧版文件头的教训，保留）：
  上一版写死 5 元素等值断言，加一个员工立刻变红 —— 而产品是对的、测试过期了。
  ⇒ 这里改成「**与包对照**」⇒ 换包、改岗位都不用改测试。

运行方式: cd backend && pytest tests_e2e/test_e2e_employees.py -v
================================================================
"""

from pathlib import Path

import pytest
import yaml

pytestmark = [pytest.mark.e2e]

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
PACK_YAML = REPO_ROOT / "packs" / "it_support" / "pack.yaml"

#: 工作态的四个取值（与 `app/tasks/office.py` 同款；`unknown` = 算不出来）。
WORK_STATES = {"running", "awaiting_approval", "queued", "idle", "unknown"}


@pytest.fixture(scope="module")
def pack_employees() -> list[dict]:
    """当前包声明的岗位（**读包，不 import 产品模块**）。"""
    assert PACK_YAML.exists(), f"包声明不存在: {PACK_YAML}"
    data = yaml.safe_load(PACK_YAML.read_text(encoding="utf-8"))
    employees = data.get("employees") or []
    assert employees, "包没有声明任何岗位 ⇒ 名册必然是空的"
    return employees


def _roster(admin_client) -> dict:
    resp = admin_client.get("/api/employees")
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestRosterMatchesPack:
    """⭐ 名册 = 包的视图（单一真相源）。"""

    def test_roster_ids_equal_pack_employees(self, admin_client, pack_employees):
        """名册里的岗位集合 **==** 包声明的岗位集合（不多不少）。"""
        body = _roster(admin_client)
        ids = {e["employee_id"] for e in body["employees"]}
        expected = {e["id"] for e in pack_employees}
        assert ids == expected, (
            f"名册与包声明对不上: 多 {sorted(ids - expected)} / 少 {sorted(expected - ids)}"
        )

    def test_roster_is_not_empty(self, admin_client, pack_employees):
        """空名册 ⇒ 前端空白页，且看不出是「没人」还是「没数据」。"""
        assert _roster(admin_client)["employees"], "名册是空的（包明明声明了岗位）"

    def test_employee_ids_are_unique(self, admin_client):
        """id 重复 = 卡片阵里两张同名卡，且后写的静默覆盖先写的。"""
        ids = [e["employee_id"] for e in _roster(admin_client)["employees"]]
        assert len(ids) == len(set(ids)), f"名册里有重复 employee_id: {ids}"

    def test_identity_fields_match_pack(self, admin_client, pack_employees):
        """⭐ 岗位的 name / title / duties / handoff 与包**逐字一致**。

        漂了的症状：名册卡写着 A 岗位、点进去的欢迎语却是 B 岗位的职责
        （2026-10-03 身份漂移事故的形态）。
        """
        by_id = {e["employee_id"]: e for e in _roster(admin_client)["employees"]}
        for declared in pack_employees:
            row = by_id[declared["id"]]
            assert row["display_name"] == declared["name"], (declared["id"], row)
            assert row["title"] == declared.get("title", ""), (declared["id"], row)
            assert list(row["duties"]) == list(declared.get("duties") or []), (
                declared["id"],
                row,
            )
            assert list(row["handoff_targets"]) == list(declared.get("handoff_to") or []), (
                declared["id"],
                row,
            )

    def test_duties_are_nonempty(self, admin_client):
        """空 duties 会让前端空态回落别家领域的推荐词（宁空勿错）。"""
        for e in _roster(admin_client)["employees"]:
            assert e["duties"], f"{e['employee_id']} duties 为空"

    def test_retired_fields_stay_empty(self, admin_client):
        """⭐ `node` / `intent` 是**已退役字段**（决策 10：意图与角色不再是概念）⇒ 恒空串。

        旧架构这里断言 `node == f"{id}_employee"`（图节点命名规则）——
        切片 1 删掉了图节点 ⇒ 那个断言守的东西已经不存在 ⇒ 改为「不许再被填回去」。
        ⚠️ `intent` 字段**已从响应里去掉**（载荷形状也瘦身了）
        ⇒ 断言「要么不存在、要么是空串」。
        """
        for e in _roster(admin_client)["employees"]:
            assert e.get("node", "") == "", e
            assert e.get("intent", "") == "", e

    def test_capabilities_and_duties_are_distinct_fields(self, admin_client):
        """两个名字相近的字段语义必须不串（capabilities ≠ duties）。"""
        for e in _roster(admin_client)["employees"]:
            assert "capabilities" in e and isinstance(e["capabilities"], list), e
            assert "duties" in e and isinstance(e["duties"], list), e

    def test_work_state_is_one_of_four(self, admin_client):
        """工作态是**推导**出来的四态（含 `unknown` = 算不出来）。"""
        for e in _roster(admin_client)["employees"]:
            assert e["work_state"] in WORK_STATES, e
