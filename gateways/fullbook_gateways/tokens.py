"""Signed tokens. Approval tokens are here; caller tokens (caller.py) share the format.

Format: `base64url(json) + "." + base64url(hmac_sha256(json, key))`.

The JSON is `{"plan_id", "version", "draft_ids": [...], "approver", "exp"}`.
`exp` is a Unix time. The signature covers the exact JSON bytes in the token,
so the verifier never has to serialise the payload again. Base64url is written
without padding; padded input is also accepted.

The app signs a token when an advisor approves. The drafts gateway verifies it
before it releases anything. Both sides share APPROVAL_SIGNING_KEY.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time

REQUIRED_FIELDS = ("plan_id", "version", "draft_ids", "approver", "exp")


class TokenError(ValueError):
    """A signed token is missing, malformed, wrongly signed or expired."""


class ApprovalTokenError(TokenError):
    """The approval token is missing, malformed, wrongly signed or expired."""


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApprovalTokenError("The approval token is not valid base64url.") from exc


def _signature(body: bytes, key: str) -> bytes:
    return hmac.new(key.encode("utf-8"), body, hashlib.sha256).digest()


def sign_payload(payload: dict, key: str) -> str:
    """Sign any JSON payload. Approval tokens and caller tokens share this format."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"{_b64encode(body)}.{_b64encode(_signature(body, key))}"


def verify_payload(
    token: object, key: str, required: tuple[str, ...], now: float | None = None, what: str = "token"
) -> dict:
    """Return the payload if the token is well formed, signed with `key`, complete and not expired."""
    if not isinstance(token, str) or token.count(".") != 1:
        raise TokenError(f"The {what} is missing or malformed.")
    body_part, signature_part = token.split(".")
    if not body_part or not signature_part:
        raise TokenError(f"The {what} is missing or malformed.")
    try:
        body = _b64decode(body_part)
        signature = _b64decode(signature_part)
    except ApprovalTokenError:
        raise TokenError(f"The {what} is not valid base64url.") from None
    if not hmac.compare_digest(signature, _signature(body, key)):
        raise TokenError(f"The {what} signature does not match.")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise TokenError(f"The {what} payload is not JSON.") from exc
    if not isinstance(payload, dict) or any(name not in payload for name in required):
        raise TokenError(f"The {what} payload is incomplete.")
    expires = payload.get("exp")
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        raise TokenError(f"The {what} has no valid expiry.")
    if (time.time() if now is None else now) >= expires:
        raise TokenError(f"The {what} has expired.")
    return payload


def sign_approval(payload: dict, key: str) -> str:
    """Sign an approval payload and return the token."""
    missing = [name for name in REQUIRED_FIELDS if name not in payload]
    if missing:
        raise ApprovalTokenError(f"The approval payload is missing: {', '.join(missing)}.")
    return sign_payload(payload, key)


def verify_approval(token: str, key: str, now: float | None = None) -> dict:
    """Return the payload if the token is well formed, signed with `key` and not expired.

    Raises ApprovalTokenError otherwise. `now` is a Unix time and defaults to the clock.
    """
    if not isinstance(token, str) or token.count(".") != 1:
        raise ApprovalTokenError("The approval token is missing or malformed.")
    body_part, signature_part = token.split(".")
    if not body_part or not signature_part:
        raise ApprovalTokenError("The approval token is missing or malformed.")
    body = _b64decode(body_part)
    signature = _b64decode(signature_part)
    if not hmac.compare_digest(signature, _signature(body, key)):
        raise ApprovalTokenError("The approval token signature does not match.")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ApprovalTokenError("The approval token payload is not JSON.") from exc
    if not isinstance(payload, dict) or any(name not in payload for name in REQUIRED_FIELDS):
        raise ApprovalTokenError("The approval token payload is incomplete.")
    if not isinstance(payload["draft_ids"], list):
        raise ApprovalTokenError("The approval token payload is incomplete.")
    expires = payload["exp"]
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        raise ApprovalTokenError("The approval token has no valid expiry.")
    if (time.time() if now is None else now) >= expires:
        raise ApprovalTokenError("The approval token has expired.")
    return payload
