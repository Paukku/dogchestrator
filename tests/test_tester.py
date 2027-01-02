import pytest
from pydantic import ValidationError

from agents.tester import (
    find_missing_example,
    find_real_type_error,
    find_test_problem,
    find_unasked_error,
    find_unused,
    fix_imports,
    fix_objects,
    fix_quotes,
    write_tests,
)
from llm.client import ModelError
from schemas.task_result import ArchitectResult, SourceFile, TesterResult

PLAN = ArchitectResult(
    summary="Create a dog",
    assumptions=[],
    files_to_inspect=[],
    implementation_plan=["Add createDog"],
    acceptance_criteria=["A dog has a name"],
    risks=[],
    questions=[],
)

GOOD_TEST = """
import { createDog } from "./createDog";
expect(createDog("Rex").name).toBe("Rex");
"""


def make_result(content, path="src/domain/createDog.test.ts"):
    return TesterResult(files=[SourceFile(path=path, content=content)])


RESULT = make_result(GOOD_TEST)


class FakeClient:
    """Stands in for a real model, so tests need no Ollama."""

    def __init__(self, *results):
        self.results = results or (RESULT,)
        self.calls = []

    def generate(self, system, user, schema):
        self.calls.append((system, user, schema))
        return self.results[len(self.calls) - 1]


def test_tester_gets_plan_and_project_context():
    client = FakeClient()

    result = write_tests("A dog barks", PLAN, client, "React and TypeScript")

    _, user_prompt, schema = client.calls[0]
    assert result == RESULT
    assert "A dog barks" in user_prompt
    assert "Add createDog" in user_prompt
    assert "A dog has a name" in user_prompt
    assert "React and TypeScript" in user_prompt
    assert schema is TesterResult


def test_good_tests_have_no_problem():
    assert find_test_problem(RESULT) == ""
    assert find_test_problem(
        make_result(GOOD_TEST.replace(".toBe", ".not.toBe"))
    ) == ""


@pytest.mark.parametrize(
    "tests, problem",
    [
        (make_result("it('works', () => {})"), "check nothing"),
        (make_result(GOOD_TEST.replace("toBe", "toBeObject")), "toBeObject"),
        (make_result(GOOD_TEST.replace("./", "../")), "must import"),
        (make_result(GOOD_TEST, "src/domain/createDog.ts"), "not a test file"),
    ],
)
def test_broken_tests_are_found(tests, problem):
    assert problem in find_test_problem(tests)


def test_tester_gets_the_problem_and_tries_again():
    client = FakeClient(make_result("nothing here"), RESULT)

    assert write_tests("A dog barks", PLAN, client, "context") == RESULT
    assert "check nothing" in client.calls[1][1]
    assert "nothing here" in client.calls[1][1]


def test_wrong_import_is_fixed():
    sources = {
        "src/domain/createDog.ts": "export function createDog() {}",
        "src/domain/dog.ts": "export interface Dog {}",
    }
    file = SourceFile(
        path="src/domain/playWithDog.test.ts",
        content=(
            "import { expect } from 'vitest';\n"
            "import { createDog, playWithDog } from './playWithDog';\n"
            "import { Dog } from './dog';"
        ),
    )

    fixed = fix_imports(file, sources)

    assert fixed.content == (
        "import { expect } from 'vitest';\n"
        "import { playWithDog } from './playWithDog';\n"
        "import { createDog } from './createDog';\n"
        "import { Dog } from './dog';"
    )
    assert fix_imports(fixed, sources) == fixed


def test_missing_example_is_found():
    requirement = "Energy has a limit: a dog with energy 90 gets energy 100."
    weak = make_result("it('rests', energy: 80 toBe(100)")
    good = make_result("it('rests', energy: 90 toBe(100)")

    assert find_missing_example(requirement, weak) == (
        "with energy 90 gets energy 100"
    )
    assert find_missing_example(requirement, good) == ""
    assert find_missing_example("Dogs bark.", weak) == ""


def test_example_must_be_in_one_test():
    requirement = "A dog with hunger 0 gets hunger 10."
    shared = "const dog = { energy: 100, hunger: 0 };\n"
    old = "it('takes 10 energy', () => { expect(play(dog).energy).toBe(90); });\n"
    other = "it('is hungry', () => { expect(play({ hunger: 50 }).hunger).toBe(60); });\n"
    right = "it('is hungry', () => { expect(play(dog).hunger).toBe(10); });\n"

    # The numbers 0 and 10 are in the file, but not in a test of hunger.
    assert find_missing_example(requirement, make_result(shared + old + other))
    assert not find_missing_example(requirement, make_result(shared + old + right))


def test_error_that_nobody_asked_for_is_found():
    tests = make_result("expect(() => play(dog)).toThrow()", "src/play.test.ts")

    assert find_unasked_error("Add play.", tests, {}) == "src/play.test.ts"
    assert find_unasked_error("No name is not allowed.", tests, {}) == ""
    assert find_unasked_error("Add play.", tests, {"src/play.test.ts": ""}) == ""


def test_only_type_errors_that_code_cannot_solve_are_found():
    tests = make_result('createDog("Rex", "Husky", 5);', "src/play.test.ts")
    other_plan = PLAN.model_copy(update={"implementation_plan": ["Add play"]})
    missing = "src/play.test.ts(1,1): error TS2307: Cannot find module './play'."
    arguments = "src/play.test.ts(1,27): error TS2554: Expected 2 arguments."
    syntax = "src/play.test.ts(1,5): error TS1005: ',' expected."

    assert find_real_type_error([missing], tests, other_plan) == ""
    assert "TS2554" in find_real_type_error([missing, arguments], tests, other_plan)
    # PLAN changes createDog itself, so it may get a new parameter.
    assert find_real_type_error([arguments], tests, PLAN) == ""
    assert "TS1005" in find_real_type_error([syntax], tests, PLAN)

    name = "src/play.test.ts(1,5): error TS2593: Cannot find name 'beforeEach'."
    assert "Import it" in find_real_type_error([name], tests, PLAN)


def test_tester_fixes_type_errors():
    client = FakeClient(RESULT, RESULT)
    answers = iter([["src/domain/createDog.test.ts(1,1): error TS1005: x"], []])

    write_tests(
        "A dog barks", PLAN, client, "context", None, lambda tests: next(answers)
    )

    assert "TS1005" in client.calls[1][1]


def test_tester_updates_forgotten_files_and_keeps_the_others():
    forgotten = make_result(
        'import { play } from "./play";\nexpect(play(1)).toBe(2);',
        "src/domain/play.test.ts",
    )
    client = FakeClient(RESULT, forgotten)
    answers = iter([{"src/domain/play.test.ts": "color"}, {}])

    result = write_tests(
        "Add color",
        PLAN,
        client,
        "context",
        None,
        lambda tests: [],
        lambda *arguments: next(answers),
    )

    assert "src/domain/play.test.ts lacks color" in client.calls[1][1]
    assert result.files == RESULT.files + forgotten.files


def test_old_tests_are_updated_in_small_batches(monkeypatch):
    monkeypatch.setattr("agents.tester.MAX_TEST_LENGTH", 100)
    names = ["a", "b", "c", "d"]
    content = 'import { x } from "./NAME";\nexpect(x(1)).toBe(2);'
    old = {f"src/{n}.test.ts": content.replace("NAME", n) for n in names}
    client = FakeClient(RESULT, *(make_result(c, p) for p, c in old.items()))

    def find_forgotten(tests, errors, plan_text):
        done = {file.path for file in tests.files}
        return {path: "color" for path in old if path not in done}

    result = write_tests(
        "Add color", PLAN, client, "", old, lambda tests: [], find_forgotten
    )

    # More rounds than tries, because every round makes progress.
    assert len(client.calls) == 5
    assert "src/a.test.ts lacks color" in client.calls[1][1]
    assert "src/d.test.ts" not in client.calls[1][1]
    assert {file.path for file in result.files} == {RESULT.files[0].path, *old}


def test_rejected_tests_are_corrected():
    old = SourceFile(path="src/old.test.ts", content='import { o } from "./old"; expect(1)')
    extra = SourceFile(path="src/extra.test.ts", content="expect(2)")
    previous = TesterResult(files=[old, extra, *RESULT.files])
    client = FakeClient()

    result = write_tests(
        "A dog barks",
        PLAN,
        client,
        "context",
        {"src/old.test.ts": "", "src/old.ts": ""},
        reasons=["Remove extra.test.ts"],
        previous=previous,
    )

    prompt = client.calls[0][1]
    assert "- Remove extra.test.ts" in prompt
    assert "expect(2)" in prompt
    # The old file stays although the Tester did not return it again.
    assert [f.path for f in result.files] == [old.path, RESULT.files[0].path]


def test_component_test_gets_the_right_name():
    content = """
import { render, screen } from "@testing-library/react";
import { Card } from "./Card";
render(<Card />);
expect(screen.getByText("Luna")).toBeDefined();
"""
    client = FakeClient(make_result(content, "src/Card.test.ts"))

    result = write_tests("Show a card", PLAN, client, "context")

    assert [file.path for file in result.files] == ["src/Card.test.tsx"]


def test_check_that_always_passes_is_found():
    content = """
import { Card } from "./Card";
expect(screen.queryByText("Luna (2)")).toBeDefined();
"""
    tests = make_result(content, "src/Card.test.tsx")

    assert "always passes" in find_test_problem(tests)
    good = content.replace("toBeDefined()", "toBe(null)")
    assert find_test_problem(make_result(good, "src/Card.test.tsx")) == ""


def test_unusable_answer_costs_one_try():
    class FailsOnce(FakeClient):
        def generate(self, system, user, schema):
            result = super().generate(system, user, schema)
            if len(self.calls) == 1:
                raise ModelError("too long answer")
            return result

    client = FailsOnce(RESULT, RESULT)

    assert write_tests("A dog barks", PLAN, client, "context") == RESULT
    assert len(client.calls) == 2


def test_untyped_elements_and_unused_names_are_found():
    path = "src/Form.test.tsx"
    tests = make_result("expect(select.value)", path)
    start = f"{path}(1,8): error TS2339: Property"
    value = f"{start} 'value' does not exist on type 'HTMLElement'."
    field = f"{start} 'color' does not exist on type 'Dog'."
    unused = "(1,8): error TS6133: 'father' is declared but its value is never read."

    assert "HTMLSelectElement" in find_real_type_error([value], tests, PLAN)
    # The Coder may add a field.
    assert find_real_type_error([field], tests, PLAN) == ""
    assert "'father'" in find_unused([path + unused], tests)
    assert find_unused(["src/other.ts" + unused], tests) == ""


def test_objects_are_made_with_the_function_of_the_project():
    sources = {"src/domain/makeTestDog.ts": "export function makeTestDog(changes) {}"}
    content = (
        "const a: Dog = { name: '}', toy: { size: 1 } };\n"
        "const b: Dog = { ...a, name: 'Rex' };\n"
        "const c = { name: 'Rex' };"
    )
    file = SourceFile(path="src/components/Card.test.tsx", content=content)

    fixed = fix_objects(file, sources)

    assert fixed.content == (
        "import { makeTestDog } from '../domain/makeTestDog';\n"
        "const a: Dog = makeTestDog({ name: '}', toy: { size: 1 } });\n"
        "const b: Dog = { ...a, name: 'Rex' };\n"
        "const c = { name: 'Rex' };"
    )
    assert fix_objects(fixed, sources) == fixed
    assert fix_objects(file, {}) == file


# The code depends on how many fields are missing.
@pytest.mark.parametrize("code", [2739, 2740, 2741])
def test_missing_field_reminds_of_the_function_that_makes_objects(code):
    path = "src/domain/createDog.test.ts"
    error = f"{path}(3,7): error TS{code}: Property 'sex' is missing in type"

    assert "use it" in find_real_type_error([error], RESULT, PLAN)


def test_old_test_may_test_many_files_together():
    path = "src/domain/kennelStory.test.ts"
    story = make_result(GOOD_TEST, path)

    assert "must import" in find_test_problem(story)
    assert find_test_problem(story, old_files=[path]) == ""
    client = FakeClient(story)
    assert write_tests("Name it", PLAN, client, "", {path: GOOD_TEST}) == story


def test_one_test_shows_a_page_only_once():
    once = "it('a', () => {\n  render(<Dog />);\n  rerender(<Dog />);\n});\n"
    twice = "it('b', () => {\n  render(<Dog />);\n  render(<Dog />);\n});\n"

    assert find_test_problem(make_result(GOOD_TEST + once + once)) == ""
    assert "render twice" in find_test_problem(make_result(GOOD_TEST + twice))


def test_page_checks_need_jest_dom():
    content = GOOD_TEST + "expect(button).toBeDisabled(); expect(radio).toBeChecked();"
    page_test = make_result(content)
    client = FakeClient(page_test)

    assert write_tests("Show it", PLAN, client, "Uses jest-dom") == page_test
    assert "toBeDisabled, which is not allowed" in find_test_problem(page_test)


def test_apostrophe_in_a_test_name_is_escaped():
    file = SourceFile(
        path="dog.test.ts",
        content="it('keeps the dog's name', () => {});\nit('barks', () => {});",
    )

    fixed = fix_quotes(file)

    assert fixed.content == (
        "it('keeps the dog\\'s name', () => {});\nit('barks', () => {});"
    )
    assert fix_quotes(fixed) == fixed


def test_argument_of_the_wrong_type_is_found():
    tests = make_result(GOOD_TEST + "expect(() => play({} as Dog)).toThrow()")

    assert "wrong type" in find_test_problem(tests)


def test_code_from_the_tester_is_dropped():
    answer = make_result(GOOD_TEST)
    answer.files.append(SourceFile(path="src/domain/createDog.ts", content="x"))

    assert write_tests("A dog barks", PLAN, FakeClient(answer), "context") == RESULT


def test_tester_gives_up_after_three_tries():
    client = FakeClient(*[make_result("nothing here")] * 3)

    with pytest.raises(ModelError, match="check nothing"):
        write_tests("A dog barks", PLAN, client, "context")

    assert len(client.calls) == 3


def test_result_without_files_is_invalid():
    with pytest.raises(ValidationError):
        TesterResult(files=[])
