"""
================================================================
脚本名: scripts/dev/seed_demo_tasks.py
作用: 给「虚拟办公室」种一批**演示任务**, 让四态同时在场
级别: 开发工具 (一次性脚本, 不进测试套件, 不进生产启动路径)
对应实现: app/agent/tasks/office.py (四态判据) / app/agent/tasks/repo.py (写入)

运行方式:
  python scripts/dev/seed_demo_tasks.py           # 种 (幂等: 先清后种)
  python scripts/dev/seed_demo_tasks.py --clear   # 只清掉 source='demo' 的
  python scripts/dev/seed_demo_tasks.py --dry-run # 只打印要做什么, 不写库
  python scripts/dev/seed_demo_tasks.py --target-dir D:/tmp/probe  # 写到别处(探针用)

⭐ 为什么需要它:
  全新安装时 seed_data.py **不种任何任务** → 岗位全是 idle,
  办公室页打开就是一动不动的工位, 动画等于没做。
  而任务调度器默认是关的 (TASK_SCHEDULER_ENABLED=False),
  也没有人会去手工派单 —— 所以必须有一份显式、可重复的演示数据。
  ⭐ 2026-12-07 切片 2 · 2e-3: 名册改为**包驱动** ⇒ 当前只有
    it_support / hr_assistant 两个岗位 ⇒ 演示任务只种给这两个,
    不再种给已删除的演示 server 对应的岗位(finance/sales/ops)。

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

⚠️⚠️⚠️ 目标库由 **PG_DSN** 决定, 不由 VRSTAFF_DATA_DIR 决定:
  切片 5.5 起 SQLite 整体退役 —— 业务表 / 向量表 / checkpointer 同在
  PostgreSQL ⇒ 数据根只管**文件系统**那侧（上传目录 / 模型 / BM25 索引）,
  数据库在**哪个库**只看 PG_DSN 的库名。
  ⇒ --target-dir 只改文件系统那侧 ⇒ 探针要"不碰真库"必须改 PG_DSN
    (指到 <库名>_test), 只改 --target-dir 是**碰不到**数据库的。
  ⇒ 脚本启动时会打印真正落笔的**库名**（不回显连接串里的凭据）。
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
        help="改写运行时数据根(VRSTAFF_DATA_DIR)。探针用 —— 只影响**文件系统**那侧"
             "(上传/模型/BM25), 不影响数据库(数据库看 PG_DSN)",
    )
    return parser.parse_args(argv)


_ARGS = _preparse(sys.argv[1:])

if _ARGS.target_dir:
    # ⚠️ 改的是**数据根**（文件系统那侧）。切片 5.5 之后数据库**不**由根决定
    #   （库在 PG_DSN 里）⇒ 想不碰真库必须改 PG_DSN, 改根只搬得动文件。
    os.environ["VRSTAFF_DATA_DIR"] = _ARGS.target_dir

from app.agent.tasks import repo  # noqa: E402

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
        tool_name="knowledge_search",
        idempotency_key=f"demo-{tid}-0",
        risk_level="READ",
        step_index=0,
        server_id="",
        args_json='{"query": "工单列表 timeout"}',
        result_json='{"hits": 3}',
    )
    repo.insert_action(
        task_id=tid,
        tool_name="document_read",
        idempotency_key=f"demo-{tid}-1",
        risk_level="READ",
        step_index=1,
        server_id="",
        args_json='{"query": "工单系统性能"}',
        result_json='{"chunks": 2}',
    )
    print(f"  任务 {tid} 已推进到 EXECUTING, 动作流水 2 条")

    # ---------- 2. hr_assistant: 排队待跑 ----------
    _step(2, "hr_assistant —— 排队待跑 (PENDING)")
    tid = _make_task(
        "hr_assistant",
        title="整理新同事入职材料清单",
        goal="按入职流程列出材料清单与办理顺序",
        acceptance="清单含办理顺序与责任方",
    )
    print(f"  任务 {tid} 已创建(初始即 PENDING, 无需推进)")

    # ---------- 3. it_support: 已完成 ----------
    _step(3, "it_support —— 已完成 (DONE) + 一条动作流水")
    tid = _make_task(
        "it_support",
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

    # ---------- 4. hr_assistant: 已完成 ----------
    _step(4, "hr_assistant —— 已完成 (DONE) + 一条动作流水")
    tid = _make_task(
        "hr_assistant",
        title="汇总本月考勤异常名单",
        goal="列出本月请假与迟到异常并给出核对口径",
        acceptance="名单与考勤原始记录一致",
    )
    _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "VERIFYING", "DONE")
    repo.insert_action(
        task_id=tid,
        tool_name="knowledge_search",
        idempotency_key=f"demo-{tid}-0",
        risk_level="READ",
        step_index=0,
        server_id="",
        args_json='{"query": "考勤异常"}',
        result_json='{"rows": 2}',
    )
    print(f"  任务 {tid} 已推进到 DONE")

    # ---------- 5. 「等审批」这一态: **种不出来, 如实说明 ----------
    _step(5, "「等审批 (WAITING_APPROVAL)」—— 当前**种不出来**")
    # ⚠️ 为什么不再种这一态（2026-12-07 切片 2 · 2e-3）:
    #   这一态要求一条 **EXTERNAL 档**的动作（会发对外副作用 ⇒ 必审批）。
    #   四个演示 MCP server（ops/hr/finance/sales）已随规约删除清单退场,
    #   当前包（it_support / hr）只有 **READ 档**的 it_forensics ⇒
    #   **没有**任何 EXTERNAL 档工具 ⇒ 种一条 EXTERNAL 动作就是**编数据**。
    #   ⇒ 不种。如实说明, 等切片 3 的审批链与包自带写工具回来再补。
    print("  当前包只有 READ 档工具 ⇒ 没有 EXTERNAL 档动作 ⇒ 这一态种不出来(不编数据)")
    print("  审批链本身在切片 3 恢复(任务/审批 API 现在是迁移期 503)")


def clear() -> None:
    _step(0, "清掉 source='demo' 的数据")
    n = repo.delete_tasks_by_source(DEMO_SOURCE)
    print(f"  已删除 {n} 个 demo 任务(含其动作/事件/审批单)")


def _target_db_name() -> str:
    """目标库的**库名**（不回显连接串里的凭据）。

    ⭐ 切片 5.5：SQLite 时代这里回显的是**文件路径**；PG 时代"库"由
      `settings.PG_DSN` 决定 ⇒ 只取路径段（库名）⇒ 账号口令不进日志。
    """
    from urllib.parse import urlsplit

    from app.config import settings

    return urlsplit(str(settings.PG_DSN)).path.lstrip("/") or "(未知)"


def main() -> int:
    args = _ARGS

    # ⚠️ 打印真正落笔的**库** —— 数据根只管文件系统, 数据库由 PG_DSN 决定。
    #   只回显**库名**, 不回显连接串（里面有账号口令 ⇒ 打印 = 泄进日志）。
    print(f"目标库: {_target_db_name()}")

    if args.dry_run:
        print("dry-run: 将种入 4 个任务 (it_support×2 / hr_assistant×2)")
        print("         it_support=EXECUTING + DONE   hr_assistant=PENDING + DONE")
        print("         「等审批」这一态种不出来: 当前包只有 READ 档工具, 没有 EXTERNAL 档动作")
        return 0

    # ⚠️ 切片 5.5：SQLite 整体退役 ⇒ **没有"库的父目录"要建**。
    #   库由 PG 服务端持有（建库 / 迁移归 Alembic）, 客户端这边只有一条连接串
    #   ⇒ 旧版那句 `mkdir(parents=True)` 留着只会让人以为"建目录 = 建库"。

    repo.ensure_schema()

    # ⭐ 幂等: 先清后种。重复执行不会堆出两套 demo 数据。
    clear()
    if args.clear:
        return 0
    seed()

    _step(9, "完成 —— 工作态分布")
    from app.agent.tasks.office import derive_work_state

    for emp in ("it_support", "hr_assistant"):
        tasks = repo.list_active_tasks(employee_id=emp, limit=50)
        recent = repo.list_tasks_by_employee(emp, limit=20)
        state, waiting = derive_work_state(tasks)
        print(f"  {emp:14} work_state={state:18} 等审批={waiting}  任务总数={len(recent)}")
    print("\n  现在可以打开「虚拟办公室」看工作态了。")
    print("  ⚠️ 「等审批」那一态当前种不出来(没有 EXTERNAL 档工具) —— 见上面第 5 步的说明。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
