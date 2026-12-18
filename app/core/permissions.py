"""Centralized permission, sensitive-file, and human-approval policy enforcement."""

from fnmatch import fnmatch
from pathlib import PurePosixPath

from app.exceptions import ApprovalRequiredError, SecurityViolationError

ALLOWED_TOOLS: frozenset[str] = frozenset(
    {
        "list_files",
        "read_file",
        "write_file",
        "apply_patch",
        "git_status",
        "git_diff",
        "run_tests",
        "run_linter",
    }
)

AGENT_TOOL_MATRIX: dict[str, frozenset[str]] = {
    "manager": frozenset({"list_files", "git_status"}),
    "architect": frozenset({"list_files", "read_file", "git_status", "git_diff"}),
    "developer": frozenset(
        {"list_files", "read_file", "write_file", "apply_patch", "git_status", "git_diff"}
    ),
    "tester": frozenset({"list_files", "read_file", "run_tests", "run_linter", "git_status"}),
    "security": frozenset({"list_files", "read_file", "git_status", "git_diff"}),
    "reviewer": frozenset({"list_files", "read_file", "git_status", "git_diff"}),
}

SENSITIVE_FILE_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.crt",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    "*credentials*",
    "*secret*",
    ".git/config",
    ".npmrc",
    ".pypirc",
    ".netrc",
)

# Files/actions that require explicit human approval before modification
APPROVAL_REQUIRED_PATH_PATTERNS: tuple[str, ...] = (
    "pyproject.toml",
    "requirements*.txt",
    "uv.lock",
    "poetry.lock",
    "package.json",
    "package-lock.json",
    "Dockerfile",
    "Dockerfile.*",
    "compose.yaml",
    "compose.yml",
    "docker-compose*.yml",
    "docker-compose*.yaml",
    ".github/workflows/*",
    ".gitlab-ci.yml",
    "terraform/*",
    "k8s/*",
)

FORBIDDEN_CONSEQUENTIAL_ACTIONS: frozenset[str] = frozenset(
    {
        "git_push",
        "git_merge",
        "git_commit",
        "deploy",
        "publish_release",
        "run_shell",
        "delete_project_data",
    }
)


def is_sensitive_path(relative_path: str) -> bool:
    """Return True if the relative workspace path matches a sensitive file pattern."""
    normalized = PurePosixPath(relative_path.replace("\\", "/"))
    parts = normalized.parts
    basename = normalized.name
    for pattern in SENSITIVE_FILE_PATTERNS:
        if fnmatch(basename, pattern) or fnmatch(str(normalized), pattern):
            return True
        if any(fnmatch(part, pattern) for part in parts):
            return True
    return False


def requires_human_approval(relative_path: str, action: str = "modify") -> bool:
    """Return True if modifying or deleting this path requires human approval."""
    if action in {"delete", "dependency_change", "cicd_change", "deploy_change", "custom_command"}:
        return True
    normalized = PurePosixPath(relative_path.replace("\\", "/"))
    basename = normalized.name
    for pattern in APPROVAL_REQUIRED_PATH_PATTERNS:
        if fnmatch(str(normalized), pattern) or fnmatch(basename, pattern):
            return True
    return False


class PermissionPolicy:
    """Backend policy evaluator; LLM outputs can never override these checks."""

    @staticmethod
    def assert_tool_allowed(agent_name: str, tool_name: str) -> None:
        if tool_name in FORBIDDEN_CONSEQUENTIAL_ACTIONS or tool_name not in ALLOWED_TOOLS:
            raise SecurityViolationError(
                f"Tool '{tool_name}' is not permitted by DevAgent security policy.",
                details={"agent": agent_name, "tool": tool_name},
            )
        allowed_for_agent = AGENT_TOOL_MATRIX.get(agent_name.lower(), frozenset())
        if tool_name not in allowed_for_agent:
            raise SecurityViolationError(
                f"Agent '{agent_name}' is not authorized to invoke tool '{tool_name}'.",
                details={"agent": agent_name, "tool": tool_name},
            )

    @staticmethod
    def assert_path_accessible(relative_path: str, *, write: bool = False) -> None:
        if is_sensitive_path(relative_path):
            raise SecurityViolationError(
                f"Access to sensitive file '{relative_path}' is blocked.",
                details={"path": relative_path, "write": write},
            )

    @staticmethod
    def assert_write_authorized(
        relative_path: str,
        *,
        action: str = "modify",
        human_approved: bool = False,
    ) -> None:
        PermissionPolicy.assert_path_accessible(relative_path, write=True)
        if requires_human_approval(relative_path, action=action) and not human_approved:
            raise ApprovalRequiredError(
                f"Action '{action}' on '{relative_path}' requires explicit human approval.",
                details={"path": relative_path, "action": action},
            )
