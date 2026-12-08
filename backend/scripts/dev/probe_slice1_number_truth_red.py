#!/usr/bin/env python
"""切片 1 桶 G（数字真值守卫改写）的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 G 把 `tests/test_number_truth_source.py` 里的 7 条用例按「切片 1 后
名册由**领域包**派生」改写（旧的 `finance` / `sales` / `ops` / `researcher`
已不存在 ⇒ 名册 KeyError / 办公室详情 404）。
本脚本对**改写出来的守卫**做真实变异：改产品代码 → 跑那条守卫 → 必须变红
→ 还原 → 记录红因。

⭐ 为什么断言的**对象**必须是真实存在的名册员工:
  旧写法里 `office_employee_detail("finance")` 抛 404 —— 断言对象根本不存在。
  改写后从**领域包**派生员工 id（`app/packs/employees.py::load_employees`），
  ⇒ 造出来的场景落在**真实名册员工**身上，断言仍然是「效果」而不是「查不到」。

两种运行模式
------------
* **默认（`--isolated` 隔离副本）**：把 `app/` + `tests/` + `scripts/` + 仓库根
  `packs/` + `pyproject.toml` 复制到临时目录，在副本里变异与运行 ——
  **工作树一个字节都不动**。适合"主会话正在并行跑测试"的时候用（默认）。
* **`--in-place`（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码；
  ⚠️ 若并行会话正在改**同一个**产品文件，还原会把对方的改动一起回滚 ⇒
  除非确认没人在改这些文件，否则用默认的隔离模式。

用法：
    python backend/scripts/dev/probe_slice1_number_truth_red.py [--in-place] [--only 0,1,2]
退出码：0 = 每条守卫都成功变红过一次（变异已还原 / 副本已删除）。

⚠️ 两种模式都要**串行**跑（同一时刻只跑一个探针实例）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 被验证的守卫文件（相对 backend）。
TARGET_FILE = "tests/test_number_truth_source.py"

#: 每条变异：(名称, 目标文件(相对 backend), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自产品代码（脚本会逐条校验锚点存在，找不到就报 SKIP
#:   而不是假装变红过 —— 那是自欺）。
MUTATIONS = [
    # ---------- ① 名册 ↔ 办公室对账（名册自己写了一份口径）----------
    (
        "名册自己写了一份忙闲口径（与办公室分裂）",
        "app/api/tasks.py",
        [(
            "        {emp: office_mod.derive_work_state_from_counts(c)[0] for emp, c in counts.items()},\n",
            "        {emp: (office_mod.WORK_STATE_RUNNING if sum(c.values()) else office_mod.WORK_STATE_IDLE) "
            "for emp, c in counts.items()},  # 变异: 名册自己写了一份口径\n",
        )],
        "test_roster_and_office_agree_on_work_state_for_every_kind_of_load",
    ),
    # ---------- ② 只有等审批时不算在执行 ----------
    (
        "等审批的任务被归进「执行中」组",
        "app/tasks/office.py",
        [(
            "    group = _STATUS_TO_GROUP.get(status.value)\n",
            "    group = (\n"
            "        WORK_STATE_RUNNING\n"
            "        if status.value == TaskStatus.WAITING_APPROVAL.value\n"
            "        else _STATUS_TO_GROUP.get(status.value)\n"
            "    )  # 变异: 等审批被算成在执行\n",
        )],
        "test_roster_work_state_is_not_running_when_only_waiting_approval",
    ),
    # ---------- ③ 正对照: 真空闲 ⇒ idle（不是 unknown）----------
    (
        "办公室把「没有任务」说成「状态未知」",
        "app/tasks/office.py",
        [(
            "    return WORK_STATE_IDLE, waiting\n",
            "    return WORK_STATE_UNKNOWN, waiting  # 变异: 真空闲被说成未知\n",
        )],
        "test_roster_work_state_is_idle_when_no_tasks_at_all",
    ),
    (
        "名册把「没有任务」说成「状态未知」",
        "app/api/tasks.py",
        [(
            "                    work_states.get(s.employee_id, office_mod.WORK_STATE_IDLE)\n",
            "                    work_states.get(s.employee_id, office_mod.WORK_STATE_UNKNOWN)  # 变异: 真空闲被说成未知\n",
        )],
        "test_roster_work_state_is_idle_when_no_tasks_at_all",
    ),
    # ---------- ④ 名册保留 legacy status 字段 ----------
    (
        "名册的旧 status 字段被改成恒 idle（既有契约被打断）",
        "app/api/tasks.py",
        [(
            '                "status": "busy" if stats.get(s.employee_id, {}).get("active", 0) else "idle",\n',
            '                "status": "idle",  # 变异: 旧字段被改掉\n',
        )],
        "test_roster_keeps_legacy_status_field_for_backward_compat",
    ),
    # ---------- ⑤ 抽屉标题的任务总数是真总数（不是页长）----------
    (
        "task_total 取成这一页的长度",
        "app/api/tasks.py",
        [(
            "            task_total = repo.count_tasks(employee_id=employee_id)\n",
            "            task_total = len(recent_tasks)  # 变异: 拿页长当总数\n",
        )],
        "test_office_detail_task_total_is_the_true_total_not_the_page_length",
    ),
    # ---------- ⑥ 概览与详情的 active_task_count 必须一致 ----------
    (
        "active_task_count 取成这一页的长度（概览与详情分叉）",
        "app/api/tasks.py",
        [(
            '        "active_task_count": sum(status_counts.values()),\n',
            '        "active_task_count": len(active_tasks),  # 变异: 拿页长当总数\n',
        )],
        "test_office_overview_active_task_count_matches_detail",
    ),
    # ---------- ⑦ active_task_count 必须来自聚合计数（不被 limit 封顶）----------
    (
        "详情里的聚合计数被换成这一页的任务行",
        "app/api/tasks.py",
        [(
            "            status_counts = repo.employee_status_counts().get(employee_id, {})\n",
            '            status_counts = {"PENDING": len(active_tasks)}  # 变异: 聚合计数被换成页长\n',
        )],
        "test_office_detail_active_task_count_is_aggregate_not_page_length",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ 为什么必须重试（2026-12-06 实测踩到）:
       Windows 上偶发 `OSError: [Errno 22] Invalid argument` —— 写产品的
       `.py` 文件时正好被并行进程/杀软扫到, 文件句柄短暂不可用。
       ⇒ **一次失败就把产品文件留在"被变异"的状态**（实测: 还原那一步
         抛异常 ⇒ `office.py` 的 `return WORK_STATE_IDLE` 永远留在了
         `WORK_STATE_UNKNOWN` 的变异态 ⇒ 工作树被污染)。
       ⇒ 写文件必须**重试到成功**, 且调用方必须把"写失败"当**致命**处理。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _restore(path: Path, original: bytes, mutated: bytes) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        # ⚠️ 文件在探针运行期间被**外部**改过 ⇒ 无条件还原会吃掉别人的改动
        #   ⇒ 不还原, 明确报告。
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


def _run(test_nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{TARGET_FILE}::{test_nodeid}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_number_truth_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）——
    #   不复制它，副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="在**工作树**里变异与运行（默认是隔离副本, 工作树一个字节都不动）",
    )
    parser.add_argument(
        "--only",
        default="",
        help="只跑序号在逗号分隔列表里的变异（如 '0,1,2'）—— 便于单独复测某一条",
    )
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    concurrent: list[str] = []
    #: 被碰过的文件 → 原始字节（收尾自检用）
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("桶 G 数字真值守卫 自证红探针（每条守卫都必须真的变红一次）")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root

    try:
        for name, rel_path, edits, case in mutations:
            path = root / rel_path
            # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成 '\r\n'，
            #   于是"还原"之后文件内容一样、行尾却变了 —— 工作区凭空多出一堆 diff。
            original = path.read_bytes()
            touched.setdefault(rel_path, original)
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run(case, cwd)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    # ⚠️ 收尾自检: 就地模式下**逐个**核对被碰过的产品文件是否已还原。
    #   探针的价值全在"证明能红"；如果它把产品代码留在变异态，
    #   那它造成的破坏比它证明的东西还大 ⇒ 必须自己先确认干净。
    #
    # ⚠️⚠️ **隔离模式下必须跳过**（2026-12-06 实测踩到）：
    #   隔离副本在上面的 `finally` 里已经 `shutil.rmtree` 删掉了 ⇒
    #   这里再去读 `root / rel_path` 必然读不到 ⇒ 报
    #   「收尾自检读不到文件 ⇒ 请人工核对」——**假的**：
    #   隔离模式**压根没碰过工作树**，没有东西需要还原。
    #   ⇒ 只有就地模式才做自检。
    if root == BACKEND_ROOT:
        for rel_path, original_bytes in touched.items():
            p = root / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")
    else:
        print("ℹ️ 隔离模式：工作树**一个字节都没动** ⇒ 跳过收尾自检")

    print()
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条桶 G 守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
