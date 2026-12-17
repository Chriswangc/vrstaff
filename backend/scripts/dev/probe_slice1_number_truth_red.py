#!/usr/bin/env python
"""切片 1 桶 G（数字真值守卫改写）的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

守卫 `tests/test_number_truth_source.py` 守的是「界面上的每个数字都必须指向
后端算出来的真值」（`/api/agents` 的 active 真总数不被页长封顶、聚合计数不含
终态、图谱邻居总数取 count 而非页长、邻居列表与计数共用同一可见性谓词）。

⚠️ S6 清账更新：S4 删除了虚拟办公室 / 旧 `/api/employees` ⇒ 旧 `office.py`
   相关变异与用例已随功能退场；锚点同步到当前 `app/api/tasks.py`、
   `app/agent/tasks/repo.py`、`app/knowledge/kg/queries.py` 与当前 8 条用例。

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
    # ---------- ① 名册 active 必须是真总数（不被 limit 封顶）----------
    (
        "聚合 active 被 limit 封顶（名册真总数变成页长）",
        "app/agent/tasks/repo.py",
        [(
            '            "active": int(r["active"] or 0),\n',
            '            "active": min(int(r["active"] or 0), 50),  # 变异: 聚合计数被封顶\n',
        )],
        "test_agent_stats_active_is_the_true_total_not_the_page_length",
    ),
    # ---------- ② 聚合计数不得被 limit 封顶 ----------
    (
        "聚合状态计数被封顶（超过 50 条时统计变少）",
        "app/agent/tasks/repo.py",
        [(
            '        bucket[str(r["status"])] = int(r["n"] or 0)\n',
            '        bucket[str(r["status"])] = min(int(r["n"] or 0), 50)  # 变异: 聚合计数被封顶\n',
        )],
        "test_active_task_count_is_aggregate_not_page_length",
    ),
    # ---------- ③ 聚合只含非终态（终态不参与忙闲判定）----------
    (
        "聚合计数口径反了（只数终态）",
        "app/agent/tasks/repo.py",
        [(
            "        WHERE status NOT IN ({placeholders})\n",
            "        WHERE status IN ({placeholders})  -- 变异: 口径反了\n",
        )],
        "test_employee_status_counts_excludes_terminal_and_is_not_capped",
    ),
    # ---------- ④ 正对照: 有任务的忙 / 没任务的 idle ----------
    (
        "名册忙闲恒为 idle（正对照被破坏）",
        "app/api/tasks.py",
        [(
            '                "status": "busy" if stats.get(a.id, {}).get("active", 0) else "idle",\n',
            '                "status": "idle",  # 变异: 忙闲恒为 idle\n',
        )],
        "test_agent_with_no_tasks_is_idle_and_has_zero_stats",
    ),
    # ---------- ⑤ 图谱邻居总数取 count 而非页长 ----------
    (
        "neighbors_total 拿这一页的长度当总数",
        "app/knowledge/kg/queries.py",
        [(
            '        neighbors_total = int(total_rec["total"] or 0) if total_rec else 0\n',
            "        neighbors_total = len(neighbors)  # 变异: 拿页长当总数\n",
        )],
        "test_graph_node_detail_neighbors_total_is_true_count_not_list_length",
    ),
    # ---------- ⑥ 邻居列表与计数共用同一可见性谓词 ----------
    (
        "邻居计数查询漏掉可见性谓词（列表与计数不是同一个集合）",
        "app/knowledge/kg/queries.py",
        [(
            '        total_rec = session.run(\n'
            '            "MATCH (n)-[r]-(m) WHERE elementId(n) = $eid"\n'
            '            + where_clause\n'
            '            + " RETURN count(m) AS total",\n',
            '        total_rec = session.run(\n'
            '            "MATCH (n)-[r]-(m) WHERE elementId(n) = $eid"\n'
            '            + ""  # 变异: 计数不过滤\n'
            '            + " RETURN count(m) AS total",\n',
        )],
        "test_graph_neighbor_and_count_queries_share_the_same_visibility_predicate",
    ),
    # ---------- ⑦ 正对照: admin 路径不得被加权限谓词 ----------
    (
        "admin 路径也被加上权限过滤（把 admin 的图谱削掉）",
        "app/knowledge/kg/queries.py",
        [(
            "        if permitted_doc_ids is not None:\n"
            '            where_clause = " AND " + _visibility_clause("m").strip()\n'
            "            params.update(visibility_params(permitted_doc_ids, user_id))\n",
            "        if True:  # 变异: admin 也被加权限过滤\n"
            '            where_clause = " AND " + _visibility_clause("m").strip()\n'
            "            params.update(visibility_params(permitted_doc_ids or [], user_id))\n",
        )],
        "test_graph_node_detail_without_permission_filter_reports_unfiltered_total",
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
