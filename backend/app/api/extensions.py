"""
================================================================
模块名: extensions.py
作用: 扩展源管理 API (MCP / 自定义 API / WeKnora 等)
     替代原 WeknoraManager 只读界面, 允许用户动态添加/启用/测试扩展源
================================================================
"""

import json
import logging
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import UserContext, get_current_user, require_permission
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/extensions", tags=["extensions"])

#: ⭐ 内置数字员工 demo MCP server (P1 ⑦ "各自挂载 MCP 能力服务器")。
#: 计划 §3: 员工↔server 的绑定写在 config JSON 的 **employee_id** 字段 ——
#: 拓展管理页可直接改绑定/改风险档/启停, 改的瞬间就是改员工的能力。
#: 风险档是 **server 级**(同一 server 内所有工具共享); 要按工具分档就拆 server。
#: 仅供 employee 调用: config.employee_id 为空 = 未绑定, 任何员工都调不到它
#: (能力必须显式授予 —— 与动作总线"缺省最严"同一方向)。
BUILTIN_MCP_SERVERS: tuple[dict, ...] = (
    {
        "id": "hr_server",
        "name": "HR 事务系统 (demo)",
        "description": "入职工单/员工档案/权限申请 (可逆写, 自动执行+审计) — hr_assistant 专用",
        "risk": "WRITE",
        "script": "hr_server.py",
        "employee_id": "hr_assistant",
    },
    {
        "id": "finance_server",
        "name": "财务系统 (demo)",
        "description": "报销口径/报销提交(需审批)/报销查询 — finance 专用",
        "risk": "EXTERNAL",
        "script": "finance_server.py",
        "employee_id": "finance",
    },
    {
        "id": "sales_server",
        "name": "销售系统 (demo)",
        "description": "线索登记/商机查询与推进 (可逆写) — sales 专用",
        "risk": "WRITE",
        "script": "sales_server.py",
        "employee_id": "sales",
    },
    {
        "id": "ops_server",
        "name": "运营数据系统 (demo)",
        "description": "经营指标/报表草稿 (只读) — ops 专用",
        "risk": "READ",
        "script": "ops_server.py",
        "employee_id": "ops",
    },
    # ⭐⭐⭐ 新增工作区能力 (P1/P2 — 数字员工真实执行):
    #   workspace_server (read/write/edit, WRITE 档) —— it_support 工具三件套,
    #     自动放行 (可逆写) + 审计, 路径严格落在 WORKSPACE_DIR 之内。
    #   shell_server (bash, DESTRUCTIVE 档) —— 任意 shell 命令, 每次必审批。
    #     WORKSPACE_DIR 作为 cwd 注入 (与 MCP_STATE_DIR 同款 env 通道)。
    #   绑定 it_support 试点, 拓展管理页可改 employee_id 调整授权。
    #   安全模型见 mcp_servers/_workspace.py 头注释 + specs/task-action-spec.md §5。
    {
        "id": "workspace_server",
        "name": "工作区文件 (demo)",
        "description": "read/write/edit 三件套, 路径白名单 WORKSPACE_DIR — it_support 试点 (可逆写, 自动执行+审计)",
        "risk": "WRITE",
        "script": "workspace_server.py",
        "employee_id": "it_support",
    },
    {
        "id": "shell_server",
        "name": "工作区 Shell (demo)",
        "description": "bash 单工具, cwd=WORKSPACE_DIR, DESTRUCTIVE 每条必审批 — it_support 试点",
        "risk": "DESTRUCTIVE",
        "script": "shell_server.py",
        "employee_id": "it_support",
    },
)

#: server 脚本目录: backend/mcp_servers/
_MCP_SERVER_DIR = Path(__file__).resolve().parents[2] / "mcp_servers"

# ============================================================
# ⭐ 扩展源的状态词汇表 —— status 必须反映**真实可达性**, 不是启用态
# ============================================================
#: 状态取值(唯一真相源, 前端按同一套词汇渲染, 两侧不许各写一套):
#:   active      —— 启用 且 **探活通过**(真的可达)
#:   inactive    —— 用户停用了
#:   unavailable —— 启用, 但该能力在本部署**不可用**(如 WEKNORA_ENABLED=false)
#:   error       —— 启用, 但探活失败(连不上/报错/脚本不存在)
#:   unknown     —— 启用, 但**从未探过活** —— 界面必须显示「未检测」,
#:                  绝不能显示「运行中」
#:
#: ⚠️ 为什么要五个而不是原来的一个 'active':
#:   原来 status 只有 'active'/'inactive', 且 'active' 是**启动期写死**的,
#:   之后只在改 enabled 时跟着动一下。于是界面在说谎:
#:     - WeKnora 服务不可达(实测 health_check()=False)→ 页面照样写「运行中」
#:     - 内置 MCP server 脚本路径错了/子进程起不来 → 同样「运行中」
#:   用户没有任何办法从界面上看出真相, 而"运行中"三个字会让人以为它在正常工作
#:   —— 这就是"假绿"。'unknown' 是最关键的一档: **没测过就不能说它好**。
STATUS_ACTIVE = "active"
STATUS_INACTIVE = "inactive"
STATUS_UNAVAILABLE = "unavailable"
STATUS_ERROR = "error"
STATUS_UNKNOWN = "unknown"

#: 落库时用这个, 表示"还没探过"
STATUS_SEED_UNKNOWN = STATUS_UNKNOWN


def ensure_builtin_mcp_servers() -> list[str]:
    """幂等注册内置 demo MCP server, 返回 id 列表。

    真正的写入在 _ensure_extensions_table 内(与 WeKnora 内置同一处,
    保证任何首次触达 extensions 表的路径都会带上它们); 本函数是给
    lifespan / 演示脚本 / 测试的显式入口。
    """
    _ensure_extensions_table()
    return [s["id"] for s in BUILTIN_MCP_SERVERS]


class ExtensionCreate(BaseModel):
    """
    新建 / 更新扩展源的请求体。

    ⚠️ 字段**必须是 Optional 且默认 None**, 不能给非 None 默认值:
    同名 POST 走的是 upsert 分支 (写 UPDATE), 所以"没传的字段"必须能被
    区分于"传了默认值"。若 `enabled` 默认 True、`config` 默认 {}、
    `description` 默认 "", 那么一个只想改描述的 POST 会顺手把
    **被禁用的源重新启用**、把它的 config 覆盖成空 —— 源重新开始
    被每次检索调用, 且带着空配置。
    """
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = None
    type: str | None = Field(None, pattern="^(mcp|api|weknora)$")
    config: dict | None = None
    enabled: bool | None = None


class ExtensionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: dict | None = None
    enabled: bool | None = None


class ExtensionTestRequest(BaseModel):
    query: str = "test query"


class Extension(BaseModel):
    id: str
    name: str
    description: str
    type: str
    config: dict
    enabled: bool
    status: str
    created_at: str
    updated_at: str
    #: ⭐ 探活结论落库(而不是现算): 探活要起子进程/发网络请求,
    #: 列表接口每次现算会把打开拓展页变成"等 6 个 server 依次起来"。
    #: 代价是结论会过时 —— 所以必须同时给出**探活时间**, 让界面能说清
    #: "这是上一次检测的结果", 而不是冒充实时状态。
    probed_at: str | None = None
    #: 上次探活的人话结论(给界面做 tooltip)
    status_detail: str | None = None


def _conn():
    return sqlite3.connect(settings.SQLITE_PATH)


def _ensure_extra_columns(conn) -> None:
    """给存量 extensions 表补 probed_at / status_detail 两列。

    ⚠️ SQLite 的 `ALTER TABLE ... ADD COLUMN` **不支持 IF NOT EXISTS**,
    所以只能先查 pragma 再决定要不要加 —— 每次调用都查是廉价的
    (表就十几行, pragma 是 O(1) 的元数据读)。
    ⚠️ 加列必须是**加法**: 不改既有列的语义, 也不回填假数据。
       probed_at 留空 = "没探过", 正好是迁移需要的判据。
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(extensions)")}
    for col, ddl in (("probed_at", "ALTER TABLE extensions ADD COLUMN probed_at TEXT"),
                     ("status_detail", "ALTER TABLE extensions ADD COLUMN status_detail TEXT")):
        if col not in existing:
            conn.execute(ddl)


def _ensure_extensions_table():
    conn = _conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS extensions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                type TEXT NOT NULL,
                config TEXT DEFAULT '{}',
                enabled INTEGER DEFAULT 1,
                status TEXT DEFAULT 'unknown',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                probed_at TEXT,
                status_detail TEXT
            )
        """)
        # ⭐ 存量库补两列(加列是**加法**, 不改既有语义)。
        #   probed_at/status_detail 记"上次探活的时间与结论" ——
        #   没有它们, status 只能"现算", 而现算意味着每次打开拓展页
        #   都要起 6 个 MCP 子进程(页面卡住数秒), 所以宁可存结论 + 存时间。
        _ensure_extra_columns(conn)
        # ⚠️ 写入侧去重不能只靠应用层的 "SELECT ... LIMIT 1 然后 UPDATE":
        #   那是 TOCTOU —— 两个并发 POST(双击/重试) 之间仍会各插一行,
        #   而 list_enabled() 的读侧去重只保证"不重复调用", 保证不了数据不脏。
        #   UNIQUE 约束才是数据库级的最后一道闸。
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_extensions_name ON extensions(name)"
            )
        except sqlite3.IntegrityError:
            # 存量脏数据里有同名行(实测 93 行 / 仅 5 个 name) → 建索引失败。
            # 此时退化成"读侧去重 + 写侧 upsert"的应用层方案, 功能不受影响,
            # 但必须报出来: 否则没人知道库里还有重复行, 也无从判断何时能清理。
            dup = conn.execute(
                "SELECT name, COUNT(*) c FROM extensions GROUP BY name HAVING c > 1"
            ).fetchall()
            logger.warning(
                "[extensions] name 唯一索引创建失败: 库中仍有 %d 个同名扩展源 "
                "(如 %s)。读侧已去重, 功能正常; 清理重复行后可自动建立约束。",
                len(dup), ", ".join(str(r[0]) for r in dup[:3]),
            )
        now = datetime.now(UTC).isoformat()
        conn.execute("""
            INSERT OR IGNORE INTO extensions
                (id, name, description, type, config, enabled, status, created_at, updated_at)
            VALUES ('ext_weknora_builtin', 'WeKnora (内置)',
                    '默认外部知识库, 不可删除', 'weknora', '{}', 1, 'unknown',
                    ?, ?)
        """, (now, now))
        # ⭐ 内置数字员工 demo MCP server (P1 ⑦): 与 WeKnora 内置同一先例 ——
        #   INSERT OR IGNORE 以 **id** 为键, 用户在拓展管理里的编辑(改绑定/
        #   改风险档/启停)不会被启动重种子覆盖; 删除后重启会回来(demo 组件)。
        for s in BUILTIN_MCP_SERVERS:
            config = json.dumps(
                {
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(_MCP_SERVER_DIR / s["script"])],
                    "risk": s["risk"],
                    "employee_id": s["employee_id"],
                },
                ensure_ascii=False,
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO extensions
                    (id, name, description, type, config, enabled, status,
                     created_at, updated_at)
                VALUES (?, ?, ?, 'mcp', ?, 1, 'unknown', ?, ?)
                """,
                (s["id"], s["name"], s["description"], config, now, now),
            )
        # ⭐⭐ 迁移: 把"从没探过活却写着 active"的行改成 unknown。
        #   这些行是旧版启动期写死的 —— 它们从来没被验证过, 显示「运行中」
        #   是**假绿**。probed_at IS NULL 就是"没探过"的证据:
        #   探过的行一定带 probed_at, 所以这条 UPDATE 不会踩掉真结论,
        #   也不会反复执行(第二遍就 0 行可改了)。
        conn.execute(
            "UPDATE extensions SET status=? WHERE probed_at IS NULL AND status=?",
            (STATUS_UNKNOWN, STATUS_ACTIVE),
        )
        conn.commit()
    finally:
        conn.close()


def _row_to_ext(row) -> Extension:
    """行 → Extension。

    ⚠️ 兼容两种行宽: 9 列(旧 SELECT / 旧测试的元组)与 11 列(带 probed_at
    与 status_detail)。存量代码与测试里有手写的 9 元组, 直接按固定下标取
    会 IndexError —— 而那会让"加两列"这种纯加法变成破坏性变更。
    """
    extra = list(row[9:11]) if len(row) >= 11 else []
    probed_at = extra[0] if len(extra) > 0 else None
    status_detail = extra[1] if len(extra) > 1 else None
    return Extension(
        id=row[0], name=row[1], description=row[2] or "", type=row[3],
        config=json.loads(row[4] or "{}"),
        enabled=bool(row[5]), status=row[6],
        created_at=row[7], updated_at=row[8],
        probed_at=probed_at, status_detail=status_detail,
    )


def _dedup_by_name(rows) -> list:
    """
    按 name 去重, **保留最近修改过的那条**。

    ⚠️ 顺序敏感: 必须先按 updated_at DESC 排序再"每个 name 只留第一条"。
    随便留哪条都不行 —— 重复行里最新配置才代表用户当前意图, 而"最早那条"
    会让用户编辑保存后看不到效果(读侧返回的根本不是他改的那一行)。

    SQLite 在 DESC 排序下把 NULL 排到最后, 所以 updated_at 缺失的脏数据
    会正确地让位给有时间的行。
    """
    seen: set[str] = set()
    unique: list = []
    for r in rows:
        name = r[1]
        if name in seen:
            continue
        seen.add(name)
        unique.append(r)
    return unique


def list_all():
    """
    列出所有扩展源 (UI + 状态汇总用)。

    ⚠️ 同样要去重: 库里可能有历史遗留的同名行(实测 93 行 / 仅 5 个 name)。
    不去重的话, 用户在列表里会看到 13 条一模一样的源, 分不清哪条才是
    真正生效的那条 —— 点开编辑也会编辑到一条读侧永远不会返回的行。
    """
    _ensure_extensions_table()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at, "
            "probed_at, status_detail "
            "FROM extensions ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        return [_row_to_ext(r) for r in _dedup_by_name(rows)]
    finally:
        conn.close()


def list_enabled():
    """
    RAG 检索内部调用: 仅返回已启用扩展源.

    ⚠️ 必须按 name 去重 (取最近修改过的那条):
    历史版本对 name 没有唯一性约束, 重复提交会不断追加行 —— 本机实测
    93 行 / 仅 5 个不同 name。不去重的话, 每次检索会把同一个源重复调用
    十几遍: 变慢、日志刷屏、外部 API 配额被白白消耗。
    写入侧已改成同名 upsert + UNIQUE 索引, 这里再去重是为了**存量脏数据
    也能立刻受益** —— 只修写入的话, 老库要等用户手工清理才会好转。
    """
    _ensure_extensions_table()
    conn = _conn()
    try:
        # ⚠️ 这里的 _conn() **不设 row_factory** (返回 tuple), 所以按 r[1] 取列名。
        # 写成 r["name"] 会 TypeError → 整个 list_enabled 抛异常 → 五路检索的
        # 扩展源路彻底失效。
        #
        # (别改成给 _conn() 加 row_factory: 它被本模块所有函数共用, 一改就波及
        #  全部调用点, 属于超出本次修复范围的行为变更。)
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at, "
            "probed_at, status_detail "
            "FROM extensions WHERE enabled=1 ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        return [_row_to_ext(r) for r in _dedup_by_name(rows)]
    finally:
        conn.close()


def get_by_id(ext_id: str):
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at, "
            "probed_at, status_detail "
            "FROM extensions WHERE id=?",
            (ext_id,),
        ).fetchone()
        return _row_to_ext(row) if row else None
    finally:
        conn.close()


def _effective_status(ext: Extension) -> str:
    """对外的"当前状态" = 存储态 + 两个**当下就能判定**的事实。

    - 停用 → inactive(用户关掉了)
    - WeKnora 但 WEKNORA_ENABLED=false → unavailable(部署里根本没开这个能力)
    - 其余 → 落库的探活结论(active / error / unknown)

    ⚠️ 为什么"停用"和"不可用"要分开: 两者的**处置方式**不同 ——
      inactive 要在拓展管理页把开关打开; unavailable 要改部署配置
      (WEKNORA_ENABLED)。合成一个词, 用户就不知道该改哪里。
    """
    if not ext.enabled:
        return STATUS_INACTIVE
    if ext.type == "weknora" and not settings.WEKNORA_ENABLED:
        return STATUS_UNAVAILABLE
    return ext.status or STATUS_UNKNOWN


def _effective_detail(ext: Extension) -> str:
    """状态的一句话说明(给界面做 tooltip)。没有结论就说没结论。"""
    if not ext.enabled:
        return "已在拓展管理页停用"
    if ext.type == "weknora" and not settings.WEKNORA_ENABLED:
        return "WEKNORA_ENABLED=false —— 本部署未启用 WeKnora"
    return ext.status_detail or ""


def _record_probe(ext_id: str, outcome: dict) -> None:
    """把探活结论落库(status + status_detail + probed_at)。

    ⚠️ **不动 updated_at**: updated_at 决定同名去重时"哪一行才是用户
    改过的那条"(见 _dedup_by_name)。探活改配置语义之外的东西, 探一次
    就让一行陈旧副本变成"最新", 于是用户编辑的那条反而读不到了 ——
    症状是"保存成功但没生效"。探活是只读观测, 不该参与配置排序。
    """
    now = datetime.now(UTC).isoformat()
    conn = _conn()
    try:
        conn.execute(
            "UPDATE extensions SET status=?, status_detail=?, probed_at=? WHERE id=?",
            (
                outcome.get("status") or STATUS_UNKNOWN,
                outcome.get("detail") or "",
                now,
                ext_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


async def probe_extension(ext: Extension) -> dict:
    """真实探活: 返回 {ok, status, detail, tools, error}。

    ⭐ 探活**绝不发副作用**:
      - MCP   → tools/list(协议自带的只读枚举, 不调任何工具)
      - WeKnora → 健康检查
      - 通用 API → 一次 GET 可达性判断(不提交业务请求)
    为什么强调这一点: 拓展页的「测试」是"看看这个源通不通", 而内置
    server 上挂着 `submit_reimbursement` 这种**会写业务数据**的工具 ——
    探活若去调工具, 一个"看看"的动作就会真的建单。
    """
    etype = ext.type
    cfg = ext.config if isinstance(ext.config, dict) else {}

    if etype == "weknora":
        if not settings.WEKNORA_ENABLED:
            return {
                "ok": False,
                "status": STATUS_UNAVAILABLE,
                "detail": "WEKNORA_ENABLED=false —— 本部署未启用 WeKnora",
                "tools": [],
                "error": "WEKNORA_ENABLED=false",
            }
        from app.retrieval.weknora_client import health_check

        ok = bool(health_check())
        return {
            "ok": ok,
            "status": STATUS_ACTIVE if ok else STATUS_ERROR,
            "detail": (
                f"WeKnora 可达 ({settings.WEKNORA_BASE_URL})"
                if ok
                else f"WeKnora 不可达 ({settings.WEKNORA_BASE_URL})"
            ),
            "tools": [],
            "error": None if ok else "健康检查失败",
        }

    if etype == "mcp":
        from app.retrieval.mcp_client import probe_mcp_server

        out = await probe_mcp_server(cfg)
        if out.get("ok"):
            names = [n for n in (out.get("tools") or []) if n]
            detail = (
                f"MCP 可达, 发现 {len(names)} 个工具: {', '.join(names)}"
                if names
                else "MCP 可达, 但没有发现任何工具"
            )
            return {
                "ok": True,
                "status": STATUS_ACTIVE,
                "detail": detail,
                "tools": names,
                "error": None,
            }
        err = out.get("error") or "未知原因"
        return {
            "ok": False,
            "status": STATUS_ERROR,
            "detail": f"MCP 不可达: {err}",
            "tools": [],
            "error": err,
        }

    # 通用 API: 只判断"地址通不通", 不提交业务请求。
    url = str(cfg.get("url") or "")
    if not url:
        return {
            "ok": False,
            "status": STATUS_ERROR,
            "detail": "配置里没有 url —— 无法探活",
            "tools": [],
            "error": "缺少 url",
        }
    # ⚠️⚠️ 必须先过 SSRF 校验: 检索通路(search_custom_api)走的是
    #   custom_api_client._validate_url, 探活**不能**成为它的旁路 ——
    #   否则一个指向 169.254.169.254 的 api 源, 检索会被拦住, 探活却照样
    #   把云元数据读回来。"能配置"不等于"能绕过防护"。
    try:
        from app.retrieval.custom_api_client import _validate_url

        _validate_url(url)
    except Exception as exc:  # noqa: BLE001 - 校验失败是结论
        err = f"{type(exc).__name__}: {exc}"
        return {
            "ok": False,
            "status": STATUS_ERROR,
            "detail": f"地址被安全策略拒绝: {err}",
            "tools": [],
            "error": err,
        }
    try:
        import httpx

        resp = httpx.get(url, timeout=5.0, headers=cfg.get("headers") or {})
        # ⚠️ 任何 HTTP 状态码都说明"服务有响应"(4xx/5xx 也是通的);
        #    只有连不上/超时才算不可达。
        return {
            "ok": True,
            "status": STATUS_ACTIVE,
            "detail": f"HTTP {resp.status_code} ({url})",
            "tools": [],
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 - 探活失败是结论, 不是异常
        err = f"{type(exc).__name__}: {exc}"
        return {
            "ok": False,
            "status": STATUS_ERROR,
            "detail": f"不可达: {err}",
            "tools": [],
            "error": err,
        }


#: 查看扩展源**完整配置**需要的权限 (2026-12-05 评审修复, P1)。
#: Extension.config 里是凭据: MCP 服务器的 env / args、自定义 API 的 headers /
#: api_key。列表端点只要求登录, 此前对所有登录用户原样下发 config —— 任何只读
#: 账号都能从 /api/extensions 读走全部扩展源的密钥。
#: ⭐ 与「创建 / 修改 / 测试」同一个权限: 不能改的人本来就用不到配置。
MANAGE_EXTENSIONS_PERMISSION = "user:manage"


def redact_extension_config(d: dict) -> dict:
    """无管理权限的调用者看不到 config: 整体置空, 并显式标出「被隐藏了」。

    ⚠️ 不做按键名的"聪明"脱敏 (只遮 api_key / token 之类的键): 凭据会藏在任意
      键下面 —— headers: {"X-Auth": ...}、args: ["--token", "..."]、env: {...}。
      漏一个键的脱敏看起来仍在工作, 那比不脱敏更危险。
    """
    return {**d, "config": {}, "config_redacted": True}


@router.get("", response_model=dict)
def list_extensions(user: UserContext = Depends(get_current_user)):
    """列出所有扩展源 (内置 + 用户添加)。

    ⚠️ 返回的 status 是**对外状态**(_effective_status), 不是库里那一列:
      库里存的是"上次探活的结论", 而对外状态还要叠加"当下就能判定"的
      两件事(用户停用 / WEKNORA_ENABLED=false)。前端只认这一份。
    ⭐ 没有用户管理权限 (user:manage) 的调用者拿不到 config (凭据), 见
      MANAGE_EXTENSIONS_PERMISSION。
    """
    may_manage = user.has_permission(MANAGE_EXTENSIONS_PERMISSION)
    out = []
    for e in list_all():
        d = e.model_dump()
        d["status"] = _effective_status(e)
        d["status_detail"] = _effective_detail(e)
        if not may_manage:
            d = redact_extension_config(d)
        out.append(d)
    return {"extensions": out}


@router.post("", status_code=201, response_model=dict)
def create_extension(
    req: ExtensionCreate,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """
    添加扩展源. 仅 admin.

    ⚠️ 同名即更新 (upsert), 不是每次都新增 —— 这是修一个真实问题:
    原来对 name 没有任何唯一性约束, 重复提交同一个源会一直插新行。
    后果不只是数据脏: `list_enabled()` 会把 N 条同名副本全返回,
    于是**每次检索把同一个源重复调用 N 遍** —— 检索变慢、日志刷屏、
    外部 API 配额被白白消耗 (本机实测 93 行 / 5 个 name / 70 行 enabled,
    一次检索打了 75 条扩展源告警)。

    同名视为"用户想改这个源", 而不是"想再建一个" —— 这也符合 PUT 语义,
    用户不需要先查一遍列表才知道能不能 POST。

    ⚠️ upsert 分支只写**调用方真的传了**的字段。字段若带非 None 默认值,
    一个只想改描述的 POST 会顺手把被禁用的源重新启用、把 config 覆盖成空 ——
    源重新开始被每次检索调用, 且带着空配置。这比改动前(POST 总是新建行、
    不动存量)严格更差。
    """
    _ensure_extensions_table()
    now = datetime.now(UTC).isoformat()
    conn = _conn()
    try:
        # ⚠️ 必须与 list_enabled() 的去重键**完全一致**
        #   (updated_at DESC, created_at DESC 取第一条)。
        #   曾经这里按 created_at ASC 取最早那条, 而读侧保留最新的那条 ——
        #   于是"用户编辑了一条陈旧重复行"会更新到读侧根本不会返回的那一行,
        #   表现为"保存成功但没生效", 且没有任何报错。
        existing = conn.execute(
            "SELECT id FROM extensions WHERE name = ? "
            "ORDER BY updated_at DESC, created_at DESC LIMIT 1",
            (req.name,),
        ).fetchone()
        if existing:
            # 下标 0 = id, 与 _row_to_ext 的取值方式一致 (_conn() 不设 row_factory)
            ext_id = existing[0]
            # 只写调用方显式传了的字段; 其余保持原值
            updates: dict = {}
            if req.description is not None:
                updates["description"] = req.description
            if req.type is not None:
                updates["type"] = req.type
            if req.config is not None:
                updates["config"] = json.dumps(req.config, ensure_ascii=False)
                # ⭐ 配置变了, 上次的探活结论就**不再成立** —— 必须退回"未检测"。
                #   留着旧的 active 就是新的假绿: 用户改完 URL 还没测, 界面却说
                #   "运行中", 而那说的还是**改之前**那个源。
                updates["status"] = STATUS_UNKNOWN
                updates["probed_at"] = None
            if req.enabled is not None:
                updates["enabled"] = 1 if req.enabled else 0
                # status 只在显式给了 enabled 时才跟着变 ——
                # 否则一次"只改描述"的 POST 会把一个已停用的源重新标成 active
                updates["status"] = STATUS_UNKNOWN if req.enabled else STATUS_INACTIVE
                # 启停改变了世界, 上次的探活结论不再成立
                updates["probed_at"] = None
            if not updates:
                # 一个字段都没传 → 什么都不该改 (否则会把现有配置清空)
                return {"id": ext_id, "ok": True, "updated": False, "fields": []}
            updates["updated_at"] = now
            set_clause = ", ".join(f"{k}=?" for k in updates)
            conn.execute(
                f"UPDATE extensions SET {set_clause} WHERE id=?",
                (*updates.values(), ext_id),
            )
            conn.commit()
            return {
                "id": ext_id,
                "ok": True,
                "updated": True,
                "fields": sorted(updates.keys()),
            }

        # 新建分支: 这里才能用默认值 (调用方确实没提供过)
        ext_id = f"ext_{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ext_id, req.name, req.description or "", req.type or "api",
             json.dumps(req.config or {}, ensure_ascii=False),
             1 if (req.enabled is None or req.enabled) else 0,
             # ⭐ 新建的源**从没探过活** → unknown, 不是 active。
             #   写 'active' 等于凭空断言"它现在通着" —— 而新建时它可能连
             #   url 都没填全。界面上要显示「未检测」。
             STATUS_UNKNOWN if (req.enabled is None or req.enabled) else STATUS_INACTIVE,
             now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": ext_id, "ok": True, "updated": False, "fields": []}


@router.put("/{ext_id}", response_model=dict)
def update_extension(
    ext_id: str,
    req: ExtensionUpdate,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """修改扩展源. 仅 admin. 内置 WeKnora 不可修改."""
    if ext_id == "ext_weknora_builtin":
        raise HTTPException(400, "内置 WeKnora 不可修改, 只能启用/禁用")

    existing = get_by_id(ext_id)
    if not existing:
        raise HTTPException(404, "扩展源不存在")

    # ⭐ 值类型 Any: 键值混合(status: str / probed_at: None / enabled: int)
    updates: dict[str, Any] = {}
    if req.name is not None:
        updates["name"] = req.name
    if req.description is not None:
        updates["description"] = req.description
    if req.config is not None:
        updates["config"] = json.dumps(req.config, ensure_ascii=False)
        # ⭐ 同 POST 分支: 配置变了 → 上次探活结论作废 → 退回"未检测"
        updates["status"] = STATUS_UNKNOWN
        updates["probed_at"] = None
    if req.enabled is not None:
        updates["enabled"] = 1 if req.enabled else 0
        updates["status"] = STATUS_UNKNOWN if req.enabled else STATUS_INACTIVE
        updates["probed_at"] = None

    if not updates:
        return {"ok": True, "updated": []}

    updates["updated_at"] = datetime.now(UTC).isoformat()
    set_clause = ", ".join(f"{k}=?" for k in updates.keys())
    conn = _conn()
    try:
        conn.execute(
            f"UPDATE extensions SET {set_clause} WHERE id=?",
            (*updates.values(), ext_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "updated": list(updates.keys())}


@router.delete("/{ext_id}", response_model=dict)
def delete_extension(
    ext_id: str,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """删除扩展源. 仅 admin. 内置 WeKnora 不可删."""
    if ext_id == "ext_weknora_builtin":
        raise HTTPException(400, "内置 WeKnora 不可删除")

    existing = get_by_id(ext_id)
    if not existing:
        raise HTTPException(404, "扩展源不存在")

    conn = _conn()
    try:
        conn.execute("DELETE FROM extensions WHERE id=?", (ext_id,))
        conn.commit()
    finally:
        conn.close()
    return {"deleted": True, "id": ext_id}


@router.post("/{ext_id}/test", response_model=dict)
async def test_extension(
    ext_id: str,
    req: ExtensionTestRequest,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """测试扩展源: 探活 + (检索型源)真检索一次, 并把结论落库。

    ⭐ 为什么两件事都要做:
      - 只探活: WeKnora / 通用 API 是**检索型**的, "连得上"不等于
        "检索得到东西" —— 通了但检索一直返回 0 条, 用户还是没法用。
      - 只检索: 内置 demo MCP server 是**工具型**的(submit_reimbursement 等),
        根本没有 search 工具 —— 只做检索的话, **每一个健康的 server 都会被
        报成失败**, 用户会以为 server 坏了。
      所以: 探活必做(且绝不发副作用), 检索型源再真检索一次。

    ⭐ 状态取**最强证据**, 不是"探活说了算":
      - 检索真的取到了东西 → active(它确实能用)
      - 检索抛错 → error(带检索的真因)
      - 检索跑通但 0 条 → 看探活: 通了就是 active(没匹配到而已),
        没通就是 error(服务其实挂着)
    为什么不"探活失败就不检索": 有的服务健康检查那个端点挂了、检索却是好的 ——
    那种情况下直接判死, 反而比原来更没用。
    """
    ext = get_by_id(ext_id)
    if not ext:
        raise HTTPException(404, "扩展源不存在")

    outcome = await probe_extension(ext)
    probe_ok = bool(outcome.get("ok"))
    probe_status = outcome.get("status") or STATUS_UNKNOWN
    probe_detail = outcome.get("detail") or ""

    query_ran = False
    query_error = None
    results: list = []
    try:
        is_source = await _is_retrieval_source(ext)
    except Exception as e:  # noqa: BLE001 - 工具发现失败是真故障, 写进返回体
        is_source = False
        query_error = f"{type(e).__name__}: {e}"
    if is_source:
        try:
            results = await dispatch_query(ext, req.query)
            query_ran = True
        except Exception as e:  # noqa: BLE001 - 失败是结论, 写进返回体
            query_error = f"{type(e).__name__}: {e}"

    if query_error is not None:
        outcome.update(
            {
                "ok": False,
                "status": STATUS_ERROR,
                "detail": f"检索失败: {query_error}",
                "error": query_error,
            }
        )
    elif query_ran and results:
        outcome.update({"ok": True, "status": STATUS_ACTIVE, "error": None})
        outcome["detail"] = (
            f"{probe_detail} · 检索返回 {len(results)} 条结果" if probe_detail
            else f"检索返回 {len(results)} 条结果"
        )
    elif probe_ok:
        outcome.update({"ok": True, "status": STATUS_ACTIVE, "error": None})
    else:
        outcome.update({"ok": False, "status": probe_status, "error": outcome.get("error")})

    if query_ran:
        outcome["result_count"] = len(results)
        outcome["results"] = results[:5]

    _record_probe(ext_id, outcome)
    return {
        "id": ext_id,
        "ok": bool(outcome.get("ok")),
        "status": outcome.get("status") or STATUS_UNKNOWN,
        "detail": outcome.get("detail") or "",
        "tools": outcome.get("tools") or [],
        "error": outcome.get("error"),
        "result_count": outcome.get("result_count"),
        "results": outcome.get("results") or [],
    }


async def _is_retrieval_source(ext: Extension) -> bool:
    """这个源是不是"检索型"(即: 有一条检索通路可以试)?

    - weknora / api → 是(它们就是检索源)
    - mcp → **按能力判定** (2026-10-20): 该 server 真的暴露了检索类工具才是。

      此前是"显式配了 tool_name 才是" —— 那是**配置层面**的近似, 会和第五路
      召回的真实能力判定自相矛盾(面板说"不是检索源", 第五路却照样拿它检索)。
      现在两边**共用同一份判据** (:func:`_resolve_retrieval_tool`),
      不会再出现"一处说行、一处说不行"。

      ⚠️ 工具发现失败会抛异常 —— 那是真故障, 不该被当成"不是检索源"。
    """
    if ext.type in ("weknora", "api"):
        return True
    if ext.type == "mcp":
        tool_name, _ = await _resolve_retrieval_tool(ext)
        return bool(tool_name)
    return False


@router.get("/status", response_model=dict)
def extensions_status(_: UserContext = Depends(get_current_user)):
    """汇总所有扩展源状态 (健康检查面板用).

    ⚠️ active 的口径是"**探活通过**", 不是"enabled"。
       以前它数的是 enabled 的行 —— 于是这个数字只说明"有几行是开着的",
       跟"有几个源真的在跑"毫无关系。
    """
    all_ext = list_all()
    statuses = [_effective_status(e) for e in all_ext]
    return {
        "total": len(all_ext),
        "enabled": sum(1 for e in all_ext if e.enabled),
        "active": sum(1 for s in statuses if s == STATUS_ACTIVE),
        "by_status": {s: statuses.count(s) for s in sorted(set(statuses))},
        "by_type": {
            t: sum(1 for e in all_ext if e.type == t)
            for t in {e.type for e in all_ext}
        },
    }


# ============================================================
# Dispatch: RAG 检索内部调用入口
# ============================================================

async def _resolve_retrieval_tool(ext) -> tuple[str | None, str]:
    """这个扩展源的**检索工具**是哪个? 没有就返回 (None, 原因)。

    返回 (tool_name, reason):
      - (工具名, "")      → 可以当检索源用
      - (None, 原因文本)  → **不是检索源**(不是故障!)
      - 抛异常            → 工具发现失败(这才是真故障)

    ⭐ **能力探测的职责是"决定要不要走第五路", 不是"验证配置对不对"**:

    - **显式配了 `tool_name`** → 那是操作者的**声明**, 直接采用, 不做探测。
      配错了怎么办? 由**真正的调用**去报 —— 服务器会回 "Unknown tool: xxx",
      第五路把它标成故障, 操作者看得见。⚠️ 反过来(在探测层就把配错的工具
      悄悄降级成"不是检索源")才是**藏错误**: 操作者只会看到"搜不到",
      而配置为什么没生效, 没有任何一处会说。
    - **没配 `tool_name`** → 必须探测: 这正是第五路白跑子进程的根源
      (默认按 'search' 调, 而内置的业务型 server 根本没有它)。

    判据在 :func:`app.retrieval.mcp_client.is_retrieval_tool`, 是**通用**的:
    将来新加一个 server 不用改这里的代码。
    """
    et = ext.get("type") if isinstance(ext, dict) else ext.type
    econfig = ext.get("config") if isinstance(ext, dict) else ext.config
    if et in ("weknora", "api"):
        return "search", ""
    if et != "mcp":
        return None, f"类型 {et} 不是检索源"

    configured = str((econfig or {}).get("tool_name") or "").strip()
    if configured:
        return configured, ""

    from app.retrieval.mcp_client import list_mcp_tools_cached, pick_retrieval_tool

    try:
        descriptors = await list_mcp_tools_cached(econfig or {})
    except Exception as exc:  # noqa: BLE001 - 发现失败是真故障, 交给上层降级
        raise RuntimeError(
            f"MCP 工具发现失败: {type(exc).__name__}: {exc}"
        ) from exc

    tool_name = pick_retrieval_tool(descriptors)
    if tool_name:
        return tool_name, ""
    names = ", ".join(n for n in (d.get("name", "") for d in descriptors) if n)
    return None, f"该 server 没有检索类工具(已发现的工具: {names or '无'})"


async def dispatch_query(ext, query: str) -> list[dict]:
    """按 ext.type 分发到对应检索器. RAG 流程用.

    ext 兼容 Extension 对象与 dict (graph_rag 的 list_enabled 场景).
    """
    et = ext.get("type") if isinstance(ext, dict) else ext.type
    econfig = ext.get("config") if isinstance(ext, dict) else ext.config
    if et == "weknora":
        # ⭐ 2026-11-04 (波次二 · M3): search_weknora 是同步 httpx.Client
        #   (单次最长 WEKNORA_TIMEOUT=8s), 直接 return 会把**整个事件循环**
        #   卡住 —— POST /api/extensions/{id}/test 期间其他用户的 SSE 流
        #   全部冻结。to_thread 卸到 worker 线程; graph_rag 那条路本来就
        #   跑在独立线程的 loop 里, to_thread 对它同样无害。
        import asyncio

        from app.retrieval.weknora_client import search_weknora

        return await asyncio.to_thread(search_weknora, query)

    if et == "mcp":
        from app.retrieval.mcp_client import search_mcp

        # ⭐ 能力探测 (2026-10-20): 先问"这个 server 到底提供不提供检索能力",
        #   再决定要不要把它拉进第五路。
        #   为什么: 内置的 6 个业务型 server 提供的是 `query_employee_profile` /
        #   `submit_reimbursement` / `bash` 这类**行动**工具, 没有 `search`。
        #   原实现无条件按 `tool_name='search'` 去调 → 每次检索白跑 6 个子进程
        #   (实测每个 ~1.2s, 合计 ~7s), 成功率恒 0, 而且**每次都把整条第五路
        #   标记成"故障"** —— 可它不是故障, 是"这个源本来就不是检索源"。
        tool_name, reason = await _resolve_retrieval_tool(ext)
        if not tool_name:
            # 不是故障 —— 是"这个 server 根本不提供检索能力"。不抛异常:
            # 抛了会被上层记成第五路故障, 那是**谎报**(降级汇总会说"扩展源挂了")。
            logger.info(
                "[extensions] 扩展源 %s 跳过第五路: %s",
                getattr(ext, "id", "?"), reason,
            )
            return []

        cfg = {**(econfig or {}), "tool_name": tool_name}
        raw = await search_mcp(query, cfg)
        return [
            {"source": "mcp", "id": r.get("id", ""),
             "content": r.get("content", ""),
             "title": r.get("title", ""),
             "score": r.get("score", 1.0)}
            for r in raw
        ]

    if et == "api":
        # ⭐ 同 weknora 分支: 同步 httpx 不许在事件循环里裸调 (波次二 · M3)。
        #   econfig 类型是 Any | None, client 内部全走 config.get ⇒ 空 dict 等价
        #   None; dict(...) 把 mypy 的 arg-type 收干净 (2026-11-05 审查)。
        import asyncio

        from app.retrieval.custom_api_client import search_custom_api

        raw = await asyncio.to_thread(search_custom_api, query, dict(econfig or {}))
        return [
            {"source": "api", "id": r.get("id", ""),
             "content": r.get("content", ""),
             "title": r.get("title", ""),
             "score": r.get("score", 1.0)}
            for r in raw
        ]

    raise ValueError(f"Unknown extension type: {et}")
