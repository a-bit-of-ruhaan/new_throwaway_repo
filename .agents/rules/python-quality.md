---
trigger: always_on
description: "Python typing, logging, testing, and security conventions for this repo."
---

# Python Quality, Logging, Testing, and Security Conventions

## Typing & Style
- Use explicit type annotations on all function signatures, methods, and class attributes.
- Prefer standard library generic types (`list[str]`, `dict[str, Any]`, `X | None`) and Pydantic v2 models for validated schemas and configuration.
- Keep modules focused, small, and decoupled according to the `src/` layout in `AGENTS.md`.

## Logging
- Never use `print()` in `src/` application code; use the centralized structured logger.
- Log structured context (e.g., repo, branch, task, guard outcome) while redacting tokens, API keys, webhook URLs, and credentials.

## Testing
- Write deterministic `pytest` unit tests under `tests/` mirroring the `src/` module structure.
- Unit tests must run offline without live GitHub, Discord, LLM, or Docker daemon calls (mock external boundaries).
- Verify all safety guards with both positive (allowed) and negative (blocked/fail-closed) test cases.

## Security
- Never hardcode secrets, tokens, or credentials; load secrets exclusively via Pydantic `Settings` in `src/config.py` and keep `.env` ignored by git.
- Safety guards must fail closed: reject invalid or protected branch names (`main`, `master`) and block pushes if sandbox exit code != `0` or if `secret_scanner` flags any finding.
- Do not bypass or weaken branch, secret-scanning, or sandbox constraints.
