import argparse

import config
from agents.architect import analyze_requirement
from agents.coder import write_code
from agents.tester import write_tests
from backlog import current_branch, find_next_task, run_backlog
from changes import describe_change, find_removed_tests
from llm.client import ModelError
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


def ask_rejection(question):
    """Return None if the person approves, else the reason, which may be empty."""
    if ask_yes(question):
        return None
    return input(
        "\nWhat should change? The agent tries again with your answer.\n"
        "Leave it empty to stop.\n> "
    ).strip()


def plan(requirement, reasons, previous):
    print("\nArchitect is analyzing the requirement...")
    return analyze_requirement(
        requirement, reasons=reasons, previous=previous
    )


def approve_plan(result):
    print("\n========== PLAN ==========")
    print(f"\nSUMMARY\n{result.summary}")
    print_list("ASSUMPTIONS", result.assumptions)
    print_list("FILES TO INSPECT", result.files_to_inspect)
    print_list("IMPLEMENTATION PLAN", result.implementation_plan)
    print_list("ACCEPTANCE CRITERIA", result.acceptance_criteria)
    print_list("RISKS", result.risks)
    print_list("QUESTIONS", result.questions)
    return ask_rejection("Approve the plan?")


def make_tests(requirement, plan_result, reasons, previous):
    action = "correcting its" if reasons else "writing"
    print(f"\nTester is {action} tests...")
    return write_tests(
        requirement, plan_result, reasons=reasons, previous=previous
    )


def approve_tests(tests):
    print("\n========== TESTS ==========")
    problem = find_path_problem(tests.files, config.TARGET_PROJECT_DIR)
    if problem:
        print(f"\nThese tests cannot be used: {problem}")
        return ""

    print_files(tests.files)

    for file in tests.files:
        removed = find_removed_tests(file, config.TARGET_PROJECT_DIR)
        if removed:
            print_list(f"WARNING: tests removed from {file.path}", removed)
    return ask_rejection("Approve the tests?")


def make_code(requirement, plan_result, tests, error, previous_code):
    if error:
        print(f"\nThe attempt failed:\n{error}")
    print("\nCoder is writing code...")
    return write_code(requirement, plan_result, tests, error, previous_code)


def check_code(code, tests):
    print("\n========== CODE ==========")
    # A bad path is reported by run_tests. Never read files outside the project.
    if not find_path_problem(code.files, config.TARGET_PROJECT_DIR):
        print_files(code.files)
    print("\nRunning the tests...")
    return run_tests(code, tests)


def run_requirement(requirement):
    """Run the whole workflow for one requirement. Return True if it passed."""
    result = run_pipeline(
        requirement,
        plan=plan,
        approve=approve_plan,
        write_tests=make_tests,
        approve_tests=approve_tests,
        write_code=make_code,
        run_tests=check_code,
    )

    print("\n========== RESULT ==========")
    print(f"Status: {result.status}")
    print(f"Attempts: {result.attempts}")
    if result.status == "passed":
        print(f"The files were saved in {config.TARGET_PROJECT_DIR}")
        print(f"Old versions of changed files are in {config.RUNS_DIR}")
    if result.last_error:
        print(f"Last error:\n{result.last_error}")
    return result.status == "passed"


def run_task(task):
    print(f"\n########## TASK: {task.title} ##########")
    print(task.requirement)
    while not try_task(task):
        if not ask_yes("The task is not done. Try it again?"):
            return False
    return True


def try_task(task):
    try:
        return run_requirement(task.requirement)
    except ModelError as error:
        print(f"\nNo usable answer: {error}")
        return False


def approve_commit(task):
    return ask_yes(f'Commit "{task.title}" and continue?')


def work_through_backlog():
    completed = run_backlog(config.TARGET_PROJECT_DIR, run_task, approve_commit)

    print("\n========== BACKLOG ==========")
    print(f"Completed tasks: {completed}")
    print(f"Branch: {current_branch(config.TARGET_PROJECT_DIR)}")
    next_task = find_next_task(config.TARGET_PROJECT_DIR)
    print(f"Next: {next_task.title}" if next_task else "All tasks are done.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--backlog",
        action="store_true",
        help="work through BACKLOG.md of the target project",
    )
    arguments = parser.parse_args()

    print("================================")
    print("       DOGCHESTRATOR")
    print("================================")

    try:
        if arguments.backlog:
            work_through_backlog()
        else:
            run_requirement(input("\nDescribe the software requirement:\n> "))
    except Exception as error:
        print(f"\nDogchestrator failed: {error}")


if __name__ == "__main__":
    main()
