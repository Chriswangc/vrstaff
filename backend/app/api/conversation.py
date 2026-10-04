"""
================================================================
模块名: conversation.py
作用: 对话历史管理 API — SQLite 持久化

设计思路:
  1. 为什么用 SQLite 而不是 MySQL？
     → Demo 场景零配置，单文件数据库足够
     → 对话历史的并发量不高，SQLite 性能完全够用
  2. 为什么端点用 def 而不是 async def？
     → sqlite3 是同步库，async def 里调用会阻塞事件循环
     → 改用 def 后 FastAPI 自动把端点放进线程池执行，不阻塞其他请求
  3. 为什么要手动开 PRAGMA foreign_keys？
     → SQLite 默认不启用外键约束，ON DELETE CASCADE 形同虚设
     → 每个连接都要显式开启（PRAGMA 是连接级别的，不是库级别的）
================================================================
"""

import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import UserContext, get_current_user
from app.config import settings

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


# ============================================================
# 数据库连接与初始化
# ============================================================

# 延迟初始化标记——避免在模块导入时建库（此时数据目录可能还不存在）
_db_initialized = False


class _ConnMgr:
    """
    SQLite 连接管理器（进程级单例 `_conn_mgr`）

    设计:
      1. 懒建库: 首次 connect()/ensure_db() 才建目录 + 建表（模块导入期不碰磁盘）
      2. 路径感知: settings.SQLITE_PATH 变化时自动失效表初始化标志
      3. 迁移: 老库缺 user_id 列时自动 ALTER TABLE 补齐
    """

    def __init__(self):
        self._conn_path: str | None = None
        self._initialized = False

    def connect(self) -> sqlite3.Connection:
        """
        每次返回新连接 (现有调用方语义: 用完即 close).

        路径变化 (测试切换 SQLITE_PATH) 时自动失效表初始化标志.
        """
        path = settings.SQLITE_PATH
        if self._conn_path != path:
            from pathlib import Path
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn_path = path
            self._initialized = False  # 新路径 → 表初始化状态失效
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        # 启用外键约束（SQLite 默认关闭，必须每个连接显式开启）
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def ensure_db(self):
        conn = self.connect()  # 路径变化时自动失效 _initialized
        if self._initialized:
            return
        init_db(conn)
        self._migrate_user_id_column(conn)
        conn.commit()
        self._initialized = True
        global _db_initialized
        _db_initialized = True
        conn.close()  # Windows: 释放文件句柄, 否则测试 teardown 无法删除 tmp 库

    def _migrate_user_id_column(self, conn: sqlite3.Connection):
        """老库迁移: conversations 缺 user_id 列时补齐 (幂等)"""
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)").fetchall()]
        if cols and "user_id" not in cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT")

    def reset_for_tests(self):
        """测试隔离: 重置初始化标志与路径记忆"""
        self._conn_path = None
        self._initialized = False


_conn_mgr = _ConnMgr()


def ensure_db():
    """确保数据库已初始化（延迟到首次使用时）"""
    _conn_mgr.ensure_db()


def get_db() -> sqlite3.Connection:
    """获取数据库连接"""
    ensure_db()
    return _conn_mgr.connect()


def init_db(conn: sqlite3.Connection | None = None):
    """初始化数据库表 (conn 缺省时自建连接 — 兼容旧调用方)"""
    own_conn = conn is None
    conn = conn or sqlite3.connect(settings.SQLITE_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT '新对话',
            user_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    # 幂等迁移: 老库无 user_id 列时 ALTER TABLE 补上
    try:
        conn.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT")
    except Exception:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            conversation_id TEXT NOT NULL,
            id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (conversation_id, id),
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    if own_conn:
        conn.close()


# ============================================================
# 请求/响应模型
# ============================================================

class CreateConversationRequest(BaseModel):
    title: str = "新对话"


class RenameConversationRequest(BaseModel):
    title: str


# ============================================================
# 持久化辅助函数（供 chat.py 调用）
# ============================================================

def ensure_conversation(conversation_id: str, title: str = "新对话", user_id: str | None = None):
    """
    确保对话记录存在（不存在则创建）

    为什么需要这个函数？
      前端自己生成 conversation_id，第一次发消息时数据库里还没有这行。
      如果直接 save_message，会插入引用不存在对话的孤儿消息。
      INSERT OR IGNORE 保证幂等：存在则跳过，不存在则创建。

    user_id: 会话所属用户（用于会话隔离，SPEC 1.6 节）
    """
    ensure_db()
    conn = get_db()
    try:
        now = datetime.now().isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO conversations (id, title, user_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (conversation_id, title or "新对话", user_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()


def save_message(conversation_id: str, msg_id: str, role: str, content: str):
    """保存单条消息并更新对话时间戳"""
    conn = get_db()
    try:
        now = datetime.now().isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (msg_id, conversation_id, role, content, now),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()


def load_messages(conversation_id: str, limit: int = 50) -> list[dict]:
    """
    加载指定会话的消息历史（按时间升序，最近 N 条）

    参数:
        conversation_id: 会话 ID
        limit: 最大加载条数（默认 50）

    返回:
        [{"role": "user"|"assistant", "content": "..."}, ...]
        按 created_at 升序排列，空会话或无会话返回空列表
    """
    ensure_db()
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? "
            "ORDER BY created_at ASC LIMIT ?",
            (conversation_id, limit),
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]
    finally:
        conn.close()


# ============================================================
# API 端点（def 而非 async def：让 FastAPI 在线程池中执行同步 DB 操作）
# ============================================================

@router.get("")
def list_conversations(
    limit: int = 50,
    offset: int = 0,
    user: UserContext = Depends(get_current_user),
):
    """获取对话列表, 按 updated_at 降序, 按当前用户过滤 (admin 可见全部).

    ⭐ 分页 (2026-09-29): 曾一次性返回全部会话 —— 生产库被测试数据堆到
    478 条时, admin 每次登录都要拉全量, 前端侧栏全量渲染。
    现在 limit 默认 50、上限 200, 并返回同过滤条件下的 total。

    ⭐ owner_name: 前端要"明显区分自己的与他人的对话"(分区展示),
    必须知道每条会话归谁 —— 而 conversations 表只有 user_id, username 在
    users 表, 所以这里 LEFT JOIN 出来。

    ⚠️ LEFT JOIN 而非 INNER JOIN: 孤儿会话(user_id 无对应用户)在清理后
    理论上不该存在, 但清理与读取之间有时间窗, 也可能有人手工删过 users 行。
    INNER JOIN 会让它们**从列表静默消失** —— 用户会以为对话丢了。
    LEFT JOIN + COALESCE 兜底成 "(已删除用户)", 让它可见但归属明确
    (AGENTS.md 约定 #14: 静默降级不得反噬业务链路)。
    """
    # 上限钳制: 防止 limit=99999 把整库拖出来
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))

    conn = get_db()
    try:
        is_admin_view = user.has_permission("user:read:any")
        # ⭐ 一条字面量 SQL 兼容两种视角: (? = 1 OR c.user_id = ?) ——
        #   admin 传 1 放行全库, 普通用户传 0 落到 user_id 过滤。
        #   不再用 f-string 拼 WHERE 片段 (拼接 SQL 形状过不了安全门禁)。
        admin_flag = 1 if is_admin_view else 0

        rows = conn.execute("""
            SELECT c.id, c.title, c.created_at, c.updated_at,
                   c.user_id,
                   COALESCE(u.username, '(已删除用户)') AS owner_name,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON c.id = m.conversation_id
            LEFT JOIN users u     ON c.user_id = u.id
            WHERE (? = 1 OR c.user_id = ?)
            GROUP BY c.id
            ORDER BY c.updated_at DESC
            LIMIT ? OFFSET ?
        """, (admin_flag, user.id, limit, offset)).fetchall()

        # ⚠️ total 必须走**同一过滤条件**, 且**不带 JOIN** ——
        #   JOIN messages 后一个会话会展开成多行, COUNT(*) 会重复计数。
        #   同样, 普通用户分支必须带 WHERE user_id, 否则会看到
        #   "总数 478" 却只翻得到自己那几条。
        total = conn.execute(
            "SELECT COUNT(*) FROM conversations c WHERE (? = 1 OR c.user_id = ?)",
            (admin_flag, user.id),
        ).fetchone()[0]

        return {
            "conversations": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "message_count": row["message_count"],
                    # 前端据此区分"我的会话"与"其他用户"
                    "owner_id": row["user_id"] or "",
                    "owner_name": row["owner_name"],
                }
                for row in rows
            ],
            "total": total,
        }
    finally:
        conn.close()


# ============================================================
# 孤儿会话清理 (2026-09-29 污染事故的补救)
# ============================================================

def count_orphan_conversations() -> int:
    """统计孤儿会话数 (user_id 为空, 或在 users 表中不存在)。

    这些是测试写生产库留下的垃圾: 实测 478 条里 455 条属于此类。
    """
    conn = get_db()
    try:
        return conn.execute("""
            SELECT COUNT(*) FROM conversations c
            LEFT JOIN users u ON c.user_id = u.id
            WHERE u.id IS NULL OR c.user_id IS NULL
        """).fetchone()[0]
    finally:
        conn.close()


def purge_orphan_conversations(dry_run: bool = False) -> dict:
    """删除孤儿会话及其消息。返回 {"conversations": N, "messages": M}。

    ⚠️ 消息**显式删除**, 不依赖 ON DELETE CASCADE:
       级联删除要求连接开 `PRAGMA foreign_keys=ON`(虽然 _ConnMgr.connect()
       已经开了), 但一旦某条路径用了没开 PRAGMA 的连接(比如 admin.py 的
       `_conn()`), 级联就会静默失效 —— 删完留下一堆孤儿 messages,
       而 messages 表自己又没有外键, 没人会发现。显式两段删除更可靠。

    dry_run=True 时只统计不删除 —— 清理不可逆, 先看清楚再动手。
    """
    conn = get_db()
    try:
        orphan_ids = [
            r[0] for r in conn.execute("""
                SELECT c.id FROM conversations c
                LEFT JOIN users u ON c.user_id = u.id
                WHERE u.id IS NULL OR c.user_id IS NULL
            """).fetchall()
        ]
        if not orphan_ids:
            return {"conversations": 0, "messages": 0, "dry_run": dry_run}

        placeholders = ",".join("?" * len(orphan_ids))
        msg_count = conn.execute(
            f"SELECT COUNT(*) FROM messages WHERE conversation_id IN ({placeholders})",
            orphan_ids,
        ).fetchone()[0]

        if dry_run:
            return {"conversations": len(orphan_ids), "messages": msg_count, "dry_run": True}

        conn.execute(
            f"DELETE FROM messages WHERE conversation_id IN ({placeholders})",
            orphan_ids,
        )
        conn.execute(
            f"DELETE FROM conversations WHERE id IN ({placeholders})",
            orphan_ids,
        )
        conn.commit()
        return {"conversations": len(orphan_ids), "messages": msg_count, "dry_run": False}
    finally:
        conn.close()


@router.post("")
def create_conversation(
    req: CreateConversationRequest | None = None,
    user: UserContext = Depends(get_current_user),
):
    """新建对话 (自动写入当前 user_id)."""
    import uuid
    conv_id = f"conv_{uuid.uuid4().hex[:12]}"
    now = datetime.now().isoformat()
    title = req.title if req and req.title else "新对话"

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO conversations (id, title, user_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (conv_id, title, user.id, now, now),
        )
        conn.commit()
        return {"id": conv_id, "title": title, "created_at": now}
    finally:
        conn.close()


@router.get("/{conversation_id}")
def get_conversation(
    conversation_id: str,
    user: UserContext = Depends(get_current_user),
):
    """获取对话详情（含消息历史）. 非 owner 非 admin → 404 隔离."""
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()

        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission("user:read:any"):
            raise HTTPException(status_code=404, detail="对话不存在")

        messages = conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conversation_id,),
        ).fetchall()

        return {
            "id": conv["id"],
            "title": conv["title"],
            "created_at": conv["created_at"],
            "updated_at": conv["updated_at"],
            "messages": [
                {
                    "id": msg["id"],
                    "role": msg["role"],
                    "content": msg["content"],
                    "created_at": msg["created_at"],
                }
                for msg in messages
            ],
        }
    finally:
        conn.close()


@router.delete("/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    user: UserContext = Depends(get_current_user),
):
    """删除对话及其所有消息. 非 owner 非 admin → 404 隔离."""
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission("user:read:any"):
            raise HTTPException(status_code=404, detail="对话不存在")
        conn.execute(
            "DELETE FROM messages WHERE conversation_id = ?",
            (conversation_id,),
        )
        conn.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        conn.commit()
        return {"deleted": True, "id": conversation_id}
    finally:
        conn.close()


@router.put("/{conversation_id}/title")
def rename_conversation(
    conversation_id: str,
    req: RenameConversationRequest,
    user: UserContext = Depends(get_current_user),
):
    """重命名对话标题. 仅 owner 或 admin 可操作."""
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission("user:read:any"):
            raise HTTPException(status_code=404, detail="对话不存在")
        if not req.title.strip():
            raise HTTPException(status_code=422, detail="标题不能为空")
        now = datetime.now().isoformat()
        conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (req.title.strip(), now, conversation_id),
        )
        conn.commit()
        return {"ok": True, "id": conversation_id, "title": req.title.strip()}
    finally:
        conn.close()
