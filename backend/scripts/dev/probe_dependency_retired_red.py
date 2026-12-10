"""自证红探针：「退役的存储层依赖不许复活」守卫。

守卫：`backend/tests/test_dependency_contract_guard.py`

⭐ 为什么要有探针
--------------
切片 5.5 把 Milvus / SQLite 整体退役了（向量库并进 PostgreSQL/pgvector，
checkpointer 换成 AsyncPostgresSaver）。退役的判据是**"不在"**：

  · requirements.txt 里不许再出现 `pymilvus` / `chromadb` /
    `langgraph-checkpoint-sqlite` / `aiosqlite`；
  · 代码里不许再 import 它们。

「不在」型判据天生有两个假绿方向：

  · 守卫的退休名单写漏了某个包 ⇒ 那个包复活了它也不报；
  · 判据写成了"某个名字不在"而不是"该退休的名字都不在" ⇒
    换一个名字复活照样绿。

⇒ 探针对着**真实 requirements.txt 与产品代码**做变异，每条变异都必须让守卫
**真的红**，且红因要能说清是**哪一条断言**红的（不是"反正红了吧"）。

变异清单
--------
  M1 requirements 里复活 `pymilvus`（向量客户端）
  M2 requirements 里复活 `chromadb`（向量客户端）
  M3 requirements 里复活 `langgraph-checkpoint-sqlite`（SQLite saver）
  M4 requirements 里复活 `aiosqlite`（SQLite 异步驱动）
  M5 产品代码里复活 `import chromadb`（清单干净但代码还 import ⇒ 退役做了一半）

纪律（沿用仓库既有约定）：
  · 探针**默认隔离副本**（在临时目录里改，不碰工作树）；
  · pytest 退出码 **4**（no tests ran）判**失败**，不是「红」；
  · 每条变异必须**红够多**且**红因对得上**（断言输出里要能看到该退休包名）。

用法：
    python scripts/dev/probe_dependency_retired_red.py
    python scripts/dev/probe_dependency_retired_red.py --only M3
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
GUARD_REL = "tests/test_dependency_contract_guard.py"

#: 变异清单：(名字, 动作, 退休包名)
#:   action="req"  → 往 requirements.txt 里加回一行该发行名
#:   action="code" → 往产品代码里塞一个 import 该模块的文件
MUTATIONS: list[tuple[str, str, str]] = [
    ("M1 requirements 里复活 pymilvus", "req", "pymilvus"),
    ("M2 requirements 里复活 chromadb", "req", "chromadb"),
    ("M3 requirements 里复活 langgraph-checkpoint-sqlite", "req", "langgraph-checkpoint-sqlite"),
    ("M4 requirements 里复活 aiosqlite", "req", "aiosqlite"),
    ("M5 产品代码里复活 import chromadb", "code", "chromadb"),
]

#: 红因必须出现的片段（守卫的断言消息）⇒ 只判"红了"不算数
RED_REASON = "已退役的"


def _run_guard(root: Path) -> tuple[int, str]:
    """在**副本**里跑守卫，返回 (退出码, 输出)。"""
    py = BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    proc = subprocess.run(
        [
            str(py),
            "-m",
            "pytest",
            str(root / "backend" / GUARD_REL),
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(root / "backend"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _prepare(root: Path) -> None:
    """按守卫的定位方式摆出**同构**副本。

    ⚠️ 守卫用 `Path(__file__).resolve().parents[1]` 定位 BACKEND_ROOT，
    并按相对路径扫 `app/` `scripts/` `mcp_servers/` ⇒ 副本里必须保留同一布局，
    否则守卫会去扫**空目录** ⇒ 永远绿（探针假绿）。
    """
    backend = root / "backend"
    backend.mkdir(parents=True, exist_ok=True)
    for sub in ("app", "scripts", "mcp_servers"):
        src = BACKEND_ROOT / sub
        if src.is_dir():
            shutil.copytree(src, backend / sub, dirs_exist_ok=True)
    shutil.copy2(BACKEND_ROOT / "requirements.txt", backend / "requirements.txt")
    (backend / "tests").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKEND_ROOT / GUARD_REL, backend / GUARD_REL)


def _declared_lines(text: str) -> list[str]:
    """只取 requirements.txt 里**真正声明**的行（去注释、去空行）。

    ⚠️ 注释里可以随便提这些包名（"pymilvus is retired"）——
    守卫的 `_declared_distributions()` 同样跳过注释 ⇒ 判锚点必须用同一口径,
    否则会误判"包本来就在清单里"。
    """
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def _apply(root: Path, action: str, dist: str) -> None:
    backend = root / "backend"
    if action == "req":
        req = backend / "requirements.txt"
        text = req.read_text(encoding="ascii")
        assert not any(
            line.split("[", 1)[0].split(">")[0].split("<")[0].split("=")[0].strip()
            == dist
            for line in _declared_lines(text)
        ), f"锚点异常: {dist} 本来就在 requirements.txt 的声明里"
        req.write_text(text + f"\n{dist}>=1.0\n", encoding="ascii", newline="\n")
        return
    if action == "code":
        target = backend / "app" / "_probe_retired_import.py"
        target.write_text(
            f'"""退役依赖复活探针用（会被守卫判红）。"""\n\nimport {dist}\n',
            encoding="utf-8",
            newline="\n",
        )
        return
    raise SystemExit(f"未知动作: {action}")


def main() -> int:
    only = None
    if len(sys.argv) > 2 and sys.argv[1] == "--only":
        only = sys.argv[2]

    mutations = [m for m in MUTATIONS if only is None or only in m[0]]
    if not mutations:
        print(f"没有匹配的变异: {only}")
        return 2

    print(f"探针：退役的存储层依赖不许复活（{len(mutations)} 条变异）")
    print(f"守卫：backend/{GUARD_REL}")
    print("模式：隔离副本（工作树一个字节都不动）\n")

    failures: list[str] = []

    for name, action, dist in mutations:
        tmp = Path(tempfile.mkdtemp(prefix="vrstaff-dep-retired-"))
        try:
            root = tmp / "repo"
            _prepare(root)
            _apply(root, action, dist)

            code, out = _run_guard(root)
            if code == 0:
                failures.append(f"{name}: 变异后守卫**没红**（退出码 0）")
                print(f"❌ {name} → 守卫没红")
                continue
            if code == 4:
                failures.append(f"{name}: 退出码 4（没跑到测试）⇒ 判失败, 不是红")
                print(f"❌ {name} → 退出码 4（no tests ran）")
                continue
            if code != 1:
                failures.append(f"{name}: 退出码 {code}（既不是红也不是 no-tests）")
                print(f"❌ {name} → 退出码 {code}")
                continue
            if RED_REASON not in out:
                failures.append(
                    f"{name}: 守卫红了但**红因对不上**（输出里没有「{RED_REASON}」）"
                    f" ⇒ 可能红在别的断言上"
                )
                print(f"❌ {name} → 红因对不上")
                continue
            if dist not in out:
                failures.append(f"{name}: 红因里看不到被复活的包名 {dist}")
                print(f"❌ {name} → 红因里看不到 {dist}")
                continue
            print(f"✅ {name} → 守卫变红（红因含 {dist}）")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print("❌ 以下变异没能证明守卫会红：")
        for f in failures:
            print("   -", f)
        return 1
    print(f"✅ {len(mutations)} 条「退役依赖不许复活」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
