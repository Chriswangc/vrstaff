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
    
    print(f"[Feedback] message_id={req.message_id}, rating={req.rating}, comment={req.comment}")
    
    return {"received": True}