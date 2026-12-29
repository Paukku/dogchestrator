import config
from llm.client import ModelClient, ModelError, OllamaClient
from project_context import load_project_context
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


def _format_files(files: list[SourceFile]) -> str:
    return "\n\n".join(f"## {file.path}\n{file.content}" for file in files)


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
    if project_context is None:
        project_context = load_project_context(config.TARGET_PROJECT_DIR)

    user_prompt = (
        f"# Project description\n{project_context}\n\n"
        f"# Original requirement\n{requirement}\n\n"
        f"# Approved plan\n{plan.model_dump_json(indent=2)}\n\n"
        f"# Tests\n{_format_files(tests.files)}"
    )
    if previous_code:
        user_prompt += (
            f"\n\n# Your previous code\n{_format_files(previous_code.files)}"
        )
    if error:
        user_prompt += f"\n\n# Error from the previous attempt\n{error}"

    result = client.generate(SYSTEM_PROMPT, user_prompt, CoderResult)

    # The Coder must not make tests pass by replacing them, so its versions
    # of test files are dropped. The approved tests are used instead.
    files = [file for file in result.files if ".test." not in file.path]
    if not files:
        raise ModelError("The Coder returned only tests, no code.")

    return CoderResult(files=files)
