"""The catalogue, the scopes, what a model is bound to, the Controls view, and the shape of the tooling layer."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from pydantic import BaseModel

import fullbook
from fullbook.tools import arguments as args
from fullbook.tools.catalogue import CATALOGUE, DISCOVERY_TOOLS, GATEWAY_TOOLS, LOCAL_TOOLS
from fullbook.tools.executor import controls_view, tool_infos
from fullbook.tools.guards import GUARD_RULES, GUARDS
from fullbook.tools.scopes import SCOPE_TABLE, SCOPES, tools_in_scope
from fullbook.tools.spec import Catalogue, ToolSpec

PACKAGE = Path(fullbook.__file__).parent

FORBIDDEN = re.compile(
    r"trade|order|buy|sell|purchase|transfer|pay|wire|send|email|sms|message|notify|deny|decline|reject|close|"
    r"update|delete|change|set_"
)


# ---- one definition per tool ---------------------------------------------------------------------


def test_the_catalogue_holds_every_tool_once():
    assert len(GATEWAY_TOOLS) == 13 and len(LOCAL_TOOLS) == 9 and len(CATALOGUE) == 22
    assert {spec.group for spec in GATEWAY_TOOLS} == {"banking", "profile", "planning", "products", "scoring", "drafts"}
    assert {spec.name for spec in LOCAL_TOOLS} == {
        "plan.propose_recommendation", "plan.add_finding", "plan.add_open_question", "plan.finish",
        "book.get_plan", "book.list_queue", "book.list_insights",
        "catalogue.find_tools", "catalogue.describe_tool",
    }  # fmt: skip
    assert all(spec.local for spec in LOCAL_TOOLS) and not any(spec.local for spec in GATEWAY_TOOLS)
    for spec in CATALOGUE:
        assert spec.description and "\n" not in spec.description, spec.name
        assert issubclass(spec.arguments, BaseModel) and spec.arguments.model_config.get("extra") == "forbid", spec.name
        assert spec.result_schema(), spec.name  # every tool declares the shape of what it returns
        assert spec.timeout_seconds > 0
    # A model calls a tool by the part after the dot, so those must not clash.
    assert len({spec.model_name for spec in CATALOGUE}) == len(CATALOGUE)


def test_a_catalogue_refuses_two_tools_with_one_name():
    spec = CATALOGUE["banking.get_accounts"]
    with pytest.raises(ValueError, match="twice"):
        Catalogue([spec, spec])
    clash = ToolSpec(name="other.get_accounts", description="d", arguments=args.GetAccountsArgs, result=dict)
    with pytest.raises(ValueError, match="would both be called get_accounts"):
        Catalogue([spec, clash])
    with pytest.raises(ValueError, match="not a tool name"):
        ToolSpec(name="no_group", description="d", arguments=args.GetAccountsArgs, result=dict)


def test_no_tool_trades_sends_or_denies():
    for spec in CATALOGUE:
        assert not FORBIDDEN.search(spec.model_name), f"{spec.name} looks like a forbidden capability"
    assert {spec.name for spec in CATALOGUE if spec.writes} == {
        "drafts.create_plan_draft",
        "drafts.create_meeting_invite_draft",
        "drafts.release_draft",
    }
    # The plan-building tools change only the working plan of their own run.
    assert {spec.name for spec in CATALOGUE if spec.effect == "run"} == {
        "plan.propose_recommendation", "plan.add_finding", "plan.add_open_question", "plan.finish",
    }  # fmt: skip
    # Each of them takes sentences the model wrote, so each marks its audit rows as unchecked model text.
    assert {spec.name for spec in CATALOGUE if spec.unchecked_text} == {
        spec.name for spec in CATALOGUE if spec.effect == "run"
    }


def test_every_tool_that_writes_declares_a_guard_and_every_guard_exists():
    """The build fails here if a write tool is added with nothing guarding it."""
    writers = [spec for spec in CATALOGUE if spec.writes]
    assert len(writers) == 3
    for spec in writers:
        assert spec.guards, f"{spec.name} writes and declares no guard"
    for spec in CATALOGUE:
        for guard in spec.guards:
            assert guard in GUARDS and guard in GUARD_RULES, f"{spec.name} names a guard that does not exist: {guard}"
    assert {spec.name: spec.guards for spec in writers} == {
        "drafts.create_plan_draft": ("checked_plan",),
        "drafts.create_meeting_invite_draft": ("checked_plan", "no_outreach_if_opted_out"),
        "drafts.release_draft": ("approval_token",),
    }


def test_a_write_tool_with_no_guard_cannot_even_be_defined():
    with pytest.raises(ValueError, match="must declare at least one guard"):
        ToolSpec(
            name="drafts.send_to_customer",
            description="Send the plan to the customer.",
            arguments=args.GetDraftArgs,
            result=dict,
            effect="write",
        )
    with pytest.raises(ValueError, match="binds"):
        ToolSpec(name="x.y", description="d", arguments=args.GetDraftArgs, result=dict, binds=("household_id",))
    with pytest.raises(ValueError, match="safe to retry"):
        ToolSpec(name="plan.x", description="d", arguments=args.FinishArgs, result=dict, effect="run", retry_safe=True)


def test_the_executor_knows_no_tool_by_name():
    """Per-tool rules are declared on the spec. The executor only runs what the spec names."""
    source = (PACKAGE / "tools" / "executor.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    code = code[code.index("class ToolExecutor") : code.index("def tool_infos")]
    for spec in CATALOGUE:
        if spec.name not in DISCOVERY_TOOLS:
            assert spec.name not in code and f'"{spec.model_name}"' not in code, spec.name
    assert "for name in spec.guards" in code


def test_a_release_is_never_retried_and_only_idempotent_calls_are():
    assert CATALOGUE["drafts.release_draft"].retry_safe is False
    assert not any(spec.retry_safe for spec in CATALOGUE if spec.effect == "run")
    assert all(spec.retry_safe for spec in GATEWAY_TOOLS if spec.effect == "read")


# ---- scopes --------------------------------------------------------------------------------------


def test_only_the_release_code_can_write():
    for name in SCOPES:
        writes = [
            tool for tool in tools_in_scope(name if name != "user" else "user:advisor-1") if CATALOGUE[tool].writes
        ]
        assert bool(writes) is (name == "system:release"), name


def test_scopes_match_the_contract():
    assert tools_in_scope("system:policy") == [
        "banking.get_accounts",
        "banking.get_cash_flow_summary",
        "banking.list_transactions",
        "profile.get_profile",
        "products.get_portfolio",
    ]
    assert (
        tools_in_scope("user:advisor-1")
        == tools_in_scope("user:supervisor-1")
        == [
            "banking.get_accounts",
            "banking.get_cash_flow_summary",
            "profile.list_book",
            "profile.get_profile",
            "scoring.score_household",
            "drafts.get_draft",
        ]
    )
    assert tools_in_scope("system:release") == [
        "drafts.create_plan_draft",
        "drafts.create_meeting_invite_draft",
        "drafts.release_draft",
        "drafts.get_draft",
    ]
    assert "profile.list_book" not in tools_in_scope("agent:planner")
    assert "scoring.score_household" not in tools_in_scope("agent:checker")
    assert [t for t in tools_in_scope("agent:ask") if t.startswith("drafts.")] == ["drafts.get_draft"]
    # The local tools are in scopes too: the planner builds plans, the Ask agent reads the app's stores.
    assert [t for t in tools_in_scope("agent:planner") if t.startswith("plan.")] == [
        "plan.propose_recommendation", "plan.add_finding", "plan.add_open_question", "plan.finish",
    ]  # fmt: skip
    assert not any(t.startswith("plan.") for name in SCOPES if name != "agent:planner" for t in tools_in_scope(name))
    assert {t for t in tools_in_scope("agent:ask") if CATALOGUE[t].local} == {
        "book.get_plan", "book.list_queue", "book.list_insights", "catalogue.find_tools", "catalogue.describe_tool",
    }  # fmt: skip
    for nobody in ("nobody", "user", "user:", "agent:", ""):
        assert tools_in_scope(nobody) == []


def test_every_scope_names_real_catalogue_entries():
    for scope in SCOPES.values():
        for pattern in scope.tools:
            assert CATALOGUE.matching([pattern]), f"{scope.name} names {pattern}, which matches no tool"
        in_scope = set(SCOPE_TABLE.tools(scope.name if scope.name != "user" else "user:advisor-1"))
        # What a model is bound to is always inside what its role may call.
        assert set(scope.model_tools) <= in_scope, scope.name
    assert {name: scope.whole_book for name, scope in SCOPES.items()} == {
        "agent:insight": True,
        "agent:planner": False,
        "agent:checker": False,
        "agent:ask": True,
        "system:policy": False,
        "system:release": False,
        "user": True,
    }


# ---- what a model is bound to --------------------------------------------------------------------


def test_the_schemas_a_model_is_bound_to_are_generated_from_the_catalogue():
    for actor in ("agent:planner", "agent:ask"):
        run_bound = not SCOPE_TABLE.whole_book(actor)
        for definition, spec in zip(SCOPE_TABLE.model_tools(actor), SCOPE_TABLE.model_specs(actor), strict=True):
            function = definition["function"]
            assert function["name"] == spec.model_name and function["description"] == spec.description
            expected = spec.argument_schema(spec.binds if run_bound else ())
            assert function["parameters"] == expected
            # A model working on one household is not offered the values the run supplies.
            if run_bound:
                assert not set(spec.binds) & set(function["parameters"]["properties"]), spec.name
            assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", function["name"])  # what model providers accept
    assert SCOPE_TABLE.model_tools("agent:checker") == SCOPE_TABLE.model_tools("system:release") == []
    assert SCOPE_TABLE.model_tools("nobody") == []


def test_there_is_no_second_list_of_tools_in_the_package():
    """The catalogue is the only list: no schema file for the model, no dispatch table for the agents, no registry."""
    assert not (PACKAGE / "model" / "tool_schemas.py").exists()
    assert not (PACKAGE / "tools" / "registry.py").exists()
    assert not (PACKAGE / "tools" / "gateway.py").exists()
    for path in sorted(PACKAGE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for old in (
            "PLANNER_TOOLS",
            "ASK_TOOLS",
            "PLANNER_GATEWAY_TOOLS",
            "ASK_GATEWAY_TOOLS",
            "openai_tools(",
            "TOOLS_BY_NAME",
        ):
            assert old not in source, f"{path.name} still has {old}"
    # Argument models are defined in one module only.
    definers = [
        path.relative_to(PACKAGE).as_posix()
        for path in sorted(PACKAGE.rglob("*.py"))
        if re.search(r"^class \w+Args\(", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert definers == ["tools/arguments.py"]


# ---- the Controls view ---------------------------------------------------------------------------


def test_the_controls_view_is_fed_from_the_catalogue():
    view = controls_view()
    assert [r.rule_id.split("-")[0] for r in view.rules] == [f"R{n}" for n in range(1, 14)]
    assert [t.name for t in view.tools] == [spec.name for spec in CATALOGUE]
    by_name = {t.name: t for t in view.tools}
    for spec in CATALOGUE:
        info = by_name[spec.name]
        assert info.description == spec.description and info.model_name == spec.model_name
        assert (info.local, info.effect, info.writes) == (spec.local, spec.effect, spec.writes)
        assert info.gateway == (spec.gateway or "local")
        assert info.guards == [GUARD_RULES[guard] for guard in spec.guards] and info.binds == list(spec.binds)
    # Which tools are local, and the discovery tools, are on the screen.
    assert [t.name for t in view.tools if t.local] == [spec.name for spec in LOCAL_TOOLS]
    assert all(by_name[name].local and by_name[name].effect == "read" for name in DISCOVERY_TOOLS)
    assert by_name["drafts.release_draft"].needs_approval_token and by_name["drafts.release_draft"].guards == [
        "R5-approval-token"
    ]
    assert [t.name for t in view.tools if t.needs_approval_token] == ["drafts.release_draft"]
    assert by_name["banking.get_accounts"].timeout_seconds == 10 and by_name["plan.finish"].timeout_seconds is None

    assert len(view.agents) == 7  # six agents and the signed-in person
    scopes = {a.agent: a for a in view.agents}
    assert {name for name, a in scopes.items() if a.can_write} == {"system:release"}
    assert {name for name, a in scopes.items() if a.discovers} == {"agent:ask"}
    assert scopes["agent:planner"].model_tools == list(SCOPES["agent:planner"].model_tools)
    assert scopes["agent:planner"].whole_book is False and scopes["agent:ask"].whole_book is True
    assert "Place a trade" in view.absent_capabilities
    assert tool_infos() == view.tools


def test_the_controls_view_shows_the_kill_switch_and_the_budget_in_force(monkeypatch):
    """The screen shows what the policy would use for a call made now, not only what the rule file says."""
    from fullbook.config import get_settings

    limits = controls_view().limits
    assert (limits.agent_tools_enabled, limits.disabled_tools) == (True, [])
    assert (limits.max_tool_calls, limits.max_model_calls) == (60, 20)  # the numbers of rule R10

    monkeypatch.setenv("AGENT_TOOLS_ENABLED", "false")
    monkeypatch.setenv("DISABLED_TOOLS", "planning.project_plan, drafts.release_draft")
    monkeypatch.setenv("RUN_MAX_TOOL_CALLS", "25")
    monkeypatch.setenv("RUN_MAX_MODEL_CALLS", "500")  # a setting cannot raise the rule's number
    get_settings.cache_clear()
    limits = controls_view().limits
    assert limits.agent_tools_enabled is False
    assert limits.disabled_tools == ["drafts.release_draft", "planning.project_plan"]
    assert (limits.max_tool_calls, limits.max_model_calls) == (25, 20)


# ---- the shape of the layer ----------------------------------------------------------------------


def imports_of(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module if node.level == 0 else "." * node.level + node.module)
    return names


def test_governance_imports_nothing_from_the_tool_layer():
    """No import cycle. The policy is handed a record reader and a scope table; it imports neither."""
    files = sorted((PACKAGE / "governance").rglob("*.py"))
    assert len(files) >= 6
    for path in files:
        for name in imports_of(path):
            assert not name.startswith(("fullbook.tools", "fullbook.agents", "fullbook.api", "fullbook.model")), (
                f"governance/{path.name} imports {name}"
            )
    # And the domain package imports nothing from any other package of the app.
    for path in sorted((PACKAGE / "domain").rglob("*.py")):
        for name in imports_of(path):
            assert not (name.startswith("fullbook.") and not name.startswith("fullbook.domain")), (path.name, name)


def test_the_tool_layer_does_not_import_the_agents_or_the_api():
    for path in sorted((PACKAGE / "tools").rglob("*.py")):
        for name in imports_of(path):
            assert not name.startswith(("fullbook.agents", "fullbook.api", "fullbook.model", "fullbook.jobs")), (
                f"tools/{path.name} imports {name}"
            )


def test_there_is_no_fake_of_the_gateways_in_the_production_package():
    assert not (PACKAGE / "tools" / "fake.py").exists()
    for path in sorted(PACKAGE.rglob("*.py")):
        assert "FakeConnector" not in path.read_text(encoding="utf-8"), path.name


def test_each_actor_is_named_only_where_it_acts():
    """An actor is a handle made with `as_actor`. This pins which modules make a handle for which actor."""
    made: dict[str, set[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for actor in re.findall(r"\.as_actor\(\s*([A-Za-z_][\w\.]*|\"[^\"]+\")", source):
            made.setdefault(path.relative_to(PACKAGE).as_posix(), set()).add(actor.strip('"'))
    assert made == {
        "agents/book.py": {"actor"},  # the person looking, or the Ask agent on their behalf
        "agents/insight_graph.py": {"INSIGHT"},
        "agents/plan_graph/steps.py": {"PLANNER", "RELEASE"},  # the base of the plan graph's nodes
        "agents/tools.py": {"PLANNER", "ASK"},
        "tools/executor.py": {"POLICY_ACTOR"},  # the policy's own reader, made inside policy_context()
    }
    # The release code is named only inside the plan graph package, and never by a model-facing module.
    users = [
        path.relative_to(PACKAGE).as_posix()
        for path in sorted((PACKAGE / "agents").rglob("*.py"))
        if re.search(r"\bRELEASE\b|system:release", path.read_text(encoding="utf-8"))
    ]
    assert users == ["agents/plan_graph/nodes.py", "agents/plan_graph/release.py", "agents/plan_graph/steps.py"]
    # No call site passes an actor to a call: the executor's own method is private to the tools package.
    for package in ("agents", "api", "jobs", "model", "governance"):
        for path in sorted((PACKAGE / package).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            assert "._execute(" not in source and "ToolExecutor._execute" not in source, path.name


def test_the_layer_has_a_readme_that_follows_one_call():
    readme = (PACKAGE / "tools" / "README.md").read_text(encoding="utf-8")
    steps = re.findall(r"^(\d+)\. ", readme, re.MULTILINE)
    assert len(steps) >= 9
    for word in ("catalogue", "scope", "guard", "budget", "audit", "evidence", "caller token"):
        assert word in readme.lower(), word
    assert "—" not in readme
