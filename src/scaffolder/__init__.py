"""Ideas repository scaffolder and module extraction proposal package (Phase 6)."""

from src.scaffolder.extractor import find_extraction_candidates, propose_module_extraction
from src.scaffolder.ideas import parse_ideas_from_issues, parse_ideas_markdown
from src.scaffolder.models import (
    ExtractionCandidate,
    ExtractionProposalResult,
    ExtractionProposalSchema,
    IdeaSpec,
    ScaffoldResult,
)
from src.scaffolder.templates import render_template_files, scaffold_idea_repo

__all__ = [
    "ExtractionCandidate",
    "ExtractionProposalResult",
    "ExtractionProposalSchema",
    "IdeaSpec",
    "ScaffoldResult",
    "find_extraction_candidates",
    "parse_ideas_from_issues",
    "parse_ideas_markdown",
    "propose_module_extraction",
    "render_template_files",
    "scaffold_idea_repo",
]
