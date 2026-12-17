"""Settings, read from the environment.

Every value the app needs has a working default. The two admin credentials
have none: the owner connection and the gateways' admin secret are for the
migration and reset jobs, and each job is given its own in its environment.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class ModelPrice(BaseModel):
    """US dollars for one million tokens."""

    input_per_million: float
    output_per_million: float


# List prices checked on 2026-11-03. A model that is not listed has no price,
# and its cost is reported as null rather than guessed.
DEFAULT_MODEL_PRICES: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(input_per_million=4.00, output_per_million=20.00),
    "claude-sonnet-5-5": ModelPrice(input_per_million=2.00, output_per_million=10.00),
    "claude-haiku-5-5": ModelPrice(input_per_million=0.10, output_per_million=0.50),
}


# The values below are public: they are in this repository. They let the stack
# start on a laptop with no .env file. `check_settings` refuses every one of
# them when ENVIRONMENT is anything but "dev".
DEV_APPROVAL_SIGNING_KEY = "dev-only-change-me"
DEV_CALLER_SIGNING_KEY = "dev-only-caller-key"
# The gateways' own dev default. It is here only so that the reset job can refuse
# it outside dev. It is not a default of any setting: see `gateways_admin_secret`.
DEV_GATEWAYS_ADMIN_SECRET = "dev-only-admin-secret"
DEV_DATABASE_PASSWORDS = frozenset({"fullbook_app", "fullbook_owner", "postgres"})

Environment = Literal["dev", "test", "staging", "prod"]
# Which process is starting. Each one is checked only for the secrets it uses.
Process = Literal["app", "migrate", "reset"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", protected_namespaces=())

    # Where this process runs. "dev" is a laptop: public default keys and
    # passwords are accepted. Anything else refuses them at start.
    environment: Environment = "dev"

    as_of_date: date = date(2026, 12, 15)  # "today" for every date calculation
    seed: int = 20261215
    gateways_url: str = "http://gateways:8100"
    # The role the app runs as. Secret types keep the value out of logs and
    # error messages: printing the settings shows "**********".
    database_url: SecretStr = SecretStr("postgresql://fullbook_app:fullbook_app@postgres:5432/fullbook")
    # The owner role. The app never has it. Only the migration job and the demo
    # reset job are given ADMIN_DATABASE_URL, so there is no default here.
    admin_database_url: SecretStr | None = None
    model_provider: str = "scripted"
    model_name: str = "claude-sonnet-5-5"
    # A separate model for the checker, so the agent that checks a plan is not
    # the model that wrote it. Empty means the checker uses MODEL_NAME. Runs
    # that are forced to the scripted model use the scripted checker.
    checker_model_provider: str = ""
    checker_model_name: str = ""
    anthropic_api_key: SecretStr = SecretStr("")
    # How long one model call may take, and how many times the client tries it
    # again after a fault. Set on every live model in model/factory.py.
    model_timeout_seconds: float = 120.0
    model_max_retries: int = 2
    approval_signing_key: SecretStr = SecretStr(DEV_APPROVAL_SIGNING_KEY)
    # The key the app signs a caller token with for every tool call to a gateway
    # (tools/transport.py). The gateways hold the same key and check it. This
    # default is public, for a laptop only. It is not the approval key.
    caller_signing_key: SecretStr = SecretStr(DEV_CALLER_SIGNING_KEY)
    caller_token_lifetime_seconds: int = 60
    # The secret the gateways' admin reset needs. Used only by the demo reset
    # job, which is given GATEWAYS_ADMIN_SECRET in its own environment. There
    # is no default here, so the app process holds no admin secret, not even
    # the public dev one.
    gateways_admin_secret: SecretStr | None = None
    # A gateway that is not at {GATEWAYS_URL}/{name}/mcp, as JSON: {"name": "https://host/mcp"}.
    # This is how an MCP server in front of an existing system would be attached.
    # Empty means none, so Compose can pass the variable through unset.
    gateway_urls: Annotated[dict[str, str], NoDecode] = {}

    # The kill switch (rule R11). False refuses every tool call by an agent.
    agent_tools_enabled: bool = True
    # Tools that nobody may call, as a comma-separated list: "planning.project_plan,drafts.release_draft".
    disabled_tools: str = ""
    # The run budget (rule R10). Zero means the number in the rule file. A value
    # here can only lower the rule's number.
    run_max_tool_calls: int = 0
    run_max_model_calls: int = 0
    auto_seed: bool = True
    # Where to send traces, as an OTLP over HTTP address, for example
    # http://jaeger:4318. Empty means no trace is exported. See telemetry.py.
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "fullbook-app"

    bank_name: str = "Harbourline Bank"
    model_max_tokens: int = 16000
    model_prices: dict[str, ModelPrice] = DEFAULT_MODEL_PRICES

    @field_validator("gateway_urls", mode="before")
    @classmethod
    def _gateway_urls_from_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value

    @field_validator("admin_database_url", "gateways_admin_secret", mode="before")
    @classmethod
    def _no_admin_credential_when_empty(cls, value: Any) -> Any:
        return None if value == "" else value

    def disabled_tool_names(self) -> list[str]:
        return [name.strip() for name in self.disabled_tools.split(",") if name.strip()]


class UnsafeSettings(RuntimeError):
    """The process was asked to start outside dev with a public default key or password."""


def _password(url: SecretStr | None) -> str:
    return urlsplit(url.get_secret_value()).password or "" if url else ""


def unsafe_settings(settings: Settings, process: Process = "app") -> list[str]:
    """What is wrong with these settings for this process. Empty in dev, and when nothing is wrong.

    The messages name the setting and never the value.
    """
    problems: list[str] = []
    if process in ("migrate", "reset") and settings.admin_database_url is None:
        problems.append("ADMIN_DATABASE_URL is not set. The migration and reset jobs need the owner connection.")
    if process == "reset" and settings.gateways_admin_secret is None:
        problems.append("GATEWAYS_ADMIN_SECRET is not set. The reset job needs the gateways' admin secret.")
    if settings.environment == "dev":
        return problems
    where = f"ENVIRONMENT is {settings.environment}"
    if process in ("app", "reset"):
        if settings.approval_signing_key.get_secret_value() in ("", DEV_APPROVAL_SIGNING_KEY):
            problems.append(f"APPROVAL_SIGNING_KEY is the public default, and {where}.")
        if settings.caller_signing_key.get_secret_value() in ("", DEV_CALLER_SIGNING_KEY):
            problems.append(f"CALLER_SIGNING_KEY is the public default, and {where}.")
        if settings.approval_signing_key.get_secret_value() == settings.caller_signing_key.get_secret_value():
            problems.append("APPROVAL_SIGNING_KEY and CALLER_SIGNING_KEY must be two different keys.")
        if _password(settings.database_url) in DEV_DATABASE_PASSWORDS | {""}:
            problems.append(f"DATABASE_URL has a default password or none, and {where}.")
    owner = settings.admin_database_url
    if process in ("migrate", "reset") and owner is not None and _password(owner) in DEV_DATABASE_PASSWORDS | {""}:
        problems.append(f"ADMIN_DATABASE_URL has a default password or none, and {where}.")
    admin_secret = settings.gateways_admin_secret
    if process == "reset" and admin_secret is not None and admin_secret.get_secret_value() == DEV_GATEWAYS_ADMIN_SECRET:
        problems.append(f"GATEWAYS_ADMIN_SECRET is the public default, and {where}.")
    if process == "app" and settings.admin_database_url is not None:
        problems.append(
            "ADMIN_DATABASE_URL is set for the app. The app must not hold the owner connection. "
            "Give it to the migration job only."
        )
    if process == "app" and admin_secret is not None:
        problems.append(
            "GATEWAYS_ADMIN_SECRET is set for the app. The app must not hold the gateways' admin secret. "
            "Give it to the reset job only."
        )
    return problems


def check_settings(settings: Settings | None = None, process: Process = "app") -> None:
    """Refuse to start with a public default key or password outside dev. Called first by every entry point."""
    problems = unsafe_settings(settings or get_settings(), process)
    if problems:
        raise UnsafeSettings("Refusing to start. " + " ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
