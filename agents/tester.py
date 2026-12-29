import posixpath
import re
from pathlib import PurePosixPath

import config
from llm.client import ModelClient, ModelError, OllamaClient
from project_context import load_project_context, read_sources
from schemas.task_result import ArchitectResult, SourceFile, TesterResult

MAX_TRIES = 3

# Local models invent checks that Vitest does not have.
ALLOWED_CHECKS = [
    "toBe",
    "toEqual",
    "toBeDefined",
    "toContain",
    "toHaveLength",
    "toBeGreaterThan",
    "toBeLessThan",
    "toThrow",
]

SYSTEM_PROMPT = """
You are the Tester agent in Dogchestrator,
an AI agent orchestration system.

Your responsibility is to write automated tests from an approved plan.
The planned change is not implemented yet. The Coder agent does it later
so that your tests pass.

You must:
- Cover every acceptance criterion with at least one test.
- Test behavior that can be seen from outside, not internal details.
- Import everything you use, including the test functions. With Vitest:
  import { describe, expect, it } from "vitest";
- Import the code under test from the file where the plan puts it.
  Relative imports start from the folder of the test file.
- Test logic directly, without a user interface. If a criterion is about
  the user interface, test the function that the interface would call.
- Give every test real input and at least one expect(...) call.
- Use only the checks listed under "Allowed checks". You may add .not.
- Name each test file after the file it tests and keep them in the same
  folder: createDog.test.ts tests createDog.ts and imports "./createDog".
- If the test file already exists, return it whole: keep the existing tests
  and add new ones. Change an existing test only if the plan changes the
  behavior it tests.
- If your previous tests and their problem are given, fix the problem.
- Do not test that a function exists. Test what it does.
- Follow the technologies, folder structure and rules in the
  project description.

Important restrictions:
- Do NOT write the implementation, only tests.
- Do NOT leave tests empty or as comments for later.
- Do NOT test things the plan does not mention.
- Do NOT test arguments of the wrong type, such as {} as Dog. TypeScript
  prevents them.
- Do NOT import libraries that the project description does not name.

Return complete test files using the requested JSON structure.
Each path is relative to the project root.
"""


def find_test_problem(tests: TesterResult) -> str:
    """Return why the tests are not usable, or "" if no problem is found."""
    for file in tests.files:
        name = PurePosixPath(file.path).name
        if not name.endswith(".test.ts"):
            return (
                f"{file.path} is not a test file. "
                "Return only files that end with .test.ts."
            )

        # A test without checks passes with any code, so it proves nothing.
        if "expect(" not in file.content:
            return f"The tests in {file.path} check nothing."

        for check in re.findall(r"\)\s*(?:\.not)?\.(to[A-Z]\w*)", file.content):
            if check not in ALLOWED_CHECKS:
                return f"{file.path} uses {check}, which is not allowed."

        module = "./" + name.removesuffix(".test.ts")
        if not re.search(rf"from\s+['\"]{re.escape(module)}['\"]", file.content):
            return f'{file.path} must import the tested code from "{module}".'

        if "{} as" in file.content:
            return (
                f"{file.path} tests an argument of the wrong type. "
                "TypeScript prevents that, so remove the test."
            )
    return ""


def fix_imports(file: SourceFile, sources: dict[str, str]) -> SourceFile:
    """Import existing names from the files that really export them.

    Local models often import everything from one file and do not correct it
    when told. The right file is known, so it can be fixed without a model.
    sources are the existing files of the project, by relative path.
    """
    homes = {}
    for path, content in sources.items():
        exports = r"^export (?:function|const|class|interface|type) (\w+)"
        for name in re.findall(exports, content, re.M):
            homes[name] = path.removesuffix(".ts")

    folder = posixpath.dirname(file.path)

    def fix(match: re.Match) -> str:
        module = posixpath.normpath(posixpath.join(folder, match["module"]))
        kept, moved = [], []
        for name in filter(None, (n.strip() for n in match["names"].split(","))):
            home = homes.get(name, module)
            if home == module:
                kept.append(name)
            else:
                target = posixpath.relpath(home, folder)
                if not target.startswith("."):
                    target = f"./{target}"
                moved.append(f"import {{ {name} }} from '{target}';")
        if not moved:
            return match[0]
        if kept:
            names = ", ".join(kept)
            moved.insert(0, f"import {{ {names} }} from '{match['module']}';")
        return "\n".join(moved)

    pattern = (
        r"import\s*\{(?P<names>[^}]*)\}\s*from\s*"
        r"['\"](?P<module>\.[^'\"]*)['\"];?"
    )
    return SourceFile(
        path=file.path, content=re.sub(pattern, fix, file.content)
    )


def write_tests(
    plan: ArchitectResult,
    client: ModelClient | None = None,
    project_context: str | None = None,
    sources: dict[str, str] | None = None,
) -> TesterResult:
    """Write tests for an approved plan, before its code is written."""

    if client is None:
        client = OllamaClient(config.TESTER_MODEL, num_ctx=config.NUM_CTX)
    if project_context is None:
        project_context = load_project_context(config.TARGET_PROJECT_DIR)
        sources = read_sources(config.TARGET_PROJECT_DIR)

    user_prompt = (
        f"# Project description\n{project_context}\n\n"
        f"# Approved plan\n{plan.model_dump_json(indent=2)}\n\n"
        f"# Allowed checks\n{', '.join(ALLOWED_CHECKS)}"
    )

    prompt = user_prompt
    for _ in range(MAX_TRIES):
        result = client.generate(SYSTEM_PROMPT, prompt, TesterResult)

        # Code that the Tester wrote is dropped. Writing it is the Coder's job.
        test_files = [f for f in result.files if f.path.endswith(".test.ts")]
        if test_files:
            result = TesterResult(
                files=[fix_imports(f, sources or {}) for f in test_files]
            )

        problem = find_test_problem(result)
        if not problem:
            return result

        prompt = (
            f"{user_prompt}\n\n"
            f"# Your previous tests\n{result.model_dump_json(indent=2)}\n\n"
            f"# Problem in them\n{problem}"
        )

    raise ModelError(f"No usable tests in {MAX_TRIES} tries. {problem}")
