"""Reject tracked local data, credentials, and generated files before publishing."""

import subprocess
from collections import Counter
from pathlib import PurePosixPath

LOCAL_DIRECTORIES = {
    ".aws", ".cache", ".ci-output", ".codex", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".venv", ".vscode", "__pycache__", "backups", "build", "dist", "htmlcov", "models", "node_modules",
    "playwright-report", "postgres_data", "test-results", "uploads", "venv",
}
LOCAL_SUFFIXES = {
    ".dump", ".gguf", ".key", ".log", ".pdf", ".pem", ".pfx", ".pyc", ".pyd",
    ".pyo", ".safetensors", ".sqlite", ".sqlite3", ".tmp",
}


def category(path: str) -> str | None:
    parts = PurePosixPath(path.lower()).parts
    name = parts[-1]
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "local environment files"
    if parts[:2] == ("evaluation", "reports") or parts[0] in {"data", "portfolio-notes.md"}:
        return "local data or generated reports"
    if LOCAL_DIRECTORIES.intersection(parts[:-1]) or name == ".coverage":
        return "local tool or build artifacts"
    if PurePosixPath(name).suffix in LOCAL_SUFFIXES or ".sqlite-" in name:
        return "private or generated file types"
    return None


def main() -> int:
    tracked = subprocess.check_output(["git", "ls-files", "-z"]).decode("utf-8", errors="surrogateescape")
    violations = Counter(result for path in tracked.split("\0") if path and (result := category(path)))
    for name, count in sorted(violations.items()):
        print(f"{name}: {count} tracked")
    if violations:
        print("Review these paths in your local Git index. Filenames are omitted from CI logs.")
        return 1
    print("No tracked paths matched the local-data policy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
