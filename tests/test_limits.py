"""Model admission stays atomic across restarts. No credentials or model downloads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from mycelium import limits, live, live_web

MIDNIGHT = datetime(2026, 12, 31, tzinfo=timezone.utc).timestamp()
SITE = "https://demo.example.org/mycelium/"


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.budget = limits.Budget(self.root)

    def test_signed_sessions_expire_and_survive_process_restart(self):
        with patch.object(limits.time, "time", return_value=MIDNIGHT) as now:
            sid, cookie = self.budget.issue()
            resumed = limits.Budget(self.root)
            self.assertEqual(resumed.verify(cookie), sid)
            for fake in (sid, "a" * 64, cookie + "0", cookie.replace(sid, "b" * 64),
                         cookie.replace(str(int(MIDNIGHT)), str(int(MIDNIGHT + 1)))):
                self.assertIsNone(resumed.verify(fake))
            now.return_value += 86400
            self.assertIsNone(resumed.verify(cookie))

    def test_global_window_survives_new_sessions_midnight_and_restart(self):
        with patch.object(limits.time, "time", return_value=MIDNIGHT - 10) as now:
            for i in range(2):
                self.budget.charge(str(i), "write")
            now.return_value = MIDNIGHT
            resumed = limits.Budget(self.root)
            with self.assertRaises(limits.Limit) as caught:
                resumed.charge("new visitor", "write")
            self.assertEqual(caught.exception.retry, 590)
            resumed.charge("0", "read")
            resumed.charge("0", "read")
            now.return_value += 590
            resumed.charge("new visitor", "write")

    def test_daily_limits_block_only_exhausted_session_and_reset_in_utc(self):
        with patch.object(limits.time, "time", return_value=MIDNIGHT) as now:
            for action, allowed in (("write", 2), ("read", 4)):
                for _ in range(allowed):
                    self.budget.charge("first", action)
                now.return_value += 601
                with self.assertRaisesRegex(limits.Limit, "session") as caught:
                    limits.Budget(self.root).charge("first", action)
                self.assertEqual(caught.exception.retry, MIDNIGHT + 86400 - now.return_value)
                self.budget.charge("second", action)
            now.return_value = MIDNIGHT + 86400
            self.budget.charge("first", "write")
            self.budget.charge("first", "read")

    def test_old_ledger_counts_and_rejections_never_add_charges(self):
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.executemany("INSERT INTO calls VALUES ('2026-12-31', ?)",
                           [("write",)] * 12 + [("read",)] * 24)
        with patch.object(limits.time, "time", return_value=MIDNIGHT + 86399.1):
            for action in ("write", "read"):
                with self.assertRaisesRegex(limits.Limit, "shared") as caught:
                    limits.Budget(self.root).charge("new", action)
                self.assertEqual(caught.exception.retry, 1)
        with closing(sqlite3.connect(self.budget.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 36)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_competing_connections_share_one_window(self):
        def start(i):
            try:
                self.budget.charge(str(i), "write")
                return 1
            except limits.Limit:
                return 0

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(start, range(16))), 2)

    def test_polling_and_action_bursts_are_separate_and_bounded(self):
        gate = limits.Traffic()
        with patch.object(limits.time, "monotonic", return_value=0) as now:
            for _ in range(12):
                gate.admit("post", "same")
            with self.assertRaises(limits.Limit):
                gate.admit("post", "same")
            gate.admit("post", "different")
            gate.admit("get", "same")
            for _ in range(119):
                gate.admit("get", None)
            with self.assertRaises(limits.Limit):
                gate.admit("get", None)
            now.return_value = 10
            gate.admit("get", "same")
            now.return_value = 60
            gate.admit("post", "same")


class LiveHTTPTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.studio = live.Studio(tmp.name, archive=True)
        self.addCleanup(self.studio.close)
        self.server = live_web.server_for(self.studio, replay_url=SITE)
        self.addCleanup(self.server.server_close)
        Thread(target=self.server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def request(self, path, cookie=None, data=None, **extra):
        headers = {"X-Mycelium": "handoff", "Origin": self.server.origin,
                   "Content-Type": "application/json", **extra}
        if cookie:
            headers["Cookie"] = cookie
        with closing(HTTPConnection(*self.server.server_address, timeout=4)) as client:
            client.request("GET" if data is None else "POST", path, data, headers)
            reply = client.getresponse()
            return reply.status, reply.headers, reply.read()

    def cookie(self):
        status, headers, _ = self.request("/state")
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";")[0]

    payload = json.dumps(dict(action="write", version=None, arg=dict(topic="kind/bug", priority="NOW")))

    def test_replay_link_in_initial_html_and_no_local_recording(self):
        status, _, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(f'href="{SITE}"'.encode(), page)
        self.assertNotIn(b'id="trace"', page)
        self.assertEqual(self.request("/replay")[0], 404)
        with self.assertRaises(ValueError):
            live_web.server_for(self.studio, recording="missing", replay_url=SITE)
        for url in ("http://example.org", "https://example.org/?token=test", "https://a.sprites.app/",
                    "https://user:pass@demo.com", "https://example.org/#x", 'https://x.org/"',
                    "https://demo.org/../private/", "//other.host", "https://demo.org/%2F"):
            with self.assertRaises(ValueError):
                live_web.external_replay(url)

    def test_busy_front_door_still_offers_the_static_site(self):
        with patch.object(self.server.traffic, "admit", side_effect=limits.Limit("busy", 8)):
            code, headers, body = self.request("/")
        self.assertEqual((code, headers["Retry-After"]), (429, "8"))
        self.assertIn(f'href="{SITE}"'.encode(), body)
        self.assertNotIn(b"<script>", body)
        self.assertNotIn("Set-Cookie", headers)

    def test_unsigned_cookie_and_invalid_requests_cannot_charge_the_ledger(self):
        self.assertEqual(self.request("/action", "mycel=" + "a" * 64, self.payload)[0], 403)
        cookie = self.cookie()
        self.assertEqual(self.request("/action", cookie, "{}")[0], 400)
        with patch.object(self.studio, "job", ["other", "", None]):
            code, headers, _ = self.request("/action", cookie, self.payload)
            self.assertEqual((code, headers["Retry-After"]), (409, "10"))
        with closing(sqlite3.connect(self.studio.budget.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 0)

    def test_status_429_with_retry_and_no_model_or_connector_work(self):
        with patch.object(limits.time, "time", return_value=MIDNIGHT), \
                patch.object(live, "fetch") as fetch, patch.object(live.local, "serve") as serve:
            for sid in ("one", "two"):
                self.studio.budget.charge(sid, "write")
            for address in ("127.0.0.1", "192.0.2.1"):
                status, headers, body = self.request("/action", self.cookie(), self.payload,
                                                      **{"X-Forwarded-For": address, "Fly-Client-IP": address})
                self.assertEqual((status, headers["Retry-After"]), (429, "600"))
                self.assertIn("paused", json.loads(body)["error"])
            fetch.assert_not_called()
            serve.assert_not_called()

    def test_unavailable_ledger_fails_closed(self):
        with patch.object(self.studio.budget, "charge", side_effect=sqlite3.OperationalError("private")), \
                patch.object(live, "fetch") as fetch:
            code, headers, body = self.request("/action", self.cookie(), self.payload)
            self.assertEqual((code, headers["Retry-After"]), (503, "60"))
            self.assertNotIn(b"private", body)
            fetch.assert_not_called()
