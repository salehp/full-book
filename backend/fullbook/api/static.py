"""Serve the built React app from one directory, so the app and the API share an address."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

DEFAULT_WEB_DIST = "/app/web"

# The page is checked with the server on every load, so a browser never runs an
# old bundle after a rebuild. The page names its bundle by a hash of its content.
NO_CACHE = {"Cache-Control": "no-cache"}
# Files under /assets carry that hash in their names, so a name never changes its content.
FOREVER = {"Cache-Control": "public, max-age=31536000, immutable"}
HASHED_DIR = "assets"


def web_dist() -> Path:
    # WEB_DIR is the name backend/Dockerfile sets. Both point at the same place.
    return Path(os.environ.get("WEB_DIST") or os.environ.get("WEB_DIR") or DEFAULT_WEB_DIST)


def serve_web(app: FastAPI) -> bool:
    """Add the route that serves the web app, if it has been built. Call it after the API routes."""
    dist = web_dist().resolve()
    index = dist / "index.html"
    if not index.is_file():
        return False

    @app.get("/{path:path}", include_in_schema=False)
    async def web(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="There is nothing at this address.")
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist):
            if file == index:
                return FileResponse(index, headers=NO_CACHE)
            hashed = file.is_relative_to(dist / HASHED_DIR)
            return FileResponse(file, headers=FOREVER if hashed else NO_CACHE)
        if Path(path).suffix:  # a missing file, not a page of the app
            raise HTTPException(status_code=404, detail="There is no such file.")
        # Any other path is a page the React router draws.
        return FileResponse(index, headers=NO_CACHE)

    return True
