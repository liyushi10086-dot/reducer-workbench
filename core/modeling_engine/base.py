"""Abstract base interface for CAD modeling backends in AutoLab Studio."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Union


class CADBackend(ABC):
    """Unified interface for offline 3D CAD modeling backends (Siemens NX, FreeCAD, etc.)."""

    backend_name: str = "base"

    @abstractmethod
    def check_availability(self) -> Dict[str, Any]:
        """Verify whether the CAD backend executable/runtime is installed and usable."""

    @abstractmethod
    def build_gearbox_assembly(
        self,
        cad_spec: Dict[str, Any],
        output_dir: Union[str, Path],
    ) -> Dict[str, Any]:
        """Build individual part files, assemble the gearbox, and export CAD artifacts."""

    @abstractmethod
    def check_interference(
        self,
        assembly_path: Union[str, Path],
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Run geometric interference / clearance analysis on the generated assembly."""

    @abstractmethod
    def export_formats(
        self,
        assembly_path: Union[str, Path],
        output_dir: Union[str, Path],
        formats: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Export the assembly or part to requested neutral formats (e.g., stp, stl, glb)."""
