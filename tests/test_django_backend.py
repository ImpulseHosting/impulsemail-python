from __future__ import annotations

import base64
import json
import sys
import threading
import unittest
from email.mime.text import MIMEText
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from impulsemail.django import EmailBackend


class _State:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.fail_next = False


class DjangoBackendTest(unittest.TestCase):
    server: ThreadingHTTPServer
    thread: threading.Thread
    state: _State
    base_url: str

    @classmethod
    def setUpClass(cls) -> None:
        state = _State()
        cls.state = state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                state.requests.append(
                    {
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": json.loads(raw),
                    }
                )
                if state.fail_next:
                    state.fail_next = False
                    out = json.dumps({"error": "domain_not_verified", "detail": "Verify domain"}).encode("utf-8")
                    self.send_response(403)
                else:
                    out = json.dumps({"message_uid": f"m_dj_{len(state.requests)}", "accepted": 1, "suppressed": []}).encode("utf-8")
                    self.send_response(202)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = cls.server.server_address
        cls.base_url = f"http://{host}:{port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        self.state.requests.clear()
        self.state.fail_next = False

    def test_send_multialternative_with_attachments_and_tags(self) -> None:
        backend = EmailBackend(
            api_key="imk_django",
            base_url=self.base_url,
            stream="transactional",
            list_unsubscribe=False,
            tags={"app": "django-web"},
        )
        mime_part = MIMEText("inline note", "plain")
        mime_part.add_header("Content-Disposition", "attachment", filename="note.txt")

        msg = SimpleNamespace(
            from_email="Acme <hello@example.com>",
            to=["user@example.org"],
            cc=["cc@example.org"],
            bcc=["bcc@example.org"],
            reply_to=["support@example.com"],
            subject="Reset password",
            body="Reset link: https://example.com/reset",
            content_subtype="plain",
            alternatives=[("<p>Reset link</p>", "text/html")],
            extra_headers={"X-Request-ID": "req-99", "From": "ignored@example.com"},
            attachments=[("invoice.pdf", b"%PDF-1.4", "application/pdf"), mime_part],
            impulsemail_tags={"flow": "auth"},
            impulsemail_idempotency_key="dj-reset-99",
        )

        sent = backend.send_messages([msg])
        self.assertEqual(sent, 1)
        self.assertEqual(msg.impulsemail_message_uid, "m_dj_1")

        req = self.state.requests[0]
        self.assertEqual(req["path"], "/v1/send")
        self.assertEqual(req["headers"]["idempotency-key"], "dj-reset-99")
        body = req["body"]
        self.assertEqual(body["from"], "Acme <hello@example.com>")
        self.assertEqual(body["to"], ["user@example.org"])
        self.assertEqual(body["reply_to"], "support@example.com")
        self.assertEqual(body["text"], "Reset link: https://example.com/reset")
        self.assertEqual(body["html"], "<p>Reset link</p>")
        self.assertEqual(body["stream"], "transactional")
        self.assertFalse(body["list_unsubscribe"])
        self.assertEqual(body["headers"], {"X-Request-ID": "req-99"})
        self.assertEqual(len(body["attachments"]), 2)
        self.assertEqual(body["attachments"][0]["filename"], "invoice.pdf")
        self.assertEqual(base64.b64decode(body["attachments"][0]["content"]), b"%PDF-1.4")
        self.assertEqual(body["attachments"][1]["filename"], "note.txt")
        self.assertEqual(
            body["tags"],
            [{"name": "app", "value": "django-web"}, {"name": "flow", "value": "auth"}],
        )

    def test_fail_silently_controls_exceptions(self) -> None:
        self.state.fail_next = True
        msg = SimpleNamespace(
            from_email="hello@example.com",
            to=["u@example.org"],
            subject="Hi",
            body="Body",
        )
        silent_backend = EmailBackend(api_key="imk_django", base_url=self.base_url, fail_silently=True)
        self.assertEqual(silent_backend.send_messages([msg]), 0)

        self.state.fail_next = True
        loud_backend = EmailBackend(api_key="imk_django", base_url=self.base_url, fail_silently=False)
        with self.assertRaises(Exception):
            loud_backend.send_messages([msg])


if __name__ == "__main__":
    unittest.main()
