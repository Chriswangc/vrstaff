"""
================================================================
模块名: sqlite_util.py
作用: SQLite 运行期模式治理（WAL）
================================================================
为什么需要它:

本仓有 **19 处** `sqlite3.connect(...)`, 它们共享同一个库文件
(`settings.SQLITE_PATH`): 会话表 / 任务表 / 用户表 / trace span 表
全在里面。而写入发生在**同一个 uvicorn 进程**的多个并发路径上:

  · 每轮 LLM 调用都落 trace span (observability/tracer.py)
  · 任务执行 / 审批 / 巡检各写各的表 (tasks/*)
  · SSE 对话每轮写会话与消息

默认的 rollback-journal 模式下, **读者会阻塞写者**: 写者提交时要拿
EXCLUSIVE 锁, 而任何还开着的读事务都持着 SHARED 锁 —— 于是"一次慢查询"
会让"另一次写入"直接拿到 `database is locked`。

⭐ 关键事实: `PRAGMA journal_mode=WAL` 是**数据库文件的持久属性**,
  不是连接属性 —— 任何连接切一次, 之后**所有**连接都受益。
  所以不需要改 19 处 connect, 启动期切一次就够。

⚠️ WAL 的代价 (写下来, 否则下一个人会"顺手关掉它"):
  · 多出 `-wal` / `-shm` 两个文件 —— 备份/拷贝时要一起拷, 只拷 .db
    会丢掉最后一段未 checkpoint 的写入
  · 单写者: 写仍然串行 (WAL 不提高写吞吐, 只消除读写互斥)
  · 需要文件系统支持共享内存: 本地盘没问题; 网络盘/部分容器挂载可能不支持,
    此时 PRAGMA 会**静默**留在原模式 —— 所以本模块检查返回值并告警,
    不靠"调了就行"
================================================================
"""

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

#: busy_timeout: 撞上锁时最多等多久再报 locked (毫秒)。
#:
#: ⚠️ Python 的 sqlite3.connect 默认 timeout 已经是 5.0 秒, 但那只作用于
#:   `connect()` 的初始锁等待; 事务中途撞锁走的是 busy_timeout。
#:   显式写出来是为了让这个值**可见** —— 锁等待策略不该是"默认值"。
BUSY_TIMEOUT_MS = 5000


def enable_wal(db_path: str | Path) -> bool:
    """把一个 SQLite 库切到 WAL 模式。返回**是否真的切成功了**。

    ⚠️ 返回 False 不是异常: WAL 是**优化**, 切不了不该让服务起不来
      (数据盘是网络盘 / 目录只读 / 文件被别的进程锁着, 都可能切不了)。
      但必须**说出来** —— 静默降级会让人以为并发问题已经解决。

    ⚠️ 会创建不存在的库文件: sqlite3.connect 对不存在的路径会建空库。
      这是运行期库路径, 应用本来也会建它, 所以可接受。
    """
    path = Path(db_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning("[sqlite] %s 无法创建父目录, 跳过 WAL: %s", path, e)
        return False

    try:
        conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000)
    except sqlite3.Error as e:
        logger.warning("[sqlite] %s 打不开, 跳过 WAL: %s", path, e)
        return False

    try:
        # PRAGMA journal_mode=WAL 会返回**切换后的**模式 —— 切不成时它
        # 静默返回原模式(delete/truncate), 不抛异常。所以必须读返回值。
        row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
        mode = (row[0] if row else "") or ""
        if mode.lower() != "wal":
            logger.warning(
                "[sqlite] %s 未能切到 WAL (当前 %s) —— 文件系统可能不支持共享内存; "
                "读写会互相阻塞, 高并发下可能出现 database is locked",
                path, mode or "?",
            )
            return False
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        logger.info("[sqlite] %s 已切到 WAL 模式", path)
        return True
    except sqlite3.Error as e:
        logger.warning("[sqlite] %s 切 WAL 失败: %s", path, e)
        return False
    finally:
        conn.close()


def enable_runtime_wal() -> list[str]:
    """对运行时用到的库开启 WAL。返回**切成功**的库路径列表。

    两个库:
      · SQLITE_PATH         —— 会话 / 任务 / 用户 / trace span（19 处 connect 共用）
      · CHECKPOINT_DB_PATH  —— LangGraph checkpoint（**每一步图执行**都写）

    ⚠️ 路径在**调用时**从 settings 读, 不在 import 期取快照 ——
      测试的路径隔离靠的是 monkeypatch settings, import 期取快照就改不到了
      (同 tasks/queue.py::_conn 的理由)。
    """
    from app.config import settings

    enabled: list[str] = []
    for db_path in (settings.SQLITE_PATH, settings.CHECKPOINT_DB_PATH):
        if not db_path:
            continue
        if enable_wal(db_path):
            enabled.append(str(db_path))
    return enabled
