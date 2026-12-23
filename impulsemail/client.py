from __future__ import annotations

import dataclasses
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping, Optional, Sequence, Union

from .exceptions import ImpulseMailError
from .webhooks import WebhooksClient

DEFAULT_TIMEOUT_SECONDS = 30.0
SDK_USER_AGENT = "impulsemail-python/0.3.0"

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_DOMAIN_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$"
)
_POS_INT_RE = re.compile(r"^[1-9]\d*$")


def _safe_path_segment(value: str, label: str = "id") -> str:
    clean = str(value or "").strip()
    if (
        not clean
        or len(clean) > 254
        or ".." in clean
        or "/" in clean
        or "\\" in clean
        or _CONTROL_RE.search(clean)
    ):
        raise ValueError(f"Invalid {label}")
    return urllib.parse.quote(clean, safe="")


def _safe_domain(domain: str) -> str:
    clean = str(domain or "").strip().rstrip(".").lower()
    if (
        not clean
        or len(clean) > 253
        or ".." in clean
        or "/" in clean
        or "\\" in clean
        or not _DOMAIN_RE.match(clean)
    ):
        raise ValueError("Invalid domain name")
    return urllib.parse.quote(clean, safe="")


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


def _build_query(params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> str:
    merged: dict[str, Any] = {}
    if params is not None:
        merged.update(params)
    merged.update(kwargs)
    items: list[tuple[str, str]] = []
    for k, v in merged.items():
        if v is not None and v != "":
            items.append((str(k), str(v)))
    if not items:
        return ""
    return "?" + urllib.parse.urlencode(items)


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
        return self._client.request("GET", f"/v1/messages/{_safe_path_segment(message_uid, 'message_uid')}")

    def cancel(self, message_uid: str) -> dict[str, Any]:
        """DELETE /v1/messages/{message_uid}/schedule."""
        return self._client.request(
            "DELETE",
            f"/v1/messages/{_safe_path_segment(message_uid, 'message_uid')}/schedule",
        )

    def resend(self, message_uid: str) -> dict[str, Any]:
        """POST /v1/messages/{message_uid}/resend."""
        return self._client.request(
            "POST",
            f"/v1/messages/{_safe_path_segment(message_uid, 'message_uid')}/resend",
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
        return self._client.request("GET", f"/v1/templates/{_safe_path_segment(slug, 'slug')}")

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
        return self._client.request("DELETE", f"/v1/templates/{_safe_path_segment(slug, 'slug')}")

    def compile(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/templates/compile (Visual Blocks, MJML, or Master Layout composition)."""
        body: dict[str, Any] = {}
        if params is not None:
            body.update(params)
        body.update(kwargs)
        return self._client.request("POST", "/v1/templates/compile", body=body)

    def list_layouts(self) -> dict[str, Any]:
        """GET /v1/layouts."""
        return self._client.request("GET", "/v1/layouts")

    def save_layout(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/layouts."""
        body: dict[str, Any] = {}
        if params is not None:
            body.update(params)
        body.update(kwargs)
        return self._client.request("POST", "/v1/layouts", body=body)

    def get_layout(self, slug: str) -> dict[str, Any]:
        """GET /v1/layouts/{slug}."""
        return self._client.request("GET", f"/v1/layouts/{_safe_path_segment(slug, 'slug')}")

    def delete_layout(self, slug: str) -> dict[str, Any]:
        """DELETE /v1/layouts/{slug}."""
        return self._client.request("DELETE", f"/v1/layouts/{_safe_path_segment(slug, 'slug')}")

    def list_topics(self) -> dict[str, Any]:
        """GET /v1/topics."""
        return self._client.request("GET", "/v1/topics")

    def save_topic(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/topics."""
        body: dict[str, Any] = {}
        if params is not None:
            body.update(params)
        body.update(kwargs)
        return self._client.request("POST", "/v1/topics", body=body)

    def delete_topic(self, slug: str) -> dict[str, Any]:
        """DELETE /v1/topics/{slug}."""
        return self._client.request("DELETE", f"/v1/topics/{_safe_path_segment(slug, 'slug')}")

    def get_preferences(self, email: str) -> dict[str, Any]:
        """GET /v1/preferences/{email}."""
        return self._client.request("GET", f"/v1/preferences/{urllib.parse.quote(email.strip(), safe='')}")

    def update_preferences(self, email: str, topics: Mapping[str, Any]) -> dict[str, Any]:
        """PUT /v1/preferences/{email}."""
        return self._client.request(
            "PUT",
            f"/v1/preferences/{urllib.parse.quote(email.strip(), safe='')}",
            body={"topics": dict(topics)},
        )


class DomainsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/domains."""
        return self._client.request("GET", "/v1/domains")

    def create(self, domain: str, list_unsub_mode: Optional[str] = None) -> dict[str, Any]:
        """POST /v1/domains."""
        clean = urllib.parse.unquote(_safe_domain(domain))
        body: dict[str, Any] = {"domain": clean}
        if list_unsub_mode is not None:
            body["list_unsub_mode"] = list_unsub_mode
        return self._client.request("POST", "/v1/domains", body=body)

    def get(self, domain: str) -> dict[str, Any]:
        """GET /v1/domains/{domain}."""
        return self._client.request("GET", f"/v1/domains/{_safe_domain(domain)}")

    def update(
        self,
        domain: str,
        opts: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """PATCH /v1/domains/{domain}."""
        body: dict[str, Any] = {}
        if opts is not None:
            body.update(opts)
        for k, v in kwargs.items():
            if v is not None:
                body[k] = v
        return self._client.request("PATCH", f"/v1/domains/{_safe_domain(domain)}", body=body)

    def delete(self, domain: str) -> dict[str, Any]:
        """DELETE /v1/domains/{domain}."""
        return self._client.request("DELETE", f"/v1/domains/{_safe_domain(domain)}")

    def verify(self, domain: str) -> dict[str, Any]:
        """POST /v1/domains/{domain}/verify."""
        return self._client.request("POST", f"/v1/domains/{_safe_domain(domain)}/verify", body={})

    def audit(self, domain: str) -> dict[str, Any]:
        """GET /v1/domains/{domain}/audit."""
        return self._client.request("GET", f"/v1/domains/{_safe_domain(domain)}/audit")

    def bimi_get(self, domain: str) -> dict[str, Any]:
        """GET /v1/domains/{domain}/bimi."""
        return self._client.request("GET", f"/v1/domains/{_safe_domain(domain)}/bimi")

    def bimi_delete(self, domain: str) -> dict[str, Any]:
        """DELETE /v1/domains/{domain}/bimi."""
        return self._client.request("DELETE", f"/v1/domains/{_safe_domain(domain)}/bimi")

    def mtasts_get(self, domain: str) -> dict[str, Any]:
        """GET /v1/domains/{domain}/mtasts."""
        return self._client.request("GET", f"/v1/domains/{_safe_domain(domain)}/mtasts")

    def mtasts_set(self, domain: str, opts: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """PUT /v1/domains/{domain}/mtasts."""
        body: dict[str, Any] = {}
        if opts is not None:
            body.update(opts)
        body.update(kwargs)
        return self._client.request("PUT", f"/v1/domains/{_safe_domain(domain)}/mtasts", body=body)

    def mtasts_delete(self, domain: str) -> dict[str, Any]:
        """DELETE /v1/domains/{domain}/mtasts."""
        return self._client.request("DELETE", f"/v1/domains/{_safe_domain(domain)}/mtasts")


class EventsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/events (supports type, domain, recipient, message_uid, tag, limit, cursor)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/events{qs}")


class SuppressionsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/suppressions (supports search, limit, cursor)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/suppressions{qs}")

    def add(self, email: str, reason: str = "manual") -> dict[str, Any]:
        """POST /v1/suppressions."""
        clean = str(email or "").strip()
        if not clean:
            raise ValueError("Invalid email")
        return self._client.request("POST", "/v1/suppressions", body={"email": clean, "reason": reason or "manual"})

    def remove(self, email: str) -> dict[str, Any]:
        """DELETE /v1/suppressions/{email}."""
        return self._client.request("DELETE", f"/v1/suppressions/{_safe_path_segment(email, 'email')}")


class DmarcClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def reports(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/dmarc/reports (supports domain, days, limit)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/dmarc/reports{qs}")

    def shield_summary(self, domain: Optional[str] = None) -> dict[str, Any]:
        """GET /v1/shield/summary."""
        qs = _build_query({"domain": domain} if domain else None)
        return self._client.request("GET", f"/v1/shield/summary{qs}")

    def tlsrpt_reports(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/tlsrpt/reports (supports domain, limit)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/tlsrpt/reports{qs}")

    def deliverability_advisor(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/deliverability/advisor (supports domain, days)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/deliverability/advisor{qs}")

    def postmaster_stats(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/reputation/postmaster (supports domain, days)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/reputation/postmaster{qs}")

    def snds_stats(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/reputation/snds (supports days)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/reputation/snds{qs}")


class SettingsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def get_tracking(self) -> dict[str, Any]:
        """GET /v1/settings/tracking."""
        return self._client.request("GET", "/v1/settings/tracking")

    def update_tracking(self, opts: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """PATCH /v1/settings/tracking."""
        body: dict[str, Any] = {}
        if opts is not None:
            body.update(opts)
        body.update(kwargs)
        return self._client.request("PATCH", "/v1/settings/tracking", body=body)


class ReportsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def summary(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/reports/summary (supports days, domain)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/reports/summary{qs}")

    def charts(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/reports/charts (supports days, domain, tag)."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/reports/charts{qs}")


class TestingClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def audit(self, domain: str) -> dict[str, Any]:
        """POST /v1/testing/audit."""
        clean = urllib.parse.unquote(_safe_domain(domain))
        return self._client.request("POST", "/v1/testing/audit", body={"domain": clean})

    def validate_email(self, email: str, *, check_mx: bool = True, check_suppression: bool = True) -> dict[str, Any]:
        """POST /v1/validate."""
        return self._client.request(
            "POST",
            "/v1/validate",
            body={"email": email, "check_mx": check_mx, "check_suppression": check_suppression},
        )

    def validate_email_batch(self, emails: list[str], *, check_mx: bool = True, check_suppression: bool = True) -> dict[str, Any]:
        """POST /v1/validate/batch (up to 100 addresses)."""
        return self._client.request(
            "POST",
            "/v1/validate/batch",
            body={"emails": list(emails), "check_mx": check_mx, "check_suppression": check_suppression},
        )

    def run_placement_test(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/tests/placement."""
        body: dict[str, Any] = {}
        if params is not None:
            body.update(params)
        body.update(kwargs)
        return self._client.request("POST", "/v1/tests/placement", body=body)

    def list_placement_tests(self, params: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """GET /v1/tests/placement."""
        qs = _build_query(params, **kwargs)
        return self._client.request("GET", f"/v1/tests/placement{qs}")

    def get_placement_test(self, test_id: str, *, poll: bool = True) -> dict[str, Any]:
        """GET /v1/tests/placement/{id}."""
        seg = _safe_id(test_id, "test_id")
        qs = "" if poll else "?poll=0"
        return self._client.request("GET", f"/v1/tests/placement/{seg}{qs}")


class CredentialsClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/credentials."""
        return self._client.request("GET", "/v1/credentials")

    def create(self, opts: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> dict[str, Any]:
        """POST /v1/credentials."""
        body: dict[str, Any] = {}
        if opts is not None:
            for k, v in opts.items():
                if v is not None:
                    body[k] = v
        for k, v in kwargs.items():
            if v is not None:
                body[k] = v
        return self._client.request("POST", "/v1/credentials", body=body)

    def revoke(self, credential_id: Union[int, str]) -> dict[str, Any]:
        """DELETE /v1/credentials/{id}."""
        return self._client.request(
            "DELETE",
            f"/v1/credentials/{_safe_int_id(credential_id, 'credential id')}",
        )


class InboundClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/inbound."""
        return self._client.request("GET", "/v1/inbound")

    def set(self, domain: str, webhook_url: str, enabled: Optional[bool] = None) -> dict[str, Any]:
        """PUT /v1/inbound/{domain}."""
        body: dict[str, Any] = {"webhook_url": webhook_url}
        if enabled is not None:
            body["enabled"] = bool(enabled)
        return self._client.request("PUT", f"/v1/inbound/{_safe_domain(domain)}", body=body)

    def delete(self, domain: str) -> dict[str, Any]:
        """DELETE /v1/inbound/{domain}."""
        return self._client.request("DELETE", f"/v1/inbound/{_safe_domain(domain)}")


class TeamClient:
    def __init__(self, client: ImpulseMail) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """GET /v1/team."""
        return self._client.request("GET", "/v1/team")

    def invite(
        self,
        email: str,
        role: str,
        display_name: Optional[str] = None,
    ) -> dict[str, Any]:
        """POST /v1/team."""
        body: dict[str, Any] = {"email": email, "role": role}
        if display_name is not None and display_name != "":
            body["display_name"] = display_name
        return self._client.request("POST", "/v1/team", body=body)

    def update_role(self, member_id: Union[int, str], role: str) -> dict[str, Any]:
        """PATCH /v1/team/{id}."""
        return self._client.request(
            "PATCH",
            f"/v1/team/{_safe_int_id(member_id, 'team member id')}",
            body={"role": role},
        )

    def remove(self, member_id: Union[int, str]) -> dict[str, Any]:
        """DELETE /v1/team/{id}."""
        return self._client.request(
            "DELETE",
            f"/v1/team/{_safe_int_id(member_id, 'team member id')}",
        )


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
        self.webhooks = WebhooksClient(self)
        self.events = EventsClient(self)
        self.suppressions = SuppressionsClient(self)
        self.dmarc = DmarcClient(self)
        self.settings = SettingsClient(self)
        self.reports = ReportsClient(self)
        self.testing = TestingClient(self)
        self.credentials = CredentialsClient(self)
        self.inbound = InboundClient(self)
        self.team = TeamClient(self)

    def health(self) -> dict[str, Any]:
        """GET /healthz."""
        return self.request("GET", "/healthz")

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
