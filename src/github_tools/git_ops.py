"""Local Git workspace operations powered by GitPython with fail-closed push gates."""

from __future__ import annotations

import base64
from pathlib import Path

from git import Actor, GitCommandError, Repo

from src.github_tools.models import (
    CommitPushResult,
    DiffStats,
    GitHubToolError,
    ProtectedBranchError,
    SecretDetectedError,
    VerificationGateError,
)
from src.github_tools.policy import (
    assert_repo_allowed,
    assert_safe_branch,
    build_feature_branch_name,
)
from src.guards.secret_scanner import has_secrets, scan_files
from src.logging_config import get_logger, redact_secrets
from src.sandbox.models import SandboxResult

_LOGGER = get_logger("github_tools.git_ops")


class GitWorkspaceManager:
    """Manages local git clones, feature branches, diffs, and gated commits/pushes."""

    def __init__(
        self,
        workspace_dir: Path,
        github_token: str,
        allowed_repos: list[str],
        author_name: str,
        author_email: str,
    ) -> None:
        self.workspace_dir: Path = workspace_dir
        self._github_token: str = github_token
        self.allowed_repos: list[str] = list(allowed_repos)
        self.author_name: str = author_name
        self.author_email: str = author_email

    def _b64_credential(self) -> str:
        raw = f"x-access-token:{self._github_token}".encode("utf-8")
        return base64.b64encode(raw).decode("ascii")

    def _git_auth_env(self) -> dict[str, str]:
        """Build git environment variables passing token via transient extraheader."""
        b64_cred = self._b64_credential()
        return {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {b64_cred}",
        }

    def _redact_text(self, text: str) -> str:
        masked = redact_secrets(text)
        if self._github_token:
            masked = masked.replace(self._github_token, "[REDACTED_GITHUB_TOKEN]")
            masked = masked.replace(self._b64_credential(), "[REDACTED_AUTH_HEADER]")
        return masked

    def _auth_env_for_url(self, url: str) -> dict[str, str]:
        if url.startswith("https://github.com/"):
            return self._git_auth_env()
        return {"GIT_TERMINAL_PROMPT": "0"}

    def get_repo_path(self, repo_full_name: str) -> Path:
        """Validate repo allowlist and map `owner/repo` safely inside `workspace_dir`."""
        assert_repo_allowed(repo_full_name, self.allowed_repos)
        parts = repo_full_name.strip().split("/")
        if len(parts) != 2 or any(
            not part or ".." in part or "\\" in part or part != part.strip()
            for part in parts
        ):
            raise ValueError(f"Invalid repository name '{repo_full_name}'; expected 'owner/repo'.")

        owner, repo = parts
        root = self.workspace_dir.resolve()
        candidate = (root / f"{owner}__{repo}").resolve()
        if candidate.parent != root:
            raise ValueError(f"Unsafe repository workspace path resolved for '{repo_full_name}'.")
        return candidate

    def clone_or_refresh(
        self,
        repo_full_name: str,
        remote_url: str | None = None,
        base_branch: str | None = None,
    ) -> Path:
        """Clone an allowed repository or reset an existing clone cleanly to `origin/<base>`."""
        repo_path = self.get_repo_path(repo_full_name)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        url = remote_url or f"https://github.com/{repo_full_name}.git"
        env = self._auth_env_for_url(url)

        try:
            if not (repo_path / ".git").exists():
                repo = Repo.clone_from(url, repo_path, env=env)
                if base_branch and repo.active_branch.name != base_branch:
                    repo.git.checkout(base_branch)
                _LOGGER.info(
                    "git_repo_cloned",
                    extra={"repo": repo_full_name, "path": str(repo_path)},
                )
                return repo_path

            repo = Repo(repo_path)
            repo.git.clean("-fd")
            origin = repo.remotes.origin
            origin.fetch(env=env)
            target_branch = base_branch or self._resolve_default_branch(repo)
            repo.git.checkout(target_branch)
            repo.git.reset("--hard", f"origin/{target_branch}")
            _LOGGER.info(
                "git_repo_refreshed",
                extra={"repo": repo_full_name, "branch": target_branch},
            )
            return repo_path
        except GitCommandError as exc:
            safe_msg = self._redact_text(str(exc))
            _LOGGER.error(
                "git_clone_or_refresh_failed",
                extra={"repo": repo_full_name, "error": safe_msg},
            )
            raise GitHubToolError(f"Git operation failed for '{repo_full_name}': {safe_msg}") from exc

    @staticmethod
    def _resolve_default_branch(repo: Repo) -> str:
        try:
            origin_head = repo.refs["origin/HEAD"].reference
            return origin_head.remote_head
        except Exception:  # noqa: BLE001
            pass
        for candidate in ("main", "master"):
            if candidate in {h.name for h in repo.heads}:
                return candidate
        return repo.active_branch.name

    def create_feature_branch(
        self,
        repo_path: Path,
        task_slug: str,
        base_branch: str,
    ) -> str:
        """Create and check out a unique `ai/<slug>-YYYY-MM-DD` branch from `base_branch`."""
        repo = Repo(repo_path)
        existing: set[str] = {head.name for head in repo.heads}
        if "origin" in [remote.name for remote in repo.remotes]:
            for ref in repo.remotes.origin.refs:
                existing.add(ref.remote_head)

        branch_name = build_feature_branch_name(task_slug, existing_branches=existing)
        try:
            repo.git.checkout("-b", branch_name, base_branch)
        except GitCommandError as exc:
            safe_msg = self._redact_text(str(exc))
            raise GitHubToolError(f"Failed to create branch '{branch_name}': {safe_msg}") from exc
        return branch_name

    def get_changed_files(self, repo_path: Path) -> list[str]:
        """Return sorted unique relative paths of modified, staged, and untracked files."""
        repo = Repo(repo_path)
        changed: set[str] = set()

        for diff_item in repo.index.diff(None):
            path = diff_item.b_path or diff_item.a_path
            if path:
                changed.add(path.replace("\\", "/"))

        if repo.head.is_valid():
            for diff_item in repo.index.diff("HEAD"):
                path = diff_item.b_path or diff_item.a_path
                if path:
                    changed.add(path.replace("\\", "/"))

        for untracked in repo.untracked_files:
            changed.add(untracked.replace("\\", "/"))

        return sorted(changed)

    def get_diff_stats(self, repo_path: Path) -> DiffStats:
        """Compute changed files and total insertions/deletions including untracked files."""
        repo = Repo(repo_path)
        files = self.get_changed_files(repo_path)
        insertions = 0
        deletions = 0

        if repo.head.is_valid():
            numstat_raw = repo.git.diff("--numstat", "HEAD")
        else:
            numstat_raw = repo.git.diff("--numstat")

        for line in numstat_raw.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            ins_str, del_str = parts[0], parts[1]
            if ins_str.isdigit():
                insertions += int(ins_str)
            if del_str.isdigit():
                deletions += int(del_str)

        for rel_path in repo.untracked_files:
            full_path = repo_path / rel_path
            if full_path.is_file():
                try:
                    content = full_path.read_text(encoding="utf-8", errors="replace")
                    insertions += len(content.splitlines())
                except OSError:
                    pass

        return DiffStats(files=files, insertions=insertions, deletions=deletions)

    def commit_and_push(
        self,
        repo_full_name: str,
        repo_path: Path,
        branch_name: str,
        base_branch: str,
        commit_message: str,
        sandbox_results: list[SandboxResult],
        push: bool = True,
    ) -> CommitPushResult:
        """Run mandatory branch, sandbox, and secret-scan gates before committing and pushing."""
        # 1. Allowlist check
        assert_repo_allowed(repo_full_name, self.allowed_repos)

        # 2. Protected & ai/ prefix check
        assert_safe_branch(branch_name, default_branch=base_branch)

        # 3. Active git branch must match branch_name
        repo = Repo(repo_path)
        if repo.head.is_detached or repo.active_branch.name != branch_name:
            active = "HEAD(detached)" if repo.head.is_detached else repo.active_branch.name
            raise ProtectedBranchError(
                f"Active git branch '{active}' does not match target branch '{branch_name}'."
            )

        # 4. Sandbox verification gate
        if not sandbox_results or not all(result.passed for result in sandbox_results):
            raise VerificationGateError(
                "Commit/push blocked: non-empty passing Docker sandbox results are required."
            )

        # 5. Non-empty diff check
        changed_files = self.get_changed_files(repo_path)
        if not changed_files:
            raise GitHubToolError("No changes to commit")

        # 6. Secret scanner gate BEFORE staging/committing/pushing
        findings = scan_files(repo_path, changed_files)
        if has_secrets(findings):
            _LOGGER.warning(
                "secret_scan_blocked_commit",
                extra={
                    "repo": repo_full_name,
                    "branch": branch_name,
                    "findings_count": len(findings),
                },
            )
            raise SecretDetectedError(findings)

        # 7. Stage, commit, and optionally push
        try:
            repo.git.add(A=True)
            author = Actor(self.author_name, self.author_email)
            commit = repo.index.commit(commit_message, author=author, committer=author)
            commit_sha = commit.hexsha

            if push:
                origin = repo.remotes.origin
                remote_urls = list(origin.urls)
                url = remote_urls[0] if remote_urls else ""
                env = self._auth_env_for_url(url)
                repo.git.push("--set-upstream", "origin", branch_name, env=env)
        except GitCommandError as exc:
            safe_msg = self._redact_text(str(exc))
            _LOGGER.error(
                "git_commit_or_push_failed",
                extra={"repo": repo_full_name, "branch": branch_name, "error": safe_msg},
            )
            raise GitHubToolError(f"Git commit/push failed: {safe_msg}") from exc

        _LOGGER.info(
            "git_commit_push_succeeded",
            extra={
                "repo": repo_full_name,
                "branch": branch_name,
                "commit_sha": commit_sha,
                "pushed": push,
                "changed_files_count": len(changed_files),
            },
        )
        return CommitPushResult(
            repo_full_name=repo_full_name,
            branch_name=branch_name,
            commit_sha=commit_sha,
            changed_files=changed_files,
            pushed=push,
        )

    def init_and_push_new_repo(
        self,
        repo_full_name: str,
        local_dir: Path,
        remote_url: str,
        commit_message: str,
        sandbox_results: list[SandboxResult],
        push: bool = True,
        base_branch: str = "main",
    ) -> CommitPushResult:
        """Initialize a fresh repository and push ONLY an `ai/scaffold-*` feature branch (never main)."""
        if not sandbox_results or not all(result.passed for result in sandbox_results):
            raise VerificationGateError(
                "New repo push blocked: non-empty passing Docker sandbox results are required."
            )

        if not local_dir.is_dir():
            raise GitHubToolError(f"Scaffold directory does not exist: {local_dir}")

        all_files = sorted(
            path.relative_to(local_dir).as_posix()
            for path in local_dir.rglob("*")
            if path.is_file() and ".git" not in path.relative_to(local_dir).parts
        )
        if not all_files:
            raise GitHubToolError("No scaffold files to commit")

        findings = scan_files(local_dir, all_files)
        if has_secrets(findings):
            raise SecretDetectedError(findings)

        repo_slug = repo_full_name.split("/")[-1]
        branch_name = build_feature_branch_name(f"scaffold-{repo_slug}")
        assert_safe_branch(branch_name, default_branch=base_branch)

        try:
            repo = Repo.init(local_dir, initial_branch=branch_name)
            if "origin" in [r.name for r in repo.remotes]:
                repo.delete_remote("origin")
            origin = repo.create_remote("origin", remote_url)

            env = self._auth_env_for_url(remote_url)
            author = Actor(self.author_name, self.author_email)

            if push:
                # If the remote already has `base_branch` (auto_init=True), base our feature branch on it
                try:
                    origin.fetch(base_branch, env=env)
                    remote_ref = f"origin/{base_branch}"
                    if remote_ref in [ref.name for ref in origin.refs]:
                        scaffold_snapshot = {
                            rel: (local_dir / rel).read_bytes() for rel in all_files
                        }
                        repo.git.checkout("-B", branch_name, remote_ref)
                        for rel, data in scaffold_snapshot.items():
                            dest = local_dir / rel
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            dest.write_bytes(data)
                except GitCommandError:
                    pass

            repo.git.add(A=True)
            commit = repo.index.commit(commit_message, author=author, committer=author)
            commit_sha = commit.hexsha

            if push:
                repo.git.push("--set-upstream", "origin", branch_name, env=env)
        except GitCommandError as exc:
            safe_msg = self._redact_text(str(exc))
            raise GitHubToolError(f"Failed to push new repository '{repo_full_name}': {safe_msg}") from exc

        _LOGGER.info(
            "git_new_repo_pushed",
            extra={
                "repo": repo_full_name,
                "branch": branch_name,
                "commit_sha": commit_sha,
                "pushed": push,
                "files_count": len(all_files),
            },
        )
        return CommitPushResult(
            repo_full_name=repo_full_name,
            branch_name=branch_name,
            commit_sha=commit_sha,
            changed_files=all_files,
            pushed=push,
        )
