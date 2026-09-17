"""
================================================================
T5 验证脚本（不依赖 Neo4j — 直接验证 hybrid_retrieve 调用 WeKnora）
================================================================
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from unittest.mock import patch, MagicMock
from app.retrieval import graph_rag

with patch('app.retrieval.graph_rag.get_chroma_store') as mock_chroma, \
     patch('app.retrieval.graph_rag.get_bm25') as mock_bm25, \
     patch('app.retrieval.graph_rag.search_weknora') as mock_wek, \
     patch('app.retrieval.graph_rag.get_neo4j_driver') as mock_n, \
     patch('app.retrieval.graph_rag.reranker') as mock_r:

    # Mock all 4 paths
    mock_chroma.return_value.search.return_value = {
        'ids': [['v1']], 'documents': [['本地知识 A']],
        'distances': [[0.1]], 'metadatas': [[{}]],
    }
    mock_bm25.return_value.search.return_value = [{'id': 'b1', 'text': '本地 B', 'score': 0.5}]
    mock_wek.return_value = [
        {'source': 'weknora', 'content': '外部知识: 网关超时先看 v.get,再 timeout', 'knowledge_filename': 'gw.pdf', 'score': 0.92},
        {'source': 'weknora', 'content': '外部知识: v.cancel 优先级', 'knowledge_filename': 'gw2.md', 'score': 0.88},
    ]
    mock_n.return_value = MagicMock()
    mock_r.rerank.return_value = [{'index': i, 'relevance_score': 0.5} for i in range(10)]

    # 调用：模拟用户问题"网关超时怎么排查"
    r = graph_rag.hybrid_retrieve('网关超时怎么排查', linked_entities=[], top_k=5)

    # 关键断言
    print(f'weknora_results 数量: {len(r["weknora_results"])}')
    print(f'merged 总数: {len(r["merged"])}')
    print(f'merged 来源分布: {sorted(set(x["source"] for x in r["merged"]))}')
    print(f'context_text 包含"外部知识库"标签: {"外部知识库" in r["context_text"]}')
    print(f'context_text 前 200 字符:')
    print('---')
    print(r['context_text'][:200])
    print('---')

    # 断言
    assert len(r['weknora_results']) == 2, 'weknora_results 应有 2 个'
    assert 'weknora' in [x['source'] for x in r['merged']], 'merged 应含 weknora 来源'
    assert '外部知识库' in r['context_text'], 'context_text 应标"外部知识库"'

    print('\n✅ T5 验证通过：WeKnora 路径已贯通（4 路召回 → RRF 融合 → 上下文标签化）')
