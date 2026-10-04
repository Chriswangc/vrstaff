"""
================================================================
数据回填迁移脚本: 给现有文档/对话打权限元数据
对应规约: specs/auth-permissions-spec.md 第 2.6 节

设计思路:
1. 幂等迁移: 多次执行结果一致, 用 ALTER TABLE ADD COLUMN + try/except
2. 默认值: author_id='admin', team_id='team_default', is_public=1,
   status='published', security_level='public', read_deny_user='[]'
   — 升级不中断, 现有文档对所有认证用户可见
3. 跨存储同步:
   - SQLite (documents + conversations): ALTER + UPDATE
   - ChromaDB: 更新 chunk metadata (若服务可用)
   - Neo4j: SET Document 节点属性 (若驱动可用)
   - 任何存储失败不阻塞其他存储
4. seed 触发: 创建默认团队 + admin 角色 + 权限码矩阵
================================================================
"""

import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

# 允许从 backend 目录运行
sys.path.insert(0, str(Path(__file__).parent))

from app.config import settings

# 重依赖 (neo4j/chromadb/langchain) 延迟导入, 缺失时优雅降级
# 这样在没装 Docker 的本地机器也能跑 SQLite 部分迁移 (生产必备)
try:
    from app.ingestion.ingest import _ensure_documents_table
except ImportError as e:
    print(f"  [!] 缺重依赖, SQLite 迁移仍可继续: {e}")
    _ensure_documents_table = None

try:
    from app.api.conversation import ensure_db, init_db
except ImportError as e:
    print(f"  [!] 缺重依赖, conversation 部分跳过: {e}")
    init_db = None
    ensure_db = None

# 防御: SQLite 不会自动建父目录, 显式 mkdir
# 当用户从项目根目录 (而非 backend/) 跑 python backend/migrate_permissions.py 时
# settings.SQLITE_PATH 默认 "./data/conversations.db" 相对 CWD 解析, ./data 可能不存在.
from pathlib import Path as _Path

_sqlite_parent = _Path(settings.SQLITE_PATH).parent
_sqlite_parent.mkdir(parents=True, exist_ok=True)
# 若是相对路径, 提示用户绝对路径解析结果 (避免静默写错地方)
print(f"[init] SQLite 父目录: {_sqlite_parent.resolve()} (exists={_sqlite_parent.exists()})")


def _now():
    return datetime.now(UTC).isoformat()


def migrate_sqlite() -> dict:
    """迁移 SQLite: 加列 + 默认值填充 + 创 users/teams/roles/permissions 表."""
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    stats = {"documents_updated": 0, "conversations_updated": 0}

    # 1. documents 表加列 + 旧列默认值
    cur.execute("""
    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        size INTEGER NOT NULL,
        chunk_count INTEGER NOT NULL DEFAULT 0,
        entity_count INTEGER NOT NULL DEFAULT 0,
        relation_count INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'ok',
        progress INTEGER NOT NULL DEFAULT 0,
        stage TEXT NOT NULL DEFAULT '',
        error_msg TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        author_id TEXT,
        team_id TEXT DEFAULT 'team_default',
        is_public INTEGER DEFAULT 1,
        doc_status TEXT DEFAULT 'published',
        read_deny_user TEXT DEFAULT '[]',
        security_level TEXT DEFAULT 'public'
    )""")
    # ⚠️ 逐条字面量 DDL + PRAGMA 判存在: 不给"拼接 SQL"留形状 (安全门禁),
    #   且幂等 —— 列已存在时跳过。
    existing_cols = {r[1] for r in cur.execute("PRAGMA table_info(documents)")}
    if "author_id" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN author_id TEXT")
        print("  [+] documents ADD COLUMN author_id")
    if "team_id" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN team_id TEXT DEFAULT 'team_default'")
        print("  [+] documents ADD COLUMN team_id")
    if "is_public" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN is_public INTEGER DEFAULT 1")
        print("  [+] documents ADD COLUMN is_public")
    if "doc_status" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN doc_status TEXT DEFAULT 'published'")
        print("  [+] documents ADD COLUMN doc_status")
    if "read_deny_user" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN read_deny_user TEXT DEFAULT '[]'")
        print("  [+] documents ADD COLUMN read_deny_user")
    if "security_level" not in existing_cols:
        cur.execute("ALTER TABLE documents ADD COLUMN security_level TEXT DEFAULT 'public'")
        print("  [+] documents ADD COLUMN security_level")

    # 2. documents 默认值填充 (仅对 author_id IS NULL 的旧文档)
    cur.execute(
        """
        UPDATE documents
        SET author_id = 'admin',
            team_id = COALESCE(team_id, 'team_default'),
            is_public = COALESCE(is_public, 1),
            doc_status = COALESCE(doc_status, 'published'),
            read_deny_user = COALESCE(read_deny_user, '[]'),
            security_level = COALESCE(security_level, 'public')
        WHERE author_id IS NULL
        """
    )
    stats["documents_updated"] = cur.rowcount
    print(f"  [+] documents 默认值填充: {cur.rowcount} 行")

    # 3. conversations 表加 user_id + 旧记录归 admin
    cur.execute("""
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        title TEXT DEFAULT '新对话',
        user_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    try:
        cur.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT")
        print("  [+] conversations ADD COLUMN user_id")
    except sqlite3.OperationalError:
        pass
    cur.execute(
        "UPDATE conversations SET user_id = 'admin' WHERE user_id IS NULL"
    )
    stats["conversations_updated"] = cur.rowcount
    print(f"  [+] conversations 默认 user_id=admin: {cur.rowcount} 行")

    # 4. seed users/teams/roles/permissions 表 (与 admin._ensure_tables 同构)
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS teams (
        id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
        description TEXT DEFAULT '', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS roles (
        id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
        description TEXT DEFAULT '', is_system INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS permissions (
        id TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL,
        description TEXT DEFAULT '', category TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS role_permissions (
        role_id TEXT NOT NULL, permission_id TEXT NOT NULL,
        PRIMARY KEY (role_id, permission_id)
    );
    CREATE TABLE IF NOT EXISTS user_roles (
        user_id TEXT NOT NULL, role_id TEXT NOT NULL,
        PRIMARY KEY (user_id, role_id)
    );
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        must_change_password INTEGER DEFAULT 0,
        status TEXT DEFAULT 'active',
        team_id TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    cur.execute(
        "INSERT OR IGNORE INTO teams (id, name, description, created_at) "
        "VALUES (?, ?, ?, ?)",
        ("team_default", "默认团队", "默认全员团队", _now()),
    )
    print("  [+] seed teams/roles/permissions/users 表结构 + team_default")

    conn.commit()
    conn.close()
    return stats


def migrate_chromadb() -> dict:
    """更新 ChromaDB chunk metadata. 服务不可用时优雅跳过."""
    stats = {"chroma_chunks_updated": 0, "skipped": False}
    try:
        from app.retrieval.chroma_store import get_chroma_store
    except Exception as e:
        print(f"  [!] ChromaDB 客户端不可用: {e}")
        stats["skipped"] = True
        return stats
    try:
        store = get_chroma_store()
        # documents collection 所有 chunk 加默认权限字段
        # ChromaDB metadata 仅支持标量, read_deny_user 用空字符串占位
        coll = store.client.get_or_create_collection("documents")
        result = coll.get(include=["metadatas"], limit=10000)
        ids = result.get("ids") or []
        metas = result.get("metadatas") or []
        updates = []
        # strict=True: Milvus 契约上 ids/metas 等长, 错位时中止迁移而非写错元数据
        for cid, meta in zip(ids, metas, strict=True):
            new_meta = dict(meta or {})
            new_meta.setdefault("author_id", "admin")
            new_meta.setdefault("team_id", "team_default")
            new_meta.setdefault("is_public", True)
            new_meta.setdefault("doc_status", "published")
            new_meta.setdefault("security_level", "public")
            updates.append((cid, new_meta))
        for cid, meta in updates:
            coll.update(ids=[cid], metadatas=[meta])
        stats["chroma_chunks_updated"] = len(updates)
        print(f"  [+] ChromaDB chunk metadata 更新: {len(updates)} 条")
    except Exception as e:
        print(f"  [!] ChromaDB 迁移失败 (跳过): {e}")
        stats["skipped"] = True
    return stats


def migrate_neo4j() -> dict:
    """更新 Neo4j Document 节点属性. 驱动不可用时优雅跳过."""
    stats = {"neo4j_docs_updated": 0, "skipped": False}
    try:
        from app.kg.queries import get_neo4j_driver
        driver = get_neo4j_driver()
        with driver.session() as session:
            # 先统计
            cnt = session.run("MATCH (d:Document) RETURN count(d) AS c").single()["c"]
            # 再 SET 默认属性 (只对缺失的)
            result = session.run("""
                MATCH (d:Document)
                WHERE d.author_id IS NULL
                SET d.author_id = 'admin',
                    d.team_id = COALESCE(d.team_id, 'team_default'),
                    d.is_public = COALESCE(d.is_public, true),
                    d.status = COALESCE(d.status, 'published'),
                    d.read_deny_user = COALESCE(d.read_deny_user, []),
                    d.security_level = COALESCE(d.security_level, 'public')
                RETURN count(d) AS updated
            """)
            stats["neo4j_docs_updated"] = result.single()["updated"]
            print(f"  [+] Neo4j Document 节点更新: {stats['neo4j_docs_updated']}/{cnt} 个")
    except Exception as e:
        print(f"  [!] Neo4j 迁移失败 (跳过): {e}")
        stats["skipped"] = True
    return stats


def seed_admin_if_empty() -> bool:
    """users 表为空时, 创建默认 admin (与 admin_api.seed_initial_admin 等效).
    返回是否创建了新 admin.
    """
    import secrets
    import string

    from app.auth.password import hash_password

    conn = sqlite3.connect(settings.SQLITE_PATH)
    try:
        n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if n > 0:
            print(f"  [=] users 表已有 {n} 个用户, 跳过 admin seed")
            return False
        # 固定密码 (本地开发, 从 .env 注入) 或随机密码 (生产默认)
        # ⚠️ 与 app/api/admin.py:seed_initial_admin 保持同一取值来源
        if settings.ADMIN_SEED_PASSWORD:
            initial = settings.ADMIN_SEED_PASSWORD
        else:
            alphabet = string.ascii_letters + string.digits
            initial = "admin" + "".join(secrets.choice(alphabet) for _ in range(12))
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "team_id, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 0, ?, 'active', ?, ?)",
            ("user_admin_seed", "admin", hash_password(initial),
             "team_default", _now(), _now()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
            ("user_admin_seed", "role_admin"),
        )
        conn.execute(
            "INSERT OR IGNORE INTO roles (id, name, description, is_system, created_at) "
            "VALUES (?, ?, ?, 1, ?)",
            ("role_admin", "admin", "系统管理员", _now()),
        )
        conn.commit()
        print(f"  [+] 默认 admin 已创建, 初始密码: {initial}")
        print("      (请登录后立即改密)")
        return True
    finally:
        conn.close()


def main():
    print("=" * 60)
    print("VRstaff 权限元数据迁移脚本")
    print("=" * 60)
    print(f"SQLite: {settings.SQLITE_PATH}")
    print()

    # 1. SQLite 迁移
    print("[1/4] SQLite 迁移...")
    sqlite_stats = migrate_sqlite()
    print()

    # 2. ChromaDB 迁移
    print("[2/4] ChromaDB 迁移 (可选, 服务不可用跳过)...")
    chroma_stats = migrate_chromadb()
    print()

    # 3. Neo4j 迁移
    print("[3/4] Neo4j 迁移 (可选, 驱动不可用跳过)...")
    neo4j_stats = migrate_neo4j()
    print()

    # 4. seed admin
    print("[4/4] Seed 默认 admin...")
    admin_created = seed_admin_if_empty()
    print()

    print("=" * 60)
    print("迁移完成")
    print("=" * 60)
    print(f"SQLite documents: {sqlite_stats['documents_updated']} 行更新")
    print(f"SQLite conversations: {sqlite_stats['conversations_updated']} 行更新")
    print(f"ChromaDB chunks: {chroma_stats['chroma_chunks_updated']} 条更新"
          + (" (skipped)" if chroma_stats["skipped"] else ""))
    print(f"Neo4j Document: {neo4j_stats['neo4j_docs_updated']} 节点更新"
          + (" (skipped)" if neo4j_stats["skipped"] else ""))
    print(f"admin created: {admin_created}")


if __name__ == "__main__":
    main()
