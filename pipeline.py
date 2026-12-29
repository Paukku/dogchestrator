from dataclasses import dataclass

from llm.client import ModelError

MAX_ATTEMPTS = 3

@dataclass
class PipelineResult:
    status: str
    attempts: int = 0
    last_error: str = ""


def run_pipeline(
    requirement, plan, approve, write_tests, approve_tests, write_code, run_tests
):
    plan_result = plan(requirement)

    if not approve(plan_result):
        return PipelineResult(status="rejected")

    tests = write_tests(requirement, plan_result)

    if not approve_tests(tests):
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
