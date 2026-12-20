"""Multi-format engineering document parsers with automatic OCR fallback."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import docx
import numpy as np
import openpyxl
import pptx
import pymupdf
from PIL import Image
from pydantic import BaseModel, Field
from rapidocr_onnxruntime import RapidOCR

_OCR_ENGINE: RapidOCR | None = None


def _get_ocr_engine() -> RapidOCR:
    """Lazily initialize a singleton RapidOCR engine."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


class TextBlock(BaseModel):
    location: str
    text: str
    confidence: float = 1.0
    is_ocr: bool = False


class TableBlock(BaseModel):
    location: str
    rows: list[list[str]] = Field(default_factory=list)


class ParsedDocument(BaseModel):
    filename: str
    file_type: str
    text_blocks: list[TextBlock] = Field(default_factory=list)
    tables: list[TableBlock] = Field(default_factory=list)
    images_count: int = 0
    ocr_used: bool = False
    ocr_confidences: list[float] = Field(default_factory=list)


def _run_ocr_on_pil(image: Image.Image) -> tuple[str, list[float]]:
    """Run RapidOCR on a PIL Image and return combined text and confidences."""
    rgb = image.convert("RGB")
    arr = np.array(rgb)
    ocr = _get_ocr_engine()
    result, _ = ocr(arr)
    if not result:
        return "", []
    lines: list[str] = []
    confidences: list[float] = []
    for item in result:
        if len(item) >= 3:
            text = str(item[1]).strip()
            conf = float(item[2])
            if text:
                lines.append(text)
                confidences.append(conf)
    return "\n".join(lines), confidences


def _parse_pdf(path: Path, filename: str) -> ParsedDocument:
    text_blocks: list[TextBlock] = []
    tables: list[TableBlock] = []
    images_count = 0
    ocr_used = False
    ocr_confidences: list[float] = []

    with pymupdf.open(str(path)) as doc:
        for page_idx, page in enumerate(doc, start=1):
            images_count += len(page.get_images(full=True))
            raw_text = (page.get_text("text") or "").strip()
            if len(raw_text) < 20:
                pix = page.get_pixmap(dpi=200)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_text, confs = _run_ocr_on_pil(img)
                ocr_used = True
                if ocr_text:
                    avg_conf = sum(confs) / len(confs) if confs else 0.0
                    ocr_confidences.extend(confs)
                    text_blocks.append(
                        TextBlock(
                            location=f"page {page_idx} (OCR)",
                            text=ocr_text,
                            confidence=avg_conf,
                            is_ocr=True,
                        )
                    )
            else:
                text_blocks.append(
                    TextBlock(
                        location=f"page {page_idx}",
                        text=raw_text,
                        confidence=1.0,
                        is_ocr=False,
                    )
                )

            if hasattr(page, "find_tables"):
                try:
                    found = page.find_tables()
                    for t_idx, tab in enumerate(found.tables, start=1):
                        rows = [
                            [str(cell).strip() if cell is not None else "" for cell in row]
                            for row in tab.extract()
                        ]
                        if rows:
                            tables.append(TableBlock(location=f"page {page_idx} table {t_idx}", rows=rows))
                except Exception:
                    pass

    return ParsedDocument(
        filename=filename,
        file_type="pdf",
        text_blocks=text_blocks,
        tables=tables,
        images_count=images_count,
        ocr_used=ocr_used,
        ocr_confidences=ocr_confidences,
    )


def _parse_image(path: Path, filename: str, ext: str) -> ParsedDocument:
    with Image.open(path) as img:
        ocr_text, confs = _run_ocr_on_pil(img)
    text_blocks: list[TextBlock] = []
    if ocr_text:
        avg_conf = sum(confs) / len(confs) if confs else 0.0
        text_blocks.append(
            TextBlock(
                location="image (OCR)",
                text=ocr_text,
                confidence=avg_conf,
                is_ocr=True,
            )
        )
    return ParsedDocument(
        filename=filename,
        file_type=ext,
        text_blocks=text_blocks,
        tables=[],
        images_count=1,
        ocr_used=True,
        ocr_confidences=confs,
    )


def _parse_docx(path: Path, filename: str) -> ParsedDocument:
    document = docx.Document(str(path))
    text_blocks: list[TextBlock] = []
    tables: list[TableBlock] = []

    for p_idx, para in enumerate(document.paragraphs, start=1):
        txt = para.text.strip()
        if txt:
            text_blocks.append(TextBlock(location=f"paragraph {p_idx}", text=txt))

    for t_idx, table in enumerate(document.tables, start=1):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if rows:
            tables.append(TableBlock(location=f"table {t_idx}", rows=rows))

    image_rels = sum(1 for rel in document.part.rels.values() if "image" in rel.reltype)
    images_count = max(len(document.inline_shapes), image_rels)

    return ParsedDocument(
        filename=filename,
        file_type="docx",
        text_blocks=text_blocks,
        tables=tables,
        images_count=images_count,
    )


def _parse_xlsx(path: Path, filename: str) -> ParsedDocument:
    wb = openpyxl.load_workbook(str(path), data_only=True)
    text_blocks: list[TextBlock] = []
    tables: list[TableBlock] = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows: list[list[str]] = []
        for row in ws.iter_rows(values_only=True):
            str_row = [str(c).strip() if c is not None else "" for c in row]
            if any(str_row):
                rows.append(str_row)
        if rows:
            tables.append(TableBlock(location=f"sheet {sheet_name}", rows=rows))
            text_blocks.append(
                TextBlock(
                    location=f"sheet {sheet_name}",
                    text="\n".join(" | ".join(r) for r in rows),
                )
            )

    return ParsedDocument(
        filename=filename,
        file_type="xlsx",
        text_blocks=text_blocks,
        tables=tables,
    )


def _parse_pptx(path: Path, filename: str) -> ParsedDocument:
    prs = pptx.Presentation(str(path))
    text_blocks: list[TextBlock] = []
    tables: list[TableBlock] = []
    images_count = 0

    for slide_idx, slide in enumerate(prs.slides, start=1):
        slide_texts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    slide_texts.append(txt)
            if shape.has_table:
                rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                if rows:
                    tables.append(TableBlock(location=f"slide {slide_idx} table", rows=rows))
            if getattr(shape, "shape_type", None) == 13:  # MSO_SHAPE_TYPE.PICTURE
                images_count += 1
        if slide_texts:
            text_blocks.append(TextBlock(location=f"slide {slide_idx}", text="\n".join(slide_texts)))

    return ParsedDocument(
        filename=filename,
        file_type="pptx",
        text_blocks=text_blocks,
        tables=tables,
        images_count=images_count,
    )


def _parse_text(path: Path, filename: str, ext: str) -> ParsedDocument:
    raw_bytes = path.read_bytes()
    content = ""
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            content = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        content = raw_bytes.decode("utf-8", errors="replace")

    text_blocks = [TextBlock(location="document", text=content)] if content.strip() else []
    return ParsedDocument(
        filename=filename,
        file_type=ext,
        text_blocks=text_blocks,
    )


def parse_document(file_path: Path | str, filename: str | None = None) -> ParsedDocument:
    """Parse a PDF, image, DOCX, XLSX, PPTX, TXT, or MD file into a ParsedDocument."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Document not found: {path}")

    resolved_name = filename or path.name
    ext = path.suffix.lower().lstrip(".")

    if ext == "pdf":
        return _parse_pdf(path, resolved_name)
    if ext in {"png", "jpg", "jpeg", "bmp"}:
        return _parse_image(path, resolved_name, ext)
    if ext == "docx":
        return _parse_docx(path, resolved_name)
    if ext in {"xlsx", "xlsm"}:
        return _parse_xlsx(path, resolved_name)
    if ext == "pptx":
        return _parse_pptx(path, resolved_name)
    if ext in {"txt", "md", "markdown", "csv"}:
        return _parse_text(path, resolved_name, ext)

    raise ValueError(f"Unsupported document format: '.{ext}' ({resolved_name})")
