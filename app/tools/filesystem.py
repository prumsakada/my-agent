"""Safe workspace filesystem operations with path-traversal, symlink, and secret guards."""

import difflib
import os
from pathlib import Path

from app.core.permissions import PermissionPolicy, is_sensitive_path
from app.exceptions import ConfigurationError, NotFoundError, SecurityViolationError

_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
    }
)


class WorkspaceFileManager:
    """Restricts all file listing, reads, writes, and patches to a registered workspace."""

    def __init__(self, root_path: str | Path, *, max_output_bytes: int = 20480) -> None:
        self.root = Path(root_path).expanduser().resolve()
        if not self.root.exists() or not self.root.is_dir():
            raise ConfigurationError(f"Workspace root does not exist: {self.root}")
        self.max_output_bytes = max_output_bytes

    def resolve_safe_path(self, relative_path: str, *, write: bool = False) -> tuple[Path, str]:
        """Resolve a relative path safely inside self.root, blocking traversal and symlinks."""
        if not relative_path or "\x00" in relative_path:
            raise SecurityViolationError("Invalid empty or null-byte file path.")

        candidate_rel = Path(relative_path)
        if candidate_rel.is_absolute():
            raise SecurityViolationError(
                f"Absolute paths are forbidden: {relative_path}",
                details={"path": relative_path},
            )

        if ".." in candidate_rel.parts:
            raise SecurityViolationError(
                f"Path traversal ('..') is forbidden: {relative_path}",
                details={"path": relative_path},
            )

        joined = self.root / candidate_rel
        # Check every existing ancestor and target for symlink escapes
        current = self.root
        for part in candidate_rel.parts:
            current = current / part
            if current.is_symlink():
                resolved_link = current.resolve()
                if not resolved_link.is_relative_to(self.root):
                    raise SecurityViolationError(
                        f"Symlink escape outside workspace blocked: {relative_path}",
                        details={"path": relative_path},
                    )

        resolved = joined.resolve()
        if not resolved.is_relative_to(self.root):
            raise SecurityViolationError(
                f"Path resolves outside workspace boundary: {relative_path}",
                details={"path": relative_path},
            )

        normalized_rel = resolved.relative_to(self.root).as_posix()
        PermissionPolicy.assert_path_accessible(normalized_rel, write=write)
        return resolved, normalized_rel

    def list_files(self, subdir: str = ".", *, max_entries: int = 200) -> list[str]:
        """List non-sensitive files within the workspace."""
        if subdir in {"", "."}:
            target_dir = self.root
        else:
            target_dir, _ = self.resolve_safe_path(subdir, write=False)
            if not target_dir.is_dir():
                raise NotFoundError(f"Directory not found: {subdir}")

        collected: list[str] = []
        for dirpath, dirnames, filenames in os.walk(target_dir, followlinks=False):
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in _IGNORED_DIRS and not (Path(dirpath) / d).is_symlink()
            )
            for fname in sorted(filenames):
                full_path = Path(dirpath) / fname
                if full_path.is_symlink():
                    continue
                rel = full_path.relative_to(self.root).as_posix()
                if is_sensitive_path(rel):
                    continue
                collected.append(rel)
                if len(collected) >= max_entries:
                    return collected
        return collected

    def read_file(self, relative_path: str, *, max_bytes: int | None = None) -> str:
        """Read a UTF-8 workspace file safely up to max_output_bytes."""
        target, _ = self.resolve_safe_path(relative_path, write=False)
        if not target.exists() or not target.is_file():
            raise NotFoundError(f"File not found: {relative_path}")

        limit = min(max_bytes or self.max_output_bytes, self.max_output_bytes)
        raw = target.read_bytes()
        truncated = len(raw) > limit
        text = raw[:limit].decode("utf-8", errors="replace")
        if truncated:
            text += f"\n...[TRUNCATED at {limit} bytes]"
        return text

    def generate_unified_diff(self, relative_path: str, new_content: str) -> str:
        """Compute a unified diff for a proposed file change without modifying disk."""
        target, rel = self.resolve_safe_path(relative_path, write=True)
        old_lines: list[str] = []
        if target.exists() and target.is_file():
            old_lines = target.read_text(encoding="utf-8", errors="replace").splitlines(
                keepends=True
            )
        new_lines = new_content.splitlines(keepends=True)
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
        return "".join(diff)

    def write_file(
        self,
        relative_path: str,
        content: str,
        *,
        human_approved: bool = False,
    ) -> str:
        """Write file content after validating path and human-approval policy."""
        target, rel = self.resolve_safe_path(relative_path, write=True)
        PermissionPolicy.assert_write_authorized(
            rel, action="modify", human_approved=human_approved
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        diff_text = self.generate_unified_diff(rel, content)
        target.write_text(content, encoding="utf-8")
        return diff_text

    def apply_patch(
        self,
        relative_path: str,
        old_snippet: str,
        new_snippet: str,
        *,
        human_approved: bool = False,
    ) -> str:
        """Apply an exact single-occurrence replacement patch safely."""
        target, rel = self.resolve_safe_path(relative_path, write=True)
        PermissionPolicy.assert_write_authorized(
            rel, action="modify", human_approved=human_approved
        )
        if not target.exists() or not target.is_file():
            raise NotFoundError(f"Cannot patch missing file: {rel}")

        current = target.read_text(encoding="utf-8", errors="replace")
        occurrences = current.count(old_snippet)
        if occurrences == 0:
            raise ConfigurationError(f"Patch target snippet not found in {rel}.")
        if occurrences > 1:
            raise ConfigurationError(
                f"Patch target snippet matched {occurrences} times in {rel}; must be unique."
            )

        updated = current.replace(old_snippet, new_snippet, 1)
        diff_text = self.generate_unified_diff(rel, updated)
        target.write_text(updated, encoding="utf-8")
        return diff_text
