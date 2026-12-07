# `impulsemail` (Python 3.9+)

Zero-dependency Python 3.9+ SDK for the ImpulseMail HTTP API and signed webhooks (stdlib only).

## Quickstart

```python
import os
from impulsemail import ImpulseMail

client = ImpulseMail(
    api_key=os.environ["IMPULSEMAIL_API_KEY"],
    base_url=os.environ.get("IMPULSEMAIL_BASE_URL", "https://mail.example.com"),
)

sent = client.emails.send(
    from_="Acme <hello@example.com>",
    to="user@example.org",
    subject="Welcome aboard",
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
