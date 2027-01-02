"""Model clients. Agents depend on ModelClient, never on a specific provider."""

import time
from typing import Protocol, TypeVar

import ollama
from pydantic import BaseModel, ValidationError

# A model can get stuck writing without end. This is enough for changing about
# 24000 characters of code at once.
MAX_ANSWER_TOKENS = 8192

# The process that runs the model sometimes stops in the middle of a request.
# Ollama loads the model again when it is asked again.
MAX_CALLS = 4
SECONDS_BETWEEN_CALLS = 15

ResultT = TypeVar("ResultT", bound=BaseModel)


class ModelError(Exception):
    """The model did not return a usable answer."""


class ModelClient(Protocol):
    def generate(
        self, system: str, user: str, schema: type[ResultT]
    ) -> ResultT:
        """Return the model's answer validated against the given schema."""
        ...


def chat(**request) -> ollama.ChatResponse:
    """Ask Ollama, and ask again if it fails with an error of the server."""
    for call in range(1, MAX_CALLS + 1):
        try:
            return ollama.chat(**request)
        except ollama.ResponseError as error:
            if error.status_code < 500:
                raise
            if call == MAX_CALLS:
                raise ModelError(
                    f"Ollama failed {MAX_CALLS} times: {error}"
                ) from error
            print(f"The model stopped. Trying again: {error}")
            time.sleep(SECONDS_BETWEEN_CALLS)
    raise AssertionError("unreachable")


class OllamaClient:
    """Runs a local model through Ollama."""

    def __init__(
        self, model: str, num_ctx: int = 16384, temperature: float = 0.2
    ):
        self.model = model
        self.num_ctx = num_ctx
        self.temperature = temperature

    def generate(
        self, system: str, user: str, schema: type[ResultT]
    ) -> ResultT:
        # Ollama silently drops the start of a prompt that is too long, and the
        # answer needs room too. A token is about three characters.
        if (len(system) + len(user)) / 3 + MAX_ANSWER_TOKENS > self.num_ctx:
            raise ModelError(
                f"The prompt is too long for num_ctx={self.num_ctx}."
            )

        response = chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            format=schema.model_json_schema(),
            # Thinking made qwen3 over ten times slower without better answers.
            think=False,
            options={
                "temperature": self.temperature,
                "num_ctx": self.num_ctx,
                "num_predict": MAX_ANSWER_TOKENS,
            },
        )

        if response.done_reason == "length":
            raise ModelError(
                f"{self.model} wrote a too long answer that was cut off."
            )

        try:
            return schema.model_validate_json(response.message.content or "")
        except ValidationError as error:
            raise ModelError(
                f"{self.model} returned an invalid {schema.__name__}: {error}"
            ) from error
