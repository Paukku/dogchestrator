import pytest

from agents.coder import write_code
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
