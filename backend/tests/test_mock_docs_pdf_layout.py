"""
测试: mock PDF 的**版面**不变量

⭐ 为什么 PDF 单独一套测试
------------------------
这批 PDF 是手写字节流生成的(CJK 预定义 CMap, 不嵌字体, 无排版库),
版面全靠算 —— 于是有一整类只有 PDF 才有的 bug:

  - **ASCII 词被折行切断**: 错误码 "ERR-AUTH1001" 被劈成 "ERR-AUTH1"/"001",
    抽出来是两段碎片, 检索侧永远匹配不到完整错误码。版面难看只是难看,
    召回不到是功能缺失 —— 这条是本文件最核心的守卫。
  - **文本重叠**: 两段文字落在同一基线上互相压字。
  - **溢出**: 文字排到页脚线以下或页顶之上。
  - **表头跨页丢失**: 表格翻页后读者看不到列名。

这些都不会让"生成"失败, 只会在人打开文件时才发现, 所以必须用坐标断言,
不能靠"文件能打开"。
"""

import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
SCRIPTS = BACKEND / "scripts"
sys.path.insert(0, str(SCRIPTS))

PDF_NAME = "IT-ISC-001_VPN客户端接入手册_v3.2.pdf"
DOCS = BACKEND / "data" / "mock" / "docs"

gen = pytest.importorskip(
    "gen_mock_docs", reason="生成器脚本不可导入"
)


@pytest.fixture(scope="module")
def pdf_path() -> Path:
    p = DOCS / PDF_NAME
    if not p.exists():
        pytest.skip("mock 文档尚未生成: python scripts/gen_mock_docs.py")
    return p


@pytest.fixture(scope="module")
def reader(pdf_path):
    from pypdf import PdfReader

    return PdfReader(str(pdf_path))


def _text_ops(page) -> list[tuple[float, float, float]]:
    """从页面内容流里取出 (x, y, 文字宽度) —— 坐标是版面事实, 不看源码。

    ⚠️ 宽度用**生成器自己的** gen._tw, 不在这里重写一份 0.5/1.0 的估算:
       测过一版独立实现, 结果测试按 0.5 量、生成器按 0.55 算, 两把尺子
       对不上, 于是"重叠"是测量口径不一致造出来的假阳性 —— 守卫自己把
       自己弄红了(实测报出 3pt 重叠, 而按生成器口径是 0)。
       真字宽要查字体度量表, 本机没有; 能验的是**版面数学自洽**
       (后一列不许越过前一列), 而这需要两边用同一把尺子。

    ⚠️ 字号必须**逐个操作符**取。生成器每段文字都发一条完整的
       `BT /F1 <size> Tf … Tm <hex> Tj ET`, 字号就在 Tm 前几个 token。
       早先的写法是"整页取第一个 /F1 Tf" —— 那取到的是**标题的 19pt**,
       于是三字标题被算成 57pt 宽, 报出根本不存在的压字。
    """
    op = re.compile(
        rb"/F1 ([\d.]+) Tf [^;]*? 1 0 0 1 ([\d.]+) ([\d.]+) Tm <([0-9a-f]+)> Tj"
    )
    data = page.get_contents().get_data()
    ops = []
    for m in op.finditer(data):
        size = float(m.group(1))
        text = bytes.fromhex(m.group(4).decode()).decode("utf-16-be", errors="ignore")
        ops.append((float(m.group(2)), float(m.group(3)), gen._tw(text, size)))
    return ops


class TestWidthModel:
    def test_ascii_factor_is_conservative(self):
        """ASCII 必须按**不小于半角**估宽。

        用 0.5 会低估 STSong-Light 的拉丁字形, 列起点于是算进上一列还没
        结束的位置 —— 实测压字 0.9pt。估宽偏大只是多折一行, 偏小是真压字。
        """
        assert gen._ASCII_EM >= 0.5, (
            f"ASCII 估宽系数 {gen._ASCII_EM} 偏小, 会低估列宽导致压字"
        )


# ============================================================
# 折行: ASCII 词不可分割
# ============================================================


class TestAsciiTokenIsNeverSplit:
    def test_wrap_keeps_ascii_run_intact(self):
        """核心守卫: 折行不得从 ASCII 词中间断开。"""
        size, maxw = 8.8, 40.0
        # 40pt 装不下 12 个 ASCII 字符(约 52.8pt), 必须整体挪到下一行
        out = gen._wrap("ERR-AUTH1001 认证凭据无效", size, maxw)
        assert "ERR-AUTH1001" in out, f"错误码被折行切断了: {out}"

    @pytest.mark.parametrize(
        "token",
        ["ERR-AUTH1001", "ERR-NET1002", "ERR-DB3004", "IT-ISC-001",
         "ERR-SYS5001", "VR-AUTH1002", "a_b/c.d"],
    )
    def test_each_token_survives_narrow_columns(self, token):
        size = 8.8
        for maxw in (20.0, 35.0, 60.0):
            out = gen._wrap(token, size, maxw)
            assert any(token in line for line in out), (
                f"{token} 在列宽 {maxw}pt 下被切断: {out}"
            )

    def test_ascii_run_is_atomic_but_cjk_may_break(self):
        """纯 ASCII 段不可分割; 中英混排**允许**在中文处断行。

        「VR-权限中心-v3.2」这类混排被拆成 VR- / 权限 / 中心 / -v3.2
        是**符合预期**的 —— 中文按字断行是排版常规, 而错误码那种
        纯 ASCII 标识符才是不能拆的。混在一起断言会逼出一个错误的
        "全文原子化"实现, 代价是长中文永远不折行、直接溢出。
        """
        out = gen._wrap("VR-权限中心-v3.2", 8.8, 20.0)
        assert "VR-" in out and "-v3.2" in out  # ASCII 段各自完整
        assert any("权限" in line for line in out)  # 中文按字断

    def test_cjk_still_wraps_normally(self):
        """不切断 ASCII 词**不能**以"不折行为由"让长中文溢出。"""
        size = 10.0
        out = gen._wrap("这是一段很长的中文正文" * 6, size, 200.0)
        assert len(out) > 1
        for line in out:
            assert gen._tw(line, size) <= 200.0 + size

    def test_extracted_pdf_contains_whole_error_codes(self):
        """端到端: 真实 PDF 抽出的文本里错误码必须是完整的一串。"""
        from app.knowledge.ingestion.parser import parse_document

        p = DOCS / PDF_NAME
        if not p.exists():
            pytest.skip("mock 文档尚未生成")
        text = parse_document(PDF_NAME, p.read_bytes())
        for code in ("ERR-AUTH1001", "ERR-AUTH1002", "ERR-AUTH1003",
                     "ERR-NET1002", "ERR-NET1005"):
            assert code in text, (
                f"错误码 {code} 在抽取文本里不完整 —— 折行把它切开了, "
                "检索侧将永远匹配不到"
            )


# ============================================================
# 版面: 不重叠 / 不溢出
# ============================================================


class TestPageLayout:
    def test_no_text_overlap_on_same_baseline(self, reader):
        """同一基线上两段文字的 x 起点不得重合(否则压字)。"""
        for pi, page in enumerate(reader.pages, 1):
            by_y: dict[float, list[tuple[float, float]]] = {}
            for x, y, w in _text_ops(page):
                by_y.setdefault(round(y, 1), []).append((x, x + w))
            for y, spans in by_y.items():
                spans.sort()
                for (a0, a1), (b0, _b1) in zip(spans, spans[1:], strict=False):
                    assert a1 <= b0 + 0.5, (
                        f"第{pi}页 y={y:.1f} 处文本重叠: [{a0:.0f},{a1:.0f}] vs [{b0:.0f},…]"
                    )

    def test_nothing_below_footer_or_above_top(self, reader):
        page_h = float(reader.pages[0].mediabox.height)
        for pi, page in enumerate(reader.pages, 1):
            for _x, y, _w in _text_ops(page):
                assert y > 40.0, f"第{pi}页 文本 y={y:.0f} 落到页脚线以下"
                assert y < page_h - 12.0, f"第{pi}页 文本 y={y:.0f} 超出页顶"

    def test_column_widths_never_below_readable_floor(self):
        """列宽分配器必须保证每列放得下最长的不可断 token。"""
        rows = [
            ["错误码", "含义", "处置方法"],
            ["ERR-AUTH1001", "认证凭据无效", "确认使用企业账号而非邮箱; 密码区分大小写"],
        ]
        widths = gen._alloc_widths(rows, 3, 483.0)
        assert len(widths) == 3
        assert sum(widths) <= 483.0 + 1.0, f"列宽总和溢出可用宽度: {sum(widths):.0f}"
        for j, w in enumerate(widths):
            need = gen._longest_token(rows[1][j], gen.FS_TABLE) + gen._CELL_PAD * 2
            assert w >= min(need, gen.TOKEN_CAP) - 0.5, (
                f"第{j}列宽 {w:.0f}pt 放不下最长 token(需 {need:.0f}pt), 会溢出到邻列"
            )


# ============================================================
# 文档结构: 页码 / 页眉 / 表头重复
# ============================================================


class TestDocumentStructure:
    def test_has_page_numbers(self, reader):
        """多页文档必须有"第 i 页 / 共 M 页", 否则读者不知道自己丢在哪。"""
        from app.knowledge.ingestion.parser import parse_document

        p = DOCS / PDF_NAME
        if not p.exists():
            pytest.skip("mock 文档尚未生成")
        text = parse_document(PDF_NAME, p.read_bytes())
        total = len(reader.pages)
        assert total >= 1
        for i in range(1, total + 1):
            assert f"第 {i} 页 / 共 {total} 页" in text, f"缺第 {i} 页的页码"

    def test_page_header_appears_on_continuation_pages(self, reader):
        from app.knowledge.ingestion.parser import parse_document

        p = DOCS / PDF_NAME
        if not p.exists():
            pytest.skip("mock 文档尚未生成")
        if len(reader.pages) < 2:
            pytest.skip("本文档只有一页, 无跨页可验")
        text = parse_document(PDF_NAME, p.read_bytes())
        # 第 2 页页眉: 文档编号 + 短标题
        assert text.count("IT-ISC-001") >= 2, "续页页眉缺少文档编号"

    def test_table_header_repeats_across_pages(self, reader):
        """表格翻页后必须重复表头, 否则第 2 页的列名消失、读不懂。"""
        from app.knowledge.ingestion.parser import parse_document

        p = DOCS / PDF_NAME
        if not p.exists():
            pytest.skip("mock 文档尚未生成")
        if len(reader.pages) < 2:
            pytest.skip("本文档只有一页, 无跨页可验")
        text = parse_document(PDF_NAME, p.read_bytes())
        # "错误码" 至少出现两次 = 表头 + 一次作为列名重复
        assert text.count("错误码") >= 2, (
            "表格跨页时表头没有重复 —— 第 2 页的列名会消失"
        )
