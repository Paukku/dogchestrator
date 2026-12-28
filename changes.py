"""Shows a person what a generated file would change in the project."""

import difflib
import re
from pathlib import Path

from schemas.task_result import SourceFile


def _read_old(file: SourceFile, project_dir: Path) -> str | None:
    path = project_dir / file.path
    return path.read_text(encoding="utf-8") if path.is_file() else None


def describe_change(file: SourceFile, project_dir: Path) -> str:
    """Return the whole file if it is new, otherwise only the changed lines."""
    old = _read_old(file, project_dir)
    if old is None:
        return f"--- {file.path} (new) ---\n{file.content}"

    diff = list(
        difflib.unified_diff(
            old.splitlines(), file.content.splitlines(), lineterm=""
        )
    )
    # The first two lines are file headers, which the title replaces.
    changes = "\n".join(diff[2:]) or "No changes."
    return f"--- {file.path} (changed: - old, + new) ---\n{changes}"


def find_removed_tests(file: SourceFile, project_dir: Path) -> list[str]:
    """Return names of existing tests that the new version does not have."""
    old = _read_old(file, project_dir) or ""
    pattern = r"\b(?:it|test)\(\s*(['\"`])(.+?)\1"
    new_names = {name for _, name in re.findall(pattern, file.content)}
    return [
        name for _, name in re.findall(pattern, old) if name not in new_names
    ]
