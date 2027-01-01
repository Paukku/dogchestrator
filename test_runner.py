"""Puts generated files into the target project and runs its tests."""

import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import config
from project_context import CODE_ENDINGS, TEST_ENDINGS, read_sources
from schemas.task_result import CoderResult, SourceFile, TesterResult

TIMEOUT_SECONDS = 60
MAX_ERROR_LENGTH = 4000


def find_path_problem(files: list[SourceFile], project_dir: Path) -> str:
    """Return why the files cannot be saved, or "" if they can.

    The paths come from a model, so they are not trusted.
    """
    source_dir = (project_dir / "src").resolve()
    for file in files:
        path = (project_dir / file.path).resolve()
        if not path.is_relative_to(source_dir) or path.suffix not in CODE_ENDINGS:
            return f"{file.path} is not allowed. Use a .ts or .tsx file in src/."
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

    backup = _write(files, project_dir)
    passed = False
    try:
        # Type errors come first: they name the cause, not just the effect.
        error = _run_type_check(project_dir, timeout) or _run(
            ["node", str(vitest), "run", "--pool=threads"], project_dir, timeout
        )
        passed = error == ""
        return _shorten(error)
    finally:
        if not passed:
            _restore(files, project_dir, backup)


def _shorten(error: str) -> str:
    """Keep the start, which tells the cause, and the end, which sums it up."""
    if len(error) <= MAX_ERROR_LENGTH:
        return error
    end = MAX_ERROR_LENGTH // 4
    return f"{error[:MAX_ERROR_LENGTH - end]}\n...\n{error[-end:]}"


def find_type_errors(
    tests: TesterResult, project_dir: Path | None = None
) -> list[str]:
    """Type check tests before their code exists.

    Some errors are expected at this point, such as a missing module.
    """
    if project_dir is None:
        project_dir = config.TARGET_PROJECT_DIR
    if find_path_problem(tests.files, project_dir):
        return []

    backup = _write(tests.files, project_dir)
    try:
        output = _run_type_check(project_dir, TIMEOUT_SECONDS, "--noUnusedLocals")
    finally:
        _restore(tests.files, project_dir, backup)
    return [line for line in output.splitlines() if ": error TS" in line]


def find_forgotten_tests(
    tests: TesterResult,
    errors: list[str],
    plan_text: str,
    project_dir: Path | None = None,
) -> dict[str, str]:
    """Return test files that lack a new field, with the field of each.

    An old test that lacks a new field breaks only when the Coder has added
    the field to its type. To see that in advance, the field is added to the
    type for a moment. errors are the type errors of the new tests: they name
    the fields that the types do not have yet.
    """
    if project_dir is None:
        project_dir = config.TARGET_PROJECT_DIR
    if find_path_problem(tests.files, project_dir):
        return {}

    sources = read_sources(project_dir)
    changed = {}
    fields = set()
    for error in errors:
        match = re.search(
            # A new prop is missing from "IntrinsicAttributes & DogCardProps".
            r"'(\w+)' does not exist (?:in|on) type '(?:IntrinsicAttributes & )?(\w+)'",
            error,
        )
        # Only the plan may add fields. Others are mistakes of the Tester.
        if not match or not re.search(rf"\b{match[1]}\b", plan_text):
            continue
        field, type_name = match.groups()
        if field in fields:
            continue
        pattern = rf"\binterface {type_name}\b[^{{]*{{"
        for path, content in sources.items():
            if re.search(pattern, content):
                changed[path] = re.sub(
                    pattern,
                    lambda start: f"{start[0]} {field}: any;",
                    changed.get(path, content),
                )
                fields.add(field)
    if not fields:
        return {}

    files = tests.files + [
        SourceFile(path=path, content=content) for path, content in changed.items()
    ]
    backup = _write(files, project_dir)
    try:
        output = _run_type_check(project_dir, TIMEOUT_SECONDS)
    finally:
        _restore(files, project_dir, backup)

    names = "|".join(sorted(fields))
    forgotten: dict[str, set[str]] = {}
    path = ""
    # The details of an error are on indented lines below it.
    for line in output.splitlines():
        if match := re.match(r"(\S.*?)\(\d+,\d+\): error TS", line):
            path = match[1]
        if path.endswith(TEST_ENDINGS) and "missing" in line:
            found = re.findall(rf"\b({names})\b", line.split("missing", 1)[1])
            found += re.findall(rf"Property '({names})' is missing", line)
            if found:
                forgotten.setdefault(path, set()).update(found)
    return {path: ", ".join(sorted(found)) for path, found in forgotten.items()}


def _write(files: list[SourceFile], project_dir: Path) -> Path:
    """Write the files and return the backup folder of what they replace."""
    backup = _back_up(files, project_dir)
    try:
        for file in files:
            path = project_dir / file.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(file.content, encoding="utf-8")
    except OSError:
        _restore(files, project_dir, backup)
        raise
    return backup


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


def _run_type_check(project_dir: Path, timeout: int, *options: str) -> str:
    """Return type errors, or "" if there are none or no TypeScript."""
    tsc = project_dir / "node_modules" / "typescript" / "bin" / "tsc"
    if not tsc.is_file() or not (project_dir / "tsconfig.json").is_file():
        return ""
    return _run(
        ["node", str(tsc), "--noEmit", "--pretty", "false", *options],
        project_dir,
        timeout,
    )


def _run(command: list[str], project_dir: Path, timeout: int) -> str:
    """Run a check. Return "" if it passes, else its output."""
    try:
        # Vitest threads end together with the process, also after a timeout.
        result = subprocess.run(
            command,
            cwd=project_dir,
            # Without the limit, React Testing Library prints the whole page.
            env={**os.environ, "NO_COLOR": "1", "DEBUG_PRINT_LIMIT": "0"},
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
    return result.stdout or "The tests failed."
