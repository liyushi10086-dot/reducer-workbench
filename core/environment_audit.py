"""Runtime environment audit for AutoLab Studio."""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil


def _check_cmd(names: list[str]) -> str | None:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _check_pkg(mod: str) -> bool:
    return importlib.util.find_spec(mod) is not None


def run_environment_audit() -> dict[str, Any]:
    mem = psutil.virtual_memory()
    disk_c = shutil.disk_usage("C:\\")
    disk_e = shutil.disk_usage("E:\\") if Path("E:\\").exists() else None

    nx_base = os.environ.get("UGII_BASE_DIR", r"E:\Program Files\Siemens\NX 12.0")
    nx_run_journal = Path(nx_base) / "NXBIN" / "run_journal.exe"
    nx_step214 = Path(nx_base) / "NXBIN" / "step214ug.exe"
    nx_dxf = Path(nx_base) / "DXFDWG" / "dxfdwg.bat"
    nx_license = os.environ.get("SPLM_LICENSE_SERVER", "")

    matlab_exe = _check_cmd(["matlab"]) or (
        r"E:\MATLAB R2024b(64bit)\bin\matlab.exe"
        if Path(r"E:\MATLAB R2024b(64bit)\bin\matlab.exe").exists()
        else None
    )
    ansys_dir = os.environ.get("ANSYS221_DIR", r"E:\Program Files\ANSYS Inc221\v221\ANSYS")
    ansys_exists = Path(ansys_dir).exists()

    audit: dict[str, Any] = {
        "audited_at": datetime.now().isoformat(timespec="seconds"),
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "hardware": {
            "cpu_logical": os.cpu_count(),
            "ram_total_gb": round(mem.total / (1024**3), 2),
            "ram_available_gb": round(mem.available / (1024**3), 2),
            "disk_c_free_gb": round(disk_c.free / (1024**3), 2),
            "disk_e_free_gb": round(disk_e.free / (1024**3), 2) if disk_e else None,
        },
        "runtimes": {
            "python_version": platform.python_version(),
            "python_executable": shutil.which("python"),
            "node_path": _check_cmd(["node"]),
            "npm_path": _check_cmd(["npm"]),
            "git_path": _check_cmd(["git"]),
            "codex_cli_path": _check_cmd(["codex"]),
        },
        "cad_cae_software": {
            "siemens_nx": {
                "installed": nx_run_journal.exists(),
                "ugii_base_dir": nx_base if Path(nx_base).exists() else None,
                "run_journal_exe": str(nx_run_journal) if nx_run_journal.exists() else None,
                "step214_exe": str(nx_step214) if nx_step214.exists() else None,
                "dxfdwg_bat": str(nx_dxf) if nx_dxf.exists() else None,
                "license_configured": bool(nx_license and Path(nx_license).exists()),
                "embedded_python": "Python 3.6 (python36.dll)" if (Path(nx_base) / "NXBIN" / "python36.dll").exists() else None,
            },
            "freecad": {"installed": bool(_check_cmd(["freecad", "freecadcmd"])), "path": _check_cmd(["freecad", "freecadcmd"])},
            "blender": {"installed": bool(_check_cmd(["blender"])), "path": _check_cmd(["blender"])},
            "calculix": {"installed": bool(_check_cmd(["ccx"])), "path": _check_cmd(["ccx"])},
            "opencascade_python": {"installed": _check_pkg("OCP") or _check_pkg("cadquery")},
            "matlab": {"installed": bool(matlab_exe), "path": matlab_exe},
            "ansys": {"installed": ansys_exists, "dir": ansys_dir if ansys_exists else None},
        },
        "document_and_image_tools": {
            "pdflatex": _check_cmd(["pdflatex"]),
            "soffice_libreoffice": _check_cmd(["soffice"]),
            "microsoft_office_installed": any(
                Path(p).exists()
                for p in [
                    r"C:\Program Files\Microsoft Office",
                    r"C:\Program Files (x86)\Microsoft Office",
                    r"C:\Program Files\Microsoft Office 15",
                ]
            ),
            "pymupdf": _check_pkg("fitz"),
            "python_docx": _check_pkg("docx"),
            "python_pptx": _check_pkg("pptx"),
            "openpyxl": _check_pkg("openpyxl"),
            "reportlab": _check_pkg("reportlab"),
            "rapidocr_onnxruntime": _check_pkg("rapidocr_onnxruntime"),
            "opencv_python": _check_pkg("cv2"),
            "pillow": _check_pkg("PIL"),
        },
        "scientific_packages": {
            pkg: _check_pkg(mod)
            for pkg, mod in [
                ("numpy", "numpy"),
                ("scipy", "scipy"),
                ("sympy", "sympy"),
                ("pandas", "pandas"),
                ("matplotlib", "matplotlib"),
                ("networkx", "networkx"),
                ("shapely", "shapely"),
                ("trimesh", "trimesh"),
                ("ezdxf", "ezdxf"),
                ("fastapi", "fastapi"),
                ("pydantic", "pydantic"),
                ("pytest", "pytest"),
            ]
        },
    }
    return audit


def render_environment_audit_markdown(audit: dict[str, Any]) -> str:
    nx = audit["cad_cae_software"]["siemens_nx"]
    lines = [
        "# AutoLab Studio — Environment Audit",
        "",
        f"- **Audited At**: `{audit['audited_at']}`",
        f"- **OS**: `{audit['os']['system']} {audit['os']['release']} ({audit['os']['version']})` [{audit['os']['machine']}]",
        f"- **CPU**: `{audit['os']['processor']}` ({audit['hardware']['cpu_logical']} logical processors)",
        f"- **Memory**: `{audit['hardware']['ram_total_gb']} GB` total (`{audit['hardware']['ram_available_gb']} GB` available)",
        f"- **Disk Free**: `C:` `{audit['hardware']['disk_c_free_gb']} GB`, `E:` `{audit['hardware']['disk_e_free_gb']} GB`",
        "",
        "## Developer Runtimes",
        "",
        f"- **Python**: `{audit['runtimes']['python_version']}` (`{audit['runtimes']['python_executable']}`)",
        f"- **Node.js**: `{audit['runtimes']['node_path']}`",
        f"- **npm**: `{audit['runtimes']['npm_path']}`",
        f"- **Git**: `{audit['runtimes']['git_path'] or 'Not installed in PATH'}`",
        f"- **Codex CLI**: `{audit['runtimes']['codex_cli_path'] or 'Not found'}`",
        "",
        "## CAD / CAE Software",
        "",
        f"- **Siemens NX 12.0 (UG)**: `{'Installed' if nx['installed'] else 'Not found'}`",
        f"  - `UGII_BASE_DIR`: `{nx['ugii_base_dir']}`",
        f"  - `run_journal.exe`: `{nx['run_journal_exe']}`",
        f"  - `step214ug.exe`: `{nx['step214_exe']}`",
        f"  - `dxfdwg.bat`: `{nx['dxfdwg_bat']}`",
        f"  - Embedded Python: `{nx['embedded_python']}`",
        f"  - License file present: `{nx['license_configured']}`",
        f"- **FreeCAD**: `{'Installed' if audit['cad_cae_software']['freecad']['installed'] else 'Not installed (adapter supported)'}`",
        f"- **Blender**: `{'Installed' if audit['cad_cae_software']['blender']['installed'] else 'Not installed'}`",
        f"- **CalculiX**: `{'Installed' if audit['cad_cae_software']['calculix']['installed'] else 'Not installed (adapter supported)'}`",
        f"- **MATLAB R2024b**: `{'Installed' if audit['cad_cae_software']['matlab']['installed'] else 'Not found'}` (`{audit['cad_cae_software']['matlab']['path']}`)",
        f"- **ANSYS 22.1**: `{'Installed' if audit['cad_cae_software']['ansys']['installed'] else 'Not found'}` (`{audit['cad_cae_software']['ansys']['dir']}`)",
        "",
        "## Document, OCR, and Scientific Libraries",
        "",
        "### Document & Image Tools",
    ]
    for k, v in audit["document_and_image_tools"].items():
        lines.append(f"- `{k}`: `{v}`")
    lines.append("")
    lines.append("### Scientific & Web Packages")
    for k, v in audit["scientific_packages"].items():
        lines.append(f"- `{k}`: `{v}`")
    lines.extend(
        [
            "",
            "## Architectural Decisions Derived From Audit",
            "",
            "1. **Primary Offline 3D CAD Engine**: Siemens NX 12.0 (`run_journal.exe`) with Python 3.6 NXOpen journals + optional Codex CLI orchestration (`codex exec --skip-git-repo-check`), exporting real `.prt`, `.stp` (STEP AP214), `.stl`, and Three.js `.glb` meshes via `trimesh`. FreeCAD remains a clean pluggable adapter.",
            "2. **Engineering Drawing Engine**: Real DXF/SVG/PDF generation via `ezdxf` + `matplotlib`/`reportlab` from verified engineering parameters, plus optional NX Drafting / FreeCAD TechDraw adapters.",
            "3. **Simulation Engine**: Real deterministic SciPy/NumPy 1D Beam FEM & Control Systems solvers as primary offline solvers, with real adapters for MATLAB R2024b and ANSYS 22.1.",
            "4. **OCR & Document Intelligence**: PyMuPDF (`fitz`), `python-docx`, `openpyxl`, `python-pptx`, and offline `rapidocr-onnxruntime` for scanned PDFs and images.",
        ]
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    data = run_environment_audit()
    docs_dir = Path(__file__).resolve().parent.parent / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "ENVIRONMENT_AUDIT.md").write_text(
        render_environment_audit_markdown(data), encoding="utf-8"
    )
    (docs_dir / "environment_audit.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Generated docs/ENVIRONMENT_AUDIT.md")
