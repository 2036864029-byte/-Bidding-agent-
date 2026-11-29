# 功能：双栏中缝位置约束回归（2026-11-29 线上页脚页误判）。
"""双栏判定必须看「真实中缝位置」，不能只看 x0 大间隙。

线上事故（2026-11-29）：3 页纯文字 PDF 的末页（logo + 「分享到」+ 版权备案
信息）在 x0 上出现 147pt 间隙 → 判双栏 → 列序置信度 0.71 → uncertain →
Tier C（MinerU）→ 远端 token 失效 401 → **整份解析失败**。

判据：中缝中心 =（左簇不跨栏的最大 x1 + 右簇最小 x0）/ 2，须落在页宽
25%~85%。不能用 `two_col_split_x` 直接卡 25%——实测真双栏页的 split 可低到
0.195（左栏缩进/居中标题把 x0 间隙中点拉偏），按 split 卡会误伤。

数据来源：DATA/raw_data/law_pdf 4 本共 ~1900 页实测（真双栏页中缝中心
0.307~0.790；故障页 0.216）。
"""

from __future__ import annotations

from public_kb.ingestion.normalizers.pdf.pdf_page_profile import detect_two_columns

PAGE_W = 595.0


def _col(x0: float, x1: float, n: int = 3, y0: float = 100.0, step: float = 20.0):
    """同一栏的 n 个文本块（x0/x1 固定，y 递增）。"""
    return [(x0, y0 + i * step, x1, y0 + i * step + 12.0) for i in range(n)]


def _footer_page_blocks():
    """复刻线上故障页：页眉/页脚通栏 + 左侧短标签 + 右侧正文簇。"""
    right = [
        (188.5, 293.1, 456.2, 302.3),
        (233.2, 280.1, 411.5, 289.3),
        (238.8, 306.1, 405.9, 315.3),
        (245.2, 257.0, 411.5, 267.6),
        (302.2, 31.6, 354.8, 41.5),
        (302.2, 47.6, 354.8, 57.5),
        (302.2, 63.6, 354.8, 73.5),
        (302.2, 95.6, 354.8, 105.5),
        (302.2, 127.6, 354.8, 137.5),
        (304.1, 159.6, 352.9, 169.5),
        (305.3, 79.6, 351.7, 89.5),
        (305.3, 111.6, 351.7, 121.5),
        (306.0, 143.6, 351.0, 153.5),
    ]
    left = [
        (24.0, 15.3, 520.9, 25.7),    # 页眉（通栏）
        (24.0, 818.5, 571.2, 827.4),  # 页脚 URL（通栏）
        (41.0, 212.5, 69.0, 221.7),   # 「分享到」
    ]
    return left + right


def test_footer_page_with_labels_not_two_col():
    """线上故障页：中缝在 21.6%（页脚空白），不是双栏。"""
    blocks = _footer_page_blocks()
    gap, split_x, has_two_col = detect_two_columns(blocks, page_width=PAGE_W)
    assert has_two_col is False
    assert (gap, split_x) == (0.0, 0.0)


def test_true_two_col_detected():
    blocks = _col(50.0, 250.0) + _col(270.0, 470.0)
    gap, split_x, has_two_col = detect_two_columns(blocks, page_width=PAGE_W)
    assert has_two_col is True
    assert split_x > 0


def test_narrow_left_column_still_two_col():
    """真双栏但 split_x 只有 0.227：中缝在 0.333，不得误伤。

    回归：按 split_x 卡 25% 会把这页判成单栏（左栏缩进把 x0 间隙中点拉偏）。
    """
    blocks = _col(40.0, 150.0) + _col(194.0, 400.0)
    gap, split_x, has_two_col = detect_two_columns(blocks, page_width=516.0)
    assert has_two_col is True
    assert split_x / 516.0 < 0.25


def test_label_gap_at_20pct_not_two_col():
    """左标签与正文之间的空白在 18.5% 处 → 不是栏间中缝。"""
    blocks = _col(30.0, 100.0) + _col(120.0, 400.0)
    assert detect_two_columns(blocks, page_width=PAGE_W)[2] is False


def test_gutter_exactly_at_min_ratio_is_two_col():
    """下界含等号：中缝中心 0.25*页宽 → 仍判双栏。"""
    right_x0 = 2 * (0.25 * PAGE_W) - 100.0  # 左栏右缘 100 → 中缝中心正好 25%
    blocks = _col(30.0, 100.0) + _col(right_x0, 400.0)
    assert detect_two_columns(blocks, page_width=PAGE_W)[2] is True


def test_full_width_heading_above_columns_still_two_col():
    """页顶通栏标题（x1 跨两栏）不得把中缝计算带偏。"""
    blocks = [(30.0, 40.0, 560.0, 55.0)] + _col(50.0, 250.0) + _col(270.0, 470.0)
    assert detect_two_columns(blocks, page_width=PAGE_W)[2] is True


def test_right_margin_number_strip_not_two_col():
    """正文 + 右缘页码条：中缝中心 92% → 不是双栏。"""
    blocks = _col(30.0, 540.0) + _col(560.0, 590.0)
    assert detect_two_columns(blocks, page_width=PAGE_W)[2] is False


def test_uncomputable_gutter_keeps_two_col():
    """目录页点线让左块 x1 顶到右栏：取不到中缝 → 保持原判定（不误伤）。"""
    blocks = _col(40.0, 300.0) + _col(269.0, 400.0)
    assert detect_two_columns(blocks, page_width=516.0)[2] is True
