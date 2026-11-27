from __future__ import annotations

import pytest
from langchain_openai import ChatOpenAI

from llm_config import LlmConfigurationError, LlmSettings


def _clear_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ANTHROPIC_API_KEY",
        "AZURE_API_KEY",
        "DEEPSEEK_API_KEY",
        "GOOGLE_API_KEY",
        "LLM_API_BASE",
        "LLM_API_KEY",
        "LLM_MAX_RETRIES",
        "LLM_MODEL",
        "LLM_TEMPERATURE",
        "LLM_TIMEOUT_SECONDS",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_deepseek_uses_provider_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-chat")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")

    settings = LlmSettings.from_env()
    key, source = settings.resolve_api_key()

    assert key == "secret"
    assert source == "DEEPSEEK_API_KEY"
    assert "secret" not in settings.safe_summary()
    assert settings.request_model == "deepseek-chat"
    assert settings.effective_api_base == "https://api.deepseek.com"


def test_create_model_returns_langchain_chat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-chat")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")

    model = LlmSettings.from_env().create_model()

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "deepseek-chat"
    assert model.openai_api_base == "https://api.deepseek.com"


def test_generic_key_and_custom_base(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv("LLM_MODEL", "openai/custom-model")
    monkeypatch.setenv("LLM_API_KEY", "generic-secret")
    monkeypatch.setenv("LLM_API_BASE", "https://llm.example.test/v1")

    settings = LlmSettings.from_env()

    assert settings.api_base == "https://llm.example.test/v1"
    assert settings.resolve_api_key() == ("generic-secret", "LLM_API_KEY")


def test_missing_api_key_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-chat")

    with pytest.raises(LlmConfigurationError, match="no API key found"):
        LlmSettings.from_env().resolve_api_key()


def test_unknown_provider_requires_compatible_api_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv("LLM_MODEL", "local-model")

    with pytest.raises(LlmConfigurationError, match="OpenAI-compatible"):
        LlmSettings.from_env()


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("LLM_API_BASE", "not-a-url", "absolute http"),
        ("LLM_TEMPERATURE", "3", "between 0 and 2"),
        ("LLM_TIMEOUT_SECONDS", "0", "must be positive"),
        ("LLM_MAX_RETRIES", "-1", "cannot be negative"),
    ],
)
def test_invalid_settings_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
    message: str,
) -> None:
    _clear_llm_environment(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(LlmConfigurationError, match=message):
        LlmSettings.from_env()
