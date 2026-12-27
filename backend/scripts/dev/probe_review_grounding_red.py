#!/usr/bin/env python
"""「独立评审套件」守卫的**自证红**探针（质量闭环 M4，决策 D5 / D6 / D7 / D15）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
M4 给评审套件立了六条纪律，每一条都要单独证明「摘掉它，守卫会红」：

  · 证据落地过滤被关闭（所有问题都算落地）⇒ 剧本里那条编出来的 P0 会把用例判成
    禁止上线 ⇒ 离线档接线测试必须红 —— 放行的后果是评审员一句话就能否决好答案；
  · 空证据也算落地 ⇒ 没证据的问题混进结论 ⇒ `is_grounded` 那条必须红；
  · 结论策略里「落地 P0 ⇒ 禁止上线」被摘掉 ⇒ 评审员写「通过」就能放行 ⇒ 必须红；
  · 门禁对「评审未生效」视而不见 ⇒ 调用挂了也算通过 ⇒ 必须红；
  · 评审密钥回落执行侧 LLM_API_KEY ⇒「独立评审」变成被评的模型给自己打分 ⇒ 必须红；
  · 待审材料进了 system（注入边界被打破）⇒ 必须红。

⚠️ 变异必须破坏「**被测性质的逆命题**」：只改注释打不红任何东西 ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
⭐ 副本必须连 `backend/scripts/` 一起复制：离线档接线测试要 import
   `scripts.dev.fake_llm_server`（假 LLM）—— 少了它，测试红是因为环境缺件 ⇒ 假红。

用法：
    python backend/scripts/dev/probe_review_grounding_red.py
退出码：0 = 每条纪律都成功变红过一次（副本已删除）。
⚠️ 退出码 4（pytest no tests ran）= **假红**，判失败。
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

G = "backend/app/evaluation/review/grounding.py"
R = "backend/app/evaluation/review/runner.py"
C = "backend/app/evaluation/review/client.py"
U = "backend/app/evaluation/review/rubric.py"
K = "backend/app/evaluation/review/candidates.py"
T_GROUNDING = "tests/evaluation/test_review_grounding.py"
T_POLICY = "tests/evaluation/test_review_verdict_policy.py"
T_CLIENT = "tests/evaluation/test_review_client_refuses_fallback.py"
T_OFFLINE = "tests/evaluation/test_review_runner_offline.py"
T_CANDIDATE = "tests/evaluation/test_review_candidate_roundtrip.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "证据落地过滤被关闭（编出来的 P0 也算落地 ⇒ 用例被判禁止上线）",
        G,
        [
            (
                "        if is_grounded(issue.evidence, answer, tool_text):\n",
                "        if True:  # 变异: 落地过滤关闭\n",
            )
        ],
        f"{T_OFFLINE}::test_offline_run_wires_the_whole_chain",
    ),
    (
        "空证据也算落地（没证据的问题混进结论）",
        G,
        [
            (
                "    if not needle:\n        return False\n",
                "    if False:  # 变异: 空证据也算落地\n        return False\n",
            )
        ],
        f"{T_GROUNDING}::test_is_grounded_table",
    ),
    (
        "「落地 P0 ⇒ 禁止上线」被摘掉（评审员写通过就能放行）",
        R,
        [
            (
                "    if any(issue.severity == BLOCKING_SEVERITY for issue in grounded):\n",
                "    if False:  # 变异: 落地 P0 不再强制禁止上线\n",
            )
        ],
        f"{T_POLICY}::test_decide_verdict_table",
    ),
    (
        "门禁对「评审未生效」视而不见（调用挂了也算通过）",
        R,
        [
            (
                "    if failed:\n",
                "    if False:  # 变异: 评审未生效被当成通过\n",
            )
        ],
        f"{T_POLICY}::test_gate_vetoes_on_review_error",
    ),
    (
        "评审密钥回落执行侧 LLM_API_KEY（被评的模型给自己打分）",
        C,
        [
            (
                "        api_key=settings.REVIEW_LLM_API_KEY,\n",
                "        api_key=settings.REVIEW_LLM_API_KEY or settings.LLM_API_KEY,  # 变异: 回落\n",
            )
        ],
        f"{T_CLIENT}::test_never_borrows_executor_or_legacy_key",
    ),
    (
        "待审材料进了 system（注入边界被打破）",
        U,
        [
            (
                "    return [SystemMessage(content=REVIEW_SYSTEM_PROMPT), HumanMessage(content=human)]\n",
                '    return [SystemMessage(content=REVIEW_SYSTEM_PROMPT + str(case.get("answer") or "")), '
                "HumanMessage(content=human)]  # 变异: 待审材料进 system\n",
            )
        ],
        f"{T_POLICY}::test_untrusted_material_never_enters_system_message",
    ),
    (
        "候选用例直接写进黄金集（把模型的判断变成门禁判据 = 自证）",
        K,
        [
            (
                "    path.write_text(\n",
                "    path.write_text(  # 变异: 写黄金集\n",
            ),
            (
                '    document = build_candidate_document(review_payload, questions=questions)\n',
                "    document = build_candidate_document(review_payload, questions=questions)\n"
                "    golden = Path(__file__).resolve().parents[4] / "
                '"packs" / "equipment_ops" / "eval" / "golden.yaml"\n'
                "    if golden.exists():\n"
                '        golden.write_text("cases: []\\n", encoding="utf-8")\n',
            ),
        ],
        f"{T_CANDIDATE}::test_writing_candidates_never_touches_the_golden_set",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError；写失败必须当**致命**处理）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _run(nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            nodeid,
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
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ 副本布局必须与**真实布局同构**：`packs/`（包事实从包现算）与
       `backend/scripts/`（离线档要起假 LLM）都必须一起复制。
    """
    tmp = Path(tempfile.mkdtemp(prefix="review_grounding_red_"))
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
    src = REPO_ROOT / "packs"
    if src.is_dir():
        shutil.copytree(
            src,
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def _apply(root: Path, rel: str, payload) -> None:
    path = root / rel
    original = path.read_text(encoding="utf-8")
    mutated = original
    for old, new in payload:
        if old not in mutated:
            raise RuntimeError(f"锚点没找到（目标文件变了？）: {rel}\n{old!r}")
        mutated = mutated.replace(old, new, 1)
    if mutated == original:
        raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
    _write_bytes_retry(path, mutated.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异（如 '0,1'）")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("「独立评审套件」守卫 自证红探针（每条纪律都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes()
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd)
            _write_bytes_retry(path, original)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条判据没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「独立评审套件」纪律全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
