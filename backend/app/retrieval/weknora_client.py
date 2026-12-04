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
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.config import settings
from app.retrieval.custom_api_client import _validate_url

logger = logging.getLogger(__name__)


def search_weknora(
    query: str,
    match_count: int = 5,
    vector_threshold: float = 0.3,
    keyword_threshold: float = 0.2,
    timeout: float | None = None,
    *,
    kb_ids: list[str] | None = None,
) -> list[dict]:
    """
    在配置的所有 WeKnora 知识库中搜索，返回统一格式的结果列表

    参数:
        query: 用户查询文本
        match_count: 每个 KB 返回的最多结果数
        vector_threshold: 向量相似度阈值（探索发现默认 0.7 太严）
        keyword_threshold: 关键词匹配阈值
        timeout: HTTP 请求超时（秒）; None = 取 settings.WEKNORA_TIMEOUT
        kb_ids: 指定要检索的知识库 id 列表; None = 用 settings.WEKNORA_KB_IDS
            （全部配置的知识库）。⭐ 显式传空列表 = "不检索任何知识库" →
            直接返回 []，与"没配置"区别得开。

    返回:
        [{"source": "weknora", "content": ..., "knowledge_filename": ...,
          "knowledge_description": ..., "score": ...}, ...]
        按 score 降序排列
        错误时返回 []（不抛异常）

    ⭐ 为什么 kb_ids 是 keyword-only 的显式参数（2026-10-21 修复）:
      独立浏览端点 `GET /api/weknora/search?kb_ids=a,b` 一直在调
      `search_weknora(query, kb_ids=kb_list)`, 而本函数的签名里**没有**
      kb_ids → TypeError → 被上层 except 吞成 HTTP 500。
      那个端点的守卫用 `patch()` 替身遮住了真实函数, **签名从不校验**,
      于是"端点恒 500"这件事在测试里完全看不出来 ——
      本项目第 4 次栽在"替身比生产宽容 = 假绿"这条缝上。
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

    # ⭐ 目标 KB 列表: 显式传 kb_ids 就用它, 否则用配置里的全部。
    #   "显式传空列表"与"没配置"是两件事, 所以用 `is not None` 判, 不用真值判 ——
    #   真值判会把"显式要检索 0 个库"错当成"用配置", 于是又去查了不该查的库。
    if kb_ids is not None:
        target_kb_ids = [kb.strip() for kb in kb_ids if kb and kb.strip()]
    else:
        target_kb_ids = [
            kb.strip() for kb in settings.WEKNORA_KB_IDS.split(',') if kb.strip()
        ]
    if not target_kb_ids:
        return []

    base_url = settings.WEKNORA_BASE_URL
    # SSRF 防护 (P0-04 同源, 复用 custom_api_client._validate_url):
    # 仅允许 http/https, 拒绝回环/私有/link-local/云元数据地址。
    # base_url 是管理员配置, 但配置错误不该静默放行 —— 与上面 API Key
    # 校验同类: 配置错误大声抛。VRSTAFF_ALLOW_PRIVATE_NETWORK=true 放宽(联调用)。
    _validate_url(base_url)

    headers = {'X-API-Key': settings.WEKNORA_API_KEY}
    # 缺省超时走 settings (启动期可调, 不再硬编码 30s); 显式传参优先
    effective_timeout = settings.WEKNORA_TIMEOUT if timeout is None else timeout

    def _fetch_kb(kb_id: str, client: httpx.Client):
        """单个 KB 的检索 (异常不外抛, 打包返回给主线程统一登记)"""
        url = f'{base_url}/knowledge-bases/{kb_id}/hybrid-search'
        # 逐 KB 复核完整 URL (防 kb_id 异常字符改写请求路径); 失败按 KB 级降级
        _validate_url(url)
        payload = {
            'query_text': query,
            'match_count': match_count,
            'vector_threshold': vector_threshold,
            'keyword_threshold': keyword_threshold,
        }
        try:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json().get('data') or []
        except Exception as e:
            return kb_id, e

        chunks = []
        for chunk in data:
            chunks.append({
                'source': 'weknora',
                'content': chunk.get('matched_content') or chunk.get('content', ''),
                'knowledge_filename': chunk.get('knowledge_filename', ''),
                'knowledge_description': chunk.get('knowledge_description', ''),
                'score': chunk.get('score', 0.0),
            })
        return kb_id, chunks

    all_results: list[dict] = []
    failed_kbs: list[str] = []

    # ⚠️ 多 KB 必须并发: 串行时最坏 len(kb_ids)×timeout 全部叠加在检索路内
    #   (3 KB × 30s = 90s 计入 TTFT); 并发后总耗时 ≈ 最慢单 KB。
    #   逐 KB 降级语义不变: 失败的 KB 记入 failed_kbs 并告警, 不拖垮其余。
    # follow_redirects=False: 重定向可把校验过的 URL 带去任意主机 (SSRF 绕过)
    with httpx.Client(timeout=effective_timeout, follow_redirects=False) as client:
        with ThreadPoolExecutor(max_workers=len(target_kb_ids)) as pool:
            futures = [pool.submit(_fetch_kb, kb_id, client) for kb_id in target_kb_ids]
            for fut in futures:
                kb_id, result = fut.result()
                if isinstance(result, Exception):
                    # 降级: 单个 kb 挂掉不影响其余 (约定 #14), 但必须留下记录。
                    # 原来用 print, 且没有汇总 —— 全部 kb 挂掉时接口照常返回空,
                    # graph_rag 只会看到"weknora 无结果"而分不清是没命中还是全挂了。
                    failed_kbs.append(kb_id)
                    logger.warning("[weknora] 知识库 %s 检索失败: %s: %s",
                                   kb_id, type(result).__name__, result)
                    continue
                all_results.extend(result)

    # 整批汇总: 全部 kb 都挂 → 这路检索等于不存在, 答案质量已经下降,
    # 但函数照常返回空列表, 上游只能看到"weknora 无结果"。必须说清楚。
    if target_kb_ids and len(failed_kbs) == len(target_kb_ids):
        logger.error("[weknora] 全部 %d 个知识库均检索失败, WeKnora 路已完全降级",
                     len(target_kb_ids))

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
