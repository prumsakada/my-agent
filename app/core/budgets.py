"""Backend execution and resource budget enforcement."""

import time
from dataclasses import dataclass, field

from app.config import Settings
from app.exceptions import BudgetExceededError


@dataclass
class TaskBudgetGuard:
    """Enforces runtime, revision, file-change, and patch-size limits in backend code."""

    max_duration_seconds: int
    max_revision_cycles: int
    max_changed_files: int
    max_patch_size_bytes: int
    started_monotonic: float = field(default_factory=time.monotonic)
    revision_cycles_used: int = 0

    @classmethod
    def from_settings(cls, settings: Settings) -> "TaskBudgetGuard":
        return cls(
            max_duration_seconds=settings.max_task_duration_seconds,
            max_revision_cycles=settings.max_developer_revision_cycles,
            max_changed_files=settings.max_changed_files,
            max_patch_size_bytes=settings.max_patch_size_bytes,
        )

    def check_elapsed(self) -> None:
        elapsed = time.monotonic() - self.started_monotonic
        if elapsed > self.max_duration_seconds:
            raise BudgetExceededError(
                f"Task exceeded maximum execution time ({int(elapsed)}s > "
                f"{self.max_duration_seconds}s).",
                details={
                    "elapsed_seconds": int(elapsed),
                    "max_duration_seconds": self.max_duration_seconds,
                },
            )

    def consume_revision_cycle(self) -> int:
        self.revision_cycles_used += 1
        if self.revision_cycles_used > self.max_revision_cycles:
            raise BudgetExceededError(
                f"Exceeded maximum developer revision cycles "
                f"({self.revision_cycles_used} > {self.max_revision_cycles}).",
                details={
                    "revision_cycles_used": self.revision_cycles_used,
                    "max_revision_cycles": self.max_revision_cycles,
                },
            )
        return self.revision_cycles_used

    def check_patch_limits(self, *, changed_files_count: int, patch_bytes: int) -> None:
        if changed_files_count > self.max_changed_files:
            raise BudgetExceededError(
                f"Proposed change touches {changed_files_count} files, "
                f"exceeding MAX_CHANGED_FILES={self.max_changed_files}.",
                details={
                    "changed_files": changed_files_count,
                    "max_changed_files": self.max_changed_files,
                },
            )
        if patch_bytes > self.max_patch_size_bytes:
            raise BudgetExceededError(
                f"Proposed patch size ({patch_bytes} bytes) exceeds "
                f"MAX_PATCH_SIZE_BYTES={self.max_patch_size_bytes}.",
                details={
                    "patch_bytes": patch_bytes,
                    "max_patch_size_bytes": self.max_patch_size_bytes,
                },
            )
