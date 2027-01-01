import subprocess

import pytest

import test_runner
from schemas.task_result import CoderResult, SourceFile, TesterResult

CODE = CoderResult(files=[SourceFile(path="src/dog.ts", content="code")])
TESTS = TesterResult(files=[SourceFile(path="src/dog.test.ts", content="test")])


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(test_runner.config, "RUNS_DIR", tmp_path / "runs")
    vitest = tmp_path / "node_modules" / "vitest" / "vitest.mjs"
    vitest.parent.mkdir(parents=True)
    vitest.touch()
    return tmp_path


def fake_vitest(monkeypatch, project, returncode, output=""):
    """Replace Vitest and check that the files exist while it runs."""

    def run(command, **kwargs):
        assert (project / "src" / "dog.ts").read_text() == "code"
        assert (project / "src" / "dog.test.ts").read_text() == "test"
        return subprocess.CompletedProcess(command, returncode, output)

    monkeypatch.setattr(test_runner.subprocess, "run", run)


def test_files_stay_when_tests_pass(monkeypatch, project):
    fake_vitest(monkeypatch, project, 0)

    assert test_runner.run_tests(CODE, TESTS, project) == ""
    assert (project / "src" / "dog.ts").exists()


def test_files_are_removed_when_tests_fail(monkeypatch, project):
    fake_vitest(monkeypatch, project, 1, "name is wrong")

    assert test_runner.run_tests(CODE, TESTS, project) == "name is wrong"
    assert not (project / "src" / "dog.ts").exists()
    assert not (project / "src" / "dog.test.ts").exists()


def test_timeout_is_an_error_and_removes_files(monkeypatch, project):
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(test_runner.subprocess, "run", run)

    assert "did not finish" in test_runner.run_tests(CODE, TESTS, project)
    assert not (project / "src" / "dog.ts").exists()


def write_existing(project):
    existing = project / "src" / "dog.ts"
    existing.parent.mkdir()
    existing.write_text("original")
    return existing


def test_replaced_file_is_backed_up_when_tests_pass(monkeypatch, project):
    existing = write_existing(project)
    fake_vitest(monkeypatch, project, 0)

    assert test_runner.run_tests(CODE, TESTS, project) == ""
    assert existing.read_text() == "code"
    [backup] = (project / "runs").glob("*/src/dog.ts")
    assert backup.read_text() == "original"


def test_replaced_file_is_restored_when_tests_fail(monkeypatch, project):
    existing = write_existing(project)
    fake_vitest(monkeypatch, project, 1, "name is wrong")

    test_runner.run_tests(CODE, TESTS, project)

    assert existing.read_text() == "original"
    assert not (project / "src" / "dog.test.ts").exists()
    assert list((project / "runs").iterdir()) == []


@pytest.mark.parametrize(
    "path", ["../evil.ts", "src/../../evil.ts", "C:/evil.ts", "package.json"]
)
def test_files_outside_src_are_not_allowed(project, path):
    files = [SourceFile(path=path, content="")]

    assert "not allowed" in test_runner.find_path_problem(files, project)


def test_missing_vitest_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="npm install"):
        test_runner.run_tests(CODE, TESTS, tmp_path)


@pytest.fixture
def typed_project(project):
    tsc = project / "node_modules" / "typescript" / "bin" / "tsc"
    tsc.parent.mkdir(parents=True)
    tsc.touch()
    (project / "tsconfig.json").touch()
    return project


def test_type_error_stops_before_the_tests(monkeypatch, typed_project):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 2, "error TS2554")

    monkeypatch.setattr(test_runner.subprocess, "run", run)

    error = test_runner.run_tests(CODE, TESTS, typed_project)

    assert error == "error TS2554"
    assert len(commands) == 1
    assert not (typed_project / "src" / "dog.ts").exists()


def test_type_check_of_tests_leaves_no_files(monkeypatch, typed_project):
    line = "src/dog.test.ts(1,1): error TS1005: ',' expected."

    def run(command, **kwargs):
        assert (typed_project / "src" / "dog.test.ts").exists()
        return subprocess.CompletedProcess(command, 2, f"{line}\nFound 1 error.")

    monkeypatch.setattr(test_runner.subprocess, "run", run)

    assert test_runner.find_type_errors(TESTS, typed_project) == [line]
    assert not (typed_project / "src" / "dog.test.ts").exists()


def test_forgotten_tests_are_found(monkeypatch, typed_project):
    dog = typed_project / "src" / "dog.ts"
    dog.parent.mkdir()
    dog.write_text("export interface Dog { name: string; }")
    unknown = (
        "src/dog.test.ts(1,1): error TS2353: Object literal may only specify "
        "known properties, and 'color' does not exist in type 'Dog'."
    )
    output = (
        "src/createDog.ts(1,1): error TS2741: Property 'color' is missing in type\n"
        "src/play.test.ts(1,1): error TS2345: Argument is not assignable.\n"
        "  Property 'color' is missing in type '{ name: string; }'\n"
        "src/rest.test.ts(1,1): error TS2739: Type '{}' is missing the following "
        "properties from type 'Dog': name, color\n"
    )

    def run(command, **kwargs):
        assert "color: any;" in dog.read_text()
        return subprocess.CompletedProcess(command, 2, output)

    monkeypatch.setattr(test_runner.subprocess, "run", run)

    def find(plan_text):
        return test_runner.find_forgotten_tests(
            TESTS, [unknown], plan_text, typed_project
        )

    assert find("Add color") == {
        "src/play.test.ts": "color",
        "src/rest.test.ts": "color",
    }
    assert dog.read_text() == "export interface Dog { name: string; }"
    # A field that is not in the plan is a mistake of the Tester.
    assert find("Add age") == {}


def test_new_prop_is_found_in_old_tests(monkeypatch, typed_project):
    card = typed_project / "src" / "Card.tsx"
    card.parent.mkdir()
    card.write_text("interface CardProps { name: string; }")
    unknown = (
        "src/dog.test.ts(1,1): error TS2322: Property 'color' does not exist on "
        "type 'IntrinsicAttributes & CardProps'."
    )
    output = (
        "src/Card.test.tsx(1,1): error TS2741: Property 'color' is missing in type\n"
    )

    def run(command, **kwargs):
        return subprocess.CompletedProcess(command, 2, output)

    monkeypatch.setattr(test_runner.subprocess, "run", run)

    assert test_runner.find_forgotten_tests(
        TESTS, [unknown], "Add color", typed_project
    ) == {"src/Card.test.tsx": "color"}


def test_start_and_end_of_a_long_error_are_kept(monkeypatch, project):
    fake_vitest(monkeypatch, project, 1, "the cause" + "x" * 9000 + "1 failed")

    error = test_runner.run_tests(CODE, TESTS, project)

    assert error.startswith("the cause")
    assert error.endswith("1 failed")
    assert len(error) < 4100
