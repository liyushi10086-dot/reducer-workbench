"""Pluggable FreeCAD CAD backend (checks freecadcmd availability cleanly)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from core.modeling_engine.base import CADBackend


class FreeCADModelingBackend(CADBackend):
    """FreeCAD headless modeling backend using `freecadcmd`."""

    backend_name: str = "freecad"

    def __init__(self, executable: Optional[str] = None) -> None:
        self.executable = executable or shutil.which("freecadcmd")

    def check_availability(self) -> Dict[str, Any]:
        exe = self.executable or shutil.which("freecadcmd")
        if not exe:
            return {
                "available": False,
                "backend": self.backend_name,
                "executable": None,
                "reason": "FreeCAD headless executable 'freecadcmd' was not found on PATH.",
            }
        return {
            "available": True,
            "backend": self.backend_name,
            "executable": exe,
            "reason": "freecadcmd detected.",
        }

    def build_gearbox_assembly(
        self,
        cad_spec: Dict[str, Any],
        output_dir: Union[str, Path],
    ) -> Dict[str, Any]:
        avail = self.check_availability()
        if not avail["available"]:
            return {
                "success": False,
                "backend": self.backend_name,
                "error": avail["reason"],
                "output_dir": str(output_dir),
            }
        raise NotImplementedError("FreeCAD gearbox macro execution is not configured in this environment.")

    def check_interference(
        self,
        assembly_path: Union[str, Path],
        **kwargs: Any,
    ) -> Dict[str, Any]:
        avail = self.check_availability()
        if not avail["available"]:
            return {
                "success": False,
                "backend": self.backend_name,
                "error": avail["reason"],
            }
        raise NotImplementedError("FreeCAD interference check is not configured in this environment.")

    def export_formats(
        self,
        assembly_path: Union[str, Path],
        output_dir: Union[str, Path],
        formats: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        avail = self.check_availability()
        if not avail["available"]:
            return {
                "success": False,
                "backend": self.backend_name,
                "error": avail["reason"],
            }
        raise NotImplementedError("FreeCAD export is not configured in this environment.")
