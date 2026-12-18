"""Read-only Git workspace inspection (status and diff only; never commit/push/merge)."""

import shutil
import subprocess
from pathlib import Path

from app.exceptions import ConfigurationError


class GitWorkspaceClient:
    """Provides strictly read-only Git inspection inside a registered project directory."""

    def __init__(
        self,
        root_path: str | Path,
        *,
        timeout_seconds: int = 15,
        max_output_bytes: int = 20480,
    ) -> None:
        self.root = Path(root_path).expanduser().resolve()
        if not self.root.exists() or not self.root.is_dir():
            raise ConfigurationError(f"Workspace path does not exist: {self.root}")
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes

    def _run_readonly_git(self, args: list[str]) -> str:
        git_bin = shutil.which("git")
        if git_bin is None:
            return "(git executable not available)"
        try:
            proc = subprocess.run(  # noqa: S603
                [git_bin, *args],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except FileNotFoundError:
            return "(git executable not available)"
        except subprocess.TimeoutExpired:
            return "(git command timed out)"

        if proc.returncode != 0:
            stderr = proc.stderr.strip()
            if "not a git repository" in stderr.lower():
                return "(workspace is not a git repository)"
            return f"(git error: {stderr[:500]})"

        output = proc.stdout
        if len(output.encode("utf-8")) > self.max_output_bytes:
            encoded = output.encode("utf-8")[: self.max_output_bytes]
            return encoded.decode("utf-8", errors="replace") + "\n...[TRUNCATED]"
        return output

    def status(self) -> str:
        """Return short porcelain git status."""
        out = self._run_readonly_git(["status", "--porcelain"])
        return out.strip() or "(clean working tree)"

    def diff(self, relative_path: str | None = None) -> str:
        """Return unstaged git diff (optionally scoped to a safe relative path)."""
        args = ["diff"]
        if relative_path:
            if ".." in Path(relative_path).parts or Path(relative_path).is_absolute():
                raise ConfigurationError(f"Invalid relative path for git diff: {relative_path}")
            args.extend(["--", relative_path])
        out = self._run_readonly_git(args)
        return out.strip() or "(no unstaged git diff)"
