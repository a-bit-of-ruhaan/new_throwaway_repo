"""Local-first FastAPI control plane backend for Autonomous GitHub Repo Maintainer."""

from src.api.app import create_app

__all__ = ["create_app"]
