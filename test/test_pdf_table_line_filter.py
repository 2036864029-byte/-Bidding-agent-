"""回归测试：表格线长度过滤 —— 「字符级碎片线」不得被判成表格。

背景（2026-11-29 线上事故）：
  一份**纯文字、文字可选中**的 PDF（网页打印件，3 页）被判为「含规整有框表格」，
  于是该页走 Tier B → Tier B 未实现 → 升级 Tier C（MinerU 云 API）→ 远端 401
  → 整份解析失败，连前两页已解析好的内容也一起丢了。

  实测该页的「表格线」是：460 条长度 **1.5pt** 的横线 + 230 条长度 **0.5pt** 的竖线
  （页面 595×842pt）——它们是页脚文字被渲染成字符级小方框留下的路径碎片，
  根本不是表格边框。旧实现只判线段方向、不判长度，5 条就够触发 table_candidate。

本文件锁死修复后的行为：
  - 碎片线（≤2pt）→ 一条都不算，table_candidate 为 False；
  - 真实表格边框（长线段成网格）→ 仍能识别，table_candidate 为 True。
"""

from __future__ import annotations

import pytest

pymupdf = pytest.importorskip("pymupdf")

from public_kb.ingestion.normalizers.pdf.pdf_page_profile import (  # noqa: E402
    _count_table_lines,
    build_page_profile,
)


def _new_page(width: float = 595, height: float = 842):
    doc = pymupdf.open()
    return doc, doc.new_page(width=width, height=height)


def test_tiny_fragment_lines_are_not_table_lines():
    """字符级碎片（1.5pt × 0.5pt 小方框）一个都不该计入表格线。"""
    doc, page = _new_page()
    page.insert_text((50, 100), "纯文字页，没有任何表格", fontname="china-s")

    # 模拟网页打印页脚：一小段文字上叠几十个字符级小方框
    for i in range(40):
        x = 41.0 + i * 2.5
        page.draw_line(pymupdf.Point(x, 203.5), pymupdf.Point(x + 1.5, 203.5))
        page.draw_line(pymupdf.Point(x + 1.5, 203.5), pymupdf.Point(x + 1.5, 204.0))
        page.draw_line(pymupdf.Point(x + 1.5, 204.0), pymupdf.Point(x, 204.0))
        page.draw_line(pymupdf.Point(x, 204.0), pymupdf.Point(x, 203.5))

    h, v = _count_table_lines(page, page.rect.width, page.rect.height)
    doc.close()

    assert h == 0, f"1.5pt 碎片被计成了横线: {h} 条"
    assert v == 0, f"0.5pt 碎片被计成了竖线: {v} 条"


def test_fragment_page_is_not_table_candidate():
    """端到端：只有碎片线的页面，画像里 table_candidate 必须为 False。"""
    doc, page = _new_page()
    page.insert_text((50, 100), "纯文字内容足够长" * 10, fontname="china-s")
    for i in range(30):
        x = 41.0 + i * 2.5
        page.draw_line(pymupdf.Point(x, 203.5), pymupdf.Point(x + 1.5, 203.5))
        page.draw_line(pymupdf.Point(x + 1.5, 203.5), pymupdf.Point(x + 1.5, 204.0))

    prof = build_page_profile(page, 0)
    doc.close()

    assert prof.table_candidate is False
    assert prof.table_hlines == 0
    assert prof.table_vlines == 0


def test_real_table_border_still_detected():
    """真实表格边框（横线跨半页、竖线跨若干行）仍要能被识别，别把功能修没了。

    注意 ``table_min_lines`` 默认 5：横/竖任一方向 ≥5 条才算"表格候选"，
    所以这里画 6 条横线 × 5 条竖线的网格。
    """
    doc, page = _new_page()
    page.insert_text((50, 100), "表格页", fontname="china-s")

    ys = (200, 240, 280, 320, 360, 400)
    xs = (60, 120, 180, 240, 300)
    for y in ys:
        page.draw_line(pymupdf.Point(60, y), pymupdf.Point(300, y))   # 240pt 长横线
    for x in xs:
        page.draw_line(pymupdf.Point(x, 200), pymupdf.Point(x, 400))  # 200pt 长竖线

    h, v = _count_table_lines(page, page.rect.width, page.rect.height)
    prof = build_page_profile(page, 0)
    doc.close()

    assert h == len(ys), f"真实横线应数到 {len(ys)} 条，实际 {h}"
    assert v == len(xs), f"真实竖线应数到 {len(xs)} 条，实际 {v}"
    assert prof.table_candidate is True
