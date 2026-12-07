from __future__ import annotations

from .client import (
    DomainsClient,
    EmailAttachment,
    EmailTag,
    EmailsClient,
    ImpulseMail,
    ImpulseMailClient,
    TemplatesClient,
)
from .exceptions import ImpulseMailError
from .webhooks import WebhooksClient, sign_webhook, verify_webhook, verify_webhook_headers

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DomainsClient",
    "EmailAttachment",
    "EmailTag",
    "EmailsClient",
    "ImpulseMail",
    "ImpulseMailClient",
    "ImpulseMailError",
    "TemplatesClient",
    "WebhooksClient",
    "sign_webhook",
    "verify_webhook",
    "verify_webhook_headers",
]
