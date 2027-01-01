import pytest

from agents.architect import analyze_requirement
from schemas.task_result import ArchitectResult

RESULT = ArchitectResult(
    summary="Create a dog",
    assumptions=[],
    files_to_inspect=[],
    implementation_plan=["Add createDog"],
    acceptance_criteria=["A dog has a name"],
    risks=[],
    questions=[],
)


class FakeClient:
    """Stands in for a real model, so tests need no Ollama."""

    def __init__(self):
        self.calls = []

    def generate(self, system, user, schema):
        self.calls.append((system, user, schema))
        return RESULT


def test_architect_gets_requirement_and_project_context():
    client = FakeClient()

    result = analyze_requirement(
        "Player creates a dog", client, "React and TypeScript"
    )

    _, user_prompt, schema = client.calls[0]
    assert result == RESULT
    assert "Player creates a dog" in user_prompt
    assert "React and TypeScript" in user_prompt
    assert schema is ArchitectResult


def test_empty_requirement_never_reaches_the_model():
    client = FakeClient()

    with pytest.raises(ValueError):
        analyze_requirement("  ", client, "context")

    assert client.calls == []


def test_architect_gets_its_rejected_plan_and_the_reasons():
    client = FakeClient()

    analyze_requirement(
        "Player creates a dog",
        client,
        "context",
        reasons=["No extra checks", "Shorter"],
        previous=RESULT,
    )

    user_prompt = client.calls[0][1]
    assert "Add createDog" in user_prompt
    assert "- No extra checks\n- Shorter" in user_prompt
