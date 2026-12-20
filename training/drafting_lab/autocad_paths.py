"""Locate the same AutoCAD console for environment checks, export and readback."""
import os
from pathlib import Path


def find_accore() -> Path:
    candidates: list[Path] = []
    if os.environ.get("AUTOLAB_ACCORE"):
        candidates.append(Path(os.environ["AUTOLAB_ACCORE"]))
    for year in ("2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"):
        for base in (r"C:\Program Files\Autodesk", r"D:\Program Files\Autodesk", r"E:\Program Files\Autodesk"):
            candidates.append(Path(base) / f"AutoCAD {year}" / "accoreconsole.exe")
    candidates.extend([
        Path(r"E:\CAD2018\AutoCAD 2018\accoreconsole.exe"),
        Path(r"D:\CAD2018\AutoCAD 2018\accoreconsole.exe"),
    ])
    fallback = Path(r"C:\Program Files\Autodesk\AutoCAD 2018\accoreconsole.exe")
    return next((p for p in candidates if p.is_file()), fallback)

