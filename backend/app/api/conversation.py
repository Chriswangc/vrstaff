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
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import settings


router = APIRouter(prefix="/api/conversations", tags=["conversations"])


# ============================================================
# 数据库连接与初始化
# ============================================================

# 延迟初始化标记——避免在模块导入时建库（此时数据目录可能还不存在）
_db_initialized = False


def ensure_db():
    """确保数据库已初始化（延迟到首次使用时）"""
    global _db_initialized
    if not _db_initialized:
        from pathlib import Path
        Path(settings.SQLITE_PATH).parent.mkdir(parents=True, exist_ok=True)
        init_db()
        _db_initialized = True


def get_db() -> sqlite3.Connection:
    """获取数据库连接"""
    ensure_db()
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    # 启用外键约束（SQLite 默认关闭，必须每个连接显式开启）
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """初始化数据库表"""
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT '新对话',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    conn.close()


# ============================================================
# 请求/响应模型
# ============================================================

class CreateConversationRequest(BaseModel):
    title: str = "新对话"


# ============================================================
# 持久化辅助函数（供 chat.py 调用）
# ============================================================

def ensure_conversation(conversation_id: str, title: str = "新对话"):
    """
    确保对话记录存在（不存在则创建）

    为什么需要这个函数？
      前端自己生成 conversation_id，第一次发消息时数据库里还没有这行。
      如果直接 save_message，会插入引用不存在对话的孤儿消息。
      INSERT OR IGNORE 保证幂等：存在则跳过，不存在则创建。
    """
    ensure_db()
    conn = get_db()
    try:
        now = datetime.now().isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conversation_id, title or "新对话", now, now),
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
            "INSERT OR REPLACE INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (msg_id, conversation_id, role, content, now),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()


# ============================================================
# API 端点（def 而非 async def：让 FastAPI 在线程池中执行同步 DB 操作）
# ============================================================

@router.get("")
def list_conversations():
    """获取对话列表，按 updated_at 降序"""
    conn = get_db()
    try:
        rows = conn.execute("""
            SELECT c.*, COUNT(m.id) as message_count
            FROM conversations c
            LEFT JOIN messages m ON c.id = m.conversation_id
            GROUP BY c.id
            ORDER BY c.updated_at DESC
        """).fetchall()

        return {
            "conversations": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "message_count": row["message_count"],
                }
                for row in rows
            ]
        }
    finally:
        conn.close()


@router.post("")
def create_conversation(req: Optional[CreateConversationRequest] = None):
    """新建对话"""
    conv_id = f"conv_{datetime.now().strftime('%Y%m%d%H%M%S')}_{id(req)}"
    now = datetime.now().isoformat()
    title = req.title if req and req.title else "新对话"

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conv_id, title, now, now),
        )
        conn.commit()
        return {"id": conv_id, "title": title, "created_at": now}
    finally:
        conn.close()


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str):
    """获取对话详情（含消息历史）"""
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()

        if not conv:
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
def delete_conversation(conversation_id: str):
    """
    删除对话及其所有消息

    虽然 PRAGMA foreign_keys=ON 已启用 CASCADE，
    这里仍显式删消息——双保险，避免连接配置遗漏时留下孤儿数据
    """
    conn = get_db()
    try:
        conn.execute(
            "DELETE FROM messages WHERE conversation_id = ?",
            (conversation_id,),
        )
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        conn.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="对话不存在")
        return {"deleted": True, "id": conversation_id}
    finally:
        conn.close()