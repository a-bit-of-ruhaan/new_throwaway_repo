"""Localhost-only Uvicorn launcher for the control plane API (`python -m src.api`)."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    """Start the FastAPI control plane strictly on 127.0.0.1."""
    port = int(os.environ.get("CONTROL_PLANE_PORT", "8000"))
    uvicorn.run(
        "src.api.app:app",
        host="127.0.0.1",
        port=port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
