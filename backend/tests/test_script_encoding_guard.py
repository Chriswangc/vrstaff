"""守卫：仓库脚本（.ps1 / .bat / .cmd）的**编码约定**可执行化。

================================================================
背景（2026-10-23 实测，Windows PowerShell 5.1）
================================================================
PS 5.1 读**无 BOM** 的 .ps1 时，按 **ANSI 代码页**解码（不是 UTF-8）
⇒ 注释里的中文字节会把**换行吃掉** ⇒ 紧跟其后的那条语句被并进注释
⇒ **该行不执行**，而且**完全不报错**（rc=0、stderr 空）。

本仓 `backend/scripts/dev/run_tests_safe.ps1` 就这样让
`$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')` 整行没执行
⇒ 日志路径里的时间戳是**空的**（`vrstaff_testsafe--<PID>.txt`）。

真实字节上的对照（`tests/test_script_encoding_guard.py` 里有同样的探针）：

    有 BOM ⇒ STAMP=[20261023-134148-314]
    无 BOM ⇒ STAMP=[]            ← 整行没执行，且不报错

================================================================
约定（与 AGENTS.md「start.bat 必须保持纯 ASCII」对齐）
================================================================
· `.bat` / `.cmd` ⇒ 必须**纯 ASCII 且无 BOM**
    · 有 BOM ⇒ cmd.exe 会把 BOM 当成第一条命令的一部分 ⇒ 直接报错；
    · 有非 ASCII ⇒ cmd.exe 按 OEM 代码页读，中文注释变乱码（且某些
      尾字节会让解析器吃掉下一行 —— 与 PS 5.1 同一族坑）。
· `.ps1` ⇒ **纯 ASCII（无 BOM）** 或 **UTF-8 BOM** 二选一；
    含非 ASCII 的 .ps1 **必须**带 BOM（纯 ASCII 无 BOM 也是安全的）。

⭐ 这条约定此前只是 AGENTS.md 里的一句**注释**（「必须保持纯 ASCII」）
⇒ 按项目自己的纪律（「注释里的数字/规则要么可执行、要么别写」），
   现在把它变成一条**会红的守卫**。

⚠️ 扫描范围 = **git 跟踪文件集合**（不是目录遍历）：
   目录遍历会把本机未入库的临时脚本也扫进来 ⇒ 假红 ⇒ 训练人忽略守卫。
   git 不可用时**响亮失败**（不静默跳过）—— 与「没有产物 ≠ 产物里没有」同源。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

SCRIPT_SUFFIXES = (".ps1", ".bat", ".cmd")
UTF8_BOM = b"\xef\xbb\xbf"

#: 必须存在的已知脚本（用于「扫描范围自证」）
KNOWN_SCRIPTS = (
    "start.bat",
    "backend/scripts/dev/run_tests_safe.ps1",
)

#: 行为层要测的那条生产语句
STAMP_LINE_MARKER = b"$stamp = (Get-Date)"

STAMP_RE = re.compile(r"STAMP=\[([^\]]*)\]")


def _tracked_files() -> list[str]:
    """返回 git 跟踪的文件列表（相对仓库根，正斜杠分隔）。

    ⚠️ git 不可用时**抛错**而不是回退成空集：空集会让后面的守卫
    "全部通过" ⇒ 扫不到任何东西的守卫**永远绿**（扫描范围自证）。
    """
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:  # pragma: no cover
        raise RuntimeError(
            f"无法枚举 git 跟踪文件（仓库根={REPO_ROOT}）：{exc!r}。"
            "守卫**拒绝**在扫描范围未知时给出'全部通过'的结论。"
        ) from exc
    out = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in out.split("\0") if p]


def _tracked_scripts() -> list[str]:
    return [p for p in _tracked_files() if p.lower().endswith(SCRIPT_SUFFIXES)]


def _has_bom(data: bytes) -> bool:
    return data[:3] == UTF8_BOM


def _is_pure_ascii(data: bytes) -> bool:
    return all(b < 128 for b in data)


def _ps_version_major() -> int | None:
    """返回 Windows PowerShell 的大版本号；拿不到返回 None。"""
    exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    if not Path(exe).exists():
        return None
    try:
        proc = subprocess.run(
            [exe, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.Major"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover
        return None
    m = re.search(r"(\d+)", proc.stdout or "")
    return int(m.group(1)) if m else None


# ==================================================================
# ① 扫描范围自证：范围本身坏掉时必须响亮
# ==================================================================
def test_scan_scope_reaches_the_known_scripts():
    """扫描范围自证：`git ls-files` 必须真的覆盖到已知脚本。

    这条堵的是"扫描范围写错 → 扫不到任何东西 → 守卫永远绿"。
    """
    tracked = set(_tracked_files())
    scripts = set(_tracked_scripts())

    assert scripts, "跟踪文件里一个脚本都没有 —— 扫描范围机制坏了，守卫会永远绿"
    for rel in KNOWN_SCRIPTS:
        assert rel in tracked, f"已知脚本 {rel} 不在 git 跟踪集合里 —— 扫描范围坏了"
        assert rel in scripts, f"已知脚本 {rel} 没被识别成脚本 —— 后缀筛选坏了"


# ==================================================================
# ② 静态层：编码规则（跨平台）
# ==================================================================
def test_tracked_scripts_follow_the_encoding_rules():
    """每个被跟踪的脚本要么纯 ASCII 无 BOM，要么（.ps1）带 UTF-8 BOM。"""
    offenders: list[str] = []
    for rel in _tracked_scripts():
        data = (REPO_ROOT / rel).read_bytes()
        has_bom = _has_bom(data)
        pure_ascii = _is_pure_ascii(data)
        suffix = Path(rel).suffix.lower()

        if suffix in (".bat", ".cmd"):
            if has_bom:
                offenders.append(
                    f"{rel}: .bat/.cmd **不能有 BOM** —— cmd.exe 会把 BOM 当成"
                    "第一条命令的一部分 ⇒ 直接报错"
                )
            if not pure_ascii:
                offenders.append(
                    f"{rel}: .bat/.cmd 必须是**纯 ASCII**（含中文注释会被 OEM "
                    "代码页读成乱码，某些尾字节还会吃掉下一行）"
                )
            continue

        # .ps1：纯 ASCII 无 BOM ✅ / 带 BOM ✅ / 有非 ASCII 却无 BOM ❌
        if pure_ascii and not has_bom:
            continue
        if has_bom:
            try:
                data[3:].decode("utf-8")
            except UnicodeDecodeError as exc:
                offenders.append(f"{rel}: 声称是 UTF-8 BOM，但正文不是合法 UTF-8：{exc}")
            continue
        offenders.append(
            f"{rel}: 含非 ASCII 字符却**没有 UTF-8 BOM** —— Windows PowerShell 5.1 "
            "会按 ANSI 代码页解码 ⇒ 中文注释会吃掉下一行 ⇒ 该行不执行且不报错"
        )

    assert not offenders, "脚本编码约定被破坏：\n  - " + "\n  - ".join(offenders)


# ==================================================================
# ③ 行为层：真实脚本的 stamp 行**确实执行了**（Windows 才有意义）
# ==================================================================
@pytest.mark.skipif(sys.platform != "win32", reason="PS 5.1 的 ANSI 读取行为是 Windows 专属")
def test_real_safe_script_stamp_line_actually_executes(tmp_path):
    """用**真实脚本字节**切片跑一遍，断言 stamp 行真的执行了。

    ⭐ 切片是**逐字节**的（原样保留 BOM 状态）⇒ 这是在测**生产那一行**，
    不是测一个重写过的替身。

    同时做一次**反向敏感性自检**：把 BOM 去掉后 stamp 必须为空
    ⇒ 证明这个探针**确实能分辨**有没有 BOM（否则它就是个永远绿的摆设）。
    反向断言只在 PS 5.1 上成立（PS 7 默认按 UTF-8 读，本来就没这个坑）。
    """
    major = _ps_version_major()
    if major is None:  # pragma: no cover
        pytest.skip("拿不到 Windows PowerShell 版本")

    src = REPO_ROOT / "backend" / "scripts" / "dev" / "run_tests_safe.ps1"
    raw = src.read_bytes()

    idx = raw.find(STAMP_LINE_MARKER)
    assert idx >= 0, f"{src} 里找不到 stamp 行 —— 脚本结构变了，探针失效"
    end = raw.find(b"\n", idx)
    assert end >= 0, "stamp 行没有换行结尾 —— 脚本结构变了，探针失效"
    head = raw[: end + 1]
    probe_tail = b'Write-Output "STAMP=[$stamp]"\n'

    exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

    def _run(data: bytes, name: str) -> str:
        f = tmp_path / name
        f.write_bytes(data + probe_tail)
        proc = subprocess.run(
            [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        assert proc.returncode == 0, f"{name} 跑失败：{proc.stderr!r}"
        m = STAMP_RE.search(proc.stdout or "")
        assert m, f"{name} 没打印 STAMP=...：{(proc.stdout or '').strip()!r}"
        return m.group(1)

    stamp = _run(head, "with_bom.ps1")
    assert stamp.strip(), (
        "真实脚本的 stamp 行**没有执行**（时间戳为空）—— "
        "PS 5.1 按 ANSI 解码把中文注释后的那一行吞掉了"
    )

    if major <= 5:
        # 反向敏感性自检：没有 BOM ⇒ 该行不执行 ⇒ stamp 为空
        stripped = head[3:] if _has_bom(head) else head
        stamp_no_bom = _run(stripped, "without_bom.ps1")
        assert not stamp_no_bom.strip(), (
            "去掉 BOM 后 stamp 竟然还是非空 —— 说明这台机器上的 PowerShell "
            "不再按 ANSI 读无 BOM 文件 ⇒ 本守卫的行为层探针**失去分辨力**"
            "（它会永远绿），需要重新设计判据"
        )
