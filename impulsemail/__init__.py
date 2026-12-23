from __future__ import annotations

from .client import (
    CredentialsClient,
    DmarcClient,
    DomainsClient,
    EmailAttachment,
    EmailTag,
    EmailsClient,
    EventsClient,
    ImpulseMail,
    ImpulseMailClient,
    InboundClient,
    ReportsClient,
    SettingsClient,
    SuppressionsClient,
    TeamClient,
    TemplatesClient,
    TestingClient,
)
from .exceptions import ImpulseMailError
from .webhooks import WebhooksClient, sign_webhook, verify_webhook, verify_webhook_headers

__version__ = "0.3.1"

__all__ = [
    "__version__",
    "CredentialsClient",
    "DmarcClient",
    "DomainsClient",
    "EmailAttachment",
    "EmailTag",
    "EmailsClient",
    "EventsClient",
    "ImpulseMail",
    "ImpulseMailClient",
    "ImpulseMailError",
    "InboundClient",
    "ReportsClient",
    "SettingsClient",
    "SuppressionsClient",
    "TeamClient",
    "TemplatesClient",
    "TestingClient",
    "WebhooksClient",
    "sign_webhook",
    "verify_webhook",
    "verify_webhook_headers",
]
