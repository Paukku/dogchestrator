"""Puts generated files into the target project and runs its tests."""

import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import config
from project_context import read_sources
from schemas.task_result import CoderResult, SourceFile, TesterResult

TIMEOUT_SECONDS = 60
MAX_ERROR_LENGTH = 4000


def find_path_problem(files: list[SourceFile], project_dir: Path) -> str:
    """Return why the files cannot be saved, or "" if they can.

    The paths come from a model, so they are not trusted. An existing file may
    be replaced only if the agents have seen what is in it.
    """
    source_dir = (project_dir / "src").resolve()
    seen = {(project_dir / name).resolve() for name in read_sources(project_dir)}
    for file in files:
        path = (project_dir / file.path).resolve()
        if not path.is_relative_to(source_dir) or path.suffix != ".ts":
            return f"{file.path} is not allowed. Use a .ts file in src/."
        if path.exists() and path not in seen:
            return f"{file.path} exists but was not shown, so it stays as it is."
    return ""


def run_tests(
    code: CoderResult,
    tests: TesterResult,
    project_dir: Path | None = None,
    timeout: int = TIMEOUT_SECONDS,
) -> str:
    """Run all tests of the project. Return "" if they pass, else the error.

    The changes stay in the project only if the tests pass. Old versions of
    replaced files are then kept in a backup folder.
    """
    if project_dir is None:
        project_dir = config.TARGET_PROJECT_DIR

    vitest = project_dir / "node_modules" / "vitest" / "vitest.mjs"
    if not vitest.is_file():
        raise FileNotFoundError(
            f"Vitest is not installed. Run npm install in {project_dir}"
        )

    files = code.files + tests.files
    problem = find_path_problem(files, project_dir)
    if problem:
        return problem

    backup = _back_up(files, project_dir)
    passed = False
    try:
        for file in files:
            path = project_dir / file.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(file.content, encoding="utf-8")

        error = _run_vitest(vitest, project_dir, timeout)
        passed = error == ""
        return error
    finally:
        if not passed:
            _restore(files, project_dir, backup)


def _back_up(files: list[SourceFile], project_dir: Path) -> Path:
    backup = config.RUNS_DIR / f"backup-{datetime.now():%Y%m%d-%H%M%S-%f}"
    for file in files:
        path = project_dir / file.path
        if path.exists():
            copy = backup / file.path
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
    return backup


def _restore(files: list[SourceFile], project_dir: Path, backup: Path) -> None:
    for file in files:
        path = project_dir / file.path
        copy = backup / file.path
        if copy.exists():
            shutil.copy2(copy, path)
        else:
            path.unlink(missing_ok=True)
    # Reached only if every file was restored.
    shutil.rmtree(backup, ignore_errors=True)


def _run_vitest(vitest: Path, project_dir: Path, timeout: int) -> str:
    try:
        # Threads end together with the process, also after a timeout.
        result = subprocess.run(
            ["node", str(vitest), "run", "--pool=threads"],
            cwd=project_dir,
            env={**os.environ, "NO_COLOR": "1"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"The tests did not finish in {timeout} seconds."

    if result.returncode == 0:
        return ""
    return result.stdout[-MAX_ERROR_LENGTH:] or "The tests failed."
