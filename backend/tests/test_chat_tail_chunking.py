"""
================================================================
测试: api/chat.py — chunk_text 尾部补发分块 (性能快赢包 TDD)
================================================================
背景:
  safety 追加免责声明/转交文案后的尾部增量是**逐字符** yield 的
  (range(0, len(delta), 1) + 每字符 sleep(0.001)) — delta 可达上百字符
  → 上百次事件循环往返。应提取纯函数 chunk_text, 按块推送。

不变量:
  1. chunk_text(text, size) 把文本切成 ≤size 的块, 顺序保序, 拼接无损
  2. 空文本 → [] (不发事件)
  3. size ≥ len(text) → 单块
  4. 默认块大小 = 12 (与打字机观感兼容)
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_chunk_text_basic():
    from app.modules.chat.router import chunk_text

    assert chunk_text("abcdef", 4) == ["abcd", "ef"]


def test_chunk_text_exact_multiple():
    from app.modules.chat.router import chunk_text

    assert chunk_text("abcd", 2) == ["ab", "cd"]


def test_chunk_text_empty():
    from app.modules.chat.router import chunk_text

    assert chunk_text("", 12) == []


def test_chunk_text_shorter_than_size():
    from app.modules.chat.router import chunk_text

    assert chunk_text("ab", 12) == ["ab"]


def test_chunk_text_lossless_roundtrip():
    from app.modules.chat.router import chunk_text

    text = "已为您转接人工服务，请拨打热线 400-XXX-XXXX，工单将在 4 小时内响应。"
    chunks = chunk_text(text, 12)
    assert "".join(chunks) == text
    assert all(len(c) <= 12 for c in chunks)


def test_chunk_text_default_size():
    from app.modules.chat.router import chunk_text

    chunks = chunk_text("x" * 120)
    assert len(chunks) == 10, f"默认块大小应为 12 (120/12=10 块), 实际: {len(chunks)}"
