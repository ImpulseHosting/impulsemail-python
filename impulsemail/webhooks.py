from __future__ import annotations

import hashlib
import hmac
import math
import time
from typing import Mapping, Optional, Union

DEFAULT_TOLERANCE_SECONDS = 300
SIGNATURE_PREFIX = "sha256="


def _to_bytes(raw_body: Union[bytes, bytearray, str]) -> bytes:
    if isinstance(raw_body, (bytes, bytearray)):
        return bytes(raw_body)
    return str(raw_body).encode("utf-8")


def _parse_timestamp(timestamp: Union[str, int]) -> Optional[int]:
    if isinstance(timestamp, bool):
        return None
    if isinstance(timestamp, int):
        return timestamp if timestamp > 0 else None
    text = str(timestamp or "").strip()
    if not text.isdigit():
        return None
    parsed = int(text)
    return parsed if parsed > 0 else None


def sign_webhook(
    raw_body: Union[bytes, bytearray, str],
    timestamp: Union[str, int],
    secret: str,
) -> str:
    """Compute the `X-Impulse-Signature` header (`sha256=<hex>`) matching the
    mail gateway's `webhook_signature()` implementation:
    `HMAC-SHA256(secret, "<timestamp>." + raw_body)`."""
    ts = _parse_timestamp(timestamp)
    if ts is None:
        raise ValueError("Invalid webhook timestamp")
    if not secret:
        raise ValueError("Webhook signing secret is required")
    signed = f"{ts}.".encode("ascii") + _to_bytes(raw_body)
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_webhook(
    raw_body: Union[bytes, bytearray, str],
    timestamp: Union[str, int],
    signature: str,
    secret: str,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    *,
    now: Optional[int] = None,
) -> bool:
    """Verify a signed webhook delivery with constant-time comparison and replay check."""
    if not secret or not isinstance(signature, str):
        return False
    trimmed_sig = signature.strip()
    if not trimmed_sig.startswith(SIGNATURE_PREFIX):
        return False
    ts = _parse_timestamp(timestamp)
    if ts is None:
        return False
    if (
        not isinstance(tolerance_seconds, (int, float))
        or isinstance(tolerance_seconds, bool)
        or not math.isfinite(tolerance_seconds)
        or tolerance_seconds <= 0
    ):
        return False
    current = int(time.time()) if now is None else int(now)
    if abs(current - ts) > tolerance_seconds:
        return False
    expected = sign_webhook(raw_body, ts, secret)
    return hmac.compare_digest(expected.encode("utf-8"), trimmed_sig.encode("utf-8"))


def verify_webhook_headers(
    raw_body: Union[bytes, bytearray, str],
    headers: Mapping[str, str],
    secret: str,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    *,
    now: Optional[int] = None,
) -> bool:
    """Read `X-Impulse-Timestamp` and `X-Impulse-Signature` case-insensitively and verify."""
    if not isinstance(headers, Mapping):
        return False
    ts = ""
    sig = ""
    for k, v in headers.items():
        lk = str(k).lower()
        if lk == "x-impulse-timestamp":
            ts = str(v)
        elif lk == "x-impulse-signature":
            sig = str(v)
    return verify_webhook(raw_body, ts, sig, secret, tolerance_seconds, now=now)


class WebhooksClient:
    """Webhook signature helper exposed on `client.webhooks`."""

    def verify(
        self,
        raw_body: Union[bytes, bytearray, str],
        timestamp: Union[str, int],
        signature: str,
        secret: str,
        tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
        *,
        now: Optional[int] = None,
    ) -> bool:
        return verify_webhook(raw_body, timestamp, signature, secret, tolerance_seconds, now=now)

    def verify_headers(
        self,
        raw_body: Union[bytes, bytearray, str],
        headers: Mapping[str, str],
        secret: str,
        tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
        *,
        now: Optional[int] = None,
    ) -> bool:
        return verify_webhook_headers(raw_body, headers, secret, tolerance_seconds, now=now)

    def sign(
        self,
        raw_body: Union[bytes, bytearray, str],
        timestamp: Union[str, int],
        secret: str,
    ) -> str:
        return sign_webhook(raw_body, timestamp, secret)
