"""Scopes: which catalogue tools each caller may use.

A scope is a list of catalogue entries, written as exact names or "group.*".
Rule R6 refuses any call outside the caller's scope. Being shown a tool, or
finding one through discovery, grants nothing: the scope is checked on every
call.

A scope also says two more things about its caller:
- `whole_book`: whether it may name any household. A caller that works on one
  household (the planner, the checker, the policy, the release code) may only
  touch the household and the plan of its own run (rule R12).
- `model_tools`: the tools a model in this role is bound to. It is always a
  part of the scope, and usually a small part: the planner's code may read the
  profile, but the planner model is only offered seven tools.
"""

from __future__ import annotations

from dataclasses import dataclass

from fullbook.domain.models import AgentScope

from .catalogue import CATALOGUE, DISCOVERY_TOOLS
from .spec import Catalogue, ToolSpec


@dataclass(frozen=True)
class Scope:
    name: str
    purpose: str
    tools: tuple[str, ...]  # catalogue entries: exact names or "group.*"
    whole_book: bool
    model_tools: tuple[str, ...] = ()  # exact catalogue names a model in this role is always bound to


PLANNER = "agent:planner"
CHECKER = "agent:checker"
ASK = "agent:ask"
INSIGHT = "agent:insight"
POLICY = "system:policy"
RELEASE = "system:release"
USER_SCOPE = "user"
USER_PREFIX = "user:"
AGENT_PREFIX = "agent:"

SCOPES: dict[str, Scope] = {
    scope.name: scope
    for scope in (
        Scope(
            name=INSIGHT,
            purpose="Scans the book for signals worth an advisor's time.",
            tools=("banking.*", "profile.*", "scoring.*"),
            whole_book=True,
        ),
        Scope(
            name=PLANNER,
            purpose="Builds the plan for one household.",
            tools=("banking.*", "profile.get_profile", "planning.*", "products.*", "scoring.*", "plan.*"),
            whole_book=False,
            # A fixed set, because the planner's work is a fixed workflow.
            model_tools=(
                "products.list_portfolios",
                "planning.project_plan",
                "banking.list_transactions",
                "plan.propose_recommendation",
                "plan.add_finding",
                "plan.add_open_question",
                "plan.finish",
            ),
        ),
        Scope(
            name=CHECKER,
            purpose="Checks each statement of a plan against its evidence. Did not write the plan.",
            tools=("banking.*", "profile.get_profile", "planning.*", "products.*"),
            whole_book=False,
        ),
        Scope(
            name=ASK,
            purpose="Answers the advisor's questions with cited records. Read only.",
            tools=(
                "banking.*",
                "profile.*",
                "planning.*",
                "products.*",
                "scoring.*",
                "drafts.get_draft",
                "book.*",
                "catalogue.*",
            ),
            whole_book=True,
            # A small core set and the two discovery tools. Any other tool in the
            # scope is bound on the turn after the model finds it.
            model_tools=(
                "profile.get_profile",
                "banking.get_accounts",
                "banking.get_cash_flow_summary",
                "scoring.score_household",
                "book.get_plan",
                "book.list_insights",
                *DISCOVERY_TOOLS,
            ),
        ),
        Scope(
            name=POLICY,
            purpose="The policy code. Reads the customer's records itself before each decision.",
            tools=("banking.*", "profile.get_profile", "products.get_portfolio"),
            whole_book=False,
        ),
        Scope(
            name=RELEASE,
            purpose="Plain code, no model. Creates drafts and releases them after a person approves.",
            tools=("drafts.*",),
            whole_book=False,
        ),
        # A person using the app. There is no sign-in: the person is one of the two seeded
        # users. Every actor named "user:<user_id>" has this scope: the reads the screens
        # need, and nothing that writes.
        Scope(
            name=USER_SCOPE,
            purpose="An advisor or supervisor using the app. Reads the records the screens show. Read only.",
            tools=(
                "profile.list_book",
                "profile.get_profile",
                "banking.get_accounts",
                "banking.get_cash_flow_summary",
                "scoring.score_household",
                "drafts.get_draft",
            ),
            whole_book=True,
        ),
    )
}


class ScopeTable:
    """The scopes over one catalogue. This is what rule R6 asks."""

    def __init__(self, catalogue: Catalogue = CATALOGUE, scopes: dict[str, Scope] | None = None) -> None:
        self._catalogue = catalogue
        self._scopes = SCOPES if scopes is None else scopes

    def scope_of(self, actor: str) -> Scope | None:
        """The scope an actor is held to: its own, or "user" for any "user:<user_id>".

        A person must be named. The bare word "user" is nobody, and so is any unknown name.
        """
        if actor == USER_SCOPE:
            return None
        if actor.startswith(USER_PREFIX):
            return self._scopes.get(USER_SCOPE) if len(actor) > len(USER_PREFIX) else None
        return self._scopes.get(actor)

    def specs(self, actor: str) -> list[ToolSpec]:
        scope = self.scope_of(actor)
        return self._catalogue.matching(scope.tools) if scope else []

    def tools(self, actor: str) -> list[str]:
        """The tool names an actor may call. An unknown caller may call nothing."""
        return [spec.name for spec in self.specs(actor)]

    def knows(self, tool_name: str) -> bool:
        return tool_name in self._catalogue

    def allows(self, actor: str, tool_name: str) -> bool:
        return tool_name in self.tools(actor)

    def whole_book(self, actor: str) -> bool:
        scope = self.scope_of(actor)
        return bool(scope and scope.whole_book)

    def model_specs(self, actor: str, extra: tuple[str, ...] | list[str] = ()) -> list[ToolSpec]:
        """The specs a model in this role is bound to: its fixed set, then `extra`.

        `extra` is what the model found through discovery. A name outside the
        scope is left out, so discovery can never widen what is bound.
        """
        scope = self.scope_of(actor)
        if scope is None:
            return []
        allowed = set(self.tools(actor))
        names = list(dict.fromkeys([*scope.model_tools, *extra]))
        return [self._catalogue[name] for name in names if name in allowed]

    def model_tools(self, actor: str, extra: tuple[str, ...] | list[str] = ()) -> list[dict]:
        """Tool definitions for `model.bind_tools(...)`, generated from the catalogue."""
        run_bound = not self.whole_book(actor)
        return [spec.model_tool(run_bound) for spec in self.model_specs(actor, extra)]

    def agent_scopes(self) -> list[AgentScope]:
        """Every scope, as the Controls screen shows it."""
        views = []
        for scope in self._scopes.values():
            # "user" is listed under its scope name; any named person has it.
            specs = self._catalogue.matching(scope.tools)
            views.append(
                AgentScope(
                    agent=scope.name,
                    purpose=scope.purpose,
                    tools=[spec.name for spec in specs],
                    can_write=any(spec.writes for spec in specs),
                    whole_book=scope.whole_book,
                    model_tools=[name for name in scope.model_tools if name in self._catalogue],
                    discovers=all(name in scope.model_tools for name in DISCOVERY_TOOLS),
                )
            )
        return views


SCOPE_TABLE = ScopeTable()


def tools_in_scope(actor: str) -> list[str]:
    return SCOPE_TABLE.tools(actor)


def in_scope(actor: str, tool_name: str) -> bool:
    return SCOPE_TABLE.allows(actor, tool_name)
