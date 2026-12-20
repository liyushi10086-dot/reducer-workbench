"""Stage 15.4: Native AutoCAD 2018 DWG -> Vector PDF exporter with PyMuPDF verification and matplotlib fallback."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pymupdf as fitz

if __package__:
    from .autocad_paths import find_accore
else:
    from autocad_paths import find_accore

SHEET_DIMS_MM: dict[str, tuple[float, float]] = {
    "A0_新.dwt": (1189.0, 841.0),
    "A1_新.dwt": (841.0, 594.0),
    "A2_新.dwt": (594.0, 420.0),
    "A3_新.dwt": (420.0, 297.0),
    "A4_新.dwt": (297.0, 210.0),
}

_PLOT_PAPER_CANDIDATES: dict[str, list[str]] = {
    "A0_新.dwt": ["ISO full bleed A0 (1189.00 x 841.00 MM)", "ISO A0 (1189.00 x 841.00 MM)"],
    "A1_新.dwt": ["ISO full bleed A1 (841.00 x 594.00 MM)", "ISO A1 (841.00 x 594.00 MM)"],
    "A2_新.dwt": ["ISO full bleed A2 (594.00 x 420.00 MM)", "ISO A2 (594.00 x 420.00 MM)"],
    "A3_新.dwt": ["ISO full bleed A3 (420.00 x 297.00 MM)", "ISO A3 (420.00 x 297.00 MM)"],
    "A4_新.dwt": ["ISO full bleed A4 (297.00 x 210.00 MM)", "ISO A4 (297.00 x 210.00 MM)"],
}


def verify_vector_pdf(pdf_path: Path, expected_size_mm: tuple[float, float] | None = None) -> dict[str, Any]:
    """Verify PDF is non-empty single-page vector drawing matching sheet aspect ratio and physical mm size."""
    if not pdf_path.is_file() or pdf_path.stat().st_size < 5000:
        return {"ok": False, "reason": "missing_or_too_small", "bytes": pdf_path.stat().st_size if pdf_path.is_file() else 0}
    with fitz.open(str(pdf_path)) as doc:
        if len(doc) != 1:
            return {"ok": False, "reason": f"page_count={len(doc)}"}
        page = doc[0]
        rect = page.rect
        drawings_cnt = len(page.get_drawings())
        ratio = rect.width / max(1e-6, rect.height)
        w_mm = rect.width * 25.4 / 72.0
        h_mm = rect.height * 25.4 / 72.0
        ratio_ok = True
        size_ok = True
        if expected_size_mm is not None:
            exp_ratio = expected_size_mm[0] / max(1e-6, expected_size_mm[1])
            ratio_ok = abs(ratio - exp_ratio) <= 0.08
            size_ok = abs(w_mm - expected_size_mm[0]) <= 3.0 and abs(h_mm - expected_size_mm[1]) <= 3.0
        ok = drawings_cnt >= 40 and ratio_ok and size_ok
        return {
            "ok": ok,
            "pages": len(doc),
            "bytes": pdf_path.stat().st_size,
            "width_pt": round(rect.width, 1),
            "height_pt": round(rect.height, 1),
            "width_mm": round(w_mm, 2),
            "height_mm": round(h_mm, 2),
            "vector_drawings": drawings_cnt,
            "aspect_ok": ratio_ok,
            "size_ok": size_ok,
        }


def _export_pdf_matplotlib(dxf_path: Path, pdf_path: Path, sheet_mm: tuple[float, float]) -> None:
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["font.sans-serif"] = ["FangSong", "SimHei", "Microsoft YaHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    doc = ezdxf.readfile(str(dxf_path))
    w, h = sheet_mm
    fig = plt.figure(figsize=(w / 25.4, h / 25.4))
    ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration.defaults().with_changes(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
        min_lineweight=0.25,
        lineweight_scaling=2.0,
    )
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=True)
    # MatplotlibBackend.finalize() resets figure size to fit extents; restore exact physical GB paper size
    fig.set_size_inches(w / 25.4, h / 25.4, forward=True)
    ax.set_position([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0.0, w)
    ax.set_ylim(0.0, h)
    ax.set_axis_off()
    fig.savefig(str(pdf_path), format="pdf")
    plt.close(fig)


def export_dwg_to_pdf(
    dwg_path: Path,
    pdf_path: Path,
    template_name: str,
    work_dir: Path,
    *,
    fallback_dxf: Path | None = None,
) -> dict[str, Any]:
    """Export native .dwg to single-page vector .pdf via AutoCAD 2018 accoreconsole (with fallback)."""
    dwg_path = Path(dwg_path).resolve()
    pdf_path = Path(pdf_path).resolve()
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    sheet_mm = SHEET_DIMS_MM.get(template_name, (420.0, 297.0))
    w_mm, h_mm = sheet_mm
    accore = find_accore()
    ascii_dwg = work_dir / "plot_in.dwg"
    ascii_pdf = work_dir / "plot_out.pdf"
    scr_path = work_dir / "plot_pdf.scr"

    if accore is not None and dwg_path.is_file():
        shutil.copy2(dwg_path, ascii_dwg)
        for paper in _PLOT_PAPER_CANDIDATES.get(template_name, ["ISO full bleed A3 (420.00 x 297.00 MM)"]):
            if ascii_pdf.exists():
                ascii_pdf.unlink()
            scr_lines = [
                "_-PLOT",
                "_Y",
                "Model",
                "DWG To PDF.pc3",
                paper,
                "_Millimeters",
                "_Landscape",
                "_N",
                "_Window",
                "0,0",
                f"{w_mm:g},{h_mm:g}",
                "_Fit",
                "_Center",
                "_Y",
                ".",
                "_Y",
                "_As",
                f'"{ascii_pdf}"',
                "_N",
                "_Y",
                "_.QUIT",
                "_N",
                "",
            ]
            scr_path.write_text("\n".join(scr_lines), encoding="ascii")
            try:
                proc = subprocess.run(
                    [str(accore), "/i", str(ascii_dwg), "/s", str(scr_path), "/l", "en-US"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                if proc.returncode == 0 and ascii_pdf.is_file():
                    ver = verify_vector_pdf(ascii_pdf, sheet_mm)
                    if ver.get("ok"):
                        shutil.copy2(ascii_pdf, pdf_path)
                        return {"pdf_path": str(pdf_path), "pdf_backend": "autocad_dwg_to_pdf", **ver}
            except Exception:
                continue

    # Fallback: ezdxf + matplotlib vector PDF
    dxf_src = fallback_dxf
    if dxf_src is None or not Path(dxf_src).is_file():
        # Try converting DWG to DXF via accore
        if accore is not None and dwg_path.is_file():
            dxf_tmp = work_dir / "plot_fb.dxf"
            scr_fb = work_dir / "plot_fb.scr"
            if dxf_tmp.exists():
                dxf_tmp.unlink()
            scr_fb.write_text(f'_.DXFOUT\n"{dxf_tmp}"\n16\n_.QUIT\n_Y\n', encoding="ascii")
            subprocess.run([str(accore), "/i", str(ascii_dwg), "/s", str(scr_fb), "/l", "en-US"],
                           capture_output=True, text=True, encoding="gbk", errors="replace", timeout=60)
            if dxf_tmp.is_file():
                dxf_src = dxf_tmp
    if dxf_src is not None and Path(dxf_src).is_file():
        _export_pdf_matplotlib(Path(dxf_src), pdf_path, sheet_mm)
        ver = verify_vector_pdf(pdf_path, sheet_mm)
        return {"pdf_path": str(pdf_path), "pdf_backend": "ezdxf_matplotlib_vector", **ver}

    return {"pdf_path": str(pdf_path), "pdf_backend": "failed", "ok": False}
