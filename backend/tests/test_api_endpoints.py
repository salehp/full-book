"""The HTTP API, through FastAPI's test client, over in-memory stores and the real gateways."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from fullbook.api import events
from fullbook.api.main import create_app

from .test_agents_support import FIXED, real_agents

SUPERVISOR = {"X-User": "supervisor-1"}
TOO_MUCH = {"edits": [{"recommendation_id": "REC-1", "field": "amount", "old": 105000, "new": 150000}]}
NOTE = "Reviewed the size with the customer file."


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "MIN_GAP_SECONDS", 0)  # no pacing in tests
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-web-build"))
    with TestClient(create_app(real_agents(tmp_path), auto_seed=False)) as test_client:
        yield test_client


def wait_for(check, seconds: float = 30.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out waiting for the background work")


def prepare(client: TestClient, household_id: str) -> str:
    """Start a plan run through the API and wait until it reaches the advisor. Returns the plan id."""
    run = client.post("/api/runs", json={"household_id": household_id})
    assert run.status_code == 200, run.text
    run_id = run.json()["run_id"]
    finished = wait_for(lambda: (r := client.get(f"/api/runs/{run_id}").json())["status"] != "running" and r)
    assert finished["status"] == "waiting_approval"
    return finished["plan_id"]


def shown(client: TestClient, plan_id: str, **more) -> dict:
    """An approve body for the plan as the review screen shows it: its version and its drafts."""
    plan = client.get(f"/api/plans/{plan_id}").json()["plan"]
    drafts = [d for d in (plan["draft_id"], plan["invite_draft_id"]) if d]
    return {"plan_version": plan["version"], "draft_ids": drafts, **more}


def read_stream(client: TestClient, url: str) -> tuple[list[dict], dict | None]:
    """Read a server-sent event stream to its end: the audit events, and the data of `done`."""
    audit: list[dict] = []
    done = None
    with client.stream("GET", url) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        kind = None
        for line in response.iter_lines():
            if line.startswith("event:"):
                kind = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1])
                if kind == "audit":
                    audit.append(data)
                elif kind == "done":
                    done = data
    return audit, done


# ---- system ------------------------------------------------------------------


def test_health_and_status(client):
    assert client.get("/api/health").json() == {"status": "ok"}

    status = client.get("/api/status").json()
    assert status["model"] == {"provider": "scripted", "model": "scripted-1", "scripted": True}
    assert status["live_runs_available"] is False  # no provider key, so runs use the scripted model
    assert (status["as_of_date"], status["bank_name"]) == ("2026-12-15", "Harbourline Bank")
    assert status["user"]["user_id"] == "advisor-1"
    assert client.get("/api/status", headers=SUPERVISOR).json()["user"]["name"] == "Daniel Reyes"


def test_an_unknown_user_is_refused_on_every_endpoint_and_never_becomes_the_advisor(client):
    plan_id = prepare(client, "HH-0007")
    rows = len(client.get("/api/audit?limit=2000").json())
    values = {"plan_id": plan_id, "run_id": "RUN-X", "household_id": "HH-0007"}
    checked = []
    for path, operations in client.app.openapi()["paths"].items():  # every endpoint the API has
        if path == "/api/health":
            continue
        for method in operations:
            for stranger in ("mallory", "advisor-2", "ADVISOR-1", ""):
                response = client.request(method.upper(), path.format(**values), headers={"X-User": stranger}, json={})
                assert response.status_code == 401, (method, path, stranger, response.status_code)
                assert "does not name a user" in response.json()["detail"]
            checked.append(path)
    assert len(set(checked)) >= 20  # every endpoint but /health
    assert client.get("/api/health", headers={"X-User": "mallory"}).status_code == 200  # no user is needed to ask
    # Nothing was done: the stranger approved nothing and left no row as the advisor.
    assert len(client.get("/api/audit?limit=2000").json()) == rows
    assert client.get(f"/api/plans/{plan_id}").json()["plan"]["status"] == "ready"


def test_controls_list_the_rules_the_scopes_and_what_no_tool_can_do(client):
    controls = client.get("/api/controls").json()

    assert [r["rule_id"].split("-")[0] for r in controls["rules"]] == [f"R{n}" for n in range(1, 14)]
    assert next(r for r in controls["rules"] if r["rule_id"] == "R8-full-review-approver")["parameters"] == {
        "approver_role": "supervisor"
    }
    people = next(a for a in controls["agents"] if a["agent"] == "user")
    assert people["can_write"] is False and "drafts.get_draft" in people["tools"]
    writers = [a["agent"] for a in controls["agents"] if a["can_write"]]
    assert writers == ["system:release"]
    names = " ".join(t["name"] for t in controls["tools"])
    assert not any(word in names for word in ("trade", "send", "transfer", "deny", "decline"))
    assert "Place a trade" in controls["absent_capabilities"]
    assert controls["limits"] == {
        "agent_tools_enabled": True,
        "disabled_tools": [],
        "max_tool_calls": 60,
        "max_model_calls": 20,
    }


def test_errors_are_json_with_a_plain_english_detail(client):
    for response, status in (
        (client.get("/api/plans/PLAN-9999-1"), 404),
        (client.get("/api/runs/RUN-NOPE"), 404),
        (client.get("/api/households/HH-9999"), 404),
        (client.post("/api/runs", json={"household_id": "HH-9999"}), 404),
        (client.get("/api/no-such-endpoint"), 404),
        (client.post("/api/ask", json={}), 422),
        (client.post("/api/ask", json={"question": "  "}), 422),
        (client.delete("/api/queue"), 405),
    ):
        assert response.status_code == status
        detail = response.json()["detail"]
        assert isinstance(detail, str) and detail.endswith(".") and "Traceback" not in detail


def test_the_dev_server_origin_may_call_the_api(client):
    preflight = client.options(
        "/api/queue", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"}
    )
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    elsewhere = client.get("/api/health", headers={"Origin": "http://example.test"})
    assert "access-control-allow-origin" not in elsewhere.headers


# ---- runs and the event stream ---------------------------------------------------


def test_a_run_starts_in_the_background_and_its_events_can_be_followed(client):
    run = client.post("/api/runs", json={"household_id": "HH-0007"}).json()
    assert (run["kind"], run["status"], run["mode"], run["plan_id"]) == ("plan", "running", "scripted", "PLAN-0007-1")
    again = client.post("/api/runs", json={"household_id": "HH-0007"})
    assert again.status_code == 409 and "already being prepared" in again.json()["detail"]

    # Live: the stream follows the audit store while the run is still going.
    live, done = read_stream(client, f"/api/runs/{run['run_id']}/events")

    assert done == {"run_id": run["run_id"], "status": "waiting_approval"}
    assert live[0]["kind"] == "run.started" and live[-1]["kind"] == "approval.requested"
    ids = [e["event_id"] for e in live]
    assert ids == sorted(set(ids))
    assert sum(1 for e in live if e["kind"] == "recommendation.denied") == 1
    refusal = next(e for e in live if e["kind"] == "recommendation.denied")
    assert refusal["payload"]["result"]["rule_id"] == "R3-cash-floor"
    assert refusal["payload"]["result"]["max_allowed"] == 107200

    # Replay: the same stored events, again.
    replayed, done = read_stream(client, f"/api/runs/{run['run_id']}/events?replay=1")
    assert [e["event_id"] for e in replayed] == ids and done["status"] == "waiting_approval"
    assert client.get(f"/api/runs/{run['run_id']}").json()["status"] == "waiting_approval"
    assert client.get("/api/runs/RUN-NOPE/events").status_code == 404


def test_replay_keeps_the_original_spacing_within_limits(client, monkeypatch):
    plan_id = prepare(client, "HH-0019")
    run_id = client.get(f"/api/plans/{plan_id}").json()["plan"]["run_id"]
    monkeypatch.setattr(events, "MIN_GAP_SECONDS", 0.02)
    monkeypatch.setattr(events, "MAX_GAP_SECONDS", 0.02)

    started = time.monotonic()
    replayed, _ = read_stream(client, f"/api/runs/{run_id}/events?replay=1")

    assert time.monotonic() - started >= 0.02 * (len(replayed) - 1)


# ---- queue and plan ---------------------------------------------------------------


def test_the_queue_lists_the_latest_plan_of_each_household_highest_score_first(client):
    prepare(client, "HH-0031")
    prepare(client, "HH-0007")
    prepare(client, "HH-0023")

    queue = client.get("/api/queue").json()

    assert [item["household_id"] for item in queue] == ["HH-0007", "HH-0023", "HH-0031"]
    first = queue[0]
    assert (first["plan_id"], first["status"], first["lane"]) == ("PLAN-0007-1", "ready", "fast")
    assert (first["amount"], first["denials"], first["city"]) == (105000, 1, "Providence, RI")
    assert first["score"] == 69.1 and first["open_questions"] > 0
    assert first["why"] == "Prepared on request"  # no insight scan has run in this test
    assert [(i["lane"], i["status"], i["denials"]) for i in queue[1:]] == [
        ("hold", "held", 1),
        ("full_review", "ready", 2),
    ]


def test_plan_detail_resolves_every_cited_record(client):
    plan_id = prepare(client, "HH-0007")

    detail = client.get(f"/api/plans/{plan_id}").json()

    plan, evidence = detail["plan"], detail["evidence"]
    assert detail["profile"]["name"] == plan["household_name"] == "The Adeyemi-Clarke household"
    cited = {ref for s in plan["summary"] + plan["findings"] + plan["open_questions"] for ref in s["refs"]}
    for recommendation in plan["recommendations"]:
        cited |= {ref for s in recommendation["rationale"] for ref in s["refs"]}
        for result in recommendation["rule_results"] + recommendation["denied_attempts"]:
            cited |= set(result["facts"].get("evidence_refs", []))
    cited |= {ref for line in plan["balance_sheet"]["lines"] for ref in line["refs"]}
    assert cited and cited == set(evidence)
    assert evidence["banking:totals:HH-0007:liquid_cash"]["value"].startswith("$214,000")

    draft = client.get(f"/api/plans/{plan_id}/draft").json()
    assert (draft["draft_id"], draft["kind"], draft["status"]) == (plan["draft_id"], "plan", "draft")


def test_review_opened_is_recorded_once_for_each_person(client):
    plan_id = prepare(client, "HH-0007")

    for headers in ({}, {}, SUPERVISOR):
        assert client.post(f"/api/plans/{plan_id}/review-opened", headers=headers).json() == {"ok": True}

    opened = [e for e in client.get(f"/api/plans/{plan_id}/audit").json() if e["kind"] == "review.opened"]
    assert [(e["actor"], e["title"]) for e in opened] == [
        ("user:advisor-1", "Maya Okafor opened the plan"),
        ("user:supervisor-1", "Daniel Reyes opened the plan"),
    ]


def test_an_edit_is_checked_by_the_policy_before_approval(client):
    plan_id = prepare(client, "HH-0007")

    refused = client.post(f"/api/plans/{plan_id}/edits/validate", json=TOO_MUCH)
    assert refused.status_code == 200
    body = refused.json()
    assert body["allowed"] is False
    denial = next(r for r in body["results"] if r["outcome"] == "deny")
    assert (denial["rule_id"], denial["max_allowed"]) == ("R3-cash-floor", 107200)

    smaller = {"edits": [{"recommendation_id": "REC-1", "field": "amount", "old": 105000, "new": 100000}]}
    assert client.post(f"/api/plans/{plan_id}/edits/validate", json=smaller).json()["allowed"] is True

    unknown = {"edits": [{"recommendation_id": "REC-99", "field": "amount", "new": 1}]}
    invalid = client.post(f"/api/plans/{plan_id}/edits/validate", json=unknown)
    assert invalid.status_code == 422 and "REC-99" in invalid.json()["detail"]

    audit = client.get(f"/api/plans/{plan_id}/audit").json()
    denied = [e for e in audit if e["kind"] == "edit.denied"]
    assert len(denied) == 1 and denied[0]["payload"]["rule_id"] == "R3-cash-floor"
    assert denied[0]["payload"]["user_id"] == "advisor-1"


def test_approve_refuses_a_bad_edit_then_releases_once(client):
    plan_id = prepare(client, "HH-0007")

    refused = client.post(f"/api/plans/{plan_id}/approve", json=shown(client, plan_id, **TOO_MUCH, review_seconds=40))
    assert refused.status_code == 409
    body = refused.json()
    assert body["detail"] == "An edit was refused by policy." and body["allowed"] is False
    assert [r["rule_id"] for r in body["results"] if r["outcome"] == "deny"] == ["R3-cash-floor"]
    assert client.get(f"/api/plans/{plan_id}").json()["plan"]["status"] == "ready"

    # The body must say what was reviewed. Without it the request is not valid.
    assert client.post(f"/api/plans/{plan_id}/approve", json={"review_seconds": 95}).status_code == 422
    body = shown(client, plan_id, review_seconds=95, opened_refs=["a", "b"])
    approved = client.post(f"/api/plans/{plan_id}/approve", json=body)
    assert approved.status_code == 200
    plan = approved.json()["plan"]
    assert plan["status"] == "released"
    assert (plan["approval"]["decision"], plan["approval"]["review_seconds"]) == ("approved", 95)
    assert (plan["approval"]["approver"]["user_id"], plan["approval"]["approver"]["role"]) == ("advisor-1", "advisor")
    assert plan["approval"]["reviewed_version"] == 1 and plan["approval"]["reviewed_draft_ids"] == body["draft_ids"]
    draft = client.get(f"/api/plans/{plan_id}/draft").json()
    assert (draft["status"], draft["released_by"]) == ("released", "advisor-1")

    before = len(client.get(f"/api/plans/{plan_id}/audit").json())
    again = client.post(f"/api/plans/{plan_id}/approve", json=body)
    assert again.status_code == 409 and "not waiting for a decision" in again.json()["detail"]
    assert client.post(f"/api/plans/{plan_id}/reject", json={"reason": "Changed my mind."}).status_code == 409
    assert client.post(f"/api/plans/{plan_id}/edits/validate", json=TOO_MUCH).status_code == 409

    audit = client.get(f"/api/plans/{plan_id}/audit").json()
    assert len(audit) == before
    assert [e["event_id"] for e in audit] == sorted(e["event_id"] for e in audit)  # oldest first
    assert sum(1 for e in audit if e["kind"] == "approval.recorded") == 1
    assert sum(1 for e in audit if e["kind"] == "draft.released") == 2
    recorded = next(e for e in audit if e["kind"] == "approval.recorded")
    assert (recorded["actor"], recorded["user_id"]) == ("user:advisor-1", "advisor-1")
    assert recorded["title"] == "Maya Okafor approved the plan after 95 seconds of review"
    assert recorded["payload"]["approver_role"] == "advisor" and recorded["payload"]["reviewed_version"] == 1
    assert recorded["payload"]["rule_id"] == "R8-full-review-approver" and recorded["payload"]["rulebook_version"]

    metrics = client.get("/api/metrics").json()
    assert (metrics["approved"], metrics["median_review_seconds"], metrics["edit_rate"]) == (1, 95, 0.0)
    # Two refusals: the planner's first proposal, and the advisor's edit at approval.
    assert metrics["awaiting_review"] == 0 and metrics["policy_denials"] == 2
    assert client.get("/api/queue").json()[0]["status"] == "released"


def test_reject_needs_a_reason_and_releases_nothing(client):
    plan_id = prepare(client, "HH-0007")

    assert client.post(f"/api/plans/{plan_id}/reject", json={"reason": "   "}).status_code == 422
    rejected = client.post(
        f"/api/plans/{plan_id}/reject", json={"reason": "The customer is moving abroad.", "review_seconds": 20}
    )

    assert rejected.status_code == 200
    plan = rejected.json()["plan"]
    assert plan["status"] == "rejected" and plan["approval"]["reason"] == "The customer is moving abroad."
    assert client.get(f"/api/plans/{plan_id}/draft").json()["status"] == "draft"
    assert client.post(f"/api/plans/{plan_id}/approve", json=shown(client, plan_id)).status_code == 409
    kinds = [e["kind"] for e in client.get(f"/api/plans/{plan_id}/audit").json()]
    assert "draft.released" not in kinds and kinds[-2:] == ["approval.recorded", "run.completed"]


def test_plans_that_are_held_or_in_full_review_are_guarded_in_the_api_too(client):
    held = prepare(client, "HH-0023")
    full_review = prepare(client, "HH-0042")

    refused = client.post(f"/api/plans/{held}/approve", json=shown(client, held))
    assert refused.status_code == 409 and "opted out" in refused.json()["detail"]

    # Rule R8: the advisor may not approve a plan in full review, with or without a note.
    for body in (shown(client, full_review), shown(client, full_review, reason=NOTE)):
        by_advisor = client.post(f"/api/plans/{full_review}/approve", json=body)
        assert by_advisor.status_code == 403
        assert "Only a supervisor may approve it" in by_advisor.json()["detail"]
        assert by_advisor.json()["allowed"] is False
        assert [r["rule_id"] for r in by_advisor.json()["results"]] == ["R8-full-review-approver"]
    assert client.get(f"/api/plans/{full_review}").json()["plan"]["status"] == "ready"

    no_note = client.post(f"/api/plans/{full_review}/approve", json=shown(client, full_review), headers=SUPERVISOR)
    assert no_note.status_code == 409 and "approval note" in no_note.json()["detail"]
    with_note = client.post(
        f"/api/plans/{full_review}/approve", json=shown(client, full_review, reason=NOTE), headers=SUPERVISOR
    )
    assert with_note.status_code == 200
    approver = with_note.json()["plan"]["approval"]["approver"]
    assert (approver["user_id"], approver["role"]) == ("supervisor-1", "supervisor")
    assert client.get(f"/api/plans/{full_review}/draft").json()["released_by"] == "supervisor-1"

    audit = client.get(f"/api/plans/{full_review}/audit").json()
    denied = [e for e in audit if e["kind"] == "approval.denied"]
    assert len(denied) == 2 and {e["user_id"] for e in denied} == {"advisor-1"}
    assert denied[0]["title"].startswith("Approval by Maya Okafor refused by R8-full-review-approver:")
    recorded = next(e for e in audit if e["kind"] == "approval.recorded")
    assert (recorded["user_id"], recorded["payload"]["approver_role"]) == ("supervisor-1", "supervisor")


def test_an_approval_must_be_for_the_plan_version_and_drafts_that_were_shown(client):
    plan_id = prepare(client, "HH-0007")
    body = shown(client, plan_id)

    for stale in (
        {**body, "plan_version": 2},
        {**body, "plan_version": 0},
        {**body, "draft_ids": [*body["draft_ids"], "DRF-another"]},
        {**body, "draft_ids": body["draft_ids"][:1]},
        {**body, "draft_ids": []},
    ):
        refused = client.post(f"/api/plans/{plan_id}/approve", json=stale)
        assert refused.status_code == 409, refused.text
        assert "Open" in refused.json()["detail"] and "again" in refused.json()["detail"]
    plan = client.get(f"/api/plans/{plan_id}").json()["plan"]
    assert (plan["status"], plan["approval"]) == ("ready", None)
    assert client.get(f"/api/plans/{plan_id}/draft").json()["status"] == "draft"
    denied = [e for e in client.get(f"/api/plans/{plan_id}/audit").json() if e["kind"] == "approval.denied"]
    assert len(denied) == 5 and {e["payload"]["reason"] for e in denied} == {"stale"}

    assert client.post(f"/api/plans/{plan_id}/approve", json=body).status_code == 200


def test_an_edit_that_puts_the_plan_in_full_review_is_not_released_by_the_advisor(client, monkeypatch):
    """The lane is worked out again after the edit. The advisor gets 403 and nothing is released."""
    from fullbook.model import scripted

    monkeypatch.setattr(scripted.planner, "FIRST_PROPOSAL_SHARE", 0.3)
    monkeypatch.setattr(scripted.planner, "DELIBERATE_FAULT_HOUSEHOLD", None)
    plan_id = prepare(client, "HH-0042")
    assert client.get(f"/api/plans/{plan_id}").json()["plan"]["lane"] == "fast"
    edit = {"edits": [{"recommendation_id": "REC-1", "field": "amount", "old": 210000, "new": 300000}]}

    # The policy allows the edit itself: $300,000 is within the cash floor.
    assert client.post(f"/api/plans/{plan_id}/edits/validate", json=edit).json()["allowed"] is True
    refused = client.post(f"/api/plans/{plan_id}/approve", json=shown(client, plan_id, reason=NOTE, **edit))
    assert refused.status_code == 403
    assert refused.json()["detail"].startswith("With these edits the plan needs a full review.")
    plan = client.get(f"/api/plans/{plan_id}").json()["plan"]
    assert (plan["status"], plan["version"], plan["lane"], plan["recommendations"][0]["amount"]) == (
        "ready", 1, "fast", 210000,
    )  # fmt: skip
    assert client.get(f"/api/plans/{plan_id}/draft").json()["status"] == "draft"

    approved = client.post(
        f"/api/plans/{plan_id}/approve", json=shown(client, plan_id, reason=NOTE, **edit), headers=SUPERVISOR
    )
    assert approved.status_code == 200
    plan = approved.json()["plan"]
    assert (plan["status"], plan["version"], plan["lane"]) == ("released", 2, "full_review")
    assert plan["approval"]["reviewed_version"] == 1 and plan["approval"]["version"] == 2


def test_a_plan_that_failed_before_the_check_shows_no_unchecked_sentence(client, monkeypatch):
    from fullbook.agents import plan_graph

    class Unreadable:
        async def ainvoke(self, messages):
            return {"raw": None, "parsed": None}

    real = plan_graph.nodes.structured_model
    monkeypatch.setattr(
        plan_graph.nodes,
        "structured_model",
        lambda role, provider, schema: Unreadable() if role == "checker" else real(role, provider, schema),
    )
    run = client.post("/api/runs", json={"household_id": "HH-0007"}).json()
    wait_for(lambda: client.get(f"/api/runs/{run['run_id']}").json()["status"] == "failed")

    plan = client.get(f"/api/plans/{run['plan_id']}").json()["plan"]
    assert plan["status"] == "failed" and plan["checker"] is None
    assert plan["summary"] == plan["findings"] == plan["open_questions"] == plan["dropped_statements"] == []
    assert plan["recommendations"] and all(r["rationale"] == [] for r in plan["recommendations"])
    # What is shown was built in code from fields the policy checked.
    assert plan["recommendations"][0]["title"] == "Invest $105,000 in Balanced Growth"
    assert plan["headline"] == "Invest $105,000 in Balanced Growth; reinvest a maturing $85,000 deposit"


# ---- audit, households, ask ---------------------------------------------------------


def test_reads_for_a_screen_are_audited_under_the_person_not_under_an_agent(client):
    plan_id = prepare(client, "HH-0007")
    before = {e["event_id"] for e in client.get("/api/audit?limit=2000").json()}

    for path in ("/api/queue", f"/api/plans/{plan_id}", "/api/households", "/api/households/HH-0007",
                 f"/api/plans/{plan_id}/draft", "/api/metrics", f"/api/ask/suggestions?plan_id={plan_id}"):  # fmt: skip
        assert client.get(path, headers=SUPERVISOR).status_code == 200, path

    reads = [e for e in client.get("/api/audit?limit=2000").json() if e["event_id"] not in before]
    assert reads and {e["kind"] for e in reads} == {"tool.called", "tool.result"}
    assert {(e["actor"], e["user_id"]) for e in reads} == {("user:supervisor-1", "supervisor-1")}
    assert {e["household_id"] for e in reads} == {None, "HH-0007"}  # which household was looked at
    tools = {e["payload"]["tool"] for e in reads}
    assert tools == {
        "profile.list_book", "profile.get_profile", "banking.get_accounts", "banking.get_cash_flow_summary",
        "scoring.score_household", "drafts.get_draft",
    }  # fmt: skip

    # The advisor opening the same household is a different person, and gets rows of their own.
    assert client.get("/api/households/HH-0007").status_code == 200
    own = [
        e
        for e in client.get("/api/audit?limit=2000").json()
        if e["actor"] == "user:advisor-1" and e["kind"] == "tool.called"
    ]
    assert {e["payload"]["tool"] for e in own} >= {"banking.get_accounts", "profile.get_profile"}


def test_a_run_and_a_question_name_the_person_who_started_them(client):
    run = client.post("/api/runs", json={"household_id": "HH-0007"}, headers=SUPERVISOR).json()
    assert run["started_by"] == "supervisor-1"
    events, done = read_stream(client, f"/api/runs/{run['run_id']}/events")
    assert done["status"] == "waiting_approval"
    assert {e["user_id"] for e in events} == {"supervisor-1"}
    assert {"agent:planner", "system:policy", "agent:checker"} <= {e["actor"] for e in events}  # the agents still act

    answer = client.post("/api/ask", json={"question": "What is the cash position?", "household_id": "HH-0007"}).json()
    asked = [e for e in client.get("/api/audit?limit=2000").json() if e["run_id"] == answer["run_id"]]
    assert asked and {e["user_id"] for e in asked} == {"advisor-1"}
    assert {e["actor"] for e in asked} == {"agent:ask"}  # the agent reads with its own scope, for that person
    assert client.get(f"/api/runs/{answer['run_id']}").json()["started_by"] == "advisor-1"

    # An edit check is the person's action too: the policy's own reads name them.
    plan_id = run["plan_id"]
    client.post(f"/api/plans/{plan_id}/edits/validate", json=TOO_MUCH, headers=SUPERVISOR)
    checked = [e for e in client.get(f"/api/plans/{plan_id}/audit").json() if e["event_id"] > events[-1]["event_id"]]
    assert {e["user_id"] for e in checked} == {"supervisor-1"} and "edit.denied" in {e["kind"] for e in checked}


def test_the_audit_log_is_newest_first_and_limited(client):
    plan_id = prepare(client, "HH-0019")

    recent = client.get("/api/audit?limit=5").json()

    assert len(recent) == 5
    assert [e["event_id"] for e in recent] == sorted((e["event_id"] for e in recent), reverse=True)
    assert recent[0]["kind"] == "approval.requested" and recent[0]["plan_id"] == plan_id
    assert len(client.get("/api/audit").json()) > 5
    assert client.get("/api/audit?limit=0").status_code == 422


def test_the_audit_filters_run_over_the_whole_trail_not_over_the_newest_rows(client):
    """An approval, its release rows and a refused edit stay findable however much is clicked afterwards."""
    plan_id = prepare(client, "HH-0007")
    client.post(f"/api/plans/{plan_id}/edits/validate", json=TOO_MUCH)
    approved = client.post(f"/api/plans/{plan_id}/approve", json=shown(client, plan_id, review_seconds=95))
    assert approved.status_code == 200
    # Then a lot of clicking: each read of a document writes two rows under the person.
    for _ in range(110):
        assert client.get(f"/api/plans/{plan_id}/draft").status_code == 200
    newest = client.get("/api/audit?limit=200").json()
    assert len(newest) == 200 and {e["kind"] for e in newest} == {"tool.called", "tool.result"}  # only screen reads

    def kinds(query: str) -> list[str]:
        return [e["kind"] for e in client.get(f"/api/audit?limit=200&{query}").json()]

    assert kinds("actor=user:advisor-1&kind=approval.recorded") == ["approval.recorded"]
    assert kinds("kind=draft.released") == ["draft.released", "draft.released"]
    assert kinds("kind=edit.denied") == ["edit.denied"]
    assert kinds("actor=system:release&kind=run.completed") == ["run.completed"]
    assert kinds("kind=approval.recorded&actor=user:supervisor-1") == []  # both filters must match
    by_plan = client.get(f"/api/audit?plan_id={plan_id}&kind=recommendation.denied").json()
    assert [e["household_id"] for e in by_plan] == ["HH-0007"]
    assert kinds("household_id=HH-0007&kind=approval.recorded") == ["approval.recorded"]
    assert kinds("household_id=HH-0031") == []

    # Without the rows that only record a screen being read, the decision is in the default view.
    quiet = client.get("/api/audit?limit=200&screen_reads=false").json()
    assert not any(e["run_id"] == "screen-reads" and e["actor"].startswith("user:") for e in quiet)
    assert {"approval.recorded", "draft.released", "edit.denied", "review.opened"} - {e["kind"] for e in quiet} == {
        "review.opened"  # nobody opened the review screen in this test
    }
    assert [e["event_id"] for e in quiet] == sorted((e["event_id"] for e in quiet), reverse=True)
    # A person's own actions are still theirs to find. Only their screen reads are left out.
    mine = client.get("/api/audit?limit=200&screen_reads=false&actor=user:advisor-1").json()
    assert [e["kind"] for e in mine] == ["approval.recorded"]
    assert len(client.get("/api/audit?limit=200&actor=user:advisor-1").json()) == 200

    # The filter lists offer every actor and kind in the trail, also ones outside the newest rows.
    filters = client.get("/api/audit/filters").json()
    everything = client.get("/api/audit?limit=2000").json()
    assert filters["actors"] == sorted({e["actor"] for e in everything})
    assert filters["kinds"] == sorted({e["kind"] for e in everything})
    assert {"agent:planner", "agent:checker", "system:policy", "system:release", "user:advisor-1"} <= set(
        filters["actors"]
    )
    assert {"approval.recorded", "draft.released", "edit.denied", "recommendation.denied", "checker.verdict"} <= set(
        filters["kinds"]
    )


def test_a_second_run_is_a_new_plan_and_the_earlier_one_stays_reachable(client):
    first = prepare(client, "HH-0007")
    assert client.post(f"/api/plans/{first}/approve", json=shown(client, first, review_seconds=95)).status_code == 200
    one = client.get("/api/households/HH-0007").json()
    assert [(p["plan_id"], p["status"]) for p in one["plans"]] == [(first, "released")]

    second = prepare(client, "HH-0007")

    # A new plan, with its own id and its own version 1. Not a new version of the first.
    assert (first, second) == ("PLAN-0007-1", "PLAN-0007-2")
    assert client.get(f"/api/plans/{second}").json()["plan"]["version"] == 1
    # The household page links the plan the queue shows, and lists every plan, newest first.
    view = client.get("/api/households/HH-0007").json()
    assert view["plan_id"] == second
    assert [(p["plan_id"], p["status"], p["version"]) for p in view["plans"]] == [
        (second, "ready", 1),
        (first, "released", 1),
    ]
    assert view["plans"][1]["decided_at"] and view["plans"][0]["decided_at"] is None
    assert view["plans"][1]["headline"].startswith("Invest $105,000")
    # The released plan can still be opened, with its approval and its document.
    earlier = client.get(f"/api/plans/{first}").json()["plan"]
    assert earlier["status"] == "released" and earlier["approval"]["decision"] == "approved"
    assert client.get(f"/api/plans/{first}/draft").json()["status"] == "released"


def test_the_tiles_count_the_rows_of_the_queue(client):
    """The header sentence is built from the queue. The tiles must count the same plans."""
    first = prepare(client, "HH-0007")
    prepare(client, "HH-0031")
    assert client.post(f"/api/plans/{first}/approve", json=shown(client, first, review_seconds=95)).status_code == 200

    def counts() -> tuple[dict, dict]:
        queue, metrics = client.get("/api/queue").json(), client.get("/api/metrics").json()
        rows = {
            "plans_prepared": len(queue),
            "awaiting_review": sum(1 for item in queue if item["status"] == "ready"),
            "approved": sum(1 for item in queue if item["status"] in ("approved", "released")),
        }
        return rows, {key: metrics[key] for key in rows}

    rows, tiles = counts()
    assert rows == tiles == {"plans_prepared": 2, "awaiting_review": 1, "approved": 1}

    # A second run replaces the approved plan in the queue. The tile follows the queue, not the old approval.
    prepare(client, "HH-0007")
    rows, tiles = counts()
    assert rows == tiles == {"plans_prepared": 2, "awaiting_review": 2, "approved": 0}
    metrics = client.get("/api/metrics").json()
    assert (metrics["median_review_seconds"], metrics["edit_rate"]) == (None, None)


def test_the_queue_says_which_plans_a_person_started(tmp_path, monkeypatch):
    """The overnight job starts its runs with nobody named. A run a person starts is a live run."""
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-web-build"))
    agents = real_agents(tmp_path)
    with TestClient(create_app(agents, auto_seed=False)) as client:
        client.portal.call(agents.plans.prepare, "HH-0031")  # as the overnight job does: no person
        prepare(client, "HH-0007")
        queue = {item["household_id"]: item["live_run"] for item in client.get("/api/queue").json()}
    assert queue == {"HH-0031": False, "HH-0007": True}


def test_both_drafts_of_a_plan_can_be_read(client):
    plan_id = prepare(client, "HH-0007")
    plan = client.get(f"/api/plans/{plan_id}").json()["plan"]

    document = client.get(f"/api/plans/{plan_id}/draft").json()
    invitation = client.get(f"/api/plans/{plan_id}/draft?kind=meeting_invite").json()

    assert (document["draft_id"], document["kind"]) == (plan["draft_id"], "plan")
    assert client.get(f"/api/plans/{plan_id}/draft?kind=plan").json() == document
    assert (invitation["draft_id"], invitation["kind"], invitation["status"]) == (
        plan["invite_draft_id"],
        "meeting_invite",
        "draft",
    )
    assert "Subject: A conversation about your finances" in invitation["body_markdown"]
    assert "Draft for advisor review" not in document["body_markdown"]
    assert "Version 1. For the advisor, not for the customer." in document["body_markdown"]
    assert client.get(f"/api/plans/{plan_id}/draft?kind=letter").status_code == 422

    # After an approval with an edit, both addresses give the drafts that were released, not the earlier ones.
    edit = {"edits": [{"recommendation_id": "REC-1", "field": "amount", "old": 105000, "new": 100000}]}
    approved = client.post(f"/api/plans/{plan_id}/approve", json=shown(client, plan_id, **edit, review_seconds=95))
    assert approved.status_code == 200
    released = approved.json()["plan"]
    after = client.get(f"/api/plans/{plan_id}/draft?kind=meeting_invite").json()
    assert (after["draft_id"], after["status"], after["version"]) == (released["invite_draft_id"], "released", 2)
    assert after["draft_id"] != invitation["draft_id"]
    assert released["approval"]["reviewed_draft_ids"] == [document["draft_id"], invitation["draft_id"]]
    # The tile for dropped statements counts the evidence check only, so an edit does not move it.
    assert released["removed_after_edit"] and released["dropped_statements"] == []
    assert client.get("/api/metrics").json()["statements_dropped"] == 0

    # A held plan has no invitation: the customer opted out of contact.
    held = prepare(client, "HH-0023")
    missing = client.get(f"/api/plans/{held}/draft?kind=meeting_invite")
    assert missing.status_code == 404 and "no meeting invitation" in missing.json()["detail"]


def test_households_and_one_household(client):
    plan_id = prepare(client, "HH-0007")

    everyone = client.get("/api/households").json()
    uncovered = client.get("/api/households?covered=false").json()
    covered = client.get("/api/households?covered=true").json()
    assert (len(everyone), len(uncovered), len(covered)) == (60, 40, 20)
    assert "HH-0055" in {h["household_id"] for h in covered}

    view = client.get("/api/households/HH-0007").json()
    assert view["profile"]["name"] == "The Adeyemi-Clarke household"
    assert view["accounts"]["total_liquid_cash"] == 214000
    assert view["cash_flow"]["monthly_spending_avg"] == 9800
    assert (view["score"]["score"], view["plan_id"]) == (69.1, plan_id)
    assert client.get("/api/households/HH-0055").json()["plan_id"] is None


def test_ask_answers_with_citations_and_suggests_questions(client):
    plan_id = prepare(client, "HH-0007")

    suggestions = client.get(f"/api/ask/suggestions?plan_id={plan_id}").json()
    assert suggestions[0] == "Why was the first proposal refused?"
    answer = client.post("/api/ask", json={"question": suggestions[0], "plan_id": plan_id}).json()

    assert "R3-cash-floor" in answer["answer_markdown"] and "[1]" in answer["answer_markdown"]
    assert answer["citations"] and len(answer["follow_ups"]) == 3
    assert answer["model"]["scripted"] is True
    follow_up = client.post(
        "/api/ask", json={"question": answer["follow_ups"][0], "plan_id": plan_id, "thread_id": answer["thread_id"]}
    ).json()
    assert follow_up["thread_id"] == answer["thread_id"] and follow_up["citations"]
    assert client.get("/api/ask/suggestions").json()[0] == "Which households with no advisor hold the most elsewhere?"
    assert client.get(f"/api/runs/{answer['run_id']}").json()["kind"] == "ask"


# ---- start-up ----------------------------------------------------------------------


def test_on_start_with_auto_seed_the_overnight_queue_is_prepared_in_the_background(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-web-build"))
    with TestClient(create_app(real_agents(tmp_path), auto_seed=True)) as client:
        assert client.get("/api/health").json() == {"status": "ok"}  # ready before the seeding ends
        queue = wait_for(
            lambda: (
                (q := client.get("/api/queue").json())
                and len(q) >= 12
                and all(item["status"] != "drafting" for item in q)
                and q
            )
        )

        assert set(FIXED) <= {item["household_id"] for item in queue}
        assert [item["score"] for item in queue] == sorted((item["score"] for item in queue), reverse=True)
        assert all(item["why"] != "Prepared on request" for item in queue)

        insights = client.get("/api/insights").json()
        assert insights and [i["score"] for i in insights] == sorted((i["score"] for i in insights), reverse=True)
        assert all(i["evidence"] for i in insights)
        linked = {i["plan_id"] for i in insights if i["household_id"] == "HH-0007"}
        assert linked == {"PLAN-0007-1"}
        assert client.get("/api/plans/PLAN-0007-1").json()["insights"][0]["kind"] == "money_in_motion"

        metrics = client.get("/api/metrics").json()
        assert (metrics["households_in_book"], metrics["households_uncovered"]) == (60, 40)
        assert metrics["plans_prepared"] == len(queue) and metrics["approved"] == 0
        assert metrics["awaiting_review"] == sum(1 for item in queue if item["status"] == "ready")
        assert metrics["policy_denials"] >= 5 and metrics["median_review_seconds"] is None


# ---- the web app ---------------------------------------------------------------------


def test_the_built_web_app_is_served_with_a_fallback_for_client_side_routes(tmp_path, monkeypatch):
    dist = tmp_path / "web"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Full Book</title>")
    (dist / "assets" / "app.js").write_text("console.log('full book')")
    (tmp_path / "secret.txt").write_text("not for serving")
    monkeypatch.setenv("WEB_DIST", str(dist))

    with TestClient(create_app(real_agents(tmp_path), auto_seed=False)) as client:
        assert "Full Book" in client.get("/").text
        assert "Full Book" in client.get("/plans/PLAN-0007-1").text  # a page the React router draws
        assert client.get("/assets/app.js").text == "console.log('full book')"
        assert client.get("/assets/missing.js").status_code == 404
        assert "not for serving" not in client.get("/%2e%2e/secret.txt").text
        assert client.get("/api/health").json() == {"status": "ok"}
        missing = client.get("/api/no-such-endpoint")
        assert missing.status_code == 404 and "detail" in missing.json()


def test_the_page_is_never_cached_and_hashed_files_are(tmp_path, monkeypatch):
    """After a rebuild a browser must load the new bundle, on the first page and on every deep link."""
    dist = tmp_path / "web"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Full Book</title>")
    (dist / "assets" / "index-DIS9rAmT.js").write_text("console.log('full book')")
    (dist / "favicon.svg").write_text("<svg/>")
    monkeypatch.setenv("WEB_DIST", str(dist))

    with TestClient(create_app(real_agents(tmp_path), auto_seed=False)) as client:
        for page in ("/", "/index.html", "/plans/PLAN-0007-1", "/audit", "/households/HH-0007", "/runs/RUN-1"):
            response = client.get(page)
            assert "Full Book" in response.text, page
            assert response.headers["cache-control"] == "no-cache", page
        hashed = client.get("/assets/index-DIS9rAmT.js")
        assert "immutable" in hashed.headers["cache-control"] and "max-age=31536000" in hashed.headers["cache-control"]
        # A file with no hash in its name may change, so it is checked with the server too.
        assert client.get("/favicon.svg").headers["cache-control"] == "no-cache"
        # A bundle that is not in the build is a 404, not the page.
        assert client.get("/assets/index-OLD.js").status_code == 404


def test_a_failed_tool_call_is_reported_as_what_it_was():
    """Only a gateway that could not be reached is called 'did not answer'."""
    from fastapi import FastAPI

    from fullbook.api.errors import add_error_handlers
    from fullbook.domain.errors import ToolCallError

    app = FastAPI()
    add_error_handlers(app)
    failures = {
        "unreachable": ToolCallError(
            "banking", "get_accounts", "could not reach the banking gateway", cause="unreachable"
        ),
        "timeout": ToolCallError("banking", "get_accounts", "no answer within 10 seconds", cause="timeout"),
        "refused": ToolCallError(
            "banking", "get_accounts", "Caller refused. The caller token has expired.", cause="refused"
        ),
        "bad_result": ToolCallError(
            "banking", "get_accounts", "did not return the shape the catalogue declares", cause="bad_result"
        ),
        "unknown": ToolCallError("banking", "get_accounts", "No household with id 'HH-9999' in the banking records."),
    }

    @app.get("/fail/{how}")
    async def fail(how: str):
        raise failures[how]

    with TestClient(app) as client:
        for how in ("unreachable", "timeout"):
            response = client.get(f"/fail/{how}")
            assert response.status_code == 502 and "did not answer" in response.json()["detail"]
        for how in ("refused", "bad_result"):
            response = client.get(f"/fail/{how}")
            assert response.status_code == 502 and "did not answer" not in response.json()["detail"]
            assert failures[how].message in response.json()["detail"]
        assert client.get("/fail/unknown").status_code == 404
