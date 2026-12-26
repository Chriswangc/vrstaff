"""
================================================================
模块名: conversation.py
作用: 对话历史管理 API — PostgreSQL 持久化

设计思路:
  1. ⭐ 切片 5.3：存储底座从 stdlib sqlite3 换成 PostgreSQL。
     → 连接/占位符/异常分类/行取法全部交给适配层 app.storage.dbx
     → **业务语义逐字不变**：函数签名、返回形状、幂等性、SQL 的语义都不动
  2. 为什么端点用 def 而不是 async def？
     → 同步 DB 驱动在 async def 里调用会阻塞事件循环
     → 改用 def 后 FastAPI 自动把端点放进线程池执行，不阻塞其他请求
  3. ⭐ 为什么不再建表、不再开 PRAGMA？
     → schema 的唯一真相源是 Alembic（backend/alembic/versions/0001_baseline.py）
       ⇒ 业务模块再建一次表就是第二份真相源
     → PG 的外键**永远生效**，不需要 SQLite 时代那个连接级开关
     ⇒ 唯一保留的外键仍是 messages.conversation_id → conversations(id)
       ON DELETE CASCADE（与 SQLite 时代显式声明的那一条同款）
================================================================
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import UserContext, get_current_user
from app.storage import dbx

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

#: ⭐⭐⭐ 8-I: 挂起追问**摘要列表**的长度上限。
#:
#: 为什么要有上限: `pending_count` 才是**真总数**(横幅写那个);
#: 而这份列表只用于「**去补充**」跳过去 ⇒ 只需要**最近的那一条**。
#: ⇒ 20 条足够跳, 又不会让一个极端场景把响应撑大。
PENDING_SUMMARY_LIMIT = 20

#: ⭐⭐⭐ 8-K: 搜索用的 LIKE 转义字符。
#:
#: 为什么必须转义: 用户搜 `100%` 时, 不转义的 `%` 会被 LIKE 当成**通配符**
#: ⇒ 搜"100%"会命中"1000"、"1001"… ⇒ 搜出来的东西**与用户要的无关**。
#: ⇒ 转义 `%` `_` `\` 三个字符, 并在 SQL 里写 `ESCAPE '\'`。
LIKE_ESCAPE_CHAR = "\\"

#: 2026-12-05 评审修复 (P1): 改动**别人**的会话 (删除 / 改名) 需要的权限。
#:
#: 为什么不是 user:read:any: 那是「查所有用户对话」—— 一个**读**权限。此前删除与
#: 改名也用它放行 ⇒ 一个只配了「查看所有对话」的角色 (审计 / 质检) 顺手就能
#: 删掉、改掉任何人的会话。读权限不该自带写能力。
MANAGE_CONVERSATIONS_PERMISSION = "user:manage"


def _like_pattern(raw: str) -> str:
    """把用户输入变成 LIKE 的**字面**模式（``%q%``，且 q 里的通配符被转义）。

    ⚠️ 这里只做**模式**的构造, 绝不把输入拼进 SQL —— 模式本身作为**参数**传下去。
    """
    escaped = (
        raw.replace(LIKE_ESCAPE_CHAR, LIKE_ESCAPE_CHAR * 2)
        .replace("%", LIKE_ESCAPE_CHAR + "%")
        .replace("_", LIKE_ESCAPE_CHAR + "_")
    )
    return f"%{escaped}%"


# ============================================================
# 数据库连接与初始化
# ============================================================

#: 兼容入口标记（保留符号，迁移期不删）
#:
#: ⚠️ 为什么还在: 切片 5.3 之前, 本模块的 schema 由"首次使用时建表"保证;
#:   现在 schema 归 Alembic ⇒ 建表动作必须消失, 否则就是第二份真相源。
_db_initialized = False


class _ConnMgr:
    """
    连接管理器（进程级单例 `_conn_mgr`）

    ⭐ 切片 5.3 后它只剩一件事：**给出一条 PG 连接**。

    为什么还保留这个类（而不是让调用方直接 dbx.connect()）:
      1. 调用点遍布全仓（api/chat.py / api/dashboard.py / ingestion 等）,
         迁移期删符号的连带面太大 ⇒ 先让内部换实现, 让调用点零改动;
      2. `reset_for_tests()` 仍是测试与 conftest 的调用点, 保留符号最省事。
    """

    def __init__(self):
        self._initialized = False

    def connect(self) -> dbx.Connection:
        """取一条连接（从 PG 连接池）。

        ⚠️ 与 SQLite 时代的差别: **没有"库文件路径"这回事**了 ——
        连接串在 settings.PG_DSN，池在 app/storage/pool.py。
        """
        return dbx.connect()

    def ensure_db(self):
        """空操作: schema 由 Alembic 管（见模块 docstring 第 3 条）。"""
        self._initialized = True
        global _db_initialized
        _db_initialized = True

    def reset_for_tests(self):
        """测试隔离: 清掉初始化标志（PG 侧没有"路径记忆"要清）。"""
        self._initialized = False


_conn_mgr = _ConnMgr()


def ensure_db():
    """确保数据库已初始化 —— **切片 5.3 后是空操作**。

    ⚠️ 为什么保留这个符号: 调用点遍布全仓, 而"首次使用时建表"这个职责
      已经交给 Alembic ⇒ 这里必须**什么都不做**, 而不是偷偷再建一次表。
    """
    _conn_mgr.ensure_db()


def get_db() -> dbx.Connection:
    """获取数据库连接（PG 连接池里的一条）。"""
    return _conn_mgr.connect()


def init_db(conn: dbx.Connection | None = None):
    """兼容入口 —— **切片 5.3 后是空操作**。

    ⚠️ 为什么保留: migrate_permissions.py 之类的老调用方仍在 import 它。
      建表归 Alembic（0001_baseline）, 业务代码再建一次 = 第二份真相源。
    """
    return None


def _now() -> str:
    """当前时刻的 ISO 文本（**UTC**）。

    ⚠️ 口径: PG 的 timestamptz 统一 UTC; 旧代码写的是**服务器本地时间**
      (`datetime.now()`) ⇒ 迁移期统一到 UTC（与 alembic 基线的说明一致）。
    """
    return datetime.now(UTC).isoformat()


def _iso(value: Any) -> Any:
    """timestamptz → ISO 文本（保持"读出来是字符串"的形状不变）。

    ⚠️ 为什么: PG 读出来是 datetime 对象, 而业务代码/前端一直按**字符串**用
      ⇒ 这里转回文本, 免得下游多出一处类型分支（同 auth/user_repo.py::_iso）。
    """
    return value.isoformat() if isinstance(value, datetime) else value


# ============================================================
# 请求/响应模型
# ============================================================


class CreateConversationRequest(BaseModel):
    title: str = "新对话"
    # ⭐⭐ 允许客户端指定会话 id (2026-10-29 浏览器级回归抓到的真实缺陷)。
    #
    #   背景: 前端的"新建会话"是**本地草稿** —— 它自己生成 id, 并且**从不落库**
    #   (后端要等第一条消息走完才 ensure 出这一行)。于是:
    #     用户新建会话 → 改了个名字 → 刷新 ⇒ 名字**和**会话一起没了,
    #   因为改名走的是 PUT /conversations/{id}/title, 而那一行根本不存在(404),
    #   而前端 rename() 吞掉异常 ⇒ 静默失败。
    #
    #   ⇒ 让创建接口接受客户端给的 id, 前端就能"先把它建出来, 再改名"。
    #   ⚠️ 归属校验必须有: id 是客户端给的, 不能让它顶掉**别人**的会话
    #   (见 create_conversation 里的 existing 分支)。
    id: str | None = None


class RenameConversationRequest(BaseModel):
    title: str


class PinConversationRequest(BaseModel):
    """置顶 / 取消置顶（2026-12-15）。

    置顶是会话自身属性（落 conversations.pinned），列表按
    `pinned DESC, updated_at DESC` 排 ⇒ 置顶会话永远排在列表最前，
    且刷新页面后仍然保留。
    """

    pinned: bool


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

    ⚠️⚠️ 8-V: **建行只应发生在"用户发起了这一轮"的地方**（请求入口）。
      流的收尾处曾经也调它 —— 于是"用户在这一轮跑完之前把会话删了"，
      收尾时又给它建回来一行，而且那次调用**没带 user_id** ⇒
      复活出来的是一行 `user_id=NULL` 的孤儿：
        · 原属主在列表里看不见它（列表按 user_id 过滤）
        · admin 看得见它（admin 看到全部行）
        · ⭐ 原属主**再也删不掉它**（删除端点的归属判据 user_id 不匹配 ⇒ 404）
      ⇒ 收尾处改为走 persist_turn()（先查存在性，不存在就整轮跳过）。
    """
    ensure_db()
    conn = get_db()
    try:
        now = _now()
        conn.execute(
            "INSERT OR IGNORE INTO conversations (id, title, user_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (conversation_id, title or "新对话", user_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()


def conversation_exists(conversation_id: str) -> bool:
    """这条会话现在还在吗（8-V：删除语义的真判据）。

    ⭐ 为什么单独一个函数而不是"建行 + 查":
      建行是**副作用**（把已删的会话复活），而"这一轮该不该落库"是**判定**。
      两者混在一起 ⇒ 收尾处为了落库就顺手把行建回来 ⇒ 删掉的会话复活。
      ⇒ 这里只读不写，调用方自己决定"要写还是要跳过"。
    """
    ensure_db()
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT 1 FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def conversation_owner(conversation_id: str) -> tuple[bool, str | None]:
    """这条会话在不在; 在的话属主是谁（**只读**）。

    返回 ``(exists, user_id)``: 不存在 ⇒ ``(False, None)``; 存在但无属主
    (早期孤儿行) ⇒ ``(True, None)``。
    ⭐ 与 conversation_exists 同款纪律: 判定不建行 —— 读一下不该把已删的会话复活。
    """
    ensure_db()
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if row is None:
            return False, None
        return True, (row["user_id"] or None)
    finally:
        conn.close()


def chat_conversation_allowed(exists: bool, owner: str | None, caller_id: str) -> bool:
    """对话入口的归属判据（纯函数）: 这个调用者能不能在这次会话里说话。

    ⭐⭐ 为什么要有一道校验 (2026-12-05 评审修复, P0):
      ``ensure_conversation`` 是 ``INSERT OR IGNORE`` —— 会话**已存在**时什么都不做,
      也不问它是谁的。此前对话入口只调了它 ⇒ 知道 conversation_id 就能续写别人的
      会话: 图跑在别人的 thread 上 (历史与挂起的追问都读得到), 还能把自己的
      这一轮写进去。而 conversation_id 可以从 /api/traces/recent 里拿到。
    判据: 会话不存在 (本轮新建, 归调用者) / 属主就是调用者 ⇒ 允许;
          属主是别人 ⇒ 拒绝。
    ⚠️ 无属主的历史行 (user_id 为空) 维持原行为 —— 谁拿到 id 都能用。这类行是
      早期孤儿 (见 ensure_conversation 的 8-V 注释), id 是随机串, 不可枚举。
    """
    return (not exists) or (owner is None) or (owner == caller_id)


def persist_turn(
    conversation_id: str,
    msg_id: str,
    user_content: str,
    assistant_content: str,
) -> bool:
    """把这一轮（用户问 + 助手答）落库 —— **会话已被删除则整轮跳过**（8-V）。

    ⭐⭐ 为什么"跳过"比"复活"对:
      用户在流式生成期间删掉了这条会话 ⇒ 他的意图很明确: **这条不要了**。
      复活它 ⇒ 库里多一行他看不见、也删不掉的孤儿（见 ensure_conversation 的注释）。
      跳过 ⇒ 删了就是删了, 库与用户的心智一致。

    返回是否真的落库了（False = 会话已被删除, 这一轮被丢弃）。
    """
    if not conversation_exists(conversation_id):
        return False
    try:
        save_message(conversation_id, f"{msg_id}_user", "user", user_content)
        save_message(conversation_id, msg_id, "assistant", assistant_content)
    except dbx.IntegrityError:
        # ⭐ 会话在"查存在性"与"写消息"之间被删了 ⇒ 外键约束拦下 ⇒ 同样跳过。
        #   ⚠️ 注意 `INSERT OR IGNORE` **不吞**外键违规(实测: 只对 UNIQUE/NOT NULL/CHECK 生效),
        #     所以这里必须自己接住, 否则整条流会以 500 收场。
        #     PG 侧同理: 适配层把它翻成 ON CONFLICT DO NOTHING, 而外键违规
        #     (SQLSTATE 23503) 仍会抛出 ⇒ 适配层映射成 dbx.IntegrityError。
        #   不吞其它异常: 一次真正的写失败不该被当成"会话已删"。
        return False
    return True


def save_message(conversation_id: str, msg_id: str, role: str, content: str):
    """保存单条消息并更新对话时间戳"""
    conn = get_db()
    try:
        now = _now()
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


def set_pending_interrupt(conversation_id: str, pending: bool):
    """标记/取消标记「这条会话正挂在诊断追问上」(2026-10-29 · D-8)。

    ⭐⭐ 为什么要**落库**(而不是只放在 checkpointer 里):
      挂起态的**权威判定**在 checkpointer(thread_id=conversation_id)——
      那是 LangGraph 的内部结构, 列表接口要在一次请求里回答
      "这 50 条会话里哪几条挂起了" ⇒ 逐条 aget_state 是 N 次异步 IO。

      ⇒ 落一列做**镜像**: chat.py 在"真的挂起"时置位、在"这一轮跑完"时清零,
        列表接口直接读这一列。

    ⚠️ 为什么这个镜像**不会骗人**:
      · 置位点与清零点都在 chat.py 里那两处(唯一出入口), 不会漏。
      · 若镜像与 checkpointer 短暂不一致(例如 checkpoint 库被清空),
        下一次消息进来时 chat.py 会走**普通轮**(没检测到 pending)
        ⇒ 那一轮结束时清零 ⇒ 镜像自愈, 不会永远挂着"等你补充"。

    ⚠️ 会话行不存在时**不建行**: 这里只 UPDATE —— 建行是 ensure_conversation
      的职责, 免得凭空造出一条空会话(侧栏会多出"新对话")。

    ⭐⭐ 切片 5.3: pending_interrupt 在 PG 里是 **boolean** ⇒ 写侧必须写
      True/False —— 写 1/0 会被 PG 拒（integer 塞不进 boolean 列）。
    """
    if not conversation_id:
        return
    ensure_db()
    conn = get_db()
    try:
        conn.execute(
            "UPDATE conversations SET pending_interrupt = ? WHERE id = ?",
            (bool(pending), conversation_id),
        )
        conn.commit()
    finally:
        conn.close()


def _read_pending_interrupt(conversation_id: str) -> bool:
    """读某条会话的「挂起追问」标记 (D-8) —— **测试用**的读路径。

    ⚠️ 为什么带下划线前缀: 它**只被测试调用** ⇒ 公共 API 上留一个
    "只有测试在用"的函数 = 死代码 ⇒ 用 `_` 前缀如实标出它的地位。
    列表接口走批量 SELECT(逐条查是 N 次 IO), 详情端点已经在手里有整行。
    """
    if not conversation_id:
        return False
    try:
        ensure_db()
        conn = get_db()
    except Exception:
        return False
    try:
        row = conn.execute(
            "SELECT pending_interrupt FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        return bool(row["pending_interrupt"]) if row else False
    except Exception:
        return False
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
    q: str = "",
    user: UserContext = Depends(get_current_user),
):
    """获取对话列表, 按 updated_at 降序, 按当前用户过滤 (admin 可见全部).

    ⭐ 分页 (2026-09-29): 曾一次性返回全部会话 —— 生产库被测试数据堆到
    478 条时, admin 每次登录都要拉全量, 前端侧栏全量渲染。
    现在 limit 默认 50、上限 200, 并返回同过滤条件下的 total。

    ⭐⭐⭐ 8-K 搜索: `q` 按**标题**过滤(与前端原口径逐字一致), 覆盖**全部**可见行。

    为什么必须有它(2026-10-30 探针实测, backend/tests/zzprobe_search.py):
      · 搜索原本是**前端**对**已加载的那一页**(≤50)做的客户端过滤
        ⇒ 排在第一页之外的会话**根本搜不到** ⇒ 用户以为对话丢了;
      · 后端接口**完全不认识**搜索参数(带 `?q=` 的请求返回**同样** 50 行、
        同样 total ⇒ FastAPI 静默忽略未知参数)。
    ⇒ 搜索必须落在**服务端**, 且过滤条件要**同时**作用在
      **列表**与**三个计数**(total / mine_count / others_count)上 ——
      否则界面会写「命中 3 条」而实际命中 30 条。

    ⚠️ 挂起横幅的 pending_count / pending_conversations **不受 q 影响**:
      横幅说的是"有 N 个对话在等你补充信息"(**全局**信号), 与当前搜索无关;
      且「去补充」要跳到的那条**未必匹配**当前关键词 ⇒ 过滤掉它反而跳不过去。
      ⇒ 两个口径**不能混**: 搜索过滤的是**列表**, 横幅说的是**全局**。
    """
    # 上限钳制: 防止 limit=99999 把整库拖出来
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))

    # ⭐⭐⭐ 8-K: 搜索条件。空查询 ⇒ 完全不过滤(保持原行为)。
    #   ⚠️ 过滤条件以**参数**形式进 SQL(不拼字符串) ⇒ 注入面为零。
    #   ⚠️ **不用 f-string 拼 WHERE 片段** —— 本文件一贯的纪律(拼接形状过不了安全门禁);
    #     三条查询(列表 / total / mine_count)里各写一遍**字面量** ILIKE 子句,
    #     且**三条的子句顺序一致**(ILIKE 在前、归属在后) ⇒ 参数顺序不会写错行。
    #   ⚠️⭐ 子句顺序是**被守卫钉住**的: 8-H/8-I 的变异锚点指向"归属条件所在的那一行",
    #     改顺序会让那些锚点命中 0 次或 2 次 ⇒ 变异清单自检当场报错(不是静默失效)。
    #   ⭐⭐ 切片 5.3: 用 **ILIKE** 而不是 LIKE ——
    #     SQLite 的 LIKE 对 ASCII **不区分大小写**, PG 的 LIKE **区分**
    #     ⇒ 换库后不改这一处, "搜 zebrafish 就找不到 ZebraFish Report" (口径回归)。
    search_term = (q or "").strip()
    search_flag = 1 if search_term else 0
    like_pattern = _like_pattern(search_term) if search_term else ""

    conn = get_db()
    try:
        is_admin_view = user.has_permission("user:read:any")
        # ⭐ 一条字面量 SQL 兼容两种视角: (? = 1 OR c.user_id = ?) ——
        #   admin 传 1 放行全库, 普通用户传 0 落到 user_id 过滤。
        #   不再用 f-string 拼 WHERE 片段 (拼接 SQL 形状过不了安全门禁)。
        admin_flag = 1 if is_admin_view else 0

        rows = conn.execute(
            """
            SELECT c.id, c.title, c.created_at, c.updated_at,
                   c.user_id,
                   c.pending_interrupt,
                   c.pinned,
                   COALESCE(u.username, '(已删除用户)') AS owner_name,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON c.id = m.conversation_id
            LEFT JOIN users u     ON c.user_id = u.id
            WHERE (? = 0 OR c.title ILIKE ? ESCAPE '\\')
              AND (? = 1 OR c.user_id = ?)
            -- ⭐⭐ 切片 5.3: GROUP BY 里**必须带上 u.username** ——
            --   SQLite 允许"选一个没进 GROUP BY 的列"（取组内任意一行）,
            --   PG 把它当**错误**(column must appear in the GROUP BY clause)。
            --   带上之后分组结果**逐字不变**（u.username 由 c.user_id 唯一决定）。
            GROUP BY c.id, u.username
            -- ⭐ 2026-12-15: 置顶优先; 同档内仍按 updated_at DESC (最近更新在前)
            ORDER BY c.pinned DESC, c.updated_at DESC
            LIMIT ? OFFSET ?
        """,
            (search_flag, like_pattern, admin_flag, user.id, limit, offset),
        ).fetchall()

        # ⚠️ total 必须走**同一过滤条件**, 且**不带 JOIN** ——
        #   JOIN messages 后一个会话会展开成多行, COUNT(*) 会重复计数。
        #   同样, 普通用户分支必须带 WHERE user_id, 否则会看到
        #   "总数 478" 却只翻得到自己那几条。
        total_row = conn.execute(
            "SELECT COUNT(*) FROM conversations c "
            "WHERE (? = 0 OR c.title ILIKE ? ESCAPE '\\') "
            "AND (? = 1 OR c.user_id = ?)",
            (search_flag, like_pattern, admin_flag, user.id),
        ).fetchone()
        assert total_row is not None
        total = total_row[0]

        # ⭐⭐ mine_count / others_count (2026-10-30 批次 8-H):
        #   "我名下有多少条会话" —— **不受分页限制**。
        #
        #   为什么 total 不够用:
        #     · admin 的 total 是**全部可见行数**(含别人的), 不是"我的";
        #     · 普通用户的 total 只算 `user_id = ?` 的**严格**自己的,
        #       而产品口径是「**缺省即自己**」(无归属的也算自己的,
        #       见 Sidebar.tsx:82-89) ⇒ 两个口径不相等。
        #   ⇒ 前端拿 total 当"我的会话"计数, 在两种角色下**都不对**。
        #
        #   ⚠️ 口径必须与产品**逐字一致**, 且**两个口径在同一条 SQL 里复合**:
        #     · 第一段 `(? = 1 OR c.user_id = ?)` = **与列表同一可见范围**
        #       (普通用户看不见无归属会话 ⇒ 那条不能算进 mine_count,
        #        否则标题会写"我的会话 (11)"而用户永远看不到第 11 条);
        #     · 第二段 `(c.user_id IS NULL OR c.user_id = ?)` = **缺省即自己**。
        #   ⇒ admin: 61(60 自己 + 1 无归属) / viewer: 10(只有自己的)。
        #   ⚠️⭐ 8-K: **搜索时这三个计数必须与列表走同一个过滤条件** ——
        #     否则界面会写「命中 3 条」而实际命中 30 条
        #     (前端原本就是"搜索中用已加载页内的命中数" ⇒ 同样是说谎, 只是范围不同)。
        mine_row = conn.execute(
            "SELECT COUNT(*) FROM conversations c "
            "WHERE (? = 0 OR c.title ILIKE ? ESCAPE '\\') "
            "AND (? = 1 OR c.user_id = ?) AND (c.user_id IS NULL OR c.user_id = ?)",
            (search_flag, like_pattern, admin_flag, user.id, user.id),
        ).fetchone()
        assert mine_row is not None
        mine_count = mine_row[0]
        # others_count 用**减法**而不是独立查: total 与 mine_count 同源同范围,
        # ⇒ 两种角色下都成立 (admin: 71-61=10 / viewer: 10-10=0)。
        # ⚠️ 不能用 "total - 严格 own": 普通用户的 total 不含无归属行, 会减成负数。
        others_count = total - mine_count

        # ⭐⭐⭐ pending_count / pending_conversations (2026-10-30 批次 8-I):
        #   "有 N 个对话在等你补充信息" —— 这个 N 必须是**真总数**。
        #
        #   为什么 total / mine_count 都不够用:
        #     挂起追问的会话**可能排在第一页之外**(列表按 updated_at DESC,
        #     分页上限 50) ⇒ 前端只看得见**已加载的那一页** ⇒ 横幅会
        #     **整个不出现**(实测: 挂起那条在第二页时, 第一页 pending=True 的有 0 条)
        #     ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
        #
        #   ⚠️ 口径与 mine_count **同一个复合**(可见范围 × 缺省即自己):
        #     · 可见范围: 与列表同一 ⇒ 普通用户看不见无归属会话 ⇒ 那条不能算;
        #     · 归属: 「缺省即自己」⇒ admin 看得见无归属的, 也算自己的;
        #     · ⭐ **别人的挂起不算** —— 横幅说的是"等**我**补充",
        #       别人的挂起会话不是等 admin 补的。
        #   ⇒ 与 mine_count 一条 SQL 形状, 只是多一个 pending_interrupt = TRUE。
        #   ⚠️⭐ 8-K: 这里**故意不加**搜索条件 —— 横幅是**全局**信号
        #     ("有 N 个对话在等你补充信息"), 与当前搜索无关;
        #     且「去补充」要跳的那条**未必匹配**当前关键词 ⇒ 过滤掉反而跳不过去。
        #     ⇒ 搜索过滤的是**列表**, 横幅说的是**全局** —— 两个口径不能混。
        #   ⭐⭐ 切片 5.3: pending_interrupt 在 PG 里是 **boolean** ⇒ 比较必须写 TRUE
        #     （写 1 会报 "operator does not exist: boolean = integer"）。
        pending_where = (
            "WHERE (? = 1 OR c.user_id = ?) AND (c.user_id IS NULL OR c.user_id = ?) "
            "AND c.pending_interrupt = TRUE"
        )
        pending_count_row = conn.execute(
            f"SELECT COUNT(*) FROM conversations c {pending_where}",
            (admin_flag, user.id, user.id),
        ).fetchone()
        assert pending_count_row is not None
        pending_count = pending_count_row[0]
        # ⭐ 摘要列表: 前端要**跳到**那条会话 ⇒ 必须拿到它的 id/标题/时间。
        #   ⚠️ JOIN messages 后一个会话会展开成多行 ⇒ 用子查询取条数, 不 JOIN。
        #   上限 20: pending_count 才是真总数, 列表只用于"跳过去"。
        pending_rows = conn.execute(
            "SELECT c.id, c.title, c.created_at, c.updated_at, c.user_id, "
            "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count "
            f"FROM conversations c {pending_where} "
            "ORDER BY c.updated_at DESC LIMIT ?",
            (admin_flag, user.id, user.id, PENDING_SUMMARY_LIMIT),
        ).fetchall()

        return {
            "conversations": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    # ⭐ 切片 5.3: PG 的 timestamptz 读出来是 datetime ⇒ 转回 ISO 文本,
                    #   保持"API 响应里是字符串"的形状不变（下游/前端不用加类型分支）。
                    "created_at": _iso(row["created_at"]),
                    "updated_at": _iso(row["updated_at"]),
                    "message_count": row["message_count"],
                    # ⭐⭐ D-8: 这条会话正挂在诊断追问上(等用户补充信息)?
                    #   前端据此**不自动选中**它 —— 否则用户在别处问的任何问题
                    #   都会被后端当成"对旧追问的回复"⇒ 问题被吞。
                    #   ⚠️ 必须是 bool: 0/1 会让"这个字段有没有"变得含糊。
                    "pending_interrupt": bool(row["pending_interrupt"]),
                    # ⭐ 2026-12-15: 置顶状态 —— 列表排序已按 pinned DESC 优先
                    #   (前端同口径渲染, 刷新后顺序仍一致)。
                    "pinned": bool(row["pinned"]),
                    # 前端据此区分"我的会话"与"其他用户"
                    "owner_id": row["user_id"] or "",
                    "owner_name": row["owner_name"],
                }
                for row in rows
            ],
            "total": total,
            # ⭐⭐ 8-H: 按归属分组的**总条数**(不受分页限制) ——
            #   前端侧栏的分组括号要用它, 否则显示的是"已加载的那一页"的条数。
            "mine_count": mine_count,
            "others_count": others_count,
            # ⭐⭐⭐ 8-I: 挂起追问的**真总数**与**摘要列表** ——
            #   前端的挂起横幅要用它, 否则挂起会话排在第一页之外时横幅**整个消失**。
            "pending_count": pending_count,
            "pending_conversations": [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "created_at": _iso(row["created_at"]),
                    "updated_at": _iso(row["updated_at"]),
                    "message_count": row["message_count"],
                    "pending_interrupt": True,
                    "owner_id": row["user_id"] or "",
                }
                for row in pending_rows
            ],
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
        row = conn.execute("""
            SELECT COUNT(*) FROM conversations c
            LEFT JOIN users u ON c.user_id = u.id
            WHERE u.id IS NULL OR c.user_id IS NULL
        """).fetchone()
        assert row is not None
        return row[0]
    finally:
        conn.close()


def purge_orphan_conversations(dry_run: bool = False) -> dict:
    """删除孤儿会话及其消息。返回 {"conversations": N, "messages": M}。

    ⚠️ 消息**显式删除**, 不依赖 ON DELETE CASCADE:
       SQLite 时代级联依赖连接级 `PRAGMA foreign_keys=ON`(漏开就静默失效);
       PG 时代外键**永远生效**, 但显式两段删除仍然保留 ——
       判据要落在"删完 messages 真的没了"这个**效果**上, 而不是"级联应该会干活"。
       (另: 存量库里可能有 SQLite 时代绕过外键写进去的孤儿消息。)

    dry_run=True 时只统计不删除 —— 清理不可逆, 先看清楚再动手。
    """
    conn = get_db()
    try:
        orphan_ids = [
            r[0]
            for r in conn.execute("""
                SELECT c.id FROM conversations c
                LEFT JOIN users u ON c.user_id = u.id
                WHERE u.id IS NULL OR c.user_id IS NULL
            """).fetchall()
        ]
        if not orphan_ids:
            return {"conversations": 0, "messages": 0, "dry_run": dry_run}

        placeholders = ",".join("?" * len(orphan_ids))
        msg_row = conn.execute(
            f"SELECT COUNT(*) FROM messages WHERE conversation_id IN ({placeholders})",
            orphan_ids,
        ).fetchone()
        assert msg_row is not None
        msg_count = msg_row[0]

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
    """新建对话 (自动写入当前 user_id).

    ⭐ 客户端可指定 id (见 CreateConversationRequest.id 的说明):
      · id 合法且未被占用 → 用它建行(前端本地草稿的 id 就此变成真 id)
      · id 已被**同一用户**占用 → 幂等: 更新标题, 返回这一行
      · id 已被**别人**占用 → 409(绝不能让客户端顶掉别人的会话)
    """
    import re
    import uuid

    now = _now()
    title = req.title if req and req.title else "新对话"

    conv_id = None
    if req and req.id:
        # ⚠️ id 会进 SQL(参数化, 不怕注入) 与 URL 路径 ⇒ 形状必须收窄
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", req.id):
            raise HTTPException(status_code=400, detail="会话 id 格式不合法")
        conv_id = req.id
    if not conv_id:
        conv_id = f"conv_{uuid.uuid4().hex[:12]}"

    conn = get_db()
    try:
        if req and req.id:
            existing = conn.execute(
                "SELECT user_id, created_at FROM conversations WHERE id = ?",
                (conv_id,),
            ).fetchone()
            if existing:
                # ⚠️ 归属校验: 别人的会话不能被顶掉
                # ⭐ 2026-12-16 评审修复: 判据改用与改名/删除/置顶同一个
                #   MANAGE_CONVERSATIONS_PERMISSION —— 此前误用**读**权限
                #   user:read:any ("查所有用户对话") 放行了**写**(改别人标题)。
                if existing["user_id"] and existing["user_id"] != user.id:
                    if not user.has_permission(MANAGE_CONVERSATIONS_PERMISSION):
                        raise HTTPException(status_code=409, detail="会话 id 已被占用")
                conn.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                    (title, now, conv_id),
                )
                conn.commit()
                return {
                    "id": conv_id,
                    "title": title,
                    # ⭐ 切片 5.3: 读出来的是 timestamptz ⇒ 转回 ISO 文本
                    "created_at": _iso(existing["created_at"]),
                }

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
            # ⭐ 切片 5.3: timestamptz → ISO 文本（形状与 SQLite 时代一致）
            "created_at": _iso(conv["created_at"]),
            "updated_at": _iso(conv["updated_at"]),
            # ⭐⭐ D-8: 这条会话正挂在诊断追问上(等用户补充信息)?
            #   前端在**切换会话**时载入本详情 ⇒ 顺手把挂起态也带上,
            #   界面就能立刻知道"这条在等我" (不必等下一次刷列表)。
            "pending_interrupt": bool(conv["pending_interrupt"]),
            # ⭐ 2026-12-15: 详情同样带出置顶态（切会话时界面立刻知道）
            "pinned": bool(conv["pinned"]),
            "messages": [
                {
                    "id": msg["id"],
                    "role": msg["role"],
                    "content": msg["content"],
                    "created_at": _iso(msg["created_at"]),
                }
                for msg in messages
            ],
        }
    finally:
        conn.close()


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    user: UserContext = Depends(get_current_user),
):
    """删除对话及其所有消息 **+ 跨轮 checkpoint**. 非 owner 非 admin → 404 隔离.

    ⭐⭐⭐ 8-V: 为什么必须连带删 checkpoint —— 否则"删除"只删了一半:
      会话的"删除"此前只定义在**业务库两张表**上, 而跨轮状态(checkpoint)
      住在**另一个存储**里(thread_id = conversation_id) ⇒
      删掉一条**挂起中**的会话后, 那个 thread 仍处于"挂着追问"的状态;
      此后**任何**发给这个 conversation_id 的消息都会走 Command(resume=message)
      ⇒ 用户的新问题被当成对旧追问的补充**吞掉**, 回答的是旧问题。

      ⚠️ 端点为什么从 `def` 改成 `async def`:
        清 checkpoint 必须 await saver.adelete_thread (它是异步的)
        ⇒ 端点必须是 async。
        而业务库那两行是**同步**驱动 ⇒ 仍用 asyncio.to_thread 挪出事件循环
        (理由同本文件头部"为什么端点用 def"; 这里只把**必须异步**的那段留下)。
    """
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission(MANAGE_CONVERSATIONS_PERMISSION):
            raise HTTPException(status_code=404, detail="对话不存在")
    finally:
        conn.close()

    # ⭐ 业务库删除: 同步驱动挪出事件循环 (端点是 async, 不能直接裸调)
    def _delete_rows() -> None:
        conn2 = get_db()
        try:
            conn2.execute(
                "DELETE FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            )
            conn2.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            conn2.commit()
        finally:
            conn2.close()

    await asyncio.to_thread(_delete_rows)

    # ⭐⭐ 8-V: 清 checkpoint —— 删会话 = 删掉它的**全部**内容。
    #   ⚠️ checkpoint 里存着**完整对话正文** ⇒ 不删它 = 界面说"已删除",
    #      正文还躺在库里 (隐私/合规面)。
    #   ⚠️ 这一步**失败不许让整个删除失败**: 业务库那两行已经删掉了,
    #      抛 500 会让前端以为"什么都没删"(而实际已删) ⇒ 记日志后继续。
    try:
        # ⭐ 切片 1：旧图（app/graph/）已删 ⇒ checkpoint 归**内核**（app/agent/kernel/）管。
        from app.agent.kernel.router import get_checkpointer

        saver = await get_checkpointer()
        # ⭐ A6: thread_id = `{conversation_id}:{agent_id}`（主管 `:supervisor`）
        #   ⇒ 删除会话时必须连带清主管线与已声明专家的线程（旧裸 id 一并清）。
        thread_ids = [conversation_id, f"{conversation_id}:supervisor"]
        try:
            from app.packs.runtime import get_active_pack

            for agent in getattr(get_active_pack(), "agents", ()) or ():
                if getattr(agent, "role", "") == "supervisor":
                    continue
                thread_ids.append(f"{conversation_id}:{agent.id}")
        except Exception:  # noqa: BLE001 - 包不可用只清已知线程
            pass
        seen_ids: set[str] = set()
        for tid in thread_ids:
            if tid in seen_ids:
                continue
            seen_ids.add(tid)
            try:
                await saver.adelete_thread(tid)
            except Exception as e:  # noqa: BLE001 - 单线程清理失败不阻断其余清理
                logging.getLogger(__name__).warning(
                    "[conversation] 删除会话 %s 时清 checkpoint 线程 %s 失败: %s",
                    conversation_id,
                    tid,
                    e,
                )
    except Exception as e:  # noqa: BLE001 —— 清理失败不该阻断删除
        logging.getLogger(__name__).warning(
            "[conversation] 删除会话 %s 时清 checkpoint 失败: %s", conversation_id, e
        )

    return {"deleted": True, "id": conversation_id}


@router.put("/{conversation_id}/title")
def rename_conversation(
    conversation_id: str,
    req: RenameConversationRequest,
    user: UserContext = Depends(get_current_user),
):
    """重命名对话标题. 仅 owner 或持有 user:manage 者可操作."""
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission(MANAGE_CONVERSATIONS_PERMISSION):
            raise HTTPException(status_code=404, detail="对话不存在")
        if not req.title.strip():
            raise HTTPException(status_code=422, detail="标题不能为空")
        now = _now()
        conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (req.title.strip(), now, conversation_id),
        )
        conn.commit()
        return {"ok": True, "id": conversation_id, "title": req.title.strip()}
    finally:
        conn.close()


@router.put("/{conversation_id}/pin")
def pin_conversation(
    conversation_id: str,
    req: PinConversationRequest,
    user: UserContext = Depends(get_current_user),
):
    """置顶 / 取消置顶会话. 仅 owner 或持有 user:manage 者可操作.

    ⚠️ 不动 updated_at: 置顶只改变排序优先级（pinned DESC），
    若顺手把 updated_at 顶到最新, 取消置顶后它的位置就会永久漂到最前,
    与「取消置顶恢复原顺序」的直觉不符。
    """
    conn = get_db()
    try:
        conv = conn.execute(
            "SELECT user_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conv["user_id"] != user.id and not user.has_permission(MANAGE_CONVERSATIONS_PERMISSION):
            raise HTTPException(status_code=404, detail="对话不存在")
        pinned = bool(req.pinned)
        conn.execute(
            "UPDATE conversations SET pinned = ? WHERE id = ?",
            (pinned, conversation_id),
        )
        conn.commit()
        return {"ok": True, "id": conversation_id, "pinned": pinned}
    finally:
        conn.close()
