from llm.client import ModelError
from pipeline import run_pipeline


def run_with(test_results, approved=True, tests_approved=True):
    """Aja pipeline valefunktioilla. Palauta tulos ja koodarin saamat virheet."""
    results = iter(test_results)
    received_errors = []

    def fake_write_code(requirement, plan, tests, error, previous_code):
        received_errors.append(error)
        return "koodi"

    result = run_pipeline(
        "Luo koira",
        plan=lambda requirement: "suunnitelma",
        approve=lambda plan: approved,
        write_tests=lambda requirement, plan: "testit",
        approve_tests=lambda tests: tests_approved,
        write_code=fake_write_code,
        run_tests=lambda code, tests: next(results),
    )
    return result, received_errors


def test_rejected_plan_stops():
    result, received_errors = run_with([], approved=False)

    assert result.status == "rejected"
    assert received_errors == []


def test_rejected_tests_stop():
    result, received_errors = run_with([], tests_approved=False)

    assert result.status == "tests_rejected"
    assert received_errors == []


def test_unusable_answer_costs_one_attempt():
    received = []

    def write_code(requirement, plan, tests, error, previous_code):
        received.append((error, previous_code))
        if len(received) == 2:
            raise ModelError("huono vastaus")
        return f"koodi {len(received)}"

    results = iter(["virhe 1", ""])
    result = run_pipeline(
        "Luo koira",
        plan=lambda requirement: "suunnitelma",
        approve=lambda plan: True,
        write_tests=lambda requirement, plan: "testit",
        approve_tests=lambda tests: True,
        write_code=write_code,
        run_tests=lambda code, tests: next(results),
    )

    assert result.status == "passed"
    assert result.attempts == 3
    assert received == [
        ("", None),
        ("virhe 1", "koodi 1"),
        ("huono vastaus", "koodi 1"),
    ]


def test_passes_on_first_attempt():
    result, _ = run_with([""])

    assert result.status == "passed"
    assert result.attempts == 1


def test_second_attempt_gets_previous_error():
    result, received_errors = run_with(["nimi puuttuu", ""])

    assert result.status == "passed"
    assert result.attempts == 2
    assert received_errors == ["", "nimi puuttuu"]


def test_stops_after_three_failures():
    result, received_errors = run_with(["virhe 1", "virhe 2", "virhe 3"])

    assert result.status == "failed"
    assert result.attempts == 3
    assert result.last_error == "virhe 3"
    assert len(received_errors) == 3