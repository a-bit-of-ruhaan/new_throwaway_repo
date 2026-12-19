"""Docker health probe and orphaned sandbox container reaper."""

from __future__ import annotations

import time
from typing import Any

import docker
from docker.errors import DockerException

from src.logging_config import get_logger

_LOGGER = get_logger("sandbox.reaper")

MANAGED_LABEL_KEY = "managed-by"
MANAGED_LABEL_VAL = "autonomous-repo-maintainer"


class DockerReaper:
    """Checks Docker health and sweeps orphaned sandbox containers tagged by this app."""

    def __init__(
        self,
        max_age_seconds: int = 900,
        docker_client: Any | None = None,
    ) -> None:
        self.max_age_seconds: int = max_age_seconds
        self._client: Any | None = docker_client

    def _connect(self, timeout: int = 5) -> tuple[Any, bool]:
        if self._client is not None:
            return self._client, False
        return docker.from_env(timeout=timeout), True

    def is_healthy(self) -> bool:
        """Return True if Docker daemon responds to ping."""
        try:
            client, should_close = self._connect(timeout=5)
            try:
                client.ping()
                return True
            finally:
                if should_close:
                    client.close()
        except Exception:  # noqa: BLE001
            return False

    def reap_for_run(self, run_id: str) -> int:
        """Force-remove all managed sandbox containers belonging to `run_id`."""
        return self._reap(
            filters={
                "label": [
                    f"{MANAGED_LABEL_KEY}={MANAGED_LABEL_VAL}",
                    f"run-id={run_id}",
                ]
            },
            force_all=True,
        )

    def reap_stale(self) -> int:
        """Force-remove managed sandbox containers older than `max_age_seconds`."""
        return self._reap(
            filters={"label": f"{MANAGED_LABEL_KEY}={MANAGED_LABEL_VAL}"},
            force_all=False,
        )

    def _reap(self, filters: dict[str, Any], force_all: bool) -> int:
        removed = 0
        try:
            client, should_close = self._connect(timeout=10)
            try:
                containers = client.containers.list(all=True, filters=filters)
                now = time.time()
                for container in containers:
                    labels = getattr(container, "labels", None) or {}
                    try:
                        started = float(labels.get("started-at", "0") or 0)
                    except (TypeError, ValueError):
                        started = 0.0
                    if force_all or (started and (now - started) > self.max_age_seconds):
                        try:
                            container.remove(force=True)
                            removed += 1
                        except DockerException as exc:
                            _LOGGER.warning(
                                "docker_reaper_remove_failed",
                                extra={"container": getattr(container, "short_id", "?"), "error": str(exc)},
                            )
            finally:
                if should_close:
                    client.close()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("docker_reaper_skipped", extra={"error": str(exc)})
        if removed:
            _LOGGER.info("docker_reaper_cleaned", extra={"removed_count": removed})
        return removed
