#!/usr/bin/env python
"""
「内核换身份 ⇒ SSE 下发 employee 事件」守卫的**自证红**探针（切片 4 · 4-9）。

为什么要写这个探针 —— 项目纪律：**每条新写的守卫都必须证明自己能红**。
一条「一绿就绿」的守卫不是保险，是**装饰**。

守卫：`backend/tests/test_chat_employee_event.py`

⭐ 变异必须**真的落地**且**语法合法**：
  · 只改注释里的措辞（性质还在）⇒ **打不到任何东西** ⇒ 那是 no-op 变异；
  · 变异后的代码必须**能跑起来的合法 Python** —— 语法错 ⇒ pytest 报 collection
    error ⇒ 退出码 **4 = no tests ran** ⇒ 那不是"红"，是**没跑到**（假红）。

⭐ 本探针默认跑在**隔离副本**里（临时目录；工作树一个字节都不动）。

用法:
    python backend/scripts/dev/probe_chat_employee_event_red.py
退出码:
    0 = 每条守卫都成功变红过一次（副本已删）
    4 = pytest no tests ran（**假红**，判失败）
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

#: 被测守卫文件（**相对副本根** —— 副本布局是 `<tmp>/backend/tests/...`）
GUARD_REL = "backend/tests/test_chat_employee_event.py"

#: 被测守卫文件（**相对 pytest 的 cwd** = 副本的 backend/）
GUARD_FILE = "tests/test_chat_employee_event.py"

#: 被变异的产品代码（相对副本根）
CHAT_REL = "backend/app/api/chat.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...] 或 ("NEW", 内容), 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "后端不再通告身份（⇒ 换身份那条必须红）",
        CHAT_REL,
        [(
            '                if "current_employee" in node_output:\n',
            "                if False:  # 变异: 不再通告身份\n",
        )],
        "TestEmployeeAnnouncement::test_identity_switch_emits_employee_event",
    ),
    (
        "通告了但名字写死（⇒ 名册口径那条必须红）",
        CHAT_REL,
        [(
            '        payload["display_name"] = view.display_name or employee_id\n',
            '        payload["display_name"] = "固定名字"  # 变异: 不读包的名册\n',
        )],
        "TestEmployeeAnnouncement::test_identity_switch_emits_employee_event",
    ),
    (
        "同一身份被反复通告（⇒ 只通告一次那条必须红）",
        CHAT_REL,
        [(
            "                    if _new_employee != _announced_employee:\n",
            "                    if True:  # 变异: 不去重\n",
        )],
        "TestEmployeeAnnouncement::test_same_identity_is_announced_once",
    ),
    (
        "切回主管时不发空 id（⇒ 清受理人那条必须红）",
        CHAT_REL,
        [(
            "                        yield _sse(\n"
            "                            _employee_payload(_new_employee, conversation_id, task_id)\n"
            "                        )\n",
            "                        if _new_employee:  # 变异: 空 id 不通告\n"
            "                            yield _sse(\n"
            "                                _employee_payload(_new_employee, conversation_id, task_id)\n"
            "                            )\n",
        )],
        "TestEmployeeAnnouncement::test_switch_back_to_chief_clears_the_employee",
    ),
    (
        "请求本来就带着 employee_id 却不通告（⇒ 首轮通告那条必须红）",
        CHAT_REL,
        [(
            '        _announced_employee = ""\n        if employee_id:\n',
            '        _announced_employee = ""\n        if False:  # 变异: 首轮不通告\n',
        )],
        "TestEmployeeAnnouncement::test_request_started_with_an_employee_announces_immediately",
    ),
    (
        "⭐ 忙闲判据放宽成「有非终态任务就算忙」（⇒ 等审批≠在忙那条必须红）",
        CHAT_REL,
        [(
            '        return "busy" if work_state == WORK_STATE_RUNNING else ""\n',
            '        return "busy" if counts else ""  # 变异: 放宽判据\n',
        )],
        "TestEmployeeBusyStatus::test_waiting_approval_is_not_busy",
    ),
    (
        "⭐ 没有在跑的活也硬造一个 status（⇒ 无活不画点那条必须红）",
        CHAT_REL,
        [(
            '        return "busy" if work_state == WORK_STATE_RUNNING else ""\n',
            '        return "busy" if work_state == WORK_STATE_RUNNING else "idle"  # 变异: 凭空造\n',
        )],
        "TestEmployeeBusyStatus::test_no_running_task_means_no_status",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ Windows 上偶发 `OSError: [Errno 22] Invalid argument` ——
       一次失败就把文件留在"被变异"的状态 ⇒ 写文件必须**重试到成功**,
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
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ 副本布局必须与**真实布局同构** ——
       否则守卫里的 `BACKEND_ROOT` 解析会落到别处,
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    ⚠️ `packs/` **必须**一起复制 —— 守卫断言「display_name 来自**包的名册**」
       ⇒ 少了 packs/ ⇒ 名册取不到 ⇒ 守卫「红」是因为**环境缺件**
       ⇒ 那是**假红**。
    """
    tmp = Path(tempfile.mkdtemp(prefix="chat_employee_event_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests"):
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
    if isinstance(payload, tuple) and payload and payload[0] == "NEW":
        if path.exists():
            raise RuntimeError(f"新建型变异的目标已存在: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_retry(path, payload[1].encode("utf-8"))
        return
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
    print("=" * 72)
    print("「换身份 ⇒ employee 事件」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes() if path.exists() else None
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            if original is not None:
                _write_bytes_retry(path, original)
            else:
                path.unlink(missing_ok=True)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            #   把它算成红 = 假红（比假绿更坏）。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif code in (4, 5):
                failures.append(f"{name}: pytest 退出码 {code}（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 {code}）")
                print(out[-1500:])
            elif case.split("::")[-1] not in out:
                failures.append(f"{name}: 变红了，但红的不是期望那条用例（期望 {case}）")
                print(f"[FAIL] {name} —— 红因指向了别的用例")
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
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「换身份 ⇒ employee 事件」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
