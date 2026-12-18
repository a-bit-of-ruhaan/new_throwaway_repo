"""Data models and exceptions for the Phase 2 Docker sandbox execution engine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.config import Settings

_MEM_LIMIT_PATTERN = re.compile(r"^\d+[kmgKMG]$")


class SandboxError(Exception):
    """Base exception for sandbox execution and image errors."""


class DockerUnavailableError(SandboxError):
    """Raised when the Docker daemon is unreachable or not running."""


@dataclass(frozen=True)
class SandboxResult:
    """Result captured from executing a single command in an isolated container."""

    command: list[str]
    image: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False
    truncated: bool = False

    @property
    def passed(self) -> bool:
        """Return True only when the command exited cleanly without timing out."""
        return self.exit_code == 0 and not self.timed_out


@dataclass(frozen=True)
class SandboxRunOptions:
    """Per-invocation resource, mount, and output guardrails."""

    timeout_seconds: int = 120
    mem_limit: str = "512m"
    cpus: float = 1.0
    pids_limit: int = 128
    max_output_bytes: int = 32_768
    read_only_workspace: bool = True
    env: dict[str, str] = field(default_factory=dict)
    workdir: str = "/workspace"
    run_id: str | None = None


class SandboxConfig(BaseModel):
    """Validated sandbox configuration derived from central `Settings`."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: int = Field(default=120, ge=5, le=600)
    mem_limit: str = "512m"
    cpus: float = Field(default=1.0, ge=0.25, le=4.0)
    pids_limit: int = Field(default=128, ge=16, le=512)
    max_output_bytes: int = Field(default=32_768, ge=1024, le=262_144)
    python_image: str = "python:3.12-slim"
    node_image: str = "node:22-slim"

    @field_validator("mem_limit")
    @classmethod
    def _validate_mem_limit(cls, value: str) -> str:
        if not _MEM_LIMIT_PATTERN.match(value):
            raise ValueError("mem_limit must match '^\\d+[kmgKMG]$'")
        return value

    @classmethod
    def from_settings(cls, settings: Settings) -> SandboxConfig:
        """Construct a `SandboxConfig` from global `Settings`."""
        return cls(
            timeout_seconds=settings.sandbox_timeout_seconds,
            mem_limit=settings.sandbox_mem_limit,
            cpus=settings.sandbox_cpus,
            pids_limit=settings.sandbox_pids_limit,
            max_output_bytes=settings.sandbox_max_output_bytes,
            python_image=settings.sandbox_python_image,
            node_image=settings.sandbox_node_image,
        )

    def to_run_options(
        self,
        *,
        read_only_workspace: bool = True,
        env: dict[str, str] | None = None,
        workdir: str = "/workspace",
        run_id: str | None = None,
    ) -> SandboxRunOptions:
        """Convert this config into `SandboxRunOptions` for container execution."""
        return SandboxRunOptions(
            timeout_seconds=self.timeout_seconds,
            mem_limit=self.mem_limit,
            cpus=self.cpus,
            pids_limit=self.pids_limit,
            max_output_bytes=self.max_output_bytes,
            read_only_workspace=read_only_workspace,
            env=dict(env) if env else {},
            workdir=workdir,
            run_id=run_id,
        )


@dataclass(frozen=True)
class ProjectProfile:
    """Detected repository ecosystem and safe verification command suite."""

    ecosystem: Literal["python", "node", "unknown"]
    default_image: str
    verification_commands: list[list[str]]
    detected_files: list[str]
