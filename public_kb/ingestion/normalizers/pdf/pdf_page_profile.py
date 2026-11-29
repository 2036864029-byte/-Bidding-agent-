# 功能：页面级特征提取（三档路由 T1）— 对 PDF 页面做轻量画像。
"""
Page-level feature extraction for tiered PDF routing (T1).

只做特征抽取，不做分类。输入为"鸭子类型"的页面对象（生产环境是
PyMuPDF `Page`，单测用 fake 页面对象），因此本模块不强依赖 pymupdf，
离线 ingestion 之外不受影响。

特征（与三档路由计划 §6 T1 对应）：
  text_chars / n_blocks / x_starts / 双栏间隙 / 表格线计数 / 内容图片占比 /
  条文号密度 / 公式特征提示。

全页背景图（水印 / OCR 底图）不计入内容图片占比——这类图 bbox 覆盖接近
整页，会误判"图片密集页"，已在 L0 采样时发现并修正。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Sequence, Tuple

_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百千\d]+[章节条款]")

#: 「像表格边框」的线段长度下限。
#:
#: 为什么必须按长度过滤（2026-11-29 线上实测）：网页打印件的页脚会把文字渲染成
#: 大量字符级小方框路径，一页产生 **460 条 1.5pt 横线 + 230 条 0.5pt 竖线**
#: （页面 595×842pt）。旧实现只判线段方向、不判长度，这些碎片被当成
#: 「规整有框表格」→ 该页被判 Tier B → Tier B 未实现会被升级到 Tier C（MinerU）
#: → 一份**纯文字 PDF** 也要出网解析，远端一旦不可用（如 token 失效）就整份失败。
#: 真实表格的边框一定远长于这个量级，所以用「页宽/页高比例 + 绝对下限」双保险。
_TABLE_H_MIN_RATIO = 0.03   # 横线 ≥ 页宽 3%（A4 595pt ≈ 17.9pt）
_TABLE_V_MIN_RATIO = 0.01   # 竖线 ≥ 页高 1%（A4 842pt ≈ 8.4pt）
_TABLE_H_MIN_ABS = 20.0
_TABLE_V_MIN_ABS = 10.0

#: 双栏中缝位置窗口（中缝中心 x / 页宽）。
#:
#: 为什么需要（2026-11-29 线上事故）：网页打印件的末页（logo + 一行「分享到」+
#: 版权/备案信息）在 x0 上产生 147pt 大间隙，被当成双栏 → 列序置信度 0.71
#: （< 0.80）→ uncertain → Tier C（MinerU）→ 远端 401 → **整份 PDF 失败**。
#: 该页的空白落在页宽 21.6% 处（左标签/页脚与右侧正文之间），不是栏间中缝。
#:
#: 注意判据取「真实中缝」而不是 `two_col_split_x`：后者是 x0 间隙的中点，会被
#: 左栏缩进/居中标题拉偏（实测 p133/p142/p554 的 split 只有 0.195~0.247，却是
#: 货真价实的双栏页；按 split 卡 25% 会误伤）。中缝中心 =（左簇中不跨栏的最大
#: x1 + 右簇最小 x0）/ 2。
#:
#: 实测（DATA/raw_data/law_pdf 4 本 ~1900 页）：真双栏页中缝中心 0.307~0.790，
#: 上述故障页 0.216。下界 0.25（两侧各留 5.7pp / 3.4pp 余量）；上界 0.85 只拦截
#: 「正文 + 右缘页码条」这类极端布局——实测取 0.75 会误伤 0.777/0.790 的真双栏页。
_TWO_COL_GUTTER_MIN_RATIO = 0.25
_TWO_COL_GUTTER_MAX_RATIO = 0.85


@dataclass(frozen=True)
class PageProfile:
    """一页 PDF 的轻量画像。"""

    page_idx: int
    width: float
    height: float
    text_chars: int
    n_blocks: int
    x_starts: Tuple[float, ...]
    two_col_gap: float          # 最大的 block 水平间隙（无则 0）
    two_col_split_x: float      # 该间隙的中心 x 坐标（用于左右栏切分；无则 0）
    has_two_col: bool
    table_hlines: int
    table_vlines: int
    table_candidate: bool
    img_ratio: float            # 内容图片面积 / 页面积（背景图已剔除）
    article_count: int
    formula_hint: bool = False
    fonts: Tuple[str, ...] = ()


def build_page_profile(
    page: Any,
    page_idx: int,
    *,
    background_img_ratio: float = 0.85,
    two_col_gap_ratio: float = 0.15,
    two_col_min_side_blocks: int = 3,
    table_min_lines: int = 5,
) -> PageProfile:
    """从页面对象抽取特征，返回 PageProfile。

    Args:
        page: 鸭子类型页面对象，需支持 `get_text`、`get_drawings`、
            `get_image_info`（与 PyMuPDF Page 一致）。
        page_idx: 0 基页号。
        background_img_ratio: 图片 bbox 覆盖超过该页面积比 → 视为背景图剔除。
        two_col_gap_ratio: block 水平间隙 > 页宽 * 该值 → 判为双栏间隙。
        table_min_lines: 横线或竖线任一达到该数量 → 表格候选。
    """
    rect = getattr(page, "rect", None)
    width = float(getattr(rect, "width", 0) or 0)
    height = float(getattr(rect, "height", 0) or 0)

    text = page.get_text("text") or ""
    text_chars = len(text.strip())

    blocks = _text_blocks(page)
    x_starts = tuple(sorted({round(float(b[0]), 1) for b in blocks if len(b) >= 4}))

    two_col_gap, two_col_split_x, has_two_col = detect_two_columns(
        blocks,
        page_width=width,
        min_side_blocks=two_col_min_side_blocks,
        gap_ratio=two_col_gap_ratio,
    )

    table_hlines, table_vlines = _count_table_lines(page, width, height)
    table_candidate = table_hlines >= table_min_lines or table_vlines >= table_min_lines

    img_ratio = _content_img_ratio(page, width, height, background_img_ratio)

    article_count = len(_ARTICLE_RE.findall(text))

    fonts = _extract_fonts(page)
    formula_hint = any(
        ("math" in f.lower()) or ("symbol" in f.lower()) for f in fonts
    )

    return PageProfile(
        page_idx=page_idx,
        width=width,
        height=height,
        text_chars=text_chars,
        n_blocks=len(blocks),
        x_starts=x_starts,
        two_col_gap=round(two_col_gap, 1),
        two_col_split_x=round(two_col_split_x, 1),
        has_two_col=has_two_col,
        table_hlines=table_hlines,
        table_vlines=table_vlines,
        table_candidate=table_candidate,
        img_ratio=round(img_ratio, 3),
        article_count=article_count,
        formula_hint=formula_hint,
        fonts=fonts,
    )


def _text_blocks(page: Any) -> list:
    raw = page.get_text("blocks") or []
    return [b for b in raw if _block_type(b) == 0]


def _block_type(block: Any) -> int:
    """兼容 PyMuPDF 7 元组块 (x0,y0,x1,y1,text,block_no,block_type)。"""
    return int(block[6]) if isinstance(block, (tuple, list)) and len(block) >= 7 else 0


def _max_gap(x_starts: Sequence[float], threshold: float) -> tuple[float, float]:
    """返回 (最大水平间隙, 该间隙中心 x 坐标)；无满足阈值的间隙时返回 (0, 0)。"""
    best_gap = 0.0
    split_x = 0.0
    for i in range(len(x_starts) - 1):
        gap = x_starts[i + 1] - x_starts[i]
        if gap >= threshold and gap > best_gap:
            best_gap = gap
            split_x = (x_starts[i + 1] + x_starts[i]) / 2.0
    return best_gap, split_x


def _detect_two_col(
    blocks: Sequence[Any],
    threshold: float,
    min_side_blocks: int,
) -> tuple[float, float, bool]:
    """判定双栏：x0 存在大间隙 且 间隙两侧各有成簇文本块。

    单栏正文页的居中标题/页边章节号/页码等孤立块会在 x0 分布制造 ≥threshold
    的大间隙，但每侧仅 1~2 块、不成"栏"——须两侧各 ≥ min_side_blocks 个文本
    块才算真双栏（修复 2026-09-05：白如银/1200问 大量单栏页因孤立标题误判
    双栏 → 置信度不足 → 误送 MinerU）。
    """
    x_starts = sorted({float(b[0]) for b in blocks if len(b) >= 4})
    gap, split_x = _max_gap(x_starts, threshold)
    if gap <= 0:
        return 0.0, 0.0, False
    left = sum(1 for b in blocks if b[0] < split_x)
    right = sum(1 for b in blocks if b[0] > split_x)
    if left >= min_side_blocks and right >= min_side_blocks:
        return gap, split_x, True
    return 0.0, 0.0, False


def _gutter_center(blocks: Sequence[Any], split_x: float) -> float | None:
    """估算真实中缝中心 x（取不到返回 None）。

    做法：按 x0 把块分到 split_x 两侧；右簇最小 x0 就是右栏左边缘；左簇里
    **不跨过该边缘**的最大 x1 就是左栏右边缘（跨栏的通栏标题/页脚 x1 很大，
    会被这步自然排除）；两者中点即中缝中心。

    取不到的情形（返回 None，调用方保持原判定，避免误伤）：
      - 某一侧没有文本块；
      - 左簇所有块的 x1 都 ≥ 右簇最小 x0（目录页点线/长表格行把左块拉满，
        或 split_x 本身落在某块内部）。
    """
    left = [b for b in blocks if len(b) >= 4 and float(b[0]) < split_x]
    right = [b for b in blocks if len(b) >= 4 and float(b[0]) >= split_x]
    if not left or not right:
        return None
    right_min = min(float(b[0]) for b in right)
    left_max = max(
        (float(b[2]) for b in left if float(b[2]) < right_min), default=None
    )
    if left_max is None:
        return None
    return (left_max + right_min) / 2.0


def detect_two_columns(
    blocks: Sequence[Any],
    *,
    page_width: float,
    min_side_blocks: int = 3,
    gap_ratio: float = 0.15,
    gutter_min_ratio: float = _TWO_COL_GUTTER_MIN_RATIO,
    gutter_max_ratio: float = _TWO_COL_GUTTER_MAX_RATIO,
) -> tuple[float, float, bool]:
    """双栏判定：x0 大间隙直判 + 中缝位置校验。

    历史（2026-09-06 回退）：曾在此加 x1（右边缘）双峰兜底，试图抢救 x0
    间隙被表单缩进填平的串栏页；三书实测证明其无判别力——两端对齐排版的
    单栏页"齐右大簇 vs 段末短行"天然形成 x1 假双峰，书2 近 50% 单栏页被误
    判双栏 → 置信度不足 → 洪水送 MinerU（52 个范围/册）。x0 无间隙的表单
    页由解析时防御 `needs_two_column_defense`（行宽中位 + x0 双峰）兜住，
    分档层不再承担双栏识别。

    2026-11-29 补充中缝位置校验：x0 大间隙也可能是「左标签/页脚 vs 右侧
    正文」的空白（线上故障页 21.6% 处），并非栏间中缝。判据见
    `_TWO_COL_GUTTER_MIN_RATIO` 上方注释；中缝位置取不到时保持原判定。
    """
    threshold = page_width * gap_ratio if page_width else 0.0
    gap, split_x, has_two_col = _detect_two_col(blocks, threshold, min_side_blocks)
    if not has_two_col:
        return 0.0, 0.0, False
    if page_width:
        center = _gutter_center(blocks, split_x)
        if center is not None:
            ratio = center / page_width
            if not (gutter_min_ratio <= ratio <= gutter_max_ratio):
                return 0.0, 0.0, False
    return gap, split_x, True


def _count_table_lines(page: Any, width: float, height: float) -> tuple[int, int]:
    """统计「像表格边框」的横线/竖线数量（只数足够长的线段）。

    判据见模块顶部 ``_TABLE_*`` 常量：按页宽/页高比例 + 绝对下限过滤。
    长度不足的线段（字符级碎片、下划线、装饰点线）一律不计入——
    否则「没有表格的纯文字页」也会被判成 ``table_regular``。
    """
    min_h = max(_TABLE_H_MIN_ABS, width * _TABLE_H_MIN_RATIO) if width else _TABLE_H_MIN_ABS
    min_v = max(_TABLE_V_MIN_ABS, height * _TABLE_V_MIN_RATIO) if height else _TABLE_V_MIN_ABS
    h = v = 0
    for drawing in page.get_drawings() or []:
        for item in drawing.get("items", []):
            if item[0] != "l":
                continue
            p1, p2 = item[1], item[2]
            dx = abs(p2.x - p1.x)
            dy = abs(p2.y - p1.y)
            if dy < 0.5 and dx >= min_h:
                h += 1
            elif dx < 0.5 and dy >= min_v:
                v += 1
    return h, v


def _content_img_ratio(
    page: Any, width: float, height: float, background_img_ratio: float
) -> float:
    if not width or not height:
        return 0.0
    page_area = width * height
    content_area = 0.0
    for info in page.get_image_info() or []:
        bbox = info.get("bbox")
        if not bbox:
            continue
        area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
        if page_area and area / page_area >= background_img_ratio:
            continue  # 全页背景图（水印/OCR 底图）
        content_area += area
    return content_area / page_area


def _extract_fonts(page: Any) -> Tuple[str, ...]:
    """页面字体名 —— 走 ``get_fonts()``（页级字体表），不再遍历 ``get_text("dict")``。

    OCR 扫描件的文本层由海量碎片 span 构成，``get_text("dict")`` 需展开全部
    span/字体/bbox（实测 198ms/页）；而 ``get_fonts()`` 只读页级字体表
    （0.26ms/页）。两者给出的字体名集合语义一致（都是 basefont 名）。
    """
    try:
        return tuple(
            sorted({str(f[3]) for f in (page.get_fonts() or []) if len(f) > 3})
        )
    except Exception:
        return ()
