from __future__ import annotations

import dataclasses
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping, Optional, Sequence, Union

from .exceptions import ImpulseMailError
from .webhooks import WebhooksClient

DEFAULT_TIMEOUT_SECONDS = 30.0
SDK_USER_AGENT = "impulsemail-python/0.1.1"


@dataclasses.dataclass
class EmailTag:
    name: str
    value: str

    def to_dict(self) -> dict[str, str]:
        return {"name": str(self.name), "value": str(self.value)}


@dataclasses.dataclass
class EmailAttachment:
    filename: str
    content: str
    content_type: Optional[str] = None
    disposition: Optional[str] = None
    content_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"filename": self.filename, "content": self.content}
        if self.content_type is not None:
            out["content_type"] = self.content_type
        if self.disposition is not None:
            out["disposition"] = self.disposition
        if self.content_id is not None:
            out["content_id"] = self.content_id
        return out


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never auto-follow HTTP redirects so Bearer credentials cannot leak across origins."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect blocked ({msg})", headers, fp)


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _normalize_base_url(raw_url: str, *, allow_insecure_http: bool = False) -> str:
    clean = raw_url.strip().rstrip("/")
    if clean.endswith("/v1"):
        clean = clean[:-3].rstrip("/")
    parsed = urllib.parse.urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"Invalid base_url (missing hostname): {clean}")
    if scheme != "https":
        if not (scheme == "http" and (host in ("localhost", "127.0.0.1", "::1") or allow_insecure_http)):
            raise ValueError("base_url must use https:// (pass allow_insecure_http=True only for local development)")
    return clean


def _normalize_tags(
    tags: Union[Mapping[str, Any], Sequence[Union[EmailTag, Mapping[str, Any]]], None],
) -> Optional[list[dict[str, str]]]:
    if tags is None:
        return None
    if isinstance(tags, Mapping):
        return [{"name": str(k), "value": str(v)} for k, v in tags.items()]
    out: list[dict[str, str]] = []
    for item in tags:
        if isinstance(item, EmailTag):
            out.append(item.to_dict())
        elif isinstance(item, Mapping):
            out.append({"name": str(item["name"]), "value": str(item.get("value", ""))})
    return out


def _normalize_attachments(
    attachments: Optional[Sequence[Union[EmailAttachment, Mapping[str, Any]]]],
) -> Optional[list[dict[str, Any]]]:
    if attachments is None:
        return None
    out: list[dict[str, Any]] = []
    for att in attachments:
        if isinstance(att, EmailAttachment):
            out.append(att.to_dict())
        else:
            out.append(dict(att))
    return out


def _prepare_send_payload(
    params: Mapping[str, Any],
    keep_idempotency_key: bool,
) -> tuple[dict[str, Any], Optional[str]]:
    payload: dict[str, Any] = {}
    idem: Optional[str] = None

    for key, val in params.items():
        if val is None:
            continue
        wire_key = "from" if key == "from_" else key
        if wire_key == "idempotency_key":
            idem_str = str(val).strip()
            if idem_str:
                idem = idem_str
                if keep_idempotency_key:
                    payload["idempotency_key"] = idem_str
            continue
        if wire_key == "tags":
            payload["tags"] = _normalize_tags(val)
            continue
        if wire_key == "attachments":
            payload["attachments"] = _normalize_attachments(val)
            continue
        payload[wire_key] = val

    return payload, idem


class EmailsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def send(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/send. Accepts a dict or keyword arguments (use `from_` for `from`)."""
        merged: dict[str, Any] = {}
        if params is not None:
            merged.update(params)
        merged.update(kwargs)

        payload, idem = _prepare_send_payload(merged, keep_idempotency_key=False)
        headers: dict[str, str] = {}
        if idem:
            headers["Idempotency-Key"] = idem
        return self._client.request("POST", "/v1/send", body=payload, headers=headers)

    def batch(
        self,
        messages: Sequence[Mapping[str, Any]],
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """POST /v1/send/batch."""
        encoded = [_prepare_send_payload(msg, keep_idempotency_key=True)[0] for msg in messages]
        headers: dict[str, str] = {}
        if idempotency_key and idempotency_key.strip():
            headers["Idempotency-Key"] = idempotency_key.strip()
        return self._client.request("POST", "/v1/send/batch", body={"messages": encoded}, headers=headers)

    def get(self, message_uid: str) -> dict[str, Any]:
        """GET /v1/messages/{message_uid}."""
        return self._client.request("GET", f"/v1/messages/{urllib.parse.quote(message_uid, safe='')}")

    def cancel(self, message_uid: str) -> dict[str, Any]:
        """DELETE /v1/messages/{message_uid}/schedule."""
        return self._client.request(
            "DELETE",
            f"/v1/messages/{urllib.parse.quote(message_uid, safe='')}/schedule",
        )

    def resend(self, message_uid: str) -> dict[str, Any]:
        """POST /v1/messages/{message_uid}/resend."""
        return self._client.request(
            "POST",
            f"/v1/messages/{urllib.parse.quote(message_uid, safe='')}/resend",
        )

    def list_scheduled(self) -> dict[str, Any]:
        """GET /v1/scheduled."""
        return self._client.request("GET", "/v1/scheduled")


class TemplatesClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/templates."""
        return self._client.request("GET", "/v1/templates")

    def get(self, slug: str) -> dict[str, Any]:
        """GET /v1/templates/{slug}."""
        return self._client.request("GET", f"/v1/templates/{urllib.parse.quote(slug, safe='')}")

    def save(
        self,
        slug: str,
        params: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """POST /v1/templates (creates or updates the template identified by `slug`)."""
        payload: dict[str, Any] = {}
        if params is not None:
            payload.update(params)
        for k, v in kwargs.items():
            if v is not None:
                payload[k] = v
        payload["slug"] = slug
        return self._client.request("POST", "/v1/templates", body=payload)

    def delete(self, slug: str) -> dict[str, Any]:
        """DELETE /v1/templates/{slug}."""
        return self._client.request("DELETE", f"/v1/templates/{urllib.parse.quote(slug, safe='')}")


class DomainsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/domains."""
        return self._client.request("GET", "/v1/domains")


class ImpulseMail:
    """Official zero-dependency Python client for the ImpulseMail HTTP API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
        timeout_ms: Optional[int] = None,
        default_headers: Optional[Mapping[str, str]] = None,
        allow_insecure_http: bool = False,
    ) -> None:
        resolved_key = (api_key if api_key is not None else os.environ.get("IMPULSEMAIL_API_KEY", "")).strip()
        resolved_url = (
            base_url if base_url is not None else os.environ.get("IMPULSEMAIL_BASE_URL", "")
        ).strip() or "https://api.impulsemail.io"

        if not resolved_key:
            raise ValueError("API key is required (pass api_key or set IMPULSEMAIL_API_KEY)")

        self._api_key = resolved_key
        self._base_url = _normalize_base_url(resolved_url, allow_insecure_http=allow_insecure_http)
        if timeout_ms is not None:
            self._timeout = max(0.001, float(timeout_ms) / 1000.0)
        elif timeout is not None:
            self._timeout = max(0.001, float(timeout))
        else:
            self._timeout = DEFAULT_TIMEOUT_SECONDS
        self._default_headers = dict(default_headers or {})

        self.emails = EmailsClient(self)
        self.templates = TemplatesClient(self)
        self.domains = DomainsClient(self)
        self.webhooks = WebhooksClient()

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        req_headers: dict[str, str] = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "User-Agent": SDK_USER_AGENT,
        }
        req_headers.update(self._default_headers)
        if headers:
            req_headers.update(headers)

        data: Optional[bytes] = None
        if body is not None:
            req_headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=self._timeout) as resp:
                raw_text = resp.read().decode("utf-8", "replace")
                if not raw_text:
                    return {}
                try:
                    parsed = json.loads(raw_text)
                except ValueError as exc:
                    status_code = getattr(resp, "status", 200)
                    raise ImpulseMailError(
                        f"Invalid JSON response from {method} {path}: {exc}",
                        status_code=status_code,
                        error_code="invalid_json",
                        detail=raw_text[:200],
                        body=raw_text,
                    ) from None
                return parsed if isinstance(parsed, dict) else {"data": parsed}
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", "replace")
            resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            parsed_err: Any = None
            if raw_err:
                try:
                    parsed_err = json.loads(raw_err)
                except ValueError:
                    parsed_err = raw_err
            code = (
                parsed_err["error"]
                if isinstance(parsed_err, dict) and isinstance(parsed_err.get("error"), str)
                else f"http_{exc.code}"
            )
            detail = (
                parsed_err["detail"]
                if isinstance(parsed_err, dict) and isinstance(parsed_err.get("detail"), str)
                else (parsed_err if isinstance(parsed_err, str) else "")
            )
            msg = f"{code}: {detail} (HTTP {exc.code})" if detail else f"{code} (HTTP {exc.code})"
            raise ImpulseMailError(
                msg,
                status_code=exc.code,
                error_code=code,
                detail=detail,
                body=parsed_err,
                headers=resp_headers,
            ) from None
        except (TimeoutError, socket.timeout) as exc:
            raise ImpulseMailError(
                f"Request to {method} {path} timed out after {self._timeout}s",
                status_code=0,
                error_code="timeout",
                detail=str(exc),
            ) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise ImpulseMailError(
                    f"Request to {method} {path} timed out after {self._timeout}s",
                    status_code=0,
                    error_code="timeout",
                    detail=str(exc.reason),
                ) from None
            raise ImpulseMailError(
                f"Network error calling {method} {path}: {exc.reason}",
                status_code=0,
                error_code="network_error",
                detail=str(exc.reason),
            ) from None


ImpulseMailClient = ImpulseMail
