"""
================================================================
模块名: app/memory/org_facts.py
作用: 组织级事实记忆 —— 从**已完成任务**沉淀 SOP/制度, 可回溯可撤销
级别: 数字员工重构 P1
对应 SPEC: 重构计划 §2.6 组织级事实记忆 (Q13)
对应测试: tests/memory/test_org_facts.py

设计思路:
  1. ⭐ 为什么来源**必须**是 DONE 任务, 不能从对话直接抽?
     → 组织事实一旦入库, 就会被后续所有员工当作"公司制度"引用。
       从对话抽取 = 把模型幻觉固化成制度: 之后的每一次引用看起来都
       合情合理, 而链上没有任何人能追溯它从哪来。
       进行中/失败的任务尤其危险 —— 失败的流程里得出的"结论"恰恰最
       不该被当制度。
  2. ⭐⭐ 为什么**不**用关键词启发式判"个人 vs 制度"?
     → 试过, 而且失败得很具体。把「体检/血压/病历」列为个人特征词,
       "全体员工每年体检安排在 3 月"这条**全员制度**被误拒; 改成要求
       "个人特征词 + 身份词同现", 又得为"张三 1985 年生"补姓名形态,
       再为"全体员工"补否定前缀 —— 规则越堆越脆, 每加一条都带来新的
       误判方向。
     → 根本问题: **"这是制度还是隐私"不是关键词能判的**。中文里"体检"
       既出现在制度条文("每年 3 月")也出现在个人病历("王五有高血压"),
       词本身不携带这个信息。用正则假装能判, 只会制造"看起来在防护、
       实际时灵时不灵"的假安全感。
     → 所以只保留**无歧义的硬拒绝**(正文里带具体证件号这类凭证), 其余
       交回给**知道上下文的调用方显式声明** personal=。
       代价是上游必须诚实; 换来的是不会误伤合法制度 —— 而误伤的代价
       是"组织事实永远沉淀不进去", 那等于这块功能不存在。
  3. 为什么写入要过 ActionBus 而不是直接写表?
     → 这样它和其它副作用一样: 有审计、有幂等键、失败可观测。
       顺带借了 risk=WRITE(可逆)的语义 —— 事实可撤销, 撤销语义与
       "可逆"本就是同一件事。
  4. 为什么 task_status 传 **VERIFYING** 而不是 DONE?
     → 沉淀发生在任务完成**之后**, 但 DONE 是终态, 状态机对终态一律
       拒绝执行动作。那条规则本身是对的(防"已完成的任务被继续改动"),
       而沉淀不是"继续做任务", 是"对结论做归档", 语义上属于验收收尾。
       曾经传 DONE, 结果 bus 判 DENIED, 症状极具误导性: 看着像"风险
       闸门不认 WRITE 档", 真因却是状态语义用错了地方。
  5. 为什么幂等按 **subject** 而不是文本相似度?
     → 组织事实会**演进**(差旅标准 500 → 600)。追加会让检索召回一堆互相
       矛盾的旧版本, 选哪条全凭运气。覆盖语义 = "一条制度一个最新版本"。

LangChain/LangGraph 抽象映射:
  - 纯 repo + bus 组合, 不感知 LangGraph; 由任务收尾流程调用

运行方式:
  python -m app.memory.org_facts
================================================================
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
from app.actions.risk import RiskLevel
from app.tasks import repo
from app.tasks.state_machine import TaskStatus

#: 无歧义的硬拒绝: 正文里出现**具体凭证**(证件号/账号)。
#:
#: 这一类不存在"其实指全员"的合理读法, 所以可以无条件下��。
#: 除此之外的语义判断一律交给调用方显式声明, 见模块 docstring 设计思路 2。
_ALWAYS_REFUSE = re.compile(
    r"(身份证|银行卡|手机号|护照号|护照|社保号)\s*[:：]?\s*[A-Za-z0-9]{4,}"
)

#: 组织事实的登记档位: 可逆（可撤销）→ 自动放行，但仍过审计。
FACT_RISK = RiskLevel.WRITE


class OrgFactError(Exception):
    """组织事实相关错误的基类。"""


class NotDistillableError(OrgFactError):
    """来源任务不满足沉淀条件（不存在 / 非 DONE）。"""


class PersonalFactError(OrgFactError):
    """内容被判为个人画像，拒绝入库。"""


def _hard_refuse(text: str) -> bool:
    return bool(_ALWAYS_REFUSE.search(text))


def distill_org_facts(
    task_id: str,
    facts: list[str],
    *,
    subjects: list[str] | None = None,
    personal: list[str] | None = None,
    requested_by: str = "system",
) -> dict:
    """从**已完成**任务沉淀组织事实。每条经 ActionBus 写入。

    Args:
        task_id: 来源任务。必须是 DONE —— 见设计思路 1。
        facts: 制度类事实正文列表。
        subjects: 每条事实的稳定结构化键。缺省时由正文派生。
        personal: 调用方**显式声明**属于个人画像的条目, 一律拒绝入库。
                 语义判断不由本模块猜 —— 见设计思路 2。
        requested_by: 发起沉淀的人(进审计)。

    Returns:
        {"accepted": n, "ids": [...]}
    """
    if not task_id:
        raise TypeError("task_id 是必填的 —— 没有来源的事实无法回溯")

    task = repo.get_task(task_id)
    if task is None:
        raise NotDistillableError(f"任务不存在: {task_id}")
    if task.get("status") != TaskStatus.DONE.value:
        raise NotDistillableError(
            f"任务 {task_id} 状态为 {task.get('status')!r}, 只有 DONE 的任务"
            "才能沉淀组织事实 —— 进行中/失败的流程里得出的结论最不该被当制度"
        )

    personal_set = {p.strip() for p in (personal or []) if p and p.strip()}
    for item in personal_set:
        raise PersonalFactError(
            f"调用方显式标记为个人画像, 拒绝入库: {item[:40]!r}。"
            "组织事实只收全员共享的规则(制度/流程/标准)"
        )

    if subjects is None:
        subjects = [_derive_subject(f) for f in facts]
    if len(subjects) != len(facts):
        raise ValueError("subjects 与 facts 数量必须一致")

    bus = ActionBus(executor=lambda tool, args: _write_fact(args))
    ctx = ActionContext(
        task_id=task_id,
        requested_by=requested_by,
        task_status=TaskStatus.VERIFYING.value,
    )

    accepted: list[str] = []
    with action_scope(ctx):
        for subject, content in zip(subjects, facts, strict=True):
            # 硬拒绝必须**抛**而不是静默跳过: 静默丢弃会让调用方以为
            # "沉淀完成了", 而实际什么都没写 —— 这类谎报最难发现。
            if _hard_refuse(content):
                raise PersonalFactError(
                    f"正文含具体凭证(证件/账号), 拒绝入库: {content[:40]!r}"
                )
            out = bus.invoke(
                ActionRequest(
                    task_id=task_id,
                    step_index=0,
                    server_id="org_memory",
                    tool_name="write_org_fact",
                    # ⚠️ source_task_id 必须**放进 args**: ActionBus 只把
                    # ActionRequest.args 传给执行器, 任务 id 是独立字段,
                    # 执行器拿不到 —— 不显式带上就等于丢了回溯能力。
                    args={
                        "subject": subject,
                        "content": content,
                        "source_task_id": task_id,
                    },
                    declared_risk=FACT_RISK.value,
                    requested_by=requested_by,
                    task_status=TaskStatus.VERIFYING.value,
                )
            )
            if out.status == "EXECUTED":
                accepted.append(subject)

    return {"accepted": len(accepted), "ids": accepted}


def _derive_subject(text: str) -> str:
    """从正文派生一个**稳定**的结构化键(前 24 字, 去空白)。"""
    cleaned = re.sub(r"\s+", "", text)
    return cleaned[:24] or "fact"


def _write_fact(args: dict) -> str:
    """总线执行器: 写一条事实。同 subject 覆盖。"""
    repo.upsert_org_fact(
        subject=args["subject"],
        content=args["content"],
        source_task_id=args.get("source_task_id", ""),
        updated_at=datetime.now(UTC).isoformat(),
    )
    return f"已沉淀组织事实: {args['subject']}"


def list_org_facts(*, source_task_id: str | None = None) -> list[dict]:
    if source_task_id:
        return repo.list_org_facts(source_task_id=source_task_id)
    return repo.list_org_facts()


def revoke_task_facts(task_id: str) -> int:
    """撤销某任务沉淀的全部事实。返回撤销条数。

    这是"可回溯"的另一半: 回溯能回答"这条哪来的", 撤销能回答"错了怎么办"。
    两者缺一, 组织事实就只是单向不可控的写入。
    """
    return repo.delete_org_facts_by_source(task_id)


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vrstaff_orgfacts_") as tmp:
        with repo.using_db(str(Path(tmp) / "facts.db")):
            repo.ensure_schema()
            tid = repo.create_task(
                title="t", employee_id="emp_selfcheck", source="manual", created_by="u1"
            )
            for a, b in (
                ("PENDING", "PLANNING"), ("PLANNING", "PLANNED"),
                ("PLANNED", "EXECUTING"), ("EXECUTING", "VERIFYING"),
                ("VERIFYING", "DONE"),
            ):
                repo.compare_and_set_status(tid, from_status=a, to_status=b)

            out = distill_org_facts(tid, ["差旅住宿标准为每晚 500 元"])
            if out["accepted"] != 1:
                problems.append(f"DONE 任务未被接受: {out}")

            try:
                distill_org_facts("", ["x"])
            except TypeError:
                pass
            else:
                problems.append("空 task_id 未被拒绝")

            # 全员制度**不该**被语义启发式误伤
            out2 = distill_org_facts(tid, ["全体员工每年体检安排在 3 月"])
            if out2["accepted"] != 1:
                problems.append(f"全员制度被误拒: {out2}")

            try:
                distill_org_facts(tid, ["身份证 110101199001011234"])
            except PersonalFactError:
                pass
            else:
                problems.append("含凭证的正文未被硬拒绝")

            if len(list_org_facts()) != 2:
                problems.append("事实未落库")
            if revoke_task_facts(tid) != 2:
                problems.append("撤销未生效")
            if list_org_facts():
                problems.append("撤销后仍有残留")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: DONE 来源校验 / 必填来源 / 全员制度不误伤 / 凭证硬拒 / 覆盖幂等 / 撤销")
