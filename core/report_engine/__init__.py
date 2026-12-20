"""AutoLab Studio Report Engine."""
from __future__ import annotations

from core.report_engine.extractors import ALL_CHAPTERS, DEFAULT_CHAPTER_IDS, extract_report_context
from core.report_engine.fonts import ensure_chinese_font
from core.report_engine.generator import generate_reports

__all__ = [
    "ALL_CHAPTERS",
    "DEFAULT_CHAPTER_IDS",
    "ensure_chinese_font",
    "extract_report_context",
    "generate_reports",
]
