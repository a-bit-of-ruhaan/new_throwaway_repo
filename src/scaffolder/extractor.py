"""Standalone reusable module detector and GitHub extraction proposal builder."""

from __future__ import annotations

from pathlib import Path

from src.agent.nodes import AgentDependencies
from src.github_tools.models import BudgetExceededError
from src.scaffolder.models import (
    ExtractionCandidate,
    ExtractionProposalResult,
    ExtractionProposalSchema,
)

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        "tests",
        "test",
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "docs",
        "data",
        "workspace",
        ".workspaces",
        "__pycache__",
        "dist",
        "build",
        "docker",
    }
)
_REUSABLE_NAMES: frozenset[str] = frozenset(
    {
        "utils",
        "common",
        "shared",
        "sdk",
        "client",
        "api_client",
        "components",
        "ui",
        "lib",
        "core",
    }
)
_CODE_EXTENSIONS: frozenset[str] = frozenset(
    {".py", ".ts", ".tsx", ".js", ".jsx"}
)


def _gather_candidate_dirs(repo_path: Path) -> list[Path]:
    dirs: list[Path] = []
    for child in sorted(repo_path.iterdir()):
        if not child.is_dir() or child.name in _SKIP_DIRS or child.name.startswith("."):
            continue
        if child.name == "src":
            for sub in sorted(child.iterdir()):
                if sub.is_dir() and sub.name not in _SKIP_DIRS and not sub.name.startswith("."):
                    dirs.append(sub)
        else:
            dirs.append(child)
    return dirs


def find_extraction_candidates(
    repo_path: Path,
    min_files: int = 3,
    min_lines: int = 120,
) -> list[ExtractionCandidate]:
    """Detect standalone reusable subfolders meeting file/line thresholds."""
    if not repo_path.is_dir():
        return []

    scored: list[tuple[tuple[int, int, int], ExtractionCandidate]] = []
    for folder in _gather_candidate_dirs(repo_path):
        code_files = [
            p
            for p in folder.rglob("*")
            if p.is_file()
            and "__pycache__" not in p.parts
            and p.suffix.lower() in _CODE_EXTENSIONS
        ]
        file_count = len(code_files)
        if file_count < min_files:
            continue

        total_lines = 0
        for code_file in code_files:
            try:
                total_lines += len(code_file.read_text(encoding="utf-8", errors="replace").splitlines())
            except OSError:
                continue
        if total_lines < min_lines:
            continue

        has_entry = any(
            (folder / entry).is_file()
            for entry in ("__init__.py", "index.ts", "index.tsx", "index.js")
        )
        reusable_match = 1 if folder.name.lower() in _REUSABLE_NAMES else 0
        if not (reusable_match or has_entry):
            continue

        rel_path = folder.relative_to(repo_path).as_posix()
        reasons: list[str] = []
        if reusable_match:
            reasons.append("reusable module name")
        if has_entry:
            reasons.append("standalone package entrypoint")
        reasons.append(f"{file_count} files / {total_lines} lines")

        candidate = ExtractionCandidate(
            folder_path=rel_path,
            file_count=file_count,
            total_lines=total_lines,
            reason=", ".join(reasons),
        )
        scored.append(((reusable_match, total_lines, file_count), candidate))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored]


def propose_module_extraction(
    repo_full_name: str,
    repo_path: Path,
    deps: AgentDependencies,
    dry_run: bool = False,
) -> ExtractionProposalResult:
    """Evaluate extraction candidates and open a deduplicated proposal issue."""
    candidates = find_extraction_candidates(repo_path)
    if not candidates:
        return ExtractionProposalResult(
            repo_full_name=repo_full_name,
            status="no_candidate",
            reason="No standalone reusable module candidates met extraction criteria.",
        )

    cand_summary = "\n".join(
        f"- `{c.folder_path}` ({c.file_count} files, {c.total_lines} lines): {c.reason}"
        for c in candidates[:5]
    )
    sys_prompt = (
        "Review candidate folders and decide whether extracting one into a standalone "
        "library repository provides clear reuse value. Set should_propose=false if not warranted."
    )
    usr_prompt = f"Repository: {repo_full_name}\nCandidates:\n{cand_summary}"

    try:
        proposal, _tokens = deps.llm_client.invoke_structured(
            sys_prompt,
            usr_prompt,
            ExtractionProposalSchema,
        )
    except BudgetExceededError as exc:
        return ExtractionProposalResult(
            repo_full_name=repo_full_name,
            status="no_candidate",
            reason=str(exc),
        )

    if not proposal.should_propose:
        return ExtractionProposalResult(
            repo_full_name=repo_full_name,
            status="no_candidate",
            reason=proposal.rationale or "LLM declined extraction proposal.",
        )

    if dry_run:
        return ExtractionProposalResult(
            repo_full_name=repo_full_name,
            status="dry_run_proposal",
            folder_path=proposal.folder_path,
            reason=proposal.rationale,
        )

    title = (
        f"[Extraction Proposal] Extract `{proposal.folder_path}` "
        f"into `{proposal.proposed_repo_name}`"
    )
    steps_md = "\n".join(f"- {step}" for step in proposal.migration_steps) or "- Review interface"
    body = (
        f"### Rationale\n{proposal.rationale}\n\n"
        f"### Proposed Public Interface\n{proposal.public_interface}\n\n"
        f"### Migration Steps\n{steps_md}\n"
    )
    _num, url, created = deps.github_client.open_proposal_issue(
        repo_full_name=repo_full_name,
        title=title,
        body=body,
        label="extraction-proposal",
    )
    return ExtractionProposalResult(
        repo_full_name=repo_full_name,
        status="proposal_opened" if created else "already_proposed",
        folder_path=proposal.folder_path,
        issue_url=url,
        reason=proposal.rationale,
    )
