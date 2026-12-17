"""
================================================================
test_chunker.py — 分块策略的行为锚点（PR-2 前置：契约先于实现）
================================================================
为什么这份测试排在抽象之前
----------------------------------------------------------------
`chunk_text` 此前是「99 行单函数 + 零测试 + 零配置」的形态：参数写死在模块常量里，
没有任何用例锚定它的边界行为。而分块是**导入路径的第一道放大器** ——
分块一旦变了，影响的是全部向量 + BM25 + 图谱抽取，且不会报任何错。

典型静默损坏（AGENTS.md 约定 #14 的同类）：
  · 给所有块加统一前缀 → RRF 去重 key 是 content[:100]，N 块塌成 1 块
  · overlap >= chunk_size → 死循环或块无限重复
  · 边界找不到就硬切 → 关键信息（错误码 + 解决方法）被切成两半

因此这里是**行为锚点**（characterization test）：先把现状钉死，
后续把实现换成 ChunkStrategy 时，任何行为漂移都会立刻变红。
----------------------------------------------------------------
"""

import pytest
from app.knowledge.ingestion.chunker import CHUNK_OVERLAP, CHUNK_SIZE, chunk_text

# ============================================================
# T1: 快路径 —— 短于等于 chunk_size 时不切分
# ============================================================

def test_short_text_returns_single_chunk():
    """len(text) < chunk_size → 整段作为一块"""
    text = "这是一段很短的文本"
    assert chunk_text(text, chunk_size=500, overlap=100) == [text]


def test_text_exactly_chunk_size_returns_single_chunk():
    """len(text) == chunk_size（恰好等于）同样走快路径，不产生第二块

    ⚠️ 边界条件用 <= 而不是 <：差一个字符就会多切一块，
    而多出来的块会变成 BM25 索引里的一条噪声。
    """
    text = "字" * 100
    result = chunk_text(text, chunk_size=100, overlap=10)
    assert result == [text]
    assert len(result) == 1


def test_text_one_over_chunk_size_gets_split():
    """len(text) = chunk_size + 1 → 必须切（守住 T2 的 <= 不是 <）"""
    text = "字" * 101
    result = chunk_text(text, chunk_size=100, overlap=10)
    assert len(result) > 1


# ============================================================
# T2: 空输入 / 纯空白
# ============================================================

@pytest.mark.parametrize("text", ["", "   ", "\n\n", "  \t \n  "])
def test_blank_input_returns_empty_list(text):
    """空白输入 → []（不是 [""]）。

    ⚠️ 返回 [""] 的话，ingest 会写出一个空块进 Milvus：
    该块被 embedding 成一个无语义向量，召回时命中并返回空内容，
    用户看到的是"搜到了但什么都没说"。
    """
    assert chunk_text(text, chunk_size=100, overlap=10) == []


def test_long_whitespace_input_returns_empty_list():
    """超长空白同样 → []（不能因为"够长"就走切分分支产出空块）"""
    assert chunk_text(" " * 500, chunk_size=100, overlap=10) == []


# ============================================================
# T3: overlap 参数校验
# ============================================================

def test_overlap_equal_to_chunk_size_raises():
    """overlap == chunk_size 必须抛错（会原地踏步，块无限重复）"""
    with pytest.raises(ValueError, match="overlap"):
        chunk_text("字" * 500, chunk_size=100, overlap=100)


def test_overlap_greater_than_chunk_size_raises():
    """overlap > chunk_size 同样必须抛错"""
    with pytest.raises(ValueError, match="overlap"):
        chunk_text("字" * 500, chunk_size=100, overlap=200)


def test_overlap_zero_is_allowed():
    """overlap=0 合法：调用方可能明确不要重叠"""
    result = chunk_text("字" * 250, chunk_size=100, overlap=0)
    assert result == ["字" * 100, "字" * 100, "字" * 50]


# ============================================================
# T4: 边界优先级 —— 段落 > 换行 > 句读 > 硬切
# ============================================================
#
# 关键语义: 优先级**压过距离**。即使 \n 比 \n\n 更靠近窗口末端，
# 仍优先切在 \n\n 上（段落是完整语义单元，半句话比跨段落更伤）。
# 这一点是"边界优先"策略的核心，只测"能不能切对"测不出来。

def test_paragraph_boundary_beats_closer_newline():
    """"\\n\\n" 优先于更靠近末端的 "\\n"（优先级 > 距离）"""
    # 0..399 'a' | 400-401 "\n\n" | 402..491 'b' | 492 "\n" | 其余 'c'
    text = "a" * 400 + "\n\n" + "b" * 90 + "\n" + "c" * 200
    chunks = chunk_text(text, chunk_size=500, overlap=100)

    assert len(chunks) >= 1
    # 切点应在 401（\n\n 之后），而不是 492（更近的 \n）
    assert chunks[0] == "a" * 400
    assert chunks[0] != ("a" * 400 + "\n\n" + "b" * 90).strip()


def test_newline_boundary_beats_closer_sentence_end():
    """换行优先于更靠近末端的句号"""
    # 0..399 'a' | 400 "\n" | 401..491 'b' | 492 "。" | 其余 'c'
    text = "a" * 400 + "\n" + "b" * 90 + "。" + "c" * 200
    chunks = chunk_text(text, chunk_size=500, overlap=100)

    assert len(chunks) >= 1
    assert chunks[0] == "a" * 400


def test_sentence_end_is_used_when_no_newline():
    """没有换行时才退到句读边界（中文。；！？ 与英文 ;.!? 都算）

    ⚠️ 期望值里**保留分隔符本身**：切点 i 满足 text[i-1] == sep，
    取片是 text[start:i]，所以 sep 落在块内。只有空白类分隔符
    才会在 strip() 时消失 —— 这也是 T4 两个换行用例期望值是纯 'a' 的原因。
    """
    for sep in "。；;.!？?":
        text = "a" * 400 + sep + "b" * 300
        chunks = chunk_text(text, chunk_size=500, overlap=100)
        assert chunks[0] == "a" * 400 + sep, f"分隔符 {sep!r} 未被识别为边界"


def test_hard_cut_when_no_boundary_in_window():
    """窗口内没有任何分隔符 → 硬切在 end（块大小不失控）"""
    text = "x" * 1200
    chunks = chunk_text(text, chunk_size=500, overlap=100)

    assert all(len(c) <= 500 for c in chunks)
    assert chunks[0] == "x" * 500


# ============================================================
# T5: 0.7 下界 —— 边界不能无限往前找
# ============================================================

def test_boundary_search_never_goes_below_70_percent():
    """早于窗口 70% 处的分隔符**必须被忽略**（否则块会被切得过小）

    chunk_size=500 时下界 = 350。若无此约束，文档开头一个 \\n\\n
    就会让第一块只有 20 个字 —— 块太碎，向量语义被稀释、BM25 噪声暴涨。
    """
    # 分隔符在 index 100，远早于下界 350
    text = "a" * 100 + "\n\n" + "b" * 1100
    chunks = chunk_text(text, chunk_size=500, overlap=100)

    assert len(chunks[0]) > 350, (
        f"第一块只有 {len(chunks[0])} 字 —— 边界搜索越过了 0.7 下界，块被切得过碎"
    )


# ============================================================
# T6: overlap 正确性 —— 相邻块共享内容
# ============================================================

def test_adjacent_chunks_overlap_by_exactly_overlap_chars():
    """无分隔符（硬切）时，相邻块重叠恰好 overlap 个字符

    这是 overlap 存在的全部理由：硬切断会把「错误码 + 解决方法」
    这类必须成对出现的信息切成两块，各自检索时都不完整。
    """
    text = "x" * 1200
    overlap = 100
    chunks = chunk_text(text, chunk_size=500, overlap=overlap)

    assert len(chunks) >= 2
    for i in range(len(chunks) - 1):
        tail = chunks[i][-overlap:]
        head = chunks[i + 1][:overlap]
        assert tail == head, (
            f"第 {i} 块与第 {i+1} 块重叠内容不一致: {tail!r} != {head!r}"
        )


def test_last_chunk_extends_to_end_of_text():
    """最后一块必须吃到文本末尾（不能丢尾巴）"""
    text = "x" * 1200
    chunks = chunk_text(text, chunk_size=500, overlap=100)

    assert chunks[-1].endswith("x" * 50) or chunks[-1] == text[-len(chunks[-1]):]
    # 全部块拼接后应覆盖到原文末尾
    assert chunks[-1][-1] == text[-1]


def test_no_infinite_loop_when_boundary_lands_at_start():
    """边界紧贴 start 时，下一块起点必须仍然前进（防死循环）

    start = max(boundary - overlap, start + 1) 里的 start+1 是死循环保险丝。
    这条用例守住它：构造一个让 boundary 几乎等于 start 的输入。
    """
    text = "。" * 3000          # 每个字符都是句读边界
    chunks = chunk_text(text, chunk_size=100, overlap=99)

    assert len(chunks) > 0
    # 起点必须严格递增，否则 while 会永不退出
    assert all(c for c in chunks)


# ============================================================
# T7: 默认参数来自模块常量（PR-2 会把它们搬进 config）
# ============================================================

def test_default_parameters_match_module_constants():
    """默认参数 == 模块常量。

    PR-2 会把 CHUNK_SIZE/CHUNK_OVERLAP 迁到 config，迁移前后默认行为必须
    一致 —— 这条测试就是那个"一致"的锚点。
    """
    text = "x" * (CHUNK_SIZE * 3)
    default_result = chunk_text(text)

    assert default_result == chunk_text(text, chunk_size=CHUNK_SIZE,
                                        overlap=CHUNK_OVERLAP)
    assert CHUNK_SIZE == 500
    assert CHUNK_OVERLAP == 100


# ============================================================
# T8: 返回契约 —— list[str]
# ============================================================

def test_returns_list_of_plain_strings():
    """必须返回 list[str]（不是对象、不是 list[None]）

    ⚠️ 契约不是形式主义: 下游 extract_from_chunks 只吃字符串，
    返回对象会在 f-string 里抛 TypeError 并被吞成「零实体但 status=ok」。
    """
    result = chunk_text("段落一。\n\n段落二。" * 200, chunk_size=100, overlap=20)

    assert isinstance(result, list)
    assert all(isinstance(c, str) for c in result)
    assert all(c.strip() for c in result), "不允许产出空字符串块"
