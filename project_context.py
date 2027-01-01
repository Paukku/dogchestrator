"""Collects the facts about the target project that every agent needs."""

import os
import posixpath
import re
from pathlib import Path

IGNORED_DIRS = {".git", ".venv", "node_modules", "dist", "__pycache__"}
MAX_FILES = 200
CODE_ENDINGS = (".ts", ".tsx")
TEST_ENDINGS = (".test.ts", ".test.tsx")

# About 12000 tokens. With the default NUM_CTX, a plan, earlier tests or code
# and a long answer still fit.
MAX_SOURCE_LENGTH = 36000

# An agent may have to return every test file that it sees, and the answer has
# room for about 24000 characters.
MAX_TEST_LENGTH = 12000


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
    """Return the TypeScript files in src/ by relative path."""
    return {
        name: (project_dir / name).read_text(encoding="utf-8")
        for name in list_files(project_dir)
        if name.startswith("src/") and name.endswith(CODE_ENDINGS)
    }


def choose_sources(
    sources: dict[str, str], task: str, error: str = "", max_length: int | None = None
) -> dict[str, str]:
    """Return the files that an agent sees in full, the most useful first.

    task is everything known about the task: the requirement and the plan.
    Files named in the error of the previous attempt come before all others.
    """
    if max_length is None:
        max_length = MAX_SOURCE_LENGTH
    named = {path for path in sources if _is_named(path, sources[path], task)}
    # What the named files use, and what may break when they change.
    used = set(named)
    while more := {i for path in used for i in _imports(path, sources)} - used:
        used |= more
    users = {path for path in sources if named & _imports(path, sources)}

    def rank(path: str) -> int:
        code = _tested_file(path)
        if path in error:
            return 0
        if path in named or code in named:
            return 1
        if path in used or "export interface" in sources[path]:
            return 2
        return 3 if path in users or code in users else 4

    chosen = {}
    length = {True: 0, False: 0}
    for path in sorted(sources, key=lambda path: (rank(path), path)):
        is_test = path.endswith(TEST_ENDINGS)
        size = len(sources[path])
        fits = sum(length.values()) + size <= max_length
        if fits and (not is_test or length[True] + size <= MAX_TEST_LENGTH):
            chosen[path] = sources[path]
            length[is_test] += size
    return chosen


def _is_named(path: str, content: str, text: str) -> bool:
    exports = re.findall(
        r"^export (?:function|const|class|interface|type) (\w+)", content, re.M
    )
    return path in text or any(
        re.search(rf"\b{name}\b", text) for name in exports
    )


def _tested_file(path: str) -> str:
    return path.replace(".test.", ".")


def _imports(path: str, sources: dict[str, str]) -> set[str]:
    folder = posixpath.dirname(path)
    modules = re.findall(r"from\s+['\"](\.[^'\"]*)['\"]", sources[path])
    paths = {
        posixpath.normpath(posixpath.join(folder, module)) + ending
        for module in modules
        for ending in CODE_ENDINGS
    }
    return paths & sources.keys()


def _list_exports(content: str) -> str:
    """Return the first lines of exported things and the props of components."""
    props = re.findall(r"^interface \w+Props \{.*?^\}", content, re.M | re.S)
    exports = re.findall(r"^export .*?(?= \{$| =>|$)", content, re.M)
    return "\n".join(props + exports)


def load_project_context(
    project_dir: Path,
    task: str = "",
    error: str = "",
    skip: frozenset[str] = frozenset(),
    max_length: int | None = None,
) -> tuple[str, set[str]]:
    """Return the facts about the project for a prompt.

    Also returns the paths of the files that are shown in full: agents may not
    replace others. skip names files that the agent gets in another way.
    """
    project_file = project_dir / "PROJECT.md"
    if not project_file.is_file():
        raise FileNotFoundError(f"PROJECT.md not found in {project_dir}")

    files = list_files(project_dir)
    listing = "\n".join(f"- {name}" for name in files[:MAX_FILES])
    if len(files) > MAX_FILES:
        listing += f"\n- ... and {len(files) - MAX_FILES} more files"

    description = project_file.read_text(encoding="utf-8").strip()
    context = f"{description}\n\n## Existing files\n{listing}"

    sources = {
        path: content
        for path, content in read_sources(project_dir).items()
        if path not in skip
    }
    shown = choose_sources(sources, task, error, max_length)
    if shown:
        context += f"\n\n## Contents of existing files\n{_format(shown)}"

    others = {
        path: _list_exports(content)
        for path, content in sources.items()
        if path not in shown and not path.endswith(TEST_ENDINGS)
    }
    if others:
        context += (
            "\n\n## Other existing code\nOnly what these files export is shown. "
            f"Use it, but do not return these files.\n{_format(others)}"
        )
    return context, set(shown)


def _format(files: dict[str, str]) -> str:
    return "\n\n".join(
        f"### {name}\n```ts\n{content.strip()}\n```"
        for name, content in files.items()
    )
