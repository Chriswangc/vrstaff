"""
================================================================
模块名: app/api/extensions.py
作用: **拓展管理只读**（规约决策 49 / 65 / 80）
================================================================
口径（单一真相源）
--------------------
  ⭐ 列表 = **包里声明的 server**（`pack.yaml` 的 `tools.mcp_servers[]`
    与 `tools.builtin[]`）⇒ **数据源是领域包，不是数据库**。
  每条显示四件事（决策 49 明列）：
    · server（id / 名称 / 说明）
    · **绑定岗位**（哪些岗位声明了它）
    · **风险档**（server 级，来自传输配置里那一份）
    · **探活结果**（上次结论 + 时间；没探过就显示「未检测」）

  ⭐ **写接口全部下线**：新建 / 修改 / 删除三个接口**不存在**了
    （决策 80：「拓展管理接口只保留列表与探活」）。
    要改绑定 ⇒ **改清单一行再重启**（决策 49 原话）。

⭐ 为什么「探活结论」还要落库
----------------------------
  探活要**起子进程 / 发网络请求** ⇒ 现算的话，打开拓展页就变成
  「等 N 个 server 依次起来」（旧实现实测卡住数秒）。
  ⇒ 结论落库 + 记**探活时间**，界面才能说清「这是上一次检测的结果」，
  而不是冒充实时状态。
  ⚠️ 落的是**结论**，不是 server 定义 —— server 定义在包里。
    （所以库里**没有** server 行，也**不需要**种子。）

⚠️ 为什么「拓展管理」不再是「扩展源管理」
--------------------------------------
  旧形态：用户在页面上新建 MCP/API 源、改绑定、改风险档、启停 —— 数据在
  `extensions` 表里。切片 1 已经把 WeKnora 路、API 扩展源路与 MCP 的
  「检索源身份」删掉了（那些源**不再参与检索**），切片 2 又把 server 的
  归属搬进了包 ⇒ 「在页面上管 server」这件事**没有对象了**：
  页面能改的那些东西，改完也不会影响任何真实通路。
  ⇒ 留着写接口只会让人以为「在这里配一下就能用」—— 那是**假开关**。

================================================================
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import UserContext, get_current_user, require_permission
from app.packs.runtime import get_active_pack
from app.agent.tools.toolbinding import bound_roles, server_binding, server_configs
from app.storage import dbx

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/extensions", tags=["extensions"])

# ============================================================
# 状态词汇表（**唯一真相源**，前端按同一套渲染）
# ============================================================
#:   active      —— 探活通过（真的可达）
#:   unavailable —— 包里声明了，但**配置不成立**（如脚本不存在）⇒ 不可用
#:   error       —— 探活失败（连不上 / 报错）
#:   unknown     —— 从未探过活 ⇒ 界面必须显示「未检测」，
#:                  绝不能显示「运行中」
#:
#: ⚠️ 「未检测」是最关键的一档：**没测过就不能说它好**。
#:   （旧形态还有「inactive = 用户停用」—— 写接口下线后**没有启停开关**
#:    ⇒ 这档不再产生，故不在词汇表里。）
STATUS_ACTIVE = "active"
STATUS_UNAVAILABLE = "unavailable"
STATUS_ERROR = "error"
STATUS_UNKNOWN = "unknown"

#: 查看扩展源**完整配置**需要的权限。
#: ⭐ 配置里有凭据（MCP 的 env / args 里可能有密钥）⇒ 没有管理权限的
#:   调用者只拿到「被隐藏了」，不拿到内容。
MANAGE_EXTENSIONS_PERMISSION = "user:manage"

#: 探活结论表（**只有结论**，没有 server 行 —— server 来自包）
#: ⛔ **DDL 已随切片 5.3 删除** —— schema 的唯一真相源是 Alembic
#:    （backend/alembic/versions/0001_baseline.py 里的 extension_probes 表）。
#:    留着它就等于"第二份 schema 副本"，而 SQLite 时代那种
#:    `CREATE TABLE IF NOT EXISTS` 撞上已存在的表是**静默 no-op**
#:    ⇒ 谁先跑谁定 schema ⇒ 同一个"全新库"可能有两种约束。
_PROBE_TABLE = "extension_probes"


def _conn() -> dbx.Connection:
    """一条 PG 连接。

    ⚠️ 为什么这里**不再**解析"库文件路径":
       切片 5 之后 SQLite 已整体退役 ⇒ 那个概念不存在了 —— 连接串统一在
       `settings.PG_DSN`，而 `app/storage/pool.py` 在**调用时**读它
       （模块导入期取快照 ⇒ 测试的隔离守卫改不到它 ⇒ 测试写生产库）。"""
    return dbx.connect()


def _read_probes() -> dict[str, dict]:
    """server id → 上次探活结论（没探过的 server **不在**返回里）。"""
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT server_id, status, status_detail, probed_at FROM {_PROBE_TABLE}"
        ).fetchall()
    except dbx.DBError as exc:  # noqa: BLE001
        logger.warning("[extensions] 读探活结论失败: %s: %s", type(exc).__name__, exc)
        return {}
    finally:
        conn.close()
    return {
        str(r[0]): {"status": r[1], "status_detail": r[2] or "", "probed_at": r[3]}
        for r in rows
    }


def _record_probe(server_id: str, outcome: dict) -> None:
    """把探活结论落库（server id → 状态 / 说明 / 时间）。

    ⭐ 为什么用 `ON CONFLICT (server_id) DO UPDATE` 而不是 `INSERT OR REPLACE`:
       → PG 没有 `INSERT OR REPLACE`；而且 REPLACE 的语义是"删旧行再插新行"
         （会换掉行的物理身份），DO UPDATE 只改列 ⇒ 更贴近"更新一条结论"。
    """
    now = datetime.now(UTC).isoformat()
    conn = _conn()
    try:
        conn.execute(
            f"INSERT INTO {_PROBE_TABLE} "
            "(server_id, status, status_detail, probed_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (server_id) DO UPDATE SET "
            "status = EXCLUDED.status, status_detail = EXCLUDED.status_detail, "
            "probed_at = EXCLUDED.probed_at",
            (
                server_id,
                outcome.get("status") or STATUS_UNKNOWN,
                outcome.get("detail") or "",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


# ============================================================
# 列表（真相源 = 包）
# ============================================================


def redact_extension_config(d: dict) -> dict:
    """无管理权限的调用者看不到 config: 整体置空, 并显式标出「被隐藏了」。

    ⚠️ 不做按键名的"聪明"脱敏 (只遮 api_key / token 之类的键): 凭据会藏在任意
      键下面 —— headers: {"X-Auth": ...}、args: ["--token", "..."]、env: {...}。
      漏一个键的脱敏看起来仍在工作, 那比不脱敏更危险。
    """
    return {**d, "config": {}, "config_redacted": True}


def pack_server_rows() -> list[dict]:
    """包里声明的 server → 列表行（**每一行都来自包**，不是数据库）。

    ⭐ 行里的四件事：server / 绑定岗位 / 风险档 / 探活结果（决策 49）。
    """
    pack = get_active_pack()
    roles = bound_roles(pack)
    probes = _read_probes()

    rows: list[dict] = []
    for binding in server_configs(pack):
        probe = probes.get(binding.server_id) or {}
        if binding.error:
            # 包里声明了，但**配置不成立**（脚本不存在 / 声明不完整）
            # ⇒ 这是「不可用」，不是「探活失败」，也不是「未检测」。
            status = STATUS_UNAVAILABLE
            detail = binding.error
        else:
            status = probe.get("status") or STATUS_UNKNOWN
            detail = probe.get("status_detail") or ""
        rows.append(
            {
                "id": binding.server_id,
                "name": binding.name or binding.server_id,
                "description": binding.description or "",
                "type": "mcp",
                # 内置 server（工作区 / shell）由内核发布，不由包携带
                "builtin": binding.builtin,
                # ⭐ 风险档只有一份：传输配置里那一份（ActionBus 真正读的那份）
                "risk": binding.risk,
                # ⭐ 绑定岗位（谁声明了它）
                "bound_roles": list(roles.get(binding.server_id) or []),
                "config": binding.config,
                "status": status,
                "status_detail": detail,
                "probed_at": probe.get("probed_at"),
            }
        )
    return rows


# ============================================================
# 路由
# ============================================================


@router.get("", response_model=dict)
def list_extensions(user: UserContext = Depends(get_current_user)):
    """列出**包里声明的** server（决策 49 / 65 / 80：只读清单）。

    ⚠️ 返回的 status 是**对外状态**：包里声明但配置不成立 ⇒ unavailable；
      没探过活 ⇒ unknown；探过 ⇒ 上次的结论。
    ⭐ 没有 `user:manage` 的调用者拿不到 config（凭据），见
      `redact_extension_config`。
    """
    may_manage = user.has_permission(MANAGE_EXTENSIONS_PERMISSION)
    out = []
    for row in pack_server_rows():
        d = dict(row)
        if not may_manage:
            d = redact_extension_config(d)
        out.append(d)
    return {"extensions": out}


@router.post("/{server_id}/test", response_model=dict)
async def probe_server(
    server_id: str,
    user: UserContext = Depends(require_permission(MANAGE_EXTENSIONS_PERMISSION)),
):
    """探活：**只探活**，并把结论落库（决策 49：探活接口保留）。

    ⭐ 探活**绝不发副作用**：
      MCP → tools/list（协议自带的只读枚举，不调任何工具）。
      为什么强调这一点：包里挂着的工具可能有 `submit_reimbursement` 这种
      **会写业务数据**的 —— 探活若去调工具，一个"看看"的动作就会真的建单。
    """
    binding = server_binding(get_active_pack(), server_id)
    if binding is None:
        raise HTTPException(404, "包里没有声明这个 server")

    if binding.error:
        outcome = {
            "ok": False,
            "status": STATUS_UNAVAILABLE,
            "detail": binding.error,
            "tools": [],
            "error": binding.error,
        }
    else:
        from app.agent.tools.mcp_client import probe_mcp_server

        out = await probe_mcp_server(binding.config)
        if out.get("ok"):
            names = [n for n in (out.get("tools") or []) if n]
            outcome = {
                "ok": True,
                "status": STATUS_ACTIVE,
                "detail": (
                    f"MCP 可达, 发现 {len(names)} 个工具: {', '.join(names)}"
                    if names
                    else "MCP 可达, 但没有发现任何工具"
                ),
                "tools": names,
                "error": None,
            }
        else:
            err = out.get("error") or "未知原因"
            outcome = {
                "ok": False,
                "status": STATUS_ERROR,
                "detail": f"MCP 不可达: {err}",
                "tools": [],
                "error": err,
            }

    _record_probe(server_id, outcome)
    return {
        "id": server_id,
        "ok": bool(outcome.get("ok")),
        "status": outcome.get("status") or STATUS_UNKNOWN,
        "detail": outcome.get("detail") or "",
        "tools": outcome.get("tools") or [],
        "error": outcome.get("error"),
    }


@router.get("/status", response_model=dict)
def extensions_status(_: UserContext = Depends(get_current_user)):
    """汇总包里声明的 server 状态（健康检查面板用）。

    ⚠️ active 的口径是「**探活通过**」，不是「声明了」——
       声明了但没探过的只能是 unknown（未检测）。
    """
    rows = pack_server_rows()
    statuses = [r["status"] for r in rows]
    return {
        "total": len(rows),
        "active": sum(1 for s in statuses if s == STATUS_ACTIVE),
        "by_status": {s: statuses.count(s) for s in sorted(set(statuses))},
        "by_risk": {
            r: sum(1 for row in rows if row["risk"] == r)
            for r in sorted({row["risk"] for row in rows})
        },
    }
