"""Environment-driven LangChain chat-model configuration."""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from dotenv import load_dotenv

if TYPE_CHECKING:
    from langchain_core.language_models.chat_models import BaseChatModel

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env", override=False)

DEFAULT_MODEL = "deepseek/deepseek-chat"
PROVIDER_KEY_ENV = {
    "deepseek": "DEEPSEEK_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
PROVIDER_API_BASE = {
    "deepseek": "https://api.deepseek.com",
    "openrouter": "https://openrouter.ai/api/v1",
}


class LlmConfigurationError(ValueError):
    """Raised when the selected LLM cannot be configured safely."""


def _provider_for_model(model: str) -> str:
    if "/" in model:
        return model.split("/", 1)[0].lower()
    if model.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai"
    return ""


def _float_setting(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise LlmConfigurationError(f"{name} must be a number") from exc


def _int_setting(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise LlmConfigurationError(f"{name} must be an integer") from exc


@dataclass(frozen=True)
class LlmSettings:
    """Validated settings for one OpenAI-compatible LangChain chat model."""

    model: str
    api_base: str | None
    temperature: float
    timeout_seconds: float
    max_retries: int

    @classmethod
    def from_env(cls) -> "LlmSettings":
        model = os.getenv("LLM_MODEL", DEFAULT_MODEL).strip()
        if not model:
            raise LlmConfigurationError("LLM_MODEL cannot be empty")

        api_base = os.getenv("LLM_API_BASE", "").strip() or None
        if api_base:
            parsed = urlparse(api_base)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise LlmConfigurationError(
                    "LLM_API_BASE must be an absolute http(s) URL"
                )

        temperature = _float_setting("LLM_TEMPERATURE", 0.2)
        if not 0 <= temperature <= 2:
            raise LlmConfigurationError("LLM_TEMPERATURE must be between 0 and 2")

        timeout_seconds = _float_setting("LLM_TIMEOUT_SECONDS", 120.0)
        if timeout_seconds <= 0:
            raise LlmConfigurationError("LLM_TIMEOUT_SECONDS must be positive")

        max_retries = _int_setting("LLM_MAX_RETRIES", 2)
        if max_retries < 0:
            raise LlmConfigurationError("LLM_MAX_RETRIES cannot be negative")

        settings = cls(
            model=model,
            api_base=api_base,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        settings._validate_provider()
        return settings

    @property
    def provider(self) -> str:
        return _provider_for_model(self.model)

    @property
    def request_model(self) -> str:
        """Model identifier sent to the OpenAI-compatible endpoint."""
        if self.provider in PROVIDER_KEY_ENV and "/" in self.model:
            return self.model.split("/", 1)[1]
        return self.model

    @property
    def effective_api_base(self) -> str | None:
        return self.api_base or PROVIDER_API_BASE.get(self.provider)

    def _validate_provider(self) -> None:
        if self.provider in PROVIDER_KEY_ENV or self.api_base:
            return
        raise LlmConfigurationError(
            "LLM_MODEL must use an openai/, deepseek/, or openrouter/ prefix, "
            "or LLM_API_BASE must point to an OpenAI-compatible endpoint"
        )

    def resolve_api_key(
        self, *, required: bool = True
    ) -> tuple[str | None, str | None]:
        generic_key = os.getenv("LLM_API_KEY")
        if generic_key:
            return generic_key, "LLM_API_KEY"

        provider_env = PROVIDER_KEY_ENV.get(self.provider)
        if provider_env:
            provider_key = os.getenv(provider_env)
            if provider_key:
                return provider_key, provider_env

        if not required:
            return None, None

        expected = f"LLM_API_KEY or {provider_env}" if provider_env else "LLM_API_KEY"
        raise LlmConfigurationError(
            f"no API key found for model {self.model!r}; set {expected}"
        )

    def create_model(self) -> "BaseChatModel":
        """Create the single LangChain model used by every graph node."""
        from langchain_openai import ChatOpenAI

        api_key, _ = self.resolve_api_key(required=True)
        return ChatOpenAI(
            model=self.request_model,
            api_key=api_key,
            base_url=self.effective_api_base,
            temperature=self.temperature,
            timeout=self.timeout_seconds,
            max_retries=self.max_retries,
        )

    def safe_summary(self) -> str:
        _, key_source = self.resolve_api_key(required=False)
        return (
            f"model={self.model}, "
            f"api_base={self.effective_api_base or 'provider default'}, "
            f"api_key={key_source or 'not found'}"
        )


def create_llm() -> "BaseChatModel":
    return LlmSettings.from_env().create_model()


def validate_llm_environment() -> LlmSettings:
    settings = LlmSettings.from_env()
    settings.resolve_api_key(required=True)
    return settings


def validate_agent_environment() -> LlmSettings:
    settings = validate_llm_environment()
    if os.getenv("ENABLE_TAVILY_SEARCH", "1") == "1" and not os.getenv(
        "TAVILY_API_KEY"
    ):
        raise LlmConfigurationError(
            "TAVILY_API_KEY is required when ENABLE_TAVILY_SEARCH=1"
        )
    return settings


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Agent Factorio LLM settings")
    parser.add_argument("--validate", action="store_true", help="validate API keys")
    options = parser.parse_args(arguments)
    try:
        settings = (
            validate_agent_environment() if options.validate else LlmSettings.from_env()
        )
    except LlmConfigurationError as exc:
        parser.exit(1, f"Agent configuration error: {exc}\n")
    print(f"LLM configuration OK: {settings.safe_summary()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
