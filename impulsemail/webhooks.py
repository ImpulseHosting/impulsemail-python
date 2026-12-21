from __future__ import annotations

import hashlib
import hmac
import math
import re
import time
import urllib.parse
from typing import Any, Mapping, Optional, Sequence, Union

DEFAULT_TOLERANCE_SECONDS = 300
SIGNATURE_PREFIX = "sha256="
_POS_INT_RE = re.compile(r"^[1-9]\d*$")


def _safe_int_id(value: Union[int, str], label: str = "id") -> str:
    if isinstance(value, bool):
        raise ValueError(f"Invalid {label}")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"Invalid {label}")
        return str(value)
    clean = str(value or "").strip()
    if not _POS_INT_RE.match(clean):
        raise ValueError(f"Invalid {label}")
    return clean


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
    """Webhook CRUD, delivery history/replay, and signature helper exposed on `client.webhooks`."""

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _require_client(self) -> Any:
        if self._client is None:
            raise RuntimeError("WebhooksClient API methods require an ImpulseMail client instance")
        return self._client

    def list(self) -> dict[str, Any]:
        """GET /v1/webhooks."""
        return self._require_client().request("GET", "/v1/webhooks")

    def create(self, url: str, events: Optional[Sequence[str]] = None) -> dict[str, Any]:
        """POST /v1/webhooks."""
        body: dict[str, Any] = {"url": url}
        if events is not None:
            body["events"] = list(events)
        return self._require_client().request("POST", "/v1/webhooks", body=body)

    def get(self, webhook_id: Union[int, str]) -> dict[str, Any]:
        """GET /v1/webhooks/{id}."""
        return self._require_client().request("GET", f"/v1/webhooks/{_safe_int_id(webhook_id, 'webhook id')}")

    def update(
        self,
        webhook_id: Union[int, str],
        opts: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """PATCH /v1/webhooks/{id}."""
        body: dict[str, Any] = {}
        if opts is not None:
            body.update(opts)
        for k, v in kwargs.items():
            if v is not None:
                body[k] = v
        return self._require_client().request(
            "PATCH",
            f"/v1/webhooks/{_safe_int_id(webhook_id, 'webhook id')}",
            body=body,
        )

    def delete(self, webhook_id: Union[int, str]) -> dict[str, Any]:
        """DELETE /v1/webhooks/{id}."""
        return self._require_client().request("DELETE", f"/v1/webhooks/{_safe_int_id(webhook_id, 'webhook id')}")

    def test(self, webhook_id: Union[int, str], event_type: Optional[str] = None) -> dict[str, Any]:
        """POST /v1/webhooks/{id}/test."""
        body: dict[str, Any] = {"event_type": event_type} if event_type else {}
        return self._require_client().request(
            "POST",
            f"/v1/webhooks/{_safe_int_id(webhook_id, 'webhook id')}/test",
            body=body,
        )

    def list_deliveries(self, webhook_id: Union[int, str], limit: Optional[int] = None) -> dict[str, Any]:
        """GET /v1/webhooks/{id}/deliveries."""
        seg = _safe_int_id(webhook_id, "webhook id")
        qs = f"?{urllib.parse.urlencode({'limit': int(limit)})}" if limit is not None else ""
        return self._require_client().request("GET", f"/v1/webhooks/{seg}/deliveries{qs}")

    def replay_delivery(self, delivery_id: Union[int, str]) -> dict[str, Any]:
        """POST /v1/webhooks/deliveries/{delivery_id}/replay."""
        seg = _safe_int_id(delivery_id, "delivery id")
        return self._require_client().request("POST", f"/v1/webhooks/deliveries/{seg}/replay", body={})

    def replay_event(self, webhook_id: Union[int, str], event_uid: str) -> dict[str, Any]:
        """POST /v1/webhooks/{id}/replay-event."""
        seg = _safe_int_id(webhook_id, "webhook id")
        clean_uid = str(event_uid or "").strip()
        if not clean_uid:
            raise ValueError("Invalid event_uid")
        return self._require_client().request(
            "POST",
            f"/v1/webhooks/{seg}/replay-event",
            body={"event_uid": clean_uid},
        )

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
