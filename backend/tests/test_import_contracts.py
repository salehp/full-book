"""The layer rule is a contract that a tool checks, not a habit. `make lint` and CI run it, and so does this test."""

from __future__ import annotations

import tomllib
from pathlib import Path

from importlinter.cli import lint_imports

BACKEND = Path(__file__).resolve().parents[1]
LAYERS = [
    "fullbook.api",
    "fullbook.jobs",
    "fullbook.agents",
    "fullbook.model",
    "fullbook.tools",
    "fullbook.governance",
    "fullbook.stores",
    "fullbook.telemetry | fullbook.config",
    "fullbook.domain",
]


def contracts() -> dict[str, dict]:
    settings = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["importlinter"]
    assert settings["root_package"] == "fullbook" and settings["include_external_packages"] is True
    return {
        contract["type"] + ":" + ",".join(contract.get("source_modules", [])): contract
        for contract in settings["contracts"]
    }


def test_the_import_contracts_hold(monkeypatch):
    monkeypatch.chdir(BACKEND)
    assert lint_imports(config_filename=str(BACKEND / "pyproject.toml")) == 0


def test_the_layers_contract_names_every_package_in_order():
    layers = contracts()["layers:"]["layers"]
    assert layers == LAYERS
    packages = {path.name for path in (BACKEND / "fullbook").iterdir() if path.is_dir() and path.name != "__pycache__"}
    modules = {path.stem for path in (BACKEND / "fullbook").glob("*.py")} - {"__init__"}
    named = {name.strip().removeprefix("fullbook.") for layer in layers for name in layer.split("|")}
    assert named == packages | modules  # a new package must be given a layer


def test_the_domain_and_the_policy_are_kept_free_of_frameworks():
    held = contracts()
    domain = set(held["forbidden:fullbook.domain"]["forbidden_modules"])
    assert {"fastapi", "langgraph", "langchain_core", "fastmcp", "psycopg", "httpx", "opentelemetry"} <= domain
    policy = set(held["forbidden:fullbook.governance"]["forbidden_modules"])
    assert {"fastapi", "langgraph", "langchain_core", "fastmcp", "psycopg"} <= policy


def test_importing_governance_loads_no_database_driver_and_no_framework():
    """The contract reads import statements. This imports the package for real and looks at what was loaded.

    Importing `fullbook.stores` must not import its Postgres module. If it
    did, importing a governance module would load psycopg and langgraph
    although no governance file names them.
    """
    import subprocess
    import sys

    forbidden = contracts()["forbidden:fullbook.governance"]["forbidden_modules"]
    assert {"psycopg", "psycopg_pool", "langgraph", "langchain_core"} <= set(forbidden)
    governance = sorted(
        f"fullbook.governance.{path.stem}"
        for path in (BACKEND / "fullbook" / "governance").glob("*.py")
        if path.stem != "__init__"
    )
    assert {"fullbook.governance.audit", "fullbook.governance.approvals"} <= set(governance)
    code = (
        "import importlib, sys\n"
        "for name in sys.argv[1].split(','): importlib.import_module(name)\n"
        "loaded = {name.split('.')[0] for name in sys.modules}\n"
        "print(','.join(sorted(loaded & set(sys.argv[2].split(',')))))\n"
    )
    names = ",".join(["fullbook.governance", *governance])
    fresh = subprocess.run(
        [sys.executable, "-c", code, names, ",".join(forbidden)], capture_output=True, text=True, cwd=BACKEND
    )
    assert fresh.returncode == 0, fresh.stderr
    assert fresh.stdout.strip() == "", f"importing fullbook.governance loaded: {fresh.stdout.strip()}"


def test_the_postgres_stores_are_still_reached_through_the_stores_package():
    import fullbook.stores as stores
    from fullbook.stores import postgres

    assert stores.open_pool is postgres.open_pool and stores.checkpointer is postgres.checkpointer
    assert stores.postgres_stores is postgres.postgres_stores
    assert not hasattr(stores, "no_such_store")


def test_only_the_admin_jobs_may_reach_the_owner_connection_code():
    owner = next(c for key, c in contracts().items() if "fullbook.stores.migrate" in c.get("forbidden_modules", []))
    assert set(owner["forbidden_modules"]) == {"fullbook.stores.migrate", "fullbook.jobs.reset"}
    assert {"fullbook.api", "fullbook.agents", "fullbook.tools", "fullbook.governance"} <= set(owner["source_modules"])


def test_a_broken_layer_is_caught(tmp_path):
    """Copy the package, add one upward import, and the contract fails."""
    import os
    import shutil
    import subprocess
    import sys

    shutil.copytree(BACKEND / "fullbook", tmp_path / "fullbook", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(BACKEND / "pyproject.toml", tmp_path / "pyproject.toml")
    check = [sys.executable, "-c", "import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports())"]
    env = {**os.environ, "PYTHONPATH": str(tmp_path)}  # the copy is found before the installed package
    assert subprocess.run(check, cwd=tmp_path, env=env, capture_output=True).returncode == 0

    policy = tmp_path / "fullbook" / "governance" / "lane.py"
    policy.write_text(policy.read_text(encoding="utf-8") + "\nfrom fullbook.agents import service\n", encoding="utf-8")
    broken = subprocess.run(check, cwd=tmp_path, env=env, capture_output=True, text=True)
    assert broken.returncode == 1 and "fullbook.governance.lane -> fullbook.agents" in broken.stdout
