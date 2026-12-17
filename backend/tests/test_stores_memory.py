"""The in-memory stores pass the same checks as the Postgres stores."""

from __future__ import annotations

import pytest

from fullbook.stores import AuditStore, memory_stores

from .store_contract import ALL_CHECKS


@pytest.mark.parametrize("check", ALL_CHECKS, ids=lambda c: c.__name__)
async def test_memory_store(check):
    await check(memory_stores(), "0907")


def test_the_audit_store_can_only_append_and_read():
    public = {name for name in vars(AuditStore) if not name.startswith("_")}
    # One method writes, and it only appends. The rest read.
    assert public == {"append", "for_run", "for_plan", "recent", "search", "actors_and_kinds", "count"}
    for store in (type(memory_stores().audit),):
        methods = {name for name in vars(store) if not name.startswith("_")}
        assert methods == public
