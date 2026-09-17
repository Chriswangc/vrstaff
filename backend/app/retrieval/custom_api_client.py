"""
================================================================
模块名: custom_api_client.py
作用: 通用 HTTP API 扩展源客户端
     用户配置 POST URL + 请求模板 + 响应解析路径, 灵活适配各种 REST API
================================================================
"""

import json
import re
from typing import Any

import httpx


def search_custom_api(query: str, config: dict) -> list[dict]:
    """
    通用 API 检索. config 字段:
      url: str (必填) - API 端点
      method: str (默认 POST)
      headers: dict[str, str] (可选) - 例如 {"Authorization": "Bearer xxx"}
      query_field: str (默认 'query') - query 在请求体中的字段名
      body_template: str (可选) - 完整 JSON body 模板, 用 {query} 占位符替换 query
      response_path: str (默认 'data') - 从响应 JSON 提取结果的路径 (点号分隔, 例 'data.results')
      id_field: str (默认 'id')
      content_field: str (默认 'content')
      title_field: str (默认 'title')
      score_field: str (默认 'score')
      timeout: float (默认 10.0)
      result_count: int (默认 5) - 限制返回结果数
    """
    url = config.get('url')
    if not url:
        raise ValueError("API 模式需要 config.url 字段")

    method = config.get('method', 'POST').upper()
    headers = config.get('headers', {})
    query_field = config.get('query_field', 'query')
    response_path = config.get('response_path', 'data')
    id_field = config.get('id_field', 'id')
    content_field = config.get('content_field', 'content')
    title_field = config.get('title_field', 'title')
    score_field = config.get('score_field', 'score')
    timeout = config.get('timeout', 10.0)
    result_count = config.get('result_count', 5)

    body_template = config.get('body_template')
    if body_template:
        body_str = body_template.replace('{query}', query)
        try:
            payload = json.loads(body_str)
        except json.JSONDecodeError as e:
            raise ValueError(f"body_template JSON 解析失败: {e}")
    else:
        payload = {query_field: query}

    with httpx.Client(timeout=timeout) as client:
        if method == 'POST':
            resp = client.post(url, json=payload, headers=headers)
        elif method == 'GET':
            resp = client.get(url, params=payload, headers=headers)
        else:
            raise ValueError(f"不支持的 method: {method}")
        resp.raise_for_status()
        body = resp.json()

    # 解析响应
    results = _extract_by_path(body, response_path)
    if not isinstance(results, list):
        results = [results]

    out = []
    for r in results:
        if not isinstance(r, dict):
            continue
        out.append({
            'id': str(r.get(id_field, '')),
            'content': str(r.get(content_field, '')),
            'title': str(r.get(title_field, '')),
            'score': float(r.get(score_field, 1.0)),
        })
        if len(out) >= result_count:
            break
    return out


def _extract_by_path(data: Any, path: str) -> Any:
    """点号分隔路径提取, 例 'data.results.items'."""
    if not path:
        return data
    cur = data
    for seg in path.split('.'):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(seg)
        elif isinstance(cur, (list, tuple)):
            try:
                idx = int(seg)
                cur = cur[idx]
            except (ValueError, IndexError):
                return None
        else:
            # 尝试属性访问
            cur = getattr(cur, seg, None)
    return cur
