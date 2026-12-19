"""Unit tests for Phase 6 dependency manifest parsing and OSV vulnerability scanner."""

from __future__ import annotations

from pathlib import Path

import httpx

from src.agent.dependencies import (
    DependencySpec,
    check_osv_vulnerabilities,
    format_dependency_report,
    parse_package_json,
    parse_pyproject_toml,
    parse_requirements_txt,
    scan_repo_dependencies,
)


def test_parse_requirements_txt_pyproject_and_package_json(tmp_path: Path) -> None:
    """Parse Python and npm manifests while ignoring comments, flags, and URLs."""
    req = tmp_path / "requirements.txt"
    req.write_text(
        "\n".join(
            [
                "# comment",
                "",
                "-r base.txt",
                "-e git+https://github.com/org/pkg.git#egg=pkg",
                "https://example.com/pkg.whl",
                "requests==2.31.0 ; python_version >= '3.10'",
                "pydantic>=2.0.0 # inline comment",
            ]
        ),
        encoding="utf-8",
    )
    req_deps = parse_requirements_txt(req)
    assert [(d.name, d.version, d.ecosystem) for d in req_deps] == [
        ("requests", "2.31.0", "PyPI"),
        ("pydantic", None, "PyPI"),
    ]

    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "demo"\ndependencies = ["httpx==0.27.0", "rich>=13.0"]\n',
        encoding="utf-8",
    )
    py_deps = parse_pyproject_toml(pyproject)
    assert [(d.name, d.version) for d in py_deps] == [("httpx", "0.27.0"), ("rich", None)]

    pkg_json = tmp_path / "package.json"
    pkg_json.write_text(
        '{"dependencies": {"next": "^15.0.0"}, "devDependencies": {"typescript": "~5.6.2", "local": "workspace:*"}}',
        encoding="utf-8",
    )
    npm_deps = parse_package_json(pkg_json)
    assert [(d.name, d.version, d.ecosystem) for d in npm_deps] == [
        ("next", "15.0.0", "npm"),
        ("typescript", "5.6.2", "npm"),
        ("local", None, "npm"),
    ]

    all_deps = scan_repo_dependencies(tmp_path)
    assert len(all_deps) == 7


def test_check_osv_vulnerabilities_detects_cve_and_degrades_on_network_error() -> None:
    """Query batched OSV endpoint cleanly and return [] on HTTP/network failure."""
    deps = [
        DependencySpec("requests", "2.31.0", "PyPI", "requirements.txt", "requests==2.31.0"),
        DependencySpec("pydantic", None, "PyPI", "requirements.txt", "pydantic>=2.0"),
    ]

    def _osv_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.osv.dev/v1/querybatch"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "vulns": [
                            {
                                "id": "GHSA-9wx4-h78v-vm56",
                                "summary": "Proxy-Authorization header leak",
                                "affected": [
                                    {
                                        "ranges": [
                                            {
                                                "type": "ECOSYSTEM",
                                                "events": [
                                                    {"introduced": "0"},
                                                    {"fixed": "2.32.0"},
                                                ],
                                            }
                                        ]
                                    }
                                ],
                            }
                        ]
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(_osv_handler))
    findings = check_osv_vulnerabilities(deps, http_client=client)
    assert len(findings) == 1
    assert findings[0].package == "requests"
    assert findings[0].advisory_id == "GHSA-9wx4-h78v-vm56"
    assert findings[0].fixed_version == "2.32.0"

    report = format_dependency_report(deps, findings)
    assert "GHSA-9wx4-h78v-vm56" in report
    assert "fix >= 2.32.0" in report

    def _fail_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    offline_client = httpx.Client(transport=httpx.MockTransport(_fail_handler))
    assert check_osv_vulnerabilities(deps, http_client=offline_client) == []


def test_scan_repo_dependencies_monorepo_depth_one(tmp_path: Path) -> None:
    """Scan immediate subdirectories when no root dependency manifests exist."""
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend" / "package.json").write_text(
        '{"dependencies": {"express": "4.21.2"}}',
        encoding="utf-8",
    )
    (tmp_path / "frontend" / "package.json").write_text(
        '{"dependencies": {"next": "^15.1.0"}}',
        encoding="utf-8",
    )
    (tmp_path / ".ignored").mkdir()
    (tmp_path / ".ignored" / "package.json").write_text(
        '{"dependencies": {"secret-pkg": "1.0.0"}}',
        encoding="utf-8",
    )

    found = scan_repo_dependencies(tmp_path)
    assert [(d.name, d.version, d.source_file) for d in found] == [
        ("express", "4.21.2", "backend/package.json"),
        ("next", "15.1.0", "frontend/package.json"),
    ]
