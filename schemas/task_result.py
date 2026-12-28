from pydantic import BaseModel, ConfigDict, Field


class ArchitectResult(BaseModel):
    """Structured output returned by the Architect agent."""

    model_config = ConfigDict(extra="forbid")

    summary: str
    assumptions: list[str]
    files_to_inspect: list[str]
    implementation_plan: list[str]
    acceptance_criteria: list[str]
    risks: list[str]
    questions: list[str]


class SourceFile(BaseModel):
    """One complete file. The path is relative to the target project."""

    model_config = ConfigDict(extra="forbid")

    path: str
    content: str


class TesterResult(BaseModel):
    """Structured output returned by the Tester agent."""

    # Tells pytest that this is not a test class.
    __test__ = False

    model_config = ConfigDict(extra="forbid")

    files: list[SourceFile] = Field(min_length=1)


class CoderResult(BaseModel):
    """Structured output returned by the Coder agent."""

    model_config = ConfigDict(extra="forbid")

    files: list[SourceFile] = Field(min_length=1)
