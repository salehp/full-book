"""SQLite plumbing shared by the domain stores.

Each domain has its own file under the data directory. A seeded file records
the seed and as-of date it was built from, so a change to either rebuilds it.
Connections are opened per call and closed again, which keeps a reset simple:
the file is replaced in one step and the next call sees the new one.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import Settings

# Raise this when the generator or a schema changes, so old files are rebuilt.
DATA_VERSION = "2"


def store_path(data_dir: Path, domain: str) -> Path:
    return data_dir / f"{domain}.sqlite"


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """Open, run one transaction, close."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _stamp(settings: Settings) -> dict[str, str]:
    return {"seed": str(settings.seed), "as_of": settings.as_of.isoformat(), "data_version": DATA_VERSION}


def is_current(path: Path, settings: Settings) -> bool:
    """True if the file exists and was built from this seed and as-of date."""
    if not path.exists():
        return False
    try:
        with connect(path) as conn:
            found = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
    except sqlite3.DatabaseError:
        return False
    return found == _stamp(settings)


def rebuild(path: Path, settings: Settings, fill: Callable[[sqlite3.Connection], None]) -> None:
    """Build the file beside the old one, then swap it in."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".building")
    fresh.unlink(missing_ok=True)
    with connect(fresh) as conn:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.executemany("INSERT INTO meta VALUES (?, ?)", sorted(_stamp(settings).items()))
        fill(conn)
    os.replace(fresh, path)
