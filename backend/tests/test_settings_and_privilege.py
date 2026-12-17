"""The app holds no owner credential, and nothing starts outside dev on a public default.

These tests read the Compose file, the Terraform and the package's own source,
because the control is where a credential is given, not only what the code does with it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr

import fullbook
from fullbook.api.main import create_app
from fullbook.config import Settings, UnsafeSettings, check_settings, get_settings, unsafe_settings
from fullbook.model import factory

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = Path(fullbook.__file__).parent
OWNER_ONLY = ("ADMIN_DATABASE_URL", "GATEWAYS_ADMIN_SECRET")

# Good values for a place that is not a laptop.
SAFE = {
    "environment": "prod",
    "database_url": SecretStr("postgresql://fullbook_app:Zq8-long-and-private@db:5432/fullbook"),
    "approval_signing_key": SecretStr("an-approval-key-nobody-knows"),
    "caller_signing_key": SecretStr("a-caller-key-nobody-knows"),
}


@pytest.fixture(autouse=True)
def _as_in_the_app_container(monkeypatch: pytest.MonkeyPatch):
    """The other tests set GATEWAYS_ADMIN_SECRET, because the gateways run in the test process.

    Compose does not pass it to the app, so the tests here run without it.
    """
    monkeypatch.delenv("GATEWAYS_ADMIN_SECRET", raising=False)
    get_settings.cache_clear()


def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]


# ---- the owner credential is not in the app ---------------------------------


def test_compose_gives_the_owner_connection_to_the_two_jobs_and_never_to_the_app():
    services = compose()
    for name in OWNER_ONLY:
        assert name not in services["app"]["environment"], name
    assert "ADMIN_DATABASE_URL" not in services["gateways"]["environment"]
    holders = sorted(
        name for name, service in services.items() if "ADMIN_DATABASE_URL" in service.get("environment", {})
    )
    assert holders == ["demo-reset", "migrate"]
    # The migration job has the owner connection and nothing else it could misuse.
    assert set(services["migrate"]["environment"]) == {"ENVIRONMENT", "ADMIN_DATABASE_URL"}
    assert services["migrate"]["command"] == ["python", "-m", "fullbook.stores.migrate"]
    # The app starts only after the migration job has finished without an error.
    assert services["app"]["depends_on"]["migrate"] == {"condition": "service_completed_successfully"}
    # The reset job is never part of a normal start.
    assert services["demo-reset"]["profiles"] == ["admin"]
    assert services["demo-reset"]["command"] == ["python", "-m", "fullbook.jobs.reset"]


def test_the_settings_have_no_default_owner_connection():
    assert get_settings().admin_database_url is None
    assert Settings.model_fields["admin_database_url"].default is None


async def test_the_app_holds_no_admin_secret_not_even_the_public_dev_one(monkeypatch):
    """The gateways accept `dev-only-admin-secret` on a laptop. The app's settings must not carry it."""
    from fullbook.jobs.reset import reset_gateways

    assert Settings.model_fields["gateways_admin_secret"].default is None
    settings = get_settings()  # as in the app container: Compose does not pass the variable
    assert settings.gateways_admin_secret is None
    assert "dev-only-admin-secret" not in repr(settings) + str(settings.model_dump())
    assert not any(
        isinstance(value, SecretStr) and value.get_secret_value() == "dev-only-admin-secret"
        for value in settings.model_dump().values()
    )
    # An empty variable is no secret either, and the app still starts on a laptop.
    monkeypatch.setenv("GATEWAYS_ADMIN_SECRET", "")
    assert Settings().gateways_admin_secret is None
    check_settings(Settings(), "app")

    # So code in the app process cannot make the reset call: there is nothing to send.
    with pytest.raises(RuntimeError, match="GATEWAYS_ADMIN_SECRET is not set"):
        await reset_gateways("http://127.0.0.1:9")
    # The reset job says so before it touches anything.
    owner = SecretStr("postgresql://fullbook_owner:fullbook_owner@db:5432/fullbook")
    with pytest.raises(UnsafeSettings, match="GATEWAYS_ADMIN_SECRET is not set"):
        check_settings(Settings(admin_database_url=owner), "reset")
    # And Compose gives the reset job its own.
    assert "GATEWAYS_ADMIN_SECRET" in compose()["demo-reset"]["environment"]


async def test_the_migration_job_refuses_to_run_without_the_owner_connection():
    from fullbook.stores.migrate import migrate, reset

    for job in (migrate, reset):
        with pytest.raises(RuntimeError, match="ADMIN_DATABASE_URL is not set"):
            await job()


def test_the_serving_code_never_imports_the_migration_or_the_reset_job():
    """Only the two jobs may reach the code that connects as the owner."""
    imports = re.compile(r"^\s*(?:from|import)\s.*(?:\bmigrate\b|jobs\.reset|\breset\b)", re.MULTILINE)
    users = sorted(
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.rglob("*.py")
        if imports.search(path.read_text(encoding="utf-8")) or "admin_database_url" in path.read_text(encoding="utf-8")
    )
    assert users == ["config.py", "jobs/reset.py", "stores/migrate.py"]


def test_the_app_has_no_reset_endpoint(tmp_path):
    from .test_agents_support import real_agents

    with TestClient(create_app(real_agents(tmp_path), auto_seed=False)) as client:
        paths = client.get("/api/openapi.json").json()["paths"]
        assert not [path for path in paths if "reset" in path or "admin" in path]
        assert client.post("/api/demo/reset").status_code in (404, 405)


def test_terraform_gives_the_owner_connection_to_the_migration_task_only():
    services = (ROOT / "infra" / "terraform" / "services.tf").read_text(encoding="utf-8")
    blocks = dict(re.findall(r'resource "aws_ecs_task_definition" "(\w+)" \{(.*?)\n\}\n', services, re.DOTALL))
    assert sorted(blocks) == ["app", "gateways", "migrate"]
    assert "ADMIN_DATABASE_URL" in blocks["migrate"]
    assert "ADMIN_DATABASE_URL" not in blocks["app"] and "ADMIN_DATABASE_URL" not in blocks["gateways"]
    assert "GATEWAYS_ADMIN_SECRET" not in blocks["app"]
    # The app's execution role cannot read the owner secret either.
    assert "admin_database_url" not in re.search(
        r'data "aws_iam_policy_document" "read_secrets" \{(.*?)\n\}\n', services, re.DOTALL
    ).group(1)


# ---- nothing starts outside dev on a public default ------------------------------------


def test_a_laptop_starts_with_the_defaults():
    assert unsafe_settings(Settings()) == []
    check_settings(Settings())


def test_safe_settings_start_outside_dev():
    assert unsafe_settings(Settings(**SAFE)) == []


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ({"approval_signing_key": SecretStr("dev-only-change-me")}, "APPROVAL_SIGNING_KEY"),
        ({"caller_signing_key": SecretStr("dev-only-caller-key")}, "CALLER_SIGNING_KEY"),
        ({"caller_signing_key": SAFE["approval_signing_key"]}, "two different keys"),
        ({"database_url": SecretStr("postgresql://fullbook_app:fullbook_app@db:5432/fullbook")}, "DATABASE_URL"),
        ({"database_url": SecretStr("postgresql://fullbook_app@db:5432/fullbook")}, "DATABASE_URL"),
        (
            {"admin_database_url": SecretStr("postgresql://fullbook_owner:long-and-private@db/fullbook")},
            "must not hold the owner connection",
        ),
        ({"gateways_admin_secret": SecretStr("a-real-admin-secret")}, "must not hold the gateways' admin secret"),
    ],
)
@pytest.mark.parametrize("environment", ["test", "staging", "prod"])
def test_a_public_default_is_refused_outside_dev(environment, changed, named):
    settings = Settings(**{**SAFE, "environment": environment, **changed})
    with pytest.raises(UnsafeSettings, match=named):
        check_settings(settings, "app")
    # The same values are accepted on a laptop.
    check_settings(Settings(**{**SAFE, **changed, "environment": "dev"}), "app")


def test_the_jobs_are_checked_for_the_secrets_they_use():
    owner = SecretStr("postgresql://fullbook_owner:fullbook_owner@db:5432/fullbook")
    with pytest.raises(UnsafeSettings, match="ADMIN_DATABASE_URL has a default password"):
        check_settings(Settings(**SAFE, admin_database_url=owner), "migrate")
    with pytest.raises(UnsafeSettings, match="GATEWAYS_ADMIN_SECRET"):
        check_settings(
            Settings(
                **SAFE,
                admin_database_url=SecretStr("postgresql://fullbook_owner:private-9@db/fullbook"),
                gateways_admin_secret=SecretStr("dev-only-admin-secret"),
            ),
            "reset",
        )
    with pytest.raises(UnsafeSettings, match="ADMIN_DATABASE_URL is not set"):
        check_settings(Settings(), "migrate")


def test_the_app_refuses_to_start_outside_dev_with_the_default_keys(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("APPROVAL_SIGNING_KEY", "dev-only-change-me")
    get_settings.cache_clear()
    with pytest.raises(UnsafeSettings, match="APPROVAL_SIGNING_KEY"), TestClient(create_app(auto_seed=False)):
        pass  # the check runs before a database or a gateway is opened


def test_a_refusal_and_the_settings_never_show_a_secret():
    settings = Settings(
        environment="prod",
        anthropic_api_key=SecretStr("fake-model-key-for-tests"),
        admin_database_url=SecretStr("postgresql://fullbook_owner:owner-password@db/fullbook"),
    )
    shown = repr(settings) + str(settings.model_dump()) + " ".join(unsafe_settings(settings, "app"))
    for secret in ("fake-model-key-for-tests", "owner-password", "fullbook_app:fullbook_app", "dev-only-change-me"):
        assert secret not in shown


# ---- the model client ---------------------------------------------------------


def test_a_live_model_is_given_a_timeout_and_a_retry_count(monkeypatch):
    seen: dict = {}

    def fake_init(name, **kwargs):
        seen.update(kwargs, name=name)
        return object()

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("MODEL_MAX_RETRIES", "1")
    get_settings.cache_clear()
    monkeypatch.setattr(factory, "init_chat_model", fake_init)
    factory.get_chat_model("planner")
    assert seen["timeout"] == 45 and seen["max_retries"] == 1
    # The defaults are explicit too: two minutes, and two more tries.
    fields = Settings.model_fields
    assert fields["model_timeout_seconds"].default == 120 and fields["model_max_retries"].default == 2


# ---- every setting can be set where the stack runs --------------------------------------

# Settings that are code defaults on purpose and are not meant to be changed for a container.
NOT_PASSED_THROUGH = {"SEED", "BANK_NAME", "MODEL_MAX_TOKENS", "MODEL_PRICES", "OTEL_SERVICE_NAME"}


def test_every_setting_is_passed_through_by_compose_and_listed_in_the_example_file():
    """A setting that exists only as a code default cannot be changed for a container. This keeps the three in step."""
    names = {name.upper() for name in Settings.model_fields} - NOT_PASSED_THROUGH
    services = compose()
    passed = set().union(*(services[name]["environment"] for name in ("app", "migrate", "demo-reset")))
    assert names - passed == set()
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    listed = set(re.findall(r"^([A-Z_]+)=", example, re.MULTILINE))
    assert names - listed == set()
    # The gateways read the keys they share with the app from the same variables.
    assert {"ENVIRONMENT", "APPROVAL_SIGNING_KEY", "CALLER_SIGNING_KEY", "GATEWAYS_ADMIN_SECRET"} <= set(
        services["gateways"]["environment"]
    )
