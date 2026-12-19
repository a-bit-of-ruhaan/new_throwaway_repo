"""Static repository stack and verification command detector (no code execution)."""

from __future__ import annotations

import json
from pathlib import Path

from src.logging_config import get_logger
from src.sandbox.models import ProjectProfile

_LOGGER = get_logger("sandbox.detector")

_PYTHON_MARKERS: tuple[str, ...] = (
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "pytest.ini",
)
_NODE_SCRIPTS_ORDER: tuple[str, ...] = ("test", "lint", "typecheck", "build")
_IGNORED_SCAN_DIRS: frozenset[str] = frozenset({".git", ".venv", "__pycache__", "node_modules"})
_NPM_PLACEHOLDER = 'echo "Error: no test specified" && exit 1'


def _has_python_tests(repo_path: Path, detected_files: list[str]) -> bool:
    if (repo_path / "tests").is_dir() or "pytest.ini" in detected_files:
        return True

    pyproject_path = repo_path / "pyproject.toml"
    if pyproject_path.is_file():
        try:
            content = pyproject_path.read_text(encoding="utf-8", errors="replace").lower()
            if "[tool.pytest" in content or "pytest" in content:
                return True
        except OSError:
            pass

    for candidate in repo_path.rglob("test_*.py"):
        if not any(part in _IGNORED_SCAN_DIRS for part in candidate.parts):
            return True
    return False


def _is_placeholder_npm_script(script_cmd: str) -> bool:
    normalized = " ".join(script_cmd.strip().split())
    return normalized == _NPM_PLACEHOLDER or "error: no test specified" in normalized.lower()


def _iter_manifest_subdirs(repo_path: Path) -> list[Path]:
    """Return sorted immediate child directories excluding hidden and ignored dirs."""
    children: list[Path] = []
    for entry in sorted(repo_path.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in _IGNORED_SCAN_DIRS:
            continue
        children.append(entry)
    return children


def _extract_node_scripts(package_json: Path, repo_path: Path) -> tuple[list[str], bool]:
    """Read valid script names from `package.json`; returns `(script_names, parsed_ok)`."""
    try:
        raw = package_json.read_text(encoding="utf-8")
        parsed = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _LOGGER.warning(
            "package_json_parse_failed",
            extra={"repo_path": str(repo_path), "error": str(exc)},
        )
        return [], False

    valid_scripts: list[str] = []
    if isinstance(parsed, dict):
        scripts = parsed.get("scripts")
        if isinstance(scripts, dict):
            for script_name in _NODE_SCRIPTS_ORDER:
                script_value = scripts.get(script_name)
                if (
                    isinstance(script_value, str)
                    and script_value.strip()
                    and not _is_placeholder_npm_script(script_value)
                ):
                    valid_scripts.append(script_name)
    return valid_scripts, True


def _detect_monorepo_profile(
    repo_path: Path,
    python_image: str,
    node_image: str,
) -> ProjectProfile | None:
    """Detect Python or Node manifests in immediate subdirectories (depth 1)."""
    subdirs = _iter_manifest_subdirs(repo_path)

    py_detected: list[str] = []
    py_commands: list[list[str]] = []
    for subdir in subdirs:
        py_files = [name for name in _PYTHON_MARKERS if (subdir / name).is_file()]
        if not py_files:
            continue
        rel_dir = subdir.name
        py_detected.extend(f"{rel_dir}/{name}" for name in py_files)
        if _has_python_tests(subdir, py_files):
            py_commands.append(["pytest", "-q", rel_dir])
        py_commands.append(["python", "-m", "compileall", "-q", rel_dir])

    if py_detected:
        return ProjectProfile(
            ecosystem="python",
            default_image=python_image,
            verification_commands=py_commands,
            detected_files=py_detected,
        )

    node_detected: list[str] = []
    node_commands: list[list[str]] = []
    for subdir in subdirs:
        package_json = subdir / "package.json"
        if not package_json.is_file():
            continue
        rel_dir = subdir.name
        rel_pkg = f"{rel_dir}/package.json"
        node_detected.append(rel_pkg)
        valid_scripts, parsed_ok = _extract_node_scripts(package_json, repo_path)
        if not parsed_ok:
            continue
        if (subdir / "node_modules").is_dir() and valid_scripts:
            for script_name in valid_scripts:
                node_commands.append(["npm", "--prefix", rel_dir, "run", script_name])
        else:
            node_commands.append(
                [
                    "node",
                    "-e",
                    f"JSON.parse(require('fs').readFileSync({json.dumps(rel_pkg)}, 'utf8'))",
                ]
            )

    if node_detected:
        return ProjectProfile(
            ecosystem="node",
            default_image=node_image,
            verification_commands=node_commands,
            detected_files=node_detected,
        )

    return None


def detect_project_profile(
    repo_path: Path,
    python_image: str = "python:3.12-slim",
    node_image: str = "node:22-slim",
) -> ProjectProfile:
    """Inspect `repo_path` safely on disk and infer ecosystem + verification commands."""
    if not repo_path.exists() or not repo_path.is_dir():
        raise ValueError(f"Repository path must be an existing directory: {repo_path}")

    python_files = [name for name in _PYTHON_MARKERS if (repo_path / name).is_file()]
    if python_files:
        commands: list[list[str]] = []
        if _has_python_tests(repo_path, python_files):
            commands.append(["pytest", "-q"])
        commands.append(["python", "-m", "compileall", "-q", "."])
        return ProjectProfile(
            ecosystem="python",
            default_image=python_image,
            verification_commands=commands,
            detected_files=python_files,
        )

    package_json = repo_path / "package.json"
    if package_json.is_file():
        valid_scripts, _parsed_ok = _extract_node_scripts(package_json, repo_path)
        commands = [["npm", "run", script_name] for script_name in valid_scripts]
        return ProjectProfile(
            ecosystem="node",
            default_image=node_image,
            verification_commands=commands,
            detected_files=["package.json"],
        )

    monorepo_profile = _detect_monorepo_profile(repo_path, python_image, node_image)
    if monorepo_profile is not None:
        return monorepo_profile

    return ProjectProfile(
        ecosystem="unknown",
        default_image="",
        verification_commands=[],
        detected_files=[],
    )
