"""Hardened, network-disabled Docker sandbox runner."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import docker
import requests
from docker.errors import DockerException, ImageNotFound

from src.logging_config import get_logger
from src.sandbox.models import (
    DockerUnavailableError,
    SandboxError,
    SandboxResult,
    SandboxRunOptions,
)
from src.sandbox.reaper import MANAGED_LABEL_KEY, MANAGED_LABEL_VAL

_LOGGER = get_logger("sandbox.runner")

_SAFE_DEFAULT_ENV: dict[str, str] = {
    "TMPDIR": "/tmp",
    "HOME": "/tmp",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPYCACHEPREFIX": "/tmp/__pycache__",
    "PYTEST_ADDOPTS": "-o cache_dir=/tmp/.pytest_cache",
    "RUFF_CACHE_DIR": "/tmp/.ruff_cache",
}


class DockerSandboxRunner:
    """Executes verification commands inside hardened, network-disabled Docker containers."""

    def __init__(self, docker_client: Any | None = None) -> None:
        self._client: Any | None = docker_client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            client = docker.from_env()
            client.ping()
        except Exception as exc:  # noqa: BLE001
            raise DockerUnavailableError(
                "Docker daemon is unavailable. Ensure Docker Desktop or the Docker service is running."
            ) from exc
        self._client = client
        return self._client

    def health_check(self) -> bool:
        """Return True if the Docker daemon responds to ping, False otherwise."""
        try:
            client = self._get_client()
            client.ping()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("docker_health_check_failed", extra={"error": str(exc)})
            return False
        return True

    def ensure_image(self, image: str, allow_pull: bool = True) -> None:
        """Verify an image exists locally, optionally pulling it if absent."""
        if not image or not image.strip():
            raise ValueError("Image name must be a non-empty string.")
        client = self._get_client()
        try:
            client.images.get(image)
        except ImageNotFound as exc:
            if not allow_pull:
                raise SandboxError(f"Sandbox image '{image}' is not available locally.") from exc
            try:
                _LOGGER.info("sandbox_image_pulling", extra={"image": image})
                client.images.pull(image)
            except DockerException as pull_exc:
                raise SandboxError(
                    f"Failed to pull sandbox image '{image}': {pull_exc}"
                ) from pull_exc
        except DockerException as exc:
            raise SandboxError(f"Failed to inspect sandbox image '{image}': {exc}") from exc

    @staticmethod
    def _validate_workspace_path(workspace_path: Path) -> Path:
        resolved = workspace_path.resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(f"Workspace path must be an existing directory: {resolved}")
        if resolved == resolved.parent:
            raise ValueError(f"Refusing to mount filesystem root into sandbox: {resolved}")
        if resolved == Path.home().resolve():
            raise ValueError(f"Refusing to mount user home directory into sandbox: {resolved}")
        return resolved

    @staticmethod
    def _validate_command(command: list[str]) -> list[str]:
        if not isinstance(command, list) or not command:
            raise ValueError("Sandbox command must be a non-empty list of strings.")
        if not all(isinstance(part, str) and part != "" for part in command):
            raise ValueError("Every element of sandbox command must be a non-empty string.")
        return list(command)

    @staticmethod
    def _decode_and_truncate(raw: bytes | str | None, max_bytes: int) -> tuple[str, bool]:
        if raw is None:
            return "", False
        raw_bytes = raw if isinstance(raw, bytes) else raw.encode("utf-8", errors="replace")
        if len(raw_bytes) <= max_bytes:
            return raw_bytes.decode("utf-8", errors="replace"), False
        clipped = raw_bytes[:max_bytes].decode("utf-8", errors="replace")
        return f"{clipped}\n[OUTPUT TRUNCATED]", True

    @staticmethod
    def _is_timeout_exception(exc: Exception) -> bool:
        if isinstance(exc, (requests.exceptions.ReadTimeout, TimeoutError)):
            return True
        if isinstance(exc, requests.exceptions.ConnectionError):
            msg = str(exc).lower()
            return "timeout" in msg or "timed out" in msg
        return False

    def run_command(
        self,
        workspace_path: Path,
        image: str,
        command: list[str],
        options: SandboxRunOptions | None = None,
    ) -> SandboxResult:
        """Run `command` inside an isolated, hardened Docker container and return `SandboxResult`."""
        resolved_workspace = self._validate_workspace_path(workspace_path)
        validated_command = self._validate_command(command)
        opts = options or SandboxRunOptions()

        client = self._get_client()
        environment = {**_SAFE_DEFAULT_ENV, **opts.env}
        mount_mode = "ro" if opts.read_only_workspace else "rw"

        labels: dict[str, str] = {
            MANAGED_LABEL_KEY: MANAGED_LABEL_VAL,
            "started-at": f"{time.time():.3f}",
        }
        if opts.run_id:
            labels["run-id"] = opts.run_id

        run_kwargs: dict[str, Any] = {
            "image": image,
            "command": validated_command,
            "network_mode": "none",
            "network_disabled": True,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "read_only": True,
            "tmpfs": {"/tmp": "rw,noexec,nosuid,size=128m"},
            "mem_limit": opts.mem_limit,
            "memswap_limit": opts.mem_limit,
            "nano_cpus": int(opts.cpus * 1_000_000_000),
            "pids_limit": opts.pids_limit,
            "user": "65534:65534",
            "volumes": {
                str(resolved_workspace): {"bind": "/workspace", "mode": mount_mode}
            },
            "working_dir": opts.workdir,
            "environment": environment,
            "labels": labels,
            "detach": True,
        }

        container: Any | None = None
        start = time.monotonic()
        timed_out = False
        exit_code = 1

        try:
            container = client.containers.run(**run_kwargs)
            try:
                wait_result = container.wait(timeout=opts.timeout_seconds)
                exit_code = int(wait_result.get("StatusCode", 1))
            except Exception as exc:  # noqa: BLE001
                if not self._is_timeout_exception(exc):
                    raise SandboxError(f"Error waiting for sandbox container: {exc}") from exc
                timed_out = True
                exit_code = 124
                _LOGGER.warning(
                    "sandbox_command_timed_out",
                    extra={
                        "image": image,
                        "command": validated_command,
                        "timeout_seconds": opts.timeout_seconds,
                    },
                )
                try:
                    container.kill()
                except Exception as kill_exc:  # noqa: BLE001
                    _LOGGER.warning(
                        "sandbox_container_kill_failed",
                        extra={"error": str(kill_exc)},
                    )

            raw_stdout = container.logs(stdout=True, stderr=False)
            raw_stderr = container.logs(stdout=False, stderr=True)
            stdout_text, out_truncated = self._decode_and_truncate(
                raw_stdout, opts.max_output_bytes
            )
            stderr_text, err_truncated = self._decode_and_truncate(
                raw_stderr, opts.max_output_bytes
            )
            duration = round(time.monotonic() - start, 4)

            result = SandboxResult(
                command=validated_command,
                image=image,
                exit_code=exit_code,
                stdout=stdout_text,
                stderr=stderr_text,
                duration_seconds=duration,
                timed_out=timed_out,
                truncated=out_truncated or err_truncated,
            )
            _LOGGER.info(
                "sandbox_command_completed",
                extra={
                    "image": image,
                    "command": validated_command,
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "truncated": result.truncated,
                    "passed": result.passed,
                    "duration_seconds": result.duration_seconds,
                },
            )
            return result
        except SandboxError:
            raise
        except DockerException as exc:
            raise SandboxError(f"Docker execution failed: {exc}") from exc
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception as cleanup_exc:  # noqa: BLE001
                    _LOGGER.warning(
                        "sandbox_container_cleanup_failed",
                        extra={"error": str(cleanup_exc)},
                    )

    def run_verification_suite(
        self,
        workspace_path: Path,
        image: str,
        commands: list[list[str]],
        options: SandboxRunOptions | None = None,
    ) -> list[SandboxResult]:
        """Run verification commands sequentially, stopping on the first failure."""
        results: list[SandboxResult] = []
        for command in commands:
            result = self.run_command(
                workspace_path=workspace_path,
                image=image,
                command=command,
                options=options,
            )
            results.append(result)
            if not result.passed:
                break
        return results
