"""Native Django EmailBackend for ImpulseMail HTTP API (zero extra dependencies).

Configure in Django ``settings.py``::

    EMAIL_BACKEND = "impulsemail.django.EmailBackend"
    IMPULSEMAIL_API_KEY = os.environ["IMPULSEMAIL_API_KEY"]
    # Optional:
    # IMPULSEMAIL_BASE_URL = "https://api.impulsemail.io"
    # IMPULSEMAIL_STREAM = "transactional"
    # IMPULSEMAIL_LIST_UNSUBSCRIBE = False
    # IMPULSEMAIL_TIMEOUT = 30.0
    # IMPULSEMAIL_TAGS = {"app": "web"}
"""

from __future__ import annotations

import base64
from email.mime.base import MIMEBase
from typing import Any, Iterable, Mapping, Optional

from .client import ImpulseMail

try:
    from django.conf import settings as _django_settings  # type: ignore[import-not-found]
    from django.core.mail.backends.base import BaseEmailBackend  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - Django is optional at import time
    _django_settings = None

    class BaseEmailBackend:  # type: ignore[no-redef]
        def __init__(self, fail_silently: bool = False, **kwargs: Any) -> None:
            self.fail_silently = fail_silently

        def open(self) -> Optional[bool]:
            return None

        def close(self) -> None:
            return None

        def __enter__(self) -> "BaseEmailBackend":
            self.open()
            return self

        def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
            self.close()


def _get_setting(name: str, default: Any = None) -> Any:
    if _django_settings is None:
        return default
    try:
        return getattr(_django_settings, name, default)
    except Exception:
        return default


def _encode_attachment(att: Any) -> Optional[dict[str, Any]]:
    if isinstance(att, MIMEBase):
        filename = att.get_filename() or "attachment"
        payload = att.get_payload(decode=True)
        if payload is None:
            raw = att.get_payload()
            payload = raw.encode("utf-8") if isinstance(raw, str) else b""
        content_type = att.get_content_type() or "application/octet-stream"
        disposition = (att.get_content_disposition() or "attachment").lower()
        cid = att.get("Content-ID")
        out: dict[str, Any] = {
            "filename": filename,
            "content": base64.b64encode(payload).decode("ascii"),
            "content_type": content_type,
            "disposition": "inline" if disposition == "inline" else "attachment",
        }
        if cid:
            out["content_id"] = str(cid).strip().strip("<>")
        return out

    if isinstance(att, tuple) and len(att) >= 2:
        filename = str(att[0] or "attachment")
        raw_content = att[1]
        mimetype = str(att[2]) if len(att) >= 3 and att[2] else "application/octet-stream"
        if isinstance(raw_content, bytes):
            raw_bytes = raw_content
        elif isinstance(raw_content, bytearray):
            raw_bytes = bytes(raw_content)
        else:
            raw_bytes = str(raw_content).encode("utf-8")
        return {
            "filename": filename,
            "content": base64.b64encode(raw_bytes).decode("ascii"),
            "content_type": mimetype,
            "disposition": "attachment",
        }

    return None


class EmailBackend(BaseEmailBackend):
    """Django EmailBackend backed by ImpulseMail ``POST /v1/send``."""

    def __init__(
        self,
        fail_silently: bool = False,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        stream: Optional[str] = None,
        list_unsubscribe: Optional[bool] = None,
        tags: Optional[Mapping[str, str]] = None,
        allow_insecure_http: bool = False,
        client: Optional[ImpulseMail] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(fail_silently=fail_silently, **kwargs)
        self._api_key = api_key if api_key is not None else _get_setting("IMPULSEMAIL_API_KEY")
        self._base_url = base_url if base_url is not None else _get_setting("IMPULSEMAIL_BASE_URL")
        self._timeout = timeout if timeout is not None else _get_setting("IMPULSEMAIL_TIMEOUT")
        self._stream = stream if stream is not None else _get_setting("IMPULSEMAIL_STREAM")
        self._list_unsubscribe = (
            list_unsubscribe
            if list_unsubscribe is not None
            else _get_setting("IMPULSEMAIL_LIST_UNSUBSCRIBE")
        )
        default_tags = tags if tags is not None else _get_setting("IMPULSEMAIL_TAGS")
        self._default_tags: Optional[dict[str, str]] = dict(default_tags) if default_tags else None
        self._allow_insecure_http = allow_insecure_http
        self._client: Optional[ImpulseMail] = client

    def _get_client(self) -> ImpulseMail:
        if self._client is None:
            self._client = ImpulseMail(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                allow_insecure_http=self._allow_insecure_http,
            )
        return self._client

    def _build_payload(self, message: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "from": getattr(message, "from_email", None) or _get_setting("DEFAULT_FROM_EMAIL", ""),
            "to": list(getattr(message, "to", None) or []),
            "subject": getattr(message, "subject", "") or "",
        }
        cc = list(getattr(message, "cc", None) or [])
        if cc:
            payload["cc"] = cc
        bcc = list(getattr(message, "bcc", None) or [])
        if bcc:
            payload["bcc"] = bcc
        reply_to = list(getattr(message, "reply_to", None) or [])
        if reply_to:
            payload["reply_to"] = reply_to[0]

        content_subtype = getattr(message, "content_subtype", "plain")
        body = getattr(message, "body", "") or ""
        if content_subtype == "html":
            payload["html"] = body
        else:
            payload["text"] = body

        for alt_content, alt_mimetype in getattr(message, "alternatives", None) or []:
            if str(alt_mimetype).lower() == "text/html" and "html" not in payload:
                payload["html"] = alt_content
            elif str(alt_mimetype).lower() == "text/plain" and "text" not in payload:
                payload["text"] = alt_content

        extra_headers = dict(getattr(message, "extra_headers", None) or {})
        if extra_headers:
            # Strip standard headers handled directly by API fields
            filtered = {
                str(k): str(v)
                for k, v in extra_headers.items()
                if str(k).lower() not in {"from", "to", "cc", "bcc", "reply-to", "subject"}
            }
            if filtered:
                payload["headers"] = filtered

        attachments = []
        for att in getattr(message, "attachments", None) or []:
            encoded = _encode_attachment(att)
            if encoded is not None:
                attachments.append(encoded)
        if attachments:
            payload["attachments"] = attachments

        stream = getattr(message, "impulsemail_stream", None) or self._stream
        if stream:
            payload["stream"] = stream

        list_unsub = getattr(message, "impulsemail_list_unsubscribe", None)
        if list_unsub is None:
            list_unsub = self._list_unsubscribe
        if list_unsub is not None:
            payload["list_unsubscribe"] = bool(list_unsub)

        merged_tags: dict[str, str] = {}
        if self._default_tags:
            merged_tags.update(self._default_tags)
        msg_tags = getattr(message, "impulsemail_tags", None)
        if isinstance(msg_tags, Mapping):
            merged_tags.update({str(k): str(v) for k, v in msg_tags.items()})
        if merged_tags:
            payload["tags"] = merged_tags

        template_slug = getattr(message, "impulsemail_template_slug", None)
        if template_slug:
            payload["template_slug"] = template_slug
        template_vars = getattr(message, "impulsemail_template_vars", None)
        if isinstance(template_vars, Mapping):
            payload["template_vars"] = dict(template_vars)

        send_at = getattr(message, "impulsemail_send_at", None)
        if send_at:
            payload["send_at"] = send_at

        return payload

    def send_messages(self, email_messages: Iterable[Any]) -> int:
        if not email_messages:
            return 0
        sent_count = 0
        client = self._get_client()
        for message in email_messages:
            if not getattr(message, "to", None) and not getattr(message, "cc", None) and not getattr(message, "bcc", None):
                continue
            try:
                payload = self._build_payload(message)
                idem = getattr(message, "impulsemail_idempotency_key", None)
                response = client.emails.send(payload, idempotency_key=idem)
                try:
                    setattr(message, "impulsemail_response", response)
                    setattr(message, "impulsemail_message_uid", response.get("message_uid"))
                except Exception:
                    pass
                sent_count += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent_count


__all__ = ["EmailBackend"]
