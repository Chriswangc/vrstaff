"""
================================================================
模块名: feedback.py
作用: 用户反馈 API —— 赞 / 踩评价**持久化** + 只读列表（triage 入口）
================================================================
设计思路:
  1. 为什么需要反馈？
     → 反馈是评估体系的重要数据来源：用户踩的回答是「历史错误回答」这一评测集
       来源的落点（specs/agent-quality-loop-spec.md §1 F8）。
  2. ⭐ 2026-12-27（质量闭环 M2-c，决策 D14）：此前是**只打日志的 stub**，
     docstring 却承诺「踩的回答可加入黄金集负面案例」—— 承诺没有落点。
     现在：POST 落库 `feedback_events`；GET 给有审计读权限的人按赞/踩拉列表，
     人工审核后加入黄金集 / 红队集（人工步骤，不自动化）。
  3. ⚠️ 落库失败 ⇒ 503，不再 200：把「没存上」说成「收到了」是谎报。
  4. ⚠️ 2026-11-04 (波次三): 此前是全站唯一无鉴权端点 —— 匿名可无限刷日志
     (噪声注入); 且非法 rating 返回 `200 + received:False`, 前端拿到的是
     模糊信号。现在: 挂登录依赖; 非法 rating 回 422 (FastAPI 校验语义)。
================================================================
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import UserContext, get_current_user, require_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

#: GET 列表的权限码：与审计接口同款（反馈是产品信号，不是普通用户该翻的别人的数据）
LIST_PERMISSION = "system:audit:read"

_COLS = "id, user_id, message_id, conversation_id, rating, comment, created_at"


class FeedbackRequest(BaseModel):
    """反馈请求"""

    message_id: str = Field(min_length=1, max_length=200)
    rating: str  # "up" 或 "down"
    comment: str = Field(default="", max_length=2000)
    conversation_id: str = Field(default="", max_length=200)


class FeedbackAck(BaseModel):
    """POST 的回执：`received=True` 向后兼容旧契约；`id` 是落库行 id（可用来对账）"""

    received: bool = True
    id: int


class FeedbackEvent(BaseModel):
    id: int
    user_id: str
    message_id: str
    conversation_id: str
    rating: str
    comment: str
    created_at: str


class FeedbackPage(BaseModel):
    items: list[FeedbackEvent]
    total: int


def _insert(
    *, user_id: str, message_id: str, conversation_id: str, rating: str, comment: str
) -> int:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        cur = conn.execute(
            "INSERT INTO feedback_events(user_id, message_id, conversation_id, rating, comment) "
            "VALUES (?, ?, ?, ?, ?) RETURNING id",
            (user_id, message_id, conversation_id, rating, comment),
        )
        row = cur.fetchone()
        conn.commit()
        return int(row["id"]) if row is not None else 0
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _list(*, rating: str = "", limit: int) -> list[dict]:
    from app.storage import dbx

    clauses = ["1=1"]
    params: list[object] = []
    if rating:
        clauses.append("rating = ?")
        params.append(rating)
    params.append(int(limit))
    conn = dbx.connect()
    try:
        rows = conn.execute(
            f"SELECT {_COLS} FROM feedback_events WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    finally:
        conn.close()
    out: list[dict] = []
    for row in rows:
        created = row["created_at"]
        out.append(
            {
                "id": int(row["id"]),
                "user_id": str(row["user_id"] or ""),
                "message_id": str(row["message_id"] or ""),
                "conversation_id": str(row["conversation_id"] or ""),
                "rating": str(row["rating"] or ""),
                "comment": str(row["comment"] or ""),
                "created_at": created.isoformat()
                if hasattr(created, "isoformat")
                else str(created),
            }
        )
    return out


@router.post("", response_model=FeedbackAck)
async def submit_feedback(req: FeedbackRequest, user: UserContext = Depends(get_current_user)):
    """提交反馈（落库）。

    非法 rating 回 422；落库失败回 503（「没存上」不能说成「收到了」）。
    """
    if req.rating not in ("up", "down"):
        raise HTTPException(status_code=422, detail="rating 必须是 'up' 或 'down'")

    # ⚠️ logger 而非 print(约定 #14): 反馈是产品信号, 必须能被采集与检索
    logger.info(
        "[Feedback] user=%s, message_id=%s, rating=%s",
        user.username,
        req.message_id,
        req.rating,
    )
    try:
        row_id = _insert(
            user_id=str(user.id or user.username),
            message_id=req.message_id,
            conversation_id=req.conversation_id,
            rating=req.rating,
            comment=req.comment,
        )
    except Exception as exc:  # noqa: BLE001 - 存不上要响亮
        logger.error("[Feedback] 落库失败: %s: %s", type(exc).__name__, exc)
        raise HTTPException(status_code=503, detail="反馈暂时无法保存，请稍后重试") from exc
    return FeedbackAck(received=True, id=row_id)


@router.get("", response_model=FeedbackPage)
async def list_feedback(
    _user: UserContext = Depends(require_permission(LIST_PERMISSION)),
    rating: str | None = Query(None, pattern="^(up|down)$"),
    limit: int = Query(50, ge=1, le=200),
):
    """反馈列表（triage 入口）：按赞/踩过滤，最新的在前。需要审计读权限。"""
    items = _list(rating=rating or "", limit=limit)
    return FeedbackPage(items=[FeedbackEvent(**item) for item in items], total=len(items))
