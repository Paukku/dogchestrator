import config
from agents.architect import analyze_requirement
from agents.coder import write_code
from agents.tester import write_tests
from changes import describe_change, find_removed_tests
from pipeline import run_pipeline
from test_runner import find_path_problem, run_tests


def print_list(title, items):
    print(f"\n{title}")
    for item in items:
        print(f"- {item}")


def print_files(files):
    for file in files:
        print(f"\n{describe_change(file, config.TARGET_PROJECT_DIR)}")


def ask_yes(question):
    return input(f"\n{question} (y/n)\n> ").strip().lower() == "y"


def plan(requirement):
    print("\nArchitect is analyzing the requirement...")
    return analyze_requirement(requirement)


def approve_plan(result):
    print("\n========== PLAN ==========")
    print(f"\nSUMMARY\n{result.summary}")
    print_list("ASSUMPTIONS", result.assumptions)
    print_list("FILES TO INSPECT", result.files_to_inspect)
    print_list("IMPLEMENTATION PLAN", result.implementation_plan)
    print_list("ACCEPTANCE CRITERIA", result.acceptance_criteria)
    print_list("RISKS", result.risks)
    print_list("QUESTIONS", result.questions)
    return ask_yes("Approve the plan?")


def make_tests(plan_result):
    print("\nTester is writing tests...")
    return write_tests(plan_result)


def approve_tests(tests):
    print("\n========== TESTS ==========")
    problem = find_path_problem(tests.files, config.TARGET_PROJECT_DIR)
    if problem:
        print(f"\nThese tests cannot be used: {problem}")
        return False

    print_files(tests.files)

    for file in tests.files:
        removed = find_removed_tests(file, config.TARGET_PROJECT_DIR)
        if removed:
            print_list(f"WARNING: tests removed from {file.path}", removed)
    return ask_yes("Approve the tests?")


def make_code(plan_result, tests, error, previous_code):
    if error:
        print(f"\nThe attempt failed:\n{error}")
    print("\nCoder is writing code...")
    return write_code(plan_result, tests, error, previous_code)


def check_code(code, tests):
    print("\n========== CODE ==========")
    # A bad path is reported by run_tests. Never read files outside the project.
    if not find_path_problem(code.files, config.TARGET_PROJECT_DIR):
        print_files(code.files)
    print("\nRunning the tests...")
    return run_tests(code, tests)


def main():
    print("================================")
    print("       DOGCHESTRATOR")
    print("================================")

    requirement = input("\nDescribe the software requirement:\n> ")

    try:
        result = run_pipeline(
            requirement,
            plan=plan,
            approve=approve_plan,
            write_tests=make_tests,
            approve_tests=approve_tests,
            write_code=make_code,
            run_tests=check_code,
        )
    except Exception as error:
        print(f"\nDogchestrator failed: {error}")
        return

    print("\n========== RESULT ==========")
    print(f"Status: {result.status}")
    print(f"Attempts: {result.attempts}")
    if result.status == "passed":
        print(f"The files were saved in {config.TARGET_PROJECT_DIR}")
        print(f"Old versions of changed files are in {config.RUNS_DIR}")
    if result.last_error:
        print(f"Last error:\n{result.last_error}")


if __name__ == "__main__":
    main()
