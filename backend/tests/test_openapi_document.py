"""The web app's types come from the API's OpenAPI document. The checked-in copy must be current."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fullbook.api.openapi import controls_json, openapi_json

WEB_API = Path(__file__).resolve().parents[2] / "web" / "src" / "api"
WEB_MOCK = WEB_API.parent / "mock"


def test_the_checked_in_openapi_document_is_what_the_app_produces():
    """A change to a response or a request model must be followed by `make types`."""
    checked_in = WEB_API / "openapi.json"
    if not checked_in.exists():
        pytest.skip("web/ is not present in this checkout")
    assert checked_in.read_text(encoding="utf-8") == openapi_json(), "Run `make types` and check in the result."


def test_the_document_is_built_without_a_server_and_is_the_same_every_time():
    first, second = openapi_json(), openapi_json()
    assert first == second
    document = json.loads(first)
    assert "/api/plans/{plan_id}/approve" in document["paths"]
    assert {"plan_version", "draft_ids"} <= set(document["components"]["schemas"]["ApproveRequest"]["required"])


def test_the_web_api_types_are_taken_from_the_generated_file():
    """types.ts holds no hand-written shape: every exported type is read from generated.ts."""
    types = WEB_API / "types.ts"
    if not types.exists():
        pytest.skip("web/ is not present in this checkout")
    source = types.read_text(encoding="utf-8")
    assert "import type { components } from './generated'" in source
    assert "export interface" not in source
    exported = [line for line in source.splitlines() if line.startswith("export type ") and "Sent<T>" not in line]
    by_hand = [line for line in exported if "Schemas[" not in line and "['" not in line]
    assert by_hand == []


def test_the_web_mock_shows_the_real_controls_not_a_copy_kept_by_hand():
    """Mock mode reads the rules, the scopes and the tool catalogue from a file this code writes."""
    checked_in = WEB_MOCK / "controls.json"
    if not checked_in.exists():
        pytest.skip("web/ is not present in this checkout")
    assert checked_in.read_text(encoding="utf-8") == controls_json(), "Run `make types` and check in the result."
    controls = json.loads(controls_json())
    assert len(controls["rules"]) == 13 and len(controls["tools"]) == 22
    assert sum(1 for tool in controls["tools"] if tool["local"]) == 9
    assert controls["limits"]["agent_tools_enabled"] is True


def test_every_audit_kind_rule_and_tool_has_a_plain_english_label_in_the_web_app():
    """A new audit kind, rule or tool must be given words, or a screen would print a raw id."""
    from fullbook.governance.audit import EVENT_KINDS as KINDS
    from fullbook.governance.policy import load_rules
    from fullbook.tools.catalogue import CATALOGUE

    labels = WEB_API.parent / "lib" / "labels.ts"
    if not labels.exists():
        pytest.skip("web/ is not present in this checkout")
    source = labels.read_text(encoding="utf-8")
    missing = [kind for kind in KINDS if f"'{kind}':" not in source]
    missing += [rule.id for rule in load_rules().rules if f"'{rule.id}':" not in source]
    missing += [spec.name for spec in CATALOGUE if f"'{spec.name}':" not in source]
    assert missing == []
