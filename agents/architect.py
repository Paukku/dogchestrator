from collections.abc import Sequence

import config
from llm.client import ModelClient, OllamaClient
from project_context import load_project_context
from schemas.task_result import ArchitectResult


SYSTEM_PROMPT = """
You are the Architect agent in Dogchestrator,
an AI agent orchestration system.

Your responsibility is to analyze software requirements
and create a clear implementation plan.

You must:
- Understand the requirement.
- Identify assumptions.
- Identify files that should be inspected.
- Create a step-by-step implementation plan.
- Change existing files when the requirement extends what they do.
  Name the files to change in the plan.
- Put a new React component in its own file. Show it in another component only
  if the requirement asks for that. Describe what the player sees and does, with the exact texts of buttons.
- Define acceptance criteria.
- Identify technical risks.
- List questions if important information is missing.

Important restrictions:
- Do NOT write source code.
- Do NOT add rules, checks or effects that the requirement does not mention.
- Do NOT modify files.
- Do NOT execute commands.
- Do NOT invent existing project files. Only files listed under
  "Existing files" exist.
- Follow the technologies and rules in the project description.
- If you do not know something, state it as an assumption
  or a question.

Return your analysis using the requested JSON structure.
"""


def analyze_requirement(
    requirement: str,
    client: ModelClient | None = None,
    project_context: str | None = None,
    reasons: Sequence[str] = (),
    previous: ArchitectResult | None = None,
) -> ArchitectResult:
    """Turn a requirement into a plan that fits the target project.

    reasons tell why a person rejected the previous plan and earlier ones.
    """

    if not requirement.strip():
        raise ValueError("The requirement is empty.")

    if client is None:
        client = OllamaClient(config.ARCHITECT_MODEL, num_ctx=config.NUM_CTX)
    if project_context is None:
        project_context, _ = load_project_context(
            config.TARGET_PROJECT_DIR, " ".join([requirement, *reasons])
        )

    user_prompt = (
        f"# Project description\n{project_context}\n\n"
        f"# Requirement\n{requirement}"
    )
    if previous and reasons:
        user_prompt += (
            f"\n\n# Your previous plan\n{previous.model_dump_json(indent=2)}\n\n"
            "# Why a person rejected it\n"
            + "\n".join(f"- {reason}" for reason in reasons)
            + "\n\nReturn the whole plan with these things corrected in every part "
            "of it. Keep the rest."
        )

    return client.generate(SYSTEM_PROMPT, user_prompt, ArchitectResult)
