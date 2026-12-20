"""Mesh assembly pipeline: STL -> multi-node GLB, manifest, and rendered CAD previews."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np
import trimesh


CATEGORY_COLORS_RGBA: Dict[str, List[int]] = {
    "shaft": [176, 188, 200, 255],
    "gear": [205, 165, 90, 255],
    "bearing": [220, 224, 232, 255],
    "housing": [96, 106, 118, 255],
    "end_cap": [130, 140, 152, 255],
}

EXPLODE_VECTORS: Dict[str, List[float]] = {
    "housing_cover": [0.0, 140.0, 0.0],
    "housing_base": [0.0, -140.0, 0.0],
    "end_caps": [0.0, 0.0, -90.0],
    "bearing": [0.0, 0.0, 80.0],
    "gear": [0.0, 55.0, 0.0],
    "shaft": [0.0, 0.0, 0.0],
}


def _infer_category(name: str, explicit_category: Optional[str] = None) -> str:
    if explicit_category:
        return explicit_category
    low = name.lower()
    if "shaft" in low:
        return "shaft"
    if "gear" in low:
        return "gear"
    if "bearing" in low:
        return "bearing"
    if "cap" in low:
        return "end_cap"
    if "housing" in low:
        return "housing"
    return "shaft"


def _explode_vector_for(name: str, category: str) -> List[float]:
    if name in EXPLODE_VECTORS:
        return list(EXPLODE_VECTORS[name])
    return list(EXPLODE_VECTORS.get(category, [0.0, 0.0, 0.0]))


def _render_scene_png(
    meshes_with_colors: List[Tuple[trimesh.Trimesh, List[int], str]],
    out_png: Path,
    title: str,
    elev: float = 25.0,
    azim: float = -55.0,
) -> None:
    """Render a list of (world_mesh, rgba_color, name) to a high-res PNG via matplotlib."""
    fig = plt.figure(figsize=(10, 7.5), dpi=160)
    ax = fig.add_subplot(111, projection="3d")
    ax.set_facecolor("#f8fafc")
    fig.patch.set_facecolor("#ffffff")

    all_min = np.array([np.inf, np.inf, np.inf], dtype=float)
    all_max = np.array([-np.inf, -np.inf, -np.inf], dtype=float)
    light_dir = np.array([0.45, 0.70, 0.55], dtype=float)
    light_dir /= np.linalg.norm(light_dir)

    for mesh, rgba, _name in meshes_with_colors:
        if len(mesh.faces) == 0:
            continue
        bounds = mesh.bounds
        all_min = np.minimum(all_min, bounds[0])
        all_max = np.maximum(all_max, bounds[1])

        faces = mesh.faces
        normals = mesh.face_normals
        # Subsample only extremely dense meshes for fast matplotlib rendering
        if len(faces) > 3500:
            step = max(1, len(faces) // 3500)
            faces = faces[::step]
            normals = normals[::step]

        tris = mesh.vertices[faces]
        base_rgb = np.array(rgba[:3], dtype=float) / 255.0
        dots = np.clip(np.dot(normals, light_dir), -1.0, 1.0)
        shade = 0.45 + 0.55 * (0.5 * (dots + 1.0))
        face_colors = np.clip(base_rgb[None, :] * shade[:, None], 0.0, 1.0)
        alpha = float(rgba[3]) / 255.0
        rgba_arr = np.column_stack([face_colors, np.full(len(faces), alpha)])

        poly = Poly3DCollection(tris, facecolors=rgba_arr, linewidths=0.05, edgecolors=(0.15, 0.15, 0.15, 0.12))
        ax.add_collection3d(poly)

    if np.all(np.isfinite(all_min)) and np.all(np.isfinite(all_max)):
        center = 0.5 * (all_min + all_max)
        span = float(np.max(all_max - all_min)) * 0.58
        span = max(span, 10.0)
        ax.set_xlim(center[0] - span, center[0] + span)
        ax.set_ylim(center[1] - span, center[1] + span)
        ax.set_zlim(center[2] - span, center[2] + span)

    ax.view_init(elev=elev, azim=azim)
    ax.set_xlabel("X (mm)", fontsize=9)
    ax.set_ylabel("Y (mm)", fontsize=9)
    ax.set_zlabel("Z (mm)", fontsize=9)
    ax.set_title(title, fontsize=12, fontweight="bold", pad=12)
    plt.tight_layout()
    fig.savefig(str(out_png), dpi=160)
    plt.close(fig)


def build_glb_and_previews(
    output_dir: Union[str, Path],
    placements_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Assemble exported per-part STLs into a multi-node GLB, manifest, and 3 preview PNGs."""
    out_dir = Path(output_dir)
    if placements_path is None:
        placements_path = out_dir / "assembly_placements.json"
    else:
        placements_path = Path(placements_path)

    placements_data: Dict[str, Any] = {}
    if placements_path.exists():
        placements_data = json.loads(placements_path.read_text(encoding="utf-8"))

    placements: Dict[str, List[float]] = placements_data.get("placements", {})
    parts_meta: List[Dict[str, Any]] = placements_data.get("parts", [])

    if not parts_meta:
        for stl_file in sorted(out_dir.glob("*.stl")):
            if stl_file.stem == "gearbox_assembly":
                continue
            parts_meta.append({"name": stl_file.stem, "stl": str(stl_file)})

    scene = trimesh.Scene()
    manifest_parts: List[Dict[str, Any]] = []
    iso_meshes: List[Tuple[trimesh.Trimesh, List[int], str]] = []
    exp_meshes: List[Tuple[trimesh.Trimesh, List[int], str]] = []
    sec_meshes: List[Tuple[trimesh.Trimesh, List[int], str]] = []

    for item in parts_meta:
        name = item["name"]
        stl_path = Path(item.get("stl", out_dir / f"{name}.stl"))
        if not stl_path.exists() or stl_path.stat().st_size == 0:
            continue

        loaded = trimesh.load_mesh(str(stl_path), force="mesh")
        if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
            continue

        category = _infer_category(name, item.get("category"))
        rgba = list(CATEGORY_COLORS_RGBA.get(category, [160, 160, 160, 255]))
        offset = placements.get(name, [0.0, 0.0, 0.0])
        explode_vec = _explode_vector_for(name, category)

        # Assign per-face/vertex color for GLB
        mesh_for_glb = loaded.copy()
        mesh_for_glb.visual.face_colors = np.tile(np.array(rgba, dtype=np.uint8), (len(mesh_for_glb.faces), 1))

        tf = np.eye(4, dtype=float)
        tf[:3, 3] = np.array(offset, dtype=float)
        scene.add_geometry(mesh_for_glb, node_name=name, geom_name=name, transform=tf)

        # World-space mesh for bounding box and rendering
        world_mesh = loaded.copy()
        world_mesh.apply_translation(offset)
        bounds = world_mesh.bounds
        bbox_min = [round(float(v), 3) for v in bounds[0]]
        bbox_max = [round(float(v), 3) for v in bounds[1]]
        center = [round(float(v), 3) for v in world_mesh.centroid]

        manifest_parts.append(
            {
                "name": name,
                "category": category,
                "stl": str(stl_path),
                "color_rgba": rgba,
                "placement": [float(v) for v in offset],
                "explode_vector": explode_vec,
                "bbox_min": bbox_min,
                "bbox_max": bbox_max,
                "center": center,
                "vertex_count": int(len(world_mesh.vertices)),
                "face_count": int(len(world_mesh.faces)),
            }
        )

        iso_meshes.append((world_mesh, rgba, name))

        exp_mesh = world_mesh.copy()
        exp_mesh.apply_translation(explode_vec)
        exp_meshes.append((exp_mesh, rgba, name))

        # Section view: omit housing_cover so internal shafts, gears, bearings are exposed
        if name != "housing_cover":
            sec_rgba = list(rgba)
            if name == "housing_base":
                sec_rgba[3] = 160
            sec_meshes.append((world_mesh, sec_rgba, name))

    glb_path = out_dir / "gearbox_assembly.glb"
    glb_bytes = scene.export(file_type="glb")
    glb_path.write_bytes(glb_bytes)

    manifest = {
        "offline_mode": True,
        "glb_path": str(glb_path),
        "glb_size_bytes": int(glb_path.stat().st_size),
        "node_count": len(manifest_parts),
        "center_distances": placements_data.get("center_distances", {}),
        "parts": manifest_parts,
    }
    manifest_path = out_dir / "assembly_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    iso_png = out_dir / "cad_isometric.png"
    exp_png = out_dir / "cad_exploded.png"
    sec_png = out_dir / "cad_section.png"

    _render_scene_png(iso_meshes, iso_png, "Two-Stage Gearbox Assembly (Isometric)", elev=25.0, azim=-55.0)
    _render_scene_png(exp_meshes, exp_png, "Two-Stage Gearbox Assembly (Exploded View)", elev=22.0, azim=-50.0)
    _render_scene_png(sec_meshes, sec_png, "Two-Stage Gearbox Assembly (Internal Section)", elev=20.0, azim=-60.0)

    return {
        "glb_path": str(glb_path),
        "manifest_path": str(manifest_path),
        "preview_images": {
            "isometric": str(iso_png),
            "exploded": str(exp_png),
            "section": str(sec_png),
        },
        "manifest": manifest,
    }
