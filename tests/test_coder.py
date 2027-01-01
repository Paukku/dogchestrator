import pytest

from agents.coder import fix_tags, write_code
from llm.client import ModelError
from schemas.task_result import (
    ArchitectResult,
    CoderResult,
    SourceFile,
    TesterResult,
)

PLAN = ArchitectResult(
    summary="Create a dog",
    assumptions=[],
    files_to_inspect=[],
    implementation_plan=["Add createDog"],
    acceptance_criteria=["A dog has a name"],
    risks=[],
    questions=[],
)

TESTS = TesterResult(
    files=[SourceFile(path="src/dog.test.ts", content="expect(dog.name)")]
)


class FakeClient:
    """Stands in for a real model, so tests need no Ollama."""

    def __init__(self, path="src/dog.ts"):
        self.result = CoderResult(files=[SourceFile(path=path, content="code")])
        self.calls = []

    def generate(self, system, user, schema):
        self.calls.append((system, user, schema))
        return self.result


def test_coder_gets_plan_tests_and_project_context():
    client = FakeClient()

    result = write_code(
        "A dog barks", PLAN, TESTS, "", None, client, "React and TypeScript"
    )

    _, user_prompt, schema = client.calls[0]
    assert result == client.result
    assert "A dog barks" in user_prompt
    assert "Add createDog" in user_prompt
    assert "src/dog.test.ts" in user_prompt
    assert "expect(dog.name)" in user_prompt
    assert "React and TypeScript" in user_prompt
    assert "previous attempt" not in user_prompt
    assert schema is CoderResult


def test_coder_gets_error_and_code_from_previous_attempt():
    client = FakeClient()
    previous = CoderResult(
        files=[SourceFile(path="src/dog.ts", content="old code")]
    )

    write_code(
        "A dog barks",
        PLAN,
        TESTS,
        "name is missing",
        previous,
        client,
        "context",
    )

    assert "name is missing" in client.calls[0][1]
    assert "old code" in client.calls[0][1]


def test_tests_from_the_coder_are_dropped():
    client = FakeClient()
    code = client.result.files[0]
    client.result.files.append(SourceFile(path="src/dog.test.ts", content="x"))

    result = write_code("A dog barks", PLAN, TESTS, "", None, client, "context")

    assert result.files == [code]


def test_only_tests_is_an_unusable_answer():
    with pytest.raises(ModelError, match="only tests"):
        write_code(
            "A dog barks",
            PLAN,
            TESTS,
            "",
            None,
            FakeClient("src/dog.test.ts"),
            "context",
        )


def test_coder_may_not_replace_a_file_it_has_not_seen(tmp_path, monkeypatch):
    (tmp_path / "PROJECT.md").touch()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "dog.ts").write_text("x" * 20000, encoding="utf-8")
    monkeypatch.setattr("agents.coder.config.TARGET_PROJECT_DIR", tmp_path)
    monkeypatch.setattr("agents.coder.MAX_SOURCE_LENGTH", 15000)

    with pytest.raises(ModelError, match="src/dog.ts exists but was not shown"):
        write_code("A dog barks", PLAN, TESTS, client=FakeClient())


def test_coder_gets_only_the_tests_that_fit(monkeypatch):
    monkeypatch.setattr("agents.coder.MAX_TESTS_LENGTH", 20)
    old = SourceFile(path="src/old.test.ts", content="expect(old.name)")
    client = FakeClient()

    tests = TesterResult(files=TESTS.files + [old])
    write_code("A dog barks", PLAN, tests, client=client, project_context="context")

    _, user_prompt, _ = client.calls[0]
    assert "expect(dog.name)" in user_prompt
    assert "expect(old.name)" not in user_prompt
    assert "src/old.test.ts" in user_prompt


def test_unfinished_closing_tag_is_fixed():
    def fix(content):
        return fix_tags(SourceFile(path="src/App.tsx", content=content)).content

    assert fix("<h1>Hi</h1\n  <p>") == "<h1>Hi</h1>\n  <p>"
    # These are correct already.
    assert fix("<h1>Hi</h1\n>") == "<h1>Hi</h1\n>"
    assert fix("<h1>Hi</h1>\n") == "<h1>Hi</h1>\n"
