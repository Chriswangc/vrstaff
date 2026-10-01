"""
================================================================
测试: 组织级事实记忆（Q13）
================================================================
P1 第一块。计划 §2.6 的要求:

  - 只沉淀 SOP/制度类事实（"住宿超标走特批"）, **不沉淀个人画像**
  - 写入走动作总线, risk 档为 WRITE（可逆, 自动放行 + 审计）
  - 来源**必须**是已完成的 DONE 任务, **不得从对话直接抽取**
  - 每条事实带 source_task_id, 可回溯与撤销

第三条是这块的核心。少了它, 就会把模型幻觉固化成"公司制度"——
而员工此后每次都会引用那条假制度, 且引用链上没有任何人能追溯它从哪来。
组织事实一旦被污染, 比个人画像出错危险得多: 一个人记错了影响自己,
一条"制度"记错了影响所有后来的人。

本文件守的不变量:
  M1  只有 DONE 任务能被抽取; 其余状态一律拒绝
  M2  没有 source_task_id 的事实不得写入（无法回溯 = 不可撤销）
  M3  个人画像类内容**拒绝**入库（姓名/生日/绩效/健康 等)
  M4  写入经 ActionBus, risk=WRITE → 自动放行但仍落审计
  M5  重复事实幂等（同 subject 覆盖, 不累积多条近似记忆）
  M6  事实可按 source_task_id 撤销（回溯的另一半）
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _repo():
    from app.tasks import repo

    repo.ensure_schema()
    return repo


def _done_task(tmp_db_path, title="差旅报销"):
    """造一个**已完成**的任务。"""
    repo = _repo()
    tid = repo.create_task(
        title=title, employee_id="hr_assistant", source="manual", created_by="u1"
    )
    for src, dst in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"),
                     ("PLANNED", "EXECUTING"), ("EXECUTING", "VERIFYING"),
                     ("VERIFYING", "DONE")):
        assert repo.compare_and_set_status(tid, from_status=src, to_status=dst)
    return tid


# ============================================================
# M1 —— 只有 DONE 任务能被抽取
# ============================================================

class TestOnlyDoneTasksCanBeDistilled:
    def test_done_task_is_accepted(self, tmp_db_path):
        from app.memory.org_facts import distill_org_facts

        tid = _done_task(tmp_db_path)
        out = distill_org_facts(tid, ["住宿超标需走特批流程"])
        assert out["accepted"] == 1, out

    def test_non_done_task_is_rejected(self, tmp_db_path):
        """M1: 进行中的任务不得成为"公司制度"的来源。"""
        from app.memory.org_facts import NotDistillableError, distill_org_facts

        repo = _repo()
        tid = repo.create_task(
            title="未完成", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        with pytest.raises(NotDistillableError, match="DONE"):
            distill_org_facts(tid, ["住宿超标需走特批流程"])

    def test_failed_task_is_rejected(self, tmp_db_path):
        """失败的流程里得出的"结论"恰恰最不该被当成制度。"""
        from app.memory.org_facts import NotDistillableError, distill_org_facts

        repo = _repo()
        tid = repo.create_task(
            title="失败", employee_id="hr_assistant", source="manual", created_by="u1"
        )
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="FAILED")
        with pytest.raises(NotDistillableError):
            distill_org_facts(tid, ["失败流程得出的结论"])

    def test_unknown_task_is_rejected(self, tmp_db_path):
        from app.memory.org_facts import NotDistillableError, distill_org_facts
        from app.tasks import repo

        # ⚠️ ensure_schema 必须在 using_db **之内**: 建表语句走 _conn(),
        #   而 _conn() 读的是当前 SQLITE_PATH。反过来(先建表再切库)会建到
        #   隔离 fixture 指向的库, 于是这里报 "no such table: tasks" ——
        #   一个与本用例意图毫无关系的报错。
        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            with pytest.raises(NotDistillableError):
                distill_org_facts("task_nope", ["凭空来的制度"])


# ============================================================
# M2 —— 必须可回溯
# ============================================================

class TestProvenanceIsMandatory:
    def test_fact_carries_source_task(self, tmp_db_path):
        from app.memory.org_facts import distill_org_facts, list_org_facts

        tid = _done_task(tmp_db_path)
        distill_org_facts(tid, ["转正需提前 2 周提申请"])
        facts = list_org_facts()
        assert len(facts) == 1
        assert facts[0]["source_task_id"] == tid, "事实没有来源任务 —— 事后无法回溯"

    def test_source_task_id_is_required_argument(self, tmp_db_path):
        """M2: 缺 source_task_id 宁可失败, 也不要写一条查不到出处的制度。"""
        from app.memory.org_facts import distill_org_facts

        _done_task(tmp_db_path)  # 建个完成任务, 确保失败原因是缺参数而非状态
        with pytest.raises(TypeError):
            distill_org_facts()  # type: ignore[call-arg]


# ============================================================
# M3 —— 个人画像拒绝入库
# ============================================================

class TestPersonalProfileIsRejected:
    @pytest.mark.parametrize(
        "text",
        [
            "身份证 110101199001011234",
            "银行卡 6222021234567890123",
            "手机号 13800138000",
            "护照号 E12345678",
        ],
    )
    def test_credentials_are_hard_refused(self, tmp_db_path, text):
        """M3a: 正文里带**具体凭证**的一律拒。

        这一类不存在"其实指全员"的合理读法, 所以可以无条件下拒。
        """
        from app.memory.org_facts import PersonalFactError, distill_org_facts

        tid = _done_task(tmp_db_path)
        with pytest.raises(PersonalFactError):
            distill_org_facts(tid, [text])

    def test_caller_declared_personal_is_refused(self, tmp_db_path):
        """M3b: 语义判断由**调用方显式声明**, 不由本模块猜。

        为什么不猜: "这是制度还是隐私"不是关键词能判的 —— 中文里"体检"
        既出现在制度条文("每年 3 月")也出现在个人病历("王五有高血压")。
        曾经用堆关键词的启发式试过, 连续三次误判: 先把"全体员工每年体检
        安排在 3 月"这条**全员制度**误拒, 再补身份线索, 再补姓名形态,
        再补否定前缀 —— 规则越堆越脆。宁可漏拦也不误伤制度。
        """
        from app.memory.org_facts import PersonalFactError, distill_org_facts

        tid = _done_task(tmp_db_path)
        with pytest.raises(PersonalFactError, match="个人画像"):
            distill_org_facts(tid, ["x"], personal=["王五体检报告显示有高血压"])

    def test_shared_rules_are_never_false_positives(self):
        """M3c: 全员共享的规则**绝不能**被当个人画像拒掉。

        这条是对"放弃语义启发式"的直接检验: 一旦退回关键词方案, 第一个
        挂的就是它。误伤制度的代价是组织事实永远沉淀不进去, 那等于
        整块功能不存在。
        """
        from app.memory.org_facts import _hard_refuse

        for rule in (
            "全体员工每年体检安排在 3 月",
            "差旅住宿标准为每晚 500 元",
            "转正需提前 2 周提申请",
            "所有员工每年可申请 5 天带薪年假",
            "新员工入职当日须完成账号开通",
        ):
            assert not _hard_refuse(rule), f"全员规则被误判为含凭证: {rule}"


# ============================================================
# M4 —— 走总线
# ============================================================

class TestWritesGoThroughTheBus:
    def test_fact_write_is_audited_as_write_risk(self, tmp_db_path):
        """M4: risk=WRITE（可逆）→ 自动放行, 但仍要落在 task_actions 里。"""
        from app.memory.org_facts import distill_org_facts
        from app.tasks import repo

        tid = _done_task(tmp_db_path)
        distill_org_facts(tid, ["转正需提前 2 周提申请"])

        rows = repo.list_actions(tid)
        assert rows, "事实写入没有经过动作总线 —— 无审计"
        assert rows[0]["risk_level"] == "WRITE"
        assert rows[0]["status"] == "EXECUTED"
        assert "org_fact" in rows[0]["tool_name"]

    def test_每条事实一条动作(self, tmp_db_path):
        from app.memory.org_facts import distill_org_facts
        from app.tasks import repo

        tid = _done_task(tmp_db_path)
        distill_org_facts(tid, ["制度一", "制度二", "制度三"])
        assert len(repo.list_actions(tid)) == 3


# ============================================================
# M5 / M6 —— 幂等与撤销
# ============================================================

class TestIdempotencyAndRevocation:
    def test_same_subject_updates_instead_of_duplicating(self, tmp_db_path):
        """M5: 同一 subject 覆盖更新, 不累积多条近似记忆。

        与 diagnostic_memory 的去重策略同源(question 相似度 >= 0.9 视为重复),
        但这里用**结构化的 subject** 而不是文本相似度 —— 组织事实需要一个
        稳定的键, 否则"差旅标准调整"这类更新会留下一串互相矛盾的旧版本。
        """
        from app.memory.org_facts import distill_org_facts, list_org_facts

        tid = _done_task(tmp_db_path)
        distill_org_facts(tid, ["差旅住宿标准为每晚 500 元"], subjects=["差旅住宿标准"])
        distill_org_facts(tid, ["差旅住宿标准为每晚 600 元"], subjects=["差旅住宿标准"])
        facts = list_org_facts()
        assert len(facts) == 1, f"同一 subject 累积了 {len(facts)} 条"
        assert "600" in facts[0]["content"]

    def test_revoke_by_source_task(self, tmp_db_path):
        """M6: 可回溯的另一半 —— 能撤回某任务沉淀的所有事实。"""
        from app.memory.org_facts import distill_org_facts, list_org_facts, revoke_task_facts

        t1 = _done_task(tmp_db_path, title="A")
        t2 = _done_task(tmp_db_path, title="B")
        distill_org_facts(t1, ["规则甲"])
        distill_org_facts(t2, ["规则乙"])
        assert len(list_org_facts()) == 2

        removed = revoke_task_facts(t1)
        assert removed == 1
        left = [f["content"] for f in list_org_facts()]
        assert left == ["规则乙"], f"撤销后应只剩另一任务的事实, 实际 {left}"

    def test_revoke_unknown_task_is_noop(self, tmp_db_path):
        from app.memory.org_facts import revoke_task_facts

        _done_task(tmp_db_path)
        assert revoke_task_facts("task_nope") == 0
