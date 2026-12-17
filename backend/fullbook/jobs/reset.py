"""The demo reset: back to the morning after a fresh overnight run.

    python -m fullbook.jobs.reset [--top 12] [--no-seed]

This is an admin job, not something the app can do. It needs the owner
connection (ADMIN_DATABASE_URL) and the gateways' admin secret, and the app is
given neither. Run it with `make demo-reset`, which stops the app, runs this
job in its own one-shot container, and starts the app again.

1. Drop and recreate the app's tables and the checkpoint tables, as the owner
   role. The audit table is never edited in place; it is replaced as a whole.
2. Ask the gateways service to restore its generated data and delete all drafts.
3. Run the overnight job again with the scripted model, as the app role.

The reset leaves no audit row, because it replaces the audit table. It prints
what it did, and the container log is the only record. It exists for the demo
and has no place in a real deployment.
"""

from __future__ import annotations

import argparse
import asyncio

import httpx

from fullbook.agents.service import open_agents
from fullbook.config import check_settings, get_settings
from fullbook.stores.migrate import reset as reset_database

from .overnight import DEFAULT_TOP, OvernightResult, run_overnight, summary


async def reset_gateways(gateways_url: str | None = None) -> None:
    """Ask the gateways service to restore its data and delete all drafts.

    This is the one call to the gateways that is not a tool call. It carries
    the admin secret, and the gateways refuse it without one.
    """
    settings = get_settings()
    secret = settings.gateways_admin_secret
    if secret is None:
        # The settings have no default for it. Only this job's environment holds it.
        raise RuntimeError("GATEWAYS_ADMIN_SECRET is not set. Only the reset job is given it.")
    url = (gateways_url or settings.gateways_url).rstrip("/")
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(f"{url}/admin/reset", headers={"X-Admin-Secret": secret.get_secret_value()})
        response.raise_for_status()


async def reset_demo(seed: bool = True, top: int = DEFAULT_TOP) -> OvernightResult | None:
    """Clear everything and, unless `seed` is false, prepare the overnight queue again.

    The app must not be running: it keeps what it has read in memory, and a
    plan run in progress would write into tables that are being replaced.
    """
    await reset_database()
    await reset_gateways()
    if not seed:
        return None
    async with open_agents() as agents:
        return await run_overnight(agents, top, provider="scripted")


async def _main(seed: bool, top: int) -> int:
    result = await reset_demo(seed, top)
    print("The demo is reset." + ("" if result else " The queue is empty."))
    if result:
        print(summary(result))
    return 1 if result and result.failed else 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reset the demo: clear the app's data and the drafts, then seed again."
    )
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, help="how many households to plan (default 12)")
    parser.add_argument("--no-seed", action="store_true", help="leave the queue empty")
    args = parser.parse_args()
    check_settings(process="reset")
    raise SystemExit(asyncio.run(_main(not args.no_seed, args.top)))


if __name__ == "__main__":
    main()
