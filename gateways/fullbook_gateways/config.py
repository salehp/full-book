"""Settings, read from the environment. Every setting has a working default."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

DEFAULT_SEED = 20261215
DEFAULT_AS_OF = "2026-12-15"
DEFAULT_DATA_DIR = "./data"
DEFAULT_SIGNING_KEY = "dev-only-change-me"
# Public defaults, so the stack starts with no .env file. They are for a
# laptop only. Anything shared must set its own values.
DEFAULT_CALLER_KEY = "dev-only-caller-key"
DEFAULT_ADMIN_SECRET = "dev-only-admin-secret"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    seed: int
    as_of: date  # "today" for every date calculation, so the demo is repeatable


def load_settings(
    data_dir: str | Path | None = None,
    seed: int | None = None,
    as_of: date | str | None = None,
) -> Settings:
    """Arguments win over the environment; the environment wins over defaults."""
    if data_dir is None:
        data_dir = os.environ.get("DATA_DIR") or DEFAULT_DATA_DIR
    if seed is None:
        seed = int(os.environ.get("SEED") or DEFAULT_SEED)
    if as_of is None:
        as_of = os.environ.get("AS_OF_DATE") or DEFAULT_AS_OF
    if isinstance(as_of, str):
        as_of = date.fromisoformat(as_of)
    return Settings(data_dir=Path(data_dir), seed=int(seed), as_of=as_of)


class UnsafeSettings(RuntimeError):
    """The service was asked to start outside dev with a public default key."""


def environment() -> str:
    """Where this service runs. "dev" is a laptop, and the only place the public defaults are accepted."""
    return os.environ.get("ENVIRONMENT") or "dev"


def unsafe_settings() -> list[str]:
    """Which keys are still the public defaults, when ENVIRONMENT is not dev. The messages never show a value."""
    if environment() == "dev":
        return []
    where = f"ENVIRONMENT is {environment()}"
    problems = []
    if signing_key() == DEFAULT_SIGNING_KEY:
        problems.append(f"APPROVAL_SIGNING_KEY is the public default, and {where}.")
    if caller_key() == DEFAULT_CALLER_KEY:
        problems.append(f"CALLER_SIGNING_KEY is the public default, and {where}.")
    if admin_secret() == DEFAULT_ADMIN_SECRET:
        problems.append(f"GATEWAYS_ADMIN_SECRET is the public default, and {where}.")
    if signing_key() == caller_key():
        problems.append("APPROVAL_SIGNING_KEY and CALLER_SIGNING_KEY must be two different keys.")
    return problems


def check_settings() -> None:
    """Refuse to start with a public default key outside dev."""
    problems = unsafe_settings()
    if problems:
        raise UnsafeSettings("Refusing to start. " + " ".join(problems))


def signing_key() -> str:
    """The key the app signs approval tokens with. Read on every use."""
    return os.environ.get("APPROVAL_SIGNING_KEY") or DEFAULT_SIGNING_KEY


def caller_key() -> str:
    """The key the app signs caller tokens with. Read on every use. Not the approval key."""
    return os.environ.get("CALLER_SIGNING_KEY") or DEFAULT_CALLER_KEY


def admin_secret() -> str:
    """The secret POST /admin/reset must carry in the X-Admin-Secret header. Read on every use."""
    return os.environ.get("GATEWAYS_ADMIN_SECRET") or DEFAULT_ADMIN_SECRET
