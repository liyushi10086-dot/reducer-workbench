"""SQLite persistent storage manager for AutoLab Studio."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from shared.schemas import (
    ArtifactRecord,
    DocumentRecord,
    ProjectCreate,
    ProjectRecord,
    ProjectStatus,
)


def resolve_data_root() -> Path:
    """Resolve persistent workspace root across dev and PyInstaller frozen modes."""
    env_home = os.environ.get("AUTOLAB_HOME")
    if env_home:
        return Path(env_home).resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # If running from dist\AutoLabStudio\AutoLabStudio.exe inside repo, reuse repo user_data
        repo_candidate = exe_dir.parent.parent
        if (repo_candidate / "user_data" / "autolab.db").exists():
            return repo_candidate
        return exe_dir
    return Path(__file__).resolve().parent.parent.parent


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class DatabaseManager:
    """Thread-safe WAL SQLite persistence layer."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        root = resolve_data_root()
        self.db_path = Path(db_path) if db_path else root / "user_data" / "autolab.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    discipline TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    reference_standard TEXT NOT NULL,
                    cad_backend TEXT NOT NULL DEFAULT 'ug_nx_codex',
                    status TEXT NOT NULL DEFAULT 'created',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    uploaded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
                    graph_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    graph_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
                    task_id TEXT NOT NULL,
                    task_name TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    requires_approval INTEGER NOT NULL DEFAULT 0,
                    approved INTEGER NOT NULL DEFAULT 0,
                    task_json TEXT NOT NULL,
                    output_json TEXT NOT NULL DEFAULT '{}',
                    error_message TEXT,
                    started_at TEXT,
                    finished_at TEXT,
                    PRIMARY KEY (run_id, task_id)
                );

                CREATE TABLE IF NOT EXISTS task_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
                    task_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS engineering_data (
                    project_id TEXT PRIMARY KEY REFERENCES projects(project_id) ON DELETE CASCADE,
                    version INTEGER NOT NULL DEFAULT 1,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS validation_reports (
                    report_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
                    overall_passed INTEGER NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_messages (
                    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    # ---------------- Projects ----------------
    def create_project(self, payload: ProjectCreate, project_id: str | None = None) -> ProjectRecord:
        pid = project_id or f"proj_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (project_id, name, discipline, description, reference_standard, cad_backend, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    payload.name,
                    payload.discipline,
                    payload.description,
                    payload.reference_standard,
                    payload.cad_backend,
                    ProjectStatus.CREATED.value,
                    now,
                    now,
                ),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def get_project(self, project_id: str) -> ProjectRecord | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
            if not row:
                return None
            return ProjectRecord(**dict(row))

    def list_projects(self) -> list[ProjectRecord]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            return [ProjectRecord(**dict(r)) for r in rows]

    def update_project_status(self, project_id: str, status: ProjectStatus | str) -> None:
        st = status.value if isinstance(status, ProjectStatus) else status
        with self.connect() as conn:
            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE project_id = ?",
                (st, _now(), project_id),
            )

    def delete_project(self, project_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))
            return cur.rowcount > 0

    # ---------------- Documents ----------------
    def add_document(self, doc: DocumentRecord) -> DocumentRecord:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (doc_id, project_id, filename, file_type, file_size, sha256, stored_path, uploaded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc.doc_id,
                    doc.project_id,
                    doc.filename,
                    doc.file_type,
                    doc.file_size,
                    doc.sha256,
                    doc.stored_path,
                    doc.uploaded_at,
                ),
            )
            conn.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (_now(), doc.project_id))
        return doc

    def list_documents(self, project_id: str) -> list[DocumentRecord]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE project_id = ? ORDER BY uploaded_at ASC", (project_id,)
            ).fetchall()
            return [DocumentRecord(**dict(r)) for r in rows]

    # ---------------- Artifacts ----------------
    def next_artifact_version(self, project_id: str, category: str, filename: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(version) AS max_v FROM artifacts WHERE project_id = ? AND category = ? AND filename = ?",
                (project_id, category, filename),
            ).fetchone()
            return int(row["max_v"] or 0) + 1

    def add_artifact(self, art: ArtifactRecord) -> ArtifactRecord:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (artifact_id, project_id, category, filename, version, sha256, file_path, mime_type, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    art.artifact_id,
                    art.project_id,
                    art.category,
                    art.filename,
                    art.version,
                    art.sha256,
                    art.file_path,
                    art.mime_type,
                    json.dumps(art.metadata, ensure_ascii=False),
                    art.created_at,
                ),
            )
            conn.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (_now(), art.project_id))
        return art

    def list_artifacts(self, project_id: str, category: str | None = None) -> list[ArtifactRecord]:
        with self.connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM artifacts WHERE project_id = ? AND category = ? ORDER BY created_at DESC, version DESC",
                    (project_id, category),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM artifacts WHERE project_id = ? ORDER BY created_at DESC, version DESC",
                    (project_id,),
                ).fetchall()
            result: list[ArtifactRecord] = []
            for r in rows:
                d = dict(r)
                meta = json.loads(d.pop("metadata_json") or "{}")
                result.append(ArtifactRecord(**d, metadata=meta))
            return result

    def get_artifact(self, artifact_id: str) -> ArtifactRecord | None:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            meta = json.loads(d.pop("metadata_json") or "{}")
            return ArtifactRecord(**d, metadata=meta)

    def get_latest_artifact(self, project_id: str, category: str, filename: str | None = None) -> ArtifactRecord | None:
        with self.connect() as conn:
            if filename:
                r = conn.execute(
                    "SELECT * FROM artifacts WHERE project_id = ? AND category = ? AND filename = ? ORDER BY version DESC LIMIT 1",
                    (project_id, category, filename),
                ).fetchone()
            else:
                r = conn.execute(
                    "SELECT * FROM artifacts WHERE project_id = ? AND category = ? ORDER BY created_at DESC, version DESC LIMIT 1",
                    (project_id, category),
                ).fetchone()
            if not r:
                return None
            d = dict(r)
            meta = json.loads(d.pop("metadata_json") or "{}")
            return ArtifactRecord(**d, metadata=meta)

    # ---------------- Engineering Data ----------------
    def save_engineering_data(self, project_id: str, data: dict[str, Any]) -> int:
        now = _now()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT version FROM engineering_data WHERE project_id = ?", (project_id,)
            ).fetchone()
            next_v = (int(row["version"]) + 1) if row else 1
            data["version"] = next_v
            data["updated_at"] = now
            payload = json.dumps(data, ensure_ascii=False)
            if row:
                conn.execute(
                    "UPDATE engineering_data SET version = ?, data_json = ?, updated_at = ? WHERE project_id = ?",
                    (next_v, payload, now, project_id),
                )
            else:
                conn.execute(
                    "INSERT INTO engineering_data (project_id, version, data_json, updated_at) VALUES (?, ?, ?, ?)",
                    (project_id, next_v, payload, now),
                )
            return next_v

    def get_engineering_data(self, project_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM engineering_data WHERE project_id = ?", (project_id,)
            ).fetchone()
            return json.loads(row["data_json"]) if row else None

    # ---------------- Validation ----------------
    def save_validation_report(self, project_id: str, report_id: str, overall_passed: bool, report_dict: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO validation_reports (report_id, project_id, overall_passed, report_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (report_id, project_id, 1 if overall_passed else 0, json.dumps(report_dict, ensure_ascii=False), _now()),
            )

    def get_latest_validation_report(self, project_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM validation_reports WHERE project_id = ? ORDER BY created_at DESC LIMIT 1",
                (project_id,),
            ).fetchone()
            return json.loads(row["report_json"]) if row else None

    # ---------------- Agent Messages ----------------
    def add_agent_message(self, project_id: str, role: str, content: str, tool_calls: list[dict[str, Any]] | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO agent_messages (project_id, role, content, tool_calls_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (project_id, role, content, json.dumps(tool_calls or [], ensure_ascii=False), _now()),
            )

    def list_agent_messages(self, project_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT msg_id, project_id, role, content, tool_calls_json, created_at FROM agent_messages WHERE project_id = ? ORDER BY msg_id ASC",
                (project_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["tool_calls"] = json.loads(d.pop("tool_calls_json") or "[]")
                out.append(d)
            return out

    # ---------------- Settings ----------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.connect() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            return json.loads(row["value_json"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), _now()),
            )

    def get_all_settings(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            return {r["key"]: json.loads(r["value_json"]) for r in rows}
