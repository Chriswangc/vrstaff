"""
================================================================
模块名: app/storage/dbx.py
作用: PostgreSQL 的 DB-API 形状适配层（迁移期把 sqlite3 调用面换成 PG）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG
设计思路:
  1. 为什么要做"形状适配"而不是一次性重写 54 处调用点?
     → 业务侧 sqlite3 调用点分布在 16 个模块里, 每个模块的 SQL 语义
       都不同（幂等 seed / 乐观并发 CAS / 搜索转义 LIKE / 审计流水）。
       一次性重写 = 一次性引入 16 个模块的行为回归, 而回归**只能靠
       全量测试发现** —— 但全量测试里有一批是 Milvus 时代的替身,
       照不出真差异。
       适配层把"连接怎么建、占位符怎么写、异常怎么分类、行怎么取"
       这四件**机械**的事一次性解决, 让每个模块的改动缩小到
       "只改真正有语义差异的地方"（方言函数、布尔列、DDL 归属）。
  2. 为什么保留 `?` 占位符而不是全部改 `%s`?
     → `?` 是 sqlite3 的写法, `%s` 是 psycopg 的写法。**改写发生在
       适配层内部**（字符串字面量与注释里的 `?` 不动）⇒ 业务 SQL
       的可读性不变, 也不会出现"一半语句改了、一半没改"的中间态。
  3. 为什么不把 SQLite 专有语法也一并翻译?
     → **只翻译有把握等价的**（INSERT OR IGNORE → ON CONFLICT DO NOTHING）。
       凡是没把握的（INSERT OR REPLACE / julianday / strftime / PRAGMA）
       一律抛 NotSupportedError ⇒ "迁移期的事故形态是**响亮地报错**,
       而不是静默改语义"。
  4. 为什么行对象要同时支持 `row[0]` 和 `row["col"]`?
     → 业务代码两种都在用（`int(row[0])` 与 `dict(row)`）,
       psycopg 默认的 tuple_row 只支持前者, dict_row 只支持后者。
       自定义 Row 两个都支持 ⇒ 调用点不用改。
  5. 为什么 `lastrowid` 走 `lastval()` 兜底?
     → psycopg3 没有 lastrowid。业务侧 4 处依赖它。
       优先做法是改写成 `RETURNING id`（显式、可靠）;
       兜底用 `lastval()`（PG 会话级, 池里同一条连接 ⇒ 语义正确）。
抽象映射:
  sqlite3.connect(path)        ≈ dbx.connect()
  sqlite3.Connection            ≈ dbx.Connection
  sqlite3.Row                   ≈ dbx.Row
  conn.execute(sql, params)     ≈ 同名（params 里用 ? 或 %s 都行）
  conn.executescript(ddl)       ≈ 同名（但 DDL 应归 Alembic, 见 5.5）
运行方式:
  from app.storage import dbx
  conn = dbx.connect()
  cur = conn.execute("SELECT id FROM users WHERE name = ?", (name,))
  row = cur.fetchone()
  conn.commit(); conn.close()
================================================================
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

import psycopg

from app.storage.errors import (
    DBError,
    IntegrityError,
    NotSupportedError,
    OperationalError,
    ProgrammingError,
    wrap_pg_error,
)
from app.storage.pool import get_pool

__all__ = [
    "Row",
    "Cursor",
    "Connection",
    "connect",
    "translate_sql",
    # ⭐ 异常体系也走 dbx 的门面 —— 业务代码写的是 `except dbx.IntegrityError`。
    #   只在 errors 里定义、不在这里重导出 ⇒ except 子句在**异常真的发生**时
    #   才求值 ⇒ 那时抛 AttributeError，把"该接住的数据库错误"变成"看不懂的崩溃"。
    "DBError",
    "IntegrityError",
    "OperationalError",
    "ProgrammingError",
    "NotSupportedError",
]


# ==================================================================
# SQL 翻译
# ==================================================================

#: SQLite 专有写法 → **无法等价**翻译 ⇒ 显式报错
#: ⚠️ 这些不是"忘了改"，是"改了但语义变了"的高发区 ⇒ 必须响亮。
_UNSUPPORTED_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bINSERT\s+OR\s+REPLACE\b", re.I), "INSERT OR REPLACE"),
    (re.compile(r"\bPRAGMA\b", re.I), "PRAGMA"),
    (re.compile(r"\bjulianday\s*\(", re.I), "julianday()"),
    (re.compile(r"\bstrftime\s*\(", re.I), "strftime()"),
    (re.compile(r"\bgroup_concat\s*\(", re.I), "group_concat()"),
    (re.compile(r"\bifnull\s*\(", re.I), "ifnull()"),
    (re.compile(r"\bsqlite_master\b", re.I), "sqlite_master"),
    (re.compile(r"\blast_insert_rowid\s*\(", re.I), "last_insert_rowid()"),
)

#: `datetime('now')` → `now()`（同一瞬间）
_RE_DATETIME_NOW = re.compile(r"\bdatetime\s*\(\s*'now'\s*\)", re.I)
#: `datetime('now','localtime')` → `now()`
#: ⚠️ 口径变更: SQLite 存的是**服务器本地时间**, PG 统一存 UTC。
#:    这条转换是**有意的口径统一**（见 alembic 基线 revision 的说明第 3 条）。
_RE_DATETIME_LOCAL = re.compile(r"\bdatetime\s*\(\s*'now'\s*,\s*'localtime'\s*\)", re.I)
#: `datetime('now','localtime', ?)` → `now() + CAST(? AS interval)`
#: ⚠️ SQLite 的修饰符参数顺序是 now → localtime → '-1 day';
#:    PG 侧改成 now() + interval('-1 day')（now() 已是 UTC, 口径统一）。
_RE_DATETIME_LOCAL_MOD = re.compile(
    r"\bdatetime\s*\(\s*'now'\s*,\s*'localtime'\s*,\s*(\?|%s)\s*\)", re.I
)

#: `INSERT OR IGNORE INTO` → `INSERT INTO`（随后补 ON CONFLICT DO NOTHING）
_RE_INSERT_OR_IGNORE = re.compile(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", re.I)
#: 末尾的 RETURNING 子句（用于把 ON CONFLICT 插在它前面）
_RE_RETURNING_TAIL = re.compile(r"^RETURNING\s+[\w\s,.*()\[\]\"']+$", re.I)


def _spans(sql: str) -> list[tuple[int, int, str]]:
    """把 SQL 切成 (起, 止, 类别) 片段 —— 类别 ∈ {code, quote, comment}。

    ⭐ 为什么需要它: 占位符改写不能碰**字符串字面量**里的 `?`
       （例如 `LIKE '%?%'`）也不能碰注释里的 `?` ⇒ 必须先分词。
    """
    spans: list[tuple[int, int, str]] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            quote = ch
            j = i + 1
            while j < n:
                if sql[j] == quote:
                    if j + 1 < n and sql[j + 1] == quote:  # 转义的双引号
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            spans.append((i, j, "quote"))
            i = j
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            j = n if j == -1 else j
            spans.append((i, j, "comment"))
            i = j
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            j = n if j == -1 else j + 2
            spans.append((i, j, "comment"))
            i = j
            continue
        # 普通代码字符: 连续的一段
        j = i
        while j < n and sql[j] not in ("'", '"') and not (
            sql[j] == "-" and j + 1 < n and sql[j + 1] == "-"
        ) and not (sql[j] == "/" and j + 1 < n and sql[j + 1] == "*"):
            j += 1
        if j == i:
            j = i + 1
        spans.append((i, j, "code"))
        i = j
    return spans


#: psycopg 的占位符形状（`%s` / `%b` / `%t` / `%(name)s`）。
#: ⚠️ psycopg3 用**正则扫整条 SQL** 来找占位符 ⇒ 它**不认识 SQL 的
#:    注释与字符串字面量** ⇒ 注释里写一句 `strftime('%s', ...)` 会被
#:    当成**又一个占位符** ⇒ 占位符个数与参数个数对不上 ⇒
#:    `ProgrammingError: the query has 2 placeholders but 1 parameters were passed`
#:    ⇒ 上层 `except Exception` 把它吞成"查不到数据" ⇒ 极难定位。
#:    ⇒ 反过来, 裸 `%` 在 psycopg 里必须写成 `%%`（它会还原成 `%`）。
_RE_PG_PLACEHOLDER = re.compile(r"%(?:\([^)]*\))?[sbt]")


def _rewrite_code_chunk(chunk: str, *, with_params: bool) -> str:
    """改写**代码区**里的占位符（一次扫描，避免 `%%s` 被误判成 `%s`）。

    ⭐ 规则（与 psycopg 的解析口径一致）:
       · `%s` / `%b` / `%t` / `%(name)s` ⇒ **原样保留**（真占位符）。
       · `%%` ⇒ 保留（psycopg 会把它还原成 `%`）。
       · 其它裸 `%` ⇒ 转义成 `%%`（psycopg 还原成 `%`）。
       · `?`（sqlite3 形状）⇒ `%s`。

    ⭐ 为什么裸 `%` 只在**带参数时**才转义:
       psycopg 在**没有参数**时把 SQL **原样**送服务端（不解析占位符）
       ⇒ 这时再写 `%%` ⇒ PG 收到的是两个百分号 ⇒ `LIKE '%%x%%'` 搜不到东西。
    """
    out: list[str] = []
    i = 0
    n = len(chunk)
    while i < n:
        ch = chunk[i]
        if ch == "%":
            nxt = chunk[i + 1] if i + 1 < n else ""
            if nxt == "%":
                out.append("%%" if with_params else "%")
                i += 2
                continue
            if nxt == "(":
                m = _RE_PG_PLACEHOLDER.match(chunk, i)
                if m:
                    out.append(m.group(0))
                    i = m.end()
                    continue
            elif nxt in ("s", "b", "t"):
                out.append("%" + nxt)
                i += 2
                continue
            # 裸 `%` ⇒ 转义（psycopg 会还原）
            out.append("%%" if with_params else "%")
            i += 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _rewrite_placeholders(sql: str, *, with_params: bool) -> str:
    """`?` → `%s`（只改**代码区**, 字符串字面量与注释里的 `?` 原样保留）。

    ⭐ `with_params` 为什么是必须的:
       → psycopg **只在传了参数时**才解析占位符 ⇒ 没参数时 SQL 里的 `%`
         要原样送进服务端（否则 `LIKE '%x%'` 会被写成 `LIKE '%%x%%'`）。
       → 传了参数时, 注释/字面量里的 `%` 必须转义成 `%%`
         （psycopg 会把它还原成 `%`）⇒ 否则会被数成多余的占位符。
    """
    out: list[str] = []
    for start, end, kind in _spans(sql):
        chunk = sql[start:end]
        if kind != "code":
            # ⚠️ 注释与字面量里的 `%` 必须转义: psycopg 不认识 SQL 的分词规则,
            #    会把这里的 `%s` 当成占位符 ⇒ 占位符/参数个数对不上 ⇒ 报错。
            out.append(chunk.replace("%", "%%") if with_params else chunk)
            continue
        out.append(_rewrite_code_chunk(chunk, with_params=with_params))
    return "".join(out)


def _add_on_conflict_do_nothing(sql: str) -> str:
    """在 INSERT 语句尾部补 `ON CONFLICT DO NOTHING`。

    ⚠️ 位置: 必须在 RETURNING **之前**（PG 语法: INSERT ... VALUES ...
       ON CONFLICT ... RETURNING ...）。
    """
    stripped = sql.rstrip()
    suffix = ""
    if stripped.endswith(";"):
        stripped = stripped[:-1].rstrip()
        suffix = ";"
    head, tail = stripped, ""
    idx = stripped.upper().rfind("RETURNING")
    if idx > 0:
        candidate = stripped[idx:]
        if _RE_RETURNING_TAIL.match(candidate):
            head, tail = stripped[:idx], candidate
    return f"{head} ON CONFLICT DO NOTHING{tail}{suffix}"


def _mask_non_code(sql: str) -> str:
    """把**非代码区**（注释 / 字符串字面量）用空格替换掉, 长度不变。

    ⭐ 为什么需要它:
       判"这句 SQL 用了 SQLite 专有写法"必须只看**真正会被执行的部分**。
       注释里写一句"旧写法是 strftime('%s', ...)"是在**解释历史**,
       不是在用 SQLite 语法 —— 但裸字符串扫描会把整条查询判死,
       而上层往往把它静默吞成"查不到数据" ⇒ 守卫按设计响亮,
       判据却扫错了地方（**假红**）。
       长度不变 ⇒ 报错的行内片段仍与原 SQL 对齐。
    """
    chars = list(sql)
    for start, end, kind in _spans(sql):
        if kind == "code":
            continue
        for idx in range(start, min(end, len(chars))):
            chars[idx] = " "
    return "".join(chars)


def _reject_unsupported(sql: str) -> None:
    """命中 SQLite 专有写法 ⇒ 抛 NotSupportedError。

    ⚠️ 这是"迁移期不许静默改语义"的**执行点**: 宁可炸, 也不要
       让一句 `julianday(...)` 在 PG 上变成"恒不成立的时间比较"。

    ⭐ 只扫**代码区**（注释/字面量不算）—— 判据要落在"会被执行的部分"上。
    """
    masked = _mask_non_code(sql)
    for pattern, name in _UNSUPPORTED_PATTERNS:
        if pattern.search(masked):
            raise NotSupportedError(
                f"SQLite 专有写法 `{name}` 没有等价的 PG 翻译, 必须改写调用点: {sql[:160]!r}"
            )


def _rewrite_datetime(sql: str) -> str:
    """SQLite 时间函数 → PG 时间函数（口径统一到 UTC）。"""
    out = _RE_DATETIME_LOCAL_MOD.sub(r"(now() + CAST(\1 AS interval))", sql)
    out = _RE_DATETIME_LOCAL.sub("now()", out)
    return _RE_DATETIME_NOW.sub("now()", out)


def translate_sql(sql: str, *, with_params: bool = False) -> str:
    """把 sqlite3 形状的 SQL 翻成 PG 形状。

    ⭐ 契约: **只做有把握等价的翻译**; 没把握的写法抛
       NotSupportedError（调用点必须改成 PG 写法）。

    ⭐ `with_params` 必须**如实反映**这次调用有没有带参数:
       → psycopg **只在带参数时**才解析占位符 ⇒ 不带参数时 SQL 里的 `%`
         要原样送服务端（否则 `LIKE '%x%'` 会被写成 `LIKE '%%x%%'`）。
       → 带参数时, 注释/字面量里的 `%` 必须转义成 `%%`（psycopg 会还原），
         否则会被数成多余的占位符 ⇒ "占位符 2 个 / 参数 1 个" ⇒ 报错。
       ⚠️ 默认 **False** = "这次调用不带参数" ⇒ 纯函数形态不引入
          psycopg 专有的转义, 便于直接断言翻译结果。
    """
    _reject_unsupported(sql)
    out = _rewrite_datetime(sql)
    if _RE_INSERT_OR_IGNORE.search(out):
        out = _RE_INSERT_OR_IGNORE.sub("INSERT INTO", out)
        out = _add_on_conflict_do_nothing(out)
    return _rewrite_placeholders(out, with_params=with_params)


# ==================================================================
# 行 / 游标 / 连接
# ==================================================================


class Row:
    """既支持 `row[0]` 又支持 `row["col"]` 的行对象。

    ⭐ 为什么不用 psycopg 的 dict_row?
       → 业务代码两种取法都在用（`int(row[0])` / `dict(row)`）,
         任何一种单一形状的行工厂都会逼着改一半调用点。
    """

    __slots__ = ("_keys", "_values", "_map")

    def __init__(self, keys: Sequence[str], values: Sequence[Any]) -> None:
        self._keys = tuple(keys)
        self._values = tuple(values)
        self._map = dict(zip(self._keys, self._values, strict=False))

    # -- 映射协议（dict(row) 依赖 keys() + __getitem__）--
    def keys(self) -> list[str]:
        return list(self._keys)

    def values(self) -> list[Any]:
        return list(self._values)

    def items(self) -> list[tuple[str, Any]]:
        return list(zip(self._keys, self._values, strict=False))

    def get(self, key: str, default: Any = None) -> Any:
        return self._map.get(key, default)

    # -- 下标访问 --
    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._map[key]

    def __contains__(self, key: Any) -> bool:
        return key in self._map

    def __iter__(self) -> Iterator[Any]:
        # sqlite3.Row 的迭代产出**值**（不是键）⇒ 保持一致
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, Row):
            return self._keys == other._keys and self._values == other._values
        if isinstance(other, (tuple, list)):
            return list(self._values) == list(other)
        return NotImplemented

    def __repr__(self) -> str:
        body = ", ".join(
            f"{k}={v!r}" for k, v in zip(self._keys, self._values, strict=False)
        )
        return f"Row({body})"


class Cursor:
    """DB-API 形状的游标（结果集**一次性取回**）。"""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn
        self._cur = conn._pg.cursor()
        self._rows: list[Row] = []
        self._pos = 0
        self._description: list[tuple[str, ...]] | None = None
        self._rowcount = -1
        self._lastrowid: int | None = None
        self._insert_without_returning = False

    # -- 执行 --
    def execute(self, sql: str, params: Sequence[Any] | None = None) -> Cursor:
        args = tuple(params) if params else ()
        translated = translate_sql(sql, with_params=bool(args))
        try:
            self._cur.execute(translated, args or None)
        except psycopg.Error as exc:  # noqa: BLE001 —— 统一转成本仓异常体系
            raise wrap_pg_error(exc) from exc
        self._after_execute(translated)
        return self

    def executemany(self, sql: str, params_seq: Iterable[Sequence[Any]]) -> Cursor:
        args = [tuple(p) for p in params_seq]
        translated = translate_sql(sql, with_params=bool(args))
        try:
            self._cur.executemany(translated, args)
        except psycopg.Error as exc:  # noqa: BLE001
            raise wrap_pg_error(exc) from exc
        self._after_execute(translated)
        return self

    def _after_execute(self, translated: str) -> None:
        self._rows = []
        self._pos = 0
        self._lastrowid = None
        self._insert_without_returning = False
        head = translated.lstrip().upper()
        if head.startswith("INSERT"):
            self._insert_without_returning = " RETURNING " not in translated.upper()
        if self._cur.description is None:
            self._description = None
            self._rowcount = self._cur.rowcount if self._cur.rowcount is not None else -1
            return
        keys = [d[0] for d in self._cur.description]
        raw = self._cur.fetchall()
        self._rows = [Row(keys, r) for r in raw]
        self._description = [(d[0], d[1]) for d in self._cur.description]
        self._rowcount = -1  # sqlite3 对 SELECT 的 rowcount 也是 -1

    # -- 取结果 --
    def fetchone(self) -> Row | None:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchmany(self, size: int = 1) -> list[Row]:
        out = self._rows[self._pos : self._pos + size]
        self._pos += len(out)
        return out

    def fetchall(self) -> list[Row]:
        out = self._rows[self._pos :]
        self._pos = len(self._rows)
        return out

    def __iter__(self) -> Iterator[Row]:
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row

    # -- 元信息 --
    @property
    def description(self) -> list[tuple[str, ...]] | None:
        return self._description

    @property
    def rowcount(self) -> int:
        return self._rowcount

    @property
    def lastrowid(self) -> int | None:
        """sqlite3 的 lastrowid → PG 的 `lastval()` 兜底。

        ⚠️ **优先改写成 `RETURNING id`**（显式、不依赖会话状态）;
           这里只是让漏改的调用点**不至于崩**, 且值是对的
           （lastval() 是**会话级**的, 而池里同一条连接 ⇒ 语义正确）。
        """
        if self._lastrowid is None and self._insert_without_returning:
            try:
                self._cur.execute("SELECT lastval()")
                row = self._cur.fetchone()
                self._lastrowid = int(row[0]) if row and row[0] is not None else None
            except psycopg.Error:  # noqa: BLE001
                self._lastrowid = None
            self._insert_without_returning = False
        return self._lastrowid

    def close(self) -> None:
        try:
            self._cur.close()
        except Exception:  # noqa: BLE001 —— 关闭路径不抛
            pass

    def __enter__(self) -> Cursor:
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()


class Connection:
    """DB-API 形状的连接（包着一条池里的 psycopg 连接）。"""

    def __init__(self, pg_conn: psycopg.Connection, pool: Any) -> None:
        self._pg = pg_conn
        self._pool = pool
        self._closed = False
        #: 保留属性: sqlite3 时代大量代码写 `conn.row_factory = sqlite3.Row`。
        #: 适配层永远返回自造 Row（两种取法都支持）⇒ 该属性**被接受但无效**。
        self.row_factory: Any = None

    # -- 执行 --
    def execute(self, sql: str, params: Sequence[Any] | None = None) -> Cursor:
        return self.cursor().execute(sql, params)

    def executemany(self, sql: str, params_seq: Iterable[Sequence[Any]]) -> Cursor:
        return self.cursor().executemany(sql, params_seq)

    def executescript(self, script: str) -> Cursor:
        """执行多语句脚本（DDL）。

        ⚠️ 切片 5 的纪律: **schema 的真相源是 Alembic**, 业务模块里的
           `CREATE TABLE IF NOT EXISTS` 应在 5.5 全部删除。
           本方法保留只为迁移期过渡 —— 拆语句逐条执行。
        """
        cur = self.cursor()
        for stmt in _split_statements(script):
            if stmt.strip():
                cur.execute(stmt)
        return cur

    def cursor(self) -> Cursor:
        if self._closed:
            raise ProgrammingError("连接已关闭")
        return Cursor(self)

    # -- 事务 --
    def commit(self) -> None:
        try:
            self._pg.commit()
        except psycopg.Error as exc:  # noqa: BLE001
            raise wrap_pg_error(exc) from exc

    def rollback(self) -> None:
        try:
            self._pg.rollback()
        except psycopg.Error:  # noqa: BLE001 —— 回滚失败不该盖掉真正的异常
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._pool.putconn(self._pg)
        except Exception:  # noqa: BLE001 —— 归还失败不抛（连接会被池丢弃）
            pass

    def __enter__(self) -> Connection:
        return self

    def __exit__(self, exc_type: Any, *_: Any) -> None:
        # sqlite3 语义: 正常退出提交, 异常退出回滚
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        self.close()

    def __del__(self) -> None:  # pragma: no cover —— GC 兜底
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass


def _split_statements(script: str) -> list[str]:
    """按 `;` 拆语句（忽略字符串字面量与注释里的分号）。"""
    out: list[str] = []
    buf: list[str] = []
    for start, end, kind in _spans(script):
        chunk = script[start:end]
        if kind != "code":
            buf.append(chunk)
            continue
        pieces = chunk.split(";")
        buf.append(pieces[0])
        for piece in pieces[1:]:
            out.append("".join(buf))
            buf = [piece]
    out.append("".join(buf))
    return out


def connect(path: str | None = None) -> Connection:
    """取一条连接（从池里）。

    ⭐ `path` 参数**被刻意忽略**: sqlite3 时代每个调用点都传
       `settings.SQLITE_PATH`; 迁到 PG 后"库文件路径"这个概念不存在了
       （连接串在 `settings.PG_DSN`）。保留形参是为了让调用点可以
       **先只改 import、不改调用形状** ⇒ 迁移面更小、更可审。
    """
    pool = get_pool()
    pg_conn = pool.getconn()
    return Connection(pg_conn, pool)
