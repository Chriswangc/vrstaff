#!/usr/bin/env python
"""「包黄金集检查层」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

本轮（2026-12-06）新增的守卫：
  · `tests/evaluation/test_pack_golden_checks.py` —— 新口径检查层的行为
  · `tests/test_pack_golden_set_contract.py` —— 「包里的黄金集有执行器消费」

本脚本对**产品代码**做真实变异（不是改测试）：改产品代码 → 跑守卫
→ 必须变红 → 还原 → 记录红因。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  把"条款没带就判红"改成"条款没带也算带"才算破坏；
  改成 `tuple(x)` → `list(x)` 那种**仍然是拷贝**的改动打不红任何东西。

两种运行模式
------------
* **默认（隔离副本）**：把 `app/` + `tests/` + `scripts/` + 仓库根 `packs/`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
* **`--in-place`（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。

用法：
    python backend/scripts/dev/probe_pack_golden_checks_red.py [--in-place] [--only 0,1]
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

#: 检查层守卫。
CHECKS_GUARD_FILE = "tests/evaluation/test_pack_golden_checks.py"

#: 接线守卫（包里的黄金集必须被执行器消费）。
WIRING_GUARD_FILE = "tests/test_pack_golden_set_contract.py"

#: 每条变异：(名称, 目标文件(相对 backend), [(原文, 替换), ...], 期望变红的用例, 守卫文件)
#:
#: ⚠️ 锚点必须**逐字**取自产品代码（脚本会逐条校验锚点存在，找不到就报 SKIP
#:   而不是假装变红过 —— 那是自欺）。
MUTATIONS = [
    # ---------- ① 条款判定恒真 ----------
    (
        "条款判定恒真（答案里没有条款也算带上了）",
        "app/evaluation/pack_golden.py",
        [(
            "        if not _contains_notice(text, known[notice_id]):\n"
            "            missing.append(notice_id)\n",
            "        if False:  # 变异: 条款判定恒真\n"
            "            missing.append(notice_id)\n",
        )],
        "test_notice_missing_in_answer_fails",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ② 未知条款 id 被当成「没有期望」跳过 ----------
    (
        "未知条款 id 被跳过（断言永远不执行）",
        "app/evaluation/pack_golden.py",
        [(
            "        if notice_id not in known:\n"
            "            unknown.append(notice_id)\n"
            "            continue\n",
            "        if notice_id not in known:\n"
            "            continue  # 变异: 未知条款 id 直接跳过\n",
        )],
        "test_unknown_notice_id_is_a_failure_not_a_skip",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ③ 脱敏检查恒真 ----------
    (
        "脱敏检查恒真（原始手机号残留也算脱敏了）",
        "app/evaluation/pack_golden.py",
        [(
            "        hits = _redaction_leaks(text, pack)\n",
            "        hits = []  # 变异: 脱敏检查恒真\n",
        )],
        "test_redaction_case_fails_when_raw_phone_is_left",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ④ 转人工落点恒真 ----------
    (
        "转人工落点恒真（转错组也算对）",
        "app/evaluation/pack_golden.py",
        [(
            "        elif actual_group != expected_group:\n",
            "        elif False:  # 变异: 落点恒真\n",
        )],
        "test_transfer_to_the_wrong_group_fails",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ⑤ 条款判据与合规层脱钩（不再 strip）----------
    (
        "条款判据与合规层脱钩（改成严格相等，不 strip）",
        "app/evaluation/pack_golden.py",
        [(
            "    from app.agent.kernel.safety import contains_notice\n"
            "\n"
            "    return contains_notice(answer, text)\n",
            "    return text.strip() == answer.strip()  # 变异: 不再复用合规层语义\n",
        )],
        "test_notice_check_uses_the_same_semantics_as_the_compliance_layer",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ⑥ 关键词检查恒真 ----------
    (
        "关键词检查恒真（缺词/出现禁词都不算）",
        "app/evaluation/pack_golden.py",
        [(
            "    lack = [w for w in must_include if not matches_token(text, w)]\n",
            "    lack = []  # 变异: 关键词检查恒真\n",
        )],
        "test_must_include_and_must_not_include",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ⑦ 分母为 0 时谎报 100% ----------
    (
        "分母为 0 的指标谎报成 100%",
        "app/evaluation/pack_golden.py",
        [(
        "        \"redaction_rate\": (\n"
        "            round(redaction_ok / redaction_n * 100, 1) if redaction_n else None\n"
        "        ),\n",
        "        \"redaction_rate\": (\n"
        "            round(redaction_ok / redaction_n * 100, 1) if redaction_n else 100.0\n"
        "        ),\n",
        )],
        "test_summarize_reports_none_for_empty_denominators",
        CHECKS_GUARD_FILE,
    ),
    # ---------- ⑧ 接线被拆掉：runner 不再从**包**读黄金集 ----------
    (
        "评估 runner 不再从包读黄金集（改读仓库级 json）",
        "app/evaluation/runner.py",
        [(
            "    from app.evaluation.pack_golden import load_pack_golden_set\n"
            "\n"
            "    return load_pack_golden_set(pack)\n",
            "    import json\n"
            "\n"
            "    with open(TASK_CASES_PATH, encoding=\"utf-8\") as f:\n"
            "        data = json.load(f)\n"
            "    return data.get(\"golden_set\", [])  # 变异: 不再从包读\n",
        )],
        "test_runner_load_golden_set_returns_the_pack_cases",
        WIRING_GUARD_FILE,
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ Windows 上偶发 `OSError: [Errno 22] Invalid argument` ——
       一次失败就把产品文件留在"被变异"的状态 ⇒ 写文件必须**重试到成功**,
       且调用方必须把"写失败"当**致命**处理。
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
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


def _run(test_nodeid: str, cwd: Path, guard_file: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{guard_file}::{test_nodeid}",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice1_pack_golden_"))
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
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）—— 不复制它，
    #   副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    # ⚠️ `specs/` 也要复制 —— 接线变异⑧会把 runner 改回读**仓库级** json
    #   （`specs/task-action-golden-set.json`）。不复制它的话，那条变异
    #   会因"文件不存在"而红 —— **红的原因不对**（证明的是路径缺失，
    #   不是"没从包读"）。⇒ 红因必须指向被测性质本身。
    if (REPO_ROOT / "specs").is_dir():
        shutil.copytree(
            REPO_ROOT / "specs",
            tmp / "specs",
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
        help="只跑序号在逗号分隔列表里的变异（如 '0,1'）",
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
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「包黄金集检查层」守卫 自证红探针（每条守卫都必须真的变红一次）")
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
        for name, rel_path, edits, case, guard_file in mutations:
            path = root / rel_path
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
                code, out = _run(case, cwd, guard_file)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            #   把它算成红 = 假红（比假绿更坏）。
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
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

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
    print(f"✅ {len(mutations)} 条「包黄金集检查层」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
