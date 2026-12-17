"""
测试: 文档解析器的四条路径（PDF / DOCX / Markdown / TXT）

⭐ 为什么这里要有测试, 而不靠 mock
--------------------------------
mock 只能证明"函数被调用了", 证明不了"抽出来的文本是对的"。
本文件用**真实文件字节**驱动, 断言的是内容与顺序 —— 这类 bug 恰恰是
"调用成功但结果损坏", 继���器与源文本的差异对 mock 完全不可见。
"""

import io

import pytest


def _docx_bytes(blocks: list) -> bytes:
    """造一个"段落/表格交替"的 docx, blocks 里 (kind, payload) 交替出现。"""
    from docx import Document

    d = Document()
    for kind, payload in blocks:
        if kind == "p":
            d.add_paragraph(payload)
        else:
            t = d.add_table(rows=len(payload), cols=len(payload[0]))
            for i, row in enumerate(payload):
                for j, cell in enumerate(row):
                    t.rows[i].cells[j].text = cell
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


class TestDocxOrder:
    """⭐ DOCX 必须按**文档原始顺序**提取段落与表格。"""

    def test_table_stays_next_to_the_prose_that_explains_it(self):
        from app.knowledge.ingestion.parser import parse_docx

        raw = _docx_bytes([
            ("p", "2 响应时效承诺"),
            ("p", "时效以工单进入队列的时刻起算。"),
            ("t", [["等级", "首次响应"], ["P1", "30 分钟"]]),
            ("p", "3 升级路径"),
        ])
        text = parse_docx(raw)

        i_head = text.index("2 响应时效承诺")
        i_note = text.index("时效以工单进入队列")
        i_row = text.index("P1 | 30 分钟")
        i_next = text.index("3 升级路径")

        # ⭐ 表格必须夹在它的解释与下一节之间。
        # 旧实现(doc.paragraphs 然后 doc.tables)会把顺序变成
        # "通篇正文 ... 3 升级路径 ... 所有表格", 于是表格与解释分家,
        # 切块后落进不同 chunk —— 症状是"答得出规则、答不出规则那张表"。
        assert i_head < i_note < i_row < i_next, (
            f"表格位置不对: 标题@{i_head} 说明@{i_note} 表格@{i_row} 下一节@{i_next}"
        )

    def test_interleaved_tables_all_kept(self):
        from app.knowledge.ingestion.parser import parse_docx

        raw = _docx_bytes([
            ("t", [["甲表", "值1"]]),
            ("p", "中间说明"),
            ("t", [["乙表", "值2"]]),
        ])
        text = parse_docx(raw)
        for want in ("甲表", "中间说明", "乙表"):
            assert want in text, f"丢了内容: {want}"
        assert text.index("甲表") < text.index("中间说明") < text.index("乙表")

    def test_empty_cells_are_dropped_not_collapsed(self):
        from app.knowledge.ingestion.parser import parse_docx

        raw = _docx_bytes([("t", [["A", "B", "C"], ["", "有值", ""]])])
        text = parse_docx(raw)
        assert "A | B | C" in text
        assert "有值" in text


class TestParserDispatch:
    def test_unsupported_type_raises_with_supported_list(self):
        from app.knowledge.ingestion.parser import parse_document

        with pytest.raises(ValueError, match="不支持的文件类型"):
            parse_document("x.csv", b"a,b")

    def test_empty_text_raises_rather_than_returning_blank(self):
        from app.knowledge.ingestion.parser import parse_document

        with pytest.raises(ValueError, match="未能从文档中提取到有效文本"):
            parse_document("x.md", b"   \n  ")

    def test_get_file_type_is_case_insensitive(self):
        from app.knowledge.ingestion.parser import get_file_type

        assert get_file_type("A.PDF") == "pdf"
        assert get_file_type("b.DocX") == "docx"
        assert get_file_type("c.markdown") == "markdown"
        assert get_file_type("noext") is None
