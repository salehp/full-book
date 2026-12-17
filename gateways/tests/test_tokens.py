"""The approval token format, checked against an independent calculation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from fullbook_gateways.tokens import ApprovalTokenError, sign_approval, verify_approval

KEY = "a-signing-key"


def payload(**changes) -> dict:
    base = {
        "plan_id": "PLAN-0007-1",
        "version": 1,
        "draft_ids": ["DRF-AAA", "DRF-BBB"],
        "approver": "advisor-1",
        "exp": int(time.time()) + 600,
    }
    return {**base, **changes}


def unpad(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def test_round_trip():
    assert verify_approval(sign_approval(payload(), KEY), KEY) == payload()


def test_format_is_base64url_json_dot_base64url_hmac_sha256():
    token = sign_approval(payload(), KEY)
    body_part, signature_part = token.split(".")
    body = base64.urlsafe_b64decode(body_part + "=" * (-len(body_part) % 4))
    assert json.loads(body) == payload()
    assert signature_part == unpad(hmac.new(KEY.encode(), body, hashlib.sha256).digest())


def test_a_token_built_by_another_implementation_verifies():
    """The backend has its own copy. Key order and base64 padding must not matter."""
    body = json.dumps(payload()).encode()  # different key order and spacing
    signature = hmac.new(KEY.encode(), body, hashlib.sha256).digest()
    padded = base64.urlsafe_b64encode(body).decode() + "." + base64.urlsafe_b64encode(signature).decode()
    assert verify_approval(padded, KEY) == payload()


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", ".", "x.", ".y", "!!!.???", None])
def test_malformed_tokens_are_refused(token):
    with pytest.raises(ApprovalTokenError):
        verify_approval(token, KEY)


def test_wrong_key_is_refused():
    with pytest.raises(ApprovalTokenError, match="signature"):
        verify_approval(sign_approval(payload(), KEY), "another-key")


def test_tampered_payload_is_refused():
    _, signature = sign_approval(payload(), KEY).split(".")
    forged = unpad(json.dumps(payload(approver="someone-else")).encode()) + "." + signature
    with pytest.raises(ApprovalTokenError, match="signature"):
        verify_approval(forged, KEY)


def test_expired_token_is_refused():
    token = sign_approval(payload(exp=1_000), KEY)
    with pytest.raises(ApprovalTokenError, match="expired"):
        verify_approval(token, KEY)
    assert verify_approval(token, KEY, now=999)["exp"] == 1_000


def test_incomplete_payload_is_refused():
    with pytest.raises(ApprovalTokenError, match="missing"):
        sign_approval({"plan_id": "PLAN-0007-1"}, KEY)
    body = json.dumps({"plan_id": "PLAN-0007-1"}).encode()
    token = unpad(body) + "." + unpad(hmac.new(KEY.encode(), body, hashlib.sha256).digest())
    with pytest.raises(ApprovalTokenError, match="incomplete"):
        verify_approval(token, KEY)
