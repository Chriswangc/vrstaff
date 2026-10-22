"""
================================================================
测试: SQLite WAL (E-8)
================================================================
背景:

全仓 19 处 `sqlite3.connect(...)` 共享同一个库文件, 而写入分布在
**同一个 uvicorn 进程**的多个并发路径上 (每轮 LLM 落 trace span /
任务执行 / 审批 / SSE 对话写会话)。

默认的 rollback-journal 模式下, **读者会阻塞写者** —— 写者提交时要拿
EXCLUSIVE 锁, 而还开着的读事务持着 SHARED 锁。症状是零星的
`database is locked`, 且**只在并发时**出现, 极难复现。

本文件守:
  - enable_wal 真的把库切到了 WAL (行为断言, 不是"调过了")
  - 切不了时**如实返回 False**, 不假装成功
  - ⭐ WAL 下"读不阻塞写" —— 这是修它的**理由**, 不是它的副作用
  - ⭐ 反证: 不开 WAL 时读者**确实**会阻塞写者
    (没有这条, 上面那条可能是"碰巧过了")
  - 应用的启动路径真的调了它
================================================================
"""

import sqlite3


def _journal_mode(db_path) -> str:
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("PRAGMA journal_mode").fetchone()
        return (row[0] if row else "") or ""
    finally:
        conn.close()


# ============================================================
# 1. enable_wal 的行为
# ============================================================

class TestEnableWal:
    def test_switches_journal_mode(self, tmp_path):
        from app.utils.sqlite_util import enable_wal

        db = tmp_path / "x.db"
        assert enable_wal(db) is True
        assert _journal_mode(db).lower() == "wal"

    def test_is_idempotent(self, tmp_path):
        """重复切不能炸 —— 启动路径可能被调多次。"""
        from app.utils.sqlite_util import enable_wal

        db = tmp_path / "x.db"
        assert enable_wal(db) is True
        assert enable_wal(db) is True
        assert _journal_mode(db).lower() == "wal"

    def test_returns_false_on_unusable_path(self, tmp_path):
        """⚠️ 切不了必须**如实返回 False**, 不能假装成功。

        假装成功的后果: 日志说"WAL 已开启", 而并发问题原封不动 ——
        那比不切更糟, 因为它让人以为问题已经解决。
        """
        from app.utils.sqlite_util import enable_wal

        blocker = tmp_path / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")
        assert enable_wal(blocker / "nested.db") is False


# ============================================================
# 2. ⭐ WAL 的价值: 读不阻塞写
# ============================================================

class TestWalRemovesReadWriteBlocking:
    """这是"为什么要开 WAL"的**行为证据**, 不是文档里的说法。"""

    @staticmethod
    def _hold_reader_shared_lock(db):
        """开一个读事务并持有 SHARED 锁（模拟"一次慢查询"）。"""
        reader = sqlite3.connect(str(db), timeout=0.2)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM t").fetchone()
        return reader

    @staticmethod
    def _try_write(db):
        """在另一个连接上写并提交。返回是否成功。"""
        writer = sqlite3.connect(str(db), timeout=0.2)
        try:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("INSERT INTO t VALUES (1)")
            writer.commit()
            return True
        except sqlite3.OperationalError:
            return False
        finally:
            writer.close()

    def _make_db(self, tmp_path, wal: bool):
        db = tmp_path / ("wal.db" if wal else "rollback.db")
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE t(x)")
        conn.commit()
        conn.close()
        if wal:
            from app.utils.sqlite_util import enable_wal

            assert enable_wal(db) is True
        return db

    def test_without_wal_a_reader_blocks_the_writer(self, tmp_path):
        """⭐ 反证: 默认模式下读者**确实**阻塞写者。

        没有这条, 下面那条"开了 WAL 就不阻塞"可能是"碰巧过了"。
        """
        db = self._make_db(tmp_path, wal=False)
        assert _journal_mode(db).lower() != "wal"

        reader = self._hold_reader_shared_lock(db)
        try:
            assert self._try_write(db) is False, (
                "默认 rollback-journal 模式下读者没有阻塞写者 —— "
                "那说明这个环境的行为与 SQLite 语义不同, 下面的反证就不成立了"
            )
        finally:
            reader.close()

    def test_with_wal_the_same_write_succeeds(self, tmp_path):
        """⭐ 同样的场景, 开了 WAL 之后写入必须成功。

        这才是"开 WAL"这件事的收益: 慢查询不再把写入打成
        `database is locked`。
        """
        db = self._make_db(tmp_path, wal=True)
        assert _journal_mode(db).lower() == "wal"

        reader = self._hold_reader_shared_lock(db)
        try:
            assert self._try_write(db) is True, (
                "开了 WAL 之后读者仍然阻塞了写者 —— WAL 没生效, "
                "或者这个环境的 SQLite 不支持 WAL"
            )
        finally:
            reader.close()


# ============================================================
# 3. 运行期接线
# ============================================================

class TestRuntimeWiring:
    def test_covers_both_runtime_databases(self, tmp_path, monkeypatch):
        """运行期有两个库: 主库(会话/任务/用户/span) 与 checkpoint 库。

        checkpoint 库**每一步图执行**都写 —— 它才是最需要 WAL 的那个。
        """
        from app import config
        from app.utils.sqlite_util import enable_runtime_wal

        main_db = tmp_path / "main.db"
        ckpt_db = tmp_path / "ckpt.db"
        monkeypatch.setattr(config.settings, "SQLITE_PATH", str(main_db))
        monkeypatch.setattr(config.settings, "CHECKPOINT_DB_PATH", str(ckpt_db))

        enabled = enable_runtime_wal()

        assert str(main_db) in enabled
        assert str(ckpt_db) in enabled
        assert _journal_mode(main_db).lower() == "wal"
        assert _journal_mode(ckpt_db).lower() == "wal"

    def test_app_startup_switches_the_database_to_wal(self, tmp_path, monkeypatch):
        """⭐ 应用的启动路径真的调了它。

        这一条盯的是"**接线**"而不是"工具本身" —— 工具写对了但没接上,
        是这类改动最常见的失败形态: 单测全绿, 生产照旧。
        """
        from app import config
        from app.auth import jwt_handler
        from fastapi.testclient import TestClient

        monkeypatch.setenv("JWT_SECRET_KEY", "wal-guard-test-secret-key-32bytes-min")
        jwt_handler._get_secret_key.cache_clear()

        from app.main import app

        with TestClient(app):
            pass

        db_path = config.settings.SQLITE_PATH
        assert _journal_mode(db_path).lower() == "wal", (
            f"应用启动后 {db_path} 仍不是 WAL 模式 —— "
            "enable_runtime_wal 没被启动路径调用"
        )
