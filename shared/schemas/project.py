"""Project, document, and artifact Pydantic schemas."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class ProjectStatus(str, Enum):
    CREATED = "created"
    ANALYZED = "analyzed"
    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_INPUT = "needs_input"


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    discipline: str = Field(default="gearbox", description="Primary plugin/discipline")
    description: str = ""
    reference_standard: str = "GB/T 3480-1997 / 濮良贵《机械设计》第10版"
    cad_backend: str = "ug_nx_codex"


class ProjectRecord(BaseModel):
    project_id: str
    name: str
    discipline: str
    description: str = ""
    reference_standard: str
    cad_backend: str = "ug_nx_codex"
    status: ProjectStatus = ProjectStatus.CREATED
    created_at: str
    updated_at: str


class DocumentRecord(BaseModel):
    doc_id: str
    project_id: str
    filename: str
    file_type: str
    file_size: int
    sha256: str
    stored_path: str
    uploaded_at: str


class ArtifactRecord(BaseModel):
    artifact_id: str
    project_id: str
    category: str
    filename: str
    version: int
    sha256: str
    file_path: str
    mime_type: str = "application/octet-stream"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str
