"""Private handoff sessions. SQLite and the saved view survive service restarts."""
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
import sqlite3
import threading

from . import github, local
from .agent import Agent
from .memory import Memory, QUEUES, compact

READERS = ("llama32", "smollm2")
LIMITS = {"write": 12, "read": 24}
IDLE_SECONDS = 60


def fetch(topic, archive):
    if archive:
        groups = github.snapshot(False, Path(__file__).resolve().parents[1] / "examples")["groups"]
        return groups[github.TOPICS.index(topic)]
    rows, _ = github.read_page(github.gateway(), topic)
    return github.pair(rows, topic, set())


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def allowed(view, action, arg):
    if action == "write":
        return not view and isinstance(arg, dict) and set(arg) == {"topic", "priority"} and (
            arg["topic"] in github.TOPICS and arg["priority"] in QUEUES)
    if not view:
        return False
    if action in ("stop", "reset"):
        return arg is None
    if action == "read":
        return arg in READERS and arg not in view["results"] and "change" not in view
    if action == "correct":
        return bool(view["results"]) and "change" not in view and arg in QUEUES and arg != view["priority"]
    return action == "undo" and "change" in view and not view.get("restored") and arg is None


class Busy(Exception):
    pass


class Limit(Exception):
    pass


class Studio:
    """One model at a time. Browser sessions have independent, private histories."""

    def __init__(self, path, archive=False):
        self.archive = archive
        self.root = Path(path) / ("archive" if archive else "live")
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.lock = threading.RLock()
        self.writer = self.job = None
        self.errors = {}

    def _quota(self, action):
        # Charge attempts before contacting GitHub or starting inference.
        with closing(sqlite3.connect(self.root / "usage.sqlite3")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS calls(day, action)")
            day = utc()[:10]
            count = db.execute("SELECT COUNT(*) FROM calls WHERE day=? AND action=?",
                               (day, action)).fetchone()[0]
            if count >= LIMITS[action]:
                raise Limit
            db.execute("INSERT INTO calls VALUES(?, ?)", (day, action))

    def _file(self, sid):
        return self.root / (sha256(sid.encode()).hexdigest() + ".json")

    def _load(self, sid):
        path = self._file(sid)
        if not path.is_file():
            return {}
        view = json.loads(path.read_text(encoding="utf-8"))
        if "reader_order" not in view:
            # Older two-reader sessions stored sorted object keys. Only the
            # first reader reopened the unmodified writer snapshot.
            view["reader_order"] = sorted(
                view["results"], key=lambda reader: view["results"][reader]["reopened"] != view["written"]
            )
        return view

    def status(self, sid):
        with self.lock:
            view = self._load(sid)
            view.pop("database", None)
            return dict(view=view, source="archive" if self.archive else "sprite-github",
                        active=bool(self.writer and self.writer[0] == sid),
                        progress=self.job[1] if self.job and self.job[0] == sid else None,
                        error=self.errors.get(sid))

    def _expire(self, sid, version):
        with self.lock:
            if self._load(sid).get("version") == version:
                self._end(sid)

    def _end(self, sid):
        with self.lock:
            if self.writer and self.writer[0] == sid:
                _, stack, timer = self.writer
                timer.cancel()
                stack.close()  # local.serve waits for actual exit, killing on timeout.
                self.writer = None

    def close(self):
        with self.lock:
            task = self.job
        if task:
            task[2].join()
        if self.writer:
            self._end(self.writer[0])

    def start(self, sid, msg):
        if not isinstance(msg, dict) or set(msg) != {"action", "arg", "version"}:
            raise ValueError
        action, arg = msg["action"], msg["arg"]
        with self.lock:
            if self.job or (self.writer and self.writer[0] != sid):
                raise Busy
            view = self._load(sid)
            if msg["version"] != view.get("version") or not allowed(view, action, arg):
                raise ValueError
            self.errors.pop(sid, None)
            if action in ("reset", "stop"):
                self._end(sid)
                if action == "reset":
                    self._file(sid).unlink()
                return
            if self.writer:
                raise Busy
            if action in LIMITS:
                self._quota(action)
            thread = threading.Thread(target=self._work, args=(sid, view, action, arg))
            self.job = [sid, "Preparing handoff", thread]
            thread.start()

    def _progress(self, text):
        with self.lock:
            self.job[1] = text

    def _work(self, sid, view, action, arg):
        # Commit a complete snapshot by replacing one pointer. Failed jobs leave
        # the previous revision readable, even after an interrupted correction.
        target = self.root / (secrets.token_hex(16) + ".sqlite3")
        stack = ExitStack()
        reason = "The saved memory could not be verified. Start a new handoff."
        try:
            if view:
                data = (self.root / view["database"]).read_bytes()
                if sha256(data).hexdigest() != view["digest"]:
                    raise ValueError
                with target.open("xb") as file:
                    file.write(data)
            db = Memory(target)
            if action == "write":
                reason = "Could not read two open GitHub issues. Check the connector and try again."
                self._progress("Opening the local archive" if self.archive else "Reading GitHub through the Sprite")
                pair = fetch(arg["topic"], self.archive)
                view.update(arg, **pair, sampled=utc(), results={}, reader_order=[])
                db.teach(view["topic"], view["priority"])
                for key in ("example", "issue"):
                    db.link(github.REPO + "#" + view[key]["number"], view["topic"])
                reason = "Qwen could not finish. Check the local model files and try again."
                self._progress("Qwen is writing to SQLite")
                local.verify("qwen25")
                call = stack.enter_context(local.serve("qwen25"))
                view["note"] = Agent(db, local.NAMES["qwen25"], call).handoff(pair["example"])
            elif action == "read":
                proof = db.graph().recall(github.REPO + "#" + view["issue"]["number"])
                if proof["value"] != view["priority"] or proof["note"]["id"] != view["note"]["event"]:
                    raise ValueError
                reason = "The reader could not finish. No recorded answer was substituted."
                self._progress("Starting a fresh reader")
                local.verify(arg)
                with local.serve(arg) as call:
                    agent = Agent(db, local.NAMES[arg], call)
                    self._progress("Triaging without memory")
                    cold = agent.triage(view["issue"], cold=True)
                    self._progress("Triaging with Qwen’s note")
                    warm = agent.triage(view["issue"])
                if warm["priority"] != proof["value"] or warm["context"]["notes"] != [proof["note"]]:
                    raise ValueError
                view["results"][arg] = dict(cold=cold["raw"], shared=warm["raw"],
                                            status=warm["status"], reopened=view["digest"])
                view["reader_order"].append(arg)
            elif action == "correct":
                view["change"] = db.teach(view["topic"], arg)
            elif action == "undo":
                view["restored"] = db.undo(view["change"])
            graph = db.graph()
            view.update(rev=graph.rev, current=graph.recall(view["topic"])["value"],
                        stale=sum(d["stale"] for d in db.decisions()), database=target.name,
                        digest=sha256(target.read_bytes()).hexdigest(), version=secrets.token_hex(12))
            if action == "write":
                view["written"] = view["digest"]
            with self.lock:
                path = self._file(sid)
                temp = path.with_suffix(".tmp")
                temp.write_text(compact(view), encoding="utf-8")
                temp.replace(path)
                if action == "write":
                    timer = threading.Timer(IDLE_SECONDS, self._expire, (sid, view["version"]))
                    timer.daemon = True
                    self.writer = (sid, stack.pop_all(), timer)
                    timer.start()
        except Exception:
            with self.lock:
                self.errors[sid] = reason
        finally:
            stack.close()
            with self.lock:
                self.job = None
