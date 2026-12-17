"""Unit tests for static repository stack and verification detector."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.sandbox import detect_project_profile


def test_detect_python_repo_with_pyproject_and_tests(tmp_path: Path) -> None:
    """Detect Python repo with pyproject.toml and tests/ directory."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("def test_ok(): assert True\n", encoding="utf-8")

    profile = detect_project_profile(tmp_path)

    assert profile.ecosystem == "python"
    assert profile.default_image == "python:3.12-slim"
    assert "pyproject.toml" in profile.detected_files
    assert profile.verification_commands[0] == ["pytest", "-q"]
    assert ["python", "-m", "compileall", "-q", "."] in profile.verification_commands


def test_detect_python_repo_with_requirements_without_tests(tmp_path: Path) -> None:
    """Detect Python repo with requirements.txt and fallback to compileall."""
    (tmp_path / "requirements.txt").write_text("pydantic>=2.0\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    profile = detect_project_profile(tmp_path, python_image="custom-py:3.12")

    assert profile.ecosystem == "python"
    assert profile.default_image == "custom-py:3.12"
    assert profile.detected_files == ["requirements.txt"]
    assert profile.verification_commands == [["python", "-m", "compileall", "-q", "."]]


def test_detect_node_repo_valid_scripts_and_skips_placeholder(tmp_path: Path) -> None:
    """Detect Node scripts while filtering out npm init placeholder test script."""
    (tmp_path / "package.json").write_text(
        """
        {
          "name": "sample-node",
          "scripts": {
            "test": "echo \\"Error: no test specified\\" && exit 1",
            "lint": "eslint .",
            "typecheck": "tsc --noEmit",
            "build": "vite build"
          }
        }
        """,
        encoding="utf-8",
    )

    profile = detect_project_profile(tmp_path)

    assert profile.ecosystem == "node"
    assert profile.default_image == "node:22-slim"
    assert profile.detected_files == ["package.json"]
    assert profile.verification_commands == [
        ["npm", "run", "lint"],
        ["npm", "run", "typecheck"],
        ["npm", "run", "build"],
    ]


def test_detect_node_repo_with_real_test_script(tmp_path: Path) -> None:
    """Include npm run test when package.json defines a real test script."""
    (tmp_path / "package.json").write_text(
        '{"name": "app", "scripts": {"test": "vitest run"}}',
        encoding="utf-8",
    )

    profile = detect_project_profile(tmp_path)

    assert profile.ecosystem == "node"
    assert profile.verification_commands == [["npm", "run", "test"]]


def test_detect_node_repo_malformed_package_json(tmp_path: Path) -> None:
    """Handle malformed package.json gracefully without raising."""
    (tmp_path / "package.json").write_text("{invalid json", encoding="utf-8")

    profile = detect_project_profile(tmp_path)

    assert profile.ecosystem == "node"
    assert profile.default_image == "node:22-slim"
    assert profile.detected_files == ["package.json"]
    assert profile.verification_commands == []


def test_detect_unknown_repo(tmp_path: Path) -> None:
    """Return ecosystem='unknown' and empty commands when no markers exist."""
    (tmp_path / "README.md").write_text("# Hello\n", encoding="utf-8")

    profile = detect_project_profile(tmp_path)

    assert profile.ecosystem == "unknown"
    assert profile.default_image == ""
    assert profile.verification_commands == []
    assert profile.detected_files == []


def test_detect_nonexistent_path_raises(tmp_path: Path) -> None:
    """Fail cleanly when repo_path does not exist."""
    with pytest.raises(ValueError):
        detect_project_profile(tmp_path / "missing")
