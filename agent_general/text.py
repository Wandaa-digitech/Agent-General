"""把不可信文本安全地放进终端和 Markdown。"""

from __future__ import annotations

import re
import unicodedata

_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>&|~])")


def visible(text: str) -> str:
    """把控制字符、双向文字控制符等不可见字符显示为转义形式。"""
    return "".join(
        ch if ch.isprintable() or unicodedata.category(ch) == "Zs" else f"\\u{ord(ch):04x}"
        for ch in text
    )


def markdown_cell(text: str) -> str:
    """转义为表格单元格内的纯文本，防止内容改变报告结构。"""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", visible(text))
