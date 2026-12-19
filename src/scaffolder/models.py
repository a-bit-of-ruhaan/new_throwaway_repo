"""Data models for the Phase 6 ideas repo scaffolder and module extractor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class IdeaSpec:
    """Normalized specification parsed from an approved issue or `ideas.md` entry."""

    source_type: Literal["issue", "ideas_md"]
    source_id: str
    repo_name: str
    description: str
    stack: Literal["fastapi", "nextjs", "python-cli"]
    requirements: str


@dataclass(frozen=True)
class ScaffoldResult:
    """Result returned after scaffolding and optionally publishing a new repository."""

    idea_repo_name: str
    status: Literal[
        "repo_created",
        "dry_run_passed",
        "skipped",
        "failed_verification",
        "blocked_secret",
        "budget_exceeded",
        "disabled",
        "error",
    ]
    repo_url: str | None = None
    pr_url: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class ExtractionCandidate:
    """Standalone folder detected as a candidate for extraction into its own repo."""

    folder_path: str
    file_count: int
    total_lines: int
    reason: str


class ExtractionProposalSchema(BaseModel):
    """Structured LLM proposal evaluating a module extraction candidate."""

    should_propose: bool
    folder_path: str
    proposed_repo_name: str
    rationale: str
    public_interface: str
    migration_steps: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class ExtractionProposalResult:
    """Outcome of running module extraction analysis on a repository."""

    repo_full_name: str
    status: Literal[
        "proposal_opened",
        "already_proposed",
        "dry_run_proposal",
        "no_candidate",
    ]
    folder_path: str | None = None
    issue_url: str | None = None
    reason: str = ""
