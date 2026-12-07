"""后端用例级覆盖矩阵的「实测证据集」—— 多份快照的**合并视图**（纯函数 + 构造器）。

⭐⭐ 为什么要有这个模块（批次 8-AF）:
    矩阵的 R5/R6 需要一份「证据集」: 哪些 ``(文件, 用例)`` 被哪条变异**真的**打红过。

    证据是**分期**产生的:

    * ``7X`` = 2026-10-25 批次 7-AI 期整轮实跑（707 条标签）
    * ``8Y`` = 2026-11-03 批次 8-AF 期整轮实跑（8 期新增的 334 条标签）

    ⇒ 两条纪律同时落地:

    ① **规则只写一处** —— 「怎么合并多份实测证据」写在这里, 守卫只调这里;
       将来再加第 3 期快照, 只改 :data:`SNAPSHOT_PATHS` 一张列表, **不改判据**。
    ② **历史证据不被改写** —— 7X 那份文件**原封不动**;
       新证据进新文件, 合并发生在**装载层**。

⚠️⚠️ 合并口径: **同一标签取最后一轮的完整集合**（不是并集）。
    理由（批次 8-AE 实测踩过）: 同一条标签被多轮测过时, 并集会把「旧名」与「新名」
    混在一起 ⇒ 刚测过的声明会被误判成「过期」。
    ⇒ 后一轮的实测**整份覆盖**前一轮的同标签记录。

⚠️ **没有实测就没有证据**: ``load_evidence`` 遇到缺失的必需快照会**直接抛错**
    （fail-closed）—— 证据读不到时, 「声明是否为真」就无从核对,
    此时必须让守卫红, 而不是让它安静地按「没证据」处理。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

#: 用例抽取用的正则（模块级, 与守卫里那份**逐字一致** ⇒ 口径只有一处）
_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)")
_CLASS_RE = re.compile(r"^class\s+(\w+)")


def cases_in_test_file(path: Path) -> list[str]:
    """读出测试文件里的全部用例键（``Class::func`` / ``func``）—— **机械抽取**。

    ⭐ 归属规则（2026-10-25 复核 7-AF 的量测脚本时修正过）:
        **模块级 ``def`` / 任何顶格语句都清空类上下文**; 只有**缩进**的
        方法才继承它。
        ⚠️ 漏掉「模块级 def 也要清空」这一条 ⇒ 辅助类（如 ``_ExplodingLLM``）
          的类名会**漏到**它后面那些模块级用例上 ⇒ 键错了 ⇒ 匹配不上快照
          ⇒ 缺口被高估。

    ⭐ 为什么住在这里（批次 8-AF）: 矩阵生成器、矩阵守卫、量测脚本
      **都要**「一个测试文件里有哪些用例」—— 规则只写一处, 三处共用。
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    out: list[str] = []
    cls = ""
    for line in text.splitlines():
        m_cls = _CLASS_RE.match(line)
        if m_cls:
            cls = m_cls.group(1)
            continue
        if re.match(r"^(?:async\s+)?def\s+", line):
            cls = ""
        elif re.match(r"^\S", line):
            cls = ""
        m_def = _DEF_RE.match(line)
        if m_def:
            func = m_def.group(1)
            out.append(f"{cls}::{func}" if cls else func)
    return out

#: 仓库根（backend/ 的上一级）
REPO_ROOT = Path(__file__).resolve().parents[3]
_ASSURANCE = REPO_ROOT / "deliverables" / "engineering-assurance"

#: **证据快照**清单（按时间先后）—— 合并时后者覆盖前者的同标签记录。
#:
#: ⭐ 这张列表是「后端矩阵吃哪些证据」的**唯一真相源**:
#:    守卫、构造器、诊断 CLI 都从这里取, 不许各写一份。
SNAPSHOT_PATHS: tuple[Path, ...] = (
    _ASSURANCE / "7X-mutation-case-map.snapshot.json",
    _ASSURANCE / "8Y-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AG-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AH-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AI-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AJ-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AK-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AM-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AN-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AR-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AS-mutation-case-map.snapshot.json",
    _ASSURANCE / "8AT-mutation-case-map.snapshot.json",
    # ⭐ 批次 B0（2026-11-19）: 巡检可观测 / 跨任务幂等 / 投机交付占位
    #   三组新守卫的专属变异实测打红集合（15 条变异, 子集口径 --only=super_agent）。
    _ASSURANCE / "B0-mutation-case-map.snapshot.json",
    # ⭐ 批次 B1（2026-11-23）: HITL 三守卫（检索证据态 / 诊断预算 / 可观测性）
    #   三条专属变异的实测打红集合（3 条变异, 子集口径 --only=[HITL]）。
    _ASSURANCE / "B1-mutation-case-map.snapshot.json",
    # ⭐ 批次 B2（2026-11-24）: 检索证据态守卫
    #   （tests/agents/test_retrieval_truth_guard.py）18 条专属变异的实测打红集合
    #   （18 条变异, 子集口径 --only=[RT-）⇒ 本文件 22 条待补测用例退休。
    _ASSURANCE / "B2-mutation-case-map.snapshot.json",
    # ⭐ 批次 B3（2026-11-24）: 诊断预算守卫 + HITL 可观测性守卫
    #   （tests/agents/test_diagnostic_budget_guard.py 与
    #   tests/agents/test_hitl_observability_guard.py）59 条专属变异的实测打红集合
    #   （59 条变异, 子集口径 --only=[DB- / --only=[OB-）⇒ 两个文件各 27 条
    #   待补测用例（共 54 条）退休。
    _ASSURANCE / "B3-mutation-case-map.snapshot.json",
    # ⭐ 批次 B4（2026-11-24 · 运维 SRE）: 前端端口对齐守卫
    #   （backend/tests/test_frontend_port_alignment.py）[FP-01] 专属变异的
    #   实测打红集合（1 条变异, 子集口径 --only=[FP-01]）⇒ 本文件 2 条用例
    #   退休（test_r1_... 与 test_real_files_have_no_problems）。
    _ASSURANCE / "B4-mutation-case-map.snapshot.json",
    # ⭐ 批次 B5（2026-12-03）: 员工侧 ReAct 循环护栏（研究员路径）
    #   6 条专属变异（研究员降级留痕 x4 + 研究员降级可见性 x1 + 工具侧登记的
    #   超限 x1）的实测打红集合（6 条变异, 子集口径 --only=研究员降级）⇒
    #   tests/agents/test_qa_employee_loop_budget_review.py 与
    #   tests/agents/test_tool_loop_degradation_visibility_guard.py 的
    #   已证明用例退休。
    _ASSURANCE / "B5-mutation-case-map.snapshot.json",
    # ⭐ 批次 B6（2026-12-04）: 普通员工路径 ReAct 循环护栏（C2）
    #   7 条专属变异（额度检查被摘掉 / 步数用满改回抛错 / 模型调用不再掐表 /
    #   额度改成调用点硬编码 / 原因码被换掉 / 降级说明不前置 /
    #   ⚠️照抄研究员路径把工具包进 budget.call）的实测打红集合
    #   （7 条变异, 子集口径 --only=普通员工路径）⇒
    #   tests/agents/test_employee_tool_loop_budget_guard.py 与
    #   tests/agents/test_qa_employee_tool_loop_budget_guard.py 的
    #   已证明用例退休。
    _ASSURANCE / "B6-mutation-case-map.snapshot.json",
    # ⭐ 批次 B7（2026-12-04）: 降级任务可见性（P1）
    #   5 条专属变异（降级明细不落 result_json / 状态收敛时把已落明细丢掉 /
    #   坏 JSON 不容错 / 前端只标 DONE 的判定被改掉 / 前端降级明细解析恒为空）
    #   的实测打红集合（5 条变异, 子集口径 --only=降级任务可见性守卫）⇒
    #   tests/tasks/test_degraded_task_visibility.py 与
    #   frontend/tests/degradedTaskVisibility.test.tsx 的已证明用例退休。
    _ASSURANCE / "B7-mutation-case-map.snapshot.json",
    # ⭐ 批次 B8（2026-12-04）: 工具调用 span 埋点（含返工后的两条口径）
    #   3 条专属变异（字段名退回 budget_cut / 阈值判据退回 min /
    #   两条路径的上限值只落一个）的实测打红集合
    #   （3 条变异, 子集口径 --only=工具 span 埋点守卫）⇒
    #   tests/observability/test_tool_span_metering.py 的已证明用例退休。
    _ASSURANCE / "B8-mutation-case-map.snapshot.json",
    # ⭐ 批次 B9（2026-12-04）: P0「stdio 传输的 MCP 客户端超时」
    #   6 条专属变异（动作路径摘掉超时包装 / 超时不换文案·裸 TimeoutError 透传 /
    #   timeout 写成 None 等于没上限 / 检索路径摘掉超时包装 /
    #   工具发现路径摘掉超时包装 / 动作上限 60s→300s）的实测打红集合
    #   （6 条变异, 子集口径 --only=P0-STDIO）⇒
    #   tests/test_mcp_stdio_timeout.py 的已证明用例退休。
    _ASSURANCE / "B9-mutation-case-map.snapshot.json",
    # ⭐ 批次 S3（2026-12-07）: 切片 3 —— 执行路径从 `runner.py` 换成 harness
    #   （`runner.py` 已随删除清单退场）⇒ 5 条变异的**锚点重挂**到 harness 侧
    #   ⇒ 它们的**实测打红集合要重测**（用例名也可能变了：旧名带「图」，
    #   harness 不走那张图 ⇒ 名字跟着改）⇒ 这份快照是重测后的新集合。
    #   ⚠️ 同一标签取**最后一轮**的集合 ⇒ 这份覆盖旧快照里同名标签。
    _ASSURANCE / "S3-mutation-case-map.snapshot.json",
    # ⭐ 批次 S4（2026-12-07）: 切片 4 · 4-4c —— **承重墙小矩阵**
    #   · 承重墙档整轮实跑（`--suite wall`, 117 条 / 两片，各条全打红）
    #     ⇒ 承重墙五面的**已有**变异的打红集合；
    #   · 本轮新增的 19 条 `[4-4c]` 变异（合规层 8 / 内核工具循环 4 /
    #     巡检契约 3 / 承重墙守卫 4）实跑全打红 ⇒
    #     `tests/test_wall_matrix_guard.py` 等 5 个**新受管守卫文件**的用例
    #     第一次拿到「被实测证明」的证据（此前它们连矩阵都没入册）。
    #   ⚠️ 同一标签取**最后一轮**的集合 ⇒ 这份覆盖旧快照里同名标签。
    _ASSURANCE / "S4-mutation-case-map.snapshot.json",
)

#: 快照制品的 schema 版本（结构变了才 +1）
SNAPSHOT_SCHEMA = 1


def load_snapshot(path: Path) -> dict:
    """读一份实测快照（**纯函数**）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"快照不是对象: {path}")
    return data


def merge_mappings(mappings: list[dict]) -> dict[str, dict]:
    """多份快照的 ``mapping`` → 一份合并视图。

    ⭐ **同一标签取最后一轮的完整集合**（不是并集）—— 见模块 docstring 的纪律 ②。

    纯函数: 不读文件、不写文件, 只做 dict 运算 ⇒ 守卫能直接拿它断言。
    """
    out: dict[str, dict] = {}
    for mapping in mappings:
        for label, v in (mapping or {}).items():
            out[label] = {
                "tests": list(v.get("tests") or []),
                "cases": list(v.get("cases") or []),
            }
    return out


def load_evidence(paths: tuple[Path, ...] | list[Path] | None = None) -> dict:
    """读全部证据快照 → 合并视图 ``{"mapping": {...}}``。

    ⚠️ **fail-closed**: 任何一份必需快照读不到 ⇒ 直接抛 :class:`FileNotFoundError`
       （并把缺哪几份写进消息）⇒ 守卫红, 而不是安静地按「没证据」放行。
    """
    use = tuple(paths) if paths is not None else SNAPSHOT_PATHS
    missing = [p for p in use if not Path(p).exists()]
    if missing:
        names = ", ".join(str(p) for p in missing)
        raise FileNotFoundError(f"实测快照读不到: {names} ⇒ 无法核对声明是否为真")
    snapshots = [load_snapshot(p) for p in use]
    merged = merge_mappings([s.get("mapping") or {} for s in snapshots])
    return {
        "mapping": merged,
        "_merged_from": [str(p) for p in use],
        "_labels_per_source": [
            {"path": str(p), "labels": len(s.get("mapping") or {})}
            for p, s in zip(use, snapshots, strict=True)
        ],
    }


def build_snapshot_from_artifacts(
    artifact_paths: list[Path],
    *,
    measured_at: str,
    commit: str,
    note: str,
    scope: str,
) -> dict:
    """把若干份「成本制品」（``--timings-out`` 的 JSON）→ 一份快照。

    ⭐ 只收 ``measured``（真的跑过的）条目; ``not_ran`` 的**单独列出来**——
       「没跑成」与「跑了但没打红」是两件事, 混在一起就是谎报。

    纯函数: 只读传入的路径, 不碰仓库。
    """
    mapping: dict[str, dict] = {}
    not_ran: list[dict] = []
    measured_entries = 0
    red_entries = 0
    for p in artifact_paths:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        for e in data.get("measured") or []:
            label = str(e.get("name") or "")
            if not label:
                continue
            mapping[label] = {
                "tests": list(e.get("tests") or []),
                "cases": list(e.get("cases") or []),
            }
            measured_entries += 1
            if e.get("verdict") == "red":
                red_entries += 1
        for e in data.get("not_ran") or []:
            not_ran.append(
                {
                    "label": str(e.get("name") or ""),
                    "tests": list(e.get("tests") or []),
                    "reason": e.get("verdict"),
                }
            )
    all_cases = [c for v in mapping.values() for c in v["cases"]]
    return {
        "_note": note,
        "_snapshot_of_commit": commit,
        "_measured_at": measured_at,
        "_scope": scope,
        "_schema": SNAPSHOT_SCHEMA,
        "_case_name_forms": {
            "pytest": "backend/tests/x.py::TestC::test_a[param] —— 过滤形态 = **整条 nodeid**",
            "vitest": "tests/x.test.tsx > suite > case —— 过滤形态 = **去掉第一段**后, 把 suite 路径与用例名用**空格**连接, 再**转义 + ^...$ 锚定**",
        },
        "entries_total": len(mapping),
        "cases_total": len(all_cases),
        "distinct_cases": len(set(all_cases)),
        "_measured_entries": measured_entries,
        "_red_entries": red_entries,
        "_not_ran": not_ran,
        "mapping": mapping,
    }


def write_snapshot(snapshot: dict, out_path: Path) -> None:
    """落一份快照（**LF 行尾 + 无 BOM**, 与既有制品一致）。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )


def _main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="backend_case_evidence")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="从若干份 --timings-out 制品拼出一份快照")
    b.add_argument("--artifacts", nargs="+", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--measured-at", default="")
    b.add_argument("--commit", default="")
    b.add_argument("--note", default="")
    b.add_argument("--scope", default="")

    m = sub.add_parser("merge", help="打印合并视图的统计（诊断用）")
    m.add_argument("--out", default="")

    args = parser.parse_args(argv)

    if args.cmd == "build":
        snap = build_snapshot_from_artifacts(
            [Path(p) for p in args.artifacts],
            measured_at=args.measured_at,
            commit=args.commit,
            note=args.note,
            scope=args.scope,
        )
        write_snapshot(snap, Path(args.out))
        print(
            f"[evidence] 已落快照 {args.out}: 条目 {snap['entries_total']} / "
            f"用例 {snap['cases_total']} / 去重 {snap['distinct_cases']} / "
            f"没跑成 {len(snap['_not_ran'])}"
        )
        return 0

    if args.cmd == "merge":
        merged = load_evidence()
        labels = merged["mapping"]
        cases = [c for v in labels.values() for c in v["cases"]]
        print(f"[evidence] 合并视图: 标签 {len(labels)} / 用例记录 {len(cases)} / 去重 {len(set(cases))}")
        for item in merged["_labels_per_source"]:
            print(f"    {item['path']} → {item['labels']} 条标签")
        if args.out:
            write_snapshot({"mapping": labels}, Path(args.out))
            print(f"[evidence] 已落合并视图 {args.out}")
        return 0

    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main(sys.argv[1:]))
