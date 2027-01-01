"""Collects the facts about the target project that every agent needs."""

import os
from pathlib import Path

IGNORED_DIRS = {".git", ".venv", "node_modules", "dist", "__pycache__"}
MAX_FILES = 200

# About 12000 tokens. With the default NUM_CTX, a plan, earlier tests or code
# and a long answer still fit.
MAX_SOURCE_LENGTH = 36000


def list_files(project_dir: Path) -> list[str]:
    """List project files as relative paths, without ignored folders."""
    files = []
    for folder, dirs, names in os.walk(project_dir):
        dirs[:] = [name for name in dirs if name not in IGNORED_DIRS]
        for name in names:
            if name == ".env":
                continue
            path = Path(folder) / name
            files.append(path.relative_to(project_dir).as_posix())
    return sorted(files)


def read_sources(project_dir: Path) -> dict[str, str]:
    """Return the source files that agents see in full, by relative path.

    Files that do not fit are left out. Agents may not replace those.
    """
    sources = {}
    length = 0
    for name in list_files(project_dir):
        if not (name.startswith("src/") and name.endswith(".ts")):
            continue
        content = (project_dir / name).read_text(encoding="utf-8")
        if length + len(content) <= MAX_SOURCE_LENGTH:
            sources[name] = content
            length += len(content)
    return sources


def find_hidden_files(project_dir: Path) -> list[str]:
    """Return the source files that did not fit, so agents cannot see them."""
    sources = read_sources(project_dir)
    return [
        name
        for name in list_files(project_dir)
        if name.startswith("src/")
        and name.endswith(".ts")
        and name not in sources
    ]


def load_project_context(project_dir: Path) -> str:
    """Return PROJECT.md, the file list and the sources for a prompt."""
    project_file = project_dir / "PROJECT.md"
    if not project_file.is_file():
        raise FileNotFoundError(f"PROJECT.md not found in {project_dir}")

    files = list_files(project_dir)
    listing = "\n".join(f"- {name}" for name in files[:MAX_FILES])
    if len(files) > MAX_FILES:
        listing += f"\n- ... and {len(files) - MAX_FILES} more files"

    description = project_file.read_text(encoding="utf-8").strip()
    context = f"{description}\n\n## Existing files\n{listing}"

    sources = read_sources(project_dir)
    if sources:
        contents = "\n\n".join(
            f"### {name}\n```ts\n{content.strip()}\n```"
            for name, content in sources.items()
        )
        context += f"\n\n## Contents of existing files\n{contents}"
    return context
