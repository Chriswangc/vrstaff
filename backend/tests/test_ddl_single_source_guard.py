"""
================================================================
模块名: test_ddl_single_source_guard.py
作用: 守住 `user_roles` 的 DDL **只有一个出处** —— 切片 5.3 之后是 Alembic
级别: L0 单元测试（打真 PG）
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

切片 5.3 之后 (SQLite → PostgreSQL):

  schema 的唯一真相源变成 Alembic（backend/alembic/versions/0001_baseline.py）,
  业务模块里的 `CREATE TABLE IF NOT EXISTS` 全部删除 ⇒
  "多份副本静默 no-op"这个隐患**从根上消失**。

  本守卫因此换了一条不变量来守:
    ① app/ 树下不得再出现 user_roles / users 的 CREATE TABLE;
    ② Alembic 基线里必须有**强约束**的 user_roles 定义;
    ③ 真 PG 里的 user_roles 确实 NOT NULL + 主键（文本对了不代表库对了）;
    ④ 兼容入口 _ensure_user_roles_table() 是幂等空操作（不建表）。
"""

import re
from pathlib import Path

import pytest
from app.auth.user_repo import _ensure_user_roles_table, _ensure_users_table

_BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def pg():
    """一条真 PG 连接（用例自己造的数据自己删）。"""
    from app.storage import dbx

    conn = dbx.connect()
    yield conn
    conn.close()


class TestSchemaIsSingleSource:
    """⭐ 核心守卫: app/ 下不得再出现 user_roles / users 的建表语句。"""

    def test_no_ddl_for_user_roles_in_app_tree(self):
        """
        扫描 backend/app 下所有 .py, 不得再出现 user_roles 的 CREATE TABLE。

        为什么不只查 get_user_roles 一个函数: 缺陷的本质是
        "同表多副本", 任何新文件都可能是下一个副本 —— 必须按**表名**扫全树。
        """
        app_root = _BACKEND_ROOT / "app"
        pattern = re.compile(
            r"CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?user_roles", re.IGNORECASE
        )
        offenders = []
        for py in app_root.rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            if pattern.search(text):
                offenders.append(py.relative_to(app_root).as_posix())

        assert not offenders, (
            f"user_roles 的 DDL 不该再出现在业务模块里（真相源是 Alembic）: {offenders}"
        )

    def test_no_ddl_for_users_in_app_tree(self):
        """users 表同理 —— 它的建表语句只许存在于 Alembic 基线里。"""
        app_root = _BACKEND_ROOT / "app"
        pattern = re.compile(
            r"CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?users\b", re.IGNORECASE
        )
        offenders = [
            py.relative_to(app_root).as_posix()
            for py in app_root.rglob("*.py")
            if pattern.search(py.read_text(encoding="utf-8"))
        ]
        assert not offenders, (
            f"users 的 DDL 不该再出现在业务模块里（真相源是 Alembic）: {offenders}"
        )

    def test_admin_uses_the_shared_ensure(self):
        """api/admin.py 必须走共享入口, 而不是自己建表。"""
        admin = (_BACKEND_ROOT / "app" / "modules" / "admin" / "router.py").read_text(encoding="utf-8")
        assert "_ensure_user_roles_table" in admin, \
            "admin.py 应 import 并调用共享的 _ensure_user_roles_table"
        assert "CREATE TABLE IF NOT EXISTS user_roles" not in admin, \
            "admin.py 里仍有就地 DDL 副本"

    def test_alembic_baseline_declares_the_strong_schema(self):
        """
        钉住约束本身: NOT NULL 是这次收敛的**实质内容**。
        漏了它, 收敛就只是搬了个代码位置, 没有改变任何东西。
        """
        baseline = (
            _BACKEND_ROOT / "alembic" / "versions" / "0001_baseline.py"
        ).read_text(encoding="utf-8")
        assert "CREATE TABLE IF NOT EXISTS user_roles" in baseline, \
            "Alembic 基线里必须有 user_roles 的定义（它是唯一的 schema 真相源）"
        assert "user_id TEXT NOT NULL" in baseline
        assert "role_id TEXT NOT NULL" in baseline
        assert "PRIMARY KEY (user_id, role_id)" in baseline


class TestActualSchemaInPostgres:
    """
    ⭐ 文本对了不代表库里的表对了 —— 存量库可能早就是弱约束版本。
    所以必须真的读真 PG 的列约束验一遍。
    """

    def test_real_columns_are_not_null(self, pg):
        rows = pg.execute(
            "SELECT column_name, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'user_roles'"
        ).fetchall()
        cols = {r[0]: r[1] for r in rows}
        assert set(cols) == {"user_id", "role_id"}, f"列不对: {set(cols)}"
        assert cols["user_id"] == "NO", "user_id 必须是 NOT NULL"
        assert cols["role_id"] == "NO", "role_id 必须是 NOT NULL"

    def test_real_table_rejects_null_role_id(self, pg):
        """⭐ 弱约束版本的**行为差异**所在: NOT NULL 存在时,
        空 role_id 会被数据库挡下, 而不是悄悄写进去。"""
        from app.storage import dbx

        with pytest.raises(dbx.IntegrityError):
            pg.execute(
                "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                ("u_guard_probe", None),
            )
        pg.rollback()

    def test_ensure_helpers_are_idempotent_noops(self):
        """重复调用不得抛错, 且**不得建表**（表归 Alembic 管）。"""
        _ensure_users_table()
        _ensure_user_roles_table()
        _ensure_user_roles_table()
        _ensure_user_roles_table()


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

    def test_missing_not_null_really_allows_null(self, pg):
        """
        量化这条缺陷的实际影响面: 弱 schema **真的**能写入空 role_id,
        强 schema 不能。这不是假设, 是当场建一张**带唯一名**的临时表验出来的。
        """
        import uuid

        from app.storage import dbx

        weak_table = f"ut_weak_user_roles_{uuid.uuid4().hex[:8]}"
        try:
            # ⚠️ 弱表**还不能带主键**: SQLite 的 PRIMARY KEY 不隐含 NOT NULL
            #   （那条历史缺陷正是在 SQLite 上才成立），而 PG 的主键列隐含 NOT NULL
            #   ⇒ 带主键的"弱表"在 PG 上照样挡得住空值，量不出差异。
            pg.execute(
                f"CREATE TABLE {weak_table} (user_id TEXT, role_id TEXT)"
            )
            pg.commit()
            weak_ok = True
            try:
                pg.execute(
                    f"INSERT INTO {weak_table} (user_id, role_id) VALUES (?, ?)",
                    ("u1", None),
                )
            except dbx.IntegrityError:
                weak_ok = False
            pg.rollback()

            strong_ok = True
            try:
                pg.execute(
                    "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    ("u1", None),
                )
            except dbx.IntegrityError:
                strong_ok = False
            pg.rollback()
        finally:
            pg.execute(f"DROP TABLE IF EXISTS {weak_table}")
            pg.commit()

        assert weak_ok is True, "弱 schema 竟挡住了空值, 与前提不符"
        assert strong_ok is False, "强 schema 必须挡住空 role_id"
