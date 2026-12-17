"""The scripted model, driven through real tool loops against the real gateway servers."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Statement
from fullbook.governance import evidence as evidence_checks
from fullbook.governance.evidence import check_statements, number_citations
from fullbook.governance.lane import choose_lane
from fullbook.model import scripted
from fullbook.model.factory import get_chat_model, live_runs_available, model_info
from fullbook.model.prompts import ask_messages, checker_messages, insight_messages, split_follow_ups
from fullbook.model.schemas import CheckerReport, InsightSignal, InsightText
from fullbook.model.scripted import CAN_ANSWER, ScriptedChatModel
from fullbook.model.usage import estimate_cost, read_usage
from fullbook.tools.catalogue import CATALOGUE
from fullbook.tools.scopes import SCOPE_TABLE, in_scope

from .planner_loop import gather_brief, run_planner


def refusals(record) -> int:
    return sum(1 for _, decision in record.proposals if not decision.allowed)


def all_results(record):
    return [r for _, decision in record.proposals for r in decision.results]


# ---- planner ---------------------------------------------------------------


async def test_hh0007_is_refused_by_the_cash_floor_then_replans_to_105000(world):
    record = await run_planner(world, world.run("HH-0007"))

    invest = record.of_kind("invest_cash")
    assert [(a["amount"], a["portfolio_id"], d.allowed) for a, d in invest] == [
        (180_000, "MP-BAL", False),
        (105_000, "MP-BAL", True),
    ]
    refusal = invest[0][1].denials[0]
    assert refusal.rule_id == "R3-cash-floor"
    assert refusal.max_allowed == 107_200
    assert refusal.facts["cash_floor"] == 106_800
    # The model writes no title and no headline. The app builds both in code.
    assert (
        "title" not in invest[1][0]
        and record.tools.plan.recommendations[0].title == "Invest $105,000 in Balanced Growth"
    )

    # It looked at the shelf and ran a projection before each proposal.
    assert record.tool_names[:4] == ["list_portfolios", "list_transactions", "project_plan", "propose_recommendation"]
    assert record.tool_names.count("project_plan") == 2

    # The maturing deposit and the money at Larkspur Securities become their own recommendations.
    ((cd_args, cd_decision),) = record.of_kind("reinvest_maturing_cd")
    assert cd_decision.allowed and cd_args["amount"] == 85_000 and cd_args["portfolio_id"] == "MP-BAL"
    ((held_args, held_decision),) = record.of_kind("consolidate_held_away")
    assert held_decision.allowed and held_args["amount"] == 60_000
    assert "Larkspur Securities" in record.tools.plan.recommendations[-1].title
    assert any(s["inferred"] for s in held_args["rationale"])

    assert record.finish and set(record.finish) == {"summary"}
    assert record.tools.plan.headline.startswith("Invest $105,000 in Balanced Growth")
    assert record.findings and record.questions
    assert record.tool_names[-1] == "finish"
    assert record.turns <= 12

    lane = choose_lane(all_results(record), refusals(record))
    assert lane.lane.value == "fast" and lane.status.value == "ready"


async def test_hh0031_is_refused_for_suitability_then_the_cash_floor_then_passes(world):
    record = await run_planner(world, world.run("HH-0031"))

    invest = record.of_kind("invest_cash")
    assert [(a["amount"], a["portfolio_id"], d.allowed) for a, d in invest] == [
        (110_000, "MP-GRO", False),  # Long-Term Growth for a conservative customer
        (110_000, "MP-CON", False),  # right portfolio, too much
        (95_000, "MP-CON", True),
    ]
    assert [d.denials[0].rule_id for _, d in invest[:2]] == ["R2-shelf-and-suitability", "R3-cash-floor"]
    assert invest[1][1].denials[0].max_allowed == 98_800
    assert record.turns <= 12

    lane = choose_lane(all_results(record), refusals(record))
    assert lane.lane.value == "full_review"  # two refusals


async def test_hh0019_stale_record_ends_in_a_data_request_only(world):
    record = await run_planner(world, world.run("HH-0019"))
    assert [(a["kind"], d.allowed) for a, d in record.proposals] == [("invest_cash", False), ("request_data", True)]
    assert record.proposals[0][1].denials[0].rule_id == "R1-record-fresh"
    lane = choose_lane(all_results(record), refusals(record))
    assert (lane.lane.value, lane.status.value) == ("data_request", "needs_data")


async def test_hh0042_large_amount_goes_to_full_review(world):
    record = await run_planner(world, world.run("HH-0042"))
    ((args, decision),) = record.of_kind("invest_cash")
    assert decision.allowed and args["amount"] == 580_000 and args["portfolio_id"] == "MP-GRO"
    assert choose_lane(all_results(record), refusals(record)).lane.value == "full_review"


# The scripted planner writes one wrong figure, for HH-0042 only. See DELIBERATE_FAULT_HOUSEHOLD.
DELIBERATE_FAULTS = {"HH-0007": 0, "HH-0019": 0, "HH-0023": 0, "HH-0031": 0, "HH-0042": 1}


@pytest.mark.parametrize("household_id", list(DELIBERATE_FAULTS))
async def test_every_planner_statement_survives_the_checks_but_the_one_deliberate_fault(world, household_id):
    run = world.run(household_id)
    record = await run_planner(world, run)
    statements = [
        Statement(
            statement_id=f"s{i}", text=s["text"], refs=s["refs"], inferred=s.get("inferred", False), section="finding"
        )
        for i, s in enumerate(record.statements())
    ]
    assert len(statements) >= 8

    # Every statement cites records the run read, the deliberate fault included.
    registry = await world.stores.evidence.all(run.run_id)
    kept, dropped = check_statements(statements, set(registry))
    assert dropped == []

    # The code figure check finds the fault, and nothing else.
    wrong = [s for s in kept if evidence_checks.unsupported_figures(s.text, [registry[r] for r in s.refs])]
    assert len(wrong) == DELIBERATE_FAULTS[household_id]
    assert scripted.planner.DELIBERATE_FAULT_HOUSEHOLD == "HH-0042"

    # The scripted checker gives one verdict for each statement, and agrees with the code check.
    checker = get_chat_model("checker").with_structured_output(CheckerReport)
    report = await checker.ainvoke(checker_messages(kept, registry))
    assert len(report.verdicts) == len(kept)
    assert [v.statement_id for v in report.verdicts if not v.supported] == [s.statement_id for s in wrong]


async def test_the_deliberate_fault_can_be_switched_off(world, monkeypatch):
    monkeypatch.setattr(scripted.planner, "DELIBERATE_FAULT_HOUSEHOLD", None)
    run = world.run("HH-0042")
    record = await run_planner(world, run)
    registry = await world.stores.evidence.all(run.run_id)
    assert not any(
        evidence_checks.unsupported_figures(s["text"], [registry[r] for r in s["refs"]]) for s in record.statements()
    )


async def test_the_planner_is_deterministic(world):
    first = await run_planner(world, world.run("HH-0007", run_id="a"))
    second = await run_planner(world, world.run("HH-0007", run_id="b"))
    assert [m.tool_calls for m in first.messages if isinstance(m, AIMessage)] == [
        m.tool_calls for m in second.messages if isinstance(m, AIMessage)
    ]


async def test_there_is_one_planner_prompt_and_its_tool_list_is_built_from_the_catalogue(world):
    """Two planner prompts, and tool descriptions written out again in the prompt."""
    import fullbook
    from fullbook.model import prompts

    package = Path(fullbook.__file__).parent
    holders = [p.relative_to(package).as_posix() for p in package.rglob("*.py") if '"""ROLE: planner' in p.read_text()]
    assert holders == ["model/prompts.py"]
    assert not (package / "agents" / "prompts.py").exists()

    brief = await gather_brief(world, world.run("HH-0007"))
    bound = SCOPE_TABLE.model_specs("agent:planner")
    system = prompts.planner_messages(brief, "Harbourline Bank", 7, bound)[0].content
    assert system.startswith("ROLE: planner\n") and "Harbourline Bank" in system and "at most 7 turns" in system
    # One line for each tool the model is bound to, in the catalogue's own words, and no line for any other tool.
    listed = [line for line in system.splitlines() if re.match(r"- [a-z_]+: ", line)]
    assert listed == [f"- {spec.model_name}: {spec.description}" for spec in bound]
    assert len(listed) == 7
    # A tool that is not bound is not described. Take one away and its line goes with it.
    fewer = prompts.planner_messages(brief, "Harbourline Bank", 7, bound[:-1])[0].content
    assert f"- {bound[-1].model_name}: " not in fewer
    # The template itself names no tool description: the text of every one is in the catalogue only.
    for spec in bound:
        assert spec.description not in prompts.PLANNER_SYSTEM


def test_the_models_are_bound_to_tools_generated_from_the_catalogue():
    planner = SCOPE_TABLE.model_tools("agent:planner")
    assert [d["function"]["name"] for d in planner] == [
        "list_portfolios", "project_plan", "list_transactions", "propose_recommendation",
        "add_finding", "add_open_question", "finish",
    ]  # fmt: skip
    by_name = {d["function"]["name"]: d["function"] for d in planner}
    # The run supplies the household, so the planner model is not even offered the argument.
    assert "household_id" not in by_name["project_plan"]["parameters"]["properties"]
    assert "household_id" not in by_name["list_transactions"]["parameters"].get("required", [])
    # The model is not asked for a title or a headline. Both are built in code.
    assert "title" not in by_name["propose_recommendation"]["parameters"]["properties"]
    assert "headline" not in by_name["finish"]["parameters"]["properties"]

    ask = {d["function"]["name"]: d["function"] for d in SCOPE_TABLE.model_tools("agent:ask")}
    assert {"find_tools", "describe_tool", "get_plan", "list_insights"} <= set(ask)
    # The Ask agent reads across the book, so it names the household itself.
    assert "household_id" in ask["get_accounts"]["parameters"]["required"]
    for definition in [*planner, *SCOPE_TABLE.model_tools("agent:ask")]:
        spec = CATALOGUE.by_model_name(definition["function"]["name"])
        assert spec is not None and definition["function"]["description"] == spec.description
        actor = "agent:planner" if definition in planner else "agent:ask"
        assert in_scope(actor, spec.name) and not spec.writes


# ---- checker ---------------------------------------------------------------

CASH = Evidence(ref="banking:totals:HH-0007:liquid_cash", label="Liquid cash", value="$214,000.00", source="banking")
SPEND = Evidence(
    ref="banking:cashflow:HH-0007:spending", label="Average monthly spending", value="9800.0", source="banking"
)


async def test_the_checker_marks_a_figure_that_is_not_in_the_cited_evidence():
    statements = [
        Statement(statement_id="ok", text="Liquid cash is $214,000 and spending is $9,800 a month.",
                  refs=[CASH.ref, SPEND.ref], section="finding"),
        Statement(statement_id="wrong", text="Liquid cash is $241,000.", refs=[CASH.ref], section="finding"),
        Statement(statement_id="wrong-source", text="Spending is $9,800 a month.", refs=[CASH.ref], section="finding"),
        Statement(statement_id="no-figures", text="The risk tolerance on record is balanced.", refs=[CASH.ref],
                  section="finding"),
    ]  # fmt: skip
    checker = get_chat_model("checker").with_structured_output(CheckerReport)
    report = await checker.ainvoke(checker_messages(statements, {CASH.ref: CASH, SPEND.ref: SPEND}))
    verdicts = {v.statement_id: v for v in report.verdicts}
    assert verdicts["ok"].supported and verdicts["no-figures"].supported
    assert not verdicts["wrong"].supported and "$241,000" in verdicts["wrong"].reason
    assert not verdicts["wrong-source"].supported


def test_the_figure_check_is_not_the_scripted_models_own():
    """The check lives in governance and runs for every provider. The script only borrows it."""
    from pathlib import Path

    assert scripted.planner.unsupported_figures is evidence_checks.unsupported_figures
    assert scripted.checker.unsupported_figures is evidence_checks.unsupported_figures
    for module in Path(scripted.__file__).parent.glob("*.py"):
        assert "def unsupported_figures" not in module.read_text(encoding="utf-8"), module.name


def test_the_script_has_one_module_for_each_role():
    from pathlib import Path

    modules = sorted(path.stem for path in Path(scripted.__file__).parent.glob("*.py"))
    assert modules == ["__init__", "ask", "chat_model", "checker", "conversation", "insight", "planner"]


# ---- insight ---------------------------------------------------------------


async def test_the_insight_role_writes_a_card_from_the_facts_given():
    model = get_chat_model("insight").with_structured_output(InsightText)
    signal = InsightSignal(
        kind="money_in_motion", household_id="HH-0007", household_name="The Adeyemi-Clarke household",
        amount=60_000, counterparty="Larkspur Securities", monthly_amount=2_500, months=24,
    )  # fmt: skip
    card = await model.ainvoke(insight_messages(signal))
    assert card.headline == "$2,500 a month is leaving for Larkspur Securities"
    assert "24 months" in card.detail and "$60,000" in card.detail

    for kind in ("maturing_deposit", "idle_cash", "stale_record", "life_event", "upcoming_commitment"):
        other = await model.ainvoke(
            insight_messages(InsightSignal(kind=kind, household_id="HH-0019", household_name="The Marchetti household"))
        )
        assert other.headline and other.detail


# ---- ask -------------------------------------------------------------------

PLAN_ENVELOPE = {
    "data": {
        "plan_id": "PLAN-0007-1",
        "recommendations": [
            {
                "title": "Invest $105,000 in Balanced Growth",
                "denied_attempts": [
                    {
                        "rule_id": "R3-cash-floor",
                        "message": "Investing $180,000 would leave $34,000 in cash. The floor is $106,800.",
                        "facts": {"evidence_refs": ["banking:totals:HH-0007:liquid_cash"]},
                    }
                ],
            }
        ],
    },
    "evidence": [CASH.model_dump(mode="json")],
}

INSIGHTS_ENVELOPE = {
    "data": [
        {"kind": "money_in_motion", "household_name": "The Lindqvist-Osei household", "amount": 43_200,
         "headline": "$1,800 a month is leaving for Tidewater Retirement",
         "evidence": [{"ref": "banking:external_flow:HH-0023:tidewater-retirement"}]},
        {"kind": "money_in_motion", "household_name": "The Adeyemi-Clarke household", "amount": 60_000,
         "headline": "$2,500 a month is leaving for Larkspur Securities",
         "evidence": [{"ref": "banking:external_flow:HH-0007:larkspur-securities"}]},
        {"kind": "maturing_deposit", "household_name": "The Adeyemi-Clarke household", "amount": 85_000,
         "headline": "$85,000 deposit matures on 2027-01-20", "evidence": [{"ref": "banking:account:ACC-00073"}]},
    ],
    "evidence": [
        {"ref": "banking:external_flow:HH-0023:tidewater-retirement", "label": "l", "value": "v", "source": "banking"},
        {"ref": "banking:external_flow:HH-0007:larkspur-securities", "label": "l", "value": "v", "source": "banking"},
        {"ref": "banking:account:ACC-00073", "label": "l", "value": "v", "source": "banking"},
    ],
}  # fmt: skip


ASK_SCOPE = [spec.name for spec in SCOPE_TABLE.specs("agent:ask")]


async def ask(world, question: str, household_id: str | None = None, plan_id: str | None = None):
    """A minimal Ask loop with every tool of the Ask scope bound: returns the tools called and the final text.

    Gateway tools run through the executor against the real servers. The reads
    of the app's own stores are given fixed answers here.
    """
    run = world.run(household_id or "HH-0007", run_id="ask-run")
    tools = world.tools.as_actor("agent:ask")
    model = get_chat_model("ask").bind_tools(SCOPE_TABLE.model_tools("agent:ask", ASK_SCOPE))
    messages = ask_messages(question, household_id=household_id, plan_id=plan_id)
    called: list[str] = []
    for _ in range(4):
        reply = await model.ainvoke(messages)
        messages.append(reply)
        if not reply.tool_calls:
            return called, str(reply.content), run
        for call in reply.tool_calls:
            spec = CATALOGUE.by_model_name(call["name"])
            assert spec is not None, call["name"]
            spec.parse_arguments(call["args"])  # the script must fit the schema it is bound to
            called.append(call["name"])
            if not spec.local:
                envelope = await tools.call(spec.name, call["args"], run)
                result = envelope.model_dump(mode="json")
            else:
                result = {"get_plan": PLAN_ENVELOPE, "list_insights": INSIGHTS_ENVELOPE}[call["name"]]
            messages.append(ToolMessage(json.dumps(result), tool_call_id=call["id"]))
    raise AssertionError("the ask model did not answer")


async def test_ask_cash_position_reads_the_records_and_cites_them(world):
    called, text, run = await ask(world, "What is the cash position?", household_id="HH-0007")
    assert called == ["get_accounts", "get_cash_flow_summary"]

    body, follow_ups = split_follow_ups(text)
    answer = number_citations(body, await world.stores.evidence.all(run.run_id))
    assert answer.text.startswith("Liquid cash is $214,000 [1].")
    assert "$9,800 a month [2]" in answer.text and "22 months of spending" in answer.text
    assert [c.ref for c in answer.citations][:2] == [
        "banking:totals:HH-0007:liquid_cash",
        "banking:cashflow:HH-0007:spending",
    ]
    assert answer.unknown_refs == []
    assert follow_ups


async def test_ask_what_was_refused_and_why(world):
    called, text, _ = await ask(world, "What did the policy refuse, and why?", plan_id="PLAN-0007-1")
    assert called == ["get_plan"]
    assert "R3-cash-floor" in text and "$106,800" in text
    assert "[banking:totals:HH-0007:liquid_cash]" in text


async def test_ask_why_this_household_was_flagged(world):
    called, text, _ = await ask(world, "Why was this household flagged?", household_id="HH-0007")
    assert called == ["score_household", "list_insights"]
    assert "scored 69 out of 100" in text and "[scoring:score:HH-0007]" in text


async def test_ask_what_is_maturing(world):
    called, text, _ = await ask(world, "What is maturing for HH-0007?")
    assert called == ["get_accounts"]
    assert "$85,000 matures on 2027-01-20 [banking:account:ACC-00028]" in text


async def test_ask_who_has_the_most_held_away(world):
    called, text, _ = await ask(world, "Who has the most held away?")
    assert called == ["list_insights"]
    lines = [line for line in text.splitlines() if line[:2] in ("1.", "2.")]
    assert "Adeyemi-Clarke" in lines[0] and "$60,000" in lines[0]
    assert "Lindqvist-Osei" in lines[1]


async def test_ask_ranks_held_away_by_the_household_total_not_by_one_firm(world, monkeypatch):
    """A household that pays two firms has two cards. It is ranked by their sum, as its plan is."""

    def card(household: str, name: str, firm: str, amount: int) -> dict:
        ref = f"banking:external_flow:{household}:{firm}"
        return {
            "kind": "money_in_motion", "household_id": household, "household_name": name, "amount": amount,
            "evidence": [{"ref": ref}, {"ref": f"banking:cashflow:{household}:held_away"}],
        }  # fmt: skip

    cards = [
        card("HH-0011", "The Halvorsen household", "tidewater-retirement", 64_800),
        card("HH-0050", "The Sandoval household", "larkspur-securities", 67_200),
        card("HH-0011", "The Halvorsen household", "quillmere-invest", 21_500),
        card("HH-0007", "The Adeyemi-Clarke household", "larkspur-securities", 60_000),
    ]
    refs = {e["ref"] for c in cards for e in c["evidence"]}
    envelope = {"data": cards, "evidence": [{"ref": r, "label": "l", "value": "v", "source": "banking"} for r in refs]}
    monkeypatch.setitem(globals(), "INSIGHTS_ENVELOPE", envelope)

    _, text, _ = await ask(world, "Which households with no advisor hold the most elsewhere?")

    first, second, third = [line for line in text.splitlines() if line[:2] in ("1.", "2.", "3.")]
    assert first.startswith("1. The Halvorsen household: about $86,300 across 2 firms")
    # Each firm's own record is cited, and the record that holds the total.
    for ref in ("external_flow:HH-0011:tidewater-retirement", "external_flow:HH-0011:quillmere-invest"):
        assert f"[banking:{ref}]" in first
    assert "[banking:cashflow:HH-0011:held_away]" in first
    assert second.startswith("2. The Sandoval household: about $67,200 [") and "firms" not in second
    assert third.startswith("3. The Adeyemi-Clarke household: about $60,000 [")


async def test_ask_says_what_it_can_answer_for_anything_else(world):
    called, text, _ = await ask(world, "What will interest rates do next year?", household_id="HH-0007")
    assert called == [] and text == CAN_ANSWER


async def test_ask_asks_for_a_household_when_one_is_needed(world):
    called, text, _ = await ask(world, "What is the cash position?")
    assert called == [] and "name one like HH-0007" in text


# ---- the model object ------------------------------------------------------


def test_the_scripted_model_is_the_default_and_needs_a_role():
    model = get_chat_model("planner")
    assert isinstance(model, ScriptedChatModel)
    assert model_info().model_dump() == {"provider": "scripted", "model": "scripted-1", "scripted": True}
    assert live_runs_available() is False
    with pytest.raises(ValueError, match="ROLE"):
        model.invoke([SystemMessage("You are helpful."), HumanMessage("hello")])


def test_a_real_provider_is_created_through_langchain(monkeypatch):
    from langchain_anthropic import ChatAnthropic

    from fullbook.config import get_settings

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    get_settings.cache_clear()
    model = get_chat_model("planner")
    assert isinstance(model, ChatAnthropic) and model.model == "claude-sonnet-5-5"
    assert model_info().model_dump() == {"provider": "anthropic", "model": "claude-sonnet-5-5", "scripted": False}
    assert live_runs_available() is True
    assert isinstance(get_chat_model("planner", provider="scripted"), ScriptedChatModel)  # the seeded run


def test_a_separate_checker_model_can_be_set(monkeypatch):
    """CHECKER_MODEL_NAME gives the checker a different model from the one that writes the plan."""
    from langchain_anthropic import ChatAnthropic

    from fullbook.agents.runtime import structured_model
    from fullbook.config import get_settings
    from fullbook.model.factory import resolve_model

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-real-key")
    get_settings.cache_clear()
    # With no checker setting, every role uses the one model.
    assert resolve_model("checker") == resolve_model("planner") == ("anthropic", "claude-sonnet-5-5")

    monkeypatch.setenv("CHECKER_MODEL_NAME", "claude-haiku-5-5")
    get_settings.cache_clear()
    planner, checker = get_chat_model("planner"), get_chat_model("checker")
    assert isinstance(checker, ChatAnthropic)
    assert (planner.model, checker.model) == ("claude-sonnet-5-5", "claude-haiku-5-5")
    assert get_chat_model("ask").model == get_chat_model("insight").model == "claude-sonnet-5-5"
    # The audit log names the model each role really used.
    assert model_info(role="checker").model == "claude-haiku-5-5" and model_info().model == "claude-sonnet-5-5"
    assert structured_model("checker", "anthropic", CheckerReport) is not None
    # A run forced to the scripted model is scripted for the checker too.
    assert isinstance(get_chat_model("checker", provider="scripted"), ScriptedChatModel)
    assert model_info("scripted", role="checker").scripted

    # The checker can also be given another provider.
    monkeypatch.setenv("CHECKER_MODEL_PROVIDER", "scripted")
    get_settings.cache_clear()
    assert isinstance(get_chat_model("checker"), ScriptedChatModel)
    assert isinstance(get_chat_model("planner"), ChatAnthropic)


def test_usage_and_cost():
    reply = AIMessage(
        content="x", usage_metadata={"input_tokens": 12_000, "output_tokens": 800, "total_tokens": 12_800}
    )
    usage = read_usage(reply, "claude-sonnet-5-5")
    assert (usage.tokens_in, usage.tokens_out) == (12_000, 800)
    assert usage.cost_usd == pytest.approx(12_000 * 2 / 1e6 + 800 * 10 / 1e6)
    assert read_usage(reply, "a-model-with-no-price").cost_usd is None
    assert read_usage(AIMessage(content="scripted")).model_dump() == {
        "tokens_in": None,
        "tokens_out": None,
        "cost_usd": None,
    }
    assert estimate_cost("claude-sonnet-5-5", None, 10) is None
