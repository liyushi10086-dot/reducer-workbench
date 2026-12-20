"""Chinese font registration helper for ReportLab PDF generation."""
from __future__ import annotations

from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT_CANDIDATES: list[tuple[str, Path, int | None]] = [
    ("AutoLabSimHei", Path(r"C:\Windows\Fonts\simhei.ttf"), None),
    ("AutoLabMSYH", Path(r"C:\Windows\Fonts\msyh.ttc"), 0),
    ("AutoLabSimSun", Path(r"C:\Windows\Fonts\simsun.ttc"), 0),
]

_REGISTERED_FONT_NAME: str | None = None


def ensure_chinese_font() -> str:
    """Register a Windows Chinese TTF/TTC font with ReportLab and return its font name."""
    global _REGISTERED_FONT_NAME
    if _REGISTERED_FONT_NAME and _REGISTERED_FONT_NAME in pdfmetrics.getRegisteredFontNames():
        return _REGISTERED_FONT_NAME

    for font_name, font_path, subfont_idx in FONT_CANDIDATES:
        if not font_path.exists():
            continue
        try:
            if subfont_idx is not None:
                pdfmetrics.registerFont(TTFont(font_name, str(font_path), subfontIndex=subfont_idx))
            else:
                pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
            pdfmetrics.registerFontFamily(
                font_name,
                normal=font_name,
                bold=font_name,
                italic=font_name,
                boldItalic=font_name,
            )
            _REGISTERED_FONT_NAME = font_name
            return font_name
        except Exception:
            continue

    return "Helvetica"
