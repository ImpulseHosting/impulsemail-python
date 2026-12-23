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
                if self.command == "POST" and self.path == "/v1/domains":
                    return self._reply(201, {"domain": parsed["domain"], "list_unsub_mode": parsed.get("list_unsub_mode", "off"), "verified": False})
                if self.command == "GET" and self.path == "/v1/domains/example.com":
                    return self._reply(200, {"domain": "example.com", "status": "verified", "verified": True})
                if self.command == "PATCH" and self.path == "/v1/domains/example.com":
                    return self._reply(200, {"domain": "example.com", **parsed})
                if self.command == "DELETE" and self.path == "/v1/domains/example.com":
                    return self._reply(200, {"domain": "example.com", "deleted": True})
                if self.command == "POST" and self.path == "/v1/domains/example.com/verify":
                    return self._reply(200, {"domain": "example.com", "verified": True})
                if self.command == "GET" and self.path == "/v1/domains/example.com/audit":
                    return self._reply(200, {"domain": "example.com", "audit": {"score": 95}})
                if self.command == "GET" and self.path == "/v1/domains/example.com/bimi":
                    return self._reply(200, {"domain": "example.com", "enabled": True})
                if self.command == "DELETE" and self.path == "/v1/domains/example.com/bimi":
                    return self._reply(200, {"domain": "example.com", "deleted": True})
                if self.command == "GET" and self.path == "/v1/webhooks":
                    return self._reply(200, {"webhooks": [{"id": 7, "url": "https://hooks.example.com/ev", "events": ["delivered"]}], "total": 1})
                if self.command == "POST" and self.path == "/v1/webhooks":
                    return self._reply(201, {"id": 7, "url": parsed["url"], "events": parsed.get("events", []), "secret": "whsec_new"})
                if self.command == "GET" and self.path == "/v1/webhooks/7":
                    return self._reply(200, {"id": 7, "url": "https://hooks.example.com/ev", "events": ["delivered"]})
                if self.command == "PATCH" and self.path == "/v1/webhooks/7":
                    return self._reply(200, {"id": 7, **parsed})
                if self.command == "DELETE" and self.path == "/v1/webhooks/7":
                    return self._reply(200, {"id": 7, "deleted": True})
                if self.command == "POST" and self.path == "/v1/webhooks/7/test":
                    return self._reply(200, {"id": 7, "delivered": True, "status_code": 200})
                if self.command == "GET" and self.path.startswith("/v1/webhooks/7/deliveries"):
                    return self._reply(200, {"deliveries": [{"id": 91, "webhook_id": 7, "event_type": "delivered", "status_code": 200, "ok": True}], "total": 1})
                if self.command == "POST" and self.path == "/v1/webhooks/deliveries/91/replay":
                    return self._reply(200, {"ok": True, "delivered": True, "delivery_id": 92})
                if self.command == "POST" and self.path == "/v1/webhooks/7/replay-event":
                    return self._reply(200, {"ok": True, "delivered": True})
                if self.command == "GET" and self.path.startswith("/v1/events"):
                    return self._reply(200, {"events": [{"event_uid": "ev_1", "type": "bounced"}], "cursor": 0})
                if self.command == "GET" and self.path.startswith("/v1/suppressions"):
                    return self._reply(200, {"suppressions": [{"email": "bad@example.org", "reason": "manual"}], "total": 1})
                if self.command == "POST" and self.path == "/v1/suppressions":
                    return self._reply(201, {"email": parsed["email"], "reason": parsed["reason"], "suppressed": True})
                if self.command == "DELETE" and self.path == "/v1/suppressions/bad%40example.org":
                    return self._reply(200, {"email": "bad@example.org", "deleted": True})
                if self.command == "GET" and self.path.startswith("/v1/dmarc/reports"):
                    return self._reply(200, {"total_reports": 3, "summary": {"pass_rate": 99.5}})
                if self.command == "GET" and self.path == "/v1/settings/tracking":
                    return self._reply(200, {"track_opens": True, "track_clicks": False, "tracking_domain": "track.example.com"})
                if self.command == "PATCH" and self.path == "/v1/settings/tracking":
                    return self._reply(200, {"track_opens": parsed.get("track_opens", True), "track_clicks": parsed.get("track_clicks", True), "tracking_domain": parsed.get("tracking_domain")})
                if self.command == "GET" and self.path.startswith("/v1/reports/summary"):
                    return self._reply(200, {"days": 30, "totals": {"accepted": 100, "delivered": 98}})
                if self.command == "GET" and self.path.startswith("/v1/reports/charts"):
                    return self._reply(200, {"days": 7, "series": [{"date": "2026-12-20", "delivered": 42}]})
                if self.command == "POST" and self.path == "/v1/testing/audit":
                    return self._reply(200, {"domain": parsed["domain"], "score": 92})
                if self.command == "GET" and self.path == "/v1/credentials":
                    return self._reply(200, {"credentials": [{"id": 12, "kind": "api", "scope": "full", "label": "CI"}], "total": 1})
                if self.command == "POST" and self.path == "/v1/credentials":
                    return self._reply(201, {"id": 13, **parsed, "secret": "imk_new_secret"})
                if self.command == "DELETE" and self.path == "/v1/credentials/13":
                    return self._reply(200, {"id": 13, "revoked": True})
                if self.command == "GET" and self.path == "/v1/inbound":
                    return self._reply(200, {"routes": [{"domain": "example.com", "webhook_url": "https://hooks.example.com/in", "enabled": True}], "total": 1})
                if self.command == "PUT" and self.path == "/v1/inbound/example.com":
                    return self._reply(200, {"domain": "example.com", "webhook_url": parsed["webhook_url"], "enabled": parsed.get("enabled", True)})
                if self.command == "DELETE" and self.path == "/v1/inbound/example.com":
                    return self._reply(200, {"domain": "example.com", "deleted": True})
                if self.command == "GET" and self.path == "/v1/team":
                    return self._reply(200, {"members": [{"id": 5, "email": "dev@example.com", "role": "developer"}], "total": 1})
                if self.command == "POST" and self.path == "/v1/team":
                    return self._reply(201, {"id": 6, "email": parsed["email"], "role": parsed["role"], "display_name": parsed.get("display_name")})
                if self.command == "PATCH" and self.path == "/v1/team/6":
                    return self._reply(200, {"id": 6, "email": "new@example.com", "role": parsed["role"]})
                if self.command == "DELETE" and self.path == "/v1/team/6":
                    return self._reply(200, {"id": 6, "removed": True})
                if self.command == "GET" and self.path == "/healthz":
                    return self._reply(200, {"ok": True, "status": "healthy"})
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
            do_PUT = _handle
            do_PATCH = _handle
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

    def test_full_v1_1_api_parity_and_user_agent(self) -> None:
        import impulsemail

        self.assertEqual(impulsemail.__version__, "0.3.2")
        client = ImpulseMail("imk_full_py", self.base_url)

        # Domains
        created = client.domains.create("Example.COM.", "oneclick")
        self.assertEqual(self.state.last_request["headers"]["user-agent"], "impulsemail-python/0.3.2")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(self.state.last_request["body"], {"domain": "example.com", "list_unsub_mode": "oneclick"})
        self.assertEqual(created["domain"], "example.com")

        got = client.domains.get("example.com")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com")
        self.assertTrue(got["verified"])

        upd = client.domains.update("example.com", list_unsub_mode="mailto", is_default=True)
        self.assertEqual(self.state.last_request["method"], "PATCH")
        self.assertEqual(self.state.last_request["body"], {"list_unsub_mode": "mailto", "is_default": True})
        self.assertTrue(upd["is_default"])

        ver = client.domains.verify("example.com")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com/verify")
        self.assertTrue(ver["verified"])

        aud = client.domains.audit("example.com")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com/audit")
        self.assertEqual(aud["audit"]["score"], 95)

        bimi = client.domains.bimi_get("example.com")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com/bimi")
        self.assertTrue(bimi["enabled"])

        bimi_del = client.domains.bimi_delete("example.com")
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com/bimi")
        self.assertTrue(bimi_del["deleted"])

        dom_del = client.domains.delete("example.com")
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/domains/example.com")
        self.assertTrue(dom_del["deleted"])

        # Webhooks
        whs = client.webhooks.list()
        self.assertEqual(len(whs["webhooks"]), 1)

        wh_new = client.webhooks.create("https://hooks.example.com/ev", ["delivered", "bounced"])
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(wh_new["secret"], "whsec_new")

        wh_get = client.webhooks.get(7)
        self.assertEqual(self.state.last_request["path"], "/v1/webhooks/7")
        self.assertEqual(wh_get["id"], 7)

        wh_upd = client.webhooks.update(7, events=["bounced"])
        self.assertEqual(self.state.last_request["method"], "PATCH")
        self.assertEqual(wh_upd["events"], ["bounced"])

        wh_test = client.webhooks.test(7, "delivered")
        self.assertEqual(self.state.last_request["path"], "/v1/webhooks/7/test")
        self.assertEqual(self.state.last_request["body"], {"event_type": "delivered"})
        self.assertTrue(wh_test["delivered"])

        wh_dels = client.webhooks.list_deliveries(7, limit=25)
        self.assertEqual(self.state.last_request["path"], "/v1/webhooks/7/deliveries?limit=25")
        self.assertEqual(wh_dels["deliveries"][0]["id"], 91)

        wh_rep = client.webhooks.replay_delivery(91)
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(self.state.last_request["path"], "/v1/webhooks/deliveries/91/replay")
        self.assertEqual(wh_rep["delivery_id"], 92)

        wh_repev = client.webhooks.replay_event(7, "ev_1")
        self.assertEqual(self.state.last_request["path"], "/v1/webhooks/7/replay-event")
        self.assertEqual(self.state.last_request["body"], {"event_uid": "ev_1"})
        self.assertTrue(wh_repev["ok"])

        wh_del = client.webhooks.delete(7)
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertTrue(wh_del["deleted"])

        # Events
        evs = client.events.list(
            type="bounced",
            domain="example.com",
            recipient="bad@example.org",
            message_uid="m_1",
            tag="campaign:promo",
            limit=50,
            cursor=10,
        )
        self.assertEqual(
            self.state.last_request["path"],
            "/v1/events?type=bounced&domain=example.com&recipient=bad%40example.org&message_uid=m_1&tag=campaign%3Apromo&limit=50&cursor=10",
        )
        self.assertEqual(len(evs["events"]), 1)

        # Suppressions
        sups = client.suppressions.list(search="bad@", limit=20, cursor=0)
        self.assertEqual(self.state.last_request["path"], "/v1/suppressions?search=bad%40&limit=20&cursor=0")
        self.assertEqual(len(sups["suppressions"]), 1)

        sup_add = client.suppressions.add("bad@example.org", "manual")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertTrue(sup_add["suppressed"])

        sup_rem = client.suppressions.remove("bad@example.org")
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/suppressions/bad%40example.org")
        self.assertTrue(sup_rem["deleted"])

        # DMARC
        dmarc = client.dmarc.reports(domain="example.com", days=14, limit=30)
        self.assertEqual(self.state.last_request["path"], "/v1/dmarc/reports?domain=example.com&days=14&limit=30")
        self.assertEqual(dmarc["total_reports"], 3)

        # Settings
        trk = client.settings.get_tracking()
        self.assertEqual(self.state.last_request["path"], "/v1/settings/tracking")
        self.assertTrue(trk["track_opens"])

        trk_upd = client.settings.update_tracking(track_opens=False, track_clicks=True, tracking_domain="t.example.com")
        self.assertEqual(self.state.last_request["method"], "PATCH")
        self.assertFalse(trk_upd["track_opens"])

        # Reports
        r_sum = client.reports.summary(days=30, domain="example.com")
        self.assertEqual(self.state.last_request["path"], "/v1/reports/summary?days=30&domain=example.com")
        self.assertEqual(r_sum["totals"]["delivered"], 98)

        r_ch = client.reports.charts(days=7, domain="example.com", tag="env:prod")
        self.assertEqual(self.state.last_request["path"], "/v1/reports/charts?days=7&domain=example.com&tag=env%3Aprod")
        self.assertEqual(r_ch["series"][0]["delivered"], 42)

        # Testing
        t_aud = client.testing.audit("Example.COM.")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(self.state.last_request["path"], "/v1/testing/audit")
        self.assertEqual(t_aud["score"], 92)

        # Credentials
        creds = client.credentials.list()
        self.assertEqual(creds["credentials"][0]["id"], 12)

        cred_new = client.credentials.create(kind="api", scope="send", label="Worker")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(cred_new["id"], 13)

        cred_rev = client.credentials.revoke(13)
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/credentials/13")
        self.assertTrue(cred_rev["revoked"])

        # Inbound
        inb = client.inbound.list()
        self.assertEqual(len(inb["routes"]), 1)

        inb_set = client.inbound.set("example.com", "https://hooks.example.com/in", enabled=True)
        self.assertEqual(self.state.last_request["method"], "PUT")
        self.assertEqual(self.state.last_request["path"], "/v1/inbound/example.com")
        self.assertTrue(inb_set["enabled"])

        inb_del = client.inbound.delete("example.com")
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/inbound/example.com")
        self.assertTrue(inb_del["deleted"])

        # Team
        team = client.team.list()
        self.assertEqual(team["members"][0]["role"], "developer")

        inv = client.team.invite("new@example.com", "admin", display_name="Ada")
        self.assertEqual(self.state.last_request["method"], "POST")
        self.assertEqual(inv["id"], 6)

        upd_role = client.team.update_role(6, "viewer")
        self.assertEqual(self.state.last_request["method"], "PATCH")
        self.assertEqual(self.state.last_request["path"], "/v1/team/6")
        self.assertEqual(upd_role["role"], "viewer")

        rem = client.team.remove(6)
        self.assertEqual(self.state.last_request["method"], "DELETE")
        self.assertEqual(self.state.last_request["path"], "/v1/team/6")
        self.assertTrue(rem["removed"])

        # Health
        health = client.health()
        self.assertEqual(self.state.last_request["method"], "GET")
        self.assertEqual(self.state.last_request["path"], "/healthz")
        self.assertTrue(health["ok"])

    def test_rejects_path_traversal_and_invalid_segments(self) -> None:
        client = ImpulseMail("imk_py", self.base_url)
        with self.assertRaises(ValueError):
            client.domains.get("../etc/passwd")
        with self.assertRaises(ValueError):
            client.domains.bimi_get("evil.com/../../x")
        with self.assertRaises(ValueError):
            client.suppressions.remove("../admin")
        with self.assertRaises(ValueError):
            client.templates.get("foo/bar")
        with self.assertRaises(ValueError):
            client.emails.get("..\\secret")
        with self.assertRaises(ValueError):
            client.webhooks.get("../1")
        with self.assertRaises(ValueError):
            client.webhooks.get(0)
        with self.assertRaises(ValueError):
            client.webhooks.replay_delivery(-5)
        with self.assertRaises(ValueError):
            client.credentials.revoke("1/2")
        with self.assertRaises(ValueError):
            client.team.remove("0")
        with self.assertRaises(ValueError):
            client.inbound.delete("../bad")


if __name__ == "__main__":
    unittest.main()
