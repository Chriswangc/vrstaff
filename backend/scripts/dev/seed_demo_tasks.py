"""
================================================================
脚本名: scripts/dev/seed_demo_tasks.py
作用: 给「虚拟办公室」种一批**演示任务**, 让四态同时在场
级别: 开发工具 (一次性脚本, 不进测试套件, 不进生产启动路径)
对应实现: app/tasks/office.py (四态判据) / app/tasks/repo.py (写入)

运行方式:
  python scripts/dev/seed_demo_tasks.py           # 种 (幂等: 先清后种)
  python scripts/dev/seed_demo_tasks.py --clear   # 只清掉 source='demo' 的
  python scripts/dev/seed_demo_tasks.py --dry-run # 只打印要做什么, 不写库
  python scripts/dev/seed_demo_tasks.py --target-dir D:/tmp/probe  # 写到别处(探针用)

⭐ 为什么需要它:
  全新安装时 seed_data.py **不种任何任务** → 6 位员工全是 idle,
  办公室页打开就是六个一动不动的工位, 动画等于没做。
  而任务调度器默认是关的 (TASK_SCHEDULER_ENABLED=False),
  也没有人会去手工派单 —— 所以必须有一份显式、可重复的演示数据。

⭐⭐⭐ 为什么必须走 compare_and_set_status (而不是直接 UPDATE tasks.status):
  1. 合法路径产出的**状态流转事件是真的** —— 抽屉里的时间线不是编的。
     compare_and_set_status 在同一事务里写 task_events。
  2. 直接 UPDATE 会**绕过转移表**: 那些 (from, to) 组合在状态机里是非法的,
     而转移表是穷尽的("不在表里的一律非法")。绕过去等于承认一条
     永远不存在的迁移路径。
  3. 直接 UPDATE 还拿不到乐观并发 —— 虽然这里没有并发, 但走同一条
     通路意味着"demo 数据"与"真跑出来的数据"形状完全一致。

⭐ 诚实性: 这批任务是**演示夹具**, 不是真实执行。
  `source='demo'` 这个标签就是诚实的标注 —— 任务台可以按它过滤掉,
  不会混进用户真正派过的活。
  "此刻没有真的进程在跑"这一层由标签承担, 不伪装成真实执行。

⚠️⚠️⚠️ 目标库由 **VRSTAFF_DATA_DIR** 决定, 不是 SQLITE_PATH:
  app/config.py::Settings._derive_runtime_paths 的规则是"根一旦显式设置,
  6 个派生路径一律重算" —— 于是**单独设 SQLITE_PATH 会被静默忽略**。
  (实测踩过: 设了 SQLITE_PATH 指向临时文件, 结果照样写进了真实库。)
  所以探针要用 --target-dir(它改的是根), 脚本启动时也会打印真正落笔的库路径。
================================================================
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _preparse(argv: list[str]) -> argparse.Namespace:
    """在 import app.* **之前**把数据根定好。

    ⭐ 为什么必须提前: app.config.Settings 是**导入期**读环境变量的,
      _derive_runtime_paths 在实例化时按 VRSTAFF_DATA_DIR 重算全部 6 个路径。
      设晚一步, 设的就是空气 —— 而脚本照样写进真实库, 且**没有任何报错**。
    """
    parser = argparse.ArgumentParser(description="给虚拟办公室种演示任务")
    parser.add_argument("--clear", action="store_true", help="只清掉 demo 数据")
    parser.add_argument("--dry-run", action="store_true", help="只打印, 不写库")
    parser.add_argument(
        "--target-dir",
        default=None,
        help="改写运行时数据根(VRSTAFF_DATA_DIR)。探针用 —— 指向临时目录就不碰真实库",
    )
    return parser.parse_args(argv)


_ARGS = _preparse(sys.argv[1:])

if _ARGS.target_dir:
    # ⭐ 改的是**根**, 不是 SQLITE_PATH —— 后者会被 _derive_runtime_paths 覆盖。
    os.environ["VRSTAFF_DATA_DIR"] = _ARGS.target_dir

from app.tasks import repo  # noqa: E402

#: demo 数据的来源标签。⚠️ 只能改这一处 —— 清理逻辑与守卫都认它。
DEMO_SOURCE = "demo"

SEP = "=" * 68


def _step(n: int, title: str) -> None:
    print(f"\n{SEP}\n[{n}] {title}\n{SEP}")


def _advance(task_id: str, *path: str, actor: str = "demo") -> None:
    """沿**合法**路径推进任务状态。

    ⚠️ compare_and_set_status 对非法迁移抛 ValueError —— 这里让它炸,
       因为那说明种子脚本写错了路径, 而不是"绕过它继续跑"。
    """
    current = "PENDING"
    for nxt in path:
        ok = repo.compare_and_set_status(
            task_id,
            from_status=current,
            to_status=nxt,
            actor=actor,
            reason=f"demo 种子: {current} → {nxt}",
        )
        if not ok:
            raise RuntimeError(f"种子推进失败: {task_id} {current} → {nxt}")
        current = nxt


def _make_task(employee_id: str, title: str, goal: str, acceptance: str) -> str:
    repo.ensure_schema()
    return repo.create_task(
        title=title,
        goal=goal,
        acceptance_criteria=acceptance,
        employee_id=employee_id,
        source=DEMO_SOURCE,
        created_by="demo_seed",
    )


# ============================================================
# 四态组合
# ============================================================


def seed() -> None:
    # ---------- 1. it_support: 执行中 ----------
    _step(1, "it_support —— 执行中 (EXECUTING) + 两条动作流水")
    tid = _make_task(
        "it_support",
        title="排查工单系统响应超时",
        goal="定位工单列表加载超过 10 秒的原因并给出修复建议",
        acceptance="输出一份含根因与修复动作的排查报告",
    )
    _advance(tid, "PLANNING", "PLANNED", "EXECUTING")
    repo.insert_action(
        task_id=tid,
        tool_name="code_search",
        idempotency_key=f"demo-{tid}-0",
        risk_level="READ",
        step_index=0,
        server_id="",
        args_json='{"query": "工单列表 timeout"}',
        result_json='{"hits": 3}',
    )
    repo.insert_action(
        task_id=tid,
        tool_name="knowledge_search",
        idempotency_key=f"demo-{tid}-1",
        risk_level="READ",
        step_index=1,
        server_id="",
        args_json='{"query": "工单系统性能"}',
        result_json='{"chunks": 2}',
    )
    print(f"  任务 {tid} 已推进到 EXECUTING, 动作流水 2 条")

    # ---------- 2. finance: 等审批 ----------
    _step(2, "finance —— 等审批 (WAITING_APPROVAL) + 一张待批审批单")
    tid = _make_task(
        "finance",
        title="提交 8 月差旅报销 860 元",
        goal="走完报销提交流程并留存票据",
        acceptance="工单已建且财务已收到通知",
    )
    _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL")
    # ⚠️ 动作不显式给 status —— 让 insert_action 按风险档自己判
    #    (repo._default_action_status 会问 app.actions.risk)。
    #    EXTERNAL 档 → PENDING_APPROVAL, 正是"等人批"该有的样子。
    action_id = repo.insert_action(
        task_id=tid,
        tool_name="mcp_finance_submit_reimbursement",
        idempotency_key=f"demo-{tid}-0",
        risk_level="EXTERNAL",
        step_index=0,
        server_id="finance",
        args_json='{"amount": 860, "month": 8}',
    )
    # ⚠️⭐ 审批单必须建 —— 否则"任务卡着等人批、审批中心里却看不到",
    #    正是 repo.create_approval 的 docstring 警告的漏接。
    approval_id = repo.create_approval(tid, action_id, requested_by="demo_seed")
    print(f"  任务 {tid} 已推进到 WAITING_APPROVAL")
    print(f"  动作 {action_id} 处于 PENDING_APPROVAL, 审批单 {approval_id} 已建")

    # ---------- 3. sales: 排队待跑 ----------
    _step(3, "sales —— 排队待跑 (PENDING)")
    tid = _make_task(
        "sales",
        title="整理 Q4 重点客户跟进清单",
        goal="按成交概率排序并标出停滞超过两周的客户",
        acceptance="清单含排序与停滞标记",
    )
    print(f"  任务 {tid} 已创建(初始即 PENDING, 无需推进)")

    # ---------- 4. ops: 已完成 ----------
    _step(4, "ops —— 已完成 (DONE) + 一条动作流水")
    tid = _make_task(
        "ops",
        title="统计上周工单超时率",
        goal="给出一周的超时率与前三名超时原因",
        acceptance="统计口径与原始明细对齐",
    )
    _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "VERIFYING", "DONE")
    repo.insert_action(
        task_id=tid,
        tool_name="knowledge_search",
        idempotency_key=f"demo-{tid}-0",
        risk_level="READ",
        step_index=0,
        server_id="",
        args_json='{"query": "工单超时统计"}',
        result_json='{"rate": 0.12}',
    )
    print(f"  任务 {tid} 已推进到 DONE")

    # ---------- 5. 两个空闲的人 ----------
    _step(5, "hr_assistant / researcher —— 空闲 (不种任务)")
    print("  两位员工不种任何任务 → 办公室上显示'空闲'")
    print("  (researcher 走 identicon 兜底头像, 正好让办公室里出现 6 个工位)")


def clear() -> None:
    _step(0, "清掉 source='demo' 的数据")
    n = repo.delete_tasks_by_source(DEMO_SOURCE)
    print(f"  已删除 {n} 个 demo 任务(含其动作/事件/审批单)")


def main() -> int:
    args = _ARGS

    # ⚠️ 打印真正落笔的库路径 —— 数据根是单一真相源, 光看 SQLITE_PATH
    #   这个字段名会误判(它可能被根重算掉)。不打印 = 操作者不知道写哪儿去了。
    print(f"目标库: {repo.settings.SQLITE_PATH}")

    if args.dry_run:
        print("dry-run: 将种入 4 个任务 (it_support/finance/sales/ops), hr_assistant 与 researcher 不种")
        print("         it_support=EXECUTING  finance=WAITING_APPROVAL  sales=PENDING  ops=DONE")
        return 0

    # ⚠️ SQLite **不建中间目录** —— 指向一个全新的数据根时,
    #   sqlite/conversations.db 的父目录不存在, connect 直接报
    #   "unable to open database file"。这在 --target-dir 探针时必现。
    db_parent = Path(repo.settings.SQLITE_PATH).parent
    db_parent.mkdir(parents=True, exist_ok=True)

    repo.ensure_schema()

    # ⭐ 幂等: 先清后种。重复执行不会堆出两套 demo 数据。
    clear()
    if args.clear:
        return 0
    seed()

    _step(9, "完成 —— 四态分布")
    from app.tasks.office import derive_work_state

    for emp in ("it_support", "finance", "sales", "ops", "hr_assistant", "researcher"):
        tasks = repo.list_active_tasks(employee_id=emp, limit=50)
        recent = repo.list_tasks_by_employee(emp, limit=20)
        state, waiting = derive_work_state(tasks)
        print(f"  {emp:14} work_state={state:18} 等审批={waiting}  任务总数={len(recent)}")
    print("\n  现在可以打开「虚拟办公室」看四态了。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
