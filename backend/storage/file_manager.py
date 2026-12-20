"""Immutable user-file storage and versioned artifact manager."""
from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
import stat
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.storage.database import DatabaseManager, resolve_data_root
from shared.schemas import ArtifactRecord, DocumentRecord


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class FileManager:
    """Manages read-only original uploads and versioned generated outputs."""

    def __init__(self, db: DatabaseManager, base_dir: Path | str | None = None) -> None:
        root = resolve_data_root()
        self.root = Path(base_dir) if base_dir else root
        self.user_data_dir = self.root / "user_data"
        self.generated_dir = self.root / "generated"
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        self.db = db

    def save_original_document(self, project_id: str, filename: str, content: bytes) -> DocumentRecord:
        safe_name = Path(filename).name
        originals_dir = self.user_data_dir / project_id / "originals"
        originals_dir.mkdir(parents=True, exist_ok=True)

        doc_id = f"doc_{uuid.uuid4().hex[:10]}"
        target = originals_dir / f"{doc_id}_{safe_name}"
        target.write_bytes(content)
        # Mark read-only to protect original user materials
        os.chmod(target, stat.S_IREAD)

        rec = DocumentRecord(
            doc_id=doc_id,
            project_id=project_id,
            filename=safe_name,
            file_type=Path(safe_name).suffix.lower().lstrip("."),
            file_size=len(content),
            sha256=sha256_file(target),
            stored_path=str(target),
            uploaded_at=datetime.now().isoformat(timespec="seconds"),
        )
        return self.db.add_document(rec)

    def save_generated_bytes(
        self,
        project_id: str,
        category: str,
        filename: str,
        content: bytes,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRecord:
        safe_name = Path(filename).name
        version = self.db.next_artifact_version(project_id, category, safe_name)
        cat_dir = self.generated_dir / project_id / category / f"v{version}"
        cat_dir.mkdir(parents=True, exist_ok=True)
        target = cat_dir / safe_name
        target.write_bytes(content)
        return self._register_artifact(project_id, category, safe_name, version, target, metadata)

    def register_existing_file(
        self,
        project_id: str,
        category: str,
        source_path: Path | str,
        filename: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRecord:
        src = Path(source_path)
        safe_name = Path(filename).name if filename else src.name
        version = self.db.next_artifact_version(project_id, category, safe_name)
        cat_dir = self.generated_dir / project_id / category / f"v{version}"
        cat_dir.mkdir(parents=True, exist_ok=True)
        target = cat_dir / safe_name
        if src.resolve() != target.resolve():
            shutil.copy2(src, target)
        return self._register_artifact(project_id, category, safe_name, version, target, metadata)

    def get_versioned_work_dir(self, project_id: str, category: str) -> Path:
        work_dir = self.generated_dir / project_id / category / "_work"
        work_dir.mkdir(parents=True, exist_ok=True)
        return work_dir

    def _register_artifact(
        self,
        project_id: str,
        category: str,
        filename: str,
        version: int,
        target: Path,
        metadata: dict[str, Any] | None,
    ) -> ArtifactRecord:
        mime, _ = mimetypes.guess_type(str(target))
        rec = ArtifactRecord(
            artifact_id=f"art_{uuid.uuid4().hex[:10]}",
            project_id=project_id,
            category=category,
            filename=filename,
            version=version,
            sha256=sha256_file(target),
            file_path=str(target),
            mime_type=mime or "application/octet-stream",
            metadata=metadata or {},
            created_at=datetime.now().isoformat(timespec="seconds"),
        )
        return self.db.add_artifact(rec)
