"""Workflow DAG, task node, and execution run schemas."""
from __future__ import annotations

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    INTERRUPTED = "interrupted"
    SKIPPED = "skipped"


class TaskNode(BaseModel):
    task_id: str
    task_name: str
    description: str
    stage: str = "execute_plugins"
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    validation_rules: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    retry_count: int = 0
    max_retries: int = 1
    timeout_seconds: int = 300
    requires_approval: bool = False
    approved: bool = False
    version: int = 1
    error_message: str | None = None


class WorkflowGraph(BaseModel):
    project_id: str
    graph_id: str
    version: int = 1
    created_at: str
    tasks: list[TaskNode] = Field(default_factory=list)


class WorkflowRunRecord(BaseModel):
    run_id: str
    project_id: str
    graph_id: str
    status: str  # pending | running | waiting_approval | completed | failed | interrupted
    created_at: str
    updated_at: str
    tasks: list[TaskNode] = Field(default_factory=list)
    logs: list[dict[str, Any]] = Field(default_factory=list)
