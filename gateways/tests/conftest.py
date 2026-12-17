"""Shared fixtures. The environment is set before anything imports the app."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest
from fastmcp import Client

SEED = 20261215
AS_OF = date(2026, 12, 15)
SIGNING_KEY = "test-signing-key"
CALLER_KEY = "test-caller-key"
ADMIN_SECRET = "test-admin-secret"

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="fullbook-gateways-tests-")
os.environ["SEED"] = str(SEED)
os.environ["AS_OF_DATE"] = AS_OF.isoformat()
os.environ["APPROVAL_SIGNING_KEY"] = SIGNING_KEY
os.environ["CALLER_SIGNING_KEY"] = CALLER_KEY
os.environ["GATEWAYS_ADMIN_SECRET"] = ADMIN_SECRET

from fullbook_gateways.caller import META_KEY, sign_caller  # noqa: E402
from fullbook_gateways.servers import build_servers  # noqa: E402
from fullbook_gateways.synth import generate_book  # noqa: E402

CONTRACT_FILE = Path(__file__).resolve().parents[2] / "backend" / "fullbook" / "domain" / "gateway_types.py"


@pytest.fixture(scope="session")
def book():
    return generate_book(SEED, AS_OF)


@pytest.fixture(scope="session")
def servers(tmp_path_factory):
    """Servers over one seeded data directory. For tests that only read."""
    return build_servers(tmp_path_factory.mktemp("data"), SEED, AS_OF)


@pytest.fixture()
def fresh_servers(tmp_path):
    """Servers over their own data directory. For tests that write drafts."""
    return build_servers(tmp_path, SEED, AS_OF)


@pytest.fixture(scope="session")
def contract():
    """The backend's gateway types, loaded from its file. This is the contract."""
    if not CONTRACT_FILE.exists():
        pytest.skip("backend contract file is not present")
    spec = importlib.util.spec_from_file_location("backend_gateway_types", CONTRACT_FILE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def caller_meta(server_or_domain, tool: str, arguments: dict, actor: str | None = None, key: str = CALLER_KEY) -> dict:
    """The `_meta` block the app sends with a call: a caller token for this tool and household.

    `server_or_domain` is a server built by `build_servers` or a domain name. By
    default a read is made as the planner and a write as the release code, the
    way the app does it.
    """
    domain = server_or_domain if isinstance(server_or_domain, str) else DOMAIN_OF[server_or_domain.name]
    writes = domain == "drafts" and tool != "get_draft"
    token = sign_caller(
        actor=actor or ("system:release" if writes else "agent:planner"),
        run_id="RUN-TEST",
        tool=f"{domain}.{tool}",
        household_id=arguments.get("household_id"),
        key=key,
    )
    return {META_KEY: token}


# Each server's display name, so a test can pass the server itself.
DOMAIN_OF = {
    "Harbourline banking": "banking",
    "Harbourline customer profile": "profile",
    "Harbourline planning engine": "planning",
    "Harbourline product shelf": "products",
    "Harbourline household scoring": "scoring",
    "Harbourline drafts": "drafts",
}


async def call_raw(server, tool: str, arguments: dict, **options):
    """Call a tool as the app would and return FastMCP's own result. Raises ToolError on a refusal."""
    async with Client(server) as client:
        return await client.call_tool(tool, arguments, meta=caller_meta(server, tool, arguments), **options)


async def call(server, tool: str, **arguments) -> dict:
    """Call a tool over an in-memory client, as the app would, and return the envelope."""
    async with Client(server) as client:
        result = await client.call_tool(tool, arguments, meta=caller_meta(server, tool, arguments))
    assert set(result.structured_content) == {"data", "evidence"}
    return result.structured_content
