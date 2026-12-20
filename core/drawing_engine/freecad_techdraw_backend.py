"""FreeCAD TechDraw backend adapter for 2D CAD projection and DXF/SVG export."""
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


class FreeCADTechDrawBackend:
    """Adapter for generating and optionally executing FreeCAD TechDraw macros."""

    def __init__(self, freecad_cmd: str | None = None) -> None:
        self.freecad_cmd = self._detect_freecad(freecad_cmd)

    def _detect_freecad(self, explicit_path: str | None) -> Path | None:
        candidates: list[Path] = []
        if explicit_path:
            candidates.append(Path(explicit_path))
        for name in ("FreeCADCmd.exe", "freecadcmd", "FreeCADCmd"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        for p in candidates:
            if p.exists():
                return p
        return None

    def is_available(self) -> bool:
        return self.freecad_cmd is not None and self.freecad_cmd.exists()

    def generate_techdraw_script(
        self,
        step_path: str | Path,
        output_svg: str | Path,
        script_path: str | Path,
        scale: float = 0.5,
    ) -> Path:
        """Write a FreeCAD headless Python script using TechDraw to project a STEP model."""
        step_str = str(Path(step_path)).replace("\\", "\\\\")
        svg_str = str(Path(output_svg)).replace("\\", "\\\\")
        script = (
            "import FreeCAD\n"
            "import Part\n"
            "import TechDraw\n\n"
            f"doc = FreeCAD.newDocument('TechDrawDoc')\n"
            f"shape = Part.read(r'{step_str}')\n"
            "part_obj = doc.addObject('Part::Feature', 'Model')\n"
            "part_obj.Shape = shape\n"
            "page = doc.addObject('TechDraw::DrawPage', 'Page')\n"
            "view = doc.addObject('TechDraw::DrawViewPart', 'FrontView')\n"
            "view.Source = [part_obj]\n"
            "view.Direction = (0, -1, 0)\n"
            f"view.Scale = {scale}\n"
            "page.addView(view)\n"
            "doc.recompute()\n"
            f"TechDraw.writeDXFPage(page, r'{svg_str}.dxf')\n"
        )
        spath = Path(script_path)
        spath.parent.mkdir(parents=True, exist_ok=True)
        spath.write_text(script, encoding="utf-8")
        return spath

    def execute_script(self, script_path: str | Path, execute: bool = False) -> dict[str, Any]:
        """Run FreeCAD TechDraw script only when execute=True and FreeCADCmd is available."""
        spath = Path(script_path)
        if not execute:
            return {
                "executed": False,
                "passed": False,
                "offline_mode": True,
                "reason": "FreeCAD execution not requested (execute=False).",
                "script_path": str(spath),
            }
        if not self.is_available():
            return {
                "executed": False,
                "passed": False,
                "offline_mode": True,
                "reason": "FreeCADCmd executable not found.",
                "script_path": str(spath),
            }
        proc = subprocess.run(
            [str(self.freecad_cmd), str(spath)],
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
            "script_path": str(spath),
        }
