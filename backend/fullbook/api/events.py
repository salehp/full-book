"""The event stream of one run, as server-sent events.

The stream follows the audit store: each stored event of the run is sent as
`event: audit`, and `event: done` ends the stream. There is no second channel;
what the screen draws is exactly what the audit log holds.

Live: events are sent as they are written, until the run stops running.
Replay (`replay=1`): the stored events are sent again with their original
spacing. In both cases the gap between two events is kept between
MIN_GAP_SECONDS and MAX_GAP_SECONDS, so that a burst can be read and a long
model call does not have to be sat through twice.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from sse_starlette import ServerSentEvent

from fullbook.domain.models import AuditEvent
from fullbook.stores import Stores

MIN_GAP_SECONDS = 0.12
MAX_GAP_SECONDS = 1.2
POLL_SECONDS = 0.25
PING_SECONDS = 15  # a comment line is sent on an open stream this often


def _audit(event: AuditEvent) -> ServerSentEvent:
    return ServerSentEvent(event="audit", id=str(event.event_id), data=event.model_dump_json())


def _done(run_id: str, status: str) -> ServerSentEvent:
    return ServerSentEvent(event="done", data=f'{{"run_id": "{run_id}", "status": "{status}"}}')


async def live(stores: Stores, run_id: str) -> AsyncIterator[ServerSentEvent]:
    last_id = 0
    while True:
        run = await stores.runs.get(run_id)  # read before the events, so no last event is missed
        events = await stores.audit.for_run(run_id, last_id)
        for event in events:
            yield _audit(event)
            last_id = event.event_id
            await asyncio.sleep(MIN_GAP_SECONDS)
        if not events:
            if run is None or run.status != "running":
                yield _done(run_id, run.status if run else "unknown")
                return
            await asyncio.sleep(POLL_SECONDS)


async def replay(stores: Stores, run_id: str) -> AsyncIterator[ServerSentEvent]:
    events = await stores.audit.for_run(run_id)
    for event, following in zip(events, [*events[1:], None], strict=True):
        yield _audit(event)
        if following is not None:
            gap = (following.ts - event.ts).total_seconds()
            await asyncio.sleep(min(MAX_GAP_SECONDS, max(MIN_GAP_SECONDS, gap)))
    run = await stores.runs.get(run_id)
    yield _done(run_id, run.status if run else "unknown")
