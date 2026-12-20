# `impulsemail` (Python 3.9+)

Official **zero-dependency** Python 3.9+ SDK for the [ImpulseMail](https://impulsemail.io) transactional email REST API (11 sending, scheduling, template, and domain endpoints) and HMAC-SHA256 signed webhooks — built strictly on Python's standard library (`urllib`, `hmac`, `hashlib`, `json`). Defaults to `https://api.impulsemail.io` (override with `base_url` for self-hosted white-label ImpulseMail servers).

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

- `client.emails.send(params)` — `POST /v1/send`
- `client.emails.batch(messages, idempotency_key=None)` — `POST /v1/send/batch`
- `client.emails.get(message_uid)` — `GET /v1/messages/{message_uid}`
- `client.emails.cancel(message_uid)` — `DELETE /v1/messages/{message_uid}/schedule`
- `client.emails.resend(message_uid)` — `POST /v1/messages/{message_uid}/resend`
- `client.emails.list_scheduled()` — `GET /v1/scheduled`
- `client.templates.list()` — `GET /v1/templates`
- `client.templates.get(slug)` — `GET /v1/templates/{slug}`
- `client.templates.save(slug, params)` — `POST /v1/templates`
- `client.templates.delete(slug)` — `DELETE /v1/templates/{slug}`
- `client.domains.list()` — `GET /v1/domains`
- `client.webhooks.verify(raw_body, timestamp, signature, secret, tolerance_seconds=300)`

## Tests

```bash
python3 -m unittest discover -s tests
```
