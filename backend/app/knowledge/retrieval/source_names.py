"""
================================================================
模块名: source_names.py
作用: 引用溯源「展示名」的**单一真相源** —— 向量路与 BM25 路共用同一派生
================================================================

为什么需要这个模块（真实事故, 不是洁癖）:

  引用来源面板显示每条依据的标题, 兜底链在 api/chat.py 里是
      _resolve_doc_names(doc_id)  →  item["doc_name"]  →  item["title"]  →  item["source"]
  前两跳对**导入文档**都有效（doc_id 非空 → 查 documents 表能拿到文件名）,
  于是「BM25 的 doc_name 是空串」长期被第 1 跳掩盖, 看不出问题。

  但 FAQ 条目踩不到任何一跳: 它的 id 是 "faq-N", 不含 "_chunk_",
  所以 doc_id 被解析成 "" —— 而 _resolve_doc_names 第一行就
  `wanted = [d for d in doc_ids if d]` 把空串过滤掉了, 返回 {}。
  于是 FAQ 依据的标题一路掉到最后一跳, 直接显示成 "bm25" / "vector"
  这种**技术标签**: 用户看到的是「关键词检索」「向量检索」,
  既不知道引的是哪条 FAQ, 也没法核源。

  而错误码 / 工单号类问题恰恰**最依赖 FAQ**（ERR-SYS5001 这类专有 token
  是 BM25 的主场, 种子库里也只存在于 faqs 集合）, 于是断链刚好落在
  最需要溯源的那一类问题上。

两条路必须给出**同一个**名字 —— 否则同一条 FAQ 会因为「哪一路赢了 RRF」
而显示两个不同标题, 那比分不断更糟。所以派生逻辑只写这一份:

    向量路: graph_rag._recall_vector   直接调本模块
    BM25 路: 构建期(ingest / seed_data) 调本模块并把结果**存进索引**,
            读取期 graph_rag._recall_bm25 只读存好的值

  BM25 索引本身不带 metadata（只有 id + text）, 所以名字只能在**构建时**
  算一次存下来。这不是重复实现, 是索引格式的物理约束 ——
  但两条路的**输入**（同一份 meta）相同, 输出也就必然一致。

⚠️ 展示名只影响前端来源面板的标题, **不进 LLM 上下文**:
   _build_context_text 只用 source 标签拼 "(关键词检索)", 不用 doc_name。
   所以改这里不会改变回答内容, 是纯显示层修复。
"""

from __future__ import annotations


def derive_source_name(meta: dict | None) -> str:
    """从一条记录的 metadata 派生引用展示名。取不到就返回 ""。

    顺序是刻意选的:
      1. doc_name  —— 导入文档的真实文件名, 是最强的人工可识别标识
      2. question  —— FAQ 没有文件名, 它的问题本身就是标题
      3. ""        —— 真的什么都没有, 交由下游回落到来源标签

    ⚠️ `(meta.get(...) or "")`: 键存在但值为 None 时 get 的默认值不生效
       （AGENTS.md §11.2, 本项目已踩 6 次）。存量 chunk 的 metadata.doc_name
       实测就是 None, 直接 `.strip()` 会 AttributeError。
    """
    if not isinstance(meta, dict):
        return ""
    name = (meta.get("doc_name") or "").strip()
    if name:
        return name
    return (meta.get("question") or "").strip()
