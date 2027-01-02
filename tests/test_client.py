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


def fake_failures(monkeypatch, count, status_code):
    """Make the first calls fail. Returns a list that gets an item for each call."""
    fake_ollama(monkeypatch, '{"text": "hi"}')
    answer = client_module.ollama.chat
    calls = []

    def chat(**kwargs):
        calls.append(kwargs)
        if len(calls) <= count:
            raise client_module.ollama.ResponseError("closed", status_code)
        return answer(**kwargs)

    monkeypatch.setattr(client_module.ollama, "chat", chat)
    monkeypatch.setattr(client_module.time, "sleep", lambda seconds: None)
    return calls


def test_asks_again_if_the_model_stops(monkeypatch):
    calls = fake_failures(monkeypatch, 3, 500)

    answer = OllamaClient("some-model").generate("system", "user", Answer)

    assert answer == Answer(text="hi")
    assert len(calls) == 4


def test_gives_up_if_the_model_always_stops(monkeypatch):
    calls = fake_failures(monkeypatch, 9, 500)

    with pytest.raises(ModelError, match="failed 4 times"):
        OllamaClient("some-model").generate("system", "user", Answer)
    assert len(calls) == 4


def test_does_not_repeat_a_wrong_request(monkeypatch):
    calls = fake_failures(monkeypatch, 9, 404)

    with pytest.raises(client_module.ollama.ResponseError):
        OllamaClient("some-model").generate("system", "user", Answer)
    assert len(calls) == 1


def test_cut_off_answer_is_a_model_error(monkeypatch):
    fake_ollama(monkeypatch, '{"text": "h', done_reason="length")

    with pytest.raises(ModelError, match="too long answer"):
        OllamaClient("some-model").generate("system", "user", Answer)


def test_too_long_prompt_never_reaches_the_model(monkeypatch):
    sent = fake_ollama(monkeypatch, '{"text": "hi"}')

    with pytest.raises(ModelError, match="too long"):
        OllamaClient("some-model", num_ctx=10).generate("system", "x" * 100, Answer)

    assert sent == {}
