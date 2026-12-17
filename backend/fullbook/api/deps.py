"""What the endpoints depend on: the agents, the current user, and plain-English errors."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import Depends, Header, HTTPException, Request

from fullbook.agents.service import Agents
from fullbook.domain.models import User

# The two seeded demo users. There is no sign-in: identity is simulated. The
# browser says who it is with a header, and nothing proves it. A production
# build replaces `current_user` with a check of a signed token from the
# organisation's sign-on. Everything behind this function already takes the user from it: the
# role that rule R8 checks, the approver on the approval, and the person named
# on every audit row.
USERS: dict[str, User] = {
    "advisor-1": User(user_id="advisor-1", name="Maya Okafor", role="advisor", title="Senior Financial Advisor"),
    "supervisor-1": User(user_id="supervisor-1", name="Daniel Reyes", role="supervisor", title="Supervising Principal"),
}
DEFAULT_USER = "advisor-1"


def current_user(x_user: Annotated[str | None, Header()] = None) -> User:
    """The person making the request.

    With no `X-User` header it is advisor-1, the demo's default. A header that
    names nobody this service knows is refused with 401. It never falls back to
    the advisor.
    """
    if x_user is None:
        return USERS[DEFAULT_USER]
    user = USERS.get(x_user.strip())
    if user is None:
        raise HTTPException(
            status_code=401, detail="The X-User header does not name a user of this service. Nothing was done."
        )
    return user


def get_agents(request: Request) -> Agents:
    return request.app.state.agents


AgentsDep = Annotated[Agents, Depends(get_agents)]
UserDep = Annotated[User, Depends(current_user)]
# For a route that does not use the user but must still refuse an unknown one.
KNOWN_USER = Depends(current_user)


def fail(status: int, detail: str) -> NoReturn:
    raise HTTPException(status_code=status, detail=detail)
