import posixpath
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import PurePosixPath

import config
from llm.client import ModelClient, ModelError, OllamaClient
from project_context import (
    MAX_TEST_LENGTH,
    load_project_context,
    read_sources,
)
from schemas.task_result import ArchitectResult, SourceFile, TesterResult
from test_runner import find_forgotten_tests, find_type_errors

MAX_TRIES = 3

# Rejected tests that are shown to the Tester again, in characters.
MAX_PREVIOUS_LENGTH = 24000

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
- Turn every example in the original requirement into a test with exactly
  the same numbers.
- Call existing functions only with the parameters that they have.
- If a result has a limit, also test a case that stays clear of the limit,
  so that the expected value is not the limit itself.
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
- Do NOT test things that the requirement and the plan do not mention.
- Do NOT test arguments of the wrong type, such as {} as Dog. TypeScript
  prevents them.
- Do NOT import libraries that the project description does not name.

Return complete test files using the requested JSON structure.
Each path is relative to the project root.
"""


def find_missing_example(requirement: str, tests: TesterResult) -> str:
    """Return the first example of the requirement that no test covers.

    Examples have the form "a dog with energy 5 gets energy 0".
    """
    for example in re.finditer(r"with (\w+) (\d+) gets (\w+) (\d+)", requirement):
        if not any(_covers(file.content, *example.groups()[1:]) for file in tests.files):
            return example[0]
    return ""


def _covers(content: str, value: str, field: str, result: str) -> bool:
    """Tell if one single test has both numbers and the field of the result."""
    # Names of tests and comments do not check anything.
    code = re.sub(r"""'[^'\n]*'|"[^"\n]*"|`[^`]*`|//.*""", "''", content)
    # The first part is shared by the tests, such as a dog they all use.
    shared, *blocks = re.split(r"^\s*(?:it|test)\b", code, flags=re.MULTILINE)

    def has(text: str, word: str) -> bool:
        return re.search(rf"(?<![\w.-]){word}(?![\w.])", text) is not None

    return any(
        has(block, result)
        and re.search(rf"\b{field}\b", block)
        and (has(block, value) or has(shared, value))
        for block in blocks
    )


def find_unasked_error(
    requirement: str, tests: TesterResult, sources: dict[str, str]
) -> str:
    """Return the path of a new test file that expects an unasked error."""
    if re.search(r"error|throw|allowed|reject|invalid", requirement, re.I):
        return ""
    for file in tests.files:
        if file.path not in sources and "toThrow" in file.content:
            return file.path
    return ""


def find_real_type_error(
    errors: list[str], tests: TesterResult, plan: ArchitectResult
) -> str:
    """Return the first type error that writing the code cannot solve."""
    contents = {file.path: file.content.splitlines() for file in tests.files}
    steps = " ".join(plan.implementation_plan)

    for error in errors:
        match = re.match(r"(.+?)\((\d+),\d+\): error TS(\d+)", error)
        if not match or match[1] not in contents:
            continue
        code = int(match[3])

        # Syntax errors, and objects that lack a field of an existing type.
        if code < 2000 or code in (2739, 2741):
            return error

        # A wrong number of arguments is fine only if the plan changes the
        # function that is called.
        if code == 2554:
            line = contents[match[1]][int(match[2]) - 1]
            called = re.findall(r"(\w+)\(", line)
            if not any(name in steps for name in called):
                return f"{error} In: {line.strip()}"
    return ""


def fix_quotes(file: SourceFile) -> SourceFile:
    """Escape apostrophes in test names, such as 'the dog's energy'."""

    def fix(match: re.Match) -> str:
        name = re.sub(r"(?<!\\)'", r"\'", match[2])
        return f"{match[1]}'{name}'{match[3]}"

    pattern = r"\b((?:it|test|describe)\()'(.*)'(,\s*(?:async\s*)?\()"
    return SourceFile(
        path=file.path, content=re.sub(pattern, fix, file.content)
    )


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
    requirement: str,
    plan: ArchitectResult,
    client: ModelClient | None = None,
    project_context: str | None = None,
    sources: dict[str, str] | None = None,
    check_types: Callable[[TesterResult], list[str]] | None = None,
    find_forgotten: Callable[..., dict[str, str]] | None = None,
    reasons: Sequence[str] = (),
    previous: TesterResult | None = None,
) -> TesterResult:
    """Write tests for an approved plan, before its code is written.

    reasons tell why a person rejected the previous tests and earlier ones.
    """

    if client is None:
        client = OllamaClient(config.TESTER_MODEL, num_ctx=config.NUM_CTX)
    # A person may also ask for something that the requirement does not mention.
    wishes = " ".join([requirement, *reasons])
    plan_text = f"{wishes} {plan.model_dump_json()}"
    unseen: set[str] = set()
    if project_context is None:
        project_context, shown = load_project_context(
            config.TARGET_PROJECT_DIR, plan_text
        )
        sources = read_sources(config.TARGET_PROJECT_DIR)
        unseen = sources.keys() - shown
        check_types = find_type_errors
        find_forgotten = find_forgotten_tests
    sources = sources or {}

    user_prompt = (
        f"# Project description\n{project_context}\n\n"
        f"# Original requirement\n{requirement}\n\n"
        f"# Approved plan\n{plan.model_dump_json(indent=2)}\n\n"
        f"# Allowed checks\n{', '.join(ALLOWED_CHECKS)}"
    )

    # Files that stay as they are if the Tester does not return them again.
    kept: list[SourceFile] = []
    prompt = user_prompt
    if previous and reasons:
        user_prompt += "\n\n# Why a person rejected earlier tests\n" + "\n".join(
            f"- {reason}" for reason in reasons
        )
        # New files come first and must be returned again, so that the Tester can
        # also leave one out. There may be too many old files to show them all.
        files = sorted(previous.files, key=lambda file: file.path in sources)
        kept = [file for file in files if file.path in sources]
        shown_files = _take_batch(
            [file.path for file in files],
            {file.path: file.content for file in files},
            MAX_PREVIOUS_LENGTH,
        )
        unseen -= set(shown_files)
        prompt = (
            f"{user_prompt}\n\n# Your previous tests\n"
            + "\n\n".join(f"## {p}\n{c}" for p, c in shown_files.items())
            + "\n\nCorrect these tests so that no reason is left. Return every new "
            "test file whole, and those existing files that you change."
        )
    forgotten_before = len(sources) + 1
    tries = 0
    while tries < MAX_TRIES:
        tries += 1
        result = client.generate(SYSTEM_PROMPT, prompt, TesterResult)

        # Code that the Tester wrote is dropped. Writing it is the Coder's job.
        # So are old tests that it has not seen: it could only guess them.
        test_files = [
            fix_quotes(fix_imports(file, sources))
            for file in result.files
            if file.path.endswith(".test.ts")
            and posixpath.normpath(file.path) not in unseen
        ]
        new_paths = {file.path for file in test_files}
        test_files = [f for f in kept if f.path not in new_paths] + test_files
        if test_files:
            result = TesterResult(files=test_files)
            problem = find_test_problem(result)
        else:
            problem = "No usable test files. Return new files that end with .test.ts."

        errors: list[str] = []
        if not problem:
            if example := find_missing_example(requirement, result):
                problem = f'No test for the example "{example}". Add one.'
            elif path := find_unasked_error(wishes, result, sources):
                problem = (
                    f"{path} expects an error with toThrow, but the requirement "
                    "does not mention errors. Remove that test."
                )
        if not problem and check_types:
            errors = check_types(result)
            problem = find_real_type_error(errors, result, plan)

        # Old objects may lack an optional field.
        if not problem and find_forgotten and "optional" not in requirement:
            if forgotten := find_forgotten(result, errors, plan_text):
                # Updating old files is progress, not a failed try.
                if len(forgotten) < forgotten_before:
                    tries -= 1
                forgotten_before = len(forgotten)

                current = sources | {file.path: file.content for file in result.files}
                batch = _take_batch(forgotten, current, MAX_TEST_LENGTH)
                unseen -= set(batch)
                kept = result.files
                problem = "Some test files write objects without a new field."
                prompt = (
                    f"{user_prompt}\n\n"
                    "# Your task now\nThe new tests are ready. These old test files "
                    "write objects without a new field. Return only these files, "
                    "whole, with the field added to every object and nothing else "
                    "changed.\n\n"
                    + "\n\n".join(
                        f"## {path} lacks {forgotten[path]}\n{content}"
                        for path, content in batch.items()
                    )
                )
                continue
        if not problem:
            return result

        # Only the files with the problem need to be written again.
        broken = [file for file in result.files if file.path in problem]
        kept = [file for file in result.files if file not in broken]
        previous = TesterResult(files=broken or result.files)
        prompt = (
            f"{user_prompt}\n\n"
            f"# Your previous tests\n{previous.model_dump_json(indent=2)}\n\n"
            f"# Problem in them\n{problem}\n"
            "Return the files that you change. Other files stay as they are."
        )

    raise ModelError(f"No usable tests in {MAX_TRIES} tries. {problem}")


def _take_batch(
    paths: Iterable[str],
    contents: dict[str, str],
    max_length: int,
) -> dict[str, str]:
    """Return the first files that fit in one answer, at least one."""
    batch: dict[str, str] = {}
    for path in paths:
        content = contents.get(path, "")
        length = sum(map(len, batch.values())) + len(content)
        if batch and length > max_length:
            break
        batch[path] = content
    return batch
