"""The overnight job: scan the uncovered book, then prepare a plan for the households that matter most.

    python -m fullbook.jobs.overnight [--top 12]

1. The insight scan reads every uncovered household, finds signals and scores it.
2. The plan graph runs for the top households by score. The five hand-fixed
   uncovered households are always included, because the demo depends on them.

Every plan stops at the advisor. Nothing is approved or released here.
It uses the configured model. With MODEL_PROVIDER=scripted it needs no key.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass, field

from fullbook.agents.service import Agents, open_agents
from fullbook.config import check_settings
from fullbook.domain.models import Plan

log = logging.getLogger(__name__)

DEFAULT_TOP = 12
FIXED_HOUSEHOLDS = ("HH-0007", "HH-0019", "HH-0023", "HH-0031", "HH-0042")


@dataclass
class OvernightResult:
    households_scanned: int = 0
    insights: int = 0
    plans: list[Plan] = field(default_factory=list)
    failed: str | None = None


def choose_households(scores: dict[str, float], top: int, always: tuple[str, ...] = FIXED_HOUSEHOLDS) -> list[str]:
    """The households to plan: `always` first, then the highest scores, `top` in all. Highest score first."""
    by_score = sorted(scores, key=lambda hh: (-scores[hh], hh))
    chosen = [hh for hh in by_score if hh in always]
    chosen += [hh for hh in by_score if hh not in always][: max(0, top - len(chosen))]
    return sorted(chosen, key=lambda hh: (-scores[hh], hh))


async def run_overnight(agents: Agents, top: int = DEFAULT_TOP, provider: str | None = None) -> OvernightResult:
    """Scan, score and plan. `provider="scripted"` forces the scripted model, for the seeded run."""
    scan = await agents.insights.scan(provider)
    if scan.failed:
        return OvernightResult(failed=f"The insight scan failed: {scan.failed}")
    result = OvernightResult(households_scanned=len(scan.households), insights=len(scan.insights))
    names = {h.household_id: h.name for h in scan.households}
    scores = {hh: score.score for hh, score in scan.scores.items()}
    for household_id in choose_households(scores, top):
        plan = await agents.plans.prepare(household_id, names.get(household_id), provider)
        log.info("%s %s: %s, %s", plan.plan_id, plan.household_name, plan.lane.value, plan.status.value)
        result.plans.append(plan)
    return result


def summary(result: OvernightResult) -> str:
    if result.failed:
        return result.failed
    lines = [
        f"Scanned {result.households_scanned} uncovered households and wrote {result.insights} insight cards.",
        f"Prepared {len(result.plans)} plans. Each one is waiting for an advisor.",
    ]
    for plan in result.plans:
        score = f"{plan.score.score:5.1f}" if plan.score else "     "
        lines.append(
            f"  {plan.plan_id:<12} {score}  {plan.lane.value:<12} {plan.status.value:<10} "
            f"{plan.household_name}: {plan.headline}"
        )
    return "\n".join(lines)


async def _main(top: int) -> int:
    async with open_agents() as agents:
        result = await run_overnight(agents, top)
    print(summary(result))
    return 1 if result.failed or any(p.status.value == "failed" for p in result.plans) else 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the overnight job: insight scan, then plans for the top households."
    )
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, help="how many households to plan (default 12)")
    logging.basicConfig(level=logging.WARNING)
    check_settings(process="app")  # the job runs as the app role, with the app's keys
    raise SystemExit(asyncio.run(_main(parser.parse_args().top)))


if __name__ == "__main__":
    main()
