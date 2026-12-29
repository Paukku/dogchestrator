"""Works through the tasks in the target project's BACKLOG.md."""

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

BACKLOG_FILE = "BACKLOG.md"
PROTECTED_BRANCHES = {"main", "master"}
OPEN_TASK = re.compile(r"^- \[ \] (?P<title>[^:\n]+): (?P<requirement>.+)$", re.M)


@dataclass
class Task:
    title: str
    requirement: str
    line: str


def find_next_task(project_dir: Path) -> Task | None:
    """Return the first open task, or None if everything is done."""
    text = (project_dir / BACKLOG_FILE).read_text(encoding="utf-8")
    match = OPEN_TASK.search(text)
    if match is None:
        return None
    return Task(match["title"], match["requirement"].strip(), match[0])


def mark_done(project_dir: Path, task: Task) -> None:
    path = project_dir / BACKLOG_FILE
    text = path.read_text(encoding="utf-8")
    done = task.line.replace("- [ ]", "- [x]", 1)
    path.write_text(text.replace(task.line, done, 1), encoding="utf-8")


def run_backlog(project_dir: Path, run_task, approve_commit) -> int:
    """Run open tasks in order and return how many were completed.

    Stops at the first task that does not pass, because later tasks may need
    it, and when a commit is declined, so that tasks never get mixed up.
    Commits never go to main: the first one creates a new branch if needed.
    """
    if _git(project_dir, "status", "--porcelain"):
        raise RuntimeError(
            f"{project_dir} has uncommitted changes. Commit them first."
        )

    completed = 0
    while task := find_next_task(project_dir):
        if not run_task(task):
            break

        mark_done(project_dir, task)
        completed += 1

        if not approve_commit(task):
            break
        _leave_main(project_dir)
        _git(project_dir, "add", "src", BACKLOG_FILE)
        _git(project_dir, "commit", "-m", task.title, "-m", task.requirement)
    return completed


def current_branch(project_dir: Path) -> str:
    return _git(project_dir, "branch", "--show-current")


def _leave_main(project_dir: Path) -> None:
    if current_branch(project_dir) in PROTECTED_BRANCHES:
        name = f"agents/{datetime.now():%Y-%m-%d-%H%M%S}"
        # Uncommitted changes follow along to the new branch.
        _git(project_dir, "switch", "-c", name)


def _git(project_dir: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=project_dir,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()
