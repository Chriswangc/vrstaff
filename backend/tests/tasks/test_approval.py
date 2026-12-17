"""
================================================================
测试: 审批实体 + 自审批拦截 + 审批后闭环
================================================================
Slice 6 of the "企业智能员工" refactor。

计划 §2.2 的核心不变量: **不可逆动作必须有人真的批过**。它的成败只取决于
两件事: 能不能拦住"自己批自己", 以及批完之后动作**真的能执行**。

为什么自审批是最容易被绕过的一条:
  审批动作本身也要过权限检查, 而那道人就是发起人。单租户演示场景里没有
  "第二个人"这个天然屏障 —— 员工用发起人的 token 调 approve 接口, 界面上
  显示已批准, 审计里也写着 approved_by=u1, 但从没有人看过一眼。更糟的是
  它**看起来完全正常**: 状态对、事件对、审计齐全。

为什么"批完还要再触发一次才执行"这件事本身就是个坑:
  第一次调用落在 PENDING_APPROVAL 并记了幂等键。审批通过后再调一次, 走的是
  **重放分支**。若重放分支只是"返回存储结果", 这个动作就永远停在待审批 ——
  审批闭环是死的, 而表里每一步都"正常"。所以重放分支必须先看一眼审批状态。

本文件守的不变量:
  A1  自审批抛 SelfApprovalError, 且审批仍是 pending(不消耗额度)
  A2  连"自己拒自己"也拦, 否则可先拒掉再换马甲批
  A3  非自审批可正常批准/拒绝, 记录决定人与时间
  A4  重复决定幂等; 已定的**不能改判**(先批后撤能掩护二次执行)
  A5  过期审批不能批准
  A6  审批单由总线自动创建 —— 批准前不执行, 批准后同一动作能真正执行
================================================================
"""

import os
import sys
from datetime import UTC, datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _repo(tmp_db_path):
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo


def _stub_gate(action_id, args):
    """领域校验闸替身：本文件只验审批闭环，不验领域规则。"""
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=str(action_id))


def _bus(executor):
    from app.agent.actions.bus import ActionBus

    return ActionBus(executor=executor, gate=_stub_gate)


def _pending_approval(tmp_db_path, *, requested_by="u1", created_by="u1"):
    """造一个"高风险动作已停在审批闸"的场景, 返回 (repo, task_id, action_id)。

    requested_by / created_by 可自定义 —— 自审批双口径测试要用同一个人的
    username 与 user_id 两种口径分别落库复现 (2026-10-27 走查实测缺陷)。
    """
    from app.agent.actions.bus import ActionBus, ActionRequest

    repo = _repo(tmp_db_path)
    tid = repo.create_task(
        title="报销差旅",
        employee_id="hr_assistant",
        source="manual",
        created_by=created_by,
    )
    bus = _bus(lambda t, a: "TKT-1")
    out = bus.invoke(
        ActionRequest(
            task_id=tid,
            tool_name="create_ticket",
            args={"amount": 100},
            server_id="ext_hr",
            declared_risk="DESTRUCTIVE",
            action_id="stub_action",
            requested_by=requested_by,
            task_status="EXECUTING",
        )
    )
    assert out.needs_approval is True
    return repo, tid, out.action_id


# ============================================================
# A1 / A2 —— 自审批拦截
# ============================================================


class TestSelfApprovalIsBlocked:
    def _pending(self, tmp_db_path, *, requested_by="u1", created_by="u1"):
        return _pending_approval(tmp_db_path, requested_by=requested_by, created_by=created_by)

    def test_self_approval_raises(self, tmp_db_path):
        from app.agent.tasks.approval import SelfApprovalError

        repo, _tid, aid = self._pending(tmp_db_path)
        approval = repo.find_pending_approval_by_action(aid)
        assert approval is not None, "总线没有自动创建审批单 —— 审批中心里看不到这个动作"

        with pytest.raises(SelfApprovalError, match="自审批"):
            repo.decide_approval(approval["id"], decided_by="u1", approve=True)

    def test_self_approval_does_not_consume_the_approval(self, tmp_db_path):
        """A1: 拒绝**不消耗**审批 —— 状态仍是 pending, 别人仍可批。

        若自审批把状态改成 rejected, 攻击者就能把一个本该被真人批准的动作
        永久卡死 —— 那是拒绝服务, 不只是"没拦住"。
        """
        from app.agent.tasks.approval import SelfApprovalError

        repo, _tid, aid = self._pending(tmp_db_path)
        approval_id = repo.find_pending_approval_by_action(aid)["id"]

        with pytest.raises(SelfApprovalError):
            repo.decide_approval(approval_id, decided_by="u1", approve=True)

        row = repo.get_approval(approval_id)
        assert row["status"] == "pending", "自审批竟然改动了审批状态"
        assert row["decided_by"] is None

        repo.decide_approval(approval_id, decided_by="boss", approve=True)
        assert repo.get_approval(approval_id)["status"] == "approved"

    def test_self_rejection_also_blocked(self, tmp_db_path):
        """A2: 连"自己拒自己"也拦, 否则可以先拒掉再换个马甲批。"""
        from app.agent.tasks.approval import SelfApprovalError

        repo, _tid, aid = self._pending(tmp_db_path)
        approval_id = repo.find_pending_approval_by_action(aid)["id"]

        with pytest.raises(SelfApprovalError):
            repo.decide_approval(approval_id, decided_by="u1", approve=False)
        assert repo.get_approval(approval_id)["status"] == "pending"


class TestSelfApprovalDualIdentity:
    """A7: 自审批判定必须覆盖**同一身份的两种口径** (username / user_id)。

    2026-10-27 浏览器走查实测缺陷: API 层只传 user.id ('user_admin_seed'),
    而库里存量 requested_by 落的是 username ('admin') —— 字符串不等,
    同一个人自己批自己一路绿灯 (成功 toast + 审批单被消费)。
    修法: API 层把 (user.id, user.username) 一起传进来;
    用户名全局唯一, 命中任一口径都指向同一个人。
    """

    def test_username_requester_vs_userid_decider_is_blocked(self, tmp_db_path):
        """走查事故原形: requested_by='admin', 决策人 user.id='user_admin_seed'。"""
        from app.agent.tasks.approval import SelfApprovalError

        repo, _tid, aid = _pending_approval(tmp_db_path, requested_by="admin", created_by="admin")
        approval_id = repo.find_pending_approval_by_action(aid)["id"]
        with pytest.raises(SelfApprovalError):
            repo.decide_approval(
                approval_id,
                decided_by="user_admin_seed",
                approve=True,
                decider_aliases=("admin",),
            )
        assert repo.get_approval(approval_id)["status"] == "pending"

    def test_userid_requester_vs_username_decider_is_blocked(self, tmp_db_path):
        """反向口径: requested_by 落了 user_id, 决策人只报 username 也该拦。"""
        from app.agent.tasks.approval import SelfApprovalError

        repo, _tid, aid = _pending_approval(
            tmp_db_path, requested_by="user_admin_seed", created_by="user_admin_seed"
        )
        approval_id = repo.find_pending_approval_by_action(aid)["id"]
        with pytest.raises(SelfApprovalError):
            repo.decide_approval(
                approval_id,
                decided_by="admin",
                approve=True,
                decider_aliases=("admin", "user_admin_seed"),
            )
        assert repo.get_approval(approval_id)["status"] == "pending"

    def test_synthetic_actor_requester_is_not_blocked_by_aliases(self, tmp_db_path):
        """合成角色 (demo_seed) 不是任何真人的口径 —— 别人批它必须照常放行。"""
        repo, _tid, aid = _pending_approval(tmp_db_path, requested_by="demo_seed", created_by="demo_seed")
        approval_id = repo.find_pending_approval_by_action(aid)["id"]
        row = repo.decide_approval(
            approval_id,
            decided_by="user_admin_seed",
            approve=True,
            decider_aliases=("admin",),
        )
        assert row["status"] == "approved"

    def test_pure_function_alias_semantics(self):
        """纯函数层: aliases 命中即违规; 空 aliases 保持旧语义 (向后兼容)。"""
        from app.agent.tasks.approval import self_approval_denied

        # alias 命中
        assert self_approval_denied("admin", "user_admin_seed", decider_aliases=("admin",))
        # 主标识命中 (旧语义)
        assert self_approval_denied("u1", "u1")
        # 空 aliases 时不同串放行 (既有调用方零变化)
        assert self_approval_denied("admin", "user_admin_seed") is None
        # 合成角色 vs 真人口径 → 放行
        assert self_approval_denied("demo_seed", "user_admin_seed", decider_aliases=("admin",)) is None
        # 空串 alias 不参与比对
        assert self_approval_denied("demo_seed", "u1", decider_aliases=("",)) is None


# ============================================================
# A3 / A4 —— 正常决定与不可改判
# ============================================================


class TestApprovalDecision:
    def _approval(self, tmp_db_path):
        from app.agent.actions.bus import ActionBus, ActionRequest

        repo = _repo(tmp_db_path)
        tid = repo.create_task(
            title="t", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        out = _bus(lambda t, a: "x").invoke(
            ActionRequest(
                task_id=tid,
                tool_name="t",
                args={"a": 1},
                declared_risk="EXTERNAL",
                action_id="stub_action",
                requested_by="u1",
                task_status="EXECUTING",
            )
        )
        return repo, repo.find_pending_approval_by_action(out.action_id)

    def test_approve_records_who_and_when(self, tmp_db_path):
        repo, approval = self._approval(tmp_db_path)
        row = repo.decide_approval(approval["id"], decided_by="boss", approve=True, note="同意")
        assert row["status"] == "approved"
        assert row["decided_by"] == "boss"
        assert row["decision_note"] == "同意"
        assert row["decided_at"]

    def test_reject_is_recorded(self, tmp_db_path):
        repo, approval = self._approval(tmp_db_path)
        row = repo.decide_approval(
            approval["id"], decided_by="boss", approve=False, note="金额超标"
        )
        assert row["status"] == "rejected"
        assert row["decision_note"] == "金额超标"

    def test_second_decision_is_idempotent(self, tmp_db_path):
        repo, approval = self._approval(tmp_db_path)
        first = repo.decide_approval(approval["id"], decided_by="boss", approve=True)
        second = repo.decide_approval(approval["id"], decided_by="boss", approve=True)
        assert first["status"] == second["status"] == "approved"
        assert second["decided_by"] == "boss"

    def test_decided_cannot_be_flipped(self, tmp_db_path):
        """A4: 已批准的不能被改成已拒绝。

        "先批 → 动作执行 → 再翻成已拒绝"能配合幂等键给二次执行做掩护。
        """
        repo, approval = self._approval(tmp_db_path)
        repo.decide_approval(approval["id"], decided_by="boss", approve=True)
        row = repo.decide_approval(approval["id"], decided_by="boss", approve=False)
        assert row["status"] == "approved", "已批准的审批被改判成了 rejected"

    def test_unknown_approval_raises(self, tmp_db_path):
        repo = _repo(tmp_db_path)
        with pytest.raises(LookupError):
            repo.decide_approval(99999, decided_by="boss", approve=True)


# ============================================================
# A5 —— 过期
# ============================================================


class TestExpiredApproval:
    def test_expired_approval_cannot_be_approved(self, tmp_db_path):
        from app.agent.actions.bus import ActionBus, ActionRequest

        repo = _repo(tmp_db_path)
        tid = repo.create_task(
            title="t", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        out = _bus(lambda t, a: "x").invoke(
            ActionRequest(
                task_id=tid,
                tool_name="t",
                args={"a": 2},
                declared_risk="EXTERNAL",
                action_id="stub_action",
                requested_by="u1",
                task_status="EXECUTING",
            )
        )
        approval_id = repo.find_pending_approval_by_action(out.action_id)["id"]
        past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        repo.set_approval_expiry(approval_id, past)

        row = repo.decide_approval(approval_id, decided_by="boss", approve=True)
        assert row["status"] == "expired", "过期审批竟然被批准了 —— 等了 72 小时的请求会突然生效"

    def test_pending_list_excludes_decided(self, tmp_db_path):
        from app.agent.actions.bus import ActionBus, ActionRequest

        repo = _repo(tmp_db_path)
        ids = []
        for i in range(2):
            tid = repo.create_task(
                title=f"t{i}", employee_id="hr_assistant", source="manual", created_by="u1"
            )
            out = _bus(lambda t, a: "x").invoke(
                ActionRequest(
                    task_id=tid,
                    tool_name="t",
                    args={"a": i},
                    declared_risk="EXTERNAL",
                    action_id="stub_action",
                    requested_by="u1",
                    task_status="EXECUTING",
                )
            )
            ids.append(repo.find_pending_approval_by_action(out.action_id)["id"])

        assert len(repo.list_approvals(status="pending")) == 2
        repo.decide_approval(ids[0], decided_by="boss", approve=True)

        pending = {a["id"] for a in repo.list_approvals(status="pending")}
        assert ids[0] not in pending
        assert ids[1] in pending


# ============================================================
# A6 —— 闭环: 批了之后同一个动作真能执行
# ============================================================


class TestApprovedActionCanExecute:
    def test_bus_executes_after_approval(self, tmp_db_path):
        """批准前不执行; 批准后**同一个动作**(同幂等键)真正执行。

        这条守的是审批闭环本身。重放分支若只是返回存储结果, 动作会永远停在
        PENDING_APPROVAL —— 表里每一步都"正常", 而任务永远完不成。
        """
        from app.agent.actions.bus import ActionBus, ActionRequest

        repo = _repo(tmp_db_path)
        tid = repo.create_task(
            title="报销差旅", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        seen: list = []
        bus = _bus(lambda t, a: (seen.append(t), "TKT-1")[1])

        def _req(approved_by=None):
            return ActionRequest(
                task_id=tid,
                tool_name="create_ticket",
                args={"amount": 100},
                server_id="ext_hr",
                declared_risk="DESTRUCTIVE",
                action_id="stub_action",
                requested_by="u1",
                task_status="EXECUTING",
                approved_by=approved_by,
            )

        first = bus.invoke(_req())
        assert first.needs_approval is True
        assert seen == [], "未审批的动作竟然执行了"

        approval_id = repo.find_pending_approval_by_action(first.action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)

        # 关键: 同一幂等键再来一次 —— 走重放分支, 但必须读出审批已通过并执行
        second = bus.invoke(_req())
        assert second.executed is True, (
            f"批准后仍未执行: status={second.status} reason={second.reason}"
        )
        assert seen == ["create_ticket"]
        assert repo.get_action(first.action_id)["status"] == "EXECUTED"

    def test_rejected_action_never_executes(self, tmp_db_path):
        from app.agent.actions.bus import ActionBus, ActionRequest

        repo = _repo(tmp_db_path)
        tid = repo.create_task(
            title="t", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        seen: list = []
        bus = _bus(lambda t, a: (seen.append(t), "x")[1])
        req = ActionRequest(
            task_id=tid,
            tool_name="t",
            args={"a": 1},
            declared_risk="DESTRUCTIVE",
            action_id="stub_action",
            requested_by="u1",
            task_status="EXECUTING",
        )

        first = bus.invoke(req)
        approval_id = repo.find_pending_approval_by_action(first.action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=False, note="超标")

        second = bus.invoke(req)
        assert second.executed is False
        assert seen == []
        assert repo.get_action(first.action_id)["status"] == "REJECTED"
