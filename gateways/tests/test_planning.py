"""The planning engine: deterministic, seeded, and honest about bad inputs."""

from __future__ import annotations

import pytest
from conftest import AS_OF, SEED, call, call_raw
from fastmcp.exceptions import ToolError

from fullbook_gateways.servers import build_servers

ARGS = {"household_id": "HH-0007", "invest_amount": 105_000, "portfolio_id": "MP-BAL"}


async def test_same_inputs_give_the_same_projection_and_id(servers):
    first = await call(servers["planning"], "project_plan", **ARGS)
    second = await call(servers["planning"], "project_plan", **ARGS)
    assert first == second
    assert first["data"]["seed"] == SEED


async def test_a_fresh_data_directory_gives_the_same_projection(servers, tmp_path):
    here = await call(servers["planning"], "project_plan", **ARGS)
    there = await call(build_servers(tmp_path, SEED, AS_OF)["planning"], "project_plan", **ARGS)
    assert here == there


async def test_different_inputs_give_a_different_id(servers):
    ids = set()
    for changes in (
        {},
        {"invest_amount": 100_000},
        {"portfolio_id": "MP-CON"},
        {"years": 10},
        {"monthly_contribution": 500},
    ):
        ids.add((await call(servers["planning"], "project_plan", **{**ARGS, **changes}))["data"]["projection_id"])
    assert len(ids) == 5


async def test_projection_shape(servers):
    data = (await call(servers["planning"], "project_plan", **ARGS))["data"]
    assert data["inputs"] == {
        "invest_amount": 105_000,
        "portfolio_id": "MP-BAL",
        "monthly_contribution": 0,
        "years": 20,
    }
    assert len(data["baseline"]) == len(data["proposed"]) == 21
    assert [p["year"] for p in data["baseline"]] == list(range(2026, 2047))
    assert data["baseline"][0]["age"] == 46

    start_base, start_new = data["baseline"][0], data["proposed"][0]
    assert (start_base["liquid_cash"], start_base["invested"]) == (214_000.00, 0.00)
    assert (start_new["liquid_cash"], start_new["invested"]) == (109_000.00, 105_000.00)
    assert start_base["total"] == start_new["total"] == 299_000.00  # the certificate of deposit is counted

    assert data["proposed"][-1]["total"] > data["baseline"][-1]["total"]
    assert [g["goal_id"] for g in data["goal_results"]] == ["GOAL-0007-1", "GOAL-0007-2"]
    for goal in data["goal_results"]:
        assert 0 <= goal["probability_baseline"] <= 1 and 0 <= goal["probability_proposed"] <= 1
    retirement = data["goal_results"][0]
    assert retirement["probability_proposed"] > retirement["probability_baseline"]
    assert "2,000 simulated paths" in data["method"] and "not a forecast" in data["method"]


async def test_baseline_does_not_depend_on_the_proposal(servers):
    small = (await call(servers["planning"], "project_plan", **{**ARGS, "invest_amount": 50_000}))["data"]
    large = (await call(servers["planning"], "project_plan", **ARGS))["data"]
    assert small["baseline"] == large["baseline"]
    assert [g["probability_baseline"] for g in small["goal_results"]] == [
        g["probability_baseline"] for g in large["goal_results"]
    ]


async def test_no_change_means_proposed_equals_baseline(servers):
    data = (await call(servers["planning"], "project_plan", household_id="HH-0031", invest_amount=0))["data"]
    assert data["proposed"] == data["baseline"]
    assert all(g["probability_proposed"] == g["probability_baseline"] for g in data["goal_results"])
    assert data["inputs"]["portfolio_id"] is None


async def test_the_engine_projects_an_off_shelf_portfolio_without_judging_it(servers):
    """Shelf and suitability are policy. Policy lives in the app, not in the engine."""
    data = (
        await call(
            servers["planning"], "project_plan", household_id="HH-0042", invest_amount=300_000, portfolio_id="MP-THM"
        )
    )["data"]
    assert data["inputs"]["portfolio_id"] == "MP-THM"


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"invest_amount": 300_000}, "more than the liquid cash"),
        ({"portfolio_id": "MP-NOPE"}, "No portfolio with id MP-NOPE"),
    ],
)
async def test_bad_inputs_are_tool_errors(servers, changes, message):
    with pytest.raises(ToolError, match=message):
        await call_raw(servers["planning"], "project_plan", {**ARGS, **changes})


@pytest.mark.parametrize("changes", [{"invest_amount": -1}, {"years": 0}, {"years": 99}, {"monthly_contribution": -5}])
async def test_out_of_range_arguments_are_refused(servers, changes):
    # The match makes sure it is the bounds that refuse, not the caller check.
    with pytest.raises(ToolError, match="validation error"):
        await call_raw(servers["planning"], "project_plan", {**ARGS, **changes})
