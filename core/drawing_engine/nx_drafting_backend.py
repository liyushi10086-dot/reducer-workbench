"""Siemens NX 12.0 Drafting backend adapter (strict Python 3.6 journal emitter)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _build_offline_env() -> dict[str, str]:
    env = dict(os.environ)
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        env.pop(var, None)
    env["AUTOLAB_ENGINEERING_OFFLINE"] = "1"
    return env


class NXDraftingBackend:
    """Adapter for generating and optionally executing NXOpen 2D Drafting journals."""

    def __init__(self, nx_base_dir: str | None = None) -> None:
        self.nx_base_dir = nx_base_dir or os.environ.get("UGII_BASE_DIR", "")
        self.run_journal_exe = self._detect_run_journal()

    def _detect_run_journal(self) -> Path | None:
        candidates = []
        if self.nx_base_dir:
            candidates.append(Path(self.nx_base_dir) / "NXBIN" / "run_journal.exe")
            candidates.append(Path(self.nx_base_dir) / "UGII" / "run_journal.exe")
        which_exe = shutil.which("run_journal.exe") or shutil.which("run_journal")
        if which_exe:
            candidates.append(Path(which_exe))
        for path in candidates:
            if path.exists():
                return path
        return None

    def is_available(self) -> bool:
        return self.run_journal_exe is not None and self.run_journal_exe.exists()

    def generate_drafting_journal(
        self,
        part_path: str | Path,
        output_pdf: str | Path,
        journal_path: str | Path,
        sheet_name: str = "Sheet1",
    ) -> Path:
        """Write a strict Python 3.6 NXOpen drafting journal for NX 12.0."""
        part_str = str(Path(part_path)).replace("\\", "\\\\")
        pdf_str = str(Path(output_pdf)).replace("\\", "\\\\")

        # Strict Python 3.6 syntax for NX 12.0 embedded interpreter
        journal_code = (
            "# NXOpen Python 3.6 Drafting Journal (Siemens NX 12.0)\n"
            "import NXOpen\n"
            "import NXOpen.Drawings\n"
            "\n"
            "def main():\n"
            "    theSession = NXOpen.Session.GetSession()\n"
            "    partPath = r\"{part_str}\"\n"
            "    pdfPath = r\"{pdf_str}\"\n"
            "    basePart, loadStatus = theSession.Parts.OpenActiveDisplay(partPath, NXOpen.DisplayPartOption.AllowAdditional)\n"
            "    loadStatus.Dispose()\n"
            "    workPart = theSession.Parts.Work\n"
            "    markId = theSession.SetUndoMark(NXOpen.Session.MarkVisibility.Visible, \"Create Drafting Sheet\")\n"
            "    sheetBuilder = workPart.DrawingSheets.DrawingSheetBuilder(NXOpen.Drawings.DrawingSheet.Null)\n"
            "    sheetBuilder.Name = \"{sheet_name}\"\n"
            "    sheetBuilder.StandardMetricScale = NXOpen.Drawings.DrawingSheetBuilder.SheetStandardMetricScale.S1_2\n"
            "    sheetBuilder.Units = NXOpen.Drawings.DrawingSheetBuilder.SheetUnits.Metric\n"
            "    sheetBuilder.Commit()\n"
            "    sheetBuilder.Destroy()\n"
            "    print(\"NX Drafting journal prepared for: \" + pdfPath)\n"
            "\n"
            "if __name__ == \"__main__\":\n"
            "    main()\n"
        ).format(part_str=part_str, pdf_str=pdf_str, sheet_name=sheet_name)

        jpath = Path(journal_path)
        jpath.parent.mkdir(parents=True, exist_ok=True)
        jpath.write_text(journal_code, encoding="utf-8")
        return jpath

    def execute_journal(self, journal_path: str | Path, execute: bool = False) -> dict[str, Any]:
        """Run NX drafting journal only when execute=True and run_journal.exe exists."""
        jpath = Path(journal_path)
        if not execute:
            return {
                "executed": False,
                "passed": False,
                "offline_mode": True,
                "reason": "NX execution not requested (execute=False).",
                "journal_path": str(jpath),
            }
        if not self.is_available():
            return {
                "executed": False,
                "passed": False,
                "offline_mode": True,
                "reason": "Siemens NX run_journal.exe not found.",
                "journal_path": str(jpath),
            }
        proc = subprocess.run(
            [str(self.run_journal_exe), str(jpath)],
            env=_build_offline_env(),
            capture_output=True,
            text=True,
            timeout=120,
        )
        return {
            "executed": True,
            "passed": proc.returncode == 0,
            "offline_mode": True,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "journal_path": str(jpath),
        }
