import posixpath
import re

import config
from llm.client import ModelClient, ModelError, OllamaClient
from project_context import (
    MAX_SOURCE_LENGTH,
    load_project_context,
    read_sources,
)
from schemas.task_result import (
    ArchitectResult,
    CoderResult,
    SourceFile,
    TesterResult,
)


SYSTEM_PROMPT = """
You are the Coder agent in Dogchestrator,
an AI agent orchestration system.

Your responsibility is to write the implementation for an approved plan
so that the given tests pass.

You must:
- Follow the original requirement if the plan differs from it.
- Make every test pass, including exact names and error messages.
- Put each file where the tests import it from.
- Export everything the tests import.
- If a file already exists, return it whole and keep everything that the
  plan does not change.
- If an error from the previous attempt is given, fix its cause.
- If you change the props or parameters of something, also update the files
  that use it.
- Files with JSX end with .tsx, all others with .ts.
- Follow the technologies, folder structure and rules in the
  project description.

Important restrictions:
- Do NOT write or change tests.
- Do NOT add features that the plan does not mention.
- Do NOT leave code unfinished or as comments for later.
- Do NOT import libraries that the project description does not name.

Return complete files using the requested JSON structure.
Each path is relative to the project root.
"""


# The tests, the earlier code and the project share the room in the prompt.
MAX_TESTS_LENGTH = 24000
MIN_SOURCE_LENGTH = 12000


def _format_tests(files: list[SourceFile]) -> str:
    """Return the tests that fit. A new field can change every old test."""
    shown, hidden = [], []
    length = 0
    for file in files:
        if shown and length + len(file.content) > MAX_TESTS_LENGTH:
            hidden.append(file.path)
        else:
            shown.append(file)
            length += len(file.content)
    text = _format_files(shown)
    if hidden:
        text += "\n\nThese old tests changed too: " + ", ".join(hidden)
    return text


def _format_files(files: list[SourceFile]) -> str:
    return "\n\n".join(f"## {file.path}\n{file.content}" for file in files)


def fix_tags(file: SourceFile) -> SourceFile:
    """Add the > that a local model often leaves out of a tag like </h1."""
    if not file.path.endswith(".tsx"):
        return file
    content = re.sub(r"(</\w+)[ \t]*\n(?!\s*>)", r"\1>\n", file.content)
    return SourceFile(path=file.path, content=content)


def write_code(
    requirement: str,
    plan: ArchitectResult,
    tests: TesterResult,
    error: str = "",
    previous_code: CoderResult | None = None,
    client: ModelClient | None = None,
    project_context: str | None = None,
) -> CoderResult:
    """Write code that passes the tests. error is from the last attempt."""

    if client is None:
        client = OllamaClient(config.CODER_MODEL, num_ctx=config.NUM_CTX)
    tests_text = _format_tests(tests.files)
    previous_text = _format_files(previous_code.files) if previous_code else ""

    unseen: set[str] = set()
    if project_context is None:
        # The error names files that the Coder may not have seen yet.
        project_context, shown = load_project_context(
            config.TARGET_PROJECT_DIR,
            f"{requirement} {plan.model_dump_json()}",
            error,
            skip=frozenset(file.path for file in tests.files),
            max_length=max(
                MIN_SOURCE_LENGTH,
                MAX_SOURCE_LENGTH - len(tests_text) - len(previous_text),
            ),
        )
        unseen = read_sources(config.TARGET_PROJECT_DIR).keys() - shown

    user_prompt = (
        f"# Project description\n{project_context}\n\n"
        f"# Original requirement\n{requirement}\n\n"
        f"# Approved plan\n{plan.model_dump_json(indent=2)}\n\n"
        f"# Tests\n{tests_text}"
    )
    if previous_code:
        user_prompt += f"\n\n# Your previous code\n{previous_text}"
    if error:
        user_prompt += f"\n\n# Error from the previous attempt\n{error}"

    result = client.generate(SYSTEM_PROMPT, user_prompt, CoderResult)

    # The Coder must not make tests pass by replacing them, so its versions
    # of test files are dropped. The approved tests are used instead.
    files = [fix_tags(f) for f in result.files if ".test." not in f.path]
    if not files:
        raise ModelError("The Coder returned only tests, no code.")

    for file in files:
        if posixpath.normpath(file.path) in unseen:
            # The next attempt shows the file, because the error names it.
            raise ModelError(
                f"{file.path} exists but was not shown, so it stays as it is."
            )

    return CoderResult(files=files)
