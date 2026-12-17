"""The gateways refuse to start outside dev on a public default key."""

from __future__ import annotations

import pytest

from fullbook_gateways import config
from fullbook_gateways.app import create_app

KEYS = ("APPROVAL_SIGNING_KEY", "CALLER_SIGNING_KEY", "GATEWAYS_ADMIN_SECRET")


@pytest.fixture
def safe(monkeypatch):
    """A place that is not a laptop, with three private values."""
    monkeypatch.setenv("ENVIRONMENT", "prod")
    for name in KEYS:
        monkeypatch.setenv(name, f"private-{name.lower()}")


def test_a_laptop_starts_with_the_defaults(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    assert config.environment() == "dev" and config.unsafe_settings() == []


def test_private_keys_start_outside_dev(safe):
    assert config.unsafe_settings() == []


@pytest.mark.parametrize("name", KEYS)
def test_each_public_default_is_refused_outside_dev(safe, monkeypatch, tmp_path, name):
    monkeypatch.delenv(name)
    with pytest.raises(config.UnsafeSettings, match=name):
        config.check_settings()
    # The service itself does not come up.
    with pytest.raises(config.UnsafeSettings, match=name):
        create_app(data_dir=tmp_path)
    # The same environment is accepted on a laptop.
    monkeypatch.setenv("ENVIRONMENT", "dev")
    config.check_settings()


def test_the_two_signing_keys_must_differ(safe, monkeypatch):
    monkeypatch.setenv("CALLER_SIGNING_KEY", "private-approval_signing_key")
    with pytest.raises(config.UnsafeSettings, match="two different keys"):
        config.check_settings()


def test_a_refusal_never_shows_a_key(safe, monkeypatch):
    monkeypatch.setenv("CALLER_SIGNING_KEY", "private-approval_signing_key")
    assert "private-approval_signing_key" not in " ".join(config.unsafe_settings())
