"""Deterministic starter blueprints and gated repository scaffolder."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from src.agent.file_ops import apply_file_edits
from src.agent.nodes import AgentDependencies
from src.agent.schemas import CodeChangeSet
from src.github_tools.models import BudgetExceededError, GitHubToolError
from src.guards.secret_scanner import has_secrets, scan_files
from src.logging_config import get_logger
from src.sandbox.models import SandboxConfig
from src.scaffolder.models import IdeaSpec, ScaffoldResult

_LOGGER = get_logger("scaffolder.templates")


def render_template_files(idea: IdeaSpec) -> dict[str, str]:
    """Render safe starter files for `fastapi`, `nextjs`, or `python-cli`."""
    common_gitignore = "\n".join(
        [
            ".env",
            ".venv/",
            "__pycache__/",
            "*.pyc",
            "node_modules/",
            ".next/",
            ".pytest_cache/",
            "",
        ]
    )
    readme = (
        f"# {idea.repo_name}\n\n"
        f"{idea.description}\n\n"
        f"Stack: `{idea.stack}`\n"
    )

    if idea.stack == "fastapi":
        return {
            "README.md": readme,
            ".gitignore": common_gitignore,
            "pyproject.toml": (
                "[project]\n"
                f'name = "{idea.repo_name}"\n'
                'version = "0.1.0"\n'
                'requires-python = ">=3.11"\n'
                'dependencies = ["fastapi>=0.115", "uvicorn>=0.30"]\n'
            ),
            "Dockerfile": (
                "FROM python:3.12-slim\n"
                "WORKDIR /app\n"
                "COPY . .\n"
                'CMD ["python", "-m", "app.main"]\n'
            ),
            "app/__init__.py": '"""FastAPI application package."""\n',
            "app/main.py": (
                "from __future__ import annotations\n\n"
                "def health() -> dict[str, str]:\n"
                '    return {"status": "ok"}\n'
            ),
            "tests/test_health.py": (
                "from app.main import health\n\n"
                "def test_health() -> None:\n"
                '    assert health() == {"status": "ok"}\n'
            ),
        }

    if idea.stack == "nextjs":
        pkg_json = json.dumps(
            {
                "name": idea.repo_name,
                "version": "0.1.0",
                "private": True,
                "scripts": {
                    "dev": "next dev",
                    "build": "next build",
                    "start": "next start",
                },
                "dependencies": {
                    "next": "15.0.0",
                    "react": "19.0.0",
                    "react-dom": "19.0.0",
                },
            },
            indent=2,
        )
        return {
            "README.md": readme,
            ".gitignore": common_gitignore,
            "package.json": pkg_json + "\n",
            "Dockerfile": (
                "FROM node:22-slim\n"
                "WORKDIR /app\n"
                "COPY package.json ./\n"
                "COPY . .\n"
                'CMD ["npm", "run", "start"]\n'
            ),
            "app/page.tsx": (
                "export default function HomePage() {\n"
                f"  return <main><h1>{idea.repo_name}</h1></main>;\n"
                "}\n"
            ),
        }

    # python-cli default
    return {
        "README.md": readme,
        ".gitignore": common_gitignore,
        "pyproject.toml": (
            "[project]\n"
            f'name = "{idea.repo_name}"\n'
            'version = "0.1.0"\n'
            'requires-python = ">=3.11"\n'
            "dependencies = []\n"
        ),
        "Dockerfile": (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            'CMD ["python", "-m", "src.cli"]\n'
        ),
        "src/__init__.py": '"""CLI package."""\n',
        "src/cli.py": (
            "from __future__ import annotations\n\n"
            "def run_cli() -> str:\n"
            f'    return "{idea.repo_name} ready"\n'
        ),
        "tests/test_cli.py": (
            "from src.cli import run_cli\n\n"
            "def test_run_cli() -> None:\n"
            f'    assert run_cli() == "{idea.repo_name} ready"\n'
        ),
    }


def _verification_for_stack(
    idea: IdeaSpec,
    deps: AgentDependencies,
) -> tuple[str, list[list[str]]]:
    if idea.stack == "nextjs":
        return (
            deps.settings.sandbox_node_image,
            [
                [
                    "node",
                    "-e",
                    "JSON.parse(require('fs').readFileSync('package.json','utf8'))",
                ]
            ],
        )
    return (
        deps.settings.sandbox_python_image,
        [["pytest", "-q"], ["python", "-m", "compileall", "-q", "."]],
    )


def scaffold_idea_repo(
    idea: IdeaSpec,
    deps: AgentDependencies,
    ideas_repo: str,
    dry_run: bool = False,
) -> ScaffoldResult:
    """Render, verify in sandbox, secret-scan, and optionally publish a new repository."""
    if not dry_run and not deps.settings.allow_repo_creation:
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="disabled",
            reason="Repository creation is disabled (allow_repo_creation=False).",
        )

    if not dry_run and not deps.budget_guard.can_create_repo():
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="budget_exceeded",
            reason="Daily repository creation budget exceeded.",
        )

    target_dir = (
        deps.settings.workspace_dir / "_scaffolds" / idea.repo_name
    ).resolve()
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    template_files = render_template_files(idea)
    for rel_path, content in template_files.items():
        dest = target_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")

    # Optional Gemini tailoring when detailed requirements exist
    if idea.requirements.strip():
        try:
            sys_prompt = (
                "Tailor README.md and starter module code concisely to the requirements. "
                "Never include secrets, tokens, or edits to .git/ or .github/workflows/."
            )
            usr_prompt = (
                f"Repo: {idea.repo_name}\nStack: {idea.stack}\n"
                f"Description: {idea.description}\nRequirements:\n{idea.requirements}"
            )
            parsed, _tokens = deps.llm_client.invoke_structured(
                sys_prompt,
                usr_prompt,
                CodeChangeSet,
            )
            if isinstance(parsed, CodeChangeSet):
                apply_file_edits(target_dir, parsed.edits)
        except BudgetExceededError as exc:
            return ScaffoldResult(
                idea_repo_name=idea.repo_name,
                status="budget_exceeded",
                reason=str(exc),
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "scaffold_llm_tailor_skipped",
                extra={"repo": idea.repo_name, "error": str(exc)},
            )

    all_files = sorted(
        p.relative_to(target_dir).as_posix()
        for p in target_dir.rglob("*")
        if p.is_file()
    )
    findings = scan_files(target_dir, all_files)
    if has_secrets(findings):
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="blocked_secret",
            reason=f"Secret scanner flagged {len(findings)} finding(s) in scaffold.",
        )

    image, commands = _verification_for_stack(idea, deps)
    options = SandboxConfig.from_settings(deps.settings).to_run_options(
        read_only_workspace=True
    )
    sandbox_results = deps.sandbox_runner.run_verification_suite(
        workspace_path=target_dir,
        image=image,
        commands=commands,
        options=options,
    )
    if not sandbox_results or not all(res.passed for res in sandbox_results):
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="failed_verification",
            reason="Scaffold failed sandbox verification.",
        )

    if dry_run:
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="dry_run_passed",
            reason=f"Dry-run scaffold verified ({idea.stack}).",
        )

    try:
        meta = deps.github_client.create_repository(
            name=idea.repo_name,
            description=idea.description[:200],
            private=deps.settings.new_repos_private_by_default,
            allow_repo_creation=deps.settings.allow_repo_creation,
        )
        remote_url = f"https://github.com/{meta.full_name}.git"
        push_res = deps.git_ops.init_and_push_new_repo(
            repo_full_name=meta.full_name,
            local_dir=target_dir,
            remote_url=remote_url,
            commit_message=f"chore: initial {idea.stack} scaffold",
            sandbox_results=sandbox_results,
            push=True,
            base_branch=meta.default_branch,
        )
        pr_res = deps.github_client.open_scaffold_pull_request(
            repo_full_name=meta.full_name,
            title=f"chore: initial {idea.stack} scaffold",
            body=f"Initial sandbox-verified `{idea.stack}` scaffold for `{meta.full_name}`.",
            head_branch=push_res.branch_name,
            base_branch=meta.default_branch,
            sandbox_results=sandbox_results,
        )
        if idea.source_type == "issue" and idea.source_id.isdigit():
            issue_num = int(idea.source_id)
            deps.github_client.add_issue_labels(ideas_repo, issue_num, ["scaffolded"])
            deps.github_client.comment_on_issue(
                ideas_repo,
                issue_num,
                f"Scaffolded new `{idea.stack}` repository `{meta.full_name}` ({meta.html_url}) "
                f"with Draft PR #{pr_res.number}: {pr_res.url}",
            )
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="repo_created",
            repo_url=meta.html_url,
            pr_url=pr_res.url,
            reason=f"Created {meta.full_name} and opened Draft PR #{pr_res.number} from {push_res.branch_name}",
        )
    except BudgetExceededError as exc:
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="budget_exceeded",
            reason=str(exc),
        )
    except GitHubToolError as exc:
        err_text = str(exc)
        is_disabled = (
            not deps.settings.allow_repo_creation
            or "disabled" in err_text.lower()
        )
        return ScaffoldResult(
            idea_repo_name=idea.repo_name,
            status="disabled" if is_disabled else "error",
            reason=err_text,
        )
