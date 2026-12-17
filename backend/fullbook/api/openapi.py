"""Write the API's OpenAPI document, without starting a server.

    python -m fullbook.api.openapi [path]             the OpenAPI document
    python -m fullbook.api.openapi --controls [path]  what GET /api/controls returns, with default settings

The document is built from the app factory, so it needs no database and no
gateways. `make types` writes it to web/src/api/openapi.json and generates the
web app's TypeScript types from it. It also writes the controls view to
web/src/mock/controls.json, so the web app's mock mode shows the real rules,
scopes and tool catalogue and not a copy kept by hand. CI fails when a
checked-in copy is not what the code produces.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fullbook.tools.executor import controls_view

from .main import create_app


def openapi_json() -> str:
    """The document as text, with sorted keys so that the same API always gives the same file."""
    document = create_app(auto_seed=False).openapi()
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def controls_json() -> str:
    """The controls view as text: the rules, the scopes, the tool catalogue and the limits in force."""
    return json.dumps(controls_view().model_dump(mode="json"), indent=2) + "\n"


def main() -> None:
    arguments = sys.argv[1:]
    text = controls_json() if "--controls" in arguments else openapi_json()
    paths = [argument for argument in arguments if not argument.startswith("--")]
    if paths:
        Path(paths[0]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
