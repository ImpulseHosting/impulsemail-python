from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from impulsemail import (
    EmailAttachment,
    EmailTag,
    ImpulseMail,
    ImpulseMailError,
    sign_webhook,
    verify_webhook,
    verify_webhook_headers,
)


class _MockState:
    def __init__(self) -> None:
        self.last_request: Optional[dict[str, Any]] = None
        self.next_response: Optional[dict[str, Any]] = None


class ClientTest(unittest.TestCase):
    server: ThreadingHTTPServer
    thread: threading.Thread
    state: _MockState
    base_url: str

    @classmethod
    def setUpClass(cls) -> None:
        state = _MockState()
        cls.state = state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length).decode("utf-8") if length else ""
                parsed = None
                if raw:
                    try:
                        parsed = json.loads(raw)
                    except ValueError:
                        parsed = raw

                state.last_request = {
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "raw_body": raw,
                    "body": parsed,
                }

                if state.next_response is not None:
                    custom = state.next_response
                    state.next_response = None
                    if custom.get("delay"):
                        time.sleep(custom["delay"])
                    self._reply(custom["status"], custom["body"], custom.get("headers"))
                    return

                if self.command == "POST" and self.path == "/v1/send":
                    return self._reply(202, {"message_uid": "m_py_01", "accepted": 1, "suppressed": []})
                if self.command == "POST" and self.path == "/v1/send/batch":
                    return self._reply(
                        202,
                        {
                            "results": [
                                {"index": 0, "status": 202, "message_uid": "m_b1", "accepted": 1, "suppressed": []},
                                {"index": 1, "status": 202, "message_uid": "m_b2", "accepted": 1, "suppressed": []},
                            ],
                            "accepted": 2,
                            "failed": 0,
                        },
                    )
                if self.command == "GET" and self.path == "/v1/messages/m_py_01":
                    return self._reply(
                        200,
                        {
                            "message_uid": "m_py_01",
                            "events": [{"type": "delivered", "ts": "2026-12-06T12:00:00Z"}],
                        },
                    )
                if self.command == "DELETE" and self.path == "/v1/messages/m_py_01/schedule":
                    return self._reply(200, {"message_uid": "m_py_01", "status": "cancelled"})
                if self.command == "POST" and self.path == "/v1/messages/m_py_01/resend":
                    return self._reply(
                        202,
                        {"message_uid": "m_py_02", "resent_from": "m_py_01", "accepted": 1, "suppressed": []},
                    )
                if self.command == "GET" and self.path == "/v1/templates":
                    return self._reply(200, {"templates": [{"slug": "welcome", "name": "Welcome"}], "total": 1})
                if self.command == "GET" and self.path == "/v1/templates/welcome":
                    return self._reply(
                        200,
                        {
                            "slug": "welcome",
                            "name": "Welcome",
                            "subject": "Hi {{name}}",
                            "html": "<p>Hi</p>",
                            "text": "Hi",
                            "updated_at": "2026-12-06T00:00:00Z",
                        },
                    )
                if self.command == "POST" and self.path == "/v1/templates":
                    return self._reply(201, {**parsed, "updated_at": "2026-12-06T00:00:00Z"})
                if self.command == "DELETE" and self.path == "/v1/templates/welcome":
                    return self._reply(200, {"slug": "welcome", "deleted": True})
                if self.command == "GET" and self.path == "/v1/domains":
                    return self._reply(
                        200,
                        {"domains": [{"domain": "example.com", "status": "verified", "verified": True}], "total": 1},
                    )
                self._reply(404, {"error": "not_found"})

            def _reply(
                self,
                status: int,
                body: Any,
                extra_headers: Optional[dict[str, str]] = None,
            ) -> None:
                raw_out = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
                self.send_response(status)
                hdrs = {"Content-Type": "application/json", **(extra_headers or {})}
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw_out)))
                self.end_headers()
                self.wfile.write(raw_out)

            do_GET = _handle
            do_POST = _handle
            do_DELETE = _handle

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = cls.server.server_address
        cls.base_url = f"http://{host}:{port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_constructor_validation_and_env_fallback(self) -> None:
        prev_key = os.environ.pop("IMPULSEMAIL_API_KEY", None)
        prev_url = os.environ.pop("IMPULSEMAIL_BASE_URL", None)
        try:
            with self.assertRaises(ValueError):
                ImpulseMail(base_url=self.base_url)
            default_client = ImpulseMail(api_key="imk_only")
            self.assertEqual(default_client._base_url, "https://api.impulsemail.io")

            os.environ["IMPULSEMAIL_API_KEY"] = "imk_env"
            os.environ["IMPULSEMAIL_BASE_URL"] = f"{self.base_url}/v1/"
            client = ImpulseMail()
            doms = client.domains.list()
            self.assertEqual(doms["domains"][0]["domain"], "example.com")
            self.assertEqual(self.state.last_request["path"], "/v1/domains")
            self.assertEqual(self.state.last_request["headers"]["authorization"], "Bearer imk_env")
        finally:
            os.environ.pop("IMPULSEMAIL_API_KEY", None)
            os.environ.pop("IMPULSEMAIL_BASE_URL", None)
            if prev_key is not None:
                os.environ["IMPULSEMAIL_API_KEY"] = prev_key
            if prev_url is not None:
                os.environ["IMPULSEMAIL_BASE_URL"] = prev_url

    def test_send_with_map_tags_attachments_and_idempotency(self) -> None:
        client = ImpulseMail("imk_py", self.base_url)
        res = client.emails.send(
            from_="Acme <hello@example.com>",
            to=["u1@example.org", "u2@example.org"],
            cc="cc@example.org",
            bcc="bcc@example.org",
            reply_to="reply@example.com",
            subject="Hello",
            html="<p>Hi</p>",
            text="Hi",
            headers={"X-Trace": "abc"},
            attachments=[
                EmailAttachment(
                    filename="doc.txt",
                    content=base64.b64encode(b"ok").decode("ascii"),
                    content_type="text/plain",
                )
            ],
            tags={"campaign": "welcome", "tier": "pro"},
            stream="transactional",
            send_at="2026-12-08T12:00:00Z",
            template_id="welcome",
            template_vars={"name": "Ada"},
            idempotency_key="py-idem-1",
        )

        self.assertEqual(res["message_uid"], "m_py_01")
        req = self.state.last_request
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["path"], "/v1/send")
        self.assertEqual(req["headers"]["idempotency-key"], "py-idem-1")
        self.assertNotIn("idempotency_key", req["body"])
        self.assertEqual(
            req["body"]["tags"],
            [{"name": "campaign", "value": "welcome"}, {"name": "tier", "value": "pro"}],
        )
        self.assertEqual(req["body"]["attachments"][0]["filename"], "doc.txt")

    def test_send_with_list_tags_and_batch(self) -> None:
        client = ImpulseMail("imk_py", self.base_url)
        client.emails.send(
            {
                "from": "hello@example.com",
                "to": "u@example.org",
                "subject": "Hi",
                "text": "Yo",
                "tags": [EmailTag("kind", "otp")],
            }
        )
        self.assertEqual(self.state.last_request["body"]["tags"], [{"name": "kind", "value": "otp"}])

        batch = client.emails.batch(
            [
                {
                    "from": "hello@example.com",
                    "to": "a@example.org",
                    "subject": "1",
                    "text": "1",
                    "tags": {"seq": "1"},
                    "idempotency_key": "item-1",
                },
                {"from": "hello@example.com", "to": "b@example.org", "subject": "2", "text": "2"},
            ],
            idempotency_key="batch-key-1",
        )
        self.assertEqual(batch["accepted"], 2)
        self.assertEqual(self.state.last_request["headers"]["idempotency-key"], "batch-key-1")
        self.assertEqual(self.state.last_request["body"]["messages"][0]["idempotency_key"], "item-1")
        self.assertEqual(self.state.last_request["body"]["messages"][0]["tags"], [{"name": "seq", "value": "1"}])

    def test_get_cancel_resend_templates_and_domains(self) -> None:
        client = ImpulseMail("imk_py", self.base_url)

        msg = client.emails.get("m_py_01")
        self.assertEqual(msg["events"][0]["type"], "delivered")

        cancelled = client.emails.cancel("m_py_01")
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/messages/m_py_01/schedule")

        resent = client.emails.resend("m_py_01")
        self.assertEqual(resent["message_uid"], "m_py_02")

        listed = client.templates.list()
        self.assertEqual(listed["total"], 1)

        tpl = client.templates.get("welcome")
        self.assertEqual(tpl["slug"], "welcome")

        saved = client.templates.save("welcome", name="Welcome", subject="Hi", html="<p>Hi</p>")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(self.state.last_request["path"], "/v1/templates")
        self.assertEqual(saved["slug"], "welcome")

        deleted = client.templates.delete("welcome")
        self.assertTrue(deleted["deleted"])

        doms = client.domains.list()
        self.assertEqual(doms["domains"][0]["domain"], "example.com")

    def test_error_handling_and_timeout(self) -> None:
        client = ImpulseMail("imk_py", self.base_url, timeout_ms=100)

        self.state.next_response = {
            "status": 429,
            "headers": {"Retry-After": "90"},
            "body": {"error": "quota_exceeded", "detail": "cap reached"},
        }
        with self.assertRaises(ImpulseMailError) as ctx:
            client.domains.list()
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertEqual(ctx.exception.error_code, "quota_exceeded")
        self.assertEqual(ctx.exception.detail, "cap reached")
        self.assertEqual(ctx.exception.retry_after, 90)

        self.state.next_response = {
            "status": 502,
            "headers": {"Content-Type": "text/plain"},
            "body": "Bad Gateway",
        }
        with self.assertRaises(ImpulseMailError) as ctx2:
            client.domains.list()
        self.assertEqual(ctx2.exception.status_code, 502)
        self.assertEqual(ctx2.exception.error_code, "http_502")
        self.assertEqual(ctx2.exception.detail, "Bad Gateway")

        self.state.next_response = {
            "status": 200,
            "delay": 0.25,
            "body": {"domains": []},
        }
        with self.assertRaises(ImpulseMailError) as ctx3:
            client.domains.list()
        self.assertEqual(ctx3.exception.error_code, "timeout")

    def test_webhook_verification(self) -> None:
        secret = "whsec_py_secret"
        raw_body = b'{"event_uid":"ev_1","type":"delivered"}'
        now = 1765000000
        sig = sign_webhook(raw_body, now, secret)

        self.assertTrue(sig.startswith("sha256="))
        self.assertEqual(len(sig), 71)
        self.assertTrue(verify_webhook(raw_body, str(now), sig, secret, 300, now=now + 10))
        self.assertTrue(verify_webhook(raw_body.decode("utf-8"), now, sig, secret, 300, now=now))
        self.assertFalse(verify_webhook(raw_body, now, "sha256=" + "0" * 64, secret, 300, now=now))
        self.assertFalse(verify_webhook(raw_body + b" ", now, sig, secret, 300, now=now))
        self.assertFalse(verify_webhook(raw_body, now, sig, secret, 300, now=now + 301))
        self.assertFalse(verify_webhook(raw_body, "bad", sig, secret, 300, now=now))
        self.assertFalse(verify_webhook(raw_body, now, sig, "", 300, now=now))

        self.assertTrue(
            verify_webhook_headers(
                raw_body,
                {"X-Impulse-Timestamp": str(now), "x-impulse-signature": sig},
                secret,
                300,
                now=now,
            )
        )

        client = ImpulseMail("imk_py", self.base_url)
        self.assertTrue(client.webhooks.verify(raw_body, now, sig, secret, 300, now=now))
        self.assertTrue(client.webhooks.verify(raw_body, now, f"  {sig}  ", secret, 300, now=now))
        # NaN, Infinity, -Infinity, bool, and <=0 tolerances must be rejected fail-closed
        for bad_tol in (float("nan"), float("inf"), float("-inf"), 0, -5, True, False):
            self.assertFalse(
                verify_webhook(raw_body, now, sig, secret, bad_tol, now=now),
                f"expected tolerance {bad_tol!r} to be rejected",
            )

    def test_empty_hostname_and_invalid_json_handling(self) -> None:
        with self.assertRaises(ValueError):
            ImpulseMail("imk_py", "https:///v1")
        with self.assertRaises(ValueError):
            ImpulseMail("imk_py", "not-a-url")

        client = ImpulseMail("imk_py", self.base_url)
        self.state.next_response = {
            "status": 200,
            "headers": {"Content-Type": "text/html"},
            "body": "<html>not json</html>",
        }
        with self.assertRaises(ImpulseMailError) as ctx:
            client.domains.list()
        self.assertEqual(ctx.exception.error_code, "invalid_json")


if __name__ == "__main__":
    unittest.main()
