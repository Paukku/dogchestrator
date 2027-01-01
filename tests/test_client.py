from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from llm import client as client_module
from llm.client import ModelError, OllamaClient


class Answer(BaseModel):
    text: str


def fake_ollama(monkeypatch, content, done_reason="stop"):
    sent = {}

    def chat(**kwargs):
        sent.update(kwargs)
        return SimpleNamespace(
            message=SimpleNamespace(content=content), done_reason=done_reason
        )

    monkeypatch.setattr(client_module.ollama, "chat", chat)
    return sent


def test_returns_validated_answer(monkeypatch):
    sent = fake_ollama(monkeypatch, '{"text": "hi"}')

    answer = OllamaClient("some-model", num_ctx=10000).generate(
        "system", "user", Answer
    )

    assert answer == Answer(text="hi")
    assert sent["model"] == "some-model"
    assert sent["options"]["num_ctx"] == 10000
    assert sent["options"]["num_predict"] == client_module.MAX_ANSWER_TOKENS


def test_invalid_json_is_a_model_error(monkeypatch):
    fake_ollama(monkeypatch, "not json")

    with pytest.raises(ModelError, match="invalid Answer"):
        OllamaClient("some-model").generate("system", "user", Answer)


def test_cut_off_answer_is_a_model_error(monkeypatch):
    fake_ollama(monkeypatch, '{"text": "h', done_reason="length")

    with pytest.raises(ModelError, match="too long answer"):
        OllamaClient("some-model").generate("system", "user", Answer)


def test_too_long_prompt_never_reaches_the_model(monkeypatch):
    sent = fake_ollama(monkeypatch, '{"text": "hi"}')

    with pytest.raises(ModelError, match="too long"):
        OllamaClient("some-model", num_ctx=10).generate("system", "x" * 100, Answer)

    assert sent == {}
