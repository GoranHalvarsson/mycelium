from contextlib import contextmanager, ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import live_bundle
import sprite_guard
from mycelium import live, living, live_web


class LiveTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.studio = live.Studio(self.root, archive=True)
        self.events = []

        @contextmanager
        def serve(model):
            self.events.append(("start", model))
            try:
                with living.scripted(model) as call:
                    yield call
            finally:
                self.events.append(("stop", model))

        stack.enter_context(patch.object(live.local, "serve", serve))
        stack.enter_context(patch.object(live.local, "verify"))
        self.addCleanup(self.studio.close)
        self.settings = {"priority": "NOW", "topic": "kind/bug"}

    def action(self, action, arg=None, sid="first"):
        version = self.studio.status(sid)["view"].get("version")
        self.studio.start(sid, dict(action=action, arg=arg, version=version))
        deadline = time.monotonic() + 4
        while self.studio.status(sid)["progress"] and time.monotonic() < deadline:
            time.sleep(.005)
        state = self.studio.status(sid)
        self.assertIsNone(state["progress"])
        return state

    def test_writer_exit_is_required_and_reader_reopens_the_saved_bytes(self):
        start = self.action("write", self.settings)
        self.assertTrue(start["active"])
        self.assertNotIn("database", start["view"])
        self.assertEqual(self.studio.status("second")["view"], {})
        with self.assertRaises(live.Busy):
            self.action("read", "llama32")
        with self.assertRaises(live.Busy):
            self.action("write", self.settings, "second")
        self.assertFalse(self.action("stop")["active"])
        self.studio.close()
        self.studio = live.Studio(self.root, archive=True)
        first = self.action("read", "llama32")["view"]
        self.assertEqual(first["results"]["llama32"]["reopened"], start["view"]["written"])
        with self.assertRaises(ValueError):
            self.action("read", "llama32")
        second = self.action("read", "smollm2")["view"]
        self.assertEqual(second["results"]["smollm2"]["reopened"], first["digest"])
        self.assertEqual(second["reader_order"], ["llama32", "smollm2"])
        self.assertEqual(self.events, [(evt, model) for model in ("qwen25", *live.READERS)
                                       for evt in ("start", "stop")])
        self.assertEqual(self.action("correct", "NEXT")["view"]["stale"], 2)
        undo = self.action("undo")["view"]
        self.assertEqual((undo["current"], undo["stale"]), ("NOW", 2))
        with self.assertRaises(ValueError):
            self.action("undo")
        self.assertFalse(self.action("reset")["view"])

    def test_reverse_reader_order_survives_reload_and_legacy_snapshot(self):
        self.action("write", self.settings)
        self.action("stop")
        self.action("read", "smollm2")
        second = self.action("read", "llama32")["view"]
        expected = ["smollm2", "llama32"]
        self.assertEqual(second["reader_order"], expected)
        self.assertEqual(self.action("correct", "LATER")["view"]["reader_order"], expected)
        self.action("undo")
        self.studio.close()
        resumed = live.Studio(self.root, archive=True)
        self.addCleanup(resumed.close)
        self.assertEqual(resumed.status("first")["view"]["reader_order"], expected)
        path = resumed._file("first")
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        del snapshot["reader_order"]
        path.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
        self.assertEqual(resumed.status("first")["view"]["reader_order"], expected)

    def test_partial_or_tampered_memory_cannot_be_used(self):
        view = self.action("write", self.settings)["view"]
        self.action("stop")
        record = self.studio._load("first")
        (self.studio.root / record["database"]).write_bytes(b"damaged")
        rejected = self.action("read", "smollm2")
        self.assertTrue(rejected["error"])
        self.assertEqual(rejected["view"], view)
        self.assertEqual(len(self.events), 2)

    def test_idle_writer_exits_and_old_timer_cannot_stop_new_writer(self):
        old = self.action("write", self.settings)["view"]
        self.action("reset")
        new = self.action("write", self.settings)["view"]
        self.studio._expire("first", old["version"])
        self.assertTrue(self.studio.status("first")["active"])
        self.studio._expire("first", new["version"])
        self.assertFalse(self.studio.status("first")["active"])
        self.assertEqual(self.events[-1], ("stop", "qwen25"))

    def test_no_fallback_and_persistent_attempt_cap(self):
        self.studio = live.Studio(self.root)
        with patch.object(live.github, "gateway", side_effect=RuntimeError("secret")), \
             patch.object(live.github, "snapshot") as archive, patch.dict(live.LIMITS, write=1):
            attempt = self.action("write", self.settings)
            self.assertTrue(attempt["error"])
            self.assertNotIn("secret", attempt["error"])
            self.assertEqual(attempt["view"], {})
            self.studio = live.Studio(self.root)
            with self.assertRaises(live.Limit):
                self.action("write", self.settings)
            archive.assert_not_called()
        self.assertFalse(self.events)

    def test_only_requested_issue_topic_through_gateway(self):
        self.studio = live.Studio(self.root)
        rows = [dict(number=i, title=f"issue {i}", state="open", labels=[{"name":"kind/bug"}])
                for i in (84, 83)]
        with patch.object(live.github, "gateway", return_value="gateway"), \
             patch.object(live.github, "read_page", return_value=(rows, {})) as read:
            state = self.action("write", self.settings)
            self.addCleanup(self.studio.close)
            self.assertEqual(state["source"], "sprite-github")
            self.assertEqual(state["view"]["issue"]["number"], "84")
            read.assert_called_once_with("gateway", "kind/bug")

    def test_stale_requests_and_untrusted_arguments_rejected(self):
        for action, arg in [("write", dict(self.settings, url="example")), ("write", {}),
                            ("write", dict(self.settings, topic="misc")), ("read", "other"),
                            ("upload", None), ("stop", None)]:
            with self.assertRaises(ValueError):
                self.action(action, arg)
        self.action("write", self.settings)
        with self.assertRaises(ValueError):
            self.studio.start("first", dict(action="stop", arg=None, version=None))
        self.assertTrue(self.studio.status("first")["active"])

    def test_build_only_includes_runtime_and_reviewed_replay(self):
        target = self.root / "release.zip"
        live_bundle.bundle(target)
        with ZipFile(target) as bundle:
            self.assertEqual(set(bundle.namelist()), set(live_bundle.FILES))
            self.assertFalse(any("private" in s or "examples" in s for s in bundle.namelist()))
        with self.assertRaises(ValueError):
            live_bundle.bundle(self.root / "bad.zip", living.TEMPLATE)

    def test_http_boundaries(self):
        with self.assertRaises(ValueError):
            live_web.server_for(self.studio, "https://demo.sprites.app")
        with self.assertRaises(ValueError):
            live_web.server_for(live.Studio(self.root), "https://demo.sprites.app.invalid")
        srv = live_web.server_for(self.studio)
        self.addCleanup(srv.server_close)
        Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)

        def req(method, path, status, data=None, **headers):
            client = HTTPConnection(*srv.server_address, timeout=4)
            try:
                client.request(method, path, body=data, headers=headers)
                result = client.getresponse()
                body = result.read()
                self.assertEqual(result.status, status)
                return body, result.headers
            finally:
                client.close()

        html, headers = req("GET", "/", 200)
        self.assertIn(b"Live handoff", html)
        self.assertNotIn(b'id="trace"', html)
        self.assertNotIn(b"localStorage", html)
        self.assertIn("script-src 'sha256-", headers["Content-Security-Policy"])
        self.assertNotIn("Set-Cookie", headers)
        _, headers = req("GET", "/state", 200, **{"X-Mycelium": "handoff"})
        self.assertIn("SameSite=Lax", headers["Set-Cookie"])
        self.assertIn("Max-Age=86400", headers["Set-Cookie"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        cookie = headers["Set-Cookie"].split(";")[0]
        for path in ("/state", "/api", "/replay", "/private/memory.sqlite3", "/?cmd=run"):
            req("GET", path, 404)
        req("GET", "/", 403, Host="other.example")
        raw, response = req("GET", "/state", 200, Cookie=cookie, **{"X-Mycelium": "handoff"})
        self.assertNotIn("Set-Cookie", response)
        state = json.loads(raw)
        self.assertEqual(state["source"], "archive")
        self.assertFalse(state["replay"])
        headers = {"Content-Type": "application/json", "X-Mycelium": "handoff",
                   "Origin": srv.origin, "Cookie": cookie}
        payload = json.dumps(dict(action="write", version=None, arg=self.settings))
        for key in headers:
            req("POST", "/action", 403, payload, **{**headers, key:"incorrect"})
        req("POST", "/action", 400, " " * 513, **headers)
        req("POST", "/action", 400, '{"action":"write"}', **headers)
        self.assertFalse(self.events)
        req("POST", "/action", 202, payload, **headers)

        # Stop the writer, bind a new process to the same disk and simulate
        # a redirect that omitted the original cookie from the top-level GET.
        self.studio.close()
        resumed = live.Studio(self.root, archive=True)
        self.addCleanup(resumed.close)
        srv.studio = resumed
        _, first = req("GET", "/", 200)
        self.assertNotIn("Set-Cookie", first)
        raw, response = req("GET", "/state", 200, Cookie=cookie, **{"X-Mycelium": "handoff"})
        self.assertNotIn("Set-Cookie", response)
        self.assertFalse(json.loads(raw)["active"])
        self.assertEqual(json.loads(raw)["view"]["priority"], "NOW")
        other, _ = req("GET", "/state", 200, **{"X-Mycelium": "handoff"})
        self.assertEqual(json.loads(other)["view"], {})


class SpendTests(unittest.TestCase):
    def test_four_dollar_cap_requires_explicit_choice_admin_url_and_headroom(self):
        bill = dict(organization="owner", billed_by_parent=False, plan="Free", card_on_file=True,
                    credits=[dict(name="Free Plan Credit", remaining_cents=500)], period=dict(usage_cents=0))
        info = dict(organization="owner", name="demo", url_settings=dict(auth="sprite", private_access="admins"),
                    spend_limit=dict(amount_cents=400, reached=False, month_spend_cents=0))
        with self.assertRaises(ValueError):
            sprite_guard.check_limit(info, "owner", "demo")
        for b, i in [(dict(bill, period=dict(usage_cents=125)), info),
                     (dict(bill, credits=[dict(name="Free Plan Credit", remaining_cents=399)]), info),
                     (bill, dict(info, url_settings=dict(auth="sprite", private_access="org_users")))]:
            with patch.object(sprite_guard, "control", side_effect=[b,i]), \
                 patch.object(sprite_guard.subprocess, "call") as workload:
                with self.assertRaises(ValueError):
                    sprite_guard.guarded("owner", "demo", "exec", ["uname"], cap=400)
                workload.assert_not_called()
        with patch.object(sprite_guard, "control", side_effect=[bill, info]):
            self.assertEqual(sprite_guard.guarded("owner", "demo", "check", [], cap=400), 0)
