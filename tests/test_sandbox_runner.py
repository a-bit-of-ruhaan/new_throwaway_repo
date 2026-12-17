"""Unit and optional live Docker integration tests for DockerSandboxRunner."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from src.config import Settings
from src.sandbox import (
    DockerSandboxRunner,
    DockerUnavailableError,
    SandboxConfig,
    SandboxError,
    SandboxRunOptions,
)


def _make_mock_client(
    *,
    exit_code: int = 0,
    stdout: bytes = b"ok\n",
    stderr: bytes = b"",
    wait_side_effect: Any = None,
    logs_side_effect: Any = None,
) -> tuple[MagicMock, MagicMock]:
    container = MagicMock()
    if wait_side_effect is not None:
        container.wait.side_effect = wait_side_effect
    else:
        container.wait.return_value = {"StatusCode": exit_code}

    if logs_side_effect is not None:
        container.logs.side_effect = logs_side_effect
    else:
        def _logs(*, stdout: bool = True, stderr: bool = False) -> bytes:
            if stdout and not stderr:
                return _stdout_val
            if stderr and not stdout:
                return _stderr_val
            return b""

        _stdout_val = stdout
        _stderr_val = stderr
        container.logs.side_effect = _logs

    client = MagicMock()
    client.ping.return_value = True
    client.containers.run.return_value = container
    return client, container


def test_run_command_passes_all_hardening_kwargs_and_passes(tmp_path: Path) -> None:
    """Verify container hardening options and exit code 0 -> passed=True."""
    client, container = _make_mock_client(exit_code=0, stdout=b"all tests passed\n", stderr=b"")
    runner = DockerSandboxRunner(docker_client=client)
    options = SandboxConfig.from_settings(Settings(_env_file=None)).to_run_options(
        env={"CUSTOM_VAR": "1"}
    )

    result = runner.run_command(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        command=["pytest", "-q"],
        options=options,
    )

    assert result.passed is True
    assert result.exit_code == 0
    assert result.stdout == "all tests passed\n"
    assert result.stderr == ""
    assert result.timed_out is False
    assert result.truncated is False

    client.containers.run.assert_called_once()
    kwargs = client.containers.run.call_args.kwargs
    assert kwargs["image"] == "python:3.12-slim"
    assert kwargs["command"] == ["pytest", "-q"]
    assert kwargs["network_mode"] == "none"
    assert kwargs["network_disabled"] is True
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges:true"]
    assert kwargs["read_only"] is True
    assert kwargs["tmpfs"] == {"/tmp": "rw,noexec,nosuid,size=128m"}
    assert kwargs["mem_limit"] == "512m"
    assert kwargs["memswap_limit"] == "512m"
    assert kwargs["nano_cpus"] == 1_000_000_000
    assert kwargs["pids_limit"] == 128
    assert kwargs["user"] == "65534:65534"
    assert kwargs["working_dir"] == "/workspace"
    assert kwargs["detach"] is True
    assert kwargs["volumes"] == {
        str(tmp_path.resolve()): {"bind": "/workspace", "mode": "ro"}
    }
    assert kwargs["environment"]["TMPDIR"] == "/tmp"
    assert kwargs["environment"]["HOME"] == "/tmp"
    assert kwargs["environment"]["PYTHONDONTWRITEBYTECODE"] == "1"
    assert kwargs["environment"]["PYTHONPYCACHEPREFIX"] == "/tmp/__pycache__"
    assert kwargs["environment"]["CUSTOM_VAR"] == "1"
    container.remove.assert_called_once_with(force=True)


def test_run_command_nonzero_exit_code_fails(tmp_path: Path) -> None:
    """Non-zero exit code marks result.passed as False."""
    client, container = _make_mock_client(exit_code=2, stdout=b"", stderr=b"boom\n")
    runner = DockerSandboxRunner(docker_client=client)

    result = runner.run_command(tmp_path, "python:3.12-slim", ["pytest"])

    assert result.passed is False
    assert result.exit_code == 2
    assert result.stderr == "boom\n"
    container.remove.assert_called_once_with(force=True)


@pytest.mark.parametrize(
    "timeout_exc",
    [
        requests.exceptions.ReadTimeout("read timed out"),
        requests.exceptions.ConnectionError("Connection read timed out"),
        TimeoutError("timed out"),
    ],
)
def test_run_command_timeout_kills_and_cleans_up_container(
    tmp_path: Path,
    timeout_exc: Exception,
) -> None:
    """Timeouts kill container, return exit_code=124, timed_out=True, and remove container."""
    client, container = _make_mock_client(
        stdout=b"partial",
        stderr=b"",
        wait_side_effect=timeout_exc,
    )
    runner = DockerSandboxRunner(docker_client=client)
    options = SandboxRunOptions(timeout_seconds=5)

    result = runner.run_command(tmp_path, "python:3.12-slim", ["sleep", "30"], options=options)

    assert result.timed_out is True
    assert result.exit_code == 124
    assert result.passed is False
    container.kill.assert_called_once()
    container.remove.assert_called_once_with(force=True)


def test_run_command_truncates_excessive_output(tmp_path: Path) -> None:
    """Stdout and stderr exceeding max_output_bytes are truncated cleanly."""
    big_stdout = b"a" * 2048
    big_stderr = b"e" * 2048
    client, _ = _make_mock_client(exit_code=0, stdout=big_stdout, stderr=big_stderr)
    runner = DockerSandboxRunner(docker_client=client)
    options = SandboxRunOptions(max_output_bytes=1024)

    result = runner.run_command(tmp_path, "python:3.12-slim", ["echo"], options=options)

    assert result.truncated is True
    assert "[OUTPUT TRUNCATED]" in result.stdout
    assert "[OUTPUT TRUNCATED]" in result.stderr
    assert len(result.stdout.encode("utf-8")) < 1100


def test_run_command_validates_paths_and_commands(tmp_path: Path) -> None:
    """Refuse nonexistent paths, filesystem roots, home directory, and empty commands."""
    client, _ = _make_mock_client()
    runner = DockerSandboxRunner(docker_client=client)

    with pytest.raises(ValueError):
        runner.run_command(tmp_path / "does-not-exist", "python:3.12-slim", ["echo", "hi"])

    fs_root = Path(tmp_path.resolve().anchor)
    with pytest.raises(ValueError):
        runner.run_command(fs_root, "python:3.12-slim", ["echo", "hi"])

    with pytest.raises(ValueError):
        runner.run_command(Path.home(), "python:3.12-slim", ["echo", "hi"])

    with pytest.raises(ValueError):
        runner.run_command(tmp_path, "python:3.12-slim", [])


def test_run_verification_suite_short_circuits_on_first_failure(tmp_path: Path) -> None:
    """Stop executing subsequent verification commands once one fails."""
    client = MagicMock()
    c1 = MagicMock()
    c1.wait.return_value = {"StatusCode": 0}
    c1.logs.return_value = b"step1"

    c2 = MagicMock()
    c2.wait.return_value = {"StatusCode": 1}
    c2.logs.return_value = b"step2 failed"

    client.containers.run.side_effect = [c1, c2]
    runner = DockerSandboxRunner(docker_client=client)

    results = runner.run_verification_suite(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        commands=[["ruff", "check"], ["pytest", "-q"], ["mypy", "."]],
    )

    assert len(results) == 2
    assert results[0].passed is True
    assert results[1].passed is False
    assert client.containers.run.call_count == 2


def test_run_command_cleans_up_container_on_unexpected_exception(tmp_path: Path) -> None:
    """Always call container.remove(force=True) even if an unexpected exception occurs."""
    client, container = _make_mock_client(
        wait_side_effect=RuntimeError("unexpected daemon crash")
    )
    runner = DockerSandboxRunner(docker_client=client)

    with pytest.raises(SandboxError):
        runner.run_command(tmp_path, "python:3.12-slim", ["pytest"])

    container.remove.assert_called_once_with(force=True)


def test_health_check_and_unavailable_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Raise DockerUnavailableError when Docker daemon cannot be reached."""
    def _fail_from_env() -> Any:
        raise RuntimeError("daemon not running")

    monkeypatch.setattr("src.sandbox.runner.docker.from_env", _fail_from_env)
    runner = DockerSandboxRunner()
    assert runner.health_check() is False
    with pytest.raises(DockerUnavailableError):
        runner.ensure_image("python:3.12-slim")


@pytest.fixture
def live_docker_runner() -> DockerSandboxRunner:
    """Provide a real DockerSandboxRunner or skip cleanly if Docker is unavailable."""
    runner = DockerSandboxRunner()
    if not runner.health_check():
        pytest.skip("Docker daemon is not running; skipping live Docker integration tests.")
    return runner


@pytest.mark.docker
def test_live_docker_passing_command(
    live_docker_runner: DockerSandboxRunner,
    tmp_path: Path,
) -> None:
    """Run a passing command in a real python:3.12-slim container."""
    live_docker_runner.ensure_image("python:3.12-slim")
    result = live_docker_runner.run_command(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        command=["python", "-c", "print('sandbox ok')"],
    )
    assert result.passed is True
    assert "sandbox ok" in result.stdout


@pytest.mark.docker
def test_live_docker_failing_command(
    live_docker_runner: DockerSandboxRunner,
    tmp_path: Path,
) -> None:
    """Verify non-zero exit codes propagate cleanly from live containers."""
    live_docker_runner.ensure_image("python:3.12-slim")
    result = live_docker_runner.run_command(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        command=["python", "-c", "import sys; sys.exit(2)"],
    )
    assert result.passed is False
    assert result.exit_code == 2


@pytest.mark.docker
def test_live_docker_network_isolation(
    live_docker_runner: DockerSandboxRunner,
    tmp_path: Path,
) -> None:
    """Verify outbound network and DNS access fail inside the sandbox."""
    live_docker_runner.ensure_image("python:3.12-slim")
    result = live_docker_runner.run_command(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        command=[
            "python",
            "-c",
            "import socket; socket.create_connection(('1.1.1.1', 53), timeout=2)",
        ],
    )
    assert result.passed is False
    assert result.exit_code != 0


@pytest.mark.docker
def test_live_docker_read_only_workspace(
    live_docker_runner: DockerSandboxRunner,
    tmp_path: Path,
) -> None:
    """Verify writing to /workspace fails when read_only_workspace=True."""
    live_docker_runner.ensure_image("python:3.12-slim")
    result = live_docker_runner.run_command(
        workspace_path=tmp_path,
        image="python:3.12-slim",
        command=[
            "python",
            "-c",
            "open('/workspace/should_fail.txt', 'w').write('blocked')",
        ],
    )
    assert result.passed is False
    assert "PermissionError" in result.stderr or "OSError" in result.stderr or result.exit_code != 0
