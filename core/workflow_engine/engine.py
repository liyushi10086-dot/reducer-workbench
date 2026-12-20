"""Persistent, concurrent DAG workflow execution engine with failure gating and crash recovery."""
from __future__ import annotations

import concurrent.futures
import inspect
import json
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable

from backend.storage.database import DatabaseManager
from shared.schemas import TaskNode, TaskStatus, WorkflowGraph, WorkflowRunRecord


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class WorkflowEngine:
    """Executes WorkflowGraph DAGs with SQLite persistence, concurrency, retries, and approval gates."""

    def __init__(
        self,
        db: DatabaseManager,
        tool_handlers: dict[str, Callable[..., Any]] | None = None,
        max_workers: int = 4,
    ) -> None:
        self.db = db
        self.tool_handlers: dict[str, Callable[..., Any]] = dict(tool_handlers or {})
        self.max_workers = max(1, max_workers)
        self._db_lock = threading.Lock()

    # ---------------- Persistence Helpers ----------------
    def _log(self, run_id: str, task_id: str, level: str, message: str) -> None:
        with self._db_lock, self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO task_logs (run_id, task_id, level, message, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, task_id, level, message, _now()),
            )

    def _save_task_state(
        self,
        run_id: str,
        task: TaskNode,
        started_at: str | None = None,
        finished_at: str | None = None,
    ) -> None:
        with self._db_lock, self.db.connect() as conn:
            existing = conn.execute(
                "SELECT started_at, finished_at FROM tasks WHERE run_id = ? AND task_id = ?",
                (run_id, task.task_id),
            ).fetchone()
            s_at = started_at if started_at is not None else (existing["started_at"] if existing else None)
            f_at = finished_at if finished_at is not None else (existing["finished_at"] if existing else None)
            conn.execute(
                """
                UPDATE tasks
                SET status = ?,
                    retry_count = ?,
                    requires_approval = ?,
                    approved = ?,
                    task_json = ?,
                    output_json = ?,
                    error_message = ?,
                    started_at = ?,
                    finished_at = ?
                WHERE run_id = ? AND task_id = ?
                """,
                (
                    task.status.value,
                    task.retry_count,
                    1 if task.requires_approval else 0,
                    1 if task.approved else 0,
                    task.model_dump_json(),
                    json.dumps(task.output, ensure_ascii=False),
                    task.error_message,
                    s_at,
                    f_at,
                    run_id,
                    task.task_id,
                ),
            )

    def _update_run_status(self, run_id: str, status: str) -> None:
        with self._db_lock, self.db.connect() as conn:
            conn.execute(
                "UPDATE workflow_runs SET status = ?, updated_at = ? WHERE run_id = ?",
                (status, _now(), run_id),
            )

    def _load_tasks(self, run_id: str) -> dict[str, TaskNode]:
        with self._db_lock, self.db.connect() as conn:
            rows = conn.execute(
                "SELECT task_json, status, retry_count, requires_approval, approved, output_json, error_message FROM tasks WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        tasks: dict[str, TaskNode] = {}
        for r in rows:
            t = TaskNode.model_validate_json(r["task_json"])
            t.status = TaskStatus(r["status"])
            t.retry_count = int(r["retry_count"])
            t.requires_approval = bool(r["requires_approval"])
            t.approved = bool(r["approved"])
            t.output = json.loads(r["output_json"] or "{}")
            t.error_message = r["error_message"]
            tasks[t.task_id] = t
        return tasks

    def get_run(self, run_id: str) -> WorkflowRunRecord | None:
        with self._db_lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                return None
            log_rows = conn.execute(
                "SELECT log_id, task_id, level, message, created_at FROM task_logs WHERE run_id = ? ORDER BY log_id ASC",
                (run_id,),
            ).fetchall()
        tasks_map = self._load_tasks(run_id)
        graph = WorkflowGraph.model_validate_json(row["graph_json"])
        ordered_tasks = [tasks_map[t.task_id] for t in graph.tasks if t.task_id in tasks_map]
        return WorkflowRunRecord(
            run_id=row["run_id"],
            project_id=row["project_id"],
            graph_id=row["graph_id"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            tasks=ordered_tasks,
            logs=[dict(lr) for lr in log_rows],
        )

    # ---------------- Run Lifecycle ----------------
    def create_run(self, graph: WorkflowGraph) -> str:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._db_lock, self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (run_id, project_id, graph_id, status, graph_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, graph.project_id, graph.graph_id, "pending", graph.model_dump_json(), now, now),
            )
            for task in graph.tasks:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        run_id, task_id, task_name, stage, status, retry_count,
                        requires_approval, approved, task_json, output_json, error_message, started_at, finished_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        task.task_id,
                        task.task_name,
                        task.stage,
                        task.status.value,
                        task.retry_count,
                        1 if task.requires_approval else 0,
                        1 if task.approved else 0,
                        task.model_dump_json(),
                        json.dumps(task.output, ensure_ascii=False),
                        task.error_message,
                        None,
                        None,
                    ),
                )
        self._log(run_id, "__workflow__", "INFO", f"Created workflow run for graph {graph.graph_id}")
        return run_id

    def start_run(self, graph: WorkflowGraph) -> WorkflowRunRecord:
        run_id = self.create_run(graph)
        return self.resume_run(run_id)

    def _resolve_handler(self, task: TaskNode) -> Callable[..., Any] | None:
        if task.task_id in self.tool_handlers:
            return self.tool_handlers[task.task_id]
        for tool in task.required_tools:
            if tool in self.tool_handlers:
                return self.tool_handlers[tool]
        if task.stage in self.tool_handlers:
            return self.tool_handlers[task.stage]
        return None

    def _invoke_handler(self, handler: Callable[..., Any], task: TaskNode, upstream_outputs: dict[str, Any]) -> dict[str, Any]:
        sig = inspect.signature(handler)
        params = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if has_varargs or len(params) >= 2:
            res = handler(task, upstream_outputs)
        elif len(params) == 1:
            res = handler(task)
        else:
            res = handler()
        if isinstance(res, dict):
            return res
        if res is None:
            return {}
        return {"result": res}

    def _propagate_blocks(self, run_id: str, tasks: dict[str, TaskNode]) -> bool:
        """Mark downstream tasks BLOCKED if any upstream dependency is FAILED or BLOCKED."""
        changed = False
        while True:
            loop_changed = False
            for task in tasks.values():
                if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.SKIPPED):
                    continue
                failed_deps = [
                    dep
                    for dep in task.dependencies
                    if dep in tasks and tasks[dep].status in (TaskStatus.FAILED, TaskStatus.BLOCKED)
                ]
                if failed_deps:
                    task.status = TaskStatus.BLOCKED
                    task.error_message = f"Blocked by upstream failure: {', '.join(failed_deps)}"
                    self._save_task_state(run_id, task, finished_at=_now())
                    self._log(run_id, task.task_id, "WARN", task.error_message)
                    loop_changed = True
                    changed = True
            if not loop_changed:
                break
        return changed

    def resume_run(self, run_id: str) -> WorkflowRunRecord:
        """Resume a workflow run idempotently without re-running completed tasks."""
        tasks = self._load_tasks(run_id)
        if not tasks:
            raise ValueError(f"Workflow run '{run_id}' not found.")

        # Reset interrupted tasks back to pending so they can be re-executed
        for task in tasks.values():
            if task.status == TaskStatus.INTERRUPTED:
                task.status = TaskStatus.PENDING
                task.error_message = None
                self._save_task_state(run_id, task)
                self._log(run_id, task.task_id, "INFO", "Reset interrupted task to pending for resume")

        self._update_run_status(run_id, "running")

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)
        try:
            active: dict[concurrent.futures.Future[dict[str, Any]], tuple[TaskNode, float]] = {}

            while True:
                self._propagate_blocks(run_id, tasks)

                # Find ready tasks
                for task in tasks.values():
                    if task.status != TaskStatus.PENDING:
                        continue
                    if not all(tasks[d].status == TaskStatus.COMPLETED for d in task.dependencies):
                        continue

                    if task.requires_approval and not task.approved:
                        task.status = TaskStatus.WAITING_APPROVAL
                        self._save_task_state(run_id, task)
                        self._log(run_id, task.task_id, "INFO", "Task requires manual approval before execution")
                        continue

                    handler = self._resolve_handler(task)
                    if handler is None:
                        task.status = TaskStatus.FAILED
                        task.error_message = f"No tool handler registered for task '{task.task_id}'"
                        self._save_task_state(run_id, task, finished_at=_now())
                        self._log(run_id, task.task_id, "ERROR", task.error_message)
                        continue

                    upstream_outputs = {d: tasks[d].output for d in task.dependencies}
                    task.status = TaskStatus.RUNNING
                    task.error_message = None
                    self._save_task_state(run_id, task, started_at=_now(), finished_at="")
                    self._log(run_id, task.task_id, "INFO", f"Starting task '{task.task_id}'")
                    fut = executor.submit(self._invoke_handler, handler, task, upstream_outputs)
                    deadline = time.monotonic() + max(0.05, float(task.timeout_seconds))
                    active[fut] = (task, deadline)

                if not active:
                    break

                # Poll with short interval so per-task timeouts are enforced promptly
                done, _ = concurrent.futures.wait(
                    active.keys(),
                    timeout=0.05,
                    return_when=concurrent.futures.FIRST_COMPLETED,
                )
                now_mono = time.monotonic()

                for fut in done:
                    task, _ = active.pop(fut)
                    try:
                        output = fut.result()
                        task.output = output
                        task.status = TaskStatus.COMPLETED
                        task.error_message = None
                        self._save_task_state(run_id, task, finished_at=_now())
                        self._log(run_id, task.task_id, "INFO", f"Completed task '{task.task_id}'")
                    except Exception as exc:
                        self._handle_task_failure(run_id, task, str(exc))

                timed_out = [fut for fut, (_, deadline) in active.items() if now_mono >= deadline]
                for fut in timed_out:
                    task, _ = active.pop(fut)
                    fut.cancel()
                    self._handle_task_failure(
                        run_id, task, f"Task '{task.task_id}' timed out after {task.timeout_seconds}s"
                    )
        finally:
            executor.shutdown(wait=False)

        self._propagate_blocks(run_id, tasks)

        statuses = {t.status for t in tasks.values()}
        if TaskStatus.FAILED in statuses or TaskStatus.BLOCKED in statuses:
            final_status = "failed"
        elif TaskStatus.WAITING_APPROVAL in statuses:
            final_status = "waiting_approval"
        elif all(s in (TaskStatus.COMPLETED, TaskStatus.SKIPPED) for s in statuses):
            final_status = "completed"
        else:
            final_status = "failed"

        self._update_run_status(run_id, final_status)
        self._log(run_id, "__workflow__", "INFO", f"Workflow run finished with status '{final_status}'")
        run_rec = self.get_run(run_id)
        assert run_rec is not None
        return run_rec

    def _handle_task_failure(self, run_id: str, task: TaskNode, error_msg: str) -> None:
        if task.retry_count < task.max_retries:
            task.retry_count += 1
            task.status = TaskStatus.PENDING
            task.error_message = error_msg
            self._save_task_state(run_id, task)
            self._log(
                run_id,
                task.task_id,
                "WARN",
                f"Task failed ({error_msg}); retrying ({task.retry_count}/{task.max_retries})",
            )
        else:
            task.status = TaskStatus.FAILED
            task.error_message = error_msg
            self._save_task_state(run_id, task, finished_at=_now())
            self._log(run_id, task.task_id, "ERROR", f"Task failed permanently: {error_msg}")

    # ---------------- Manual Controls & Recovery ----------------
    def approve_task(self, run_id: str, task_id: str) -> TaskNode:
        tasks = self._load_tasks(run_id)
        if task_id not in tasks:
            raise ValueError(f"Task '{task_id}' not found in run '{run_id}'.")
        task = tasks[task_id]
        task.approved = True
        if task.status == TaskStatus.WAITING_APPROVAL:
            if self._resolve_handler(task) is not None:
                task.status = TaskStatus.PENDING
            else:
                task.status = TaskStatus.COMPLETED
                self._save_task_state(run_id, task, finished_at=_now())
                self._log(run_id, task_id, "INFO", "Task approved and completed (no handler)")
                return task
        self._save_task_state(run_id, task)
        self._log(run_id, task_id, "INFO", "Task manually approved")
        return task

    def retry_task(self, run_id: str, task_id: str) -> TaskNode:
        tasks = self._load_tasks(run_id)
        if task_id not in tasks:
            raise ValueError(f"Task '{task_id}' not found in run '{run_id}'.")
        task = tasks[task_id]
        task.status = TaskStatus.PENDING
        task.error_message = None
        self._save_task_state(run_id, task, finished_at="")
        self._log(run_id, task_id, "INFO", "Task manually queued for retry")

        # Unblock downstream tasks whose dependencies are no longer failed/blocked
        while True:
            unblocked = False
            for t in tasks.values():
                if t.status == TaskStatus.BLOCKED:
                    still_bad = any(
                        d in tasks and tasks[d].status in (TaskStatus.FAILED, TaskStatus.BLOCKED)
                        for d in t.dependencies
                    )
                    if not still_bad:
                        t.status = TaskStatus.PENDING
                        t.error_message = None
                        self._save_task_state(run_id, t, finished_at="")
                        self._log(run_id, t.task_id, "INFO", "Unblocked after upstream retry")
                        unblocked = True
            if not unblocked:
                break

        self._update_run_status(run_id, "pending")
        return task

    def recover_interrupted_runs(self) -> list[str]:
        """On startup, mark any stale RUNNING/QUEUED tasks as INTERRUPTED."""
        affected_runs: list[str] = []
        with self._db_lock, self.db.connect() as conn:
            stale_rows = conn.execute(
                "SELECT run_id, task_id, task_json FROM tasks WHERE status IN (?, ?)",
                (TaskStatus.RUNNING.value, TaskStatus.QUEUED.value),
            ).fetchall()
            for r in stale_rows:
                run_id = r["run_id"]
                task = TaskNode.model_validate_json(r["task_json"])
                task.status = TaskStatus.INTERRUPTED
                task.error_message = "Interrupted by process restart"
                conn.execute(
                    """
                    UPDATE tasks SET status = ?, task_json = ?, error_message = ?
                    WHERE run_id = ? AND task_id = ?
                    """,
                    (
                        TaskStatus.INTERRUPTED.value,
                        task.model_dump_json(),
                        task.error_message,
                        run_id,
                        task.task_id,
                    ),
                )
                conn.execute(
                    "INSERT INTO task_logs (run_id, task_id, level, message, created_at) VALUES (?, ?, ?, ?, ?)",
                    (run_id, task.task_id, "WARN", "Marked interrupted on startup recovery", _now()),
                )
                if run_id not in affected_runs:
                    affected_runs.append(run_id)

            for run_id in affected_runs:
                conn.execute(
                    "UPDATE workflow_runs SET status = ?, updated_at = ? WHERE run_id = ?",
                    ("interrupted", _now(), run_id),
                )
        return affected_runs
