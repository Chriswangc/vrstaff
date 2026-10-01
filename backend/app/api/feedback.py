"""
================================================================
模块名: feedback.py
作用: 用户反馈 API — 赞/踩评价

设计思路:
  1. 为什么需要反馈？
     → 反馈是评估体系的重要数据来源
     → 用户踩的回答可以加入黄金评估集的负面案例
  2. 为什么要记录反馈？
     → 高频被踩的问题 → 优先优化
     → 高频被赞的回答 → 提升优先级
================================================================
"""

import logging

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    """反馈请求"""
    message_id: str
    rating: str  # "up" 或 "down"
    comment: str = ""


@router.post("")
async def submit_feedback(req: FeedbackRequest):
    """
    提交反馈

    当前 Demo 版本仅记录日志，不持久化。
    生产环境可存入数据库用于分析。
    """
    if req.rating not in ("up", "down"):
        return {"received": False, "error": "rating 必须是 'up' 或 'down'"}

    # ⚠️ logger 而非 print(约定 #14): 反馈是产品信号, 必须能被采集与检索,
    #   print 不受日志级别控制也不被任何采集器收到, 等于把反馈扔掉
    logging.getLogger(__name__).info(
        "[Feedback] message_id=%s, rating=%s, comment=%s",
        req.message_id, req.rating, req.comment,
    )

    return {"received": True}
