"""一次性探针: 量 BM25 在不同语料规模下的实际得分, 验证"小语料退化"假设。"""

from app.knowledge.retrieval.bm25 import BM25Index, _tokenize


def probe(n: int):
    corpus = [f"无关文档{i} 占位内容" for i in range(n)]
    corpus[0] = "限流 1000 QPS 支付网关"
    idx = BM25Index()
    idx.build([
        {"id": f"d{i}", "text": t, "name": f"名{i}"} for i, t in enumerate(corpus)
    ])
    hits = idx.search("限流", top_k=3)
    scores = idx._bm25.get_scores(_tokenize("限流"))[:4]
    return len(hits), [round(float(s), 4) for s in scores]


if __name__ == "__main__":
    for n in (1, 2, 3, 5, 10, 20, 50):
        cnt, sc = probe(n)
        print(f"docs={n:3d}  hits={cnt}  top_scores={sc}")
