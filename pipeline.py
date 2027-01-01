from dataclasses import dataclass

from llm.client import ModelError

MAX_ATTEMPTS = 3

@dataclass
class PipelineResult:
    status: str
    attempts: int = 0
    last_error: str = ""


CHECK_TESTS = (
    "No version of the code passed these tests. Maybe a test is wrong: it may ask "
    "for more than the requirement, or look for something in the wrong place. "
    "Compare every failed test with the requirement. Correct the wrong ones and "
    "keep the others as they are. The last error:\n"
)


def _repeat_until_approved(make, approve, reasons=(), previous=None):
    """Return the approved result, or None if a person stops."""
    reasons = list(reasons)
    result = previous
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

    def make_tests(reasons, previous):
        return write_tests(requirement, plan_result, reasons, previous)

    def make_code(tests, code):
        """Return the last code, its error and the number of attempts."""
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
                break
        return code, error, attempt

    tests = _repeat_until_approved(make_tests, approve_tests)
    if tests is None:
        return PipelineResult(status="tests_rejected")

    code, error, attempts = make_code(tests, None)

    # The Coder may not change tests, so only the Tester can correct a wrong one.
    # A person approves the new tests too.
    if code is not None and ".test." in error:
        tests = _repeat_until_approved(
            make_tests, approve_tests, [CHECK_TESTS + error], tests
        )
        if tests is not None:
            # The code may have been right all along.
            error = run_tests(code, tests)
            if error:
                code, error, more = make_code(tests, code)
                attempts += more

    return PipelineResult(
        status="failed" if error else "passed", attempts=attempts, last_error=error
    )
