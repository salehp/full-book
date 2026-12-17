"""One place that creates chat models.

`MODEL_PROVIDER=scripted` (the default) gives the deterministic stand-in, which
needs no key and no network. Any other value is passed to LangChain's
`init_chat_model`, so the provider is a setting, not code.
"""

from __future__ import annotations

import os
from typing import Literal

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel

from fullbook.config import get_settings
from fullbook.domain.models import ModelInfo

from .scripted import SCRIPTED_MODEL_NAME, ScriptedChatModel

Role = Literal["planner", "checker", "ask", "insight"]
SCRIPTED = "scripted"


def resolve_model(role: Role, provider: str | None = None) -> tuple[str, str]:
    """The provider and the model name a role uses.

    `provider` overrides MODEL_PROVIDER for one call, for example "scripted" for
    the seeded overnight run. A scripted run is scripted for every role. In a
    live run every role uses MODEL_NAME, except the checker when
    CHECKER_MODEL_NAME is set: then the checker is a different model from the
    one that wrote the plan (and a different provider, if
    CHECKER_MODEL_PROVIDER is set too).
    """
    settings = get_settings()
    provider = provider or settings.model_provider
    if provider == SCRIPTED:
        return SCRIPTED, SCRIPTED_MODEL_NAME
    if role == "checker" and settings.checker_model_name:
        return settings.checker_model_provider or provider, settings.checker_model_name
    return provider, settings.model_name


def get_chat_model(role: Role, provider: str | None = None) -> BaseChatModel:
    """The chat model for a role. The role is also carried by the system prompt (see prompts.py)."""
    settings = get_settings()
    provider, name = resolve_model(role, provider)
    if provider == SCRIPTED:
        return ScriptedChatModel()
    # An explicit timeout and retry count on every live model. Without them a
    # call can wait for as long as the provider's client allows, and the number
    # of second tries is whatever the library's default happens to be.
    kwargs: dict[str, object] = {
        "max_tokens": settings.model_max_tokens,
        "timeout": settings.model_timeout_seconds,
        "max_retries": settings.model_max_retries,
    }
    key = settings.anthropic_api_key.get_secret_value()
    if provider == "anthropic" and key:
        kwargs["api_key"] = key
    # No temperature: current Claude models reject non-default sampling settings.
    return init_chat_model(name, model_provider=provider, **kwargs)  # type: ignore[return-value]


def model_info(provider: str | None = None, role: Role = "planner") -> ModelInfo:
    """The model a role uses. The default role is the planner, the model that writes plans."""
    provider, name = resolve_model(role, provider)
    return ModelInfo(provider=provider, model=name, scripted=provider == SCRIPTED)


def live_runs_available() -> bool:
    """True when a real model is configured and, for Anthropic, a key is present."""
    settings = get_settings()
    if settings.model_provider == SCRIPTED:
        return False
    if settings.model_provider == "anthropic":
        return bool(settings.anthropic_api_key.get_secret_value() or os.environ.get("ANTHROPIC_API_KEY"))
    return True
