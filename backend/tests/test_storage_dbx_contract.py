"""
================================================================
模块名: backend/tests/test_storage_dbx_contract.py
作用: PG 适配层（app/storage/dbx.py）的**纯函数级**契约守卫
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG
设计思路:
  ⭐ 这层守卫守的是**迁移期最容易静默出错的东西**: SQL 翻译。
     业务模块从 sqlite3 换到 PG, 靠的是适配层把 `?` 换成 `%s`、
     把 `INSERT OR IGNORE` 换成 `ON CONFLICT DO NOTHING`。
     只要这里有一个"漏网"的分支, 后果是**业务行为悄悄变了**
     （比如字面量里的 `?` 被当成占位符 ⇒ 查不到数据;
      或者 SQLite 专有函数被静默忽略 ⇒ 时间比较恒不成立）。
     ⇒ 守"该翻的翻了"和"不该翻的**响亮地报错**"。
  ⚠️ 真库级行为（唯一冲突 ⇒ IntegrityError、事务回滚…）在
     tests/test_storage_dbx_pg_integration.py 里守 —— 那层要真 PG。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from app.storage import dbx
from app.storage.dbx import Row, translate_sql
from app.storage.errors import NotSupportedError

#: app/ 的源码根（用于扫 `dbx.<名字>` 的使用点）
APP_ROOT = Path(__file__).resolve().parents[1] / "app"

# ------------------------------------------------------------------
# 1. 占位符改写
# ------------------------------------------------------------------


def test_placeholder_is_rewritten_to_psycopg_style():
    """`?` 必须变 `%s` —— 否则 psycopg 收到未知占位符直接报错。"""
    assert translate_sql("SELECT id FROM users WHERE name = ?") == (
        "SELECT id FROM users WHERE name = %s"
    )


def test_multiple_placeholders_all_rewritten():
    out = translate_sql("INSERT INTO t (a, b) VALUES (?, ?)")
    assert out.count("%s") == 2
    assert "?" not in out


def test_question_mark_inside_string_literal_is_preserved():
    """⭐ 字面量里的 `?` **不能**被改 —— 否则 LIKE '%%?%%' 会被写坏。"""
    out = translate_sql("SELECT 1 FROM t WHERE name LIKE '%?%' AND id = ?")
    assert "'%?%'" in out
    assert out.endswith("%s")
    assert out.count("%s") == 1


def test_question_mark_inside_comment_is_preserved():
    out = translate_sql("SELECT 1 -- 这里有个 ?\nFROM t WHERE id = ?")
    assert "-- 这里有个 ?" in out
    assert out.rstrip().endswith("%s")


def test_dollar_sign_s_placeholders_are_kept():
    """已经是 psycopg 写法的 `%s` 必须原样保留（幂等）。"""
    out = translate_sql("SELECT id FROM t WHERE a = %s AND b = %s")
    assert out.count("%s") == 2


# ------------------------------------------------------------------
# 2. INSERT OR IGNORE
# ------------------------------------------------------------------


def test_insert_or_ignore_becomes_on_conflict_do_nothing():
    out = translate_sql("INSERT OR IGNORE INTO teams (id, name) VALUES (?, ?)")
    assert "INSERT OR IGNORE" not in out
    assert "ON CONFLICT DO NOTHING" in out
    assert out.index("ON CONFLICT DO NOTHING") > out.index("VALUES")


def test_on_conflict_is_inserted_before_returning():
    """⭐ PG 的语法顺序: INSERT ... VALUES ... ON CONFLICT ... RETURNING ...。"""
    out = translate_sql(
        "INSERT OR IGNORE INTO conversations (id) VALUES (?) RETURNING id"
    )
    assert out.index("ON CONFLICT DO NOTHING") < out.index("RETURNING")


def test_plain_insert_is_not_touched():
    out = translate_sql("INSERT INTO t (a) VALUES (?)")
    assert "ON CONFLICT" not in out


# ------------------------------------------------------------------
# 3. 没有等价翻译的写法必须响亮报错
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT OR REPLACE INTO extension_probes (id) VALUES (?)",
        "PRAGMA table_info(documents)",
        "SELECT julianday(decided_at) FROM task_approvals",
        "SELECT strftime('%s', created_at) FROM agent_traces",
        "SELECT ifnull(a, b) FROM t",
        "SELECT group_concat(x) FROM t",
        "SELECT name FROM sqlite_master",
        "SELECT last_insert_rowid()",
    ],
)
def test_unsupported_sqlite_syntax_raises_loudly(sql: str):
    """⭐ 迁移期的事故形态必须是**报错**, 不是静默改语义。

    ⚠️ 这条守卫是本模块的**核心价值**: 一旦有人把"没把握的翻译"
       改成"尽力而为", 业务行为就会在没人注意的地方漂移。
    """
    with pytest.raises(NotSupportedError):
        translate_sql(sql)


def test_sqlite_function_name_in_comment_is_not_rejected():
    """⭐ 注释里提到 SQLite 专有函数名**不该**把整条查询判死。

    ⚠️ 为什么这条必须成立:
       业务 SQL 里常带"解释历史"的注释（例如 tracer 写
       `-- 旧写法是 strftime('%s', ...)`）。若判据扫全文,
       这条**完全合法**的 PG 查询会被抛 NotSupportedError,
       而上层往往 `except Exception` 静默吞掉 ⇒ 症状是
       "查不到数据"而不是"SQL 有问题" ⇒ **假红最难查**。
    """
    sql = (
        "SELECT id, created_at FROM agent_traces "
        "-- 旧写法是 strftime('%s', created_at) 截断到整秒\n"
        "WHERE created_at > now() - make_interval(days => %s)"
    )
    out = translate_sql(sql)
    assert "strftime" in out  # 注释原样保留
    assert "make_interval" in out


def test_sqlite_function_name_in_string_literal_is_not_rejected():
    """字面量里出现 `strftime(` 也不该判死（它是数据, 不是语法）。"""
    out = translate_sql("SELECT * FROM t WHERE note = 'strftime('")
    assert "'strftime('" in out


# ------------------------------------------------------------------
# 4. psycopg 的占位符解析口径（切片 5.5 的实测坑）
# ------------------------------------------------------------------


def _count_placeholders(sql: str) -> int:
    """按 **psycopg 的口径**数占位符（`%%` 不算）。

    ⚠️ 不能直接用 `sql.count("%s")`: 转义后的 `%%s` 里也含子串 "%s"
       ⇒ 会把**一个字面量**当成占位符 ⇒ 判据本身失真。
    """
    count = 0
    i = 0
    while i < len(sql):
        if sql[i] == "%":
            if i + 1 < len(sql) and sql[i + 1] == "%":
                i += 2
                continue
            count += 1
            i += 2
            continue
        i += 1
    return count


def test_percent_in_comment_is_escaped_when_params_are_passed():
    """⭐ 带参数时, 注释里的 `%` 必须转义成 `%%`。

    ⚠️ 为什么这条必须成立（2026-12-09 实测）:
       psycopg3 用**正则扫整条 SQL** 找占位符 ⇒ 它**不认识 SQL 的注释**。
       ⇒ tracer 的查询注释里有一句 `-- 旧写法是 strftime('%s', ...)`，
         那个 `%s` 被当成**第二个占位符** ⇒ 只传 1 个参数 ⇒
         `ProgrammingError: the query has 2 placeholders but 1 parameters
         were passed` ⇒ 上层 `except Exception` 把它吞成"查不到数据"
         ⇒ 症状是"取不到", 真正原因却远在别处（**最贵的错法**）。
       ⇒ 转义成 `%%` 后 psycopg 会还原成 `%` ⇒ 占位符个数对得上。
    """
    out = translate_sql(
        "SELECT 1 -- 旧写法是 strftime('%s', created_at)\nFROM t WHERE id = %s",
        with_params=True,
    )
    assert "strftime('%%s'" in out
    assert _count_placeholders(out) == 1, f"占位符个数必须只有一个: {out}"


def test_percent_in_string_literal_is_escaped_when_params_are_passed():
    """字面量里的 `%` 同理（LIKE 模式写死在 SQL 里就是这个形状）。"""
    out = translate_sql(
        "SELECT 1 FROM t WHERE name LIKE '%abc%' AND id = %s", with_params=True
    )
    assert "'%%abc%%'" in out
    assert _count_placeholders(out) == 1


def test_percent_is_kept_when_no_params_are_passed():
    """⭐ 不带参数时 `%` **原样**送服务端。

    ⇒ psycopg 在没有参数时**根本不解析**占位符 ⇒ 这时再转义成 `%%`
       反而会把 `LIKE '%abc%'` 写成 `LIKE '%%abc%%'`（PG 收到的是两个百分号）。
    """
    out = translate_sql("SELECT 1 FROM t WHERE name LIKE '%abc%'")
    assert "'%abc%'" in out
    assert "%%" not in out


def test_placeholder_count_matches_parameter_count_after_translation():
    """⭐ 翻译后的占位符个数必须**恰好等于**参数个数。

    ⇒ 这是"psycopg 把注释里的 %s 也数进去"这类故障的**直接判据**:
       只要对不上, psycopg 一定报 ProgrammingError。
    """
    sql = (
        "SELECT 1 -- 注释里有 strftime('%s', x)\n"
        "FROM t WHERE a LIKE '%z%' AND b = %s AND c = %s"
    )
    out = translate_sql(sql, with_params=True)
    assert _count_placeholders(out) == 2, out


# ------------------------------------------------------------------
# 4. 时间函数的口径统一
# ------------------------------------------------------------------


def test_datetime_now_becomes_now():
    assert "now()" in translate_sql("SELECT datetime('now')")


def test_datetime_localtime_becomes_utc_now():
    """口径统一: SQLite 存本地时间 → PG 统一 UTC（见 alembic 基线说明第 3 条）。"""
    out = translate_sql("SELECT datetime('now','localtime')")
    assert "now()" in out
    assert "localtime" not in out


def test_datetime_localtime_with_modifier_becomes_interval_arithmetic():
    out = translate_sql("DELETE FROM t WHERE created_at < datetime('now','localtime', ?)")
    assert "CAST(%s AS interval)" in out
    assert "localtime" not in out


# ------------------------------------------------------------------
# 5. 行对象: 下标与列名两种取法都要支持
# ------------------------------------------------------------------


def _row() -> Row:
    return Row(("id", "name"), (7, "张三"))


def test_row_supports_index_access():
    assert _row()[0] == 7
    assert _row()[1] == "张三"


def test_row_supports_key_access():
    assert _row()["id"] == 7
    assert _row()["name"] == "张三"


def test_row_supports_keys_and_dict_conversion():
    """业务代码里 `dict(row)` 出现过（ingest.py / extensions.py）⇒ 必须能转。"""
    row = _row()
    assert row.keys() == ["id", "name"]
    assert dict(row) == {"id": 7, "name": "张三"}


def test_row_iterates_values_like_sqlite3_row():
    assert list(_row()) == [7, "张三"]


def test_row_contains_checks_keys():
    assert "id" in _row()
    assert "nope" not in _row()


def test_row_get_returns_default_for_missing_key():
    assert _row().get("nope", "fallback") == "fallback"


# ------------------------------------------------------------------
# 6. 门面必须**导出**业务代码用到的名字（切片 5.5 的实测坑）
# ------------------------------------------------------------------


def _dbx_attributes_used_in_app() -> dict[str, list[str]]:
    """扫 app/ 下所有源码，收集 `dbx.<名字>` ⇒ {名字: [用到它的文件]}。

    ⭐ 为什么用 AST 而不是字符串扫描:
       注释里出现的 `dbx.IntegrityError` 不是使用点（那是说明文字），
       而裸字符串扫描会把它们一起算进来 ⇒ 判据失真。
    """
    found: dict[str, list[str]] = {}
    for path in sorted(APP_ROOT.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError):  # pragma: no cover —— 读不动就跳过
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "dbx"
            ):
                found.setdefault(node.attr, []).append(
                    path.relative_to(APP_ROOT.parent).as_posix()
                )
    return found


def test_dbx_exports_every_attribute_used_by_app_code():
    """⭐ `dbx.<名字>` 用到的每个名字, dbx 模块上**必须真的存在**。

    ⚠️ 为什么这条必须成立（2026-12-10 实测）:
       业务代码写的是 `except dbx.IntegrityError:` —— 而 `except` 子句的
       表达式只在**异常真的发生并传播到该子句时**才求值。
       ⇒ 若 dbx 没导出那个名字, 平时一条路都绿,
         等真出问题时抛的是 `AttributeError: module 'app.storage.dbx'
         has no attribute 'IntegrityError'` ——
         **该接住的数据库错误被换成了一个看不懂的崩溃**，
         而真正的原因（唯一键冲突）被彻底盖掉。
    """
    used = _dbx_attributes_used_in_app()
    assert used, "扫描器自己失明了（app/ 下一个 dbx.<名字> 都没扫到）"

    missing = {name: files for name, files in used.items() if not hasattr(dbx, name)}
    assert not missing, (
        "app 代码用到的 dbx 属性在 dbx 模块上**不存在**: "
        + "; ".join(
            f"{name} (例: {files[0]})" for name, files in sorted(missing.items())
        )
        + "\n\n修法: 在 app/storage/dbx.py 里把对应名字从 app/storage/errors.py "
        "重导出（业务侧的 except 子句语义不变）。"
    )


def test_dbx_exports_the_whole_error_family():
    """⭐ 异常体系必须**整套**出现在 dbx 门面上。

    ⇒ 业务代码的 except 子句是"按名字"写的（`dbx.IntegrityError` /
       `dbx.OperationalError` / `dbx.DBError`）⇒ 少导一个就等于
       把那一类数据库错误变成 AttributeError。
    """
    for name in ("DBError", "IntegrityError", "OperationalError", "ProgrammingError",
                 "NotSupportedError"):
        assert hasattr(dbx, name), f"dbx 没有导出 {name} —— 业务代码的 except 会炸"
