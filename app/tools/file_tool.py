import os
import stat

from pathlib import Path
from datetime import datetime


PROJECT_ROOT = Path(__file__).resolve().parents[2]

MAX_READ_CHARS = 4000
MAX_RESULTS = 40
MAX_SCAN = 3000

BLOCKED_NAMES = {
    "venv",
    ".venv",
    ".git",
    ".env",
    "__pycache__",
    "node_modules",
    "secrets",
    "credentials",
    "passwords",
}

ALLOWED_EXTENSIONS = {
    ".py",
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".yaml",
    ".yml",
    ".html",
    ".css",
    ".js",
    ".ts",
    ".cpp",
    ".c",
    ".h",
}


def is_blocked(name):
    name = name.lower()

    return (
        name.startswith(".")
        or name in BLOCKED_NAMES
        or any(
            word in name
            for word in (
                "secret",
                "password",
                "credential",
                "token",
                "api_key",
            )
        )
    )


def safe_path(relative_path="."):
    if not isinstance(relative_path, str):
        raise ValueError("Path must be a string.")

    path = Path(relative_path)

    if path.is_absolute() or path.anchor:
        raise PermissionError(
            "Absolute paths are not allowed."
        )

    current = PROJECT_ROOT

    for part in path.parts:
        if (
            part == ".."
            or ":" in part
            or part.endswith((" ", "."))
            or is_blocked(part)
        ):
            raise PermissionError(
                f"Access denied: {part}"
            )

        current = current / part

        info = current.lstat()

        if current.is_symlink() or (
            getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise PermissionError(
                "Links and junctions are not allowed."
            )

    resolved = current.resolve()

    if not resolved.is_relative_to(PROJECT_ROOT):
        raise PermissionError(
            "Path is outside the project."
        )

    return resolved


def allowed_file(path):
    return (
        path.is_file()
        and path.suffix.lower() in ALLOWED_EXTENSIONS
    )


def list_files(path="."):
    try:
        folder = safe_path(path)

        if not folder.is_dir():
            return "Error: Not a directory."

        results = []

        for item in folder.iterdir():
            if len(results) >= MAX_RESULTS:
                break

            relative = item.relative_to(PROJECT_ROOT)

            try:
                checked = safe_path(str(relative))

                if checked.is_dir():
                    results.append(
                        f"[Folder] {relative}"
                    )

                elif allowed_file(checked):
                    results.append(
                        f"[File] {relative}"
                    )

            except (OSError, ValueError):
                continue

        return "\n".join(sorted(results)) or (
            "No accessible files found."
        )

    except Exception as error:
        return f"File access error: {error}"


def read_file(path):
    try:
        file_path = safe_path(path)

        if not allowed_file(file_path):
            return "Error: Unsupported file type."

        with file_path.open(
            "r",
            encoding="utf-8",
            errors="replace",
        ) as file:
            content = file.read(MAX_READ_CHARS + 1)

        if len(content) > MAX_READ_CHARS:
            content = (
                content[:MAX_READ_CHARS]
                + "\n\n[Content truncated]"
            )

        return (
            f"File: {file_path.name}\n"
            f"--- FILE CONTENT ---\n"
            f"{content}\n"
            f"--- END FILE CONTENT ---"
        )

    except Exception as error:
        return f"File access error: {error}"


def search_files(query, path="."):
    try:
        if not isinstance(query, str):
            return "Error: Query must be a string."

        query = query.strip().lower()

        if not query:
            return "Error: Empty search query."

        folder = safe_path(path)

        if not folder.is_dir():
            return "Error: Not a directory."

        results = []
        scanned = 0

        for root, dirs, files in os.walk(
            folder,
            followlinks=False,
        ):
            safe_dirs = []

            for name in dirs:
                relative = (
                    Path(root) / name
                ).relative_to(PROJECT_ROOT)

                try:
                    safe_path(str(relative))
                    safe_dirs.append(name)

                except (OSError, ValueError):
                    continue

            dirs[:] = safe_dirs

            for name in files:
                scanned += 1

                if scanned > MAX_SCAN:
                    return (
                        "\n".join(results)
                        + "\n[Search limit reached]"
                    )

                if query not in name.lower():
                    continue

                relative = (
                    Path(root) / name
                ).relative_to(PROJECT_ROOT)

                try:
                    checked = safe_path(
                        str(relative)
                    )

                    if allowed_file(checked):
                        results.append(str(relative))

                except (OSError, ValueError):
                    continue

                if len(results) >= MAX_RESULTS:
                    return (
                        "\n".join(results)
                        + "\n[Result limit reached]"
                    )

        return "\n".join(results) or (
            "No matching files found."
        )

    except Exception as error:
        return f"Search error: {error}"


def file_info(path):
    try:
        file_path = safe_path(path)

        if not allowed_file(file_path):
            return "Error: Unsupported file type."

        information = file_path.stat()

        modified = datetime.fromtimestamp(
            information.st_mtime
        ).astimezone()

        return (
            f"Name: {file_path.name}\n"
            f"Path: "
            f"{file_path.relative_to(PROJECT_ROOT)}\n"
            f"Size: {information.st_size} bytes\n"
            f"Extension: {file_path.suffix}\n"
            f"Modified: "
            f"{modified.strftime('%Y-%m-%d %H:%M:%S')}"
        )

    except Exception as error:
        return f"File access error: {error}"