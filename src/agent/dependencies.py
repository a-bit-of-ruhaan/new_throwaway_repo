"""Dependency manifest parser and OSV security advisory scanner."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from src.logging_config import get_logger

_LOGGER = get_logger("agent.dependencies")

_OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
_PEP508_PATTERN = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(===|==|~=|!=|<=|>=|<|>)?\s*([^\s;,#]+)?.*$"
)


@dataclass(frozen=True)
class DependencySpec:
    """Parsed package dependency from a Python or Node manifest."""

    name: str
    version: str | None
    ecosystem: Literal["PyPI", "npm"]
    source_file: str
    raw_spec: str


@dataclass(frozen=True)
class VulnerabilityFinding:
    """Known security advisory returned by OSV for an installed/pinned dependency."""

    package: str
    current_version: str
    ecosystem: str
    advisory_id: str
    summary: str
    fixed_version: str | None
    source_file: str


OsvStatus = Literal["clean", "vulnerable", "unknown", "check_failed", "disabled", "not_applicable"]


@dataclass(frozen=True)
class OsvCheckResult:
    """Explicit OSV check outcome preserving error/unknown visibility."""

    findings: list[VulnerabilityFinding]
    status: OsvStatus
    detail: str


def _parse_pep508_line(raw_line: str, source_file: str) -> DependencySpec | None:
    without_comment = raw_line.split("#", 1)[0].strip()
    if not without_comment:
        return None
    if without_comment.startswith(("-", "--")):
        return None
    if "://" in without_comment or without_comment.startswith(("git+", "http:", "https:", "file:")):
        return None

    core_spec = without_comment.split(";", 1)[0].strip()
    if not core_spec or " @ " in core_spec:
        return None

    match = _PEP508_PATTERN.match(core_spec)
    if not match:
        return None

    pkg_name = match.group(1)
    operator = match.group(2)
    ver_token = match.group(3)
    exact_version = ver_token if operator in {"==", "==="} and ver_token else None
    return DependencySpec(
        name=pkg_name,
        version=exact_version,
        ecosystem="PyPI",
        source_file=source_file,
        raw_spec=core_spec,
    )


def parse_requirements_txt(path: Path) -> list[DependencySpec]:
    """Parse pinned/bounded Python specs from a requirements file."""
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    specs: list[DependencySpec] = []
    for line in text.splitlines():
        parsed = _parse_pep508_line(line, source_file=path.name)
        if parsed is not None:
            specs.append(parsed)
    return specs


def parse_pyproject_toml(path: Path) -> list[DependencySpec]:
    """Parse PEP 508 dependency strings from `[project].dependencies` in pyproject.toml."""
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []

    project = data.get("project")
    if not isinstance(project, dict):
        return []
    raw_deps = project.get("dependencies")
    if not isinstance(raw_deps, list):
        return []

    specs: list[DependencySpec] = []
    for item in raw_deps:
        if isinstance(item, str):
            parsed = _parse_pep508_line(item, source_file=path.name)
            if parsed is not None:
                specs.append(parsed)
    return specs


def parse_package_json(path: Path) -> list[DependencySpec]:
    """Parse `dependencies` and `devDependencies` from a Node `package.json`."""
    import json

    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []

    if not isinstance(data, dict):
        return []

    specs: list[DependencySpec] = []
    for section in ("dependencies", "devDependencies"):
        deps_map = data.get(section)
        if not isinstance(deps_map, dict):
            continue
        for pkg_name, raw_ver in deps_map.items():
            if not isinstance(pkg_name, str) or not isinstance(raw_ver, str):
                continue
            cleaned = raw_ver.strip()
            if not cleaned or cleaned in {"*", "latest"} or cleaned.startswith(
                ("workspace:", "file:", "git+", "http:", "https:")
            ):
                version = None
            else:
                stripped = cleaned.lstrip("^~")
                version = stripped if re.match(r"^\d+\.\d+", stripped) else None
            specs.append(
                DependencySpec(
                    name=pkg_name,
                    version=version,
                    ecosystem="npm",
                    source_file=path.name,
                    raw_spec=f"{pkg_name}@{cleaned}",
                )
            )
    return specs


def _scan_manifest_dir(target_dir: Path, repo_root: Path) -> list[DependencySpec]:
    collected: list[DependencySpec] = []
    files: list[Path] = [
        *sorted(target_dir.glob("requirements*.txt")),
        target_dir / "pyproject.toml",
        target_dir / "package.json",
    ]
    for manifest in files:
        if not manifest.is_file():
            continue
        if manifest.name.startswith("requirements"):
            parsed = parse_requirements_txt(manifest)
        elif manifest.name == "pyproject.toml":
            parsed = parse_pyproject_toml(manifest)
        else:
            parsed = parse_package_json(manifest)
        rel_source = manifest.relative_to(repo_root).as_posix()
        if rel_source != manifest.name:
            parsed = [
                DependencySpec(
                    name=spec.name,
                    version=spec.version,
                    ecosystem=spec.ecosystem,
                    source_file=rel_source,
                    raw_spec=spec.raw_spec,
                )
                for spec in parsed
            ]
        collected.extend(parsed)
    return collected


def scan_repo_dependencies(repo_path: Path) -> list[DependencySpec]:
    """Collect dependency specifications from root or depth-1 monorepo manifests."""
    if not repo_path.is_dir():
        return []

    collected = _scan_manifest_dir(repo_path, repo_path)
    if collected:
        return collected

    ignored = {".git", ".venv", "__pycache__", "node_modules"}
    for child in sorted(repo_path.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith(".") or child.name in ignored:
            continue
        collected.extend(_scan_manifest_dir(child, repo_path))
    return collected


def _extract_fixed_version(vuln: dict[str, Any]) -> str | None:
    affected = vuln.get("affected")
    if not isinstance(affected, list):
        return None
    for item in affected:
        if not isinstance(item, dict):
            continue
        ranges = item.get("ranges")
        if not isinstance(ranges, list):
            continue
        for rng in ranges:
            if not isinstance(rng, dict):
                continue
            events = rng.get("events")
            if not isinstance(events, list):
                continue
            for event in events:
                if isinstance(event, dict) and isinstance(event.get("fixed"), str):
                    return str(event["fixed"])
    return None


def check_osv_with_status(
    deps: list[DependencySpec],
    http_client: httpx.Client | None = None,
    timeout: float = 10.0,
) -> OsvCheckResult:
    """Query OSV `querybatch` and return findings plus explicit status (`clean`, `vulnerable`, `unknown`, `check_failed`)."""
    if not deps:
        return OsvCheckResult(
            findings=[],
            status="not_applicable",
            detail="No dependency manifests detected.",
        )

    queryable = [dep for dep in deps if dep.version]
    if not queryable:
        return OsvCheckResult(
            findings=[],
            status="not_applicable",
            detail=f"{len(deps)} dependency spec(s) found without exact pinned versions; OSV batch query skipped.",
        )

    payload = {
        "queries": [
            {
                "package": {"name": dep.name, "ecosystem": dep.ecosystem},
                "version": dep.version,
            }
            for dep in queryable
        ]
    }

    try:
        if http_client is not None:
            response = http_client.post(_OSV_BATCH_URL, json=payload, timeout=timeout)
        else:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(_OSV_BATCH_URL, json=payload)
        response.raise_for_status()
        body = response.json()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning(
            "osv_vulnerability_lookup_failed",
            extra={"error": type(exc).__name__},
        )
        return OsvCheckResult(
            findings=[],
            status="check_failed",
            detail=f"OSV API lookup failed ({type(exc).__name__}). Status is UNKNOWN — do not treat as 0 advisories.",
        )

    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, list):
        return OsvCheckResult(
            findings=[],
            status="unknown",
            detail="OSV API returned a malformed or missing 'results' payload. Status is UNKNOWN.",
        )

    findings: list[VulnerabilityFinding] = []
    for dep, entry in zip(queryable, results, strict=False):
        if not isinstance(entry, dict):
            continue
        vulns = entry.get("vulns")
        if not isinstance(vulns, list):
            continue
        for vuln in vulns:
            if not isinstance(vuln, dict):
                continue
            advisory_id = str(vuln.get("id", "UNKNOWN"))
            summary = str(vuln.get("summary") or vuln.get("details") or "Security advisory")
            fixed_version = _extract_fixed_version(vuln)
            findings.append(
                VulnerabilityFinding(
                    package=dep.name,
                    current_version=str(dep.version),
                    ecosystem=dep.ecosystem,
                    advisory_id=advisory_id,
                    summary=summary[:200],
                    fixed_version=fixed_version,
                    source_file=dep.source_file,
                )
            )
    if findings:
        return OsvCheckResult(
            findings=findings,
            status="vulnerable",
            detail=f"{len(queryable)} pinned dependencies queried via OSV API · {len(findings)} advisory(ies) found.",
        )
    return OsvCheckResult(
        findings=[],
        status="clean",
        detail=f"{len(queryable)} pinned dependencies queried via OSV API · 0 advisories returned.",
    )


def check_osv_vulnerabilities(
    deps: list[DependencySpec],
    http_client: httpx.Client | None = None,
    timeout: float = 10.0,
) -> list[VulnerabilityFinding]:
    """Query OSV `querybatch` for pinned dependencies and return vulnerability findings."""
    return check_osv_with_status(deps, http_client=http_client, timeout=timeout).findings


def format_dependency_report(
    deps: list[DependencySpec],
    findings: list[VulnerabilityFinding],
    osv_status: str | None = None,
    osv_detail: str | None = None,
) -> str:
    """Format a concise prompt-ready dependency and advisory summary."""
    if not deps and not findings:
        if osv_status in {"unknown", "check_failed"}:
            return f"No dependency manifests detected. OSV Status: {osv_status.upper()} ({osv_detail or 'lookup failed'})."
        return "No dependency manifests detected."

    lines: list[str] = [f"Detected {len(deps)} dependency spec(s):"]
    for dep in deps[:25]:
        lines.append(f"- [{dep.ecosystem}] {dep.raw_spec} ({dep.source_file})")
    if len(deps) > 25:
        lines.append(f"- ... and {len(deps) - 25} more")

    if findings:
        lines.append("")
        lines.append(f"OSV Security Advisories ({len(findings)}):")
        for finding in findings[:15]:
            fix_note = f" -> fix >= {finding.fixed_version}" if finding.fixed_version else ""
            lines.append(
                f"- {finding.advisory_id}: {finding.package}=={finding.current_version}"
                f"{fix_note} ({finding.source_file}) — {finding.summary}"
            )
    elif osv_status in {"unknown", "check_failed"}:
        lines.append(
            f"OSV Security Advisories: {osv_status.upper()} ({osv_detail or 'advisory lookup did not complete'})."
        )
    elif osv_status == "disabled":
        lines.append("OSV Security Advisories: disabled by configuration.")
    else:
        lines.append("OSV Security Advisories: none detected.")

    return "\n".join(lines)
