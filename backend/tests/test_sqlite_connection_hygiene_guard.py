"""
================================================================
守卫: SQLite 连接**不许**开了不关（切片 4 · 4-7 新）
================================================================
目标: `app/` 里凡是**自己开连接**的函数，都必须**关掉它**。

⭐ 为什么要有这条守卫（2026-12-08 实测挖到的真缺陷）
-------------------------------------------------------
`app/api/conversation.py::_ConnMgr.ensure_db()` 长这样（**修复前**）：

    def ensure_db(self):
        conn = self.connect()
        if self._initialized:
            return              # ← ⚠️ 提前 return，**conn 没关**
        init_db(conn)
        ...
        conn.close()           # ← 只有正常路径关

⇒ `_initialized` 为真之后（也就是**第一次之后的所有调用**）
⇒ 每次 `ensure_db()` 都**漏一个连接** ⇒ `get_db()` 每次都漏
⇒ 后果有两层：
  ① **Windows 上文件被锁** ⇒ 临时库删不掉 ⇒
     `app/actions/resume.py` 的 `__main__` 自检**在报出结论之前就崩**
     ⇒ 跑它的人只看到一段 traceback ⇒ **死剧本**（跑它比不跑更误导）；
  ② **生产级资源泄漏** ⇒ 每个碰库的请求漏一个连接/句柄。

⚠️ 「函数体里出现过 close」这种判据**抓不到**它（那条 close 明明在函数体里，
  只是只覆盖了一半路径）⇒ ⇒ 本守卫用**行为判据**：
  **两条调用路径各自开出来的连接，必须都已经关闭**。

⚠️⚠️ 2026-12-08 探针实测抓到的**假绿**（本守卫自己差点是装饰）：
  `_ConnMgr.connect()` 在**路径变化时会把 `_initialized` 置回 False** ⇒
  ⇒ 只 monkeypatch `_initialized=True` 再调 `ensure_db()`，
     那条 `if self._initialized: return` **根本没被走到**
     ⇒ 测的还是正常路径 ⇒ 变异「提前 return 不关连接」**照样绿**
  ⇒ ⇒ 所以本守卫改成**连续调两次**：
     第一次建表（把 `_conn_path` 与 `_initialized` 都立起来），
     第二次才真的走**提前 return 那条路**。

判据：
  **R1** `ensure_db()` 的**两条路径**（首次 / 已初始化后再调）——
      它自己开出来的连接**必须已经关闭**（`execute` 抛 `ProgrammingError` 即已关）。
  **R2** AST 兜底：`ensure_db` 必须用 **`try/finally`** 把连接关掉
      （⇒ 任何一条新加的 early return 都自动被 finally 覆盖）。
  **R3** 反向自检：R1 的夹具**真的拦到了连接**（记录到的连接数 ≥ 1）
      —— 否则 monkeypatch 失效会让 R1 **恒绿**（那就不是守卫，是许愿）。

⚠️ 这些用例必须能**变红**才算有效守卫
  · 把 close 去掉 ⇒ R1（首次）红
  · 把 close 挪成「只有正常路径关」（= 修复前的形状）⇒ R1（再次调用）红
  · 把 close 放进 try 体（不在 finally）⇒ R2 红
（探针：`backend/scripts/dev/probe_sqlite_connection_hygiene_red.py`）
"""

from __future__ import annotations

import ast
import sqlite3
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api import conversation as conv  # noqa: E402


def _recorded_connections(monkeypatch) -> list[sqlite3.Connection]:
    """装一个探针：记录 `ensure_db` 自己开出来的连接。

    ⚠️ 必须替换**实例上的** `connect`（`_ConnMgr.connect`），
      因为 `ensure_db` 调的是 `self.connect()`。
    """
    opened: list[sqlite3.Connection] = []
    original = conv._ConnMgr.connect

    def _spy(self):  # type: ignore[no-untyped-def]
        conn = original(self)
        opened.append(conn)
        return conn

    monkeypatch.setattr(conv._ConnMgr, "connect", _spy)
    return opened


def _is_closed(conn: sqlite3.Connection) -> bool:
    """连接是否已关闭（关闭后再 execute 会抛 ProgrammingError）。"""
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    except sqlite3.Error:  # pragma: no cover - 其它 sqlite 错误也算「没在用」
        return True
    return False


# ============================================================
# R1: 两条路径各自开出来的连接都必须已关闭
# ============================================================


def test_ensure_db_closes_the_connection_it_opens(monkeypatch):
    """首次调用（建表那条路）开的连接必须已关闭。"""
    opened = _recorded_connections(monkeypatch)
    # ⚠️ `_initialized` 是**实例**属性（`_ConnMgr.__init__` 里建的）⇒ 必须改实例。
    monkeypatch.setattr(conv._conn_mgr, "_initialized", False, raising=False)
    conv._conn_mgr.ensure_db()
    assert opened, "探针没拦到连接 ⇒ 下面的断言是**恒真**（守卫成了许愿）"
    assert all(_is_closed(c) for c in opened), (
        "ensure_db() 开出来的连接没有关闭 ⇒ 每调一次漏一个连接"
        "（Windows 上文件被锁 ⇒ 临时库删不掉；生产上句柄堆积）"
    )


def test_ensure_db_closes_connection_on_the_already_initialized_path(monkeypatch):
    """⭐ **第二次**调用（`_initialized` 已为真 ⇒ 提前 return 那条路）也必须关。

    ⚠️ 这正是 2026-12-08 修掉的那条路：修复前它 `return` 之前**不关连接**
    ⇒ 第一次调用看不出来，**第二次之后每次都漏**。
    ⇒ 只测第一次 ⇒ 守卫会绿 ⇒ 那条缺陷就白修了。

    ⭐ 为什么必须**连着调两次**（而不是把 `_initialized` 硬设成 True）：
      `_ConnMgr.connect()` 在**路径变化时会把 `_initialized` 置回 False**
      ⇒ 硬设 True 之后调 `ensure_db()`，`connect()` 先把它打回 False
      ⇒ `if self._initialized: return` **根本没被走到**
      ⇒ 测的其实是正常路径 ⇒ 探针的变异「提前 return 不关连接」会**照样绿**
      ⇒ 守卫就成了装饰。
      ⇒ 改成「第一次建表 + 第二次走提前 return」⇒ 那条路**真的被走到**。
    """
    opened = _recorded_connections(monkeypatch)
    # 第一次：建表那条路（顺带把 `_conn_path` / `_initialized` 立起来）
    monkeypatch.setattr(conv._conn_mgr, "_initialized", False, raising=False)
    conv._conn_mgr.ensure_db()
    assert opened, "探针没拦到连接 ⇒ 下面的断言是**恒真**（守卫成了许愿）"

    # ⚠️ 断言「第二次确实走提前 return 那条路」——
    #   `_initialized` 为真 **且** 路径没变（否则 connect() 会把它打回 False）
    assert conv._conn_mgr._initialized is True, (
        "第一次调用没把 `_initialized` 立起来 ⇒ 第二次不会走「提前 return」那条路"
        "⇒ 本用例测的不是想测的那条路（守卫会假绿）"
    )
    assert conv._conn_mgr._conn_path == conv.settings.SQLITE_PATH, (
        "`_conn_path` 没跟上当前路径 ⇒ 第二次调用时 connect() 会把 `_initialized` "
        "打回 False ⇒ 又回到正常路径 ⇒ 守卫会假绿"
    )

    # 第二次：⭐ 提前 return 那条路（= 2026-12-08 修掉的那条）
    conv._conn_mgr.ensure_db()
    assert len(opened) >= 2, (
        f"第二次调用没有开新连接（记录到 {len(opened)} 个）⇒ "
        "夹具没记录到「提前 return」那条路的连接 ⇒ 守卫是装饰"
    )
    assert all(_is_closed(c) for c in opened), (
        "ensure_db() 在「已初始化 ⇒ 提前 return」那条路上**没关连接** ⇒ "
        "每次 get_db() 都漏一个连接"
    )


# ============================================================
# R2: AST 兜底 —— 必须用 try/finally 关（early return 也被覆盖）
# ============================================================


def test_ensure_db_closes_in_a_finally_block():
    """静态兜底：`ensure_db` 必须把 close 放进 `finally`。

    ⭐ 为什么不能只靠 R1（行为）：行为判据只覆盖**今天这两条路**；
      明天有人加一条 early return ⇒ R1 不覆盖 ⇒ 缺陷又回来了。
      ⇒ 「用 finally 关」是**结构性**约束：新加的 return 自动被覆盖。
    """
    source = (BACKEND_ROOT / "app" / "api" / "conversation.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    func = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "_ConnMgr":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "ensure_db":
                    func = item
    assert func is not None, "app/api/conversation.py 里找不到 `_ConnMgr.ensure_db`（文件被改了？）"

    finally_closes = False
    for node in ast.walk(func):
        if not isinstance(node, ast.Try):
            continue
        for handler in node.finalbody:
            for sub in ast.walk(handler):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "close"
                ):
                    finally_closes = True
    assert finally_closes, (
        "`_ConnMgr.ensure_db` 没有在 `finally` 里关闭连接 ⇒ "
        "任何一条 early return 都会漏连接（2026-12-08 那条缺陷的形状）"
    )
