"""
================================================================
模块名: test_extensions_dedup.py
作用: 扩展源同名去重 —— 写入 upsert + 读取去重
级别: L0 单元测试
================================================================

真实问题: `create_extension` 对 name 没有任何唯一性约束, 重复提交同一个
扩展源会一直 INSERT 新行。本机实测 extensions 表 93 行但只有 5 个不同
name, 其中 70 行 enabled。

后果不只是数据脏 —— `list_enabled()` 把这 70 条全返回, 于是**每次检索
把同一个源重复调用十几遍**: 检索变慢、日志刷屏 (一次检索 75 条告警)、
外部 API 配额被白白消耗。

两侧都要修:
  - 写入侧改同名 upsert (否则脏数据继续增长)
  - 读取侧去重     (否则存量脏数据不修就不会好转)
"""

import sqlite3

import pytest
from app.api import extensions as ext


@pytest.fixture
def ext_db(tmp_path, monkeypatch):
    """
    把 extensions 读写指向临时库, 不碰真实 SQLite。

    ⚠️ 关键: 这里**刻意不设 row_factory**, 与生产 _conn() 行为一致
    (都返回 tuple)。之前测试里给替身加了 row_factory, 结果把一个真实
    bug 放过去了 —— list_enabled() 里按 r["name"] 取值在生产会抛
    TypeError, 整个扩展源路静默失效。**替身比生产更宽容 = 假绿**。
    """
    path = tmp_path / "ext_test.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE extensions (id TEXT PRIMARY KEY, name TEXT, description TEXT,"
        " type TEXT, config TEXT, enabled INTEGER, status TEXT,"
        " created_at TEXT, updated_at TEXT)"
    )
    conn.commit()
    conn.close()

    import app.config as cfg
    monkeypatch.setattr(cfg.settings, "SQLITE_PATH", str(path))
    monkeypatch.setattr(ext, "_conn", lambda: sqlite3.connect(path))
    return path


def _insert(path, ext_id, name, *, enabled=1, updated="2026-01-01T00:00:00"):
    c = sqlite3.connect(path)
    c.execute(
        "INSERT INTO extensions (id,name,description,type,config,enabled,status,"
        "created_at,updated_at) VALUES (?,?,?,'api','{}',?,'active',?,?)",
        (ext_id, name, "", enabled, updated, updated),
    )
    c.commit()
    c.close()


class TestCreateIsUpsert:
    def test_same_name_does_not_duplicate(self, ext_db):
        """
        ⭐ 核心断言: 重复 POST 同一个 name 不得产生第二行。
        否则每次检索都会把同一个源多调一遍。
        """
        req = ext.ExtensionCreate(name="kb", description="d", type="api",
                                  config={"url": "http://x"})
        first = ext.create_extension(req, user=None)
        second = ext.create_extension(req, user=None)
        assert first["id"] == second["id"], "同名应复用同一 id"
        assert second["updated"] is True
        c = sqlite3.connect(ext_db)
        assert c.execute("SELECT COUNT(*) FROM extensions WHERE name='kb'").fetchone()[0] == 1
        c.close()

    def test_upsert_updates_config(self, ext_db):
        _insert(ext_db, "ext_1", "kb", updated="2026-01-01T00:00:00")
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="新描述", type="api",
                                config={"url": "http://new"}),
            user=None,
        )
        c = sqlite3.connect(ext_db)
        c.row_factory = sqlite3.Row
        row = c.execute("SELECT * FROM extensions WHERE name='kb'").fetchone()
        c.close()
        assert row["description"] == "新描述"
        assert "new" in row["config"]

    def test_disabled_source_not_returned(self, ext_db):
        ext.create_extension(
            ext.ExtensionCreate(name="off", type="api", config={}, enabled=False),
            user=None,
        )
        assert all(e.name != "off" for e in ext.list_enabled())


def _row(path, name):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    try:
        return c.execute("SELECT * FROM extensions WHERE name=?", (name,)).fetchone()
    finally:
        c.close()


class TestUpsertDoesNotClobberUnsuppliedFields:
    """
    ⚠️⚠️ upsert 分支曾经无条件 UPDATE 全部字段, 而 ExtensionCreate 的
    默认值是 description="" / config={} / **enabled=True**。

    后果: 管理员用 PUT 停用某个源 (enabled=0, status='inactive'), 随后
    任何客户端用一个**不完整 body** 重新 POST 同名 → 该行被重置成
    enabled=1 / status='active', config 覆盖成 {}, description 清空。
    被停用的源重新开始被每次检索调用, 而且带着空配置。

    这比改动前更差: 改动前 POST 总是新建行, 从不碰存量。
    """

    def test_partial_post_does_not_reenable(self, ext_db):
        # 先建一个带真实配置的源
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="知识库", type="api",
                                config={"url": "http://kb"}, enabled=True),
            user=None,
        )
        # 再用 PUT 停用它 (生产路径)
        ext_id = _row(ext_db, "kb")["id"]
        ext.update_extension(ext_id, ext.ExtensionUpdate(enabled=False), user=None)

        # 一个只改描述的 POST —— 不该把它悄悄启回来
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="新描述"), user=None)

        row = _row(ext_db, "kb")
        assert row["enabled"] == 0, "没传 enabled 时不得把已停用的源重新启用"
        assert row["status"] == "inactive"

    def test_partial_post_does_not_wipe_config(self, ext_db):
        ext.create_extension(
            ext.ExtensionCreate(name="kb", type="api", config={"url": "http://kb"}),
            user=None,
        )
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="只改描述"), user=None)

        row = _row(ext_db, "kb")
        assert "kb" in row["config"], \
            "没传 config 时不得覆盖成 {}, 那会让扩展源带着空配置被调用"

    def test_partial_post_does_not_blank_description(self, ext_db):
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="原描述", type="api"), user=None)
        ext.create_extension(
            ext.ExtensionCreate(name="kb", config={"url": "u2"}), user=None)
        assert _row(ext_db, "kb")["description"] == "原描述"

    def test_empty_update_is_a_noop(self, ext_db):
        ext.create_extension(
            ext.ExtensionCreate(name="kb", description="原描述", type="api",
                                config={"url": "http://kb"}),
            user=None,
        )
        before = dict(_row(ext_db, "kb"))
        out = ext.create_extension(ext.ExtensionCreate(name="kb"), user=None)
        assert out["updated"] is False, "一个字段都没传时不应声称更新成功"
        after = dict(_row(ext_db, "kb"))
        assert after["description"] == before["description"]
        assert after["config"] == before["config"]

    def test_explicit_enable_does_reenable(self, ext_db):
        """显式传 enabled=True 仍然应该能启用 —— 不能矫枉过正"""
        ext.create_extension(
            ext.ExtensionCreate(name="kb", type="api", config={}, enabled=False),
            user=None,
        )
        assert _row(ext_db, "kb")["enabled"] == 0
        ext.create_extension(
            ext.ExtensionCreate(name="kb", type="api", enabled=True), user=None)
        assert _row(ext_db, "kb")["enabled"] == 1


class TestWriteAndReadAgreeOnIdentity:
    """
    ⚠️ 写入侧与读取侧必须选中**同一行**。

    曾经 upsert 按 `created_at ASC` 取最早那条, 而 list_enabled() 保留
    `updated_at DESC` 的最新那条 —— 两边指向不同的行。于是管理员在列表里
    点开一条陈旧重复行编辑, UPDATE 成功了, 但读侧返回的仍是另一条:
    表现为"保存成功但没生效", 且没有任何报错。
    """

    def test_upsert_targets_the_row_read_side_keeps(self, ext_db):
        _insert(ext_db, "ext_old", "kb", updated="2026-01-01T00:00:00")
        _insert(ext_db, "ext_new", "kb", updated="2026-09-28T00:00:00")

        out = ext.create_extension(
            ext.ExtensionCreate(name="kb", description="改的是最新那条"), user=None)
        assert out["id"] == "ext_new", (
            "upsert 必须更新读侧会返回的那一行, 否则用户的编辑永远不生效"
        )
        assert any(e.id == out["id"] for e in ext.list_enabled()), \
            "写入侧选中的行必须与读取侧返回的行一致"


class TestUniqueIndex:
    """写入侧去重的最后一道闸: 数据库级 UNIQUE 约束"""

    def test_unique_index_created(self, ext_db):
        ext._ensure_extensions_table()
        c = sqlite3.connect(ext_db)
        try:
            rows = c.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
                " AND tbl_name='extensions' AND name='idx_extensions_name'"
            ).fetchall()
        finally:
            c.close()
        assert rows, (
            "应建 name 唯一索引 —— 只靠应用层 SELECT...LIMIT 1 是 TOCTOU, "
            "并发双击仍会插入两行"
        )

    def test_duplicate_insert_is_rejected(self, ext_db):
        ext._ensure_extensions_table()
        _insert(ext_db, "ext_a", "kb")
        c = sqlite3.connect(ext_db)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(
                    "INSERT INTO extensions (id,name,description,type,config,"
                    "enabled,status,created_at,updated_at) "
                    "VALUES ('ext_b','kb','','api','{}',1,'active','t','t')")
        finally:
            c.close()


class TestListAllDedup:
    """
    UI 与状态汇总同样要去重: 否则用户看到 13 条一模一样的扩展源,
    分不清哪条真正生效, 点开编辑还会编辑到读侧永远不返回的那一行。
    """

    def test_list_all_dedups(self, ext_db):
        for i in range(5):
            _insert(ext_db, f"ext_{i}", "kb", updated=f"2026-01-{i + 1:02d}T00:00:00")
        names = [e.name for e in ext.list_all()]
        assert names.count("kb") == 1, f"UI 不该看到 5 条同名源: {names}"

    def test_list_all_keeps_newest(self, ext_db):
        _insert(ext_db, "ext_old", "kb", updated="2026-01-01T00:00:00")
        _insert(ext_db, "ext_new", "kb", updated="2026-09-28T00:00:00")
        got = [e for e in ext.list_all() if e.name == "kb"]
        assert len(got) == 1 and got[0].id == "ext_new"

    def test_status_counts_use_deduped_list(self, ext_db):
        """extensions_status 走 list_all, 计数不应被重复行放大"""
        for i in range(6):
            _insert(ext_db, f"ext_{i}", "kb")
        status = ext.extensions_status()
        api_count = status["by_type"].get("api", 0)
        assert api_count == 1, f"6 条同名源应折叠成 1 条参与计数, 实际 {api_count}"
        assert status["total"] == api_count + sum(
            1 for e in ext.list_all() if e.type != "api"), \
            "按类型计数之和应与去重后的总数一致"


class TestListEnabledDedup:
    def test_dedups_legacy_duplicates(self, ext_db):
        """
        ⭐ 存量脏数据: 只修写入侧不够, 老库里的重复行会让检索一直重复调用。
        读取侧去重让存量用户立刻受益, 不必等手工清理。
        """
        for i in range(14):
            _insert(ext_db, f"ext_{i}", "kb", updated=f"2026-01-{i + 1:02d}T00:00:00")
        _insert(ext_db, "ext_x", "other", updated="2026-01-01T00:00:00")
        got = [e for e in ext.list_enabled() if e.name in ("kb", "other")]
        assert len(got) == 2, f"14 个同名应折叠成 1 条, 实际 {len(got)}"
        assert {e.name for e in got} == {"kb", "other"}

    def test_keeps_most_recently_updated(self, ext_db):
        """
        去重不是随便留哪条: 重复行里**最新配置**才代表用户当前意图。
        """
        _insert(ext_db, "ext_old", "kb", updated="2026-01-01T00:00:00")
        _insert(ext_db, "ext_new", "kb", updated="2026-09-28T00:00:00")
        got = [e for e in ext.list_enabled() if e.name == "kb"]
        assert len(got) == 1
        assert got[0].id == "ext_new", "必须保留最近修改过的那条"

    def test_disabled_duplicates_are_excluded(self, ext_db):
        _insert(ext_db, "ext_on", "kb", enabled=1)
        _insert(ext_db, "ext_off", "kb2", enabled=0)
        assert "kb" in [e.name for e in ext.list_enabled()]
        assert "kb2" not in [e.name for e in ext.list_enabled()]


class TestConnectionContract:
    """
    ⭐ 回归: 曾按 r["name"] 取值, 而生产的 _conn() 返回 tuple 不设
    row_factory → TypeError → list_enabled 整体抛异常 → 扩展源路静默失效。
    这条守住"访问行数据的方式必须与 _conn() 的实际契约一致"。
    """

    def test_conn_returns_plain_tuples(self, ext_db):
        conn = ext._conn()
        try:
            conn.execute("INSERT INTO extensions VALUES"
                         " ('e1','n','d','api','{}',1,'active','t','t')")
            conn.commit()
            row = conn.execute("SELECT id, name FROM extensions").fetchone()
        finally:
            conn.close()
        assert isinstance(row, tuple), "_conn() 必须与生产一致返回 tuple"

    def test_list_enabled_works_with_plain_tuple_rows(self, ext_db):
        _insert(ext_db, "e1", "kb")
        got = ext.list_enabled()  # 之前在这里 TypeError
        assert any(e.name == "kb" for e in got)

    def test_create_upsert_works_with_plain_tuple_rows(self, ext_db):
        """upsert 分支里的 existing[0] 同样是这个坑"""
        _insert(ext_db, "e1", "kb")
        out = ext.create_extension(
            ext.ExtensionCreate(name="kb", type="api", config={"url": "u"}), user=None)
        assert out["id"] == "e1"
        assert out["updated"] is True
