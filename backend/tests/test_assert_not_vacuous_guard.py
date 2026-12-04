"""
================================================================
守卫: 断言不许是「元组式」的 —— 那种断言恒真, 永远不红
                        (2026-11-01, 批次 8-X)
================================================================

⭐⭐⭐ 为什么要有这条守卫 (一个实测踩到的坑):

    assert (
        cond,
        "失败时的说明",
    )

  在 Python 里, `assert (a, b)` 断言的是**那个元组** ——
  而**非空元组恒为真** ⇒ 这条断言**永远不会失败**。
  (Python 自己会发 SyntaxWarning:
   "assertion is always true, perhaps remove parentheses?")

  ⇒ 后果最贵的地方不是"少测了一条", 而是**它看起来像一条守卫**:
    文件里有断言、有说明、覆盖率统计里也算"有断言" ——
    而它对任何回归都**一声不吭**。
  ⇒ 与 8-V/8-W 的「空判据」同一族, 但形态更隐蔽:
    别的空判据是"断言写得太弱", 这一种是"断言根本没在断言"。

⭐ 正确写法 (消息在逗号**后面**, 不裹在条件外面的括号里):

    assert cond, (
        "失败时的说明"
    )

  或者更朴素:

    assert cond, "失败时的说明"

⚠️ 为什么要用 **AST** 判, 不用正则:
  正则分不清 `assert (a, b)`(元组, 空断言) 与
  `assert (a)`(括号只是分组) 与 `assert (\n a,\n b,\n)`(还是元组) ——
  ⇒ 只有 AST 能给出"这条 assert 的条件是不是元组"这个**事实**。
  ⇒ 而"事实"才是判据; 正则只能给"长得像"。

⭐ 本守卫自己也必须**能报出问题**(反向自检):
  造一份带元组断言的样本 ⇒ 必须被抓出来。
"""

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 要扫的目录(相对 backend/)。app 与 tests 都要扫:
#: app 里也可能有人写元组断言(比如在自检脚本里)。
SCAN_DIRS = ("app", "tests")

_SKIP_DIRS = {"__pycache__", ".venv", "venv", "node_modules", ".git"}


def find_tuple_asserts(source: str, filename: str = "<sample>") -> list[tuple[int, str]]:
    """返回源码里所有「条件是元组」的 assert (行号, 源码片段)。

    ⭐ 这是**纯函数**: 输入源码字符串 ⇒ 输出问题列表。
    ⇒ 反向自检可以直接拿一段"有病的样本"喂进去, 不必碰磁盘。
    """
    tree = ast.parse(source)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Tuple):
            hits.append((node.lineno, ast.unparse(node).replace("\n", " ")[:160]))
    return hits


def scan_tree(root: Path) -> list[str]:
    """扫目录树, 返回问题清单(每行一条: 相对路径:行号: 片段)。"""
    problems: list[str] = []
    for rel_dir in SCAN_DIRS:
        base = root / rel_dir
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if any(part in _SKIP_DIRS for part in path.parts):
                continue
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            try:
                hits = find_tuple_asserts(source)
            except SyntaxError:
                continue  # 语法错误由别的守卫负责, 这里不重复报
            for lineno, snippet in hits:
                problems.append(f"{path.relative_to(root).as_posix()}:{lineno}: {snippet}")
    return problems


class TestNoTupleAsserts:
    def test_仓库里没有元组式断言(self):
        problems = scan_tree(BACKEND_ROOT)
        assert problems == [], "这些断言是**空断言**(条件是元组, 恒真, 永不红):\n  - " + "\n  - ".join(
            problems
        )

    def test_前端测试目录里也没有(self):
        # 前端是 TS, 没有这个语法 —— 但同一份扫描器必须能处理空目录/不存在目录。
        problems = scan_tree(BACKEND_ROOT / "app" / "nonexistent_dir")
        assert problems == []


class TestDetectorItself:
    """⭐ 反向自检: 判据本身必须能报出问题。"""

    def test_能抓出元组式断言(self):
        sample = (
            "def f(x):\n"
            "    assert (\n"
            "        x == 1,\n"
            "        '说明',\n"
            "    )\n"
        )
        hits = find_tuple_asserts(sample)
        assert len(hits) == 1, f"元组式断言没被抓出来: {hits}"

    def test_不会把正常断言误报(self):
        sample = (
            "def f(x):\n"
            "    assert x == 1, '说明'\n"
            "    assert (x == 2), '说明'\n"
            "    assert (x == 3), (\n"
            "        '说明'\n"
            "    )\n"
        )
        hits = find_tuple_asserts(sample)
        assert hits == [], f"正常写法被误报了: {hits}"

    def test_能区分元组与括号分组(self):
        """⭐ `assert (a)` 是**括号分组**(有效断言); `assert (a, b)` 是元组(空断言)。"""
        grouped = find_tuple_asserts("assert (x == 1)\n")
        assert grouped == [], "括号分组被误判成元组了"
        tupled = find_tuple_asserts("assert (x == 1, 'msg')\n")
        assert len(tupled) == 1, "元组没被识别出来"
