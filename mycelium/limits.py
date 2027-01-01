"""One Sprite, one HTTP process. Durable model budgets and short HTTP windows."""
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from math import ceil
import re
import secrets
import sqlite3
import threading
import time

DAILY = {"write": 12, "read": 24}
PER_SESSION = {"write": 2, "read": 4}
STARTS = 2
START_WINDOW = 600
SESSION_SECONDS = 86400


class Limit(Exception):
    def __init__(self, message, retry):
        super().__init__(message)
        self.retry = max(1, ceil(retry))


class Budget:
    def __init__(self, root):
        self.path = root / "usage.sqlite3"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Retain the old table and its two-column insert for rollback.
            db.execute("CREATE TABLE IF NOT EXISTS calls(day, action)")
            db.execute("CREATE TABLE IF NOT EXISTS attempts(stamp REAL, visitor TEXT, action TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS signing(id INTEGER PRIMARY KEY, key BLOB)")
            db.execute("INSERT OR IGNORE INTO signing VALUES(1, ?)", (secrets.token_bytes(32),))
            self.key = db.execute("SELECT key FROM signing WHERE id=1").fetchone()[0]

    def _sign(self, body):
        return hmac.digest(self.key, body.encode("ascii"), "sha256").hex()

    def issue(self):
        sid = secrets.token_hex(32)
        body = f"{sid}.{int(time.time())}"
        return sid, f"{body}.{self._sign(body)}"

    def verify(self, token):
        if not re.fullmatch(r"[a-f0-9]{64}\.\d{1,12}\.[a-f0-9]{64}", token, re.ASCII):
            return None
        body, signature = token.rsplit(".", 1)
        if not hmac.compare_digest(self._sign(body), signature):
            return None
        sid, stamp = body.split(".")
        return sid if 0 <= time.time() - int(stamp) < SESSION_SECONDS else None

    def charge(self, sid, action):
        visitor = sha256(sid.encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            midnight = now - now % 86400
            tomorrow = midnight + 86400 - now
            count = db.execute("SELECT COUNT(*) FROM calls WHERE day=? AND action=?",
                               (day, action)).fetchone()[0]
            personal = db.execute("SELECT COUNT(*) FROM attempts WHERE stamp>=? AND visitor=? AND action=?",
                                  (midnight, visitor, action)).fetchone()[0]
            # Reader calls may finish a handoff while new starts are paused.
            if action == "write":
                recent = db.execute("SELECT stamp FROM attempts WHERE action='write' AND stamp>? "
                                    "ORDER BY stamp DESC LIMIT ?", (now - START_WINDOW, STARTS)).fetchall()
                if len(recent) >= STARTS:
                    delay = recent[-1][0] + START_WINDOW - now
                    if delay > tomorrow or (count < DAILY[action] and personal < PER_SESSION[action]):
                        raise Limit("Two handoffs just started. Live starts are paused.", delay)
            if count >= DAILY[action]:
                raise Limit("The shared daily allowance is used up. It resets at midnight UTC.", tomorrow)
            if personal >= PER_SESSION[action]:
                raise Limit("This session has used its daily allowance. It resets at midnight UTC.", tomorrow)
            db.execute("DELETE FROM attempts WHERE stamp<=?", (now - 86400,))
            db.execute("INSERT INTO attempts VALUES(?, ?, ?)", (now, visitor, action))
            db.execute("INSERT INTO calls VALUES(?, ?)", (day, action))


class Traffic:
    """Bounded rolling windows. Each global entry holds one accepted request."""
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = {"get": deque(), "post": deque()}

    def admit(self, method, sid):
        seconds, total, individual = (60, 60, 12) if method == "post" else (10, 120, 20)
        with self.lock:
            now = time.monotonic()
            window = self.requests[method]
            while window and window[0][0] <= now - seconds:
                window.popleft()
            if len(window) >= total:
                raise Limit("The demo is receiving too many requests.", window[0][0] + seconds - now)
            if sid:
                times = [stamp for stamp, visitor in window if visitor == sid]
                if len(times) >= individual:
                    raise Limit("Please slow down.", times[0] + seconds - now)
            window.append((now, sid))
