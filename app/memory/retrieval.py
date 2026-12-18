"""Relevant-file retrieval so DevAgent never sends entire repositories to the LLM."""

import re

from app.exceptions import DevAgentError
from app.tools.filesystem import WorkspaceFileManager

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{1,}")


def extract_query_keywords(text: str) -> list[str]:
    """Extract lowercase technical keywords from a user request."""
    stop = {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "add",
        "fix",
        "update",
        "create",
        "make",
        "please",
    }
    seen: set[str] = set()
    keywords: list[str] = []
    for match in _TOKEN_RE.findall(text.lower()):
        if match not in stop and match not in seen:
            seen.add(match)
            keywords.append(match)
    return keywords


def select_relevant_files(
    fs: WorkspaceFileManager,
    query: str,
    *,
    max_files: int = 6,
    max_total_bytes: int = 16000,
) -> tuple[list[str], dict[str, str]]:
    """List workspace files and read only the most relevant excerpts for the query."""
    all_files = fs.list_files(".", max_entries=200)
    keywords = extract_query_keywords(query)

    scored: list[tuple[int, str]] = []
    for rel_path in all_files:
        lowered_path = rel_path.lower()
        score = sum(3 for kw in keywords if kw in lowered_path)
        if lowered_path.endswith((".py", ".md", ".yaml", ".yml", ".toml", ".json")):
            score += 1
        scored.append((score, rel_path))

    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen_paths = [path for _, path in scored[:max_files]]

    excerpts: dict[str, str] = {}
    used_bytes = 0
    for rel_path in chosen_paths:
        if used_bytes >= max_total_bytes:
            break
        remaining = max_total_bytes - used_bytes
        try:
            content = fs.read_file(rel_path, max_bytes=min(4000, remaining))
        except (DevAgentError, OSError):
            content = ""
        if not content:
            continue
        excerpts[rel_path] = content
        used_bytes += len(content.encode("utf-8"))

    return all_files, excerpts
