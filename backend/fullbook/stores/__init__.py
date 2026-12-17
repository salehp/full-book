"""Storage. Import from here.

from fullbook.stores import Stores, memory_stores, open_pool, postgres_stores, checkpointer

The three Postgres names are loaded on first use, not when this package is
imported. So a module that needs only a store protocol, as the governance
package does, does not load the database driver or the checkpoint library.
"""

from typing import TYPE_CHECKING, Any

from .memory import memory_stores, plan_id_for
from .protocols import (
    ApprovalStore,
    AskAnswerStore,
    AuditStore,
    EvidenceStore,
    InsightStore,
    PlanStore,
    RunStore,
    Stores,
)

if TYPE_CHECKING:
    from .postgres import checkpointer, open_pool, postgres_stores

# The names that live in postgres.py, which imports psycopg and langgraph.
_POSTGRES = ("checkpointer", "open_pool", "postgres_stores")

__all__ = [
    "ApprovalStore",
    "AskAnswerStore",
    "AuditStore",
    "EvidenceStore",
    "InsightStore",
    "PlanStore",
    "RunStore",
    "Stores",
    "checkpointer",
    "memory_stores",
    "open_pool",
    "plan_id_for",
    "postgres_stores",
]


def __getattr__(name: str) -> Any:
    if name in _POSTGRES:
        from . import postgres

        return getattr(postgres, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
