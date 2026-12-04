"""
================================================================
模块名: test_ddl_single_source_guard.py
作用: 守住 `user_roles` 的 DDL **全仓唯一**, 且实际建出来的约束是强的
级别: L0 单元测试
================================================================

真实隐患 (2026-10-17 修):

  `user_roles` 这张表曾有三份 `CREATE TABLE IF NOT EXISTS`, 分散在
  user_repo.py:88 / user_repo.py:160 / api/admin.py:67, 且**内容不同** ——
  get_user_roles 那份漏了 NOT NULL:

      user_repo.py:88    user_id TEXT NOT NULL, role_id TEXT NOT NULL
      user_repo.py:160   user_id TEXT,         role_id TEXT          ← 弱
      admin.py:67        user_id TEXT NOT NULL, role_id TEXT NOT NULL

  麻烦不在于文本不同, 而在于 `CREATE TABLE IF NOT EXISTS` 遇到已存在的表
  是**静默 no-op**。谁先跑谁定 schema → 同一个"全新库", 首次请求打到登录
  接口还是打到管理接口, 拿到的列约束**可能不同**, 而两种都能正常跑。

  这类缺陷的特征与"类型对不齐"同族: 不报错、不崩、功能可用, 但系统
  安静地停在某个**没人选择过**的状态上。

项目在角色名 / 意图名 / 端口号上都守住了单一真相源, DDL 之前漏在了
同一标准之外。本测试把这条标准补上。
"""

import sqlite3

import pytest
from app.auth.user_repo import _USER_ROLES_SCHEMA, _ensure_user_roles_table
from app.config import settings


class TestSchemaIsSingleSource:
    """⭐ 核心守卫: app/ 下不得再出现第二份 user_roles 的 DDL。"""

    def test_no_duplicate_ddl_in_app_tree(self):
        """
        扫描 backend/app 下所有 .py, 除 user_repo.py 的唯一定义外,
        不得再出现 user_roles 的 CREATE TABLE。

        为什么不只查 get_user_roles 一个函数: 缺陷的本质是
        "同表多副本", 任何新文件都可能是下一个副本 —— 必须按**表名**扫全树。
        """
        import re
        from pathlib import Path

        app_root = Path(__file__).resolve().parents[1] / "app"
        pattern = re.compile(
            r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+user_roles", re.IGNORECASE
        )
        offenders = []
        for py in app_root.rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            if not pattern.search(text):
                continue
            # 唯一定义处: 模块级 _USER_ROLES_SCHEMA 常量本身
            if py.name == "user_repo.py" and "_USER_ROLES_SCHEMA =" in text:
                # 仍要确认文件里只有**一处**该 DDL 文本
                assert len(pattern.findall(text)) == 1, (
                    "user_repo.py 里出现了多份 user_roles DDL —— "
                    "唯一定义必须只有 _USER_ROLES_SCHEMA 一个出处"
                )
                continue
            offenders.append(py.relative_to(app_root).as_posix())

        assert not offenders, (
            "user_roles 的 DDL 出现了第二份出处: "
            f"{offenders} —— 请 import auth.user_repo._USER_ROLES_SCHEMA "
            "或调 _ensure_user_roles_table(), 不要就地再写一份"
        )

    def test_admin_uses_the_shared_ensure(self):
        """api/admin.py 必须走共享入口, 而不是自己建表。"""
        from pathlib import Path

        admin = (
            Path(__file__).resolve().parents[1] / "app" / "api" / "admin.py"
        ).read_text(encoding="utf-8")
        assert "_ensure_user_roles_table" in admin, \
            "admin.py 应 import 并调用共享的 _ensure_user_roles_table"
        assert "CREATE TABLE IF NOT EXISTS user_roles" not in admin, \
            "admin.py 里仍有就地 DDL 副本"

    def test_schema_is_declared_not_null(self):
        """
        钉住约束本身: NOT NULL 是这次收敛的**实质内容**。
        漏了它, 收敛就只是搬了个代码位置, 没有改变任何东西。
        """
        assert "user_id TEXT NOT NULL" in _USER_ROLES_SCHEMA
        assert "role_id TEXT NOT NULL" in _USER_ROLES_SCHEMA
        assert "PRIMARY KEY (user_id, role_id)" in _USER_ROLES_SCHEMA


class TestActualSchemaOnDisk:
    """
    ⭐ 文本对了不代表库里的表对了 —— `IF NOT EXISTS` 是静默 no-op,
    存量库可能早就是弱约束版本。所以必须真的建一次库、真的读回来验。
    """

    @pytest.fixture
    def fresh_db(self, tmp_path, monkeypatch):
        path = tmp_path / "conv.db"
        monkeypatch.setattr(settings, "SQLITE_PATH", str(path))
        return path

    def test_ensure_creates_not_null_columns(self, fresh_db):
        _ensure_user_roles_table()
        conn = sqlite3.connect(str(fresh_db))
        try:
            cols = {
                row[1]: row for row in conn.execute("PRAGMA table_info(user_roles)")
            }
        finally:
            conn.close()

        assert set(cols) == {"user_id", "role_id"}, f"列不对: {set(cols)}"
        assert cols["user_id"][3] == 1, "user_id 必须是 NOT NULL"
        assert cols["role_id"][3] == 1, "role_id 必须是 NOT NULL"

    def test_idempotent_second_call(self, fresh_db):
        """重复调用不得抛错 (幂等是这些 ensure_* 的基本契约)。"""
        _ensure_user_roles_table()
        _ensure_user_roles_table()
        conn = sqlite3.connect(str(fresh_db))
        try:
            cols = conn.execute("PRAGMA table_info(user_roles)").fetchall()
        finally:
            conn.close()
        assert len(cols) == 2

    def test_reuses_caller_connection(self, fresh_db):
        """传入 conn 时不得另开连接 —— 否则会切断调用方的事务边界。"""
        conn = sqlite3.connect(str(fresh_db))
        try:
            _ensure_user_roles_table(conn)
            conn.execute(
                "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                ("u1", "r1"),
            )
            # 不 commit 也能在同一连接读到 → 证明是同一个连接
            row = conn.execute(
                "SELECT role_id FROM user_roles WHERE user_id = ?", ("u1",)
            ).fetchone()
        finally:
            conn.close()
        assert row == ("r1",)

    def test_null_role_id_rejected(self, fresh_db):
        """
        ⭐ 弱约束版本的**行为差异**所在: NOT NULL 存在时
        空 role_id 会被数据库挡下, 而不是悄悄写进去。
        """
        _ensure_user_roles_table()
        conn = sqlite3.connect(str(fresh_db))
        try:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    ("u1", None),
                )
        finally:
            conn.close()


class TestGuardCanGoRed:
    """
    ⭐ 变异验证: 直接构造"弱约束副本"这个历史缺陷, 断言它必然被抓住。

    这条不跑产品代码, 而是把**曾经的 bug 形态**重新造一遍, 证明
    第 2 节的断言对它是红的 —— 否则守卫只是"当前实现碰巧对"。
    """

    def test_weak_schema_would_be_caught(self):
        weak = (
            "CREATE TABLE IF NOT EXISTS user_roles "
            "(user_id TEXT, role_id TEXT, PRIMARY KEY (user_id, role_id))"
        )
        # 断言 1: 文本断言对它是红的
        assert "user_id TEXT NOT NULL" not in weak
        with pytest.raises(AssertionError):
            assert "user_id TEXT NOT NULL" in weak

    def test_missing_not_null_really_allows_null(self, tmp_path):
        """
        量化这条缺陷的实际影响面: 弱 schema **真的**能写入空 role_id,
        强 schema 不能。这不是假设, 是当场建两个库验出来的。
        """
        weak_db = tmp_path / "weak.db"
        strong_db = tmp_path / "strong.db"

        conn = sqlite3.connect(str(weak_db))
        conn.execute(
            "CREATE TABLE user_roles (user_id TEXT, role_id TEXT, "
            "PRIMARY KEY (user_id, role_id))"
        )
        weak_ok = True
        try:
            conn.execute(
                "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                ("u1", None),
            )
        except sqlite3.IntegrityError:
            weak_ok = False
        conn.close()

        conn = sqlite3.connect(str(strong_db))
        conn.executescript(_USER_ROLES_SCHEMA)
        strong_ok = True
        try:
            conn.execute(
                "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                ("u1", None),
            )
        except sqlite3.IntegrityError:
            strong_ok = False
        conn.close()

        assert weak_ok is True, "弱 schema 竟挡住了空值, 与前提不符"
        assert strong_ok is False, "强 schema 必须挡住空 role_id"
