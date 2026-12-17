"""The plan run: one LangGraph graph with seven nodes, `thread_id = run_id`.

    gather -> plan -> check -> route -> draft -> await_approval -> release

- gather           reads the household's records and builds the balance sheet
- plan             the planner model works in a tool loop; the policy judges every proposal
- check            code drops unsupported statements, then the checker model reviews the rest;
                   a statement the checker does not confirm is dropped too
- route            the lane and the status are chosen in code, from the rules and the checker's result
- draft            the plan document and the meeting invitation are saved as drafts
- await_approval   the graph stops here until an advisor decides
- release          on approval: check what was reviewed, run the policy again on every
                   recommendation, apply the edits, work out the lane again from the records
                   as they are now, check who may approve, record the approval, mint the
                   token from it, release the drafts

The plan itself lives in the plan store, so the screens can read it at any
moment. The sentences the planner wrote are the exception: they travel in the
graph state until the check step has run, so the plan store, the plan screens
and the drafts never hold a sentence that has not been checked, even when a run
fails. The audit log is different. It is the record of what the model did, so
it keeps each sentence as the model wrote it, in rows that are marked
`unchecked_model_text` and titled "not yet checked". The graph state otherwise
holds only what the nodes pass to each other.

One module for each job:

- state.py    what the nodes pass to each other, the decision a person makes, and how it ended
- steps.py    what more than one node needs: load and save the plan, write an event once, drafts
- nodes.py    the six nodes that prepare a plan and stop for the advisor
- release.py  the release node: every check an approval must pass, then the release
- graph.py    the wiring: which node follows which
- runner.py   starts runs, resumes them with a decision, and records a failure
"""

from .graph import build_plan_graph
from .release import (
    EDIT_KEEPS_FULL_REVIEW,
    EDITED_REASON,
    FULL_REVIEW_NOTE_MIN,
    why_not_approvable,
    write_approval_denied,
    write_edit_denied,
)
from .runner import PlanRunner
from .state import STILL_WAITING, WAITING, AdvisorDecision, DecisionOutcome, PlanRunError, PlanState

__all__ = [
    "EDITED_REASON",
    "EDIT_KEEPS_FULL_REVIEW",
    "FULL_REVIEW_NOTE_MIN",
    "STILL_WAITING",
    "WAITING",
    "AdvisorDecision",
    "DecisionOutcome",
    "PlanRunError",
    "PlanRunner",
    "PlanState",
    "build_plan_graph",
    "why_not_approvable",
    "write_approval_denied",
    "write_edit_denied",
]
