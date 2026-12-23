# `impulsemail` (Python 3.9+)

Official **zero-dependency** Python 3.9+ SDK (`v0.3.1`) for the full [ImpulseMail](https://impulsemail.io) 73-endpoint REST API (sending, scheduling, Domain Shield / Hosted MTA-STS / TLS-RPT, AI Deliverability Advisor & Google Postmaster / Microsoft SNDS, Pre-Send Validation & Placement Testing, Master Layouts / MJML Compiler / Preference Center, domains & BIMI, webhooks & delivery replay, events, suppressions, DMARC, tracking settings, reports, credentials, inbound routes, team RBAC, and health) plus constant-time HMAC-SHA256 webhook verification — built strictly on Python's standard library (`urllib`, `hmac`, `hashlib`, `json`). Defaults to `https://api.impulsemail.io` (override with `base_url` for self-hosted white-label ImpulseMail servers).

- **Website & Pricing:** [impulsemail.io](https://impulsemail.io) · [Compare vs. Postmark / SendGrid / Mailgun / SES](https://impulsemail.io/compare)
- **Framework Guide:** [Python, Django & FastAPI Integration](https://impulsemail.io/integrations/python-django)
- **Free Deliverability Tools:** [DNS Grader](https://impulsemail.io/tools/dns-check) · [BIMI SVG Converter](https://impulsemail.io/tools/bimi-converter) · [DMARC XML Viewer](https://impulsemail.io/tools/dmarc-viewer) · [SMTP Bounce Decoder](https://impulsemail.io/tools/smtp-codes)
- **Full Documentation:** [docs.impulsemail.io/developers/sdks](https://docs.impulsemail.io/developers/sdks)

## Install

```bash
pip install impulsemail
```

## Quickstart

```python
import os
from impulsemail import ImpulseMail

# Defaults to https://api.impulsemail.io automatically
client = ImpulseMail(api_key=os.environ["IMPULSEMAIL_API_KEY"])

sent = client.emails.send(
    from_="Acme <hello@example.com>",
    to="user@example.org",  # or "delivered@sink.test" in CI (0 quota burn)
    subject="Welcome aboard",
    stream="transactional",
    list_unsubscribe=False,
    html="<h1>Hello!</h1>",
    text="Hello!",
    tags={"campaign": "onboarding"},
    idempotency_key="welcome-user-42",
)
print(sent["message_uid"])
```

## API

- **Emails:** `client.emails.send(...)`, `batch(messages, idempotency_key=None)`, `get(message_uid)`, `cancel(message_uid)`, `resend(message_uid)`, `list_scheduled()`
- **Templates:** `client.templates.list()`, `get(slug)`, `save(slug, ...)`, `delete(slug)`
- **Domains & BIMI:** `client.domains.list()`, `create(domain, list_unsub_mode=None)`, `get(domain)`, `update(domain, ...)`, `delete(domain)`, `verify(domain)`, `audit(domain)`, `bimi_get(domain)`, `bimi_delete(domain)`
- **Webhooks:** `client.webhooks.list()`, `create(url, events=None)`, `get(id)`, `update(id, ...)`, `delete(id)`, `test(id, event_type=None)`, `list_deliveries(id, limit=None)`, `replay_delivery(delivery_id)`, `replay_event(id, event_uid)`, `verify(...)`, `verify_headers(...)`, `sign(...)`
- **Events:** `client.events.list(type=..., domain=..., recipient=..., message_uid=..., tag=..., limit=..., cursor=...)`
- **Suppressions:** `client.suppressions.list(search=..., limit=..., cursor=...)`, `add(email, reason="manual")`, `remove(email)`
- **DMARC:** `client.dmarc.reports(domain=..., days=..., limit=...)`
- **Settings:** `client.settings.get_tracking()`, `update_tracking(track_opens=..., track_clicks=..., tracking_domain=...)`
- **Reports:** `client.reports.summary(days=..., domain=...)`, `charts(days=..., domain=..., tag=...)`
- **Testing:** `client.testing.audit(domain)`
- **Credentials:** `client.credentials.list()`, `create(...)`, `revoke(id)`
- **Inbound:** `client.inbound.list()`, `set(domain, webhook_url, enabled=None)`, `delete(domain)`
- **Team:** `client.team.list()`, `invite(email, role, display_name=None)`, `update_role(id, role)`, `remove(id)`
- **Health:** `client.health()` (`GET /healthz`)

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```


## Django `EmailBackend` (Zero Extra Dependencies)

Use ImpulseMail over HTTPS directly from Django's built-in `send_mail()` and `EmailMultiAlternatives` without configuring SMTP:

```python
# settings.py
EMAIL_BACKEND = "impulsemail.django.EmailBackend"
IMPULSEMAIL_API_KEY = os.environ["IMPULSEMAIL_API_KEY"]
IMPULSEMAIL_STREAM = "transactional"
IMPULSEMAIL_LIST_UNSUBSCRIBE = False
```

Every sent message receives `message.impulsemail_message_uid` and `message.impulsemail_response`.
