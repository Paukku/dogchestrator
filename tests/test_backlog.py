import subprocess

import pytest

from backlog import find_next_task, run_backlog

BACKLOG = """# Backlog

- [x] Create a dog: Add createDog.
- [ ] Play with a dog: Add playWithDog. Energy: 10 less.
- [ ] Rest a dog: Add restDog.
"""


def git(project, *arguments):
    return subprocess.run(
        ["git", *arguments],
        cwd=project,
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout


@pytest.fixture
def project(tmp_path):
    (tmp_path / "BACKLOG.md").write_text(BACKLOG, encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "dog.ts").write_text("dog", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "Start")
    return tmp_path


def test_next_task_is_the_first_open_one(project):
    task = find_next_task(project)

    assert task.title == "Play with a dog"
    assert task.requirement == "Add playWithDog. Energy: 10 less."


def test_every_task_gets_its_own_commit(project):
    def run_task(task):
        (project / "src" / f"{task.title}.ts").write_text("code")
        return True

    assert run_backlog(project, run_task, lambda task: True) == 2
    assert find_next_task(project) is None
    assert git(project, "log", "--format=%s").splitlines() == [
        "Rest a dog",
        "Play with a dog",
        "Start",
    ]
    assert git(project, "status", "--porcelain") == ""


def test_failed_task_stops_and_stays_open(project):
    tasks = []

    def run_task(task):
        tasks.append(task.title)
        return False

    assert run_backlog(project, run_task, lambda task: True) == 0
    assert tasks == ["Play with a dog"]
    assert find_next_task(project).title == "Play with a dog"


def test_declined_commit_stops_but_keeps_the_work(project):
    assert run_backlog(project, lambda task: True, lambda task: False) == 1
    assert find_next_task(project).title == "Rest a dog"
    assert git(project, "log", "--format=%s").splitlines() == ["Start"]


def test_uncommitted_changes_prevent_the_run(project):
    (project / "src" / "dog.ts").write_text("changed")

    with pytest.raises(RuntimeError, match="uncommitted changes"):
        run_backlog(project, lambda task: True, lambda task: True)
