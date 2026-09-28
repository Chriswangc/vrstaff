"""
================================================================
模块名: weknora_client.py
作用: WeKnora 外部知识库 REST 客户端（hybrid_search）

设计思路:
  1. 为什么用 httpx 而非 MCP stdio？
     → WeKnora 的 hybrid_search REST 接口稳定返回 JSON
     → 项目已有 httpx 依赖（reranker/embedding_client 已用）
     → 复用同样模式：base_url + api_key + httpx.post + raise_for_status
  2. 为什么默认 X-API-Key 不用 Authorization Bearer？
     → WeKnora 实际认证方式就是 X-API-Key（探索确认）
  3. 阈值为什么用 0.3 / 0.2？
     → 探索发现默认 0.7 / 0.5 太严，实际 chunk 分数 ~0.43
     → 调低阈值确保能召回有意义的匹配
  4. 多 KB 搜索：
     → 逗号分隔 KB IDs 字符串，每个库都调一次
     → 合并结果按 score 降序排序
  5. 优雅降级（与 graph_rag.py 一致）：
     → 网络错误/超时 → 返回空列表，不中断整个检索管线
     → WEKNORA_ENABLED=False → 不发请求
================================================================
"""

import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def search_weknora(
    query: str,
    match_count: int = 5,
    vector_threshold: float = 0.3,
    keyword_threshold: float = 0.2,
    timeout: float = 30.0,
) -> list[dict]:
    """
    在配置的所有 WeKnora 知识库中搜索，返回统一格式的结果列表

    参数:
        query: 用户查询文本
        match_count: 每个 KB 返回的最多结果数
        vector_threshold: 向量相似度阈值（探索发现默认 0.7 太严）
        keyword_threshold: 关键词匹配阈值
        timeout: HTTP 请求超时（秒）

    返回:
        [{"source": "weknora", "content": ..., "knowledge_filename": ...,
          "knowledge_description": ..., "score": ...}, ...]
        按 score 降序排列
        错误时返回 []（不抛异常）
    """
    # 功能开关关闭 → 直接返回
    if not settings.WEKNORA_ENABLED:
        return []

    # API Key 校验: ENABLED=True 但 Key 空/空白 → 明确报错
    # (防止静默用空字符串发 X-API-Key: 服务端 401 或意外计费)
    if not (settings.WEKNORA_API_KEY or "").strip():
        raise ValueError(
            "WEKNORA_API_KEY 未配置: WEKNORA_ENABLED=True 时必须提供有效 API Key"
        )

    kb_ids = [kb.strip() for kb in settings.WEKNORA_KB_IDS.split(',') if kb.strip()]
    if not kb_ids:
        return []

    headers = {'X-API-Key': settings.WEKNORA_API_KEY}
    all_results: list[dict] = []
    failed_kbs: list[str] = []

    for kb_id in kb_ids:
        url = f'{settings.WEKNORA_BASE_URL}/knowledge-bases/{kb_id}/hybrid-search'
        payload = {
            'query_text': query,
            'match_count': match_count,
            'vector_threshold': vector_threshold,
            'keyword_threshold': keyword_threshold,
        }
        try:
            resp = httpx.post(url, json=payload, headers=headers, timeout=timeout)
            resp.raise_for_status()
            data = resp.json().get('data') or []
        except Exception as e:
            # 降级: 单个 kb 挂掉不影响其余 (约定 #14), 但必须留下记录。
            # 原来用 print, 且没有汇总 —— 全部 kb 挂掉时接口照常返回空,
            # graph_rag 只会看到"weknora 无结果"而分不清是没命中还是全挂了。
            failed_kbs.append(kb_id)
            logger.warning("[weknora] 知识库 %s 检索失败: %s: %s",
                           kb_id, type(e).__name__, e)
            continue

        for chunk in data:
            all_results.append({
                'source': 'weknora',
                'content': chunk.get('matched_content') or chunk.get('content', ''),
                'knowledge_filename': chunk.get('knowledge_filename', ''),
                'knowledge_description': chunk.get('knowledge_description', ''),
                'score': chunk.get('score', 0.0),
            })

    # 整批汇总: 全部 kb 都挂 → 这路检索等于不存在, 答案质量已经下降,
    # 但函数照常返回空列表, 上游只能看到"weknora 无结果"。必须说清楚。
    if kb_ids and len(failed_kbs) == len(kb_ids):
        logger.error("[weknora] 全部 %d 个知识库均检索失败, WeKnora 路已完全降级",
                     len(kb_ids))

    # 多库合并：按 score 降序
    all_results.sort(key=lambda x: x['score'], reverse=True)
    return all_results


def health_check() -> bool:
    """检查 WeKnora 服务是否可达（用于 /api/health 探针）"""
    if not settings.WEKNORA_ENABLED:
        return False
    try:
        url = f'{settings.WEKNORA_BASE_URL}/knowledge-bases'
        resp = httpx.get(
            url,
            headers={'X-API-Key': settings.WEKNORA_API_KEY},
            timeout=5.0,
        )
        return resp.status_code == 200
    except Exception:
        return False
