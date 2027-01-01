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
        plan=lambda requirement, reasons, previous: "suunnitelma",
        approve=lambda plan: None if approved else "",
        write_tests=lambda requirement, plan, reasons, previous: "testit",
        approve_tests=lambda tests: None if tests_approved else "",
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
        plan=lambda requirement, reasons, previous: "suunnitelma",
        approve=lambda plan: None,
        write_tests=lambda requirement, plan, reasons, previous: "testit",
        approve_tests=lambda tests: None,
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


def test_rejected_plan_and_tests_are_made_again_with_the_reasons():
    calls = []
    plan_answers = iter(["liian pitkä", "turha tarkistus", None])
    test_answers = iter(["puuttuu raja", None])

    def plan(requirement, reasons, previous):
        calls.append((reasons, previous))
        return f"suunnitelma {len(calls)}"

    def write_tests(requirement, plan, reasons, previous):
        calls.append((plan, reasons, previous))
        return f"testit {len(calls)}"

    result = run_pipeline(
        "Luo koira",
        plan=plan,
        approve=lambda plan: next(plan_answers),
        write_tests=write_tests,
        approve_tests=lambda tests: next(test_answers),
        write_code=lambda *arguments: "koodi",
        run_tests=lambda code, tests: "",
    )

    assert result.status == "passed"
    assert calls == [
        ([], None),
        (["liian pitkä"], "suunnitelma 1"),
        (["liian pitkä", "turha tarkistus"], "suunnitelma 2"),
        ("suunnitelma 3", [], None),
        ("suunnitelma 3", ["puuttuu raja"], "testit 4"),
    ]


def run_with_wrong_tests(results, test_answers=(None, None)):
    """Every test run that fails names a test file. Return the calls too."""
    results, test_answers = iter(results), iter(test_answers)
    calls = []

    def write_tests(requirement, plan, reasons, previous):
        calls.append(("tests", reasons, previous))
        return f"testit {len(calls)}"

    def write_code(requirement, plan, tests, error, previous_code):
        calls.append(("code", tests, previous_code))
        return "koodi"

    result = run_pipeline(
        "Luo koira",
        plan=lambda requirement, reasons, previous: "suunnitelma",
        approve=lambda plan: None,
        write_tests=write_tests,
        approve_tests=lambda tests: next(test_answers),
        write_code=write_code,
        run_tests=lambda code, tests: next(results),
    )
    return result, calls


def test_tester_corrects_wrong_tests_after_three_failures():
    result, calls = run_with_wrong_tests(["src/dog.test.ts: virhe"] * 3 + [""])

    assert result.status == "passed"
    assert result.attempts == 3
    # The code was right, so it is not written again.
    assert [call[0] for call in calls] == ["tests", "code", "code", "code", "tests"]
    _, [reason], previous = calls[-1]
    assert "src/dog.test.ts: virhe" in reason
    assert previous == "testit 1"


def test_tests_are_corrected_only_once():
    result, calls = run_with_wrong_tests(["src/dog.test.ts: virhe"] * 7)

    assert result.status == "failed"
    assert result.attempts == 6
    assert [call[0] for call in calls].count("tests") == 2


def test_person_can_reject_the_corrected_tests():
    result, _ = run_with_wrong_tests(["src/dog.test.ts: virhe"] * 3, (None, ""))

    assert result.status == "failed"
    assert "src/dog.test.ts" in result.last_error
