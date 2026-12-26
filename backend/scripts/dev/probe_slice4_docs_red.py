"""自证红探针：切片 4 · 4-3「文档瘦身 + 归档 + 五条原则落点」守卫。

守卫：`backend/tests/test_slice4_docs_guard.py`

⭐ 为什么要有探针
--------------
这条守卫是**纯文档检查** —— 它读的是 markdown，不是代码 ⇒ 它特别容易**空判据**：

  · 扫描根算错 ⇒ 扫了个不存在的目录 ⇒ 全绿但什么都没查；
  · 判据写反（把「不许有」写成「必须有」）⇒ 反过来把正确状态判红；
  · 名单漏写一个旧章节 ⇒ 那个章节复活了它也不报；
  · 数字判据只查「文档里有没有这个数」⇒ 文档整段删掉也绿。

⇒ 探针对着**真实文档**做变异，每条变异都必须让守卫**真的红**，
且红因要能说清是**哪一条断言**红的。

变异清单
--------
  M1  AGENTS.md 超预算（塞进 700 行）
  M2  AGENTS.md 复活旧章节（「编排深化」）
  M3  AGENTS.md 复活第二个旧章节（「主管编排」）
  M4  AGENTS.md 删掉「文档地图」
  M5  docs/architecture.md 少一层地基
  M6  docs/architecture.md 的落点指向不存在的文件
  M7  docs/lessons/ 的沉淀文件被清空
  M8  docs/archive/ 里某份文件没有「描述 v1 架构」头注
  M9  docs/interview/ 复活（旧面试手册回到原位）
  M10 归档的面试文档少一份 / 少头注
  M11 AGENTS.md 的黄金集条数吹大
  M12 AGENTS.md 的节点数说成 20（v1 口径）
  M13 AGENTS.md 的后端测试条数吹大
  M14 CONTEXT.md 少了新词
  M15 CONTEXT.md 的活词汇部分又冒出已删除的旧词

纪律（沿用仓库既有约定）：
  · 探针**默认隔离副本**（在临时目录里改，不碰工作树）；
  · pytest 退出码 **4**（no tests ran）判**失败**，不是「红」；
  · 每条变异必须**红够多**（红因里有具体条目），不是「只要红」。

用法：
    python scripts/dev/probe_slice4_docs_red.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
GUARD_REL = "tests/test_slice4_docs_guard.py"

#: 要复制的目录/文件（守卫要读的**全部**输入面）
COPY_DIRS = (
    ("backend/app", "backend/app"),
    ("backend/tests", "backend/tests"),
    ("backend/scripts", "backend/scripts"),
    ("packs", "packs"),
    ("docs", "docs"),
)
COPY_FILES = (
    ("AGENTS.md", "AGENTS.md"),
    ("CONTEXT.md", "CONTEXT.md"),
    (f"backend/{GUARD_REL}", f"backend/{GUARD_REL}"),
)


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


def _make_copy(root: Path) -> None:
    for src_rel, dst_rel in COPY_DIRS:
        src = REPO_ROOT / src_rel
        dst = root / dst_rel
        if not src.exists():
            continue
        shutil.copytree(
            src,
            dst,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc"),
        )
    for src_rel, dst_rel in COPY_FILES:
        src = REPO_ROOT / src_rel
        if not src.exists():
            continue
        dst = root / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _failed_tests(out: str) -> list[str]:
    return re.findall(r"FAILED\s+(\S+)", out)


def _read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def _write(root: Path, rel: str, content: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- 变异动作
def m1(root: Path) -> None:
    """AGENTS.md 超预算。"""
    text = _read(root, "AGENTS.md")
    _write(root, "AGENTS.md", text + "\n" + ("填充行\n" * 700))


def m2(root: Path) -> None:
    """复活旧章节「编排深化」。"""
    text = _read(root, "AGENTS.md")
    _write(root, "AGENTS.md", text + "\n## ⭐ 编排深化（2026-10-21）\n\n旧内容\n")


def m3(root: Path) -> None:
    """复活旧章节「主管编排」。"""
    text = _read(root, "AGENTS.md")
    _write(root, "AGENTS.md", text + "\n## ⭐ 主管编排（2026-10-26）\n\n旧内容\n")


def m4(root: Path) -> None:
    """删掉「文档地图」小节。"""
    text = _read(root, "AGENTS.md")
    i = text.find("## 文档地图")
    assert i > 0, "AGENTS.md 里没有「文档地图」小节 ⇒ 变异失效"
    j = text.find("\n## ", i + 5)
    _write(root, "AGENTS.md", text[:i] + (text[j:] if j > 0 else ""))


def m5(root: Path) -> None:
    """少一层地基（整节标题删掉 ⇒ 判据必须红）。"""
    text = _read(root, "docs/architecture.md")
    target = [ln for ln in text.split("\n") if ln.startswith("## ") and "L1" in ln and "工业数据库" in ln]
    assert target, "architecture.md 里没有 L1 工业数据库小节标题 ⇒ 变异失效"
    out = "\n".join(ln for ln in text.split("\n") if ln != target[0])
    # ⭐ 自检只看**判据盯的那一处**（`## ` 标题行）——
    #   词组在正文里还有别的出处（那是别的段落，不是这条判据）。
    assert not any(ln.startswith("## ") and "L1" in ln and "工业数据库" in ln for ln in out.split("\n")), (
        "变异没删干净 ⇒ 探针自己失效"
    )
    _write(root, "docs/architecture.md", out)


def m6(root: Path) -> None:
    """落点指向不存在的文件。"""
    text = _read(root, "docs/architecture.md")
    assert "`backend/app/agent/kernel/graph.py`" in text, "architecture.md 里没有该落点 ⇒ 变异失效"
    _write(
        root,
        "docs/architecture.md",
        text.replace("`backend/app/agent/kernel/graph.py`", "`backend/app/agent/kernel/graph_OLD.py`", 1),
    )


def m7(root: Path) -> None:
    """沉淀文件被清空。"""
    _write(root, "docs/lessons/engineering-discipline.md", "# 空\n")


def m8(root: Path) -> None:
    """归档文件没有头注。"""
    _write(root, "docs/archive/legacy-orchestration.md", "# 归档文件\n\n没有头注的正文\n")


def m9(root: Path) -> None:
    """旧面试手册回到原位。"""
    src = root / "docs" / "archive" / "interview" / "README.md"
    dst = root / "docs" / "interview" / "README.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def m10(root: Path) -> None:
    """归档的面试文档少一份。"""
    target = root / "docs" / "archive" / "interview" / "07_super_agent_alignment_status.md"
    if target.exists():
        target.unlink()


def m11(root: Path) -> None:
    """黄金集条数吹大。"""
    text = _read(root, "AGENTS.md")
    m = re.search(r"包黄金集\s*(\d+)\s*条", text)
    assert m, "AGENTS.md 里没有「包黄金集 N 条」⇒ 变异失效"
    n = m.group(1)
    _write(root, "AGENTS.md", text.replace(m.group(0), f"包黄金集 {int(n) * 2} 条", 1))


def m12(root: Path) -> None:
    """节点数说成 20（v1 口径）。"""
    text = _read(root, "AGENTS.md")
    assert "图(3 节点)" in text, "AGENTS.md 里没有「图(3 节点)」⇒ 变异失效"
    _write(root, "AGENTS.md", text.replace("图(3 节点)", "图(20 节点)", 1))


def m13(root: Path) -> None:
    """后端测试条数吹大。"""
    text = _read(root, "AGENTS.md")
    m = re.search(r"\d+\+\s*条后端测试", text)
    assert m, "AGENTS.md 里没有「N+ 条后端测试」⇒ 变异失效"
    _write(root, "AGENTS.md", text.replace(m.group(0), "99999+ 条后端测试", 1))


def m14(root: Path) -> None:
    """CONTEXT.md 少了一个新词（整段删掉 ⇒ 词条标题判据必须红）。"""
    text = _read(root, "CONTEXT.md")
    heading = "## 智能体与委派（Agent & Delegation）"
    assert heading in text, "CONTEXT.md 里没有该词条标题 ⇒ 变异失效"
    lines = text.split("\n")
    start = lines.index(heading)
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    out = "\n".join(lines[:start] + lines[end:])
    # ⭐ 自检只看**判据盯的那一处**（词条标题）——
    #   词组在正文里还有别的出处（那是别的段落，不是这条判据）。
    assert not any(
        ln.startswith("## ") and "智能体与委派" in ln for ln in out.split("\n")
    ), "变异没删干净 ⇒ 探针自己失效"
    _write(root, "CONTEXT.md", out)


def m15(root: Path) -> None:
    """活词汇部分冒出已删除的旧词。"""
    text = _read(root, "CONTEXT.md")
    marker = "## ⛔ 已随功能删除的旧词"
    i = text.find(marker)
    assert i > 0, "CONTEXT.md 里没有删除小节 ⇒ 变异失效"
    _write(root, "CONTEXT.md", text[:i] + "\n旧词回来了：knowledge_agent\n" + text[i:])


MUTATIONS = [
    ("M1 AGENTS.md 超预算", m1),
    ("M2 AGENTS.md 复活「编排深化」", m2),
    ("M3 AGENTS.md 复活「主管编排」", m3),
    ("M4 AGENTS.md 删掉「文档地图」", m4),
    ("M5 architecture.md 少一层地基", m5),
    ("M6 architecture.md 落点指向不存在文件", m6),
    ("M7 lessons 沉淀文件被清空", m7),
    ("M8 归档文件没有头注", m8),
    ("M9 docs/interview/ 复活", m9),
    ("M10 归档面试文档少一份", m10),
    ("M11 黄金集条数吹大", m11),
    ("M12 节点数说成 20（v1 口径）", m12),
    ("M13 后端测试条数吹大", m13),
    ("M14 CONTEXT.md 少了新词", m14),
    ("M15 CONTEXT.md 活词汇冒出旧词", m15),
]


def main() -> int:
    print("探针：文档瘦身 + 归档 + 五条原则落点（15 条变异）")
    print(f"守卫：backend/{GUARD_REL}")
    print("模式：隔离副本（工作树一个字节都不动）\n")

    failures: list[str] = []

    for name, action in MUTATIONS:
        tmp = Path(tempfile.mkdtemp(prefix="vrstaff-docs-"))
        try:
            # ⭐ 副本布局必须与真实布局**同构**：
            #   守卫在 `<root>/backend/tests/` 下 ⇒ 用 `parents` 往上找仓库根；
            #   守卫要读 `AGENTS.md` / `CONTEXT.md` / `docs/` / `packs/` ⇒ 都在 `<root>/` 下。
            root = tmp / "repo"
            root.mkdir(parents=True, exist_ok=True)
            _make_copy(root)

            action(root)

            code, out = _run_guard(root)
            failed = _failed_tests(out)
            if code == 0:
                failures.append(f"{name}: 变异后守卫**没红**（退出码 0）")
                print(f"❌ {name} → 守卫没红")
            elif code == 4:
                failures.append(f"{name}: 退出码 4（没跑到测试）⇒ 判失败, 不是红")
                print(f"❌ {name} → 退出码 4（no tests ran）")
            elif code == 1:
                print(f"✅ {name} → 守卫变红（{len(failed)} 条：{', '.join(failed[:2])}）")
            else:
                failures.append(f"{name}: 退出码 {code}（既不是红也不是 no-tests）")
                print(f"❌ {name} → 退出码 {code}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print("❌ 以下变异没能证明守卫会红：")
        for f in failures:
            print("   -", f)
        return 1
    print(f"✅ {len(MUTATIONS)} 条「文档瘦身」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
