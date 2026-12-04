"""
================================================================
模块名: app/api/weknora.py
作用: WeKnora 外部知识库 API (健康检查 + 知识库列表 + 搜索)
     (已加 auth 守卫)

设计思路:
  1. 仅暴露只读端点（健康状态 + 列表 + 搜索）
     → 搜索由前端调用, 用于独立 KB 浏览
  2. 健康检查复用 weknora_client.health_check()
  3. 所有端点 Depends(get_current_user) — 知识库列表含敏感业务信息
================================================================
"""

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import UserContext, get_current_user
from app.config import settings
from app.retrieval.weknora_client import health_check, search_weknora

router = APIRouter(prefix="/api/weknora", tags=["weknora"])


@router.get("/status")
def get_weknora_status(_: UserContext = Depends(get_current_user)):
    """WeKnora 服务连通性检查 (需登录)."""
    enabled = settings.WEKNORA_ENABLED
    available = False
    kb_count = None

    if enabled:
        available = health_check()
        if available:
            try:
                resp = httpx.get(
                    f'{settings.WEKNORA_BASE_URL}/knowledge-bases',
                    headers={'X-API-Key': settings.WEKNORA_API_KEY},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    kb_count = len(resp.json().get('data') or [])
            except Exception:
                pass

    return {
        'enabled': enabled,
        'available': available,
        'base_url': settings.WEKNORA_BASE_URL,
        'kb_count': kb_count,
    }


@router.get("/knowledge-bases")
def list_knowledge_bases(_: UserContext = Depends(get_current_user)):
    """列出可用知识库 (需登录, 用于配置选择 UI)."""
    if not settings.WEKNORA_ENABLED:
        return {'kb_count': 0, 'kbs': [], 'error': 'WEKNORA_ENABLED=false'}

    try:
        resp = httpx.get(
            f'{settings.WEKNORA_BASE_URL}/knowledge-bases',
            headers={'X-API-Key': settings.WEKNORA_API_KEY},
            timeout=10.0,
        )
        resp.raise_for_status()
        data = resp.json().get('data') or []
        kbs = [
            {
                'id': kb.get('id'),
                'name': kb.get('name'),
                'description': kb.get('description', ''),
                'knowledge_count': kb.get('knowledge_count', 0),
            }
            for kb in data
        ]
        return {'kb_count': len(kbs), 'kbs': kbs}
    except Exception as e:
        return {'kb_count': 0, 'kbs': [], 'error': f'{type(e).__name__}: {e}'}


@router.get("/search")
def search_knowledge(
    query: str,
    kb_ids: str | None = None,
    _: UserContext = Depends(get_current_user),
):
    """搜索 WeKnora 知识库 (需登录)."""
    if not settings.WEKNORA_ENABLED:
        return []

    kb_list = None
    if kb_ids:
        kb_list = [kb.strip() for kb in kb_ids.split(',') if kb.strip()]

    try:
        return search_weknora(query, kb_ids=kb_list)
    except Exception as e:
        # ⚠️ logger 而非 print(约定 #14): 外部知识库不可用是必须能被告警采集的
        #   故障 —— graph_rag 把 WeKnora 当"可降级的一路", 而降级是否真的发生过
        #   只有日志知道。用 print 的话, "五路里少了一路"就变成了无声故障。
        logging.getLogger(__name__).warning(
            "[WeKnora API] search 异常: %s: %s", type(e).__name__, e
        )
        raise HTTPException(status_code=500, detail=str(e)) from e
