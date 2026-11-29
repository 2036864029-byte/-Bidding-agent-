"""图片 OCR 清洗模式（TextCleaner.Lenient）回归。

背景：图片没有分页概念，图内短行（编号/金额/英文）就是正文。默认清洗规则
会删除「<10 字符且不含汉字」的行与独立纯数字行 —— 实测纯英文 "ABC123" 的
图片 OCR 成功后仍被清空（0 字）。图片走 Lenient 模式后必须保留这些内容。
"""

from __future__ import annotations

from public_kb.ingestion.transforms import TextCleaner


def test_default_cleaner_still_drops_short_ascii():
    """分页文档行为不变：无汉字的短行仍按噪声删除（A2-1 既有口径）。"""
    assert TextCleaner.clean("ABC123") == ""


def test_lenient_cleaner_keeps_short_ascii():
    assert TextCleaner.Lenient.clean("ABC123") == "ABC123"


def test_lenient_cleaner_keeps_standalone_number():
    """图片里的独立数字是内容（合同编号、金额），不当页码删。"""
    assert TextCleaner.clean("123") == ""
    assert TextCleaner.Lenient.clean("123") == "123"


def test_lenient_cleaner_still_removes_page_artifacts():
    """保留内容的同时，与内容无关的标记仍清洗（页标记/图片链接/页眉重复）。"""
    raw = "<!-- page: 1 -->\n![x](a.png)\nABC123"
    assert TextCleaner.Lenient.clean(raw) == "ABC123"


def test_lenient_cleaner_keeps_chinese_content():
    raw = "招标公告\n第一条 招标人应当依法开展招标活动。"
    assert TextCleaner.Lenient.clean(raw) == raw
