"""
================================================================
守卫: **包自带写工具**（EXTERNAL 档）＝ 审批链的载体（切片 3）
================================================================
为什么要有这条守卫
------------------
  切片 2 · 2e 把四个**演示 MCP server**（hr/finance/sales/ops）删了之后，
  整个仓库**再没有任何 EXTERNAL 档工具** ⇒
    · 「动作真的停在风险闸上」**没有对象**（浏览器级审批回归造不出夹具）；
    · 决策 36「批准后重入当前步骤」只能在**打桩**层面被证明 ——
      打桩证明的是「代码会调那个函数」，不是「一个 EXTERNAL 动作会等人批」。

  ⇒ 切片 3 补一个**包自带**的写工具（IT 工单，EXTERNAL 档）当载体，
    本守卫钉住它的**承重性质**：
    1. **风险档是 EXTERNAL**（字面量，不引用任何常量）⇒ 每条动作必审批；
    2. **风险档只有一份**（决策 27）：包声明的那份 == 传输配置里 ActionBus 读的那份；
    3. **随包携带**（脚本在包根内）⇒ 换垂类不用改产品代码；
    4. **绑给岗位**：IT 服务台有、HR 助理没有（用户故事 28）；
    5. **效果层证据**：工单真的被写下来（审批回归据此断言「批前没有、批后有」）；
    6. **不污染源码树**：状态文件落 env 指定的隔离目录 / 临时目录，
       **绝不**写进包目录（那是版本控制的资产）。

⚠️ 阈值一律用**字面量**
  守卫的判据不许引用被测代码里的常量（否则常量一改，守卫就空转）。
  「常量另有独立断言」—— 见 `test_harness_budget_guard.py` 的同款纪律。
================================================================
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402


def _it_pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _ticketing_decl():
    pack = _it_pack()
    decls = [s for s in pack.mcp_servers if s.id == "it_ticketing"]
    assert decls, (
        "IT 包没有声明 it_ticketing server —— 审批链就没有 EXTERNAL 档载体"
        f"（当前声明了: {[s.id for s in pack.mcp_servers]}）"
    )
    return decls[0]


def _load_ticketing_script():
    """导入包自带脚本（**不起子进程**，只导入检查）。"""
    from app.packs.toolbinding import server_config

    decl = _ticketing_decl()
    config = server_config(_it_pack(), decl)
    script = Path(config["args"][0])
    spec = importlib.util.spec_from_file_location("it_ticketing_pack_script", script)
    assert spec and spec.loader, script
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, script


# ============================================================
# 1. 声明层：风险档
# ============================================================


class TestTicketingRiskDeclaration:
    def test_pack_declares_the_write_server(self) -> None:
        """包清单里必须有这个 server（否则下面所有断言都无从谈起）。"""
        ids = [s.id for s in _it_pack().mcp_servers]
        assert "it_ticketing" in ids, ids

    def test_declared_risk_is_external(self) -> None:
        """⭐ EXTERNAL 档 —— 每条动作必审批（否则「审批链」没有载体）。"""
        assert _ticketing_decl().risk == "EXTERNAL", _ticketing_decl()

    def test_transport_config_carries_the_same_risk(self) -> None:
        """⭐ 决策 27：**风险档只有一份**。

        包声明的那份必须与传输配置里 ActionBus 真正读的那份（`config["risk"]`）
        **逐字相同** —— 两处各存一份会漂（实测过：binding 标 EXTERNAL 而
        config 仍是 READ ⇒ 动作被静默放行）。
        """
        from app.packs.toolbinding import server_config

        decl = _ticketing_decl()
        config = server_config(_it_pack(), decl)
        assert config.get("risk") == "EXTERNAL", config.get("risk")

    def test_external_risk_requires_approval(self) -> None:
        """EXTERNAL 落在「需审批」那一档；READ 不落在（对照组 ⇒ 判据非空）。"""
        from app.actions.risk import requires_approval

        assert requires_approval("EXTERNAL") is True
        assert requires_approval("READ") is False

    def test_read_server_stays_read(self) -> None:
        """⭐ 只读 server 的档位**不许**被顺手改成 EXTERNAL（会平白制造审批）。"""
        decls = {s.id: s for s in _it_pack().mcp_servers}
        assert "it_forensics" in decls, list(decls)
        assert decls["it_forensics"].risk == "READ", decls["it_forensics"]


# ============================================================
# 2. 随包携带 + 岗位绑定
# ============================================================


class TestTicketingBinding:
    def test_script_ships_inside_the_pack(self) -> None:
        """脚本随包携带（决策 25）⇒ 包可以整体搬走。"""
        module, script = _load_ticketing_script()
        assert script.is_file(), script
        assert script.is_relative_to(Path(_it_pack().root)), script

    def test_script_defines_the_ticket_tools(self) -> None:
        """脚本真的定义了工具（不是空壳）。"""
        module, _script = _load_ticketing_script()
        assert hasattr(module, "submit_ticket"), "缺少 submit_ticket"
        assert hasattr(module, "list_tickets"), "缺少 list_tickets"

    def test_it_support_role_binds_the_write_tool(self) -> None:
        """IT 服务台绑了写工具。"""
        from app.packs.toolbinding import allowed_server_ids

        emp = next(e for e in _it_pack().employees if e.id == "it_support")
        assert "it_ticketing" in emp.tools, emp.tools
        assert "it_ticketing" in allowed_server_ids(_it_pack(), "it_support")

    def test_hr_role_has_no_write_tool(self) -> None:
        """⭐ 用户故事 28：没绑业务系统的岗位**接不了**这类操作。"""
        from app.packs.toolbinding import allowed_server_ids

        emp = next(e for e in _it_pack().employees if e.id == "hr_assistant")
        assert "it_ticketing" not in emp.tools, emp.tools
        assert "it_ticketing" not in allowed_server_ids(_it_pack(), "hr_assistant")

    def test_chief_sees_every_server(self) -> None:
        """主管 ⇒ 包内声明的**全部** server（含写工具）。"""
        from app.packs.toolbinding import allowed_server_ids

        assert "it_ticketing" in allowed_server_ids(_it_pack(), "")


# ============================================================
# 3. 效果层证据 + 不污染源码树
# ============================================================


class TestTicketState:
    def test_state_path_follows_the_env(self, tmp_path: Path, monkeypatch) -> None:
        """状态文件位置由**环境变量**决定（模型不可填，部署可注入）。"""
        module, _script = _load_ticketing_script()
        target = tmp_path / "tickets.json"
        monkeypatch.setenv("VRSTAFF_TICKET_STATE_FILE", str(target))
        assert module._state_path() == target

    def test_state_path_falls_back_to_temp_dir(self, monkeypatch) -> None:
        """没注入 ⇒ 落系统临时目录，**绝不**落包目录。"""
        import tempfile

        module, _script = _load_ticketing_script()
        monkeypatch.delenv("VRSTAFF_TICKET_STATE_FILE", raising=False)
        path = module._state_path()
        assert path.is_relative_to(Path(tempfile.gettempdir())), path
        assert not path.is_relative_to(Path(_it_pack().root)), path

    def test_submit_ticket_writes_a_ticket(self, tmp_path: Path, monkeypatch) -> None:
        """⭐ 效果层证据：提交后**真的**有一张工单（审批回归据此断言）。"""
        module, _script = _load_ticketing_script()
        state_file = tmp_path / "tickets.json"
        monkeypatch.setenv("VRSTAFF_TICKET_STATE_FILE", str(state_file))

        out = module.submit_ticket("支付网关 502", urgency="P1", detail="下单页报错")
        assert "TKT-" in out, out
        assert state_file.is_file(), "工单状态文件没落盘 ⇒ 效果层证据不存在"

        listing = module.list_tickets()
        assert "TKT-" in listing, listing
        assert "支付网关 502" in listing, listing

    def test_no_ticket_before_submission(self, tmp_path: Path, monkeypatch) -> None:
        """「批前没有工单」是审批回归的**另一半**断言。"""
        module, _script = _load_ticketing_script()
        monkeypatch.setenv("VRSTAFF_TICKET_STATE_FILE", str(tmp_path / "tickets.json"))
        assert module.list_tickets() == "(无工单)"

    def test_state_file_never_lands_in_the_pack(self, tmp_path: Path, monkeypatch) -> None:
        """⭐ 运行产物不许污染版本控制的资产（包目录）。"""
        module, _script = _load_ticketing_script()
        monkeypatch.delenv("VRSTAFF_TICKET_STATE_FILE", raising=False)
        pack_root = Path(_it_pack().root)
        before = {p.name for p in pack_root.rglob("*") if p.is_file()}
        module.submit_ticket("不该落在这里")
        after = {p.name for p in pack_root.rglob("*") if p.is_file()}
        assert after == before, f"包目录里多出/少了文件: {after ^ before}"


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "-v"]))
