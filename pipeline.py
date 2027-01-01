from dataclasses import dataclass

from llm.client import ModelError

MAX_ATTEMPTS = 3

@dataclass
class PipelineResult:
    status: str
    attempts: int = 0
    last_error: str = ""


def _repeat_until_approved(make, approve):
    """Return the approved result, or None if a person stops."""
    reasons = []
    result = None
    while True:
        result = make(reasons, result)
        reason = approve(result)
        if reason is None:
            return result
        if not reason:
            return None
        # Earlier reasons stay, so that an old mistake does not come back.
        reasons = reasons + [reason]


def run_pipeline(
    requirement, plan, approve, write_tests, approve_tests, write_code, run_tests
):
    """Run the steps in order.

    approve and approve_tests return None to approve, or the reason for a
    rejection. With a reason the agent tries again, without one the run stops.
    """
    plan_result = _repeat_until_approved(
        lambda reasons, previous: plan(requirement, reasons, previous), approve
    )
    if plan_result is None:
        return PipelineResult(status="rejected")

    tests = _repeat_until_approved(
        lambda reasons, previous: write_tests(
            requirement, plan_result, reasons, previous
        ),
        approve_tests,
    )
    if tests is None:
        return PipelineResult(status="tests_rejected")

    code = None
    error = ""

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            code = write_code(requirement, plan_result, tests, error, code)
        except ModelError as model_error:
            # An unusable answer costs one attempt, not the whole run.
            error = str(model_error)
            continue

        error = run_tests(code, tests)

        if error == "":
            return PipelineResult(status="passed", attempts=attempt)

    return PipelineResult(status="failed", attempts=MAX_ATTEMPTS, last_error=error)
