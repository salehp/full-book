"""Builds the six MCP servers and looks after their stores.

`build_servers()` is what other code imports. It makes sure every store is
seeded, then returns one FastMCP server per domain.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastmcp import FastMCP

from .caller import CallerCheck
from .config import Settings, caller_key, load_settings
from .domains import banking, drafts, planning, products, profile, scoring
from .storage import is_current, rebuild, store_path
from .synth import generate_book

# Domains whose store is filled from the generator. Drafts starts empty.
SEEDED = {
    "banking": banking.fill,
    "profile": profile.fill,
    "planning": planning.fill,
    "products": products.fill,
    "scoring": scoring.fill,
}
DOMAINS = (*SEEDED, "drafts")
# The tools that write, by domain. Only the drafts server has any.
WRITE_TOOLS = {"drafts": drafts.WRITE_TOOLS}


def seed_stores(settings: Settings, force: bool = False) -> list[str]:
    """Build any store that is missing or was built from another seed or date.

    Returns the domains that were rebuilt. The book is generated at most once.
    """
    stale = [d for d in SEEDED if force or not is_current(store_path(settings.data_dir, d), settings)]
    if stale:
        book = generate_book(settings.seed, settings.as_of)
        for domain in stale:
            fill = SEEDED[domain]
            rebuild(store_path(settings.data_dir, domain), settings, lambda conn, fill=fill: fill(conn, book))
    return stale


def reset_all(data_dir: str | Path | None = None, seed: int | None = None, as_of: date | str | None = None) -> Settings:
    """Put every store back to the seeded state and delete all drafts."""
    settings = load_settings(data_dir, seed, as_of)
    seed_stores(settings, force=True)
    drafts.DraftsStore(store_path(settings.data_dir, "drafts")).clear()
    return settings


def build_servers(
    data_dir: str | Path | None = None, seed: int | None = None, as_of: date | str | None = None
) -> dict[str, FastMCP]:
    """One FastMCP server per domain, keyed by domain name. Seeds the stores on first use.

    Every server checks the caller token before any tool runs (caller.py). A
    call with no valid token is refused, whether it comes over HTTP or from a
    client in the same process.
    """
    settings = load_settings(data_dir, seed, as_of)
    seed_stores(settings)

    def path(domain: str) -> Path:
        return store_path(settings.data_dir, domain)

    servers = {
        "banking": banking.build_server(banking.BankingStore(path("banking")), settings.as_of),
        "profile": profile.build_server(profile.ProfileStore(path("profile")), settings.as_of),
        "planning": planning.build_server(planning.PlanningStore(path("planning")), settings.seed, settings.as_of),
        "products": products.build_server(products.ProductsStore(path("products")), settings.as_of),
        "scoring": scoring.build_server(scoring.ScoringStore(path("scoring")), settings.as_of),
        "drafts": drafts.build_server(drafts.DraftsStore(path("drafts"))),
    }
    for domain, server in servers.items():
        server.add_middleware(CallerCheck(domain, caller_key, WRITE_TOOLS.get(domain, ())))
    return servers
